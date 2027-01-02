"""«Підготовка камери» (owner, 2026-12-05: option «А»): right after a camera is found — after flashing, or any camera
the station saved but has not prepared yet — the station prepares it by itself, in one go. Only Uhiles, our own
firmware (own_firmware), is prepared (owner, 2026-12-08): it has the agent, the guard and «forget at power-off» in its
image, so they are only checked; the station writes its id for the camera onto it (camera_identity: /etc/uhyliant-id,
read back) and notes its MAC addresses, so a search knows it whatever its address (a camera that answers with another
saved camera's id gives the two records their right addresses, one named first by another station keeps that id);
its WireGuard key goes onto the group's hub (this PC, or the group server's PC for a member's station) and the hub's
key and addresses onto the camera (wireguard_hub), told again when the hub's addresses change; the video check is its
encoder running. Then the camera is on the home screen (owner: «пристрої з агентом автоматично додаються на головний
екран»). A camera with any other firmware (the official OpenIPC one too) is «needs-flash»: «Пристрої» → «Додати»
flashes Uhiles.

A camera with the official OpenIPC firmware (2026-12+) that has no password yet («needs-claim»: its page sends to
/setup.html) gets nothing: a person sets the station's password there first, so the station can log in and flash
Uhiles («Додавання камери», camera_claim).

Only a camera this station flashed from scratch (or, in a group, a station of the group did) is prepared (owner,
2026-12-05; flash_mark): step 0 reads the camera's signed mark; a camera without a mark this station trusts gets
nothing installed and says «Камеру треба прошити цією станцією» (camera_reflash flashes it over the network, else
the adapter/programmer panel). Right after the station's own flash the camera comes back wiped and the mark is
written onto it here, before anything else.

«Додавання камери» (owner, 2026-12-05, option «А»): only cameras already added are prepared by themselves (on the
home screen: «ready», or «adding» while the window adds one). A camera a search found waits in «Пристрої» with
«Додати»; the window (camera_add) asks for it here (drive) and decides each retry itself. An added camera that
lost the station's trust (no mark, a foreign one) goes back to «Пристрої» («found»).

A camera of ours on an OLDER Uhiles (firmware_pin.update_for) stays on the home screen (owner, 2026-12-07 «Б»): «Є нова
прошивка vX · Оновити», flight waits (blockFor state «update»), and one «Оновити» (camera_add.update) flashes the pinned
Uhiles; a foreign build goes to «Пристрої». A camera of ours on a NEWER Uhiles than this station pins
(firmware_pin.newer_for) is «station-old»: it stays where it is with «Оновіть станцію», is never offered a flash, and
flight waits (owner 2026-12-15: the versions must match).

Never while the drone is known armed; an agent already running on the camera (it may fly the drone) is left alone.
A camera reflashed later is prepared again: devices drops «prepared» when its firmware build changes, and every
5 minutes the station checks that a prepared camera still takes its key and runs the pinned build. «Обладнання» → «Камера» → «Підготувати ще раз» does it by hand.
"""

from __future__ import annotations

import ipaddress
import threading
import time

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot

import camera_copies
import camera_identity
import camera_journal
import camera_pass
import camera_peers
import camera_refind
import camera_setup
import firmware_pin
import camera_pace
import own_firmware
import station_ssh_key
import flash_mark
import who_flies
import wireguard_hub
from camera_touch import CameraTouch

# Our firmware's own parts (fpv-uhyliant-firmware): the agent, the guard and «forget at power-off» in the image.
OURS_CHECK = "[ -x /usr/bin/uhagent ] && [ -x /usr/bin/uhguard ] && [ -x /etc/init.d/S01uhforget ]"
VERSION = 3  # 2: the FPV settings; 3: ZeroTier installed (both for the official firmware, gone 2026-12-08; kept)
CHECK_MS = 10_000
RETRY_S = 60.0
OFFLINE_RETRY_S = 15.0  # a switched-off camera: one SSH connect attempt, prepared within seconds of coming back
RECHECK_S = 300.0
# A camera that came online and is not checked yet keeps «▶» grey (owner, 2.1.44: an outdated camera must not fly), but no
# longer than this: on some links its SSH never answers.
UNCHECKED_WAIT_S = 45.0
# Waybeam starts well after the camera answers (bench 2.1.54-rc2: 14.6 s after the boot): while the camera is younger than
# this, no Waybeam is «not yet». Later it may only be starting again (the camera's own watcher tries every 10 s at most).
VIDEO_BOOT_S = 60.0
VIDEO_AGAIN_S = 12.0
VIDEO_ASK_S = 2.0  # between two questions
VIDEO_COMMAND = "pidof waybeam"
PREPARED_WAIT_S = 15.0  # the same for a camera already checked on this very build (its record says so): one login

TEXT = {
    "working": "Готую камеру: пароль, служби, сторож…",
    "failed": "Не вдалося підготувати камеру. Спробую ще раз за хвилину.",
    "no-video": "Камера не віддає відео. Спробую ще раз за хвилину.",
    "no-access": "Не вдалося увійти на камеру: пароль не заводський (її підготувала інша станція або її видалено з архіву). Знаєте її пароль — натисніть «Ввести пароль» під камерою на головному екрані; ні — перепрошийте її: «Пристрої» → «Прошити через адаптер».",
    "no-key": "Windows не відкриває сховище паролів, де лежить ключ станції до камер. Спробую ще раз сама. Прошивати "
    "камеру не треба.",
    "key-lost": "Ключ станції до цієї камери зник зі сховища паролів Windows. Увійдіть в «Акаунт», у якому ця камера "
    "була: ключ повернеться сам. Якщо акаунта не було, інакше цей ключ не повернути: лишається прошити камеру, «Пристрої» → "
    "«Прошити через адаптер».",
    "archived-other": "На цій адресі відповідає камера з архіву. Перевірте, яка камера тут увімкнена.",
    "needs-flash": "Камеру треба прошити цією станцією",
    # A newer Uhiles than this station knows (firmware_pin.newer_for): our firmware, nothing to flash; {label} = «Uhiles vX».
    # «Оновіть станцію» first: the home card shows only the line's beginning.
    "station-old": "Оновіть станцію: на камері новіша прошивка {label}, ніж вона знає. Прошивати камеру не треба.",
    "needs-claim": "Камера чекає першого налаштування: «Пристрої» → «Додати»",
    "checking": "Перевіряю прошивку…",
    "unchecked": "Прошивку не перевірено",
    "flown": "На цій камері зараз летять: підготую її після посадки.",
    "elsewhere": "Камера не відповідає на своїй адресі (там інший пристрій або нікого): шукаю її.",
}
KEY_TROUBLES = ("no-key", "key-lost")  # the camera is fine, the station has no key to it
# The camera itself refused new settings (camera_pass.REFUSED): what the pilot reads in «Обладнання».
REFUSAL = {
    "armed": "На цій камері зараз летять: нові налаштування запишу після посадки.",
    "busy": "Камера саме оновлює прошивку: нові налаштування запишу після цього.",
    "full": "На камері немає вільного місця: нові налаштування не записано, діють старі.",
    "key-stays": "Камера не змогла забрати старий ключ: список станцій не змінено, спробую ще раз.",
    "other": "Цю камеру приєднав до хмари інший акаунт: його пропуск на камері станція не змінює.",
}


def refusal_text(*steps) -> str:
    """The first refusal among the steps' answers ({state: …}); "" = none."""
    states = [(step or {}).get("state") for step in steps]
    return next((REFUSAL[s] for s in states if s in REFUSAL), "")


BRIEF_STATION_OLD = "Оновіть станцію"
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


def _private(host) -> bool:
    try:
        return ipaddress.ip_address(str(host)).is_private
    except ValueError:
        return False


class CameraPreparation(QObject):
    changed = Signal()
    _finished = Signal(str, "QVariantMap")
    flyNow = Signal(str)  # «▶» was pressed and waited for the camera's word who flies (askFirst): open the flight now
    _reached = Signal(str)  # the camera answered: only now is it said to be prepared
    _rechecked = Signal(str, str)
    _stamped = Signal(str, "QVariantMap")
    _wg_synced = Signal(str, "QVariantMap")
    _rekeyed = Signal(str, "QVariantMap")
    _copies_seen = Signal(str, "QVariantMap")
    # For «Додавання камери»: (device id, "checked" = the camera is trusted and preparation starts, "video").
    stationAdded = Signal(str, str)  # a camera lets a new station of the group in (camera id, who)
    progress = Signal(str, str)

    def __init__(
        self,
        devices,
        passwords,
        shell,
        armed=lambda: None,
        group_active=lambda _device_id="": False,
        host_for=None,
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
        station_keys=lambda: None,
        rotation=None,
        presence=None,
        flying=lambda device_id: False,
        flown_by=lambda device_id: "",
        touch=None,
        access=None,
        access_sig=lambda device_id: "",
        sleep=time.sleep,
    ):
        super().__init__()
        # Somebody else flies this camera (the group's list, the notes on the camera): nothing on it changes.
        self._touch = touch or CameraTouch(armed=armed, flown_by=flown_by)
        self._refusals = {}  # device → why the camera itself took no new settings (refusal_text)
        self._neighbours = neighbours
        self._devices, self._passwords, self._shell = devices, passwords, shell
        self._armed, self._group_active = armed, group_active
        self._host_for = host_for
        self._clock, self._sleep = clock, sleep
        self._marks, self._forget_host, self._busy_for = marks, forget_host, busy
        # The official OpenIPC firmware (2026-12+) waits for a person on its own page first (route_discovery).
        self._setup_check = setup_check
        # The virtual camera's own test build counts as pinned only for a camera that answers as virtual.
        self._is_virtual = is_virtual
        # Our firmware flies over the internet through the group's WireGuard hub (wireguard_hub): the camera's key
        # is added there and the hub's addresses written onto the camera; told again when they change.
        self._wireguard = wireguard
        # The SSH keys of the group's stations (group_runtime.station_keys; None = no group / not heard yet): written
        # on every group camera with our firmware, so a station taken out of the group loses its login (audit №5).
        self._station_keys = station_keys
        # Direct tunnels: access(device id, the camera's key, its mailbox id) → the stations it lets in
        # (cloud_cameras.access_for); None = no cloud: this station alone.
        self._access = access
        # access_sig(device id): changes when that list may have changed (cloud_cameras.access_sig; nothing is asked)
        self._access_sig = access_sig
        self._hurried = set()  # cameras to ask the cloud at once who goes (hurry)
        self._access_notes = []  # «Нова станція отримала доступ: …», the last few, until the station is closed
        self._wg_next = {}  # device id -> not before (the hub's addresses not written yet)
        # «Вийти на всіх інших ПК» (key_rotation): cameras still on the old keys / password, reached on the ground.
        self._rotation = rotation
        self._rekey_next = {}  # device id -> not before
        self._flash = {}  # device id -> {"way": "network" / "adapter", "reason": ...} while it needs flashing
        self._checked = {}  # device id -> when its own password was last checked
        # Our / the official pinned family on an OLDER build (owner, 2026-12-07 «Б»): the camera stays on the home
        # screen, flight waits, one «Оновити» (camera_add.update) flashes the pinned build of the same family.
        self._updates = {}  # device id -> firmware_pin.update_for(...)
        self._newer = {}  # device id -> firmware_pin.newer_for(...): «оновіть станцію», never a flash
        self._seen_update = {}  # device id -> what the 5-minute check found (from its thread)
        # camera_copies.CopiesWatch (or None): a camera on a trial start of a new firmware waits, one that went back to
        # its previous firmware by itself flies on it.
        self.copies = None
        self._copies_seen.connect(lambda device_id, seen: self.copies is not None and self.copies.saw(device_id, seen))
        # «▶» needs a camera checked since it came back: presence(device id) = "online" / … (None = not known, nothing
        # waits for it), flying(device id) = its flight screen is open (then nothing here touches it).
        self._presence, self._flying = presence, flying
        self._online = set()  # device ids online at the last look
        # camera_agent.leave_alone: another station flies it, or the group has not said yet who does (after the start).
        # It may ask the camera (a login): only right before a login. The two after it read memory alone: another station
        # flies it (or the group has not said yet) / the camera is being asked, for some seconds.
        self.leave_alone = lambda device_id: False
        self.flown_by_other = lambda device_id: self.leave_alone(device_id)
        self.flown_unsure = lambda device_id: False  # ... only a guess yet (camera_add: the flash waits for the word)
        self.being_asked = lambda device_id: False
        # camera_agent.flown_word ("fresh" / "old" / "") and ask_who_flies: what a camera itself says about a flight of
        # another station, and the question a person's «▶» asks again when that word is old (askFirst).
        self.flown_word = lambda device_id: ""
        self.ask_who_flies = lambda device_id: False
        self._told_flown = set()  # the last word of these cameras was «flown»
        self._pressed = {}  # device id -> the press of «▶» that waits for the word
        self._opening = ""  # ... and has just got it
        self._free_timer = QTimer(self)
        self._free_timer.setInterval(1000)
        self._free_timer.timeout.connect(self._look_if_free)
        self._waiting = set()  # cameras left alone at the last check: checked within a second once they are free
        self._later = set()  # prepared cameras whose check waits for that: due as soon as they are free
        self._await = {}  # device id -> since when it is online and not checked
        self._answered = {}  # device id -> when a check last got a real answer from it
        self._gone = {}  # device id -> when it was last seen going away
        self._run_async = run_async
        self._busy = ""
        self._key_notes = {}  # device id -> KEY_TROUBLES: why the last login to it failed (written in a thread)
        self._marked_by = {}  # device id -> whose mark it had before «Підготувати ще раз» took its note away
        self._states = {}  # device id -> "working" / "failed" / "no-access"
        self._next = {}  # device id -> not before (after a failure)
        self._finished.connect(self._done)
        self._reached.connect(self._on_reached)
        self._rechecked.connect(self._recheck_done)
        self._stamped.connect(self._stamp_done)
        self._wg_synced.connect(self._wg_done)
        self._rekeyed.connect(self._rekey_done)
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
        return self._text(device_id, self._states.get(device_id, ""), "")

    def _text(self, device_id, state, default):
        if state == "station-old":
            label = (self._newer.get(device_id) or {}).get("label") or firmware_pin.OWN_NAME
            return TEXT[state].format(label=label)
        return TEXT.get(state, default)

    @Slot(str, result="QVariantMap")
    def preparedFor(self, device_id):
        """What «Підготовка камери» put on this camera (for «Обладнання»)."""
        item = next((x for x in self._devices.items if x.get("id") == device_id), {})
        prepared = dict((item.get("openipcIdentity") or {}).get("prepared") or {})
        device_id = str(device_id or "")
        note = TEXT.get(self._key_notes.get(device_id)) or self._refusals.get(device_id, "")
        return dict(prepared, note=note) if note else prepared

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
        "no-access", text, problem}; "waiting" until the camera has answered since it came online. {unchecked, text}
        without a state = its check could not finish in UNCHECKED_WAIT_S: said, but the flight is free. A flight
        controller is never needed for this."""
        device_id = str(device_id or "")
        item = next((x for x in self._devices.items if x.get("id") == device_id), None)
        if item is None or not _private(self._host(item)):
            return {}
        if self._touch.why(device_id) == "flying":
            return {}  # another station flies it: it cannot be checked now, and this one may only watch
        update = self._updates.get(device_id)
        if update and device_id not in self._driven:
            # ... one outside the group: an outdated camera may be watched too, and taken over when its pilot is gone.
            word = self.flown_word(device_id)
            if device_id in self._pressed:
                return {"state": "waiting", "text": TEXT["checking"], "problem": False, "update": dict(update)}
            if word == "fresh":
                return {"update": dict(update)}
            if word or device_id in self._told_flown:
                return {"ask": True, "update": dict(update)}  # «▶» can be pressed, and asks the camera first
        if self._states.get(device_id) == "flown":
            return {}
        trial = self.copies.blockFor(device_id) if self.copies is not None else {}
        if trial:
            return trial
        if not self.needs(item):
            unchecked = self._unchecked(device_id, PREPARED_WAIT_S) if self._rechecks(item) else {}
            return unchecked if unchecked.get("state") else {}
        state = self._states.get(device_id, "") or "waiting"
        unchecked = self._unchecked(device_id)
        if state == "offline" and not unchecked:
            # Switched off (nothing answers at its address): the card says «Не в мережі», nothing about preparing
            # (owner, 2026-12-09, after 2.1.0: «Не вдалося підготувати камеру» under a camera that was off).
            return {}
        if update and device_id not in self._driven:
            failed = self.copies.failedFor(device_id, update.get("to", "")) if self.copies is not None else ""
            if failed:
                # Tried, and the camera went back by itself: never «оновіть» again and again, the flight is free.
                return {"unchecked": True, "text": failed, "problem": False, "update": dict(update)}
            # Flight waits for the update (owner, 2026-12-07 «Б»); the card offers «Оновити».
            text = f"Є нова прошивка {update.get('label', '')} · Оновити"
            return {"state": "update", "text": text, "problem": False, "update": dict(update)}
        if unchecked and state in ("offline", "waiting"):
            return dict(unchecked)
        if state == "waiting":
            if self._is_online(device_id) and self._armed() is True:
                return {}  # never checked while armed (check): nothing would ever end this waiting
            return {"state": state, "text": "", "problem": False}
        if state == "working":
            return {"state": state, "text": "Готую камеру…", "problem": False}
        out = {"state": state, "text": self._text(device_id, state, TEXT["failed"]), "problem": True}
        if state == "station-old":
            out["brief"] = BRIEF_STATION_OLD  # the home card's one short line (owner, 2026-12-19); the hint says it all
        if device_id in self._flash:
            out.update(flash=self._flash[device_id]["way"], reason=self._flash[device_id]["reason"])
            out["text"] = TEXT["needs-flash"]
        return out

    @Slot(str, result=bool)
    def askFirst(self, device_id):
        """«▶» on a camera whose «another station flies it» is old: the camera is asked again, WAIT_S at most. → the
        flight waits; ``flyNow`` opens it, unless the drone has landed (then the update comes first, as ever)."""
        device_id = str(device_id or "")
        if device_id in self._pressed:
            return True
        if device_id == self._opening or not self.blockFor(device_id).get("ask"):
            return False
        press = self._pressed[device_id] = object()
        QTimer.singleShot(int(who_flies.WAIT_S * 1000), self, lambda: self._end_press(device_id, press))
        self.changed.emit()
        if not self.ask_who_flies(device_id):
            self._end_press(device_id)
        return True

    def flyer_told(self, device_id):
        """The login that asked who flies this camera is over (camera_agent)."""
        if self.flown_word(device_id):
            self._told_flown.add(device_id)
        elif self.being_asked(device_id):
            return  # no answer yet: asked again in some seconds
        else:
            self._landed(device_id)
        self._end_press(device_id)
        self.changed.emit()

    def _landed(self, device_id):
        if device_id in self._told_flown:
            self._told_flown.discard(device_id)
            if self._states.get(device_id) == "flown" and device_id in self._updates:
                self._states[device_id] = "needs-flash"

    def _end_press(self, device_id, press=None):
        if device_id not in self._pressed or press not in (None, self._pressed[device_id]):
            return
        del self._pressed[device_id]
        if not self.flown_word(device_id):
            self._landed(device_id)
        self.changed.emit()
        if not self.blockFor(device_id).get("state"):
            self._opening = device_id
            try:
                self.flyNow.emit(device_id)
            finally:
                self._opening = ""

    def armBlockFor(self, device_id):
        """blockFor for «Заборона арму» on the flight screen: a flight that has started is never stopped by a check
        that has not run yet or by an update found meanwhile; those only keep the next «▶» waiting."""
        block = self.blockFor(device_id)
        return {} if block.get("state") in ("waiting", "update") else block

    # --- checked since it came back? ----------------------------------------------------------------------
    def _is_online(self, device_id) -> bool:
        return self._presence is not None and self._presence(device_id) == "online"

    def _unchecked(self, device_id, wait=UNCHECKED_WAIT_S) -> dict:
        """{} = checked since it came online, not online, or no waiting for it; else what blockFor says."""
        if not self._is_online(device_id) or (device_id in self._online and device_id not in self._await):
            return {}
        if wait == PREPARED_WAIT_S and device_id not in self._driven and self.flown_by_other(device_id):
            return {}  # a prepared camera whose check waits until nobody else flies it («being asked» is not that)
        if self._armed() is True:
            return {}  # never checked while armed: waiting would lock the pilot out of a flying drone
        since = self._await.get(device_id)  # None: just came back, ``look`` has not run yet
        if since is None or self._clock() - since < wait:
            return {"state": "waiting", "text": TEXT["checking"], "problem": False}
        return {"unchecked": True, "text": TEXT["unchecked"], "problem": False}

    def _expects(self, device_id):
        """From now this online camera waits for its check, which runs at once."""
        self._await[device_id] = self._clock()
        if device_id not in self._driven:
            self._next.pop(device_id, None)
        for wait in (PREPARED_WAIT_S, UNCHECKED_WAIT_S):  # «▶» is free again by itself
            QTimer.singleShot(int(wait * 1000) + 100, self, self.changed.emit)

    def _settle(self, device_id):
        self._answered[device_id] = self._clock()
        self._await.pop(device_id, None)

    @Slot()
    def look(self):
        """Which cameras came online or went away (ConnectionsRuntime.changed)."""
        if self._presence is None:
            return
        came = moved = False
        for item in self._devices.items:
            device_id = item.get("id", "")
            if not self._is_online(device_id):
                if device_id in self._online:
                    moved = True
                    self._gone[device_id] = self._clock()
                self._online.discard(device_id)
                self._await.pop(device_id, None)
            elif device_id not in self._online and not self._flying(device_id):  # in flight: after the flight
                self._online.add(device_id)
                moved = True
                at = self._answered.get(device_id)
                if at is not None and (
                    at > self._gone.get(device_id, -1e18)  # it came back and answered a check before this look
                    or camera_journal.device_up_for(device_id, self._clock() - at)  # only the link broke, no restart
                ):
                    continue
                self._expects(device_id)
                came = True
        if moved:
            self.changed.emit()
        if came:
            self._soon()

    def _rechecks(self, item) -> bool:
        """A prepared camera on the home screen that the station can look at again (its password, its version)."""
        if item.get("archived") or self.needs(item) or not _private(self._host(item)):
            return False
        # The marks first: a password is read from Windows' store, 31 times at one «Почати політ» (up to 403 ms, 2026-12-25).
        if self._marks is None and not self._passwords.has_own(item.get("id", "")):
            return False
        return item.get("onboardingState", "ready") == "ready" and bool(
            (item.get("openipcIdentity") or {}).get("prepared")
        )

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
        self._marked_by[device_id] = self._signer(device_id)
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
        if self._busy or self._armed() is True:
            return
        now = self._clock()
        # A camera that has just come online first: «▶» waits for it.
        items = sorted(self._devices.items, key=lambda x: x.get("id", "") not in self._await)
        for item in items:
            device_id, host = item.get("id", ""), self._host(item)
            if not self.needs(item) or not _private(host) or now < self._next.get(device_id, 0):
                continue
            if self._busy_for(device_id) or self._flying(device_id):
                continue
            if self._touch.why(device_id):
                self._flown(device_id)
                continue
            if self._skip_alone(device_id):
                continue
            self._busy = device_id
            if self._states.get(device_id) != "offline":  # a switched-off camera stays quiet while looked at again
                self._states.pop(device_id, None)  # nothing is said until it answers (_on_reached)
            self.changed.emit()
            self._start(self._work, device_id, host)
            return
        # «Вийти на всіх інших ПК»: a camera still on the old keys or password gets the new ones (never while armed:
        # above). Before the 5-minute checks, so a camera that answers is done within seconds.
        rotation = self._rotation
        for item in self._devices.items if rotation is not None else ():
            device_id, host = item.get("id", ""), self._host(item)
            prepared = (item.get("openipcIdentity") or {}).get("prepared")
            if item.get("archived") or self.needs(item) or not prepared or not _private(host):
                continue
            if item.get("onboardingState", "ready") != "ready" or now < self._rekey_next.get(device_id, 0):
                continue
            if not rotation.pending(device_id) or self._busy_for(device_id) or self._touch.why(device_id):
                continue
            if self._skip_alone(device_id):
                continue
            self._busy = device_id
            self._rekey_next[device_id] = now + RETRY_S
            self._start(self._rekey, device_id, host)
            return
        # Prepared cameras every 5 min: does each still take its own password (reset or reflashed = prepared again),
        # and is it still on the pinned build (updated by hand = off the home screen)? Never while armed (above).
        for item in items:
            device_id, host = item.get("id", ""), self._host(item)
            if not self._rechecks(item) or self._touch.why(device_id):
                continue  # only cameras on the home screen, never one that somebody flies
            if device_id in self._later and self._flying(device_id):
                continue  # opened before that check: after the flight
            since = now - self._checked.get(device_id, -1e9)
            waited = now - self._await.get(device_id, now)
            if device_id in self._await and waited < PREPARED_WAIT_S and not self._flying(device_id):
                pass  # it came back: looked at now, «▶» waits for it
            elif since < RECHECK_S and device_id not in self._later:
                continue
            elif camera_journal.device_up_for(device_id, since):
                # Its agent answers and has run since the last check: not reset, reflashed or updated by hand (each
                # restarts the camera), nothing to log in for (owner's camera, 2026-12-09: logins with the agent on).
                continue
            if self._skip_alone(device_id):  # only now: the question may cost the camera a login of its own
                self._later.add(device_id)
                if self.flown_by_other(device_id) and self._await.pop(device_id, None) is not None:
                    self.changed.emit()  # its check comes after the other one's flight: «▶» is free meanwhile
                continue  # only being asked: «▶» goes on waiting for the check, PREPARED_WAIT_S at most
            self._busy = device_id
            self._checked[device_id] = now
            self._later.discard(device_id)
            self._start(self._recheck, device_id, host)
            return
        # Cameras prepared before the id was written onto them (2.0.48): only the id and the MAC, nothing else.
        for item in self._devices.items:
            device_id, host = item.get("id", ""), self._host(item)
            prepared = (item.get("openipcIdentity") or {}).get("prepared") or {}
            if item.get("archived") or self.needs(item) or not prepared or prepared.get("id") or not _private(host):
                continue
            if now < self._stamp_next.get(device_id, 0) or self._touch.why(device_id) or self._skip_alone(device_id):
                continue
            self._busy = device_id
            self._stamp_next[device_id] = now + RETRY_S
            self._start(self._stamp, device_id, host)
            return
        # Our firmware: the hub's key and addresses on the camera (a hub set up later, its public address changed).
        hub = self._wireguard
        settled = hub is not None and hub.ready() and getattr(hub, "settled", lambda: True)()
        signature = hub.signature() if settled else ""
        for item in self._devices.items:
            device_id, host = item.get("id", ""), self._host(item)
            prepared = (item.get("openipcIdentity") or {}).get("prepared") or {}
            if item.get("archived") or self.needs(item) or not prepared.get("ours"):
                continue
            if item.get("onboardingState", "ready") != "ready" or not _private(host):
                continue
            if now < self._wg_next.get(device_id, 0) or self._touch.why(device_id):
                continue
            hub_due = bool(signature) and (prepared.get("wireguard") or {}).get("sig") != signature
            later, peers_due = prepared.get("keysLater"), bool(signature) and self._peers_due(device_id, prepared)
            if not hub_due and not later and not peers_due and not self._pass_due(device_id, prepared):
                continue
            if self._skip_alone(device_id):
                continue
            self._busy = device_id
            self._wg_next[device_id] = now + RECHECK_S
            self._start(self._wg_sync, device_id, host)
            return

    def _left_alone(self, device_id) -> bool:
        """No login of the station's own to it now; a camera the person is adding right now is theirs."""
        return device_id not in self._driven and self.leave_alone(device_id)

    def _skip_alone(self, device_id) -> bool:
        if not self._left_alone(device_id):
            return False
        self._waiting.add(device_id)
        if self._run_async and not self._free_timer.isActive():
            self._free_timer.start()
        return True

    def _look_if_free(self):
        """Only memory is read while they wait: ``check`` asks the camera again, when it has to log in."""
        held = lambda d: d not in self._driven and (self.flown_by_other(d) or self.being_asked(d))  # noqa: E731
        free = {d for d in self._waiting if not held(d)}
        self._waiting -= free
        if not self._waiting:
            self._free_timer.stop()
        if free:
            self._soon()

    def _flown(self, device_id):
        """Somebody flies this camera: looked at again in a minute."""
        self._next[device_id] = self._clock() + RETRY_S
        if self._states.get(device_id) != "flown":
            self._states[device_id] = "flown"
            self.changed.emit()

    def _unless_flown(self, device_id, work):
        """``work`` for a login: nothing is done on a camera that somebody flies (asked in the same login)."""

        def action(session):
            return {"state": "flown"} if self._touch.now(device_id, session) else work(session)

        return action

    def _on_reached(self, device_id):
        if self._busy == device_id:
            self._states[device_id] = "working"
            self.changed.emit()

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
        if self._key_only(device_id):
            return self._logins(device_id, host)  # Uhiles: one station key for all its cameras, no password tried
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

    def _key_only(self, device_id) -> bool:
        """Uhiles on this camera: the record says so, or it is being updated from Uhiles to Uhiles («Оновити» keeps
        its keys). Its «prepared» note may be gone meanwhile (a search saw the new build, «again»), and a password tried
        on it is only one more refused login (owner's camera after «Оновити», 2026-12-10)."""
        key_only = getattr(self._passwords, "key_only", None)
        return bool(callable(key_only) and key_only(device_id)) or (
            (self._updates.get(device_id) or {}).get("family") == "uhyliant"
        )

    def _logins(self, device_id, host) -> list:
        """The logins at ``host`` for this camera: the station's key only on Uhiles."""
        key_logins = getattr(self._passwords, "key_logins", None)
        if callable(key_logins) and self._key_only(device_id):
            return list(key_logins(device_id))
        return list(self._passwords.logins(host))

    def _signer(self, device_id) -> str:
        """Whose mark this camera had when it was prepared here: "" unless this station's own."""
        item = next((x for x in self._devices.items if x.get("id") == device_id), {})
        flash = ((item.get("openipcIdentity") or {}).get("prepared") or {}).get("flash") or {}
        return str(flash.get("by") or "") if flash.get("trust") == "own" else self._marked_by.get(device_id, "")

    def _note_key(self, device_id, state) -> str:
        """A login that ended in ``state``: is it the station that has no key to this camera (KEY_TROUBLES), or ""? An
        emptied store makes new keys silently: then the key that signed this camera's mark is not the station's any more."""
        trouble = ""
        if state == "no-access":
            unreadable = getattr(self._passwords, "key_unreadable", None)
            if callable(unreadable) and unreadable():
                trouble = "no-key"
            elif self._signer(device_id) and callable(getattr(self._marks, "own_ids", None)):
                known = self._marks.own_ids()
                trouble = "key-lost" if known and self._signer(device_id) not in known else ""
        self._key_notes[device_id] = trouble
        return trouble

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
        info["chip"] = seen.get("chip", "")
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
                self._unless_flown(
                    device_id, lambda session: dict(self._stamp_session(session, device_id), state="done")
                ),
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
                device_id,
                info.get("mac", ""),
                info.get("macs") or (),
                {"id": True} if info.get("id") else None,
                chip=info.get("chip", ""),
            )
        self.changed.emit()
        self._soon()

    def _recheck(self, device_id, host):
        state, told = "unreachable", False
        try:
            state = self._passwords.own_state(device_id, host) if self._passwords.has_own(device_id) else "ok"
            if state == "stale" and self._touch.why(device_id):
                state = "unreachable"  # somebody took off meanwhile: after the landing
            elif state == "stale":
                # Missed a change of the cameras' password («Втрачено»): the current one now, on the ground.
                state = "ok" if self._passwords.ensure_now(device_id, host) else "unreachable"
            if state == "ok" and self._marks is not None:
                answer = camera_setup.with_camera(
                    host,
                    self._logins(device_id, host),
                    self._shell,
                    lambda session: {
                        "state": "done",
                        "release": session.run(firmware_pin.RELEASE_COMMAND)[1],
                        "copies": self._look_at_copies(session, device_id),
                    },
                )
                noted = self._key_notes.get(device_id, "")
                if answer.get("state") in ("done", "no-access") and self._note_key(device_id, answer["state"]) != noted:
                    told = True
                release, virtual = answer.get("release", ""), bool(self._is_virtual(host))
                if answer.get("state") != "done":
                    state = "unreachable"  # its version was not read: not checked
                elif not firmware_pin.release_ok(release, virtual=virtual):
                    update = firmware_pin.update_for(release, virtual=virtual)
                    if update:
                        self._seen_update[device_id] = update
                    state = "update" if update else "firmware"
        except Exception:  # noqa: BLE001 - looked at again in 5 minutes
            state = "unreachable"
        finally:
            self._rechecked.emit(device_id, state)
            if told:
                self.changed.emit()  # «Обладнання» says it

    def recheck_soon(self):
        """Every camera on the home screen is looked at again at the next check (any thread)."""
        self._checked = {}

    def _recheck_done(self, device_id, state):
        self._busy = ""
        waited = device_id in self._await
        if state != "unreachable":
            self._settle(device_id)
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
        if waited:
            self.changed.emit()  # last: «▶» is free only when nothing was found

    def _read_first(self, session, device_id):
        info = self._stamp_session(session, device_id, write=False)
        if self._marks is not None:
            _, out = session.run(flash_mark.READ_COMMAND)
            info.update(flash_mark.parse_read(out))
            # The token the station wrote into U-Boot before its own network flash (camera_refind).
            _, out = session.run(camera_refind.READ_COMMAND)
            info["token"] = str(out or "").strip()
        # Which firmware: only Uhiles is prepared (owner, 2026-12-08).
        _, out = session.run(firmware_pin.RELEASE_COMMAND)
        info["release"] = str(out or "")
        self._look_at_copies(session, device_id)
        return dict(info, state="done")

    def _look_at_copies(self, session, device_id):
        """Which copies of the firmware the camera has and how its last update ended (camera_copies; any thread)."""
        if self.copies is None:
            return
        try:
            self._copies_seen.emit(device_id, camera_copies.look(session))
        except Exception:  # noqa: BLE001 - only said in «ПЗ камери»; the next look says it
            pass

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
            # A NEWER Uhiles than this station knows: our firmware, the station is the old one — never flashed over.
            newer = firmware_pin.newer_for(first.get("release", ""), virtual=virtual)
            if newer:
                return {"newer": newer}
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
                self._unless_flown(device_id, lambda session: self._read_first(session, device_id)),
            )
            if first.get("state") == "flown":
                self._finished.emit(device_id, dict(result, state="flown"))
                return
            if first.get("state") == "unreachable":
                result["state"] = "offline"  # switched off: looked at again soon, no failure shown
                if self._on_home(device_id):
                    result.update(self._where(item, host, None))  # or answering at a new address (its MAC there)
                self._finished.emit(device_id, result)
                return
            trouble = self._note_key(device_id, first.get("state"))
            if trouble:
                result["state"] = trouble
                self._finished.emit(device_id, result)
                return
            self._reached.emit(device_id)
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
                if decision.get("newer"):
                    result.update(state="station-old", newer=decision["newer"])
                    if self._on_home(device_id):
                        result.update(self._where(item, host, first))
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
            if first.get("state") != "done":
                result["state"] = "no-access" if first.get("state") == "no-access" else "failed"
                self._finished.emit(device_id, result)
                return
            # Our own firmware (own_firmware): no password at all (the station's key), and the agent, the guard and
            # «forget at power-off» are in the image; nothing is installed on it, only checked.
            ours = own_firmware.is_ours(firmware_pin.parse_release(first.get("release", "")))
            if ours:
                self._work_ours(device_id, host, result, new_mark, pending)
                return
            # Uhiles is the only firmware the station works with (owner, 2026-12-08): anything else is flashed.
            result.update(state="needs-flash", flashWay="network", flashReason="firmware")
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
            self.progress.emit(device_id, "video")
            encoder = session.run(VIDEO_COMMAND)[0] == 0
            links = self._link_steps(session, device_id)
            lost = False
            if not encoder and code == 0:
                try:
                    encoder = self._video_starts(session)  # last: the other steps are done while it starts
                except Exception:  # noqa: BLE001 - the link broke meanwhile: tried again, what was written is kept
                    lost = True
            return dict(ident, state="done", parts=code == 0, encoder=encoder, lost=lost, **links)

        action = self._unless_flown(device_id, apply)
        answer = camera_setup.with_camera(host, self._logins(device_id, host), self._shell, action)
        state = answer.get("state")
        if state in ("no-access", "failed", "flown"):
            result["state"] = state
        elif state == "identity":
            result.update(answer)
        else:
            parts = bool(answer.get("parts"))
            result.update(ours=True, password="key", agent=parts, guard=parts)
            result["wireguard"] = dict(answer.get("wireguard") or {"state": "no-hub"})
            result["cloudPass"] = dict(answer.get("cloudPass") or {"state": "old"})
            result["peers"] = dict(answer.get("peers") or {"state": "no-hub"})
            if answer.get("keys") == "later":
                result["keysLater"] = True
            result["fpv"] = {"ok": True, "missing": []}  # the image's own Waybeam defaults
            result.update(id=bool(answer.get("id")), mac=answer.get("mac", ""), macs=answer.get("macs") or [])
            result["chip"] = answer.get("chip", "")
            # No RTSP on our image (the camera only sends): the encoder running is the video check.
            result["video"] = bool(answer.get("encoder"))
            seen = parts and not answer.get("lost")
            result["state"] = ("ready" if result["video"] else "no-video") if seen else "failed"
        self._finished.emit(device_id, result)

    def _video_starts(self, session) -> bool:
        """A camera without Waybeam yet: asked again until it runs, or until a healthy camera would have started it.
        Seen twice as the same process: one that starts and dies again and again is no video."""
        _, up = session.run(camera_pace.UPTIME_COMMAND)
        try:
            wait = max(VIDEO_AGAIN_S, VIDEO_BOOT_S - float(up))
        except (TypeError, ValueError):
            wait = VIDEO_BOOT_S  # not told: as if it had just started
        until, seen = self._clock() + wait, ""
        for _ in range(int(wait / VIDEO_ASK_S) + 1):
            self._sleep(VIDEO_ASK_S)
            code, out = session.run(VIDEO_COMMAND)
            running = str(out).strip() if code == 0 else ""
            if running and running == seen:
                return True
            seen = running
            if self._clock() >= until and not running:
                break
        return False

    # --- WireGuard (our firmware only) -----------------------------------------------------------------
    def _link_steps(self, session, device_id) -> dict:
        """The camera's tunnel and who may come in: the hub's part, then the stations (direct tunnels). Only a camera
        whose firmware has no station lists, and a station with no cloud group, keep the way before (the group's SSH
        keys, the camera's pass). A camera that has them is never written the way before, also when its list could
        not be written now (the cloud silent, armed, this station not in the list): it keeps what it holds."""
        wireguard = self._wireguard_step(session, device_id)
        peers = self._peers_step(session, device_id)
        if peers.get("state") not in ("old", "no-hub", "hub"):
            return {"wireguard": wireguard, "keys": "direct", "cloudPass": {"state": "direct"}, "peers": peers}
        return {
            "wireguard": wireguard,
            "keys": self._keys_step(session, device_id),
            "cloudPass": self._pass_step(session, device_id),
            "peers": peers,
        }

    def _sig(self, device_id) -> str:
        try:
            return str(self._access_sig(device_id) or "")
        except Exception:  # noqa: BLE001
            return ""

    def _peers_due(self, device_id, prepared) -> bool:
        """The stations on this camera are to be looked at: never done here, the group's list changed since, the last
        time nothing could be written or its writer could not confirm it (then at the pace of ``_wg_next``), or it is
        simply time to see that the camera still holds it (somebody else may have written over it)."""
        noted = prepared.get("peers") or {}
        sig = self._sig(device_id)
        if not sig:
            return False
        if device_id in self._hurried:
            return True
        if noted.get("sig") != sig:
            return True
        if noted.get("state") not in ("ok", "same", "old", "hub") or bool(noted.get("word")):
            return True
        at = noted.get("at")
        if noted.get("state") in ("ok", "same") and isinstance(at, (int, float)):
            return not 0 <= time.time() - at < camera_peers.CHECK_S
        return noted.get("state") in ("ok", "same")  # a note from before the checks: looked at once

    def access_notes(self) -> list:
        return list(self._access_notes)

    def _note_access(self, device_id, peers):
        added = [str(x) for x in (peers or {}).get("added") or [] if x]
        if not added:
            return
        item = next((x for x in self._devices.items if x.get("id") == device_id), {})
        name = item.get("displayName") or item.get("name") or "камера"
        self._access_notes = (self._access_notes + [f"{name}: нова станція отримала доступ: {', '.join(added)}."])[-8:]
        self.stationAdded.emit(device_id, ", ".join(added))

    def own_node(self) -> str:
        """This station's place in its group, as a camera names it ('' without a tunnel end of its own)."""
        from group_server import wg_node

        hub = self._wireguard
        key = hub.own_key() if hub is not None and hasattr(hub, "own_key") else ""
        return wg_node(key) if key else ""

    def _own_station(self) -> dict:
        """This station as a camera knows it: {node, key, ssh, box, address}, {} without a tunnel end of its own.
        box "": its secret could not be read now (meet.HubToken): no camera is told this station then."""
        from group_server import wg_node

        hub = self._wireguard
        key = hub.own_key() if hub is not None and hasattr(hub, "own_key") else ""
        address = hub.direct_address() if key and hasattr(hub, "direct_address") else ""
        if not key or not address:
            return {}
        # this PC's own key (a camera with station lists knows the station by it); the account's where there is none
        ssh_key = getattr(self._passwords, "pc_key", None) or getattr(self._passwords, "ssh_key", None)
        try:
            ssh = ssh_key.public_line() if ssh_key is not None else ""
        except Exception:  # noqa: BLE001
            ssh = ""
        return {"node": wg_node(key), "key": key, "ssh": ssh, "box": hub.direct_box(), "address": address}

    def _peers_step(self, session, device_id) -> dict:
        """The stations this camera lets in, written whole when they differ (camera_peers; plan «прямі тунелі», PR 7).
        Never blocks preparation: {state: ok / same / old (a firmware before it) / no-hub / wait (the group or the
        cloud is not ready: nothing written) / not-listed / armed / full / busy / key-stays / failed, added: [who got
        access], kept}."""
        hub, own = self._wireguard, self._own_station()
        if hub is None or not own:
            return {"state": "no-hub"}
        item = next((x for x in self._devices.items if x.get("id") == device_id), None)
        before = (((item or {}).get("openipcIdentity") or {}).get("prepared") or {}).get("peers") or {}
        result = dict(
            self._peers_work(session, device_id, hub, own, before), sig=self._sig(device_id), at=int(time.time())
        )
        if result.get("state") == "unkept":
            # written, and its writer could not say «it is me»: not done. Counted, so it is not written in a loop.
            result["tries"] = int(before.get("tries") or 0) + 1
        return result

    def _access_now(self, device_id, camera_key, status, before) -> dict:
        """The cloud's list for this camera (cloud_cameras.access_for). A new word is asked for a camera whose mailbox
        secret is to be made anew; none while the camera has not reached the cloud since the last one was given (a
        camera with no internet would get a word, and a write, at every look)."""
        if not callable(self._access):
            return {"state": "alone"}
        more = {}
        if status["renew"]:
            more["renew"] = True
        if before.get("word") and status["looked"] < 0:
            more["new_word"] = False
        try:
            access = dict(self._access(device_id, camera_key, status["box"], **more))
        except Exception:  # noqa: BLE001 - no list = nothing touched
            return {"state": "wait"}
        if "new_word" in more:
            access["wordHeld"] = True  # still owed: asked for once the camera reaches the cloud
        return access

    def _peers_work(self, session, device_id, hub, own, before=None) -> dict:
        _, out = session.run(camera_peers.STATUS_COMMAND)
        status = camera_peers.parse_status(out)
        if status["api"] < camera_peers.API or not status["box"]:
            return {"state": "old"}
        if status["pending"]:
            # what this station wrote before and could not confirm then (the link it was written over went away)
            session.run(camera_peers.kept_command(own["node"]))
        if not own["box"]:
            return {"state": "wait"}  # the camera keeps its lists: never «no-hub», which writes the way before
        code, out = session.run(wireguard_hub.PUBKEY_COMMAND)
        camera_key = ((out or "").strip().splitlines() or [""])[-1]
        if code != 0 or not wireguard_hub.valid_key(camera_key):
            return {"state": "failed"}
        access = self._access_now(device_id, camera_key, status, before or {})
        own_n = access.get("ownN")
        if isinstance(own_n, int) and hasattr(hub, "direct_own_n"):
            # the cloud gave this station another address (its first one is somebody's in the group)
            if not hub.direct_own_n(own_n):
                return {"state": "wait"}
            own = self._own_station() or own
        _, out = session.run(camera_peers.PEER_LIST_COMMAND)
        current = camera_peers.parse_peers(out)
        member = bool(getattr(hub, "member_now", lambda: False)())
        if access.get("state") == "ok":
            want = camera_peers.wanted(access, own, hub_pc=not member)
            if want is None:
                return {"state": "not-listed"}
        elif access.get("state") == "alone" and not member:
            # this PC is the hub of its cameras: its key is the hub's peer there already, never a station line too
            if not access.get("word"):
                return {"state": "hub"}
            want = {"peers": sorted(current), "keys": []}
        elif access.get("state") == "alone":
            want = camera_peers.alone(current, own)
        else:
            return {"state": "wait"}
        if want is None:
            return {"state": "failed"}
        _, config_now = session.run(f"cat {wireguard_hub.CAMERA_CONFIG} 2>/dev/null")
        if not (config_now or "").strip():
            return {"state": "no-hub"}  # the hub's part is written first (_wireguard_step)
        import direct_address

        address = access.get("address") or direct_address.address(camera_key, "camera")
        config = camera_peers.with_direct_address(config_now, address)
        word = str(access.get("word") or "")
        _, keys_now = session.run(station_ssh_key.READ_CAMERA_KEYS)
        if want["keys"]:
            # Logins are only added until every PC of the group has said its own key, and nothing is ever dropped by a
            # station whose own named key is not on the camera yet (camera_peers.keys_to_write).
            _, open_now = session.run(camera_peers.OPEN_KEYS_COMMAND)
            own_line = camera_peers.ssh_line(own.get("ssh"), own.get("node"))
            want = dict(
                want,
                keys=camera_peers.keys_to_write(
                    want["keys"], keys_now, open_now, own_line, whole=access.get("whole") is True
                ),
            )
        result = {"state": "same", "stations": len(want["peers"]), "added": []}
        if word or camera_peers.differs(want, current, keys_now, config, config_now):
            if self._touch.now(device_id, session):
                return {"state": "armed"}  # they took off meanwhile: nothing is written under them
            try:
                command = camera_peers.apply_command(config, want, own["node"], word)
            except ValueError:
                return {"state": "failed"}
            code, _ = session.run(command)
            if code != 0:
                return {"state": camera_peers.REFUSED.get(code, "failed")}
            kept, _ = session.run(camera_peers.kept_command(own["node"]))
            _, out = session.run(camera_peers.STATUS_COMMAND)
            after = camera_peers.parse_status(out)
            names = access.get("names") or {}
            from group_server import wg_node

            new = [k for k in camera_peers.added(want, current) if k != own["key"]]
            # Done only when the camera itself says nothing waits: a writer whose word did not arrive (the link it
            # wrote over was made anew, the session went) would have its list taken back by the camera in 120 s.
            done = after["api"] >= camera_peers.API and not after["pending"] and (kept == 0 or bool(after["box"]))
            result = {
                "state": "ok" if done else "unkept",
                "stations": len(want["peers"]),
                "added": [names.get(wg_node(k)) or "станція " + wg_node(k) for k in new] if done else [],
                "kept": done,
                "word": bool(word),
            }
            if after["box"]:
                status = dict(status, box=after["box"])  # a mailbox secret made anew: its new id, at once
        if access.get("wordHeld"):
            result["word"] = True
        # the camera as this station's own peer (the group server's PC talks to it through its hub as before)
        if any(p[0] == own["key"] for p in want["peers"]):
            hub.direct_camera(device_id, camera_key, status["box"], direct_address.n_of(camera_key, "camera", address))
        return result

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
        # Read first: the hub learns which rendezvous id this camera holds (it publishes under the older public id
        # only while some camera still has it; audit 2026-12-18).
        _, current = session.run(f"cat {wireguard_hub.CAMERA_CONFIG} 2>/dev/null")
        config = hub.camera_config(device_id, camera_key[0], has=wireguard_hub.meet_hub_in(current))
        if not config:
            return {"state": "failed"}
        config = camera_peers.keep_direct(config, current)  # its direct address is the stations' step's, not the hub's
        out = {"state": "ok", "address": hub.address_of(device_id), "sig": signature}
        plain = wireguard_hub.plain_config(config)
        if (current or "").strip() == config.strip():
            return out
        if self._touch.now(device_id, session):
            return {"state": "armed"}  # they took off meanwhile: this link is not restarted under them
        # Only the hub's addresses changed: written without a restart (the link the video goes over stays up).
        code, _ = session.run(wireguard_hub.set_command(config, wireguard_hub.restart_needed(current, config)))
        if code != 0 and code not in camera_pass.REFUSED and plain != config:
            # An older uhwg (before the rendezvous, our image < v0.2.4) refuses its keys: the plain config there.
            out["meet"] = False
            if (current or "").strip() == plain.strip():
                return out
            code, _ = session.run(wireguard_hub.set_command(plain, wireguard_hub.restart_needed(current, plain)))
        return out if code == 0 else {"state": camera_pass.REFUSED.get(code, "failed")}

    def _pass_step(self, session, device_id) -> dict:
        """The camera's own pass to the cloud (camera_pass; plan «акаунти і групи», step 4): {state: ok / old (sure:
        a firmware without it said so itself) / other (a pass this account never had: someone else's camera) / armed / failed /
        no-store, hash: its first 16 hex, cloud: pinned in the cloud}. Never blocks preparation; never while armed
        (the camera refuses then too)."""
        get = getattr(self._passwords, "cloud_pass", None)
        if not callable(get):
            return {"state": "no-store"}
        host = getattr(session, "host", "")
        for _again in range(2):
            code, out = session.run(camera_pass.HASH_COMMAND)
            camera_hash = camera_pass.parse_hash(out)
            if camera_hash is not None:
                break
            if code == 1:  # an older uhwg: «usage: …»
                return {"state": "old", "sure": True}
        else:
            # No answer is no older firmware (CI 2026-12-24): noted as «old» it was never asked again.
            camera_journal.note(host, "пропуск до хмари: камера не відповіла, спробую ще раз", f"код {code}")
            return {"state": "failed"}
        try:
            passes = get(device_id) or {}
        except Exception:  # noqa: BLE001 - no store: nothing changed on the camera
            passes = {}
        current, previous = passes.get("current", ""), list(passes.get("previous") or [])
        if not camera_pass.valid(current):
            return {"state": "no-store"}
        what = camera_pass.decide(camera_hash, current, previous)
        if what == "other":
            return {"state": "other"}
        if self._armed() is True:
            return {"state": "armed"}
        if what == "set":
            code, _ = session.run(camera_pass.set_command(current))
            refused = camera_pass.REFUSED.get(code)
            if refused:
                return {"state": refused}
            _, out = session.run(camera_pass.HASH_COMMAND)
            if code != 0 or camera_pass.parse_hash(out) != camera_pass.pass_hash(current):
                camera_journal.note(host, "пропуск до хмари: камера його не записала, спробую ще раз", f"код {code}")
                return {"state": "failed"}
        code, out = session.run(wireguard_hub.PUBKEY_COMMAND)
        key = ((out or "").strip().splitlines() or [""])[-1]
        cloud = False
        if code == 0 and wireguard_hub.valid_key(key):
            # the cloud may still hold one of this account's earlier passes (a rotation done offline): newest first
            for old in [""] + list(reversed(previous)):
                if camera_pass.register(key, current, old=old):
                    cloud = True
                    break
        return {"state": "ok", "hash": camera_pass.pass_hash(current)[:16], "cloud": cloud}

    def _pass_due(self, device_id, prepared) -> bool:
        """Our camera whose pass is not on it and in the cloud yet (a new camera, a rotation, offline before)."""
        noted = prepared.get("cloudPass") or {}
        if noted.get("state") == "direct" or (noted.get("state") == "old" and noted.get("sure")):
            return False  # an older firmware: prepared again when its build changes; direct: the camera asks itself
        get = getattr(self._passwords, "cloud_pass", None)
        try:
            passes = get(device_id, create=False) if callable(get) else {}
        except Exception:  # noqa: BLE001
            passes = {}
        current = (passes or {}).get("current", "")
        if not camera_pass.valid(current):
            return callable(get) and bool(getattr(self._passwords, "available", True))  # no Credential Manager: never
        return not (
            noted.get("state") == "ok"
            and noted.get("cloud")
            and noted.get("hash") == camera_pass.pass_hash(current)[:16]
        )

    def _keys_step(self, session, device_id, rekey=False) -> str:
        """Who may log in to this camera: exactly the group's stations (this one always). Never on a camera outside the
        group, never without the list from the group's server: «no-group» / «same» / «ok» / «failed»; «later»: the
        camera has the list and has not finished with it (APPLY_KEYS: anything but 0), asked again.
        rekey («Вийти на всіх інших ПК»): a camera outside any group gets this station's new key alone (the account's
        other PCs get the same key from the cloud); a group camera still waits for the group's list."""
        try:
            group_keys = self._station_keys()
        except Exception:  # noqa: BLE001 - no list = nothing touched
            group_keys = None
        if rekey and not self._group_active(device_id):
            group_keys = []
        elif group_keys is None or not self._group_active(device_id):
            return "no-group"
        ssh_key = getattr(self._passwords, "ssh_key", None)
        try:
            own = ssh_key.public_line() if ssh_key is not None else ""
        except Exception:  # noqa: BLE001
            own = ""
        # The group's list may still name an older key of this account (before «Вийти на всіх інших ПК» reached the
        # group's server): never written back onto a camera.
        old = getattr(ssh_key, "old_blobs", None)
        try:
            gone = old() if callable(old) else set()
        except Exception:  # noqa: BLE001 - unreadable key store: nothing filtered
            gone = set()
        group_keys = [k for k in group_keys if station_ssh_key.key_blob(k) not in gone]
        wanted = station_ssh_key.wanted_keys(group_keys, own)
        if not wanted:
            return "failed"
        _, current = session.run(station_ssh_key.READ_CAMERA_KEYS)
        same = station_ssh_key.same_keys(current, wanted)
        code, _ = session.run(station_ssh_key.APPLY_KEYS if same else station_ssh_key.camera_keys_command(wanted))
        if code != 0:
            return "later"
        return "same" if same else "ok"

    # --- «Вийти на всіх інших ПК» (key_rotation) -------------------------------------------------------------
    def _rekey_session(self, session, device_id, ours) -> dict:
        """On the camera: its flash mark signed again with the station's new key (a mark of this account's old key
        only), and on Uhiles its list of station keys written anew without the old one."""
        ok, by = True, ""
        if self._marks is not None:
            _, out = session.run(flash_mark.READ_COMMAND)
            mark = flash_mark.parse_read(out)["mark"]
            macs = (mark or {}).get("macs") or []
            if mark and mark.get("pub") != self._marks.public() and self._marks.trust(mark, macs) == "own":
                new = self._marks.make(macs)
                ok = bool(new)
                if new:
                    session.run(flash_mark.write_command(new))
                    _, out = session.run(flash_mark.READ_COMMAND)
                    ok = flash_mark.parse_read(out)["mark"] == new
                    if ok:
                        self._marks.marked(new)
                        by = flash_mark.station_id(new["pub"])
        if ours:
            # A camera with station lists gets its list (every PC's own key by name, the account's new key as the
            # cloud names it): the whole list of the older way would drop the other PCs' keys. The old account key
            # then leaves by the camera's own rule, once it holds the new one.
            lists = self._peers_step(session, device_id)
            if lists.get("state") in ("old", "no-hub") or self._sig(device_id) in ("", "alone"):
                ok = self._keys_step(session, device_id, rekey=True) in ("ok", "same") and ok
                if lists.get("state") not in ("old", "no-hub"):
                    # (its list again where the cloud gives one. A camera in no group has none: it opens to the
                    # account's new key alone, which every PC of the account has)
                    self._peers_step(session, device_id)
            else:
                ok = lists.get("state") in ("ok", "same") and ok
        return {"state": "done", "ok": ok, "by": by}

    def _rekey(self, device_id, host):
        answer = {"ok": False}
        try:
            ours = self._key_only(device_id)
            logins = self._logins(device_id, host) if ours else self._identity_logins(device_id, host)
            answer = camera_setup.with_camera(
                host,
                logins,
                self._shell,
                self._unless_flown(device_id, lambda session: self._rekey_session(session, device_id, ours)),
            )
            answer = dict(answer, ok=answer.get("state") == "done" and bool(answer.get("ok")))
            if answer["ok"] and not ours:
                answer["ok"] = bool(self._passwords.ensure_now(device_id, host))
        except Exception:  # noqa: BLE001 - tried again in a minute
            answer = {"ok": False}
        finally:
            self._rekeyed.emit(device_id, dict(answer))

    def _rekey_done(self, device_id, answer):
        self._busy = ""
        if answer.get("ok"):
            self._rekey_next.pop(device_id, None)
            item = next((x for x in self._devices.items if x.get("id") == device_id), None)
            prepared = ((item or {}).get("openipcIdentity") or {}).get("prepared") or {}
            if answer.get("by") and prepared.get("flash"):
                self._devices.mark_prepared(device_id, dict(prepared, flash=dict(prepared["flash"], by=answer["by"])))
            self._rotation.done(device_id)
        self.changed.emit()
        self._soon()

    def hurry(self):
        """A station left the group (CloudGroup.left): every camera this station reaches asks the cloud now who goes,
        and has its list looked at, instead of at its own pace. The camera obeys only the cloud's answer, and nothing
        is done to a camera that is flown (``_unless_flown``, and the camera's own rule)."""
        for item in self._devices.items:
            prepared = (item.get("openipcIdentity") or {}).get("prepared") or {}
            if item.get("archived") or not prepared.get("ours"):
                continue
            self._hurried.add(item.get("id", ""))
            self._wg_next.pop(item.get("id", ""), None)
        self.check()

    def _wg_sync(self, device_id, host):
        answer = {"state": "failed"}
        if device_id in self._hurried:
            self._hurried.discard(device_id)
            try:
                # its own session: a camera that takes a station away closes the open sessions, this one too
                camera_setup.with_camera(
                    host,
                    self._logins(device_id, host),
                    self._shell,
                    self._unless_flown(
                        device_id, lambda session: {"state": "done", "look": session.run(camera_peers.LOOK_NOW)}
                    ),
                )
            except Exception:  # noqa: BLE001 - the list is looked at below all the same
                pass
        try:
            answer = camera_setup.with_camera(
                host,
                self._logins(device_id, host),
                self._shell,
                self._unless_flown(
                    device_id,
                    lambda session: dict(self._link_steps(session, device_id), state="done"),
                ),
            )
        except Exception:  # noqa: BLE001 - tried again in 5 minutes
            pass
        finally:
            self._wg_synced.emit(device_id, dict(answer))

    def _wg_done(self, device_id, answer):
        self._busy = ""
        wireguard = answer.get("wireguard") if answer.get("state") == "done" else None
        item = next((x for x in self._devices.items if x.get("id") == device_id), None)
        noted = prepared = ((item or {}).get("openipcIdentity") or {}).get("prepared") or {}
        cloud = answer.get("cloudPass") if answer.get("state") == "done" else None
        peers = answer.get("peers") if answer.get("state") == "done" else None
        if answer.get("state") == "done":
            self._refusals[device_id] = refusal_text(wireguard, cloud, peers)
            later = answer.get("keys") == "later"
            if prepared and later != bool(prepared.get("keysLater")):
                prepared = {k: v for k, v in prepared.items() if k != "keysLater"}
                prepared.update({"keysLater": True} if later else {})
        if isinstance(peers, dict) and prepared:
            self._note_access(device_id, peers)
            prepared = dict(prepared, peers={k: v for k, v in peers.items() if k != "added"})
            if peers.get("state") == "unkept":
                # its writer says «it is me» at the next look (the camera waits 120 s for it); after a few writes
                # nobody could confirm, only now and then
                soon = int(peers.get("tries") or 0) <= camera_peers.UNKEPT_TRIES
                self._wg_next[device_id] = self._clock() + (camera_peers.UNKEPT_S if soon else camera_peers.CHECK_S)
            elif peers.get("word"):
                # the camera says the cloud's word at its next look: looked at again later, not every 5 minutes
                self._wg_next[device_id] = self._clock() + RECHECK_S * 6
        if isinstance(cloud, dict) and prepared and cloud.get("state") not in ("armed", "full", "busy", "failed"):
            prepared = dict(prepared, cloudPass=cloud)
            if cloud.get("state") == "other":
                # someone else's camera (in a group): looked at again now and then, not every 5 minutes
                self._wg_next[device_id] = self._clock() + RECHECK_S * 6
        if isinstance(wireguard, dict) and prepared and wireguard.get("state") == "ok":
            prepared = dict(prepared, wireguard=wireguard)
            calm = not self._pass_due(device_id, prepared) and not self._peers_due(device_id, prepared)
            if calm and not prepared.get("keysLater") and (prepared.get("cloudPass") or {}).get("state") != "other":
                self._wg_next.pop(device_id, None)  # else tried again in 5 minutes (offline: the cloud later)
        if prepared is not noted:  # all of it at once; the same as before is told to nobody (Devices.mark_prepared)
            self._devices.mark_prepared(device_id, prepared)
        self.changed.emit()
        self._soon()

    def _note_update(self, device_id, update):
        """An older build of the pinned family: kept on the home screen, looked at again in 5 minutes."""
        self._updates[device_id] = dict(update)
        self._states[device_id] = "needs-flash"
        self._flash[device_id] = {"way": "network", "reason": FLASH_REASON["update"], "code": "update"}
        self._next[device_id] = float("inf") if device_id in self._driven else self._clock() + RECHECK_S

    def release_told(self, device_id, text):
        """Its /etc/os-release, read by the login that asked who flies it: known at once that it is on an older build,
        though its full check waits for the end of another station's flight."""
        item = next((x for x in self._devices.items if x.get("id") == device_id), {})
        prepared = (item.get("openipcIdentity") or {}).get("prepared")
        if not text or not prepared or self._busy == device_id or not self._on_home(device_id):
            return
        update = firmware_pin.update_for(text)
        if update and self._is_virtual(self._host(item)):
            update = firmware_pin.update_for(text, virtual=True)
        if (update or {}) == self._updates.get(device_id, {}):
            return
        if update:
            flown = self._states.get(device_id) == "flown"
            self._note_update(device_id, update)
            if flown:  # the camera's notes say so: that stays until the check
                self._states[device_id] = "flown"
        else:
            said = firmware_pin.parse_release(text)
            if not (said.get("BUILD_OPTION") and said.get("UHYLIANT_VERSION")):
                return  # half an answer does not take «Оновити» away
            self._updates.pop(device_id)  # its pilot's station has updated it
            self._flash.pop(device_id, None)
            self._states.pop(device_id, None)
        self._next.pop(device_id, None)  # the full check: as soon as the camera is free
        self.changed.emit()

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
        if state != "offline":
            self._settle(device_id)
        elif device_id in self._online and device_id not in self._await:
            self._expects(device_id)  # online, but its last look got no answer: not checked any more
        update_found = state == "needs-flash" and result.get("flashReason") == "update" and result.get("update")
        if (
            state in ("needs-claim", "needs-flash", "station-old")
            and same is not True
            and not update_found
            and self._on_home(device_id)
        ):
            # Not proven to be this camera: it stays on the home screen and is looked for (owner, 2026-12-08).
            for key in ("flashWay", "flashReason", "update", "newer"):
                result.pop(key, None)
            state = "elsewhere"
            if moved and moved != host:
                self._devices.take_host(device_id, moved, "")
        identity = {k: result.pop(k, None) for k in ("action", "target", "mac", "macs", "chip")}
        if state == "identity":
            if self._states.get(device_id) == "working":
                self._states.pop(device_id)
            self._other_camera(device_id, host, identity)
            self.changed.emit()
            self._soon()
            return
        self._refusals[device_id] = refusal_text(result.get("wireguard"), result.get("cloudPass"), result.get("peers"))
        self._note_access(device_id, result.get("peers"))
        if "peers" in result:
            result["peers"] = {k: v for k, v in result["peers"].items() if k != "added"}
        way, reason = result.pop("flashWay", ""), result.pop("flashReason", "")
        update = result.pop("update", None)
        newer = result.pop("newer", None)
        if state == "station-old" and newer:
            self._newer[device_id] = dict(newer)
        else:
            self._newer.pop(device_id, None)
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
            self._devices.note_camera_identity(
                device_id, identity["mac"] or "", identity["macs"] or (), chip=identity["chip"] or ""
            )
            self._states.pop(device_id, None)
            self._next.pop(device_id, None)
        else:
            self._states[device_id] = state
            # A camera the window adds is tried again only when the window says so.
            retry = OFFLINE_RETRY_S if state == "offline" else RETRY_S
            self._next[device_id] = float("inf") if device_id in self._driven else self._clock() + retry
            if state in ("elsewhere", "offline") and moved and moved != host:
                if state == "offline":
                    self._devices.take_host(device_id, moved, "")
                self._next.pop(device_id, None)  # seen at its new address: prepared there at once
        self.changed.emit()
        self._soon()
