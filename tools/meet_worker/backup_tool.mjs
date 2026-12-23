// The owner's tool for the cloud's copies (README_UA.md «Резервна копія хмари»). From tools/meet_worker:
//   node backup_tool.mjs keygen --key <file>                 a new key (never over an existing file)
//   node backup_tool.mjs try <copy> --key <file>             restore into a throw-away database on this PC and compare
//   node backup_tool.mjs restore <copy> --key <file> --into <https://…> [--only <e-mail>] [--confirm <host>]
// `restore` writes only into an empty database. On Cloudflare it asks for a read-only token and the account id (to see
// that the database is empty), for the address once more, and puts the worker secret RESTORE_TOKEN for this one run.
// Nothing here prints an e-mail, an id, a key or a password.

import { randomBytes, createHash } from "node:crypto";
import { existsSync, readFileSync, writeFileSync } from "node:fs";
import { fileURLToPath, pathToFileURL } from "node:url";
import { dirname } from "node:path";
import { isDeepStrictEqual } from "node:util";
import { keyPrint, newKey, openCopy, readKey, Refused } from "./backup_format.mjs";
import { ask, run } from "./backup_shell.mjs";

const HERE = dirname(fileURLToPath(import.meta.url));
const CF_API = "https://api.cloudflare.com/client/v4";
const BUMP = 1000000; // backup.js BUMP
const CLASSES = { Where: "where", Account: "account", Licences: "licences", Groups: "groups" };

export const accountId = (email) =>
  createHash("sha256").update("uh-account\n" + email.trim().toLowerCase()).digest("hex").slice(0, 32);

// One account only: its record, the groups it is in, their codes, and its cameras.
export function pick(objects, email) {
  const me = accountId(email);
  const groups = objects.filter((o) => o.data.g && o.data.g.members[me]);
  const codes = new Set(groups.map((o) => "i:" + createHash("sha256").update(o.data.g.code).digest("hex")));
  const chosen = objects.filter(
    (o) =>
      (o.ns === "account" && o.name === me) ||
      o.name === "a:" + me ||
      groups.includes(o) ||
      codes.has(o.name) ||
      (o.data.c && o.data.c.account === me),
  );
  if (!chosen.some((o) => o.ns === "account")) throw new Refused("the copy has no account with that e-mail");
  return chosen;
}

// The lists of each account («its groups», «its cameras») follow the groups and cameras in the copy, so a record that
// changed while the copy was being made cannot leave them apart.
export function repair(objects) {
  const out = objects.map((o) => ({ ...o, data: structuredClone(o.data) }));
  const list = (account, field, value) => {
    const name = "a:" + account;
    let item = out.find((o) => o.ns === "groups" && o.name === name);
    if (!item) out.push((item = { ns: "groups", id: "", name, data: {} }));
    const values = item.data[field] || [];
    if (!values.includes(value)) item.data[field] = [...values, value];
  };
  for (const o of objects) {
    if (o.ns !== "groups") continue;
    if (o.data.g) for (const member of Object.keys(o.data.g.members)) list(member, "groups", o.data.g.id);
    if (o.data.c && o.name.startsWith("c:")) list(o.data.c.account, "cameras", o.name.slice(2));
  }
  return out;
}

async function call(url, token, body) {
  for (let attempt = 0; ; attempt += 1) {
    const response = await fetch(url.replace(/\/$/, "") + "/v1/backup/restore", {
      method: "POST",
      headers: { authorization: "Bearer " + token, "content-type": "application/json" },
      body: JSON.stringify(body),
    });
    if (response.ok) return response.json();
    // A secret just put takes a few seconds to reach every Cloudflare place.
    if (attempt >= 20 || (response.status !== 404 && response.status < 500))
      throw new Refused(`the worker answered ${response.status} to «${body.step}»`);
    await new Promise((done) => setTimeout(done, 3000));
  }
}

// Objects in groups the Worker takes at once (≤ 25 and about 1 MB).
function batches(objects) {
  const out = [[]];
  let size = 0;
  for (const object of objects) {
    const more = JSON.stringify(object).length;
    if (out.at(-1).length >= 25 || (out.at(-1).length && size + more > 1024 * 1024)) {
      out.push([]);
      size = 0;
    }
    out.at(-1).push(object);
    size += more;
  }
  return out.filter((b) => b.length);
}

// Every object of the target database that holds something, as [kind, id] (Cloudflare's list; only ids).
export async function listStored({ base = CF_API, token, account, script = "uh-meet" }) {
  const get = async (path) => {
    const response = await fetch(`${base}/accounts/${account}/workers/durable_objects/namespaces${path}`, {
      headers: { authorization: "Bearer " + token },
    });
    if (!response.ok) throw new Refused(`Cloudflare answered ${response.status}: check the token and the account id`);
    return response.json();
  };
  const spaces = (await get("?per_page=1000")).result.filter((s) => s.script === script && CLASSES[s.class]);
  if (!spaces.length) throw new Refused(`Cloudflare knows no Durable Objects of «${script}» in this account`);
  const out = [];
  for (const space of spaces) {
    let cursor = "";
    do {
      const page = await get(`/${space.id}/objects?limit=1000` + (cursor ? "&cursor=" + encodeURIComponent(cursor) : ""));
      out.push(...page.result.filter((o) => o.hasStoredData).map((o) => [CLASSES[space.class], o.id]));
      cursor = page.result.length ? page.result_info?.cursor || "" : "";
    } while (cursor);
  }
  return out;
}

// → {written, skipped, lost}. All or nothing: a database that holds anything is refused before the first write.
// `partial` (one account): only into an empty account; what else is there already is left as it is.
export async function restoreInto({ url, token, objects, cloudflare, partial = false }) {
  if (!partial) {
    const stored = (await listStored(cloudflare)).filter(([kind]) => kind !== "where");
    let busy = 0;
    for (let i = 0; i < stored.length; i += 25)
      busy += (await call(url, token, { step: "census", objects: stored.slice(i, i + 25) })).busy;
    if (busy) throw new Refused(`the database is not empty (${busy} records): nothing was written`);
  }
  const wanted = partial ? objects.filter((o) => o.ns === "account") : objects.filter((o) => o.ns !== "where");
  let busy = 0;
  for (const batch of batches(wanted)) busy += (await call(url, token, { step: "check", objects: batch })).busy;
  if (busy) throw new Refused(`${busy} of these records are there already: nothing was written`);
  const said = { written: 0, skipped: 0, lost: 0 };
  for (const batch of batches(objects)) {
    const answer = await call(url, token, { step: "write", objects: batch });
    said.written += answer.written;
    said.skipped += answer.busy;
    said.lost += answer.lost;
  }
  return said;
}

// The record the cloud gives back is the one in the copy (an account and a group go on from a later version).
export function sameRecord(inCopy, inCloud) {
  const plain = structuredClone(inCopy);
  if (plain.a) plain.a.version += BUMP;
  if (plain.g) plain.g.version += BUMP;
  const got = structuredClone(inCloud);
  if (plain.w && got?.w) plain.w.at = got.w.at;
  return isDeepStrictEqual(plain, got);
}

// Restore into a fresh database in this process and compare record by record.
export async function tryRestore(objects) {
  const { database, listen, loadWorker } = await import("./load_worker.mjs");
  const token = randomBytes(32).toString("hex");
  const mod = await loadWorker();
  const env = database(mod, { RESTORE_TOKEN: token });
  const server = await listen(mod, env);
  try {
    const cloudflare = { base: server.url + "/client/v4", token: "local", account: "local" };
    const said = await restoreInto({ url: server.url, token, objects, cloudflare });
    const spaces = { where: env.WHERE, account: env.ACCOUNT, licences: env.LICENCES_DB, groups: env.GROUPS };
    let same = 0;
    let checked = 0;
    for (const object of objects) {
      if (!object.name) continue;
      checked += 1;
      const held = await spaces[object.ns].get(spaces[object.ns].idFromName(object.name)).snapshot();
      if (held && sameRecord(object.data, held.data)) same += 1;
    }
    return { ...said, checked, same };
  } finally {
    server.close();
  }
}

const local = (url) => ["localhost", "127.0.0.1", "[::1]"].includes(url.hostname);

async function restoreCommand(objects, flags) {
  const url = new URL(flags.into || "");
  const cloudflare = { base: process.env.CF_API || CF_API };
  if (!local(url)) {
    if (url.protocol !== "https:") throw new Refused("only an https:// address");
    const confirmed = flags.confirm || (await ask(`Це НЕ пробна база. Щоб записати в неї, введіть ще раз ${url.host}: `));
    if (confirmed !== url.host) throw new Refused("the address was not confirmed: nothing was written");
  }
  cloudflare.token = process.env.CF_API_TOKEN || (await ask("Ключ Cloudflare лише для читання (Workers Scripts: Read): ", true));
  cloudflare.account = process.env.CF_ACCOUNT_ID || (await ask("Account ID: "));
  let token = process.env.RESTORE_TOKEN || "";
  const own = !token;
  if (own) {
    if (local(url)) throw new Refused("set RESTORE_TOKEN for a local worker");
    token = randomBytes(32).toString("hex");
    run("npx", ["--yes", "wrangler@4", "secret", "put", "RESTORE_TOKEN"], { cwd: HERE, input: token });
  }
  try {
    return await restoreInto({ url: url.href, token, objects, cloudflare, partial: Boolean(flags.only) });
  } finally {
    if (own) run("npx", ["--yes", "wrangler@4", "secret", "delete", "RESTORE_TOKEN"], { cwd: HERE, input: "y\n" });
  }
}

function read(argv) {
  const flags = {};
  const words = [];
  for (let i = 0; i < argv.length; i += 1) {
    if (argv[i].startsWith("--")) flags[argv[i].slice(2)] = argv[(i += 1)];
    else words.push(argv[i]);
  }
  return { flags, words };
}

export async function main(argv, log = console.log) {
  const { flags, words } = read(argv);
  const [command, file] = words;
  if (!["keygen", "try", "restore"].includes(command) || !flags.key) {
    log("node backup_tool.mjs keygen --key <file> | try <copy> --key <file> | restore <copy> --key <file> --into <url>");
    return 2;
  }
  if (command === "keygen") {
    if (existsSync(flags.key)) throw new Refused("that file exists already: a key is never written over");
    const key = newKey();
    writeFileSync(flags.key, JSON.stringify(key, null, 1), { mode: 0o600, flag: "wx" });
    log(`Ключ створено: ${flags.key} (відбиток ${keyPrint(key)}). Без нього копії не прочитати; нікому не показуйте.`);
    return 0;
  }
  const copy = openCopy(readFileSync(file, "utf8"), readKey(readFileSync(flags.key, "utf8")));
  const counts = Object.entries(copy.counts).map(([what, n]) => `${what}=${n}`).join(" ");
  log(`Копія ціла, від ${new Date(copy.at).toISOString().slice(0, 16)}Z: ${counts}`);
  const objects = repair(flags.only ? pick(copy.objects, flags.only) : copy.objects);
  if (command === "try") {
    const said = await tryRestore(objects);
    log(`Пробне відновлення: записано ${said.written}, збіглося ${said.same} із ${said.checked}, без імені ${said.lost}.`);
    return said.same === said.checked ? 0 : 1;
  }
  const said = await restoreCommand(objects, flags);
  log(`Відновлено: записано ${said.written}, пропущено (вже були) ${said.skipped}, без імені ${said.lost}.`);
  return 0;
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  try {
    process.exitCode = await main(process.argv.slice(2));
  } catch (error) {
    console.error(error instanceof Refused ? "Відмовлено: " + error.message : "Помилка: " + error.message);
    process.exitCode = 1;
  }
}
