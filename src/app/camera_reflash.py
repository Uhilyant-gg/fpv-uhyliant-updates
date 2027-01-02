"""«Прошити цією станцією» over the network (owner, 2026-12-05: «Станція передає прошивку»).

A camera this station does not trust (flash_mark) is flashed from scratch with one button: the station downloads
Uhiles, our own firmware, for the camera's chip itself (checked by its SHA-256, the same as the adapter path), checks the package's kernel and root file system on the PC, sends the whole package to the camera's RAM
(/tmp) over SSH, checks it there by MD5, writes a token into U-Boot's settings (camera_refind: the camera is found by
it wherever it comes back), notes the flash as pending (the camera's MACs, the token) and runs OpenIPC's own
`sysupgrade --archive=<package> -n` (the camera's overlay — every old setting, password, key and script — is wiped).
The camera needs no internet (-z: sysupgrade does not update itself).

The whole package, never the kernel and the root file system apart: the official builds since 2026-12 run the «split»
NOR layout and refuse `--kernel/--rootfs` there («upgrades from firmware.bin … Nothing was written», found on the
owner's SSC30KQ on 2026-12-07). A sysupgrade that ends while the camera still answers did not flash: the station says
so with the camera's own words, never «rebooting».

Which firmware: always Uhiles (own_firmware), the only firmware the station puts on a camera (owner, 2026-12-08).
The camera may run anything before (official OpenIPC, an older Uhiles): sysupgrade there writes ours.

The camera reboots by itself; the station forgets its old SSH key and its own password (both went with the wipe)
and «Підготовка камери» finds it wiped, writes this station's signed mark onto it and prepares it as usual.

«Повернути стандартну прошивку» (owner, 2026-12-21; restore_stock): the same way back to the official OpenIPC build of
the camera's chip (firmware_pin.STOCK): Uhiles's protection goes (its key-only login, its id, its WireGuard), the
camera comes back wiped with the official firmware's first-setup page (a person sets root's password there). The
camera's licence stays bound to it, so Uhiles can be put back later for free («Пристрої» → «Додати»). Never while the
drone is known armed or someone in the group flies this camera; no flash mark is noted for it.

Never while the drone is known armed. Only the SigmaStar SSC30KQ is supported (as the adapter path); any other
camera, or one the station cannot log into, is flashed with the adapter or programmer (CameraFlashPanel).
"""

from __future__ import annotations

import hashlib
import inspect
import ipaddress
import re
import shlex
import socket
import threading
import time

from PySide6.QtCore import Property, QObject, Signal, Slot

import camera_copies
import camera_flash_backup
import camera_identity
import camera_journal
import camera_refind
import camera_sensor
import camera_setup
import firmware_pin
import flash_mark
import nor_layout as nl
import own_firmware
import upgrade_progress
import who_flies
from camera_sensor import COMMAND as SENSOR_COMMAND
from camera_sensor import SENSOR
from camera_touch import CameraTouch

PLATFORM = "ssc30kq"  # the one chip a Uhiles image is pinned for today; never assumed for a camera (see chip_of)
# The camera's own word about its chip, asked on the camera right before anything is sent (audit 2.1.37: the chip was
# taken as SSC30KQ when the search had not learned it, and a wrong chip's image can brick a board). U-Boot's «soc»
# first, as camera_inspect reads it; ipcinfo may name only the family («ssc33x»), which proves nothing.
CHIP_COMMAND = "fw_printenv -n soc 2>/dev/null | grep . || ipcinfo --chip-name 2>/dev/null"
PACKAGE = "/tmp/uh-firmware.tgz"
LOG = "/tmp/uh-sysupgrade.log"
UPGRADE = f"sysupgrade --archive={PACKAGE} -n --force_ver -z"
# «Оновити» (owner, 2026-12-07 «Б»): the same family again, the camera's settings KEPT (no -n): sysupgrade puts the
# overlay back after the new image — the station's keys, the SSH host key, the id, the flash mark, WireGuard stay, so
# the camera comes back and is taken by itself. When image + settings do not fit, sysupgrade refuses before writing
# anything; the station then flashes once more with -n (our image takes the station's key from U-Boot again).
UPGRADE_KEEP = f"sysupgrade --archive={PACKAGE} --force_ver -z"
UPDATE = UPGRADE_KEEP  # the name main used (#388)
# An older OpenIPC sysupgrade (v1.0.48, the owner's second drone, 2026-12-16) knows no «split» firmware.bin: given the
# package it finds no uImage, says «not found. Aborting.» and reboots the camera with nothing written. Such a camera
# gets the kernel and the root file system as two files instead (cut from the same checked package on the PC), each
# only when it fits the camera's own partition; the layout in U-Boot stays as it is.
OLD_SYSUPGRADE = (
    "f=$(ls /usr/sbin/sysupgrad[e] 2>/dev/null); [ -n \"$f\" ] && ! grep -q firmware.bin \"$f\" && echo parts; true"
)
KERNEL_FILE = f"/tmp/uImage.{PLATFORM}"
ROOTFS_FILE = f"/tmp/rootfs.squashfs.{PLATFORM}"
UPGRADE_PARTS = f"sysupgrade --kernel={KERNEL_FILE} --rootfs={ROOTFS_FILE} -n --force_ver -z"
WAIT_S = 300  # writing the flash takes a minute or two on the camera
POLL_S = 3.0
GONE_S = 20.0  # sysupgrade has ended: a camera still answering this long after it did not reboot = not flashed
# What OpenIPC's sysupgrade says when it writes nothing (its own words; checked in lower case).
FOLLOW_CONNECT_S = 20.0  # after the RAM hand-off: how long its log server may take to start listening
FOLLOW_QUIET_S = 30.0  # no new line this long on the followed log: the camera is rebooting
LIVE_EVERY_S = 0.5  # progress told to the window at most this often (the send's pieces come much faster)
REFUSED = ("error", "failed", "not found", "usage", "nothing was written", "aborting", "invalid", "cannot")

TEXT = {
    "download-own": "Завантажую прошивку Uhiles…",
    "no-key": "У станції немає ключа для входу на камеру (сховище Windows недоступне): прошивку Uhiles не ставлю.",
    "env": "Камера не прийняла ключ станції для прошивки Uhiles. Спробуйте ще раз.",
    "send": "Передаю прошивку на камеру…",
    "send-lost": "Зв’язок із камерою зник під час передачі прошивки, на камері нічого не змінено. Спробуйте ще раз, коли "
    "камера буде на зв’язку.",
    # The same after a step that changed the camera already (the boot loader's settings, one copy again).
    "send-lost-later": "Зв’язок із камерою зник. Нову прошивку не записано, камера працює на попередній. Спробуйте ще раз, "
    "коли камера буде на зв’язку.",
    # The answer to the write's start was lost: it may be writing.
    "write-lost": "Зв’язок із камерою зник на початку запису: вона, можливо, вже пише прошивку. Не вимикайте її живлення 5 хв, "
    "потім спробуйте ще раз.",
    "write": "Камера записує прошивку. Не вимикайте її (1–3 хв)…",
    "reboot": "Камеру прошито, вона перезапускається. Далі станція підготує її сама.",
    "armed": "Дрон може бути в польоті: прошивати не можна.",
    "no-access": "Станція не може увійти на камеру. Прошийте її через адаптер або програматор.",
    "unreachable": "Камера не відповідає по мережі.",
    "chip": "Ця камера не SSC30KQ: прошивка по мережі для неї не підтримується. Скористайтеся адаптером.",
    "same": "На камері вже стоїть ця сама прошивка Uhiles {version}: нічого не записано, станція камеру не чіпала.",
    "chip-other": "Чип цієї камери — {chip}: прошивки Uhiles для нього немає, нічого не записано.",
    "sensor-other": "Сенсор цієї камери — {sensor}: прошивка Uhiles поки лише для IMX335, нічого не записано. Якщо в "
    "камері справді IMX335, прошийте її через адаптер або програматор; з іншим сенсором вона лишиться без відео.",
    "chip-unknown": "Станція не змогла визначити чип камери, тому нічого не записала: чужа прошивка може зіпсувати "
    "плату. Спробуйте ще раз або прошийте через адаптер.",
    "failed": "Не вдалося прошити камеру по мережі. Спробуйте ще раз або через адаптер.",
    "refused": "Камера відмовилась записати прошивку, нічого не змінено: ",
    "refused-later": "Камера відмовилась записати нову прошивку й працює на попередній: ",
    "corrupt": "Прошивка дійшла до камери пошкодженою. Спробуйте ще раз.",
    "layout": "Камера відмовилась записати прошивку, нічого не змінено: не вдалося прочитати розмітку флешки камери. "
    "Прошийте її через адаптер.",
    "layout-later": "Нову прошивку не записано: не вдалося прочитати розмітку флешки камери. Камера працює на попередній. "
    "Прошийте її через адаптер.",
    # Before the change to two copies there is no way without the copy.
    "backup-first": "Копію флешки камери не збережено: {why}. Без неї станція не почала оновлення, на камері нічого не "
    "змінено.",
    "backup": "Копію флешки камери не збережено ({why}), тому нічого не записано. Без копії старе з камери вже не "
    "повернути. Спробуйте ще раз або прошийте без копії.",
    "no-fit": "Прошивка Uhiles не вміщається в розділи флешки цієї камери, нічого не змінено. "
    "Прошийте її через адаптер.",
    "download-stock": "Завантажую стандартну прошивку OpenIPC…",
    "stock-chip": "Стандартної прошивки для чипа цієї камери у станції немає: повернути її можна лише через адаптер.",
    "stock-done": "Камеру повернуто на стандартну прошивку OpenIPC {version}, вона перезапускається. Захисту Uhiles на ній "
    "більше немає. Вхід: користувач root, пароль задаєте самі на сторінці камери при першому вході. Ліцензія лишається "
    "за цією камерою: Uhiles можна поставити знову безкоштовно («Пристрої» → «Додати»).",
    "flying": "На цій камері зараз летять: прошивати не можна.",
    "who-flies": "Перевіряю, чи ніхто зараз не летить на цій камері (після її ввімкнення до 2 хв)…",
    "closed": "Вікно закрито до початку прошивання: на камері нічого не змінено.",
    "flying-unknown": "Невідомо, чи ніхто зараз не летить на цій камері: прошивати поки не можна. Спробуйте ще раз за хвилину.",
    "write-one": camera_copies.TEXT["one-copy"],
    "ask-loader": camera_copies.TEXT["ask"],
    "leave-copies": camera_copies.TEXT["leave"],
    "not-back": "Камера не повернулась після перезапуску. Перевірте її живлення й мережу і спробуйте ще раз.",
}
PRESS = {
    "asks": {},
    "later": False,
    "clear": None,
    "root": None,
    "copied": False,
    "saved": "",
    "test": False,
    "ground": False,
    "unanswered": False,
    "wrote": False,
    "writing": False,
    "sensor": None,
    "set": False,
}
STARTS = 6  # one update restarts the camera in between at most so often (camera_copies: the question, one copy again)


def chip_of(text) -> str:
    """The chip the camera named (CHIP_COMMAND), lower case; "" when it said nothing usable."""
    lines = str(text or "").strip().splitlines()
    value = lines[0].strip().lower() if lines else ""
    return value if re.fullmatch(r"[a-z0-9_.-]{2,32}", value) else ""


def _sensor_left(press) -> str:
    """Said when nothing was flashed and the camera's own setting could not be put back: the link was lost."""
    if not press["set"]:
        return ""
    return f" Налаштування сенсора в ній виправлено на {SENSOR.upper()}, з яким вона працює: це їй не шкодить."


def _sensor_of(press):
    """What U-Boot's «sensor» is corrected to for Uhiles, "" = it stays as it is."""
    return SENSOR if press["sensor"] is not None else ""


def other_sensor(text) -> str:
    """The sensor the camera works with (camera_sensor.of) when Uhiles is not built for it, else ""."""
    return camera_sensor.other(camera_sensor.of(text))


def partition_sizes(text: str) -> dict:
    """/proc/mtd → {name: size in bytes} («mtd2: 00200000 00010000 "kernel"»)."""
    found = re.findall(r'(?m)^mtd\d+:\s+([0-9a-fA-F]+)\s+[0-9a-fA-F]+\s+"([^"]+)"', str(text or ""))
    return {name: int(size, 16) for size, name in found}


def _no_room(log: str) -> bool:
    """sysupgrade refused because the image and the kept settings do not fit together (it says «-n» there)."""
    text = str(log or "").lower()
    return " -n" in text or "without the settings" in text or "wipe" in text


def _answers(session) -> bool:
    """Is the camera still there? (An error of the last command: the link, or the camera's own.)"""
    try:
        session.run("true")
    except Exception:  # noqa: BLE001 - that is the answer
        return False
    return True


def _md5(data: bytes) -> str:
    return hashlib.md5(data).hexdigest()


MTDPARTS = re.compile(r"mtdparts=(\S+)")
SIZE = re.compile(r"(?:0x[0-9a-fA-F]+|[0-9]+[kKmM]?)")


class LayoutError(Exception):
    """The flash layout in U-Boot's settings cannot be made readable for sysupgrade: nothing was changed."""


def spell_out_layout(session):
    """U-Boot's bootargs with the flash layout written out, for OpenIPC's sysupgrade; the old value, or "" if unchanged.

    The owner's SSC30KQ (official 2.6.12.05-lite, 2026-12-07) keeps `mtdparts=…2048k(kernel),${rootmtd}(rootfs),…` in
    bootargs: U-Boot fills the size in at boot, but sysupgrade v1.0.91 reads the saved text, cannot size «${rootmtd}»
    and refuses («a flash layout this upgrade cannot turn into the split one … Nothing was written»). The station puts
    the sizes in, only when the result is exactly the layout the running kernel was given (/proc/cmdline), and reads it
    back; sysupgrade then rewrites the layout for the new firmware itself. A whole-variable layout (mtdparts=${mtdparts})
    is left as it is: sysupgrade follows that one.
    """
    code, out = session.run("fw_printenv -n bootargs 2>/dev/null")
    args = str(out or "").strip()
    found = MTDPARTS.search(args) if code == 0 else None
    if not found or "$" not in found.group(1) or re.fullmatch(r"\$\{?\w+\}?", found.group(1)):
        return ""
    layout = found.group(1)
    if re.search(r"\$(?!\{\w+\})", layout):
        raise LayoutError(layout)
    spelled = layout
    for name in sorted(set(re.findall(r"\$\{(\w+)\}", layout))):
        code, value = session.run(f"fw_printenv -n {name} 2>/dev/null")
        value = str(value or "").strip()
        if code != 0 or not SIZE.fullmatch(value):
            raise LayoutError(layout)
        spelled = spelled.replace("${" + name + "}", value)
    _, line = session.run("cat /proc/cmdline")
    running = MTDPARTS.search(str(line or ""))
    if not running or running.group(1) != spelled:
        raise LayoutError(layout)
    new = args[: found.start(1)] + spelled + args[found.end(1) :]
    session.run(f"fw_setenv bootargs {shlex.quote(new)}")
    _, back = session.run("fw_printenv -n bootargs 2>/dev/null")
    if str(back or "").strip() != new:
        session.run(f"fw_setenv bootargs {shlex.quote(args)}")
        raise LayoutError(layout)
    return args


def _reason(log: str) -> str:
    """The line of sysupgrade's log that says why (colour codes removed), at most 200 characters."""
    lines = [re.sub(r"\x1b\[[0-9;]*m", "", x).strip() for x in str(log or "").splitlines()]
    lines = [x for x in lines if x]
    why = next((x for x in reversed(lines) if any(w in x.lower() for w in REFUSED)), lines[-1] if lines else "")
    return why[:200] or "без пояснення"


class CameraReflash(QObject):
    changed = Signal()
    _done = Signal(str, "QVariantMap")
    _say = Signal(str, str)
    _live = Signal(str, "QVariantMap")  # what the camera does right now: {"text", "percent", "detail"}
    _trial = Signal(str, "QVariantMap")  # a camera on a trial start between two steps (camera_copies)

    def __init__(
        self,
        devices,
        passwords,
        shell,
        acquisition,
        marks,
        forget_host=lambda host: None,
        armed=lambda: None,
        host_for=None,
        prepare_again=lambda device_id: None,
        flying=lambda device_id: False,
        test_package=lambda host, ours=False: "",
        ssh_key=None,
        backup_root=lambda: None,
        run_async=True,
        sleep=time.sleep,
        clock=time.monotonic,
        touch=None,
        station=lambda: "",
    ):
        super().__init__()
        self._devices, self._passwords, self._shell = devices, passwords, shell
        self._acq, self._marks = acquisition, marks
        self._forget_host, self._host_for = forget_host, host_for
        self._prepare_again = prepare_again
        # Never while this drone may be armed or somebody else flies the camera (camera_touch).
        self._touch = touch or CameraTouch(armed=armed, flown_by=flying)
        # camera_agent.flown_by_other: ... one outside the group too, whether its drone is known armed or not.
        self.flown_by_other = lambda device_id: False
        # camera_agent.flown_unsure: ... only because the camera has just started: waited for, neither refused nor let go.
        self.flown_unsure = lambda device_id: False
        self._waits_lock = threading.Lock()
        self._waits = {}  # device -> threading.Event: waits for the word with nothing begun on the camera, set = given up
        self._given_up = set()  # devices whose flash was given up in that wait and has not ended yet (_finish)
        # camera_agent.note_flown: ... as the camera's own note says in the login of the work; None = not known yet.
        self.note_flown = lambda device_id, session, **_own: who_flies.says_flown(session, self._station())
        # The virtual camera's own test firmware (virtual_camera_link), official or ours: test_package(host, ours).
        self._test_package = test_package
        self._station = station  # this station's id on the cameras: its own files there (camera_copies.mine)
        self._ssh_key = ssh_key  # the station's SSH key: our firmware takes keys only (own_firmware)
        # Where the full copy of a camera's flash goes before «Прошивка з нуля» (camera_flash_backup; None = no copy).
        self._backup_root = backup_root
        self._run_async, self._sleep, self._clock = run_async, sleep, clock
        self._states = {}  # device id -> {"state": working/done/failed, "text"}
        self._old_bootargs = ""  # U-Boot's bootargs before spell_out_layout, put back when sysupgrade refuses
        # licences.Licences.use(device_id, macs, ours) -> "" or why not: asked right before a camera is written.
        self.licence = None
        # camera_release.CameraRelease (or None): the cloud lets a camera on the stock firmware go (owner 2026-12-22).
        self.cloud_release = None
        # camera_copies.CopiesWatch (or None): follows the trial start of a camera with two copies of the firmware.
        self.copies = None
        self._seen_ids = {}
        self._trial.connect(lambda device_id, seen: self.copies is not None and self.copies.saw(device_id, seen))
        self._done.connect(self._finish)
        self._say.connect(self._progress)
        self._live.connect(self._on_live)

    @Property("QVariantMap", notify=changed)
    def states(self):
        return {k: dict(v) for k, v in self._states.items()}

    @Slot(str, result="QVariantMap")
    def stateFor(self, device_id):
        return dict(self._states.get(str(device_id or ""), {}))

    def busy(self, device_id) -> bool:
        return (self._states.get(device_id) or {}).get("state") == "working"

    def writing(self) -> bool:
        """Any camera is being flashed over the network now."""
        return any(s.get("state") == "working" for s in list(self._states.values()))

    def _host(self, device_id, item) -> str:
        host = self._host_for(device_id) if self._host_for is not None else ""
        return host or str(item.get("host", "")).strip()

    def _refuses(self, device_id) -> bool:
        why = self._touch.why(device_id) or ("flying" if self._known_flown(device_id) else "")
        if why:
            self._states[device_id] = {"state": "failed", "text": TEXT[why]}
            self.changed.emit()
        return bool(why)

    def waiting(self, device_id) -> bool:
        """The flash only waits for the word on who flies: nothing was begun on the camera."""
        return device_id in self._waits

    def give_up(self, device_id) -> bool:
        """The window was closed during that wait: no flash then. → it was still a wait."""
        with self._waits_lock:  # the wait ends in the flash's own thread: either it is still one, or the flash goes on
            over = self._waits.get(device_id)
            if over is not None:
                over.set()
                self._given_up.add(device_id)
        return over is not None

    def ending(self, device_id) -> bool:
        """The flash was given up (give_up) and only ends now: nothing is written, a new one can start in a moment."""
        return device_id in self._given_up

    def _known_flown(self, device_id) -> bool:
        return self.flown_by_other(device_id) and not self.flown_unsure(device_id)

    def _flown_now(self, device_id, session, press) -> str:
        """Right before the step that matters, in its own login: camera_touch's answer, then whether the camera's agent
        has a pilot now (who_flies), whatever is known about the arm state. Not known yet is waited for, with the same
        questions again each time."""
        waited, over = [], threading.Event()
        begun = press["later"] or press["unanswered"] or press["wrote"]

        def ask():
            if over.is_set():
                return "closed"
            why = self._touch.now(device_id, session)
            if why or self._known_flown(device_id):
                return why or "flying"
            # After this press's own restart of the camera: how long ago it said clearly that nobody flies.
            own = (
                {"cleared_ago": self._clock() - press["clear"]} if press["later"] and press["clear"] is not None else {}
            )
            flown = self.note_flown(device_id, session, **own)
            return None if flown is None else "flying" if flown else ""

        def waiting():
            if not waited:
                waited.append(True)
                if not begun:
                    self._waits[device_id] = over
                self._live.emit(device_id, {"text": TEXT["who-flies"], "percent": -1, "detail": ""})

        pause = over.wait if self._sleep is time.sleep else self._sleep  # a closed window ends the wait at once
        try:
            why = who_flies.settle(ask, waiting, pause, self._clock)
        finally:
            with self._waits_lock:
                self._waits.pop(device_id, None)
        if over.is_set():  # ... closed while the last question was on its way
            why = "closed"
        if why == "":
            press["clear"] = self._clock()
        if waited and why == "":
            self._live.emit(device_id, {"text": TEXT["send"], "percent": -1, "detail": ""})
        return "flying-unknown" if why is None else why

    def start(self, device_id, keep=False, no_backup=False, *, ground):
        """Flash this camera from scratch with Uhiles (our pinned image). keep: «Оновити» — Uhiles again with the
        camera's settings kept (UPGRADE_KEEP), the wipe only when they do not fit. no_backup: the person chose to
        flash without the copy of the old flash after it could not be made (camera_add «Прошити без копії»). ground: the
        window's question said that the drone must stand on the ground (camera_copies.GROUND)."""
        device_id = str(device_id or "")
        item = next((x for x in self._devices.items if x.get("id") == device_id), None)
        if item is None or self.busy(device_id):
            return
        if self._refuses(device_id):
            return
        identity = item.get("openipcIdentity") or {}
        # No default (universality rule): a chip the search already learned and that is not ours stops here; an
        # unknown one is asked on the camera itself (_flash, chip_of) before anything is sent.
        platform = str(identity.get("platform") or "").strip().lower()
        if platform and platform != PLATFORM:
            self._states[device_id] = {"state": "failed", "text": TEXT["chip"], "adapter": True}
            self.changed.emit()
            return
        host = self._host(device_id, item)
        try:
            private = ipaddress.ip_address(host).is_private
        except ValueError:
            private = False
        if not private:
            self._states[device_id] = {"state": "failed", "text": TEXT["unreachable"]}
            self.changed.emit()
            return
        sensor = str(identity.get("sensor") or SENSOR).lower()
        if own_firmware.pinned(PLATFORM) is None:
            self._states[device_id] = {"state": "failed", "text": TEXT["chip"], "adapter": True}
            self.changed.emit()
            return
        self._states[device_id] = {"state": "working", "text": TEXT["download-own"], "step": "send"}
        identity_wg = ((identity.get("prepared") or {}).get("wireguard") or {}).get("address")
        camera_journal.restart_begins(
            device_id, (host, item.get("host"), item.get("lastSeenAddress"), identity_wg), clock=self._clock
        )
        self.changed.emit()
        if self.copies is not None:
            self.copies.forget(device_id)
        if self._run_async:
            threading.Thread(
                target=self._work,
                args=(device_id, host, sensor, True, bool(keep), bool(no_backup), False, bool(ground)),
                name="camera-reflash",
                daemon=True,
            ).start()
        else:
            self._work(device_id, host, sensor, True, bool(keep), bool(no_backup), False, bool(ground))

    @Slot(str, result=str)
    def cloudNote(self, device_id):
        """«Повернути стандартну прошивку?»: a line when the cloud keeps this camera another account's."""
        note = getattr(self.cloud_release, "note_for", None)
        try:
            return str(note(device_id) or "") if callable(note) else ""
        except Exception:  # noqa: BLE001 - only a hint
            return ""

    @Slot(str)
    def restoreStock(self, device_id):
        """«Повернути стандартну прошивку» (camera ⚙, after the person confirmed): the official OpenIPC build of the
        camera's chip, the camera wiped. Never while armed or flown."""
        device_id = str(device_id or "")
        item = next((x for x in self._devices.items if x.get("id") == device_id), None)
        if item is None or self.busy(device_id):
            return
        if self._refuses(device_id):
            return
        identity = item.get("openipcIdentity") or {}
        platform = str(identity.get("platform") or PLATFORM).strip().lower()
        if platform != PLATFORM or firmware_pin.stock(PLATFORM) is None:
            self._states[device_id] = {"state": "failed", "text": TEXT["stock-chip"], "adapter": True}
            self.changed.emit()
            return
        host = self._host(device_id, item)
        try:
            private = ipaddress.ip_address(host).is_private
        except ValueError:
            private = False
        if not private:
            self._states[device_id] = {"state": "failed", "text": TEXT["unreachable"]}
            self.changed.emit()
            return
        self._states[device_id] = {"state": "working", "text": TEXT["download-stock"], "step": "send", "stock": True}
        camera_journal.restart_begins(
            device_id, (host, item.get("host"), item.get("lastSeenAddress")), clock=self._clock
        )
        self.changed.emit()
        args = (device_id, host, SENSOR, False, False, True, True, True)  # the last: its question says «на землі»
        if self._run_async:
            threading.Thread(target=self._work, args=args, name="camera-stock", daemon=True).start()
        else:
            self._work(*args)

    def _progress(self, device_id, key):
        if self.busy(device_id):
            # step: which of the window's steps this is (send / write); the camera's own stage comes with _on_live.
            step = "write" if key in ("write", "write-one", "ask-loader") else "send"
            self._states[device_id] = {"state": "working", "text": TEXT[key], "percent": -1, "detail": "", "step": step}
            self.changed.emit()

    def _on_live(self, device_id, live):
        """The camera's real step (upgrade_progress): the text, a percent where known, its own last line."""
        if self.busy(device_id):
            state = dict(self._states[device_id])
            state.update({k: live[k] for k in ("text", "percent", "detail", "stage") if k in live})
            self._states[device_id] = state
            self.changed.emit()

    def _put(self, session, device_id, package, path=PACKAGE):
        """The package into the camera's RAM, «Передаю прошивку на камеру · N %» while it goes."""
        told = [0.0]

        def progress(sent, total):
            now = self._clock()
            if sent < total and now - told[0] < LIVE_EVERY_S:
                return
            told[0] = now
            percent = int(sent * 100 / total) if total else 100
            self._live.emit(
                device_id,
                {
                    "text": TEXT["send"].rstrip("…") + f" · {upgrade_progress.megabytes(sent)} з "
                    f"{upgrade_progress.megabytes(total)} МБ",
                    "percent": percent,
                    "detail": "",
                },
            )

        try:
            takes = "progress" in inspect.signature(session.put).parameters
        except (TypeError, ValueError):
            takes = False
        if takes:
            session.put(path, package, 0o644, progress=progress)
        else:
            session.put(path, package, 0o644)

    def _work(self, device_id, host, sensor, ours=False, keep=False, no_backup=False, stock=False, ground=False):
        result = {"state": "failed", "text": TEXT["failed"]}
        # This press: asks = the boot loader was asked in it, or an update begun (camera_copies.Install: the question once,
        # one write at most); later = a step of it changed the camera already; root, saved = where the full copy of the
        # flash goes and went to; test = the virtual camera's own package; ground = the window said «на землі»;
        # clear = when the camera last said clearly that nobody flies it (_flown_now);
        # unanswered = the loader restarted with the question and said nothing; wrote = an update was seen writing;
        # writing = the one copy's write was started; sensor = U-Boot's own «sensor» when it is to be corrected
        # (camera_sensor.to_correct); set = that was done.
        press = dict(PRESS, ground=bool(ground))

        def give_back(address, back) -> str:
            """Nothing was flashed: its own «sensor» again, with a new login. What the person is told if it did not go.
            On a trial start the new firmware runs already, with the setting it needs."""
            if back.get("state") == "trial" or back.get("refused") == camera_copies.ERRORS["trial"]:
                return ""
            if press["set"]:
                creds = self._passwords.with_factory(address)
                camera_setup.with_camera(address, creds, self._shell, lambda s: self._put_back(s, press) or {})
            return _sensor_left(press)

        try:
            ours = bool(ours)
            test = self._test_package(host, ours)
            key_line = self._ssh_key.public_line() if ours and self._ssh_key is not None else ""
            if ours and not key_line:
                self._done.emit(device_id, {"state": "failed", "text": TEXT["no-key"]})
                return
            if test:
                with open(test, "rb") as f:
                    package = f.read()
            elif stock:
                package = self._acq.fetch_stock_bytes(PLATFORM)  # checked in memory: what is checked is what is sent
            else:
                package = self._acq.fetch_own_bytes(PLATFORM)  # checked in memory: what is checked is what is sent
            parts = nl.unpack_firmware(package, PLATFORM)  # the kernel and the file system are there and whole
            self._say.emit(device_id, "send")
            # The person asked for it: a camera that answers with a new SSH key is flashed too (it is wiped anyway).
            self._forget_host(host)
            backup = None if (test or no_backup) else self._backup_root()
            press.update(root=None if test else self._backup_root(), test=bool(test))
            for _ in range(STARTS):
                answer = camera_setup.with_camera(
                    host,
                    self._passwords.with_factory(host),
                    self._shell,
                    lambda s: self._try_flash(
                        s, press, device_id, package, host, key_line, keep, parts, backup, stock, press
                    ),
                )
                if answer.get("state") not in ("again", "lost"):
                    break
                asks = press["asks"] = answer.get("asks") or answer.get("copies") or {}
                press["later"] = True
                press["wrote"] = press["wrote"] or bool(answer.get("wrote"))
                back = self._back(device_id, host, answer["text"], bool(asks), answer.get("log", ""))
                if back.get("refused"):
                    self._marks.drop_pending(self._marks.pending_for(device_id))
                    text = back["refused"] + give_back(back.get("host") or host, back)
                    answer = {"state": "failed", "text": text}
                    break
                if answer["state"] == "lost":  # it goes on without the station: how it ended is the watch's to say
                    text = camera_copies.TEXT["late" if back.get("busy") else "back" if back else "lost"]
                    answer = {"state": "rebooting", "copies": asks, "log": answer["log"], "text": text}
                    break
                if back.get("busy"):  # it answers and still works: no restart to wait for here
                    # «sensor» stays corrected: the driver it runs with, and the update may still finish and need it
                    answer = {"state": "failed", "text": camera_copies.ERRORS["busy"]}
                    break
                if not back:
                    answer = {"state": "failed", "text": TEXT["not-back"] + give_back(host, back)}
                    break
                if asks and (back["state"] == "trial" or back["version"] == asks["to"]):
                    # no question's restart: the update itself, and the camera is back from it already
                    text = camera_copies.TEXT["back"]
                    answer = {"state": "rebooting", "copies": asks, "log": answer["log"], "text": text}
                    break
                host = back["host"]
            state = answer.get("state")
            if state == "rebooting" and stock:
                # The wipe took the camera's password and keys: its passwords stay logins only.
                flashed = getattr(self._passwords, "flashed_stock", None)
                if callable(flashed):
                    flashed(device_id)
                version = (firmware_pin.stock(PLATFORM) or {}).get("version", "")
                result = {"state": "done", "text": TEXT["stock-done"].format(version=version), "stock": True}
                said = self._cloud("stock_written", device_id)
                if said:
                    result["text"] += " " + said
            elif state == "rebooting":
                self._cloud("uhiles_written", device_id)
                result = {"state": "done", "text": answer.get("text") or TEXT["reboot"]}
                if answer.get("copies"):
                    # its new copy starts on trial: camera_copies.CopiesWatch
                    result.update(copies=answer["copies"], log=answer.get("log", ""))
                if answer.get("backupFolder"):
                    result["backupFolder"] = answer["backupFolder"]
            elif state == "no-backup":
                result = {"state": "failed", "text": answer["text"], "backup": True}
            elif state in ("no-access", "unreachable"):
                unwritten = " Нову прошивку не записано." if press["set"] and not press["wrote"] else ""
                result = {
                    "state": "failed",
                    "text": TEXT[state] + unwritten + _sensor_left(press),
                    "adapter": state == "no-access",
                }
            elif answer.get("text"):
                result = {"state": "failed", "text": answer["text"]}
                if answer.get("adapter"):
                    result["adapter"] = True
        except (OSError, ValueError, nl.FlashError) as error:
            reason = str(error).strip()
            result = {"state": "failed", "text": reason if reason and len(reason) < 200 else TEXT["failed"]}
        except Exception:  # noqa: BLE001 - said under the camera, nothing half-done stays unnoticed
            result = {"state": "failed", "text": TEXT["failed"]}
        if press["saved"]:
            result["backupFolder"] = press["saved"]
        self._done.emit(device_id, result)

    def _back(self, device_id, host, text, update=False, log="") -> dict:
        """The camera once it has restarted after the command that wrote ``log`` and is on no trial start:
        camera_copies.look's answer with its address, «host»; {} when it does not return. update: the restart may be an
        update's, so a trial start is an answer too. «refused»: no restart, the command ended with an error; «busy»: it
        still works and the camera answers."""
        self._live.emit(device_id, {"text": text, "percent": -1, "detail": "", "stage": "write"})
        started, last = self._clock(), {}
        while self._clock() - started < camera_copies.BACK_S:
            self._sleep(POLL_S)
            host = (self._host_for(device_id) if self._host_for is not None else "") or host
            seen = camera_setup.with_camera(
                host,
                self._passwords.with_factory(host),
                self._shell,
                lambda s: {"seen": camera_copies.look_after(s, log)},
            ).get("seen")
            last = seen or {}
            if not seen or not seen["version"]:
                continue
            if seen["state"] == "trial" and not update:
                self._trial.emit(device_id, seen)
            elif seen["fresh"] or seen.get("refused") or seen["state"] == "trial":
                return dict(seen, host=host)
        if not last.get("version"):
            return {}
        if last["busy"]:
            return dict(last, host=host)
        if last["state"] == "trial":  # it goes on proving itself: nothing was refused
            return {"refused": camera_copies.ERRORS["trial"]}
        return {"refused": camera_copies.ERRORS[""]}  # it answers, nothing works there and it never restarted

    def _files(self, two) -> str:
        """Where the package goes on the camera."""
        return camera_copies.mine(PACKAGE, self._station()) if two else PACKAGE

    def _copy_first(self, session, device_id, press) -> str:
        """The change to two copies is the time the whole chip changes hands: before anything is written the old
        flash is on the PC, whole and checked. Why it is not, or ""."""
        if press["test"] or press["copied"]:
            return ""
        why = "" if press["root"] is not None else "немає теки для копії"
        for _ in range(2 if not why else 0):
            try:
                press["saved"] = self._save_flash(session, device_id, press["root"])
                press["copied"] = True
                return ""
            except camera_flash_backup.BackupError as error:
                lasting = not error.again and not self._never_copied(str(error))
                why = str(error) if lasting else why or str(error)  # what the person can put right, over a lost read
                if not error.again:
                    break
            except Exception as error:  # noqa: BLE001 - the link: the second try says the same
                why = why or camera_flash_backup.TEXT["read-error"].format(why=type(error).__name__)
        return why

    def _copy_of_one(self, session, device_id, press) -> str:
        """The same before «Оновити» of a camera with one copy: nothing else brings its old firmware back. A camera whose
        flash can never be copied is updated as it was before: it would stay on its old version for ever."""
        why = self._copy_first(session, device_id, press)
        return "" if self._never_copied(why) else why

    @staticmethod
    def _never_copied(why: str) -> bool:
        words = camera_flash_backup.TEXT
        return why.startswith((words["no-table"], words["layout"], words["too-big"].split("{")[0]))

    def _with_copies(self, session, device_id, host, macs, seen, tool, key_line, press) -> dict | None:
        """«Оновити» into the camera's second copy (camera_copies); None: this camera is updated in its one copy."""
        package = self._files(True)

        def drop():
            try:
                session.run(f"rm -f {package}")
            except Exception:  # noqa: BLE001 - the link is gone; the camera's memory is free after its restart
                pass

        def live(what):
            self._live.emit(device_id, dict(what))

        way = camera_copies.Install(
            session, seen, tool, live, self._sleep, self._clock, self._station(), ground=press["ground"]
        )
        self._say.emit(device_id, "write")
        try:
            if not way.able():
                self._say.emit(device_id, "write-one")
                session.run(f"mv {package} {PACKAGE}" if package != PACKAGE else "true")
                return None
            asked = way.asked()
            if not way.two:
                if not asked and press["asks"]:
                    # It restarted with the question and the loader said nothing. Asked once more: the camera then puts its
                    # old start back and answers «cannot», and its one copy is updated. Not a third time, and never a second
                    # write in one press.
                    if press["unanswered"] or press["wrote"]:
                        drop()
                        version = camera_copies.short(seen.get("version", ""))
                        return {"state": "failed", "text": camera_copies.TEXT["failed"].format(version=version, why="")}
                    press["unanswered"] = True
                why = self._copy_first(session, device_id, press)
                if why:
                    drop()
                    return {"state": "failed", "text": TEXT["backup-first"].format(why=why)}
                why = self._flown_now(device_id, session, press)  # that took minutes: they may have taken off meanwhile
                if why:
                    drop()
                    return {"state": "failed", "text": TEXT[why]}
                self._say.emit(device_id, "write" if asked or press["unanswered"] else "ask-loader")
                if asked:
                    # Its settings go along; should they be lost, the camera still knows its station by these (as after
                    # a wipe).
                    press["set"] = press["sensor"] is not None
                    session.run(own_firmware.env_command([key_line], device_id, _sensor_of(press)))
        except Exception:  # noqa: BLE001 - the link, before the update began
            if _answers(session):
                raise
            return {"state": "failed", "text": TEXT["send-lost-later"]}
        self._marks.add_pending(device_id, macs, "network", token="", host=host)
        press["later"] = True
        answer = way.step(package)
        if answer is None:
            self._say.emit(device_id, "write-one")
        if answer is None or answer["state"] not in ("rebooting", "lost"):
            self._marks.drop_pending(self._marks.pending_for(device_id))
        if answer is None and package != PACKAGE:
            session.run(f"mv {package} {PACKAGE}")
        if answer is not None and answer["state"] == "failed":
            drop()
        return answer

    def _try_flash(self, session, press, *args):
        """_flash; a link lost on the way is said as that: never the adapter's advice, never «нічого не змінено» once
        something was written."""
        press["writing"] = False
        try:
            answer = self._flash(session, *args)
        except Exception:  # noqa: BLE001 - the link; anything else is said as before
            if _answers(session):
                if not press["writing"]:
                    self._put_back(session, press)
                raise
            if press["writing"]:  # it may be flashed
                return {"state": "failed", "text": TEXT["write-lost"]}
            text = TEXT["send-lost" + ("-later" if press["later"] else "")]
            return {"state": "failed", "text": text + _sensor_left(press)}
        if answer.get("state") == "failed":  # nothing was flashed, whichever step refused
            self._put_back(session, press)
            answer = dict(answer, text=answer["text"] + _sensor_left(press))
        return answer

    @staticmethod
    def _put_back(session, press):
        """U-Boot's «sensor» as the camera had it: it was corrected for Uhiles that did not come."""
        if not press["set"]:
            return
        try:
            code, _ = session.run(f"fw_setenv sensor {shlex.quote(press['sensor'])}")
        except Exception:  # noqa: BLE001 - the link: no memory of it, _sensor_left says how the setting is
            return
        press["set"] = code != 0

    def _flash(
        self,
        session,
        device_id,
        package,
        host="",
        key_line="",
        keep=False,
        parts=None,
        backup=None,
        stock=False,
        press=None,
    ):
        press = press if press is not None else dict(PRESS)
        later = "-later" if press["later"] else ""  # «нічого не змінено» is true only before the first restart
        why = self._flown_now(device_id, session, press)  # the camera's own notes too: a station outside the group
        if why:
            return {"state": "failed", "text": TEXT[why]}
        # The chip, from the camera itself: only the chip the image is built for is flashed, an unknown one never.
        _, out = session.run(CHIP_COMMAND)
        chip = chip_of(out)
        if chip != PLATFORM:
            item = next((x for x in self._devices.items if x.get("id") == device_id), {}) or {}
            known = str((item.get("openipcIdentity") or {}).get("platform") or "").strip().lower()
            if chip and not chip.endswith("x"):  # a whole chip name, another one («ssc33x» is only a family)
                return {"state": "failed", "text": TEXT["chip-other"].format(chip=chip.upper())}
            if known != PLATFORM:  # nothing or only the family here, and the search did not learn the chip either
                return {"state": "failed", "text": TEXT["chip-unknown"], "adapter": True}
        if not stock:  # the stock firmware takes any sensor of this chip
            _, out = session.run(SENSOR_COMMAND)
            if other_sensor(out):
                return {"state": "failed", "text": TEXT["sensor-other"].format(sensor=camera_sensor.found(out))}
            if press["sensor"] is None:  # a second try finds the corrected one
                press["sensor"] = camera_sensor.to_correct(out)
        _, out = session.run(camera_identity.READ_COMMAND)
        seen = camera_identity.parse_read(out)
        macs = seen["macs"]
        self._seen_ids[device_id] = (list(macs), seen.get("chip", ""))
        # Our image already on the camera and ours again (#388), or «Оновити» of either family: an update that keeps the
        # overlay (no wipe). Its token is still noted, so a camera back at another address is found by it.
        _, release = session.run(firmware_pin.RELEASE_COMMAND)
        values = firmware_pin.parse_release(release)
        if key_line and own_firmware.is_ours(values) and firmware_pin.release_ok(release):
            # The pinned image itself is already on the camera (the version is the image: the tag is the pin): writing
            # it again only risks the flash and the camera's settings for nothing (audit 2.1.37).
            return {"state": "failed", "text": TEXT["same"].format(version=values["UHYLIANT_VERSION"])}
        keep = keep or (bool(key_line) and own_firmware.is_ours(values))
        if self.licence is not None:
            # A new camera spends one licence (licences.py); a camera already running Uhiles never asks.
            refused = self.licence(device_id, macs, own_firmware.is_ours(values), chip=seen.get("chip", ""))
            if refused:
                return {"state": "failed", "text": refused}
        copies = camera_copies.look(session) if own_firmware.is_ours(values) else {}
        if copies.get("busy"):  # another station's update: nothing is sent beside it
            return {"state": "failed", "text": camera_copies.ERRORS["busy"]}
        if stock and copies.get("layout") == "ab":
            # The stock firmware is larger than a copy: one copy first (from there it is written as on any camera).
            live = self._live
            return camera_copies.leave(
                session,
                lambda what: live.emit(device_id, dict(what)),
                self._sleep,
                self._clock,
                self._station(),
                ground=press["ground"],
            )
        two = camera_copies.tool_of(package) if copies and keep and key_line else {}
        _, old = session.run(OLD_SYSUPGRADE)
        old = "parts" in str(old or "") and parts is not None
        if old:
            _, mtd = session.run("cat /proc/mtd")
            sizes = partition_sizes(mtd)
            if not (0 < len(parts[0]) <= sizes.get("kernel", 0) and 0 < len(parts[1]) <= sizes.get("rootfs", 0)):
                return {"state": "failed", "text": TEXT["no-fit"]}
            keep = False  # an older sysupgrade's camera is never ours: flashed from scratch
        saved = ""
        if backup is not None and keep and not two:
            why = self._copy_of_one(session, device_id, press)
            if why:
                return {"state": "failed", "text": TEXT["backup-first"].format(why=why)}
        if backup is not None and not keep:
            # Before anything is written (owner, 2026-12-16): the whole old flash on the PC, checked by MD5; a copy that
            # fails stops here and the window asks («Прошити без копії» / «Скасувати»).
            try:
                saved = self._save_flash(session, device_id, backup)
            except camera_flash_backup.BackupError as error:
                return {"state": "no-backup", "text": TEXT["backup"].format(why=str(error))}
        session.run("echo 3 > /proc/sys/vm/drop_caches 2>/dev/null; true")
        two = {} if old else two
        name = self._files(bool(two))
        sent = ((KERNEL_FILE, parts[0]), (ROOTFS_FILE, parts[1])) if old else ((name, package),)
        for path, data in sent:
            try:
                if path != PACKAGE:
                    session.run(f"rm -f {path} {path}.new")  # left by a lost link: the memory has no room for two
                self._put(session, device_id, data, path)
                _, out = session.run(f"md5sum {path} 2>/dev/null | cut -d' ' -f1")
            except Exception:  # noqa: BLE001 - the link, or a camera that answers and has no room for it
                if _answers(session):
                    raise
                return {"state": "failed", "text": TEXT["send-lost" + later]}
            if str(out).strip() != _md5(data):
                session.run("rm -f " + " ".join(p for p, _ in sent))
                return {"state": "failed", "text": TEXT["corrupt"]}
        why = self._flown_now(device_id, session, press)  # they may have taken off while the firmware was on its way
        if why:
            session.run("rm -f " + " ".join(p for p, _ in sent))
            return {"state": "failed", "text": TEXT[why]}
        if two:
            answer = self._with_copies(session, device_id, host, macs, copies, two, key_line, press)
            if answer is not None:
                return answer
            if backup is not None:  # one copy after all, and it is written over
                why = self._copy_of_one(session, device_id, press)
                text = TEXT["backup-first"].format(why=why) if why else ""
                if not why:
                    why = self._flown_now(device_id, session, press)  # that took minutes, as above
                    text = TEXT[why] if why else ""
                if why:
                    session.run(f"rm -f {PACKAGE}")
                    return {"state": "failed", "text": text}
            later = "-later" if press["later"] else ""
        press["later"] = True  # the loader's settings from here on
        try:
            self._old_bootargs = spell_out_layout(session)
        except LayoutError:
            session.run("rm -f " + " ".join((PACKAGE, *(p for p, _ in sent))))
            return {"state": "failed", "text": TEXT["layout" + later]}
        # A token in U-Boot's settings (the wipe keeps them) finds the camera wherever it comes back, and U-Boot
        # keeps its MAC when it has none of its own (camera_refind).
        if key_line:
            # Our image has no password: its first start takes the station's key and the id from U-Boot's settings.
            press["set"] = press["sensor"] is not None
            code, _ = session.run(own_firmware.env_command([key_line], device_id, _sensor_of(press)))
            if code != 0:
                session.run("rm -f " + " ".join((PACKAGE, *(p for p, _ in sent))))
                return {"state": "failed", "text": TEXT["env"]}
        token = camera_refind.new_token()
        kept = camera_refind.write(session, token, seen["mac"])
        # From here the camera's own password and SSH key go with the wipe: noted before the flash starts (not for the
        # official firmware: a camera on it is never prepared, it waits in «Пристрої» for «Додати»).
        if not stock:
            self._marks.add_pending(device_id, macs, "network", token=token if kept else "", host=host)
        press["writing"] = True
        if keep:
            answer = self._upgrade(session, device_id, UPGRADE_KEEP, host)
            if answer.get("state") != "refused" or not _no_room(answer.get("log", "")):
                return (
                    self._refused(session, device_id, answer["log"], later) if answer["state"] == "refused" else answer
                )
            # Image + settings do not fit (sysupgrade wrote nothing): once more, wiping the settings.
        press["writing"] = False
        # On the overlay: the wipe removes it, so a flash that did not wipe is never taken for one.
        session.run(flash_mark.FLASHING_COMMAND)
        press["writing"] = True
        answer = self._upgrade(session, device_id, UPGRADE_PARTS if old else UPGRADE, host)
        if answer["state"] == "refused":
            return self._refused(session, device_id, answer["log"], later)
        return dict(answer, backupFolder=saved) if saved else answer

    def _cloud(self, what, device_id) -> str:
        """Only after the camera was really written: the cloud's camera record follows (camera_release)."""
        macs, chip = self._seen_ids.pop(device_id, ((), ""))
        hook = getattr(self.cloud_release, what, None)
        if not callable(hook):
            return ""
        try:
            return str(hook(device_id, macs, chip) or "")
        except Exception:  # noqa: BLE001 - the camera is flashed; the cloud is only told
            return ""

    def _save_flash(self, session, device_id, root) -> str:
        """The whole flash to the PC (camera_flash_backup), «Зберігаю копію флешки камери на ПК · N з M МБ» meanwhile;
        the folder it went to."""
        told = [0.0]

        def progress(done, total):
            now = self._clock()
            if done < total and now - told[0] < LIVE_EVERY_S:
                return
            told[0] = now
            self._live.emit(
                device_id,
                {
                    "text": camera_flash_backup.TEXT["read"]
                    + f" · {upgrade_progress.megabytes(done)} з {upgrade_progress.megabytes(total)} МБ",
                    "percent": int(done * 100 / total) if total else 100,
                    "detail": "",
                },
            )

        item = next((x for x in self._devices.items if x.get("id") == device_id), {}) or {}
        name = " ".join(x for x in (str(item.get("name") or "").strip(), device_id) if x)
        own = camera_copies.mine(camera_flash_backup.SNAPSHOT, self._station())
        return camera_flash_backup.read_flash(session, root, name, progress, snapshot=own)["folder"]

    def _upgrade(self, session, device_id, command, host=""):
        """Runs sysupgrade and watches it: {"state": "rebooting"} or {"state": "refused", "log"} (nothing written).
        Every look tells the window the camera's real step (upgrade_progress); after sysupgrade's RAM hand-off (SSH
        gone) its log is followed over HTTP where it serves it, until the camera reboots."""
        self._say.emit(device_id, "write")
        session.run(f"rm -f {LOG}; ( {command} > {LOG} 2>&1 & ) >/dev/null 2>&1; true")
        started = self._clock()
        ended = None  # since when sysupgrade has been gone while the camera still answers
        live, log = {}, ""
        while self._clock() - started < WAIT_S:
            self._sleep(POLL_S)
            try:
                code, out = session.run(f"cat {LOG} 2>/dev/null | tail -n 20; pidof sysupgrade >/dev/null")
            except Exception:  # noqa: BLE001 - the camera went away: it reboots into the new firmware
                said = "\n".join(log.splitlines()[-8:])
                if "aborting" in said.lower():
                    # An older sysupgrade reboots the camera after it refused («… Aborting.»): nothing was written.
                    return {"state": "refused", "log": said}
                self._follow(device_id, host, log, live, started)
                return {"state": "rebooting"}
            log = str(out)
            live = upgrade_progress.parse(log, live)
            if live["text"]:
                self._live.emit(device_id, dict(live))
            if code == 0:
                ended = None
                continue
            text = "\n".join(log.splitlines()[-8:])
            if any(w in text.lower() for w in REFUSED):
                return {"state": "refused", "log": text}
            ended = self._clock() if ended is None else ended
            if self._clock() - ended >= GONE_S:
                # sysupgrade ended and the camera never went away: nothing was flashed, whatever it said.
                return {"state": "refused", "log": text}
        return {"state": "rebooting"}

    def _follow(self, device_id, host, log, live, started):
        """sysupgrade handed the flash to a RAM root (v1.0.92+: SSH ends there) and serves its log as a plain HTTP
        stream at the addresses it printed: read here until the camera reboots, each new line told to the window.
        Nothing is sent to the camera but one GET; nothing happens when it printed no address (older builds)."""
        urls = upgrade_progress.follow_urls(log)
        if not host or not urls:
            return
        port = next((int(p or 80) for addr, p in urls if addr == host), int(urls[0][1] or 80))
        tried = self._clock()
        conn = None
        while conn is None:
            try:
                conn = socket.create_connection((host, port), timeout=5)
            except OSError:
                if self._clock() - tried >= FOLLOW_CONNECT_S or self._clock() - started >= WAIT_S:
                    return
                self._sleep(1.0)
        told, buffer = 0.0, ""
        try:
            conn.sendall(f"GET / HTTP/1.0\r\nHost: {host}\r\n\r\n".encode())
            conn.settimeout(FOLLOW_QUIET_S)
            while self._clock() - started < WAIT_S:
                data = conn.recv(4096)
                if not data:
                    break  # the camera rebooted
                buffer = (buffer + data.decode("utf-8", "replace"))[-4000:]
                body = buffer.split("\r\n\r\n", 1)[-1]
                live = upgrade_progress.parse(body, live)
                if live["text"] and (self._clock() - told >= LIVE_EVERY_S or live["stage"] == "reboot"):
                    told = self._clock()
                    self._live.emit(device_id, dict(live))
        except OSError:
            pass  # quiet too long or cut off: the camera reboots
        finally:
            conn.close()

    def _refused(self, session, device_id, log, later=""):
        """sysupgrade wrote nothing: the pending flash is dropped and the camera's own reason is said."""
        self._marks.drop_pending(self._marks.pending_for(device_id))
        try:
            if self._old_bootargs:  # nothing was written: U-Boot's settings as they were
                session.run(f"fw_setenv bootargs {shlex.quote(self._old_bootargs)}")
            session.run(f"rm -f {flash_mark.FLASHING_FILE} {PACKAGE} {KERNEL_FILE} {ROOTFS_FILE}")
        except Exception:  # noqa: BLE001 - the reason is what matters
            pass
        return {"state": "failed", "text": TEXT["refused" + later] + _reason(log)}

    def _finish(self, device_id, result):
        self._given_up.discard(device_id)
        self._states[device_id] = dict(result)
        camera_journal.restart_ends(device_id, clock=self._clock)
        if result.get("copies") and self.copies is not None:
            ends = result["copies"]
            self.copies.watch(device_id, ends.get("to", ""), ends.get("from", ""), result.get("log", ""))
        elif self.copies is not None:
            self.copies.ended(device_id)
        if result.get("state") == "done":
            self._prepare_again(device_id)
        self.changed.emit()
