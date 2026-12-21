// Checks of account.js without Cloudflare and Brevo (python tools/test_meet_worker.py runs this when Node is there).
import assert from "node:assert/strict";
import { loadWorker, namespace } from "./load_worker.mjs";

const mod = await loadWorker();
const letters = [];
globalThis.fetch = async (_url, init) => {
  letters.push(JSON.parse(init.body));
  return new Response("{}", { status: 201 });
};
let clock = Date.now();
Date.now = () => clock;

const env = { ACCOUNT: namespace(mod.Account), BREVO_API_KEY: "k", MAIL_FROM: "from@example.com" };
// A wrong token: the last character always changes, so it never equals the real one.
const spoil = (token) => token.slice(0, -1) + (token.endsWith("0") ? "1" : "0");
let caller = "1.1.1.1";
let api = "2";
async function call(method, path, body, token, on = env) {
  const headers = { "cf-connecting-ip": caller, ...(token ? { authorization: "Bearer " + token } : {}) };
  if (api !== null) headers["x-uh-api"] = api;
  const response = await mod.default.fetch(
    new Request("https://m" + path, {
      method,
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
    }),
    on,
  );
  return { status: response.status, ...(await response.json()) };
}
const post = (action, body, token, on) => call("POST", "/v1/account/" + action, body, token, on);
const codeInMail = () => letters.at(-1).textContent.match(/: ([2-9A-Z]{8})\n/)[1];
// A new account: the address is confirmed by a letter's code first.
async function register(email, creds, on = env) {
  const asked = await post("signup", { email }, undefined, on);
  if (asked.status !== 200) return asked;
  return post("register", { email, code: codeInMail(), ...creds }, undefined, on);
}

const email = "pilot@example.com";
const creds = (n) => ({ salt: String(n).repeat(32), authKey: String(n).repeat(64) });

// The salt of an unknown e-mail is made up and stays the same.
const fake = (await post("salt", { email })).salt;
assert.match(fake, /^[0-9a-f]{32}$/);
assert.equal((await post("salt", { email: " Pilot@Example.com " })).salt, fake);

// No account without a confirmed address: no code, a wrong one, or none asked for.
assert.equal((await post("register", { email, ...creds(1) })).status, 403);
assert.equal((await post("signup", { email })).status, 200);
assert.equal(letters.length, 1);
assert.match(letters[0].subject, /вашого акаунта/);
assert.equal((await post("register", { email, code: "AAAAAAAA", ...creds(1) })).status, 403);
assert.equal((await post("salt", { email })).salt, fake, "nothing was made by the letter alone");
const made = await post("register", { email, code: codeInMail(), ...creds(1) });
assert.equal(made.status, 200);
assert.match(made.session, /^[0-9a-f]{32}\.[0-9a-f]{64}$/);
assert.equal((await post("register", { email, code: codeInMail(), ...creds(2) })).status, 409);
assert.equal((await post("signup", { email })).status, 409, "an existing account gets no letter");
assert.equal(letters.length, 1);
letters.length = 0;
assert.equal((await post("salt", { email })).salt, creds(1).salt);

assert.equal((await post("login", { email, authKey: creds(2).authKey })).status, 403);
assert.equal((await post("login", { email: "nobody@example.com", authKey: creds(1).authKey })).status, 403);
const login = await post("login", { email, authKey: creds(1).authKey });
assert.equal(login.status, 200);
assert.equal(login.version, 0);
assert.equal(login.wrapped, undefined);

// Data: written only over the version that was read.
assert.deepEqual(await call("GET", "/v1/data?since=0", undefined, login.session), { status: 200, version: 0, data: null });
// Plain JSON records (scheme «Б»): what was put comes back as it was.
const first = { v: 1, items: { account: { at: 1, v: { callsign: "Сокіл" } } } };
assert.equal((await call("PUT", "/v1/data", { base: 0, data: first }, login.session)).version, 1);
const stale = await call("PUT", "/v1/data", { base: 0, data: { v: 1, items: {} } }, made.session);
assert.equal(stale.status, 409);
assert.equal(stale.version, 1);
assert.deepEqual((await call("GET", "/v1/data?since=0", undefined, made.session)).data, first);
for (const bad of ["text", [1], null])
  assert.equal((await call("PUT", "/v1/data", { base: 1, data: bad }, made.session)).status, 400);
const big = { v: 1, items: { x: { at: 1, v: "x".repeat(1536 * 1024) } } };
assert.equal((await call("PUT", "/v1/data", { base: 1, data: big }, made.session)).status, 413);
assert.equal((await call("GET", "/v1/data", undefined, spoil(made.session))).status, 401);
assert.equal((await call("GET", "/v1/data")).status, 401);

// A new password ends every other session («Вийти на всіх інших ПК»): every other PC, however many.
const third = await post("login", { email, authKey: creds(1).authKey });
assert.equal(third.status, 200);
const changed = await post("password", creds(3), login.session);
assert.equal(changed.status, 200);
assert.equal((await call("GET", "/v1/data", undefined, made.session)).status, 401);
assert.deepEqual(await call("GET", "/v1/data", undefined, third.session), { status: 401, error: "session" });
assert.equal((await call("GET", "/v1/data", undefined, login.session)).status, 401, "the old token of this PC too");
assert.equal((await post("login", { email, authKey: creds(1).authKey })).status, 403, "the old password is gone");
assert.deepEqual((await call("GET", "/v1/data", undefined, changed.session)).data, first);

// The letter: the same answer for an unknown e-mail, a code that works once.
assert.deepEqual(await post("forgot", { email: "nobody@example.com" }), { status: 200, ok: true });
assert.equal(letters.length, 0);
assert.deepEqual(await post("forgot", { email }), { status: 200, ok: true });
assert.equal(letters.length, 1);
assert.equal(letters[0].to[0].email, email);
let code = codeInMail();
assert.equal((await post("reset", { email, code: "AAAAAAAA", ...creds(4) })).status, 403);
assert.equal((await post("reset/begin", { email, code })).status, 404, "scheme «Б» has no recovery step");
// A new password by the letter's code: every session ends, the data stays.
const reset = await post("reset", { email, code: code.toLowerCase(), ...creds(4) });
assert.equal(reset.status, 200);
assert.equal(reset.version, 1);
assert.equal((await post("reset", { email, code, ...creds(5) })).status, 403, "once only");
assert.equal((await call("GET", "/v1/data", undefined, changed.session)).status, 401);
assert.deepEqual((await call("GET", "/v1/data", undefined, reset.session)).data, first);
assert.equal((await post("login", { email, authKey: creds(3).authKey })).status, 403);
assert.equal((await post("salt", { email })).salt, creds(4).salt);
assert.equal((await post("login", { email, authKey: creds(4).authKey })).status, 200);

// A new letter replaces the last one's code.
await post("forgot", { email });
const older = codeInMail();
await post("forgot", { email });
assert.notEqual(codeInMail(), older);
assert.equal((await post("reset", { email, code: older, ...creds(6) })).status, 403);
clock += 3601 * 1000;

// Five wrong codes and the right one no longer works; a code lapses after 30 minutes; three letters an hour.
await post("forgot", { email });
code = codeInMail();
for (let n = 0; n < 5; n += 1) await post("reset", { email, code: "BBBBBBBB", ...creds(6) });
assert.equal((await post("reset", { email, code, ...creds(6) })).status, 403);
await post("forgot", { email });
await post("forgot", { email }); // the third this hour
const sent = letters.length;
await post("forgot", { email });
assert.equal(letters.length, sent, "three letters an hour");
clock += 3601 * 1000;
await post("forgot", { email });
code = codeInMail();
clock += 31 * 60 * 1000;
assert.equal((await post("reset", { email, code, ...creds(6) })).status, 403);

// Guessing is limited per account and per address.
clock += 3601 * 1000;
let status = 0;
for (let n = 0; n < 31; n += 1) status = (await post("login", { email, authKey: "f".repeat(64) })).status;
assert.equal(status, 429);
// The owner, from another address, is not locked out by that.
const locked = caller;
caller = "9.9.9.9";
assert.notEqual((await post("login", { email, authKey: "f".repeat(64) })).status, 429);
caller = locked;
caller = "2.2.2.2";
for (let n = 0; n < 121; n += 1) status = (await post("salt", { email: `p${n}@example.com` })).status;
assert.equal(status, 429);
caller = "3.3.3.3";

// Without Brevo's key no letters (and so no new accounts); with a list of e-mails only they get one.
const bare = { ACCOUNT: namespace(mod.Account), ACCOUNT_EMAILS: "owner@example.com" };
assert.equal((await post("forgot", { email }, undefined, bare)).status, 501);
assert.equal((await post("signup", { email: "owner@example.com" }, undefined, bare)).status, 501);
const listed = { ...env, ACCOUNT: namespace(mod.Account), ACCOUNT_EMAILS: "owner@example.com" };
const before = letters.length;
assert.equal((await register(email, creds(1), listed)).status, 403);
assert.equal((await post("register", { email, code: "AAAAAAAA", ...creds(1) }, undefined, listed)).status, 403);
assert.equal(letters.length, before, "no letter to an e-mail off the list");
assert.equal((await register("Owner@example.com", creds(1), listed)).status, 200);
assert.equal((await post("register", { email: "owner@example.com", salt: "zz" }, undefined, listed)).status, 409);
assert.equal((await post("login", { email: "bad" })).status, 400);

// A session of an account the cloud lost: «gone», not «session» (the station makes it again from its copy).
const lost = { ...env, ACCOUNT: namespace(mod.Account) };
const kept = await register("kept@example.com", creds(1), lost);
assert.equal((await call("GET", "/v1/data", undefined, made.session, lost)).error, "gone");
assert.equal((await call("GET", "/v1/data", undefined, spoil(kept.session), lost)).error, "session");

// The API version: none (stations up to 2.1.42) still signs in and syncs, but makes no account without a code;
// an older one is told to update.
api = null;
assert.equal((await post("login", { email: "kept@example.com", authKey: creds(1).authKey }, undefined, lost)).status, 200);
assert.equal((await call("GET", "/v1/data", undefined, kept.session, lost)).status, 200);
assert.deepEqual(await post("register", { email: "x@example.com", ...creds(1) }, undefined, lost), {
  status: 426,
  error: "update",
  api: 2,
});
api = "0";
assert.equal((await call("GET", "/v1/data", undefined, kept.session, lost)).error, "update");
api = "abc";
assert.equal((await post("salt", { email }, undefined, lost)).status, 426);
api = "3";
assert.equal((await post("salt", { email }, undefined, lost)).status, 200, "a newer station is served");
api = "2";

// Letters: sign-ups and new passwords have their own daily shares, so a flood of sign-ups never stops a reset.
const mailEnv = { ...env, ACCOUNT: namespace(mod.Account) };
await register("owner2@example.com", creds(1), mailEnv);
let n = 1;
for (; n < 40; n += 1) {
  caller = "10.0." + Math.floor(n / 9) + "." + (n % 9);
  if ((await post("signup", { email: `spam${n}@example.com` }, undefined, mailEnv)).status === 429) break;
}
assert.equal(n, 30, "30 sign-up letters a day for all accounts");
const resetLetters = letters.length;
assert.equal((await post("forgot", { email: "owner2@example.com" }, undefined, mailEnv)).status, 200);
assert.equal(letters.length, resetLetters + 1, "a reset letter still goes out");
// Per e-mail: at most 3 sign-up letters an hour, whatever the address; register and reset tries per e-mail.
const perEmail = { ...env, ACCOUNT: namespace(mod.Account) };
const statuses = [];
for (let k = 0; k < 4; k += 1) {
  caller = "11.0.0." + k;
  statuses.push((await post("signup", { email: "one@example.com" }, undefined, perEmail)).status);
}
assert.deepEqual(statuses, [200, 200, 200, 429]);
for (let k = 0; k < 21; k += 1) {
  caller = "12.0.0." + k;
  status = (await post("register", { email: "one@example.com", code: "AAAAAAAA", ...creds(1) }, undefined, perEmail)).status;
}
assert.equal(status, 429);
for (let k = 0; k < 21; k += 1) {
  caller = "13.0.0." + k;
  status = (await post("reset", { email: "owner2@example.com", code: "AAAAAAAA", ...creds(1) }, undefined, mailEnv)).status;
}
assert.equal(status, 429);
caller = "3.3.3.3";
// The weekly check: one read with the key, nothing is sent; without a key no request at all.
const asked = [];
globalThis.fetch = async (url, init) => {
  asked.push([String(url), init.method || "GET", init.headers["api-key"]]);
  return new Response("{}", { status: 200 });
};
await mod.default.scheduled({}, env);
await mod.default.scheduled({}, bare);
assert.deepEqual(asked, [["https://api.brevo.com/v3/smtp/statistics/aggregatedReport?days=1", "GET", "k"]]);
console.log("account ok");
