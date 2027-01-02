"""«Камеру прошито нами» (owner, 2026-12-05): a camera is trusted only when THIS station (or, in a group, a
station of that group) flashed it from scratch: the whole firmware written and the old settings wiped.

Every full flash the station does (over the network: camera_reflash; over a USB-UART adapter or a programmer:
camera_flash) is noted here as «pending» (the camera's MAC addresses, which record, when). When the camera comes
back wiped — no station id, no mark and none of the station's «flashing» note on it (written onto the camera's
overlay right before a network flash, so a flash that did not wipe is never taken for one) — «Підготовка камери»
writes the mark onto
it (/etc/uhyliant-flash, on the camera's overlay: kept across reboots, gone with the next wipe) and only then
prepares it. A camera without a mark this station trusts is never prepared: «Камеру треба прошити цією станцією».

The mark is signed (owner chose «ключ кожної станції»): every station has its own Ed25519 key in Windows Credential
Manager (station/flash-key, never leaves the PC). The mark names the station's public key, the group (if any),
the time and the camera's MAC addresses; the signature covers all of it, so a mark copied to another camera (other
MACs) or edited is refused, and nobody without the key can make one. A group shares only the public keys through
its server (group_server: flashKeys); a mark a group station made is also registered there, so when that station
is removed the cameras it flashed stay trusted (owner, 2026-12-05) but its new marks are not.

What it cannot do: someone with root on a trusted camera can change anything on it, the mark included; the mark
says who flashed the camera, not that nobody touched it since.
"""

from __future__ import annotations

import base64
import hashlib
import json
import threading
import time
from pathlib import Path
import key_history
from json_store import read_json, write_json_atomic

MARK_FILE = "/etc/uhyliant-flash"
FLASHING_FILE = "/etc/uhyliant-flashing"  # written just before a network flash; the wipe removes it
KEY_NAME = "station/flash-key"
VERSION = 1
PENDING_S = 24 * 3600  # a camera flashed by an adapter may be put back together the next day
PENDING_ANY_S = 30 * 60  # a flash whose MAC the station could not read matches only a camera found soon after
MAX_PENDING = 50

# Reads the mark and the «flashing» note (busybox sh). The mark is one line of JSON without spaces.
READ_COMMAND = (
    f'echo "mark $(cat {MARK_FILE} 2>/dev/null | head -c 2048)"; '
    f'[ -e {FLASHING_FILE} ] && echo "flashing yes" || echo "flashing no"'
)
FLASHING_COMMAND = f"echo 1 > {FLASHING_FILE} && sync"


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def _unb64(text: str) -> bytes:
    text = str(text or "")
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def station_id(pub: str) -> str:
    """A short name for a station's key (what «Пристрої» shows as «прошила станція …»)."""
    try:
        return hashlib.sha256(_unb64(pub)).hexdigest()[:12]
    except ValueError:
        return ""


def payload(mark: dict) -> bytes:
    macs = ",".join(sorted(str(x) for x in mark.get("macs") or []))
    parts = ["uhflash", str(mark.get("v", "")), str(mark.get("pub", "")), str(mark.get("grp", ""))]
    parts += [str(int(mark.get("at") or 0)), macs]
    return "\n".join(parts).encode("utf-8")


def digest(mark: dict) -> str:
    """The mark's fingerprint (what a group server registers)."""
    return hashlib.sha256(payload(mark) + b"\n" + str(mark.get("sig", "")).encode("ascii", "ignore")).hexdigest()


def text_of(mark: dict) -> str:
    return json.dumps(mark, separators=(",", ":"), sort_keys=True)


def parse(text) -> dict:
    try:
        mark = json.loads(str(text or "").strip())
    except ValueError:
        return {}
    if not isinstance(mark, dict) or not isinstance(mark.get("macs"), list):
        return {}
    return mark


def signature_ok(mark: dict) -> bool:
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

    try:
        key = Ed25519PublicKey.from_public_bytes(_unb64(mark.get("pub", "")))
        key.verify(_unb64(mark.get("sig", "")), payload(mark))
    except (InvalidSignature, ValueError, TypeError):
        return False
    return mark.get("v") == VERSION


def write_command(mark: dict) -> str:
    text = text_of(mark)
    if "'" in text:
        raise ValueError("bad mark")
    return f"printf '%s\\n' '{text}' > {MARK_FILE}.tmp && mv {MARK_FILE}.tmp {MARK_FILE} && sync"


def parse_read(text) -> dict:
    """READ_COMMAND's answer → {'mark': dict or {}, 'raw': bool (a file was there), 'flashing': bool (the note of
    a network flash is still there: the camera was not wiped)}."""
    mark, raw, flashing = {}, False, True
    for line in str(text or "").splitlines():
        if line.startswith("mark "):
            body = line[5:].strip()
            raw = bool(body)
            mark = parse(body)
        elif line.startswith("flashing "):
            flashing = line[9:].strip() != "no"
    return {"mark": mark, "raw": raw, "flashing": flashing}


def evaluate(mark: dict, macs, own_pub: str, group_keys=(), group_marks=()) -> str:
    """'own' this station flashed it; 'group' a station of this station's group did; 'foreign' another station
    did (a proper mark this station does not trust); 'forged' a mark that is broken, edited or copied from another
    camera; 'none' no mark."""
    if not mark:
        return "none"
    macs = {str(x).lower() for x in macs or () if x}
    marked = {str(x).lower() for x in mark.get("macs") or []}
    if not signature_ok(mark) or not macs or not marked or not (macs & marked):
        return "forged"
    pub = str(mark.get("pub", ""))
    if own_pub and pub == own_pub:
        return "own"
    if pub in set(group_keys or ()) or digest(mark) in set(group_marks or ()):
        return "group"
    return "foreign"


class FlashRegistry:
    """The station's key, its pending flashes, and what its group trusts. Thread-safe; never raises to callers."""

    def __init__(self, vault, path, clock=time.time, group_id=lambda: ""):
        self._vault = vault
        self._path = Path(path)
        self._clock = clock
        self._group_id = group_id
        self._lock = threading.Lock()
        self._private = None
        self._data = self._load()

    # --- storage ------------------------------------------------------------------------------------
    def _load(self) -> dict:
        data = read_json(self._path)
        if not isinstance(data, dict):
            data = {}
        data.setdefault("pending", [])
        data.setdefault("unsent", [])
        data.setdefault("group", {})
        return data

    def _save(self):
        try:
            write_json_atomic(self._path, self._data, ensure_ascii=False)
        except OSError:
            pass

    # --- the station's key ------------------------------------------------------------------------------
    def _key(self):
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
        from cryptography.hazmat.primitives import serialization

        raw = key.private_bytes(
            serialization.Encoding.Raw, serialization.PrivateFormat.Raw, serialization.NoEncryption()
        )
        try:
            self._vault.put(KEY_NAME, raw)
        except Exception:  # noqa: BLE001 - no key = no marks (preparation says the camera needs flashing)
            return None
        self._private = key
        return key

    def reload(self):
        """The key changed in the key store (key_rotation): read it again at the next use."""
        with self._lock:
            self._private = None

    def public(self) -> str:
        from cryptography.hazmat.primitives import serialization

        with self._lock:
            key = self._key()
        if key is None:
            return ""
        raw = key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
        return _b64(raw)

    def make(self, macs) -> dict:
        """A new mark for a camera with these MAC addresses ({} when the station has no key)."""
        macs = sorted({str(x).lower() for x in macs or () if x})
        pub = self.public()
        if not pub or not macs:
            return {}
        mark = {"v": VERSION, "pub": pub, "grp": str(self._group_id() or ""), "at": int(self._clock()), "macs": macs}
        with self._lock:
            mark["sig"] = _b64(self._key().sign(payload(mark)))
        return mark

    def marked(self, mark: dict):
        """A mark was written onto a camera: a group station registers it with the group server."""
        if not mark.get("grp"):
            return
        with self._lock:
            self._data["unsent"] = (self._data["unsent"] + [mark])[-200:]
            self._save()

    # --- pending flashes ----------------------------------------------------------------------------
    def add_pending(self, device_id="", macs=(), way="network", token="", host=""):
        """token: the random word written into the camera's boot-loader settings before a network flash
        (camera_refind; the wipe never touches it), host: where it was. The flashed camera is found by it wherever
        it comes back."""
        macs = sorted({str(x).lower() for x in macs or () if x})
        with self._lock:
            now = self._clock()
            keep = [
                p
                for p in self._data["pending"]
                if now - float(p.get("at") or 0) < PENDING_S and not (device_id and p.get("device") == device_id)
            ]
            entry = {"device": str(device_id or ""), "macs": macs, "at": now, "way": way}
            if token:
                entry["token"] = str(token)
            if host:
                entry["host"] = str(host)
            keep.append(entry)
            self._data["pending"] = keep[-MAX_PENDING:]
            self._save()

    def pending_for(self, device_id="", macs=()) -> dict:
        """The flash this station did on this camera and has not marked yet ({} when none)."""
        macs = {str(x).lower() for x in macs or () if x}
        with self._lock:
            now = self._clock()
            for p in reversed(self._data["pending"]):
                age = now - float(p.get("at") or 0)
                if age < 0 or age >= PENDING_S:
                    continue
                if (device_id and p.get("device") == device_id) or (macs & set(p.get("macs") or [])):
                    return dict(p)
                if not p.get("device") and not p.get("macs") and age < PENDING_ANY_S:
                    return dict(p)
        return {}

    def drop_pending(self, pending: dict):
        with self._lock:
            self._data["pending"] = [p for p in self._data["pending"] if p != pending]
            self._save()

    # --- the group ----------------------------------------------------------------------------------
    def outgoing(self) -> dict:
        """What a sync sends to the group server: this station's public key and its marks not registered yet."""
        with self._lock:
            unsent = list(self._data["unsent"])
        return {"pub": self.public(), "marks": unsent}

    def synced(self, group_id, sent_marks, trust):
        """The group server's answer: the group's current keys and registered marks."""
        sent = {digest(m) for m in sent_marks or ()}
        with self._lock:
            self._data["unsent"] = [m for m in self._data["unsent"] if digest(m) not in sent]
            if isinstance(trust, dict) and group_id:
                self._data["group"] = {
                    "id": str(group_id),
                    "keys": [str(x) for x in trust.get("keys") or [] if isinstance(x, str)][:500],
                    "marks": [str(x) for x in trust.get("marks") or [] if isinstance(x, str)][:20000],
                }
            self._save()

    def _old_publics(self) -> set:
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

        out = set()
        for raw in key_history.old_keys(self._vault, KEY_NAME):
            public = Ed25519PrivateKey.from_private_bytes(raw).public_key()
            out.add(_b64(public.public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)))
        return out

    def own_ids(self) -> set:
        """The short names (station_id) of every key this station signed marks with; empty: no key can be read."""
        pub = self.public()
        return {station_id(x) for x in {pub} | self._old_publics()} if pub else set()

    def trust(self, mark: dict, macs) -> str:
        """evaluate() with this station's key and, while it is in a group, that group's keys and marks."""
        group_id = str(self._group_id() or "")
        with self._lock:
            group = dict(self._data.get("group") or {})
        if not group_id or group.get("id") != group_id:
            group = {}
        pub = str((mark or {}).get("pub", ""))
        own = pub if pub in self._old_publics() else self.public()  # an older key of this account is its own too
        return evaluate(mark, macs, own, group.get("keys") or (), group.get("marks") or ())
