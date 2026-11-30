"""The station-side client of the cloud account service (protocol v1).

The service lets the same pilot sign in on another PC: it keeps the e-mail, the call sign, a PBKDF2
password hash, one opaque, already-encrypted sync blob and short-lived tokens. It never sees the
password or the clear sync data: the station derives a key from the password and seals the blob with
AES-GCM before upload, so the service only stores bytes it cannot read.

This module is only the wire client: it knows the endpoints, the closed set of error codes and the
crypto, and it changes no local state. The station keeps working offline: without a configured base
URL every call raises ``cloud-not-configured`` and no request is made. The caller decides what to
upload, when to merge and what to tell the operator. Passwords and tokens are secrets here: they
travel in the request body and in the Authorization header, never in an exception text or ``repr``.

The base URL must include its scheme (``https://`` in production). It is read from
``FPV_UHYLIANT_CLOUD_URL`` first and then from the station setting ``cloud/url``.

Error codes are a closed set (protocol v1):
  - from the service: email-invalid, email-known, password-short, password-wrong, callsign-invalid,
    token-invalid, rev-conflict, rate-limited, code-invalid, code-expired, payload-too-large,
    not-configured, server-error (also the fallback for a missing or unknown code);
  - from the station: cloud-not-configured (nothing is configured, no request was made),
    unreachable (no answer on the network) and payload-invalid (the local payload or seal cannot be
    used).
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import os
import secrets
import urllib.error
import urllib.request

import account
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

# The same PBKDF2 budget as account.hash_password: one place decides it for the whole station.
DEFAULT_ITERATIONS = account.ITERATIONS
KEY_SALT = 'fpv-uhyliant-cloud:v1:'
AAD = b'fpv-uhyliant-cloud-sync-v1'
MAX_CIPHER_BYTES = 64 * 1024
MAX_RESPONSE_BYTES = 256 * 1024
URL_ENV = 'FPV_UHYLIANT_CLOUD_URL'
URL_SETTING = 'cloud/url'
IV_BYTES = 12
TAG_BYTES = 16

ERROR_CODES = frozenset(
    {
        'email-invalid',
        'email-known',
        'password-short',
        'password-wrong',
        'callsign-invalid',
        'token-invalid',
        'rev-conflict',
        'rate-limited',
        'code-invalid',
        'code-expired',
        'payload-too-large',
        'not-configured',
        'server-error',
        'cloud-not-configured',
        'unreachable',
        'payload-invalid',
    }
)


class CloudError(Exception):
    """A failure of the cloud account service with a closed-set ``code`` and an HTTP ``status``.

    ``body`` keeps the decoded reply of the service (a ``rev-conflict`` reply carries ``rev`` and
    ``sync`` so the caller can merge and retry). The body is deliberately not part of the exception
    text or ``repr``: a sync body can contain sealed data and logs must stay free of it.
    """

    def __init__(self, code, status=0, body=None):
        super().__init__(str(code))
        self.code = str(code)
        self.status = int(status or 0)
        self.body = body if isinstance(body, dict) else {}


def cloud_url(settings=None, environ=None):
    """The configured base URL, stripped and without a trailing slash; '' when unconfigured.

    The environment variable wins over the station setting, so a one-off launch or a test run can
    point the station at another service. Nothing here touches the network.
    """
    environment = os.environ if environ is None else environ
    value = str(environment.get(URL_ENV) or '').strip()
    if not value and settings is not None:
        getter = getattr(settings, 'value', None)
        if callable(getter):
            value = str(getter(URL_SETTING) or '').strip()
    return value.rstrip('/')


def sync_key(password, email):
    """The 32-byte AES-GCM key of the pilot (same on every PC for the same e-mail and password)."""
    salt = (KEY_SALT + str(email or '').strip().casefold()).encode('utf-8')
    return hashlib.pbkdf2_hmac('sha256', str(password).encode('utf-8'), salt, DEFAULT_ITERATIONS)


def seal(password, email, payload):
    """Encrypt a JSON payload for upload: base64 of ``iv || ciphertext || tag``.

    The wire value must fit the protocol's 64 KiB per cipher limit, so the encoded token is checked,
    not only the plaintext. A non-serialisable or too large payload is ``payload-invalid``.
    """
    try:
        raw = json.dumps(payload, ensure_ascii=False).encode('utf-8')
    except (TypeError, ValueError):
        raise CloudError('payload-invalid') from None
    if len(raw) > MAX_CIPHER_BYTES:
        raise CloudError('payload-invalid')
    iv = secrets.token_bytes(IV_BYTES)
    encrypted = AESGCM(sync_key(password, email)).encrypt(iv, raw, AAD)
    token = base64.b64encode(iv + encrypted).decode('ascii')
    if len(token) > MAX_CIPHER_BYTES:
        raise CloudError('payload-invalid')
    return token


def open_seal(password, email, token):
    """Decrypt what :func:`seal` produced; every failure is ``payload-invalid``."""
    text = str(token or '')
    if not text or len(text) > MAX_CIPHER_BYTES:
        raise CloudError('payload-invalid')
    try:
        raw = base64.b64decode(text, validate=True)
    except (binascii.Error, ValueError):
        raise CloudError('payload-invalid') from None
    if len(raw) < IV_BYTES + TAG_BYTES:
        raise CloudError('payload-invalid')
    try:
        plain = AESGCM(sync_key(password, email)).decrypt(raw[:IV_BYTES], raw[IV_BYTES:], AAD)
    except (InvalidTag, ValueError):
        raise CloudError('payload-invalid') from None
    try:
        value = json.loads(plain.decode('utf-8'))
    except (UnicodeDecodeError, ValueError):
        raise CloudError('payload-invalid') from None
    if not isinstance(value, dict):
        raise CloudError('payload-invalid')
    return value


def _json_body(raw):
    try:
        value = json.loads(raw.decode('utf-8') or '{}')
    except (UnicodeDecodeError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def http_json(method, url, body=None, token='', timeout=8):
    """One JSON request over urllib; returns ``(status, decoded dict)``.

    An HTTP error keeps its status and parsed body so the caller can map the protocol error code. A
    transport failure is ``CloudError('unreachable')``. The exception never names the request's
    secrets: the password is in the body and the token in a header, neither reaches the text.
    """
    data = json.dumps(body, ensure_ascii=False).encode('utf-8') if body is not None else None
    headers = {'Content-Type': 'application/json'}
    if token:
        headers['Authorization'] = 'Bearer ' + str(token)
    request = urllib.request.Request(url, data=data, method=str(method), headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return int(response.status), _json_body(response.read(MAX_RESPONSE_BYTES))
    except urllib.error.HTTPError as error:
        try:
            raw = error.read(MAX_RESPONSE_BYTES)
        except OSError:
            raw = b''
        finally:
            error.close()
        return int(error.code), _json_body(raw)
    except (OSError, TimeoutError):
        raise CloudError('unreachable') from None


class CloudClient:
    """The account service as the station sees it: one small method per protocol endpoint.

    ``http`` is injectable (tests pass a fake, the station passes :func:`http_json`). The client
    keeps no token and no password: the caller stores them and passes them per call.
    """

    def __init__(self, base_url='', http=http_json, timeout=8):
        self._base_url = str(base_url or '').strip().rstrip('/')
        self._http = http
        self._timeout = timeout

    @property
    def url(self):
        """The base URL in use ('' means the cloud is not configured)."""
        return self._base_url

    def _call(self, method, path, body=None, token=''):
        if not self._base_url:
            raise CloudError('cloud-not-configured')
        try:
            status, reply = self._http(method, self._base_url + path, body, token, self._timeout)
        except CloudError:
            raise
        except (OSError, TimeoutError):
            raise CloudError('unreachable') from None
        reply = reply if isinstance(reply, dict) else {}
        status = int(status or 0)
        if 200 <= status < 300:
            return reply
        code = reply.get('error')
        if isinstance(code, str) and code in ERROR_CODES:
            raise CloudError(code, status, reply)
        raise CloudError('server-error', status, reply)

    def register(self, email, password, callsign):
        """Create the cloud account; returns ``{'token', 'account', 'rev', 'sync'}``."""
        return self._call('POST', '/v1/register', {'email': email, 'password': password, 'callsign': callsign})

    def login(self, email, password):
        """Sign in on this PC; returns the token and the current ``rev``/``sync``."""
        return self._call('POST', '/v1/login', {'email': email, 'password': password})

    def get_sync(self, token):
        """The current ``{'rev', 'sync'}`` of the account."""
        return self._call('GET', '/v1/sync', token=token)

    def put_sync(self, token, rev, sync):
        """Upload the sealed blob when ``rev`` is still current; returns ``{'rev'}``.

        A stale ``rev`` raises ``CloudError('rev-conflict', 409)`` whose ``body`` carries the
        service's current ``rev`` and ``sync``, so the caller merges and retries.
        """
        return self._call('PUT', '/v1/sync', {'rev': rev, 'sync': sync}, token=token)

    def logout(self, token):
        """Revoke this PC's token; returns ``{'status': 'ok'}``."""
        return self._call('POST', '/v1/logout', token=token)

    def recover_request(self, email):
        """Ask for a recovery e-mail; returns ``{'status': 'sent'}`` (also for an unknown e-mail)."""
        return self._call('POST', '/v1/recover/request', {'email': email})

    def recover_confirm(self, email, code, password):
        """Set the new password with the mailed code; returns ``{'status': 'reset'}``."""
        return self._call('POST', '/v1/recover/confirm', {'email': email, 'code': code, 'password': password})
