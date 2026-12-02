"""The Starlink dish on the drone, watched in flight through the camera.

Every few seconds the station asks the dish for its state (latency, loss,
obstruction, alerts). The dish can only be reached while the link works, so the
cause of a dropout is told right after the link is back, from the dish's own
per-second history ("перешкода в небі", "немає супутника", …).
"""

from __future__ import annotations

import threading
import time

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot

import starlink_dish as sd
from starlink_safety import StarlinkUpdateGate
from simulation import NOT_SIMULATED, Simulated

POLL_MS = 3000
LOCATION_EVERY_S = 30  # while the dish gives its position
LOCATION_RETRY_S = 600  # while it does not (Starlink stopped giving it in May 2026)
SKY_MAP_EVERY_S = 30  # the sky map changes slowly (the dish fills it as satellites pass)


class StarlinkRuntime(Simulated, QObject):
    changed = Signal()
    _status = Signal(object)
    _cause = Signal(str)
    _located = Signal(object)
    _sky = Signal(object)

    def __init__(self, devices, connections, shell_for, run_async=True, poll_ms=POLL_MS, clock=time.monotonic):
        super().__init__()
        self._devices = devices
        self._connections = connections
        self._shell_for = shell_for  # host -> CameraShell (context manager with open_tcp)
        self._run_async = run_async
        self._clock = clock
        self._active = False
        self._busy = False
        self._session = None
        self._session_host = ""
        self._lock = threading.Lock()
        self._data: dict = {}
        self._available = False
        self._reason = ""
        self._last_cause = ""
        self._gate = StarlinkUpdateGate(clock)
        self._safety = self._gate.observe(False, None)
        self._status.connect(self._apply)
        self._cause.connect(self._apply_cause)
        self._located.connect(self._apply_location)
        self._sky.connect(self._apply_sky)
        self._sky_map: dict = {}
        self._sky_at = -1e9
        self._sky_busy = False
        self._position: dict = {}
        self._location_at = -1e9
        self._location_busy = False
        self._timer = QTimer(self)
        self._timer.setInterval(poll_ms)
        self._timer.timeout.connect(self.poll)

    # --- properties ------------------------------------------------------------
    @Property(bool, notify=changed)
    def available(self):
        if (v := self.simulated('available')) is not NOT_SIMULATED:
            return v
        return self._available

    @Property("QVariantMap", notify=changed)
    def status(self):
        if (v := self.simulated('status')) is not NOT_SIMULATED:
            return v
        return dict(self._data)

    @Property(str, notify=changed)
    def reason(self):
        """Why there is no dish data, in plain words."""
        if (v := self.simulated('reason')) is not NOT_SIMULATED:
            return v
        return self._reason

    @Property("QVariantMap", notify=changed)
    def position(self):
        """The dish's (the drone's) position when Starlink gives it: {lat, lon, alt}; else empty."""
        if (v := self.simulated('position')) is not NOT_SIMULATED:
            return v
        return dict(self._position)

    @Property("QVariantMap", notify=changed)
    def skyMap(self):
        """The dish's sky map: {rows, cols, snr: [-1 not seen yet | 0…1 how clear]}; empty until it sends one."""
        if (v := self.simulated('skyMap')) is not NOT_SIMULATED:
            return v
        return dict(self._sky_map)

    @Property("QVariantMap", notify=changed)
    def safety(self):
        if (v := self.simulated('safety')) is not NOT_SIMULATED:
            return v
        return dict(self._safety)

    @Property(str, notify=changed)
    def lastOutageCause(self):
        if (v := self.simulated('lastOutageCause')) is not NOT_SIMULATED:
            return v
        return self._last_cause

    def warning(self) -> str:
        """A problem the dish reports while the video still plays (for the link doctor)."""
        if not self._available:
            return ""
        if self._data.get("currentlyObstructed"):
            return "Starlink: перешкода в небі зараз"
        alerts = self._data.get("alerts") or []
        return f"Starlink: {alerts[0]}" if alerts else ""

    # --- control ---------------------------------------------------------------
    @Slot(bool)
    def setActive(self, active):
        self._active = bool(active)
        if self._active:
            self._timer.start()
            self.poll()
        else:
            self._timer.stop()
            self._close()

    def _host(self):
        device_id = getattr(self._devices, "activeId", "") or ""
        return self._connections.control_host(device_id) if device_id else ""

    def _run(self, work):
        if self._run_async:
            threading.Thread(target=work, name="starlink-dish", daemon=True).start()
        else:
            work()

    def _with_session(self, host, action):
        """Keep one SSH session to the camera between reads; reopen it after a failure."""
        with self._lock:
            if self._session is None or self._session_host != host:
                self._close_locked()
                shell = self._shell_for(host)
                self._session = shell.__enter__()
                self._session_host = host
            session = self._session
        try:
            return action(session)
        except Exception:
            self._close()
            raise

    def _close(self):
        with self._lock:
            self._close_locked()

    def _close_locked(self):
        if self._session is not None:
            try:
                self._session.__exit__(None, None, None)
            except Exception:
                pass
        self._session = None
        self._session_host = ""

    @Slot()
    def poll(self):
        if self._busy:
            return
        host = self._host()
        if not host:
            self._apply({"error": "Антену видно лише через ZeroTier або локальну мережу камери"})
            return
        self._busy = True

        def work():
            try:
                message = self._with_session(host, lambda s: sd.call(s.open_tcp, sd.GET_STATUS, sd.DISH_GET_STATUS))
                result = sd.status(message)
            except Exception:
                result = {"error": "Антена Starlink не відповідає через камеру"}
            self._status.emit(result)

        self._run(work)

    def _ask_location(self, host):
        wait = LOCATION_EVERY_S if self._position else LOCATION_RETRY_S
        if self._location_busy or self._clock() - self._location_at < wait:
            return
        self._location_busy, self._location_at = True, self._clock()

        def work():
            try:
                found = self._with_session(host, lambda s: sd.ask_location(s.open_tcp))
            except Exception:
                found = None
            self._located.emit(found)

        self._run(work)

    @Slot()
    def refreshSkyMap(self):
        """Ask for the sky map now (the Starlink panel opened)."""
        self._sky_at = -1e9
        host = self._host()
        if host and self._available:
            self._ask_sky_map(host)

    def _ask_sky_map(self, host):
        if self._sky_busy or self._clock() - self._sky_at < SKY_MAP_EVERY_S:
            return
        self._sky_busy, self._sky_at = True, self._clock()

        def work():
            try:
                message = self._with_session(
                    host, lambda s: sd.call(s.open_tcp, sd.GET_OBSTRUCTION_MAP, sd.DISH_GET_OBSTRUCTION_MAP)
                )
                found = sd.obstruction_map(message)
            except Exception:
                found = None  # keep the last map; the dish may be busy
            self._sky.emit(found)

        self._run(work)

    def _apply_sky(self, found):
        self._sky_busy = False
        if found is not None and found != self._sky_map:
            self._sky_map = dict(found)
            self.changed.emit()

    def _apply_location(self, found):
        self._location_busy = False
        if (found or {}) != self._position:
            self._position = dict(found or {})
            self.changed.emit()

    def _apply(self, result):
        self._busy = False
        if "error" in result:
            self._available, self._reason = False, result["error"]
        else:
            self._available, self._reason, self._data = True, "", result
            host = self._host()
            if host:
                self._ask_location(host)
                self._ask_sky_map(host)
        self._safety = self._gate.observe(self._available, self._data)
        self.changed.emit()

    @Slot(int)
    def explainOutage(self, seconds):
        """Right after the link is back: ask the dish what happened during the last ``seconds``."""
        host = self._host()
        if not host or seconds <= 0:
            return

        def work():
            try:
                message = self._with_session(host, lambda s: sd.call(s.open_tcp, sd.GET_HISTORY, sd.DISH_GET_HISTORY))
                cause = sd.outage_cause(sd.history(message), seconds + 2)
            except Exception:
                cause = ""
            self._cause.emit(cause)

        self._run(work)

    def _apply_cause(self, cause):
        self._last_cause = cause
        self.changed.emit()
