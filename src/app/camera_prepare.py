"""«Підготовка камери» (owner, 2026-12-05: option «А»): right after a camera with OpenIPC is found — after flashing,
or any camera the station saved but has not prepared yet — the station prepares it by itself, in one go:

1. the cameras' one password (camera_passwords, owner 2026-12-06 «Б»: the station's, in a group the group's);
2. our agent's program on the camera (started per session by camera_agent, never at boot: its key lives in RAM),
   and ZeroTier when the camera has none (camera_zerotier: our 1.14.2 build, started at boot; never blocks the rest);
3. the guard and the «forget at power-off» script (camera_guard), then the FPV settings (camera_fpv);
4. writes the station's id for the camera onto it (camera_identity: /etc/uhyliant-id, read back) and notes its MAC
   addresses, so a search knows it whatever its address; a camera that answers with another saved camera's id
   gives the two records their right addresses, one named first by another station keeps that id;
5. checks that the camera's video answers (RTSP), then each part, and puts the camera on the home screen (owner: «пристрої з агентом автоматично додаються на
   головний екран»). The group's ZeroTier network is joined by the group's own flow once it is there.

Our own firmware (own_firmware) has all of it in its image: only checked; its WireGuard key goes
onto the group's hub (this PC, or the group server's PC for a member's station) and the hub's key and addresses onto the
camera (wireguard_hub), told again when the hub's addresses change.

A camera with the official OpenIPC firmware (2026-12+) that has no password yet («needs-claim»: its page sends to
/setup.html) gets nothing: a person sets the station's password there first («Додавання камери», camera_claim).

Only a camera this station flashed from scratch (or, in a group, a station of the group did) is prepared (owner,
2026-12-05; flash_mark): step 0 reads the camera's signed mark; a camera without a mark this station trusts gets
nothing installed and says «Камеру треба прошити цією станцією» (camera_reflash flashes it over the network, else
the adapter/programmer panel). Right after the station's own flash the camera comes back wiped and the mark is
written onto it here, before anything else.

«Додавання камери» (owner, 2026-12-05, option «А»): only cameras already added are prepared by themselves (on the
home screen: «ready», or «adding» while the window adds one). A camera a search found waits in «Пристрої» with
«Додати»; the window (camera_add) asks for it here (drive) and decides each retry itself. An added camera that
lost the station's trust (no mark, a foreign one) goes back to «Пристрої» («found»).

A camera of ours on an OLDER build of the pinned family (firmware_pin.update_for: ours or the official one) stays on the
home screen (owner, 2026-12-07 «Б»): «Є нова прошивка vX · Оновити», flight waits (blockFor state «update»), and one
«Оновити» (camera_add.update) flashes the pinned build of the same family; a foreign or newer build goes to «Пристрої».

Never while the drone is known armed; an agent already running on the camera (it may fly the drone) is left alone.
A camera reflashed later is prepared again: devices drops «prepared» when its firmware build changes, and every
5 minutes the station checks that a prepared camera still takes its own password (a camera reset to the factory
password is prepared again). «Обладнання» → «Камера» → «Підготувати ще раз» does it by hand.
"""

from __future__ import annotations

import hashlib
import ipaddress
import socket
import threading
import time

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot

import camera_agent
import camera_fpv
import camera_guard
import camera_identity
import camera_refind
import camera_setup
import camera_zerotier
import firmware_pin
import own_firmware
import flash_mark
import wireguard_hub

# Our firmware's own parts (fpv-uhyliant-firmware): the agent, the guard and «forget at power-off» in the image.
OURS_CHECK = "[ -x /usr/bin/uhagent ] && [ -x /usr/bin/uhguard ] && [ -x /etc/init.d/S01uhforget ]"
VERSION = 3  # 2: the FPV settings (camera_fpv); 3: ZeroTier installed by the station (camera_zerotier)
CHECK_MS = 10_000
RETRY_S = 60.0
RECHECK_S = 300.0
RTSP_PORT = 554
RTSP_PATH = "/stream=0"

TEXT = {
    "working": "Готую камеру: пароль, агент, сторож…",
    "failed": "Не вдалося підготувати камеру. Спробую ще раз за хвилину.",
    "no-video": "Камера не віддає відео. Спробую ще раз за хвилину.",
    "no-access": "Не вдалося увійти на камеру: пароль не заводський (її підготувала інша станція або її видалено з архіву). Перепрошийте її: «Пристрої» → «Прошити через адаптер».",
    "archived-other": "На цій адресі відповідає камера з архіву. Перевірте, яка камера тут увімкнена.",
    "needs-flash": "Камеру треба прошити цією станцією",
    "needs-claim": "Камера чекає першого налаштування: «Пристрої» → «Додати»",
    "elsewhere": "Камера не відповідає на своїй адресі (там інший пристрій або нікого): шукаю її.",
}
# Why a camera needs flashing, for the hint under «Камеру треба прошити цією станцією».
FLASH_REASON = {
    "none": "На камері немає мітки, що її прошила ця станція.",
    "foreign": "Камеру прошила інша станція, не з вашої групи.",
    "forged": "Мітка на камері пошкоджена або скопійована з іншої камери.",
    "no-access": "Станція не може увійти на камеру: пароль не її.",
    "unsafe": "Камера відповідає іншим ключем, ніж раніше: її перепрошили не ми.",
    "firmware": "Прошивка не перевірена: на камері не та версія, яку ставить станція.",
    "update": "На камері старіша версія прошивки, ніж ставить станція.",
}


def rtsp_answers(host, port=RTSP_PORT, path=RTSP_PATH, timeout=3.0) -> bool:
    """The camera's video service answers for its main stream: DESCRIBE gives a video description (or asks for a
    login, which also means the stream is there)."""
    url = f"rtsp://{'[' + host + ']' if ':' in host else host}:{port}{path}"
    request = f"DESCRIBE {url} RTSP/1.0\r\nCSeq: 1\r\nAccept: application/sdp\r\n\r\n".encode()
    try:
        with socket.create_connection((host, port), timeout=timeout) as sock:
            sock.settimeout(timeout)
            sock.sendall(request)
            data = b""
            while len(data) < 8192:
                chunk = sock.recv(4096)
                if not chunk:
                    break
                data += chunk
                if data.startswith(b"RTSP/1.0 401") or b"m=video" in data:
                    break
    except OSError:
        return False
    return data.startswith(b"RTSP/1.0 401") or (data.startswith(b"RTSP/1.0 200") and b"m=video" in data)


def _private(host) -> bool:
    try:
        return ipaddress.ip_address(str(host)).is_private
    except ValueError:
        return False


class CameraPreparation(QObject):
    changed = Signal()
    _finished = Signal(str, "QVariantMap")
    _rechecked = Signal(str, str)
    _stamped = Signal(str, "QVariantMap")
    _wg_synced = Signal(str, "QVariantMap")
    # For «Додавання камери»: (device id, "checked" = the camera is trusted and preparation starts, "video").
    progress = Signal(str, str)

    def __init__(
        self,
        devices,
        passwords,
        shell,
        armed=lambda: None,
        group_active=lambda: False,
        binary=camera_agent.BINARY,
        zerotier_binary=camera_zerotier.BINARY,
        host_for=None,
        video_check=rtsp_answers,
        clock=time.monotonic,
        run_async=True,
        timer=True,
        marks=None,
        forget_host=lambda host: None,
        busy=lambda device_id: False,
        setup_check=lambda host: None,
        is_virtual=lambda host: False,
        wireguard=None,
        neighbours=camera_identity.neighbour_macs,
    ):
        super().__init__()
        self._neighbours = neighbours
        self._devices, self._passwords, self._shell = devices, passwords, shell
        self._armed, self._group_active = armed, group_active
        self._binary = binary
        self._zerotier_binary = zerotier_binary
        self._host_for, self._video_check = host_for, video_check
        self._clock = clock
        self._marks, self._forget_host, self._busy_for = marks, forget_host, busy
        # The official OpenIPC firmware (2026-12+) waits for a person on its own page first (route_discovery).
        self._setup_check = setup_check
        # The virtual camera's own test build counts as pinned only for a camera that answers as virtual.
        self._is_virtual = is_virtual
        # Our firmware flies over the internet through the group's WireGuard hub (wireguard_hub): the camera's key
        # is added there and the hub's addresses written onto the camera; told again when they change.
        self._wireguard = wireguard
        self._wg_next = {}  # device id -> not before (the hub's addresses not written yet)
        self._flash = {}  # device id -> {"way": "network" / "adapter", "reason": ...} while it needs flashing
        self._checked = {}  # device id -> when its own password was last checked
        # Our / the official pinned family on an OLDER build (owner, 2026-12-07 «Б»): the camera stays on the home
        # screen, flight waits, one «Оновити» (camera_add.update) flashes the pinned build of the same family.
        self._updates = {}  # device id -> firmware_pin.update_for(...)
        self._seen_update = {}  # device id -> what the 5-minute check found (from its thread)
        self._run_async = run_async
        self._busy = ""
        self._states = {}  # device id -> "working" / "failed" / "no-access"
        self._next = {}  # device id -> not before (after a failure)
        self._finished.connect(self._done)
        self._rechecked.connect(self._recheck_done)
        self._stamped.connect(self._stamp_done)
        self._wg_synced.connect(self._wg_done)
        self._stamp_next = {}  # device id -> not before (a prepared camera whose id is not on it yet)
        self._driven = set()  # cameras «Додавання камери» adds right now: it decides every retry
        self._timer = QTimer(self)
        self._timer.setInterval(CHECK_MS)
        self._timer.timeout.connect(self.check)
        if timer:
            self._timer.start()
            QTimer.singleShot(3000, self.check)
        devices.changed.connect(self._soon)

    @Property("QVariantMap", notify=changed)
    def states(self):
        return dict(self._states)

    @Slot(str, result=str)
    def stateText(self, device_id):
        return TEXT.get(self._states.get(device_id, ""), "")

    @Slot(str, result="QVariantMap")
    def preparedFor(self, device_id):
        """What «Підготовка камери» put on this camera (for «Обладнання»)."""
        item = next((x for x in self._devices.items if x.get("id") == device_id), {})
        return dict((item.get("openipcIdentity") or {}).get("prepared") or {})

    @Slot(str, result="QVariantMap")
    def flashFor(self, device_id):
        """{} or, for a camera that must be flashed by this station first: {way: "network" (the station can flash
        it over the network) / "adapter" (only a USB-UART adapter or a programmer), reason (text), code}."""
        return dict(self._flash.get(str(device_id or ""), {}))

    @Slot(str, result="QVariantMap")
    def updateFor(self, device_id):
        """{} or, for a camera of ours on an older build of the pinned family: {family, from, to, label}."""
        return dict(self._updates.get(str(device_id or ""), {}))

    def armed_now(self) -> bool:
        return self._armed() is True

    @Slot(str, result="QVariantMap")
    def blockFor(self, device_id):
        """Why «Почати політ» waits for this camera (owner, 2026-12-05 «менше кнопок»: the flight screen only gets
        a prepared camera). {} = nothing to wait for: prepared, or a camera the station does not prepare (not in
        its own network, no agent in this build). Otherwise {state: "working" / "failed" / "no-video" /
        "no-access", text, problem}. A flight controller is never needed for this."""
        device_id = str(device_id or "")
        item = next((x for x in self._devices.items if x.get("id") == device_id), None)
        if item is None or not self.needs(item) or not _private(self._host(item)) or not self._binary.is_file():
            return {}
        state = self._states.get(device_id, "") or "working"
        update = self._updates.get(device_id)
        if update and device_id not in self._driven:
            # Flight waits for the update (owner, 2026-12-07 «Б»); the card offers «Оновити».
            text = f"Є нова прошивка {update.get('label', '')} · Оновити"
            return {"state": "update", "text": text, "problem": False, "update": dict(update)}
        if state == "working":
            return {"state": state, "text": "Готую камеру…", "problem": False}
        out = {"state": state, "text": TEXT.get(state, TEXT["failed"]), "problem": True}
        if device_id in self._flash:
            out.update(flash=self._flash[device_id]["way"], reason=self._flash[device_id]["reason"])
            out["text"] = TEXT["needs-flash"]
        return out

    @Slot(str)
    def drive(self, device_id):
        """«Додавання камери»: check and prepare this camera now (also one not added yet); no retry of its own."""
        self._driven.add(device_id)
        self._next.pop(device_id, None)
        if self._busy != device_id and self._states.pop(device_id, None) is not None:  # an old answer is not this one
            self.changed.emit()
        self._soon()

    def release(self, device_id):
        self._driven.discard(device_id)

    def busy_with(self, device_id) -> bool:
        return self._busy == device_id

    @Slot(str)
    def again(self, device_id):
        """«Підготувати ще раз»."""
        self._next.pop(device_id, None)
        self._devices.unprepare(device_id)
        self._soon()

    def _host(self, item) -> str:
        host = self._host_for(item.get("id", "")) if self._host_for is not None else ""
        return host or str(item.get("host", "")).strip()

    def needs(self, item) -> bool:
        prepared = (item.get("openipcIdentity") or {}).get("prepared") or {}
        if item.get("deviceGroup") != "01" or item.get("archived"):
            return False
        if item.get("id") in self._updates:
            return True  # looked at again until the update is done (or the camera got the pinned build anyway)
        if item.get("onboardingState", "ready") not in ("ready", "adding") and item.get("id") not in self._driven:
            return False
        # Prepared before the flash mark existed (2.0.48+): one reflash by this station (owner, 2026-12-05).
        if prepared.get("v") != VERSION or (self._marks is not None and not prepared.get("flash")):
            return True
        # Checked against the station's pinned firmware (owner, 2026-12-06): another pin = checked again.
        return self._marks is not None and prepared.get("fw") != firmware_pin.TAG

    def _soon(self):
        if not self._busy:
            QTimer.singleShot(500, self.check)

    @Slot()
    def check(self):
        if self._busy or self._armed() is True or not self._binary.is_file():
            return
        now = self._clock()
        for item in self._devices.items:
            device_id, host = item.get("id", ""), self._host(item)
            if not self.needs(item) or not _private(host) or now < self._next.get(device_id, 0):
                continue
            if self._busy_for(device_id):
                continue
            self._busy = device_id
            self._states[device_id] = "working"
            self.changed.emit()
            self._start(self._work, device_id, host)
            return
        # Prepared cameras every 5 min: does each still take its own password (reset or reflashed = prepared again),
        # and is it still on the pinned build (updated by hand = off the home screen)? Never while armed (above).
        for item in self._devices.items:
            device_id, host = item.get("id", ""), self._host(item)
            if item.get("archived") or self.needs(item) or not _private(host):
                continue
            if not (self._passwords.has_own(device_id) or self._marks is not None):
                continue
            if item.get("onboardingState", "ready") != "ready" or not (item.get("openipcIdentity") or {}).get(
                "prepared"
            ):
                continue  # only cameras on the home screen
            if now - self._checked.get(device_id, -1e9) < RECHECK_S:
                continue
            self._busy = device_id
            self._checked[device_id] = now
            self._start(self._recheck, device_id, host)
            return
        # Cameras prepared before the id was written onto them (2.0.48): only the id and the MAC, nothing else.
        for item in self._devices.items:
            device_id, host = item.get("id", ""), self._host(item)
            prepared = (item.get("openipcIdentity") or {}).get("prepared") or {}
            if item.get("archived") or self.needs(item) or not prepared or prepared.get("id") or not _private(host):
                continue
            if now < self._stamp_next.get(device_id, 0):
                continue
            self._busy = device_id
            self._stamp_next[device_id] = now + RETRY_S
            self._start(self._stamp, device_id, host)
            return
        # Our firmware: the hub's key and addresses on the camera (a hub set up later, its public address changed).
        signature = self._wireguard.signature() if self._wireguard is not None and self._wireguard.ready() else ""
        for item in self._devices.items:
            device_id, host = item.get("id", ""), self._host(item)
            prepared = (item.get("openipcIdentity") or {}).get("prepared") or {}
            if not signature or item.get("archived") or self.needs(item) or not prepared.get("ours"):
                continue
            if item.get("onboardingState", "ready") != "ready" or not _private(host):
                continue
            if (prepared.get("wireguard") or {}).get("sig") == signature or now < self._wg_next.get(device_id, 0):
                continue
            self._busy = device_id
            self._wg_next[device_id] = now + RECHECK_S
            self._start(self._wg_sync, device_id, host)
            return

    def _start(self, work, device_id, host):
        if self._run_async:
            threading.Thread(target=work, args=(device_id, host), name="camera-prepare", daemon=True).start()
        else:
            work(device_id, host)

    # --- the camera's id on it (camera_identity) -------------------------------------------------------
    def _identity_logins(self, device_id, host, factory=False):
        """This address's logins, then every other saved camera's own password: a camera that swapped addresses
        with another one takes that one's password, and its id tells which record it is. factory: a camera this
        station has just flashed from scratch (its own password went with the wipe)."""
        out = list(self._passwords.logins(host))
        with_factory = getattr(self._passwords, "with_factory", None)
        if factory and callable(with_factory):
            out += [tuple(x) for x in with_factory(host) if tuple(x) not in out]
        own = getattr(self._passwords, "own", None)
        if callable(own):
            for item in self._devices.items:
                if item.get("id") != device_id and not item.get("archived"):
                    out += [tuple(x) for x in own(item.get("id", "")) if tuple(x) not in out]
        return out

    def _decide(self, device_id, camera_id):
        item = next((x for x in self._devices.items if x.get("id") == device_id), {})
        prepared = bool((item.get("openipcIdentity") or {}).get("prepared"))
        return camera_identity.decide(
            device_id, camera_id, self._devices.items, self._passwords.has_own(device_id), prepared
        )

    def _stamp_session(self, session, device_id, write=True) -> dict:
        """Reads the camera's id and MACs, writes this record's id when it is not there and reads it back."""
        _, out = session.run(camera_identity.READ_COMMAND)
        seen = camera_identity.parse_read(out)
        action, target = self._decide(device_id, seen["cameraId"])
        info = {"action": action, "target": target, "mac": seen["mac"], "macs": seen["macs"], "id": action == "ok"}
        if action == "write" and write:
            session.run(camera_identity.write_command(device_id))
            _, out = session.run(camera_identity.READ_COMMAND)
            info["id"] = camera_identity.parse_read(out)["cameraId"] == device_id
        return info

    def _other_camera(self, device_id, host, info) -> bool:
        """The camera at this record's address is another one: fix the records, prepare nothing here."""
        action, target = info.get("action"), info.get("target", "")
        if action == "adopt":
            self._devices.adopt_id(device_id, target)
            return True
        if action != "other":
            return False
        other = next((x for x in self._devices.items if x.get("id") == target), {})
        if other.get("archived"):
            self._states[device_id] = "archived-other"
            self._next[device_id] = self._clock() + RETRY_S
            return True
        self._devices.take_host(target, host, device_id)
        self._next.pop(target, None)
        self._stamp_next.pop(target, None)
        return True

    def _stamp(self, device_id, host):
        info = {"state": "failed"}
        try:
            answer = camera_setup.with_camera(
                host,
                self._identity_logins(device_id, host),
                self._shell,
                lambda session: dict(self._stamp_session(session, device_id), state="done"),
            )
            info = dict(answer)
        except Exception:  # noqa: BLE001 - tried again in a minute
            info = {"state": "failed"}
        info["host"] = host
        self._stamped.emit(device_id, info)

    def _stamp_done(self, device_id, info):
        self._busy = ""
        info = dict(info)
        if info.get("state") == "done" and not self._other_camera(device_id, info.get("host", ""), info):
            if info.get("id"):
                self._stamp_next.pop(device_id, None)
            self._devices.note_camera_identity(
                device_id, info.get("mac", ""), info.get("macs") or (), {"id": True} if info.get("id") else None
            )
        self.changed.emit()
        self._soon()

    def _recheck(self, device_id, host):
        state = "unreachable"
        try:
            state = self._passwords.own_state(device_id, host) if self._passwords.has_own(device_id) else "ok"
            if state == "stale":
                # Missed a change of the cameras' password («Втрачено»): the current one now, on the ground.
                state = "ok" if self._passwords.ensure_now(device_id, host) else "unreachable"
            if state == "ok" and self._marks is not None:
                answer = camera_setup.with_camera(
                    host,
                    self._passwords.logins(host),
                    self._shell,
                    lambda session: {"state": "done", "release": session.run(firmware_pin.RELEASE_COMMAND)[1]},
                )
                release, virtual = answer.get("release", ""), bool(self._is_virtual(host))
                if answer.get("state") == "done" and not firmware_pin.release_ok(release, virtual=virtual):
                    update = firmware_pin.update_for(release, virtual=virtual)
                    if update:
                        self._seen_update[device_id] = update
                    state = "update" if update else "firmware"
        except Exception:  # noqa: BLE001 - looked at again in 5 minutes
            state = "unreachable"
        finally:
            self._rechecked.emit(device_id, state)

    def recheck_soon(self):
        """Every camera on the home screen is looked at again at the next check (any thread)."""
        self._checked = {}

    def _recheck_done(self, device_id, state):
        self._busy = ""
        if state == "update":
            # Stays on the home screen (owner, 2026-12-07 «Б»): «Є нова прошивка · Оновити», flight waits.
            self._note_update(device_id, self._seen_update.pop(device_id, None) or {"label": ""})
            self.changed.emit()
            return
        if state in ("refused", "firmware") and self._armed() is not True:
            # Prepared again: «firmware» ends in «needs-flash» → «Пристрої» (owner, 2026-12-06).
            self._devices.unprepare(device_id)
        elif state in ("refused", "firmware"):
            self._checked.pop(device_id, None)  # armed meanwhile: looked at again after landing

    def _read_first(self, session, device_id):
        info = self._stamp_session(session, device_id, write=False)
        if self._marks is not None:
            _, out = session.run(flash_mark.READ_COMMAND)
            info.update(flash_mark.parse_read(out))
            # The token the station wrote into U-Boot before its own network flash (camera_refind).
            _, out = session.run(camera_refind.READ_COMMAND)
            info["token"] = str(out or "").strip()
            _, out = session.run(firmware_pin.RELEASE_COMMAND)
            info["release"] = str(out or "")
        return dict(info, state="done")

    def _flash_decision(self, device_id, host, first):
        """Step 0 of a camera that must carry a trusted mark: (trust info for the record, new mark to write) or
        None after emitting why it must be flashed."""
        item = next((x for x in self._devices.items if x.get("id") == device_id), {})
        state = first.get("state")
        if state != "done":
            if state in ("no-access", "unsafe"):
                way = "adapter" if state == "no-access" else "network"
                return {"needs": way, "reason": state}
            return {"failed": True}
        macs = first.get("macs") or []
        mark = first.get("mark") or {}
        trust = self._marks.trust(mark, macs)
        # Only the station's pinned firmware build is accepted (owner, 2026-12-06), whoever flashed the camera.
        virtual = bool(self._is_virtual(host))
        pinned = firmware_pin.release_ok(first.get("release", ""), virtual=virtual)
        if trust in ("own", "group") and not pinned:
            # An older build of the pinned family: one «Оновити» on the home card (owner, 2026-12-07 «Б»).
            update = firmware_pin.update_for(first.get("release", ""), virtual=virtual)
            if update:
                return {"needs": "network", "reason": "update", "update": update}
            return {"needs": "network", "reason": "firmware"}
        if trust in ("own", "group"):
            info = {"trust": trust, "by": flash_mark.station_id(mark.get("pub", "")), "at": int(mark.get("at") or 0)}
            # «Оновити» kept the settings (no wipe): the camera came back with its own mark, the pending flash is done.
            done = self._marks.pending_for(device_id, set(macs) | camera_identity.known_macs(item))
            if done:
                self._marks.drop_pending(done)
            return {"flash": dict(info, grp=str(mark.get("grp", "")))}
        pending = self._marks.pending_for(device_id, set(macs) | camera_identity.known_macs(item))
        # Wiped: no mark, no station id, and the note written just before a network flash is gone too.
        # Our image's first start (S02uhfirstboot) already put this record's id there, from U-Boot's uh_id that only
        # this station wrote before its flash: that id counts as «no id» here.
        ours = own_firmware.is_ours(firmware_pin.parse_release(first.get("release", "")))
        fresh = first.get("action") == "write" or (ours and first.get("action") == "ok")
        wiped = not first.get("raw") and fresh and not first.get("flashing", True)
        # A flash with a token: only the camera holding it is the one flashed (another wiped camera is not).
        same = not pending.get("token") or first.get("token") == pending.get("token")
        if pending and wiped and same and pinned:
            new = self._marks.make(macs)
            if new:
                info = {"trust": "own", "by": flash_mark.station_id(new["pub"]), "at": new["at"], "grp": new["grp"]}
                return {"flash": info, "write": new, "pending": pending}
        return {"needs": "network", "reason": trust}

    def _work(self, device_id, host):
        result = {"v": VERSION, "host": host}
        try:
            item = next((x for x in self._devices.items if x.get("id") == device_id), {})
            pending = (
                self._marks.pending_for(device_id, camera_identity.known_macs(item)) if self._marks is not None else {}
            )
            if pending:
                # The station flashed this camera from scratch: a new SSH key and the factory password are expected.
                self._forget_host(host)
            if self._setup_check(host) is True:
                # No password yet (official OpenIPC since 2026-12): a person sets it on the camera's page, the
                # station gives it (camera_claim through «Додавання камери»). Nothing can be done before.
                result["state"] = "needs-claim"
                if self._on_home(device_id):
                    result.update(self._where(item, host, None))
                self._finished.emit(device_id, result)
                return
            # 0. Which camera answers here (its id on it): another saved one, or one another station named, is
            # not prepared under this record (best effort: one not logged into yet is looked at again in step 2).
            first = camera_setup.with_camera(
                host,
                self._identity_logins(device_id, host, factory=bool(pending)),
                self._shell,
                lambda session: self._read_first(session, device_id),
            )
            if first.get("state") == "done" and first.get("action") in ("other", "adopt"):
                result.update(first, state="identity")
                self._finished.emit(device_id, result)
                return
            new_mark = None
            if self._marks is not None:
                # 0b. Only a camera flashed by this station (or its group) is prepared: nothing is installed else.
                decision = self._flash_decision(device_id, host, first)
                if decision.get("failed"):
                    result["state"] = "failed"
                    self._finished.emit(device_id, result)
                    return
                if decision.get("needs"):
                    result.update(state="needs-flash", flashWay=decision["needs"], flashReason=decision["reason"])
                    if decision.get("update"):
                        result["update"] = decision["update"]
                    elif self._on_home(device_id):
                        result.update(self._where(item, host, first))
                    self._finished.emit(device_id, result)
                    return
                result["flash"] = decision["flash"]
                result["fw"] = firmware_pin.TAG
                new_mark = decision.get("write")
                pending = decision.get("pending") or {}
            self.progress.emit(device_id, "checked")
            # Our own firmware (own_firmware): no password at all (the station's key), and the agent, the guard and
            # «forget at power-off» are in the image; nothing is installed on it, only checked.
            ours = own_firmware.is_ours(firmware_pin.parse_release(first.get("release", "")))
            if ours:
                self._work_ours(device_id, host, result, new_mark, pending)
                return
            # 1. The camera's own password (logs in with the factory one the first time).
            # The station's (in a group: the group's) one password (owner, 2026-12-06: «Б»).
            result["password"] = "own" if self._passwords.ensure_now(device_id, host) else "failed"
            binary = self._binary.read_bytes()
            binary_md5 = hashlib.md5(binary).hexdigest()
            zt_path = self._zerotier_binary
            zt_binary = zt_path.read_bytes() if zt_path is not None and zt_path.is_file() else b""

            def apply(session):
                if new_mark:
                    # 1b. The mark of the station's own flash, first of all (read back).
                    session.run(flash_mark.write_command(new_mark))
                    _, out = session.run(flash_mark.READ_COMMAND)
                    if flash_mark.parse_read(out)["mark"] != new_mark:
                        return {"state": "failed"}
                    self._marks.marked(new_mark)
                    self._marks.drop_pending(pending)
                # 2. The station's id for this camera on it (read back), and its MACs.
                ident = self._stamp_session(session, device_id)
                if ident["action"] in ("other", "adopt"):
                    return dict(ident, state="identity")
                # 3. Our agent's program, unless an agent runs there now (it may be flying the drone).
                code, _ = session.run("pidof uhagent >/dev/null")
                running = code == 0
                if not running:
                    _, out = session.run(f"md5sum {camera_agent.AGENT} 2>/dev/null | cut -d' ' -f1")
                    if str(out).strip() != binary_md5:
                        session.put(camera_agent.AGENT, binary, 0o755)
                _, out = session.run(f"md5sum {camera_agent.AGENT} 2>/dev/null | cut -d' ' -f1")
                # A running agent is there; camera_agent brings it to this version when it restarts it.
                agent = running or str(out).strip() == binary_md5
                # 3b. ZeroTier (owner, 2026-12-06 «А»): ours when the camera has none; never blocks the rest.
                try:
                    zt = camera_zerotier.install(session, zt_binary) if zt_binary else {"state": "no-build"}
                except Exception:  # noqa: BLE001 - the card says the camera has no ZeroTier; tried at the next preparation
                    zt = {"state": "failed"}
                # 4. The guard and the «forget at power-off» script.
                for line in camera_guard.install_commands():
                    session.run(line)
                _, out = session.run(f"md5sum {camera_guard.GUARD} {camera_guard.FORGET} 2>/dev/null | cut -d' ' -f1")
                rows = str(out).split()
                guard = rows == [camera_guard.SCRIPT_MD5, camera_guard.FORGET_MD5]
                # 4b. FPV settings in place of the surveillance defaults (never blocks the rest).
                try:
                    fpv = camera_fpv.summary(camera_fpv.apply(session, clock=time.time))
                except Exception:  # noqa: BLE001 - noted, the camera still works with its own settings
                    fpv = {"ok": False, "missing": []}
                return dict(ident, state="done", agent=agent, guard=guard, fpv=fpv, zerotier=zt.get("state", "failed"))

            answer = camera_setup.with_camera(host, self._passwords.logins(host), self._shell, apply)
            if answer.get("state") == "no-access":
                result["state"] = "no-access"
            elif answer.get("state") == "failed":
                result["state"] = "failed"
            elif answer.get("state") == "identity":
                result.update(answer)
            else:
                result.update(agent=bool(answer.get("agent")), guard=bool(answer.get("guard")))
                result["fpv"] = answer.get("fpv") or {"ok": False, "missing": []}
                result["zerotier"] = answer.get("zerotier") or "failed"
                result.update(id=bool(answer.get("id")), mac=answer.get("mac", ""), macs=answer.get("macs") or [])
                # 5. The video answers.
                self.progress.emit(device_id, "video")
                result["video"] = bool(self._video_check(host))
                # An id not written (yet) never keeps the camera off the home screen: written again later (check).
                ok = result["agent"] and result["guard"] and result["password"] != "failed"
                result["state"] = ("ready" if result["video"] else "no-video") if ok else "failed"
        except Exception:  # noqa: BLE001 - said in «Пристрої», tried again in a minute
            result["state"] = "failed"
        self._finished.emit(device_id, result)

    def _work_ours(self, device_id, host, result, new_mark, pending):
        """Preparation of a camera with our firmware: the mark and the id written, the image's own parts checked."""

        def apply(session):
            if new_mark:
                session.run(flash_mark.write_command(new_mark))
                _, out = session.run(flash_mark.READ_COMMAND)
                if flash_mark.parse_read(out)["mark"] != new_mark:
                    return {"state": "failed"}
                self._marks.marked(new_mark)
                self._marks.drop_pending(pending)
            ident = self._stamp_session(session, device_id)
            if ident["action"] in ("other", "adopt"):
                return dict(ident, state="identity")
            code, _ = session.run(OURS_CHECK)
            encoder, _ = session.run("pidof waybeam >/dev/null")
            wireguard = self._wireguard_step(session, device_id)
            return dict(ident, state="done", parts=code == 0, encoder=encoder == 0, wireguard=wireguard)

        answer = camera_setup.with_camera(host, self._passwords.logins(host), self._shell, apply)
        state = answer.get("state")
        if state in ("no-access", "failed"):
            result["state"] = state
        elif state == "identity":
            result.update(answer)
        else:
            parts = bool(answer.get("parts"))
            result.update(ours=True, password="key", agent=parts, guard=parts, zerotier="none")
            result["wireguard"] = dict(answer.get("wireguard") or {"state": "no-hub"})
            result["fpv"] = {"ok": True, "missing": []}  # the image's own Waybeam defaults
            result.update(id=bool(answer.get("id")), mac=answer.get("mac", ""), macs=answer.get("macs") or [])
            # No RTSP on our image (the camera only sends): the encoder running is the video check.
            result["video"] = bool(answer.get("encoder"))
            result["state"] = ("ready" if result["video"] else "no-video") if parts else "failed"
        self._finished.emit(device_id, result)

    # --- WireGuard (our firmware only) -----------------------------------------------------------------
    def _wireguard_step(self, session, device_id) -> dict:
        """The camera's key on the hub, the hub's key and addresses on the camera. Never blocks preparation:
        {state: ok / no-hub / failed, address, sig}. The camera's link restarts only when its config changes (it may
        be the link this session runs over). On a member's station the hub is the group server's PC (asked over the
        group's network)."""
        hub = self._wireguard
        if hub is None or not hub.ready():
            return {"state": "no-hub"}
        code, out = session.run(wireguard_hub.PUBKEY_COMMAND)
        camera_key = (out or "").strip().splitlines()[-1:] or [""]
        if code != 0 or not wireguard_hub.valid_key(camera_key[0]):
            return {"state": "failed"}
        signature = hub.signature()
        config = hub.camera_config(device_id, camera_key[0])
        if not config:
            return {"state": "failed"}
        out = {"state": "ok", "address": hub.address_of(device_id), "sig": signature}
        _, current = session.run(f"cat {wireguard_hub.CAMERA_CONFIG} 2>/dev/null")
        plain = wireguard_hub.plain_config(config)
        if (current or "").strip() == config.strip():
            return out
        code, _ = session.run(wireguard_hub.set_command(config))
        if code != 0 and plain != config:
            # An older uhwg (before the rendezvous, our image < v0.2.4) refuses its keys: the plain config there.
            out["meet"] = False
            if (current or "").strip() == plain.strip():
                return out
            code, _ = session.run(wireguard_hub.set_command(plain))
        return out if code == 0 else {"state": "failed"}

    def _wg_sync(self, device_id, host):
        answer = {"state": "failed"}
        try:
            answer = camera_setup.with_camera(
                host,
                self._passwords.logins(host),
                self._shell,
                lambda session: {"state": "done", "wireguard": self._wireguard_step(session, device_id)},
            )
        except Exception:  # noqa: BLE001 - tried again in 5 minutes
            pass
        finally:
            self._wg_synced.emit(device_id, dict(answer))

    def _wg_done(self, device_id, answer):
        self._busy = ""
        wireguard = answer.get("wireguard") if answer.get("state") == "done" else None
        item = next((x for x in self._devices.items if x.get("id") == device_id), None)
        prepared = ((item or {}).get("openipcIdentity") or {}).get("prepared") or {}
        if isinstance(wireguard, dict) and prepared and wireguard.get("state") == "ok":
            self._devices.mark_prepared(device_id, dict(prepared, wireguard=wireguard))
            self._wg_next.pop(device_id, None)
        self.changed.emit()
        self._soon()

    def _note_update(self, device_id, update):
        """An older build of the pinned family: kept on the home screen, looked at again in 5 minutes."""
        self._updates[device_id] = dict(update)
        self._states[device_id] = "needs-flash"
        self._flash[device_id] = {"way": "network", "reason": FLASH_REASON["update"], "code": "update"}
        self._next[device_id] = float("inf") if device_id in self._driven else self._clock() + RECHECK_S

    def _on_home(self, device_id) -> bool:
        """The station added this camera (it is on the home screen) and no window drives it now: it never leaves the
        home screen by itself (owner, 2026-12-08), only a proven other firmware on the same camera sends it back."""
        if device_id in self._driven:
            return False
        item = next((x for x in self._devices.items if x.get("id") == device_id), {})
        return bool(item) and not item.get("archived") and item.get("onboardingState", "ready") == "ready"

    def _where(self, item, host, first) -> dict:
        """Is the camera that answered at ``host`` this record's camera? {"same": True} when it is proven (its id on
        it, or one of its MACs it told itself; without a login only the PC's neighbour table, when its MAC is there at
        this address alone, for a camera waiting for its first setup); otherwise {"same": False, "moved": the one
        other address where this PC sees the camera's MAC, or ""}. A refused login (key-only firmware, a camera
        still booting, another device on a stale address) proves nothing (owner's camera, 2026-12-08)."""
        known = camera_identity.known_macs(item)
        if first and first.get("state") == "done":
            if first.get("action") == "ok" or set(first.get("macs") or []) & known:
                return {"same": True}
        try:
            table = camera_identity.unique_neighbours(self._neighbours())
        except Exception:  # noqa: BLE001 - nothing proven, nothing moved
            table = {}
        if first is None and table.get(host) in known:
            return {"same": True}
        return {"same": False, "moved": camera_identity.address_of(known, table, besides=host)}

    def _done(self, device_id, result):
        self._busy = ""
        result = dict(result)
        state = result.pop("state", "failed")
        host = result.pop("host", "")
        same, moved = result.pop("same", None), result.pop("moved", "")
        update_found = state == "needs-flash" and result.get("flashReason") == "update" and result.get("update")
        if (
            state in ("needs-claim", "needs-flash")
            and same is not True
            and not update_found
            and self._on_home(device_id)
        ):
            # Not proven to be this camera: it stays on the home screen and is looked for (owner, 2026-12-08).
            for key in ("flashWay", "flashReason", "update"):
                result.pop(key, None)
            state = "elsewhere"
            if moved and moved != host:
                self._devices.take_host(device_id, moved, "")
        identity = {k: result.pop(k, None) for k in ("action", "target", "mac", "macs")}
        if state == "identity":
            if self._states.get(device_id) == "working":
                self._states.pop(device_id)
            self._other_camera(device_id, host, identity)
            self.changed.emit()
            self._soon()
            return
        way, reason = result.pop("flashWay", ""), result.pop("flashReason", "")
        update = result.pop("update", None)
        if state == "needs-flash" and reason == "update" and update:
            self._note_update(device_id, update)
            self.changed.emit()
            self._soon()
            return
        if state == "needs-claim" and device_id not in self._driven:
            set_onboarding = getattr(self._devices, "set_onboarding", None)
            if callable(set_onboarding):
                set_onboarding(device_id, "found")  # back to «Пристрої»: «Додати» shows the first-setup step
        if state == "needs-flash":
            self._flash[device_id] = {
                "way": way or "network",
                "reason": FLASH_REASON.get(reason, FLASH_REASON["none"]),
                "code": reason if reason in FLASH_REASON else "none",
            }
            if device_id not in self._driven:
                # Lost the station's trust: back to «Пристрої» with «Додати» (owner, 2026-12-05).
                set_onboarding = getattr(self._devices, "set_onboarding", None)
                if callable(set_onboarding):
                    set_onboarding(device_id, "found")
        else:
            self._flash.pop(device_id, None)
        if state == "ready":
            self._updates.pop(device_id, None)  # before mark_prepared: «Оновлення» sees the camera ready at once
            result["at"] = int(time.time())
            self._devices.mark_prepared(device_id, result)
            self._devices.note_camera_identity(device_id, identity["mac"] or "", identity["macs"] or ())
            self._states.pop(device_id, None)
            self._next.pop(device_id, None)
        else:
            self._states[device_id] = state
            # A camera the window adds is tried again only when the window says so.
            self._next[device_id] = float("inf") if device_id in self._driven else self._clock() + RETRY_S
            if state == "elsewhere" and moved and moved != host:
                self._next.pop(device_id, None)  # seen at its new address: prepared there at once
        self.changed.emit()
        self._soon()
