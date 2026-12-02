// Node test suite for the cloud account protocol (no network, no dependencies).
// Run from the repository root: node --test cloud/test/

import test from 'node:test';
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';

import { createApp } from '../accounts.mjs';
import worker from '../worker.mjs';

const EMAIL = 'pilot@example.com';
const PASSWORD = 'correct horse battery';
const CALLSIGN = 'Лис';
const SYNC = {
  servers: { cipher: 'c2VydmVycw==', at: 1764500000 },
  settings: { cipher: 'c2V0dGluZ3M=', at: 1764500000 },
};

function makeClock(start = 1_764_000_000_000) {
  let value = start;
  return {
    now: () => value,
    advance(ms) {
      value += ms;
    },
  };
}

function createFakeMailer({ configured = true } = {}) {
  const messages = [];
  return {
    configured,
    messages,
    async send(message) {
      messages.push(message);
    },
  };
}

function createFakeStore() {
  const accounts = new Map();
  const tokens = new Map();
  const syncs = new Map();
  const recoveries = new Map();
  const rates = new Map();
  return {
    accounts,
    tokens,
    syncs,
    recoveries,
    rates,
    async getAccountByEmail(email) {
      return accounts.get(email) || null;
    },
    async createAccount(account) {
      if (accounts.has(account.email)) return false;
      accounts.set(account.email, { ...account });
      return true;
    },
    async updatePassword(accountId, password) {
      for (const account of accounts.values()) {
        if (account.id === accountId) Object.assign(account, password);
      }
    },
    async createToken(token) {
      tokens.set(token.hash, { ...token });
    },
    async getToken(hash) {
      return tokens.get(hash) || null;
    },
    async deleteToken(hash) {
      tokens.delete(hash);
    },
    async deleteTokens(accountId) {
      for (const [hash, token] of tokens) {
        if (token.accountId === accountId) tokens.delete(hash);
      }
    },
    async getSync(accountId) {
      const state = syncs.get(accountId);
      return state ? { rev: state.rev, sync: state.sync } : { rev: 0, sync: null };
    },
    async putSync(accountId, expectedRev, sync, now) {
      const state = syncs.get(accountId) || { rev: 0, sync: null, updatedAt: now };
      if (state.rev !== expectedRev) return { ok: false, rev: state.rev, sync: state.sync };
      const next = { rev: state.rev + 1, sync, updatedAt: now };
      syncs.set(accountId, next);
      return { ok: true, rev: next.rev };
    },
    async getRecovery(email) {
      const found = recoveries.get(email);
      return found ? { ...found } : null;
    },
    async saveRecovery(record) {
      recoveries.set(record.email, {
        codeHash: record.codeHash,
        expiresAt: record.expiresAt,
        attempts: 0,
      });
    },
    async incrementRecoveryAttempts(email) {
      const found = recoveries.get(email);
      if (!found) return 0;
      found.attempts += 1;
      return found.attempts;
    },
    async deleteRecovery(email) {
      recoveries.delete(email);
    },
    async getRateCount(key, windowMs, now) {
      const found = rates.get(key);
      if (!found || found.windowStart <= now - windowMs) return 0;
      return found.count;
    },
    async hitRateCount(key, windowMs, now) {
      const found = rates.get(key);
      if (!found || found.windowStart <= now - windowMs) {
        rates.set(key, { windowStart: now, count: 1 });
        return 1;
      }
      found.count += 1;
      return found.count;
    },
    async clearRateCount(key) {
      rates.delete(key);
    },
  };
}

function setup({ mailer = createFakeMailer() } = {}) {
  const store = createFakeStore();
  const clock = makeClock();
  const app = createApp({
    store,
    mailer,
    now: clock.now,
    randomBytes: (size) => crypto.getRandomValues(new Uint8Array(size)),
  });
  const call = (method, path, { token, body, headers = {} } = {}) => {
    const merged = { ...headers };
    if (token) merged.authorization = 'Bearer ' + token;
    return app.handle({ method, path, headers: merged, body });
  };
  return { store, mailer, clock, app, call };
}

function register(call, overrides = {}) {
  return call('POST', '/v1/register', {
    body: { email: EMAIL, password: PASSWORD, callsign: CALLSIGN, ...overrides },
  });
}

test('healthz reports ok', async () => {
  const { call } = setup();
  const response = await call('GET', '/healthz');
  assert.equal(response.status, 200);
  assert.deepEqual(response.json, { status: 'ok' });
});

test('register creates an account and returns 201 with a token', async () => {
  const { store, call } = setup();
  const response = await register(call);
  assert.equal(response.status, 201);
  assert.match(response.json.token, /^[0-9a-f]{64}$/);
  assert.deepEqual(response.json.account, { email: EMAIL, callsign: CALLSIGN });
  assert.equal(response.json.rev, 0);
  assert.equal(response.json.sync, null);

  const account = store.accounts.get(EMAIL);
  assert.ok(account);
  assert.match(account.salt, /^[0-9a-f]{32}$/);
  assert.match(account.hash, /^[0-9a-f]{64}$/);
  assert.equal(account.iterations, 200000);
  assert.notEqual(account.hash, PASSWORD);
  assert.equal(account.password, undefined);
});

test('the password is stored only as a PBKDF2 hash and never echoed', async () => {
  const { store, call } = setup();
  const response = await register(call);
  const account = store.accounts.get(EMAIL);
  assert.match(account.hash, /^[0-9a-f]{64}$/);
  assert.notEqual(account.hash, createHash('sha256').update(PASSWORD).digest('hex'));
  assert.equal(JSON.stringify(response.json).includes(PASSWORD), false);

  const login = await call('POST', '/v1/login', { body: { email: EMAIL, password: PASSWORD } });
  assert.equal(login.status, 200);
  assert.equal(JSON.stringify(login.json).includes(PASSWORD), false);
});

test('the token is stored only as its SHA-256 hash', async () => {
  const { store, call } = setup();
  const response = await register(call);
  const token = response.json.token;
  const digest = createHash('sha256').update(token).digest('hex');
  assert.ok(store.tokens.has(digest));
  assert.equal(store.tokens.has(token), false);
  assert.equal(JSON.stringify(response.json).includes(digest), false);
});

test('a duplicate e-mail is rejected with 409 email-known', async () => {
  const { call } = setup();
  assert.equal((await register(call)).status, 201);
  const again = await register(call);
  assert.equal(again.status, 409);
  assert.deepEqual(again.json, { error: 'email-known' });
});

test('invalid registration fields use the contract codes', async () => {
  const { call } = setup();
  assert.deepEqual((await register(call, { email: 'nope' })).json, { error: 'email-invalid' });
  assert.deepEqual((await register(call, { password: 'short' })).json, { error: 'password-short' });
  assert.deepEqual((await register(call, { callsign: '   ' })).json, { error: 'callsign-invalid' });
});

test('login returns a token and the current sync state', async () => {
  const { call } = setup();
  await register(call);
  const response = await call('POST', '/v1/login', { body: { email: EMAIL, password: PASSWORD } });
  assert.equal(response.status, 200);
  assert.match(response.json.token, /^[0-9a-f]{64}$/);
  assert.deepEqual(response.json.account, { email: EMAIL, callsign: CALLSIGN });
  assert.equal(response.json.rev, 0);
  assert.equal(response.json.sync, null);
});

test('wrong password and unknown e-mail both return 401 password-wrong', async () => {
  const { call } = setup();
  await register(call);
  const wrong = await call('POST', '/v1/login', { body: { email: EMAIL, password: 'not-the-password' } });
  assert.equal(wrong.status, 401);
  assert.deepEqual(wrong.json, { error: 'password-wrong' });

  const unknown = await call('POST', '/v1/login', {
    body: { email: 'nobody@example.com', password: 'not-the-password' },
  });
  assert.equal(unknown.status, 401);
  assert.deepEqual(unknown.json, { error: 'password-wrong' });
});

test('sync requires a valid token', async () => {
  const { call } = setup();
  const missing = await call('GET', '/v1/sync');
  assert.equal(missing.status, 401);
  assert.deepEqual(missing.json, { error: 'token-invalid' });

  assert.equal((await call('GET', '/v1/sync', { token: 'a'.repeat(64) })).status, 401);
  assert.equal((await call('PUT', '/v1/sync', { token: 'a'.repeat(64), body: { rev: 0, sync: SYNC } })).status, 401);
  assert.equal((await call('POST', '/v1/logout')).status, 401);
});

test('a successful sync PUT bumps the revision', async () => {
  const { call } = setup();
  const token = (await register(call)).json.token;
  const put = await call('PUT', '/v1/sync', { token, body: { rev: 0, sync: SYNC } });
  assert.equal(put.status, 200);
  assert.deepEqual(put.json, { rev: 1 });

  const get = await call('GET', '/v1/sync', { token });
  assert.equal(get.status, 200);
  assert.deepEqual(get.json, { rev: 1, sync: SYNC });
});

test('a stale sync PUT returns 409 with the current revision and sync', async () => {
  const { call } = setup();
  const token = (await register(call)).json.token;
  await call('PUT', '/v1/sync', { token, body: { rev: 0, sync: SYNC } });
  const newer = {
    servers: { cipher: 'bmV3ZXI=', at: 1764600000 },
    settings: { cipher: 'bmV3ZXI=', at: 1764600000 },
  };
  const conflict = await call('PUT', '/v1/sync', { token, body: { rev: 0, sync: newer } });
  assert.equal(conflict.status, 409);
  assert.equal(conflict.json.error, 'rev-conflict');
  assert.equal(conflict.json.rev, 1);
  assert.deepEqual(conflict.json.sync, SYNC);
});

test('an oversized cipher is rejected with 400 payload-too-large', async () => {
  const { call } = setup();
  const token = (await register(call)).json.token;
  const response = await call('PUT', '/v1/sync', {
    token,
    body: {
      rev: 0,
      sync: {
        servers: { cipher: 'a'.repeat(64 * 1024 + 1), at: 1764500000 },
        settings: SYNC.settings,
      },
    },
  });
  assert.equal(response.status, 400);
  assert.deepEqual(response.json, { error: 'payload-too-large' });
});

test('a token stops working after its 30-day lifetime', async () => {
  const { call, clock } = setup();
  const token = (await register(call)).json.token;
  clock.advance(30 * 24 * 60 * 60 * 1000 + 1);
  assert.equal((await call('GET', '/v1/sync', { token })).status, 401);
});

test('a recovery request is always 202 and mails exactly one code for a known account', async () => {
  const { mailer, call } = setup();
  await register(call);

  const known = await call('POST', '/v1/recover/request', {
    body: { email: EMAIL },
    headers: { 'cf-connecting-ip': '198.51.100.1' },
  });
  assert.equal(known.status, 202);
  assert.deepEqual(known.json, { status: 'sent' });
  assert.equal(mailer.messages.length, 1);
  assert.equal(mailer.messages[0].to, EMAIL);
  assert.match(mailer.messages[0].code, /^\d{6}$/);

  const unknown = await call('POST', '/v1/recover/request', {
    body: { email: 'nobody@example.com' },
    headers: { 'cf-connecting-ip': '198.51.100.2' },
  });
  assert.equal(unknown.status, 202);
  assert.deepEqual(unknown.json, { status: 'sent' });
  assert.equal(mailer.messages.length, 1);
});

test('a recovery request without mail credentials returns 503 not-configured', async () => {
  const mailer = createFakeMailer({ configured: false });
  const { call } = setup({ mailer });
  await register(call);
  const response = await call('POST', '/v1/recover/request', { body: { email: EMAIL } });
  assert.equal(response.status, 503);
  assert.deepEqual(response.json, { error: 'not-configured' });
  assert.equal(mailer.messages.length, 0);
});

test('recovery requests are limited to three per e-mail per hour', async () => {
  const { call } = setup();
  await register(call);
  const headers = { 'cf-connecting-ip': '198.51.100.9' };
  for (let attempt = 0; attempt < 3; attempt += 1) {
    const response = await call('POST', '/v1/recover/request', { body: { email: EMAIL }, headers });
    assert.equal(response.status, 202);
  }
  const limited = await call('POST', '/v1/recover/request', { body: { email: EMAIL }, headers });
  assert.equal(limited.status, 429);
  assert.deepEqual(limited.json, { error: 'rate-limited' });
});

test('a wrong code is 401 and the correct one resets the password', async () => {
  const { mailer, call } = setup();
  const token = (await register(call)).json.token;
  await call('POST', '/v1/recover/request', { body: { email: EMAIL } });
  const code = mailer.messages[0].code;
  const wrongCode = code === '000000' ? '111111' : '000000';

  const wrong = await call('POST', '/v1/recover/confirm', {
    body: { email: EMAIL, code: wrongCode, password: 'brand new password' },
  });
  assert.equal(wrong.status, 401);
  assert.deepEqual(wrong.json, { error: 'code-invalid' });

  const confirm = await call('POST', '/v1/recover/confirm', {
    body: { email: EMAIL, code, password: 'brand new password' },
  });
  assert.equal(confirm.status, 200);
  assert.deepEqual(confirm.json, { status: 'reset' });

  assert.equal((await call('GET', '/v1/sync', { token })).status, 401);
  const newLogin = await call('POST', '/v1/login', { body: { email: EMAIL, password: 'brand new password' } });
  assert.equal(newLogin.status, 200);
  const oldLogin = await call('POST', '/v1/login', { body: { email: EMAIL, password: PASSWORD } });
  assert.equal(oldLogin.status, 401);
});

test('an expired recovery code returns 410 code-expired', async () => {
  const { mailer, clock, call } = setup();
  await register(call);
  await call('POST', '/v1/recover/request', { body: { email: EMAIL } });
  const code = mailer.messages[0].code;
  clock.advance(15 * 60 * 1000 + 1);
  const response = await call('POST', '/v1/recover/confirm', {
    body: { email: EMAIL, code, password: 'brand new password' },
  });
  assert.equal(response.status, 410);
  assert.deepEqual(response.json, { error: 'code-expired' });
});

test('five wrong codes exhaust the recovery code', async () => {
  const { mailer, call } = setup();
  await register(call);
  await call('POST', '/v1/recover/request', { body: { email: EMAIL } });
  const code = mailer.messages[0].code;
  const wrongCode = code === '999999' ? '111111' : '999999';
  for (let attempt = 0; attempt < 5; attempt += 1) {
    const response = await call('POST', '/v1/recover/confirm', {
      body: { email: EMAIL, code: wrongCode, password: 'brand new password' },
    });
    assert.equal(response.status, 401);
    assert.deepEqual(response.json, { error: 'code-invalid' });
  }
  const exhausted = await call('POST', '/v1/recover/confirm', {
    body: { email: EMAIL, code, password: 'brand new password' },
  });
  assert.equal(exhausted.status, 429);
  assert.deepEqual(exhausted.json, { error: 'rate-limited' });
});

test('logout revokes the token', async () => {
  const { call } = setup();
  const token = (await register(call)).json.token;
  const response = await call('POST', '/v1/logout', { token });
  assert.equal(response.status, 200);
  assert.deepEqual(response.json, { status: 'ok' });
  assert.equal((await call('GET', '/v1/sync', { token })).status, 401);
});

test('ten failed logins per e-mail rate-limit the next attempt', async () => {
  const { call } = setup();
  await register(call);
  for (let attempt = 0; attempt < 10; attempt += 1) {
    const response = await call('POST', '/v1/login', { body: { email: EMAIL, password: 'wrong password' } });
    assert.equal(response.status, 401);
  }
  const limited = await call('POST', '/v1/login', { body: { email: EMAIL, password: PASSWORD } });
  assert.equal(limited.status, 429);
  assert.deepEqual(limited.json, { error: 'rate-limited' });
});

test('unknown paths and malformed bodies use the contract error codes', async () => {
  const { call } = setup();
  const missing = await call('GET', '/v1/nope');
  assert.equal(missing.status, 404);
  assert.deepEqual(missing.json, { error: 'not-found' });

  const bodyless = await call('POST', '/v1/register');
  assert.equal(bodyless.status, 400);
  assert.deepEqual(bodyless.json, { error: 'bad-request' });
});

test('the worker rejects malformed JSON and oversized bodies', async () => {
  const env = { DB: {} };
  const malformed = await worker.fetch(
    new Request('https://cloud.test/v1/register', {
      method: 'POST',
      body: '{not json',
      headers: { 'content-type': 'application/json' },
    }),
    env,
    {},
  );
  assert.equal(malformed.status, 400);
  assert.deepEqual(await malformed.json(), { error: 'bad-request' });

  const oversized = await worker.fetch(
    new Request('https://cloud.test/v1/register', { method: 'POST', body: 'x'.repeat(128 * 1024 + 1) }),
    env,
    {},
  );
  assert.equal(oversized.status, 413);
  assert.deepEqual(await oversized.json(), { error: 'payload-too-large' });

  const health = await worker.fetch(new Request('https://cloud.test/healthz'), env, {});
  assert.equal(health.status, 200);
  assert.deepEqual(await health.json(), { status: 'ok' });
});
