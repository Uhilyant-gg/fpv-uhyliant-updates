# Cloud accounts: protocol v1

This is the wire contract between the station (`src/app/cloud_client.py`) and the cloud account
service (`cloud/`, a Cloudflare Worker with a D1 database). It records the owner's decision of
2026-11-29 ("a cloud account service on the owner's free Cloudflare account: signing in on another PC
pulls the account's servers and settings; a forgotten password is recovered by e-mail through Brevo").

The station keeps working offline: a local account and local servers never need this service.

## Boundaries

- The service stores only what it must to let the same pilot sign in on another PC: e-mail, call
  sign, a PBKDF2 password hash, an opaque encrypted sync blob and short-lived tokens.
- The sync blob (server list with invitation codes, personal settings) is encrypted on the station
  before upload. The Worker never sees it in clear and never sees the password.
- Nothing here is evidence about hardware: cameras, streams, health and telemetry stay locally
  observed.
- The station never sends session credentials, SSH host keys or destructive approvals.

## Transport

- HTTPS only, JSON request/response bodies, `Content-Type: application/json`.
- Base URL is configurable (`FPV_UHYLIANT_CLOUD_URL`, then the station setting `cloud/url`). An
  unconfigured station reports `cloud-not-configured` and does nothing else.
- Authentication: `Authorization: Bearer <token>`. Tokens are 32 random bytes, hex on the wire, and
  stored by the Worker only as SHA-256. Lifetime 30 days; a password reset revokes every token.
- Errors: HTTP status plus `{"error": "<code>"}`. Codes are a closed set:
  `email-invalid`, `email-known`, `password-short`, `password-wrong`, `callsign-invalid`,
  `token-invalid`, `rev-conflict`, `rate-limited`, `code-invalid`, `code-expired`,
  `payload-too-large`, `not-configured`, `server-error`.

## Endpoints

### POST /v1/register

```json
{"email": "pilot@example.com", "password": "at least 8 chars", "callsign": "Лис"}
```

- 201: `{"token": "...", "account": {"email": "...", "callsign": "..."}, "rev": 0, "sync": null}`
- 409 `email-known`: this e-mail already has an account (the station offers sign-in instead).

### POST /v1/login

```json
{"email": "pilot@example.com", "password": "..."}
```

- 200: `{"token": "...", "account": {"email": "...", "callsign": "..."}, "rev": 3, "sync": <sync>}`
- 401 `password-wrong` (also for an unknown e-mail: the service does not reveal which accounts exist).

### GET /v1/sync

Authorization required.

- 200: `{"rev": 3, "sync": <sync>}` (`sync` is `null` before the first upload).

### PUT /v1/sync

```json
{"rev": 3, "sync": {"servers": {"cipher": "...", "at": 1764500000},
                    "settings": {"cipher": "...", "at": 1764500000}}}
```

- Optimistic concurrency: `rev` must equal the server's current revision.
- 200: `{"rev": 4}`
- 409 `rev-conflict`: `{"error": "rev-conflict", "rev": 4, "sync": <sync>}` so the station can merge
  and retry. Non-secret metadata only in this reply.

`<sync>` is:

```json
{"servers": {"cipher": "<opaque>", "at": 1764500000},
 "settings": {"cipher": "<opaque>", "at": 1764500000}}
```

- `cipher` is a base64 AES-GCM value produced on the station (see "Encryption"). Maximum 64 KiB per
  `cipher`; a larger one is rejected with 400 `payload-too-large`.
- `at` is the Unix time of the plaintext inside, used by the station to decide which side is newer.

### POST /v1/recover/request

```json
{"email": "pilot@example.com"}
```

- Always 202: `{"status": "sent"}` when the account exists and the e-mail was accepted for delivery;
  the same 202 when no account exists (no enumeration).
- 429 `rate-limited`: more than 3 requests per e-mail in an hour, or more than 10 from one client in
  an hour.
- 503 `not-configured`: the service has no mail credentials; the station must say so in plain words
  instead of pretending an e-mail was sent.

The mail contains a six-digit code valid for 15 minutes and at most 5 attempts.

### POST /v1/recover/confirm

```json
{"email": "pilot@example.com", "code": "123456", "password": "new password"}
```

- 200: `{"status": "reset"}`; every token is revoked.
- 401 `code-invalid`, 410 `code-expired`, 400 `password-short`, 429 `rate-limited`.

### POST /v1/logout

Authorization required. 200: `{"status": "ok"}`; the token stops working.

## Password hashing (Worker)

PBKDF2-HMAC-SHA256, 200000 iterations, 16-byte random salt (hex), same shape as
`account.hash_password` on the station: `{"salt", "hash", "iterations"}`. Verified in constant time.

## Encryption (station side, before upload)

- Key: `PBKDF2-HMAC-SHA256(password, "fpv-uhyliant-cloud:v1:" + email.casefold(), 200000)`, 32 bytes.
  The e-mail is normalised the same way as `account.server_key`.
- Cipher: AES-GCM, random 12-byte IV, AAD `b"fpv-uhyliant-cloud-sync-v1"`.
- Wire form: base64 of `iv || ciphertext || tag`.
- The derived key is remembered in Windows Credential Manager under `cloud/pilot-<account id>` (the
  same pattern as the group key `group/pilot-<account id>`), so the station can push without asking
  for the password again on that PC. Another PC derives it from the password entered at sign-in.
- Plaintext of `servers`: `{"servers": [<server entries of app_paths registry, with their "server"
  metadata>], "at": <unix time>}`.
- Plaintext of `settings`: `{"files": {"<file name>": "<contents>", ...}, "at": <unix time>}` with the
  personal files of `app_paths.PERSONAL_FILES`.

## What the station does with a pulled blob

- Servers are merged by id; the newer `at` wins; servers that exist only locally stay.
- Personal settings are written only when their `at` is newer than the local state, and the station
  restarts afterwards (never during a flight) so the settings take effect.
- A sign-in on another PC never changes the local cameras folder; it only adds servers to the
  account (the camera list itself comes from the group server or stays local).
