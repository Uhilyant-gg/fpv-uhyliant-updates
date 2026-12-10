"""The drone's way on the map for the whole time on the flight screen, kept by the station.

Owner decisions (2026-12-02): the trail (the orange line) always reaches the drone's arrow, is kept
for the whole flight (old points thinned), and does not disappear when the map window is closed,
reopened or moved to another window. When the GPS position stops coming (the link, the telemetry or the
GPS lost), the map keeps the last known position: the arrow turns grey with the seconds since. All of it
is cleared only when the pilot leaves the flight screen (disconnects or leaves the simulation).
"""

from __future__ import annotations

import math
import time

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot

from starlink_mount import HeadingCheck

STEP_M = 2.0  # a new trail point once the drone has moved this far
KEEP = 4000  # points; beyond it the older half is thinned to every other point
STALE_S = 2.0  # no fresh position for this long: the last known one, greyed


def _distance_m(a, b):
    lat = math.radians((a[0] + b[0]) / 2)
    dy = (a[0] - b[0]) * 111320.0
    dx = (a[1] - b[1]) * 111320.0 * math.cos(lat)
    return math.hypot(dx, dy)


def _position(tel):
    """The drone's position from telemetry when it is fresh, else None."""
    if not tel or tel.get('connected') is not True:
        return None
    lat, lon = tel.get('latitude'), tel.get('longitude')
    fresh = tel.get('freshness') or {}
    if lat is None or lon is None or fresh.get('latitude') is False or fresh.get('longitude') is False:
        return None
    try:
        lat, lon = float(lat), float(lon)
    except (TypeError, ValueError):
        return None
    if not (math.isfinite(lat) and math.isfinite(lon)) or (lat == 0 and lon == 0):
        return None
    return lat, lon


class FlightTrackRuntime(QObject):
    changed = Signal()  # the position, heading, home: twice a second
    # The trail itself: only when a point is added, the trail thinned or cleared. The map adds just the
    # new points (pointsFrom) and redraws the whole line only when `revision` changes: redrawing
    # thousands of points on every telemetry sample froze the station (2.0.34).
    trailChanged = Signal()

    def __init__(self, router, interval_ms=500, clock=time.monotonic, parent=None):
        super().__init__(parent)
        self._router = router
        self._clock = clock
        self._points = []
        self._revision = 0  # grows when the old points change (thinned, cleared), not when one is added
        self._last = None  # (lat, lon)
        self._heading = 0.0
        self._seen_at = None
        self._home = None
        # () -> (lat, lon) or None: the position without the flight controller's GPS (gps_source.fallback: Starlink).
        # Its first point is the take-off point when the controller gives no home.
        self.fallback = lambda: None
        self._home_from_fallback = False
        self._active = False
        self._heading_check = HeadingCheck()
        self._timer = QTimer(self)
        self._timer.setInterval(interval_ms)
        self._timer.timeout.connect(self.sample)

    @Slot(bool)
    def setActive(self, on):
        """On the flight screen: record; leaving it: forget everything."""
        on = bool(on)
        if on == self._active:
            return
        self._active = on
        if on:
            self._timer.start()
            self.sample()
        else:
            self._timer.stop()
            self.clear()

    @Slot()
    def clear(self):
        self._points, self._last, self._seen_at, self._home = [], None, None, None
        self._home_from_fallback = False
        self._heading_check.reset()
        self._revision += 1
        self.changed.emit()
        self.trailChanged.emit()

    @Slot()
    def sample(self):
        tel = self._router.telemetry or {}
        pos = _position(tel)
        self._heading_check.observe(tel)
        home_lat, home_lon = tel.get('homeLatitude'), tel.get('homeLongitude')
        if home_lat is not None and home_lon is not None:
            try:
                self._home = (float(home_lat), float(home_lon))
                self._home_from_fallback = False
            except (TypeError, ValueError):
                pass
        if pos is None:
            try:
                pos = self.fallback()
            except Exception:
                pos = None
            if pos is not None and self._home is None:
                self._home, self._home_from_fallback = pos, True
        if pos is not None:
            self._last = pos
            self._seen_at = self._clock()
            heading = tel.get('heading')
            if heading is not None:
                try:
                    self._heading = float(heading) % 360
                except (TypeError, ValueError):
                    pass
            if not self._points or _distance_m(self._points[-1], pos) > STEP_M:
                self._points.append(pos)
                if len(self._points) > KEEP:
                    half = len(self._points) // 2
                    self._points = self._points[:half:2] + self._points[half:]
                    self._revision += 1
                self.trailChanged.emit()
        self.changed.emit()

    @Property('QVariantList', notify=trailChanged)
    def points(self):
        return self.pointsFrom(0)

    @Slot(int, result='QVariantList')
    def pointsFrom(self, start):
        """The trail's points from this index on (the map asks only for the ones it has not drawn)."""
        return [{'lat': p[0], 'lon': p[1]} for p in self._points[max(0, int(start)) :]]

    @Property(int, notify=trailChanged)
    def count(self):
        return len(self._points)

    @Property(int, notify=trailChanged)
    def revision(self):
        return self._revision

    @Property(bool, notify=changed)
    def hasPosition(self):
        return self._last is not None

    @Property(float, notify=changed)
    def latitude(self):
        return self._last[0] if self._last else 0.0

    @Property(float, notify=changed)
    def longitude(self):
        return self._last[1] if self._last else 0.0

    @Property(float, notify=changed)
    def heading(self):
        return self._heading

    @Property(bool, notify=changed)
    def live(self):
        return self._seen_at is not None and self._clock() - self._seen_at < STALE_S

    @Property(int, notify=changed)
    def lostSeconds(self):
        """Seconds since the last fresh position (0 while it comes)."""
        if self._seen_at is None:
            return 0
        gone = self._clock() - self._seen_at
        return int(gone) if gone >= STALE_S else 0

    @Property(int, notify=changed)
    def fcHeadingTrusted(self):
        """1: the flight controller's heading matches the GPS direction of travel; 0: it does not (no
        compass?); -1: not known yet. The map arrow takes the flight controller's heading only on 1."""
        trusted = self._heading_check.trusted
        return -1 if trusted is None else int(trusted)

    @Property(bool, notify=changed)
    def hasHome(self):
        return self._home is not None

    @Property(float, notify=changed)
    def homeLatitude(self):
        return self._home[0] if self._home else 0.0

    @Property(float, notify=changed)
    def homeLongitude(self):
        return self._home[1] if self._home else 0.0
