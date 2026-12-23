// The camera's own pass to the cloud and the stations removed from its group (plan «акаунти і групи», step 4).
// Uhiles' uhwg keeps one WireGuard peer per station of its group (/etc/uhyliant/wg.peers). ADDING one is only ever
// done by a station over the camera's own link; REMOVING is also done by the camera itself: with its pass
// (/etc/uhyliant/cloud.token, given by its owner's station on the ground) it asks here which stations were removed
// and drops them — only on the ground (the station's note armed=0). So the cloud can take a station away from a
// camera, never give one: a broken Cloudflare account can ground a camera, never open it.
//
// PUT /v1/cam/<id>/pass      Authorization: Bearer <the pass>   body {} or {"old": "<the pass before>"}
//   The first pass of a camera id pins sha256(pass); a new one only with the old one (rotation: «Вийти на всіх
//   інших ПК», a new camera password). Lapsed or not, the id stays its pass's.
// GET /v1/cam/<id>/removed   Authorization: Bearer <the pass>   → {"removed": [<station WireGuard key>, …]}
//   The camera asks this every 2 minutes while on the ground; 403 for any other pass.
// PUT /v1/cam/<id>/removed   Authorization: Bearer <the pass>   body {"removed": [<key>, …]} (≤ 64)
//   A station that holds the pass (its owner's) writes the list; the group in the cloud (step 3/5) calls
//   setRemoved() below for every camera of a group a station was removed from.
// <id> = the camera's id in the rendezvous (sha256 of its WireGuard public key, first 32 hex; meet.py camera_id).
//
// Storage: the rendezvous' own Durable Object class (worker.js Where) under the name «cam:<id>» — no new class, no
// migration: {th: sha256(pass), rec: {removed: […]}}. A rendezvous id is 32 hex, so «cam:…» never meets one.

import { network, readText } from "./limits.js";

const ID = /^[0-9a-f]{32}$/;
const KEY = /^[A-Za-z0-9+/]{43}=$/;
const PASS = /^[A-Za-z0-9_-]{32,128}$/;
const MAX_REMOVED = 64;
const MAX_BODY = 8192;
const PER_HOUR = 120; // a camera asks every 2 minutes; a station writes now and then

const json = (value, status = 200) =>
  new Response(JSON.stringify(value), {
    status,
    headers: { "content-type": "application/json", "cache-control": "no-store" },
  });

async function sha256hex(text) {
  const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(text));
  return [...new Uint8Array(digest)].map((b) => b.toString(16).padStart(2, "0")).join("");
}

function bearer(request) {
  const auth = request.headers.get("authorization") || "";
  return auth.startsWith("Bearer ") ? auth.slice(7).trim() : "";
}

function slot(env, id) {
  return env.WHERE.get(env.WHERE.idFromName("cam:" + id));
}

export function cleanRemoved(list) {
  if (!Array.isArray(list)) return null;
  const out = [...new Set(list.filter((k) => typeof k === "string" && KEY.test(k)))].sort();
  return out.length <= MAX_REMOVED ? out : null;
}

// The group in the cloud (step 3/5): a station removed from a group → every camera of that group (server side, no pass).
export async function setRemoved(env, id, keys) {
  if (!ID.test(id)) return false;
  const removed = cleanRemoved(keys);
  if (!removed) return false;
  const where = slot(env, id);
  const stored = await where.raw();
  if (!stored || !stored.th) return false; // a camera with no pass yet cannot ask anyway
  await where.put(stored.th, { removed }, "cloud");
  return true;
}

async function readBody(request) {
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

export async function cameraRequest(request, env, url, ip) {
  const match = url.pathname.match(/^\/v1\/cam\/([^/]+)\/(pass|removed)$/);
  if (!match || !ID.test(match[1])) return json({ error: "not found" }, 404);
  const [, id, what] = match;
  const pass = bearer(request);
  if (!PASS.test(pass)) return json({ error: "token" }, 401);
  const hits = env.WHERE.get(env.WHERE.idFromName("cam-ip:" + network(ip)));
  if (!(await hits.hit(PER_HOUR))) return json({ error: "too many" }, 429);
  const where = slot(env, id);
  const th = await sha256hex(pass);
  const stored = await where.raw();

  if (what === "pass") {
    if (request.method !== "PUT") return json({ error: "method" }, 405);
    const body = await readBody(request);
    if (!body) return json({ error: "json" }, 400);
    const rec = (stored && stored.rec) || { removed: [] };
    if (!stored || !stored.th || stored.th === th) {
      await where.put(th, rec, ip);
      return json({ ok: true });
    }
    // another pass holds the id: a new one only with the old one
    const old = typeof body.old === "string" ? body.old : "";
    if (!PASS.test(old) || (await sha256hex(old)) !== stored.th) return json({ error: "taken" }, 403);
    await where.forget();
    await where.put(th, rec, ip);
    return json({ ok: true, rotated: true });
  }

  if (!stored || stored.th !== th) return json({ error: "token" }, 403);
  if (request.method === "GET") {
    const fresh = await where.get(); // a record lapsed after 7 days without a write: nothing removed since
    return json({ removed: cleanRemoved(fresh && fresh.rec && fresh.rec.removed) || [] });
  }
  if (request.method === "PUT") {
    const body = await readBody(request);
    const removed = body && cleanRemoved(body.removed);
    if (!removed) return json({ error: "json" }, 400);
    await where.put(th, { removed }, ip);
    return json({ ok: true, removed: removed.length });
  }
  return json({ error: "method" }, 405);
}
