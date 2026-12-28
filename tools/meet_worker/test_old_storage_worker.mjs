// What the Worker of station 2.1.53 left in the cloud is read by this one (python tools/test_meet_worker.py and CI):
// storage_2_1_53.json was written by that Worker's own routes, with made-up data. Nobody signs in again, no key goes
// away, every PC names itself in its group; only an account (the owner's or a member's) one of whose PCs was taken out
// before the update types its password.
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import { database, loadWorker } from "./load_worker.mjs";

const kept = JSON.parse(readFileSync(new URL("./storage_2_1_53.json", import.meta.url), "utf8"));
const mod = await loadWorker();
globalThis.fetch = async () => assert.fail("nothing outside is asked");
const later = kept.at + 3600 * 1000; // an hour after the last typed password
Date.now = () => later;
const env = database(mod, { BREVO_API_KEY: "k", MAIL_FROM: "from@example.com" });
const stored = (space, name) => env[space].get(name).ctx.storage;
for (const [space, name, data] of kept.objects) for (const [key, value] of Object.entries(data)) await stored(space, name).put(key, value);

async function call(method, path, token, body, pc) {
  const headers = { "cf-connecting-ip": "1.1.1.1", "x-uh-api": "3", authorization: "Bearer " + token, ...(pc ? { "x-uh-station": pc } : {}) };
  const response = await mod.default.fetch(new Request("https://m" + path, { method, headers, body: body && JSON.stringify(body) }), env);
  return { status: response.status, ...(await response.json()) };
}
const sha = (text) => createHash("sha256").update(text).digest("hex");
const wg = (n) => Buffer.alloc(32, n).toString("base64");
const node = (n) => sha(wg(n)).slice(0, 10); // group.js nodeOf
const secret = (n) => "secret-of-station-" + String(n).padStart(4, "0");
const pcOf = (n) => node(n) + "." + secret(n);
const box = (n, key) => sha("uh-meet-hub-2\n" + secret(n) + "\n" + wg(key)).slice(0, 32); // box.js idFor
const ssh = (n) => "ssh-ed25519 " + Buffer.alloc(51, n).toString("base64");
const { owner, pilot } = kept.sessions;

// The sessions and the settings are as they were.
const data = await call("GET", "/v1/data", owner);
assert.equal(data.status, 200, data.error);
assert.equal(data.data.items["device:cam-one"].v.name, "Камера один");
assert.equal((await call("GET", "/v1/group/mine", owner)).groups.length, 3);

const read = (gid, token, n) => call("GET", "/v1/group/" + gid, token, undefined, pcOf(n));
// The group's server PC (its hub has a key of its own, five higher in the file) and a member's PC name themselves.
const hub = (gid, n, token = owner) =>
  call("POST", `/v1/group/${gid}/hub`, token, { node: node(n), key: wg(n + 5), endpoints: ["1.2.3.4:51847"], v: "2.1.54", ssh: ssh(n), meet: box(n, n + 5) }, pcOf(n));
const station = (gid, token, n) =>
  call("POST", `/v1/group/${gid}/station`, token, { node: node(n), wgKey: wg(n), name: "ПК " + n, v: "2.1.54", ssh: ssh(n), meet: box(n, n) }, pcOf(n));

async function typed(email, n) {
  const signed = await call("POST", "/v1/account/login", "", { email, authKey: String(n).repeat(64) });
  assert.equal(signed.status, 200, signed.error);
  return signed.session;
}

for (const [name, first, tookOut] of [["Альфа", 10, ""], ["Бета", 20, "owner"], ["Гама", 30, "pilot"]]) {
  const gid = kept.groups[name];
  // A station of 2.1.53 itself: nothing of the group, and the word it must be updated for.
  const before = await call("GET", "/v1/group/" + gid, owner);
  assert.deepEqual([before.status, before.error], [403, "update"], name);
  assert.equal((await read(gid, pilot, first + 2)).state, "new", name);
  const member = await station(gid, pilot, first + 2);
  if (tookOut === "pilot") {
    assert.deepEqual([member.status, member.error], [403, "password"], name);
    const again = await station(gid, await typed("pilot@example.com", 2), first + 2);
    assert.equal(again.status, 200, name + ": " + again.error);
  } else assert.equal(member.status, 200, name + ": " + member.error);
  const server = await hub(gid, first);
  const second = await station(gid, owner, first + 1);
  if (tookOut === "owner") {
    assert.deepEqual([server.status, server.error, second.status, second.error], [403, "password", 403, "password"], name);
    // … the password typed once on each PC, and both are in.
    for (const say of [(session) => hub(gid, first, session), (session) => station(gid, session, first + 1)]) {
      const done = await say(await typed("owner@example.com", 1));
      assert.equal(done.status, 200, name + ": " + done.error);
    }
  } else {
    assert.deepEqual([server.status, second.status], [200, 200], [name, server.error, second.error].join(" "));
    assert.equal((await read(gid, owner, first)).status, 200);
    assert.equal((await read(gid, owner, first + 1)).status, 200);
  }
  const seen = await read(gid, pilot, first + 2);
  assert.equal(seen.status, 200, name + ": " + seen.error);
  assert.equal(seen.group.members.length, 2, name);
  assert.equal(seen.group.cameras.length, 1, name);
  assert.equal(seen.group.hub.key, wg(first + 5), name);
}

// No field and no entry of a list the 2.1.53 Worker needs has gone: the way back (README_UA.md «Повернутися на попередній довідник»).
const paths = (value, at = "") =>
  value && typeof value === "object" ? Object.entries(value).flatMap(([k, v]) => [at + "/" + k, ...paths(v, at + "/" + k)]) : [];
for (const [space, name, was] of kept.objects) {
  const now = Object.fromEntries(await stored(space, name).list());
  const has = new Set(paths(now));
  assert.deepEqual(paths(was).filter((p) => !has.has(p)), [], space + " " + name);
}
console.log("old storage worker: ok");
