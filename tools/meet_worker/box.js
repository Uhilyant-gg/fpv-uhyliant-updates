// The mailbox (direct tunnels, docs/superpowers/specs/2026-12-23-direct-tunnels-plan.md, PR 1): one call per device per
// tick, whatever the number of its peers. Beside the older /v1/where and /v1/cam calls, which stay for one release.
//
// POST /v1/look/<id>   Authorization: Bearer <the device's secret>
//   body {key, rec?, want?: [id ≤ 32], word?, have?: [node ≤ 64], keys?: [node ≤ 64], old?: n, fly?: true}
//   → {ip, letters: [{from, rec, ip, at}], gone?: [node], bound?: true | false, ask?: true, whole?: true}
//   <id> = sha256("uh-meet-hub-2\n" + secret + "\n" + key), first 32 hex (the hub's rule since 2.1.38, src/app/meet.py
//   hub_id_for), now for every station and every camera: the id proves itself, so nothing is pinned and nobody takes a
//   box by knowing its id; 403 «id» for a secret and a key that do not give it. key = the device's WireGuard public key.
//   rec    the device's own record (≤ 2 KB), left as a letter in the box of every id in `want`.
//   want   whose letters the device reads (not said: as in its last look). A box takes letters ONLY from the ids of its owner's last `want`: both ends
//          have to want each other, a stranger or a removed station fills nothing.
//   letters  the newest per sender, valid 1 h. `ip` is the sender's public address as this Worker saw it.
//   A letter is written into the other box only when the record or the address changed, when it is older than 30 min,
//   or when the other end wrote and has no letter of ours yet (it was switched on after us).
//   word   (a camera) the one-time word its station got from «camera» (group.js) and wrote on it over the camera's own
//          link: the camera's entry in its group gets this id and key. → bound.
//   have   (a camera) who has a tunnel end on it: its stations and the group's server (their places in the group,
//          «node»); keys: whose SSH key it holds by name; old: how many SSH keys with no name; fly: it is flown, or
//          cannot tell. → gone: those of have and keys that are no longer in its group at this moment. Never while
//          `fly` (what it said is only noted), never when nobody with a tunnel end would be left, and nothing when the
//          group cannot be read: a fault here must not empty a camera. A camera that left its group keeps the stations
//          of its own account (`keep`). whole: every PC of its group said its own key and the camera holds each by
//          name: only then does it drop keys that bear no name. ask (to a look without `have`): a station left the
//          group, say what you hold now; the question stays until such a look was answered on the ground.
//
// Storage: the rendezvous' own Durable Object class (worker.js Where) under the name «box:<id>» — no new class, no
// migration. «b» {want, sent: {id: {h, at, no?}}}, «l:<from>» one letter, «cam» {id, keep?}: the camera this box is
// (the only part the cloud's copy takes, backup.js). The limit is counted in the object's memory, per device and not
// per network: several cameras behind one router do not lock each other out.
// A box nobody looked into for BOX_IDLE_S is emptied by its alarm, unless it is a camera's («cam»).

import { network, readText } from "./limits.js";
import { bindCamera, whoGoes } from "./group.js";

const ID = /^[0-9a-f]{32}$/;
const KEY = /^[A-Za-z0-9+/]{43}=$/;
const NODE = /^[0-9a-f]{10}$/;
const WORD = /^[0-9a-f]{32}$/;
const MAX_BODY = 8192;
const MAX_REC = 2048;
const MAX_WANT = 32;
const MAX_HAVE = 64;
const LETTER_LIFE_S = 3600;
const LETTER_AGAIN_S = 1800;
const REFUSED_AGAIN_S = 600;
const LETTERS_A_LOOK = 16; // the rest go with the next look (the free plan's 50 subrequests a request)
const LOOKS_A_MINUTE = 60; // a searching station looks every 2 s
const NET_A_MINUTE = 1200; // before any object is touched; room for a whole group behind one address
const BOX_IDLE_S = 30 * 24 * 3600;
const ALARM_AGAIN_S = 24 * 3600; // the alarm is moved at most this often

const json = (value, status = 200) =>
  new Response(JSON.stringify(value), {
    status,
    headers: { "content-type": "application/json", "cache-control": "no-store" },
  });

async function sha256hex(text) {
  const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(text));
  return [...new Uint8Array(digest)].map((b) => b.toString(16).padStart(2, "0")).join("");
}

export async function idFor(secret, key) {
  return (await sha256hex("uh-meet-hub-2\n" + secret + "\n" + key)).slice(0, 32);
}

const list = (value, shape, max) =>
  Array.isArray(value) && value.length <= max && value.every((v) => typeof v === "string" && shape.test(v))
    ? [...new Set(value)].sort()
    : null;

const seconds = () => Math.floor(Date.now() / 1000);
const box = (env, id) => env.WHERE.get(env.WHERE.idFromName("box:" + id));

// --- inside one box (methods of worker.js Where call these with the object itself) ---------------------------

// The owner looks: → {letters, push: [ids to write a letter to], cam} or null (too often).
export async function boxLook(self, { want, print, write, said }) {
  const own = String((self.ctx.id && self.ctx.id.name) || "").slice(4); // «box:<id>»
  if (want) want = want.filter((id) => id !== own);
  const minute = Math.floor(Date.now() / 60000);
  if (!self.looks || self.looks.minute !== minute) self.looks = { minute, count: 0 };
  self.looks.count += 1;
  if (self.looks.count > LOOKS_A_MINUTE) return null;
  const now = seconds();
  const stored = (await self.ctx.storage.get("b")) || { want: [], sent: {} };
  if (!want) want = stored.want; // not said: as before
  let changed = JSON.stringify(stored.want) !== JSON.stringify(want);
  const letters = [];
  const dead = [];
  for (const [name, letter] of await self.ctx.storage.list({ prefix: "l:" })) {
    const from = name.slice(2);
    if (!want.includes(from) || now - letter.at > LETTER_LIFE_S) dead.push(name);
    else letters.push({ from, ...letter });
  }
  if (dead.length) await self.ctx.storage.delete(dead);
  const sent = {};
  const push = [];
  for (const id of want) {
    const last = stored.sent[id];
    const heard = letters.find((l) => l.from === id);
    const due =
      !last ||
      last.h !== print ||
      now - last.at >= LETTER_AGAIN_S ||
      // refused then: the other end did not want us yet. It wrote since, or enough time went by.
      (last.no && ((heard && heard.at >= last.at) || now - last.at >= REFUSED_AGAIN_S));
    if (write && due && push.length < LETTERS_A_LOOK) {
      push.push(id);
      sent[id] = { h: print, at: now };
      changed = true;
    } else if (last) sent[id] = last;
  }
  let al = stored.al || 0;
  if (now - al >= ALARM_AGAIN_S) {
    al = now;
    changed = true;
    await self.ctx.storage.setAlarm((now + BOX_IDLE_S) * 1000);
  }
  if (changed) {
    await self.ctx.storage.put("b", { want, sent, al });
    await self.keepName();
  }
  // (a look that says what the owner holds answers «ask now»: the mark is taken off once that answer is made, boxAsked)
  const ask = Boolean(await self.ctx.storage.get("ask"));
  return { letters, push, ask, cam: (await self.ctx.storage.get("cam")) || null };
}

// The box's alarm (worker.js Where.alarm): → true when this object is a box. One nobody looked into for BOX_IDLE_S is
// emptied; a camera's stays (what the cloud knows of it is here).
export async function boxAlarm(self) {
  const stored = await self.ctx.storage.get("b");
  if (!stored) return false;
  if (await self.ctx.storage.get("cam")) return true;
  const left = (stored.al || 0) + BOX_IDLE_S - seconds();
  if (left > 0) await self.ctx.storage.setAlarm((seconds() + left) * 1000);
  else {
    await self.ctx.storage.deleteAll();
    self.named = false;
  }
  return true;
}

// A letter from `from`: taken only when this box's owner wants it.
export async function boxLetter(self, from, rec, ip) {
  const stored = await self.ctx.storage.get("b");
  if (!stored || !stored.want.includes(from)) return false;
  await self.ctx.storage.put("l:" + from, { rec, ip, at: seconds() });
  return true;
}

// These ids did not take the letter: asked again later (boxLook).
export async function boxRefused(self, ids) {
  const stored = await self.ctx.storage.get("b");
  if (!stored) return;
  for (const id of ids) if (stored.sent[id]) stored.sent[id].no = true;
  await self.ctx.storage.put("b", stored);
}

// «Ask who goes now»: kept until the box's owner looks saying what it holds.
export async function boxAsk(self) {
  if (!(await self.ctx.storage.get("b"))) return; // nobody ever looked into it: no box is made by this
  await self.ctx.storage.put("ask", seconds());
}

// … answered: the camera said what it holds and was told who goes.
export async function boxAsked(self) {
  await self.ctx.storage.delete("ask");
}

// The camera this box is. keep: it left its group, these stations (its own account's) stay on it.
export async function boxCamera(self, id, keep) {
  const cam = keep ? { id, keep } : { id };
  await self.ctx.storage.put("cam", cam);
  await self.keepName();
}

// --- the Worker's side ----------------------------------------------------------------------------------------

const nets = { minute: 0, by: new Map() };
function netTooOften(net) {
  const minute = Math.floor(Date.now() / 60000);
  if (nets.minute !== minute) {
    nets.minute = minute;
    nets.by.clear();
  }
  const count = (nets.by.get(net) || 0) + 1;
  nets.by.set(net, count);
  return count > NET_A_MINUTE;
}

// A station left a group (group.js): its cameras ask who goes with their very next look (the answer `ask`).
export async function askCameras(env, meets) {
  for (const meet of meets || []) if (ID.test(String(meet || ""))) await box(env, meet).boxAsk();
}

// A camera left its group (group.js): its box remembers which stations stay.
export async function cameraLeft(env, meet, camera, keep) {
  if (ID.test(String(meet || ""))) await box(env, meet).boxCamera(camera, keep);
}

export async function lookRequest(request, env, id, ip) {
  if (request.method !== "POST") return json({ error: "method" }, 405);
  if (!ID.test(id)) return json({ error: "not found" }, 404);
  const auth = request.headers.get("authorization") || "";
  const secret = auth.startsWith("Bearer ") ? auth.slice(7).trim() : "";
  if (secret.length < 20 || secret.length > 200) return json({ error: "token" }, 401);
  if (netTooOften(network(ip))) return json({ error: "too many" }, 429);
  const text = await readText(request, MAX_BODY);
  if (text === null) return json({ error: "too big" }, 413);
  let body;
  try {
    body = JSON.parse(text);
  } catch {
    return json({ error: "json" }, 400);
  }
  if (body === null || typeof body !== "object" || Array.isArray(body)) return json({ error: "json" }, 400);
  const key = String(body.key || "");
  if (!KEY.test(key)) return json({ error: "bad request" }, 400);
  if ((await idFor(secret, key)) !== id) return json({ error: "id" }, 403);

  const rec = body.rec === undefined ? null : body.rec;
  if (rec !== null && (typeof rec !== "object" || Array.isArray(rec) || JSON.stringify(rec).length > MAX_REC))
    return json({ error: "bad request" }, 400);
  const want = body.want === undefined ? undefined : list(body.want, ID, MAX_WANT);
  const have = body.have === undefined ? null : list(body.have, NODE, MAX_HAVE);
  const keys = body.keys === undefined ? [] : list(body.keys, NODE, MAX_HAVE);
  const old = body.old === undefined ? 0 : body.old;
  const word = body.word === undefined ? "" : String(body.word);
  if (want === null || (body.have !== undefined && !have) || !keys || (word && !WORD.test(word))) return json({ error: "bad request" }, 400);
  if (!Number.isInteger(old) || old < 0 || old > MAX_HAVE || (body.fly !== undefined && typeof body.fly !== "boolean")) return json({ error: "bad request" }, 400);

  // A look with a word writes no letters (they go with the next one): binding a camera takes its own share of the
  // requests one call may make.
  const mine = box(env, id);
  const print = rec ? await sha256hex(ip + "\n" + JSON.stringify(rec)) : "";
  const looked = await mine.boxLook({ want, print, write: Boolean(rec) && !word, said: Boolean(have) });
  if (!looked) return json({ error: "too many" }, 429);
  const refused = [];
  for (const to of looked.push) if (!(await box(env, to).boxLetter(id, rec, ip))) refused.push(to);
  if (refused.length) await mine.boxRefused(refused);

  const answer = { ip, letters: looked.letters };
  let asked = looked.ask && Boolean(have) && body.fly !== true; // answered below, unless the group cannot be read
  if (looked.ask && !have) answer.ask = true;
  let cam = looked.cam;
  if (word && env.GROUPS) {
    const camera = await bindCamera(env, id, key, word);
    answer.bound = Boolean(camera);
    if (camera) {
      await mine.boxCamera(camera);
      cam = { id: camera };
    }
  }
  if (have && (have.length || keys.length) && cam && env.GROUPS) {
    let told = null;
    try {
      told = await whoGoes(env, id, cam, { have, keys, old, fly: body.fly === true });
    } catch {
      told = null; // the group cannot be read: nobody goes, and the question stays for the next look
      asked = false;
    }
    if (told && told.gone && told.gone.length) answer.gone = told.gone;
    if (told && told.whole) answer.whole = true;
  }
  if (asked) await mine.boxAsked();
  return json(answer);
}
