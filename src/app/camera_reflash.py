"""«Прошити цією станцією» over the network (owner, 2026-12-05: «Станція передає прошивку»).

A camera this station does not trust (flash_mark) is flashed from scratch with one button: the station downloads
the official OpenIPC fpv package for the camera's chip itself (checked by its SHA-256, the same as the adapter
path), sends the kernel and the root file system to the camera's RAM (/tmp) over SSH, checks them there by MD5,
writes a token into U-Boot's settings (camera_refind: the camera is found by it wherever it comes back), notes
the flash as pending (the camera's MACs, the token) and runs OpenIPC's own `sysupgrade` with the files and `-n` (the
camera's overlay — every old setting, password, key and script — is wiped). The camera needs no internet.

The camera reboots by itself; the station forgets its old SSH key and its own password (both went with the wipe)
and «Підготовка камери» finds it wiped, writes this station's signed mark onto it and prepares it as usual.

Never while the drone is known armed. Only the SigmaStar SSC30KQ is supported (as the adapter path); any other
camera, or one the station cannot log into, is flashed with the adapter or programmer (CameraFlashPanel).
"""

from __future__ import annotations

import hashlib
import ipaddress
import threading
import time

from PySide6.QtCore import Property, QObject, Signal, Slot

import camera_identity
import camera_refind
import camera_setup
import flash_mark
import nor_layout as nl
import own_firmware

PLATFORM = "ssc30kq"
SENSOR = "imx335"
KERNEL = f"/tmp/uImage.{PLATFORM}"
ROOTFS = f"/tmp/rootfs.squashfs.{PLATFORM}"
LOG = "/tmp/uh-sysupgrade.log"
UPGRADE = f"sysupgrade --kernel={KERNEL} --rootfs={ROOTFS} -n --force_ver"
WAIT_S = 300  # writing the flash takes a minute or two on the camera
POLL_S = 3.0

TEXT = {
    "download": "Завантажую офіційну прошивку OpenIPC…",
    "download-own": "Завантажую нашу прошивку…",
    "no-key": "У станції немає ключа для входу на камеру (сховище Windows недоступне): нашу прошивку не ставлю.",
    "env": "Камера не прийняла ключ станції для нашої прошивки. Спробуйте ще раз.",
    "send": "Передаю прошивку на камеру…",
    "write": "Камера записує прошивку. Не вимикайте її (1–3 хв)…",
    "reboot": "Камеру прошито, вона перезапускається. Далі станція підготує її сама.",
    "armed": "Дрон може бути в польоті: прошивати не можна.",
    "no-access": "Станція не може увійти на камеру. Прошийте її через адаптер або програматор.",
    "unreachable": "Камера не відповідає по мережі.",
    "chip": "Ця камера не SSC30KQ: прошивка по мережі для неї не підтримується. Скористайтеся адаптером.",
    "failed": "Не вдалося прошити камеру по мережі. Спробуйте ще раз або через адаптер.",
}


def _md5(data: bytes) -> str:
    return hashlib.md5(data).hexdigest()


class CameraReflash(QObject):
    changed = Signal()
    _done = Signal(str, "QVariantMap")
    _say = Signal(str, str)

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
        test_package=lambda host: "",
        firmware_choice=None,
        ssh_key=None,
        run_async=True,
        sleep=time.sleep,
        clock=time.monotonic,
    ):
        super().__init__()
        self._devices, self._passwords, self._shell = devices, passwords, shell
        self._acq, self._marks = acquisition, marks
        self._forget_host, self._armed, self._host_for = forget_host, armed, host_for
        self._prepare_again = prepare_again
        self._test_package = test_package  # the virtual camera's own test firmware (virtual_camera_link)
        # «Наша / Офіційна» (own_firmware, owner 2026-12-06: only for comparing) and the station's SSH key for ours.
        self._choice, self._ssh_key = firmware_choice, ssh_key
        self._run_async, self._sleep, self._clock = run_async, sleep, clock
        self._states = {}  # device id -> {"state": working/done/failed, "text"}
        self._done.connect(self._finish)
        self._say.connect(self._progress)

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

    @Slot(str)
    def start(self, device_id):
        device_id = str(device_id or "")
        item = next((x for x in self._devices.items if x.get("id") == device_id), None)
        if item is None or self.busy(device_id):
            return
        if self._armed() is True:
            self._states[device_id] = {"state": "failed", "text": TEXT["armed"]}
            self.changed.emit()
            return
        identity = item.get("openipcIdentity") or {}
        platform = str(identity.get("platform") or PLATFORM).lower()
        if platform != PLATFORM:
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
        ours = self._ours()
        self._states[device_id] = {"state": "working", "text": TEXT["download-own" if ours else "download"]}
        self.changed.emit()
        if self._run_async:
            threading.Thread(
                target=self._work, args=(device_id, host, sensor), name="camera-reflash", daemon=True
            ).start()
        else:
            self._work(device_id, host, sensor)

    def _ours(self) -> bool:
        return self._choice is not None and self._choice.installs_ours(PLATFORM)

    def _progress(self, device_id, key):
        if self.busy(device_id):
            self._states[device_id] = {"state": "working", "text": TEXT[key]}
            self.changed.emit()

    def _work(self, device_id, host, sensor):
        result = {"state": "failed", "text": TEXT["failed"]}
        try:
            test = self._test_package(host)
            ours = not test and self._ours()
            key_line = self._ssh_key.public_line() if ours and self._ssh_key is not None else ""
            if ours and not key_line:
                self._done.emit(device_id, {"state": "failed", "text": TEXT["no-key"]})
                return
            path = test or (self._acq.fetch_own(PLATFORM) if ours else self._acq.fetch_package(PLATFORM, sensor))
            with open(path, "rb") as f:
                kernel, rootfs = nl.unpack_firmware(f.read(), PLATFORM)
            self._say.emit(device_id, "send")
            # The person asked for it: a camera that answers with a new SSH key is flashed too (it is wiped anyway).
            self._forget_host(host)
            answer = camera_setup.with_camera(
                host,
                self._passwords.with_factory(host),
                self._shell,
                lambda s: self._flash(s, device_id, kernel, rootfs, host, key_line),
            )
            state = answer.get("state")
            if state == "rebooting":
                result = {"state": "done", "text": TEXT["reboot"]}
            elif state in ("no-access", "unreachable"):
                result = {"state": "failed", "text": TEXT[state], "adapter": state == "no-access"}
            elif answer.get("text"):
                result = {"state": "failed", "text": answer["text"]}
        except (OSError, ValueError, nl.FlashError) as error:
            reason = str(error).strip()
            result = {"state": "failed", "text": reason if reason and len(reason) < 200 else TEXT["failed"]}
        except Exception:  # noqa: BLE001 - said under the camera, nothing half-done stays unnoticed
            result = {"state": "failed", "text": TEXT["failed"]}
        self._done.emit(device_id, result)

    def _flash(self, session, device_id, kernel, rootfs, host="", key_line=""):
        _, out = session.run(camera_identity.READ_COMMAND)
        seen = camera_identity.parse_read(out)
        macs = seen["macs"]
        session.run("echo 3 > /proc/sys/vm/drop_caches 2>/dev/null; true")
        for target, data in ((KERNEL, kernel), (ROOTFS, rootfs)):
            session.put(target, data, 0o644)
            _, out = session.run(f"md5sum {target} 2>/dev/null | cut -d' ' -f1")
            if str(out).strip() != _md5(data):
                session.run(f"rm -f {KERNEL} {ROOTFS}")
                return {"state": "failed", "text": "Прошивка дійшла до камери пошкодженою. Спробуйте ще раз."}
        # A token in U-Boot's settings (the wipe keeps them) finds the camera wherever it comes back, and U-Boot
        # keeps its MAC when it has none of its own (camera_refind).
        if key_line:
            # Our image has no password: its first start takes the station's key and the id from U-Boot's settings.
            code, _ = session.run(own_firmware.env_command([key_line], device_id))
            if code != 0:
                session.run(f"rm -f {KERNEL} {ROOTFS}")
                return {"state": "failed", "text": TEXT["env"]}
        token = camera_refind.new_token()
        kept = camera_refind.write(session, token, seen["mac"])
        # From here the camera's own password and SSH key go with the wipe: noted before the flash starts.
        self._marks.add_pending(device_id, macs, "network", token=token if kept else "", host=host)
        # On the overlay: the wipe removes it, so a flash that did not wipe is never taken for one.
        session.run(flash_mark.FLASHING_COMMAND)
        self._say.emit(device_id, "write")
        session.run(f"rm -f {LOG}; ( {UPGRADE} > {LOG} 2>&1 & ) >/dev/null 2>&1; true")
        started = self._clock()
        while self._clock() - started < WAIT_S:
            self._sleep(POLL_S)
            try:
                code, out = session.run(f"cat {LOG} 2>/dev/null | tail -n 5; pidof sysupgrade >/dev/null")
            except Exception:  # noqa: BLE001 - the camera went away: it reboots into the new firmware
                return {"state": "rebooting"}
            if code != 0:
                text = str(out).lower()
                if any(w in text for w in ("error", "failed", "not found", "usage")):
                    self._marks.drop_pending(self._marks.pending_for(device_id))
                    session.run(f"rm -f {flash_mark.FLASHING_FILE}")
                    return {"state": "failed", "text": "Камера відмовилась записати прошивку: " + str(out)[-160:]}
                return {"state": "rebooting"}
        return {"state": "rebooting"}

    def _finish(self, device_id, result):
        self._states[device_id] = dict(result)
        if result.get("state") == "done":
            self._prepare_again(device_id)
        self.changed.emit()
