"""The station's own SSH key for cameras with our firmware (docs/OWN_FIRMWARE_PLAN_UA.md, «Безпека»; owner
2026-12-06: «вхід на камери лише ключами, вхід паролем вимкнено»).

Ed25519, made once per station, kept only in Windows Credential Manager (station/ssh-key) and never written to a
file: paramiko gets it from memory. The camera learns the public part when the station flashes it (U-Boot env
``uh_keys``, read once by the camera's S02uhfirstboot and then deleted). Cameras with the official firmware keep their
password login (camera_passwords); this key is only for ours.
"""

from __future__ import annotations

import io
import re
import threading

KEY_NAME = "station/ssh-key"
COMMENT = "uhyliant-station"
PUBLIC_LINE = re.compile(r"ssh-ed25519 [A-Za-z0-9+/]+={0,2}(?: [\w.@-]{1,64})?")
ENV_MAX = 1024  # U-Boot env value: a few keys at most


class KeyLogin:
    """Stands in for a password in a camera login (camera_setup.CameraShell): «log in with the station's key»."""

    def __init__(self, pkey):
        self.pkey = pkey

    def __bool__(self):
        return self.pkey is not None

    def __repr__(self):  # never shows anything of the key
        return "KeyLogin(station)"


class StationSshKey:
    def __init__(self, vault):
        self._vault = vault
        self._private = None
        self._lock = threading.Lock()

    def _key(self):
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

        if self._private is not None:
            return self._private
        if not getattr(self._vault, "available", False):
            return None
        try:
            raw = self._vault.get(KEY_NAME)
        except Exception:  # noqa: BLE001 - an unreadable store is never answered with a new key
            return None
        if raw:
            try:
                self._private = Ed25519PrivateKey.from_private_bytes(bytes(raw))
            except ValueError:
                return None
            return self._private
        key = Ed25519PrivateKey.generate()
        raw = key.private_bytes(
            serialization.Encoding.Raw, serialization.PrivateFormat.Raw, serialization.NoEncryption()
        )
        try:
            self._vault.put(KEY_NAME, raw)
        except Exception:  # noqa: BLE001 - no key = no login to our firmware (the station says so)
            return None
        self._private = key
        return key

    def public_line(self) -> str:
        """«ssh-ed25519 AAAA… uhyliant-station», or "" when the station has no key store."""
        from cryptography.hazmat.primitives import serialization

        with self._lock:
            key = self._key()
        if key is None:
            return ""
        public = key.public_key().public_bytes(serialization.Encoding.OpenSSH, serialization.PublicFormat.OpenSSH)
        return public.decode("ascii") + " " + COMMENT

    def login(self) -> KeyLogin:
        """The station's key for paramiko (from memory only)."""
        import paramiko
        from cryptography.hazmat.primitives import serialization

        with self._lock:
            key = self._key()
        if key is None:
            return KeyLogin(None)
        text = key.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.OpenSSH, serialization.NoEncryption()
        ).decode("ascii")
        return KeyLogin(paramiko.Ed25519Key(file_obj=io.StringIO(text)))


def env_keys(lines) -> str:
    """The U-Boot env value ``uh_keys`` for these public keys (';' between them). Raises ValueError for anything that
    is not a plain ssh-ed25519 public key line (it goes into a shell command on the camera)."""
    out = []
    for line in lines:
        line = str(line or "").strip()
        if not PUBLIC_LINE.fullmatch(line):
            raise ValueError("not an ssh-ed25519 public key")
        if line not in out:
            out.append(line)
    value = ";".join(out)
    if not value or len(value) > ENV_MAX:
        raise ValueError("uh_keys empty or too long")
    return value
