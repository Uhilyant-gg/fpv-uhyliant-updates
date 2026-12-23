// Checks of licence.js without Cloudflare (python tools/test_meet_worker.py and CI run this when Node is there).
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { loadWorker, namespace } from "./load_worker.mjs";

const mod = await loadWorker();
const letters = [];
globalThis.fetch = async (_url, init) => {
  letters.push(JSON.parse(init.body));
  return new Response("{}", { status: 201 });
};

const env = {
  ACCOUNT: namespace(mod.Account),
  LICENCES_DB: namespace(mod.Licences),
  BREVO_API_KEY: "k",
  MAIL_FROM: "from@example.com",
  DEVELOPER_EMAILS: "Owner@Example.com, other@example.com",
};
let caller = "1.1.1.1";
async function call(method, path, body, token) {
  const headers = { "cf-connecting-ip": caller, "x-uh-api": "3", ...(token ? { authorization: "Bearer " + token } : {}) };
  const response = await mod.default.fetch(
    new Request("https://m" + path, { method, headers, body: body === undefined ? undefined : JSON.stringify(body) }),
    env,
  );
  return { status: response.status, ...(await response.json()) };
}
const post = (path, body, token) => call("POST", path, body, token);
const get = (path, token) => call("GET", path, undefined, token);
async function account(email, n) {
  await post("/v1/account/signup", { email });
  const code = letters.at(-1).textContent.match(/: ([2-9A-Z]{8})\n/)[1];
  const made = await post("/v1/account/register", { email, code, salt: String(n).repeat(32), authKey: String(n).repeat(64) });
  assert.equal(made.status, 200);
  return made.session;
}
const device = (name) => createHash("sha256").update("uh-device\n" + name).digest("hex");

const owner = await account("owner@example.com", 1);
const pilot = await account("pilot@example.com", 2);
const tester = await account("tester@example.com", 3);

// The public info: off by default, the four packs without prices, no payment.
let info = await get("/v1/licence/info");
assert.equal(info.on, false);
assert.deepEqual(info.packs.map((p) => p.licences), [1, 5, 10, 50]);
assert.equal(info.packs[0].price, null);
assert.equal(info.payment, false);

// Off: flashing spends nothing and binds nothing (the station works as before).
let used = await post("/v1/licence/use", { device: device("a") }, pilot);
assert.equal(used.status, 200);
assert.equal(used.reason, "off");
assert.equal((await get("/v1/licence/device?d=" + device("a"))).bound, false);

env.LICENCES = "on";
assert.equal((await get("/v1/licence/info")).on, true);

// No session, a made-up one, a bad device.
assert.equal((await get("/v1/licence/me")).status, 401);
assert.equal((await get("/v1/licence/me", "0".repeat(32) + "." + "0".repeat(64))).status, 401);
assert.equal((await post("/v1/licence/use", { device: "abc" }, pilot)).status, 400);

// Who is the developer: only the e-mails of DEVELOPER_EMAILS (any case).
let me = await get("/v1/licence/me", owner);
assert.equal(me.developer, true);
me = await get("/v1/licence/me", pilot);
assert.equal(me.developer, false);
assert.equal(me.balance, 0);

// A pilot with no licences cannot flash a new device.
used = await post("/v1/licence/use", { device: device("a"), label: "Камера 1" }, pilot);
assert.equal(used.status, 402);
assert.equal(used.error, "none");

// Only the developer manages licences.
for (const [path, body] of [
  ["/v1/licence/admin/grant", { email: "pilot@example.com", n: 5 }],
  ["/v1/licence/admin/take", { email: "pilot@example.com", n: 1 }],
  ["/v1/licence/admin/free", { email: "pilot@example.com", on: true }],
  ["/v1/licence/admin/prices", { currency: "UAH", packs: [{ licences: 1, price: 1 }] }],
])
  assert.equal((await post(path, body, pilot)).status, 403, path);
assert.equal((await get("/v1/licence/admin/accounts", pilot)).status, 403);

// The developer grants 2: the pilot flashes one new device (1 spent), the same device again is free.
assert.equal((await post("/v1/licence/admin/grant", { email: " Pilot@Example.com ", n: 2 }, owner)).balance, 2);
assert.equal((await post("/v1/licence/admin/grant", { email: "pilot@example.com", n: 0 }, owner)).status, 400);
assert.equal((await post("/v1/licence/admin/grant", { email: "nobody", n: 1 }, owner)).status, 400);
used = await post("/v1/licence/use", { device: device("a"), label: "Камера <1>" }, pilot);
assert.deepEqual([used.status, used.spent, used.reason, used.balance], [200, 1, "paid", 1]);
assert.equal((await get("/v1/licence/device?d=" + device("a"))).bound, true);
used = await post("/v1/licence/use", { device: device("a") }, pilot);
assert.deepEqual([used.spent, used.reason, used.balance], [0, "bound", 1]);
// A bound device is free for anyone (the licence is the device's).
used = await post("/v1/licence/use", { device: device("a") }, tester);
assert.deepEqual([used.status, used.spent, used.reason], [200, 0, "bound"]);

// The developer flashes free; a tester («безкоштовно») too, and stops being one.
used = await post("/v1/licence/use", { device: device("b") }, owner);
assert.deepEqual([used.spent, used.reason], [0, "developer"]);
assert.equal((await post("/v1/licence/use", { device: device("c") }, tester)).status, 402);
assert.equal((await post("/v1/licence/admin/free", { email: "tester@example.com", on: true }, owner)).free, true);
used = await post("/v1/licence/use", { device: device("c") }, tester);
assert.deepEqual([used.spent, used.reason], [0, "free"]);
await post("/v1/licence/admin/free", { email: "tester@example.com", on: false }, owner);
assert.equal((await post("/v1/licence/use", { device: device("d") }, tester)).status, 402);

// Taking back: never below 0.
assert.equal((await post("/v1/licence/admin/take", { email: "pilot@example.com", n: 5 }, owner)).balance, 0);
assert.equal((await post("/v1/licence/use", { device: device("e") }, pilot)).status, 402);

// Licences granted to an e-mail with no account yet wait for it.
assert.equal((await post("/v1/licence/admin/grant", { email: "later@example.com", n: 3 }, owner)).balance, 3);
const later = await account("later@example.com", 4);
assert.equal((await get("/v1/licence/me", later)).balance, 3);

// The pilot's history: newest first, the label cleaned, who did what.
me = await get("/v1/licence/me", pilot);
assert.deepEqual(me.history.map((h) => h.kind), ["take", "spend", "grant"]);
assert.equal(me.history[0].n, 1, "only what was there was taken");
assert.equal(me.history[1].label, "Камера 1");
assert.equal(me.history[1].device, device("a").slice(0, 12));
assert.equal(me.history[2].by, "owner@example.com");
assert.equal(me.devices, 1);
assert.deepEqual(me.bound, [device("a")], "the station keeps them for re-flashing offline");

// The developer's list and one account's history.
const list = (await get("/v1/licence/admin/accounts", owner)).accounts;
const pilotRow = list.find((a) => a.email === "pilot@example.com");
assert.deepEqual([pilotRow.balance, pilotRow.spent, pilotRow.devices], [0, 1, 1]);
assert.equal(list.find((a) => a.email === "tester@example.com").free, false);
assert.equal((await get("/v1/licence/admin/history?email=pilot@example.com", owner)).history.length, 3);

// Prices and packs from the developer's station, checked.
assert.equal((await post("/v1/licence/admin/prices", { currency: "UAH", packs: [{ licences: 0, price: 1 }] }, owner)).status, 400);
assert.equal((await post("/v1/licence/admin/prices", { currency: "UAH", packs: [{ licences: 1, price: -1 }] }, owner)).status, 400);
const prices = await post(
  "/v1/licence/admin/prices",
  { currency: "uah", packs: [{ licences: 1, price: 500 }, { licences: 5, price: 2250 }, { licences: 20, price: "" }] },
  owner,
);
assert.equal(prices.status, 200);
info = await get("/v1/licence/info");
assert.equal(info.currency, "UAH");
assert.deepEqual(info.packs, [{ licences: 1, price: 500 }, { licences: 5, price: 2250 }, { licences: 20, price: null }]);

// Buying: the stub provider says the payment is not connected yet; an unknown pack is refused.
let bought = await post("/v1/licence/buy", { licences: 5 }, pilot);
assert.deepEqual([bought.status, bought.error], [501, "payment"]);
assert.equal((await post("/v1/licence/buy", { licences: 7 }, pilot)).status, 400);
assert.equal((await post("/v1/licence/paid/none", {})).status, 404, "the stub takes no payment calls");

// The ledger's credit (what a real provider's call does): once per ref.
const db = env.LICENCES_DB.get("ledger");
assert.equal((await db.credit("pilot@example.com", 5, "order-1", "test")).balance, 5);
assert.equal((await db.credit("pilot@example.com", 5, "order-1", "test")).repeated, true);
assert.equal((await get("/v1/licence/me", pilot)).balance, 5);

// Limits per caller address.
caller = "9.9.9.9";
let last;
for (let i = 0; i < 601; i += 1) last = await get("/v1/licence/info");
assert.equal(last.status, 429);

console.log("licence worker: ok");
