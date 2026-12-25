// Checks of box.js without Cloudflare (python tools/test_meet_worker.py and CI run this when Node is there): the
// mailbox of the direct tunnels, the camera bound to its entry by a one-time word, and «who has to go».
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { database, loadWorker } from "./load_worker.mjs";

const mod = await loadWorker();
const mail = [];
let turnAsked = 0;
globalThis.fetch = async (url, init) => {
  if (String(url).startsWith("https://rtc.live.cloudflare.com/")) {
    turnAsked += 1;
    return new Response(JSON.stringify({ iceServers: { urls: ["turn:t"], username: "u", credential: "c" } }), { status: 201 });
  }
  mail.push(JSON.parse(init.body));
  return new Response("{}", { status: 201 });
};
const env = database(mod, { BREVO_API_KEY: "k", MAIL_FROM: "from@example.com" });

let caller = "1.1.1.1";
let clock = Date.now();
const realNow = Date.now;
Date.now = () => clock;
const later = (s) => (clock += s * 1000);

async function call(method, path, body, token) {
  const headers = { "cf-connecting-ip": caller, "x-uh-api": "3", "x-uh-station": "0000000000." + "x".repeat(24), ...(token ? { authorization: "Bearer " + token } : {}) };
  const response = await mod.default.fetch(
    new Request("https://m" + path, { method, headers, body: body === undefined ? undefined : JSON.stringify(body) }),
    env,
  );
  return { status: response.status, ...(await response.json()) };
}
const post = (path, body, token) => call("POST", path, body ?? {}, token);
// … as a PC that names itself: «<node>.<its mailbox secret>»
async function callAs(method, path, body, token, pc) {
  const headers = { "cf-connecting-ip": caller, "x-uh-api": "3", "x-uh-station": pc, authorization: "Bearer " + token };
  const response = await mod.default.fetch(new Request("https://m" + path, { method, headers, body: JSON.stringify(body) }), env);
  return { status: response.status, ...(await response.json()) };
}
const get = (path, token) => call("GET", path, undefined, token);
const sha = (text) => createHash("sha256").update(text).digest("hex");
const key = (n) => Buffer.alloc(32, n).toString("base64");
const node = (n) => sha(key(n)).slice(0, 10); // group_server.wg_node
const hash = (name) => sha("uh-device\n" + name);
// A device: its WireGuard key, the secret it made itself, and the id both give (src/app/meet.py hub_id_for).
const device = (n) => {
  const secret = "secret-of-device-" + String(n).padStart(4, "0");
  return { key: key(n), secret, id: sha("uh-meet-hub-2\n" + secret + "\n" + key(n)).slice(0, 32) };
};
const look = (d, body = {}, from = "") => {
  if (from) caller = from;
  return post("/v1/look/" + d.id, { key: d.key, ...body }, d.secret);
};
async function account(email, n) {
  await post("/v1/account/signup", { email });
  const code = mail.at(-1).textContent.match(/: ([2-9A-Z]{8})\n/)[1];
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
// what the account sees of the group: the Worker's own read (the same view; over the API a station proves itself)
const group = async (id, token) => (await env.GROUPS.get(env.GROUPS.idFromName("g:" + id)).read(token.split(".")[0], -1)).body.group;

// --- an id that proves itself ---------------------------------------------------------------------------------
const A = device(1), B = device(2), C = device(3);
assert.equal((await post("/v1/look/" + A.id, { key: A.key })).status, 401, "no secret");
assert.equal((await post("/v1/look/" + A.id, { key: A.key }, B.secret)).status, 403, "another secret");
assert.equal((await post("/v1/look/" + A.id, { key: B.key }, A.secret)).status, 403, "another key");
assert.equal((await post("/v1/look/" + A.id, { key: "nope" }, A.secret)).status, 400);
assert.equal((await post("/v1/look/xyz", { key: A.key }, A.secret)).status, 404);
assert.equal((await get("/v1/look/" + A.id, A.secret)).status, 405);
assert.equal((await look(A, { want: "x" })).status, 400);
assert.equal((await look(A, { want: Array.from({ length: 33 }, (_, i) => sha("w" + i).slice(0, 32)) })).status, 400);
assert.equal((await look(A, { rec: { big: "x".repeat(2100) } })).status, 400);
let seen = await look(A, {}, "1.1.1.1");
assert.equal(seen.status, 200);
assert.equal(seen.ip, "1.1.1.1");
assert.deepEqual(seen.letters, []);

// --- letters: only between two ends that want each other ------------------------------------------------------
// A wants B, B is not there yet: nothing reaches B's box.
await look(A, { rec: { port: 51847 }, want: [B.id] }, "1.1.1.1");
// B switches on and wants A: its letter is in A's box at once, and A answers with its own in its next look.
seen = await look(B, { rec: { port: 40000 }, want: [A.id] }, "2.2.2.2");
assert.deepEqual(seen.letters, [], "A's letter was refused before B wanted it");
seen = await look(A, { rec: { port: 51847 }, want: [B.id] }, "1.1.1.1");
assert.equal(seen.letters.length, 1);
assert.deepEqual({ from: seen.letters[0].from, rec: seen.letters[0].rec, ip: seen.letters[0].ip }, { from: B.id, rec: { port: 40000 }, ip: "2.2.2.2" });
seen = await look(B, { rec: { port: 40000 }, want: [A.id] }, "2.2.2.2");
assert.deepEqual(seen.letters.map((l) => [l.from, l.rec.port, l.ip]), [[A.id, 51847, "1.1.1.1"]]);

// A stranger who knows both ids: wanted by nobody, fills nothing and reads nothing.
seen = await look(C, { rec: { port: 1 }, want: [A.id, B.id] }, "3.3.3.3");
assert.deepEqual(seen.letters, []);
assert.equal((await look(A, { rec: { port: 51847 }, want: [B.id] }, "1.1.1.1")).letters.length, 1);

// An unchanged record is not written again; a changed one (here: the address) is, at once.
const stored = () => env.WHERE.get("box:" + B.id).ctx.storage.data.get("l:" + A.id);
const before = stored().at;
later(60);
await look(A, { rec: { port: 51847 }, want: [B.id] }, "1.1.1.1");
assert.equal(stored().at, before, "no second letter for the same record");
await look(A, { rec: { port: 51847 }, want: [B.id] }, "1.1.1.9");
assert.equal(stored().ip, "1.1.1.9");
assert.ok(stored().at > before);
// …and again after 30 min, so a letter (valid 1 h) of a living device never lapses.
const moved = stored().at;
later(31 * 60);
await look(A, { rec: { port: 51847 }, want: [B.id] }, "1.1.1.9");
assert.ok(stored().at > moved);
// A device that fell silent: its letter is gone after an hour.
later(61 * 60);
assert.deepEqual((await look(B, { want: [A.id] }, "2.2.2.2")).letters, []);
// B no longer wants A: A's next letter is refused, and what lay there is dropped.
await look(A, { rec: { port: 51847 }, want: [B.id] }, "1.1.1.2");
assert.equal((await look(B, { want: [A.id] }, "2.2.2.2")).letters.length, 1);
assert.equal((await look(B, {}, "2.2.2.2")).letters.length, 1, "«want» not said: as before");
assert.deepEqual((await look(B, { want: [] }, "2.2.2.2")).letters, []);
assert.equal(stored(), undefined);

// The limit is per device, not per address: one camera that asks too often does not lock out its neighbour.
caller = "7.7.7.7";
later(120);
let last = 0;
for (let i = 0; i < 61; i += 1) last = (await look(A)).status;
assert.equal(last, 429);
assert.equal((await look(B)).status, 200, "another device behind the same address");
later(61);
assert.equal((await look(A)).status, 200);

// --- the camera bound to its entry by a one-time word ---------------------------------------------------------
const owner = await account("owner@example.com", 1);
const pilot = await account("pilot@example.com", 2);
const other = await account("other@example.com", 3);
const idOf = (session) => session.split(".")[0];
caller = "1.1.1.1";
const made = await post("/v1/group/create", { name: "Альфа", callsign: "Сокіл" }, owner);
const gid = made.id;
assert.equal((await post(`/v1/group/${gid}/station`, { node: node(11), wgKey: key(11), name: "ПК власника" }, owner)).status, 200);
assert.equal((await post(`/v1/group/${gid}/station`, { node: node(12), wgKey: key(12), name: "Ноут власника" }, owner)).status, 200);
await post("/v1/group/join", { code: made.code, callsign: "Грім", station: { node: node(21), wgKey: key(21), name: "ПК" } }, pilot);
assert.equal((await post(`/v1/group/${gid}/decide`, { account: idOf(pilot), approve: true }, owner)).status, 200);
assert.equal((await post(`/v1/group/${gid}/station`, { node: node(22), wgKey: key(22), name: "Другий ПК" }, pilot)).status, 200);

// A station of 2.1.49 (no «bind»): as before, no word, the entry at once.
const OLD = hash("old-camera");
let put = await post(`/v1/group/${gid}/camera`, { camera: OLD, aliases: [], name: "Стара" }, owner);
assert.equal(put.status, 200);
assert.equal(put.word, undefined);
assert.equal((await group(gid, owner)).cameras.length, 1);

// A new camera with «bind»: a word, and nothing in the group until the camera itself says it.
const CAM = hash("camera-1");
const cam = device(50);
put = await post(`/v1/group/${gid}/camera`, { camera: CAM, aliases: [hash("mac-1")], name: "Дрон", bind: true }, owner);
assert.equal(put.status, 200);
assert.equal(put.pending, true);
assert.match(put.word, /^[0-9a-f]{32}$/);
assert.equal((await group(gid, owner)).cameras.length, 1, "not in the group before the camera's word");
// An entry no camera confirmed blocks nobody: another account asks for the same camera and gets its own word.
const og = (await post("/v1/group/create", { name: "Інша", callsign: "Чужий" }, other)).id;
const rival = await post(`/v1/group/${og}/camera`, { camera: CAM, name: "Моя", bind: true }, other);
assert.equal(rival.status, 200);
assert.equal(rival.pending, true);
// Nobody can name the camera's id and key in a request.
await post(`/v1/group/${gid}/camera`, { camera: OLD, name: "Стара 2", meet: C.id, wg: C.key }, owner);
assert.equal((await group(gid, owner)).cameras[0].meet, undefined);
// A wrong word binds nothing.
assert.equal((await look(cam, { word: "0".repeat(32) })).bound, false);
assert.equal((await look(cam, { word: "short" })).status, 400);
// The camera says the word: its entry gets the camera's own id and key.
seen = await look(cam, { word: put.word, have: [] }, "5.5.5.5");
assert.equal(seen.bound, true);
let cameras = (await group(gid, pilot)).cameras;
let entry = cameras.find((c) => c.id === CAM);
assert.deepEqual({ owner: entry.owner, name: entry.name, meet: entry.meet, wg: entry.wg }, { owner: idOf(owner), name: "Дрон", meet: cam.id, wg: cam.key });
// The word works once; the rival's word comes too late: the camera is its account's now.
assert.equal((await look(device(51), { word: put.word })).bound, false);
assert.equal((await look(device(52), { word: rival.word })).bound, false);
assert.equal((await group(og, other)).cameras.length, 0);
assert.equal((await post(`/v1/group/${og}/camera`, { camera: CAM, name: "Моя", bind: true }, other)).status, 409);
assert.equal((await post(`/v1/group/${og}/camera`, { camera: hash("mac-1"), name: "Моя" }, other)).status, 409, "by its MAC too");
// A word that lay for more than 10 minutes is worth nothing.
const slow = await post(`/v1/group/${gid}/camera`, { camera: hash("camera-slow"), name: "Повільна", bind: true }, owner);
later(11 * 60);
assert.equal((await look(device(53), { word: slow.word })).bound, false);
assert.equal((await group(gid, owner)).cameras.length, 2);
// An entry of 2.1.48 is confirmed at the next preparation: it stays where it is and gets its id and key.
const oldCam = device(54);
put = await post(`/v1/group/${gid}/camera`, { camera: OLD, name: "Стара", bind: true }, owner);
assert.equal(put.pending, undefined);
assert.equal(put.id, OLD);
assert.equal((await look(oldCam, { word: put.word })).bound, true);
assert.equal((await group(gid, owner)).cameras.find((c) => c.id === OLD).meet, oldCam.id);
// A station of 2.1.49 renames a bound camera: what the camera confirmed stays.
assert.equal((await post(`/v1/group/${gid}/camera`, { camera: CAM, aliases: [hash("mac-1")], name: "Дрон 1" }, owner)).status, 200);
entry = (await group(gid, owner)).cameras.find((c) => c.id === CAM);
assert.deepEqual([entry.name, entry.meet, entry.wg], ["Дрон 1", cam.id, cam.key]);

// --- who has to go ---------------------------------------------------------------------------------------------
const all = [node(11), node(12), node(21), node(22)].sort();
const stray = node(99); // written onto the camera past the cloud
// Everybody is in the group: nobody goes. What the camera said is kept with its entry.
seen = await look(cam, { have: all });
assert.equal(seen.status, 200);
assert.equal(seen.gone, undefined);
entry = (await group(gid, owner)).cameras.find((c) => c.id === CAM);
assert.deepEqual(entry.said.have, all);
// A station added past the cloud goes.
assert.deepEqual((await look(cam, { have: [...all, stray] })).gone, [stray]);
// A device that is not a camera of any group, and the same camera under another secret: no answer about anybody.
assert.equal((await look(A, { have: [stray, node(11)] })).gone, undefined);
assert.equal((await look({ ...device(50), secret: "another-secret-of-device", id: sha("uh-meet-hub-2\nanother-secret-of-device\n" + key(50)).slice(0, 32) }, { have: [stray, node(11)] })).gone, undefined);

// One PC taken off: only it goes, the person's other PC stays. The station sees the camera's own word after it.
later(5);
const versionBefore = (await group(gid, owner)).version;
assert.equal((await post(`/v1/group/${gid}/unstation`, { node: node(22) }, await justTyped(owner))).status, 200);
const removedAt = (await group(gid, owner)).removed.at(-1).at;
assert.deepEqual((await look(cam, { have: all })).gone, [node(22)]);
later(5);
const left = all.filter((n) => n !== node(22));
assert.equal((await look(cam, { have: left })).gone, undefined);
let g = await group(gid, owner);
entry = g.cameras.find((c) => c.id === CAM);
assert.deepEqual(entry.said.have, left);
assert.ok(entry.said.after === removedAt && g.version > versionBefore, "«доступ забрано ✓»: said after the removal");
// A list that keeps changing back and forth costs the group one write a minute, not one a look.
const busy = g.version;
for (let n = 0; n < 6; n += 1) await look(cam, { have: n % 2 ? left : [...left, stray].sort() });
assert.ok((await group(gid, owner)).version - busy <= 1, "at most the one that only lost somebody");
later(61);
await look(cam, { have: left });
g = await group(gid, owner);
// The same answer again and again costs no write of the group.
const quiet = g.version;
await look(cam, { have: left });
assert.equal((await group(gid, owner)).version, quiet);

// A person removed: all their PCs go. Also a month later, with the camera off all that time: nothing lapses.
assert.equal((await post(`/v1/group/${gid}/remove`, { account: idOf(pilot) }, await justTyped(owner))).status, 200);
later(30 * 24 * 3600);
assert.deepEqual((await look(cam, { have: all })).gone, [node(21), node(22)].sort());
// Never everybody: a camera that holds only removed stations keeps them (a fault here must not empty a camera).
assert.equal((await look(cam, { have: [node(21)] })).gone, undefined);
assert.equal((await look(cam, { have: [node(21), stray] })).gone, undefined);
// The group cannot be read: no answer about anybody, the look itself still works.
const groups = env.GROUPS;
env.GROUPS = { idFromName: groups.idFromName, get: () => ({ camera: async () => { throw new Error("down"); } }) };
seen = await look(cam, { have: all });
assert.equal(seen.status, 200);
assert.equal(seen.gone, undefined);
env.GROUPS = groups;

// The camera is taken out of its group: the stations of its own account stay, the others go.
const guest = await account("guest@example.com", 4);
await post("/v1/group/join", { code: (await group(gid, owner)).code, callsign: "Гість", station: { node: node(31), wgKey: key(31), name: "ПК" } }, guest);
assert.equal((await post(`/v1/group/${gid}/decide`, { account: idOf(guest), approve: true }, await justTyped(owner))).status, 200);
const mine = [node(11), node(12)].sort();
assert.equal((await look(cam, { have: [...mine, node(31)] })).gone, undefined);
assert.equal((await post(`/v1/group/${gid}/uncamera`, { camera: CAM }, owner)).status, 200);
later(30 * 24 * 3600);
assert.deepEqual((await look(cam, { have: [...mine, node(31)].sort() })).gone, [node(31)]);
// Back in a group (a new word at the next preparation): the group decides again.
put = await post(`/v1/group/${gid}/camera`, { camera: CAM, name: "Дрон", bind: true }, owner);
assert.equal(put.pending, true);
assert.equal((await look(cam, { word: put.word })).bound, true);
assert.equal((await look(cam, { have: [...mine, node(31)].sort() })).gone, undefined);

// A guest's own camera in the group; the guest leaves: the camera goes with them and keeps only their PCs.
const GCAM = hash("guest-camera");
const gcam = device(60);
put = await post(`/v1/group/${gid}/camera`, { camera: GCAM, name: "Гостя", bind: true }, guest);
assert.equal((await look(gcam, { word: put.word })).bound, true);
assert.equal((await post(`/v1/group/${gid}/leave`, {}, guest)).status, 200);
assert.deepEqual((await look(gcam, { have: [node(11), node(31)].sort() })).gone, [node(11)]);
// …and the group's camera drops the guest's PC.
assert.deepEqual((await look(cam, { have: [...mine, node(31)].sort() })).gone, [node(31)]);
// The first look after a preparation carries the word AND the stations the camera has: both come in the one answer
// (the camera reads «bound» and «gone» wherever they stand; this is the order it gets them in).
assert.equal((await post(`/v1/group/${gid}/uncamera`, { camera: CAM }, owner)).status, 200);
put = await post(`/v1/group/${gid}/camera`, { camera: CAM, name: "Дрон", bind: true }, owner);
const both = await look(cam, { word: put.word, have: [...mine, node(31)].sort() });
assert.equal(both.bound, true);
assert.deepEqual(both.gone, [node(31)]);
assert.deepEqual(Object.keys(both).filter((k) => k === "bound" || k === "gone"), ["bound", "gone"]);

// The group is deleted for everyone: its camera keeps its own account's stations.
const g2 = await post("/v1/group/create", { name: "Друга", callsign: "Сокіл" }, owner);
const owner2 = (await post("/v1/account/login", { email: "owner@example.com", authKey: "1".repeat(64) })).session;
await post(`/v1/group/${g2.id}/station`, { node: node(11), wgKey: key(11), name: "ПК власника" }, owner2);
await post("/v1/group/join", { code: g2.code, callsign: "Гість", station: { node: node(31), wgKey: key(31), name: "ПК" } }, guest);
await post(`/v1/group/${g2.id}/decide`, { account: idOf(guest), approve: true }, owner2);
const cam2 = device(61);
put = await post(`/v1/group/${g2.id}/camera`, { camera: hash("camera-2"), name: "Друга", bind: true }, owner);
assert.equal((await look(cam2, { word: put.word })).bound, true);
assert.equal((await look(cam2, { have: [node(11), node(31)].sort() })).gone, undefined);
assert.equal((await post(`/v1/group/${g2.id}/delete`, { everyone: true }, owner2)).status, 200);
assert.deepEqual((await look(cam2, { have: [node(11), node(31)].sort() })).gone, [node(31)]);

// The camera's account is deleted: the same, though the cloud forgets whose the camera was.
const g3 = await post("/v1/group/create", { name: "Третя", callsign: "Гість" }, guest);
const guest3 = (await post("/v1/account/login", { email: "guest@example.com", authKey: "4".repeat(64) })).session;
await post(`/v1/group/${g3.id}/station`, { node: node(31), wgKey: key(31), name: "ПК" }, guest3);
await post("/v1/group/join", { code: g3.code, callsign: "Сокіл", station: { node: node(11), wgKey: key(11), name: "ПК власника" } }, owner);
await post(`/v1/group/${g3.id}/decide`, { account: idOf(owner), approve: true }, guest);
const cam3 = device(62);
put = await post(`/v1/group/${g3.id}/camera`, { camera: hash("camera-3"), name: "Третя", bind: true }, guest);
assert.equal((await look(cam3, { word: put.word })).bound, true);
assert.equal((await post("/v1/account/delete", { authKey: "4".repeat(64) }, guest)).status, 200);
assert.deepEqual((await look(cam3, { have: [node(11), node(31)].sort() })).gone, [node(11)]);

// The cloud's copy takes which camera a mailbox is, not its letters.
const snap = await env.WHERE.get("box:" + cam.id).snapshot();
assert.deepEqual(Object.keys(snap.data), ["cam"]);
assert.equal(snap.name, "box:" + cam.id);
assert.equal(await env.WHERE.get("box:" + B.id).snapshot(), null, "a station's mailbox holds nothing to copy");

// --- the group's server PC and ONE member PC (the smallest group there is) ----------------------------------------
// On a camera the server is the hub's end, never a station line: the camera names it by its key, whatever place the
// server has in the group. It counts as «somebody stays», so the one member PC can go.
const solo = await account("solo@example.com", 6);
const mate = await account("mate@example.com", 7);
const g4 = await post("/v1/group/create", { name: "Двоє", callsign: "Сам" }, solo);
assert.equal((await post(`/v1/group/${g4.id}/hub`, { node: node(72), key: key(70), endpoints: ["1.2.3.4:51847"] }, solo)).status, 200);
await post("/v1/group/join", { code: g4.code, callsign: "Друг", station: { node: node(71), wgKey: key(71), name: "Ноут" } }, mate);
assert.equal((await post(`/v1/group/${g4.id}/decide`, { account: idOf(mate), approve: true }, solo)).status, 200);
const cam4 = device(63);
put = await post(`/v1/group/${g4.id}/camera`, { camera: hash("camera-4"), name: "Двох", bind: true }, solo);
assert.equal((await look(cam4, { word: put.word })).bound, true);
const said4 = async () => (await group(g4.id, solo)).cameras[0].said;
const two = [node(70), node(71)].sort();
assert.equal((await look(cam4, { have: two, keys: two })).gone, undefined);
// Taken off while the drone is flown: the camera says what it has and that it flies; nobody goes, the cloud notes it.
later(5);
assert.equal((await post(`/v1/group/${g4.id}/unstation`, { node: node(71), bar: true }, solo)).status, 200);
seen = await look(cam4, { have: two, keys: two, fly: true });
assert.equal(seen.gone, undefined);
assert.deepEqual(await said4(), { have: two, keys: two, old: 0, fly: true, at: Math.floor(clock / 1000), after: Math.floor(clock / 1000) });
// Landed: now it goes, though it is the only station line on the camera.
later(5);
assert.deepEqual((await look(cam4, { have: two, keys: two })).gone, [node(71)]);
assert.equal((await said4()).fly, false, "that it has landed is kept at once: the owner's line goes by it");
// The tunnel end is off and the SSH key could not be removed: the camera says so, it is asked to go again.
later(5);
assert.deepEqual((await look(cam4, { have: [node(70)], keys: two })).gone, [node(71)]);
assert.deepEqual((await said4()).keys, two);
// All of it gone, and the list empty: the camera goes on saying what it holds.
later(5);
assert.equal((await look(cam4, { have: [node(70)], keys: [node(70)] })).gone, undefined);
assert.deepEqual([(await said4()).have, (await said4()).keys, (await said4()).fly], [[node(70)], [node(70)], false]);
// SSH keys with no name on them (written the older way) are counted: nobody can tell whose they are.
later(61);
await look(cam4, { have: [node(70)], keys: [], old: 2 });
assert.equal((await said4()).old, 2);
assert.equal((await look(cam4, { have: [node(70)], old: 65 })).status, 400);
assert.equal((await look(cam4, { have: [node(70)], fly: "yes" })).status, 400);
// A station leaves the group in any way: the group's cameras are told to ask at once who goes. The mark stays until
// the camera says what it holds; a look that says it is answered at once and needs no mark.
later(5);
assert.equal((await look(cam4)).ask, undefined, "nothing to ask about");
await post(`/v1/group/${g4.id}/allow`, { node: node(71), approve: true }, solo);
assert.equal((await look(cam4)).ask, undefined, "somebody came: nobody goes");
assert.equal((await post(`/v1/group/${g4.id}/unstation`, { node: node(71), bar: true }, solo)).status, 200);
later(3);
assert.equal((await look(cam4)).ask, true);
assert.equal((await look(cam4)).ask, true, "until it is answered");
seen = await look(cam4, { have: two, keys: two });
assert.deepEqual([seen.ask, seen.gone], [undefined, [node(71)]]);
assert.equal((await look(cam4)).ask, undefined);
// … also when the person himself is taken out, and when he leaves.
await post(`/v1/group/${g4.id}/allow`, { node: node(71), approve: true }, solo);
assert.equal((await post(`/v1/group/${g4.id}/remove`, { account: idOf(mate) }, solo)).status, 200);
later(3);
assert.equal((await look(cam4)).ask, true);
await look(cam4, { have: [node(70)], keys: [node(70)] });
// The question is answered only by a camera that may act on the answer: one that says it is flown keeps it for the
// landing (nobody goes in a flight), and so does one whose group could not be read.
const solo4 = (await post("/v1/account/login", { email: "solo@example.com", authKey: "6".repeat(64) })).session;
assert.equal((await post(`/v1/group/${g4.id}/station`, { node: node(73), wgKey: key(73), name: "Ще ноут" }, solo4)).status, 200);
assert.equal((await post(`/v1/group/${g4.id}/unstation`, { node: node(73) }, solo)).status, 200);
later(3);
assert.equal((await look(cam4)).ask, true);
seen = await look(cam4, { have: [node(70)], keys: [node(70)], fly: true });
assert.deepEqual([seen.ask, seen.gone], [undefined, undefined]);
assert.equal((await look(cam4)).ask, true, "still asked after the landing");
await look(cam4, { have: [node(70)], keys: [node(70)] });
assert.equal((await look(cam4)).ask, undefined);

// --- «whole»: only then may a camera drop the keys that bear no name ----------------------------------------------
// Every PC of the group and its server have said their own key, AND this camera holds each of them by name. A PC that
// is not updated yet logs in with a key that bears no name: while there is one, nothing is dropped.
const ssh = (n) => "ssh-ed25519 " + Buffer.alloc(51, n).toString("base64");
const says = (n, name = "ПК") => ({ node: node(n), wgKey: key(n), name, v: "2.1.51", ssh: ssh(n), meet: device(n).id });
const g6 = await post("/v1/group/create", { name: "Ціла", callsign: "Сам" }, solo);
const solo6 = (await post("/v1/account/login", { email: "solo@example.com", authKey: "6".repeat(64) })).session;
await post(`/v1/group/${g6.id}/station`, says(80), solo6);
await post(`/v1/group/${g6.id}/hub`, { node: node(80), key: key(80), endpoints: ["1.2.3.4:51847"], meet: device(80).id }, solo);
await post("/v1/group/join", { code: g6.code, callsign: "Друг", station: { node: node(81), wgKey: key(81), name: "Старий ноут" } }, mate);
await post(`/v1/group/${g6.id}/decide`, { account: idOf(mate), approve: true }, solo);
const cam6 = device(65);
put = await post(`/v1/group/${g6.id}/camera`, { camera: hash("camera-6"), name: "Ціла", bind: true }, solo);
assert.equal((await look(cam6, { word: put.word })).bound, true);
const pcs = [node(80), node(81)].sort();
const pc80 = node(80) + "." + device(80).secret;
const access6 = async () => (await callAs("POST", `/v1/group/${g6.id}/access`, { camera: hash("camera-6") }, solo, pc80)).whole;
assert.equal((await look(cam6, { have: pcs, keys: [], old: 2 })).whole, undefined, "nobody said a key yet");
assert.equal(await access6(), false);
// the server says its key; the member's PC is still on the version before
await callAs("POST", `/v1/group/${g6.id}/hub`, { node: node(80), key: key(80), endpoints: ["1.2.3.4:51847"], ssh: ssh(80), meet: device(80).id }, solo, pc80);
assert.equal((await look(cam6, { have: pcs, keys: [node(80)], old: 1 })).whole, undefined, "one PC has not said its key");
assert.equal(await access6(), false);
// it is updated and says it: the group is whole, the camera not yet (it does not hold that PC's key by name)
// (its first word: said by that PC itself, nothing asked)
assert.equal((await post(`/v1/group/${g6.id}/station`, { ...says(81), known: true }, mate)).error, "password");
assert.equal((await callAs("POST", `/v1/group/${g6.id}/station`, { ...says(81), known: true }, mate, node(81) + "." + "s".repeat(24))).status, 200);
// … but the camera's own account has said no key of its ACCOUNT yet: the key with no name on his camera may be the
// only one he has (review 5), so for his camera the group is not whole
assert.equal(await access6(), false);
assert.equal((await look(cam6, { have: pcs, keys: pcs, old: 1 })).whole, undefined);
const acc = (n) => "ssh-ed25519 " + Buffer.alloc(51, 200 + n).toString("base64");
const accName = (n) => sha("uh-account-key\n" + acc(n)).slice(0, 10);
await callAs("POST", `/v1/group/${g6.id}/station`, { ...says(80), acc: acc(1), known: true }, solo, pc80);
assert.equal(await access6(), true);
assert.equal((await look(cam6, { have: pcs, keys: [node(80)], old: 1 })).whole, undefined, "its named key is not on the camera yet");
assert.equal((await look(cam6, { have: pcs, keys: pcs, old: 1 })).whole, true);
// in a flight nothing is said of it
assert.equal((await look(cam6, { have: pcs, keys: pcs, old: 1, fly: true })).whole, undefined);
// a new PC that has said nothing yet: not whole again
const mate6 = (await post("/v1/account/login", { email: "mate@example.com", authKey: "7".repeat(64) })).session;
await post(`/v1/group/${g6.id}/station`, { node: node(82), wgKey: key(82), name: "Третій" }, mate6);
assert.equal((await look(cam6, { have: pcs, keys: pcs, old: 1 })).whole, undefined);
assert.equal(await access6(), false);

// --- the way back: a camera keeps the ACCOUNT's key of the account it belongs to -------------------------------------
// A station's own SSH key never leaves its PC. A PC set up anew signs in and has the account's key from the cloud:
// that key opens the account's own cameras (not anybody else's), so one PC lost or reinstalled never loses them.
await post(`/v1/group/${g6.id}/unstation`, { node: node(82) }, mate);
await callAs("POST", `/v1/group/${g6.id}/station`, { ...says(80), acc: acc(1), known: true }, solo, pc80);
const pc81 = node(81) + "." + device(81).secret;
await callAs("POST", `/v1/group/${g6.id}/station`, { ...says(81), acc: acc(2), known: true }, mate, pc81);
let list6 = await callAs("POST", `/v1/group/${g6.id}/access`, { camera: hash("camera-6") }, solo, pc80);
assert.deepEqual(list6.own, [`${acc(1)} uh-${accName(1)}`], "the camera is solo's: his account's key, not the member's");
const held6 = [...pcs, accName(1)].sort();
seen = await look(cam6, { have: pcs, keys: held6 });
assert.deepEqual([seen.gone, seen.whole], [undefined, true], "it is no station, and it stays");
// the member's account key on that camera is nobody's way back: it goes
assert.deepEqual((await look(cam6, { have: pcs, keys: [...held6, accName(2)].sort() })).gone, [accName(2)]);
// ONE key per account: a call that does not prove a station of that account changes nothing
await callAs("POST", `/v1/group/${g6.id}/station`, { ...says(80), acc: acc(3), known: true }, solo, pc81);
list6 = await callAs("POST", `/v1/group/${g6.id}/access`, { camera: hash("camera-6") }, solo, pc80);
assert.deepEqual(list6.own, [`${acc(1)} uh-${accName(1)}`]);
// «Вийти на всіх інших ПК» made the account's key anew. The old one stays on the camera until the camera itself
// holds the new one: at no moment is its owner without a key of his account there
await callAs("POST", `/v1/group/${g6.id}/station`, { ...says(80), acc: acc(3), known: true }, solo, pc80);
later(5);
assert.equal((await look(cam6, { have: pcs, keys: held6 })).gone, undefined, "the new one is not on it yet");
assert.deepEqual((await look(cam6, { have: pcs, keys: [...held6, accName(3)].sort() })).gone, [accName(1)]);
assert.equal((await look(cam6, { have: pcs, keys: [...pcs, accName(3)].sort() })).gone, undefined);
// a key that was the account's before is never its key again (a PC that has not got the new one says the old)
await callAs("POST", `/v1/group/${g6.id}/station`, { ...says(80), acc: acc(1), known: true }, solo, pc80);
list6 = await callAs("POST", `/v1/group/${g6.id}/access`, { camera: hash("camera-6") }, solo, pc80);
assert.deepEqual(list6.own, [`${acc(3)} uh-${accName(3)}`]);
// A new PC of an account gets its place only right after the password was typed on it (review 4)
later(700);
assert.deepEqual(await post(`/v1/group/${g6.id}/station`, says(83), solo).then((r) => [r.status, r.error]), [403, "password"]);
const typedSolo = (await post("/v1/account/login", { email: "solo@example.com", authKey: "6".repeat(64) })).session;
assert.equal((await post(`/v1/group/${g6.id}/station`, says(83), typedSolo)).status, 200);
// He takes that PC of his own out: its own key goes, the account's key stays his way back (a PC set up anew after
// that still gets in), and the record says which account key that PC knows
await callAs("POST", `/v1/group/${g6.id}/unstation`, { node: node(83) }, solo, pc80);
list6 = await callAs("POST", `/v1/group/${g6.id}/access`, { camera: hash("camera-6") }, solo, pc80);
assert.deepEqual(list6.own, [`${acc(3)} uh-${accName(3)}`]);
later(5);
assert.deepEqual((await look(cam6, { have: pcs, keys: [...pcs, node(83), accName(3)].sort() })).gone, [node(83)]);
const rec83 = (await group(g6.id, solo)).removed.find((r) => r.node === node(83));
assert.deepEqual([rec83.off, rec83.ans], [true, [accName(3), accName(1)]], "every key of the account that PC may know");
assert.equal((await group(g6.id, solo)).members.find((m) => m.id === idOf(solo)).an, accName(3));
// … and it does not walk back with the session it still has, under its old key or a new one
later(700);
assert.equal((await post(`/v1/group/${g6.id}/station`, says(83), typedSolo)).error, "password");
assert.equal((await post(`/v1/group/${g6.id}/station`, says(84), typedSolo)).error, "password");
// the camera leaves the group: its own account's stations and its way back stay on it
assert.equal((await post(`/v1/group/${g6.id}/uncamera`, { camera: hash("camera-6") }, solo)).error, "password", "not by a session alone now");
assert.equal((await post(`/v1/group/${g6.id}/uncamera`, { camera: hash("camera-6") }, await justTyped(solo))).status, 200);
assert.deepEqual((await look(cam6, { have: pcs, keys: [...pcs, accName(3)].sort() })).gone, [node(81)]);

// A mailbox nobody ever looked into is not made by the mark.
assert.equal((await look(device(69))).ask, undefined);
// A camera with no server and one station: that one never goes (nobody could come in any more).
const g5 = await post("/v1/group/create", { name: "Без сервера", callsign: "Сам" }, solo);
await post("/v1/group/join", { code: g5.code, callsign: "Друг", station: { node: node(71), wgKey: key(71), name: "Ноут" } }, mate);
await post(`/v1/group/${g5.id}/decide`, { account: idOf(mate), approve: true }, solo);
const cam5 = device(64);
put = await post(`/v1/group/${g5.id}/camera`, { camera: hash("camera-5"), name: "Одна", bind: true }, solo);
assert.equal((await look(cam5, { word: put.word })).bound, true);
await post(`/v1/group/${g5.id}/unstation`, { node: node(71), bar: true }, solo);
assert.equal((await look(cam5, { have: [node(71)], keys: [node(71)] })).gone, undefined);

// --- what nobody uses goes by itself ------------------------------------------------------------------------------
// A one-time word nobody said: gone a minute after its ten.
const wordless = await post(`/v1/group/${g4.id}/camera`, { camera: hash("camera-never"), name: "Ні", bind: true }, await justTyped(solo));
const wordName = "w:" + sha(wordless.word);
assert.equal(env.GROUPS.stored(wordName).size, 1);
later(9 * 60);
await env.GROUPS.ring(clock);
assert.equal(env.GROUPS.stored(wordName).size, 1, "still good");
later(3 * 60);
await env.GROUPS.ring(clock);
assert.equal(env.GROUPS.stored(wordName).size, 0);
assert.equal((await look(device(65), { word: wordless.word })).bound, false);
assert.equal((await group(g4.id, solo)).cameras.length, 1, "and its group is as it was");
// A mailbox nobody looked into for 30 days is emptied; one that is looked into stays; a camera's stays whatever.
const idle = device(66);
const busyBox = device(67);
await look(idle, { rec: { v: 1, port: 1 }, want: [busyBox.id] });
await look(busyBox, { rec: { v: 1, port: 2 }, want: [idle.id] });
assert.ok(env.WHERE.stored("box:" + idle.id).size > 0);
for (let day = 0; day < 31; day += 1) {
  later(24 * 3600);
  await look(busyBox);
  await env.WHERE.ring(clock);
}
assert.equal(env.WHERE.stored("box:" + idle.id).size, 0);
assert.ok(env.WHERE.stored("box:" + busyBox.id).size > 0);
assert.ok(env.WHERE.stored("box:" + cam4.id).has("cam"), "the camera was off all that time");
assert.equal((await look(cam4, { have: [node(70)], keys: [node(70)] })).status, 200);
assert.equal((await look(idle, { rec: { v: 1, port: 1 }, want: [busyBox.id] })).status, 200, "it simply starts again");

// --- the relay's credentials for a signed-in station of a group --------------------------------------------------
caller = "8.8.8.8";
assert.equal((await post("/v1/turn/" + A.id, {}, owner)).status, 501, "no TURN key: as before");
Object.assign(env, { TURN_KEY_ID: "id", TURN_KEY_API_TOKEN: "t" });
assert.equal((await post("/v1/turn/" + A.id, {}, owner)).status, 501, "a key, but nobody is named: nobody relays");
assert.equal(turnAsked, 0);
env.TURN_ACCOUNTS = "somebody@example.com";
assert.equal((await post("/v1/turn/" + A.id, {}, owner)).status, 501, "an account in a group that is not named");
env.TURN_ACCOUNTS = "somebody@example.com, OWNER@Example.com";
const turn = await post("/v1/turn/" + A.id, {}, owner);
assert.equal(turn.status, 200);
assert.equal(turn.iceServers.username, "u");
const loner = await account("loner@example.com", 5);
assert.equal((await post("/v1/turn/" + A.id, {}, loner)).status, 403, "an account in no group");
assert.equal((await post("/v1/turn/" + A.id, {}, idOf(owner) + "." + "0".repeat(64))).status, 401);
assert.equal(turnAsked, 1);

Date.now = realNow;
console.log("box worker: ok");
