"""The station's side of the cloud account (tools/meet_worker/account.js): sign in, pull and push the account's data.

Scheme «Б» (owner 2026-12-21): the data goes to the cloud as plain JSON, so a password set anew by a letter's code
brings everything back. Of the password the server gets only a key derived from it here (scrypt, then HKDF), never the
password itself.

Every call blocks (network, scrypt): the runtime (cloud_runtime) makes them in a thread. Nothing here logs.
"""

from __future__ import annotations

import json
import secrets
import urllib.error
import urllib.request
from dataclasses import dataclass

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

# The cloud API this station speaks (tools/meet_worker/account.js API): the worker serves it and the one before;
# an older station is told «update».
API = 2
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
    def __init__(self):
        super().__init__("offline")


@dataclass
class Session:
    email: str
    token: str

    def __repr__(self):  # never shows the token
        return "Session(%r)" % self.email


def http(method, url, body=None, token="", timeout=TIMEOUT_S):
    """(status, answer). Offline when there is no answer at all."""
    data = None if body is None else json.dumps(body).encode("utf-8")
    headers = {"Content-Type": "application/json", "User-Agent": "FPV-Uhyliant-station", "X-Uh-Api": str(API)}
    if token:
        headers["Authorization"] = "Bearer " + token
    request = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310 - the build's own address
                status, raw = response.status, response.read(MAX_ANSWER)
        except urllib.error.HTTPError as error:
            status, raw = error.code, error.read(MAX_ANSWER)
    except (OSError, ValueError) as error:
        raise Offline() from error
    try:
        answer = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        answer = None
    if not isinstance(answer, dict):
        raise Offline()  # a captive portal or a broken gateway, not our worker
    return status, answer


class CloudClient:
    def __init__(self, url: str, transport=http):
        self.url = str(url).rstrip("/")
        self._http = transport

    def _call(self, method, path, body=None, token=""):
        status, answer = self._http(method, self.url + path, body, token)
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

    def login(self, email: str, password: str) -> Session:
        salt = self._account("salt", {"email": email})["salt"]
        try:
            answer = self._account("login", {"email": email, "authKey": auth_key(password, bytes.fromhex(salt))})
            return Session(email, answer["session"])
        except (ValueError, KeyError, TypeError) as error:
            raise CloudError("server") from error

    def change_password(self, session: Session, password: str) -> Session:
        answer = self._account("password", self._new_password(password, session.email), session.token)
        return Session(session.email, answer["session"])

    def delete_account(self, session: Session, password: str) -> None:
        """The account and everything it keeps in the cloud go for good; the password once more."""
        salt = self._account("salt", {"email": session.email})["salt"]
        try:
            body = {"authKey": auth_key(password, bytes.fromhex(salt))}
        except (ValueError, TypeError) as error:
            raise CloudError("server") from error
        self._account("delete", body, session.token)

    def forgot(self, email: str) -> None:
        self._account("forgot", {"email": email})

    def reset(self, email: str, code: str, password: str) -> Session:
        """A new password by the letter's code; the account's data in the cloud stays as it is."""
        body = self._new_password(password, email)
        body["code"] = code
        return Session(email, self._account("reset", body)["session"])

    def pull(self, session: Session, since: int = -1):
        """(version, document) — document None when the cloud has nothing newer than ``since`` (or nothing)."""
        answer = self._call("GET", "/v1/data?since=%d" % since, token=session.token)
        version, data = int(answer.get("version") or 0), answer.get("data")
        return version, data if isinstance(data, dict) and data else None

    def push(self, session: Session, base: int, document) -> int:
        return int(self._call("PUT", "/v1/data", {"base": base, "data": document}, session.token)["version"])
