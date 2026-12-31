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
let api = "3";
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
const changed = await post("password", { ...creds(3), current: creds(1).authKey }, login.session);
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

// The API version: the one before (stations 2.1.43…2.1.48 say 2) is served; an older one is told to update.
api = "2";
assert.equal((await post("login", { email: "kept@example.com", authKey: creds(1).authKey }, undefined, lost)).status, 200);
assert.equal((await call("GET", "/v1/data", undefined, kept.session, lost)).status, 200);
api = null;
assert.deepEqual(await call("GET", "/v1/data", undefined, kept.session, lost), { status: 426, error: "update", api: 3 });
api = "0";
assert.equal((await call("GET", "/v1/data", undefined, kept.session, lost)).error, "update");
api = "abc";
assert.equal((await post("salt", { email }, undefined, lost)).status, 426);
api = "4";
assert.equal((await post("salt", { email }, undefined, lost)).status, 200, "a newer station is served");
api = "3";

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
// Limits belong to the network that asks: one network gets 3 letters an hour for an e-mail and a few code tries, and the
// account's owner in another network still gets his letter and sets his password.
const net = { ...env, ACCOUNT: namespace(mod.Account) };
await register("owner3@example.com", creds(1), net);
caller = "20.0.0.1";
let count = letters.length;
for (let k = 0; k < 6; k += 1) await post("forgot", { email: "owner3@example.com" }, undefined, net);
assert.equal(letters.length, count + 3, "three letters an hour for one network");
caller = "20.0.0.2";
await post("forgot", { email: "owner3@example.com" }, undefined, net);
assert.equal(letters.length, count + 4, "another network has its own three");
const good = codeInMail();
caller = "20.0.0.1";
for (let k = 0; k < 25; k += 1)
  status = (await post("reset", { email: "owner3@example.com", code: "AAAAAAAA", ...creds(6) }, undefined, net)).status;
assert.equal(status, 429);
assert.equal((await post("reset", { email: "owner3@example.com", code: good, ...creds(6) }, undefined, net)).status, 429);
caller = "20.0.0.2";
assert.equal((await post("reset", { email: "owner3@example.com", code: good, ...creds(6) }, undefined, net)).status, 200);
// Registering too.
caller = "20.0.0.3";
await post("signup", { email: "one@example.com" }, undefined, net);
const first3 = codeInMail();
caller = "20.0.0.4";
for (let k = 0; k < 21; k += 1)
  status = (await post("register", { email: "one@example.com", code: "AAAAAAAA", ...creds(1) }, undefined, net)).status;
assert.equal(status, 429);
caller = "20.0.0.3";
assert.equal((await post("register", { email: "one@example.com", code: first3, ...creds(1) }, undefined, net)).status, 200);

// A request for an e-mail without an account takes nothing from the letters all accounts share.
const share = { ...env, ACCOUNT: namespace(mod.Account) };
await register("owner4@example.com", creds(1), share);
for (let k = 0; k < 75; k += 1) {
  caller = "21.0." + Math.floor(k / 9) + "." + (k % 9);
  assert.equal((await post("forgot", { email: `none${k}@example.com` }, undefined, share)).status, 200);
}
count = letters.length;
caller = "21.1.0.1";
assert.equal((await post("forgot", { email: "owner4@example.com" }, undefined, share)).status, 200);
assert.equal(letters.length, count + 1, "the owner still gets his letter");

// Many wrong passwords from many networks slow the sign-in down, never close it.
for (let k = 0; k < 11; k += 1) {
  caller = "22.0.0." + k;
  for (let m = 0; m < 29; m += 1) await post("login", { email: "owner4@example.com", authKey: "f".repeat(64) }, undefined, share);
}
caller = "22.0.1.1";
assert.equal((await post("login", { email: "owner4@example.com", authKey: creds(1).authKey }, undefined, share)).status, 200);
for (let m = 0; m < 6; m += 1) status = (await post("login", { email: "owner4@example.com", authKey: "f".repeat(64) }, undefined, share)).status;
assert.equal(status, 429, "a network gets fewer tries then");

// An IPv6 network (/64) is one network, however many addresses it has.
for (let k = 0; k < 121; k += 1) {
  caller = "2001:db8:1:2::" + (k + 1).toString(16);
  status = (await post("salt", { email: `v6${k}@example.com` })).status;
}
assert.equal(status, 429);
caller = "2001:db8:1:3::1";
assert.equal((await post("salt", { email: "v6@example.com" })).status, 200, "the next network is another one");

// A new password needs the current one from every station, whatever its API.
const own = { ...env, ACCOUNT: namespace(mod.Account), GROUPS: namespace(mod.Groups) };
caller = "23.0.0.1";
let mine = (await register("owner5@example.com", creds(1), own)).session;
assert.deepEqual(await post("password", creds(2), mine, own), { status: 403, error: "current" });
assert.deepEqual(await post("password", { ...creds(2), current: creds(3).authKey }, mine, own), { status: 403, error: "auth" });
count = letters.length;
let next = await post("password", { ...creds(2), current: creds(1).authKey }, mine, own);
assert.equal(next.status, 200);
assert.equal(letters.length, count, "the owner's own change needs no letter");
for (const [version, refusal] of [
  ["2", { status: 426, error: "update", api: 3 }], // the words a station of the API before has for it
  ["3", { status: 403, error: "current" }],
  ["4", { status: 403, error: "current" }],
]) {
  api = version;
  for (const body of [creds(3), { ...creds(3), keep: "" }])
    assert.deepEqual(await post("password", body, next.session, own), refusal, "API " + version);
  for (const current of [null, "", creds(3).authKey])
    assert.equal((await post("password", { ...creds(3), current }, next.session, own)).error, "auth", "API " + version);
  assert.equal((await call("GET", "/v1/data", undefined, next.session, own)).status, 200, "the session goes on");
  clock += 3601 * 1000; // wrong ones are counted by the hour
}
assert.deepEqual(await post("password", creds(3), spoil(next.session), own), { status: 401, error: "session" });
// Nothing changed by a refusal: the same password signs in, and with it a new one is set, from either API.
api = "3";
assert.equal((await post("login", { email: "owner5@example.com", authKey: creds(3).authKey }, undefined, own)).status, 403);
assert.equal((await post("login", { email: "owner5@example.com", authKey: creds(2).authKey }, undefined, own)).status, 200);
api = "2";
next = await post("password", { ...creds(4), current: creds(2).authKey }, next.session, own);
assert.equal(next.status, 200);
api = "3";
next = await post("password", { ...creds(3), current: creds(4).authKey }, next.session, own);
assert.equal(next.status, 200);
// Ten wrong ones an hour for each session: a stolen PC that used up its own does not stop the owner's «Вийти на всіх
// інших ПК», and signing in anew without the password is not possible, so it gets no more tries.
const stolen = next.session;
next = await post("login", { email: "owner5@example.com", authKey: creds(3).authKey }, undefined, own);
for (let n = 0; n < 10; n += 1) assert.equal((await post("password", { ...creds(4), current: creds(9).authKey }, stolen, own)).error, "auth");
for (const guess of [creds(9), creds(3)])
  assert.equal((await post("password", { ...creds(4), current: guess.authKey }, stolen, own)).error, "too many", "the right one neither");
assert.equal((await post("password", { ...creds(4), current: creds(9).authKey }, next.session, own)).error, "auth");
next = await post("password", { ...creds(4), current: creds(3).authKey }, next.session, own);
assert.equal(next.status, 200, "the owner's own tries are there");
assert.equal((await post("password", { ...creds(3), current: creds(4).authKey }, stolen, own)).error, "session", "and the stolen PC is out");
next = await post("password", { ...creds(3), current: creds(4).authKey }, next.session, own);
// A record that still carries the mark of a change made before this rule: not deleted for a day.
const marked = own.ACCOUNT.get(next.session.split(".")[0]).ctx.storage;
await marked.put("a", { ...(await marked.get("a")), unproven: Math.floor(clock / 1000) });
assert.deepEqual(await post("delete", { authKey: creds(3).authKey }, next.session, own), { status: 403, error: "recent" });
clock += 25 * 3600 * 1000;
// Deleting the account is told by a letter.
assert.equal((await post("delete", { authKey: creds(3).authKey }, next.session, own)).status, 200);
assert.match(letters.at(-1).subject, /видалено/);
assert.equal(letters.at(-1).to[0].email, "owner5@example.com");
// Wrong current passwords are counted.
mine = (await register("owner5@example.com", creds(1), own)).session;
for (let k = 0; k < 11; k += 1) status = (await post("password", { ...creds(2), current: creds(3).authKey }, mine, own)).status;
assert.equal(status, 429);

// Two requests at once: a push that overlaps a new password never brings the old record back.
const both = { ...env, ACCOUNT: namespace(mod.Account) };
mine = (await register("owner6@example.com", creds(1), both)).session;
for (let k = 1; k <= 8; k += 1) {
  const old = mine;
  const base = (await call("GET", "/v1/data", undefined, mine, both)).version;
  const [put, set] = await Promise.all([
    call("PUT", "/v1/data", { base, data: { k } }, old, both),
    post("password", { ...creds((k % 2) + 1), current: creds(((k + 1) % 2) + 1).authKey }, old, both),
  ]);
  assert.equal(set.status, 200);
  assert.equal((await call("GET", "/v1/data", undefined, old, both)).status, 401, "the old session stays ended");
  const now = await call("GET", "/v1/data", undefined, set.session, both);
  assert.equal(now.status, 200);
  if (put.status === 200) assert.deepEqual([now.version, now.data], [put.version, { k }]);
  mine = set.session;
}
// A body over the limit is refused by its stated length and while it is read.
const huge = "x".repeat(2 * 1024 * 1024);
assert.equal((await post("salt", { email, huge })).status, 400);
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
