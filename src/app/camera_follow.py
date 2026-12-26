"""The camera got a new address on the local network (owner, 2026-12-05, ★3): the station finds it by itself.

A camera on DHCP can come back from a power cycle (or a long flight) with another address. Before, the station
kept knocking on the old one: «Камера не відповідає в локальній мережі», and after a search the video said «Дані
відеопотоку змінилися. Оберіть його ще раз». Now, when the active camera has not answered on the local network
for a few seconds, the station looks for its MAC (noted by «Підготовка камери» and every search) in this PC's
neighbour table; if it is not there, it knocks once on every address of the camera's /24 (port 554, the camera's
video) so the table fills, and looks again. Found → the record takes the new address (devices.take_host) and the
video goes on there (video.VideoRuntime follows a new host). No login, nothing is written to the camera.
"""

from __future__ import annotations

import socket
import threading
import time
from concurrent.futures.thread import ThreadPoolExecutor

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot

import camera_identity

CHECK_MS = 2000
SILENT_S = 5.0  # the camera has not answered this long: look for it
RETRY_S = 10.0
SWEEP_EVERY_S = 30.0
SWEEP_PORT = 554
SWEEP_TIMEOUT_S = 0.3
NOTE_KEEP_S = 600.0


def knock(host, port=SWEEP_PORT, timeout=SWEEP_TIMEOUT_S):
    """One TCP connect: enough for this PC to learn the address's MAC. Never raises."""
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def _pc_networks():
    try:
        from devices import interfaces

        return [item["network"] for item in interfaces()]
    except Exception:  # noqa: BLE001 - unknown: the old address's /24 only
        return []


def sweep(old_host, knock_fn=knock, workers=64, networks=None):
    """Knock on every other address of the old address's /24, then on the rest of this PC's network when it is larger
    (its real mask; bounded, nearest first: route_discovery.hosts_around — audit 2.1.48, U5: on a /23…/16 the camera
    that came back in another /24 was never found). Private networks only."""
    import route_discovery

    hosts = route_discovery.hosts_around(old_host, _pc_networks() if networks is None else networks)
    if not hosts:
        return
    with ThreadPoolExecutor(max_workers=workers) as pool:
        list(pool.map(knock_fn, hosts))


def find(macs, old_host, neighbours=camera_identity.neighbour_macs, sweep_fn=sweep, do_sweep=True):
    """The camera's new address by its MAC, or ""."""

    def look():
        for ip, mac in (neighbours() or {}).items():
            if mac in macs and ip != old_host:
                return ip
        return ""

    found = look()
    if found or not do_sweep:
        return found
    sweep_fn(old_host)
    return look()


class CameraFollow(QObject):
    changed = Signal()
    _found = Signal(str, str, str)  # device id, old host, new host ("" = not found)

    def __init__(self, devices, connections, finder=find, clock=time.monotonic, run_async=True, wall_clock=None):
        super().__init__()
        self._devices = devices
        self._connections = connections
        self._finder = finder
        self._clock = clock
        self._run_async = run_async
        self._wall = wall_clock or (lambda: time.strftime("%H:%M"))
        self._silent_since: dict[str, float] = {}
        self._tried_at: dict[str, float] = {}
        self._swept_at: dict[str, float] = {}
        self._busy: set[str] = set()
        self._notes: dict[str, dict] = {}
        self._found.connect(self._apply)
        self._timer = QTimer(self)
        self._timer.setInterval(CHECK_MS)
        self._timer.timeout.connect(self.check)

    @Slot()
    def start(self):
        self._timer.start()

    @Property("QVariantMap", notify=changed)
    def notes(self):
        """{device id: {state: working|done|failed, text}} for «Зв’язок»."""
        return {k: {"state": v["state"], "text": v["text"]} for k, v in self._notes.items()}

    def _note(self, device_id, state, text):
        old = self._notes.get(device_id)
        self._notes[device_id] = {"state": state, "text": text, "at": self._clock()}
        if not old or (old["state"], old["text"]) != (state, text):
            self.changed.emit()

    def _active(self):
        device_id = getattr(self._devices, "activeId", "") or ""
        item = next((x for x in getattr(self._devices, "items", []) if x.get("id") == device_id), None)
        return device_id, item

    @Slot()
    def check(self):
        now = self._clock()
        for device_id, note in list(self._notes.items()):
            if note["state"] == "done" and now - note["at"] > NOTE_KEEP_S:
                del self._notes[device_id]
                self.changed.emit()
        device_id, item = self._active()
        if not item or item.get("archived") or (self._connections.selected.get(device_id) or "local") != "local":
            return
        state = self._connections.statuses.get(device_id, {}).get("local", {}).get("state")
        if state != "unavailable":
            self._silent_since.pop(device_id, None)
            if self._notes.get(device_id, {}).get("state") in ("working", "failed"):
                del self._notes[device_id]
                self.changed.emit()
            return
        since = self._silent_since.setdefault(device_id, now)
        macs = camera_identity.known_macs(item)
        host = str(item.get("host") or "")
        if now - since < SILENT_S or not macs or not host or device_id in self._busy:
            return
        if now - self._tried_at.get(device_id, -1e9) < RETRY_S:
            return
        self._tried_at[device_id] = now
        do_sweep = now - self._swept_at.get(device_id, -1e9) >= SWEEP_EVERY_S
        if do_sweep:
            self._swept_at[device_id] = now
        self._busy.add(device_id)
        if self._notes.get(device_id, {}).get("state") != "failed":
            self._note(device_id, "working", f"камера не відповідає за адресою {host}: шукаю її за MAC у мережі ПК")

        def work():
            try:
                new = self._finder(macs, host, do_sweep=do_sweep)
            except Exception:  # noqa: BLE001 - not found, tried again later
                new = ""
            self._found.emit(device_id, host, new or "")

        if self._run_async:
            threading.Thread(target=work, name="camera-follow", daemon=True).start()
        else:
            work()

    def _apply(self, device_id, old, new):
        self._busy.discard(device_id)
        if not new:
            self._note(device_id, "failed", f"камера не відповідає за адресою {old} і в мережі ПК її не видно")
            return
        holder = next(
            (
                x.get("id")
                for x in getattr(self._devices, "items", [])
                if x.get("host") == new and x.get("id") != device_id
            ),
            device_id,
        )
        if self._devices.take_host(device_id, new, holder):
            self._silent_since.pop(device_id, None)
            probe = getattr(self._connections, "probeSelected", None)
            if probe is not None:
                probe(device_id)  # its status follows at once, not at the next 5 s check
            self._note(device_id, "done", f"о {self._wall()} камера отримала нову адресу {new}: відео продовжується")
