// «Довідник» (rendezvous) for FPV Uhyliant: where a station / camera is now.
// Owner's choice 2026-12-07 («2 зараз, 1 потім»): no relay, only addresses, so a camera finds its group PC after the
// PC changed network (and both punch through NAT at once).
//
// PUT /v1/where/<id>   Authorization: Bearer <token>   body: JSON record (≤ 2 KB)
//   The first writer of an id pins sha256(token); later writes need the same token (403 otherwise).
//   An id is 32 hex chars (the writers use sha256 of their WireGuard public key: not guessable from outside).
// GET /v1/where/<id>   → {"rec": {...}, "ip": "<writer's public IP>", "at": <unix s>, "you": "<caller's IP>"}  or 404
// GET /v1/ip           → {"ip": "<caller's public IP>"}
// POST /v1/turn/<id>   Authorization: Bearer <token of that id>  → {"iceServers": {urls, username, credential}}
//   Short-lived (10 min) credentials of Cloudflare's TURN service, only for a hub that owns its record: the station
//   checks FROM OUTSIDE that its WireGuard port is open (a TURN relay sends one WireGuard handshake to the hub's
//   public address; owner, 2026-12-10). Needs the worker secrets TURN_KEY_ID and TURN_KEY_API_TOKEN (README_UA.md);
//   without them 501 {"error": "no turn"} and the station says «не перевірено ззовні».
//   Body {"ttl": s} (60…86400, default 600): the station's relay for flights when both ends are behind CGNAT
//   (src/app/turn_relay.py, owner 2026-12-11) asks for 12 h, so its relay address stays the same for a flying day.
//
// Storage (owner, 2026-12-08: video back in under 10 s after the PC changed network): one Durable Object per id,
// SQLite-backed (the kind the free plan has). A new record is seen by the next read wherever it comes from; Workers
// KV (before) showed it in other places only after up to ~60 s. An unchanged record is not written again (the same
// answer, «written: false»), so a writer may send it as often as it likes. Records live TTL_S since their last write.
// Nothing here is secret: WireGuard itself proves who is on the other end.

import { DurableObject } from "cloudflare:workers";

const TTL_S = 7 * 24 * 3600;
const MAX_BODY = 2048;
const ID = /^[0-9a-f]{32}$/;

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
export class Where extends DurableObject {
  async read() {
    const stored = await this.ctx.storage.get("w");
    if (!stored) return null;
    if (Math.floor(Date.now() / 1000) - stored.at > TTL_S) {
      await this.ctx.storage.deleteAll();
      return null;
    }
    return stored;
  }

  async get() {
    return this.read();
  }

  async owns(th) {
    const stored = await this.read();
    return Boolean(stored && stored.th === th);
  }

  async put(th, rec, ip) {
    const now = Math.floor(Date.now() / 1000);
    const stored = await this.read();
    if (stored && stored.th !== th) return { status: 403, body: { error: "taken" } };
    const same = stored && stored.ip === ip && JSON.stringify(stored.rec) === JSON.stringify(rec);
    // An unchanged record keeps its time only once a day (it lives TTL_S since then): nearly nothing is written.
    if (same && now - stored.at < 24 * 3600) return { status: 200, body: { ok: true, ip, written: false } };
    await this.ctx.storage.put("w", { th, rec, ip, at: now });
    await this.ctx.storage.setAlarm(Date.now() + (TTL_S + 60) * 1000);
    return { status: 200, body: { ok: true, ip, written: true } };
  }

  async alarm() {
    await this.read(); // gone after TTL_S without a write
  }
}

function bearer(request) {
  const auth = request.headers.get("authorization") || "";
  return auth.startsWith("Bearer ") ? auth.slice(7).trim() : "";
}

async function turnCredentials(request, env, id) {
  if (request.method !== "POST") return json({ error: "method" }, 405);
  if (!ID.test(id)) return json({ error: "not found" }, 404);
  const token = bearer(request);
  if (token.length < 20 || token.length > 200) return json({ error: "token" }, 401);
  const where = env.WHERE.get(env.WHERE.idFromName(id));
  if (!(await where.owns(await sha256hex(token)))) return json({ error: "taken" }, 403);
  if (!env.TURN_KEY_ID || !env.TURN_KEY_API_TOKEN) return json({ error: "no turn" }, 501);
  let ttl = 600;
  try {
    const asked = JSON.parse((await request.text()) || "{}");
    if (asked && Number.isInteger(asked.ttl)) ttl = Math.min(86400, Math.max(60, asked.ttl));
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
  async fetch(request, env) {
    const url = new URL(request.url);
    const ip = request.headers.get("cf-connecting-ip") || "";
    if (url.pathname === "/v1/ip") return json({ ip });
    const turn = url.pathname.match(/^\/v1\/turn\/([^/]+)$/);
    if (turn) return turnCredentials(request, env, turn[1]);
    const match = url.pathname.match(/^\/v1\/where\/([^/]+)$/);
    if (!match || !ID.test(match[1])) return json({ error: "not found" }, 404);
    const where = env.WHERE.get(env.WHERE.idFromName(match[1]));

    if (request.method === "GET") {
      const stored = await where.get();
      if (!stored) return json({ error: "unknown" }, 404);
      return json({ rec: stored.rec, ip: stored.ip, at: stored.at, you: ip });
    }

    if (request.method === "PUT") {
      const token = bearer(request);
      if (token.length < 20 || token.length > 200) return json({ error: "token" }, 401);
      const body = await request.text();
      if (body.length > MAX_BODY) return json({ error: "too big" }, 413);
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

    return json({ error: "method" }, 405);
  },
};
