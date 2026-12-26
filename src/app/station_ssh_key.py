"""The station's own SSH key for cameras with our firmware (docs/OWN_FIRMWARE_PLAN_UA.md, «Безпека»; owner
2026-12-06: «вхід на камери лише ключами, вхід паролем вимкнено»).

Ed25519, made once per station, kept only in Windows Credential Manager (station/ssh-key) and never written to a
file: paramiko gets it from memory. The camera learns the public part when the station flashes it (U-Boot env
``uh_keys``, read once by the camera's S02uhfirstboot and then deleted). Cameras with the official firmware keep their
password login (camera_passwords); this key is only for ours.

Two keys (direct tunnels, review 3):

* the ACCOUNT's key (``station/ssh-key``): every PC of the account has the same one, through the cloud account
  (cloud_station). It opens cameras whose firmware has no station lists, and it is the way back into the account's
  own cameras (a PC set up anew signs in and has it).
* this PC's OWN key (``station/pc-ssh-key``): made on this PC, never sent anywhere. A camera with station lists holds
  it under this station's name, so taking ONE PC of an account out of a group takes that PC's login away and nobody
  else's.
"""

from __future__ import annotations

import io
import re
import threading

import key_history

KEY_NAME = "station/ssh-key"
PC_KEY_NAME = "station/pc-ssh-key"  # this PC's own: never in the cloud account, never in a file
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
    def __init__(self, vault, name=KEY_NAME):
        self._vault = vault
        self._name = name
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
            raw = self._vault.get(self._name)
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
            self._vault.put(self._name, raw)
        except Exception:  # noqa: BLE001 - no key = no login to our firmware (the station says so)
            return None
        self._private = key
        return key

    def reload(self):
        """The key changed in the key store (key_rotation): read it again at the next use."""
        with self._lock:
            self._private = None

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
        with self._lock:
            key = self._key()
        if key is None:
            return KeyLogin(None)
        return self._paramiko(key)

    def old_logins(self) -> list:
        """Keys this account's PCs had before (key_history): cameras flashed with them still take only those."""
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

        if not getattr(self._vault, "available", False):
            return []
        return [
            self._paramiko(Ed25519PrivateKey.from_private_bytes(raw))
            for raw in key_history.old_keys(self._vault, self._name)
        ]

    def old_blobs(self) -> set:
        """The public parts (key_blob) of this account's older keys: what «Вийти на всіх інших ПК» takes off cameras."""
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

        if not getattr(self._vault, "available", False):
            return set()
        out = set()
        for raw in key_history.old_keys(self._vault, self._name):
            public = Ed25519PrivateKey.from_private_bytes(raw).public_key()
            line = public.public_bytes(serialization.Encoding.OpenSSH, serialization.PublicFormat.OpenSSH)
            out.add(key_blob(line.decode("ascii")))
        return out

    @staticmethod
    def _paramiko(key) -> KeyLogin:
        import paramiko
        from cryptography.hazmat.primitives import serialization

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


# Who may log in to a camera with our firmware (audit 2026-12-15, №5): the group's stations, the list kept on the group's
# server (group_server.ssh_keys). Written whole on the ground (camera_prepare) as Uhiles' own list of station keys, then
# its authorized_keys rebuilt by `uhkeys apply` (the image's developer keys stay as the image has them).
CAMERA_KEYS = "/etc/uhyliant/station_keys"
READ_CAMERA_KEYS = f"cat {CAMERA_KEYS} 2>/dev/null"
# 0 = done; 5 = not now (a firmware update or the trial of a new one): the keys new in the list are let in, none is taken
# away yet; 1 = could not. Only 0 counts, anything else is asked again. An empty list changes nothing there (1): it is
# never sent.
APPLY_KEYS = "/usr/bin/uhkeys apply"


def key_blob(line) -> str:
    """The key itself (its base64), the comment left out: two lines with the same key are the same login."""
    parts = str(line or "").split()
    return parts[1] if len(parts) >= 2 else ""


def wanted_keys(group_keys, own) -> list[str]:
    """The camera's list: this station's own key always first (the login this very session uses is never taken away),
    then the group's, each key once, only well-formed lines. [] without the own key (nothing is written then)."""
    if not PUBLIC_LINE.fullmatch(str(own or "")):
        return []
    out, seen = [], set()
    for line in [own, *list(group_keys or [])]:
        line = str(line or "").strip()
        if PUBLIC_LINE.fullmatch(line) and key_blob(line) not in seen:
            seen.add(key_blob(line))
            out.append(line)
    return out


def same_keys(current_text, wanted) -> bool:
    current = {key_blob(line) for line in str(current_text or "").splitlines() if key_blob(line)}
    return current == {key_blob(line) for line in wanted}


def camera_keys_command(wanted) -> str:
    """Write the list whole (a new file moved over the old one) and rebuild the camera's authorized_keys; the exit code is
    APPLY_KEYS'. The new list stays whatever it answers: the camera goes on by it."""
    lines = [line for line in wanted if PUBLIC_LINE.fullmatch(line)]
    if not lines or len(lines) != len(wanted):
        raise ValueError("bad keys")
    quoted = " ".join(f"'{line}'" for line in lines)
    return (
        f"mkdir -p /etc/uhyliant && printf '%s\\n' {quoted} >{CAMERA_KEYS}.new && chmod 600 {CAMERA_KEYS}.new"
        f" && mv {CAMERA_KEYS}.new {CAMERA_KEYS} && {APPLY_KEYS}"
    )
