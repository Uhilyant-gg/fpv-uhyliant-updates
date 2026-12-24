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

Never while the drone is known armed. Only the supported models of the catalogue (camera_models: the chip AND the sensor, as the
camera itself names them); any other camera is not written to, and one the station cannot log into is flashed with the adapter or programmer (CameraFlashPanel).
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

import camera_flash_backup
import camera_identity
import camera_journal
import camera_models
import device_models
import camera_refind
import camera_setup
import firmware_pin
import flash_mark
import nor_layout as nl
import own_firmware
import upgrade_progress
from camera_touch import CameraTouch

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


def part_files(chip) -> tuple[str, str]:
    """Where the kernel and the root file system go on the camera (sysupgrade reads the chip from their names)."""
    return f"/tmp/uImage.{chip}", f"/tmp/rootfs.squashfs.{chip}"


def upgrade_parts(chip) -> str:
    kernel, rootfs = part_files(chip)
    return f"sysupgrade --kernel={kernel} --rootfs={rootfs} -n --force_ver -z"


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
    "write": "Камера записує прошивку. Не вимикайте її (1–3 хв)…",
    "reboot": "Камеру прошито, вона перезапускається. Далі станція підготує її сама.",
    "armed": "Дрон може бути в польоті: прошивати не можна.",
    "no-access": "Станція не може увійти на камеру. Прошийте її через адаптер або програматор.",
    "unreachable": "Камера не відповідає по мережі.",
    "no-image": "У станції немає прошивки Uhiles для цієї камери. Нічого не записано.",
    "same": "На камері вже стоїть ця сама прошивка Uhiles {version}: нічого не записано, станція камеру не чіпала.",
    "chip-other": "Чип цієї камери — {chip}: прошивки Uhiles для нього немає, нічого не записано.",
    "chip-unknown": "Станція не змогла визначити чип камери, тому нічого не записала: чужа прошивка може зіпсувати "
    "плату. Спробуйте ще раз або прошийте через адаптер.",
    "failed": "Не вдалося прошити камеру по мережі. Спробуйте ще раз або через адаптер.",
    "refused": "Камера відмовилась записати прошивку, нічого не змінено: ",
    "corrupt": "Прошивка дійшла до камери пошкодженою. Спробуйте ще раз.",
    "layout": "Камера відмовилась записати прошивку, нічого не змінено: не вдалося прочитати розмітку флешки камери. "
    "Прошийте її через адаптер.",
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
}


def chip_of(text) -> str:
    """The chip the camera named (CHIP_COMMAND), lower case; "" when it said nothing usable."""
    lines = str(text or "").strip().splitlines()
    value = lines[0].strip().lower() if lines else ""
    return value if re.fullmatch(r"[a-z0-9_.-]{2,32}", value) else ""


def partition_sizes(text: str) -> dict:
    """/proc/mtd → {name: size in bytes} («mtd2: 00200000 00010000 "kernel"»)."""
    found = re.findall(r'(?m)^mtd\d+:\s+([0-9a-fA-F]+)\s+[0-9a-fA-F]+\s+"([^"]+)"', str(text or ""))
    return {name: int(size, 16) for size, name in found}


def _no_room(log: str) -> bool:
    """sysupgrade refused because the image and the kept settings do not fit together (it says «-n» there)."""
    text = str(log or "").lower()
    return " -n" in text or "without the settings" in text or "wipe" in text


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
    ):
        super().__init__()
        self._devices, self._passwords, self._shell = devices, passwords, shell
        self._acq, self._marks = acquisition, marks
        self._forget_host, self._host_for = forget_host, host_for
        self._prepare_again = prepare_again
        # Never while this drone may be armed or somebody else flies the camera (camera_touch).
        self._touch = touch or CameraTouch(armed=armed, flown_by=flying)
        # The virtual camera's own test firmware (virtual_camera_link), official or ours: test_package(host, ours).
        self._test_package = test_package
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
        self._seen_ids = {}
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

    def _host(self, device_id, item) -> str:
        host = self._host_for(device_id) if self._host_for is not None else ""
        return host or str(item.get("host", "")).strip()

    def _refuses(self, device_id) -> bool:
        item = next((x for x in self._devices.items if x.get("id") == device_id), None)
        why = self._touch.why(device_id)
        text = TEXT[why] if why else ""
        if not device_models.is_camera(item):
            text = camera_setup.MESSAGES["not-camera"]
        if text:
            self._states[device_id] = {"state": "failed", "text": text}
            self.changed.emit()
        return bool(text)

    @Slot(str)
    @Slot(str, bool)
    @Slot(str, bool, bool)
    def start(self, device_id, keep=False, no_backup=False):
        """Flash this camera from scratch with Uhiles (our pinned image). keep: «Оновити» — Uhiles again with the
        camera's settings kept (UPGRADE_KEEP), the wipe only when they do not fit. no_backup: the person chose to
        flash without the copy of the old flash after it could not be made (camera_add «Прошити без копії»)."""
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
        if platform and platform not in {m.chip for m in camera_models.supported()}:
            # The adapter writes the same images and refuses the same chips: it is offered only while the chip has no name.
            self._states[device_id] = {"state": "failed", "text": camera_models.refusal(platform, set())}
            if not camera_models.chip_name(platform):
                self._states[device_id]["adapter"] = True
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
        # The models it can still be; the camera itself says which before anything is sent (_flash).
        models = camera_models.candidates(platform)
        if all(own_firmware.pinned(m.pin) is None for m in models):
            self._states[device_id] = {"state": "failed", "text": TEXT["no-image"]}
            self.changed.emit()
            return
        self._states[device_id] = {"state": "working", "text": TEXT["download-own"], "step": "send"}
        identity_wg = ((identity.get("prepared") or {}).get("wireguard") or {}).get("address")
        camera_journal.restart_begins(
            device_id, (host, item.get("host"), item.get("lastSeenAddress"), identity_wg), clock=self._clock
        )
        self.changed.emit()
        if self._run_async:
            threading.Thread(
                target=self._work,
                args=(device_id, host, models, True, bool(keep), bool(no_backup)),
                name="camera-reflash",
                daemon=True,
            ).start()
        else:
            self._work(device_id, host, models, True, bool(keep), bool(no_backup))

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
        # Any sensor: the official image carries every driver. The camera itself says its chip (_flash).
        models = tuple(
            m for m in camera_models.candidates(identity.get("platform")) if firmware_pin.stock(m.chip) is not None
        )
        platform = str(identity.get("platform") or "").strip().lower()
        if not models or (platform and platform not in {m.chip for m in models}):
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
        args = (device_id, host, models, False, False, True, True)
        if self._run_async:
            threading.Thread(target=self._work, args=args, name="camera-stock", daemon=True).start()
        else:
            self._work(*args)

    def _progress(self, device_id, key):
        if self.busy(device_id):
            # step: which of the window's steps this is (send / write); the camera's own stage comes with _on_live.
            step = "write" if key == "write" else "send"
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

    def _chosen(self, device_id, host, models, stock):
        """The one model of ``models`` this camera is. Only one supported = it, and _flash asks the camera before
        anything is sent; several = the camera is asked now, to know which image to fetch. None = cannot be told."""
        if len({m.chip if stock else m.id for m in models}) == 1:
            return models[0]
        answer = camera_setup.with_camera(
            host,
            self._passwords.with_factory(host),
            self._shell,
            lambda s: {"chip": chip_of(s.run(CHIP_COMMAND)[1]), "sensors": s.run(camera_models.SENSOR_COMMAND)[1]},
        )
        said = camera_models.sensors_said(answer.get("sensors"))
        fits = [m for m in models if m.chip == answer.get("chip") and (stock or said == {m.sensor})]
        return fits[0] if fits else None

    def _work(self, device_id, host, models, ours=False, keep=False, no_backup=False, stock=False):
        result = {"state": "failed", "text": TEXT["failed"]}
        try:
            ours = bool(ours)
            test = self._test_package(host, ours)
            key_line = self._ssh_key.public_line() if ours and self._ssh_key is not None else ""
            if ours and not key_line:
                self._done.emit(device_id, {"state": "failed", "text": TEXT["no-key"]})
                return
            model = self._chosen(device_id, host, models, stock)
            if model is None:
                self._done.emit(device_id, {"state": "failed", "text": TEXT["chip-unknown"], "adapter": True})
                return
            if test:
                with open(test, "rb") as f:
                    package = f.read()
            elif stock:
                package = self._acq.fetch_stock_bytes(model.chip)  # checked in memory: what is checked is what is sent
            else:
                package = self._acq.fetch_own_bytes(model.pin)  # checked in memory: what is checked is what is sent
            parts = nl.unpack_firmware(package, model.chip)  # the kernel and the file system are there and whole
            self._say.emit(device_id, "send")
            # The person asked for it: a camera that answers with a new SSH key is flashed too (it is wiped anyway).
            self._forget_host(host)
            backup = None if (test or no_backup) else self._backup_root()
            answer = camera_setup.with_camera(
                host,
                self._passwords.with_factory(host),
                self._shell,
                lambda s: self._flash(s, device_id, package, host, key_line, keep, parts, backup, stock, model=model),
            )
            state = answer.get("state")
            if state == "rebooting" and stock:
                # The wipe took the camera's password and keys: its passwords stay logins only.
                flashed = getattr(self._passwords, "flashed_stock", None)
                if callable(flashed):
                    flashed(device_id)
                version = (firmware_pin.stock(model.chip) or {}).get("version", "")
                result = {"state": "done", "text": TEXT["stock-done"].format(version=version), "stock": True}
                said = self._cloud("stock_written", device_id)
                if said:
                    result["text"] += " " + said
            elif state == "rebooting":
                self._cloud("uhiles_written", device_id)
                result = {"state": "done", "text": TEXT["reboot"]}
                if answer.get("backupFolder"):
                    result["backupFolder"] = answer["backupFolder"]
            elif state == "no-backup":
                result = {"state": "failed", "text": answer["text"], "backup": True}
            elif state in ("no-access", "unreachable"):
                result = {"state": "failed", "text": TEXT[state], "adapter": state == "no-access"}
            elif state == "not-camera":
                result = {"state": "failed", "text": camera_setup.MESSAGES[state]}
            elif answer.get("text"):
                result = {"state": "failed", "text": answer["text"]}
                if answer.get("adapter"):
                    result["adapter"] = True
        except (OSError, ValueError, nl.FlashError) as error:
            reason = str(error).strip()
            result = {"state": "failed", "text": reason if reason and len(reason) < 200 else TEXT["failed"]}
        except Exception:  # noqa: BLE001 - said under the camera, nothing half-done stays unnoticed
            result = {"state": "failed", "text": TEXT["failed"]}
        self._done.emit(device_id, result)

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
        *,
        model,
    ):
        why = self._touch.now(device_id, session)  # the camera's own notes too: a station outside the group
        if why:
            return {"state": "failed", "text": TEXT[why]}
        if device_models.kind_of_model(session.run(device_models.MODEL_COMMAND)[1]):
            return {"state": "failed", "text": camera_setup.MESSAGES["not-camera"]}
        # The chip, from the camera itself: only the chip the image is built for is flashed, an unknown one never.
        _, out = session.run(CHIP_COMMAND)
        chip = chip_of(out)
        item = next((x for x in self._devices.items if x.get("id") == device_id), {}) or {}
        identity = item.get("openipcIdentity") or {}
        if chip != model.chip:
            known = str(identity.get("platform") or "").strip().lower()
            if chip and not chip.endswith("x"):  # a whole chip name, another one («ssc33x» is only a family)
                return {"state": "failed", "text": TEXT["chip-other"].format(chip=chip.upper())}
            if known != model.chip:  # nothing or only the family here, and the search did not learn the chip either
                return {"state": "failed", "text": TEXT["chip-unknown"], "adapter": True}
        if not stock:
            # The sensor too: another one's image leaves the camera without video. What the search learned counts only
            # when the camera itself says nothing. The official image (stock) carries the drivers of all of them.
            _, out = session.run(camera_models.SENSOR_COMMAND)
            sensors = camera_models.sensors_said(out) or {camera_models.sensor_name(identity.get("sensor"))} - {""}
            why = camera_models.refusal(model.chip, sensors)
            if not why and sensors != {model.sensor}:
                why = TEXT["failed"]  # a supported sensor, but not the one this image was fetched for
            if why:
                return {"state": "failed", "text": why}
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
        _, old = session.run(OLD_SYSUPGRADE)
        old = "parts" in str(old or "") and parts is not None
        if old:
            _, mtd = session.run("cat /proc/mtd")
            sizes = partition_sizes(mtd)
            if not (0 < len(parts[0]) <= sizes.get("kernel", 0) and 0 < len(parts[1]) <= sizes.get("rootfs", 0)):
                return {"state": "failed", "text": TEXT["no-fit"]}
            keep = False  # an older sysupgrade's camera is never ours: flashed from scratch
        saved = ""
        if backup is not None and not keep:
            # Before anything is written (owner, 2026-12-16): the whole old flash on the PC, checked by MD5; a copy that
            # fails stops here and the window asks («Прошити без копії» / «Скасувати»).
            try:
                saved = self._save_flash(session, device_id, backup)
            except camera_flash_backup.BackupError as error:
                return {"state": "no-backup", "text": TEXT["backup"].format(why=str(error))}
        session.run("echo 3 > /proc/sys/vm/drop_caches 2>/dev/null; true")
        kernel_file, rootfs_file = part_files(model.chip)
        sent = ((kernel_file, parts[0]), (rootfs_file, parts[1])) if old else ((PACKAGE, package),)
        for path, data in sent:
            self._put(session, device_id, data, path)
            _, out = session.run(f"md5sum {path} 2>/dev/null | cut -d' ' -f1")
            if str(out).strip() != _md5(data):
                session.run("rm -f " + " ".join(p for p, _ in sent))
                return {"state": "failed", "text": TEXT["corrupt"]}
        why = self._touch.now(device_id, session)  # they may have taken off while the firmware was on its way
        if why:
            session.run("rm -f " + " ".join(p for p, _ in sent))
            return {"state": "failed", "text": TEXT[why]}
        try:
            self._old_bootargs = spell_out_layout(session)
        except LayoutError:
            session.run("rm -f " + " ".join(p for p, _ in sent))
            return {"state": "failed", "text": TEXT["layout"]}
        # A token in U-Boot's settings (the wipe keeps them) finds the camera wherever it comes back, and U-Boot
        # keeps its MAC when it has none of its own (camera_refind).
        if key_line:
            # Our image has no password: its first start takes the station's key and the id from U-Boot's settings.
            code, _ = session.run(own_firmware.env_command([key_line], device_id))
            if code != 0:
                session.run("rm -f " + " ".join(p for p, _ in sent))
                return {"state": "failed", "text": TEXT["env"]}
        token = camera_refind.new_token()
        kept = camera_refind.write(session, token, seen["mac"])
        # From here the camera's own password and SSH key go with the wipe: noted before the flash starts (not for the
        # official firmware: a camera on it is never prepared, it waits in «Пристрої» for «Додати»).
        if not stock:
            self._marks.add_pending(device_id, macs, "network", token=token if kept else "", host=host)
        if keep:
            answer = self._upgrade(session, device_id, UPGRADE_KEEP, host)
            if answer.get("state") != "refused" or not _no_room(answer.get("log", "")):
                return self._refused(session, device_id, answer["log"]) if answer["state"] == "refused" else answer
            # Image + settings do not fit (sysupgrade wrote nothing): once more, wiping the settings.
        # On the overlay: the wipe removes it, so a flash that did not wipe is never taken for one.
        session.run(flash_mark.FLASHING_COMMAND)
        answer = self._upgrade(session, device_id, upgrade_parts(model.chip) if old else UPGRADE, host)
        if answer["state"] == "refused":
            return self._refused(session, device_id, answer["log"])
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
        return camera_flash_backup.read_flash(session, root, name, progress)["folder"]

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

    def _refused(self, session, device_id, log):
        """sysupgrade wrote nothing: the pending flash is dropped and the camera's own reason is said."""
        self._marks.drop_pending(self._marks.pending_for(device_id))
        try:
            if self._old_bootargs:  # nothing was written: U-Boot's settings as they were
                session.run(f"fw_setenv bootargs {shlex.quote(self._old_bootargs)}")
            parts = " ".join(path for m in camera_models.supported() for path in part_files(m.chip))
            session.run(f"rm -f {flash_mark.FLASHING_FILE} {PACKAGE} {parts}")
        except Exception:  # noqa: BLE001 - the reason is what matters
            pass
        return {"state": "failed", "text": TEXT["refused"] + _reason(log)}

    def _finish(self, device_id, result):
        self._states[device_id] = dict(result)
        camera_journal.restart_ends(device_id, clock=self._clock)
        if result.get("state") == "done":
            self._prepare_again(device_id)
        self.changed.emit()
