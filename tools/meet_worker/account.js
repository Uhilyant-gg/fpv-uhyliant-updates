// The stations' cloud accounts (owner 2026-12-21, scheme «Б»: docs/superpowers/specs/2026-12-21-cloud-account-group-server-design.md).
//
// The account's data is kept here as plain JSON (the owner knowingly chose it: a forgotten password then loses nothing,
// a new one set by a letter's code brings everything back). Of the password the server sees a key the station derives
// from it with scrypt («authKey», src/app/cloud_api.py), of which it keeps SHA-256 with its own salt; the password
// itself never comes here.
//
// POST /v1/account/salt      {email}                          → {salt}  (an unknown e-mail: a stable made-up one)
// POST /v1/account/signup    {email, invite?}                 → {ok}  a letter with a code | 409 exists | 403 closed
//   (invite: a group's invitation code «UH-…»: while ACCOUNT_EMAILS is set it lets a new person in, see allowed())
// POST /v1/account/register  {email, code, salt, authKey}     → {session, version: 0} | 403 code | 409 exists
//   (plan step 1, 2026-12-21: an account exists only with a confirmed address, so no session without one)
// POST /v1/account/login     {email, authKey}                 → {session, version} | 403 auth
// POST /v1/account/password  Bearer; {salt, authKey, current, keep?} → {session, groups?} | 403 current | auth
//   (every other session ends. current: the key of the password until now, always needed, whatever the caller's API; a
//   station of the API before does not send it and is told 426 «update»: «Забули пароль?» works there. keep: «Вийти на
//   всіх інших ПК» — the account's other stations leave every group first, all but this one (its node in the group, ""
//   none); groups: the groups they left, group.js othersOff)
// POST /v1/account/forgot    {email}                          → {ok}  (the same for an unknown e-mail) | 501
// POST /v1/account/reset     {email, code, salt, authKey, keep?} → {session, version, groups?}  (the data stays; keep:
//   as above, a station of the API before does not send it and no station leaves a group)
// GET  /v1/data?since=N      Bearer                           → {version, data}  (data null: nothing new)
// PUT  /v1/data              Bearer; {base, data: {…}}        → {version} | 409 conflict {version}
// POST /v1/account/delete    Bearer; {authKey}                → {ok}  the account, its data and its place in groups go
//   (group.js deleteAccount: a group it owns goes to an admin, else to its oldest member, else is deleted)
// A session of an account the cloud no longer holds: 401 {error: "gone"} (the station makes it again from its copy).
//
// API version: the station sends «X-Uh-Api: <n>» (src/app/cloud_api.py API; none = 1, stations up to 2.1.42). The
// current one and the one before are served; an older one gets 426 {error: "update"} («оновіть станцію»).
// 3 (station 2.1.49): the current password for a new one, «keep».
//
// Limits count by the caller's network (limits.js): what one network does wrong never closes the account's sign-in, its
// letters or its codes for the owner in another one.
//
// Secrets of the worker (npx wrangler secret put …, README_UA.md): BREVO_API_KEY and MAIL_FROM (the letters),
// ACCOUNT_EMAILS (optional: only these e-mails may register, comma-separated; DEVELOPER_EMAILS and a live group
// invitation code always may).
//
// One Durable Object per e-mail (its id: sha256 of the e-mail, so requests to one account run one at a time), one per
// caller address and one for all letters, for the limits.

import { DurableObject } from "cloudflare:workers";
import { restore, snapshot } from "./backup.js";
import { inviteLetsIn, othersOff } from "./group.js";
import { isDeveloper } from "./licence.js";
import { readText } from "./limits.js";

export const API = 3;
const HOUR = 3600;
const DAY = 24 * HOUR;
// Letters a day for all accounts together (Brevo's free plan: 300; the station takes at most 100): a new password
// has its own share, so a flood of sign-ups never stops one.
const MAIL_DAY = { reset: 70, signup: 30, notice: 40 };
// Tries an hour for one e-mail from one network (a network has its own limits for all e-mails below).
const PER_EMAIL = { register: 20, reset: 20 };
// Letters with a code for one e-mail: from one network, and from all together.
const LETTERS = { hour: 3, day: 5, allHour: 10, allDay: 20 };
// Wrong passwords an hour: from one network; over `all` from everywhere a network gets fewer and each try waits.
const WRONG = { network: 30, all: 300, slowNetwork: 5, slowMs: 500 };
const SESSION_S = 180 * 24 * HOUR;
const CODE_S = 30 * 60;
const CODE_TRIES = 5; // from one network; a code is 40 random bits, so all together may try more
const CODE_TRIES_ALL = 1000;
const SESSIONS = 20; // per account: the oldest ends when one more is made
const MAX_DATA = 1536 * 1024; // the document as JSON text (a Durable Object keeps at most 2 MB in one value)
const MAX_BODY = MAX_DATA + 4096;
const EMAIL = /^[^@\s<>"]{1,64}@[^@\s<>"]{1,253}\.[^@\s<>".]{2,63}$/;
const HEX64 = /^[0-9a-f]{64}$/;
const SALT = /^[0-9a-f]{32}$/;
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
  return SALT.test(body.salt) && HEX64.test(body.authKey);
}

export class Account extends DurableObject {
  // The cloud's copy (backup.js).
  async snapshot() {
    return snapshot(this.ctx, "account");
  }

  async restore(data) {
    return restore(this.ctx, "account", data);
  }

  async now() {
    return Math.floor(Date.now() / 1000);
  }

  // One change of the account's record at a time: a request that waits (a hash) never writes back what it read before
  // another one changed it. Never one inside another.
  async alone(work) {
    const run = (this.queue || Promise.resolve()).then(work);
    this.queue = run.catch(() => {});
    return run;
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
  }

  async session(account) {
    const token = hex(random(32));
    const now = await this.now();
    account.sessions = (account.sessions || []).filter((s) => s.until > now).slice(-(SESSIONS - 1));
    account.sessions.push({ th: await sha256hex(token), until: now + SESSION_S, at: now });
    return token;
  }

  async exists() {
    return Boolean(await this.account());
  }

  async register(body, net) {
    return this.alone(async () => {
      if (await this.account()) return fail("exists", 409);
      if (!(await this.hit("register:" + net, PER_EMAIL.register, HOUR))) return fail("too many", 429);
      if (!(await this.codeOk("signup", body.code, net))) return fail("code", 403);
      if (!credentials(body)) return fail("bad request", 400);
      const account = { email: body.email, version: 0, sessions: [] };
      await this.setPassword(account, body);
      const token = await this.session(account);
      await this.ctx.storage.delete("code:signup");
      await this.ctx.storage.put("a", account);
      return answer({ session: token, version: 0 });
    });
  }

  // Only wrong passwords count, against the network they come from: a stranger who knows the e-mail does not lock the
  // owner out, however many networks he has (then every sign-in waits a little and a network gets fewer tries).
  async login(body, net) {
    const slow = (await this.recent("fail", HOUR)).length >= WRONG.all;
    const tries = slow ? WRONG.slowNetwork : WRONG.network;
    if ((await this.recent("fail:" + net, HOUR)).length >= tries) return fail("too many", 429);
    if (slow) await new Promise((resolve) => setTimeout(resolve, WRONG.slowMs));
    return this.alone(async () => {
      const account = await this.account();
      const given = await sha256hex((account ? account.serverSalt : "") + String(body.authKey || ""));
      if (!account || !same(given, account.auth)) {
        await this.hit("fail:" + net, WRONG.network, HOUR);
        await this.hit("fail", WRONG.all, HOUR);
        return fail("auth", 403);
      }
      const token = await this.session(account);
      await this.ctx.storage.put("a", account);
      return answer({ session: token, version: account.version });
    });
  }

  // The account of a session, or the refusal: «gone» when the cloud no longer holds the account at all.
  async signedIn(token) {
    const account = await this.account();
    if (!account) return fail("gone", 401);
    const th = await sha256hex(token);
    const now = await this.now();
    const session = (account.sessions || []).find((s) => same(s.th, th) && s.until > now);
    if (!session) return fail("session", 401);
    // Sliding: written again only once a day.
    if (session.until - now < SESSION_S - 24 * HOUR) {
      session.until = now + SESSION_S;
      await this.ctx.storage.put("a", account);
    }
    return { account };
  }

  // The e-mail of a session (licence.js), or null.
  async whoami(token) {
    const { account } = await this.alone(() => this.signedIn(token));
    return account ? account.email : null;
  }

  // … with how many seconds ago the password was typed for this session (-1: not known; group.js: a PC that lost its
  // own secret says a new one only right after the password).
  async whoSince(token) {
    const { account } = await this.alone(() => this.signedIn(token));
    if (!account) return null;
    const th = await sha256hex(token);
    const session = (account.sessions || []).find((s) => same(s.th, th));
    return { email: account.email, age: session && session.at ? (await this.now()) - session.at : -1 };
  }

  // Is this the key of the account's password? null when it is, else the refusal (10 wrong ones an hour). Counted for
  // each session by itself: a PC that was stolen cannot use up the owner's tries and so keep its own session alive. A
  // new session needs the password, so nobody gets more tries by it.
  async wrongKey(account, authKey, token) {
    const th = await sha256hex(token);
    const now = await this.now();
    const session = account.sessions.find((s) => same(s.th, th));
    const wrong = (session.wrong || []).filter((t) => now - t < HOUR);
    if (wrong.length >= 10) return fail("too many", 429);
    if (same(await sha256hex(account.serverSalt + String(authKey || "")), account.auth)) return null;
    session.wrong = [...wrong, now];
    await this.ctx.storage.put("a", account);
    return fail("auth", 403);
  }

  // The password once more before the account is deleted (group.js deleteAccount). «unproven»: only in records from
  // before every new password needed the current one; such an account is not deleted for a day after that change.
  async confirm(token, authKey) {
    return this.alone(async () => {
      const { account, ...refused } = await this.signedIn(token);
      if (!account) return refused;
      const wrong = await this.wrongKey(account, authKey, token);
      if (wrong) return wrong;
      if (account.unproven && (await this.now()) - account.unproven < DAY) return fail("recent", 403);
      return answer({ email: account.email });
    });
  }

  // The account and its data are gone; the e-mail may register again.
  async erase() {
    return this.alone(() => this.ctx.storage.deleteAll());
  }

  // May this session set a new password: the refusal or {ok}. Always with the current one; without it there is only the
  // letter's code (reset).
  async mayChange(token, body) {
    return this.alone(async () => {
      const { account, ...refused } = await this.signedIn(token);
      if (!account) return refused;
      if (!credentials(body)) return fail("bad request", 400);
      if (body.current === undefined) return fail("current", 403);
      return (await this.wrongKey(account, body.current, token)) || answer({ ok: true });
    });
  }

  // After mayChange.
  async password(token, body) {
    return this.alone(async () => {
      const { account, ...refused } = await this.signedIn(token);
      if (!account) return refused;
      const wrong = await this.wrongKey(account, body.current, token);
      if (wrong) return wrong;
      await this.setPassword(account, body);
      delete account.unproven;
      account.sessions = [];
      const next = await this.session(account);
      await this.ctx.storage.put("a", account);
      return answer({ session: next });
    });
  }

  // A code for one letter of a kind (reset, signup), each new one replaces the last of its kind. "" when the limit is
  // reached: the asking network's own, or that of all of them together.
  async newCode(kind, net) {
    const mine = "mail:" + kind + ":" + net;
    const all = "mail:" + kind;
    if ((await this.recent(all, HOUR)).length >= LETTERS.allHour || (await this.recent(all + "-day", DAY)).length >= LETTERS.allDay)
      return "";
    if (!(await this.hit(mine, LETTERS.hour, HOUR)) || !(await this.hit(mine + "-day", LETTERS.day, DAY))) return "";
    await this.hit(all, LETTERS.allHour, HOUR);
    await this.hit(all + "-day", LETTERS.allDay, DAY);
    const code = [...random(8)].map((b) => CODE_ALPHABET[b & 31]).join("");
    const until = (await this.now()) + CODE_S;
    await this.ctx.storage.put("code:" + kind, { th: await sha256hex(code), until, tries: 0, by: {} });
    return code;
  }

  async forgot(net) {
    return { code: (await this.account()) ? await this.newCode("reset", net) : "" };
  }

  async codeOk(kind, code, net) {
    const given = await sha256hex(String(code || "").toUpperCase().replace(/[^A-Z0-9]/g, ""));
    const key = "code:" + kind;
    const stored = await this.ctx.storage.get(key);
    if (!stored || stored.until < (await this.now())) return false;
    const by = stored.by || {};
    if (stored.tries >= CODE_TRIES_ALL || (by[net] || 0) >= CODE_TRIES) return false;
    if (same(given, stored.th)) return true;
    await this.ctx.storage.put(key, { ...stored, tries: stored.tries + 1, by: { ...by, [net]: (by[net] || 0) + 1 } });
    return false;
  }

  // Does the letter's code open the account: null when it does, else the refusal.
  async badCode(body, net) {
    const account = await this.account();
    if (!(await this.hit("reset:" + net, PER_EMAIL.reset, HOUR))) return fail("too many", 429);
    if (!account || !(await this.codeOk("reset", body.code, net))) return fail("code", 403);
    return credentials(body) ? null : fail("bad request", 400);
  }

  async mayReset(body, net) {
    return this.alone(async () => (await this.badCode(body, net)) || answer({ ok: true }));
  }

  async reset(body, net) {
    return this.alone(async () => {
      const bad = await this.badCode(body, net);
      if (bad) return bad;
      const account = await this.account();
      await this.setPassword(account, body);
      delete account.unproven;
      account.sessions = [];
      const token = await this.session(account);
      // Only the password changes: the account's data stays as it is.
      await this.ctx.storage.delete("code:reset");
      await this.ctx.storage.put("a", account);
      return answer({ session: token, version: account.version });
    });
  }

  async pull(token, since) {
    const { account, ...refused } = await this.alone(() => this.signedIn(token));
    if (!account) return refused;
    const text = since === account.version ? null : await this.ctx.storage.get("data");
    // Kept as JSON text; a value from before scheme «Б» (an encrypted box, not an object) reads as nothing.
    let data = null;
    try {
      data = typeof text === "string" ? JSON.parse(text) : null;
    } catch {
      data = null;
    }
    return answer({ version: account.version, data: data && typeof data === "object" && !Array.isArray(data) ? data : null });
  }

  async push(token, body) {
    return this.alone(async () => {
      const { account, ...refused } = await this.signedIn(token);
      if (!account) return refused;
      const data = body.data;
      if (!Number.isInteger(body.base) || !data || typeof data !== "object" || Array.isArray(data))
        return fail("bad request", 400);
      const text = JSON.stringify(data);
      if (text.length > MAX_DATA) return fail("too big", 413);
      if (body.base !== account.version) return answer({ error: "conflict", version: account.version }, 409);
      if (!(await this.hit("push", 600, HOUR))) return fail("too many", 429);
      account.version += 1;
      await this.ctx.storage.put("data", text);
      await this.ctx.storage.put("a", account);
      return answer({ version: account.version });
    });
  }
}

const object = (env, name) => env.ACCOUNT.get(env.ACCOUNT.idFromName(name));

const BEARER = /^Bearer ([0-9a-f]{32})\.([0-9a-f]{64})$/;

// The e-mail of the request's session (licence.js), or null.
export async function sessionEmail(request, env) {
  const match = (request.headers.get("authorization") || "").match(BEARER);
  return match ? object(env, match[1]).whoami(match[2]) : null;
}

// {email, age: seconds since the password was typed for this session, -1 not known} or null.
export async function sessionSince(request, env) {
  const match = (request.headers.get("authorization") || "").match(BEARER);
  return match ? object(env, match[1]).whoSince(match[2]) : null;
}

// True when this network (limits.js) made more than `limit` requests of `kind` this hour.
export async function limited(env, net, kind, limit) {
  return !(await object(env, "ip:" + net).hit(kind, limit, HOUR));
}

async function readBody(request) {
  const text = await readText(request, MAX_BODY);
  if (text === null) return null;
  try {
    const body = JSON.parse(text);
    return body && typeof body === "object" && !Array.isArray(body) ? body : null;
  } catch {
    return null;
  }
}

const LETTER = {
  reset: {
    subject: "FPV Uhyliant: код для нового пароля",
    text: "Код для нового пароля у FPV Uhyliant: CODE\n\nВведіть його на станції. Код діє 30 хвилин.\n" +
      "Якщо ви не просили новий пароль, просто не зважайте на цей лист.",
  },
  signup: {
    subject: "FPV Uhyliant: код для вашого акаунта",
    text: "Код для вашого акаунта FPV Uhyliant: CODE\n\nВведіть його на станції. Код діє 30 хвилин.\n" +
      "Якщо ви не створювали акаунт FPV Uhyliant, просто не зважайте на цей лист.",
  },
  deleted: {
    subject: "FPV Uhyliant: ваш акаунт видалено",
    text: "Ваш акаунт FPV Uhyliant і його дані в хмарі щойно видалено.\n\nЯкщо це були ви, нічого робити не треба.\n" +
      "Якщо ні: змініть пароль цієї пошти, а на своїй станції введіть пароль станції в «Акаунті»: вона створить акаунт " +
      "знову зі своєї копії.",
  },
};

async function sendMail(env, to, code, kind) {
  const response = await fetch("https://api.brevo.com/v3/smtp/email", {
    method: "POST",
    headers: { "api-key": env.BREVO_API_KEY, "content-type": "application/json", accept: "application/json" },
    body: JSON.stringify({
      sender: { name: "FPV Uhyliant", email: env.MAIL_FROM },
      to: [{ email: to }],
      subject: LETTER[kind].subject,
      textContent: LETTER[kind].text.replace("CODE", code),
    }),
  });
  return response.ok;
}

// A letter to the developer about the service itself (backup.js). Nothing without Brevo or DEVELOPER_EMAILS.
export async function tellDevelopers(env, subject, text) {
  const to = String(env.DEVELOPER_EMAILS || "")
    .toLowerCase()
    .split(/[\s,;]+/)
    .filter((e) => EMAIL.test(e))
    .slice(0, 3);
  if (!to.length || !env.BREVO_API_KEY || !env.MAIL_FROM) return false;
  for (const email of to) {
    const response = await fetch("https://api.brevo.com/v3/smtp/email", {
      method: "POST",
      headers: { "api-key": env.BREVO_API_KEY, "content-type": "application/json", accept: "application/json" },
      body: JSON.stringify({ sender: { name: "FPV Uhyliant", email: env.MAIL_FROM }, to: [{ email }], subject, textContent: text }),
    });
    if (!response.ok) console.error("letter to the developer: " + response.status);
  }
  return true;
}

// Tells the account's owner what was done with it (LETTER deleted). Never stops what was done.
export async function tellOwner(env, email, kind) {
  if (!email || !env.BREVO_API_KEY || !env.MAIL_FROM) return;
  try {
    if (await object(env, "mail").hit("notice", MAIL_DAY.notice, DAY)) await sendMail(env, email, "", kind);
  } catch {
    // no letter: Brevo did not answer
  }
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

// Who may make an account (owner 2026-12-22): anyone while ACCOUNT_EMAILS is empty; else the listed e-mails, the
// developer's (DEVELOPER_EMAILS) and a person with a live group invitation code («invite»: fresh, not used up). Every
// refusal is the same «closed» as before, whatever was wrong. The letter's code is needed all the same, and the group's
// owner or an admin still approves the join.
async function allowed(env, email, invite, net) {
  const list = String(env.ACCOUNT_EMAILS || "")
    .toLowerCase()
    .split(/[\s,;]+/)
    .filter(Boolean);
  if (list.length === 0 || list.includes(email) || isDeveloper(env, email)) return "yes";
  if (!invite) return "";
  // Guessing codes: at most 20 tries an hour per network (a code is 60 random bits anyway).
  if (await limited(env, net, "invite", 20)) return "";
  return (await inviteLetsIn(env, invite)) ? "invite" : "";
}

// Limits per caller network (requests an hour), so one network cannot walk through e-mails or send letters.
const PER_ADDRESS = { salt: 120, signup: 10, register: 20, login: 60, forgot: 10, reset: 30 };

// The station's API version (header X-Uh-Api; none = 1). null when it is served.
const apiOf = (request) => Number(request.headers.get("x-uh-api") ?? 1);

const update = () => json({ error: "update", api: API }, 426);

function tooOld(request) {
  const api = apiOf(request);
  return !Number.isInteger(api) || api < API - 1 ? update() : null;
}

export async function accountRequest(request, env, url, net) {
  const old = tooOld(request);
  if (old) return old;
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
    const account = object(env, match[1]);
    const may = await account.mayChange(match[2], body);
    // Refused all the same; a station of the API before only has other words for it («Оновіть станцію»).
    if (may.body.error === "current" && apiOf(request) < 3) return update();
    if (may.status !== 200) return json(may.body, may.status);
    // First the other stations off the groups, then the password: a station never keeps its place without the account.
    const groups = typeof body.keep === "string" ? await othersOff(env, match[1], body.keep) : undefined;
    const result = await account.password(match[2], body);
    const said = result.body;
    if (said.session) Object.assign(said, { session: match[1] + "." + said.session, groups });
    return json(said, result.status);
  }

  if (!(action in PER_ADDRESS)) return json({ error: "not found" }, 404);
  const email = String(body.email || "").trim().toLowerCase();
  if (!EMAIL.test(email)) return json({ error: "email" }, 400);
  if (!(await object(env, "ip:" + net).hit(action, PER_ADDRESS[action], HOUR))) return json({ error: "too many" }, 429);
  const id = (await sha256hex("uh-account\n" + email)).slice(0, 32);
  const account = object(env, id);
  body.email = email;
  let why = "";
  if (action === "signup" || action === "register") {
    why = await allowed(env, email, typeof body.invite === "string" ? body.invite : "", net);
    if (!why) return json({ error: "closed" }, 403);
  }

  if (action === "forgot" || action === "signup") {
    if (!env.BREVO_API_KEY || !env.MAIL_FROM) return json({ error: "no mail" }, 501);
    const kind = action === "forgot" ? "reset" : "signup";
    if (kind === "signup" && (await account.exists())) return json({ error: "exists" }, 409);
    // Each kind of letter has its own daily share of all accounts' letters; only a letter that really goes takes from it.
    const share = object(env, "mail");
    if ((await share.recent(kind, DAY)).length >= MAIL_DAY[kind]) return json({ error: "too many" }, 429);
    const code = kind === "reset" ? (await account.forgot(net)).code : await account.newCode("signup", net);
    if (kind === "signup" && !code) return json({ error: "too many" }, 429);
    if (code) await share.hit(kind, MAIL_DAY[kind], DAY);
    if (code && !(await sendMail(env, email, code, kind))) return json({ error: "mail" }, 502);
    return json({ ok: true });
  }

  const method = { salt: "salt", register: "register", login: "login", reset: "reset" };
  let groups;
  if (action === "reset" && typeof body.keep === "string") {
    const may = await account.mayReset(body, net);
    if (may.status !== 200) return json(may.body, may.status);
    groups = await othersOff(env, id, body.keep);
  }
  const result = await account[method[action]](body, net);
  if (why === "invite" && result.status === 200) await inviteLetsIn(env, body.invite, true); // one registration used
  // The token names its account, so the next request finds it without the e-mail.
  if (result.body.session) Object.assign(result.body, { session: id + "." + result.body.session, groups });
  return json(result.body, result.status);
}
