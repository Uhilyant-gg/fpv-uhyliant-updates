# Cloud account and sync (stage 1) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: superpowers:executing-plans (inline, one session). Steps use `- [ ]`.

**Goal:** sign in on another PC with e-mail and password and get the account, servers, devices, camera passwords and
settings; changes spread by themselves; the service cannot read them.

**Architecture:** routes `/v1/account/*` and `/v1/data` in the existing Worker `uh-meet`; the station encrypts one
document of independent records and merges it record by record; the local files stay the station's working copy.

**Tech Stack:** Cloudflare Workers + SQLite Durable Objects, Brevo `POST /v3/smtp/email`, Python `cryptography`
(Scrypt, HKDF, AESGCM), PySide6/QML.

**Spec:** `docs/superpowers/specs/2026-12-21-cloud-account-group-server-design.md`

> **Scheme «Б» (owner decision 2026-12-21, after 2.1.42) replaces scheme «А» below.** No client-side encryption, no
> recovery code, no data key: the Worker keeps the account's document as plain JSON. A forgotten password = the mail
> code + a new password; the data stays. `cloud_crypto.py`, `test_cloud_crypto.py` and `RecoveryCode.qml` are gone;
> `cloud_api.auth_key(password, salt)` (scrypt + HKDF) is all that is left of the KDF, so the password still never
> reaches the server. Each PC keeps only the session token in the key store. Routes now:
>
> | Route | Body → answer |
> |---|---|
> | `POST /v1/account/salt` | `{email}` → `{salt}` |
> | `POST /v1/account/register` | `{email, salt, authKey}` → `{session, version:0}` |
> | `POST /v1/account/login` | `{email, authKey}` → `{session, version}` |
> | `POST /v1/account/password` (Bearer) | `{salt, authKey}` → `{session}`; other sessions end |
> | `POST /v1/account/forgot` | `{email}` → `{ok:true}` |
> | `POST /v1/account/reset` | `{email, code, salt, authKey}` → `{session, version}`; the data stays |
> | `GET /v1/data?since=N` (Bearer) | `{version, data: {…}|null}` |
> | `PUT /v1/data` (Bearer) | `{base, data: {…}}` → `{version}`; 409 `conflict`; 413 over 1.5 MB of JSON |
>
> Station API: `register/login/change_password/reset(email, code, password) -> Session(email, token)`;
> `CloudAccount.resetPassword(email, code, password)`; `recoveryCode`, `recoveryNoted`, `newRecoveryCode` removed.
> The text below is the original plan of scheme «А», kept as history.

## Global Constraints

- Only primitives of `cryptography`; password, keys, recovery code never logged and never sent (server gets `authKey`).
- KDF is fixed in the client (`scrypt n=2^17 r=8 p=1`, 16-byte salt); nothing the server says can weaken it.
- Secrets `BREVO_API_KEY`, `MAIL_FROM`, `ACCOUNT_EMAILS` only as Worker secrets; names only in the repo.
- Worker CPU is 10 ms on the free plan: no slow KDF on the server.
- Offline = the station works as before. No worker address in the build = no cloud in the UI.
- No version bump, no release. Ukrainian UI texts; ruff + touched tests per PR; full suite in CI.

## Review Focus

- Offline or server error during sync: nothing local is changed or lost (Task 3 test `test_offline_changes_nothing`).
- First link of a station that already has cameras: all go up, none removed (Task 3 `test_first_link_uploads_all`).
- Two PCs change different cameras while apart: both changes survive (Task 3 `test_two_stations_merge`).
- Wrong or reused mail code, wrong recovery code: clear message, account untouched (Task 1, Task 2).
- Changes arriving in flight or while flashing: not applied until the home screen (Task 3 `test_busy_not_applied`).

---

### Task 1: Worker routes (PR 2)

**Files:** Create `tools/meet_worker/account.js`, `tools/meet_worker/serve_local.mjs` (in-memory worker over HTTP for
Python tests, mails readable at `GET /__mail`), `tools/meet_worker/test_account_worker.mjs`,
`tools/meet_worker/load_worker.mjs`; Modify `worker.js`, `wrangler.toml` (binding `ACCOUNT`, migration `v2`),
`test_worker.mjs`, `tools/test_meet_worker.py`.

**Produces** (JSON; errors `{"error": code}`):

| Route | Body → answer |
|---|---|
| `POST /v1/account/salt` | `{email}` → `{salt}` (unknown e-mail: a stable made-up one) |
| `POST /v1/account/register` | `{email, salt, authKey, wrapped, recovery}` → `{session, version:0}`; `exists` 409, `closed` 403 |
| `POST /v1/account/login` | `{email, authKey}` → `{session, wrapped, version}`; `auth` 403, `too many` 429 |
| `POST /v1/account/password` (Bearer) | `{salt, authKey, wrapped, recovery?}` → `{session}`; other sessions end |
| `POST /v1/account/forgot` | `{email}` → `{ok:true}` (same for unknown); `no mail` 501 |
| `POST /v1/account/reset/begin` | `{email, code}` → `{recovery, data}`; `code` 403 |
| `POST /v1/account/reset` | `{email, code, salt, authKey, wrapped, recovery, keep}` → `{session, version}` |
| `GET /v1/data?since=N` (Bearer) | `{version, data}` (`data` null when `since==version`) |
| `PUT /v1/data` (Bearer) | `{base, data}` → `{version}`; `conflict` 409 `{version}`; `too big` 413 (>1 MB) |

`email` in the body identifies the object; a session token is `<sha256(email)[:32]>.<64 hex>`.

- [ ] Write `test_account_worker.mjs` (register/login/wrong key/limit/salt stability/forgot+reset once/expired code/
  conflict/closed registration/no mail) → fails; implement; passes; commit; PR; merge on green CI.

### Task 2: client crypto and API (PR 3)

**Files:** Create `src/app/cloud_crypto.py`, `src/app/cloud_api.py`, `test_cloud_crypto.py`, `test_cloud_api.py`,
`src/app/conftest_cloud.py` (fixture starting `serve_local.mjs`, skip without node).

**Produces:**
- `derive(password:str, salt:bytes) -> (auth:str, wrap:bytes)`; `new_salt() -> bytes`; `new_data_key() -> bytes`
- `new_recovery_code() -> str`; `recovery_key(code:str) -> bytes`
- `wrap(key, data_key, email) -> str`; `unwrap(key, text, email) -> bytes` (raises `CloudCryptoError`)
- `seal(data_key, obj, email) -> str`; `open_sealed(data_key, text, email) -> object`
- `class CloudClient(url)`: `register(email, password) -> (Session, recovery_code)`, `login(email, password) -> Session`,
  `pull(session, since) -> (version, doc|None)`, `push(session, base, doc) -> version`, `change_password(session,
  password) -> Session`, `forgot(email)`, `reset(email, code, password, recovery_code|None) -> (Session, new_code|None)`;
  `Session(token, data_key, email)`; errors `CloudError(code)`, `Offline(CloudError)`.

- [ ] Tests (round trip; tamper → error; other e-mail → error; code with spaces/lower case; password never in request
  bytes) → implement → pass → PR → merge.

### Task 3: sync (PR 4)

**Files:** Create `src/app/cloud_doc.py` (pure merge), `src/app/cloud_station.py` (gather/apply of this PC),
`src/app/cloud_runtime.py` (`CloudAccount(QObject)`: link, sign in, timers in a `gui_offload.Worker`, status);
Modify `startup_objects.py`, `startup_context.py` (`cloudAccount`), `main.py` (restart, apply at start),
`camera_passwords.py`, `account.py`; tests `test_cloud_doc.py`, `test_cloud_station.py`, `test_cloud_runtime.py`.

**Produces:**
- `merge(local:dict, seen:dict, remote:dict|None, now:int) -> Merge(doc, apply: dict[key, value|None], push: bool)`
  where `local` is `{key: value}`, `seen` is `{key: {h, at}}`, `doc` is `{v:1, items:{key:{at, v}}}`.
- `StationData(account, devices, station, presets, vault, server_dir, personal_dir)`: `gather() -> dict`,
  `apply(changes) -> bool`.
- `CloudAccount` properties `available, state ('off'|'on'|'password'|'offline'), message, recoveryCode, email`; slots
  `enable(password)`, `signIn(email, password, callsign)`, `forgot(email)`, `resetPassword(email, code, password,
  recovery)`, `changePassword(old, new) -> str`, `recoveryNoted()`, `syncNow()`, `disable()`.

- [ ] TDD per the Review Focus tests plus `test_new_pc_gets_everything` (two fake stations over `serve_local.mjs`).

### Task 4: UI (PR 5)

**Files:** Create `src/app/CloudSignIn.qml`, `src/app/CloudBlock.qml`, `src/app/RecoveryCode.qml`; Modify
`FirstRunWizard.qml` («У мене вже є акаунт»; automatic enable on new account), `AccountPanel.qml`; test
`test_cloud_ui_qml.py`. One screenshot of the changed window.

### Task 5: owner instructions (PR 6)

**Files:** `tools/meet_worker/README_UA.md` (Cloudflare, Brevo, secrets, deploy, check), `docs/notes/groups-accounts.md`,
`CLAUDE.md` open items.
