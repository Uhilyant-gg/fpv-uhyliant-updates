"""A hidden password of its own for every camera (owner, 2026-12-21; was one for all, «Б» 2026-12-06).

Every camera gets its own random password, made by the station and never shown, typed or copied by anyone: not in
the windows, the logs, the reports or a copy in clear. Cameras with Uhiles, our firmware, take the station's SSH key
only (station_ssh_key): no password is ever tried there. The password is for a camera on another firmware (before
the station flashes Uhiles onto it, or after «Повернути стандартну прошивку»).

Where it lives: Windows Credential Manager on this PC (``camera/<device id>``: ``gens`` = the camera's passwords,
newest last, ``on`` = which one the camera has now, ``login`` = one a person typed in «Додавання камери»), the 🔒 part
of «Перенесення даних» and the owner's cloud account as a service secret (``secret:camera-on:<id>``), so another PC of
the same account opens every camera with no question. In a group the group's server station keeps the group's
cameras' passwords (sealed, group_server, per camera) and gives them to the group's stations; a station proposes the
password of a camera the server does not have yet, the server keeps the first one it hears.

Before 2026-12-21 one password was shared: ``camera/station`` (and the group's ``gens``) stay only as older logins,
so no camera is locked out; such a camera gets its own password by itself at its next check on the ground.

Changes (always stored BEFORE any camera is changed, put on the camera only on the ground by camera_prepare, never
while armed or flying; the older passwords stay logins):
- «Втрачено» (camera_lost): only the lost camera knew its own password, so only its password changes (it gets the
  new one if it is ever taken back); the other cameras keep theirs;
- «Вийти на всіх інших ПК» (key_rotation): every camera gets a new one (the other PCs knew them all);
- a station removed from a group: the group's server gives every group camera a new one (group_server.remove).

The camera's pass to the cloud (camera_pass, plan «акаунти і групи» step 4) lives in the same record (``pass``,
``passAt``, ``passOld`` = this account's earlier ones, so a camera still holding one of them gets the new one) and goes
to the account with it; every change of the camera's password above makes a new pass too.
"""

from __future__ import annotations

import json
import re
import secrets
import threading
import time

from PySide6.QtCore import Property, QObject, Signal, Slot

import camera_pass
import camera_setup
import firmware_pin

USER = "root"
PREFIX = "camera/"
STATION = PREFIX + "station"  # the old shared passwords: older logins only (no new one is made)
GROUP = PREFIX + "group"  # the group's: {net, gens: the old shared ones, cams: {id: gens}}
OWN = PREFIX + "own"  # the owner's own password of 2026-12-07..21: an older login only, if it is still there
KEEP = 8  # older passwords kept as logins (cameras that missed a change)
KEEP_PASSES = 3  # this account's earlier cloud passes of a camera (one still holding one gets the new one)
MAX_CAMERAS = 500  # a group or a cloud record never carries more
# Letters and digits only: nothing a shell or a web form could take apart.
ALPHABET = "abcdefghijkmnopqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # made by the station: no look-alikes
# What a camera password may be made of: letters and digits only.
ALLOWED = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789")
_ID = re.compile(r"[A-Za-z0-9_.-]{1,80}")


def new_password(length=20) -> str:
    return "".join(secrets.choice(ALPHABET) for _ in range(length))


def valid(password) -> bool:
    return isinstance(password, str) and 8 <= len(password) <= 64 and all(c in ALLOWED for c in password)


def valid_id(device_id) -> bool:
    return (
        isinstance(device_id, str) and bool(_ID.fullmatch(device_id)) and device_id not in ("station", "group", "own")
    )


def known_login(password) -> bool:
    """A password the person typed for a camera that has one the station does not know (any characters)."""
    return isinstance(password, str) and 0 < len(password) <= 128 and "\x00" not in password


def clean_gens(gens) -> list:
    """[{'p': password, 'at': when}], oldest first, valid only, ≤ KEEP."""
    out = []
    for gen in gens if isinstance(gens, list) else []:
        if isinstance(gen, dict) and valid(gen.get("p")) and gen["p"] not in [x["p"] for x in out]:
            try:
                at = int(gen.get("at") or 0)
            except (TypeError, ValueError):
                at = 0
            out.append({"p": gen["p"], "at": at})
    return out[-KEEP:]


def merge_gens(*lists) -> list:
    """Every password of these lists once, by when it was made (oldest first), ≤ KEEP: two PCs that each added one
    end with the same list and the same newest."""
    every = {}
    for gens in lists:
        for gen in clean_gens(gens):
            every.setdefault(gen["p"], gen)
    return sorted(every.values(), key=lambda g: (g["at"], g["p"]))[-KEEP:]


def clean_cameras(cams) -> dict:
    """{device id: gens} of a group or a copy, valid only."""
    out = {}
    for device_id, gens in (cams if isinstance(cams, dict) else {}).items():
        gens = clean_gens(gens)
        if valid_id(device_id) and gens and len(out) < MAX_CAMERAS:
            out[device_id] = gens
    return out


def new_gen(clock, after=()) -> dict:
    """A new password, later than every one in `after` (two made within one second still sort newest last)."""
    at = max([int(clock())] + [int(g.get("at") or 0) + 1 for g in after if isinstance(g, dict)])
    return {"p": new_password(), "at": at}


def change_command(password: str) -> str:
    if not password or any(c not in ALLOWED for c in password):
        raise ValueError("password")
    return (
        f"printf 'root:%s\\n' '{password}' | chpasswd 2>/dev/null"
        f" || printf '%s\\n%s\\n' '{password}' '{password}' | passwd root >/dev/null 2>&1"
    )


class CameraPasswords(QObject):
    """The cameras' hidden passwords. Put on a camera only by «Підготовка камери» (camera_prepare), on the ground."""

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
        # This PC's own key (station_ssh_key.PC_KEY_NAME): what a camera with station lists holds under this station's
        # name. Tried first; the account's key after it (a camera not written yet, or one of the account's own).
        self.pc_key = None
        # Set by main: in a group, the group's server gives a camera (device id) or every camera ('') a new password
        # (group_runtime.rotate_camera_password; blocking, called from a worker thread). None outside a group.
        self.group_rotate = None
        self._shell, self._fallback = shell, fallback
        self._on_change = on_change
        self._clock = clock
        self._group_network = group_network  # the group's main network while the station is in one, else ''
        self._lock = threading.RLock()
        self._reads = threading.local()  # _unread_keys
        self._set.connect(self._done)
        changed = getattr(devices, "changed", None)
        if changed is not None and hasattr(changed, "connect"):
            changed.connect(self.changed)  # «N з M камер» follows cameras added or archived

    # --- Credential Manager --------------------------------------------------------------------------
    @property
    def available(self):
        return bool(getattr(self._vault, "available", False))

    def _get(self, key) -> dict:
        if not self.available:
            return {}
        unread = self._unread_keys()
        try:
            raw = self._vault.get(key)
        except Exception:  # noqa: BLE001 - not known what is stored; the old logins still work
            unread.add(key)
            return {}
        unread.discard(key)
        try:
            value = json.loads(bytes(raw).decode("utf-8")) if raw else {}
        except Exception:  # noqa: BLE001 - a broken record = nothing stored
            return {}
        return value if isinstance(value, dict) else {}

    def _unread_keys(self) -> set:
        """The records this thread's last read of did not succeed: «{}» is then no answer, and nothing made from it
        is written over what is stored (``_put``)."""
        if not hasattr(self._reads, "unread"):
            self._reads.unread = set()
        return self._reads.unread

    def _put(self, key, value) -> bool:
        if key in self._unread_keys():
            return False
        try:
            self._vault.put(key, json.dumps(value).encode("utf-8"))
        except Exception:  # noqa: BLE001 - not stored = not changed on any camera either
            return False
        return True

    def _station_gens(self) -> list:
        return clean_gens(self._get(STATION).get("gens"))

    def _group(self) -> dict:
        """The group's record while the station is in that group, else {}."""
        network = self._group_network() or ""
        record = self._get(GROUP)
        return record if network and record.get("net") == network else {}

    def _group_gens(self) -> list:
        return clean_gens(self._group().get("gens"))

    def _group_camera(self, device_id) -> list:
        return clean_gens((self._group().get("cams") or {}).get(device_id)) if device_id else []

    def _legacy(self) -> list:
        """The old shared passwords (one for all cameras before 2026-12-21), newest first: logins only."""
        out = []
        own = self._get(OWN).get("p")
        for password in [own] + [g["p"] for g in reversed(self._group_gens())]:
            if valid(password) and password not in out:
                out.append(password)
        for gen in reversed(self._station_gens()):
            if gen["p"] not in out:
                out.append(gen["p"])
        return out

    def _camera(self, device_id) -> dict:
        record = self._get(PREFIX + device_id) if valid_id(device_id) else {}
        return {
            k: v for k, v in record.items() if k in ("gens", "on", "onAt", "at", "login", "pass", "passAt", "passOld")
        }

    def _camera_gens(self, device_id) -> list:
        return clean_gens(self._camera(device_id).get("gens"))

    def _put_camera(self, device_id, record) -> bool:
        return valid_id(device_id) and self._put(PREFIX + device_id, record)

    def _gens(self, device_id) -> list:
        """This camera's passwords, newest first: the group's for it, its own on this PC, then the old shared ones."""
        out = []
        for gen in reversed(self._group_camera(device_id)):
            out.append(gen["p"])
        for gen in reversed(self._camera_gens(device_id)):
            if gen["p"] not in out:
                out.append(gen["p"])
        return out + [p for p in self._legacy() if p not in out]

    def target(self, device_id, create=True) -> str:
        """The password this camera should have now: the group's for it in a group, else its own (made and stored
        first when there is none; '' without Credential Manager)."""
        device_id = str(device_id or "")
        if not valid_id(device_id):
            return ""
        group = self._group_camera(device_id)
        if group:
            return group[-1]["p"]
        if self._group_network() and GROUP in self._unread_keys():
            return ""  # the group may have one for it: not known now
        with self._lock:
            record = self._camera(device_id)
            gens = clean_gens(record.get("gens"))
            if gens:
                return gens[-1]["p"]
            if not create or not self.available:
                return ""
            record["gens"] = [new_gen(self._clock)]
            return record["gens"][0]["p"] if self._put_camera(device_id, record) else ""

    def _rotate_local(self, device_id) -> bool:
        """A new password for this camera on this PC (stored before any camera is changed); a new cloud pass too."""
        with self._lock:
            record = self._camera(device_id)
            mine = clean_gens(record.get("gens"))
            gens = mine + [new_gen(self._clock, mine + self._group_camera(device_id))]
            record["gens"] = gens[-KEEP:]
            if camera_pass.valid(record.get("pass")):
                self._new_pass(record)
            return self._put_camera(device_id, record)

    # --- the camera's pass to the cloud (camera_pass) -------------------------------------------------------
    def _new_pass(self, record):
        old = [p for p in record.get("passOld") or [] if camera_pass.valid(p)]
        if camera_pass.valid(record.get("pass")):
            old.append(record["pass"])
        record["pass"] = camera_pass.new_pass()
        record["passAt"] = int(self._clock())
        record["passOld"] = old[-KEEP_PASSES:]

    def cloud_pass(self, device_id, create=True) -> dict:
        """The camera's pass to the cloud: {current, previous: this account's earlier ones}; made and stored first
        when there is none ({} without Credential Manager or for a bad id)."""
        device_id = str(device_id or "")
        if not valid_id(device_id) or not self.available:
            return {}
        with self._lock:
            record = self._camera(device_id)
            if not camera_pass.valid(record.get("pass")):
                if not create:
                    return {}
                self._new_pass(record)
                if not self._put_camera(device_id, record):
                    return {}
            previous = [p for p in record.get("passOld") or [] if camera_pass.valid(p)]
            return {"current": record["pass"], "previous": previous}

    def _ids(self, archived=False) -> list:
        return [
            str(x.get("id") or "")
            for x in getattr(self._devices, "items", None) or []
            if valid_id(str(x.get("id") or "")) and (archived or not x.get("archived"))
        ]

    # --- the group (group_runtime) ---------------------------------------------------------------------
    def set_group(self, network, body) -> bool:
        """The group's passwords from the group's server: {gens: the old shared ones, cameras: {id: gens}} (an older
        server sends the gens list only). True when they changed."""
        if isinstance(body, list):
            body = {"gens": body}
        if not network or not isinstance(body, dict) or not self.available:
            return False
        gens, cams = clean_gens(body.get("gens")), clean_cameras(body.get("cameras"))
        if not gens and not cams:
            return False
        record = self._get(GROUP)
        if record.get("net") == network:
            # A password the server dropped stays a login here (a camera may still have it).
            old = clean_cameras(record.get("cams"))
            cams = {k: merge_gens(old.get(k), v) if old.get(k) else v for k, v in cams.items()}
            gens = merge_gens(record.get("gens"), gens)
            if clean_gens(record.get("gens")) == gens and old == cams:
                return False
        if not self._put(GROUP, {"net": network, "gens": gens, "cams": cams}):
            return False
        self.changed.emit()
        return True

    def group_proposals(self) -> dict:
        """The passwords of this station's cameras the group's server does not have yet (it keeps the first one)."""
        known = self._group().get("cams") or {}
        out = {}
        for device_id in self._ids():
            gens = self._camera_gens(device_id)
            if gens and device_id not in known:
                out[device_id] = gens[-1:]
        return out

    # --- changes -----------------------------------------------------------------------------------------
    def rotate_camera(self, device_id) -> bool:
        """«Втрачено» (camera_lost): only this camera knew its own password: a new one for it (stored now; it gets it
        on the ground if it is ever taken back). In a group the group's server makes it. Blocking: call it in a
        thread."""
        device_id = str(device_id or "")
        if not valid_id(device_id) or not self.available:
            return False
        ok = self._rotate_local(device_id)
        if self.group_rotate is not None and self._group_network():
            ok = bool(self.group_rotate(device_id)) and ok
        self.changed.emit()
        return ok

    def rotate_all(self) -> bool:
        """«Вийти на всіх інших ПК»: a new password for every camera (the other PCs knew them all); stored before any
        camera is changed, each camera gets its own at its next check on the ground. The older ones stay logins, so
        no camera is locked out. Blocking in a group (its server makes the group cameras' ones)."""
        if not self.available:
            return False
        ok = not self.rotate_own()[1]
        return self.rotate_group() and ok

    def rotate_own(self, only=None) -> tuple:
        """This PC's part of ``rotate_all``, of these cameras only when ``only`` is given: (the cameras asked for, those
        whose new password the key store did not take)."""
        asked = [x for x in self._ids(archived=True) if only is None or x in only]
        refused = [x for x in asked if not (self.available and self._rotate_local(x))]
        self.changed.emit()
        return asked, refused

    def rotate_group(self) -> bool:
        """The group's part of ``rotate_all``: its server makes the group cameras' ones. Blocking."""
        ok = self.group_rotate is None or not self._group_network() or bool(self.group_rotate(""))
        self.changed.emit()
        return ok

    @Slot(str)
    def rotate(self, device_id):
        """A lost camera taken back from the archive: a new password of its own, put on it at its next check."""
        device_id = str(device_id or "")
        if valid_id(device_id) and self.available and self._rotate_local(device_id):
            self.changed.emit()

    # --- logins ---------------------------------------------------------------------------------------
    def device_for(self, host) -> str:
        """The saved camera this address belongs to (its LAN address, a tunnel one, or where its agent answers now); a
        camera still being prepared counts too, an archived one never."""
        host = str(host or "").strip()
        if not host:
            return ""
        device_at = getattr(self._connections, "device_at", None)
        if callable(device_at):
            return device_at(host)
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
        password of this camera, newest first, then the old shared ones."""
        out = []
        record = self._camera(device_id)
        on, login = record.get("on"), record.get("login")
        for password in ([on] if valid(on) else []) + ([login] if known_login(login) else []) + self._gens(device_id):
            if (USER, password) not in out:
                out.append((USER, password))
        return out

    def logins(self, host) -> list:
        """SSH: a camera that has a password of the station's is logged into only with those (no factory password
        tried). Otherwise the factory ones too."""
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

    def _listed(self, device_id) -> bool:
        """This camera holds the group's station lists, so it knows this PC by its own key."""
        items = getattr(self._devices, "items", None) or []
        item = next((x for x in items if x.get("id") == device_id), {}) if device_id else {}
        prepared = (item.get("openipcIdentity") or {}).get("prepared") or {}
        return (prepared.get("peers") or {}).get("state") in ("ok", "same")

    def key_logins(self, device_id="") -> list:
        """The station's keys as the only logins ([] without them), the one this camera is known to take first: each
        refused one costs the single-core camera a whole SSH handshake. This PC's own key goes first only on a camera
        with station lists (it may have dropped the account's); any other knows the account's."""
        key = self._key()
        own = self.pc_key.login() if self.pc_key is not None else None
        order = [own, key] if self._listed(device_id) else [key, own]
        return [("root", k) for k in order if k] + self._old_logins()

    def key_unreadable(self) -> bool:
        """Windows does not give the station every key of its own to the cameras (nor lets it make one): one read before
        its store failed may be there, and the camera takes another."""
        keys = [key for key in (self.ssh_key, self.pc_key) if key is not None]
        return self.ssh_key is not None and not all(key.login() for key in keys)

    def _old_logins(self) -> list:
        old = getattr(self.ssh_key, "old_logins", None)
        return [("root", k) for k in old()] if callable(old) else []

    def refind_logins(self, device_id, key_only=False) -> list:
        """The logins for the camera just flashed, wherever it answers (camera_refind): by the record, not by the
        address it answers at (a new DHCP address belongs to no record yet). Uhiles (or key_only: an update from
        Uhiles to Uhiles keeps its keys): the station's key only."""
        device_id = str(device_id or "")
        if key_only:
            return self.key_logins(device_id)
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
            return self.key_logins(device_id)
        return [*out, *([("root", key)] if key else []), *self._old_logins()]

    def has_own(self, device_id) -> bool:
        return valid(self._camera(device_id).get("on"))

    def shell_logins(self, host) -> list:
        """The logins of the tools that open one shell (the controls, the flight controller's link, the dish): our
        firmware: every key of the station's, the likeliest first ([] without any); other cameras: one login. An
        address of no saved camera: it may be ours at a new address, so the keys go before that one login."""
        device_id = self.device_for(host)
        if self._runs_ours(device_id):
            return camera_setup.key_taken_first(host, self.key_logins(device_id))
        out = self.own(device_id) or [tuple(x) for x in self._fallback() if x and x[1]] or [(USER, "")]
        keys = [] if device_id else camera_setup.key_taken_first(host, self.key_logins())
        return keys + out[:1]

    def shell_opener(self, known_hosts):
        """``open(host)`` -> one SSH session, for Starlink, the camera's features, the agent, the photo, the logs."""

        def open_shell(host):
            logins = self.shell_logins(host)
            if not logins:  # our firmware without the station's key: no password is ever tried there
                raise camera_setup.SetupError("no-access")
            (username, password), *others = logins
            return camera_setup.CameraShell(host, username, password, known_hosts, other_logins=others)

        return open_shell

    def first_login(self, host):
        """The first of them, or None (our firmware without the station's key)."""
        return next(iter(self.shell_logins(host)), None)

    # --- copies (station_backup, 🔒 part only) ------------------------------------------------------------
    def export(self) -> dict:
        """For the 🔒 part of a copy: every camera's passwords and which one it has (the old shared ones too)."""
        cameras = {}
        for device_id in self._ids(archived=True):
            record = self._camera(device_id)
            kept = {"gens": clean_gens(record.get("gens"))} if clean_gens(record.get("gens")) else {}
            if valid(record.get("on")):
                kept["on"] = record["on"]
            if kept:
                cameras[device_id] = kept
        gens = self._station_gens()
        return {"station": gens, "cameras": cameras} if gens or cameras else {}

    def restore(self, passwords) -> int:
        """From a copy: passwords this PC does not hold yet are added (as older ones where it has its own)."""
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
            for device_id, value in list(cameras.items())[:MAX_CAMERAS]:
                if not valid_id(device_id):
                    continue
                value = {"on": value} if isinstance(value, str) else value  # a copy made before 2026-12-21
                if not isinstance(value, dict):
                    continue
                record = self._camera(device_id)
                mine = clean_gens(record.get("gens"))
                theirs = [g for g in clean_gens(value.get("gens")) if g["p"] not in [x["p"] for x in mine]]
                on = value.get("on")
                if not theirs and not (valid(on) and not valid(record.get("on"))):
                    continue
                if theirs:
                    # Older ones only: a password this PC made stays the camera's newest.
                    record["gens"] = (theirs + mine)[-KEEP:] if mine else theirs
                if valid(on) and not valid(record.get("on")):
                    record.update(on=on, onAt=int(self._clock()))
                if self._put_camera(device_id, record):
                    added += 1
        if added:
            self.changed.emit()
        return added

    # --- the cloud account (cloud_station) -------------------------------------------------------------
    def cloud_items(self, device_ids) -> dict:
        """Service secrets of the owner's account: the old shared passwords and each of these cameras' own."""
        out = {}
        gens = self._station_gens()
        if gens:
            out["secret:camera-station"] = sorted(gens, key=lambda g: (g["at"], g["p"]))
        for device_id in device_ids:
            if not valid_id(device_id):
                continue
            record = self._camera(device_id)
            kept = {"gens": sorted(clean_gens(record.get("gens")), key=lambda g: (g["at"], g["p"]))}
            if not kept["gens"]:
                del kept["gens"]
            if valid(record.get("on")):
                kept["on"] = record["on"]
                kept["onAt"] = int(record.get("onAt") or record.get("at") or 0)
            if known_login(record.get("login")):
                kept["login"] = record["login"]
            if camera_pass.valid(record.get("pass")):
                kept["pass"] = record["pass"]
                kept["passAt"] = int(record.get("passAt") or 0)
                kept["passOld"] = [p for p in record.get("passOld") or [] if camera_pass.valid(p)][-KEEP_PASSES:]
            if kept:
                out["secret:camera-on:" + device_id] = kept
        return out

    @staticmethod
    def _merge_pass(record, value):
        """The newer pass wins (by passAt); every pass either side had stays a «previous» one."""
        theirs, mine = value.get("pass"), record.get("pass")
        at = value.get("passAt") if isinstance(value.get("passAt"), int) else 0
        old = [p for p in (record.get("passOld") or []) + list(value.get("passOld") or []) if camera_pass.valid(p)]
        newer = (at, str(theirs)) > (int(record.get("passAt") or 0), str(mine))  # same second: the same one on every PC
        if camera_pass.valid(theirs) and theirs != mine and (not camera_pass.valid(mine) or newer):
            if camera_pass.valid(mine):
                old.append(mine)
            record.update({"pass": theirs, "passAt": at})
        elif camera_pass.valid(theirs) and theirs != mine:
            old.append(theirs)
        current = record.get("pass")
        kept = []
        for p in old:
            if p != current and p not in kept:
                kept.append(p)
        if kept:
            record["passOld"] = kept[-KEEP_PASSES:]

    def cloud_apply(self, key, value) -> bool:
        """A record of the account from another PC. Passwords are only added: none this PC knows is dropped."""
        if not self.available:
            return False
        if key == "secret:camera-station":
            with self._lock:
                gens = merge_gens(value, self._station_gens())
                ok = bool(gens) and self._put(STATION, {"gens": gens})
        elif key == "secret:camera-own" and isinstance(value, dict):
            # The owner's own password of an older station: an older login only.
            ok = not valid(value.get("p")) or self._keep_old(value["p"])
        elif key.startswith("secret:camera-on:") and isinstance(value, dict):
            device_id = key[len("secret:camera-on:") :]
            if not valid_id(device_id):
                return False
            with self._lock:
                record = self._camera(device_id)
                record["gens"] = merge_gens(record.get("gens"), value.get("gens"))
                on, mine = value.get("on"), record.get("on")
                at = int(value.get("onAt") or 0) if str(value.get("onAt") or "0").isdigit() else 0
                if valid(on) and on != mine and (not valid(mine) or at >= int(record.get("onAt") or 0)):
                    if valid(mine) and mine not in [g["p"] for g in record["gens"]]:
                        record["gens"] = merge_gens(record["gens"], [{"p": mine, "at": 0}])
                    record.update(on=on, onAt=at)
                if known_login(value.get("login")) and not known_login(record.get("login")):
                    record["login"] = value["login"]
                self._merge_pass(record, value)
                if not record["gens"]:
                    del record["gens"]
                ok = self._put_camera(device_id, record)
        else:
            return False
        if ok:
            self.changed.emit()
        return ok

    def _keep_old(self, password) -> bool:
        """An old shared password stays a login (a camera may still have it)."""
        with self._lock:
            gens = self._station_gens()
            if password in [g["p"] for g in gens]:
                return True
            return self._put(STATION, {"gens": ([{"p": password, "at": 0}] + gens)[-KEEP:]})

    def forget(self, device_id):
        """A camera deleted from the archive: its passwords leave this PC."""
        if not valid_id(device_id) or not self.available:
            return
        try:
            self._vault.delete(PREFIX + device_id)
        except Exception:  # noqa: BLE001 - nothing stored, or the vault is not reachable now
            return
        self.changed.emit()

    def flashed_stock(self, device_id):
        """«Повернути стандартну прошивку»: the wipe took the camera's password; its passwords stay logins, it gets a
        new one only after a person sets one on its page (its note «on» is dropped)."""
        if not valid_id(device_id) or not self.available:
            return
        with self._lock:
            record = self._camera(device_id)
            if record.pop("on", None) is not None:
                record.pop("onAt", None)
                self._put_camera(device_id, record)
        self.changed.emit()

    def claim_password(self, device_id) -> str:
        """The password a person types ONCE on a new camera's own first-setup page (the official OpenIPC firmware
        since 2026-12 has no factory password, and only a person may accept its licence): this camera's own,
        stored before it is shown ('' without Credential Manager). The station flashes Uhiles right after, which
        takes the station's key only."""
        return self.target(device_id) if device_id else ""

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
        this camera only to log in («Підготовка» then puts the camera's own hidden one on it), 'refused',
        'unreachable' or 'no-vault'."""
        if not valid_id(str(device_id or "")) or not known_login(password):
            return "refused"
        if not self.available:
            return "no-vault"
        state = self._try(host, password)
        if state == "ok":
            with self._lock:
                record = self._camera(device_id)
                record["login"] = password
                if not self._put_camera(device_id, record):
                    return "no-vault"
        return state

    def own_state(self, device_id, host) -> str:
        """'ok', 'stale' (takes an older password: its own now), 'refused' (reflashed or reset) or 'unreachable'."""
        on = self._camera(device_id).get("on")
        if not valid(on) or self._runs_ours(device_id):
            return "ok"  # Uhiles takes the station's key only: a password tried there is only a refused login
        state = self._try(host, on)
        if state == "ok" and on != self.target(device_id):
            return "stale"
        return state

    def ensure_now(self, device_id, host) -> bool:
        """«Підготовка камери» and the 5-minute check (blocking, in a thread, on the ground): the camera's own
        password works on it afterwards."""
        if not self.available:
            return False
        new = self.target(device_id)
        if not new:
            return False
        if self._try(host, new) != "ok":
            old = [x for x in self.own(device_id) if x[1] != new]
            old += [tuple(x) for x in self._fallback() if tuple(x) not in old]

            def apply(session):
                code, _ = session.run(change_command(new))
                return {"state": "changed" if code == 0 else "failed"}

            result = camera_setup.with_camera(host, old, self._shell, apply)
            if result.get("state") != "changed":
                return False
            # Refused a moment ago (before the change): tried again at once, not after the refusal pause.
            forget = getattr(camera_setup, "forget_refused", None)
            if callable(forget):
                forget(host, USER, new)
            if self._try(host, new) != "ok":
                return False
        record = self._camera(device_id)
        if record.get("on") != new or "login" in record:
            with self._lock:
                record = self._camera(device_id)
                record.pop("login", None)  # a typed password is used once, then forgotten
                record.update(on=new, onAt=int(self._clock()), at=int(self._clock()))
                if not self._put_camera(device_id, record):
                    return False
            self._set.emit(device_id)
        return True

    def _done(self, device_id):
        self.changed.emit()
        if self._on_change is not None:
            self._on_change(device_id)

    @Property("QVariantMap", notify=changed)
    def coverage(self):
        """«Акаунт» → «Паролі камер»: {on: cameras that already have their own current password, total: cameras that
        take a password, keyOnly: cameras on Uhiles (the station's key, no password)}. A camera still on an older
        one gets its own by itself at its next check on the ground (camera_prepare, every 5 minutes)."""
        on = total = key_only = 0
        for item in getattr(self._devices, "items", None) or []:
            device_id = item.get("id", "")
            if not device_id or item.get("archived"):
                continue
            if self._runs_ours(device_id):
                key_only += 1
                continue
            total += 1
            current = self.target(device_id, create=False)
            on += bool(current) and self._camera(device_id).get("on") == current
        return {"on": on, "total": total, "keyOnly": key_only}

    @Property(int, notify=changed)
    def count(self):
        return len((self.export() or {}).get("cameras") or {})

    def newest_change(self) -> int:
        """When a camera last got a password no copy may hold yet (data_transfer: «make a copy»)."""
        newest = max((g["at"] for g in self._station_gens()), default=0)
        for device_id in self._ids(archived=True):
            record = self._camera(device_id)
            newest = max([newest, int(record.get("onAt") or 0)] + [g["at"] for g in clean_gens(record.get("gens"))])
        return newest
