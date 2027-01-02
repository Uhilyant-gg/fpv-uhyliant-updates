"""The Starlink dishes, watched in flight: the one on the drone (through the camera) and the one next to the PC
(straight from the PC; owner 2026-12-11, proposal 5: an outage is blamed on the right end).

Every few seconds the station asks each dish for its state (latency, loss, obstruction, alerts). The drone's dish
can only be reached while the link works, so the cause of a dropout is told right after the link is back, from the
dishes' own outage lists and event logs ("перешкода в небі", "великі втрати на прийомі", …). Every outage a dish
reports during a flight goes to «Підсумок польоту» and the flight recorder (outageSeen). By itself the station only
reads; the Starlink window's buttons (``control``, starlink_control) send commands when the pilot presses them.
"""

from __future__ import annotations

import socket
import threading
import time

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot

import starlink_dish as sd
import starlink_mount as sm
import thread_start
from qml_safe import plain
from starlink_safety import StarlinkUpdateGate
from starlink_safety import message as safety_message

POLL_MS = 3000
LOCATION_EVERY_S = 30  # while the dish gives its position
# While it does not (owner 2026-12-10: a drone without GPS needs it): asked again every minute; at once on start.
LOCATION_RETRY_S = 60
POSITION_HOLD_S = 3 * LOCATION_EVERY_S  # a position kept through failed asks this long after the last answer
# Without a GPS fix the dish's position IS the drone's (map, compass, «ДОДОМУ»): asked at every status poll (3 s;
# the dish's own fix is ±0.3 m and new every second), a dish that gives none every 10 s, a failed ask held 10 s only.
LOCATION_FAST_S = 2
LOCATION_FAST_RETRY_S = 10
FAST_HOLD_S = 10
# The dish gives its position only with «location on the local network» allowed (DishConfig location_request_mode
# LOCAL). Off: the station allows it once by itself (dish_set_config); a dish that refuses gets the app's way told.
LOCATION_HELP = (
    "антена Starlink не дає координат: у додатку Starlink → Налаштування → Додатково дозвольте "
    "«Розташування в локальній мережі»"
)
KEEP = object()  # a location ask that failed (no answer): keep the last position for a while
SKY_MAP_EVERY_S = 30  # the sky map changes slowly (the dish fills it as satellites pass)
# After «Скинути мапу неба»: the dish refills the map gradually, so it is read often for a while and only data that is
# clearly not the old map is drawn (a dish that still sends the old one is told honestly).
SKY_REFILL_EVERY_S = 5
SKY_REFILL_FOR_S = 40
SKY_STALE_SHARE = 0.8  # a read with this share of the old map's seen cells is still the old map
SKY_STALE_MIN_CELLS = 20  # an old map with fewer seen cells cannot be told from a fresh one
HISTORY_EVERY_S = 10  # the dish's quality: its per-second history, 5 minutes of it
# No dish answered since the flight screen opened (a drone without Starlink, the usual case): asked again only this
# often. The owner's camera (2026-12-09) was logged in to every 6 s the whole flight: each 3-s poll waited 5 s for
# 192.168.100.1, then threw the SSH session away, so the next one logged in again.
DISH_ELSEWHERE = "Антену на дроні читає станція, що керує"
NO_DISH_EVERY_S = 30
DIAGNOSTICS_EVERY_S = 60  # the dish's self-test changes rarely
CLIENTS_EVERY_S = 30  # the Starlink router's clients, while the Starlink window is open
GROUND_TIMEOUT_S = 1.5  # the dish next to the PC answers in a few ms; a PC without one must not wait long
EVENTS_SHOWN = 30  # the Starlink window's outage list
DRONE_DISH_WAIT_S = 20  # an outage of the PC's dish waits this long for the drone's: they may be one dish
FLIGHT_EVENT_SLACK_S = 5  # an event that began this long before «Почати політ» still belongs to the flight
EARLY_DROP_PCT = 2.0  # the dish loses this many pings: the video's spares go up before the picture suffers (p7)
EARLY_WINDOW_S = 5
SIDE_TEXT = {"drone": "Starlink на дроні", "ground": "Starlink біля ПК", "same": "Starlink"}


def open_direct(host, port, timeout=GROUND_TIMEOUT_S):
    """A plain TCP channel from this PC (the dish next to it, the Starlink router)."""
    return socket.create_connection((host, port), timeout=timeout)


class StarlinkRuntime(QObject):
    changed = Signal()
    # One for every value QML reads, sent by _tell only when that value is another one. With a single signal for all, each
    # answer of a dish made the whole screen read every value anew, and a read from QML waits for Python's lock up to
    # fine_timer.SWITCH_S while another thread computes: 60-150 ms of a standing picture every 3 s (O7, 2027-01-02).
    availableTold = Signal()
    statusTold = Signal()
    reasonTold = Signal()
    elsewhereTold = Signal()
    positionTold = Signal()
    positionStateTold = Signal()
    locationAccessTold = Signal()
    locationHelpTold = Signal()
    mountTold = Signal()
    droneHeadingTold = Signal()
    dishHeadingTold = Signal()
    skyMapTold = Signal()
    skyResetTold = Signal()
    safetyTold = Signal()
    qualityTold = Signal()
    lastOutageCauseTold = Signal()
    groundTold = Signal()
    eventsTold = Signal()
    detailsTold = Signal()
    chartHistoryTold = Signal()
    flightOutagesTold = Signal()
    clientsTold = Signal()
    TOLD = (
        "available",
        "status",
        "reason",
        "elsewhere",
        "position",
        "positionState",
        "locationAccess",
        "locationHelp",
        "mount",
        "droneHeading",
        "dishHeading",
        "skyMap",
        "skyReset",
        "safety",
        "quality",
        "lastOutageCause",
        "ground",
        "events",
        "details",
        "chartHistory",
        "flightOutages",
        "clients",
    )
    _status = Signal(object)
    _cause = Signal(str)
    _located = Signal(object)
    _sky = Signal(object)
    _hist = Signal(object)
    _ground_status = Signal(object)
    _ground_hist = Signal(object)
    _diag = Signal(str, object)
    _clients_found = Signal(object)
    # The dish's update ban began, changed or lifted (owner 2026-12-16): {reason, text, progress}; reason "" = lifted.
    # For the station's events and the black box (startup_flight).
    safetyChanged = Signal("QVariantMap")
    outageSeen = Signal("QVariantMap")  # a dish's outage during the flight: {side, sideText, kind, text, agoS, seconds}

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
        ground_open=None,
        router_open=None,
        wall=time.time,
    ):
        super().__init__()
        # The dish next to the PC and the Starlink router: opened straight from this PC (None: not read, as in tests).
        self._ground_open = ground_open
        self._router_open = router_open
        self._wall = wall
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
        self._late = threading.local()  # .stale: this job began after the session it was asked for was closed
        self._data: dict = {}
        self._available = False
        self._reason = ""
        self._last_cause = ""
        self._gate = StarlinkUpdateGate(clock)
        self._safety = self._gate.observe(False, None)
        self._safety_device = ""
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
        self._sky_reset: dict = {}  # {state: waiting | done | stale | failed, text} after «Скинути мапу неба»
        self._sky_reset_at = None
        self._sky_before = 0  # seen cells of the map that was dropped
        self._sky_fresh = False  # a read that is not the old map has come since the reset
        self._position: dict = {}
        self._position_at = -1e9  # when the dish last gave its position
        self._location_at = -1e9
        self._location_busy = False
        # (camera id) -> True while another station flies it: its dish is read there. Every login costs the camera's one
        # core a second or two, and the pilot's second video falls from 25 to 5 fps (bench, 2027-01-01).
        self.flown_elsewhere = lambda device_id: False
        self.flyer_unknown = lambda device_id: False  # True: who flies it is being read, the next poll looks again
        self._elsewhere, self._elsewhere_for = False, ""
        self._ban_kept = False  # the ban from before the drone was away: until its dish answers here again
        # () -> True while the drone has no GPS fix: the dish's position is the drone's (startup: gps_source).
        self.fast_location = lambda: False
        self._location_access = ""  # «» / «enabling» / «enabled» / «refused»: the station allowing the dish's location
        self._location_tried: set = set()  # the drones whose dish was asked to allow it (once each)
        self._location_asked_at = -1e9
        self._dish_seen = False  # a dish answered since the flight screen opened
        self._no_dish_at = -1e9  # when the last poll found no dish (while none was seen)
        # The dish next to the PC (proposal 5), its history, both dishes' events / power / self-test, the router.
        self._ground: dict = {}
        self._ground_available = False
        self._ground_reason = ""
        self._ground_busy = False
        self._ground_seen = False
        self._no_ground_at = -1e9
        self._ground_hist_at = -1e9
        self._ground_hist_busy = False
        self._events = {"drone": [], "ground": []}  # each: the dish's events with «atWall» (this PC's clock)
        self._power = {"drone": {}, "ground": {}}
        self._charts = {"drone": {}, "ground": {}}  # the window's four 15-minute charts, from the same history read
        self._diagnostics = {"drone": {}, "ground": {}}
        self._diag_at = {"drone": -1e9, "ground": -1e9}
        self._diag_busy = {"drone": False, "ground": False}
        self._recent_drop = {"drone": 0.0, "ground": 0.0}  # the most lost pings over the last seconds (history)
        self._seen_events: set = set()
        self._drone_told = False  # the drone's dish has answered (or has said it is not there) in this flight
        self._flight_wall = None  # when the flight screen opened (this PC's clock)
        self._clients: list = []
        self._clients_at = -1e9
        self._clients_busy = False
        self._menu_open = False
        self._ground_status.connect(self._apply_ground)
        self._ground_hist.connect(self._apply_ground_hist)
        self._diag.connect(self._apply_diag)
        self._clients_found.connect(self._apply_clients)
        self._timer = QTimer(self)
        self._timer.setInterval(poll_ms)
        self._timer.timeout.connect(self.poll)
        # The Starlink window's buttons (owner 2026-12-11, M11…M24): commands only when the pilot presses them.
        from starlink_control import StarlinkControl

        self._control = StarlinkControl(self)
        self._told_values: dict = {}
        self._strayed: set = set()  # read as something else than was told (_read)
        self.changed.connect(self._tell)

    def _tell(self):
        """Something changed: QML hears only of the values that are others now."""
        for name in self.TOLD:
            value = getattr(self, name)
            if name in self._strayed or name not in self._told_values or self._told_values[name] != value:
                self._told_values[name] = value
                self._strayed.discard(name)
                getattr(self, name + "Told").emit()

    def _read(self, name, value):
        """A value that hangs on more than the dish (ARM, the chosen drone) may be read between two tellings as something
        else: then it is told next time even if it is the old one again, or that reader keeps the other."""
        if name in self._told_values and self._told_values[name] != value:
            self._strayed.add(name)
        return value

    # --- properties ------------------------------------------------------------
    @Property(QObject, constant=True)
    def control(self):
        return self._control

    @Property(bool, notify=availableTold)
    def available(self):
        return self._available

    @Property("QVariantMap", notify=statusTold)
    def status(self):
        return plain(self._data)

    @Property(str, notify=reasonTold)
    def reason(self):
        """Why there is no dish data, in plain words."""
        return self._reason

    @Property(bool, notify=elsewhereTold)
    def elsewhere(self):
        """Another station flies the drone and reads its dish: no data here is no fault of the dish."""
        return self._elsewhere

    @Property("QVariantMap", notify=positionTold)
    def position(self):
        """The dish's (the drone's) position when Starlink gives it: {lat, lon, alt}; else empty."""
        return plain(self._position)

    @Property("QVariantMap", notify=positionStateTold)
    def positionState(self):
        """{word, level, source} of «Позиція»; empty while the drone's dish does not answer."""
        return plain(sd.position_state(self._position, self._data) if self._available else {})

    @Property(str, notify=locationAccessTold)
    def locationAccess(self):
        """The station allowing the drone dish's location by itself: «» / «enabling» / «enabled» / «refused»."""
        return self._location_access

    @Property(str, notify=locationHelpTold)
    def locationHelp(self):
        """How to let the dish give its position, when it gives none and the station could not allow it; else «»."""
        if self._position or not self._available:
            return ""
        local = ((self._data.get("config") or {}) if isinstance(self._data.get("config"), dict) else {}).get(
            "locationLocal"
        )
        return LOCATION_HELP if local is False and self._location_access != "enabling" else ""

    @Property("QVariantMap", notify=mountTold)
    def mount(self):
        """How the dish is turned to the drone's nose: {angle (-1 unknown), source manual|auto|"", autoAngle,
        samples, needed}."""
        saved = self._mount_store.get(self._device_id())
        angle, source = (saved['manual'], 'manual') if saved['manual'] is not None else (saved['auto'], 'auto')
        return self._read(
            'mount',
            {
                'angle': -1 if angle is None else angle,
                'source': source if angle is not None else '',
                'autoAngle': -1 if saved['auto'] is None else saved['auto'],
                'samples': max(e.samples for e in self._estimators.values()),
                'needed': sm.MIN_SAMPLES,
            },
        )

    @Property(float, notify=droneHeadingTold)
    def droneHeading(self):
        """The drone's heading from the dish (its heading less the mount angle); -1 when not known."""
        if not self._available:
            return -1.0
        heading = sm.drone_heading_from_dish(self._data, self._mount_store.get(self._device_id()))
        return self._read('droneHeading', -1.0 if heading is None else float(heading))

    @Property(float, notify=dishHeadingTold)
    def dishHeading(self):
        """The dish's own heading (the reading the drone's heading is taken from), degrees; -1 when not known.
        «Азимут» in the Starlink window: the compass shows this less the mount angle."""
        if not self._available:
            return -1.0
        source = sm.heading_source(self._data, self._mount_store.get(self._device_id()))
        return self._read('dishHeading', -1.0 if source is None else float(sm.dish_headings(self._data)[source]))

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

    @Property("QVariantMap", notify=skyMapTold)
    def skyMap(self):
        """The dish's sky map: {rows, cols, snr: [-1 not seen yet | 0…1 how clear]}; empty until it sends one."""
        return plain(self._sky_map)

    @Property("QVariantMap", notify=skyResetTold)
    def skyReset(self):
        """After «Скинути мапу неба»: {state, text} (waiting for the dish to refill it / still the old map); else empty."""
        return plain(self._sky_reset)

    @Property("QVariantMap", notify=safetyTold)
    def safety(self):
        """The dish's update ban (starlink_safety) plus ``message``: the message line's text, which says the arm ban on
        the ground and only tells in the air (nothing is changed then)."""
        out = plain(self._safety)
        armed = self._armed()
        out['armed'] = armed
        out['message'] = safety_message(out, armed)
        out['deviceId'] = self._safety_device  # whose dish
        out['live'] = bool(self._active)  # False: the last state seen on the flight screen (the dish is not read now)
        return self._read('safety', out)

    def _armed(self):
        """The drone's arm state from fresh telemetry; None when not known."""
        try:
            tel = (getattr(self._telemetry, 'telemetry', None) or {}) if self._telemetry is not None else {}
        except Exception:  # noqa: BLE001 - unknown
            return None
        if tel.get('connected') is not True or tel.get('health') == 'stale':
            return None
        armed = tel.get('armed')
        return armed if isinstance(armed, bool) else None

    @Property("QVariantMap", notify=qualityTold)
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
                found = sd.history(message, self._wall())
            except Exception:
                found = None
            self._hist.emit(found)

        self._run(work)

    def _apply_quality(self, hist):
        self._hist_busy = False
        if hist is None:
            return
        found = sd.quality(hist)
        if found != self._quality:
            self._quality = dict(found)
        self._take_history("drone", hist)
        self.changed.emit()

    # --- events, power, self-test of both dishes --------------------------------------------------------------
    def _take_history(self, side, hist):
        """The dish's events (with this PC's time), power and recent losses from one history read."""
        now = self._wall()
        key = self._dish_key(side)
        found = []
        for event in hist.get("events") or []:
            ago = event.get("agoS")
            if ago is None:
                continue
            found.append({**event, "atWall": now - ago, "dish": key})
        self._events[side] = found[-200:]
        self._power[side] = sd.power(hist)
        self._charts[side] = sd.chart_series(hist)
        drop = sd.last_seconds(hist.get("drop", []), hist.get("current", 0), EARLY_WINDOW_S)
        self._recent_drop[side] = round(100 * max(drop), 1) if drop else 0.0
        self._report_flight_events(side)

    def _dish_key(self, side):
        data = self._data if side == "drone" else self._ground
        return str((data or {}).get("dishKey") or side)

    def _same_dish(self) -> bool:
        """The PC and the drone share one dish (one Starlink router, case A): told once, never as two."""
        a, b = (self._data or {}).get("dishKey"), (self._ground or {}).get("dishKey")
        return bool(a) and a == b and self._available and self._ground_available

    def _side_text(self, side):
        return SIDE_TEXT["same" if self._same_dish() else side]

    def _report_flight_events(self, side):
        """Each outage a dish reports while the flight screen is open: once, for «Підсумок польоту» (p2)."""
        if self._flight_wall is None:
            return
        if side == "ground" and not self._drone_told and self._wall() - self._flight_wall < DRONE_DISH_WAIT_S:
            return  # whose dish it is, is not known yet (one for the PC and the drone?): told at the next read
        for event in self._events[side]:
            mark = (event["dish"], event["key"])
            if mark in self._seen_events or event.get("ongoing"):
                continue
            self._seen_events.add(mark)
            if event["kind"] not in ("outage", "loss", "signal", "cable", "router"):
                continue
            if event["atWall"] < self._flight_wall - FLIGHT_EVENT_SLACK_S:
                continue
            self.outageSeen.emit(
                {
                    "side": "same" if self._same_dish() else side,
                    "sideText": self._side_text(side),
                    "kind": event["kind"],
                    "text": event["text"],
                    "agoS": round(self._wall() - event["atWall"], 1),
                    "seconds": event["seconds"],
                }
            )

    def _ask_diagnostics(self, side, opener):
        if self._diag_busy[side] or self._clock() - self._diag_at[side] < DIAGNOSTICS_EVERY_S:
            return
        self._diag_busy[side], self._diag_at[side] = True, self._clock()

        def work():
            try:
                found = sd.diagnostics(opener(sd.GET_DIAGNOSTICS, sd.DISH_GET_DIAGNOSTICS))
            except Exception:
                found = None
            self._diag.emit(side, found)

        self._run(work)

    def _apply_diag(self, side, found):
        self._diag_busy[side] = False
        if found is not None and found != self._diagnostics[side]:
            self._diagnostics[side] = dict(found)
            self.changed.emit()

    def _drone_ask(self, host):
        return lambda field, answer: self._with_session(host, lambda s: sd.call(s.open_tcp, field, answer))

    def _ground_ask(self, field, answer):
        return sd.call(self._ground_open, field, answer, timeout=GROUND_TIMEOUT_S)

    def _count_traffic(self):
        now = self._clock()
        if self._traffic_at is not None and now - self._traffic_at < 30:
            mbps = float(self._data.get("downMbps") or 0) + float(self._data.get("upMbps") or 0)
            self._flight_bytes += mbps * 1e6 / 8 * (now - self._traffic_at)
        self._traffic_at = now

    @Property(str, notify=lastOutageCauseTold)
    def lastOutageCause(self):
        return self._last_cause

    @Property("QVariantMap", notify=groundTold)
    def ground(self):
        """The dish next to the PC: {available, same (the drone's own dish), reason, status}."""
        return plain(
            {
                "available": self._ground_available,
                "same": self._same_dish(),
                "reason": self._ground_reason,
                "status": self._ground if self._ground_available else {},
                "read": self._ground_open is not None,
            }
        )

    @Property("QVariantList", notify=eventsTold)
    def events(self):
        """Both dishes' outages and troubles, newest first: [{time, text, seconds, side, kind}] (M2)."""
        same = self._same_dish()
        rows, seen = [], set()
        for side in ("drone", "ground"):
            for event in self._events[side]:
                mark = (event["dish"], event["key"])
                if mark in seen:
                    continue
                seen.add(mark)
                rows.append(
                    {
                        "at": event["atWall"],
                        "time": time.strftime("%H:%M:%S", time.localtime(event["atWall"])),
                        "text": event["text"],
                        "seconds": event["seconds"],
                        "ongoing": bool(event.get("ongoing")),
                        "kind": event["kind"],
                        "side": SIDE_TEXT["same" if same else side],
                    }
                )
        rows.sort(key=lambda r: r["at"], reverse=True)
        return plain(rows[:EVENTS_SHOWN])

    @Property("QVariantMap", notify=detailsTold)
    def details(self):
        """The dish the Starlink window tells about (the drone's, else the PC's): model, firmware, boots, uptime,
        settings, power and self-test (M6–M9, p10)."""
        side = "drone" if self._available else ("ground" if self._ground_available else "")
        if not side:
            return {}
        data = self._data if side == "drone" else self._ground
        keys = ("hardware", "software", "dishId", "country", "bootcount", "uptimeS", "config", "notes", "speedLimited")
        return plain(
            {
                "side": side,
                "sideText": self._side_text(side),
                **{k: data.get(k) for k in keys},
                "power": self._power[side],
                **self._diagnostics[side],
            }
        )

    @Property("QVariantMap", notify=chartHistoryTold)
    def chartHistory(self):
        """The last 15 minutes of the dish the window tells about, 5-s points: {quality, latency, down, power, lost}
        (empty until the dish gave its history)."""
        side = "drone" if self._available else ("ground" if self._ground_available else "")
        return plain(self._charts.get(side) or {}) if side else {}

    @Property(int, notify=flightOutagesTold)
    def flightOutages(self):
        """Outages the dishes reported during this flight (since the flight screen opened)."""
        since = None if self._flight_wall is None else self._flight_wall - FLIGHT_EVENT_SLACK_S
        return sum(1 for e in self.events if e.get("kind") == "outage" and (since is None or e["at"] >= since))

    @Property("QVariantList", notify=clientsTold)
    def clients(self):
        """Who is connected to the Starlink router next to the PC (M10)."""
        return plain(self._clients)

    def loss_warning(self) -> str:
        """The dish on the video's way is losing pings now (p7): the video's spares go up before the picture suffers.
        Empty when no dish says so."""
        for side, available, data in (
            ("drone", self._available, self._data),
            ("ground", self._ground_available and not self._same_dish(), self._ground),
        ):
            if not available:
                continue
            if int(data.get("state") or 0) == 4:
                return f"{SIDE_TEXT[side]}: {data.get('stateText')}"
            drop = max(float(data.get("dropPct") or 0), self._recent_drop[side])
            if drop >= EARLY_DROP_PCT:
                return f"{SIDE_TEXT[side]}: втрати {drop:g} %".replace(".", ",")
        return ""

    @Slot(bool)
    def setMenuOpen(self, open_):
        """The Starlink window is open: its self-tests and the router's clients are read now and kept fresh."""
        self._menu_open = bool(open_)
        if self._menu_open:
            self._diag_at = {"drone": -1e9, "ground": -1e9}
            self._clients_at = -1e9
            self._poll_extras()
            self._control.look()

    def warning(self) -> str:
        """A problem the dish reports while the video still plays (for the link doctor)."""
        return sd.warning(self._data) if self._available else ""

    # --- control ---------------------------------------------------------------
    @Slot(bool)
    def setActive(self, active):
        self._active = bool(active)
        if self._active:
            if self._elsewhere and self._elsewhere_for != self._device_id():
                self._elsewhere, self._reason = False, ""  # said about the camera watched before
                self._back_here()
            self._flight_bytes, self._traffic_at = 0.0, None
            self._dish_seen, self._no_dish_at = False, -1e9
            self._ground_seen, self._no_ground_at = False, -1e9
            self._flight_wall, self._seen_events = self._wall(), set()
            self._drone_told = False
            self._timer.start()
            self.poll()
        else:
            self._timer.stop()
            self._flight_wall = None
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
        device_id = self._device_id()
        return self._connections.control_host(device_id) if device_id and not self._flown_there(device_id) else ""

    def _flown_there(self, device_id) -> bool:
        return self._told(self.flown_elsewhere, device_id)

    @staticmethod
    def _told(question, device_id) -> bool:
        try:
            return bool(device_id and question(device_id))
        except Exception:  # noqa: BLE001 - not known: read as ever
            return False

    def _gone_there(self):
        """Another station flies the drone now: what its dish said here is old from this moment. Its position would stay
        on the map as the flying drone's, a ban on take-off would stay after the update is over."""
        self._drone_told = True
        self._available, self._reason = False, DISH_ELSEWHERE
        self._position, self._position_at, self._location_at = {}, -1e9, -1e9
        self._safety = StarlinkUpdateGate(self._clock).observe(False, None)
        self.changed.emit()

    def _back_here(self):
        """This station flies the drone again: its dish is asked at once. A ban from before holds while the dish is silent
        (it may still be restarting), its first answer is judged afresh."""
        self._no_dish_at = -1e9
        if self._safety_device != self._device_id():
            self._gate = StarlinkUpdateGate(self._clock)
        self._ban_kept = True
        before, self._safety = self._safety, self._gate.observe(False, None)
        self._note_safety(before, self._safety)

    def _run(self, work):
        generation = self._generation

        def on_time():
            # A thread the PC had no memory for may start much later: after «Вийти» or on another camera its question to
            # the old one ends as «no answer», and frees its place for the next.
            self._late.stale = generation != self._generation
            work()

        if self._run_async:
            thread_start.start(threading.Thread(target=on_time, name="starlink-dish", daemon=True))
        else:
            work()

    def _with_session(self, host, action):
        """Keep one SSH session to the camera between reads; reopen it after a failure.

        The lock is never held while connecting (up to 10 s over a weak link): setActive(False) on the
        interface thread takes it to close the session and must not wait for a login."""
        if getattr(self._late, "stale", False):
            raise ConnectionError("starlink session closed")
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
        self._poll_ground()
        self._poll_drone()

    def _poll_extras(self):
        host = self._host()
        if self._available and host:
            self._ask_diagnostics("drone", self._drone_ask(host))
        if self._ground_available and not self._same_dish():
            self._ask_diagnostics("ground", self._ground_ask)
        if self._menu_open:
            self._ask_clients()

    # --- the dish next to the PC ------------------------------------------------------------------------------
    def _poll_ground(self):
        if self._ground_open is None or self._ground_busy:
            return
        if not self._ground_seen and self._clock() - self._no_ground_at < NO_DISH_EVERY_S:
            return
        self._ground_busy = True

        def work():
            try:
                result = sd.status(self._ground_ask(sd.GET_STATUS, sd.DISH_GET_STATUS))
            except Exception:
                result = {"error": "Антени Starlink біля ПК не видно"}
            self._ground_status.emit(result)

        self._run(work)

    def _apply_ground(self, result):
        self._ground_busy = False
        if "error" in result:
            was = self._ground_available
            self._ground_available, self._ground_reason = False, result["error"]
            if not self._ground_seen:
                self._no_ground_at = self._clock()
            if was:
                self.changed.emit()
            return
        self._ground_seen = True
        self._ground_available, self._ground_reason, self._ground = True, "", result
        if not self._same_dish() and self._clock() - self._ground_hist_at >= HISTORY_EVERY_S:
            self._ask_ground_history()
        self._poll_extras()
        self.changed.emit()

    def _ask_ground_history(self):
        if self._ground_hist_busy:
            return
        self._ground_hist_busy, self._ground_hist_at = True, self._clock()

        def work():
            try:
                found = sd.history(self._ground_ask(sd.GET_HISTORY, sd.DISH_GET_HISTORY), self._wall())
            except Exception:
                found = None
            self._ground_hist.emit(found)

        self._run(work)

    def _apply_ground_hist(self, hist):
        self._ground_hist_busy = False
        if hist is not None:
            self._take_history("ground", hist)
            self.changed.emit()

    # --- the Starlink router's clients (M10) --------------------------------------------------------------------
    def _ask_clients(self):
        if self._router_open is None or self._clients_busy or self._clock() - self._clients_at < CLIENTS_EVERY_S:
            return
        self._clients_busy, self._clients_at = True, self._clock()

        def work():
            try:
                message = sd.call(
                    self._router_open,
                    sd.WIFI_GET_CLIENTS,
                    sd.WIFI_GET_CLIENTS,
                    timeout=GROUND_TIMEOUT_S,
                    host=sd.ROUTER_HOST,
                    port=sd.ROUTER_GRPC_WEB_PORT,
                )
                found = sd.router_clients(message)
            except Exception:
                found = None
            self._clients_found.emit(found)

        self._run(work)

    def _apply_clients(self, found):
        self._clients_busy = False
        if found is None:
            self._clients = []
        else:
            self._clients = list(found)
        self.changed.emit()

    # --- the dish on the drone ----------------------------------------------------------------------------------
    def _poll_drone(self):
        if self._busy:
            return
        if self._told(self.flyer_unknown, self._device_id()):
            return
        was, self._elsewhere = self._elsewhere, self._flown_there(self._device_id())
        if self._elsewhere:
            self._elsewhere_for = self._device_id()
            if not was or self._available:
                self._gone_there()
            return
        if was:
            self._back_here()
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
                if getattr(self._late, "stale", False):
                    result["stale"] = True  # nobody asked the dish: says nothing about it
            self._status.emit(result)

        self._run(work)

    def _fast(self) -> bool:
        try:
            return bool(self.fast_location())
        except Exception:
            return False

    def _ask_location(self, host):
        fast = self._fast()
        if self._position:
            wait = LOCATION_FAST_S if fast else LOCATION_EVERY_S
        else:
            wait = LOCATION_FAST_RETRY_S if fast else LOCATION_RETRY_S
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

    def _allow_location(self, host, status):
        """The drone's dish says «location on the local network: off» → allowed once by the station itself (owner:
        maximum automation; it is the drone's position without GPS). Checked by the dish's next status."""
        local = (status.get("config") or {}).get("locationLocal") if isinstance(status.get("config"), dict) else None
        if local is True:
            if self._location_access in ("enabling", "refused"):
                self._location_access = "enabled"
            return
        device_id = self._device_id()
        if local is not False or not device_id or self._same_dish():
            return  # one dish for the PC and the drone: it is not only the drone's, its settings stay the pilot's
        if device_id in self._location_tried:
            if self._location_access == "enabling" and self._clock() - self._location_asked_at > 2 * POLL_MS / 1000:
                self._location_access = "refused"
            return
        self._location_tried.add(device_id)
        self._location_access, self._location_asked_at = "enabling", self._clock()
        self._location_at = -1e9  # ask the position again right after

        def work():
            try:
                self._with_session(
                    host,
                    lambda s: sd.exchange(s.open_tcp, sd.set_config_request(location_local=True), sd.SET_CONFIG_ANSWER),
                )
            except Exception:
                pass  # refused or no answer: the next status tells (still off → «refused»)

        self._run(work)

    @Slot()
    def refreshSkyMap(self):
        """Ask for the sky map now (the Starlink panel opened)."""
        self._sky_at = -1e9
        host = self._host()
        if host and self._available:
            self._ask_sky_map(host)

    @staticmethod
    def _seen_cells(sky):
        return sum(1 for v in (sky or {}).get("snr", ()) if v >= 0)

    def skyMapReset(self):
        """The dish accepted «reset the sky map»: drop the cached map at once, then read it again (a few times)."""
        self._sky_before = self._seen_cells(self._sky_map)
        self._sky_map = {}
        self._sky_reset_at, self._sky_fresh = self._clock(), False
        self._sky_reset = {"state": "waiting", "text": "Мапу неба скинуто. Антена заповнює мапу заново…"}
        self._sky_at = -1e9
        self.changed.emit()
        host = self._host()
        if host and self._available:
            self._ask_sky_map(host)

    def _refilling(self):
        return self._sky_reset_at is not None and self._clock() - self._sky_reset_at < SKY_REFILL_FOR_S

    def _end_sky_refill(self):
        """The reads after a reset are over: say what they showed."""
        if self._sky_reset_at is None or self._refilling():
            return
        self._sky_reset_at = None
        if self._sky_fresh:
            self._sky_reset = {}
        elif self._sky_reset.get("state") == "waiting":
            stale = self._sky_reset.get("seenOld")
            self._sky_reset = {
                "state": "stale" if stale else "failed",
                "text": "Антена ще віддає стару мапу: скидання не підтвердилось. Спробуйте ще раз або на землі перезапустіть антену."
                if stale
                else "Не вдалося перечитати мапу неба з антени після скидання. Спробуйте ще раз.",
            }
        self.changed.emit()

    def _ask_sky_map(self, host):
        self._end_sky_refill()
        every = SKY_REFILL_EVERY_S if self._refilling() else SKY_MAP_EVERY_S
        if self._sky_busy or self._clock() - self._sky_at < every:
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
        if found is None:
            return
        if self._refilling() and not self._sky_fresh:
            if (
                self._sky_before >= SKY_STALE_MIN_CELLS
                and self._seen_cells(found) >= SKY_STALE_SHARE * self._sky_before
            ):
                self._sky_reset = {**self._sky_reset, "seenOld": True}  # still the old map: not drawn
                return
            self._sky_fresh = True
        if found != self._sky_map:
            self._sky_map = dict(found)
            self.changed.emit()

    def _apply_location(self, found):
        self._location_busy = False
        if self._elsewhere:
            return  # asked before another station took the drone
        if found is KEEP:
            # One failed ask keeps the last position ≤ POSITION_HOLD_S (it flickered the GPS line green ↔ amber);
            # a dish that says it gives none clears it at once.
            hold = FAST_HOLD_S if self._fast() else POSITION_HOLD_S
            if not self._position or self._clock() - self._position_at <= hold:
                return
            found = None
        elif found:
            self._position_at = self._clock()
        if (found or {}) != self._position:
            self._position = dict(found or {})
            self.changed.emit()

    def _apply(self, result):
        self._busy = False
        if result.get("stale"):
            return  # asked for the flight left: the next poll asks for this one
        self._drone_told = True
        if "error" in result:
            self._available, self._reason = False, result["error"]
            if not self._dish_seen and self._host():
                self._no_dish_at = self._clock()
        else:
            self._dish_seen = True
            if self._ban_kept:
                self._ban_kept, self._gate = False, StarlinkUpdateGate(self._clock)
            self._available, self._reason, self._data = True, "", result
            self._learn_mount()
            self._count_traffic()
            host = self._host()
            if host:
                self._allow_location(host, result)
                self._ask_location(host)
                self._ask_sky_map(host)
                self._ask_history(host)
                self._ask_diagnostics("drone", self._drone_ask(host))
        before = self._safety
        self._safety = self._gate.observe(self._available, self._data)
        if self._safety.get('blocked'):
            self._safety_device = self._device_id()
        self._note_safety(before, self._safety)
        self.changed.emit()

    def _note_safety(self, before, after):
        """An event when the ban begins, changes its reason or lifts (the progress alone is not an event)."""
        old, new = (before or {}).get('reason') or '', (after or {}).get('reason') or ''
        if old == new:
            return
        armed = self._armed()
        if new:
            text = safety_message(after, armed)
        else:
            text = 'Starlink: оновлення завершено, заборону арму знято'
        self.safetyChanged.emit(
            {
                'reason': new,
                'was': old,
                'text': text,
                'progress': int((after or {}).get('progress') or 0),
                'armed': armed,
            }
        )

    @Slot(int)
    def explainOutage(self, seconds):
        """Right after the link is back: ask the dish what happened during the last ``seconds``."""
        host = self._host()
        if seconds <= 0 or (not host and not self._ground_available):
            return
        self._last_cause = ""  # an older outage's cause must not be read as this one's

        ground = self._ground_open is not None and self._ground_available and not self._same_dish()

        def work():
            cause = ""
            try:
                if host:
                    message = self._with_session(
                        host, lambda s: sd.call(s.open_tcp, sd.GET_HISTORY, sd.DISH_GET_HISTORY)
                    )
                    hist = sd.history(message, self._wall())
                    if sd.recent_events(hist, seconds + 2) or not ground:
                        cause = sd.outage_cause(hist, seconds + 2)
                    if ground and cause.startswith("Starlink: "):
                        cause = f"{SIDE_TEXT['drone']}: " + cause[len("Starlink: ") :]
            except Exception:
                cause = ""
            if ground and not cause.startswith((SIDE_TEXT["drone"], "перешкода")):
                # The drone's dish lost nothing (or did not answer): the dish next to the PC may have (proposal 5).
                try:
                    hist = sd.history(self._ground_ask(sd.GET_HISTORY, sd.DISH_GET_HISTORY), self._wall())
                    found = sd.recent_events(hist, seconds + 2)
                    if found:
                        cause = f"{SIDE_TEXT['ground']}: " + max(found, key=lambda e: e["seconds"])["text"]
                except Exception:
                    pass
            self._cause.emit(cause)

        self._run(work)

    def _apply_cause(self, cause):
        self._last_cause = cause
        self.changed.emit()
