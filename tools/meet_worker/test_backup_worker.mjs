// The cloud's daily copy and its restore, without Cloudflare and GitHub (python tools/test_meet_worker.py, CI):
// fill a local worker through its normal routes, copy it with the very script the private repository runs, restore into
// an empty database (other ids, as another Cloudflare account would have), compare record by record, sign in with the
// old password; then everything that must be refused.
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { database, listen, loadWorker } from "./load_worker.mjs";
import { keyPrint, newKey, openCopy, workerKey } from "./backup_format.mjs";
import { main, pick, repair, restoreInto, sameRecord, tryRestore } from "./backup_tool.mjs";
import { folderStore, releaseStore, removable, runBackup, smaller } from "./backup_repo/backup.mjs";
import { setup, SOURCE } from "./backup_setup.mjs";

const mod = await loadWorker();
const letters = [];
const real = globalThis.fetch;
globalThis.fetch = async (url, init) => {
  if (!String(url).startsWith("https://api.brevo.com/")) return real(url, init);
  letters.push(JSON.parse(init.body));
  return new Response("{}", { status: 201 });
};

const key = newKey();
const TOKEN = "t".repeat(64);
const RESTORE = "r".repeat(64);
const DEVELOPER = "developer@example.com";
const mail = { BREVO_API_KEY: "k", MAIL_FROM: "from@example.com", DEVELOPER_EMAILS: DEVELOPER, LICENCES: "on" };
const source = database(mod, { ...mail, BACKUP_KEY: workerKey(key), BACKUP_TOKEN: TOKEN });
const here = await listen(mod, source);

async function call(server, method, path, body, token) {
  // (the group's server names its own place when it speaks of itself)
  const pc = path.endsWith("/hub") && body && body.node ? body.node : "0000000000";
  const headers = { "x-uh-api": "3", "x-uh-station": pc + "." + "x".repeat(24), ...(token ? { authorization: "Bearer " + token } : {}) };
  const response = await real(server.url + path, { method, headers, body: body === undefined ? undefined : JSON.stringify(body) });
  return { status: response.status, ...(await response.json()) };
}
const post = (path, body, token, server = here) => call(server, "POST", path, body ?? {}, token);
const put = (path, body, token, server = here) => call(server, "PUT", path, body, token);
const get = (path, token, server = here) => call(server, "GET", path, undefined, token);
const salt = (n) => String(n).repeat(32);
const password = (n) => String(n).repeat(64);
async function account(email, n, server = here) {
  await post("/v1/account/signup", { email }, undefined, server);
  const code = letters.at(-1).textContent.match(/: ([2-9A-Z]{8})\n/)[1];
  const made = await post("/v1/account/register", { email, code, salt: salt(n), authKey: password(n) }, undefined, server);
  assert.equal(made.status, 200, made.error);
  return made.session;
}
const camera = (name) => createHash("sha256").update("uh-device\n" + name).digest("hex");
const wg = (n) => Buffer.alloc(32, n).toString("base64");
const node = (n) => createHash("sha256").update(wg(n)).digest("hex").slice(0, 10); // group.js nodeOf

// --- a cloud with something of every kind ------------------------------------------------------------------
const owner = await account("owner@example.com", 1);
let admin = await account("admin@example.com", 2);
const pilot = await account("pilot@example.com", 3);
const developer = await account(DEVELOPER, 4);
const document = {
  v: 1,
  items: {
    "device:cam-one": { at: 100, v: { name: "Камера один" } },
    "secret:camera-on:cam-one": { at: 101, v: { gens: [1, 2], on: "hidden-password-of-the-camera" } },
  },
};
assert.equal((await put("/v1/data", { base: 0, data: document }, owner)).version, 1);
assert.equal((await put("/v1/data", { base: 0, data: { v: 1, items: {} } }, pilot)).version, 1);

const made = await post("/v1/group/create", { name: "Альфа", callsign: "Сокіл" }, owner);
const gid = made.id;
assert.equal((await post(`/v1/group/${gid}/hub`, { node: node(9), key: wg(9), endpoints: ["1.2.3.4:51847"] }, owner)).status, 200);
const code = (await post(`/v1/group/${gid}/code`, {}, owner)).code; // the first code is dead from now on
for (const [who, n, callsign] of [[admin, 2, "Беркут"], [pilot, 3, "Грім"]]) {
  const asked = await post("/v1/group/join", { code, callsign, station: { node: node(n), wgKey: wg(n), name: "Ноут " + n } }, who);
  assert.equal(asked.state, "pending");
  assert.equal((await post(`/v1/group/${gid}/decide`, { account: who.split(".")[0], approve: true }, owner)).status, 200);
}
// A group kept from before the roles went: its «admin» is stored as it was (and comes back from a copy as a member).
const oldGroup = source.GROUPS.get("g:" + gid);
const oldRecord = await oldGroup.ctx.storage.get("g");
oldRecord.members[admin.split(".")[0]].role = "admin";
await oldGroup.ctx.storage.put("g", oldRecord);
const mine = camera("chip-1");
assert.equal((await post(`/v1/group/${gid}/camera`, { camera: mine, aliases: [camera("mac-1")], name: "Дрон 1" }, owner)).status, 200);
assert.equal((await post(`/v1/group/${gid}/camera`, { camera: camera("chip-2"), name: "Дрон 2" }, pilot)).status, 200);

assert.equal((await post("/v1/licence/admin/grant", { email: "pilot@example.com", n: 5 }, developer)).balance, 5);
assert.equal((await post("/v1/licence/use", { device: camera("chip-2"), label: "Дрон 2" }, pilot)).spent, 1);

// «Вийти на всіх інших ПК» (the admin's station leaves, the password generation goes up) and the group's server says it
// has applied it: the new fields of 2.1.49, and the counters and codes that hold the caller's network.
const left = await post("/v1/account/password", { salt: salt(8), authKey: password(8), current: password(2), keep: "" }, admin);
assert.equal(left.status, 200, left.error);
assert.equal(left.groups.length, 1);
admin = left.session;
const gen = left.groups[0].gen;
assert.ok(gen > 0);
assert.equal((await post(`/v1/group/${gid}/hub`, { node: node(9), key: wg(9), endpoints: ["1.2.3.4:51847"], applied: gen }, owner)).status, 200);
assert.equal((await post("/v1/account/login", { email: "owner@example.com", authKey: password(0) })).status, 403);
assert.equal((await post("/v1/account/forgot", { email: "owner@example.com" })).status, 200);
const holds = (env) => [...env.ACCOUNT.entries()].map(([, object]) => object);
const keys = [];
for (const object of holds(source)) keys.push(...(await object.ctx.storage.list()).keys());
assert.ok(keys.some((k) => k.startsWith("hits:") && k.includes("127.0.0.1")), "a counter with the network is there");
assert.ok(keys.includes("code:reset"), "a one-time code is there");

const CAM = "c".repeat(32);
const PASS = "camera-pass-".padEnd(40, "p");
assert.equal((await put(`/v1/cam/${CAM}/pass`, {}, PASS)).status, 200);
assert.equal((await put(`/v1/cam/${CAM}/removed`, { removed: [wg(7)] }, PASS)).status, 200);
const PLACE = "a".repeat(32);
const HUB_TOKEN = "hub-token-0123456789";
assert.equal((await put("/v1/where/" + PLACE, { v: 1, port: 51847 }, HUB_TOKEN)).status, 200);

// A pass that was there before this change and has not been used since: its name is not known.
const OLD = "d".repeat(32);
assert.equal((await put(`/v1/cam/${OLD}/pass`, {}, PASS)).status, 200);
const oldPass = source.WHERE.get("cam:" + OLD);
await oldPass.ctx.storage.delete("n");
oldPass.named = false;

// --- switched off, or a wrong key: nothing -----------------------------------------------------------------
{
  const off = database(mod, {});
  const server = await listen(mod, off);
  assert.equal((await post("/v1/backup/copy", {}, TOKEN, server)).status, 404, "off without its secrets");
  assert.equal((await post("/v1/backup/restore", {}, RESTORE, server)).status, 404);
  server.close();
}
assert.equal((await post("/v1/backup/copy", {}, "x".repeat(64))).status, 403);
assert.equal((await post("/v1/backup/copy", {}, "")).status, 403);
assert.equal((await post("/v1/backup/restore", {}, TOKEN)).status, 404, "no restore without RESTORE_TOKEN");
assert.equal((await get("/v1/backup/copy", TOKEN)).status, 405);
assert.equal((await post("/v1/backup/copy", { step: "dump", more: "x".repeat(20000) }, TOKEN)).status, 413);
assert.equal((await post("/v1/backup/copy", { step: "dump", run: "0".repeat(32), n: 0, objects: [["account", "nonsense"]] }, TOKEN)).status, 400);

// --- the copy, by the script of the private repository ------------------------------------------------------
const folder = mkdtempSync(join(tmpdir(), "uh-copies-"));
const store = folderStore(folder);
const said = [];
const settings = {
  CF_API: here.url + "/client/v4",
  CF_API_TOKEN: "read-only",
  CF_ACCOUNT_ID: "local",
  MEET_URL: here.url,
  BACKUP_TOKEN: TOKEN,
  KEY_PRINT: keyPrint(key),
};
const DAY = 24 * 3600 * 1000;
const noon = Date.parse("2026-12-23T12:00:00Z");
const backup = (now, env = {}) => runBackup({ env: { ...settings, ...env }, store, now, log: (line) => said.push(line), wait: 1 });
const first = await backup(noon);
assert.equal(first.counts.accounts, 4);
assert.equal(first.counts.groups, 1);
assert.equal(first.counts.cameras, 3, "a camera's record under each of its keys");
assert.equal(first.counts.licences, 1);
assert.equal(first.counts.passes, 2);
assert.equal(first.counts.places, 1);
assert.equal(first.counts.unnamed_where, 1, "only the pass not used since the change");
assert.ok(!first.counts.unnamed_account && !first.counts.unnamed_groups && !first.counts.unnamed_licences, "all else is named");

const text = readFileSync(join(folder, first.name + ".uhb"), "utf8");
for (const secret of ["owner@example.com", "pilot@example.com", "Альфа", "hidden-password", mine, code, gid, PASS, wg(9)]) {
  assert.ok(!text.includes(secret), "nothing readable in the file");
  assert.ok(!said.join("\n").includes(secret), "nothing private in the log");
}

// The camera asks for its list once: from now on its pass has a name in the copies.
assert.equal((await get(`/v1/cam/${OLD}/removed`, PASS)).status, 200);
const second = await backup(noon + 60000);
assert.ok(!second.counts.unnamed_where);

// --- restore into an empty database and compare record by record -------------------------------------------
const copyText = readFileSync(join(folder, second.name + ".uhb"), "utf8");
const copy = openCopy(copyText, key);
assert.ok(!JSON.stringify(copy.objects).includes("127.0.0.1"), "no network address is copied");
assert.ok(!copy.objects.some((o) => Object.keys(o.data).some((k) => /^(hits|code|writes|fake)/.test(k))), "no counters, no codes");
const fresh = () => database(mod, { ...mail, RESTORE_TOKEN: RESTORE });
const stored = (env) => Object.values(env).flatMap((s) => (s?.listed ? s.listed() : [])).filter((o) => o.hasStoredData).length;
const cloudflare = (server) => ({ base: server.url + "/client/v4", token: "read-only", account: "local" });
const restore = (server, more = {}) =>
  restoreInto({ url: server.url, token: RESTORE, objects: repair(copy.objects), cloudflare: cloudflare(server), ...more });

const target = fresh();
const there = await listen(mod, target);
assert.notEqual(target.ACCOUNT.space, source.ACCOUNT.space, "another database gives the same names other ids");
const result = await restore(there);
assert.equal(result.lost, 0);
assert.equal(result.skipped, 0);

async function records(env) {
  const out = new Map();
  for (const [kind, space] of [["where", env.WHERE], ["account", env.ACCOUNT], ["licences", env.LICENCES_DB], ["groups", env.GROUPS]])
    for (const [name, object] of space.entries()) {
      const held = await object.snapshot();
      if (held) out.set(kind + " " + name, held.data);
    }
  return out;
}
const before = await records(source);
const after = await records(target);
assert.deepEqual([...after.keys()].sort(), [...before.keys()].sort(), "the same records, none more, none less");
for (const [name, data] of before) assert.ok(sameRecord(data, after.get(name)), "differs: " + name.split(" ")[0]);
console.log(`  restored and compared record by record: ${after.size} of ${before.size} identical`);

// The same people, through the normal routes.
assert.equal((await get("/v1/data", owner, there)).status, 401, "old sessions are not restored");
const again = await post("/v1/account/login", { email: "owner@example.com", authKey: password(1) }, undefined, there);
assert.equal(again.status, 200, "the old password signs in");
const data = await get("/v1/data?since=1", again.session, there);
assert.deepEqual(data.data, document, "the account's data, camera passwords included");
assert.equal(data.version, 1000001, "a version no station has seen");
assert.deepEqual((await get("/v1/group/mine", again.session, there)).groups, [{ id: gid, name: "Альфа", role: "owner", cameras: [mine] }]);
const group = (await target.GROUPS.get(target.GROUPS.idFromName("g:" + gid)).read(again.session.split(".")[0], -1)).body.group;
assert.deepEqual(group.members.map((m) => m.role).sort(), ["owner", "pilot", "pilot"]);
assert.equal(group.cameras.length, 2);
assert.equal(group.code, code);
assert.equal(group.hub.key, wg(9));
assert.equal(group.hub.applied, gen, "what the group's server had applied");
assert.equal(group.passwordGen, gen);
assert.deepEqual(group.members.flatMap((m) => m.stations.map((s) => s.node)), [node(3)], "the station taken off stays off");
assert.equal((await post("/v1/account/login", { email: "admin@example.com", authKey: password(8) }, undefined, there)).status, 200);
const pilotAgain = await post("/v1/account/login", { email: "pilot@example.com", authKey: password(3) }, undefined, there);
assert.equal((await get("/v1/licence/me", pilotAgain.session, there)).balance, 4);
assert.equal((await get("/v1/licence/device?d=" + camera("chip-2"), undefined, there)).bound, true);
// The group's code still works for a new person, the camera still belongs to its account.
const newcomer = await account("new@example.com", 5, there);
assert.equal((await post("/v1/group/join", { code, callsign: "Новий" }, newcomer, there)).state, "pending");
assert.equal((await post("/v1/group/release", { cameras: [camera("mac-1")] }, newcomer, there)).status, 403);
// The camera's pass and the hub's pin hold.
assert.deepEqual((await get(`/v1/cam/${CAM}/removed`, PASS, there)).removed, [wg(7)]);
assert.equal((await put("/v1/where/" + PLACE, { v: 1 }, "thief-token-0123456789", there)).status, 403);
assert.equal((await put("/v1/where/" + PLACE, { v: 1 }, HUB_TOKEN, there)).status, 200);
console.log("  signed in with the old password; group, roles, cameras, licences and camera pass read back");
assert.deepEqual(await tryRestore(repair(copy.objects)), {
  written: repair(copy.objects).length,
  skipped: 0,
  lost: 0,
  checked: repair(copy.objects).length,
  same: repair(copy.objects).length,
});

// --- refused ------------------------------------------------------------------------------------------------
await assert.rejects(restore(there), /not empty/, "never over a database that holds something");
{
  const other = fresh();
  const server = await listen(mod, other);
  await account("somebody@example.com", 6, server); // not in the copy: the database is still not empty
  const held = stored(other);
  await assert.rejects(restore(server), /not empty/);
  assert.equal(stored(other), held, "nothing written");
  // One account into a database that holds others.
  const one = repair(pick(copy.objects, "pilot@example.com"));
  const part = await restoreInto({ url: server.url, token: RESTORE, objects: one, cloudflare: cloudflare(server), partial: true });
  assert.ok(part.written >= 3);
  assert.equal((await post("/v1/account/login", { email: "pilot@example.com", authKey: password(3) }, undefined, server)).status, 200);
  assert.equal((await post("/v1/account/login", { email: "owner@example.com", authKey: password(1) }, undefined, server)).status, 403);
  await assert.rejects(
    restoreInto({ url: server.url, token: RESTORE, objects: one, cloudflare: cloudflare(server), partial: true }),
    /there already/,
  );
  server.close();
}
{
  const empty = fresh();
  const server = await listen(mod, empty);
  const dir = mkdtempSync(join(tmpdir(), "uh-bad-"));
  const file = (name, content) => {
    writeFileSync(join(dir, name), content);
    return join(dir, name);
  };
  const keyFile = file("key.json", JSON.stringify(key));
  const otherKey = file("other.json", JSON.stringify(newKey()));
  const flip = (at) => copyText.slice(0, at) + (copyText[at] === "A" ? "B" : "A") + copyText.slice(at + 1);
  const bad = [
    ["another key", file("good.uhb", copyText), otherKey],
    ["cut", file("cut.uhb", copyText.slice(0, copyText.length - 200)), keyFile],
    ["one piece taken out", file("short.uhb", JSON.stringify({ ...JSON.parse(copyText), chunks: [] })), keyFile],
    ["another version", file("v2.uhb", copyText.replace('"version":1', '"version":2')), keyFile],
    ["another format", file("fmt.uhb", copyText.replace('"uh-backup"', '"uh-other!"')), keyFile],
    ["a field added", file("more.uhb", JSON.stringify({ ...JSON.parse(copyText), more: 1 })), keyFile],
  ];
  for (const [what, path, with_] of bad) {
    await assert.rejects(main(["restore", path, "--key", with_, "--into", server.url], () => {}), { name: "Error" }, what);
    assert.equal(stored(empty), 0, "nothing written: " + what);
  }
  const whole = JSON.parse(copyText);
  let refused = 0;
  const positions = [...Array(150).keys()].map((i) => Math.floor((i * (copyText.length - 1)) / 149));
  for (const at of positions) assert.throws(() => openCopy(flip(at), key), undefined, "changed byte " + at), (refused += 1);
  assert.equal(refused, positions.length);
  // A copy made up by someone who has only the public key: its signature is not the cloud's.
  const forger = database(mod, { ...mail, BACKUP_KEY: JSON.stringify({ public: key.public, mac: newKey().mac }), BACKUP_TOKEN: TOKEN });
  const forgery = await listen(mod, forger);
  await account("attacker@example.com", 7, forgery);
  const fake = folderStore(mkdtempSync(join(tmpdir(), "uh-fake-")));
  const forged = await runBackup({ env: { ...settings, CF_API: forgery.url + "/client/v4", MEET_URL: forgery.url }, store: fake, log: () => {}, wait: 1 });
  const forgedText = await fake.read(forged.name);
  assert.throws(() => openCopy(forgedText, key), /changed, or was not made/);
  assert.equal(whole.version, 1);
  // Never against a live one without the address typed again.
  await assert.rejects(
    main(["restore", file("good2.uhb", copyText), "--key", keyFile, "--into", "https://uh-meet.example.workers.dev", "--confirm", "yes"], () => {}),
    /not confirmed/,
  );
  forgery.close();
  server.close();
}
console.log("  refused with nothing written: not empty, another key, cut, changed bytes, another format, forged, unconfirmed");

// --- two copies at once: the one that was cut into fails instead of keeping half a copy -----------------------
{
  const first_ = "1".repeat(32);
  const owners = source.ACCOUNT.listed().filter((o) => o.hasStoredData).slice(0, 2).map((o) => ["account", o.id]);
  await post("/v1/backup/copy", { step: "index", run: first_, n: 0, objects: owners }, TOKEN);
  await post("/v1/backup/copy", { step: "dump", run: first_, n: 0, objects: owners }, TOKEN);
  await post("/v1/backup/copy", { step: "index", run: "2".repeat(32), n: 0, objects: owners }, TOKEN);
  assert.equal((await post("/v1/backup/copy", { step: "seal", run: first_ }, TOKEN)).status, 409);
}

// --- failed, empty and suddenly smaller copies; old ones ------------------------------------------------------
// (the one whose PC is the group's server goes last: with others in the group his account is not deleted, group.js)
assert.equal((await post("/v1/account/delete", { authKey: password(8) }, admin)).status, 200);
assert.equal((await post("/v1/account/delete", { authKey: password(3) }, pilot)).status, 200);
assert.equal((await post("/v1/account/delete", { authKey: password(1) }, owner)).status, 200);
await assert.rejects(backup(noon + DAY), /much SMALLER/);
let kept = await store.list();
assert.deepEqual(kept.map((c) => c.good).sort(), [false, true, true], "the good ones stay, the small one is «suspect»");
await backup(noon + 2 * DAY, { ACCEPT_SMALLER: "true" });
await assert.rejects(backup(noon + 3 * DAY, { KEY_PRINT: "0".repeat(16) }), /not yours/);
await assert.rejects(backup(noon + 3 * DAY, { BACKUP_TOKEN: "y".repeat(64) }), /answered 403/);
source.BACKUP_TOKEN = "";
await assert.rejects(backup(noon + 3 * DAY), /OFF at the worker/);
source.BACKUP_TOKEN = TOKEN;
{
  const nothing = database(mod, { BACKUP_KEY: workerKey(key), BACKUP_TOKEN: TOKEN });
  const server = await listen(mod, nothing);
  await post("/v1/account/salt", { email: "x@example.com" }, undefined, server); // only counters and a made-up salt
  const held = (await store.list()).length;
  await assert.rejects(backup(noon + 4 * DAY, { CF_API: server.url + "/client/v4", MEET_URL: server.url }), /EMPTY|wrong account/);
  assert.equal((await store.list()).length, held, "an empty copy is not kept");
  server.close();
}
assert.deepEqual(smaller({ counts: { accounts: 10 }, bytes: 100 }, { counts: { accounts: 9 }, bytes: 90 }), []);
assert.deepEqual(smaller({ counts: { accounts: 10 }, bytes: 100 }, { counts: { accounts: 6 }, bytes: 90 }), ["accounts 10 → 6"]);
assert.deepEqual(smaller({ counts: {}, bytes: 90000 }, { counts: {}, bytes: 900 }), ["size 90000 → 900"]);
{
  const daily = [...Array(100).keys()].map((i) => ({ name: "d" + i, at: noon - i * DAY, good: true }));
  const gone = new Set(removable(daily, noon));
  const left = daily.filter((c) => !gone.has(c));
  assert.ok(left.length >= 14 + 5 && left.length <= 14 + 7, "14 daily and the older weeks: " + left.length);
  assert.ok(left.every((c) => noon - c.at < 56 * DAY), "nothing older than 8 weeks while copies keep coming");
  const stopped = daily.map((c) => ({ ...c, at: c.at - 200 * DAY }));
  assert.equal(stopped.length - removable(stopped, noon).length, 1, "copies stopped long ago: the newest good one stays");
  const onlyBad = [{ at: noon - 300 * DAY, good: true }, { at: noon - DAY, good: false }, { at: noon - 20 * DAY, good: false }];
  assert.deepEqual(removable(onlyBad, noon), [onlyBad[2]], "a suspect one lives 14 days and never pushes out a good one");
}
{
  // The releases of the private repository, with a stand-in for `gh`.
  const releases = new Map();
  let hidden = false;
  const gh = (args) => {
    if (args[0] === "api" && args[1] === "repos/o/r") return JSON.stringify({ private: hidden });
    if (args[0] === "api") return JSON.stringify([...releases].map(([tag, r]) => ({ tag_name: tag, body: r.body, draft: false })));
    const [, action, tag] = args;
    if (action === "create") releases.set(tag, { text: readFileSync(args[3], "utf8"), body: args.at(-1) });
    if (action === "download") writeFileSync(join(args.at(-1), "copy.uhb"), releases.get(tag).text);
    if (action === "delete") releases.delete(tag);
    return "";
  };
  const cloud = releaseStore("o/r", gh);
  await assert.rejects(cloud.list(), /not private/, "never into a public repository");
  hidden = true;
  await runBackup({ env: settings, store: cloud, now: noon - 90 * DAY, log: () => {}, wait: 1 });
  const newest = await runBackup({ env: settings, store: cloud, now: noon, log: () => {}, wait: 1 });
  assert.deepEqual([...releases.keys()], [newest.name], "the old release is removed");
}

// --- the daily watch ------------------------------------------------------------------------------------------
{
  const told = () => letters.filter((l) => /копі/.test(l.subject)).length;
  const monday = Date.parse("2026-12-28T05:43:00Z");
  const off = database(mod, { ...mail });
  const realNow = Date.now;
  const run = async (env, at, cron = "43 5 * * *") => {
    Date.now = () => at;
    const RealDate = Date;
    globalThis.Date = class extends RealDate {
      constructor(...args) {
        super(...(args.length ? args : [at]));
      }
      static now() {
        return at;
      }
    };
    try {
      await mod.default.scheduled({ cron }, env);
    } finally {
      globalThis.Date = RealDate;
      Date.now = realNow;
    }
  };
  await run(off, monday + DAY);
  assert.equal(told(), 0, "off is said on Mondays only");
  await run(off, monday);
  assert.equal(told(), 1);
  assert.equal(letters.at(-1).to[0].email, DEVELOPER);
  const on = database(mod, { ...mail, BACKUP_KEY: workerKey(key), BACKUP_TOKEN: TOKEN });
  await run(on, monday);
  await run(on, monday + 2 * DAY);
  assert.equal(told(), 1, "nothing to say yet");
  await run(on, monday + 4 * DAY);
  assert.equal(told(), 2, "no copy for 3 days");
}

// --- the owner's one command ----------------------------------------------------------------------------------
{
  const commands = [];
  const secrets = [];
  const work = mkdtempSync(join(tmpdir(), "uh-setup-"));
  const keyFile = join(work, "key", "uh.json");
  let exists = false;
  const tools = {
    log: () => {},
    checkToken: async () => {},
    ask: async (_question, hidden) => (hidden ? "cloudflare-token-secret" : "f".repeat(32)),
    run: (command, args, options = {}) => {
      commands.push([command, ...args].join(" "));
      if (options.input) secrets.push(options.input);
      if (args[0] === "variable" && args[1] === "get") return "https://uh-meet.example.workers.dev\n";
      if (args[0] === "repo" && args[1] === "view") {
        if (!exists) throw new Error("no such repository");
        return '{"isPrivate":true}';
      }
      if (args[0] === "repo" && args[1] === "create") exists = true;
      if (args[0] === "repo" && args[1] === "clone") return "";
      return command === "git" && args[0] === "status" ? " M backup.mjs" : "";
    },
  };
  await setup(tools, { keyFile, work, repo: "o/copies" });
  const written = JSON.parse(readFileSync(keyFile, "utf8"));
  const all = commands.join("\n");
  for (const secret of ["cloudflare-token-secret", written.mac, "PRIVATE KEY"]) assert.ok(!all.includes(secret), "no secret on a command line");
  assert.ok(secrets.every((s) => !s.includes("PRIVATE KEY")), "the private key goes nowhere");
  for (const made_ of ["repo create o/copies --private", "secret set CLOUDFLARE_API_TOKEN", "secret set BACKUP_TOKEN", "secret put BACKUP_KEY", "secret put BACKUP_TOKEN", "workflow run backup.yml"])
    assert.ok(all.includes(made_), made_);
  await assert.rejects(setup(tools, { keyFile, repo: SOURCE }), /public/);
}

// --- nothing new is left out ----------------------------------------------------------------------------------
const config = readFileSync(new URL("./wrangler.toml", import.meta.url), "utf8");
const classes = [...config.matchAll(/^class_name = "(\w+)"/gm)].map((m) => m[1]).filter((c) => c !== "Backup");
assert.deepEqual(classes.sort(), ["Account", "Groups", "Licences", "Where"], "a new Durable Object class must be copied: backup.js KINDS");
assert.ok(config.includes('"43 5 * * *"'), "the daily watch's time is the one worker.js waits for");

here.close();
there.close();
console.log("backup worker: ok");
