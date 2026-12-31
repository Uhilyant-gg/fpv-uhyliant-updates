// Groups in the cloud (owner 2026-12-21, plan «акаунти і групи», step 3; spec
// docs/superpowers/specs/2026-12-21-cloud-account-group-server-design.md «Погоджена концепція» p.5–8, «Етап 2»;
// research docs/notes/groups-accounts.md «RESEARCH «POINT 8»», option «А»).
//
// Membership of a group lives here, not on a PC: who is in it (the owner and members: no other roles, owner
// 2026-12-23; a stored «admin» is a member, and a member is told «pilot», the word older stations know), the invitation code,
// join requests, the group's cameras (a camera belongs to ONE account and is in at most ONE group) and its stations.
// The group's network is still the owner's PC hub (WireGuard): that station follows this record and adds or takes off
// the member stations (src/app/cloud_groups.py). The cloud is never needed in flight and never acts on a drone: a
// station applies what changed here only on the ground (flight-safety rule of the plan).
//
// Every call: Authorization: Bearer <account id>.<session> (account.js). Answers are JSON; refusals {error}.
// GET  /v1/group/mine                          → {groups: [{id, name, role, cameras}], cameras}
//                                              groups[].cameras: the account's OWN cameras in that group (their ids, never
//                                              another member's); cameras: every key of every camera of the account.
//                                              A PC that has just signed in is in no group yet and may ask only this.
// POST /v1/group/create  {name, callsign}     → {id, code, version}
// POST /v1/group/join    {code, callsign, station?: {node, wgKey, name}}
//                                              → {id, name, state: "pending" | "member"} | 403 code | 409 full
// GET  /v1/group/<id>?since=N                  → {version, group}  (group null: nothing newer than N)
//                                                | 404 {state: "pending" | "declined" | "removed" | "none"} for non-members
// POST /v1/group/<id>/<action>  body below     → {version} (and what the action gives)
//   decide   {account, approve}        owner: a join request
//   remove   {account}                 owner: anyone but himself → {code}: a new invitation code
//                                      | 409 server: the group's server runs on that person's PC (the same for his own
//                                      `leave` and for deleting his account, «server mine»), while others are in it
//   role                               403 role: there are no roles
//   owner    {account}                 owner: hands the group over, becomes a member
//   leave    {}                        any member; the group goes on: an owner's goes to the member who is in it the
//                                      longest («heir»); with nobody else in it, it is gone
//   delete   {everyone: true}          owner: the group is gone for everyone. Without «everyone» (stations before
//                                      2.1.46) from an owner whose PC is not the group's server it is only «leave»:
//                                      there it was sent by «Вийти з сервера» after a hand-over
//   code     {}                        owner → {code}  (the old one stops working)
//   me       {callsign}                any member
//   station  {node, wgKey, name, v?, ssh?, meet?}
//                                      any member: this account's station (its WireGuard key); node is made from the
//                                      key (nodeOf) | 409 taken: another member has it (also in join and decide)
//                                      | 403 barred: the owner took this PC off | {pending: true}: a new PC of an
//                                      account one of whose PCs was taken off waits for the owner once (allow).
//                                      v: the station's version, ssh: its SSH public key, meet: its mailbox id
//                                      (box.js); the answer and the entry carry `address`: its direct tunnel address
//                                      (address.js), the first one nobody in the group has. `seen`: the day of its
//                                      last word.
//   unstation {node, bar?}             the station's member, or the owner; the owner's with bar: true («Забрати
//                                      доступ»): the PC stays off (`barred`) and its account's next new PC waits
//   allow    {node, approve}           owner: a PC that waits gets its place, or (approve false, «Відхилити») is taken
//                                      off like any other; a PC taken off has its place again as it was («Повернути
//                                      доступ»), with nothing asked of it
//   access   {camera}                  a station of the group, a camera of this group → {ver, stations: [{node, wgKey, ssh, meet,
//                                      address}], hub: {node, ssh} | null, whole}: the list a station writes onto that
//                                      camera. No names, no e-mails; only stations that said all of it. The group
//                                      server's own key is never a station here (it is the hub's peer on the camera):
//                                      `hub` gives its SSH key alone. whole: every PC of the group and its server
//                                      said its key; until then a list only adds to the logins a camera has
//   data     {kind, value}             a station of the group: settings | passwords | flight, an object of up to 12 KB
//                                      each, read back as group.data[kind] = {value, at, by} (by such a station only)
//   hub      {node, key, endpoints, addresses: {node: wgAddress}, applied?, ssh?, meet?, v?, saw?}
//                                      the hub's account (or the owner). saw: the password generation it has seen
//                                      (applied: the one it has reached); 409 taken: a place or key of another member
//
// Which PC calls: «X-Uh-Station: <node>.<that station's mailbox secret>» (a station that knows the direct tunnels sends
// it with every call). It is checked against the `meet` the station said (box.js idFor). EVERY read of a group needs
// it, and so do `access` and `data`: a call that does not prove its station gets 403
//   {error: "update"}                       no such header at all: a station from before the direct tunnels
//   {error: "station", state: "new"|"other"|"none"}   its PC has not said its mailbox yet (it says it with `station`
//                                           and reads again) | said another one | is not in the group
//   {error: "barred", state: "barred"|"waiting"|"held"}   an account one of whose PCs the owner took off
// A station's mailbox and SSH key, once said, are changed only by a call that proves that very station, or by that
// PC right after the account's password was typed on it (FRESH_S; never in an account one of whose PCs is off).
// 403 {error: "password"}: the call needs a station that proved itself or a session this young, and has neither: a
// station's first mailbox, a camera put in or taken out and the call sign while a PC of its account is taken out of
// the group, the owner's decide, remove, owner, delete, code, allow and service, taking another PC out or another
// person's camera. The group's server that said its mailbox is spoken for by that PC alone (403 station).
// When a station leaves a group in any way, the group's cameras are told to ask at once who goes (box.js askCameras).
// Changes are counted per account (WRITES_PER_HOUR) and per network (worker.js); reading is counted in memory only;
// the owner's remove, unstation and allow are never refused.
//   camera   {camera, aliases, name}   any member: puts ITS OWN camera into the group → {version, id: its one id}
//                                      | 409 owned (another account's) | in group (another group) | full
//            {…, bind: true}           (direct tunnels, PR 1) → also {word}: a one-time word (10 min) the station writes
//                                      on the camera over the camera's own link; the camera sends it in its next look
//                                      (box.js) and only then does its entry get the camera's own id and key (meet,
//                                      wg). A camera that is not in this group yet is NOT put into it before that:
//                                      {version, pending: true, word}, so a claim no camera confirmed blocks nobody
//                                      and lapses with its word. Nobody can set meet and wg in any other way.
//   uncamera {camera}                  the camera's own account, or the owner
// POST /v1/group/release {cameras: [key…]}  the camera's own account: out of its group, free for anyone (stock firmware)
//   service  {url}                     owner: the group's own service address (reserved for «свій сервер»; unused yet)
// POST /v1/account/delete {authKey}            → {ok}  the account goes; its groups are handed over or deleted
//
// Removing a member or a station, or a member leaving: the group's camera password generation goes up
// (passwordGen) and the station goes into «removed»; the hub station takes its peer off and the cameras get a new
// password — both on the ground only.
//
// A camera that was bound (meet, wg) tells in its look which stations it keeps; the answer is those no longer in its
// group (whoGoes below), and what it said last is kept with its entry (`said`: {have, keys, old, fly, at, after}) for the station's «доступ
// забрано ✓». When it leaves a group its box keeps the stations of its own account (`kept`, box.js cameraLeft).
//
// One Durable Object per group ("g:<id>"), per account ("a:<account id>": its groups), per camera ("c:<hash>": its
// account and group), per invitation code ("i:<sha256 of the code>") and per one-time word ("w:<sha256 of the word>").

import { DurableObject } from "cloudflare:workers";
import { limited, sessionSince, tellOwner } from "./account.js";
import { restore, snapshot } from "./backup.js";
import { readText } from "./limits.js";
import { askCameras, cameraLeft, idFor } from "./box.js";
import { firstFree } from "./address.js";

const DATA_KINDS = ["settings", "passwords", "flight"];
const MAX_DATA = 12 * 1024;
const VERSION = /^\d{1,3}\.\d{1,3}\.\d{1,4}$/;
const SSH_KEY = /^(ssh-ed25519|ssh-rsa|ecdsa-sha2-nistp256) [A-Za-z0-9+/]{40,800}={0,2}$/;
const BOX_ID = /^[0-9a-f]{32}$/;
const MAX = { members: 50, stations: 10, cameras: 100, requests: 20, groups: 20, removed: 50, log: 100 };
const GROUP_ID = /^[0-9a-f]{32}$/;
const ACCOUNT_ID = /^[0-9a-f]{32}$/;
const CAMERA = /^[0-9a-f]{64}$/;
const NODE = /^[0-9a-f]{10}$/;
const WG_KEY = /^[A-Za-z0-9+/]{43}=$/;
const ENDPOINT = /^[0-9A-Za-z.:[\]-]{3,80}$/;
const WG_ADDRESS = /^10\.47\.0\.\d{1,3}$/;
const CODE_ALPHABET = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ";
const MAX_BODY = 16 * 1024;
// An invitation code lets a new person make a cloud account (account.js «allowed»; owner 2026-12-22) only while it is
// fresh and not used up; joining the group with it is not limited by this (the owner or an admin approves anyway).
const CODE_LIFE_S = 14 * 24 * 3600;
const CODE_REGISTRATIONS = 20;
const WRITES_PER_HOUR = 300; // changes of one account in one group
const WORD_LIFE_S = 600;
const WAITING_EACH = 3;
const SAID_AGAIN_S = 24 * 3600;
const FRESH_S = 600; // «the password was just typed»: a session this young
// The account keys from before that a group remembers by name: a camera that was off through that many changes still
// keeps the one it holds. Never fewer than a station keeps beside its own (src/app/key_history.py KEEP).
const OLD_KEYS = 8;
const SAID_GAP_S = 60; // a list that grew or differs otherwise is written at most this often (one that only lost somebody: at once)

const json = (value, status = 200) =>
  new Response(JSON.stringify(value), {
    status,
    headers: { "content-type": "application/json", "cache-control": "no-store" },
  });
const answer = (body, status = 200) => ({ status, body });
const fail = (error, status) => answer({ error }, status);
const hex = (bytes) => [...bytes].map((b) => b.toString(16).padStart(2, "0")).join("");
const random = (n) => crypto.getRandomValues(new Uint8Array(n));
const now = () => Math.floor(Date.now() / 1000);

async function sha256hex(text) {
  return hex(new Uint8Array(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(text))));
}

// A name as plain words: no markup signs, no control signs, no signs that turn the direction of the text (the station's
// own rule: src/app/plain_names.py).
function clean(value, limit = 40) {
  return String(value ?? "")
    .replace(/[\u0000-\u001f\u007f-\u009f<>\u200e\u200f\u2028-\u202e\u2066-\u2069\ufeff]/g, "")
    .trim()
    .slice(0, limit);
}

// «UH-XXXX-XXXX-XXXX»: 60 random bits; spaces, dashes and case do not matter.
export function newCode() {
  const signs = [...random(12)].map((b) => CODE_ALPHABET[b & 31]).join("");
  return "UH-" + signs.slice(0, 4) + "-" + signs.slice(4, 8) + "-" + signs.slice(8);
}

export function normCode(code) {
  const plain = String(code || "").toUpperCase().replace(/[^0-9A-Z]/g, "");
  const body = plain.length === 14 && plain.startsWith("UH") ? plain.slice(2) : plain; // (a code's own first letters may be UH)
  return /^[2-9A-HJ-NP-Z]{12}$/.test(body) ? "UH-" + body.slice(0, 4) + "-" + body.slice(4, 8) + "-" + body.slice(8) : "";
}

// A station's id in the group comes from its WireGuard key (src/app/group_server.py wg_node), so its place is its key's.
async function nodeOf(wgKey) {
  const node = (await sha256hex(wgKey)).slice(0, 10);
  return node === "0".repeat(10) ? "0000000001" : node;
}

async function station(value) {
  if (!value || typeof value !== "object") return null;
  const node = String(value.node || "");
  const wgKey = String(value.wgKey || "");
  if (!NODE.test(node) || !WG_KEY.test(wgKey) || node !== (await nodeOf(wgKey))) return null;
  const out = { node, wgKey, name: clean(value.name) };
  // what a station that knows the direct tunnels says of itself; anything odd is as if not said
  if (VERSION.test(String(value.v || ""))) out.v = String(value.v);
  const ssh = String(value.ssh || "").trim().split(/\s+/).slice(0, 2).join(" ");
  if (SSH_KEY.test(ssh)) out.ssh = ssh;
  if (BOX_ID.test(String(value.meet || ""))) out.meet = String(value.meet);
  const acc = sshOf(value.acc);
  if (acc) out.acc = acc;
  return out;
}

const sshOf = (value) => {
  const key = String(value || "").trim().split(/\s+/).slice(0, 2).join(" ");
  return SSH_KEY.test(key) ? key : "";
};

// The name an account's own key bears on that account's cameras (below, «the way back»): it looks like a station's
// place, so a camera keeps and drops it by the same rules as any station's key.
const accountName = async (acc) => (await sha256hex("uh-account-key\n" + acc)).slice(0, 10);

// The way back (owner's rule «a new password or a new PC restores everything»): a station's own SSH key never leaves
// its PC, so a PC set up anew could never log in to a camera again and, with one PC, nobody could write it back. A
// camera therefore also keeps the ACCOUNT's key of the account it belongs to (the key every PC of that account gets
// from the cloud, station_ssh_key): signing in on any PC opens that account's own cameras. Only theirs: on anybody
// else's camera a PC has its own key alone.
// ONE key per account in a group (the member's `acc`, its name `an`), not one per PC: every PC of the account knows
// it, also one that never said anything. Taking a PC of one's own account out therefore takes only that PC's own key
// off the cameras; the account's key ends by being made anew («Вийти на всіх інших ПК»), and the old one (`olds`)
// leaves a camera only once that camera holds the new one (heard): no step leaves the camera's owner outside.
// Nothing the group's owner does takes it off: «Забрати доступ» takes a PC's own key, and a person's own camera stays
// that person's (it leaves the group with him, the key on it).
function wayBack(group, owner) {
  const m = group.members[owner];
  if (!m || !m.acc || !m.an) return [];
  return [{ name: m.an, ssh: `${m.acc} uh-${m.an}` }];
}

// Every name the account's key has or had here: what a PC of that account may know.
const keysKnown = (member) => [...new Set([(member || {}).an, ...((member || {}).olds || [])].filter(Boolean))];

// The account's key as one of its PCs says it: kept when it is new. A key that was the account's before is never
// its key again (a PC that has not got the new one yet says the old one).
async function noteAcc(group, account, acc) {
  const m = group.members[account];
  if (!m || !acc) return false;
  const an = await accountName(acc);
  if (m.an === an || (m.olds || []).includes(an)) return false;
  if (m.an) m.olds = [...(m.olds || []), m.an].slice(-OLD_KEYS);
  m.acc = acc;
  m.an = an;
  return true;
}

const today = () => Math.floor(now() / 86400);
const isOwner = (group, id) => group.members[id]?.role === "owner";
const told = (role) => (role === "owner" ? "owner" : "pilot");

// Every direct tunnel address in the group but this key's own.
function addressesBut(group, key) {
  const used = [];
  for (const m of Object.values(group.members))
    for (const s of Object.values(m.stations || {})) if (s.wgKey !== key && s.address) used.push(s.address);
  for (const c of Object.values(group.cameras)) if (c.wg !== key && c.address) used.push(c.address);
  return used;
}

// A station that left the group, as the list «removed» keeps it: whose it was and how it was called, for the owner's
// line «доступ забрано ✓» (the member himself may be gone by then).
// gen: the password generation this removal makes (the group server's `applied` reaching it = the PC is off the hub).
function gone(group, node, account, member, st) {
  const gen = group.passwordGen + 1;
  // the account's keys as they were then, the older ones too: that PC may know any of them (also a PC that never
  // said anything), and each opens the account's own cameras while a camera holds it
  const ans = keysKnown(member);
  return { node, account, at: now(), gen, name: clean((st || {}).name), callsign: clean((member || {}).callsign), ...(ans.length ? { ans } : {}) };
}

// A record of a PC that was taken out by somebody else (a record made by the cloud of a station before the direct
// tunnels says nothing of how the PC left, and has no `gen`: counted as taken out) …
const wasTaken = (r) => Boolean(r.off) || !("gen" in r);
// … and whose account has not closed its other sessions since: that PC may still hold a session of the account.
const stillOut = (group, account) => group.removed.some((r) => r.account === account && wasTaken(r) && !r.closed);

// The account closed its other sessions («Вийти на всіх інших ПК», a new password): what its PCs that were taken out
// may know ends here. The keys there were are written into each record that does not say them (the account's key is
// made anew right after, and the owner's line compares with these). → true when a record changed.
function closeRecords(group, account) {
  const ans = keysKnown(group.members[account]);
  let changed = false;
  for (const r of group.removed) {
    if (r.account !== account || r.closed) continue;
    if (!(r.ans || []).length && ans.length) r.ans = ans;
    r.closed = true;
    changed = true;
  }
  return changed;
}

// A station's entry from what it said now and what was there: the key's own things stay with the key.
async function entryOf(group, st, old) {
  const same = old && old.wgKey === st.wgKey ? old : null;
  const entry = { wgKey: st.wgKey, name: st.name, wgAddress: same ? same.wgAddress : "", at: same ? same.at : now() };
  for (const k of ["v", "ssh", "meet"]) if (st[k] || (same && same[k])) entry[k] = st[k] || same[k];
  entry.seen = today();
  entry.address = (same && same.address) || (await firstFree(st.wgKey, "station", addressesBut(group, st.wgKey))).address;
  return entry;
}

// Has another member this station's place or its key (the group's server counts as its account's)?
function taken(group, me, st) {
  if (group.hub && group.hub.account !== me && (group.hub.node === st.node || group.hub.key === st.wgKey)) return true;
  return Object.entries(group.members).some(
    ([id, m]) => id !== me && Object.entries(m.stations || {}).some(([node, s]) => node === st.node || s.wgKey === st.wgKey),
  );
}

// An account one of whose PCs the owner took off: its next new PC waits for him, for as long as any PC of it is off
// (giving one back opens nothing for another).
const holds = (group, id) => Boolean((group.members[id] || {}).hold) || Object.values(group.barred || {}).some((b) => b.account === id);

// The names a camera of the group holds SSH keys by when its list is complete: every station but the server's own
// (it is the hub's peer: its key goes under the server's name), and the server.
function keyNames(group) {
  const names = [];
  for (const m of Object.values(group.members))
    for (const [node, s] of Object.entries(m.stations || {})) if (!group.hub || group.hub.key !== s.wgKey) names.push(node);
  if (group.hub) names.push(group.hub.node);
  return [...new Set(names)];
}

// Has every PC of the group, and the group's server, said its own SSH key and mailbox? Until then a camera keeps the
// logins it has (a PC that is not updated yet logs in with a key that bears no name) and a list only adds to them.
// owner: whose camera it is asked for. While that account has said no account key, the key with no name on his camera
// may be the only one he has (his PC was a station before, or is gone): never whole for his camera.
function whole(group, owner) {
  if (owner !== undefined && !(group.members[owner] || {}).an) return false;
  if (group.hub && !group.hub.ssh) return false;
  for (const m of Object.values(group.members))
    for (const s of Object.values(m.stations || {})) {
      if (group.hub && group.hub.key === s.wgKey) continue;
      if (!(s.ssh && s.meet && s.address)) return false;
    }
  return true;
}

// The places («node») of the stations in the group, of one account or of all: its members' stations and its server.
// The mailboxes of the group's cameras that ask the cloud themselves (at most 30: the rest learn it at their own pace).
const meetsOf = (group) => Object.values(group.cameras).map((c) => c.meet).filter(Boolean).slice(0, 30);

function nodesOf(group, account = "") {
  const nodes = [];
  for (const [id, m] of Object.entries(group.members))
    if (!account || id === account) nodes.push(...Object.keys(m.stations || {}));
  if (group.hub && (!account || group.hub.account === account)) nodes.push(group.hub.node);
  return [...new Set(nodes)].sort();
}

// What stays on a camera that leaves the group: the stations of its own account, and that account's way back.
const keepOf = (group, owner) => [...nodesOf(group, owner), ...keysKnown(group.members[owner])];

// What a member of the group sees of it: requests, the code, the PCs that wait and the log only the owner; the others'
// e-mails and station keys only he and the account of the group's server, which puts the stations on it.
// `station`: the call came from a station that is in the group (Groups.proven); only such a one reads `data`.
function view(group, me, station = false) {
  const role = group.members[me] ? told(group.members[me].role) : "";
  const manager = role === "owner";
  const all = manager || (group.hub && group.hub.account === me);
  return {
    id: group.id,
    name: clean(group.name),
    version: group.version,
    role,
    me,
    members: Object.entries(group.members).map(([id, m]) => ({
      id,
      email: all || id === me ? m.email : "",
      callsign: clean(m.callsign),
      role: told(m.role),
      since: m.since,
      ...(m.an ? { an: m.an } : {}),
      stations: Object.entries(m.stations || {}).map(([node, { wgKey, ...s }]) => ({
        node,
        ...s,
        name: clean(s.name),
        ...(all || id === me ? { wgKey } : {}),
      })),
    })),
    requests: manager
      ? Object.entries(group.requests).map(([id, r]) => ({
          id,
          email: r.email,
          callsign: clean(r.callsign),
          station: r.station && { ...r.station, name: clean(r.station.name) },
          at: r.at,
        }))
      : [],
    code: manager ? group.code : "",
    waiting: manager
      ? Object.entries(group.waiting || {}).map(([node, w]) => ({ node, account: w.account, name: clean(w.name), at: w.at }))
      : [],
    barred: manager
      ? Object.entries(group.barred || {}).map(([node, b]) => ({ node, account: b.account, at: b.at, name: clean(b.name), callsign: clean(b.callsign), ...(b.ans ? { ans: b.ans } : {}) }))
      : [],
    data: station ? group.data || {} : {},
    cameras: Object.entries(group.cameras).map(([id, c]) => ({ id, ...c, name: clean(c.name) })),
    hub: group.hub,
    service: group.service || "",
    passwordGen: group.passwordGen,
    removed: group.removed,
    log: manager ? group.log : [],
  };
}

// One object for each name: a group, an account's list of groups, a camera, an invitation code.
export class Groups extends DurableObject {
  // The cloud's copy (backup.js).
  async snapshot() {
    return snapshot(this.ctx, "groups");
  }

  async restore(data) {
    return restore(this.ctx, "groups", data);
  }

  // --- a group ("g:<id>") ---------------------------------------------------------------------------------
  async group() {
    return (await this.ctx.storage.get("g")) || null;
  }

  async save(group, who, what, whom = "") {
    group.version += 1;
    group.log = [...(group.log || []), { at: now(), who, what, whom }].slice(-MAX.log);
    await this.ctx.storage.put("g", group);
    return group.version;
  }

  // Changes are counted per account, in the object's memory: one member's cannot use up another's.
  written(me, count = false) {
    const t = Date.now();
    this.writes = this.writes || new Map();
    const recent = (this.writes.get(me) || []).filter((x) => t - x < 3600 * 1000);
    if (count) recent.push(t);
    this.writes.set(me, recent);
    return recent.length;
  }

  // Is this call from a station that is in the group? who = {node, secret}: the station's place and its mailbox secret
  // (box.js: the id it said as `meet` is made from that secret and its key). → "station", "hub" or "".
  async proven(group, me, who) {
    if (!who) return "";
    const s = (group.members[me].stations || {})[who.node];
    if (s && s.meet && (await idFor(who.secret, s.wgKey)) === s.meet) return "station";
    const hub = group.hub;
    if (!hub || hub.account !== me || !hub.meet) return "";
    if (hub.node !== who.node && (await nodeOf(hub.key)) !== who.node) return "";
    return (await idFor(who.secret, hub.key)) === hub.meet ? "hub" : "";
  }

  // An account one of whose PCs the owner took off: a call that does not prove its station is told nothing.
  // → "" or what that PC is told: "barred", "waiting" or "held" (it may ask for its place).
  shut(group, me, who) {
    const node = who ? who.node : "";
    const bars = Object.entries(group.barred || {}).filter(([, b]) => b.account === me);
    if (!group.members[me].hold && !bars.length) return "";
    if (bars.some(([n]) => n === node)) return "barred";
    if ((group.waiting || {})[node]) return "waiting";
    return node ? "held" : "barred";
  }

  // «camera» is asked before the camera's record is touched or a one-time word is made (groupRequest): the same rule as
  // in `act`: while a PC of the account is taken out, only a proven PC or right after the password.
  async needsPassword(me, who) {
    const group = await this.group();
    if (!group || !group.members[me] || !(holds(group, me) || stillOut(group, me))) return false;
    return !(who.age >= 0 && who.age <= FRESH_S) && !(await this.proven(group, me, who));
  }

  async make(id, name, me, email, callsign, code) {
    if (await this.group()) return fail("exists", 409);
    const group = {
      id,
      name: clean(name) || "Моя група",
      version: 0,
      created: now(),
      members: { [me]: { email, callsign: clean(callsign), role: "owner", since: now(), stations: {} } },
      requests: {},
      code,
      codeAt: now(),
      codeUses: 0,
      cameras: {},
      hub: null,
      service: "",
      passwordGen: 1,
      removed: [],
      log: [],
    };
    const version = await this.save(group, me, "create");
    return answer({ id, code, version });
  }

  // who: the station's word of the call (groupRequest), undefined for the Worker's own reads: those are not refused
  // and leave no trace.
  async read(me, since, who) {
    const group = await this.group();
    // Not a member: only where his own request stands (a waiting station asks this; strangers learn nothing).
    if (!group || !group.members[me])
      return answer({ error: "not found", state: group ? (group.requests[me] ? "pending" : (group.out || {})[me] || "none") : "none" }, 404);
    if (who === undefined) return answer({ version: group.version, group: since === group.version ? null : view(group, me, true) });
    if (who === null) return answer({ error: "update" }, 403);
    if (!(await this.proven(group, me, who))) {
      const shut = this.shut(group, me, who);
      if (shut) return answer({ error: "barred", state: shut }, 403);
      const s = group.members[me].stations[who.node] || (group.hub && group.hub.account === me && group.hub.node === who.node ? group.hub : null);
      return answer({ error: "station", state: s ? (s.meet ? "other" : "new") : "none" }, 403);
    }
    return answer({ version: group.version, group: since === group.version ? null : view(group, me, true) });
  }

  async ask(me, email, callsign, st, code, fresh = false) {
    const group = await this.group();
    if (!group || group.code !== code) return fail("code", 403);
    const member = group.members[me];
    if (st && taken(group, me, st)) return fail("taken", 409);
    if (member) {
      // A new PC of a member: no approval, the account is already in (spec stage 1, «Новий ПК того самого акаунта»).
      if (st && !member.stations[st.node]) {
        if (!fresh) return fail("password", 403); // (see `station`: a new PC only right after the password)
        const held = this.held(group, me, st);
        if (held === "barred") return fail("barred", 403);
        if (held === "full" || Object.keys(member.stations).length >= MAX.stations) return fail("full", 409);
        if (held === "wait") await this.save(group, me, "waiting", st.node);
        else {
          member.stations[st.node] = await entryOf(group, st, null);
          if (!member.acc) await noteAcc(group, me, st.acc);
          await this.save(group, me, "station", st.node);
        }
      }
      return answer({ id: group.id, name: clean(group.name), state: "member" });
    }
    if (!group.requests[me] && Object.keys(group.requests).length >= MAX.requests) return fail("full", 409);
    if (Object.keys(group.members).length >= MAX.members) return fail("full", 409);
    const before = group.requests[me];
    if (group.out) delete group.out[me];
    group.requests[me] = { email, callsign: clean(callsign) || (before ? before.callsign : ""), station: st || (before ? before.station : null), at: now() };
    await this.save(group, me, "request");
    return answer({ id: group.id, name: clean(group.name), state: "pending" });
  }

  // A PC the owner took off stays off ("barred"); after that the account's next new PC waits for him once ("wait":
  // noted in group.waiting, the caller saves). "" = it may have its place.
  held(group, me, st) {
    if ((group.barred || {})[st.node]) return "barred";
    if (!holds(group, me)) return "";
    const waiting = { ...(group.waiting || {}) };
    const { node, ...rest } = st;
    // an account's own oldest gives way; nobody's request pushes out another account's
    const mine = Object.keys(waiting).filter((n) => waiting[n].account === me && n !== node);
    if (mine.length >= WAITING_EACH) delete waiting[mine[0]];
    if (!waiting[node] && Object.keys(waiting).length >= MAX.requests) return "full";
    waiting[node] = { account: me, ...rest, at: now() };
    group.waiting = waiting;
    return "wait";
  }

  // What a former member or a declined station is told when it asks (at most 200 remembered).
  mark(group, id, what) {
    const out = { ...(group.out || {}) };
    delete out[id];
    out[id] = what;
    group.out = Object.fromEntries(Object.entries(out).slice(-200));
  }

  // A member's stations and cameras leave with him: his stations into «removed», a new camera password. His own
  // stations stay on his cameras (kept).
  dropMember(group, id, cameras, kept = {}) {
    const member = group.members[id];
    const own = keepOf(group, id);
    for (const [node, st] of Object.entries(member.stations || {}))
      group.removed = [...group.removed, gone(group, node, id, member, st)].slice(-MAX.removed);
    for (const [cam, c] of Object.entries(group.cameras))
      if (c.owner === id) {
        cameras.push(cam);
        kept[cam] = own;
        delete group.cameras[cam];
      }
    delete group.members[id];
    for (const [node, w] of Object.entries(group.waiting || {})) if (w.account === id) delete group.waiting[node];
    group.passwordGen += 1;
  }

  freshCode(group) {
    const old = group.code;
    group.code = newCode();
    group.codeAt = now();
    group.codeUses = 0;
    return { code: group.code, old };
  }

  // This account's stations but one (`keep`) leave the group: {name, gen: the password generation the group's server
  // has to reach, mine: the server is this account's, here: it is the station that stays}; null when there were none
  // and the server has nothing left to do (a repeat is told of a server that has not taken off the earlier ones yet).
  async dropOthers(me, keep) {
    const group = await this.group();
    const stations = (group && group.members[me] && group.members[me].stations) || {};
    const others = Object.keys(stations).filter((node) => node !== keep);
    const hub = (group && group.hub) || {};
    // (the group's server is another PC of this account: said even when no station left, it keeps its access)
    const elsewhere = Boolean(group && group.members[me]) && hub.account === me && !(Boolean(keep) && hub.node === keep);
    const closed = Boolean(group && group.members[me]) && closeRecords(group, me);
    if (!others.length) {
      if (closed) await this.save(group, me, "closed", me);
      // (`applied` not said yet counts as 1: the generation of a group nobody has left)
      const behind = Boolean(group && group.members[me] && hub.node) && (hub.applied || 1) < group.passwordGen;
      if (!elsewhere && !behind) return null;
      return { name: clean(group.name), gen: group.passwordGen, mine: hub.account === me, here: Boolean(keep) && hub.node === keep, wake: [] };
    }
    for (const node of others) {
      const st = stations[node];
      delete stations[node];
      // (off: taken out by another PC, as in `unstation`: it knows the account's key until that is made anew)
      group.removed = [...group.removed, { ...gone(group, node, me, group.members[me], st), off: true, key: st.wgKey, closed: true }].slice(-MAX.removed);
    }
    group.passwordGen += 1;
    await this.save(group, me, "others", me);
    return { name: clean(group.name), gen: group.passwordGen, mine: hub.account === me, here: Boolean(keep) && hub.node === keep, wake: meetsOf(group) };
  }

  // Who gets the group when its owner goes: the member who is in it the longest; undefined: nobody is left.
  // The station says his name in its question by the same rule (cloud_groups.heir).
  heir(group, owner) {
    return Object.entries(group.members).filter(([id]) => id !== owner).sort((a, b) => a[1].since - b[1].since)[0];
  }

  async act(me, action, body, who = null) {
    const group = await this.group();
    if (!group || !group.members[me]) return fail("not found", 404);
    const role = told(group.members[me].role);
    const manager = role === "owner";
    const provedAs = await this.proven(group, me, who); // "station", "hub" or ""
    const proved = Boolean(provedAs);
    const fresh = Boolean(who) && who.age >= 0 && who.age <= FRESH_S; // the password was just typed on that PC
    const again = fresh && !holds(group, me);
    // What only the group's owner may do, a station's first word about itself and taking another PC out: by a PC that
    // proved it is in the group, or right after the account's password was typed. A session a PC still has from
    // before it was taken out does none of it. (A station in the group is never asked for the password by this.)
    const trusted = proved || fresh;
    // a PC of this account was taken out of this group (by the owner, or by the account's other PC): it may still
    // hold a session of the account, so what nothing else proves is then taken only right after the password
    const takenOut = holds(group, me) || stillOut(group, me);
    const guarded = ["decide", "remove", "owner", "delete", "code", "allow", "service"];
    if (guarded.includes(action) && !trusted) return fail("password", 403);
    // … and while a PC of the account is taken out, a session alone does not take the account out of the group (alone
    // in it, that ends the group), does not take its camera out or put one in, and does not change the call sign
    // (`station` and `hub` have their own rules below; `data` takes only a proven PC)
    if (takenOut && !trusted && ["leave", "uncamera", "camera", "me"].includes(action)) return fail("password", 403);
    // Reading is not counted; what the owner does to take access away or give it back is never refused.
    const free = action === "access" || (manager && ["remove", "unstation", "allow"].includes(action));
    if (!free && this.written(me) >= WRITES_PER_HOUR) return fail("too many", 429);
    const target = String(body.account || "");
    const other = group.members[target];
    const freed = []; // cameras that left the group (their registry is updated by the caller)
    const kept = {}; // camera → the stations of its own account at that moment: they stay on it
    const stationsBefore = JSON.stringify(nodesOf(group));
    const done = async (extra = {}) => {
      this.written(me, true);
      // a station left (taken off, its person removed or gone): every camera of the group asks at once who goes
      const now_ = nodesOf(group);
      const wake = JSON.parse(stationsBefore).some((n) => !now_.includes(n)) ? meetsOf(group) : [];
      return answer({ version: await this.save(group, me, action, target), freed, kept, ...(wake.length ? { wake } : {}), ...extra });
    };
    // what a PC that was taken off is remembered by: «Повернути доступ» puts it back as it was
    const bar = (node, account, st) => {
      const barred = { ...(group.barred || {}) };
      delete barred[node];
      const { wgKey, name, v, ssh, meet } = st || {};
      const ans = keysKnown(group.members[account]); // the account's keys that PC may know
      barred[node] = { account, at: now(), name: clean(name), callsign: clean((group.members[account] || {}).callsign), ...(ans.length ? { ans } : {}), st: { wgKey, name: clean(name), v, ssh, meet } };
      group.barred = Object.fromEntries(Object.entries(barred).slice(-MAX.removed));
      if (group.members[account]) group.members[account].hold = true;
    };

    switch (action) {
      case "decide": {
        if (!manager) return fail("role", 403);
        const request = group.requests[target];
        if (!request) return fail("unknown", 404);
        if (body.approve === true && request.station && taken(group, target, request.station)) return fail("taken", 409);
        delete group.requests[target];
        if (body.approve === true) {
          if (Object.keys(group.members).length >= MAX.members) return fail("full", 409);
          const stations = {};
          group.members[target] = { email: request.email, callsign: request.callsign, role: "pilot", since: now(), stations };
          if (request.station) {
            // the owner lets the person in with this PC: a PC taken off before is allowed again by that
            if (group.barred) delete group.barred[request.station.node];
            stations[request.station.node] = await entryOf(group, request.station, null);
            await noteAcc(group, target, request.station.acc);
          }
          if (group.out) delete group.out[target];
          return done({ joined: target });
        }
        this.mark(group, target, "declined");
        return done();
      }
      case "remove": {
        if (!other || target === me) return fail("unknown", 404);
        if (!manager) return fail("role", 403);
        // the group's server runs on his PC: the cameras and the stations keep that PC as the way to each other, so
        // nothing here would end its access. The group has to be made anew on another PC.
        if (group.hub && group.hub.account === target) return fail("server", 409);
        this.dropMember(group, target, freed, kept);
        this.mark(group, target, "removed");
        return done({ left: target, ...this.freshCode(group) }); // the code he has lets nobody in any more
      }
      case "role":
        return fail("role", 403); // no roles (owner 2026-12-23)
      case "owner": {
        if (role !== "owner") return fail("role", 403);
        if (!other || target === me) return fail("unknown", 404);
        other.role = "owner";
        group.members[me].role = "pilot";
        return done();
      }
      case "leave":
      case "delete": {
        if (action === "delete" && role !== "owner") return fail("role", 403);
        const everyone = action === "delete" && (body.everyone === true || !group.hub || group.hub.account === me);
        const heir = this.heir(group, me);
        if (everyone || !heir) {
          const members = Object.keys(group.members);
          const cameras = Object.keys(group.cameras);
          for (const cam of cameras) kept[cam] = keepOf(group, group.cameras[cam].owner);
          await this.ctx.storage.deleteAll();
          return answer({ ok: true, gone: true, members, freed: cameras, kept, code: group.code });
        }
        if (group.hub && group.hub.account === me) return fail("server mine", 409); // (see remove)
        this.dropMember(group, me, freed, kept);
        if (role === "owner") heir[1].role = "owner";
        return answer({ version: await this.save(group, me, "leave", role === "owner" ? heir[0] : ""), freed, kept, left: me });
      }
      case "code": {
        if (!manager) return fail("role", 403);
        return done(this.freshCode(group));
      }
      case "me": {
        group.members[me].callsign = clean(body.callsign) || group.members[me].callsign;
        return done();
      }
      case "station": {
        const st = await station(body);
        if (!st) return fail("bad request", 400);
        if (taken(group, me, st)) return fail("taken", 409);
        const mine = group.members[me].stations;
        const old = mine[st.node];
        if (!old) {
          if (body.known === true) return fail("unknown", 404); // only said again: a PC that left is not put back by it
          // A new PC of an account, or one that was taken out, gets its place only right after the account's password
          // was typed on it (the cloud checked it: a session this young). A session that was on the PC before is not
          // enough: taking a PC out would mean nothing, it could come back under a new key.
          if (!fresh) return fail("password", 403);
          const held = this.held(group, me, st);
          if (held === "barred") return fail("barred", 403);
          if (held === "full" || Object.keys(mine).length >= MAX.stations) return fail("full", 409);
          if (held === "wait") return done({ pending: true });
        } else if ((st.meet && st.meet !== old.meet) || (st.ssh && st.ssh !== old.ssh)) {
          // (or the PC lost its own secret: right after the account's password, in an account none of whose PCs is off)
          const own = (proved && who.node === st.node) || (again && who.node === st.node);
          // its first word (a station from before the direct tunnels, updated): said by that PC itself (the header
          // names its place), with nothing asked. While a PC of the account is taken out of the group nothing proves
          // which PC says it: then only right after the password was typed there
          if (!old.meet && ((who || {}).node !== st.node || (takenOut && !fresh))) return fail("password", 403);
          if (old.meet && !own) {
            // said once, the mailbox and the SSH key change only by that station's own proven word
            st.meet = old.meet;
            if (old.ssh) st.ssh = old.ssh;
            else delete st.ssh;
          } else if (!old.meet && holds(group, me) && this.held(group, me, st) === "wait") {
            // its first word after the update, in an account one of whose PCs the owner took off: he decides
            return done({ pending: true });
          }
        }
        const entry = await entryOf(group, st, old);
        if (!entry.address) return fail("full", 409);
        const said = { address: entry.address };
        // the account's key: by a station that proved itself, or the first one said for the account
        // (the first one, while a PC of the account is taken out: only by a proven PC or right after the password)
        const first = !group.members[me].acc && (trusted || !takenOut);
        const keyed = st.acc && ((proved && who.node === st.node) || first) ? await noteAcc(group, me, st.acc) : false;
        if (old && !keyed && JSON.stringify(old) === JSON.stringify(entry)) return answer({ version: group.version, freed, ...said });
        mine[st.node] = entry;
        group.removed = group.removed.filter((r) => r.node !== st.node);
        return done(said);
      }
      case "unstation": {
        const node = String(body.node || "");
        const owner = Object.entries(group.members).find(([, m]) => m.stations && m.stations[node]);
        if (!owner) return fail("unknown", 404);
        const [id, m] = owner;
        if (id !== me && !manager) return fail("role", 403);
        const st = m.stations[node];
        // (a PC that has said no mailbox yet has nothing to prove itself by: it may still leave by itself)
        if (!trusted && !(id === me && (who || {}).node === node && !st.meet)) return fail("password", 403);
        // «Забрати доступ» (bar): this PC stays off, the account's next new PC waits for the owner once. Without it
        // (a station before the direct tunnels) the PC only leaves, as it always did.
        if (id !== me && body.bar === true) bar(node, id, st);
        delete m.stations[node];
        // off: taken out by another PC, not gone by itself (the owner's line says what that PC still knows)
        const record = { ...gone(group, node, id, m, st), ...((who || {}).node !== node ? { off: true, key: st.wgKey } : {}) };
        group.removed = [...group.removed, record].slice(-MAX.removed);
        group.passwordGen += 1;
        return done();
      }
      case "allow": {
        if (!manager) return fail("role", 403);
        const node = String(body.node || "");
        const waits = (group.waiting || {})[node];
        const was = (group.barred || {})[node];
        if (!waits && !was) return fail("unknown", 404);
        const account = (waits || was).account;
        const member = group.members[account];
        if (body.approve !== true) {
          // «Відхилити»: for good, until the owner gives it back («Повернути доступ»)
          if (!waits) return answer({ version: group.version, freed });
          const { account: _a, at: _t, ...st } = waits;
          delete group.waiting[node];
          bar(node, account, st);
          return done();
        }
        // the PC as it waits now, or as it was when it was taken off: it has its place again without asking
        const st = waits ? (({ account: _a, at: _t, ...rest }) => rest)(waits) : was.st && was.st.wgKey ? was.st : null;
        if (st && member && !member.stations[node]) {
          if (taken(group, account, { node, ...st })) return fail("taken", 409);
          if (Object.keys(member.stations).length >= MAX.stations) return fail("full", 409);
          member.stations[node] = await entryOf(group, { node, ...st }, null);
          if (!member.acc) await noteAcc(group, account, st.acc);
          group.removed = group.removed.filter((r) => r.node !== node);
        } else if (waits && st && member && !member.stations[node].meet) {
          // a PC that was in the group already and said its mailbox for the first time while it waited
          member.stations[node] = await entryOf(group, { node, ...st }, member.stations[node]);
        }
        if (waits) delete group.waiting[node];
        if (was) delete group.barred[node];
        if (member) delete member.hold;
        return done();
      }
      case "access": {
        if (!proved) return fail("station", 403);
        const camera = String(body.camera || "");
        if (!group.cameras[camera]) return fail("unknown", 404);
        const stations = [];
        for (const m of Object.values(group.members))
          for (const [node, s] of Object.entries(m.stations || {})) {
            if (group.hub && group.hub.key === s.wgKey) continue;
            if (s.ssh && s.meet && s.address) stations.push({ node, wgKey: s.wgKey, ssh: `${s.ssh} uh-${node}`, meet: s.meet, address: s.address });
          }
        stations.sort((a, b) => (a.node < b.node ? -1 : 1));
        const hub = group.hub && group.hub.ssh ? { node: group.hub.node, ssh: `${group.hub.ssh} uh-${group.hub.node}` } : null;
        // own: the way back of the camera's own account (wayBack)
        return answer({ ver: group.version, stations, hub, whole: whole(group, group.cameras[camera].owner), own: wayBack(group, group.cameras[camera].owner).map((x) => x.ssh) });
      }
      case "data": {
        if (!proved) return fail("station", 403); // only a station that is in the group
        const kind = String(body.kind || "");
        const value = body.value;
        if (!DATA_KINDS.includes(kind) || !value || typeof value !== "object" || Array.isArray(value)) return fail("bad request", 400);
        if (JSON.stringify(value).length > MAX_DATA) return fail("too big", 413);
        const before = (group.data || {})[kind];
        if (before && JSON.stringify(before.value) === JSON.stringify(value)) return answer({ version: group.version, freed });
        group.data = { ...(group.data || {}), [kind]: { value, at: now(), by: me } };
        return done();
      }
      case "hub": {
        if (group.hub && group.hub.account !== me && role !== "owner") return fail("role", 403);
        if (!group.hub && role !== "owner") return fail("role", 403);
        const key = String(body.key || "");
        const node = String(body.node || "");
        if (!WG_KEY.test(key) || !NODE.test(node)) return fail("bad request", 400);
        // never a place or a key that is another member's station
        const mineHub = group.hub ? group.hub.account : me;
        // A PC whose access was taken, or that was taken out of the group, never becomes its server; and the server
        // moves to another key only by a station that proved itself or right after the password (nobody «забрано»).
        const out = (group.barred || {})[node] || (group.barred || {})[await nodeOf(key)] || group.removed.some((r) => r.off && (r.node === node || r.key === key));
        if (out) return fail("barred", 403);
        // Who speaks for the group's server. The server that said its mailbox: that PC alone, proven (its address,
        // what it has applied and seen are its own words too). Its first mailbox: the PC that names the server's
        // place, with nothing asked; while a PC of this account is taken out of the group, as for a first server
        // then: only right after the password. Another key: as before.
        const mine_ = group.members[me].stations || {};
        const asHub = provedAs === "hub" || (provedAs === "station" && (mine_[who.node] || {}).wgKey === key);
        if (!group.hub) {
          if (!trusted && takenOut) return fail("password", 403);
        } else if (group.hub.key !== key) {
          if (!proved && !again) return fail("password", 403);
        } else if (group.hub.meet) {
          if (!asHub) return fail("station", 403);
        } else if (!asHub && ((who.node !== node && who.node !== (await nodeOf(key))) || (takenOut && !fresh))) return fail("password", 403);
        if (Object.entries(group.members).some(([id, m]) => id !== mineHub && Object.entries(m.stations || {}).some(([n, s]) => n === node || s.wgKey === key)))
          return fail("taken", 409);
        const endpoints = (Array.isArray(body.endpoints) ? body.endpoints : []).map(String).filter((e) => ENDPOINT.test(e)).slice(0, 8);
        const addresses = body.addresses && typeof body.addresses === "object" ? body.addresses : {};
        let changed = !group.hub || group.hub.key !== key || group.hub.node !== node || JSON.stringify(group.hub.endpoints) !== JSON.stringify(endpoints);
        // applied: the password generation the server has reached (every station removed until then is off it); a
        // station before 2.1.49 does not say it.
        const before = (group.hub && group.hub.applied) || 0;
        const applied = Number.isInteger(body.applied) ? Math.min(Math.max(body.applied, 0), group.passwordGen) : before;
        if (applied !== before) changed = true;
        // the server PC's own SSH key: the cameras' list of logins needs it (access); kept while it is not said
        const said = String(body.ssh || "").trim().split(/\s+/).slice(0, 2).join(" ");
        const same = group.hub && group.hub.key === key ? group.hub : {};
        // (said once for this key, its mailbox and SSH key are the server's own proven words: see above)
        const ssh = SSH_KEY.test(said) ? said : same.ssh || "";
        if (ssh !== ((group.hub && group.hub.ssh) || "")) changed = true;
        // its mailbox id (a call of its own proves itself by it), its version, and the generation it has SEEN: on, and
        // waiting for a landing, is not «not switched on yet»
        const meet = BOX_ID.test(String(body.meet || "")) ? String(body.meet) : same.meet || "";
        if (sshOf(body.acc) && (asHub || !(group.members[mineHub] || {}).acc) && (await noteAcc(group, mineHub, sshOf(body.acc)))) changed = true;
        const v = VERSION.test(String(body.v || "")) ? String(body.v) : same.v || "";
        const saw = Number.isInteger(body.saw) ? Math.min(Math.max(body.saw, 0), group.passwordGen) : same.saw || 0;
        if (meet !== (same.meet || "") || v !== (same.v || "") || saw !== (same.saw || 0)) changed = true;
        const more = { ...(ssh ? { ssh } : {}), ...(meet ? { meet } : {}), ...(v ? { v } : {}), ...(saw ? { saw } : {}) };
        group.hub = { account: group.hub ? group.hub.account : me, node, key, endpoints, applied, ...more };
        for (const m of Object.values(group.members))
          for (const [n, s] of Object.entries(m.stations || {})) {
            const address = String(addresses[n] ?? s.wgAddress);
            const fine = address === "" || WG_ADDRESS.test(address);
            if (fine && address !== s.wgAddress) {
              s.wgAddress = address;
              changed = true;
            }
          }
        if (!changed) return answer({ version: group.version, freed });
        return done();
      }
      case "camera": {
        // The caller has already claimed the camera in its registry (cameraClaim): here it only joins the group.
        const camera = String(body.camera || "");
        if (!CAMERA.test(camera)) return fail("bad request", 400);
        const there = group.cameras[camera];
        if (there && there.owner !== me) return fail("owned", 409);
        if (!there && Object.keys(group.cameras).length >= MAX.cameras) return fail("full", 409);
        const name = clean(body.name);
        // rec: what the members' stations show of it (its type and the like): a small plain object
        const rec = body.rec && typeof body.rec === "object" && !Array.isArray(body.rec) && JSON.stringify(body.rec).length <= 1024 ? body.rec : there?.rec;
        if (there && there.name === name && JSON.stringify(there.rec) === JSON.stringify(rec)) return answer({ version: group.version, freed });
        group.cameras[camera] = { ...(there || {}), owner: me, name, at: there?.at || now(), ...(rec ? { rec } : {}) };
        return done();
      }
      case "uncamera": {
        const camera = String(body.camera || "");
        const there = group.cameras[camera];
        if (!there) return fail("unknown", 404);
        if (there.owner !== me && !manager) return fail("role", 403);
        if (there.owner !== me && !trusted) return fail("password", 403);
        kept[camera] = keepOf(group, there.owner);
        delete group.cameras[camera];
        freed.push(camera);
        return done();
      }
      case "service": {
        if (role !== "owner") return fail("role", 403);
        const url = String(body.url || "");
        if (url && !/^https:\/\/[0-9A-Za-z.-]{3,253}(:\d{1,5})?\/?$/.test(url)) return fail("bad request", 400);
        group.service = url.replace(/\/$/, "");
        return done();
      }
      default:
        return fail("not found", 404);
    }
  }

  // The camera itself confirmed its word (bindCamera below): its entry gets the camera's own id and key. Not an action
  // of `act`: no request can name these two.
  async bind(me, camera, name, meet, wg) {
    const group = await this.group();
    if (!group || !group.members[me]) return fail("not found", 404);
    if (this.written(me) >= WRITES_PER_HOUR) return fail("too many", 429);
    this.written(me, true);
    const there = group.cameras[camera];
    if (there && there.owner !== me) return fail("owned", 409);
    if (!there && Object.keys(group.cameras).length >= MAX.cameras) return fail("full", 409);
    const { said, ...entry } = there || { name: "", at: now() };
    const address = entry.wg === wg && entry.address ? entry.address : (await firstFree(wg, "camera", addressesBut(group, wg))).address;
    group.cameras[camera] = { ...entry, owner: me, name: clean(name) || entry.name, meet, wg, address };
    return answer({ version: await this.save(group, me, "camera", "") });
  }

  // A bound camera says which stations it keeps: → the places that are in the group now, or null when this is not
  // that camera's group. What it said is kept with its entry when it changed, after a removal, and once a day: the
  // station shows «доступ забрано ✓» by it.
  // now = {have: who has a tunnel end on it (the group's server too), keys: whose SSH key it holds by name, old: how
  // many SSH keys with no name, fly: it is flown or cannot tell}.
  async heard(camera, meet, said) {
    const group = await this.group();
    const entry = group && group.cameras[camera];
    if (!entry || !entry.meet || entry.meet !== meet) return null;
    const t = now();
    const was = entry.said;
    const holds = (x) => [...new Set([...(x.have || []), ...(x.keys || [])])];
    const print = (x) => JSON.stringify([x.have || [], x.keys || [], x.old || 0, Boolean(x.fly)]);
    const removal = Math.max(0, ...group.removed.map((r) => r.at), ...Object.values(group.barred || {}).map((b) => b.at));
    const same = was && print(was) === print(said);
    const less = was && !same && (Boolean(was.fly) === Boolean(said.fly) || !said.fly) && (said.old || 0) <= (was.old || 0) && holds(said).every((node) => holds(was).includes(node));
    // holding less, or landed: kept at once (the owner's line waits for it); anything else not more often than the gap
    const changed = was && !same && (less || t - was.at >= SAID_GAP_S);
    if (!was || changed || was.at <= removal || t - was.at > SAID_AGAIN_S) {
      // after: the latest removal this word was heard after (the second alone does not tell the order)
      entry.said = { have: said.have, keys: said.keys, old: said.old, fly: said.fly, at: t, after: removal };
      group.version += 1;
      await this.ctx.storage.put("g", group);
    }
    const way = wayBack(group, entry.owner).map((x) => x.name);
    const allowed = [...nodesOf(group), ...way];
    // the account's key from before stays until this camera says it holds the new one (never a moment with neither)
    if (way.length && !(said.keys || []).includes(way[0])) allowed.push(...((group.members[entry.owner] || {}).olds || []));
    if (group.hub) allowed.push(await nodeOf(group.hub.key)); // the group's server as a camera names it: by its key
    // whole: every PC of the group said its key AND this camera holds each of them by name: only then may it drop the
    // keys that bear no name
    return { allowed, whole: whole(group, entry.owner) && keyNames(group).every((node) => (said.keys || []).includes(node)) };
  }

  // The account is deleted: the group goes on without him (an admin, else the oldest member, becomes the owner), or
  // is deleted when nobody else is in it. → {mine: his cameras, freed: the others' cameras now in no group, code}
  // Would this account's leaving strand a group: its PC is the server and others are in it (see `remove`)?
  async serverOf(me) {
    const group = await this.group();
    return Boolean(group && group.members[me] && group.hub && group.hub.account === me && this.heir(group, me));
  }

  async drop(me) {
    const group = await this.group();
    if (!group) return { mine: [], freed: [], code: "", kept: {} };
    delete group.requests[me];
    if (!group.members[me]) {
      await this.ctx.storage.put("g", group);
      return { mine: [], freed: [], code: "", kept: {} };
    }
    const mine = [];
    const kept = {};
    const wasOwner = group.members[me].role === "owner";
    const heir = this.heir(group, me);
    this.dropMember(group, me, mine, kept);
    if (!heir) {
      const code = group.code;
      const freed = Object.keys(group.cameras);
      await this.ctx.storage.deleteAll();
      return { mine, freed, code, kept };
    }
    if (wasOwner) heir[1].role = "owner";
    await this.save(group, me, "account-deleted", me);
    return { mine, freed: [], code: "", kept };
  }

  // May this invitation code let a new person register (fresh, not used up)? spend: count one registration.
  async codeLetsIn(code, spend) {
    const group = await this.group();
    if (!group || group.code !== code) return false;
    const uses = group.codeUses || 0;
    if (now() - (group.codeAt || group.created) > CODE_LIFE_S || uses >= CODE_REGISTRATIONS) return false;
    if (spend) {
      group.codeUses = uses + 1;
      await this.ctx.storage.put("g", group);
    }
    return true;
  }

  // --- an account's groups ("a:<account id>") ------------------------------------------------------------
  async list() {
    return (await this.ctx.storage.get("groups")) || [];
  }

  async add(id) {
    const groups = await this.list();
    if (groups.includes(id)) return true;
    if (groups.length >= MAX.groups) return false;
    await this.ctx.storage.put("groups", [...groups, id]);
    return true;
  }

  async take(id) {
    await this.ctx.storage.put("groups", (await this.list()).filter((g) => g !== id));
  }

  // The cameras this account owns (so its deletion frees them all, also those in no group now).
  async owned() {
    return (await this.ctx.storage.get("cameras")) || [];
  }

  async disown(keys) {
    await this.ctx.storage.put("cameras", (await this.owned()).filter((c) => !keys.includes(c)));
  }

  async own(camera) {
    const cameras = await this.owned();
    if (!cameras.includes(camera)) await this.ctx.storage.put("cameras", [...cameras, camera].slice(-1000));
  }

  // --- a camera ("c:<hash>"): {account, group} --------------------------------------------------------------
  async camera() {
    return (await this.ctx.storage.get("c")) || null;
  }

  // One record per key of a camera: {account, group, id, keys}. id = the camera's one id in groups (the key it was
  // first seen by), keys = every key it is known by (its chip serial, its MACs), so a camera first seen by its MAC and
  // later by its chip stays the same camera on every PC.
  async write(record) {
    await this.ctx.storage.put("c", record);
  }

  async unclaim(group) {
    const c = await this.camera();
    if (c && (!group || c.group === group)) await this.ctx.storage.put("c", { ...c, group: "" });
  }

  async forget() {
    await this.ctx.storage.deleteAll();
  }

  // --- an invitation code ("i:<hash>") ------------------------------------------------------------------------
  async target() {
    return (await this.ctx.storage.get("i")) || "";
  }

  async point(id) {
    await this.ctx.storage.put("i", id);
  }

  // --- a one-time word ("w:<hash>"): {account, group, hashes, name, at} ---------------------------------------
  async putWord(pending) {
    await this.ctx.storage.put("p", pending);
    await this.ctx.storage.setAlarm(Date.now() + (WORD_LIFE_S + 60) * 1000); // a word nobody said goes by itself
  }

  // Only an object that holds a word ever sets an alarm.
  async alarm() {
    if (await this.ctx.storage.get("p")) await this.ctx.storage.deleteAll();
  }

  // Once, and only while it is fresh.
  async takeWord() {
    const pending = await this.ctx.storage.get("p");
    await this.ctx.storage.deleteAll();
    return pending && now() - pending.at <= WORD_LIFE_S ? pending : null;
  }
}

const object = (env, name) => env.GROUPS.get(env.GROUPS.idFromName(name));
const codeObject = async (env, code) => object(env, "i:" + (await sha256hex(code)));

async function readBody(request) {
  if (request.method !== "POST") return {};
  const text = await readText(request, MAX_BODY);
  if (text === null) return null;
  if (!text) return {};
  try {
    const body = JSON.parse(text);
    return body && typeof body === "object" && !Array.isArray(body) ? body : null;
  } catch {
    return null;
  }
}

// The signed-in caller: {account, email} or null.
async function caller(request, env) {
  const match = (request.headers.get("authorization") || "").match(/^Bearer ([0-9a-f]{32})\.[0-9a-f]{64}$/);
  if (!match) return null;
  const session = await sessionSince(request, env);
  return session ? { account: match[1], email: session.email, age: session.age } : null;
}

// The cameras' records of these keys (and of every key they know): {records: [[key, record]], keys}.
async function cameraRecords(env, hashes) {
  const keys = [...hashes];
  const records = [];
  for (let i = 0; i < keys.length && i < 32; i += 1) {
    const record = await object(env, "c:" + keys[i]).camera();
    if (!record) continue;
    records.push([keys[i], { ...record, id: record.id || keys[i], keys: record.keys || [keys[i]] }]);
    for (const k of records.at(-1)[1].keys) if (!keys.includes(k)) keys.push(k);
  }
  return { records, keys };
}

// The camera (by all its keys) is this account's and goes into `group`: "" or the refusal; its one id in `out.id`.
// bound: {meet, wg} the camera itself confirmed (bindCamera); what it confirmed before stays otherwise.
async function claimCamera(env, me, group, hashes, out, bound = null) {
  const { records, keys } = await cameraRecords(env, hashes);
  if (records.some(([, r]) => r.account !== me)) return "owned";
  if (records.some(([, r]) => r.group && r.group !== group)) return "in group";
  const id = records.length ? records[0][1].id : hashes[0];
  const before = records.map(([, r]) => r).find((r) => r.meet);
  const own = bound || (before ? { meet: before.meet, wg: before.wg } : {});
  for (const key of keys) await object(env, "c:" + key).write({ account: me, group, id, keys, ...own });
  for (const key of keys) await object(env, "a:" + me).own(key);
  out.id = id;
  return "";
}

// A camera left a group: every key of it says so. keep: the stations that stay on it (its own account's), told to
// the camera's own box; not given = it never was in the group.
async function unclaimCamera(env, group, camera, keep) {
  const { records, keys } = await cameraRecords(env, [camera]);
  for (const key of keys) await object(env, "c:" + key).unclaim(group);
  const bound = records.map(([, r]) => r).find((r) => r.meet && r.group === group);
  if (keep && bound) await cameraLeft(env, bound.meet, bound.id, keep);
}

// A station of an account that is in a group (worker.js: the relay's credentials).
export async function inGroup(env, account) {
  return Boolean(env.GROUPS) && (await object(env, "a:" + account).list()).length > 0;
}

// box.js: a camera sent the one-time word of «camera {bind}» → its one id in groups, "" when the word is unknown,
// spent or old, or the camera is another account's by now.
export async function bindCamera(env, meet, wg, word) {
  const pending = await object(env, "w:" + (await sha256hex(word))).takeWord();
  if (!pending) return "";
  const group = object(env, "g:" + pending.group);
  if ((await group.read(pending.account, -1)).status !== 200) return "";
  const claimed = {};
  if (await claimCamera(env, pending.account, pending.group, pending.hashes, claimed, { meet, wg })) return "";
  const done = await group.bind(pending.account, claimed.id, pending.name, meet, wg);
  if (done.status === 200) return claimed.id;
  const read = await group.read(pending.account, -1);
  if (read.status !== 200 || !read.body.group.cameras.some((c) => c.id === claimed.id))
    await unclaimCamera(env, pending.group, claimed.id);
  return "";
}

// box.js: a bound camera keeps the stations `have` → those that have to go, or null: nobody (also when it cannot be
// told, and when it would be all of them). cam = {id, keep?} from the camera's own box.
// said = {have, keys, old, fly} (Groups.heard). Never while the camera is flown or cannot tell (it is only noted
// then); never when no way in would be left: one of those with a tunnel end on it (the group's server counts) stays.
export async function whoGoes(env, meet, cam, said) {
  const record = await object(env, "c:" + cam.id).camera();
  let allowed = null;
  let whole = false;
  if (record && record.group) {
    if (record.meet !== meet) return null;
    const heard = await object(env, "g:" + record.group).heard(record.id || cam.id, meet, said);
    if (heard) ({ allowed, whole } = heard);
  } else if ((!record || record.meet === meet) && Array.isArray(cam.keep)) allowed = cam.keep;
  if (!allowed || said.fly) return null;
  const gone = [...new Set([...said.have, ...said.keys])].filter((node) => !allowed.includes(node));
  return { gone: gone.length && said.have.some((node) => allowed.includes(node)) ? gone.sort() : null, whole };
}

// After a change: the accounts' lists and the cameras' registry follow the group.
async function follow(env, id, result) {
  for (const camera of result.freed || []) await unclaimCamera(env, id, camera, (result.kept || {})[camera] || []);
  if (result.joined) await object(env, "a:" + result.joined).add(id);
  if (result.left) await object(env, "a:" + result.left).take(id);
}

const out = (result) => {
  const { freed, kept, joined, left, old, members, ...body } = result.body;
  return json(body, result.status);
};

export async function groupRequest(request, env, url, net) {
  const who = await caller(request, env);
  if (!who) return json({ error: "session" }, 401);
  const body = await readBody(request);
  if (body === null) return json({ error: "bad request" }, 400);
  const me = who.account;
  const path = url.pathname.slice("/v1/group/".length);
  // «X-Uh-Station: <node>.<the station's mailbox secret>»: which PC of the account calls (Groups.proven). null: a
  // station from before the direct tunnels.
  const named = (request.headers.get("x-uh-station") || "").match(/^([0-9a-f]{10})\.([\x21-\x7e]{20,200})$/);
  const pc = named ? { node: named[1], secret: named[2], age: who.age } : null;
  // A station from before the direct tunnels is not served in a group any more: it reads nothing and changes nothing
  // (it may still leave). What it has on its own disk and on its cameras goes on working.
  // (the list of one's groups, making a group and leaving one are the account's own things)
  // (freeing the account's own camera is the account's act too: a camera reset to the stock firmware never waits)
  const free = path === "mine" || path === "create" || path === "release" || /^[0-9a-f]{32}\/(leave|delete)$/.test(path);
  if (!pc && !free) return json({ error: "update" }, 403);

  if (path === "mine" && request.method === "GET") {
    const groups = [];
    for (const id of await object(env, "a:" + me).list()) {
      const read = await object(env, "g:" + id).read(me, -1);
      if (read.status === 200) {
        const { name, role, cameras } = read.body.group;
        groups.push({ id, name, role, cameras: cameras.filter((c) => c.owner === me).map((c) => c.id) });
      } else await object(env, "a:" + me).take(id); // left or deleted meanwhile
    }
    return json({ groups, cameras: await object(env, "a:" + me).owned() });
  }

  // (a call with no station named still says how old its session is: «right after the password»)
  const said = pc || { node: "", secret: "", age: who.age };
  if (path === "release" && request.method === "POST") return releaseCamera(env, me, body, said);

  if (path === "create" && request.method === "POST") {
    if (await limited(env, net, "group-create", 20)) return json({ error: "too many" }, 429);
    const id = hex(random(16));
    const mine = object(env, "a:" + me);
    if ((await mine.list()).length >= MAX.groups) return json({ error: "full" }, 409);
    const code = newCode();
    await (await codeObject(env, code)).point(id);
    // The group first, then the account's list: `mine` drops from the list a group that is not there.
    const made = await object(env, "g:" + id).make(id, body.name, me, who.email, body.callsign, code);
    if (made.status === 200 && !(await mine.add(id))) {
      // the list got full meanwhile
      await object(env, "g:" + id).forget();
      await (await codeObject(env, code)).point("");
      return json({ error: "full" }, 409);
    }
    return json(made.body, made.status);
  }

  if (path === "join" && request.method === "POST") {
    // An invitation code is 60 random bits; tries are counted per caller network too.
    if (await limited(env, net, "group-join", 30)) return json({ error: "too many" }, 429);
    const code = normCode(body.code);
    if (!code) return json({ error: "code" }, 403);
    const id = await (await codeObject(env, code)).target();
    if (!GROUP_ID.test(id)) return json({ error: "code" }, 403);
    const st = body.station === undefined ? null : await station(body.station);
    if (body.station !== undefined && !st) return json({ error: "bad request" }, 400);
    const asked = await object(env, "g:" + id).ask(me, who.email, body.callsign, st, code, who.age >= 0 && who.age <= FRESH_S);
    if (asked.status === 200 && asked.body.state === "member") await object(env, "a:" + me).add(id);
    return json(asked.body, asked.status);
  }

  const match = path.match(/^([0-9a-f]{32})(?:\/([a-z]+))?$/);
  if (!match) return json({ error: "not found" }, 404);
  const [, id, action] = match;
  const group = object(env, "g:" + id);
  if (!action) {
    if (request.method !== "GET") return json({ error: "method" }, 405);
    const since = Number(url.searchParams.get("since") ?? -1);
    const read = await group.read(me, Number.isInteger(since) ? since : -1, pc);
    return json(read.body, read.status);
  }
  if (request.method !== "POST") return json({ error: "method" }, 405);

  let word = "";
  if (action === "camera") {
    // {camera, aliases?}: the camera's keys (the chip serial first, then its MACs; licences.camera_hashes).
    const camera = String(body.camera || "");
    if (!CAMERA.test(camera)) return json({ error: "bad request" }, 400);
    const aliases = (Array.isArray(body.aliases) ? body.aliases : []).map(String).filter((k) => CAMERA.test(k));
    const read = await group.read(me, -1);
    if (read.status !== 200) return json(read.body, read.status);
    if (await group.needsPassword(me, said)) return json({ error: "password" }, 403);
    const hashes = [...new Set([camera, ...aliases])].slice(0, 8);
    if (body.bind === true) {
      const { records } = await cameraRecords(env, hashes);
      if (records.some(([, r]) => r.account !== me)) return json({ error: "owned" }, 409);
      if (records.some(([, r]) => r.group && r.group !== id)) return json({ error: "in group" }, 409);
      word = hex(random(16));
      await object(env, "w:" + (await sha256hex(word))).putWord({ account: me, group: id, hashes, name: clean(body.name), at: now() });
      // Not in this group yet: it comes in when the camera itself says the word.
      if (!records.some(([, r]) => r.group === id)) return json({ version: read.body.version, pending: true, word });
    }
    const claimed = {};
    const refused = await claimCamera(env, me, id, hashes, claimed);
    if (refused) return json({ error: refused }, 409);
    body.camera = claimed.id;
  }
  if (action === "uncamera") {
    const camera = String(body.camera || "");
    if (!CAMERA.test(camera)) return json({ error: "bad request" }, 400);
  }
  if (action === "decide" || action === "remove" || action === "role" || action === "owner") {
    if (!ACCOUNT_ID.test(String(body.account || ""))) return json({ error: "bad request" }, 400);
  }

  const result = await group.act(me, action, body, said);
  if (result.status !== 200) {
    // The camera was claimed for this group above, but the group did not take it (full, too many writes): its record
    // must not say it is here, or no other group could ever have it.
    if (action === "camera") {
      const read = await group.read(me, -1);
      if (read.status !== 200 || !read.body.group.cameras.some((c) => c.id === body.camera)) await unclaimCamera(env, id, body.camera);
    }
    return out(result);
  }
  if (action === "camera") result.body.id = body.camera; // the id the group's list knows it by
  if (word) result.body.word = word;
  await follow(env, id, result.body);
  if (result.body.wake) {
    await askCameras(env, result.body.wake);
    delete result.body.wake;
  }
  if (result.body.old) {
    await (await codeObject(env, result.body.code)).point(id);
    await (await codeObject(env, result.body.old)).point("");
  }
  if (result.body.gone) {
    await (await codeObject(env, result.body.code)).point("");
    for (const member of result.body.members) await object(env, "a:" + member).take(id);
    return json({ ok: true });
  }
  return out(result);
}

// «Вийти на всіх інших ПК», a new password by a letter's code (account.js): this account's other stations leave every
// group; `keep` is the asking station's place ("" none). → [{id, …dropOthers}] of the groups that changed.
export async function othersOff(env, me, keep) {
  const changed = [];
  for (const id of await object(env, "a:" + me).list()) {
    const left = await object(env, "g:" + id).dropOthers(me, keep);
    if (!left) continue;
    const { wake, ...told } = left;
    await askCameras(env, wake);
    changed.push({ id, ...told });
  }
  return changed;
}

// A new account by a group's invitation code (account.js): true when the code is live; spend: count one registration.
export async function inviteLetsIn(env, code, spend = false) {
  const plain = normCode(code);
  if (!plain || !env.GROUPS) return false;
  const id = await (await codeObject(env, plain)).target();
  return GROUP_ID.test(id) ? object(env, "g:" + id).codeLetsIn(plain, spend) : false;
}

// POST /v1/group/release {cameras: [key, …]} (owner 2026-12-22, «Повернути стандартну прошивку»): the camera's own
// account lets it go — out of its group and no longer its. Nobody else can (a group's owner or member who does not
// own it gets 403 «owned» and nothing changes); a camera the cloud does not know is simply done (a repeat is harmless).
async function releaseCamera(env, me, body, who = null) {
  const hashes = (Array.isArray(body.cameras) ? body.cameras : []).map(String).filter((k) => CAMERA.test(k)).slice(0, 8);
  if (!hashes.length) return json({ error: "bad request" }, 400);
  const { records, keys } = await cameraRecords(env, hashes);
  if (records.some(([, r]) => r.account !== me)) return json({ error: "owned" }, 403);
  const done = new Set();
  for (const [, r] of records) {
    if (!r.group || done.has(r.group + r.id)) continue;
    done.add(r.group + r.id);
    const result = await object(env, "g:" + r.group).act(me, "uncamera", { camera: r.id }, who);
    if (result.status === 200) await follow(env, r.group, result.body);
    // Refused: nothing of it is forgotten, and the station asks again later. Only a camera the group does not hold as
    // this account's (404, «role») has nothing to wait for there.
    else if (result.status !== 404 && result.body.error !== "role") return json(result.body, result.status);
  }
  for (const key of keys) await object(env, "c:" + key).forget();
  await object(env, "a:" + me).disown(keys);
  return json({ ok: true, released: records.length > 0 });
}

// POST /v1/account/delete {authKey}: the password once more, then the account leaves every group (an owner's group
// goes to its oldest member, or is deleted with nobody left), its cameras are free again and the
// account with its data is gone.
export async function deleteAccount(request, env) {
  if (request.method !== "POST") return json({ error: "method" }, 405);
  const match = (request.headers.get("authorization") || "").match(/^Bearer ([0-9a-f]{32})\.([0-9a-f]{64})$/);
  if (!match) return json({ error: "session" }, 401);
  const body = await readBody(request);
  if (!body) return json({ error: "bad request" }, 400);
  const account = env.ACCOUNT.get(env.ACCOUNT.idFromName(match[1]));
  const checked = await account.confirm(match[2], String(body.authKey || ""));
  if (checked.status !== 200) return json(checked.body, checked.status);
  const me = match[1];
  for (const id of await object(env, "a:" + me).list()) if (await object(env, "g:" + id).serverOf(me)) return json({ error: "server mine" }, 409);
  for (const id of await object(env, "a:" + me).list()) {
    const result = await object(env, "g:" + id).drop(me);
    for (const camera of result.mine) {
      const c = await object(env, "c:" + camera).camera();
      if (c && c.meet) await cameraLeft(env, c.meet, c.id || camera, result.kept[camera] || []);
      await object(env, "c:" + camera).forget();
    }
    for (const camera of result.freed) await unclaimCamera(env, id, camera, result.kept[camera] || []);
    if (result.code) await (await codeObject(env, result.code)).point("");
  }
  for (const camera of await object(env, "a:" + me).owned()) {
    const c = await object(env, "c:" + camera).camera();
    if (c && c.account === me) await object(env, "c:" + camera).forget();
  }
  await object(env, "a:" + me).forget();
  await account.erase();
  await tellOwner(env, checked.body.email, "deleted");
  return json({ ok: true });
}
