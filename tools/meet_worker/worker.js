// «Довідник» (rendezvous) for FPV Uhyliant: where a station / camera is now.
// Owner's choice 2026-12-07 («2 зараз, 1 потім»): no relay, only addresses, so a camera finds its group PC after the
// PC changed network (and both punch through NAT at once).
//
// PUT /v1/where/<id>   Authorization: Bearer <token>   body: JSON record (≤ 2 KB)
//   The first writer of an id pins sha256(token); later writes need the same token (403 otherwise).
//   An id is 32 hex chars (the writers use sha256 of their WireGuard public key: not guessable from outside).
// GET /v1/where/<id>   → {"rec": {...}, "ip": "<writer's public IP>", "at": <unix s>, "you": "<caller's IP>"}  or 404
// GET /v1/ip           → {"ip": "<caller's public IP>"}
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

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    const ip = request.headers.get("cf-connecting-ip") || "";
    if (url.pathname === "/v1/ip") return json({ ip });
    const match = url.pathname.match(/^\/v1\/where\/([^/]+)$/);
    if (!match || !ID.test(match[1])) return json({ error: "not found" }, 404);
    const where = env.WHERE.get(env.WHERE.idFromName(match[1]));

    if (request.method === "GET") {
      const stored = await where.get();
      if (!stored) return json({ error: "unknown" }, 404);
      return json({ rec: stored.rec, ip: stored.ip, at: stored.at, you: ip });
    }

    if (request.method === "PUT") {
      const auth = request.headers.get("authorization") || "";
      const token = auth.startsWith("Bearer ") ? auth.slice(7).trim() : "";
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
