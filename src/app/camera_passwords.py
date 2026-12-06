"""A password of its own for every camera (owner, 2026-12-05: «роби як радиш»).

The station sets it by itself on the ground: a long random password replaces the factory one (root/12345), so a
lost camera tells nothing about the others. The password lives only in Windows Credential Manager on this PC
(key ``camera/<device id>``) and in the 🔒 part of «Перенесення даних»; never in a plain file or a log.

Nothing can lock the station out:
- the new password is stored as «pending» BEFORE the camera is changed;
- the camera is changed with a login that works today, then the new one is tried; only a login that worked
  makes it «current»;
- every login list holds current, pending and previous passwords first, then the station's old ones.

Cameras in a group network keep their password for now: the other stations of the group could not log in
(sharing the passwords in the group is a later step).
"""

from __future__ import annotations

import json
import secrets
import threading
import time

from PySide6.QtCore import Property, QObject, Signal, Slot

import camera_setup

USER = "root"
PREFIX = "camera/"
# Letters and digits only: nothing a shell or a web form could take apart.
ALPHABET = "abcdefghijkmnopqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def new_password(length=20) -> str:
    return "".join(secrets.choice(ALPHABET) for _ in range(length))


def change_command(password: str) -> str:
    if not password or any(c not in ALPHABET for c in password):
        raise ValueError("password")
    return (
        f"printf 'root:%s\\n' '{password}' | chpasswd 2>/dev/null"
        f" || printf '%s\\n%s\\n' '{password}' '{password}' | passwd root >/dev/null 2>&1"
    )


class CameraPasswords(QObject):
    """The camera's own passwords. Set only by «Підготовка камери» (camera_prepare), never on a timer of its own."""

    changed = Signal()
    _set = Signal(str)

    def __init__(
        self,
        vault,
        devices,
        connections,
        shell,
        fallback=lambda: list(camera_setup.DEFAULT_CREDENTIALS),
        on_change=None,
        clock=time.time,
    ):
        super().__init__()
        self._vault, self._devices, self._connections = vault, devices, connections
        self._shell, self._fallback = shell, fallback
        self._on_change = on_change
        self._clock = clock
        self._lock = threading.Lock()
        self._set.connect(self._done)

    # --- Credential Manager --------------------------------------------------------------------------
    @property
    def available(self):
        return bool(getattr(self._vault, "available", False))

    def _read(self, device_id) -> dict:
        if not self.available or not device_id:
            return {}
        try:
            raw = self._vault.get(PREFIX + device_id)
            record = json.loads(bytes(raw).decode("utf-8")) if raw else {}
        except Exception:  # noqa: BLE001 - an unreadable record = no own password; the old logins still work
            return {}
        return {k: v for k, v in record.items() if k in ("current", "pending", "previous", "changedAt")}

    def _write(self, device_id, record) -> bool:
        try:
            self._vault.put(PREFIX + device_id, json.dumps(record).encode("utf-8"))
        except Exception:  # noqa: BLE001 - not stored = not changed on the camera either
            return False
        return True

    # --- logins ---------------------------------------------------------------------------------------
    def device_for(self, host) -> str:
        """The saved camera this address belongs to (its own LAN address or its ZeroTier address); a camera
        still being prepared counts too, an archived one never."""
        host = str(host or "").strip()
        if not host:
            return ""
        for item in self._devices.items:
            if item.get("archived"):
                continue
            device_id = item.get("id", "")
            if host == str(item.get("host", "")).strip():
                return device_id
            if self._connections is not None and host == self._connections._host(device_id, "cloud"):
                return device_id
        return ""

    def own(self, device_id) -> list:
        record = self._read(device_id)
        return [(USER, record[k]) for k in ("current", "pending", "previous") if record.get(k)]

    def logins(self, host) -> list:
        """SSH: a camera with its own password is logged into only with it (no factory password tried; a camera
        reflashed meanwhile is found by «Підготовка камери» and prepared again). Otherwise the station's old
        logins, the factory one included."""
        device_id = self.device_for(host)
        out = self.own(device_id)
        if self._read(device_id).get("current"):
            return out
        return out + [tuple(x) for x in self._fallback() if tuple(x) not in out]

    def http_logins(self, host) -> list:
        """The camera's web API (majestic): own passwords first, the old ones after (whether majestic's login
        follows the system password on the SSC30KQ is checked on the test day)."""
        out = self.own(self.device_for(host))
        return out + [tuple(x) for x in self._fallback() if tuple(x) not in out]

    def has_own(self, device_id) -> bool:
        return bool(self._read(device_id).get("current"))

    def first_login(self, host):
        """One login for the tools that log in once (the camera's own password when it is set)."""
        record = self._read(self.device_for(host))
        if record.get("current"):
            return (USER, record["current"])
        return ([tuple(x) for x in self._fallback() if x and x[1]] + [(USER, "")])[0]

    def export(self) -> dict:
        """For the 🔒 part of a copy: every camera's working password."""
        out = {}
        for item in self._devices.items:
            record = self._read(item.get("id", ""))
            if record.get("current") or record.get("pending"):
                out[item["id"]] = record.get("current") or record.get("pending")
        return out

    def restore(self, passwords) -> int:
        """From a copy: a password the station does not hold yet is kept beside its own (never replaces it)."""
        if not self.available or not isinstance(passwords, dict):
            return 0
        added = 0
        for device_id, password in passwords.items():
            if not isinstance(device_id, str) or not isinstance(password, str) or not password:
                continue
            if any(c not in ALPHABET for c in password):
                continue
            record = self._read(device_id)
            if password in (record.get("current"), record.get("pending"), record.get("previous")):
                continue
            if record.get("current"):
                record["previous"] = password
            else:
                record["current"] = password
            if self._write(device_id, record):
                added += 1
        if added:
            self.changed.emit()
        return added

    def forget(self, device_id):
        """A camera deleted from the archive: its own passwords (current, pending, previous) leave this PC."""
        if not device_id or not self.available:
            return
        try:
            self._vault.delete(PREFIX + device_id)
        except Exception:  # noqa: BLE001 - nothing stored, or the vault is not reachable now
            return
        self.changed.emit()

    def claim_password(self, device_id) -> str:
        """The password a person types on a new camera's own first-setup page (the official OpenIPC firmware since
        2026-12 has no factory password, and only a person may accept its licence). Stored as «pending» BEFORE it
        is shown; «Підготовка камери» logs in with it once the page is done and makes it «current». The same one
        is shown again until then ('' without Credential Manager)."""
        if not self.available or not device_id:
            return ""
        with self._lock:
            record = self._read(device_id)
            if record.get("pending"):
                return record["pending"]
            new = {"pending": new_password()}
            if record.get("current"):
                new["previous"] = record["current"]  # the camera was wiped: kept beside, tried after the new one
            return new["pending"] if self._write(device_id, new) else ""

    @Slot(str)
    def rotate(self, device_id):
        """A lost camera taken back from the archive gets a new password at the next check."""
        record = self._read(device_id)
        if record.get("current"):
            self._write(device_id, {"previous": record["current"]})
            self.changed.emit()

    def with_factory(self, host) -> list:
        """A camera this station has just flashed from scratch: its own password is gone with the wipe, so the
        factory login is tried too (after the own ones)."""
        out = self.own(self.device_for(host))
        return out + [tuple(x) for x in self._fallback() if tuple(x) not in out]

    # --- setting it on the camera ---------------------------------------------------------------------
    def _try(self, host, password) -> str:
        """'ok', 'refused' (a wrong password) or 'unreachable'."""
        try:
            with self._shell(host, USER, password) as session:
                code, _ = session.run("true")
                return "ok" if code == 0 else "unreachable"
        except camera_setup.SetupError as error:
            return "refused" if error.state == "no-access" else "unreachable"
        except Exception:  # noqa: BLE001 - no answer
            return "unreachable"

    def _login_works(self, host, password) -> bool:
        return self._try(host, password) == "ok"

    def own_state(self, device_id, host) -> str:
        """Does the camera still take its own password? 'ok', 'refused' (reflashed or reset) or 'unreachable'."""
        record = self._read(device_id)
        return self._try(host, record["current"]) if record.get("current") else "ok"

    def ensure_now(self, device_id, host) -> bool:
        """«Підготовка камери» (blocking, in a thread): the camera's own password works on it afterwards. A camera
        reflashed meanwhile (its own password refused) gets a new one through the factory login."""
        if not self.available:
            return False
        record = self._read(device_id)
        if record.get("current") and not record.get("pending"):
            if self._login_works(host, record["current"]):
                return True
            self._write(device_id, {"previous": record["current"]})
        ok = self._change(device_id, host)
        if ok:
            self._set.emit(device_id)
        return ok

    def _change(self, device_id, host) -> bool:
        with self._lock:
            record = self._read(device_id)
            new = record.get("pending") or new_password()
            if not record.get("pending"):
                record["pending"] = new
                if not self._write(device_id, record):
                    return False
            # A change made earlier whose check was cut off: the new password may already work.
            if not self._login_works(host, new):
                old = [(USER, record[k]) for k in ("current", "previous") if record.get(k)]
                old += [tuple(x) for x in self._fallback() if tuple(x) not in old]

                def apply(session):
                    code, _ = session.run(change_command(new))
                    return {"state": "changed" if code == 0 else "failed"}

                result = camera_setup.with_camera(host, old, self._shell, apply)
                if result.get("state") != "changed" or not self._login_works(host, new):
                    return False
            return self._write(device_id, {"current": new, "changedAt": int(self._clock())})

    def _done(self, device_id):
        self.changed.emit()
        if self._on_change is not None:
            self._on_change(device_id)

    @Property(int, notify=changed)
    def count(self):
        return len(self.export())

    def newest_change(self) -> int:
        return max((int(self._read(x.get("id", "")).get("changedAt") or 0) for x in self._devices.items), default=0)
