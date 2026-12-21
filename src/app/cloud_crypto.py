"""The cloud account's encryption (owner 2026-12-21, «А»): the service stores only what it cannot read.

Only primitives of ``cryptography``. From the password and the account's random salt scrypt makes a master key, HKDF
splits it into two independent ones: ``auth`` (all the server ever sees of the password; it keeps a hash of it) and
``wrap`` (never leaves this PC). The data is encrypted with a random data key (AES-256-GCM, the e-mail and the format
in the additional data, so a box cannot be moved to another account or passed for another kind); the server keeps that
key wrapped twice: by the password and by the recovery code the station shows once.

The KDF's parameters are fixed here: nothing the server answers can make them weaker.
"""

from __future__ import annotations

import base64
import json
import secrets
import zlib

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

SCRYPT_N, SCRYPT_R, SCRYPT_P = 2**17, 8, 1  # ~0.3 s and 128 MB: in a thread, never on the screen's
SALT_BYTES = 16
# No 0/O, 1/I: the code is written down by hand. 24 characters of 32 = 120 bits.
CODE_ALPHABET = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"
CODE_LENGTH = 24
MAX_PLAIN = 8 * 1024 * 1024


class CloudCryptoError(ValueError):
    """A wrong password or code, or a box that was changed or cut."""


def new_salt() -> bytes:
    return secrets.token_bytes(SALT_BYTES)


def new_data_key() -> bytes:
    return secrets.token_bytes(32)


def _expand(secret: bytes, purpose: str, salt: bytes) -> bytes:
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=salt, info=("uh-cloud-" + purpose).encode()).derive(secret)


def derive(password: str, salt: bytes) -> tuple[str, bytes]:
    """(the key the server signs this account in by, the key that wraps the data key)."""
    if len(salt) != SALT_BYTES:
        raise CloudCryptoError("salt")
    master = Scrypt(salt=salt, length=32, n=SCRYPT_N, r=SCRYPT_R, p=SCRYPT_P).derive(str(password).encode("utf-8"))
    return _expand(master, "auth", salt).hex(), _expand(master, "wrap", salt)


def new_recovery_code() -> str:
    code = "".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_LENGTH))
    return "-".join(code[i : i + 4] for i in range(0, CODE_LENGTH, 4))


def recovery_key(code: str, email: str) -> bytes:
    """The key of a recovery code as typed (any case, with or without the dashes)."""
    plain = "".join(c for c in str(code).upper() if c.isalnum())
    if len(plain) != CODE_LENGTH or any(c not in CODE_ALPHABET for c in plain):
        raise CloudCryptoError("code")
    return _expand(plain.encode("ascii"), "recovery", email.encode("utf-8"))


def _box(key: bytes, data: bytes, aad: str) -> str:
    nonce = secrets.token_bytes(12)
    return base64.b64encode(nonce + AESGCM(key).encrypt(nonce, data, aad.encode("utf-8"))).decode("ascii")


def _unbox(key: bytes, text: str, aad: str) -> bytes:
    try:
        raw = base64.b64decode(str(text).encode("ascii"), validate=True)
        return AESGCM(key).decrypt(raw[:12], raw[12:], aad.encode("utf-8"))
    except (ValueError, InvalidTag) as error:
        raise CloudCryptoError("box") from error


def wrap(key: bytes, data_key: bytes, email: str) -> str:
    return _box(key, data_key, "uh-cloud-key-1:" + email)


def unwrap(key: bytes, text: str, email: str) -> bytes:
    data_key = _unbox(key, text, "uh-cloud-key-1:" + email)
    if len(data_key) != 32:
        raise CloudCryptoError("key")
    return data_key


def seal(data_key: bytes, value, email: str) -> str:
    plain = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return _box(data_key, zlib.compress(plain, 9), "uh-cloud-data-1:" + email)


def open_sealed(data_key: bytes, text: str, email: str):
    packed = _unbox(data_key, text, "uh-cloud-data-1:" + email)
    try:
        unpacker = zlib.decompressobj()
        plain = unpacker.decompress(packed, MAX_PLAIN)
        if unpacker.unconsumed_tail:
            raise CloudCryptoError("size")
        return json.loads(plain.decode("utf-8"))
    except (zlib.error, UnicodeDecodeError, json.JSONDecodeError) as error:
        raise CloudCryptoError("data") from error
