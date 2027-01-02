"""Qt bridge: active in-flight alerts from live telemetry and the station thresholds."""

from __future__ import annotations

import time

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot

import camera_journal
from flight_alerts import SWITCHES, CellGuess, DisarmWatch, HomeWatch, evaluate_alerts, unavailable

RESTARTED_SHOWN_S = 30  # «Камера перезапустилась сама» after it is back
RESTARTED = "Камера перезапустилась сама"
POWER_BACK = "Камера ввімкнулась знову: у неї зникало живлення"  # the battery was changed, or a bad contact
HOLD_S = (
    5  # a battery warning stays this long after it clears (no blinking at the threshold); it appears as fast as ever
)
DISARM_SHOWN_S = 15  # «Мотори вимкнено» stays this long after the motors stop in the air


class FlightAlertsRuntime(QObject):
    changed = Signal()

    def __init__(self, telemetry, station, clock=time.monotonic):
        super().__init__()
        self._telemetry = telemetry
        self._station = station
        self._clock = clock
        self._camera = None
        self._gps = None  # gps_source.GpsSource: «GPS втрачено» only for a drone that has GPS and no Starlink position
        self._gps_seen = False
        # The controller reported a radio link quality (CRSF LQ) since the station started: only then the LQ
        # threshold row in «Налаштування OSD» and its warning (owner 2026-12-10; none with control over IP).
        self._lq_seen = False
        self._armed = None
        self._armed_seen = False
        self._disarmed_at = None
        self._battery = None  # (alert, shown until): the battery warning just seen
        self._restarted_at = None  # the camera restarted by itself
        self._restarted_text = RESTARTED
        self._hot = False  # «Камера гаряча» is on
        self._disarm_watch = DisarmWatch()
        self._disarmed_where = ("", None)
        # Any controller (audit 2.1.48): the cells the voltage shows, the distance from the arming point, and what
        # this drone has ever given (flight mode, position, voltage) for «цей дрон цього не передає» in the settings.
        self._cell_guess = CellGuess()
        self._home_watch = HomeWatch()
        self._home_m = None
        self._given: dict[str, bool] = {}
        self._cells: dict = {"count": 0, "source": ""}
        self._notes: dict[str, str] = {}
        # «Мотори вимкнено» goes away by itself: one look a second is enough.
        self._expiry = QTimer(self)
        self._expiry.setInterval(1000)
        self._expiry.timeout.connect(self.refresh)
        self._alerts: list[dict[str, str]] = []
        # "Telemetry lost" only after it was there: a drone without a flight-controller link
        # is not an emergency, and a red banner for it would hide the real ones.
        self._seen_connected = False
        self._ended = False  # between flights (endSession … resetSession): no «lost» at all
        # () -> seconds since the station began restarting a camera, None when it does not (camera_journal).
        self.station_restart = camera_journal.station_restart
        telemetry.changed.connect(self.refresh)
        station.changed.connect(self.refresh)
        self.refresh()

    def attach(self, camera=None, gps=None):
        """The camera's health («Камера перегріта») and where the drone's position comes from (gps_source)."""
        for source in (camera, gps):
            if source is not None:
                source.changed.connect(self.refresh)
        self._camera, self._gps = camera or self._camera, gps or self._gps
        self.refresh()

    def _station_state(self):
        state = {}
        if self._camera is not None:
            health = (self._camera.features or {}).get("health") or {}
            state["cameraTempC"] = health.get("tempC")
            state["cameraHeatLevel"] = health.get("heatLevel")
            state["cameraWasHot"] = self._hot
        return state

    def _follow_drone(self, telemetry):
        """Cells, home and «what this drone gives» from the data as they come; True when the settings must redraw."""
        connected = telemetry.get("connected") is True
        self._home_m = self._home_watch.feed(telemetry) if connected else None
        if connected:
            volts = telemetry.get("batteryVoltage")
            fresh = (telemetry.get("freshness") or {}).get("batteryVoltage") is not False
            self._cell_guess.feed(volts if fresh else None, self._clock())
            number = lambda name: isinstance(telemetry.get(name), (int, float))  # noqa: E731
            for key, has in (
                ("modeSeen", bool(str(telemetry.get("flightMode") or "").strip())),
                ("positionSeen", number("homeDistance") or number("latitude")),
                ("voltageSeen", number("batteryVoltage") and telemetry["batteryVoltage"] > 0),
            ):
                self._given[key] = self._given.get(key, False) or bool(has)
        limits = self._station.alertThresholds
        typed = int(limits.get("cellCount") or 0)
        from_fc = telemetry.get("cellCount") if connected else None
        if isinstance(from_fc, (int, float)) and not isinstance(from_fc, bool) and from_fc > 0:
            cells = {"count": int(from_fc), "source": "fc"}
        elif typed:
            source = (getattr(self._station, "alertSources", None) or {}).get("cellCount", "manual")
            cells = {"count": typed, "source": "fc" if source == "fc" else "manual"}
        elif connected and isinstance(telemetry.get("fcLowVolt"), (int, float)) and telemetry["fcLowVolt"] > 0:
            cells = {"count": 0, "source": "pack"}
        else:
            cells = {"count": self._cell_guess.cells, "source": "guess" if self._cell_guess.cells else ""}
        notes = unavailable(telemetry, self._given)
        changed = cells != self._cells or notes != self._notes
        self._cells, self._notes = cells, notes
        return changed

    def _follow_session(self, telemetry):
        if telemetry.get("connected") is not True:
            return
        quality = telemetry.get("linkQuality")
        if not self._lq_seen and isinstance(quality, (int, float)) and not isinstance(quality, bool):
            self._lq_seen = True
            self.changed.emit()
        fresh = (telemetry.get("freshness") or {}).get("gpsFix") is not False
        if fresh and isinstance(telemetry.get("gpsFix"), (int, float)) and telemetry["gpsFix"] >= 3:
            self._gps_seen = True
        armed = telemetry.get("armed")
        if self._armed is True and armed is False:
            self._disarmed_where = self._disarm_watch.disarmed(self._clock())
            if self._disarmed_where[0] != "ground":  # a landing is no warning
                self._disarmed_at = self._clock()
        if armed is True:
            self._armed_seen = True
            self._disarmed_at = None
            self._disarm_watch.note_armed(self._clock(), telemetry)
        elif armed is False:
            self._disarm_watch.reset()
        if isinstance(armed, bool):
            self._armed = armed

    def _held(self, alerts, telemetry):
        """The battery warning kept HOLD_S after it cleared (the voltage goes to and fro around the threshold)."""
        now = self._clock()
        current = next((a for a in alerts if a["code"] == "cell-voltage-low"), None)
        if current is not None:
            self._battery = (current, now + HOLD_S)
        elif self._battery is not None:
            if telemetry.get("connected") is True and telemetry.get("armed") is not False and now < self._battery[1]:
                alerts = alerts + [self._battery[0]]
                if not self._expiry.isActive():
                    self._expiry.start()
            else:
                self._battery = None
        return alerts

    def _restarted_note(self):
        if self._restarted_at is None:
            return []
        if self._clock() - self._restarted_at >= RESTARTED_SHOWN_S:
            self._restarted_at = None
            return []
        if not self._expiry.isActive():
            self._expiry.start()
        return [{"code": "camera-restarted", "level": "warning", "text": self._restarted_text}]

    @Slot(str, "QVariantMap")
    def cameraEvent(self, kind, info):
        """camera_blackbox: the camera answers again. A restart nobody here asked for is told (the camera's own guard's
        too); the station's reboot and an update are not."""
        info = dict(info or {})
        if kind != "back" or not info.get("restarted") or (info.get("expected") and info.get("reason") != "guard"):
            return
        self._restarted_at = self._clock()
        self._restarted_text = POWER_BACK if info.get("reason") == "power-on" else RESTARTED
        self._expiry.start()
        self.refresh()

    def _camera_restarting(self) -> bool:
        try:
            return self.station_restart() is not None
        except Exception:  # noqa: BLE001 - alerts never stop on a journal question
            return False

    def refresh(self):
        telemetry = self._telemetry.telemetry or {}
        if telemetry.get("connected") is True and not self._seen_connected and not self._ended:
            self._seen_connected = True
            self.changed.emit()
        self._follow_session(telemetry)
        redraw = self._follow_drone(telemetry)
        recent = self._disarmed_at is not None and self._clock() - self._disarmed_at < DISARM_SHOWN_S
        if self._disarmed_at is not None and not recent:
            self._disarmed_at = None
        if recent and not self._expiry.isActive():
            self._expiry.start()
        elif not recent:
            self._expiry.stop()
        quiet = bool(getattr(self._gps, "quiet", False)) if self._gps is not None else False
        where, height = self._disarmed_where
        session = {
            "armedSeen": self._armed_seen,
            "gpsSeen": self._gps_seen,
            "gpsQuiet": quiet,
            "disarmedRecently": (where or True) if recent else False,
            "disarmedAtM": height,
            "cellsGuess": self._cell_guess.cells,
            "homeDistanceM": self._home_m,
        }
        alerts = evaluate_alerts(telemetry, self._station.alertThresholds, session, self._station_state())
        self._hot = any(a["code"] == "camera-hot" for a in alerts)
        alerts = self._held(alerts, telemetry) + self._restarted_note()
        if not self._seen_connected or self._camera_restarting():
            # The station's own camera reboot: the FC's data come through the camera and are back with it (bench
            # 2.1.36 row 16: a critical «Телеметрію втрачено» for the reboot the pilot asked for).
            alerts = [a for a in alerts if a["code"] not in ("telemetry-lost", "telemetry-stale")]
        if alerts != self._alerts or redraw:
            self._alerts = alerts
            self.changed.emit()

    @Slot()
    def resetSession(self):
        """A new flight: telemetry has to show up again before its loss is an alert."""
        self._ended = False
        self._seen_connected = False
        self._gps_seen = False
        self._armed = None
        self._armed_seen = False
        self._disarmed_at = None
        self._disarm_watch.reset()
        self._battery = None  # the last flight's battery warning and camera restart are not this one's
        self._restarted_at = None
        self._hot = False
        self.changed.emit()
        self.refresh()

    @Slot()
    def endSession(self):
        """The flight ended: the flight controller's link stops on the ground (fc_link follows the flight screen), so its
        «lost» is no alert there (bench 2026-12-11: «Телеметрію втрачено» stayed on after a flight and was the first
        thing the next flight's black box wrote, at t=0, every start)."""
        self.resetSession()
        self._ended = True
        self._seen_connected = False
        self.refresh()

    @Property("QVariantList", constant=True)
    def switches(self):
        """The «показувати» switches of the OSD preset: [{key, label}]."""
        return [{"key": key, "label": label} for key, label in SWITCHES]

    @Property("QVariantMap", notify=changed)
    def cells(self):
        """The battery's cells for the voltage warning: {count, source}: "fc" (the controller says), "manual" (typed),
        "guess" (seen from the voltage: the pilot can type the real one), "pack" (count 0: the controller has its own
        threshold for the whole pack), "" (no voltage yet)."""
        return dict(self._cells)

    @Property("QVariantMap", notify=changed)
    def notes(self):
        """{switch key: why this drone cannot raise that warning}: said next to the switch, empty when it can."""
        return dict(self._notes)

    @Property(bool, notify=changed)
    def linkQualitySeen(self):
        """The flight controller reports a radio link quality (LQ): the LQ threshold applies."""
        return self._lq_seen

    @Property("QVariantList", notify=changed)
    def alerts(self):
        return [dict(alert) for alert in self._alerts]

    @Property(bool, notify=changed)
    def telemetrySeen(self):
        """Flight-controller data has come in this flight (before that, none is not a problem)."""
        return self._seen_connected

    @Property(bool, notify=changed)
    def active(self):
        return bool(self._alerts)

    @Property(str, notify=changed)
    def level(self):
        return self._alerts[0]["level"] if self._alerts else ""

    @Property(str, notify=changed)
    def text(self):
        return " · ".join(alert["text"] for alert in self._alerts)
