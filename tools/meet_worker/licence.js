// Firmware licences (owner 2026-12-21; docs/REMOTE_OPERATIONS_CONCEPT.md «Firmware licences»).
//
// One licence = flashing one NEW device with our firmware. The device is bound for good (its key: sha256 the station
// makes of the camera's own id, never the raw id); flashing a bound device again (update, re-flash, recovery) costs
// nothing, whoever does it. A binding is never released (owner 2026-12-21): returning a camera to stock firmware frees
// and refunds nothing; in special cases the developer grants a new licence. Nothing here ever touches a flight or an already flashed camera: the station asks only
// before writing a new device.
//
// Worker vars/secrets: LICENCES = "on" turns the spending on (otherwise every flash is free, nothing is bound — the
// station works as before); DEVELOPER_EMAILS = the developer accounts, comma-separated (they flash free and see the
// developer panel; never written in the code); PAYMENT_PROVIDER (payments.js; none = the stub).
//
// GET  /v1/licence/info                       → {on, packs, currency, payment}         (no session)
// GET  /v1/licence/device?d=<hash>            → {bound}                                 (no session)
// GET  /v1/licence/me                 Bearer  → {on, balance, free, developer, history, devices, bound}
// POST /v1/licence/use                Bearer; {device, label} → {spent: 0|1, reason, balance} | 402 {error: "none"}
// POST /v1/licence/buy                Bearer; {licences}      → {url} | 501 {error: "payment"} (the stub)
// POST /v1/licence/paid/<provider>    the provider's own call (payments.js)
// Developer (Bearer of an account in DEVELOPER_EMAILS; anyone else 403):
// GET  /v1/licence/admin/accounts             → {accounts: [{email, balance, free, spent, devices}]}
// GET  /v1/licence/admin/history?email=…      → {history}
// POST /v1/licence/admin/grant  {email, n}    → {balance}       (an e-mail with no account yet keeps them till then)
// POST /v1/licence/admin/take   {email, n}    → {balance}       (never below 0)
// POST /v1/licence/admin/free   {email, on}   → {free}          («безкоштовно»: a tester flashes without licences)
// POST /v1/licence/admin/prices {currency, packs: [{licences, price}]} → {packs, currency}
//
// All of the ledger is one Durable Object (one at a time: a balance is never spent twice).

import { DurableObject } from "cloudflare:workers";
import { readText } from "./limits.js";
import { provider } from "./payments.js";
import { restore, snapshot } from "./backup.js";

const HISTORY = 300; // entries kept per account (the newest)
const SHOWN = 50; // entries the station shows
const MAX_N = 1000; // licences in one grant / take
const HASH = /^[0-9a-f]{64}$/;
const EMAIL = /^[^@\s]{1,64}@[^@\s]{1,253}\.[^@\s.]{2,63}$/;
const DEFAULT_PRICES = {
  currency: "UAH",
  packs: [1, 5, 10, 50].map((licences) => ({ licences, price: null })), // null: the owner has not set it yet
};

const json = (value, status = 200) =>
  new Response(JSON.stringify(value), {
    status,
    headers: { "content-type": "application/json", "cache-control": "no-store" },
  });

const fresh = () => ({ balance: 0, free: false, spent: 0, devices: 0, history: [], bound: [] });
const BOUND = 2000; // device keys kept per account for the station's offline re-flash (the newest)

function label(value) {
  return String(value || "")
    .replace(/[\u0000-\u001f<>]/g, "")
    .trim()
    .slice(0, 60);
}

export class Licences extends DurableObject {
  // The cloud's copy (backup.js).
  async snapshot() {
    return snapshot(this.ctx, "licences");
  }

  async restore(data) {
    return restore(this.ctx, "licences", data);
  }

  async now() {
    return Math.floor(Date.now() / 1000);
  }

  async ledger(email) {
    return (await this.ctx.storage.get("acct:" + email)) || fresh();
  }

  async save(email, entry, ledger) {
    if (entry) {
      ledger.history.push({ at: await this.now(), ...entry, balance: ledger.balance });
      ledger.history = ledger.history.slice(-HISTORY);
    }
    await this.ctx.storage.put("acct:" + email, ledger);
    const emails = (await this.ctx.storage.get("emails")) || [];
    if (!emails.includes(email)) {
      emails.push(email);
      await this.ctx.storage.put("emails", emails);
    }
  }

  async prices() {
    return (await this.ctx.storage.get("prices")) || DEFAULT_PRICES;
  }

  async bound(device) {
    return Boolean(await this.ctx.storage.get("dev:" + device));
  }

  async me(email) {
    const ledger = await this.ledger(email);
    return {
      balance: ledger.balance,
      free: ledger.free,
      devices: ledger.devices,
      history: ledger.history.slice(-SHOWN).reverse(),
      // This account's devices: the station re-flashes them without the internet too.
      bound: (ledger.bound || []).slice(-BOUND),
    };
  }

  // Flashing `device` by `email`: free when it is bound already (whoever flashed it), for a developer or a tester;
  // otherwise one licence, and the device is bound to this account for good.
  async use(email, device, name, developer) {
    if (await this.bound(device)) {
      const ledger = await this.ledger(email);
      return { status: 200, body: { spent: 0, reason: "bound", balance: ledger.balance } };
    }
    const ledger = await this.ledger(email);
    let reason = "paid";
    if (developer) reason = "developer";
    else if (ledger.free) reason = "free";
    else if (ledger.balance < 1) return { status: 402, body: { error: "none", balance: 0 } };
    const spent = reason === "paid" ? 1 : 0;
    ledger.balance -= spent;
    ledger.spent += spent;
    ledger.devices += 1;
    ledger.bound = [...(ledger.bound || []), device].slice(-BOUND);
    await this.ctx.storage.put("dev:" + device, { email, at: await this.now() });
    await this.save(email, { kind: "spend", n: spent, device: device.slice(0, 12), label: name, by: email, reason }, ledger);
    return { status: 200, body: { spent, reason, balance: ledger.balance } };
  }

  async change(by, email, n) {
    const ledger = await this.ledger(email);
    const before = ledger.balance;
    ledger.balance = Math.max(0, ledger.balance + n);
    const moved = ledger.balance - before;
    await this.save(email, { kind: n >= 0 ? "grant" : "take", n: Math.abs(moved), by }, ledger);
    return { balance: ledger.balance };
  }

  async setFree(by, email, on) {
    const ledger = await this.ledger(email);
    ledger.free = Boolean(on);
    await this.save(email, { kind: on ? "free-on" : "free-off", n: 0, by }, ledger);
    return { free: ledger.free };
  }

  // A paid pack (payments.js): added once per the provider's ref, however often the provider calls.
  async credit(email, n, ref, source) {
    const key = "paid:" + ref;
    if (await this.ctx.storage.get(key)) return { balance: (await this.ledger(email)).balance, repeated: true };
    await this.ctx.storage.put(key, { email, n, at: await this.now() });
    const ledger = await this.ledger(email);
    ledger.balance += n;
    await this.save(email, { kind: "buy", n, by: source, ref: String(ref).slice(0, 40) }, ledger);
    return { balance: ledger.balance };
  }

  async setPrices(prices) {
    await this.ctx.storage.put("prices", prices);
    return prices;
  }

  async accounts() {
    const list = [];
    for (const email of (await this.ctx.storage.get("emails")) || []) {
      const ledger = await this.ledger(email);
      list.push({ email, balance: ledger.balance, free: ledger.free, spent: ledger.spent, devices: ledger.devices });
    }
    return list;
  }

  async history(email) {
    return (await this.ledger(email)).history.slice().reverse();
  }
}

function emailList(value) {
  return String(value || "")
    .toLowerCase()
    .split(/[\s,;]+/)
    .filter(Boolean);
}

export const isDeveloper = (env, email) => Boolean(email) && emailList(env.DEVELOPER_EMAILS).includes(email);
const on = (env) => String(env.LICENCES || "").trim().toLowerCase() === "on";
const ledgerObject = (env) => env.LICENCES_DB.get(env.LICENCES_DB.idFromName("ledger"));

async function body(request) {
  const text = await readText(request, 16384);
  if (text === null) return null;
  try {
    const value = JSON.parse(text);
    return value && typeof value === "object" && !Array.isArray(value) ? value : null;
  } catch {
    return null;
  }
}

function cleanPrices(value) {
  const currency = String(value.currency || "UAH").toUpperCase();
  if (!/^[A-Z]{3}$/.test(currency) || !Array.isArray(value.packs) || value.packs.length < 1 || value.packs.length > 8)
    return null;
  const packs = [];
  for (const pack of value.packs) {
    const licences = Number(pack && pack.licences);
    const price = pack && pack.price !== null && pack.price !== undefined && pack.price !== "" ? Number(pack.price) : null;
    if (!Number.isInteger(licences) || licences < 1 || licences > MAX_N) return null;
    if (price !== null && !(Number.isFinite(price) && price >= 0 && price <= 1e7)) return null;
    packs.push({ licences, price });
  }
  return { currency, packs };
}

// sessionEmail(request): the e-mail of the request's session (account.js), or null.
export async function licenceRequest(request, env, url, sessionEmail) {
  const path = url.pathname.slice("/v1/licence/".length);
  const db = ledgerObject(env);
  const pay = provider(env);

  if (path === "info" && request.method === "GET") {
    const prices = await db.prices();
    return json({ on: on(env), packs: prices.packs, currency: prices.currency, payment: pay.enabled });
  }
  if (path === "device" && request.method === "GET") {
    const device = String(url.searchParams.get("d") || "");
    if (!HASH.test(device)) return json({ error: "bad request" }, 400);
    return json({ bound: await db.bound(device) });
  }
  if (path.startsWith("paid/") && request.method === "POST") {
    if (path.slice(5) !== pay.name || !pay.enabled) return json({ error: "not found" }, 404);
    const paid = await pay.paid(request, env);
    if (!paid || !EMAIL.test(String(paid.email || "")) || !Number.isInteger(paid.licences) || !paid.ref)
      return json({ error: "refused" }, 403);
    return json(await db.credit(paid.email.toLowerCase(), paid.licences, paid.ref, pay.name));
  }

  const email = await sessionEmail(request);
  if (!email) return json({ error: "session" }, 401);
  const developer = isDeveloper(env, email);

  if (path === "me" && request.method === "GET")
    return json({ on: on(env), developer, ...(await db.me(email)) });
  if (request.method !== "POST" && !path.startsWith("admin/")) return json({ error: "method" }, 405);

  if (path === "use") {
    const given = await body(request);
    const device = String((given && given.device) || "");
    if (!HASH.test(device)) return json({ error: "bad request" }, 400);
    // Licences off: the station works as before, nothing is spent or bound.
    if (!on(env)) return json({ spent: 0, reason: "off", balance: (await db.me(email)).balance });
    const result = await db.use(email, device, label(given.label), developer);
    return json(result.body, result.status);
  }
  if (path === "buy") {
    const given = await body(request);
    const prices = await db.prices();
    const pack = prices.packs.find((p) => given && p.licences === Number(given.licences));
    if (!pack) return json({ error: "bad request" }, 400);
    if (!pay.enabled || pack.price === null) return json({ error: "payment" }, 501);
    const order = { id: crypto.randomUUID(), email, pack: pack.licences, licences: pack.licences, price: pack.price, currency: prices.currency };
    const started = await pay.start(env, order);
    return started.url ? json({ url: started.url }) : json({ error: started.error || "payment" }, 502);
  }

  if (!path.startsWith("admin/")) return json({ error: "not found" }, 404);
  if (!developer) return json({ error: "developer" }, 403);
  const action = path.slice("admin/".length);
  if (action === "accounts" && request.method === "GET") return json({ accounts: await db.accounts() });
  if (action === "history" && request.method === "GET") {
    const who = String(url.searchParams.get("email") || "").trim().toLowerCase();
    if (!EMAIL.test(who)) return json({ error: "email" }, 400);
    return json({ history: await db.history(who) });
  }
  if (request.method !== "POST") return json({ error: "method" }, 405);
  const given = await body(request);
  if (!given) return json({ error: "bad request" }, 400);
  if (action === "prices") {
    const prices = cleanPrices(given);
    return prices ? json(await db.setPrices(prices)) : json({ error: "bad request" }, 400);
  }
  const who = String(given.email || "").trim().toLowerCase();
  if (!EMAIL.test(who)) return json({ error: "email" }, 400);
  if (action === "grant" || action === "take") {
    const n = Number(given.n);
    if (!Number.isInteger(n) || n < 1 || n > MAX_N) return json({ error: "bad request" }, 400);
    return json(await db.change(email, who, action === "grant" ? n : -n));
  }
  if (action === "free") return json(await db.setFree(email, who, Boolean(given.on)));
  return json({ error: "not found" }, 404);
}
