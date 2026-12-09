// Cloud account protocol v1: pure request handling.
//
// Wire contract: docs/CLOUD_ACCOUNTS_PROTOCOL.md (authoritative).
// This module performs no I/O except through the injected `store` and `mailer`;
// all randomness, time and storage can be replaced in tests.
//
// Store interface (all methods async):
//   getAccountByEmail(email) -> account | null
//   createAccount({ id, email, callsign, salt, hash, iterations, createdAt }) -> boolean
//   updatePassword(accountId, { salt, hash, iterations }) -> void
//   createToken({ hash, accountId, createdAt, expiresAt }) -> void
//   getToken(hash) -> { hash, accountId, createdAt, expiresAt } | null
//   deleteToken(hash) -> void
//   deleteTokens(accountId) -> void
//   getSync(accountId) -> { rev, sync }            // sync is null before the first PUT
//   putSync(accountId, rev, sync, now) -> { ok: true, rev } | { ok: false, rev, sync }
//   getRecovery(email) -> { codeHash, expiresAt, attempts } | null
//   saveRecovery({ email, codeHash, expiresAt, createdAt }) -> void  // replaces the old code
//   incrementRecoveryAttempts(email) -> number
//   deleteRecovery(email) -> void
//   getRateCount(key, windowMs, now) -> number
//   hitRateCount(key, windowMs, now) -> number
//   clearRateCount(key) -> void

const ITERATIONS = 200_000;
const SALT_BYTES = 16;
const TOKEN_BYTES = 32;
const TOKEN_TTL_MS = 30 * 24 * 60 * 60 * 1000;
const CIPHER_LIMIT = 64 * 1024;
const CODE_TTL_MS = 15 * 60 * 1000;
const CODE_ATTEMPTS = 5;
const HOUR_MS = 60 * 60 * 1000;
const LOGIN_WINDOW_MS = 15 * 60 * 1000;
const LOGIN_FAILURE_LIMIT = 10;
const RECOVER_EMAIL_LIMIT = 3;
const RECOVER_CLIENT_LIMIT = 10;
const MIN_PASSWORD = 8;
const MAX_CALLSIGN = 40;
const EMAIL_RE = /^[^@\s]{1,64}@[^@\s]{1,253}\.[^@\s.]{2,63}$/u;
const DUMMY_SALT = '00000000000000000000000000000000';
const TOKEN_RE = /^Bearer\s+([0-9a-f]{64})$/iu;

const encoder = new TextEncoder();

function ok(status, json) {
  return { status, json };
}

function fail(status, code, extra) {
  return { status, json: extra ? { error: code, ...extra } : { error: code } };
}

function isObject(value) {
  return value !== null && typeof value === 'object' && !Array.isArray(value);
}

function normalizePath(value) {
  const path = String(value || '/').replace(/\/+$/u, '');
  return path || '/';
}

function normalizeEmail(value) {
  return String(value ?? '').trim().toLowerCase();
}

function isEmail(value) {
  return EMAIL_RE.test(value);
}

function cleanCallsign(value) {
  return String(value ?? '')
    .trim()
    .replace(/\s+/gu, ' ')
    .slice(0, MAX_CALLSIGN);
}

function headerValue(headers, name) {
  if (!headers) return '';
  if (typeof headers.get === 'function') return headers.get(name) || '';
  const value = headers[name] ?? headers[name.toLowerCase()];
  return typeof value === 'string' ? value : '';
}

function clientIp(headers) {
  const direct = headerValue(headers, 'cf-connecting-ip');
  if (direct) return direct;
  const forwarded = headerValue(headers, 'x-forwarded-for');
  if (forwarded) return forwarded.split(',')[0].trim();
  return 'unknown';
}

function defaultRandomBytes(length) {
  const bytes = new Uint8Array(length);
  crypto.getRandomValues(bytes);
  return bytes;
}

function hexFromBytes(bytes) {
  let text = '';
  for (const byte of bytes) text += byte.toString(16).padStart(2, '0');
  return text;
}

function bytesFromHex(value) {
  const source = String(value || '');
  const bytes = new Uint8Array(Math.floor(source.length / 2));
  for (let index = 0; index < bytes.length; index += 1) {
    const parsed = Number.parseInt(source.slice(index * 2, index * 2 + 2), 16);
    bytes[index] = Number.isNaN(parsed) ? 0 : parsed;
  }
  return bytes;
}

function safeEqual(left, right) {
  const a = String(left ?? '');
  const b = String(right ?? '');
  if (a.length !== b.length) return false;
  let difference = 0;
  for (let index = 0; index < a.length; index += 1) {
    difference |= a.charCodeAt(index) ^ b.charCodeAt(index);
  }
  return difference === 0;
}

async function sha256Hex(value) {
  const digest = await crypto.subtle.digest('SHA-256', encoder.encode(value));
  return hexFromBytes(new Uint8Array(digest));
}

async function pbkdf2Hex(password, saltHex, iterations) {
  const material = await crypto.subtle.importKey('raw', encoder.encode(password), 'PBKDF2', false, ['deriveBits']);
  const bits = await crypto.subtle.deriveBits(
    { name: 'PBKDF2', hash: 'SHA-256', salt: bytesFromHex(saltHex), iterations },
    material,
    256,
  );
  return hexFromBytes(new Uint8Array(bits));
}

async function hashPassword(ctx, password) {
  const salt = hexFromBytes(ctx.randomBytes(SALT_BYTES));
  const hash = await pbkdf2Hex(password, salt, ITERATIONS);
  return { salt, hash, iterations: ITERATIONS };
}

async function verifyPassword(password, account) {
  const iterations = Number(account.iterations) || ITERATIONS;
  const digest = await pbkdf2Hex(password, String(account.salt ?? ''), iterations);
  return safeEqual(digest, String(account.hash ?? ''));
}

function publicAccount(account) {
  return { email: account.email, callsign: account.callsign };
}

function sixDigitCode(randomBytes) {
  const bytes = randomBytes(4);
  const value = (((bytes[0] << 24) | (bytes[1] << 16) | (bytes[2] << 8) | bytes[3]) >>> 0) % 1_000_000;
  return String(value).padStart(6, '0');
}

async function issueToken(ctx, accountId) {
  const nowMs = ctx.clock();
  const token = hexFromBytes(ctx.randomBytes(TOKEN_BYTES));
  const hash = await sha256Hex(token);
  await ctx.store.createToken({ hash, accountId, createdAt: nowMs, expiresAt: nowMs + TOKEN_TTL_MS });
  return token;
}

async function authenticate(ctx, headers) {
  const match = TOKEN_RE.exec(headerValue(headers, 'authorization').trim());
  if (!match) return null;
  const tokenHash = await sha256Hex(match[1].toLowerCase());
  const row = await ctx.store.getToken(tokenHash);
  if (!row) return null;
  if (Number(row.expiresAt) <= ctx.clock()) {
    await ctx.store.deleteToken(tokenHash);
    return null;
  }
  return { tokenHash, accountId: row.accountId };
}

function mailConfigured(mailer) {
  return Boolean(mailer && mailer.configured === true);
}

function parseSync(value) {
  if (!isObject(value)) return { error: 'bad-request' };
  const sections = {};
  for (const name of ['servers', 'settings']) {
    const section = value[name];
    if (!isObject(section)) return { error: 'bad-request' };
    if (typeof section.cipher !== 'string' || section.cipher.length === 0) return { error: 'bad-request' };
    if (section.cipher.length > CIPHER_LIMIT) return { error: 'payload-too-large' };
    if (typeof section.at !== 'number' || !Number.isFinite(section.at)) return { error: 'bad-request' };
    sections[name] = { cipher: section.cipher, at: section.at };
  }
  return { sync: sections };
}

async function register(ctx, body) {
  if (!isObject(body)) return fail(400, 'bad-request');
  const email = normalizeEmail(body.email);
  if (!isEmail(email)) return fail(400, 'email-invalid');
  const password = body.password;
  if (typeof password !== 'string' || password.length < MIN_PASSWORD) return fail(400, 'password-short');
  const callsign = cleanCallsign(body.callsign);
  if (!callsign) return fail(400, 'callsign-invalid');
  if (await ctx.store.getAccountByEmail(email)) return fail(409, 'email-known');
  const account = { id: hexFromBytes(ctx.randomBytes(16)), email, callsign, ...(await hashPassword(ctx, password)) };
  if (!(await ctx.store.createAccount({ ...account, createdAt: ctx.clock() }))) return fail(409, 'email-known');
  const token = await issueToken(ctx, account.id);
  return ok(201, { token, account: publicAccount(account), rev: 0, sync: null });
}

async function login(ctx, body) {
  if (!isObject(body)) return fail(400, 'bad-request');
  const email = normalizeEmail(body.email);
  if (!isEmail(email)) return fail(400, 'email-invalid');
  const candidate = typeof body.password === 'string' ? body.password : '';
  const nowMs = ctx.clock();
  const rateKey = 'login:' + email;
  const failures = await ctx.store.getRateCount(rateKey, LOGIN_WINDOW_MS, nowMs);
  if (failures >= LOGIN_FAILURE_LIMIT) return fail(429, 'rate-limited');
  const account = await ctx.store.getAccountByEmail(email);
  let valid = false;
  if (account) {
    valid = await verifyPassword(candidate, account);
  } else {
    // Same cost as a real check, so an unknown e-mail cannot be detected by timing.
    await pbkdf2Hex(candidate, DUMMY_SALT, ITERATIONS);
  }
  if (!valid || !account) {
    await ctx.store.hitRateCount(rateKey, LOGIN_WINDOW_MS, nowMs);
    return fail(401, 'password-wrong');
  }
  await ctx.store.clearRateCount(rateKey);
  const state = await ctx.store.getSync(account.id);
  const token = await issueToken(ctx, account.id);
  return ok(200, { token, account: publicAccount(account), rev: state.rev, sync: state.sync });
}

async function readSync(ctx, headers) {
  const auth = await authenticate(ctx, headers);
  if (!auth) return fail(401, 'token-invalid');
  const state = await ctx.store.getSync(auth.accountId);
  return ok(200, { rev: state.rev, sync: state.sync });
}

async function writeSync(ctx, headers, body) {
  const auth = await authenticate(ctx, headers);
  if (!auth) return fail(401, 'token-invalid');
  if (!isObject(body)) return fail(400, 'bad-request');
  if (!Number.isInteger(body.rev) || body.rev < 0) return fail(400, 'bad-request');
  const parsed = parseSync(body.sync);
  if (parsed.error) return fail(400, parsed.error);
  const result = await ctx.store.putSync(auth.accountId, body.rev, parsed.sync, ctx.clock());
  if (result.ok) return ok(200, { rev: result.rev });
  return fail(409, 'rev-conflict', { rev: result.rev, sync: result.sync });
}

async function recoverRequest(ctx, headers, body) {
  if (!isObject(body)) return fail(400, 'bad-request');
  const email = normalizeEmail(body.email);
  if (!isEmail(email)) return fail(400, 'email-invalid');
  if (!mailConfigured(ctx.mailer)) return fail(503, 'not-configured');
  const nowMs = ctx.clock();
  const emailKey = 'recover:email:' + email;
  const clientKey = 'recover:client:' + clientIp(headers);
  const emailCount = await ctx.store.getRateCount(emailKey, HOUR_MS, nowMs);
  const clientCount = await ctx.store.getRateCount(clientKey, HOUR_MS, nowMs);
  if (emailCount >= RECOVER_EMAIL_LIMIT || clientCount >= RECOVER_CLIENT_LIMIT) return fail(429, 'rate-limited');
  await ctx.store.hitRateCount(emailKey, HOUR_MS, nowMs);
  await ctx.store.hitRateCount(clientKey, HOUR_MS, nowMs);
  const account = await ctx.store.getAccountByEmail(email);
  if (account) {
    const code = sixDigitCode(ctx.randomBytes);
    await ctx.store.saveRecovery({
      email,
      codeHash: await sha256Hex(code),
      expiresAt: nowMs + CODE_TTL_MS,
      createdAt: nowMs,
    });
    try {
      await ctx.mailer.send({ to: email, callsign: account.callsign, code });
    } catch {
      return fail(500, 'server-error');
    }
  }
  // The same answer for a known and an unknown account: no enumeration.
  return ok(202, { status: 'sent' });
}

async function recoverConfirm(ctx, body) {
  if (!isObject(body)) return fail(400, 'bad-request');
  const email = normalizeEmail(body.email);
  if (!isEmail(email)) return fail(400, 'email-invalid');
  const password = body.password;
  if (typeof password !== 'string' || password.length < MIN_PASSWORD) return fail(400, 'password-short');
  const code = typeof body.code === 'string' ? body.code.trim() : '';
  if (!/^\d{6}$/u.test(code)) return fail(401, 'code-invalid');
  const nowMs = ctx.clock();
  const recovery = await ctx.store.getRecovery(email);
  if (!recovery) return fail(401, 'code-invalid');
  if (Number(recovery.expiresAt) <= nowMs) {
    await ctx.store.deleteRecovery(email);
    return fail(410, 'code-expired');
  }
  if (Number(recovery.attempts) >= CODE_ATTEMPTS) return fail(429, 'rate-limited');
  if (!safeEqual(await sha256Hex(code), recovery.codeHash)) {
    await ctx.store.incrementRecoveryAttempts(email);
    return fail(401, 'code-invalid');
  }
  const account = await ctx.store.getAccountByEmail(email);
  if (!account) {
    await ctx.store.deleteRecovery(email);
    return fail(401, 'code-invalid');
  }
  await ctx.store.updatePassword(account.id, await hashPassword(ctx, password));
  await ctx.store.deleteRecovery(email);
  await ctx.store.deleteTokens(account.id);
  return ok(200, { status: 'reset' });
}

async function logout(ctx, headers) {
  const auth = await authenticate(ctx, headers);
  if (!auth) return fail(401, 'token-invalid');
  await ctx.store.deleteToken(auth.tokenHash);
  return ok(200, { status: 'ok' });
}

export function createApp({ store, mailer = null, now = Date.now, randomBytes = defaultRandomBytes } = {}) {
  if (!store) throw new Error('accounts: missing store');
  const clock = () => {
    const value = typeof now === 'function' ? now() : now;
    return Number.isFinite(value) ? Number(value) : Date.now();
  };
  const ctx = { store, mailer, clock, randomBytes };
  return {
    async handle({ method = 'GET', path = '/', headers = {}, body = null } = {}) {
      const verb = String(method).toUpperCase();
      const route = normalizePath(path);
      try {
        if (verb === 'GET' && route === '/healthz') return ok(200, { status: 'ok' });
        if (verb === 'POST' && route === '/v1/register') return await register(ctx, body);
        if (verb === 'POST' && route === '/v1/login') return await login(ctx, body);
        if (verb === 'GET' && route === '/v1/sync') return await readSync(ctx, headers);
        if (verb === 'PUT' && route === '/v1/sync') return await writeSync(ctx, headers, body);
        if (verb === 'POST' && route === '/v1/recover/request') return await recoverRequest(ctx, headers, body);
        if (verb === 'POST' && route === '/v1/recover/confirm') return await recoverConfirm(ctx, body);
        if (verb === 'POST' && route === '/v1/logout') return await logout(ctx, headers);
        return fail(404, 'not-found');
      } catch {
        // Never leak internals; the protocol has one generic failure code.
        return fail(500, 'server-error');
      }
    },
  };
}
