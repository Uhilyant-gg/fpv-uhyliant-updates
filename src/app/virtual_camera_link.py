"""«Сценарії» on the flight screen when the camera is the virtual one (owner, 2026-12-05: the real simulation is
the virtual camera in tools/virtual_camera, not a fake inside the station).

The virtual camera answers on its own address, port 8099 (GET /vcam/state, POST /vcam/cmd). The station asks
only the active camera, only on a private address, with a short timeout: a real camera never answers there and
nothing changes for it. Switching a scenario changes the camera itself (its link, its flight controller), so
everything the station shows reacts as it would in a real flight.
"""

from __future__ import annotations

import hashlib
import ipaddress
import json
import threading
import urllib.request
from pathlib import Path

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot

ADMIN_PORT = 8099
FOUND_MS = 2000  # asked this often while it answers (the panel shows what is on)
LOOKING_MS = 30000  # and this often while it does not
TIMEOUT_S = 1.5


def admin_url(host: str, path: str) -> str:
    """The admin address for a camera on a private IPv4 address, else ''."""
    try:
        ip = ipaddress.ip_address(str(host or "").strip())
    except ValueError:
        return ""
    if ip.version != 4 or not ip.is_private or ip.is_loopback:
        return ""
    return f"http://{ip}:{ADMIN_PORT}{path}"


def fetch_state(host: str, opener=urllib.request.urlopen) -> dict | None:
    """The virtual camera's state, or None when this is not one (or it does not answer)."""
    url = admin_url(host, "/vcam/state")
    if not url:
        return None
    try:
        with opener(url, timeout=TIMEOUT_S) as answer:
            state = json.loads(answer.read(400000).decode("utf-8"))
    except Exception:  # noqa: BLE001 - not a virtual camera
        return None
    return state if isinstance(state, dict) and state.get("virtual") is True else None


TEST_FIRMWARE_MAX = 1024 * 1024


# The virtual camera's offers: its stand-in of the official build, and of our own image (tools/virtual_camera).
TEST_OFFERS = {False: ("testFirmware", "/vcam/firmware.tgz"), True: ("testFirmwareOwn", "/vcam/firmware-uhyliant.tgz")}


def test_package(host: str, cache_dir, opener=urllib.request.urlopen, ours=False) -> str:
    """The virtual camera's own test firmware for «прошити з нуля» (owner, 2026-12-05), or '' for any other camera.
    ours: its image of our own firmware (own_firmware) in place of the official one.

    Taken only from the camera that answers as virtual on its own private address, checked by the size and SHA-256
    it gave, and sent by the station only back to that same camera (camera_reflash): never in the official
    catalog, never offered for real hardware (a real camera has no port 8099)."""
    state = fetch_state(host, opener)
    key, path = TEST_OFFERS[bool(ours)]
    offer = (state or {}).get(key)
    if not isinstance(offer, dict) or str(offer.get("path") or "") != path:
        return ""
    expected = str(offer.get("sha256") or "").lower()
    size = offer.get("size")
    if len(expected) != 64 or not isinstance(size, int) or not 0 < size <= TEST_FIRMWARE_MAX:
        return ""
    try:
        with opener(admin_url(host, offer["path"]), timeout=TIMEOUT_S * 4) as answer:
            data = answer.read(TEST_FIRMWARE_MAX + 1)
    except Exception:  # noqa: BLE001 - then the official catalog is used
        return ""
    if len(data) != size or hashlib.sha256(data).hexdigest() != expected:
        return ""
    folder = Path(cache_dir)
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"virtual-camera-{expected[:16]}.tgz"
    target.write_bytes(data)
    return str(target)


def send_command(host: str, text: str, opener=urllib.request.urlopen) -> str:
    url = admin_url(host, "/vcam/cmd")
    if not url:
        return ""
    request = urllib.request.Request(url, data=text.encode("utf-8"), method="POST")
    try:
        with opener(request, timeout=TIMEOUT_S * 2) as answer:
            return answer.read(4000).decode("utf-8", "replace")
    except Exception as error:  # noqa: BLE001 - said in the panel
        return f"Камера не відповіла: {error}"


class VirtualCameraRuntime(QObject):
    changed = Signal()
    _arrived = Signal(str, object)
    _answered = Signal(str)

    def __init__(self, camera_host, parent=None, run_async=True, fetch=fetch_state, send=send_command):
        super().__init__(parent)
        self._camera_host = camera_host
        self._fetch, self._send = fetch, send
        self._run_async = run_async
        self._host = ""
        self._state: dict | None = None
        self._busy = False
        self._said = ""
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.refresh)
        self._arrived.connect(self._take)
        self._answered.connect(self._take_answer)

    def start(self):
        self.refresh()

    def stop(self):
        self._timer.stop()

    @Property(bool, notify=changed)
    def available(self):
        return self._state is not None

    @Property("QVariantList", notify=changed)
    def scenarios(self):
        return list((self._state or {}).get("scenarios") or [])

    @Property(int, notify=changed)
    def activeCount(self):
        return sum(1 for s in self.scenarios if s.get("on"))

    @Property(str, notify=changed)
    def message(self):
        return self._said

    @Property(str, notify=changed)
    def summary(self):
        """One line under the panel: the flight controller's mode and where the drone is."""
        drone = ((self._state or {}).get("fc") or {}).get("drone") or {}
        if not drone:
            return ""
        motors = "мотори увімкнені" if drone.get("armed") else "мотори вимкнені"
        return f"{drone.get('mode', '')} · {motors} · висота {drone.get('altM', 0):g} м · від дому {drone.get('homeM', 0)} м"

    @Slot()
    def refresh(self):
        self._timer.stop()
        host = str(self._camera_host() or "")
        if host != self._host:
            self._host, self._said = host, ""
            if self._state is not None:
                self._state = None
                self.changed.emit()
        if self._busy:
            self._timer.start(FOUND_MS)
            return
        self._busy = True
        self._run(lambda: self._arrived.emit(host, self._fetch(host)))

    @Slot(str)
    def toggle(self, key):
        item = next((s for s in self.scenarios if s.get("key") == key), None)
        if item is None:
            return
        self._switch(f"сценарій {key}" + (" вимк" if item.get("on") else ""))
        item["on"] = not item.get("on")  # at once on the button; the camera's own answer follows
        self.changed.emit()

    @Slot()
    def clearAll(self):
        self._switch("сценарій усі вимк")
        for item in self.scenarios:
            item["on"] = False
        self.changed.emit()

    def _switch(self, text):
        host = self._host
        if not host or self._state is None:
            return
        self._run(lambda: self._answered.emit(self._send(host, text)))

    def _take(self, host, state):
        self._busy = False
        if host == self._host and state != self._state:
            self._state = state
            self.changed.emit()
        self._timer.start(FOUND_MS if self._state is not None else LOOKING_MS)

    def _take_answer(self, text):
        self._said = str(text or "").strip().splitlines()[0][:160] if text else ""
        self.changed.emit()
        self.refresh()

    def _run(self, work):
        if self._run_async:
            threading.Thread(target=work, name="virtual-camera", daemon=True).start()
        else:
            work()
