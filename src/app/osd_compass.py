"""The OSD compass tape: the drone's heading, and home and the pilot's map points at their bearing from it.

QML draws the tape (OsdOverlay, «compass») from the heading it already has, 60 times a second; this module
gives it the marks — each one's bearing from the drone (degrees from north, clockwise) and distance — 4 times a
second, from the drone's GPS position (telemetry_fields) and the map's points (map_marks.MapMarksRuntime).
Without a heading the tape greys and says why (reason). The heading is the controller's only when it is real (a
compass or GPS); else the drone's Starlink dish heading less its mount angle («курс: Starlink»); else none
(compass_heading).

Without a GPS fix the drone's own Starlink dish gives the position (gps_source.fallback; never the dish next to the
PC): the marks, home and the OSD «ДОДОМУ» then come from it and the tape says «позиція: Starlink» (note). A GPS fix
always wins. The take-off point without GPS is flight_track's first Starlink point (home_fallback).
"""

from __future__ import annotations

import math

from PySide6.QtCore import Property, QObject, QTimer, Signal

EARTH_RADIUS_M = 6_371_008.8
REFRESH_MS = 250
MAX_MARKS = 5  # home, the landing spot and the nearest map points: more would crowd the tape (owner 2026-12-15)


def bearing_deg(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """The initial great-circle bearing from point 1 to point 2: 0 = north, 90 = east, in [0, 360)."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dl = math.radians(lon2 - lon1)
    x = math.sin(dl) * math.cos(p2)
    y = math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dl)
    return math.degrees(math.atan2(x, y)) % 360.0


def distance_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """The great-circle (haversine) distance in metres."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * EARTH_RADIUS_M * math.asin(min(1.0, math.sqrt(a)))


def relative_deg(bearing: float, heading: float) -> float:
    """Where a bearing lies from the nose: -180 (behind, left) … 0 (ahead) … +180 (right)."""
    return (bearing - heading + 180.0) % 360.0 - 180.0


def distance_text(metres: float) -> str:
    """«850 м», «1,2 км», «12 км»."""
    m = max(0.0, float(metres))
    if m < 1000:
        return f"{m:.0f} м"
    if m < 10_000:
        return f"{m / 1000:.1f} км".replace(".", ",")
    return f"{m / 1000:.0f} км"


def _num(value):
    if value is None or isinstance(value, bool):
        return None
    try:
        n = float(value)
    except (TypeError, ValueError):
        return None
    return n if math.isfinite(n) else None


def _position(tel: dict):
    fresh = tel.get("freshness") or {}
    if fresh.get("latitude") is False or fresh.get("longitude") is False:
        return None
    fix = _num(tel.get("gpsFix"))
    if fix is not None and fix < 2:
        return None
    lat, lon = _num(tel.get("latitude")), _num(tel.get("longitude"))
    if lat is None or lon is None or (lat == 0 and lon == 0) or not -90 <= lat <= 90 or not -180 <= lon <= 180:
        return None
    return lat, lon


NO_POSITION = "немає позиції"
STARLINK_NOTE = "позиція: Starlink"
NO_HEADING = "немає напрямку"
STARLINK_HEADING_NOTE = "курс: Starlink"


def fc_heading(tel: dict, trusted: int = -1, gps_ok: bool = True) -> float | None:
    """The flight controller's heading when it shows where the nose points; else None.

    Without a compass (magnetometer) and without GPS a Betaflight drone's «heading» is only the gyro turned from
    where it was switched on: it starts at 0 and drifts (owner 2026-12-15: «азимут компасу не відповідає азимуту
    старлінка»). So it counts only with a compass, once the station saw it agree with the GPS direction of travel
    (trusted = 1, starlink_mount.HeadingCheck), or (gps_ok) with a GPS fix — the controller then steers its heading by
    the direction of travel; never once it disagreed (trusted = 0; -1 = not known yet).
    """
    tel = tel or {}
    if tel.get("connected") is not True or (tel.get("freshness") or {}).get("heading") is False:
        return None
    heading = _num(tel.get("heading"))
    if heading is None or trusted == 0:
        return None
    fix = _num(tel.get("gpsFix"))
    if trusted == 1 or tel.get("magPresent") is True or (gps_ok and fix is not None and fix >= 2):
        return heading % 360.0
    return None


def compass_heading(tel: dict, dish_heading=None, trusted: int = -1) -> tuple[float | None, str]:
    """(heading, source) for everything that turns with the drone (the compass tape, the map's arrow, the arrow home):

    1. the controller's heading with a compass or proven by the GPS direction of travel («fc»);
    2. the drone's Starlink dish heading less its mount angle (starlink_mount.drone_heading_from_dish, «starlink»;
       -1 or None = not known) — before an unproven controller heading with only GPS, which is the gyro until the
       drone flies;
    3. the controller's heading with a GPS fix («fc»);
    4. (None, «»): «немає напрямку» instead of a wrong scale."""
    heading = fc_heading(tel, trusted, gps_ok=False)
    if heading is not None:
        return heading, "fc"
    dish = _num(dish_heading)
    if dish is not None and dish >= 0:  # the dish speaks for itself, also while the controller is silent
        return dish % 360.0, "starlink"
    heading = fc_heading(tel, trusted)
    return (heading, "fc") if heading is not None else (None, "")


def _pair(value):
    """(lat, lon) from a tuple or a {lat, lon} map; None when it is not a real point."""
    if isinstance(value, dict):
        value = (value.get("lat"), value.get("lon"))
    try:
        lat, lon = (_num(v) for v in value)
    except (TypeError, ValueError):
        return None
    if lat is None or lon is None or (lat == 0 and lon == 0) or not -90 <= lat <= 90 or not -180 <= lon <= 180:
        return None
    return lat, lon


def drone_position(tel: dict, spare=None):
    """((lat, lon), source): the controller's GPS fix first («gps»), else the drone's Starlink dish («starlink»),
    else (None, «»)."""
    here = _position(tel or {})
    if here is not None:
        return here, "gps"
    here = _pair(spare)
    return (here, "starlink") if here is not None else (None, "")


def compass_marks(tel: dict, points, spare=None, spare_home=None, heading_known=None) -> tuple[list[dict], str]:
    """(marks, reason): home and the map's points as {name, kind: home|point, bearing, distance, distanceText};
    reason = why the marks are missing («» = they are shown). spare = the drone's position without a GPS fix (its
    Starlink dish), spare_home = the take-off point without GPS; both (lat, lon) or None. heading_known = whether the
    tape has a real heading (compass_heading); None = the controller's own heading decides."""
    tel = tel or {}
    if tel.get("connected") is not True:
        return [], "немає даних з польотника"
    fresh = tel.get("freshness") or {}
    if heading_known is None:
        heading_known = fresh.get("heading") is not False and _num(tel.get("heading")) is not None
    if not heading_known:
        return [], NO_HEADING
    here, source = drone_position(tel, spare)
    marks = []
    if here is not None:
        home = (_num(tel.get("homeLatitude")), _num(tel.get("homeLongitude")))
        if None in home or home == (0.0, 0.0):
            home = _pair(spare_home) if source == "starlink" else None
        if home is not None:
            marks.append(_mark("Дім", "home", bearing_deg(*here, *home), distance_m(*here, *home)))
        for point in points or []:
            lat, lon = _num(point.get("lat")), _num(point.get("lon"))
            if lat is None or lon is None:
                continue
            marks.append(
                _mark(
                    str(point.get("name") or "")[:8], "point", bearing_deg(*here, lat, lon), distance_m(*here, lat, lon)
                )
            )
    if not any(m["kind"] == "home" for m in marks):
        # MSP/CRSF give home only as a distance and a direction from the drone.
        dist, bearing = _num(tel.get("homeDistance")), _num(tel.get("homeBearing"))
        if (
            dist is not None
            and bearing is not None
            and fresh.get("homeDistance") is not False
            and fresh.get("homeBearing") is not False
        ):
            marks.insert(0, _mark("Дім", "home", bearing % 360.0, dist))
    if here is None:
        return marks, NO_POSITION
    home = [m for m in marks if m["kind"] == "home"]
    near = sorted((m for m in marks if m["kind"] == "point"), key=lambda m: m["distance"])
    return home + near[: MAX_MARKS - len(home)], ""


def landing_mark(prediction) -> dict | None:
    """The landing zone's predicted spot (landing_zone.prediction: bearing and distance from the drone) as a mark, while
    the pilot has it on and it is known; None otherwise."""
    p = prediction or {}
    if p.get("enabled") is not True or p.get("available") is not True:
        return None
    bearing, distance = _num(p.get("bearing")), _num(p.get("distance"))
    if bearing is None or distance is None:
        return None
    return _mark("Посадка", "landing", bearing % 360.0, distance)


def compass_wind(tel: dict, forecast=None) -> dict:
    """{fromDeg, speedMs, source: fc|forecast, text} — where the wind blows FROM: the controller's own estimate
    (ArduPilot WIND) first, else the station's forecast for the drone's position (wind.WindRuntime, Open-Meteo);
    {} when neither."""
    tel = tel or {}
    fresh = tel.get("freshness") or {}
    if tel.get("connected") is True and fresh.get("windFromDeg") is not False and fresh.get("windSpeed") is not False:
        direction, speed = _num(tel.get("windFromDeg")), _num(tel.get("windSpeed"))
        if direction is not None and speed is not None:
            return _wind(direction, speed, "fc")
    f = forecast or {}
    direction, speed = _num(f.get("fromDeg")), _num(f.get("speedMs"))
    if direction is not None and speed is not None:
        return _wind(direction, speed, "forecast")
    return {}


def _wind(direction, speed, source):
    text = f"вітер {max(0.0, speed):.0f} м/с" + (" · прогноз" if source == "forecast" else "")
    return {
        "fromDeg": round(direction % 360.0, 1),
        "speedMs": round(max(0.0, speed), 1),
        "source": source,
        "text": text,
    }


def _mark(name, kind, bearing, distance):
    return {
        "name": name,
        "kind": kind,
        "bearing": round(bearing, 2),
        "distance": round(distance, 1),
        "distanceText": distance_text(distance),
    }


class OsdCompassRuntime(QObject):
    """QML's «osdCompass»: marks + reason, 4 times a second, only on a real change."""

    changed = Signal()

    def __init__(self, telemetry, map_marks=None, parent=None):
        super().__init__(parent)
        self._telemetry = telemetry
        self._map_marks = map_marks
        # () -> (lat, lon) or None: the drone's position without a GPS fix (gps_source.fallback: its Starlink dish).
        self.fallback = lambda: None
        # () -> (lat, lon) or None: the take-off point without GPS (flight_track's first Starlink point).
        self.home_fallback = lambda: None
        self.wind_forecast = lambda: {}  # () -> wind.WindRuntime.wind {fromDeg, speedMs, …} or {}
        self.landing = lambda: {}  # () -> landing_zone.LandingZoneRuntime.prediction
        # () -> the drone's heading from its Starlink dish less the mount angle (StarlinkRuntime.droneHeading), -1 none.
        self.dish_heading = lambda: -1.0
        # () -> 1/0/-1: the controller's heading agrees with the GPS direction of travel (FlightTrack.fcHeadingTrusted).
        self.fc_trusted = lambda: -1
        self._heading: float | None = None
        self._heading_source = ""
        self._wind: dict = {}
        self._marks: list[dict] = []
        self._reason = "немає даних з польотника"
        self._source = ""
        self._timer = QTimer(self)
        self._timer.setInterval(REFRESH_MS)
        self._timer.timeout.connect(self.refresh)
        self._timer.start()

    @Property("QVariantList", notify=changed)
    def marks(self):
        return [dict(m) for m in self._marks]

    @Property(str, notify=changed)
    def reason(self):
        return self._reason

    @Property("QVariantMap", notify=changed)
    def wind(self):
        """Where the wind blows FROM on the tape: {fromDeg, speedMs, source: fc|forecast, text}; {} when not known."""
        return dict(self._wind)

    @Property(str, notify=changed)
    def source(self):
        """Where the drone's position comes from: «gps», «starlink» or «» (none)."""
        return self._source

    @Property(float, notify=changed)
    def heading(self):
        """The tape's heading (compass_heading), degrees clockwise from north; -1 when there is none."""
        return -1.0 if self._heading is None else round(self._heading, 1)

    @Property(str, notify=changed)
    def headingSource(self):
        """Where the tape's heading comes from: «fc» (the controller: QML follows its own fast value), «starlink» (the
        drone's dish less its mount angle) or «» (none: «немає напрямку»)."""
        return self._heading_source

    @Property(str, notify=changed)
    def note(self):
        """The tape's small note: «курс: Starlink», «позиція: Starlink» (both joined; not a warning), «немає позиції»,
        or «»."""
        parts = []
        if self._heading_source == "starlink":
            parts.append(STARLINK_HEADING_NOTE)
        if self._source == "starlink":
            parts.append(STARLINK_NOTE)
        elif self._reason == NO_POSITION:
            parts.append(NO_POSITION)
        return " · ".join(parts)

    @Property("QVariantMap", notify=changed)
    def home(self):
        """Home from the drone as {distance, bearing} (the OSD «ДОДОМУ» without the controller's GPS); else {}."""
        for mark in self._marks:
            if mark["kind"] == "home":
                return {"distance": mark["distance"], "bearing": mark["bearing"]}
        return {}

    @staticmethod
    def _spare(getter):
        try:
            return getter()
        except Exception:
            return None

    def refresh(self):
        telemetry = dict(getattr(self._telemetry, "telemetry", {}) or {})
        points = list(getattr(self._map_marks, "marks", []) or []) if self._map_marks is not None else []
        spare = self._spare(self.fallback)
        trusted = self._spare(self.fc_trusted)
        heading, heading_source = compass_heading(
            telemetry, self._spare(self.dish_heading), trusted if trusted in (0, 1) else -1
        )
        marks, reason = compass_marks(
            telemetry, points, spare, self._spare(self.home_fallback), heading_known=heading is not None
        )
        landing = landing_mark(self._spare(self.landing)) if telemetry.get("connected") is True else None
        if landing is not None:
            home = [m for m in marks if m["kind"] == "home"]
            marks = home + [landing] + [m for m in marks if m["kind"] != "home"][: MAX_MARKS - len(home) - 1]
        source = drone_position(telemetry, spare)[1] if telemetry.get("connected") is True else ""
        wind = compass_wind(telemetry, self._spare(self.wind_forecast)) if telemetry.get("connected") is True else {}
        shown = None if heading is None else round(heading, 1)
        if (marks, reason, source, wind, shown, heading_source) != (
            self._marks,
            self._reason,
            self._source,
            self._wind,
            None if self._heading is None else round(self._heading, 1),
            self._heading_source,
        ):
            self._marks, self._reason, self._source, self._wind = marks, reason, source, wind
            self._heading, self._heading_source = heading, heading_source
            self.changed.emit()
