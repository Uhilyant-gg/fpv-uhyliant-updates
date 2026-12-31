// Checks of group.js without Cloudflare (python tools/test_meet_worker.py and CI run this when Node is there).
import assert from "node:assert/strict";
import { address } from "./address.js";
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
// pc: which PC of the account calls, «<node>.<its mailbox secret>» (a station that knows the direct tunnels)
// a header that names no station of any group: a PC on a version with the tunnels that has said nothing yet
const NOBODY = "0000000000." + "x".repeat(24);
// pc null: no header at all (a station from before the tunnels)
async function call(method, path, body, token, pc) {
  // (the group's server names its own place when it speaks of itself, as a station does)
  if (pc === undefined && path.endsWith("/hub") && body && body.node) pc = body.node + "." + "x".repeat(24);
  const headers = { "cf-connecting-ip": caller, "x-uh-api": "3", ...(token ? { authorization: "Bearer " + token } : {}), ...(pc === null ? {} : { "x-uh-station": pc || NOBODY }) };
  const response = await mod.default.fetch(
    new Request("https://m" + path, { method, headers, body: body === undefined ? undefined : JSON.stringify(body) }),
    env,
  );
  return { status: response.status, ...(await response.json()) };
}
const post = (path, body, token, pc) => call("POST", path, body ?? {}, token, pc);
const get = (path, token, pc) => call("GET", path, undefined, token, pc);
async function account(email, n) {
  await post("/v1/account/signup", { email });
  const code = letters.at(-1).textContent.match(/: ([2-9A-Z]{8})\n/)[1];
  const made = await post("/v1/account/register", { email, code, salt: String(n).repeat(32), authKey: String(n).repeat(64) });
  assert.equal(made.status, 200);
  creds.set(made.session, { email, authKey: String(n).repeat(64) });
  return made.session;
}
// «the account's password was just typed on that PC»: a session of the same account that is young now. What only the
// owner may do needs it from a PC that proves no station of the group (group.js `trusted`).
const creds = new Map();
const young = new Map();
async function justTyped(token) {
  const had = young.get(token);
  if (had && Date.now() - had.at < 500 * 1000) return had.session;
  const session = (await post("/v1/account/login", creds.get(token))).session;
  assert.ok(session);
  creds.set(session, creds.get(token));
  young.set(token, { session, at: Date.now() });
  return session;
}
const idOf = (session) => session.split(".")[0];
const camera = (name) => createHash("sha256").update("uh-device\n" + name).digest("hex");
const key = (n) => Buffer.alloc(32, n).toString("base64");
const node = (n) => createHash("sha256").update(key(n)).digest("hex").slice(0, 10); // group_server.wg_node
// what the account sees of the group (the Worker's own read: the same view, no station asked for) and, `overApi`, what a
// PC is told over the API
const group = async (id, token) => (await env.GROUPS.get(env.GROUPS.idFromName("g:" + id)).read(idOf(token), -1)).body.group;
const overApi = async (id, token, pc) => (await get("/v1/group/" + id, token, pc)).group;
const sha = (text) => createHash("sha256").update(text).digest("hex");
const secret = (n) => "secret-of-station-" + String(n).padStart(4, "0");
const box = (n) => sha("uh-meet-hub-2\n" + secret(n) + "\n" + key(n)).slice(0, 32); // box.js idFor
const pcOf = (n) => node(n) + "." + secret(n);
const ssh = (n) => "ssh-ed25519 " + Buffer.alloc(51, n).toString("base64");
const told = (n, name = "ПК") => ({ node: node(n), wgKey: key(n), name, v: "2.1.50", ssh: ssh(n), meet: box(n) });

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
assert.deepEqual((await get("/v1/group/mine", owner)).groups, [{ id: gid, name: "Альфа", role: "owner", cameras: [] }]);

// The hub (the owner's PC) publishes itself.
assert.equal((await post(`/v1/group/${gid}/hub`, { node: node(97), key: key(9), endpoints: ["1.2.3.4:51847"] }, owner)).status, 200);
assert.equal((await group(gid, owner)).hub.key, key(9));

// A stranger sees nothing of the group, by id or by a wrong code.
assert.equal((await get("/v1/group/" + gid, stranger)).status, 404);
assert.equal((await post(`/v1/group/${gid}/leave`, {}, stranger)).status, 404);
assert.equal((await post("/v1/group/join", { code: "UH-2222-2222-2222" }, stranger)).status, 403);
assert.equal((await post("/v1/group/join", { code: "nonsense" }, stranger)).status, 403);

// A code whose own first letters are «UH» (one in 1024) is read without the prefix too.
const { normCode } = await loadWorker("group");
for (const typed of ["UH-UH23-4567-89AB", "uh23 4567 89ab", "UHUH23456789AB"]) assert.equal(normCode(typed), "UH-UH23-4567-89AB");
assert.equal(normCode("UH-ABCD-EFGH-JK"), "UH-UHAB-CDEF-GHJK"); // two signs short: twelve signs, and no such group
assert.equal(normCode("UH-ABCD-EFGH-JKL"), "");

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

// A second member asks too; the owner approves both. There are no roles to give (owner 2026-12-23).
await post("/v1/group/join", { code: made.code, callsign: "Беркут", station: { node: node(2), wgKey: key(2), name: "ПК" } }, admin);
let decided = await post(`/v1/group/${gid}/decide`, { account: idOf(pilot), approve: true }, owner);
assert.equal(decided.status, 200);
assert.equal(decided.freed, undefined); // the inside bookkeeping is not answered
await post(`/v1/group/${gid}/decide`, { account: idOf(admin), approve: true }, owner);
assert.equal((await post(`/v1/group/${gid}/decide`, { account: idOf(admin), approve: true }, owner)).status, 404);
for (const role of ["admin", "pilot", "owner"]) {
  const refused = await post(`/v1/group/${gid}/role`, { account: idOf(admin), role }, owner);
  assert.equal(refused.status, 403);
  assert.equal(refused.error, "role");
}
assert.ok((await group(gid, owner)).members.every((m) => m.role === (m.id === idOf(owner) ? "owner" : "pilot")));
g = await group(gid, pilot);
assert.equal(g.role, "pilot");
assert.equal(g.members.length, 3);
assert.equal(g.requests.length, 0); // a pilot sees no requests, no code, no log
assert.equal(g.code, "");
assert.deepEqual(g.log, []);
assert.deepEqual((await get("/v1/group/mine", pilot)).groups, [{ id: gid, name: "Альфа", role: "pilot", cameras: [] }]);
const pilotStation = g.members.find((m) => m.id === idOf(pilot)).stations[0];
assert.equal(pilotStation.node, node(3));
assert.equal(pilotStation.wgAddress, "");

// The hub gives the pilot's station its address; the pilot's station reads it.
await post(`/v1/group/${gid}/hub`, { node: node(97), key: key(9), endpoints: ["1.2.3.4:51847"], addresses: { [node(3)]: "10.47.0.5" } }, owner);
g = await group(gid, pilot);
assert.equal(g.members.find((m) => m.id === idOf(pilot)).stations[0].wgAddress, "10.47.0.5");
assert.equal(g.hub.endpoints[0], "1.2.3.4:51847");
// A pilot cannot move the hub.
assert.equal((await post(`/v1/group/${gid}/hub`, { node: node(8), key: key(8) }, pilot)).status, 403);

// Nothing new since this version: no group in the answer.
assert.equal((await post(`/v1/group/${gid}/station`, told(3), pilot, pcOf(3))).status, 200);
g = await group(gid, pilot);
const since = await get(`/v1/group/${gid}?since=${g.version}`, pilot, pcOf(3));
assert.equal(since.group, null);
assert.equal(since.version, g.version);

// Who may do what: who is in the group is the owner's alone. A member approves nothing, removes nobody, makes no code.
// Also a member whose stored role is still «admin» (a group made before): he is a member like any other.
const kept = env.GROUPS.get("g:" + gid);
const raw = await kept.ctx.storage.get("g");
raw.members[idOf(admin)].role = "admin";
await kept.ctx.storage.put("g", raw);
assert.equal((await group(gid, admin)).role, "pilot");
assert.equal((await group(gid, admin)).code, "");
assert.equal((await group(gid, admin)).members.find((m) => m.id === idOf(pilot)).email, "");
await post("/v1/group/join", { code: made.code, callsign: "Чужий" }, stranger);
assert.equal((await post(`/v1/group/${gid}/decide`, { account: idOf(stranger), approve: true }, pilot)).status, 403);
assert.equal((await post(`/v1/group/${gid}/remove`, { account: idOf(admin) }, pilot)).status, 403);
assert.equal((await post(`/v1/group/${gid}/remove`, { account: idOf(owner) }, admin)).status, 403);
assert.equal((await post(`/v1/group/${gid}/role`, { account: idOf(pilot), role: "admin" }, admin)).status, 403);
assert.equal((await post(`/v1/group/${gid}/delete`, {}, admin)).status, 403);
assert.equal((await post(`/v1/group/${gid}/decide`, { account: idOf(stranger), approve: false }, admin)).status, 403);
assert.equal((await post(`/v1/group/${gid}/code`, {}, admin)).status, 403);
assert.equal((await post(`/v1/group/${gid}/remove`, { account: idOf(pilot) }, admin)).status, 403);
assert.equal((await post(`/v1/group/${gid}/unstation`, { node: node(3) }, admin)).status, 403);
// The owner declines the stranger and makes a new code: the old one stops working.
assert.equal((await post(`/v1/group/${gid}/decide`, { account: idOf(stranger), approve: false }, owner)).status, 200);
assert.equal((await get("/v1/group/" + gid, stranger)).state, "declined");
const fresh = await post(`/v1/group/${gid}/code`, {}, owner);
assert.equal(fresh.status, 200);
assert.notEqual(fresh.code, made.code);
assert.equal(fresh.old, undefined);
assert.equal((await post("/v1/group/join", { code: made.code }, stranger)).status, 403);
assert.equal((await post("/v1/group/join", { code: fresh.code, callsign: "Чужий" }, stranger)).status, 200);
await post(`/v1/group/${gid}/decide`, { account: idOf(stranger), approve: false }, owner);

// Cameras: a member puts his own camera into the group; nobody else can take it or put it into another group.
assert.equal((await post(`/v1/group/${gid}/camera`, { camera: camera("a"), name: "Камера А" }, pilot)).status, 200);
assert.equal((await post(`/v1/group/${gid}/camera`, { camera: camera("a"), name: "Моя" }, admin)).status, 409);
// His own list says which of his groups has it (a PC that has just signed in opens that group); nobody else's does.
let own = await get("/v1/group/mine", pilot);
assert.deepEqual([own.groups.find((x) => x.id === gid).cameras, own.cameras], [[camera("a")], [camera("a")]]);
own = await get("/v1/group/mine", admin);
assert.deepEqual([own.groups.find((x) => x.id === gid).cameras, own.cameras], [[], []], "another member's camera is not named");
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
assert.equal((await post(`/v1/group/${gid}/station`, { node: node(5), wgKey: key(4), name: "x" }, pilot)).status, 400);

// «Відключити станцію» of a station before the direct tunnels (it does not say «bar»): the PC only leaves, as it
// always did, and may come again by itself.
const off = { node: node(4), wgKey: key(4), name: "Другий ПК" };
assert.equal((await post(`/v1/group/${gid}/unstation`, { node: node(4) }, owner)).status, 200);
assert.equal((await group(gid, owner)).barred.length, 0);
assert.equal((await post(`/v1/group/${gid}/station`, off, pilot)).status, 200);
// «Забрати доступ» (a lost laptop): the station goes into «removed», the cameras' password changes.
const gen = (await group(gid, owner)).passwordGen;
assert.equal((await post(`/v1/group/${gid}/unstation`, { node: node(4), bar: true }, owner)).status, 200);
g = await group(gid, owner);
assert.equal(g.passwordGen, gen + 1);
assert.ok(g.removed.some((r) => r.node === node(4)));
// whose it was and how it was called stays with it: the owner's line about it needs no member any more
const lostPc = g.removed.find((r) => r.node === node(4));
assert.deepEqual([lostPc.name, lostPc.callsign.length > 0, lostPc.at > 0, lostPc.gen], ["Другий ПК", true, true, gen + 1]);

// A PC the owner took off stays off: its key gets no place again, by any way in, until the owner allows it.
assert.deepEqual(g.barred.map((x) => [x.node, x.account, x.name, x.callsign.length > 0]), [[node(4), idOf(pilot), "Другий ПК", true]]);
assert.equal(g.barred[0].st, undefined, "what it was is kept, not shown");
assert.equal((await post(`/v1/group/${gid}/station`, off, pilot)).error, "barred");
assert.equal((await post("/v1/group/join", { code: fresh.code, station: off }, pilot)).error, "barred");
// The pilot's other PC is not touched: it says which PC it is and reads the group as before. A call of that account
// that does not prove its station reads nothing, and is told where that PC stands.
assert.equal((await post(`/v1/group/${gid}/station`, told(3), pilot)).status, 200);
assert.equal((await group(gid, pilot, pcOf(3))).barred.length, 0, "a member is not shown it");
let shut = await get("/v1/group/" + gid, pilot, null);
assert.deepEqual([shut.status, shut.error, shut.group], [403, "update", undefined], "a station from before the tunnels");
assert.equal((await get("/v1/group/" + gid, pilot, pcOf(4))).state, "barred");
assert.equal((await get("/v1/group/" + gid, pilot, node(3) + "." + secret(4))).status, 403, "another PC's place with a wrong secret");
assert.equal((await get("/v1/group/" + gid, pilot, pcOf(6))).state, "held");
assert.ok((await get("/v1/group/mine", pilot)).groups.some((x) => x.id === gid), "the account is still in the group");
// His next NEW PC waits for the owner.
const thirdPc = { node: node(6), wgKey: key(6), name: "Третій ПК" };
const waits = await post(`/v1/group/${gid}/station`, thirdPc, pilot);
assert.equal(waits.status, 200);
assert.equal(waits.pending, true);
assert.equal((await get("/v1/group/" + gid, pilot, pcOf(6))).state, "waiting");
g = await group(gid, owner);
assert.deepEqual(g.waiting.map((x) => [x.node, x.account, x.name]), [[node(6), idOf(pilot), "Третій ПК"]]);
assert.equal(g.members.find((m) => m.id === idOf(pilot)).stations.length, 1);
assert.equal((await group(gid, pilot, pcOf(3))).waiting.length, 0);
assert.equal((await post(`/v1/group/${gid}/allow`, { node: node(6), approve: true }, pilot, pcOf(3))).status, 403);
assert.equal((await post(`/v1/group/${gid}/allow`, { node: node(7), approve: true }, owner)).status, 404);
// «Відхилити» is for good: the PC is off like one taken off, and asking again changes nothing.
assert.equal((await post(`/v1/group/${gid}/allow`, { node: node(6), approve: false }, owner)).status, 200);
g = await group(gid, owner);
assert.equal(g.waiting.length, 0);
assert.deepEqual(g.barred.map((x) => [x.node, x.name]).sort(), [[node(4), "Другий ПК"], [node(6), "Третій ПК"]].sort());
assert.equal((await post(`/v1/group/${gid}/station`, thirdPc, pilot)).error, "barred");
assert.equal((await group(gid, owner)).waiting.length, 0);
// «Повернути доступ»: the PC has its place again as it was, with nothing asked of it or typed on it.
assert.equal((await post(`/v1/group/${gid}/allow`, { node: node(6), approve: true }, owner)).status, 200);
g = await group(gid, owner);
assert.deepEqual(g.members.find((m) => m.id === idOf(pilot)).stations.map((x) => x.node).sort(), [node(3), node(6)].sort());
assert.deepEqual(g.barred.map((x) => x.node), [node(4)]);
assert.ok(!g.removed.some((r) => r.node === node(6)));
// Giving one PC back opens nothing for another: while a PC of the account is still off, its next new PC waits (the
// PC that is off could come back under a new key otherwise). The PC taken off is still off until allowed.
assert.equal((await post(`/v1/group/${gid}/station`, { node: node(7), wgKey: key(7), name: "Четвертий" }, pilot)).pending, true);
assert.deepEqual((await group(gid, owner)).waiting.map((x) => x.node), [node(7)]);
assert.ok(!(await group(gid, owner)).members.find((m) => m.id === idOf(pilot)).stations.some((x) => x.node === node(7)));
assert.equal((await post(`/v1/group/${gid}/station`, off, pilot)).error, "barred");
// the owner lets that new one in himself; the one that is off stays off, and the next new one waits again
assert.equal((await post(`/v1/group/${gid}/allow`, { node: node(7), approve: true }, owner)).status, 200);
{ const r = await post(`/v1/group/${gid}/station`, { node: node(88), wgKey: key(88), name: "Ще один" }, pilot); assert.equal(r.pending, true, JSON.stringify(r)); }
assert.equal((await post(`/v1/group/${gid}/allow`, { node: node(88), approve: false }, owner)).status, 200);
assert.equal((await post(`/v1/group/${gid}/allow`, { node: node(88), approve: true }, owner)).status, 200);
assert.equal((await post(`/v1/group/${gid}/unstation`, { node: node(88) }, pilot)).status, 200);
assert.equal((await post(`/v1/group/${gid}/allow`, { node: node(4), approve: false }, owner)).status, 200, "nothing to decline");
assert.equal((await group(gid, owner)).barred.length, 1);
assert.equal((await post(`/v1/group/${gid}/allow`, { node: node(4), approve: true }, owner)).status, 200);
g = await group(gid, pilot);
assert.equal(g.members.find((m) => m.id === idOf(pilot)).stations.find((x) => x.node === node(4)).name, "Другий ПК");
assert.equal((await post(`/v1/group/${gid}/station`, off, pilot)).status, 200);
// A station only says itself again («known»): a PC that left is not put back by that.
assert.equal((await post(`/v1/group/${gid}/station`, { node: node(8), wgKey: key(8), name: "x", known: true }, pilot)).status, 404);
// Many new PCs of one held account push out only that account's own oldest request.
assert.equal((await post(`/v1/group/${gid}/unstation`, { node: node(7), bar: true }, owner)).status, 200);
for (const n of [61, 62, 63, 64]) assert.equal((await post(`/v1/group/${gid}/station`, { node: node(n), wgKey: key(n), name: "n" + n }, pilot)).pending, true);
assert.deepEqual((await group(gid, owner)).waiting.map((x) => x.node).sort(), [node(62), node(63), node(64)].sort());
for (const n of [62, 63, 64]) await post(`/v1/group/${gid}/allow`, { node: node(n), approve: false }, owner);
for (const n of [7, 62, 63, 64]) await post(`/v1/group/${gid}/allow`, { node: node(n), approve: true }, owner);
for (const n of [62, 63, 64]) await post(`/v1/group/${gid}/unstation`, { node: node(n) }, pilot);
assert.equal((await group(gid, owner)).barred.length, 0);
// A PC a member takes off himself is not barred.
assert.equal((await post(`/v1/group/${gid}/unstation`, { node: node(7) }, pilot)).status, 200);
assert.equal((await post(`/v1/group/${gid}/station`, { node: node(7), wgKey: key(7), name: "Четвертий" }, pilot)).status, 200);
for (const n of [4, 6, 7]) await post(`/v1/group/${gid}/unstation`, { node: node(n) }, pilot);
g = await group(gid, owner);

// An invitation code given before a removal lets nobody in after it.
const codeBefore = (await group(gid, owner)).code;
// Removing the pilot: he loses the group at once, his stations go, his camera leaves it, a new password.
assert.equal((await post(`/v1/group/${gid}/remove`, { account: idOf(pilot) }, owner)).status, 200);
assert.equal((await get("/v1/group/" + gid, pilot)).status, 404);
assert.equal((await get("/v1/group/" + gid, pilot)).state, "removed");
assert.deepEqual((await get("/v1/group/mine", pilot)).groups, [{ id: other.id, name: "Бета", role: "owner", cameras: [] }]);
g = await group(gid, owner);
assert.ok(g.passwordGen > gen + 1);
assert.ok(g.removed.some((r) => r.node === node(3)));
assert.equal(g.cameras.length, 0);
assert.notEqual(g.code, codeBefore);
assert.equal((await post("/v1/group/join", { code: codeBefore, callsign: "Грім" }, pilot)).status, 403);
assert.equal((await post("/v1/group/join", { code: g.code, callsign: "Грім" }, pilot)).status, 200);
await post(`/v1/group/${gid}/decide`, { account: idOf(pilot), approve: false }, owner);
fresh.code = g.code;
// His camera is free for another of HIS groups now, still not for anyone else.
assert.equal((await post(`/v1/group/${other.id}/camera`, { camera: camera("a") }, pilot)).status, 200);
assert.equal((await post(`/v1/group/${gid}/camera`, { camera: camera("a") }, owner)).status, 409);

// The owner hands the group over to a member and becomes a member himself; he may then leave.
assert.equal((await post(`/v1/group/${gid}/owner`, { account: idOf(admin) }, owner)).status, 200);
g = await group(gid, owner);
assert.equal(g.role, "pilot");
assert.equal(g.members.find((m) => m.id === idOf(admin)).role, "owner");
assert.deepEqual(g.log, [], "the log is the owner's");
assert.ok((await group(gid, admin)).log.some((l) => l.what === "owner"));
// The group's server runs on his PC: he cannot leave and cannot be removed while others are in the group (the cameras
// and the stations would keep that PC as their way to each other: nothing would end its access). Said plainly.
let stuck = await post(`/v1/group/${gid}/leave`, {}, owner);
assert.deepEqual([stuck.status, stuck.error], [409, "server mine"]);
stuck = await post(`/v1/group/${gid}/remove`, { account: idOf(owner) }, admin);
assert.deepEqual([stuck.status, stuck.error], [409, "server"]);
stuck = await post("/v1/account/delete", { authKey: "1".repeat(64) }, owner);
assert.deepEqual([stuck.status, stuck.error], [409, "server mine"], "nor by deleting his account");
assert.equal((await get("/v1/group/mine", owner)).status, 200, "the account is still there");
assert.ok((await group(gid, admin)).members.some((m) => m.id === idOf(owner)));

// The reserved service address («свій сервер»): only https, only the owner.
assert.equal((await post(`/v1/group/${gid}/service`, { url: "http://x.example" }, admin)).status, 400);
assert.equal((await post(`/v1/group/${gid}/service`, { url: "https://groups.example.com" }, admin)).status, 200);
assert.equal((await group(gid, admin)).service, "https://groups.example.com");

// Deleting the group: its code stops working, its members lose it.
await post(`/v1/group/${gid}/camera`, { camera: camera("b") }, admin);
assert.equal((await post(`/v1/group/${gid}/delete`, { everyone: true }, admin)).status, 200);
assert.equal((await get("/v1/group/" + gid, admin)).status, 404);
assert.equal((await get("/v1/group/" + gid, owner)).status, 404);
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

// Leaving never deletes a group with somebody else in it (2026-12-22): an owner's goes to the member who is in it the
// longest; his cameras go with him and stay his, the others' stay in the group.
caller = "3.3.3.3";
const a = await account("a@example.com", 5);
let b = await account("b@example.com", 6);
const c = await account("c@example.com", 7);
async function trio(name) {
  const t = await post("/v1/group/create", { name, callsign: "А" }, a);
  await post(`/v1/group/${t.id}/hub`, { node: node(1), key: key(1), endpoints: ["1.2.3.4:51847"] }, a);
  for (const [who, callsign] of [[b, "Б"], [c, "В"]]) {
    await post("/v1/group/join", { code: t.code, callsign }, who);
    assert.equal((await post(`/v1/group/${t.id}/decide`, { account: idOf(who), approve: true }, a)).status, 200);
  }
  return t;
}
const roles = async (id, token) => Object.fromEntries((await group(id, token)).members.map((m) => [m.callsign, m.role]));
const left = async (id, token) => (await get("/v1/group/" + id, token)).status === 404;
const t1 = await trio("Перша");
await post(`/v1/group/${t1.id}/camera`, { camera: camera("t-a"), name: "А" }, a);
await post(`/v1/group/${t1.id}/camera`, { camera: camera("t-b"), name: "Б" }, b);
assert.equal((await post(`/v1/group/${t1.id}/owner`, { account: idOf(b) }, a)).status, 200);
const went = await post(`/v1/group/${t1.id}/leave`, {}, b);
assert.equal(went.status, 200);
assert.equal(went.freed, undefined);
assert.deepEqual(await roles(t1.id, a), { А: "owner", В: "pilot" }); // the one who is in it the longest
g = await group(t1.id, a);
assert.deepEqual(g.cameras.map((x) => x.name), ["А"]);
assert.ok(g.log.some((l) => l.what === "leave" && l.who === idOf(b) && l.whom === idOf(a)));
assert.ok(await left(t1.id, b));
assert.deepEqual((await get("/v1/group/mine", b)).groups, []);
assert.equal((await post("/v1/group/join", { code: t1.code }, c)).state, "member"); // the code still works
assert.equal((await post(`/v1/group/${t1.id}/camera`, { camera: camera("t-b") }, a)).error, "owned"); // still his
// The one whose PC is the group's server does not leave a group with somebody else in it (see above): a member who
// is not leaves freely, and the last one leaving takes the group with him.
assert.equal((await post(`/v1/group/${t1.id}/leave`, {}, a)).error, "server mine");
assert.deepEqual(await roles(t1.id, c), { А: "owner", В: "pilot" });
assert.equal((await post(`/v1/group/${t1.id}/leave`, {}, c)).status, 200);
assert.deepEqual(await post(`/v1/group/${t1.id}/leave`, {}, a), { status: 200, ok: true });
assert.ok((await left(t1.id, c)) && (await left(t1.id, a)));
assert.equal((await post("/v1/group/join", { code: t1.code }, b)).status, 403);
assert.deepEqual((await get("/v1/group/mine", c)).groups, []);

// A station before 2.1.46 sends a bare «delete» for «Вийти з сервера» once its account was given the group: it leaves.
const t2 = await trio("Друга");
await post(`/v1/group/${t2.id}/owner`, { account: idOf(b) }, a);
assert.equal((await post(`/v1/group/${t2.id}/delete`, {}, a)).status, 403);
assert.equal((await post(`/v1/group/${t2.id}/delete`, {}, b)).status, 200);
assert.deepEqual(await roles(t2.id, a), { А: "owner", В: "pilot" });
assert.ok(await left(t2.id, b));
// Its «Видалити сервер групи» on the PC that is the group's server still deletes, as its question says.
assert.equal((await post(`/v1/group/${t2.id}/delete`, {}, a)).status, 200);
assert.ok((await left(t2.id, a)) && (await left(t2.id, c)));
// The new owner deletes it for everyone only by saying so.
const t3 = await trio("Третя");
await post(`/v1/group/${t3.id}/owner`, { account: idOf(b) }, a);
assert.equal((await post(`/v1/group/${t3.id}/delete`, { everyone: true }, a)).status, 403);
assert.equal((await post(`/v1/group/${t3.id}/delete`, { everyone: true }, b)).status, 200);
assert.ok((await left(t3.id, a)) && (await left(t3.id, b)) && (await left(t3.id, c)));
// The new owner's account deleted for good: the group goes on too.
const t4 = await trio("Четверта");
await post(`/v1/group/${t4.id}/owner`, { account: idOf(b) }, a);
assert.equal((await post("/v1/account/delete", { authKey: "6".repeat(64) }, b)).status, 200);
assert.deepEqual(await roles(t4.id, a), { А: "owner", В: "pilot" });

// A station's place in the group belongs to its own key: its id is made from the key, and a place one member has is
// not given to another, by any way in.
caller = "4.4.4.4";
b = await account("b@example.com", 6);
const t5 = await trio("П’ята");
const at = (n, name = "ПК") => ({ node: node(n), wgKey: key(n), name });
assert.equal((await post(`/v1/group/${t5.id}/station`, at(21), c)).status, 200);
const d = await account("d@example.com", 8);
for (const wrong of [{ ...at(22), node: node(21) }, { ...at(21), node: node(22) }]) {
  assert.equal((await post(`/v1/group/${t5.id}/station`, wrong, a)).status, 400);
  assert.equal((await post("/v1/group/join", { code: t5.code, callsign: "Г", station: wrong }, d)).status, 400);
}
assert.equal((await post(`/v1/group/${t5.id}/station`, at(21), a)).error, "taken");
assert.equal((await post("/v1/group/join", { code: t5.code, station: at(21) }, a)).error, "taken");
assert.equal((await post("/v1/group/join", { code: t5.code, callsign: "Г", station: at(21) }, d)).error, "taken");
assert.equal((await post("/v1/group/join", { code: t5.code, callsign: "Г", station: at(1) }, d)).error, "taken", "the server's place");
// Two asked with the same station, one got in: the place is taken for the other.
assert.equal((await post("/v1/group/join", { code: t5.code, callsign: "Г", station: at(23) }, d)).status, 200);
assert.equal((await post(`/v1/group/${t5.id}/station`, at(23), c)).status, 200);
assert.equal((await post(`/v1/group/${t5.id}/decide`, { account: idOf(d), approve: true }, a)).error, "taken");
await post(`/v1/group/${t5.id}/unstation`, { node: node(23) }, c);
assert.equal((await post(`/v1/group/${t5.id}/decide`, { account: idOf(d), approve: true }, a)).status, 200);
g = await group(t5.id, a);
assert.deepEqual(g.members.find((m) => m.id === idOf(c)).stations.map((x) => x.wgKey), [key(21)]);

// E-mails and the other stations' keys are for the owner (and the server's own account, which needs them).
const seen = await group(t5.id, d);
const row = (view, who) => view.members.find((m) => m.id === idOf(who));
assert.equal(row(seen, c).email, "");
assert.equal(row(seen, d).email, "d@example.com");
assert.equal(row(seen, c).stations[0].wgKey, undefined);
assert.equal(row(seen, c).stations[0].node, node(21));
assert.equal(row(seen, d).stations[0].wgKey, key(23));
assert.equal(row(g, c).email, "c@example.com");
assert.equal(row(g, c).stations[0].wgKey, key(21));

// Names are kept as plain words: no markup signs, no control or direction signs.
await post(`/v1/group/${t5.id}/me`, { callsign: "<b>Гр\u202eім</b>\n & Ко" }, d);
await post(`/v1/group/${t5.id}/station`, at(23, "<i>ПК"), d);
await post(`/v1/group/${t5.id}/camera`, { camera: camera("m"), name: "Ніс<u>" }, d);
g = await group(t5.id, a);
assert.equal(row(g, d).callsign, "bГрім/b & Ко");
assert.equal(row(g, d).stations[0].name, "iПК");
assert.equal(g.cameras[0].name, "Нісu");
// Also a name kept from before.
const kept5 = env.GROUPS.get("g:" + t5.id);
const raw5 = await kept5.ctx.storage.get("g");
raw5.members[idOf(d)].callsign = "<b>Г";
raw5.name = "<b>П";
await kept5.ctx.storage.put("g", raw5);
assert.equal(row(await group(t5.id, a), d).callsign, "bГ");
assert.equal((await get("/v1/group/mine", d)).groups[0].name, "bП");

// «Вийти на всіх інших ПК» and a new password by a letter: this account's other stations leave every group in the same
// request (only with the current password or the letter's code), and the group's server says when it has done it.
assert.equal((await post(`/v1/group/${t5.id}/station`, at(24), d)).status, 200);
const second = await post("/v1/group/create", { name: "Шоста", callsign: "Г" }, d);
await post(`/v1/group/${second.id}/hub`, { node: node(23), key: key(23), endpoints: ["1.2.3.4:51847"] }, d);
await post(`/v1/group/${second.id}/station`, at(25), d);
const word = (n) => ({ salt: String(n).repeat(32), authKey: String(n).repeat(64) });
const mineIn = async (id, who) => row(await group(id, who), d).stations.map((x) => x.node);
assert.equal((await post("/v1/account/password", { ...word(9), current: word(1).authKey, keep: node(23) }, d)).status, 403);
assert.equal((await post("/v1/account/password", { ...word(9), keep: node(23) }, d)).status, 403);
assert.equal((await mineIn(t5.id, a)).length, 2, "nothing changes without the password");
const genBefore = (await group(t5.id, a)).passwordGen;
const outNow = await post("/v1/account/password", { ...word(9), current: word(8).authKey, keep: node(23) }, d);
assert.equal(outNow.status, 200);
assert.deepEqual(await mineIn(t5.id, a), [node(23)]);
assert.deepEqual(await mineIn(second.id, outNow.session), []);
g = await group(t5.id, a);
assert.equal(g.passwordGen, genBefore + 1);
assert.ok(g.removed.some((r) => r.node === node(24)));
assert.deepEqual(outNow.groups.map((x) => [x.id, x.name, x.gen, x.mine, x.here]), [
  [t5.id, "bП", genBefore + 1, false, false],
  [second.id, "Шоста", 2, true, true],
]);
assert.equal(g.hub.applied || 0, 0);
await post(`/v1/group/${t5.id}/hub`, { node: node(1), key: key(1), endpoints: ["1.2.3.4:51847"], applied: genBefore + 1 }, a);
assert.equal((await group(t5.id, a)).hub.applied, genBefore + 1);
await post(`/v1/group/${t5.id}/hub`, { node: node(1), key: key(1), endpoints: ["1.2.3.5:51847"] }, a);
assert.equal((await group(t5.id, a)).hub.applied, genBefore + 1, "a server that does not say it changes nothing");
// By a letter's code.
await post(`/v1/group/${t5.id}/station`, at(24), outNow.session);
await post("/v1/account/forgot", { email: "d@example.com" });
const mailCode = letters.at(-1).textContent.match(/: ([2-9A-Z]{8})\n/)[1];
assert.equal((await post("/v1/account/reset", { email: "d@example.com", code: "AAAAAAAA", ...word(7), keep: node(23) })).status, 403);
assert.equal((await mineIn(t5.id, a)).length, 2);
const back = await post("/v1/account/reset", { email: "d@example.com", code: mailCode, ...word(7), keep: node(23) });
assert.equal(back.status, 200);
assert.deepEqual(back.groups.map((x) => x.id), [t5.id, second.id], "the second one's server has not done the first time yet");
assert.deepEqual(await mineIn(t5.id, a), [node(23)]);
// Nothing to take off, but the groups' servers have not done the earlier ones yet (that answer may have been lost, or the
// request stopped half-way): the groups are named again, nothing in them changes.
const genNow = (await group(t5.id, a)).passwordGen;
const repeat = await post("/v1/account/password", { ...word(8), current: word(7).authKey, keep: node(23) }, back.session);
assert.deepEqual(repeat.groups.map((x) => [x.id, x.gen, x.mine, x.here]), [[t5.id, genNow, false, false], [second.id, 2, true, true]]);
assert.equal((await group(t5.id, a)).passwordGen, genNow);
await post(`/v1/group/${t5.id}/hub`, { node: node(1), key: key(1), endpoints: ["1.2.3.5:51847"], applied: genNow }, a);
await post(`/v1/group/${second.id}/hub`, { node: node(23), key: key(23), endpoints: ["1.2.3.4:51847"], applied: 2 }, repeat.session);
back.session = (await post("/v1/account/password", { ...word(7), current: word(8).authKey }, repeat.session)).session;
// The servers did it: no groups named. A station of the API before does not name its place: nobody is taken off.
assert.deepEqual((await post("/v1/account/password", { ...word(9), current: word(7).authKey, keep: node(23) }, back.session)).groups, []);

// --- what a direct tunnel needs ---------------------------------------------------------------------------------
// A station says its version, its SSH key and its mailbox; the cloud gives it its direct address (address.js), the
// first one nobody in the group has. Anything odd is as if not said.
caller = "5.5.5.5";
const e = await account("e@example.com", 3);
const f = await account("f@example.com", 4);
const t6 = await post("/v1/group/create", { name: "Сьома", callsign: "Е" }, e);
const full = (n, name = "ПК") => ({ ...at(n, name), v: "2.1.50", ssh: ssh(n) + " comment ; rm -rf /", meet: box(n) });
const hubPc = await post(`/v1/group/${t6.id}/station`, full(31), e);
assert.equal(hubPc.status, 200);
assert.equal(hubPc.address, await address(key(31), "station"));
await post(`/v1/group/${t6.id}/hub`, { node: node(31), key: key(31), endpoints: ["1.2.3.4:51847"] }, e);
assert.equal((await post(`/v1/group/${t6.id}/station`, full(32), e)).address, await address(key(32), "station"));
await post("/v1/group/join", { code: t6.code, callsign: "Ф", station: full(33) }, f);
assert.equal((await post(`/v1/group/${t6.id}/decide`, { account: idOf(f), approve: true }, e)).status, 200);
await post(`/v1/group/${t6.id}/station`, { ...at(34), v: "2.1.49", ssh: "ssh-ed25519 short", meet: "xyz" }, f);
g = await group(t6.id, f, pcOf(33));
const mineF = row(g, f).stations;
assert.deepEqual(mineF.map((x) => [x.node, x.v, x.meet, x.address]).sort(), [
  [node(33), "2.1.50", box(33), await address(key(33), "station")],
  [node(34), "2.1.49", undefined, await address(key(34), "station")],
].sort());
assert.equal(mineF.find((x) => x.node === node(33)).ssh, ssh(33), "the key alone, no comment of the sender's");
assert.equal(mineF[0].seen, Math.floor(Date.now() / 86400000));
assert.equal(row(g, e).stations[0].wgKey, undefined, "another member's key is not in the ordinary answer");
// The same word again costs no write; a new version does.
const quiet6 = g.version;
await post(`/v1/group/${t6.id}/station`, full(33), f);
assert.equal((await group(t6.id, f, pcOf(33))).version, quiet6);
await post(`/v1/group/${t6.id}/station`, { ...full(33), v: "2.1.51" }, f);
assert.equal((await group(t6.id, f, pcOf(33))).version, quiet6 + 1);

// The list a station writes onto a camera: only for a camera of this group, only to a member; no names, no e-mails;
// only the stations that said everything; never the group server's own key (on the camera it is the hub's peer).
assert.equal((await post(`/v1/group/${t6.id}/camera`, { camera: camera("t6"), name: "Дрон", rec: { type: "ssc338q", lens: 2 } }, f)).status, 200);
assert.equal((await post(`/v1/group/${t6.id}/access`, { camera: camera("nope") }, f, pcOf(33))).status, 404);
assert.equal((await post(`/v1/group/${t6.id}/access`, { camera: camera("t6") }, a)).status, 404, "not a member");
assert.equal((await post(`/v1/group/${t6.id}/access`, { camera: camera("t6") }, f)).error, "station", "only a station of the group");
assert.equal((await post(`/v1/group/${t6.id}/access`, { camera: camera("t6") }, f, pcOf(34))).error, "station", "one that never said its mailbox");
assert.equal((await post(`/v1/group/${t6.id}/access`, { camera: camera("t6") }, f, node(33) + "." + secret(34))).error, "station");
const access = await post(`/v1/group/${t6.id}/access`, { camera: camera("t6") }, f, pcOf(33));
assert.equal(access.status, 200);
assert.equal(access.ver, (await group(t6.id, f, pcOf(33))).version);
const addressOf = (who, n) => row(g, who).stations.find((x) => x.node === node(n)).address;
const listed = (who, n) => ({ node: node(n), wgKey: key(n), ssh: `${ssh(n)} uh-${node(n)}`, meet: box(n), address: addressOf(who, n) });
assert.deepEqual(access.stations, [listed(e, 32), listed(f, 33)].sort((x, y) => (x.node < y.node ? -1 : 1)));
assert.ok(access.stations.every((x) => x.address.startsWith("10.6") || x.address.startsWith("10.7")));
// The group server's PC is the hub's peer on a camera, never a station of the list; its SSH key is given apart.
assert.equal(access.hub, null, "not said yet");
const hubSays = { node: node(31), key: key(31), endpoints: ["1.2.3.4:51847"], ssh: ssh(31) + " any comment" };
assert.equal((await post(`/v1/group/${t6.id}/hub`, hubSays, e)).status, 200);
const quietHub = (await group(t6.id, e, pcOf(32))).version;
await post(`/v1/group/${t6.id}/hub`, { ...hubSays, ssh: undefined }, e);
assert.equal((await group(t6.id, e, pcOf(32))).version, quietHub, "a server that does not say it again changes nothing");
// The server's key or place is never another member's station.
assert.equal((await post(`/v1/group/${t6.id}/hub`, { ...hubSays, key: key(33) }, e)).error, "taken");
assert.equal((await post(`/v1/group/${t6.id}/hub`, { ...hubSays, node: node(33) }, e)).error, "taken");
const withHub = await post(`/v1/group/${t6.id}/access`, { camera: camera("t6") }, f, pcOf(33));
assert.deepEqual(withHub.hub, { node: node(31), ssh: `${ssh(31)} uh-${node(31)}` });
assert.ok(!withHub.stations.some((x) => x.node === node(31)));
assert.deepEqual((await group(t6.id, e)).cameras[0].rec, { type: "ssc338q", lens: 2 });
assert.equal((await post(`/v1/group/${t6.id}/camera`, { camera: camera("t6"), name: "Дрон", rec: { big: "x".repeat(2000) } }, f)).status, 200);
assert.deepEqual((await group(t6.id, e)).cameras[0].rec, { type: "ssc338q", lens: 2 }, "too big: the old one stays");

// Two keys that would get the same address in one group: the second gets its next one.
const kept6 = env.GROUPS.get("g:" + t6.id);
const raw6 = await kept6.ctx.storage.get("g");
raw6.members[idOf(e)].stations[node(32)].address = await address(key(35), "station");
await kept6.ctx.storage.put("g", raw6);
assert.equal((await post(`/v1/group/${t6.id}/station`, full(35), f)).address, await address(key(35), "station", 1));

// The group's own data: a station of the group writes, the stations of the group read; small plain objects of three
// kinds. An account alone (a PC that is not in the group, or was taken off) neither writes nor reads it.
assert.equal((await post(`/v1/group/${t6.id}/data`, { kind: "settings", value: { presets: [1, 2] } }, f, pcOf(33))).status, 200);
assert.equal((await post(`/v1/group/${t6.id}/data`, { kind: "passwords", value: { [camera("t6")]: "x" } }, e, pcOf(32))).status, 200);
assert.equal((await post(`/v1/group/${t6.id}/data`, { kind: "settings", value: { presets: [9] } }, f)).error, "station");
assert.equal((await post(`/v1/group/${t6.id}/data`, { kind: "settings", value: { presets: [9] } }, f, pcOf(34))).error, "station");
assert.equal((await post(`/v1/group/${t6.id}/data`, { kind: "other", value: {} }, e, pcOf(32))).status, 400);
assert.equal((await post(`/v1/group/${t6.id}/data`, { kind: "flight", value: [1] }, e, pcOf(32))).status, 400);
assert.equal((await post(`/v1/group/${t6.id}/data`, { kind: "flight", value: { x: "y".repeat(13000) } }, e, pcOf(32))).status, 413);
assert.equal((await post(`/v1/group/${t6.id}/data`, { kind: "settings", value: {} }, a)).status, 404);
g = await group(t6.id, e, pcOf(32));
assert.deepEqual(g.data.settings.value, { presets: [1, 2] });
assert.equal(g.data.settings.by, idOf(f));
assert.deepEqual(Object.keys(g.data).sort(), ["passwords", "settings"]);
const quietData = g.version;
await post(`/v1/group/${t6.id}/data`, { kind: "settings", value: { presets: [1, 2] } }, e, pcOf(32));
assert.equal((await group(t6.id, e, pcOf(32))).version, quietData, "the same again costs no write");
assert.equal((await get("/v1/group/" + t6.id, f, pcOf(34))).group, undefined, "a PC that is not a station of the group reads nothing");
// The group server's own PC proves itself by the mailbox it said with the hub.
assert.deepEqual((await overApi(t6.id, e, pcOf(31))).data.settings.value, { presets: [1, 2] }, "it has a station entry of its own here");

// --- every read of a group is a station's own: it proves itself by the mailbox it said ----------------------------
const realNow = Date.now;
let clock = realNow();
Date.now = () => clock;
const later = (s) => (clock += s * 1000);
const t7 = await post("/v1/group/create", { name: "Восьма", callsign: "Е" }, e);
const hub7 = { node: node(41), key: key(41), endpoints: ["1.2.3.4:51847"] };
await post(`/v1/group/${t7.id}/hub`, { ...hub7, ssh: ssh(41), meet: box(41), v: "2.1.51" }, e);
await post("/v1/group/join", { code: t7.code, callsign: "Ф", station: full(43) }, f);
await post(`/v1/group/${t7.id}/decide`, { account: idOf(f), approve: true }, e);
const read7 = async (token, pc) => {
  const r = await get("/v1/group/" + t7.id, token, pc);
  return [r.status, r.error, r.state, Boolean(r.group)];
};
assert.deepEqual(await read7(f, pcOf(43)), [200, undefined, undefined, true], "it said its mailbox when it joined");
assert.deepEqual(await read7(e, pcOf(41)), [200, undefined, undefined, true], "the group's server");
assert.equal((await get("/v1/group/" + t7.id, f, pcOf(43))).group.direct, undefined, "no older kind of station to wait for");
// A station from before the tunnels (no word of its own at all): it reads nothing and changes nothing; it may leave.
assert.deepEqual(await read7(f, null), [403, "update", undefined, false]);
assert.deepEqual(await read7(e, null), [403, "update", undefined, false], "the owner's too");
assert.equal((await post(`/v1/group/${t7.id}/me`, { callsign: "Х" }, f, null)).error, "update");
assert.equal((await post("/v1/group/join", { code: t7.code, callsign: "Ж" }, stranger, null)).error, "update");
assert.equal((await get("/v1/group/mine", f, null)).status, 200, "the list of one's groups is the account's own");
// A PC that was in the group before its update: its entry has no mailbox yet. It says it once, and reads.
await post(`/v1/group/${t7.id}/station`, at(44, "Старий"), f);
assert.deepEqual(await read7(f, pcOf(44)), [403, "station", "new", false]);
assert.equal((await post(`/v1/group/${t7.id}/station`, { ...full(44), known: true }, f, pcOf(44))).status, 200);
assert.deepEqual(await read7(f, pcOf(44)), [200, undefined, undefined, true], "back by itself, nothing typed");
// A wrong secret for a PC's place, a PC that is not in the group.
assert.deepEqual(await read7(f, node(44) + "." + secret(43)), [403, "station", "other", false]);
assert.deepEqual(await read7(f, pcOf(45)), [403, "station", "none", false]);
// Said once, a station's mailbox and SSH key change only by its own proven word: not by another PC of the account.
await post(`/v1/group/${t7.id}/station`, { ...full(44), ssh: ssh(99), meet: box(99) }, f, pcOf(43));
let st44 = (await group(t7.id, f)).members.find((m) => m.id === idOf(f)).stations.find((x) => x.node === node(44));
assert.deepEqual([st44.ssh, st44.meet], [ssh(44), box(44)]);
await post(`/v1/group/${t7.id}/station`, { ...full(44), ssh: ssh(98) }, f, pcOf(44));
st44 = (await group(t7.id, f)).members.find((m) => m.id === idOf(f)).stations.find((x) => x.node === node(44));
assert.equal(st44.ssh, ssh(98), "its own word");
// … and the group server's the same way.
await post(`/v1/group/${t7.id}/hub`, { ...hub7, ssh: ssh(97), meet: box(97) }, e, pcOf(43));
assert.deepEqual([(await group(t7.id, e)).hub.ssh, (await group(t7.id, e)).hub.meet], [ssh(41), box(41)]);
// An account one of whose PCs the owner took off: its PC that says its mailbox for the first time waits for him.
await post(`/v1/group/${t7.id}/station`, at(46, "Третій"), f);
assert.equal((await post(`/v1/group/${t7.id}/unstation`, { node: node(43), bar: true }, e)).status, 200);
assert.deepEqual(await read7(f, pcOf(43)), [403, "barred", "barred", false]);
assert.deepEqual(await read7(f, pcOf(46)), [403, "barred", "held", false]);
assert.equal((await post(`/v1/group/${t7.id}/station`, { ...full(46), known: true }, f, pcOf(46))).pending, true);
assert.deepEqual(await read7(f, pcOf(46)), [403, "barred", "waiting", false]);
assert.deepEqual(await read7(f, pcOf(44)), [200, undefined, undefined, true], "his PC that had said it is not touched");
assert.equal((await post(`/v1/group/${t7.id}/allow`, { node: node(46), approve: true }, e)).status, 200);
assert.deepEqual(await read7(f, pcOf(46)), [200, undefined, undefined, true]);
// The group's server that never said its mailbox: the same.
const t8 = await post("/v1/group/create", { name: "Дев’ята", callsign: "Е" }, e);
await post(`/v1/group/${t8.id}/hub`, { node: node(51), key: key(51), endpoints: ["1.2.3.4:51847"] }, e);
await post("/v1/group/join", { code: t8.code, callsign: "Ф", station: full(53) }, f);
await post(`/v1/group/${t8.id}/decide`, { account: idOf(f), approve: true }, e);
assert.equal((await get("/v1/group/" + t8.id, e, node(51) + "." + secret(51))).state, "new");
assert.equal((await post(`/v1/group/${t8.id}/camera`, { camera: camera("t8"), name: "Д" }, f)).status, 200);
assert.equal((await post(`/v1/group/${t8.id}/access`, { camera: camera("t8") }, f, pcOf(53))).hub, null);
// A server that is on and waits for a landing says the generation it has seen.
await post(`/v1/group/${t8.id}/hub`, { node: node(51), key: key(51), endpoints: ["1.2.3.4:51847"], saw: 99, applied: 1 }, e);
g = await group(t8.id, e);
assert.deepEqual([g.hub.saw, g.hub.applied], [g.passwordGen, 1]);

// --- limits: per account; reading is free; what the owner does about access is never refused ----------------------
later(3601);
let said = 200;
for (let n = 0; n < 301 && said === 200; n += 1) said = (await post(`/v1/group/${t8.id}/me`, { callsign: "Ф" + (n % 2) }, f)).status;
assert.equal(said, 429, "one member's own budget");
assert.equal((await post(`/v1/group/${t8.id}/me`, { callsign: "Е" }, e)).status, 200, "another account's is its own");
assert.equal((await post(`/v1/group/${t8.id}/access`, { camera: camera("t8") }, f, pcOf(53))).status, 200, "reading is not counted");
assert.equal((await get("/v1/group/" + t8.id, f, pcOf(53))).status, 200);
for (let n = 0; n < 300; n += 1) await post(`/v1/group/${t8.id}/me`, { callsign: "Е" + (n % 2) }, e);
assert.equal((await post(`/v1/group/${t8.id}/me`, { callsign: "Е" }, e)).status, 429);
assert.equal((await post(`/v1/group/${t8.id}/unstation`, { node: node(53), bar: true }, await justTyped(e))).status, 200);
assert.equal((await post(`/v1/group/${t8.id}/allow`, { node: node(53), approve: true }, await justTyped(e))).status, 200);
assert.equal((await post(`/v1/group/${t8.id}/remove`, { account: idOf(f) }, await justTyped(e))).status, 200);

// --- a PC that lost its own secret (the key store was cleared, the WireGuard key stayed) ---------------------------
// It cannot prove itself, and no other PC of the account may speak for it. Right after the account's password was
// typed on it, it says its new mailbox itself, and reads again. The group's server the same.
later(3601);
const lost = (n) => "new-secret-of-station-" + n;
const boxNow = (n) => sha("uh-meet-hub-2\n" + lost(n) + "\n" + key(n)).slice(0, 32);
const pcNow = (n) => node(n) + "." + lost(n);
assert.deepEqual(await read7(f, pcNow(44)), [403, "barred", "held", false], "one of the account's PCs is off: it waits for the owner");
assert.equal((await post(`/v1/group/${t7.id}/allow`, { node: node(43), approve: true }, await justTyped(e))).status, 200);
assert.deepEqual(await read7(f, pcNow(44)), [403, "station", "other", false]);
await post(`/v1/group/${t7.id}/station`, { ...full(44), meet: boxNow(44), known: true }, f, pcNow(44));
assert.deepEqual(await read7(f, pcNow(44)), [403, "station", "other", false], "a session of long ago is not enough");
const typed = (await post("/v1/account/login", { email: "f@example.com", authKey: "4".repeat(64) })).session;
assert.equal((await post(`/v1/group/${t7.id}/station`, { ...full(44), meet: boxNow(44), known: true }, typed, pcNow(46))).status, 200);
assert.deepEqual(await read7(typed, pcNow(44)), [403, "station", "other", false], "only for the PC that says it is that one");
assert.equal((await post(`/v1/group/${t7.id}/station`, { ...full(44), meet: boxNow(44), known: true }, typed, pcNow(44))).status, 200);
assert.deepEqual(await read7(typed, pcNow(44)), [200, undefined, undefined, true]);
assert.deepEqual(await read7(f, pcOf(44)), [403, "station", "other", false], "the old secret is worth nothing now");
// … never in an account one of whose PCs the owner took off (that PC knows the password too)
assert.equal((await post(`/v1/group/${t7.id}/unstation`, { node: node(43), bar: true }, await justTyped(e))).status, 200);
assert.equal((await post(`/v1/group/${t7.id}/station`, { ...full(46), meet: boxNow(46), known: true }, typed, pcNow(46))).status, 200);
assert.deepEqual(await read7(typed, pcNow(46)), [403, "barred", "held", false]);
assert.deepEqual(await read7(typed, pcOf(46)), [200, undefined, undefined, true]);
// the server's PC: a session of long ago changes nothing
assert.deepEqual(await read7(e, pcNow(41)), [403, "station", "other", false]);
await post(`/v1/group/${t7.id}/hub`, { ...hub7, meet: boxNow(41) }, e, pcNow(41));
assert.equal((await group(t7.id, e)).hub.meet, box(41));
const typedE = (await post("/v1/account/login", { email: "e@example.com", authKey: "3".repeat(64) })).session;
await post(`/v1/group/${t7.id}/hub`, { ...hub7, meet: boxNow(41) }, typedE, pcNow(43));
assert.equal((await group(t7.id, e)).hub.meet, box(41), "only as the server's own PC");
// … and not for the server at all (review 4): who the server is changes only by the PC that proves it is the server.
// A server PC that lost its secret has no way back in: its group is made anew.
await post(`/v1/group/${t7.id}/hub`, { ...hub7, meet: boxNow(41) }, typedE, pcNow(41));
assert.equal((await group(t7.id, e)).hub.meet, box(41));
assert.deepEqual(await read7(typedE, pcNow(41)), [403, "station", "other", false]);
assert.deepEqual(await read7(typedE, pcOf(41)), [200, undefined, undefined, true]);

// --- the count of one network (several PCs behind one router) -------------------------------------------------------
// Reading is not counted in storage: a group PC that reads every few seconds, with two more PCs beside it, is never
// refused, hour after hour. Changes from one network are; taking access away and giving it back never.
caller = "6.6.6.6";
let seenNet = 200;
for (let n = 0; n < 1500 && seenNet === 200; n += 1) {
  later(2);
  seenNet = (await get("/v1/group/" + t7.id, typedE, pcOf(41))).status;
}
assert.equal(seenNet, 200, "1500 reads in under an hour from one address");
const many = [];
for (let n = 0; n < 5; n += 1) many.push(await account(`net${n}@example.com`, 5));
let wrote = 200;
for (let n = 0; n < 1300 && wrote !== 429; n += 1) wrote = (await post("/v1/group/" + t7.id + "/me", { callsign: "х" }, many[n % 5])).status;
assert.equal(wrote, 429, "changes from one network are counted");
assert.equal((await post(`/v1/group/${t7.id}/me`, { callsign: "Е" }, typedE, pcOf(41))).status, 429);
later(61);
assert.equal((await get("/v1/group/" + t7.id, typedE, pcOf(41))).status, 200, "reading goes on");
assert.equal((await post(`/v1/group/${t7.id}/unstation`, { node: node(44), bar: true }, typedE, pcOf(41))).status, 200, "the owner takes a PC off");
assert.equal((await post(`/v1/group/${t7.id}/allow`, { node: node(44), approve: true }, typedE, pcOf(41))).status, 200);
caller = "5.5.5.5";
Date.now = realNow;

// Taking a camera out of the group: the owner or the camera's own account, nobody else.
const g7 = await account("g@example.com", 5);
await post("/v1/group/join", { code: t6.code, callsign: "Г" }, g7);
await post(`/v1/group/${t6.id}/decide`, { account: idOf(g7), approve: true }, e);
assert.equal((await post(`/v1/group/${t6.id}/uncamera`, { camera: camera("t6") }, g7)).status, 403);
assert.equal((await post(`/v1/group/${t6.id}/uncamera`, { camera: camera("t6") }, e)).status, 200);

console.log("group worker: ok");

// --- review 4 -------------------------------------------------------------------------------------------------------
// The count of reads from one address refuses reads only: the owner's removal goes through a flood from his network.
caller = "9.9.9.9";
clock = realNow() + 7200000;
Date.now = () => clock;
let flood = 200;
for (let n = 0; n < 1400 && flood !== 429; n += 1) flood = (await get("/v1/group/" + t7.id, typedE, pcOf(41))).status;
assert.equal(flood, 429, "the reads themselves are refused");
assert.equal((await post(`/v1/group/${t7.id}/unstation`, { node: node(44), bar: true }, typedE, pcOf(41))).status, 200);
later(61);
// A PC whose access was taken never becomes the group's server: the group was handed over, the server's account is a
// plain member now, and the new owner took the access of its second PC. Neither does a PC that was taken out.
await post(`/v1/group/${t7.id}/allow`, { node: node(44), approve: true }, typedE, pcOf(41));
const h = await account("h@example.com", 8);
const j = await account("j@example.com", 9);
const t9 = await post("/v1/group/create", { name: "Дев'ята", callsign: "Г" }, h);
const hub9 = { node: node(51), key: key(51), endpoints: ["1.2.3.4:51847"] };
assert.equal((await post(`/v1/group/${t9.id}/hub`, { ...hub9, ssh: ssh(51), meet: box(51), v: "2.2.0" }, h, pcOf(51))).status, 200);
assert.equal((await post(`/v1/group/${t9.id}/station`, told(52), h, pcOf(52))).status, 200, "his second PC, the password just typed");
assert.equal((await post(`/v1/group/${t9.id}/station`, told(54), h, pcOf(54))).status, 200);
await post("/v1/group/join", { code: t9.code, callsign: "Й", station: told(53) }, j, pcOf(53));
await post(`/v1/group/${t9.id}/decide`, { account: idOf(j), approve: true }, h, pcOf(51));
assert.equal((await post(`/v1/group/${t9.id}/owner`, { account: idOf(j) }, h, pcOf(51))).status, 200);
assert.equal((await post(`/v1/group/${t9.id}/unstation`, { node: node(52), bar: true }, j, pcOf(53))).status, 200);
assert.equal((await post(`/v1/group/${t9.id}/unstation`, { node: node(54) }, j, pcOf(53))).status, 200);
for (const n of [52, 54]) {
  const takes = await post(`/v1/group/${t9.id}/hub`, { node: node(n), key: key(n), endpoints: ["1.2.3.4:5"], ssh: ssh(n), meet: box(n) }, h, pcOf(n));
  assert.deepEqual([takes.status, takes.error], [403, "barred"]);
}
assert.equal((await group(t9.id, h)).hub.key, key(51));
// the server moves to another key only by a station that proved itself, or right after the password
later(700);
const moved = await post(`/v1/group/${t9.id}/hub`, { node: node(57), key: key(57), endpoints: ["1.2.3.4:5"] }, h, pcOf(57));
assert.deepEqual([moved.status, moved.error], [403, "password"]);
// … and who the server is (its mailbox, its SSH key) only by the server's own proven word: another PC of the account
// does not speak for it, however lately the password was typed
const typedH = (await post("/v1/account/login", { email: "h@example.com", authKey: "8".repeat(64) })).session;
await post(`/v1/group/${t9.id}/hub`, { ...hub9, ssh: ssh(58), meet: box(58) }, typedH, node(51) + "." + secret(58));
assert.deepEqual([(await group(t9.id, h)).hub.ssh, (await group(t9.id, h)).hub.meet], [ssh(51), box(51)]);
// «Вийти на всіх інших ПК» pressed on a PC while the group's server is ANOTHER PC of the account: the answer says so
// (the station tells him that PC keeps its access), also when no station left by it; on the server's PC there is
// nothing to say
const room9 = env.GROUPS.get(env.GROUPS.idFromName("g:" + t9.id));
const told9 = await room9.dropOthers(idOf(h), node(57));
assert.deepEqual([told9.mine, told9.here], [true, false]);
const behind9 = await room9.dropOthers(idOf(h), node(51));
assert.deepEqual([behind9.mine, behind9.here], [true, true], "only that it has not taken the last one off yet");
const raw9 = await room9.ctx.storage.get("g");
await room9.ctx.storage.put("g", { ...raw9, hub: { ...raw9.hub, applied: raw9.passwordGen } });
assert.equal(await room9.dropOthers(idOf(h), node(51)), null);
await room9.ctx.storage.put("g", raw9);
// The account's key belongs to the account, not to a PC: the member's only PC is gone (taken out), and his camera
// still wants his account's key, so signing in on a new PC opens it
const k = await account("k@example.com", 2);
const kKey = "ssh-ed25519 " + Buffer.alloc(51, 99).toString("base64");
await post("/v1/group/join", { code: t9.code, callsign: "К", station: { ...told(61), acc: kKey } }, k, pcOf(61));
await post(`/v1/group/${t9.id}/decide`, { account: idOf(k), approve: true }, j, pcOf(53));
assert.equal((await post(`/v1/group/${t9.id}/camera`, { camera: sha("camera-k"), name: "Хвіст" }, k, pcOf(61))).status, 200);
assert.equal((await post(`/v1/group/${t9.id}/unstation`, { node: node(61) }, k, pcOf(61))).status, 200);
const forK = await post(`/v1/group/${t9.id}/access`, { camera: sha("camera-k") }, j, pcOf(53));
assert.equal(forK.own.length, 1);
assert.equal(forK.own[0].split(" ").slice(0, 2).join(" "), kKey);
console.log("group worker (review 4): ok");

// --- review 5 -------------------------------------------------------------------------------------------------------
const accKey = (n) => "ssh-ed25519 " + Buffer.alloc(51, 100 + n).toString("base64");
const accName = (key_) => sha("uh-account-key\n" + key_).slice(0, 10);
const as = (n, age = 0) => ({ node: node(n), secret: secret(n), age });
// «Забрати доступ» takes a PC's own key. The camera is that person's own: his ACCOUNT's key stays wanted on it, and
// it is among what the camera keeps when he is removed with it.
assert.equal((await post(`/v1/group/${t9.id}/station`, { ...told(62), acc: kKey }, k, pcOf(62))).status, 200);
assert.equal((await post(`/v1/group/${t9.id}/unstation`, { node: node(62), bar: true }, j, pcOf(53))).status, 200);
const barredK = await post(`/v1/group/${t9.id}/access`, { camera: sha("camera-k") }, j, pcOf(53));
assert.equal(barredK.own.length, 1, "his own camera still opens to his account");
assert.equal(barredK.stations.some((s) => s.node === node(62)), false, "the PC's own key is off it");
assert.deepEqual((await group(t9.id, j)).barred.find((b) => b.node === node(62)).ans, [accName(kKey)]);
const removedK = await room9.act(idOf(j), "remove", { account: idOf(k) }, as(53));
assert.equal(removedK.status, 200);
assert.deepEqual(removedK.body.kept[sha("camera-k")], [accName(kKey)], "the camera leaves with him, his account's key on it");

// «Вийти на всіх інших ПК» pressed first: the PCs it takes out are marked like those taken out one by one (they know
// the account's key), with every name that key has or had in the group.
const m = await account("m@example.com", 6);
const n = await account("n@example.com", 7);
const t10 = await post("/v1/group/create", { name: "Десята", callsign: "М" }, m);
const hub10 = { node: node(71), key: key(71), endpoints: ["1.2.3.4:51847"], ssh: ssh(71), meet: box(71), v: "2.2.0" };
assert.equal((await post(`/v1/group/${t10.id}/hub`, { ...hub10, acc: accKey(1) }, m, pcOf(71))).status, 200);
assert.equal((await post(`/v1/group/${t10.id}/station`, told(72), m, pcOf(72))).status, 200);
assert.equal((await post(`/v1/group/${t10.id}/hub`, { ...hub10, acc: accKey(2) }, m, pcOf(71))).status, 200);
const room10 = env.GROUPS.get(env.GROUPS.idFromName("g:" + t10.id));
assert.equal((await room10.dropOthers(idOf(m), node(71))).here, true);
const rec72 = (await group(t10.id, m)).removed.find((r) => r.node === node(72));
assert.deepEqual([rec72.off, rec72.key, rec72.ans], [true, key(72), [accName(accKey(2)), accName(accKey(1))]]);
// The cloud remembers as many names of the account's key from before as a station keeps keys (key_history.KEEP = 8).
for (let i = 3; i <= 12; i += 1) await post(`/v1/group/${t10.id}/hub`, { ...hub10, acc: accKey(i) }, m, pcOf(71));
const kept10 = (await room10.group()).members[idOf(m)];
assert.deepEqual([kept10.an, kept10.olds.length, kept10.olds.at(0)], [accName(accKey(12)), 8, accName(accKey(4))]);

// A camera's own account that has said no account key: for HIS camera the group is not whole (the key with no name
// may be the only one he has), for another's it is.
await post("/v1/group/join", { code: t10.code, callsign: "Н", station: told(73) }, n, pcOf(73));
assert.equal((await post(`/v1/group/${t10.id}/decide`, { account: idOf(n), approve: true }, m, pcOf(71))).status, 200);
await post(`/v1/group/${t10.id}/camera`, { camera: sha("camera-n"), name: "Хвіст" }, n, pcOf(73));
await post(`/v1/group/${t10.id}/camera`, { camera: sha("camera-m"), name: "Ніс" }, m, pcOf(71));
const whole10 = async (name) => (await post(`/v1/group/${t10.id}/access`, { camera: sha(name) }, m, pcOf(71))).whole;
assert.deepEqual([await whole10("camera-m"), await whole10("camera-n")], [true, false]);
assert.equal((await post(`/v1/group/${t10.id}/station`, { ...told(73), acc: accKey(20), known: true }, n, pcOf(73))).status, 200);
assert.equal(await whole10("camera-n"), true);

// A station's first word about itself (a PC of a station before, updated): said by that PC, and an ordinary update
// asks nothing, however old the session. Another PC does not say it for it.
for (const pc of [74, 76]) assert.equal((await post(`/v1/group/${t10.id}/station`, { node: node(pc), wgKey: key(pc), name: "Старий" }, n, pcOf(pc))).status, 200);
later(700);
const first = (token, pc, of = 74) => post(`/v1/group/${t10.id}/station`, { ...told(of), known: true }, token, pc).then((r) => r.error || r.status);
assert.equal(await first(await justTyped(n), node(73) + "." + secret(74)), "password", "another PC does not speak for it");
assert.equal(await first(n, pcOf(74)), 200, "the update: no password asked");
assert.equal(await first(n, pcOf(74)), 200, "said once, it proves itself");
// While a PC of that account is taken out of the group (it may still hold a session of the account), a first word is
// taken only right after the password was typed on the PC that says it.
assert.equal((await post(`/v1/group/${t10.id}/unstation`, { node: node(74) }, n, pcOf(73))).status, 200);
assert.equal(await first(n, pcOf(76), 76), "password", "a session from before speaks for no PC now");
assert.equal(await first(await justTyped(n), pcOf(76), 76), 200);

// What only the owner may do: from a PC that proves it is in the group, or right after the password; a session a PC
// still has from before does none of it. From his PC in the group nothing is asked, however old the session.
for (const [action, body] of [
  ["code", {}],
  ["decide", { account: idOf(n), approve: true }],
  ["remove", { account: idOf(n) }],
  ["owner", { account: idOf(n) }],
  ["allow", { node: node(74), approve: true }],
  ["service", { url: "" }],
  ["delete", { everyone: true }],
  ["unstation", { node: node(73), bar: true }],
  ["uncamera", { camera: sha("camera-n") }],
]) {
  const said = await post(`/v1/group/${t10.id}/${action}`, body, m);
  assert.deepEqual([action, said.status, said.error], [action, 403, "password"]);
}
assert.equal((await post(`/v1/group/${t10.id}/delete`, { everyone: true }, m, null)).error, "password", "nor with no PC named");
assert.equal((await post(`/v1/group/${t10.id}/code`, {}, m, pcOf(71))).status, 200);
assert.equal((await post(`/v1/group/${t10.id}/code`, {}, await justTyped(m))).status, 200);
assert.equal((await post(`/v1/group/${t10.id}/me`, { callsign: "М2" }, m)).status, 200, "one's own things are not the owner's");
// The group's server that said its mailbox is spoken for by that PC alone: its address and what it has applied too.
const lied = await post(`/v1/group/${t10.id}/hub`, { node: node(71), key: key(71), endpoints: ["6.6.6.6:1"], applied: 99 }, await justTyped(m), pcOf(74));
assert.deepEqual([lied.status, lied.error], [403, "station"]);
assert.deepEqual((await group(t10.id, m)).hub.endpoints, ["1.2.3.4:51847"]);
assert.equal((await post(`/v1/group/${t10.id}/hub`, { ...hub10, endpoints: ["1.2.3.5:51847"] }, m, pcOf(71))).status, 200);
// A group just made: its first server is said with nothing typed (nobody was taken out of it). A server that has said
// no mailbox (a station before) says its first one with nothing typed too, from the PC that names the server's place.
const t11 = await post("/v1/group/create", { name: "Одинадцята", callsign: "М" }, m);
const hub11 = { node: node(75), key: key(75), endpoints: ["1.2.3.4:51847"] };
assert.equal((await post(`/v1/group/${t11.id}/hub`, hub11, m, pcOf(75))).status, 200);
assert.equal((await post(`/v1/group/${t11.id}/hub`, { ...hub11, ssh: ssh(75), meet: box(75) }, m, pcOf(71))).error, "password", "not from another PC");
assert.equal((await post(`/v1/group/${t11.id}/hub`, { ...hub11, ssh: ssh(75), meet: box(75) }, m, pcOf(75))).status, 200);
assert.equal((await get("/v1/group/" + t11.id, m, pcOf(75))).status, 200);

// --- review 6 -------------------------------------------------------------------------------------------------------
// N1. A PC that was taken out still holds a session of the account. It does not end the group and does not free the
// account's cameras with it: only a PC that proves itself, or right after the password. With no PC taken out both
// stay as they were (a plain exit and a camera's reset ask nothing).
const p = await account("p@example.com", 1);
const t12 = await post("/v1/group/create", { name: "Дванадцята", callsign: "П" }, p);
const hub12 = { node: node(91), key: key(91), endpoints: ["1.2.3.4:51847"], ssh: ssh(91), meet: box(91), v: "2.2.0" };
assert.equal((await post(`/v1/group/${t12.id}/hub`, hub12, p, pcOf(91))).status, 200);
assert.equal((await post(`/v1/group/${t12.id}/station`, told(92), p, pcOf(92))).status, 200);
assert.equal((await post(`/v1/group/${t12.id}/camera`, { camera: sha("camera-p"), name: "Ніс" }, p, pcOf(91))).status, 200);
assert.equal((await post(`/v1/group/${t12.id}/camera`, { camera: sha("camera-q"), name: "Хвіст" }, p, pcOf(91))).status, 200);
later(900);
// nobody taken out: the account's camera is freed with nothing asked, from a PC that proves nothing too
assert.equal((await post("/v1/group/release", { cameras: [sha("camera-q")] }, p)).status, 200);
assert.equal((await post(`/v1/group/${t12.id}/unstation`, { node: node(92) }, p, pcOf(91))).status, 200);
for (const pc of [pcOf(92), undefined, null]) {
  assert.equal((await post(`/v1/group/${t12.id}/leave`, {}, p, pc)).error, "password", "the group is not ended by it");
  assert.equal((await post("/v1/group/release", { cameras: [sha("camera-p")] }, p, pc)).error, "password", "nor its camera freed");
}
assert.deepEqual((await group(t12.id, p, pcOf(91))).cameras.map((c) => c.name), ["Ніс"]);
// … nor put a camera into it (at once, or by a one-time word for the camera), nor a new call sign or shared data
const before12 = JSON.stringify(await group(t12.id, p, pcOf(91)));
for (const pc of [pcOf(92), undefined]) {
  for (const more of [{}, { bind: true }]) {
    const put12 = await post(`/v1/group/${t12.id}/camera`, { camera: sha("camera-s"), name: "Чужа", ...more }, p, pc);
    assert.deepEqual([put12.status, put12.error, put12.word], [403, "password", undefined], JSON.stringify(more));
  }
  assert.equal((await post(`/v1/group/${t12.id}/me`, { callsign: "Інший" }, p, pc)).error, "password");
  assert.equal((await post(`/v1/group/${t12.id}/data`, { kind: "settings", value: { a: 1 } }, p, pc)).status, 403);
}
assert.equal(JSON.stringify(await group(t12.id, p, pcOf(91))), before12, "the group is as it was");
// the PC that is in the group, or any PC right after the password: as before
assert.equal((await post(`/v1/group/${t12.id}/camera`, { camera: sha("camera-s"), name: "Крило" }, p, pcOf(91))).status, 200);
assert.equal((await post(`/v1/group/${t12.id}/uncamera`, { camera: sha("camera-s") }, p, pcOf(91))).status, 200);
assert.equal((await post(`/v1/group/${t12.id}/me`, { callsign: "П" }, await justTyped(p))).status, 200);
// N6. … nor says the account's first key
assert.equal((await post(`/v1/group/${t12.id}/hub`, { ...hub12, name: "x" }, p, pcOf(91))).status, 200);
const said12 = await post(`/v1/group/${t12.id}/station`, { node: node(91), wgKey: key(91), name: "ПК", acc: accKey(40), known: true }, p, NOBODY);
assert.ok(!(await env.GROUPS.get(env.GROUPS.idFromName("g:" + t12.id)).group()).members[idOf(p)].acc, "said by no proven PC: " + said12.status);
// the server PC itself (proven), and any PC right after the password: as before
assert.equal((await post("/v1/group/release", { cameras: [sha("camera-p")] }, p, pcOf(91))).status, 200);
const left12 = await post(`/v1/group/${t12.id}/leave`, {}, await justTyped(p), null);
assert.equal(left12.status, 200);
assert.ok(!(await get("/v1/group/mine", p)).groups.some((g_) => g_.id === t12.id), "alone in it: the group is gone");

// N3. A removal recorded by the cloud of a station before says neither how the PC left nor which keys it may know:
// such a PC counts as taken out, until its account closes its other sessions; the keys there were are written into
// the record then (the owner's line compares the cameras with them).
const t13 = await post("/v1/group/create", { name: "Тринадцята", callsign: "П" }, p);
const hub13 = { node: node(93), key: key(93), endpoints: ["1.2.3.4:51847"], ssh: ssh(93), meet: box(93), v: "2.2.0" };
assert.equal((await post(`/v1/group/${t13.id}/hub`, { ...hub13, acc: accKey(50) }, p, pcOf(93))).status, 200);
assert.equal((await post(`/v1/group/${t13.id}/camera`, { camera: sha("camera-r"), name: "Ніс" }, p, pcOf(93))).status, 200);
const room13 = env.GROUPS.get(env.GROUPS.idFromName("g:" + t13.id));
const raw13 = await room13.ctx.storage.get("g");
raw13.removed = [{ node: node(95), account: idOf(p), at: Date.now() - 1000 }];
await room13.ctx.storage.put("g", raw13);
later(900);
assert.equal((await post(`/v1/group/${t13.id}/leave`, {}, p)).error, "password", "a PC taken out before the update is one too");
assert.equal((await room13.dropOthers(idOf(p), node(93))), null, "no other PC of the account is in the group");
const rec95 = (await room13.group()).removed[0];
assert.deepEqual([rec95.ans, rec95.closed], [[accName(accKey(50))], true]);
// its sessions are closed now: nothing more is asked of the account's PCs because of it
assert.equal((await post(`/v1/group/${t13.id}/uncamera`, { camera: sha("camera-r") }, p)).status, 200);
Date.now = realNow;
console.log("group worker (review 6): ok");
