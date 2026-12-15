"""How the Starlink dish is turned on the drone relative to its nose (owner, 2026-12-02).

The dish may be mounted at an angle to the drone's nose. The angle turns the dish's sky map so the
drone's nose is up, and gives the drone's heading from the dish when the flight controller gives none.

The station finds the angle by itself: while the drone flies level and fast enough (≥ 5 m/s, roll and
pitch within 25°), it compares the azimuth the dish reports with the drone's direction of travel from
GPS speed (the flight controller's heading only without GPS speed): the drone may have no compass, and
then the dish's azimuth less this angle is what turns the arrow on the map. When enough of these agree, the angle is
kept for that camera. A pilot may type the angle instead; a typed angle wins until cleared.
"""

from __future__ import annotations

import math
from pathlib import Path
from json_store import read_json, write_json_atomic

MIN_SPEED_MPS = 5.0
MAX_TILT_DEG = 25.0  # a multirotor leans forward to fly; more than this is a turn or a dive
MIN_SAMPLES = 40  # about two minutes of level flight at one dish reading every 3 s
MIN_AGREEMENT = 0.97  # the samples must point the same way (mean resultant length)


def drone_heading(tel: dict) -> float | None:
    """The drone's heading for learning the angle, from fresh telemetry.

    The direction of travel from GPS speed first: a drone without a compass (the owner's case, 2026-12-02)
    may still report a "heading" that is not where its nose points. The flight controller's heading only
    when there is no GPS speed.
    """
    if not tel or tel.get('connected') is not True:
        return None
    north, east = tel.get('velocityNorth'), tel.get('velocityEast')
    try:
        north, east = float(north), float(east)
        if math.isfinite(north) and math.isfinite(east):
            if math.hypot(north, east) >= MIN_SPEED_MPS:
                return math.degrees(math.atan2(east, north)) % 360
            return None  # GPS says too slow: the direction of travel is not clear
    except (TypeError, ValueError):
        pass
    fresh = tel.get('freshness') or {}
    heading = tel.get('heading')
    if heading is not None and fresh.get('heading') is not False:
        try:
            value = float(heading)
            if math.isfinite(value):
                return value % 360
        except (TypeError, ValueError):
            pass
    return None


def level_and_fast(tel: dict, dish_tilt: tuple | None = None) -> bool:
    """Fast enough and not leaning much: the flight controller's roll and pitch, else the dish's own
    (``dish_tilt`` = (pitch, roll), for a drone whose flight controller gives no attitude)."""
    try:
        speed = float(tel.get('groundSpeed'))
    except (TypeError, ValueError):
        try:
            speed = math.hypot(float(tel.get('velocityNorth')), float(tel.get('velocityEast')))
        except (TypeError, ValueError):
            return False
    if not math.isfinite(speed) or speed < MIN_SPEED_MPS:
        return False
    values = [tel.get('roll'), tel.get('pitch')]
    if all(v is None for v in values) and dish_tilt:
        values = list(dish_tilt)
    for value in values:
        if value is None:
            continue  # no attitude: speed alone
        try:
            if abs(float(value)) > MAX_TILT_DEG:
                return False
        except (TypeError, ValueError):
            return False
    return True


# Where the dish's heading comes from: its attitude read one way or the other, or (older firmware) the
# azimuth it points at. The station learns the angle for each and keeps the first that agrees in flight.
SOURCES = ('yaw', 'yawAlt', 'boresight')
SOURCE_FIELDS = {'yaw': 'dishYawDeg', 'yawAlt': 'dishYawAltDeg', 'boresight': 'azimuthDeg'}


def dish_headings(status: dict) -> dict:
    """{source: degrees} the dish gives now (its attitude only while it is sure of it)."""
    out = {}
    for source in SOURCES:
        value = status.get(SOURCE_FIELDS[source])
        if value is None:
            continue
        if source != 'boresight' and status.get('attitudeConverged') is False:
            continue
        out[source] = float(value)
    return out


def preferred_source(status: dict, learned: str | None) -> str | None:
    """The learned source when the dish gives it; else its attitude, else the azimuth it points at."""
    now = dish_headings(status)
    if learned in now:
        return learned
    for source in SOURCES:
        if source in now and source != 'yawAlt':
            return source
    return None


FLAT_TILT_DEG = 10.0  # a dish this close to flat points nearly straight up: its azimuth then says nothing
STEEP_ELEVATION_DEG = 80.0


def boresight_usable(status: dict) -> bool:
    """The azimuth the dish points at is a real direction: it gives one and is not lying (nearly) flat."""
    if status.get(SOURCE_FIELDS['boresight']) is None:
        return False
    for field, limit, flat_below in (('tiltDeg', FLAT_TILT_DEG, True), ('elevationDeg', STEEP_ELEVATION_DEG, False)):
        try:
            value = float(status.get(field))
        except (TypeError, ValueError):
            continue
        if math.isfinite(value) and (value < limit if flat_below else value >= limit):
            return False
    return True


def heading_source(status: dict, saved: dict) -> str | None:
    """Which dish reading the drone's heading comes from (owner, 2026-12-15: «азимут компасу не відповідає
    азимуту старлінка»).

    A typed angle was measured against the azimuth the Starlink app shows (where the dish points), so it turns
    that reading while the dish gives a real one; an angle found in flight turns the reading it was found with.
    """
    if saved.get('manual') is not None and boresight_usable(status):
        return 'boresight'
    source = preferred_source(status, saved.get('autoSource'))
    if source == 'boresight' and not boresight_usable(status):
        return None
    return source


def drone_heading_from_dish(status: dict, saved: dict) -> float | None:
    """The drone's nose from the dish: its heading less the mount angle (both clockwise from north), [0, 360);
    None while the angle or a usable reading is missing."""
    angle = saved.get('manual') if saved.get('manual') is not None else saved.get('auto')
    source = heading_source(status, saved)
    if angle is None or source is None:
        return None
    return (dish_headings(status)[source] - angle) % 360


def gps_course(tel: dict) -> float | None:
    """The direction of travel from GPS speed alone (never the flight controller's heading); None when slow."""
    try:
        north, east = float(tel.get('velocityNorth')), float(tel.get('velocityEast'))
    except (TypeError, ValueError):
        return None
    if not (math.isfinite(north) and math.isfinite(east)) or math.hypot(north, east) < MIN_SPEED_MPS:
        return None
    return math.degrees(math.atan2(east, north)) % 360


class HeadingCheck:
    """Does the flight controller's heading show where the drone flies? (owner, 2026-12-02)

    A drone without a compass may report a heading that is not its nose. While it flies level and fast,
    the station compares that heading with the GPS direction of travel over the last readings:
    True when at least 80 % agree within 25°, False when they do not, None until there are 10.
    """

    WINDOW = 30
    NEEDED = 10
    TOLERANCE_DEG = 25.0
    AGREE_RATIO = 0.8

    def __init__(self):
        self.reset()

    def reset(self):
        self._results: list[bool] = []

    def observe(self, tel: dict):
        if not tel or tel.get('connected') is not True or not level_and_fast(tel):
            return
        course = gps_course(tel)
        heading = tel.get('heading')
        if course is None or heading is None or (tel.get('freshness') or {}).get('heading') is False:
            return
        try:
            heading = float(heading)
        except (TypeError, ValueError):
            return
        if not math.isfinite(heading):
            return
        diff = abs((heading - course + 180) % 360 - 180)
        self._results = (self._results + [diff <= self.TOLERANCE_DEG])[-self.WINDOW :]

    @property
    def trusted(self) -> bool | None:
        if len(self._results) < self.NEEDED:
            return None
        return sum(self._results) / len(self._results) >= self.AGREE_RATIO


class MountEstimator:
    """Collects (dish azimuth − drone heading) while flying level; an angle once they agree."""

    def __init__(self):
        self.reset()

    def reset(self):
        self._sin = self._cos = 0.0
        self.samples = 0

    def add(self, dish_azimuth: float, heading: float):
        offset = math.radians((dish_azimuth - heading) % 360)
        self._sin += math.sin(offset)
        self._cos += math.cos(offset)
        self.samples += 1

    @property
    def agreement(self) -> float:
        return math.hypot(self._sin, self._cos) / self.samples if self.samples else 0.0

    def angle(self) -> int | None:
        if self.samples < MIN_SAMPLES or self.agreement < MIN_AGREEMENT:
            return None
        return round(math.degrees(math.atan2(self._sin, self._cos))) % 360


class MountStore:
    """Per camera: {"manual": angle or None, "auto": angle or None, "autoSource": a SOURCES item or None}."""

    def __init__(self, path: Path | None):
        self._path = Path(path) if path else None
        self._data: dict = {}
        if self._path and self._path.exists():
            loaded = read_json(self._path)
            if isinstance(loaded, dict):
                self._data = {str(k): v for k, v in loaded.items() if isinstance(v, dict)}

    def get(self, device_id: str) -> dict:
        entry = self._data.get(device_id) or {}
        source = entry.get('autoSource')
        return {
            'manual': _angle_or_none(entry.get('manual')),
            'auto': _angle_or_none(entry.get('auto')),
            'autoSource': source if source in SOURCES else None,
        }

    def set(self, device_id: str, key: str, angle, source=None):
        entry = self.get(device_id)
        entry[key] = _angle_or_none(angle)
        if key == 'auto':
            entry['autoSource'] = source if source in SOURCES else None
        self._data[device_id] = entry
        if self._path:
            try:
                write_json_atomic(self._path, self._data, ensure_ascii=False)
            except OSError:
                pass


def _angle_or_none(value):
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return round(number) % 360 if math.isfinite(number) else None
