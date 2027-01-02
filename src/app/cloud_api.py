"""The station's side of the cloud account (tools/meet_worker/account.js): sign in, pull and push the account's data.

Scheme «Б» (owner 2026-12-21): the data goes to the cloud as plain JSON, so a password set anew by a letter's code
brings everything back. Of the password the server gets only a key derived from it here (scrypt, then HKDF), never the
password itself.

Every call blocks (network, scrypt): the runtime (cloud_runtime) makes them in a thread. Nothing here logs.
"""

from __future__ import annotations

import http.client as http_client
import json
import secrets
import urllib.error
import urllib.request
from dataclasses import dataclass
from email.utils import parsedate_to_datetime

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

# The cloud API this station speaks (tools/meet_worker/account.js API): the worker serves it and the one before;
# an older station is told «update».
API = 3
TIMEOUT_S = 10
MAX_ANSWER = 4 * 1024 * 1024
# Fixed here: nothing the server answers can make them weaker. ~0.3 s and 128 MB, in a thread, never on the screen's.
SCRYPT_N, SCRYPT_R, SCRYPT_P = 2**17, 8, 1
SALT_BYTES = 16


def new_salt() -> bytes:
    return secrets.token_bytes(SALT_BYTES)


def auth_key(password: str, salt: bytes) -> str:
    """The key the server signs this account in by (it keeps only a salted hash of it)."""
    if len(salt) != SALT_BYTES:
        raise ValueError("salt")
    master = Scrypt(salt=salt, length=32, n=SCRYPT_N, r=SCRYPT_R, p=SCRYPT_P).derive(str(password).encode("utf-8"))
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=salt, info=b"uh-cloud-auth").derive(master).hex()


class CloudError(Exception):
    """The server's refusal, by its code: auth, exists, closed, code, session, gone (the cloud lost the account),
    update (this station is too old for the cloud), conflict, too many, no mail, email, too big, server."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


class Offline(CloudError):
    def __init__(self, sent=True):
        super().__init__("offline")
        self.sent = sent  # the request may have reached the cloud: only its answer is missing


@dataclass
class Session:
    email: str
    token: str
    groups: list | None = None  # the groups this account's other stations just left (change_password, reset)

    def __repr__(self):  # never shows the token
        return "Session(%r)" % self.email


class Answer(dict):
    """An answer of the cloud; ``clock``: the cloud's own time as it was given, None when it was not said."""

    clock = None


def _date(headers):
    try:
        return parsedate_to_datetime(headers.get("Date")).timestamp()
    except (AttributeError, TypeError, ValueError, OverflowError):
        return None


def http(method, url, body=None, token="", timeout=TIMEOUT_S, headers=None):
    """(status, answer). Offline when there is no answer at all."""
    data = None if body is None else json.dumps(body).encode("utf-8")
    headers = dict(headers or {})
    headers.update({"Content-Type": "application/json", "User-Agent": "FPV-Uhyliant-station", "X-Uh-Api": str(API)})
    if token:
        headers["Authorization"] = "Bearer " + token
    request = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310 - the build's own address
                status, said, raw = response.status, response.headers, response.read(MAX_ANSWER)
        except urllib.error.HTTPError as error:
            status, said, raw = error.code, error.headers, error.read(MAX_ANSWER)
    except (OSError, ValueError, http_client.HTTPException) as error:
        # urllib wraps only what failed before the whole request was out (URLError); a lost answer comes as it is.
        raise Offline(sent=not isinstance(error, urllib.error.URLError)) from error
    try:
        answer = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        answer = None
    if not isinstance(answer, dict):
        raise Offline()  # a captive portal or a broken gateway, not our worker
    answer = Answer(answer)
    answer.clock = _date(said)
    return status, answer


class CloudClient:
    def __init__(self, url: str, transport=http):
        self.url = str(url).rstrip("/")
        self._http = transport
        self.clock = None  # the cloud's own time of its last answer

    def _call(self, method, path, body=None, token="", headers=None):
        if headers:
            status, answer = self._http(method, self.url + path, body, token, headers=headers)
        else:
            status, answer = self._http(method, self.url + path, body, token)
        self.clock = getattr(answer, "clock", None)
        if status != 200:
            error = CloudError(str(answer.get("error") or "server"))
            error.answer = answer
            raise error
        return answer

    def _account(self, action, body, token=""):
        return self._call("POST", "/v1/account/" + action, body, token)

    @staticmethod
    def _new_password(password, email):
        salt = new_salt()
        return {"email": email, "salt": salt.hex(), "authKey": auth_key(password, salt)}

    def signup(self, email: str, invite: str = "") -> None:
        """A letter with the code that confirms a new account's address (nothing is made yet). invite: a group's
        invitation code «UH-…», which lets a new person register while the cloud keeps a list of allowed e-mails."""
        self._account("signup", {"email": email, **({"invite": invite} if invite else {})})

    def register(self, email: str, code: str, password: str, invite: str = "") -> Session:
        body = self._new_password(password, email)
        body["code"] = code
        if invite:
            body["invite"] = invite
        return Session(email, self._account("register", body)["session"])

    def _key_of(self, email, password) -> str:
        """The key of the account's password until now (the cloud says its salt)."""
        salt = self._account("salt", {"email": email}).get("salt")
        try:
            return auth_key(password, bytes.fromhex(salt))
        except (ValueError, TypeError) as error:
            raise CloudError("server") from error

    @staticmethod
    def _signed(email, answer) -> Session:
        groups = answer.get("groups")
        return Session(email, answer["session"], groups if isinstance(groups, list) else None)

    def login(self, email: str, password: str) -> Session:
        try:
            return Session(
                email, self._account("login", {"email": email, "authKey": self._key_of(email, password)})["session"]
            )
        except KeyError as error:
            raise CloudError("server") from error

    def change_password(self, session: Session, old: str, new: str, keep: str | None = None) -> Session:
        """keep: «Вийти на всіх інших ПК» — every station of the account but this one («» none) leaves its groups
        before the password changes; ``groups`` of the answer names them."""
        body = self._new_password(new, session.email)
        body["current"] = self._key_of(session.email, old)
        if keep is not None:
            body["keep"] = keep
        return self._signed(session.email, self._account("password", body, session.token))

    def delete_account(self, session: Session, password: str) -> None:
        """The account and everything it keeps in the cloud go for good; the password once more."""
        self._account("delete", {"authKey": self._key_of(session.email, password)}, session.token)

    def forgot(self, email: str) -> None:
        self._account("forgot", {"email": email})

    def reset(self, email: str, code: str, password: str, keep: str | None = None) -> Session:
        """A new password by the letter's code; the account's data in the cloud stays as it is. keep: change_password."""
        body = self._new_password(password, email)
        body["code"] = code
        if keep is not None:
            body["keep"] = keep
        return self._signed(email, self._account("reset", body))

    def pull(self, session: Session, since: int = -1):
        """(version, document) — document None when the cloud has nothing newer than ``since`` (or nothing)."""
        answer = self._call("GET", "/v1/data?since=%d" % since, token=session.token)
        version, data = int(answer.get("version") or 0), answer.get("data")
        return version, data if isinstance(data, dict) and data else None

    def push(self, session: Session, base: int, document) -> int:
        return int(self._call("PUT", "/v1/data", {"base": base, "data": document}, session.token)["version"])
