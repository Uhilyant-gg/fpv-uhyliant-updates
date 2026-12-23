// Checks of address.js (python tools/test_meet_worker.py and CI run this when Node is there): the same addresses as
// the station's src/app/direct_address.py, by the shared vectors.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { address, firstFree } from "./address.js"; // no Cloudflare module in it: imported as it is

const { vectors } = JSON.parse(readFileSync(new URL("./address_vectors.json", import.meta.url), "utf8"));
assert.ok(vectors.length >= 30);
for (const one of vectors) assert.equal(await address(one.key, one.kind, one.n), one.address, JSON.stringify(one));

const key = Buffer.alloc(32, 3).toString("base64");
const first = await address(key, "camera");
assert.match(first, /^10\.7[2-9]\.\d+\.\d+$/);
assert.match(await address(key, "station"), /^10\.(6[4-9]|7[01])\.\d+\.\d+$/);
assert.deepEqual(await firstFree(key, "camera", []), { address: first, n: 0 });
assert.deepEqual(await firstFree(key, "camera", [first]), { address: await address(key, "camera", 1), n: 1 });
assert.equal(await address("not a key", "station"), "");
assert.equal(await address(key, "hub"), "");
assert.equal(await address(key, "station", -1), "");
assert.equal(await address(key, "station", 65), "");

console.log("address worker: ok");
