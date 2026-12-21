// Checks of camera.js without Cloudflare (python tools/test_meet_worker.py and CI run this when Node is there):
// the camera's own pass and the stations removed from its group (plan «акаунти і групи», step 4).
import assert from "node:assert/strict";
import { setRemoved } from "./camera.js"; // no Cloudflare module in it: imported as it is
import { loadWorker, namespace } from "./load_worker.mjs";

const mod = await loadWorker();
const env = { WHERE: namespace(mod.Where) };
let caller = "1.1.1.1";
const call = async (method, path, token, body) => {
  const response = await mod.default.fetch(
    new Request("https://m" + path, {
      method,
      headers: { ...(token ? { authorization: "Bearer " + token } : {}), "cf-connecting-ip": caller },
      body: body === undefined ? undefined : JSON.stringify(body),
    }),
    env,
  );
  return { status: response.status, ...(await response.json()) };
};

const CAM = "c".repeat(32);
const pass = "p".repeat(43), other = "q".repeat(43), next = "n".repeat(43);
const st1 = "1".repeat(43) + "=", st2 = "2".repeat(43) + "=";

// No pass, a bad id, a short pass.
assert.equal((await call("GET", `/v1/cam/${CAM}/removed`)).status, 401);
assert.equal((await call("GET", "/v1/cam/xyz/removed", pass)).status, 404);
assert.equal((await call("PUT", `/v1/cam/${CAM}/pass`, "short", {})).status, 401);
// Before any pass: nothing to read.
assert.equal((await call("GET", `/v1/cam/${CAM}/removed`, pass)).status, 403);

// The first pass pins the camera id; nobody else takes it; the same pass again is fine.
assert.equal((await call("PUT", `/v1/cam/${CAM}/pass`, pass, {})).status, 200);
assert.equal((await call("PUT", `/v1/cam/${CAM}/pass`, other, {})).status, 403, "the id is its pass's");
assert.equal((await call("PUT", `/v1/cam/${CAM}/pass`, pass)).status, 200);
assert.deepEqual((await call("GET", `/v1/cam/${CAM}/removed`, pass)).removed, []);
assert.equal((await call("GET", `/v1/cam/${CAM}/removed`, other)).status, 403);

// The owner's station writes the removed stations; only real keys, each once, sorted; at most 64.
let put = await call("PUT", `/v1/cam/${CAM}/removed`, pass, { removed: [st2, st1, st1, "nope", 5] });
assert.equal(put.status, 200);
assert.deepEqual((await call("GET", `/v1/cam/${CAM}/removed`, pass)).removed, [st1, st2]);
assert.equal((await call("PUT", `/v1/cam/${CAM}/removed`, other, { removed: [] })).status, 403);
assert.equal((await call("PUT", `/v1/cam/${CAM}/removed`, pass, { removed: "x" })).status, 400);
const many = Array.from({ length: 65 }, (_, i) => String(i).padStart(2, "0").repeat(22).slice(0, 43) + "=");
assert.equal((await call("PUT", `/v1/cam/${CAM}/removed`, pass, { removed: many })).status, 400);

// Rotation: a new pass only with the old one; the list stays; the old pass reads nothing any more.
assert.equal((await call("PUT", `/v1/cam/${CAM}/pass`, next, { old: other })).status, 403);
const rotated = await call("PUT", `/v1/cam/${CAM}/pass`, next, { old: pass });
assert.equal(rotated.status, 200);
assert.equal(rotated.rotated, true);
assert.deepEqual((await call("GET", `/v1/cam/${CAM}/removed`, next)).removed, [st1, st2]);
assert.equal((await call("GET", `/v1/cam/${CAM}/removed`, pass)).status, 403);

// The group in the cloud (step 3/5) removes a station from every camera of the group, server side.
assert.equal(await setRemoved(env, CAM, [st1]), true);
assert.deepEqual((await call("GET", `/v1/cam/${CAM}/removed`, next)).removed, [st1]);
assert.equal(await setRemoved(env, "d".repeat(32), [st1]), false, "a camera with no pass: nothing");

// A rendezvous id of 32 hex never meets «cam:<id>».
assert.equal((await call("GET", "/v1/where/" + CAM)).status, 404);

// At most 120 calls an hour from one address.
caller = "9.9.9.9";
let last = 0;
for (let i = 0; i < 121; i++) last = (await call("GET", `/v1/cam/${CAM}/removed`, next)).status;
assert.equal(last, 429);

console.log("camera worker: ok");
