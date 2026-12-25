// Checks of worker.js without Cloudflare (python tools/test_meet_worker.py runs this when Node is there):
// the Durable Object is a plain in-memory store, TURN's own API a stub.
import assert from "node:assert/strict";
import { loadWorker, namespace } from "./load_worker.mjs";

// The clock stands still: the reads are counted per minute of the clock, and a run that crossed one counted them in two
// halves, neither over the limit (main, 2026-12-25 21:48:00).
const clock = Date.now();
Date.now = () => clock;

const mod = await loadWorker();
const WHERE = namespace(mod.Where);
let turnCalls = 0;
let lastTtl = 0;
let big_pulls = 0;
globalThis.fetch = async (_url, init) => {
  turnCalls += 1;
  lastTtl = JSON.parse(init.body).ttl;
  return new Response(JSON.stringify({ iceServers: [{ urls: ["turn:x"], username: "u", credential: "c" }] }));
};
const HUB = "a".repeat(32);
const env = { WHERE, TURN_KEY_ID: "k", TURN_KEY_API_TOKEN: "t", TURN_HUBS: HUB, MEET_ADMIN: "admin-secret-0123456789" };
const call = (method, path, token, body, ip = "1.1.1.1") =>
  mod.default.fetch(
    new Request("https://m" + path, {
      method,
      headers: { ...(token ? { authorization: "Bearer " + token } : {}), "cf-connecting-ip": ip },
      body: body === undefined ? undefined : JSON.stringify(body),
    }),
    env,
  );

const owner = "owner-token-0123456789", thief = "thief-token-0123456789";
assert.equal((await call("PUT", "/v1/where/" + HUB, owner, { v: 1, port: 51847 })).status, 200);
assert.equal((await call("PUT", "/v1/where/" + HUB, thief, { v: 1 })).status, 403, "the id is its first writer's");

// B10: a lapsed record keeps its writer; only the owner's admin secret frees the id.
const where = WHERE.get(HUB);
const stored = await where.raw();
await where.ctx.storage.put("w", { ...stored, at: stored.at - 8 * 24 * 3600 });
assert.equal((await call("GET", "/v1/where/" + HUB)).status, 404, "a lapsed record is gone");
assert.equal((await call("PUT", "/v1/where/" + HUB, thief, { v: 1 })).status, 403, "and still not someone else's");
assert.equal((await call("PUT", "/v1/where/" + HUB, owner, { v: 1, port: 51847 })).status, 200, "its hub writes again");
assert.equal((await call("DELETE", "/v1/where/" + HUB, thief)).status, 403);
const other = "b".repeat(32);
assert.equal((await call("PUT", "/v1/where/" + other, thief, { v: 1 })).status, 200);
assert.equal((await call("DELETE", "/v1/where/" + other, env.MEET_ADMIN)).status, 200);
assert.equal((await call("PUT", "/v1/where/" + other, owner, { v: 1 })).status, 200, "freed by the owner");

// B5: TURN only for the listed hubs, ttl capped, a limit an hour.
let answer = await call("POST", "/v1/turn/" + other, owner, { ttl: 600 });
assert.equal(answer.status, 501, "a hub not on the list gets nothing");
answer = await call("POST", "/v1/turn/" + HUB, owner, { ttl: 86400 });
assert.equal(answer.status, 200);
assert.equal(turnCalls, 1);
assert.equal(lastTtl, 43200, "12 h at most");
for (let n = 1; n < 30; n += 1) assert.equal((await call("POST", "/v1/turn/" + HUB, owner, {})).status, 200);
assert.equal((await call("POST", "/v1/turn/" + HUB, owner, {})).status, 429, "30 an hour per hub");
// A body over the limit is refused before it is kept in memory; reading is limited per network.
const big = await mod.default.fetch(
  new Request("https://m/v1/where/" + HUB, {
    method: "PUT",
    headers: { authorization: "Bearer " + owner, "cf-connecting-ip": "1.1.1.1" },
    duplex: "half",
    body: new ReadableStream({
      pull(c) {
        c.enqueue(new Uint8Array(1024));
        big_pulls += 1;
        if (big_pulls > 5000) c.close();
      },
    }),
  }),
  env,
);
assert.equal(big.status, 413);
assert.ok(big_pulls < 50, "not read to the end");
let status = 0;
for (let n = 0; n < 1300 && status !== 429; n += 1) status = (await call("GET", "/v1/where/" + HUB, undefined, undefined, "5.5.5.5")).status;
assert.equal(status, 429);
assert.equal((await call("GET", "/v1/where/" + HUB, undefined, undefined, "5.5.5.6")).status, 200, "another network reads on");
console.log("worker ok");
