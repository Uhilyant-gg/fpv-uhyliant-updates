// «Довідник» (rendezvous) for FPV Uhyliant: where a station / camera is now.
// Owner's choice 2026-12-07 («2 зараз, 1 потім»): no relay, only addresses, so a camera finds its group PC after the
// PC changed network (and both punch through NAT at once).
//
// PUT /v1/where/<id>   Authorization: Bearer <token>   body: JSON record (≤ 2 KB)
//   The first writer of an id pins sha256(token); later writes need the same token (403 otherwise).
//   An id is 32 hex chars (the writers use sha256 of their WireGuard public key: not guessable from outside).
// GET /v1/where/<id>   → {"rec": {...}, "ip": "<writer's public IP>", "at": <unix s>}   or 404
// GET /v1/ip           → {"ip": "<caller's public IP>"}
//
// KV binding: MEET. Free plan: 1000 writes a day, so an unchanged record is written again only after REFRESH_S.
// Records live TTL_S. Nothing here is secret: WireGuard itself proves who is on the other end.

const TTL_S = 7 * 24 * 3600;
const REFRESH_S = 6 * 3600;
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

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    const ip = request.headers.get("cf-connecting-ip") || "";
    if (url.pathname === "/v1/ip") return json({ ip });
    const match = url.pathname.match(/^\/v1\/where\/([^/]+)$/);
    if (!match || !ID.test(match[1])) return json({ error: "not found" }, 404);
    const key = "w:" + match[1];

    if (request.method === "GET") {
      const stored = await env.MEET.get(key, "json");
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
      const th = await sha256hex(token);
      const now = Math.floor(Date.now() / 1000);
      const stored = await env.MEET.get(key, "json");
      if (stored && stored.th !== th) return json({ error: "taken" }, 403);
      const same = stored && stored.ip === ip && JSON.stringify(stored.rec) === JSON.stringify(rec);
      if (same && now - stored.at < REFRESH_S) return json({ ok: true, ip, written: false });
      await env.MEET.put(key, JSON.stringify({ th, rec, ip, at: now }), { expirationTtl: TTL_S });
      return json({ ok: true, ip, written: true });
    }

    return json({ error: "method" }, 405);
  },
};
