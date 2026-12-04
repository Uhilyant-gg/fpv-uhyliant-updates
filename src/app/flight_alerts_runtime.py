"""Qt bridge: active in-flight alerts from live telemetry and the station thresholds."""

from __future__ import annotations

import time

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot

from flight_alerts import SWITCHES, evaluate_alerts

DISARM_SHOWN_S = 15  # «Мотори вимкнено» stays this long after the motors stop in the air
DISARM_MIN_ALT_M = 2.0  # below this (or on the ground) a disarm is a landing, not a warning


class FlightAlertsRuntime(QObject):
    changed = Signal()

    def __init__(self, telemetry, station, clock=time.monotonic):
        super().__init__()
        self._telemetry = telemetry
        self._station = station
        self._clock = clock
        self._dvr = None
        self._camera = None
        self._gps_seen = False
        self._armed = None
        self._disarmed_at = None
        # «Мотори вимкнено» goes away by itself: one look a second is enough.
        self._expiry = QTimer(self)
        self._expiry.setInterval(1000)
        self._expiry.timeout.connect(self.refresh)
        self._alerts: list[dict[str, str]] = []
        # "Telemetry lost" only after it was there: a drone without a flight-controller link
        # is not an emergency, and a red banner for it would hide the real ones.
        self._seen_connected = False
        telemetry.changed.connect(self.refresh)
        station.changed.connect(self.refresh)
        self.refresh()

    def attach(self, dvr=None, camera=None):
        """The recording disk and the camera's health, for «Мало місця» and «Камера перегріта»."""
        for source in (dvr, camera):
            if source is not None:
                source.changed.connect(self.refresh)
        self._dvr, self._camera = dvr or self._dvr, camera or self._camera
        self.refresh()

    def _station_state(self):
        state = {}
        if self._dvr is not None:
            state["lowSpace"] = bool(self._dvr.lowSpace)
            state["freeSpaceText"] = self._dvr.freeSpaceText
        if self._camera is not None:
            state["cameraTempC"] = ((self._camera.features or {}).get("health") or {}).get("tempC")
        return state

    def _follow_session(self, telemetry):
        if telemetry.get("connected") is not True:
            return
        fresh = (telemetry.get("freshness") or {}).get("gpsFix") is not False
        if fresh and isinstance(telemetry.get("gpsFix"), (int, float)) and telemetry["gpsFix"] >= 3:
            self._gps_seen = True
        armed = telemetry.get("armed")
        if self._armed is True and armed is False:
            altitude = telemetry.get("relativeAltitude", telemetry.get("altitude"))
            if not isinstance(altitude, (int, float)) or altitude > DISARM_MIN_ALT_M:
                self._disarmed_at = self._clock()
        if armed is True:
            self._disarmed_at = None
        if isinstance(armed, bool):
            self._armed = armed

    def refresh(self):
        telemetry = self._telemetry.telemetry or {}
        if telemetry.get("connected") is True and not self._seen_connected:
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
        session = {"gpsSeen": self._gps_seen, "disarmedRecently": recent}
        alerts = evaluate_alerts(telemetry, self._station.alertThresholds, session, self._station_state())
        if not self._seen_connected:
            alerts = [a for a in alerts if a["code"] != "telemetry-lost"]
        if alerts != self._alerts:
            self._alerts = alerts
            self.changed.emit()

    @Slot()
    def resetSession(self):
        """A new flight: telemetry has to show up again before its loss is an alert."""
        self._seen_connected = False
        self._gps_seen = False
        self._armed = None
        self._disarmed_at = None
        self.changed.emit()
        self.refresh()

    @Property("QVariantList", constant=True)
    def switches(self):
        """The «показувати» switches of the OSD preset: [{key, label}]."""
        return [{"key": key, "label": label} for key, label in SWITCHES]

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
