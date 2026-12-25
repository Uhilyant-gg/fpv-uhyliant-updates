// «Довідник» (rendezvous) for FPV Uhyliant: where a station / camera is now.
// The same worker keeps the stations' cloud accounts: /v1/account/* and /v1/data, see account.js; and the firmware
// licences: /v1/licence/*, see licence.js; the groups: /v1/group/* and /v1/account/delete, see group.js; and the
// cameras' own passes and removed stations: /v1/cam/*, see camera.js; and the mailbox of the direct tunnels:
// /v1/look/*, see box.js.
// Owner's choice 2026-12-07 («2 зараз, 1 потім»): no relay, only addresses, so a camera finds its group PC after the
// PC changed network (and both punch through NAT at once).
//
// PUT /v1/where/<id>   Authorization: Bearer <token>   body: JSON record (≤ 2 KB)
//   The first writer of an id pins sha256(token); later writes need the same token (403 otherwise).
//   An id is 32 hex chars. A camera's is sha256 of its WireGuard public key (known only to its hub). A hub's is
//   secret since station 2.1.38 (audit 2026-12-18: made from its write token, src/app/meet.py hub_id_for) — a GET
//   needs no token, so the id is what keeps a record from strangers; the older hub id (sha256 of the hub's public
//   key, which every invitation code carries) is written only while one of its cameras still holds it.
// GET /v1/where/<id>   → {"rec": {...}, "ip": "<writer's public IP>", "at": <unix s>, "you": "<caller's IP>"}  or 404
//   (at most READS_PER_MINUTE a minute from one network, limits.js)
// GET /v1/ip           → {"ip": "<caller's public IP>"}
// DELETE /v1/where/<id> Authorization: Bearer <MEET_ADMIN secret>  → the id is free again (the owner's escape when a
//   hub lost its token; audit 2026-12-15, B10).
// POST /v1/turn/<id>   Authorization: Bearer <token of that id>  → {"iceServers": {urls, username, credential}}
//   Short-lived (10 min) credentials of Cloudflare's TURN service, only for a hub that owns its record: the station
//   checks FROM OUTSIDE that its WireGuard port is open (a TURN relay sends one WireGuard handshake to the hub's
//   public address; owner, 2026-12-10). Needs the worker secrets TURN_KEY_ID and TURN_KEY_API_TOKEN (README_UA.md);
//   without them 501 {"error": "no turn"} and the station says «не перевірено ззовні».
//   Body {"ttl": s} (60…43200, default 600): the station's relay for flights when both ends are behind CGNAT
//   (src/app/turn_relay.py, owner 2026-12-11) asks for 12 h, so its relay address stays the same for a flying day.
//   Only the owner's hubs (audit 2026-12-15, B5): the worker secret TURN_HUBS lists their ids (comma-separated,
//   tools/meet_hub_id.py prints this PC's); any other id gets 501 like a worker without a key, so nobody else relays
//   on the owner's bill. At most TURN_PER_HOUR answers per hub id and per caller address an hour.
//   Also (direct tunnels, PR 1) Authorization: Bearer <account id>.<session> of an account that is in a group: every
//   station then has its own tunnel end and no hub to relay for it. <id> is that station's own id; counted per account.
//   Only the accounts the owner names: the worker secret TURN_ACCOUNTS lists their e-mails (comma-separated); any
//   other account gets 501 like a worker without a key, as a hub that is not in TURN_HUBS does.
//
// Storage (owner, 2026-12-08: video back in under 10 s after the PC changed network): one Durable Object per id,
// SQLite-backed (the kind the free plan has). A new record is seen by the next read wherever it comes from; Workers
// KV (before) showed it in other places only after up to ~60 s. An unchanged record is not written again (the same
// answer, «written: false»), so a writer may send it as often as it likes. Records live TTL_S since their last write;
// the id stays its first writer's for good (audit 2026-12-15, B10: an id is public — a hub's is in every invitation
// code — and anyone could take a hub's id first while its record had lapsed and lock the hub out of it).
// WireGuard itself proves who is on the other end; a record only says where a station or a drone is — whoever has
// its id can read that, so ids are not to be published.

import { DurableObject } from "cloudflare:workers";
import { accountRequest, keepMailKey, limited, sessionEmail, tellDevelopers } from "./account.js";
import { backupRequest, backupWatch, restore, snapshot } from "./backup.js";
import { licenceRequest } from "./licence.js";
import { deleteAccount, groupRequest, inGroup } from "./group.js";
import { cameraRequest } from "./camera.js";
import { boxAlarm, boxAsk, boxAsked, boxCamera, boxLetter, boxLook, boxRefused, lookRequest } from "./box.js";
import { network, readsTooOften, readText } from "./limits.js";

export { Account } from "./account.js";
export { Licences } from "./licence.js";
export { Groups } from "./group.js";
export { Backup } from "./backup.js";

const TTL_S = 7 * 24 * 3600;
const MAX_TTL = 43200; // TURN credentials live at most 12 h (the station's relay asks for exactly that)
const TURN_PER_HOUR = 30;
const MAX_BODY = 2048;
const ID = /^[0-9a-f]{32}$/;
const DAILY = "43 5 * * *"; // the same text as in wrangler.toml
const SESSION = /^([0-9a-f]{32})\.[0-9a-f]{64}$/;

const json = (value, status = 200) =>
  new Response(JSON.stringify(value), {
    status,
    headers: { "content-type": "application/json", "cache-control": "no-store" },
  });

async function sha256hex(text) {
  const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(text));
  return [...new Uint8Array(digest)].map((b) => b.toString(16).padStart(2, "0")).join("");
}

// One id's record: {th, rec, ip, at}. Requests to one object run one at a time, so a read after a write sees it.
// A lapsed record keeps only its writer's token hash ({th}): the id is never free for someone else.
export class Where extends DurableObject {
  async raw() {
    const stored = (await this.ctx.storage.get("w")) || null;
    if (stored) await this.keepName();
    return stored;
  }

  // The object's own name, kept for the cloud's copy (backup.js): a restore into another Cloudflare account needs it,
  // nothing can list names, and only a call by name knows it.
  async keepName() {
    const name = this.ctx.id && this.ctx.id.name;
    if (this.named || !name) return;
    if ((await this.ctx.storage.get("n")) !== name) await this.ctx.storage.put("n", name);
    this.named = true;
  }

  async snapshot() {
    return snapshot(this.ctx, "where");
  }

  async restore(data) {
    const done = await restore(this.ctx, "where", data);
    if (done) await this.keepName();
    return done;
  }

  async read() {
    const stored = await this.raw();
    if (!stored || !stored.rec) return null;
    if (Math.floor(Date.now() / 1000) - stored.at > TTL_S) {
      await this.ctx.storage.put("w", { th: stored.th, rec: null, ip: "", at: stored.at });
      return null;
    }
    return stored;
  }

  async get() {
    return this.read();
  }

  async owns(th) {
    const stored = await this.raw();
    return Boolean(stored && stored.rec && stored.th === th);
  }

  async put(th, rec, ip) {
    const now = Math.floor(Date.now() / 1000);
    const stored = await this.raw();
    if (stored && stored.th !== th) return { status: 403, body: { error: "taken" } };
    const fresh = await this.read();
    const same = fresh && fresh.ip === ip && JSON.stringify(fresh.rec) === JSON.stringify(rec);
    // An unchanged record keeps its time only once a day (it lives TTL_S since then): nearly nothing is written.
    if (same && now - fresh.at < 24 * 3600) return { status: 200, body: { ok: true, ip, written: false } };
    await this.ctx.storage.put("w", { th, rec, ip, at: now });
    await this.keepName();
    await this.ctx.storage.setAlarm(Date.now() + (TTL_S + 60) * 1000);
    return { status: 200, body: { ok: true, ip, written: true } };
  }

  async forget() {
    await this.ctx.storage.deleteAll();
    this.named = false;
  }

  // At most `limit` hits an hour on this object (the TURN answers of one hub id, or of one caller address).
  async hit(limit) {
    const now = Date.now();
    const recent = ((await this.ctx.storage.get("hits")) || []).filter((t) => now - t < 3600 * 1000);
    if (recent.length >= limit) return false;
    recent.push(now);
    await this.ctx.storage.put("hits", recent);
    return true;
  }

  async alarm() {
    if (await boxAlarm(this)) return; // a mailbox nobody uses any more
    await this.read(); // the record goes after TTL_S without a write; its writer keeps the id
  }

  // A device's mailbox («box:<id>», box.js).
  async boxLook(asked) {
    return boxLook(this, asked);
  }

  async boxLetter(from, rec, ip) {
    return boxLetter(this, from, rec, ip);
  }

  async boxRefused(ids) {
    return boxRefused(this, ids);
  }

  async boxAsk() {
    return boxAsk(this);
  }

  async boxAsked() {
    return boxAsked(this);
  }

  async boxCamera(id, keep) {
    return boxCamera(this, id, keep);
  }
}

function bearer(request) {
  const auth = request.headers.get("authorization") || "";
  return auth.startsWith("Bearer ") ? auth.slice(7).trim() : "";
}

function allowedHubs(env) {
  return new Set(
    String(env.TURN_HUBS || "")
      .split(/[\s,]+/)
      .map((v) => v.trim().toLowerCase())
      .filter((v) => ID.test(v)),
  );
}

function allowedAccounts(env) {
  return new Set(
    String(env.TURN_ACCOUNTS || "")
      .split(/[\s,]+/)
      .map((v) => v.trim().toLowerCase())
      .filter((v) => v.includes("@")),
  );
}

async function turnCredentials(request, env, id, ip) {
  if (request.method !== "POST") return json({ error: "method" }, 405);
  if (!ID.test(id)) return json({ error: "not found" }, 404);
  const token = bearer(request);
  if (token.length < 20 || token.length > 200) return json({ error: "token" }, 401);
  const session = token.match(SESSION);
  if (session) {
    // A signed-in station of a group: its own tunnel end, counted per account.
    const email = await sessionEmail(request, env);
    if (!email) return json({ error: "session" }, 401);
    if (!(await inGroup(env, session[1]))) return json({ error: "taken" }, 403);
    if (!env.TURN_KEY_ID || !env.TURN_KEY_API_TOKEN || !allowedAccounts(env).has(String(email).toLowerCase()))
      return json({ error: "no turn" }, 501);
    const account = env.WHERE.get(env.WHERE.idFromName("turn-account:" + session[1]));
    if (!(await account.hit(TURN_PER_HOUR))) return json({ error: "too many" }, 429);
  } else {
    const where = env.WHERE.get(env.WHERE.idFromName(id));
    if (!(await where.owns(await sha256hex(token)))) return json({ error: "taken" }, 403);
    // Not the owner's hub = no key here (the station says «ключ TURN не поставлено», never relays on his bill).
    if (!env.TURN_KEY_ID || !env.TURN_KEY_API_TOKEN || !allowedHubs(env).has(id)) return json({ error: "no turn" }, 501);
    if (!(await where.hit(TURN_PER_HOUR))) return json({ error: "too many" }, 429);
  }
  const caller = env.WHERE.get(env.WHERE.idFromName("turn-ip:" + network(ip)));
  if (!(await caller.hit(TURN_PER_HOUR))) return json({ error: "too many" }, 429);
  let ttl = 600;
  try {
    const asked = JSON.parse((await readText(request, MAX_BODY)) || "{}");
    if (asked && Number.isInteger(asked.ttl)) ttl = Math.min(MAX_TTL, Math.max(60, asked.ttl));
  } catch {
    // no body or not JSON: the default
  }
  const answer = await fetch(
    `https://rtc.live.cloudflare.com/v1/turn/keys/${env.TURN_KEY_ID}/credentials/generate-ice-servers`,
    {
      method: "POST",
      headers: { authorization: `Bearer ${env.TURN_KEY_API_TOKEN}`, "content-type": "application/json" },
      body: JSON.stringify({ ttl }),
    },
  );
  if (!answer.ok) return json({ error: "turn" }, 502);
  const body = await answer.json();
  const servers = Array.isArray(body.iceServers) ? body.iceServers : [body.iceServers];
  const found = servers.find((s) => s && s.username && s.credential);
  if (!found) return json({ error: "turn" }, 502);
  return json({ iceServers: { urls: found.urls, username: found.username, credential: found.credential } });
}

export default {
  // wrangler.toml [triggers]: Mondays the Brevo key, every day the watch over the cloud's copy.
  async scheduled(event, env) {
    if (event && event.cron === DAILY) await backupWatch(env, tellDevelopers);
    else await keepMailKey(env);
  },

  async fetch(request, env) {
    const url = new URL(request.url);
    const ip = request.headers.get("cf-connecting-ip") || "";
    const net = network(ip); // what the limits count by
    if (url.pathname === "/v1/ip") return json({ ip });
    if (url.pathname.startsWith("/v1/backup/")) return backupRequest(request, env, url);
    if (url.pathname === "/v1/account/delete") {
      if (await limited(env, net, "delete", 20)) return json({ error: "too many" }, 429);
      return deleteAccount(request, env);
    }
    if (url.pathname.startsWith("/v1/group/")) {
      // Reads (and the list for a camera) are counted in memory, as the rendezvous' own: a stored count would cost a
      // write for every read, and a group that reads every few seconds would use the hour up. Taking access away or
      // giving it back is never refused by a count of the network (the group itself lets only its owner do it).
      const read = request.method === "GET" || /\/(access|remove|unstation|allow)$/.test(url.pathname);
      // (the count of reads refuses reads only: a PC that asks without end from the owner's network never stops him)
      if (request.method === "GET" && readsTooOften(net)) return json({ error: "too many" }, 429);
      if (!read && (await limited(env, net, "group", 1200))) return json({ error: "too many" }, 429);
      return groupRequest(request, env, url, net);
    }
    if (url.pathname === "/v1/data" || url.pathname.startsWith("/v1/account/"))
      return accountRequest(request, env, url, net);
    if (url.pathname.startsWith("/v1/licence/")) {
      if (await limited(env, net, "licence", 600)) return json({ error: "too many" }, 429);
      return licenceRequest(request, env, url, (r) => sessionEmail(r, env));
    }
    if (url.pathname.startsWith("/v1/cam/")) return cameraRequest(request, env, url, ip);
    const look = url.pathname.match(/^\/v1\/look\/([^/]+)$/);
    if (look) return lookRequest(request, env, look[1], ip);
    const turn = url.pathname.match(/^\/v1\/turn\/([^/]+)$/);
    if (turn) return turnCredentials(request, env, turn[1], ip);
    const match = url.pathname.match(/^\/v1\/where\/([^/]+)$/);
    if (!match || !ID.test(match[1])) return json({ error: "not found" }, 404);
    const where = env.WHERE.get(env.WHERE.idFromName(match[1]));

    if (request.method === "GET") {
      if (readsTooOften(net)) return json({ error: "too many" }, 429);
      const stored = await where.get();
      if (!stored) return json({ error: "unknown" }, 404);
      return json({ rec: stored.rec, ip: stored.ip, at: stored.at, you: ip });
    }

    if (request.method === "PUT") {
      const token = bearer(request);
      if (token.length < 20 || token.length > 200) return json({ error: "token" }, 401);
      const body = await readText(request, MAX_BODY);
      if (body === null) return json({ error: "too big" }, 413);
      let rec;
      try {
        rec = JSON.parse(body);
      } catch {
        return json({ error: "json" }, 400);
      }
      if (rec === null || typeof rec !== "object" || Array.isArray(rec)) return json({ error: "json" }, 400);
      const answer = await where.put(await sha256hex(token), rec, ip);
      return json(answer.body, answer.status);
    }

    if (request.method === "DELETE") {
      const admin = String(env.MEET_ADMIN || "");
      const token = bearer(request);
      if (admin.length < 20 || (await sha256hex(token)) !== (await sha256hex(admin))) return json({ error: "token" }, 403);
      await where.forget();
      return json({ ok: true });
    }

    return json({ error: "method" }, 405);
  },
};
