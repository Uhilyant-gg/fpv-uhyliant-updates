// Who may make a cloud account (account.js allowed, owner 2026-12-22): ACCOUNT_EMAILS, DEVELOPER_EMAILS and a live group
// invitation code. Without Cloudflare (python tools/test_meet_worker.py and CI run this when Node is there).
import assert from "node:assert/strict";
import { loadWorker, namespace } from "./load_worker.mjs";

const mod = await loadWorker();
const letters = [];
globalThis.fetch = async (_url, init) => {
  letters.push(JSON.parse(init.body));
  return new Response("{}", { status: 201 });
};

const env = {
  ACCOUNT: namespace(mod.Account),
  GROUPS: namespace(mod.Groups),
  BREVO_API_KEY: "k",
  MAIL_FROM: "from@example.com",
  ACCOUNT_EMAILS: "listed@example.com",
  DEVELOPER_EMAILS: "Dev@Example.com",
};
let caller = 1;
async function call(method, path, body, token, api = "3") {
  const headers = { "cf-connecting-ip": "10.0.0." + caller, ...(api ? { "x-uh-api": api } : {}), "x-uh-station": "0000000000." + "x".repeat(24), ...(token ? { authorization: "Bearer " + token } : {}) };
  const response = await mod.default.fetch(
    new Request("https://m" + path, { method, headers, body: body === undefined ? undefined : JSON.stringify(body) }),
    env,
  );
  return { status: response.status, ...(await response.json()) };
}
const post = (path, body, token, api) => call("POST", path, body, token, api);
const lastCode = () => letters.at(-1).textContent.match(/: ([2-9A-Z]{8})\n/)[1];
let n = 0;
// signup (a letter) + register; → {signup, register} statuses (and the session when made).
async function make(email, invite, registerInvite = invite) {
  n += 1;
  caller += 1;
  const extra = invite === undefined ? {} : { invite };
  const signup = await post("/v1/account/signup", { email, ...extra });
  if (signup.status !== 200) return { signup: signup.status, error: signup.error };
  const again = registerInvite == null ? {} : { invite: registerInvite };
  const salt = (n % 10).toString().repeat(32);
  const made = await post("/v1/account/register", { email, code: lastCode(), salt, authKey: "a".repeat(64), ...again });
  return { signup: 200, register: made.status, error: made.error, session: made.session };
}

// The developer's own e-mail (any case) needs no list entry; a listed one as before.
assert.equal((await make("dev@example.com")).register, 200);
assert.equal((await make("listed@example.com")).register, 200);

// A stranger without a code: refused exactly as before («closed»), no letter.
const before = letters.length;
let made = await make("stranger@example.com");
assert.deepEqual([made.signup, made.error], [403, "closed"]);
assert.equal(letters.length, before);

// The developer makes a group; its invitation code lets a pilot in (the letter's code is still needed).
const dev = (await post("/v1/account/login", { email: "dev@example.com", authKey: "a".repeat(64) })).session;
const group = await post("/v1/group/create", { name: "Альфа", callsign: "Сокіл" }, dev);
made = await make("pilot@example.com", group.code.toLowerCase());
assert.equal(made.register, 200);
// …and the same code then files the join request; approval stays the owner's.
const asked = await post("/v1/group/join", { code: group.code, callsign: "Грім" }, made.session);
assert.equal(asked.state, "pending");

// A wrong letter code with a live invitation is still refused by the letter's code.
caller += 1;
await post("/v1/account/signup", { email: "typo@example.com", invite: group.code });
const wrong = await post("/v1/account/register", { email: "typo@example.com", code: "AAAAAAAA", salt: "1".repeat(32), authKey: "a".repeat(64), invite: group.code });
assert.equal(wrong.status, 403);
assert.equal(wrong.error, "code");

// The code must come with the registration too.
made = await make("half@example.com", group.code, null);
assert.deepEqual([made.signup, made.register, made.error], [200, 403, "closed"]);

// A guessed code is refused like no code at all (the same «closed»).
made = await make("guess@example.com", "UH-2222-3333-4444");
assert.deepEqual([made.signup, made.error], [403, "closed"]);
made = await make("guess2@example.com", "nonsense");
assert.deepEqual([made.signup, made.error], [403, "closed"]);

// Guessing from one address stops within the hour (its signup limit, and 20 code tries an hour).
caller += 1;
let last;
for (let i = 0; i < 21; i += 1) last = await post("/v1/account/signup", { email: "g" + i + "@example.com", invite: "UH-2222-3333-" + "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"[i] + "222" });
assert.equal(last.status, 429, "the address's own limits stop the guessing");
const stillGood = await post("/v1/account/signup", { email: "late@example.com", invite: group.code });
assert.equal(stillGood.status, 429, "the same address may not try a real code then either");

// Used up: after 20 registrations by one code it lets nobody new in.
const stored = env.GROUPS.get("g:" + group.id);
const record = await stored.ctx.storage.get("g");
await stored.ctx.storage.put("g", { ...record, codeUses: 20 });
made = await make("late2@example.com", group.code);
assert.deepEqual([made.signup, made.error], [403, "closed"]);

// Expired: a code older than 14 days lets nobody new in; a new code does.
await stored.ctx.storage.put("g", { ...record, codeUses: 0, codeAt: Math.floor(Date.now() / 1000) - 15 * 24 * 3600 });
made = await make("old@example.com", group.code);
assert.deepEqual([made.signup, made.error], [403, "closed"]);
const fresh = await post(`/v1/group/${group.id}/code`, {}, dev);
assert.equal((await make("new@example.com", fresh.code)).register, 200);
assert.equal((await stored.ctx.storage.get("g")).codeUses, 1, "one registration counted");

// The station before (API 2, no «invite»): exactly as before — a listed e-mail works, others are «closed».
caller += 1;
assert.equal((await post("/v1/account/signup", { email: "other@example.com" }, undefined, "2")).error, "closed");

// An empty ACCOUNT_EMAILS keeps its meaning: anyone may register.
env.ACCOUNT_EMAILS = "";
assert.equal((await make("anyone@example.com")).register, 200);

console.log("invite worker: ok");
