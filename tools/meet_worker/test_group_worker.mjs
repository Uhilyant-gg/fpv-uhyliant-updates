// Checks of group.js without Cloudflare (python tools/test_meet_worker.py and CI run this when Node is there).
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { loadWorker, namespace } from "./load_worker.mjs";

const mod = await loadWorker();
const letters = [];
globalThis.fetch = async (_url, init) => {
  letters.push(JSON.parse(init.body));
  return new Response("{}", { status: 201 });
};

const env = {
  ACCOUNT: namespace(mod.Account),
  GROUPS: namespace(mod.Groups),
  BREVO_API_KEY: "k",
  MAIL_FROM: "from@example.com",
};
let caller = "1.1.1.1";
async function call(method, path, body, token) {
  const headers = { "cf-connecting-ip": caller, "x-uh-api": "2", ...(token ? { authorization: "Bearer " + token } : {}) };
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
  const made = await post("/v1/account/register", { email, code, salt: String(n).repeat(32), authKey: String(n).repeat(64) });
  assert.equal(made.status, 200);
  return made.session;
}
const idOf = (session) => session.split(".")[0];
const camera = (name) => createHash("sha256").update("uh-device\n" + name).digest("hex");
const key = (n) => Buffer.alloc(32, n).toString("base64");
const node = (n) => String(n).repeat(10).slice(0, 10);
const group = async (id, token) => (await get("/v1/group/" + id, token)).group;

const owner = await account("owner@example.com", 1);
const admin = await account("admin@example.com", 2);
const pilot = await account("pilot@example.com", 3);
const stranger = await account("stranger@example.com", 4);

// No session: nothing.
assert.equal((await get("/v1/group/mine")).status, 401);
assert.equal((await get("/v1/group/mine", "0".repeat(32) + "." + "0".repeat(64))).status, 401);

// The owner makes a group: he is its owner, the code is «UH-XXXX-XXXX-XXXX».
const made = await post("/v1/group/create", { name: "Альфа", callsign: "Сокіл" }, owner);
assert.equal(made.status, 200);
const gid = made.id;
assert.match(gid, /^[0-9a-f]{32}$/);
assert.match(made.code, /^UH-[2-9A-HJ-NP-Z]{4}-[2-9A-HJ-NP-Z]{4}-[2-9A-HJ-NP-Z]{4}$/);
let g = await group(gid, owner);
assert.equal(g.name, "Альфа");
assert.equal(g.role, "owner");
assert.equal(g.members.length, 1);
assert.equal(g.code, made.code);
assert.deepEqual((await get("/v1/group/mine", owner)).groups, [{ id: gid, name: "Альфа", role: "owner" }]);

// The hub (the owner's PC) publishes itself.
assert.equal((await post(`/v1/group/${gid}/hub`, { node: node(9), key: key(9), endpoints: ["1.2.3.4:51847"] }, owner)).status, 200);
assert.equal((await group(gid, owner)).hub.key, key(9));

// A stranger sees nothing of the group, by id or by a wrong code.
assert.equal((await get("/v1/group/" + gid, stranger)).status, 404);
assert.equal((await post(`/v1/group/${gid}/leave`, {}, stranger)).status, 404);
assert.equal((await post("/v1/group/join", { code: "UH-2222-2222-2222" }, stranger)).status, 403);
assert.equal((await post("/v1/group/join", { code: "nonsense" }, stranger)).status, 403);

// A pilot asks with the code (any case, spaces, no «UH-»), with his station; it waits for approval.
const loose = made.code.slice(3).toLowerCase().replace(/-/g, " ");
let asked = await post("/v1/group/join", { code: loose, callsign: "Грім", station: { node: node(3), wgKey: key(3), name: "Ноут" } }, pilot);
assert.equal(asked.status, 200);
assert.equal(asked.id, gid);
assert.equal(asked.state, "pending");
assert.equal(asked.name, "Альфа");
assert.equal((await post("/v1/group/join", { code: made.code, callsign: "Грім" }, pilot)).status, 200); // asked again: one request
const waiting = await get("/v1/group/" + gid, pilot);
assert.equal(waiting.status, 404); // not a member yet: only where the request stands
assert.equal(waiting.state, "pending");
assert.equal(waiting.group, undefined);
assert.equal((await get("/v1/group/" + gid, stranger)).state, "none");
g = await group(gid, owner);
assert.equal(g.requests.length, 1);
assert.equal(g.requests[0].callsign, "Грім");
assert.equal(g.requests[0].station.node, node(3));
// A bad station is refused.
assert.equal((await post("/v1/group/join", { code: made.code, station: { node: "x", wgKey: "y" } }, pilot)).status, 400);

// The admin-to-be asks too; the owner approves both, then makes one an admin.
await post("/v1/group/join", { code: made.code, callsign: "Беркут", station: { node: node(2), wgKey: key(2), name: "ПК" } }, admin);
let decided = await post(`/v1/group/${gid}/decide`, { account: idOf(pilot), approve: true }, owner);
assert.equal(decided.status, 200);
assert.equal(decided.freed, undefined); // the inside bookkeeping is not answered
await post(`/v1/group/${gid}/decide`, { account: idOf(admin), approve: true }, owner);
assert.equal((await post(`/v1/group/${gid}/decide`, { account: idOf(admin), approve: true }, owner)).status, 404);
assert.equal((await post(`/v1/group/${gid}/role`, { account: idOf(admin), role: "admin" }, owner)).status, 200);
assert.equal((await post(`/v1/group/${gid}/role`, { account: idOf(admin), role: "owner" }, owner)).status, 400);
g = await group(gid, pilot);
assert.equal(g.role, "pilot");
assert.equal(g.members.length, 3);
assert.equal(g.requests.length, 0); // a pilot sees no requests, no code, no log
assert.equal(g.code, "");
assert.deepEqual(g.log, []);
assert.deepEqual((await get("/v1/group/mine", pilot)).groups, [{ id: gid, name: "Альфа", role: "pilot" }]);
const pilotStation = g.members.find((m) => m.id === idOf(pilot)).stations[0];
assert.equal(pilotStation.node, node(3));
assert.equal(pilotStation.wgAddress, "");

// The hub gives the pilot's station its address; the pilot's station reads it.
await post(`/v1/group/${gid}/hub`, { node: node(9), key: key(9), endpoints: ["1.2.3.4:51847"], addresses: { [node(3)]: "10.47.0.5" } }, owner);
g = await group(gid, pilot);
assert.equal(g.members.find((m) => m.id === idOf(pilot)).stations[0].wgAddress, "10.47.0.5");
assert.equal(g.hub.endpoints[0], "1.2.3.4:51847");
// A pilot cannot move the hub.
assert.equal((await post(`/v1/group/${gid}/hub`, { node: node(8), key: key(8) }, pilot)).status, 403);

// Nothing new since this version: no group in the answer.
const since = await get(`/v1/group/${gid}?since=${g.version}`, pilot);
assert.equal(since.group, null);
assert.equal(since.version, g.version);

// Who may do what: a pilot approves nothing, removes nobody; an admin cannot remove the owner or change roles.
await post("/v1/group/join", { code: made.code, callsign: "Чужий" }, stranger);
assert.equal((await post(`/v1/group/${gid}/decide`, { account: idOf(stranger), approve: true }, pilot)).status, 403);
assert.equal((await post(`/v1/group/${gid}/remove`, { account: idOf(admin) }, pilot)).status, 403);
assert.equal((await post(`/v1/group/${gid}/remove`, { account: idOf(owner) }, admin)).status, 403);
assert.equal((await post(`/v1/group/${gid}/role`, { account: idOf(pilot), role: "admin" }, admin)).status, 403);
assert.equal((await post(`/v1/group/${gid}/delete`, {}, admin)).status, 403);
// An admin declines the stranger and makes a new code: the old one stops working.
assert.equal((await post(`/v1/group/${gid}/decide`, { account: idOf(stranger), approve: false }, admin)).status, 200);
assert.equal((await get("/v1/group/" + gid, stranger)).state, "declined");
const fresh = await post(`/v1/group/${gid}/code`, {}, admin);
assert.equal(fresh.status, 200);
assert.notEqual(fresh.code, made.code);
assert.equal(fresh.old, undefined);
assert.equal((await post("/v1/group/join", { code: made.code }, stranger)).status, 403);
assert.equal((await post("/v1/group/join", { code: fresh.code, callsign: "Чужий" }, stranger)).status, 200);
await post(`/v1/group/${gid}/decide`, { account: idOf(stranger), approve: false }, admin);

// Cameras: a member puts his own camera into the group; nobody else can take it or put it into another group.
assert.equal((await post(`/v1/group/${gid}/camera`, { camera: camera("a"), name: "Камера А" }, pilot)).status, 200);
assert.equal((await post(`/v1/group/${gid}/camera`, { camera: camera("a"), name: "Моя" }, admin)).status, 409);
assert.equal((await post(`/v1/group/${gid}/camera`, { camera: "abc" }, pilot)).status, 400);
const other = await post("/v1/group/create", { name: "Бета", callsign: "Грім" }, pilot);
const inOther = await post(`/v1/group/${other.id}/camera`, { camera: camera("a") }, pilot);
assert.equal(inOther.status, 409);
assert.equal(inOther.error, "in group");
g = await group(gid, owner);
assert.equal(g.cameras.length, 1);
assert.equal(g.cameras[0].owner, idOf(pilot));
assert.equal(g.cameras[0].name, "Камера А");

// The same account's second PC: the code again, with the new station — no approval.
asked = await post("/v1/group/join", { code: fresh.code, station: { node: node(4), wgKey: key(4), name: "Другий ПК" } }, pilot);
assert.equal(asked.status, 200);
assert.equal(asked.state, "member");
g = await group(gid, pilot);
assert.equal(g.members.find((m) => m.id === idOf(pilot)).stations.length, 2);
// One WireGuard key is one station.
assert.equal((await post(`/v1/group/${gid}/station`, { node: node(5), wgKey: key(4), name: "x" }, pilot)).status, 409);

// «Відключити станцію» (a lost laptop): the station goes into «removed», the cameras' password changes.
const gen = g.passwordGen;
assert.equal((await post(`/v1/group/${gid}/unstation`, { node: node(4) }, admin)).status, 200);
g = await group(gid, owner);
assert.equal(g.passwordGen, gen + 1);
assert.ok(g.removed.some((r) => r.node === node(4)));

// Removing the pilot: he loses the group at once, his stations go, his camera leaves it, a new password.
assert.equal((await post(`/v1/group/${gid}/remove`, { account: idOf(pilot) }, admin)).status, 200);
assert.equal((await get("/v1/group/" + gid, pilot)).status, 404);
assert.equal((await get("/v1/group/" + gid, pilot)).state, "removed");
assert.deepEqual((await get("/v1/group/mine", pilot)).groups, [{ id: other.id, name: "Бета", role: "owner" }]);
g = await group(gid, owner);
assert.equal(g.passwordGen, gen + 2);
assert.ok(g.removed.some((r) => r.node === node(3)));
assert.equal(g.cameras.length, 0);
// His camera is free for another of HIS groups now, still not for anyone else.
assert.equal((await post(`/v1/group/${other.id}/camera`, { camera: camera("a") }, pilot)).status, 200);
assert.equal((await post(`/v1/group/${gid}/camera`, { camera: camera("a") }, owner)).status, 409);

// The owner hands the group over to the admin (he becomes an admin); the old owner may then leave.
assert.equal((await post(`/v1/group/${gid}/leave`, {}, owner)).status, 409);
assert.equal((await post(`/v1/group/${gid}/owner`, { account: idOf(admin) }, owner)).status, 200);
g = await group(gid, owner);
assert.equal(g.role, "admin");
assert.equal(g.members.find((m) => m.id === idOf(admin)).role, "owner");
assert.ok(g.log.some((l) => l.what === "owner"));
assert.equal((await post(`/v1/group/${gid}/leave`, {}, owner)).status, 200);
assert.equal((await get("/v1/group/" + gid, owner)).status, 404);

// The reserved service address («свій сервер»): only https, only the owner.
assert.equal((await post(`/v1/group/${gid}/service`, { url: "http://x.example" }, admin)).status, 400);
assert.equal((await post(`/v1/group/${gid}/service`, { url: "https://groups.example.com" }, admin)).status, 200);
assert.equal((await group(gid, admin)).service, "https://groups.example.com");

// Deleting the group: its code stops working, its members lose it.
await post(`/v1/group/${gid}/camera`, { camera: camera("b") }, admin);
assert.equal((await post(`/v1/group/${gid}/delete`, {}, admin)).status, 200);
assert.equal((await get("/v1/group/" + gid, admin)).status, 404);
assert.deepEqual((await get("/v1/group/mine", admin)).groups, []);
assert.equal((await post("/v1/group/join", { code: fresh.code }, stranger)).status, 403);
// The camera of the deleted group may join another group of its owner.
const third = await post("/v1/group/create", { name: "Гамма" }, admin);
assert.equal((await post(`/v1/group/${third.id}/camera`, { camera: camera("b") }, admin)).status, 200);

// Deleting an account: the password once more; its group goes to the next member, its cameras are free.
await post("/v1/group/join", { code: third.code, callsign: "Сокіл" }, owner);
await post(`/v1/group/${third.id}/decide`, { account: idOf(owner), approve: true }, admin);
assert.equal((await post("/v1/account/delete", { authKey: "9".repeat(64) }, admin)).status, 403);
assert.equal((await post("/v1/account/delete", { authKey: "2".repeat(64) })).status, 401);
assert.equal((await post("/v1/account/delete", { authKey: "2".repeat(64) }, admin)).status, 200);
assert.equal((await get("/v1/group/mine", admin)).status, 401); // the session is gone with the account
g = await group(third.id, owner);
assert.equal(g.role, "owner");
assert.equal(g.members.length, 1);
assert.equal(g.cameras.length, 0);
assert.equal((await post(`/v1/group/${third.id}/camera`, { camera: camera("b") }, owner)).status, 200); // free again
// The e-mail may make a new account.
await post("/v1/account/signup", { email: "admin@example.com" });
assert.equal(letters.at(-1).to[0].email, "admin@example.com");

// The last member deletes his account: the group goes with it.
assert.equal((await post("/v1/account/delete", { authKey: "3".repeat(64) }, pilot)).status, 200);
caller = "2.2.2.2";
assert.equal((await post(`/v1/group/${other.id}/camera`, { camera: camera("a") }, owner)).status, 404);

console.log("group worker: ok");
