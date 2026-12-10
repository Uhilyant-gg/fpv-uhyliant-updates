"""The OSD compass tape: the drone's heading, and home and the pilot's map points at their bearing from it.

QML draws the tape (OsdOverlay, «compass») from the heading it already has, 60 times a second; this module
gives it the marks — each one's bearing from the drone (degrees from north, clockwise) and distance — 4 times a
second, from the drone's GPS position (telemetry_fields) and the map's points (map_marks.MapMarksRuntime).
Without a heading or a GPS position the tape greys and says why (reason).
"""

from __future__ import annotations

import math

from PySide6.QtCore import Property, QObject, QTimer, Signal

EARTH_RADIUS_M = 6_371_008.8
REFRESH_MS = 250
MAX_POINTS = 12  # the nearest map points; more would crowd the tape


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


def compass_marks(tel: dict, points) -> tuple[list[dict], str]:
    """(marks, reason): home and the map's points as {name, kind: home|point, bearing, distance, distanceText};
    reason = why the tape is grey («» = it is not)."""
    tel = tel or {}
    if tel.get("connected") is not True:
        return [], "немає даних з польотника"
    fresh = tel.get("freshness") or {}
    if fresh.get("heading") is False or _num(tel.get("heading")) is None:
        return [], "немає напрямку з польотника"
    here = _position(tel)
    marks = []
    if here is not None:
        home = (_num(tel.get("homeLatitude")), _num(tel.get("homeLongitude")))
        if None not in home and home != (0.0, 0.0):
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
        return marks, "немає GPS — мітки мапи не показані"
    home = [m for m in marks if m["kind"] == "home"]
    near = sorted((m for m in marks if m["kind"] == "point"), key=lambda m: m["distance"])[:MAX_POINTS]
    return home + near, ""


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
        self._marks: list[dict] = []
        self._reason = "немає даних з польотника"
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

    def refresh(self):
        telemetry = dict(getattr(self._telemetry, "telemetry", {}) or {})
        points = list(getattr(self._map_marks, "marks", []) or []) if self._map_marks is not None else []
        marks, reason = compass_marks(telemetry, points)
        if marks != self._marks or reason != self._reason:
            self._marks, self._reason = marks, reason
            self.changed.emit()
