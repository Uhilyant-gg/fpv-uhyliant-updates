// The stations' cloud accounts (owner 2026-12-21, docs/superpowers/specs/2026-12-21-cloud-account-group-server-design.md).
//
// The server keeps only what it cannot read: the data is encrypted on the PC (src/app/cloud_crypto.py), and of the
// password the server sees a separate derived key («authKey»), of which it keeps SHA-256 with its own salt. The
// password itself never comes here.
//
// POST /v1/account/salt      {email}                                   → {salt}  (an unknown e-mail: a stable made-up one)
// POST /v1/account/register  {email, salt, authKey, wrapped, recovery} → {session, version: 0} | 409 exists | 403 closed
// POST /v1/account/login     {email, authKey}                          → {session, wrapped, version} | 403 auth
// POST /v1/account/password  Bearer; {salt, authKey, wrapped, recovery?} → {session}  (every other session ends)
// POST /v1/account/forgot    {email}                                   → {ok}  (the same for an unknown e-mail) | 501
// POST /v1/account/reset/begin {email, code}                           → {recovery, data}
// POST /v1/account/reset     {email, code, salt, authKey, wrapped, recovery, keep} → {session, version}
// GET  /v1/data?since=N      Bearer                                    → {version, data}  (data null: nothing new)
// PUT  /v1/data              Bearer; {base, data}                      → {version} | 409 conflict {version}
//
// Secrets of the worker (npx wrangler secret put …, README_UA.md): BREVO_API_KEY and MAIL_FROM (the letters),
// ACCOUNT_EMAILS (optional: only these e-mails may register, comma-separated).
//
// One Durable Object per e-mail (its id: sha256 of the e-mail, so requests to one account run one at a time), one per
// caller address and one for all letters, for the limits.

import { DurableObject } from "cloudflare:workers";

const HOUR = 3600;
const SESSION_S = 180 * 24 * HOUR;
const CODE_S = 30 * 60;
const CODE_TRIES = 5;
const SESSIONS = 20; // per account: the oldest ends when one more is made
const MAX_DATA = 1024 * 1024; // the encrypted document
const MAX_BODY = MAX_DATA + 4096;
const EMAIL = /^[^@\s]{1,64}@[^@\s]{1,253}\.[^@\s.]{2,63}$/;
const HEX64 = /^[0-9a-f]{64}$/;
const SALT = /^[0-9a-f]{32}$/;
const BOX = /^[A-Za-z0-9+/=]{20,600}$/; // a wrapped data key
const CODE_ALPHABET = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"; // 32 signs: 5 bits of a random byte, all equally likely

const json = (value, status = 200) =>
  new Response(JSON.stringify(value), {
    status,
    headers: { "content-type": "application/json", "cache-control": "no-store" },
  });
const answer = (body, status = 200) => ({ status, body });
const fail = (error, status) => answer({ error }, status);

const hex = (bytes) => [...bytes].map((b) => b.toString(16).padStart(2, "0")).join("");
const random = (n) => crypto.getRandomValues(new Uint8Array(n));

async function sha256hex(text) {
  return hex(new Uint8Array(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(text))));
}

// Compared in the same time whatever differs (both are hex digests).
function same(a, b) {
  if (typeof a !== "string" || typeof b !== "string" || a.length !== b.length) return false;
  let diff = 0;
  for (let i = 0; i < a.length; i += 1) diff |= a.charCodeAt(i) ^ b.charCodeAt(i);
  return diff === 0;
}

function credentials(body) {
  return SALT.test(body.salt) && HEX64.test(body.authKey) && BOX.test(body.wrapped);
}

export class Account extends DurableObject {
  async now() {
    return Math.floor(Date.now() / 1000);
  }

  async account() {
    return (await this.ctx.storage.get("a")) || null;
  }

  async recent(name, window) {
    const now = await this.now();
    return ((await this.ctx.storage.get("hits:" + name)) || []).filter((t) => now - t < window);
  }

  // At most `limit` hits in `window` seconds under `name`.
  async hit(name, limit, window) {
    const now = await this.now();
    const key = "hits:" + name;
    const recent = await this.recent(name, window);
    if (recent.length >= limit) return false;
    recent.push(now);
    await this.ctx.storage.put(key, recent);
    return true;
  }

  // The salt of this account; for an unknown e-mail a made-up one that stays the same (nobody learns who is here).
  async salt() {
    const account = await this.account();
    if (account) return answer({ salt: account.salt });
    let fake = await this.ctx.storage.get("fake");
    if (!fake) {
      fake = hex(random(16));
      await this.ctx.storage.put("fake", fake);
    }
    return answer({ salt: fake });
  }

  async setPassword(account, body) {
    account.salt = body.salt;
    account.serverSalt = hex(random(16));
    account.auth = await sha256hex(account.serverSalt + body.authKey);
    account.wrapped = body.wrapped;
    if (body.recovery) account.recovery = body.recovery;
  }

  async session(account) {
    const token = hex(random(32));
    const now = await this.now();
    account.sessions = (account.sessions || []).filter((s) => s.until > now).slice(-(SESSIONS - 1));
    account.sessions.push({ th: await sha256hex(token), until: now + SESSION_S });
    return token;
  }

  async register(body) {
    if (await this.account()) return fail("exists", 409);
    if (!credentials(body) || !BOX.test(body.recovery)) return fail("bad request", 400);
    const account = { email: body.email, version: 0, sessions: [] };
    await this.setPassword(account, body);
    const token = await this.session(account);
    await this.ctx.storage.put("a", account);
    return answer({ session: token, version: 0 });
  }

  // Only wrong passwords count, mostly against the address they come from: a stranger who knows the e-mail does not
  // lock the owner out.
  async login(body, ip) {
    if (
      (await this.recent("fail:" + ip, HOUR)).length >= 30 ||
      (await this.recent("fail", HOUR)).length >= 300
    )
      return fail("too many", 429);
    const account = await this.account();
    const given = await sha256hex((account ? account.serverSalt : "") + String(body.authKey || ""));
    if (!account || !same(given, account.auth)) {
      await this.hit("fail:" + ip, 30, HOUR);
      await this.hit("fail", 300, HOUR);
      return fail("auth", 403);
    }
    const token = await this.session(account);
    await this.ctx.storage.put("a", account);
    return answer({ session: token, wrapped: account.wrapped, version: account.version });
  }

  async signedIn(token) {
    const account = await this.account();
    if (!account) return null;
    const th = await sha256hex(token);
    const now = await this.now();
    const session = (account.sessions || []).find((s) => same(s.th, th) && s.until > now);
    if (!session) return null;
    // Sliding: written again only once a day.
    if (session.until - now < SESSION_S - 24 * HOUR) {
      session.until = now + SESSION_S;
      await this.ctx.storage.put("a", account);
    }
    return account;
  }

  async password(token, body) {
    const account = await this.signedIn(token);
    if (!account) return fail("session", 401);
    if (!credentials(body) || (body.recovery && !BOX.test(body.recovery))) return fail("bad request", 400);
    await this.setPassword(account, body);
    account.sessions = [];
    const next = await this.session(account);
    await this.ctx.storage.put("a", account);
    return answer({ session: next });
  }

  // A code for one letter: at most 3 an hour and 10 a day, each new one replaces the last.
  async newCode() {
    const account = await this.account();
    if (!account) return { code: "" };
    if (!(await this.hit("mail", 3, HOUR)) || !(await this.hit("mail-day", 10, 24 * HOUR))) return { code: "" };
    const code = [...random(8)].map((b) => CODE_ALPHABET[b & 31]).join("");
    await this.ctx.storage.put("code", { th: await sha256hex(code), until: (await this.now()) + CODE_S, tries: 0 });
    return { code };
  }

  async codeOk(code) {
    const stored = await this.ctx.storage.get("code");
    if (!stored || stored.until < (await this.now()) || stored.tries >= CODE_TRIES) return false;
    const given = String(code || "").toUpperCase().replace(/[^A-Z0-9]/g, "");
    if (same(await sha256hex(given), stored.th)) return true;
    stored.tries += 1;
    await this.ctx.storage.put("code", stored);
    return false;
  }

  async resetBegin(body) {
    const account = await this.account();
    if (!account || !(await this.codeOk(body.code))) return fail("code", 403);
    return answer({ recovery: account.recovery, data: (await this.ctx.storage.get("data")) || null });
  }

  async reset(body) {
    const account = await this.account();
    if (!account || !(await this.codeOk(body.code))) return fail("code", 403);
    if (!credentials(body) || !BOX.test(body.recovery)) return fail("bad request", 400);
    await this.setPassword(account, body);
    account.sessions = [];
    const token = await this.session(account);
    // Without the recovery code the old data cannot be read by anyone: it goes, the station sends its own again.
    if (body.keep !== true) {
      await this.ctx.storage.delete("data");
      account.version += 1;
    }
    await this.ctx.storage.delete("code");
    await this.ctx.storage.put("a", account);
    return answer({ session: token, version: account.version });
  }

  async pull(token, since) {
    const account = await this.signedIn(token);
    if (!account) return fail("session", 401);
    const data = since === account.version ? null : (await this.ctx.storage.get("data")) || null;
    return answer({ version: account.version, data });
  }

  async push(token, body) {
    const account = await this.signedIn(token);
    if (!account) return fail("session", 401);
    if (!Number.isInteger(body.base) || typeof body.data !== "string" || !body.data) return fail("bad request", 400);
    if (body.data.length > MAX_DATA) return fail("too big", 413);
    if (body.base !== account.version) return answer({ error: "conflict", version: account.version }, 409);
    if (!(await this.hit("push", 600, HOUR))) return fail("too many", 429);
    account.version += 1;
    await this.ctx.storage.put("data", body.data);
    await this.ctx.storage.put("a", account);
    return answer({ version: account.version });
  }
}

const object = (env, name) => env.ACCOUNT.get(env.ACCOUNT.idFromName(name));

async function readBody(request) {
  const text = await request.text();
  if (text.length > MAX_BODY) return null;
  try {
    const body = JSON.parse(text);
    return body && typeof body === "object" && !Array.isArray(body) ? body : null;
  } catch {
    return null;
  }
}

async function sendMail(env, to, code) {
  const text =
    "Код відновлення входу у FPV Uhyliant: " + code + "\n\nВведіть його на станції. Код діє 30 хвилин.\n" +
    "Якщо ви не просили новий пароль, просто не зважайте на цей лист.";
  const response = await fetch("https://api.brevo.com/v3/smtp/email", {
    method: "POST",
    headers: { "api-key": env.BREVO_API_KEY, "content-type": "application/json", accept: "application/json" },
    body: JSON.stringify({
      sender: { name: "FPV Uhyliant", email: env.MAIL_FROM },
      to: [{ email: to }],
      subject: "FPV Uhyliant: код для нового пароля",
      textContent: text,
    }),
  });
  return response.ok;
}

// Brevo switches off an API key left unused for 90 days, and a letter here is rare: once a week one harmless read with
// the key (the sending statistics, within its «Transactional email» permission; nothing is sent).
export async function keepMailKey(env) {
  if (!env.BREVO_API_KEY) return;
  const response = await fetch("https://api.brevo.com/v3/smtp/statistics/aggregatedReport?days=1", {
    headers: { "api-key": env.BREVO_API_KEY, accept: "application/json" },
  });
  if (!response.ok) console.error("Brevo key check: " + response.status); // never the key itself
}

function allowed(env, email) {
  const list = String(env.ACCOUNT_EMAILS || "")
    .toLowerCase()
    .split(/[\s,;]+/)
    .filter(Boolean);
  return list.length === 0 || list.includes(email);
}

// Limits per caller address (requests an hour), so one address cannot walk through e-mails or send letters.
const PER_ADDRESS = { salt: 120, register: 10, login: 60, forgot: 10, reset: 30, "reset/begin": 30 };

export async function accountRequest(request, env, url, ip) {
  if (url.pathname === "/v1/data") {
    const auth = request.headers.get("authorization") || "";
    const match = auth.match(/^Bearer ([0-9a-f]{32})\.([0-9a-f]{64})$/);
    if (!match) return json({ error: "session" }, 401);
    const account = object(env, match[1]);
    let result;
    if (request.method === "GET") result = await account.pull(match[2], Number(url.searchParams.get("since") || -1));
    else if (request.method === "PUT") {
      const body = await readBody(request);
      result = body ? await account.push(match[2], body) : fail("too big", 413);
    } else return json({ error: "method" }, 405);
    return json(result.body, result.status);
  }

  const action = url.pathname.slice("/v1/account/".length);
  if (request.method !== "POST") return json({ error: "method" }, 405);
  const body = await readBody(request);
  if (!body) return json({ error: "bad request" }, 400);

  if (action === "password") {
    const match = (request.headers.get("authorization") || "").match(/^Bearer ([0-9a-f]{32})\.([0-9a-f]{64})$/);
    if (!match) return json({ error: "session" }, 401);
    const result = await object(env, match[1]).password(match[2], body);
    if (result.body.session) result.body.session = match[1] + "." + result.body.session;
    return json(result.body, result.status);
  }

  if (!(action in PER_ADDRESS)) return json({ error: "not found" }, 404);
  const email = String(body.email || "").trim().toLowerCase();
  if (!EMAIL.test(email)) return json({ error: "email" }, 400);
  if (!(await object(env, "ip:" + ip).hit(action, PER_ADDRESS[action], HOUR))) return json({ error: "too many" }, 429);
  const id = (await sha256hex("uh-account\n" + email)).slice(0, 32);
  const account = object(env, id);
  body.email = email;

  if (action === "forgot") {
    if (!env.BREVO_API_KEY || !env.MAIL_FROM) return json({ error: "no mail" }, 501);
    // Brevo's free plan has 300 letters a day: all accounts together send at most 100.
    if (!(await object(env, "mail").hit("all", 100, 24 * HOUR))) return json({ error: "too many" }, 429);
    const { code } = await account.newCode();
    if (code && !(await sendMail(env, email, code))) return json({ error: "mail" }, 502);
    return json({ ok: true });
  }
  if (action === "register" && !allowed(env, email)) return json({ error: "closed" }, 403);

  const method = { salt: "salt", register: "register", login: "login", reset: "reset", "reset/begin": "resetBegin" };
  const result = await account[method[action]](body, ip);
  // The token names its account, so the next request finds it without the e-mail.
  if (result.body.session) result.body.session = id + "." + result.body.session;
  return json(result.body, result.status);
}
