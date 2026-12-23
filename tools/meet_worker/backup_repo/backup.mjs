// The daily copy of the FPV Uhyliant cloud. This file and .github/workflows/backup.yml live in the PRIVATE repository of
// the copies (put there by backup_setup.mjs from tools/meet_worker/backup_repo; nothing is fetched at run time).
//
// It lists the ids of the cloud's Durable Objects (read-only Cloudflare token), asks the Worker to encrypt what they
// hold (tools/meet_worker/backup.js: only ciphertext ever comes here), checks the file, keeps it as a release of this
// private repository and removes old ones. A copy that fails, is empty or is suddenly much smaller turns the run red:
// GitHub then writes to the owner. The log holds counts and sizes only.

import { createHash, randomBytes } from "node:crypto";
import { execFileSync } from "node:child_process";
import { mkdirSync, mkdtempSync, readdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { pathToFileURL } from "node:url";

const DAY = 24 * 3600 * 1000;
export const KEEP_DAYS = 14;
export const KEEP_WEEKS = 8; // so nothing but the newest good copy is older than 8 weeks
const CLASSES = { Where: "where", Account: "account", Licences: "licences", Groups: "groups" };
const NOT_DATA = ["Backup"];
const WATCHED = ["accounts", "groups", "cameras", "licences", "passes", "objects"];

export class Failed extends Error {}

const week = (at) => Math.floor((Math.floor(at / DAY) + 3) / 7); // weeks from Monday

// The copies to remove. Kept: everything of the last 14 days, the newest good one of each of the last 8 weeks, and the
// newest good one however old.
export function removable(copies, now) {
  const good = copies.filter((c) => c.good).sort((a, b) => b.at - a.at);
  const keep = new Set(good.slice(0, 1));
  for (const copy of copies) if (now - copy.at < KEEP_DAYS * DAY) keep.add(copy);
  const weeks = new Set();
  for (const copy of good) {
    const its = week(copy.at);
    if (its > week(now) - KEEP_WEEKS && !weeks.has(its)) {
      weeks.add(its);
      keep.add(copy);
    }
  }
  return copies.filter((c) => !keep.has(c));
}

// Why a copy looks wrong beside the last good one: [] = it does not.
export function smaller(last, next) {
  const why = [];
  if (!last) return why;
  for (const what of WATCHED) {
    const before = last.counts[what] || 0;
    const now = next.counts[what] || 0;
    if ((before > 0 && now === 0) || (before - now >= 3 && now < before * 0.7)) why.push(`${what} ${before} → ${now}`);
  }
  if (last.bytes > 20000 && next.bytes < last.bytes / 2) why.push(`size ${last.bytes} → ${next.bytes}`);
  return why;
}

// --- where the copies are kept ------------------------------------------------------------------------------

const NAME = /^(copy|suspect)-(\d{8})-(\d{6})$/;
const stamp = (at) => new Date(at).toISOString().replace(/[-:]/g, "").replace("T", "-").slice(0, 15);
const entry = (name, meta) => {
  const [, kind, d, t] = name.match(NAME);
  const at = Date.parse(`${d.slice(0, 4)}-${d.slice(4, 6)}-${d.slice(6)}T${t.slice(0, 2)}:${t.slice(2, 4)}:${t.slice(4)}Z`);
  return { name, at, good: kind === "copy", counts: meta.counts || {}, bytes: meta.bytes || 0 };
};

export function folderStore(dir) {
  mkdirSync(dir, { recursive: true });
  return {
    list: async () =>
      readdirSync(dir)
        .filter((f) => f.endsWith(".json"))
        .map((f) => entry(f.slice(0, -5), JSON.parse(readFileSync(join(dir, f), "utf8")))),
    save: async (name, text, meta) => {
      writeFileSync(join(dir, name + ".uhb"), text);
      writeFileSync(join(dir, name + ".json"), JSON.stringify(meta));
    },
    read: async (name) => readFileSync(join(dir, name + ".uhb"), "utf8"),
    remove: async (name) => {
      rmSync(join(dir, name + ".uhb"), { force: true });
      rmSync(join(dir, name + ".json"), { force: true });
    },
  };
}

// Releases of this repository (a removed release is really gone; a file removed from git would stay in its history).
export function releaseStore(repo, gh = (args) => execFileSync("gh", args, { encoding: "utf8", maxBuffer: 64 * 1024 * 1024 })) {
  return {
    list: async () => {
      if (JSON.parse(gh(["api", `repos/${repo}`])).private !== true)
        throw new Failed("this repository is not private: no copy is kept here");
      return JSON.parse(gh(["api", `repos/${repo}/releases?per_page=100`]))
        .filter((r) => !r.draft && NAME.test(r.tag_name))
        .map((r) => {
          let meta = {};
          try {
            meta = JSON.parse(r.body || "{}");
          } catch {
            meta = {};
          }
          return entry(r.tag_name, meta);
        });
    },
    save: async (name, text, meta) => {
      const dir = mkdtempSync(join(tmpdir(), "copy-"));
      const file = join(dir, "copy.uhb");
      writeFileSync(file, text);
      gh(["release", "create", name, file, "--repo", repo, "--title", name, "--notes", JSON.stringify(meta)]);
    },
    read: async (name) => {
      const dir = mkdtempSync(join(tmpdir(), "read-"));
      gh(["release", "download", name, "--repo", repo, "--pattern", "copy.uhb", "--dir", dir]);
      return readFileSync(join(dir, "copy.uhb"), "utf8");
    },
    remove: async (name) => void gh(["release", "delete", name, "--repo", repo, "--yes", "--cleanup-tag"]),
  };
}

// --- the cloud ----------------------------------------------------------------------------------------------

async function retrying(request, wait) {
  for (let attempt = 0; ; attempt += 1) {
    let response = null;
    try {
      response = await request();
    } catch {
      response = null;
    }
    if (response && response.status < 500 && response.status !== 429) return response;
    if (attempt >= 3) return response;
    await new Promise((done) => setTimeout(done, wait * (attempt + 1)));
  }
}

// Every object that holds something: [[kind, id]].
async function listed(env, wait) {
  const base = (env.CF_API || "https://api.cloudflare.com/client/v4") + `/accounts/${env.CF_ACCOUNT_ID}/workers/durable_objects/namespaces`;
  const get = async (path) => {
    const response = await retrying(
      () => fetch(base + path, { headers: { authorization: "Bearer " + env.CF_API_TOKEN } }),
      wait,
    );
    if (!response || !response.ok) throw new Failed(`Cloudflare's list answered ${response ? response.status : "nothing"}`);
    return response.json();
  };
  const script = env.SCRIPT || "uh-meet";
  const spaces = (await get("?per_page=1000")).result.filter((s) => s.script === script);
  for (const needed of ["Where", "Account"])
    if (!spaces.some((s) => s.class === needed)) throw new Failed(`Cloudflare lists no «${needed}» of ${script}: wrong account?`);
  const out = [];
  for (const space of spaces) {
    if (NOT_DATA.includes(space.class)) continue;
    let cursor = "";
    do {
      const page = await get(`/${space.id}/objects?limit=1000` + (cursor ? "&cursor=" + encodeURIComponent(cursor) : ""));
      const stored = page.result.filter((o) => o.hasStoredData);
      if (stored.length && !CLASSES[space.class])
        throw new Failed(`a new kind of data («${space.class}») is not copied yet: tools/meet_worker/backup.js`);
      out.push(...stored.map((o) => [CLASSES[space.class], o.id]));
      cursor = page.result.length ? page.result_info?.cursor || "" : "";
    } while (cursor);
  }
  return out;
}

async function worker(env, body, wait) {
  const response = await retrying(
    () =>
      fetch(env.MEET_URL.replace(/\/$/, "") + "/v1/backup/copy", {
        method: "POST",
        headers: { authorization: "Bearer " + env.BACKUP_TOKEN, "content-type": "application/json" },
        body: JSON.stringify(body),
      }),
    wait,
  );
  if (response?.status === 404) throw new Failed("the copy is OFF at the worker (its secrets are not set, or it is an older version)");
  if (!response || !response.ok) throw new Failed(`the worker answered ${response ? response.status : "nothing"} to «${body.step}»`);
  return response.json();
}

// The whole copy as one text, with what the worker counted.
export async function take(env, wait = 2000) {
  const objects = await listed(env, wait);
  const id = randomBytes(16).toString("hex");
  const all = async (step, list, each) => {
    let rest = list;
    let n = 0;
    do {
      const asked = rest.slice(0, 25);
      const answer = await worker(env, { step, run: id, n, objects: asked }, wait);
      if (rest.length && !(answer.done > 0)) throw new Failed(`the worker made no progress at «${step}»`);
      each(answer, asked);
      rest = rest.slice(answer.done);
      n += 1;
    } while (rest.length);
  };
  const holding = [];
  await all("index", objects, (answer, asked) => {
    const empty = new Set(answer.empty);
    holding.push(...asked.slice(0, answer.done).filter((_, i) => !empty.has(i)));
  });
  const chunks = [];
  const prints = new Set();
  await all("dump", holding, (answer) => {
    chunks.push(answer.chunk);
    prints.add(answer.key);
  });
  const end = await worker(env, { step: "seal", run: id }, wait);
  if (end.pieces !== chunks.length) throw new Failed("the copy is not whole: was another one running at the same time?");
  prints.add(end.key);
  if (prints.size !== 1) throw new Failed("the key changed while the copy was being made");
  if (env.KEY_PRINT && !prints.has(env.KEY_PRINT))
    throw new Failed("the copy is encrypted with a key that is not yours (the worker's BACKUP_KEY was changed)");
  const text = JSON.stringify({ format: "uh-backup", version: 1, run: id, key: end.key, chunks, seal: end.seal });
  return { text, counts: end.counts, listed: objects.length };
}

const described = (counts) => Object.entries(counts).map(([what, n]) => `${what}=${n}`).join(" ");

export async function runBackup({ env, store, now = Date.now(), log = console.log, wait = 2000 }) {
  for (const name of ["CF_API_TOKEN", "CF_ACCOUNT_ID", "MEET_URL", "BACKUP_TOKEN"])
    if (!env[name]) throw new Failed(`${name} is not set in this repository (README_UA.md «Резервна копія хмари»)`);
  const copies = await store.list();
  const last = copies.filter((c) => c.good).sort((a, b) => b.at - a.at)[0];
  const { text, counts, listed: seen } = await take(env, wait);
  const bytes = Buffer.byteLength(text);
  const meta = { counts, bytes, listed: seen, sha256: createHash("sha256").update(text).digest("hex") };
  const accept = env.ACCEPT_SMALLER === "true";
  if (!counts.accounts && !accept) throw new Failed(`the copy is EMPTY (no accounts; objects listed: ${seen}): not kept`);
  const why = accept ? [] : smaller(last, meta);
  const name = (why.length ? "suspect-" : "copy-") + stamp(now);
  await store.save(name, text, meta);
  if (createHash("sha256").update(await store.read(name)).digest("hex") !== meta.sha256) {
    await store.remove(name);
    throw new Failed("the stored file differs from the one made: removed");
  }
  log(`copy ${name}: ${described(counts)}; ${bytes} bytes; ${seen} objects listed`);
  const unnamed = Object.keys(counts).filter((k) => k.startsWith("unnamed_"));
  if (unnamed.length)
    log(`::warning::${described(Object.fromEntries(unnamed.map((k) => [k, counts[k]])))}: restorable only into the same Cloudflare account until used again`);
  if (why.length)
    throw new Failed(`the copy is much SMALLER than the last good one (${why.join(", ")}). It is kept as «suspect», the good ones stay. If this is right, run the workflow with «accept_smaller».`);
  const old = removable(await store.list(), now);
  for (const copy of old) await store.remove(copy.name);
  log(`old copies removed: ${old.length}`);
  return { name, counts, bytes };
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  try {
    const store = process.env.STORE_DIR ? folderStore(process.env.STORE_DIR) : releaseStore(process.env.GITHUB_REPOSITORY);
    await runBackup({ env: process.env, store });
  } catch (error) {
    console.log(`::error title=Cloud copy failed::${error instanceof Failed ? error.message : error.name}`);
    process.exitCode = 1;
  }
}
