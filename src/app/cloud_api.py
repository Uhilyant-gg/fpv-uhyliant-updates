"""The station's side of the cloud account (tools/meet_worker/account.js): sign in, pull and push the encrypted data.

Every call blocks (network, scrypt): the runtime (cloud_runtime) makes them in a thread. Nothing here logs; the
password never leaves this module, the server gets only the key made for signing in (cloud_crypto.derive).
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from dataclasses import dataclass

import cloud_crypto

TIMEOUT_S = 10
MAX_ANSWER = 4 * 1024 * 1024


class CloudError(Exception):
    """The server's refusal, by its code: auth, exists, closed, code, recovery, session, conflict, too many, no mail,
    email, too big, server."""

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
    data_key: bytes

    def __repr__(self):  # never shows the token or the key
        return "Session(%r)" % self.email


def http(method, url, body=None, token="", timeout=TIMEOUT_S):
    """(status, answer). Offline when there is no answer at all."""
    data = None if body is None else json.dumps(body).encode("utf-8")
    headers = {"Content-Type": "application/json", "User-Agent": "FPV-Uhyliant-station"}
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
    def _new_password(password, email, data_key):
        salt = cloud_crypto.new_salt()
        auth, wrap_key = cloud_crypto.derive(password, salt)
        return {
            "email": email,
            "salt": salt.hex(),
            "authKey": auth,
            "wrapped": cloud_crypto.wrap(wrap_key, data_key, email),
        }

    def register(self, email: str, password: str) -> tuple[Session, str]:
        data_key, code = cloud_crypto.new_data_key(), cloud_crypto.new_recovery_code()
        body = self._new_password(password, email, data_key)
        body["recovery"] = cloud_crypto.wrap(cloud_crypto.recovery_key(code, email), data_key, email)
        answer = self._account("register", body)
        return Session(email, answer["session"], data_key), code

    def login(self, email: str, password: str) -> Session:
        salt = self._account("salt", {"email": email})["salt"]
        try:
            auth, wrap_key = cloud_crypto.derive(password, bytes.fromhex(salt))
            answer = self._account("login", {"email": email, "authKey": auth})
            return Session(email, answer["session"], cloud_crypto.unwrap(wrap_key, answer["wrapped"], email))
        except (cloud_crypto.CloudCryptoError, ValueError, KeyError) as error:
            raise CloudError("server") from error

    def change_password(self, session: Session, password: str) -> Session:
        body = self._new_password(password, session.email, session.data_key)
        answer = self._account("password", body, session.token)
        return Session(session.email, answer["session"], session.data_key)

    def new_recovery_code(self, session: Session, password: str) -> tuple[Session, str]:
        code = cloud_crypto.new_recovery_code()
        body = self._new_password(password, session.email, session.data_key)
        body["recovery"] = cloud_crypto.wrap(
            cloud_crypto.recovery_key(code, session.email), session.data_key, session.email
        )
        answer = self._account("password", body, session.token)
        return Session(session.email, answer["session"], session.data_key), code

    def forgot(self, email: str) -> None:
        self._account("forgot", {"email": email})

    def reset(self, email: str, code: str, password: str, recovery_code: str = "") -> tuple[Session, str]:
        """A new password by the letter's code. With the recovery code the data stays; without it the data in the
        cloud is dropped and a new recovery code is made (returned; '' when the old one stays)."""
        begin = self._account("reset/begin", {"email": email, "code": code})
        new_code = ""
        if str(recovery_code).strip():
            try:
                key = cloud_crypto.recovery_key(recovery_code, email)
                data_key = cloud_crypto.unwrap(key, begin["recovery"], email)
            except (cloud_crypto.CloudCryptoError, KeyError) as error:
                raise CloudError("recovery") from error
            recovery = begin["recovery"]
        else:
            data_key, new_code = cloud_crypto.new_data_key(), cloud_crypto.new_recovery_code()
            recovery = cloud_crypto.wrap(cloud_crypto.recovery_key(new_code, email), data_key, email)
        body = self._new_password(password, email, data_key)
        body.update(code=code, recovery=recovery, keep=not new_code)
        answer = self._account("reset", body)
        return Session(email, answer["session"], data_key), new_code

    def pull(self, session: Session, since: int = -1):
        """(version, document) — document None when the cloud has nothing newer than ``since`` (or nothing)."""
        answer = self._call("GET", "/v1/data?since=%d" % since, token=session.token)
        version, data = int(answer.get("version") or 0), answer.get("data")
        if not data:
            return version, None
        try:
            return version, cloud_crypto.open_sealed(session.data_key, data, session.email)
        except cloud_crypto.CloudCryptoError as error:
            raise CloudError("data") from error

    def push(self, session: Session, base: int, document) -> int:
        body = {"base": base, "data": cloud_crypto.seal(session.data_key, document, session.email)}
        return int(self._call("PUT", "/v1/data", body, session.token)["version"])
