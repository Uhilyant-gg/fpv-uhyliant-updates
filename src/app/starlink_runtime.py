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
import starlink_mount as sm
from qml_safe import plain
from starlink_safety import StarlinkUpdateGate

POLL_MS = 3000
LOCATION_EVERY_S = 30  # while the dish gives its position
# While it does not (owner 2026-12-10: a drone without GPS needs it): asked again every minute; at once on start.
LOCATION_RETRY_S = 60
POSITION_HOLD_S = 3 * LOCATION_EVERY_S  # a position kept through failed asks this long after the last answer
KEEP = object()  # a location ask that failed (no answer): keep the last position for a while
SKY_MAP_EVERY_S = 30  # the sky map changes slowly (the dish fills it as satellites pass)
HISTORY_EVERY_S = 10  # the dish's quality: its per-second history, 5 minutes of it
# No dish answered since the flight screen opened (a drone without Starlink, the usual case): asked again only this
# often. The owner's camera (2026-12-09) was logged in to every 6 s the whole flight: each 3-s poll waited 5 s for
# 192.168.100.1, then threw the SSH session away, so the next one logged in again.
NO_DISH_EVERY_S = 30


class StarlinkRuntime(QObject):
    changed = Signal()
    _status = Signal(object)
    _cause = Signal(str)
    _located = Signal(object)
    _sky = Signal(object)
    _hist = Signal(object)

    def __init__(
        self,
        devices,
        connections,
        shell_for,
        run_async=True,
        poll_ms=POLL_MS,
        clock=time.monotonic,
        telemetry=None,
        mount_path=None,
    ):
        super().__init__()
        self._telemetry = telemetry  # the telemetry router: the drone's heading for the mount angle
        self._mount_store = sm.MountStore(mount_path)
        self._estimators = {source: sm.MountEstimator() for source in sm.SOURCES}
        self._estimating_for = ""
        self._devices = devices
        self._connections = connections
        self._shell_for = shell_for  # host -> CameraShell (context manager with open_tcp)
        self._run_async = run_async
        self._clock = clock
        self._active = False
        self._busy = False
        self._session = None
        self._session_host = ""
        self._lock = threading.Lock()  # guards the session fields only; never held over the network
        self._generation = 0  # bumped by every close: a login that finishes after it is dropped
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
        self._hist.connect(self._apply_quality)
        self._quality: dict = {}
        self._hist_at = -1e9
        self._hist_busy = False
        self._flight_bytes = 0.0  # what the dish moved while on the flight screen (from its status)
        self._traffic_at = None
        self._sky_map: dict = {}
        self._sky_at = -1e9
        self._sky_busy = False
        self._position: dict = {}
        self._position_at = -1e9  # when the dish last gave its position
        self._location_at = -1e9
        self._location_busy = False
        self._dish_seen = False  # a dish answered since the flight screen opened
        self._no_dish_at = -1e9  # when the last poll found no dish (while none was seen)
        self._timer = QTimer(self)
        self._timer.setInterval(poll_ms)
        self._timer.timeout.connect(self.poll)

    # --- properties ------------------------------------------------------------
    @Property(bool, notify=changed)
    def available(self):
        return self._available

    @Property("QVariantMap", notify=changed)
    def status(self):
        return plain(self._data)

    @Property(str, notify=changed)
    def reason(self):
        """Why there is no dish data, in plain words."""
        return self._reason

    @Property("QVariantMap", notify=changed)
    def position(self):
        """The dish's (the drone's) position when Starlink gives it: {lat, lon, alt}; else empty."""
        return plain(self._position)

    @Property("QVariantMap", notify=changed)
    def mount(self):
        """How the dish is turned to the drone's nose: {angle (-1 unknown), source manual|auto|"", autoAngle,
        samples, needed}."""
        saved = self._mount_store.get(self._device_id())
        angle, source = (saved['manual'], 'manual') if saved['manual'] is not None else (saved['auto'], 'auto')
        return plain(
            {
                'angle': -1 if angle is None else angle,
                'source': source if angle is not None else '',
                'autoAngle': -1 if saved['auto'] is None else saved['auto'],
                'samples': max(e.samples for e in self._estimators.values()),
                'needed': sm.MIN_SAMPLES,
            }
        )

    @Property(float, notify=changed)
    def droneHeading(self):
        """The drone's heading from the dish (its heading less the mount angle); -1 when not known."""
        angle = self.mount['angle']
        if not self._available or angle < 0:
            return -1.0
        saved = self._mount_store.get(self._device_id())
        source = sm.preferred_source(self._data, saved['autoSource'])
        if source is None:
            return -1.0
        return float((sm.dish_headings(self._data)[source] - angle) % 360)

    @Property(float, notify=changed)
    def dishHeading(self):
        """The dish's own heading (the reading the station trusts), degrees; -1 when not known."""
        if not self._available:
            return -1.0
        source = sm.preferred_source(self._data, self._mount_store.get(self._device_id())['autoSource'])
        return -1.0 if source is None else float(sm.dish_headings(self._data)[source])

    @Slot(int)
    def setMountAngle(self, angle):
        """The pilot typed the angle: it wins over the one found in flight."""
        device_id = self._device_id()
        if device_id:
            self._mount_store.set(device_id, 'manual', int(angle) % 360)
            self.changed.emit()

    @Slot()
    def clearMountAngle(self):
        """Back to the angle the station finds by itself."""
        device_id = self._device_id()
        if device_id:
            self._mount_store.set(device_id, 'manual', None)
            self.changed.emit()

    @Property("QVariantMap", notify=changed)
    def skyMap(self):
        """The dish's sky map: {rows, cols, snr: [-1 not seen yet | 0…1 how clear]}; empty until it sends one."""
        return plain(self._sky_map)

    @Property("QVariantMap", notify=changed)
    def safety(self):
        return plain(self._safety)

    @Property("QVariantMap", notify=changed)
    def quality(self):
        """The link quality: pct (last minute), series (5 min), traffic; empty until the dish answers."""
        if not self._quality:
            return {}
        return plain({**self._quality, "flightMb": round(self._flight_bytes / 1e6, 1)})

    def _ask_history(self, host):
        if self._hist_busy or self._clock() - self._hist_at < HISTORY_EVERY_S:
            return
        self._hist_busy, self._hist_at = True, self._clock()

        def work():
            try:
                message = self._with_session(host, lambda s: sd.call(s.open_tcp, sd.GET_HISTORY, sd.DISH_GET_HISTORY))
                found = sd.quality(sd.history(message))
            except Exception:
                found = None
            self._hist.emit(found)

        self._run(work)

    def _apply_quality(self, found):
        self._hist_busy = False
        if found is not None and found != self._quality:
            self._quality = dict(found)
            self.changed.emit()

    def _count_traffic(self):
        now = self._clock()
        if self._traffic_at is not None and now - self._traffic_at < 30:
            mbps = float(self._data.get("downMbps") or 0) + float(self._data.get("upMbps") or 0)
            self._flight_bytes += mbps * 1e6 / 8 * (now - self._traffic_at)
        self._traffic_at = now

    @Property(str, notify=changed)
    def lastOutageCause(self):
        return self._last_cause

    def warning(self) -> str:
        """A problem the dish reports while the video still plays (for the link doctor)."""
        return sd.warning(self._data) if self._available else ""

    # --- control ---------------------------------------------------------------
    @Slot(bool)
    def setActive(self, active):
        self._active = bool(active)
        if self._active:
            self._flight_bytes, self._traffic_at = 0.0, None
            self._dish_seen, self._no_dish_at = False, -1e9
            self._timer.start()
            self.poll()
        else:
            self._timer.stop()
            self._close()

    def _device_id(self):
        return getattr(self._devices, "activeId", "") or ""

    def _learn_mount(self):
        """While the drone flies level, compare the dish's heading with the drone's (see starlink_mount).

        Each way of reading the dish's heading is learned separately; the first that agrees with the
        flight is kept with its angle (a wrong reading never agrees: its difference turns with the drone).
        """
        device_id = self._device_id()
        if device_id != self._estimating_for:
            for estimator in self._estimators.values():
                estimator.reset()
            self._estimating_for = device_id
        tel = (getattr(self._telemetry, 'telemetry', None) or {}) if self._telemetry is not None else {}
        heading = sm.drone_heading(tel)
        dish_tilt = (self._data.get('dishPitchDeg'), self._data.get('dishRollDeg'))
        if not device_id or heading is None or not sm.level_and_fast(tel, dish_tilt):
            return
        for source, value in sm.dish_headings(self._data).items():
            estimator = self._estimators[source]
            estimator.add(value, heading)
            angle = estimator.angle()
            saved = self._mount_store.get(device_id)
            if angle is not None and (angle, source) != (saved['auto'], saved['autoSource']):
                self._mount_store.set(device_id, 'auto', angle, source)
                break

    def _host(self):
        device_id = getattr(self._devices, "activeId", "") or ""
        return self._connections.control_host(device_id) if device_id else ""

    def _run(self, work):
        if self._run_async:
            threading.Thread(target=work, name="starlink-dish", daemon=True).start()
        else:
            work()

    def _with_session(self, host, action):
        """Keep one SSH session to the camera between reads; reopen it after a failure.

        The lock is never held while connecting (up to 10 s over a weak link): setActive(False) on the
        interface thread takes it to close the session and must not wait for a login."""
        with self._lock:
            session = self._session if self._session_host == host else None
            stale = None
            if session is None and self._session is not None:
                stale, self._session, self._session_host = self._session, None, ""
            generation = self._generation
        if stale is not None:
            self._exit_quietly(stale)
        if session is None:
            fresh = self._shell_for(host).__enter__()
            with self._lock:
                if self._generation != generation:
                    kept = None  # closed meanwhile (the flight screen was left): do not keep it
                elif self._session is None:
                    self._session, self._session_host = fresh, host
                    kept = fresh
                else:
                    kept = self._session if self._session_host == host else None
            if kept is not fresh:
                self._exit_quietly(fresh)
            if kept is None:
                raise ConnectionError("starlink session closed")
            session = kept
        try:
            return action(session)
        except Exception:
            # The dish did not answer (no dish next to the camera, or it is busy): the camera's SSH session itself is
            # fine and is kept, so the next read needs no new login. Only a broken session is thrown away.
            if not self._alive(session):
                self._close()
            raise

    @staticmethod
    def _alive(session) -> bool:
        try:
            return bool(session.client.get_transport().is_active())
        except Exception:  # noqa: BLE001 - no transport: not alive
            return False

    def _close(self):
        """Forget the session at once; the SSH goodbye itself goes on a worker thread."""
        with self._lock:
            session, self._session, self._session_host = self._session, None, ""
            self._generation += 1
        if session is not None:
            self._run(lambda: self._exit_quietly(session))

    @staticmethod
    def _exit_quietly(session):
        try:
            session.__exit__(None, None, None)
        except Exception:
            pass

    @Slot()
    def poll(self):
        if self._busy:
            return
        if not self._dish_seen and self._clock() - self._no_dish_at < NO_DISH_EVERY_S:
            return  # no dish on this drone so far: not every 3 s
        host = self._host()
        if not host:
            self._apply({"error": "Антену видно лише через WireGuard або локальну мережу камери"})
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
                found = KEEP  # the dish did not answer this time: not «it gives no position»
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
        if found is KEEP:
            # One failed ask keeps the last position ≤ POSITION_HOLD_S (it flickered the GPS line green ↔ amber);
            # a dish that says it gives none clears it at once.
            if not self._position or self._clock() - self._position_at <= POSITION_HOLD_S:
                return
            found = None
        elif found:
            self._position_at = self._clock()
        if (found or {}) != self._position:
            self._position = dict(found or {})
            self.changed.emit()

    def _apply(self, result):
        self._busy = False
        if "error" in result:
            self._available, self._reason = False, result["error"]
            if not self._dish_seen and self._host():
                self._no_dish_at = self._clock()
        else:
            self._dish_seen = True
            self._available, self._reason, self._data = True, "", result
            self._learn_mount()
            self._count_traffic()
            host = self._host()
            if host:
                self._ask_location(host)
                self._ask_sky_map(host)
                self._ask_history(host)
        self._safety = self._gate.observe(self._available, self._data)
        self.changed.emit()

    @Slot(int)
    def explainOutage(self, seconds):
        """Right after the link is back: ask the dish what happened during the last ``seconds``."""
        host = self._host()
        if not host or seconds <= 0:
            return
        self._last_cause = ""  # an older outage's cause must not be read as this one's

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
