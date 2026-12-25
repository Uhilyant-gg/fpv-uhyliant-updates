"""«Вийти на всіх інших ПК» (owner 2026-12-21, plan step 2): the station's keys and the cameras' password change.

What another PC of the account had (a stolen or a sold one) stops opening the cameras:
- first its station leaves the account's groups: the cloud does it with the new password, the groups' servers take it
  off their network. The keys change once they said so, or after WAIT_S when one does not answer (its PC is off or has
  an older version); then «Акаунт» says so, and they change once more by themselves when it has done it. Never in flight;
- the station's SSH key (station_ssh_key) and its flash-mark key (flash_mark) are made anew at once; the old ones are
  kept as logins (key_history), so a camera not reached yet still lets the station in;
- the cameras' password: a new random one (camera_passwords.rotate_all);
- every camera then gets the new ones at its next contact ON THE GROUND (camera_prepare, never while armed or
  flying): on Uhiles its list of station keys is written anew without the old key and its flash mark is signed again
  with the new key; another firmware gets the new password. Until a camera is reached it is listed in «Акаунт».

Kept in ``key-rotation.json`` beside the station's data (no secrets): when, the groups waited for, and the cameras not
reached yet. A camera
taken out of the station (archived or deleted) leaves the list.
"""

from __future__ import annotations

import time
from pathlib import Path

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot

import key_history
from json_store import read_json_dict, write_json_atomic

SSH_KEY = "station/ssh-key"
FLASH_KEY = "station/flash-key"
WAIT_S = 45  # a group's server follows the cloud every 20 s
ASK_S, LATER_S = 5, 60


def _new_raw() -> bytes:
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    return Ed25519PrivateKey.generate().private_bytes(
        serialization.Encoding.Raw, serialization.PrivateFormat.Raw, serialization.NoEncryption()
    )


class KeyRotation(QObject):
    changed = Signal()

    def __init__(self, vault, path, devices, passwords=None, ssh_key=None, marks=None, clock=time.time):
        super().__init__()
        self._vault, self._path, self._devices = vault, Path(path), devices
        self._passwords, self._ssh_key, self._marks = passwords, ssh_key, marks
        self._clock = clock
        self._ask, self._flying, self._who, self._asking = None, lambda: False, lambda: "", False
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._look)
        changed = getattr(devices, "changed", None)
        if changed is not None and hasattr(changed, "connect"):
            changed.connect(self.changed)
        if passwords is not None and hasattr(getattr(passwords, "changed", None), "connect"):
            passwords.changed.connect(self.changed)

    # --- what is kept ----------------------------------------------------------------------------------
    def _load(self) -> dict:
        return read_json_dict(self._path)

    def _save(self, data) -> None:
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            write_json_atomic(self._path, data)
        except OSError:
            pass

    def _cameras(self) -> dict:
        """device id -> name of the station's cameras now (archived ones are out of reach anyway)."""
        return {
            str(x.get("id")): str(x.get("name") or x.get("id"))
            for x in getattr(self._devices, "items", None) or []
            if x.get("id") and not x.get("archived")
        }

    # --- changing them ---------------------------------------------------------------------------------
    def _rotate_key(self, name) -> bool:
        try:
            old = self._vault.get(name)
            if old:
                key_history.keep_old(self._vault, name, [bytes(old)])  # cameras not reached yet still let us in
            self._vault.put(name, _new_raw())
        except Exception:  # noqa: BLE001 - no key store: nothing changed
            return False
        return True

    def rotate(self) -> str:
        """New keys and a new cameras' password now; the cameras follow on the ground. A short line for «Акаунт»
        ('' when the key store is not there)."""
        if not getattr(self._vault, "available", False):
            return ""
        ok = self._rotate_key(SSH_KEY) and self._rotate_key(FLASH_KEY)
        for holder in (self._ssh_key, self._marks):  # they keep the key in memory: read again from the key store
            forget = getattr(holder, "reload", None)
            if callable(forget):
                forget()
        if self._passwords is not None:
            ok = self._passwords.rotate_all() and ok
        self._save(dict(self._load(), at=int(self._clock()), cameras=sorted(self._cameras())))
        self.changed.emit()
        if not ok:
            return "Не всі ключі вдалося змінити: спробуйте ще раз."
        return "Ключі станції й пароль камер змінено; камери отримають їх самі, щойно будуть на зв’язку на землі."

    # --- after the groups' servers ----------------------------------------------------------------------
    def follow(self, ask, flying, who) -> None:
        """main: ask(groups, done) → done(those whose server has not taken the stations off yet, cloud_groups.settled);
        who(): the account in use. What was waited for before a restart goes on."""
        self._ask, self._flying, self._who = ask, flying, who
        self._wait_on()

    def _wait_on(self) -> None:
        data = self._load()
        if data.get("groups") and self._ask is not None:
            self._timer.start(1000 * (ASK_S if data.get("until") else LATER_S))
        else:
            self._timer.stop()

    def start(self, groups) -> str:
        """The account's other PCs were signed out and left ``groups`` ([{id, name, gen, mine, here}] of the cloud): the
        keys change once their servers did it. A short line for «Акаунт»."""
        groups = [dict(g, gen=int(g.get("gen") or 0)) for g in groups or [] if g.get("id")]
        if not groups or self._ask is None:
            return self.rotate()
        new = {g["id"] for g in groups}
        groups += [g for g in self._waited() if g["id"] not in new]
        self._save(dict(self._load(), groups=groups, until=int(self._clock()) + WAIT_S, who=self._who()))
        self._wait_on()
        self.changed.emit()
        if all(g.get("mine") and not g.get("here") for g in groups):
            # the group's server is another PC of this account: this button did not take its access away
            names = ", ".join("«%s»" % (g.get("name") or "без назви") for g in groups)
            return (
                "УВАГА: сервер групи %s — ваш інший ПК, і він далі має доступ до її камер. Якщо цей ПК втрачено, "
                "видаліть групу і створіть нову на цьому ПК. Його доступ до камери закінчиться лише тоді, коли "
                "камера побуває в мережі й нова група підготує її заново." % names
            )
        return "Щойно їхні станції приберуть із групи, ключі станції й пароль камер зміняться самі."

    def _waited(self) -> list:
        data = self._load()
        return list(data.get("groups") or []) if data.get("who") == self._who() else []

    def _look(self) -> None:
        groups = self._waited()
        if groups and not self._asking and not self._flying():
            self._asking = True
            self._ask(groups, self._answered)

    def _answered(self, left) -> None:
        self._asking = False
        groups, data = self._waited(), self._load()
        if not groups or self._flying():
            return  # another account now, or a flight began: asked again
        ids = {g["id"] for g in left}
        left = [g for g in groups if g["id"] in ids]
        late = bool(data.get("until")) and self._clock() >= data["until"]
        if left and not late and (data.get("until") or len(left) == len(groups)):
            return
        data.pop("until", None)
        self._save(dict(data, groups=left))
        self.rotate()
        self._wait_on()

    def _waits_text(self) -> str:
        groups = self._waited()
        if not groups:
            return ""
        if self._load().get("until"):
            return "Сервер групи прибирає станції ваших інших ПК…"
        names = ", ".join("«%s»" % (g.get("name") or "без назви") for g in groups)
        if all(g.get("mine") and not g.get("here") for g in groups):
            return (
                "Сервер групи %s — ваш інший ПК, і він далі має доступ до камер групи. Якщо цей ПК втрачено, видаліть "
                "групу і створіть нову на цьому ПК: його доступ до камери закінчиться, коли камера побуває в мережі й "
                "нова група підготує її заново. Якщо він у вас, введіть на ньому новий пароль в «Акаунті»: він прибере інші станції, і "
                "ключі зміняться ще раз самі." % names
            )
        return (
            "Сервер групи %s ще не прибрав станції ваших інших ПК: він вимкнений, без інтернету або зі старою версією. "
            "Станція завершить це сама й ще раз змінить ключі." % names
        )

    # --- the cameras -----------------------------------------------------------------------------------
    def pending(self, device_id) -> bool:
        """This camera still has the old keys (camera_prepare reaches it on the ground)."""
        return str(device_id) in (self._load().get("cameras") or [])

    def done(self, device_id) -> None:
        """The camera has the new keys and password now."""
        data = self._load()
        left = [x for x in data.get("cameras") or [] if x != str(device_id)]
        if left != (data.get("cameras") or []):
            self._save(dict(data, cameras=left))
            self.changed.emit()

    @Property("QVariantMap", notify=changed)
    def state(self):
        """«Акаунт»: {at: when the keys changed (0 never), left: [names of cameras not reached yet],
        waits: what is said of the groups' servers ('' nothing)}."""
        data = self._load()
        cameras = self._cameras()
        left = [cameras[x] for x in data.get("cameras") or [] if x in cameras]
        return {"at": int(data.get("at") or 0), "left": sorted(left), "waits": self._waits_text()}

    @Slot()
    def refresh(self):
        self.changed.emit()
