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

The cloud's answer may be lost after it signed the other PCs out. So it is noted BEFORE the request goes out (``expect``)
and settled later without a question: this account still signs in with the old password or its old session = the cloud did
nothing; with the new one = it did, and the station reads the groups itself and goes on as above.

Kept in ``key-rotation.json`` beside the station's data (no secrets): when (``times``: for each account of this PC), the
groups waited for, the cameras not reached yet, and for each account the sign-out not confirmed yet (``unsure``) and what is still to change (``again``: tried
again by itself). No key changes before the file says so: a file that cannot be written would have them changed over and
over. A camera taken out of the station (archived or deleted) leaves the list.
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
SURE_S = 120  # a request whose answer was lost is not on its way any more

AGAIN_TEXT = (
    "Не всі ключі вдалося змінити: Windows не дала їх зберегти. Станція спробує ще раз сама за хвилину, на землі."
)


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
        self._read, self._warning = None, ""
        self._unsaved = None  # what the file did not take: true in this run, written later
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._look)
        changed = getattr(devices, "changed", None)
        if changed is not None and hasattr(changed, "connect"):
            changed.connect(self.changed)
        if passwords is not None and hasattr(getattr(passwords, "changed", None), "connect"):
            passwords.changed.connect(self.changed)

    # --- what is kept ----------------------------------------------------------------------------------
    def _load(self) -> dict:
        return read_json_dict(self._path) if self._unsaved is None else dict(self._unsaved)

    def _save(self, data) -> bool:
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            write_json_atomic(self._path, data)
        except OSError:
            self._unsaved = dict(data)
            return False
        self._unsaved = None
        return True

    def _mine(self, name) -> dict:
        """``unsure`` or ``again`` of the account in use; another account's stays for when it is back."""
        return (self._load().get(name) or {}).get(self._who() or "") or {}

    def _put(self, name, value, **more) -> bool:
        data = self._load()
        kept = {who: x for who, x in (data.get(name) or {}).items() if who != (self._who() or "")}
        if value:
            kept[self._who() or ""] = value
        data.pop(name, None)
        return self._save(dict(data, **more, **({name: kept} if kept else {})))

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
        ok = self._change([SSH_KEY, FLASH_KEY], None)
        if self._passwords is not None:
            # (not tried again by itself: it asks the group's server on the screen's thread, and that server makes new
            # ones on its own once it took a station off)
            ok = self._passwords.rotate_group() and ok
        self.changed.emit()
        if self._mine("again"):
            return AGAIN_TEXT
        if not ok:
            return "Не всі паролі камер групи вдалося змінити: спробуйте ще раз, коли сервер групи буде на зв’язку."
        return "Ключі станції й пароль камер змінено; камери отримають їх самі, щойно будуть на зв’язку на землі."

    def _change(self, keys, cameras) -> bool:
        """These keys and the passwords of these cameras (None: all). What the key store refuses is kept (``again``), and
        only that is tried again: what did change is not made anew, or the kept older keys would run out."""
        if not self._put("again", {"keys": keys, "cameras": cameras}):  # also when the program stops here
            self._wait_on()
            return False
        left = [name for name in keys if not self._rotate_key(name)]
        for holder in (self._ssh_key, self._marks):  # they keep the key in memory: read again from the key store
            forget = getattr(holder, "reload", None)
            if callable(forget):
                forget()
        asked, refused = self._passwords.rotate_own(cameras) if self._passwords is not None else ([], [])
        done = len(left) < len(keys) or len(refused) < len(asked)
        self._put(
            "again",
            {"keys": left, "cameras": refused} if left or refused else None,
            **(self._changed_now() if done else {}),
        )
        self._wait_on()
        return not left and not refused

    def _changed_now(self) -> dict:
        """Every camera of this account waits for the new keys. Another account of this PC has its own cameras: one that
        still waits there goes on waiting."""
        data, mine, now = self._load(), self._cameras(), int(self._clock())
        others = {x for x in data.get("cameras") or [] if x not in mine}
        times = dict(data.get("times") or {})
        times[self._who() or ""] = now
        return {"at": now, "times": times, "cameras": sorted(set(mine) | others)}

    # --- after the groups' servers ----------------------------------------------------------------------
    def follow(self, ask, flying, who, read=None) -> None:
        """main: ask(groups, done) → done(those whose server has not taken the stations off yet, cloud_groups.settled);
        who(): the account in use; read(done) → done(the groups to wait for as ``start`` takes them, None with no answer;
        whether some group did not let itself be read), cloud_groups.unfinished. What was waited for before a restart goes
        on."""
        self._ask, self._flying, self._who, self._read = ask, flying, who, read
        self._wait_on()

    def _wait_on(self) -> None:
        data = self._load()
        sure = any(mark.get("sure") for mark in (data.get("unsure") or {}).values())
        if self._ask is not None and (data.get("groups") or data.get("again") or sure or self._unsaved is not None):
            self._timer.start(1000 * (ASK_S if data.get("until") or sure else LATER_S))
        else:
            self._timer.stop()

    # --- a sign-out the cloud has not confirmed ------------------------------------------------------------
    def _unsure(self) -> dict:
        return self._mine("unsure")

    def expect(self) -> bool:
        """Right before the request that signs the other PCs out goes to the cloud. False: an earlier one of this
        account is not settled yet, so a refusal of this one says nothing of that (no ``nothing`` then)."""
        mark = self._unsure()
        if not mark.get("sure"):
            self._put("unsure", dict(mark, at=int(self._clock())))
            self.changed.emit()
        return not mark

    def nothing(self) -> None:
        """The cloud surely signed nobody out."""
        mark = self._unsure()
        if mark and not mark.get("sure"):
            self._put("unsure", None)
            self.changed.emit()

    def ended(self) -> None:
        """The cloud ended the session from before: a password was set since the mark, also when it is the old one."""
        mark = self._unsure()
        if mark:
            self._put("unsure", dict(mark, ended=True))

    def still_in(self) -> bool:
        """The session from before still opens the account: nobody was signed out. True when that settled something."""
        mark = self._unsure()
        if not mark or mark.get("sure") or abs(self._clock() - int(mark.get("at") or 0)) < SURE_S:
            return False
        self.nothing()
        return True

    def signed_in(self, old) -> None:
        """This account's password was typed and the cloud took it. old: the one this station knew until now. Call it
        before the station keeps the new one, or a stop in between would make the new one look old."""
        mark = self._unsure()
        if not mark or mark.get("sure"):
            return
        if old and not mark.get("ended"):
            return self.nothing()
        self._put("unsure", dict(mark, sure=int(self._clock())))
        self._wait_on()
        QTimer.singleShot(0, self, self._look)  # the caller keeps the new session first
        self.changed.emit()

    def _found(self, groups, more=False) -> None:
        self._asking = False
        sure = self._unsure().get("sure")
        if not sure or self._flying() or groups is None:
            return  # another account now, a flight began or no answer: asked again
        if more and abs(self._clock() - sure) < WAIT_S:
            return  # this PC may be coming back into that group just now
        self.start(groups)
        self._warning = self._other_server(groups)
        self.changed.emit()

    def start(self, groups) -> str:
        """The account's other PCs were signed out and left ``groups`` ([{id, name, gen, mine, here}] of the cloud): the
        keys change once their servers did it. A short line for «Акаунт»."""
        groups = [dict(g, gen=int(g.get("gen") or 0)) for g in groups or [] if g.get("id")]
        self._warning = ""
        if self._flying():  # the flight began while the cloud was answering: all of it on the ground
            now = int(self._clock())
            self._put("unsure", {"at": now, "sure": now})
            self._wait_on()
            self.changed.emit()
            return "Ключі станції й паролі камер зміняться самі після польоту."
        if not groups or self._ask is None:
            text = self.rotate()
            self._confirmed()
            return text
        new = {g["id"] for g in groups}
        groups += [g for g in self._waited() if g["id"] not in new]
        self._save(dict(self._load(), groups=groups, until=int(self._clock()) + WAIT_S, who=self._who()))
        self._confirmed()
        self.changed.emit()
        return self._other_server(groups) or (
            "Щойно їхні станції приберуть із групи, ключі станції й пароль камер зміняться самі."
        )

    def _confirmed(self) -> None:
        """What had to follow the sign-out is under way (kept already), so nothing about it is unsure any more."""
        if self._unsure():
            self._put("unsure", None)
        self._wait_on()

    @staticmethod
    def _other_server(groups) -> str:
        """The group's server is another PC of this account: this button did not take its access away."""
        if not groups or not all(g.get("mine") and not g.get("here") for g in groups):
            return ""
        names = ", ".join("«%s»" % (g.get("name") or "без назви") for g in groups)
        return (
            "УВАГА: сервер групи %s — ваш інший ПК, і він далі має доступ до її камер. Якщо цей ПК втрачено, "
            "видаліть групу і створіть нову на цьому ПК. Його доступ до камери закінчиться лише тоді, коли "
            "камера побуває в мережі й нова група підготує її заново." % names
        )

    def _waited(self) -> list:
        data = self._load()
        return list(data.get("groups") or []) if data.get("who") == self._who() else []

    def _look(self) -> None:
        if self._asking or self._flying():
            return
        if self._unsaved is not None and self._save(self._unsaved):
            self._wait_on()
        data, groups = self._load(), self._waited()
        if self._unsure().get("sure"):
            self._asking = True
            if self._read is None:
                return self._found([])
            return self._read(self._found)
        again = self._mine("again")
        if again and not (groups and data.get("until")):  # (while waiting everything is about to change anyway)
            self._change(list(again.get("keys") or []), again.get("cameras"))
            self.changed.emit()
        if groups:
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
        self._put("again", {"keys": [SSH_KEY, FLASH_KEY], "cameras": None}, groups=left, until=0)
        self.rotate()
        self._wait_on()

    def _waits_text(self) -> str:
        mark = self._unsure()
        if mark.get("sure"):
            return "Завершую вихід на інших ваших ПК: ключі станції й паролі камер зміняться самі."
        if mark:
            return (
                "Хмара ще не підтвердила вихід на інших ваших ПК. Якщо станція попросить увійти, введіть новий пароль: "
                "далі вона завершить усе сама."
            )
        groups = self._waited()
        if not groups:
            return AGAIN_TEXT if self._mine("again") else self._warning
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
        times = data.get("times")
        # (a file from before ``times`` does not say whose change it was)
        at = (times or {}).get(self._who() or "") or (data.get("at") if left or times is None else 0)
        return {"at": int(at or 0), "left": sorted(left), "waits": self._waits_text()}

    @Slot()
    def refresh(self):
        self.changed.emit()
