"""ONE strong password for all of the owner's cameras (owner, 2026-12-06: option «Б»; was one per camera).

The station keeps one random password and puts it on every camera it prepares, on the ground. In a group it is the
group's password: the group server station keeps it (sealed, group_server) and gives it to the group's stations, so
every station of the group logs into every camera of the group.

Where it lives: Windows Credential Manager on this PC only (``camera/station``: the station's passwords, newest last;
``camera/group``: the group's, with its network) and the 🔒 part of «Перенесення даних»; never a plain file or a log.
Per camera ``camera/<device id>`` notes which password is on that camera now (``on``): a camera that missed a
change is known and changed when it next answers.

«Втрачено» (lost): a new password at once (the lost camera knows the old one); every other camera gets the new one
at its next check on the ground (camera_prepare, every 5 minutes, never while armed); the older passwords stay as
logins, so no camera is ever locked out.

The owner's own password (owner, 2026-12-07: «поки на всіх камерах буде пароль …, потім приймемо інше рішення»):
typed by the owner in «Акаунт» → «Пароль камер», kept in Credential Manager (``camera/own``), never in the code (the
repo is public). While it is set it is the password every camera gets (the group's too, when this station runs the
group's server: group_runtime.set_camera_password); the random ones stay as logins; «Втрачено» changes nothing then
(the owner chose this password). No copy is asked for: the owner knows it.

Nothing can lock the station out: the password is stored BEFORE any camera is changed, a camera is changed with a
login that works today, and only a login that worked with the new one is noted as «on».
"""

from __future__ import annotations

import json
import secrets
import threading
import time

from PySide6.QtCore import Property, QObject, Signal, Slot

import camera_setup
import firmware_pin

USER = "root"
PREFIX = "camera/"
STATION = PREFIX + "station"
GROUP = PREFIX + "group"
OWN = PREFIX + "own"  # the owner's own password for all cameras, typed in «Акаунт» (owner, 2026-12-07)
KEEP = 8  # older passwords kept as logins (cameras that missed a change)
# Letters and digits only: nothing a shell or a web form could take apart.
ALPHABET = "abcdefghijkmnopqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # made by the station: no look-alikes
# What a camera password may be made of (one the owner typed too): letters and digits only.
ALLOWED = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789")


def new_password(length=20) -> str:
    return "".join(secrets.choice(ALPHABET) for _ in range(length))


def valid(password) -> bool:
    return isinstance(password, str) and 8 <= len(password) <= 64 and all(c in ALLOWED for c in password)


def known_login(password) -> bool:
    """A password the person typed for a camera that has one the station does not know (any characters)."""
    return isinstance(password, str) and 0 < len(password) <= 128 and "\x00" not in password


def clean_gens(gens) -> list:
    """[{'p': password, 'at': when}], oldest first, valid only, ≤ KEEP."""
    out = []
    for gen in gens if isinstance(gens, list) else []:
        if isinstance(gen, dict) and valid(gen.get("p")) and gen["p"] not in [x["p"] for x in out]:
            out.append({"p": gen["p"], "at": int(gen.get("at") or 0)})
    return out[-KEEP:]


def change_command(password: str) -> str:
    if not password or any(c not in ALLOWED for c in password):
        raise ValueError("password")
    return (
        f"printf 'root:%s\\n' '{password}' | chpasswd 2>/dev/null"
        f" || printf '%s\\n%s\\n' '{password}' '{password}' | passwd root >/dev/null 2>&1"
    )


class CameraPasswords(QObject):
    """The cameras' password. Put on a camera only by «Підготовка камери» (camera_prepare), on the ground."""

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
        group_network=lambda: "",
    ):
        super().__init__()
        self._vault, self._devices, self._connections = vault, devices, connections
        # The station's SSH key (station_ssh_key) for cameras with our firmware, set by main: first for a camera known
        # to run ours, last for the others (one extra login try only when nothing else worked).
        self.ssh_key = None
        # Set by main: the owner's own password goes to the group's server too (this station runs it).
        self.on_own = None
        self.may_set_own = lambda: True
        self._shell, self._fallback = shell, fallback
        self._on_change = on_change
        self._clock = clock
        self._group_network = group_network  # the group's main network while the station is in one, else ''
        self._lock = threading.Lock()
        self._set.connect(self._done)
        changed = getattr(devices, "changed", None)
        if changed is not None and hasattr(changed, "connect"):
            changed.connect(self.changed)  # «стоїть на N з M камер» follows cameras added or archived

    # --- Credential Manager --------------------------------------------------------------------------
    @property
    def available(self):
        return bool(getattr(self._vault, "available", False))

    def _get(self, key) -> dict:
        if not self.available:
            return {}
        try:
            raw = self._vault.get(key)
            value = json.loads(bytes(raw).decode("utf-8")) if raw else {}
        except Exception:  # noqa: BLE001 - unreadable = nothing stored; the old logins still work
            return {}
        return value if isinstance(value, dict) else {}

    def _put(self, key, value) -> bool:
        try:
            self._vault.put(key, json.dumps(value).encode("utf-8"))
        except Exception:  # noqa: BLE001 - not stored = not changed on any camera either
            return False
        return True

    def _station_gens(self) -> list:
        return clean_gens(self._get(STATION).get("gens"))

    def _group_gens(self) -> list:
        network = self._group_network() or ""
        record = self._get(GROUP)
        return clean_gens(record.get("gens")) if network and record.get("net") == network else []

    def _own(self) -> str:
        own = self._get(OWN).get("p")
        return own if valid(own) else ""

    def _gens(self) -> list:
        """Every known password, newest first: the owner's own, the group's (while in that group), the station's."""
        out = [self._own()] if self._own() else []
        for gen in reversed(self._group_gens()):
            out.append(gen["p"])
        for gen in reversed(self._station_gens()):
            if gen["p"] not in out:
                out.append(gen["p"])
        return out

    def current(self, create=True) -> str:
        """The password every camera should have now: the group's in a group, else the station's (made and stored
        first when there is none; '' without Credential Manager)."""
        own = self._own()
        if own:
            return own
        group = self._group_gens()
        if group:
            return group[-1]["p"]
        # Outside a group, or in one whose password has not arrived yet: the station's own until it does.
        with self._lock:
            gens = self._station_gens()
            if gens:
                return gens[-1]["p"]
            if not create or not self.available:
                return ""
            gen = {"p": new_password(), "at": int(self._clock())}
            return gen["p"] if self._put(STATION, {"gens": [gen]}) else ""

    def set_group(self, network, gens) -> bool:
        """The group's passwords from the group server (group_runtime). True when they changed."""
        gens = clean_gens(gens)
        if not network or not gens or not self.available:
            return False
        record = self._get(GROUP)
        if record.get("net") == network and clean_gens(record.get("gens")) == gens:
            return False
        if not self._put(GROUP, {"net": network, "gens": gens}):
            return False
        self.changed.emit()
        return True

    # --- the owner's own password (Акаунт → Пароль камер) ------------------------------------------------
    @Property(bool, notify=changed)
    def ownPassword(self):
        return bool(self._own())

    @Slot(str, result=str)
    def setOwnPassword(self, password) -> str:
        """'' when stored (every camera gets it at its next check on the ground), else why not (Ukrainian)."""
        password = str(password or "")
        if not valid(password):
            return "Від 8 до 64 знаків: лише латинські літери й цифри."
        if not self.may_set_own():
            return "Ви учасник групи: пароль камер задає власник групи."
        if not self.available:
            return "Сховище паролів Windows недоступне."
        if not self._put(OWN, {"p": password, "at": int(self._clock())}):
            return "Не вдалося зберегти пароль."
        if self.on_own is not None:
            self.on_own(password)
        self.changed.emit()
        return ""

    def new_station_password(self) -> bool:
        """«Втрачено» outside a group: a new password at once (stored before any camera is changed)."""
        if not self.available:
            return False
        with self._lock:
            gens = self._station_gens() + [{"p": new_password(), "at": int(self._clock())}]
            if not self._put(STATION, {"gens": gens[-KEEP:]}):
                return False
        self.changed.emit()
        return True

    def rotate_all(self) -> bool:
        """«Вийти на всіх інших ПК»: a new random password for every camera (stored before any camera is changed; each
        camera gets it at its next check on the ground). The owner's own password stops being the cameras' one: the
        other PCs knew it. The older ones stay logins, so no camera is locked out."""
        if not self.available:
            return False
        own = self._own()
        if own:
            self._keep_replaced(own, "")
            if not self._put(OWN, {"p": "", "at": int(self._clock())}):
                return False
        return self.new_station_password()

    def _camera(self, device_id) -> dict:
        record = self._get(PREFIX + device_id) if device_id else {}
        return {k: v for k, v in record.items() if k in ("on", "at", "login")}

    # --- logins ---------------------------------------------------------------------------------------
    def device_for(self, host) -> str:
        """The saved camera this address belongs to (its own LAN address or its tunnel address); a camera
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
        """The camera's password as noted, the one the person typed for it in «Додавання камери», then every
        password of the station / group, newest first."""
        out = []
        record = self._camera(device_id)
        on, login = record.get("on"), record.get("login")
        for password in ([on] if valid(on) else []) + ([login] if known_login(login) else []) + self._gens():
            if (USER, password) not in out:
                out.append((USER, password))
        return out

    def logins(self, host) -> list:
        """SSH: a camera that has the station's password is logged into only with the station's passwords (no
        factory password tried). Otherwise the station's old logins too, the factory one included."""
        device_id = self.device_for(host)
        out = self.own(device_id)
        if not self.has_own(device_id):
            out = out + [tuple(x) for x in self._fallback() if tuple(x) not in out]
        return self._with_key(device_id, out)

    def _runs_ours(self, device_id) -> bool:
        """Uhiles on this camera: prepared as ours, or the search recognised it (its os-release read with the station's
        key). A search that saw a NEW Uhiles build drops «prepared» (it is prepared again), so «prepared» alone said
        «not ours» right after «Оновити» and every poller tried passwords on a key-only camera (owner's camera,
        2026-12-10: 22 refused logins, the update window never finished)."""
        item = next((x for x in self._devices.items if x.get("id") == device_id), {}) if device_id else {}
        identity = item.get("openipcIdentity") or {}
        if (identity.get("prepared") or {}).get("ours"):
            return True
        return str(identity.get("firmware") or "").startswith(firmware_pin.OWN_NAME + " ")

    def key_only(self, device_id) -> bool:
        """The camera takes the station's key only (Uhiles): no password is ever tried on it."""
        return self._runs_ours(str(device_id or ""))

    def key_logins(self) -> list:
        """The station's key as the only login ([] without it)."""
        key = self._key()
        return ([("root", key)] if key else []) + self._old_logins()

    def _old_logins(self) -> list:
        old = getattr(self.ssh_key, "old_logins", None)
        return [("root", k) for k in old()] if callable(old) else []

    def refind_logins(self, device_id, key_only=False) -> list:
        """The logins for the camera just flashed, wherever it answers (camera_refind): by the record, not by the
        address it answers at (a new DHCP address belongs to no record yet). Uhiles (or key_only: an update from
        Uhiles to Uhiles keeps its keys): the station's key only."""
        device_id = str(device_id or "")
        if key_only:
            return self.key_logins()
        out = self.own(device_id)
        return self._with_key(device_id, out + [tuple(x) for x in self._fallback() if tuple(x) not in out])

    def _key(self):
        key = self.ssh_key.login() if self.ssh_key is not None else None
        return key if key else None

    def _with_key(self, device_id, out) -> list:
        """Our firmware takes the station's key only: never a password there (each refused try costs the
        single-core camera a whole SSH handshake). Other cameras: their passwords, the key last."""
        key = self._key()
        if self._runs_ours(device_id):
            return self.key_logins()
        return [*out, *([("root", key)] if key else []), *self._old_logins()]

    def has_own(self, device_id) -> bool:
        return valid(self._camera(device_id).get("on"))

    def first_login(self, host):
        """One login for the tools that log in once. Our firmware: the station's key, or None without it."""
        device_id = self.device_for(host)
        if self._runs_ours(device_id):
            key = self._key()
            return ("root", key) if key else None
        own = self.own(device_id)
        if own:
            return own[0]
        return ([tuple(x) for x in self._fallback() if x and x[1]] + [(USER, "")])[0]

    def export(self) -> dict:
        """For the 🔒 part of a copy: the station's passwords and which one each camera has."""
        cameras = {}
        for item in self._devices.items:
            on = self._camera(item.get("id", "")).get("on")
            if valid(on):
                cameras[item["id"]] = on
        gens = self._station_gens()
        return {"station": gens, "cameras": cameras} if gens or cameras else {}

    def restore(self, passwords) -> int:
        """From a copy: passwords the station does not hold yet are kept as older ones (never replace its own)."""
        if not self.available or not isinstance(passwords, dict):
            return 0
        added = 0
        with self._lock:
            gens = self._station_gens()
            known = [x["p"] for x in gens]
            extra = [g for g in clean_gens(passwords.get("station")) if g["p"] not in known]
            if extra and self._put(STATION, {"gens": (extra + gens)[-KEEP:] if gens else extra[-KEEP:]}):
                added += len(extra)
        cameras = passwords.get("cameras") if isinstance(passwords.get("cameras"), dict) else {}
        for device_id, on in cameras.items():
            if isinstance(device_id, str) and valid(on) and not self.has_own(device_id):
                if self._put(PREFIX + device_id, {"on": on, "at": int(self._clock())}):
                    added += 1
        if added:
            self.changed.emit()
        return added

    # --- the cloud account (cloud_station) -------------------------------------------------------------
    def cloud_items(self, device_ids) -> dict:
        """The station's passwords, the owner's own one and which one each of these cameras has."""
        out = {}
        gens = self._station_gens()
        if gens:
            out["secret:camera-station"] = sorted(gens, key=lambda g: (g["at"], g["p"]))
        own = self._get(OWN)
        if valid(own.get("p")) or (own.get("p") == "" and own.get("at")):  # "": taken off by «Вийти на всіх інших ПК»
            out["secret:camera-own"] = {"p": own["p"], "at": int(own.get("at") or 0)}
        for device_id in device_ids:
            record = self._camera(device_id)
            kept = {k: record[k] for k in ("on", "login") if k in record}
            if kept:
                out["secret:camera-on:" + device_id] = kept
        return out

    def cloud_apply(self, key, value) -> bool:
        """A record of the account from another PC. Passwords are only added: none this PC knows is dropped."""
        if not self.available:
            return False
        if key == "secret:camera-station":
            with self._lock:
                every = {g["p"]: g for g in clean_gens(value) + self._station_gens()}
                gens = sorted(every.values(), key=lambda g: (g["at"], g["p"]))[-KEEP:]
                ok = bool(gens) and self._put(STATION, {"gens": gens})
        elif key == "secret:camera-own" and isinstance(value, dict) and (valid(value.get("p")) or value.get("p") == ""):
            self._keep_replaced(self._own(), value["p"])
            ok = self._put(OWN, {"p": value["p"], "at": int(value.get("at") or 0)})
        elif key.startswith("secret:camera-on:") and isinstance(value, dict):
            record = self._camera(key.rsplit(":", 1)[1])
            for name in ("on", "login"):
                if name in value:
                    self._keep_replaced(record.get(name), value[name])
                    record[name] = value[name]
            record["at"] = int(self._clock())
            ok = self._put(PREFIX + key.rsplit(":", 1)[1], record)
        else:
            return False
        if ok:
            self.changed.emit()
        return ok

    def _keep_replaced(self, old, new) -> None:
        """A password the cloud replaces stays a login: a camera may still have it. The current one is not changed."""
        if not valid(old) or old == new:
            return
        with self._lock:
            gens = self._station_gens()
            if old not in [g["p"] for g in gens]:
                at = gens[-1]["at"] - 1 if gens else 0
                self._put(STATION, {"gens": (gens[:-1] + [{"p": old, "at": at}] + gens[-1:])[-KEEP:]})

    def forget(self, device_id):
        """A camera deleted from the archive: what this PC noted about it leaves (the shared password stays)."""
        if not device_id or not self.available or PREFIX + device_id in (STATION, GROUP):
            return
        try:
            self._vault.delete(PREFIX + device_id)
        except Exception:  # noqa: BLE001 - nothing stored, or the vault is not reachable now
            return
        self.changed.emit()

    def claim_password(self, device_id) -> str:
        """The password a person types on a new camera's own first-setup page (the official OpenIPC firmware since
        2026-12 has no factory password, and only a person may accept its licence): the current one, stored before
        it is shown ('' without Credential Manager)."""
        return self.current() if device_id else ""

    @Slot(str)
    def rotate(self, device_id):
        """A lost camera taken back from the archive: the password was changed when it was lost; it gets the
        current one at its next check (its note is dropped, so the station logs in with any of its passwords)."""
        if device_id and self._camera(device_id):
            self.forget(device_id)

    def with_factory(self, host) -> list:
        """A camera this station has just flashed from scratch: the factory login is tried too (after the own)."""
        device_id = self.device_for(host)
        out = self.own(device_id)
        return self._with_key(device_id, out + [tuple(x) for x in self._fallback() if tuple(x) not in out])

    # --- putting it on the camera ---------------------------------------------------------------------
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

    def try_login(self, device_id, host, password) -> str:
        """«Додавання камери» → «Введіть пароль камери» (blocking, in a thread): 'ok' = it works and is kept for
        this camera only to log in («Підготовка» then puts the station's / owner's password on it), 'refused',
        'unreachable' or 'no-vault'."""
        if not device_id or not known_login(password):
            return "refused"
        if not self.available:
            return "no-vault"
        state = self._try(host, password)
        if state == "ok":
            record = self._get(PREFIX + device_id)
            record["login"] = password
            if not self._put(PREFIX + device_id, record):
                return "no-vault"
        return state

    def own_state(self, device_id, host) -> str:
        """'ok', 'stale' (takes an older password of ours: change it), 'refused' (reflashed or reset) or
        'unreachable'."""
        on = self._camera(device_id).get("on")
        if not valid(on) or self._runs_ours(device_id):
            return "ok"  # Uhiles takes the station's key only: a password tried there is only a refused login
        state = self._try(host, on)
        if state == "ok" and on != self.current(create=False):
            return "stale"
        return state

    def ensure_now(self, device_id, host) -> bool:
        """«Підготовка камери» and the 5-minute check (blocking, in a thread, on the ground): the current password
        works on the camera afterwards."""
        if not self.available:
            return False
        new = self.current()
        if not new:
            return False
        if self._try(host, new) != "ok":
            old = [x for x in self.own(device_id) if x[1] != new]
            old += [tuple(x) for x in self._fallback() if tuple(x) not in old]

            def apply(session):
                code, _ = session.run(change_command(new))
                return {"state": "changed" if code == 0 else "failed"}

            result = camera_setup.with_camera(host, old, self._shell, apply)
            if result.get("state") != "changed" or self._try(host, new) != "ok":
                return False
        if self._camera(device_id).get("on") != new:
            if not self._put(PREFIX + device_id, {"on": new, "at": int(self._clock())}):
                return False
            self._set.emit(device_id)
        return True

    def _done(self, device_id):
        self.changed.emit()
        if self._on_change is not None:
            self._on_change(device_id)

    @Property("QVariantMap", notify=changed)
    def coverage(self):
        """«Акаунт» → «Пароль камер»: {on: cameras that already have the current password, total: cameras that take a
        password, keyOnly: cameras on Uhiles (the station's key, no password)}. A camera that still has an older one
        gets the current one by itself at its next check on the ground (camera_prepare, every 5 minutes)."""
        current = self.current(create=False)
        on = total = key_only = 0
        for item in getattr(self._devices, "items", None) or []:
            device_id = item.get("id", "")
            if not device_id or item.get("archived"):
                continue
            if self._runs_ours(device_id):
                key_only += 1
                continue
            total += 1
            on += bool(current) and self._camera(device_id).get("on") == current
        return {"on": on, "total": total, "keyOnly": key_only}

    @Property(int, notify=changed)
    def count(self):
        return len((self.export() or {}).get("cameras") or {})

    def newest_change(self) -> int:
        return max((g["at"] for g in self._station_gens()), default=0)
