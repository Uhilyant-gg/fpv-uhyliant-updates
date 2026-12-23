// A daily private copy of the whole cloud database and its restore (owner 2026-12-23; steps: README_UA.md «Резервна
// копія хмари»).
//
// Who does what: a PRIVATE GitHub repository asks once a day (backup_repo/backup.mjs). It lists the ids of every
// Durable Object with a read-only Cloudflare token (a Worker cannot list its own), and this Worker reads them and answers
// ONLY encrypted: the public key is the worker secret BACKUP_KEY (never taken from a request), the private one is a file
// the owner keeps (backup_tool.mjs keygen). Cloudflare holds no key to the copies, GitHub no key to what is in them.
//
// POST /v1/backup/copy     Bearer <BACKUP_TOKEN>    {step, run, …}: «index» (learns the objects' names), «dump»
//   (one encrypted chunk), «seal» (the authenticated end of the copy). Off (404) without BACKUP_TOKEN and BACKUP_KEY.
// POST /v1/backup/restore  Bearer <RESTORE_TOKEN>   {step: «census» | «check» | «write», objects}. Off (404) without
//   RESTORE_TOKEN, which is NOT set in normal operation: backup_tool.mjs puts it for one restore and removes it. It
//   writes only into an object that holds nothing.
//
// What is copied: accounts (without their sessions) and their data, groups, the cameras' records, licences, camera
// passes, the token pins of the rendezvous ids and which camera a mailbox is (box.js «cam»). Not copied: letters and
// what a mailbox wants, one-time words, sessions, one-time codes, rate-limit counters («hits:*»,
// whose names hold the caller's network, limits.js), the made-up salts of unknown e-mails, IP addresses and the
// rendezvous records themselves (stations rewrite them in minutes).
//
// Names: an object is reached by the name it was made with, and an id belongs to its namespace, so a restore into
// another Cloudflare account needs the names. Those of accounts, groups, cameras and codes are worked out from the data
// («index»), so records that existed before this file are covered too; a camera's pass and a rendezvous pin keep their
// own name from their next use (worker.js Where.keepName).

import { DurableObject } from "cloudflare:workers";
import { readText } from "./limits.js";

export const VERSION = 1;
export const KINDS = { where: "WHERE", account: "ACCOUNT", licences: "LICENCES_DB", groups: "GROUPS" };
// A restored account and group go on from a version no station has seen, so none takes «nothing new» for an answer.
export const BUMP = 1000000;
const BATCH = 25; // objects asked about in one request (the free plan allows 50 subrequests)
const BUDGET = 256 * 1024; // of data in one answer: a chunk stays small, the runner asks again for the rest
const MAX_ASK = 16 * 1024;
const MAX_GIVEN = 8 * 1024 * 1024;
const MIN_TOKEN = 32;
const STALE_MS = 72 * 3600 * 1000;
const RUN = /^[0-9a-f]{32}$/;
const HEX_ID = /^[0-9a-f]{64}$/;

const json = (value, status = 200) =>
  new Response(JSON.stringify(value), {
    status,
    headers: { "content-type": "application/json", "cache-control": "no-store" },
  });
const answer = (body, status = 200) => ({ status, body });
const fail = (error, status) => answer({ error }, status);
const utf8 = (text) => new TextEncoder().encode(text);
const hex = (bytes) => [...new Uint8Array(bytes)].map((b) => b.toString(16).padStart(2, "0")).join("");
const sha256hex = async (text) => hex(await crypto.subtle.digest("SHA-256", utf8(text)));
const unbase64 = (text) => Uint8Array.from(atob(text), (c) => c.charCodeAt(0));

function base64(bytes) {
  const view = new Uint8Array(bytes);
  let text = "";
  for (let i = 0; i < view.length; i += 0x8000) text += String.fromCharCode(...view.subarray(i, i + 0x8000));
  return btoa(text);
}

// Compared in the same time whatever differs (both are hex digests).
function same(a, b) {
  if (a.length !== b.length) return false;
  let diff = 0;
  for (let i = 0; i < a.length; i += 1) diff |= a.charCodeAt(i) ^ b.charCodeAt(i);
  return diff === 0;
}

// --- inside each object -------------------------------------------------------------------------------------

// The part of an object's storage that is data (null: it holds none). The restore writes nothing else either.
export function durable(kind, entries) {
  const data = {};
  for (const [key, value] of entries) {
    if (kind === "where" && key === "w") {
      const rec = value.rec && Array.isArray(value.rec.removed) ? { removed: value.rec.removed } : null;
      data.w = { th: value.th, rec, ip: "", at: value.at };
    }
    if (kind === "where" && key === "cam") data.cam = value;
    if (kind === "account" && key === "a") data.a = { ...value, sessions: [] };
    if (kind === "account" && key === "data") data.data = value;
    if (kind === "licences") data[key] = value;
    // An emptied list or a code pointing nowhere is nothing.
    if (kind === "groups" && ["g", "c", "i", "groups", "cameras"].includes(key) && value && value.length !== 0)
      data[key] = value;
  }
  return Object.keys(data).length ? data : null;
}

export async function snapshot(ctx, kind) {
  const entries = await ctx.storage.list();
  const data = durable(kind, entries);
  return data && { data, name: (kind === "where" && entries.get("n")) || "" };
}

// What a restore puts for `data`: the same, gone on to a new version.
export function restored(kind, data, at = Math.floor(Date.now() / 1000)) {
  const clean = durable(kind, Object.entries(data));
  if (!clean) return null;
  if (clean.a) clean.a.version += BUMP;
  if (clean.g) clean.g = { ...clean.g, version: clean.g.version + BUMP };
  if (clean.w) clean.w.at = at; // a camera's list of removed stations lives 7 days from its last write
  return clean;
}

export async function restore(ctx, kind, data) {
  if (durable(kind, await ctx.storage.list())) return false; // never over something
  const clean = restored(kind, data);
  if (!clean) return false;
  for (const [key, value] of Object.entries(clean)) await ctx.storage.put(key, value);
  return true;
}

// --- names --------------------------------------------------------------------------------------------------

// Every name this object's data speaks of: [[kind, name]].
async function namesIn(kind, data) {
  const accounts = [];
  const cameras = [];
  const groups = [];
  const found = [];
  // account.js makes an account's id from its e-mail this way.
  if (kind === "account" && data.a) accounts.push((await sha256hex("uh-account\n" + data.a.email)).slice(0, 32));
  if (kind === "groups") {
    if (data.g) {
      groups.push(data.g.id);
      accounts.push(...Object.keys(data.g.members || {}));
      cameras.push(...Object.keys(data.g.cameras || {}));
      if (data.g.code) found.push(["groups", "i:" + (await sha256hex(data.g.code))]);
    }
    if (data.c) {
      accounts.push(data.c.account);
      cameras.push(...(data.c.keys || []));
    }
    cameras.push(...(data.cameras || []));
    groups.push(...(data.groups || []));
  }
  for (const id of accounts) found.push(["account", id], ["groups", "a:" + id]);
  for (const key of cameras) found.push(["groups", "c:" + key]);
  for (const id of groups) found.push(["groups", "g:" + id]);
  return found;
}

// --- encryption ---------------------------------------------------------------------------------------------

async function keyOf(env) {
  const given = JSON.parse(env.BACKUP_KEY);
  const spki = unbase64(given.public);
  const mac = unbase64(given.mac);
  if (mac.length < 32) throw new Error("short mac key");
  return {
    print: hex(await crypto.subtle.digest("SHA-256", spki)).slice(0, 16),
    public: await crypto.subtle.importKey("spki", spki, { name: "RSA-OAEP", hash: "SHA-256" }, false, ["encrypt"]),
    mac: await crypto.subtle.importKey("raw", mac, { name: "HMAC", hash: "SHA-256" }, false, ["sign"]),
  };
}

// A new AES key for each chunk, itself encrypted with the owner's public key. `about` binds the chunk to its place.
async function encrypt(key, about, value) {
  const secret = await crypto.subtle.generateKey({ name: "AES-GCM", length: 256 }, true, ["encrypt"]);
  const iv = crypto.getRandomValues(new Uint8Array(12));
  const ek = await crypto.subtle.encrypt({ name: "RSA-OAEP" }, key.public, await crypto.subtle.exportKey("raw", secret));
  const ct = await crypto.subtle.encrypt({ name: "AES-GCM", iv, additionalData: utf8(about) }, secret, utf8(JSON.stringify(value)));
  return { ek: base64(ek), iv: base64(iv), ct: base64(ct) };
}

const about = (run, n) => `uh-backup|${VERSION}|${run}|${n}`;
const chunkPrint = (chunk) => sha256hex(chunk.ek + "|" + chunk.iv + "|" + chunk.ct);

// --- the copy and the restore (one object, «backup») ----------------------------------------------------------

function counted(counts, kind, data, name) {
  const add = (what, n = 1) => (counts[what] = (counts[what] || 0) + n);
  add("objects");
  if (data.a) add("accounts");
  if (data.g) add("groups");
  if (data.c) add("cameras");
  if (kind === "where" && data.w) add(data.w.rec ? "passes" : "places");
  if (kind === "where" && data.cam) add("boxes");
  if (kind === "licences") add("licences", Object.keys(data).filter((k) => k.startsWith("acct:")).length);
  if (!name) add("unnamed_" + kind);
}

const validObjects = (list) =>
  Array.isArray(list) &&
  list.length <= BATCH &&
  list.every((o) => Array.isArray(o) && Object.hasOwn(KINDS, o[0]) && HEX_ID.test(String(o[1])));

export class Backup extends DurableObject {
  byId(kind, id) {
    const space = this.env[KINDS[kind]];
    return space.get(space.idFromString(id));
  }

  // The objects asked about, as far as the answer stays small: [[kind, id, {data, name} | null]].
  async held(objects) {
    const out = [];
    let size = 0;
    for (const [kind, id] of objects) {
      const holds = await this.byId(kind, id).snapshot();
      out.push([kind, id, holds]);
      size += holds ? JSON.stringify(holds.data).length : 0;
      if (size >= BUDGET) break;
    }
    return out;
  }

  async drop(prefix) {
    const keys = [...(await this.ctx.storage.list({ prefix })).keys()];
    for (let i = 0; i < keys.length; i += 128) await this.ctx.storage.delete(keys.slice(i, i + 128));
  }

  async copy(text) {
    let asked;
    try {
      asked = JSON.parse(text);
    } catch {
      return fail("json", 400);
    }
    const { step, run } = asked || {};
    if (!RUN.test(String(run))) return fail("bad request", 400);
    let key;
    try {
      key = await keyOf(this.env);
    } catch {
      return fail("bad key", 500);
    }
    if (step === "seal") return this.seal(key, run);
    if ((step !== "index" && step !== "dump") || !validObjects(asked.objects)) return fail("bad request", 400);
    // A new copy begins: what an unfinished one left goes (one copy at a time; the runner sees if one was cut into).
    if (step === "index" && asked.n === 0) for (const prefix of ["n:", "h:"]) await this.drop(prefix);
    let held;
    try {
      held = await this.held(asked.objects);
    } catch {
      return fail("object", 400);
    }

    if (step === "index") {
      const found = [["licences", "ledger"]];
      for (const [kind, , holds] of held) if (holds) found.push(...(await namesIn(kind, holds.data)));
      for (const [kind, name] of found) {
        const id = this.env[KINDS[kind]].idFromName(name).toString();
        await this.ctx.storage.put(`n:${run}:${id}`, name);
      }
      // Which of these hold nothing (counters): not asked about again.
      return answer({ done: held.length, empty: held.flatMap(([, , holds], i) => (holds ? [] : [i])) });
    }

    const n = asked.n;
    if (!Number.isInteger(n) || n < 0 || n > 9999) return fail("bad request", 400);
    const objects = [];
    const counts = {};
    for (const [ns, id, holds] of held) {
      if (!holds) continue;
      const name = holds.name || (await this.ctx.storage.get(`n:${run}:${id}`)) || "";
      counted(counts, ns, holds.data, name);
      objects.push({ ns, id, name, data: holds.data });
    }
    const chunk = await encrypt(key, about(run, n), { run, n, objects });
    // By its number: a request sent twice counts once.
    await this.ctx.storage.put(`h:${run}:${String(n).padStart(4, "0")}`, { print: await chunkPrint(chunk), counts });
    return answer({ done: held.length, key: key.print, chunk, counts });
  }

  async seal(key, run) {
    const parts = [...(await this.ctx.storage.list({ prefix: `h:${run}:` })).values()];
    if (!parts.length) return fail("nothing", 409);
    const counts = {};
    for (const part of parts)
      for (const [what, n] of Object.entries(part.counts)) counts[what] = (counts[what] || 0) + n;
    const at = Date.now();
    const sealed = await encrypt(key, about(run, "seal"), { run, at, chunks: parts.map((p) => p.print), counts });
    const signed = about(run, "seal") + "|" + sealed.ek + "|" + sealed.iv + "|" + sealed.ct;
    sealed.mac = hex(await crypto.subtle.sign("HMAC", key.mac, utf8(signed)));
    await this.drop(`h:${run}:`);
    await this.drop(`n:${run}:`);
    await this.ctx.storage.put("last", at);
    return answer({ key: key.print, seal: sealed, counts, pieces: parts.length });
  }

  // Where one record of a copy goes: by its name, else (no name known) by its old id, which only the same Cloudflare
  // namespace takes. null: it cannot be put here.
  target(item) {
    const space = this.env[KINDS[item.ns]];
    if (item.name) return space.get(space.idFromName(item.name));
    try {
      return space.get(space.idFromString(item.id));
    } catch {
      return null;
    }
  }

  async restore(text) {
    let asked;
    try {
      asked = JSON.parse(text);
    } catch {
      return fail("json", 400);
    }
    const { step, objects } = asked || {};
    if (step === "census") {
      // How much these objects hold. Rendezvous pins and passes do not count: cameras write them within minutes.
      if (!validObjects(objects)) return fail("bad request", 400);
      let busy = 0;
      for (const [kind, id] of objects) if (kind !== "where" && (await this.byId(kind, id).snapshot())) busy += 1;
      return answer({ busy });
    }
    const fine = (o) =>
      o && Object.hasOwn(KINDS, o.ns) && typeof o.name === "string" && o.data && typeof o.data === "object";
    if ((step !== "check" && step !== "write") || !Array.isArray(objects) || objects.length > BATCH || !objects.every(fine))
      return fail("bad request", 400);
    const said = { written: 0, busy: 0, lost: 0 };
    for (const item of objects) {
      const target = this.target(item);
      if (!target) said.lost += 1;
      else if (step === "check") {
        if (await target.snapshot()) said.busy += 1;
      } else if (await target.restore(item.data)) said.written += 1;
      else said.busy += 1;
    }
    return answer(said);
  }

  // For the daily watch: "ok", or "stale" when no copy was sealed for 3 days (since it was first seen switched on).
  async watch() {
    const now = Date.now();
    let since = await this.ctx.storage.get("since");
    if (!since) {
      since = now;
      await this.ctx.storage.put("since", since);
    }
    return now - ((await this.ctx.storage.get("last")) || since) > STALE_MS ? "stale" : "ok";
  }
}

// --- the Worker's side ----------------------------------------------------------------------------------------

const set = (secret) => String(secret || "").length >= MIN_TOKEN;
export const backupOn = (env) => Boolean(env.BACKUP && env.BACKUP_KEY && set(env.BACKUP_TOKEN));
const theCopy = (env) => env.BACKUP.get(env.BACKUP.idFromName("backup"));

export async function backupRequest(request, env, url) {
  const what = url.pathname.slice("/v1/backup/".length);
  const secret = what === "copy" && backupOn(env) ? env.BACKUP_TOKEN : what === "restore" && env.BACKUP ? env.RESTORE_TOKEN : "";
  if (!set(secret)) return json({ error: "not found" }, 404);
  const given = (request.headers.get("authorization") || "").replace(/^Bearer /, "");
  if (!same(await sha256hex(given), await sha256hex(String(secret)))) return json({ error: "token" }, 403);
  if (request.method !== "POST") return json({ error: "method" }, 405);
  const text = await readText(request, what === "copy" ? MAX_ASK : MAX_GIVEN);
  if (text === null) return json({ error: "too big" }, 413);
  const result = await theCopy(env)[what](text);
  return json(result.body, result.status);
}

const HOW = "Як увімкнути чи перевірити: tools/meet_worker/README_UA.md, «Резервна копія хмари».";

// Once a day (wrangler.toml): a copy that is off is said on Mondays, one that stopped coming every day. `tell` sends
// the developer a letter (account.js tellDevelopers); without Brevo nothing is sent (the release's log says «off» too).
export async function backupWatch(env, tell, today = new Date()) {
  if (!backupOn(env)) {
    console.warn("cloud copy: off");
    if (today.getUTCDay() === 1)
      await tell(
        env,
        "FPV Uhyliant: резервні копії хмари вимкнені",
        "Щоденна копія хмари ще не налаштована: якщо дані хмари пропадуть, акаунти, групи й ключі камер не відновити.\n" + HOW,
      );
    return "off";
  }
  const state = await theCopy(env).watch();
  if (state === "stale") {
    console.error("cloud copy: none for 3 days");
    await tell(
      env,
      "FPV Uhyliant: резервна копія хмари не робиться",
      "Уже понад 3 дні не було жодної копії хмари. Подивіться на GitHub у приватному репозиторії копій, вкладка «Actions».\n" + HOW,
    );
  }
  return state;
}
