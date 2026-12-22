"""Qt bridge: active in-flight alerts from live telemetry and the station thresholds."""

from __future__ import annotations

import time

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot

import camera_journal
from flight_alerts import SWITCHES, DisarmWatch, evaluate_alerts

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
        self._disarmed_at = None
        self._disarm_watch = DisarmWatch()
        self._disarmed_where = ("", None)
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
        return state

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
            self._disarmed_at = None
            self._disarm_watch.note_armed(self._clock(), telemetry)
        elif armed is False:
            self._disarm_watch.reset()
        if isinstance(armed, bool):
            self._armed = armed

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
            "gpsSeen": self._gps_seen,
            "gpsQuiet": quiet,
            "disarmedRecently": (where or True) if recent else False,
            "disarmedAtM": height,
        }
        alerts = evaluate_alerts(telemetry, self._station.alertThresholds, session, self._station_state())
        if not self._seen_connected or self._camera_restarting():
            # The station's own camera reboot: the FC's data come through the camera and are back with it (bench
            # 2.1.36 row 16: a critical «Телеметрію втрачено» for the reboot the pilot asked for).
            alerts = [a for a in alerts if a["code"] not in ("telemetry-lost", "telemetry-stale")]
        if alerts != self._alerts:
            self._alerts = alerts
            self.changed.emit()

    @Slot()
    def resetSession(self):
        """A new flight: telemetry has to show up again before its loss is an alert."""
        self._ended = False
        self._seen_connected = False
        self._gps_seen = False
        self._armed = None
        self._disarmed_at = None
        self._disarm_watch.reset()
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
