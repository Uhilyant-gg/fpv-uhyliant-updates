// D1-backed store for the cloud account protocol v1.
// One instance per request; all state lives in the DB binding (env.DB).
// Schema: cloud/schema.sql.

export function createStore(db) {
  if (!db) throw new Error('d1_store: missing DB binding');

  async function row(sql, ...params) {
    return (await db.prepare(sql).bind(...params).first()) || null;
  }

  async function run(sql, ...params) {
    return db.prepare(sql).bind(...params).run();
  }

  function changed(result) {
    return Number(result?.meta?.changes || 0);
  }

  async function getAccountByEmail(email) {
    const found = await row(
      `SELECT id, email, callsign, salt, hash, iterations
         FROM accounts WHERE email = ?`,
      email,
    );
    if (!found) return null;
    return {
      id: found.id,
      email: found.email,
      callsign: found.callsign,
      salt: found.salt,
      hash: found.hash,
      iterations: Number(found.iterations),
    };
  }

  async function createAccount({ id, email, callsign, salt, hash, iterations, createdAt }) {
    const result = await run(
      `INSERT INTO accounts (id, email, callsign, salt, hash, iterations, created_at)
       VALUES (?, ?, ?, ?, ?, ?, ?)
       ON CONFLICT(email) DO NOTHING`,
      id,
      email,
      callsign,
      salt,
      hash,
      iterations,
      createdAt,
    );
    return changed(result) > 0;
  }

  async function updatePassword(accountId, { salt, hash, iterations }) {
    await run(`UPDATE accounts SET salt = ?, hash = ?, iterations = ? WHERE id = ?`, salt, hash, iterations, accountId);
  }

  async function createToken({ hash, accountId, createdAt, expiresAt }) {
    await run(
      `INSERT INTO tokens (hash, account_id, created_at, expires_at) VALUES (?, ?, ?, ?)`,
      hash,
      accountId,
      createdAt,
      expiresAt,
    );
  }

  async function getToken(hash) {
    const found = await row(
      `SELECT hash, account_id, created_at, expires_at FROM tokens WHERE hash = ?`,
      hash,
    );
    if (!found) return null;
    return {
      hash: found.hash,
      accountId: found.account_id,
      createdAt: Number(found.created_at),
      expiresAt: Number(found.expires_at),
    };
  }

  async function deleteToken(hash) {
    await run(`DELETE FROM tokens WHERE hash = ?`, hash);
  }

  async function deleteTokens(accountId) {
    await run(`DELETE FROM tokens WHERE account_id = ?`, accountId);
  }

  async function getSync(accountId) {
    const found = await row(
      `SELECT rev, servers_cipher, servers_at, settings_cipher, settings_at
         FROM sync_state WHERE account_id = ?`,
      accountId,
    );
    if (!found) return { rev: 0, sync: null };
    const empty = found.servers_cipher === null && found.settings_cipher === null;
    return {
      rev: Number(found.rev),
      sync: empty
        ? null
        : {
            servers: { cipher: found.servers_cipher ?? '', at: Number(found.servers_at ?? 0) },
            settings: { cipher: found.settings_cipher ?? '', at: Number(found.settings_at ?? 0) },
          },
    };
  }

  async function putSync(accountId, expectedRev, sync, now) {
    // The revision check is the UPDATE's WHERE clause; the batch makes the
    // check and the read-back one transaction.
    if (expectedRev === 0) {
      await run(`INSERT OR IGNORE INTO sync_state (account_id, rev, updated_at) VALUES (?, 0, ?)`, accountId, now);
    }
    const batch = await db.batch([
      db
        .prepare(
          `UPDATE sync_state
              SET rev = rev + 1, servers_cipher = ?, servers_at = ?, settings_cipher = ?, settings_at = ?, updated_at = ?
            WHERE account_id = ? AND rev = ?`,
        )
        .bind(sync.servers.cipher, sync.servers.at, sync.settings.cipher, sync.settings.at, now, accountId, expectedRev),
      db.prepare(`SELECT rev FROM sync_state WHERE account_id = ?`).bind(accountId),
    ]);
    if (changed(batch[0]) > 0) {
      return { ok: true, rev: Number(batch[1]?.results?.[0]?.rev || 0) };
    }
    const current = await getSync(accountId);
    return { ok: false, rev: current.rev, sync: current.sync };
  }

  async function getRecovery(email) {
    const found = await row(
      `SELECT code_hash, expires_at, attempts FROM recovery_codes WHERE email = ?`,
      email,
    );
    if (!found) return null;
    return { codeHash: found.code_hash, expiresAt: Number(found.expires_at), attempts: Number(found.attempts) };
  }

  async function saveRecovery({ email, codeHash, expiresAt, createdAt }) {
    await run(
      `INSERT INTO recovery_codes (email, code_hash, expires_at, attempts, created_at)
       VALUES (?, ?, ?, 0, ?)
       ON CONFLICT(email) DO UPDATE SET
         code_hash = excluded.code_hash,
         expires_at = excluded.expires_at,
         attempts = 0,
         created_at = excluded.created_at`,
      email,
      codeHash,
      expiresAt,
      createdAt,
    );
  }

  async function incrementRecoveryAttempts(email) {
    const batch = await db.batch([
      db.prepare(`UPDATE recovery_codes SET attempts = attempts + 1 WHERE email = ?`).bind(email),
      db.prepare(`SELECT attempts FROM recovery_codes WHERE email = ?`).bind(email),
    ]);
    return Number(batch[1]?.results?.[0]?.attempts || 0);
  }

  async function deleteRecovery(email) {
    await run(`DELETE FROM recovery_codes WHERE email = ?`, email);
  }

  async function getRateCount(key, windowMs, now) {
    const found = await row(
      `SELECT count FROM rate_limits WHERE rate_key = ? AND window_start > ?`,
      key,
      now - windowMs,
    );
    return found ? Number(found.count) : 0;
  }

  async function hitRateCount(key, windowMs, now) {
    const cutoff = now - windowMs;
    // One statement per counter: reset an old window or add to the current one.
    const batch = await db.batch([
      db
        .prepare(
          `INSERT INTO rate_limits (rate_key, window_start, count) VALUES (?, ?, 1)
           ON CONFLICT(rate_key) DO UPDATE SET
             count = CASE WHEN rate_limits.window_start <= ? THEN 1 ELSE rate_limits.count + 1 END,
             window_start = CASE WHEN rate_limits.window_start <= ? THEN ? ELSE rate_limits.window_start END`,
        )
        .bind(key, now, cutoff, cutoff, now),
      db.prepare(`SELECT count FROM rate_limits WHERE rate_key = ?`).bind(key),
    ]);
    return Number(batch[1]?.results?.[0]?.count || 0);
  }

  async function clearRateCount(key) {
    await run(`DELETE FROM rate_limits WHERE rate_key = ?`, key);
  }

  return {
    getAccountByEmail,
    createAccount,
    updatePassword,
    createToken,
    getToken,
    deleteToken,
    deleteTokens,
    getSync,
    putSync,
    getRecovery,
    saveRecovery,
    incrementRecoveryAttempts,
    deleteRecovery,
    getRateCount,
    hitRateCount,
    clearRateCount,
  };
}
