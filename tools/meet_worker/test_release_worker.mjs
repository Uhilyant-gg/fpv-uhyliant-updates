// A camera's one id in groups (chip serial / MACs) and «Повернути стандартну прошивку» freeing it (group.js release).
// Without Cloudflare (python tools/test_meet_worker.py and CI run this when Node is there).
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { loadWorker, namespace } from "./load_worker.mjs";

const mod = await loadWorker();
const letters = [];
globalThis.fetch = async (_url, init) => {
  letters.push(JSON.parse(init.body));
  return new Response("{}", { status: 201 });
};
const env = { ACCOUNT: namespace(mod.Account), GROUPS: namespace(mod.Groups), BREVO_API_KEY: "k", MAIL_FROM: "f@example.com" };
let caller = 1;
async function call(method, path, body, token) {
  caller += 1;
  const headers = { "cf-connecting-ip": "10.1.0." + caller, "x-uh-api": "3", "x-uh-station": "0000000000." + "x".repeat(24), ...(token ? { authorization: "Bearer " + token } : {}) };
  const response = await mod.default.fetch(
    new Request("https://m" + path, { method, headers, body: body === undefined ? undefined : JSON.stringify(body) }),
    env,
  );
  return { status: response.status, ...(await response.json()) };
}
const post = (path, body, token) => call("POST", path, body ?? {}, token);
const get = (path, token) => call("GET", path, undefined, token);
async function account(email, n) {
  await post("/v1/account/signup", { email });
  const code = letters.at(-1).textContent.match(/: ([2-9A-Z]{8})\n/)[1];
  return (await post("/v1/account/register", { email, code, salt: String(n).repeat(32), authKey: String(n).repeat(64) })).session;
}
// licences.py device_hash of «mac:…» / «chip:…» keys.
const key = (text) => createHash("sha256").update("uh-device\n" + text).digest("hex");
const mac = key("mac:aa:bb:cc:dd:ee:ff");
const chip = key("chip:0123456789abcdef");
const idOf = (s) => s.split(".")[0];

const owner = await account("owner@example.com", 1);
const pilot = await account("pilot@example.com", 2);
const other = await account("other@example.com", 3);
const g = await post("/v1/group/create", { name: "Альфа" }, owner);
await post("/v1/group/join", { code: g.code }, pilot);
await post(`/v1/group/${g.id}/decide`, { account: idOf(pilot), approve: true }, owner);
const cameras = async () => (await env.GROUPS.get(env.GROUPS.idFromName("g:" + g.id)).read(idOf(owner), -1)).body.group.cameras;

// First seen by its MAC (an older station), later by its chip serial with the MAC: one camera, one id.
assert.equal((await post(`/v1/group/${g.id}/camera`, { camera: mac, name: "Ніс" }, pilot)).status, 200);
const twice = await post(`/v1/group/${g.id}/camera`, { camera: chip, aliases: [mac], name: "Ніс" }, pilot);
assert.deepEqual([twice.status, twice.id], [200, mac], "the station is told the id the group's list knows it by");
let list = await cameras();
assert.equal(list.length, 1);
assert.equal(list[0].id, mac, "the id it was first seen by stays");
// Another PC that knows only the chip: still that camera, and still the pilot's.
assert.equal((await post(`/v1/group/${g.id}/camera`, { camera: chip, name: "Ніс" }, pilot)).status, 200);
assert.equal((await cameras()).length, 1);
const byChip = await post(`/v1/group/${g.id}/camera`, { camera: chip }, owner);
assert.deepEqual([byChip.status, byChip.error], [409, "owned"], "by its chip it is the pilot's too");

// Only its own account frees it: not the group's owner, not another account.
const refused = await post("/v1/group/release", { cameras: [chip] }, owner);
assert.deepEqual([refused.status, refused.error], [403, "owned"]);
assert.equal((await post("/v1/group/release", { cameras: [mac] }, other)).status, 403);
assert.equal((await cameras()).length, 1, "nothing changed");
assert.equal((await post("/v1/group/release", { cameras: ["x"] }, pilot)).status, 400);

// The pilot restores the stock firmware: the camera leaves the group (a new version, the log says so) and is nobody's.
const before = (await env.GROUPS.get(env.GROUPS.idFromName("g:" + g.id)).read(idOf(owner), -1)).body.group.version;
const released = await post("/v1/group/release", { cameras: [chip] }, pilot);
assert.deepEqual([released.status, released.released], [200, true]);
const after = (await env.GROUPS.get(env.GROUPS.idFromName("g:" + g.id)).read(idOf(owner), -1)).body.group;
assert.equal(after.cameras.length, 0);
assert.ok(after.version > before);
assert.ok(after.log.some((l) => l.what === "uncamera"));
// A repeat is harmless.
const again = await post("/v1/group/release", { cameras: [chip, mac] }, pilot);
assert.deepEqual([again.status, again.released], [200, false]);
// Sold: a new owner takes it by either key, into his own group.
const h = await post("/v1/group/create", { name: "Бета" }, other);
assert.equal((await post(`/v1/group/${h.id}/camera`, { camera: mac, aliases: [chip] }, other)).status, 200);
assert.equal((await post(`/v1/group/${g.id}/camera`, { camera: chip }, pilot)).error, "owned", "now it is the new owner's");

// A camera out of any group is released too (its record goes).
assert.equal((await post(`/v1/group/${h.id}/uncamera`, { camera: mac }, other)).status, 200);
assert.equal((await post("/v1/group/release", { cameras: [mac] }, other)).released, true);
assert.equal((await post(`/v1/group/${g.id}/camera`, { camera: chip }, pilot)).status, 200, "free for anyone");

// A full group (100 cameras) refuses one more: the camera is in no group then, so another group of its owner takes it.
for (let n = 0; n < 100; n += 1) assert.equal((await post(`/v1/group/${h.id}/camera`, { camera: key("n" + n), name: "К" }, other)).status, 200);
const extra = { camera: key("extra"), name: "Зайва" };
const full = await post(`/v1/group/${h.id}/camera`, extra, other);
assert.deepEqual([full.status, full.error, full.id], [409, "full", undefined]);
const k = await post("/v1/group/create", { name: "Гамма" }, other);
assert.equal((await post(`/v1/group/${k.id}/camera`, extra, other)).status, 200, "not stuck in the group that refused it");
assert.equal((await post(`/v1/group/${h.id}/camera`, { camera: key("n0"), name: "Нова назва" }, other)).status, 200, "one already in is renamed");

// The group refuses for now (too many changes in an hour): nothing is forgotten, and the same request later frees it.
const stored = (name) => env.GROUPS.get(env.GROUPS.idFromName(name)).ctx.storage;
const roomK = env.GROUPS.get(env.GROUPS.idFromName("g:" + k.id));
const written = roomK.written;
roomK.written = () => 1e9;
const busy = await post("/v1/group/release", { cameras: [extra.camera] }, other);
assert.deepEqual([busy.status, busy.error], [429, "too many"]);
assert.equal((await stored("c:" + extra.camera).get("c")).group, k.id, "its record stays with the group that lists it");
roomK.written = written;
assert.equal((await post("/v1/group/release", { cameras: [extra.camera] }, other)).released, true);
assert.equal(await stored("c:" + extra.camera).get("c"), undefined);
// A record of a camera the group does not hold any more: nothing to wait for, it is freed.
assert.equal((await post(`/v1/group/${k.id}/camera`, extra, other)).status, 200);
const rawK = await stored("g:" + k.id).get("g");
delete rawK.cameras[extra.camera];
await stored("g:" + k.id).put("g", rawK);
assert.equal((await post("/v1/group/release", { cameras: [extra.camera] }, other)).released, true);

// A new group is never lost from its account's list, also when the list is read while the group is being made.
const Room = mod.Groups.prototype;
const make = Room.make;
Room.make = async function (...args) {
  await get("/v1/group/mine", pilot);
  const made = await make.apply(this, args);
  await get("/v1/group/mine", pilot);
  return made;
};
const fresh = await post("/v1/group/create", { name: "Дельта" }, pilot);
Room.make = make;
assert.ok((await get("/v1/group/mine", pilot)).groups.some((x) => x.id === fresh.id));
// The list got full while the group was made: refused, and the group is not left behind.
const add = Room.add;
Room.add = async () => false;
assert.deepEqual([(await post("/v1/group/create", { name: "Зайва" }, pilot)).error], ["full"]);
Room.add = add;
assert.ok(!(await get("/v1/group/mine", pilot)).groups.some((x) => x.name === "Зайва"));

console.log("release worker: ok");
