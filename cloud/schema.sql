-- D1 schema for the FPV Uhyliant cloud account service (protocol v1).
-- Apply once: wrangler d1 execute fpv-uhyliant-accounts --remote --file schema.sql

CREATE TABLE IF NOT EXISTS accounts (
  id TEXT PRIMARY KEY,
  email TEXT NOT NULL UNIQUE,
  callsign TEXT NOT NULL,
  salt TEXT NOT NULL,
  hash TEXT NOT NULL,
  iterations INTEGER NOT NULL,
  created_at INTEGER NOT NULL
);

-- Only the SHA-256 of a bearer token is stored, never the token itself.
CREATE TABLE IF NOT EXISTS tokens (
  hash TEXT PRIMARY KEY,
  account_id TEXT NOT NULL,
  created_at INTEGER NOT NULL,
  expires_at INTEGER NOT NULL
);

CREATE INDEX IF NOT EXISTS tokens_account_id ON tokens(account_id);

-- Current revision and the encrypted sync blob; the Worker never sees plaintext.
CREATE TABLE IF NOT EXISTS sync_state (
  account_id TEXT PRIMARY KEY,
  rev INTEGER NOT NULL DEFAULT 0,
  servers_cipher TEXT,
  servers_at INTEGER,
  settings_cipher TEXT,
  settings_at INTEGER,
  updated_at INTEGER NOT NULL DEFAULT 0
);

-- One active recovery code per e-mail; a new request replaces it.
CREATE TABLE IF NOT EXISTS recovery_codes (
  email TEXT PRIMARY KEY,
  code_hash TEXT NOT NULL,
  expires_at INTEGER NOT NULL,
  attempts INTEGER NOT NULL DEFAULT 0,
  created_at INTEGER NOT NULL
);

-- Fixed-window counters for recovery and login rate limits.
CREATE TABLE IF NOT EXISTS rate_limits (
  rate_key TEXT PRIMARY KEY,
  window_start INTEGER NOT NULL,
  count INTEGER NOT NULL
);
