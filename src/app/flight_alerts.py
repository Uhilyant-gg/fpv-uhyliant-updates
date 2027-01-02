"""In-flight alerts from fresh telemetry against operator-configured thresholds.

Only fresh, known values can raise an alert; stale or missing values never do
(lost telemetry is its own alert). A threshold of 0 disables that alert.

Any flight controller (audit 2.1.48, U6 and U7): the battery alert takes the cell count from the controller, else the
one the pilot typed, else the controller's own pack threshold (ArduPilot's BATT_LOW_VOLT), else the count the voltage
itself shows (CellGuess: said so in the alert and in the settings, where the pilot can type the real one). «Далеко від
дому» takes the controller's distance, else the one from the point the drone was armed at (HomeWatch). What a drone
gives no data for is said next to its switch (unavailable), never offered as if it worked.

Owner, 2.0.43 tests: every warning the simulation's scenarios show is a real station
warning too, and each one has its own «показувати» switch in the OSD preset (the
switches live with the thresholds, so each drone keeps its own).

Owner 2026-12-10 («Попередження» card, 4 points): the battery warning is the voltage per cell only (no «% заряду»);
«Мало місця для запису» is said once at «Почати політ», never on the OSD; «Слабкий радіолінк» and «GPS втрачено» have
no switch: they show only when they apply (the controller reports LQ; the drone had GPS and Starlink does not give the
position — gps_source.quiet).
"""

from __future__ import annotations

import math
from collections import deque
from typing import Any, Mapping
import camera_temp

MAX_CELLS = 16  # only a sanity limit (14S packs fly); nothing is sized by it
FULL_CELL_V = 4.35  # no cell is over this (LiHV full): the fewest cells a pack voltage can be
EMPTY_CELL_V = 3.0  # no flying pack is under this a cell
CELLS_FORGET_S = 15.0  # no voltage for this long = the drone was off: maybe another battery
# name -> (default, minimum, maximum, integer)
THRESHOLD_SPEC = {
    "linkQualityMin": (50, 0, 100, True),
    "cellVoltageMin": (3.5, 0.0, 4.2, False),
    "cellCount": (0, 0, MAX_CELLS, True),
    "homeDistanceMax": (2000, 0, 50000, True),
}
# The «показувати» switches: (switch name, label in the OSD preset). 1 = shown, 0 = hidden.
SWITCHES = (
    ("showCellVoltage", "Низька напруга на банку"),
    ("showTelemetry", "Дані польотника втрачені або застарілі"),
    ("showFarFromHome", "Далеко від дому"),
    ("showFailsafe", "Фейлсейв дрона і повернення додому"),
    ("showDisarmed", "Мотори вимкнено в польоті"),
    ("showCameraHot", "Камера перегрівається"),
    ("showLink", "Зв’язок і відео (жовті попередження)"),
)
for _name, _label in SWITCHES:
    THRESHOLD_SPEC[_name] = (1, 0, 1, True)
# Which switch hides which alert.
SWITCH_FOR = {
    "cell-voltage-low": "showCellVoltage",
    "telemetry-lost": "showTelemetry",
    "telemetry-stale": "showTelemetry",
    "far-from-home": "showFarFromHome",
    "failsafe": "showFailsafe",
    "return-home": "showFailsafe",
    "disarmed": "showDisarmed",
    "disarmed-air": "showDisarmed",
    "camera-hot": "showCameraHot",
}
FAILSAFE_MODES = {"FAILSAFE", "!FS!", "FS"}
# The pilot switches these on himself as well: said as what happens, never as a failsafe.
# The one list with the OSD's «ДОДОМУ» (OsdOverlay.modeWords; test_flight_modes.py keeps the two the same).
RETURN_MODES = {
    *("RTL", "SMART_RTL", "SMARTRTL", "AUTO_RTL", "QRTL"),  # ArduPilot: copter, plane, rover, VTOL
    *("RTH", "WRTH"),  # INAV; WRTH = the return at the end of a mission
    *("GPS RESCUE", "GPS_RESCUE", "RESC"),  # Betaflight
    *("RTGS", "RETURN"),  # PX4
}
EMPTY_PCT = 10  # this little left in flight is red («Обладнання»'s own rule too)
CAMERA_WARM_C = camera_temp.WARM_C  # owner, 2026-12-06: amber from 80 °C
CAMERA_HOT_C = camera_temp.HOT_C  # red from 90 °C
CAMERA_EASE_C = camera_temp.EASE_C  # the camera eases its video from 87 °C (owner 2026-12-16)
DEFAULT_THRESHOLDS = {name: spec[0] for name, spec in THRESHOLD_SPEC.items()}
# The thresholds the flight controller itself knows (owner 2026-12-10: «пороги з польотника»): taken from it unless
# the pilot typed his own (station.Station keeps which ones, per OSD preset).
FC_THRESHOLDS = ("cellVoltageMin", "cellCount")


def fc_thresholds(telemetry: Mapping[str, Any] | None) -> dict[str, int | float]:
    """The warning thresholds already set in the flight controller, from what its telemetry carries.

    MSP (Betaflight, INAV): MSP_BATTERY_STATE's cell count, MSP_BATTERY_CONFIG's warning voltage per cell
    (``fcWarnCellVoltage``). MAVLink (ArduPilot): BATT_LOW_VOLT (the pack, ``fcLowVolt``) over the cell count — only
    when that parameter went by. Values outside the station's own limits are left out.
    """
    if not isinstance(telemetry, Mapping):
        return {}
    found: dict[str, int | float] = {}

    def take(name, value):
        try:
            found[name] = validate_threshold(name, value)
        except ValueError:
            pass

    cells = _number(telemetry.get("cellCount"))
    cells = int(cells) if cells is not None and cells == int(cells) and 0 < cells <= MAX_CELLS else 0
    if cells:
        take("cellCount", cells)
    warn = _number(telemetry.get("fcWarnCellVoltage"))
    low = _number(telemetry.get("fcLowVolt"))
    if warn is not None and 2.5 <= warn <= 4.2:
        take("cellVoltageMin", round(warn, 2))
    elif low is not None and low > 0 and cells:
        per_cell = round(low / cells, 2)
        if 2.5 <= per_cell <= 4.2:
            take("cellVoltageMin", per_cell)
    return found


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    value = float(value)
    return value if math.isfinite(value) else None


def validate_threshold(name: str, value: Any) -> int | float:
    """Return the normalized value or raise ValueError("alert-threshold-invalid")."""
    if name not in THRESHOLD_SPEC:
        raise ValueError("alert-threshold-invalid")
    _, low, high, integer = THRESHOLD_SPEC[name]
    number = _number(value)
    if number is None or not low <= number <= high:
        raise ValueError("alert-threshold-invalid")
    if integer:
        if number != int(number):
            raise ValueError("alert-threshold-invalid")
        return int(number)
    return round(number, 2)


def validate_thresholds(values: Any) -> dict[str, int | float]:
    """Merge stored values over defaults; any invalid entry falls back to its default."""
    result = dict(DEFAULT_THRESHOLDS)
    if isinstance(values, Mapping):
        for name in THRESHOLD_SPEC:
            if name in values:
                try:
                    result[name] = validate_threshold(name, values[name])
                except ValueError:
                    pass
    return result


def _fresh(telemetry: Mapping[str, Any], field: str) -> float | None:
    if (telemetry.get("freshness") or {}).get(field) is False:
        return None
    return _number(telemetry.get(field))


def _km(metres: float) -> str:
    return f"{metres / 1000:.1f} км".replace(".", ",") if metres >= 1000 else f"{metres:.0f} м"


def evaluate_alerts(
    telemetry: Mapping[str, Any] | None,
    thresholds: Mapping[str, Any] | None,
    session: Mapping[str, Any] | None = None,
    station: Mapping[str, Any] | None = None,
) -> list[dict[str, str]]:
    """Return active alerts, most severe first: {"code", "level", "text"}.

    session: what this flight has seen (gpsSeen: a 3D fix was there; gpsQuiet: gps_source says the GPS is no
    problem — no GPS on this drone, the pilot said so, or Starlink gives the position; armedSeen: the drone was armed in this flight; disarmedRecently: the motors
    were switched off after being armed, within the last seconds: "air" = in the air for sure, disarmedAtM the height;
    True = where is not known). station: cameraTempC, cameraHeatLevel (the camera's
    agent eased the video for the heat: 1 or 2). Alerts switched off by the operator are left out.
    """
    limits = validate_thresholds(thresholds)
    alerts = _station_alerts(station or {}) + _telemetry_alerts(telemetry, limits, session or {})
    alerts = [a for a in alerts if limits.get(SWITCH_FOR.get(a["code"], ""), 1)]
    order = {"critical": 0, "warning": 1}
    return sorted(alerts, key=lambda a: order.get(a["level"], 2))


def _station_alerts(station: Mapping[str, Any]) -> list[dict[str, str]]:
    alerts: list[dict[str, str]] = []
    temp = _number(station.get("cameraTempC"))
    heat = _number(station.get("cameraHeatLevel")) or 0
    # One rule with «Обладнання»: red from HOT_C (or the agent's second step of easing), however it is known.
    hot = heat >= 2 or (temp is not None and temp >= CAMERA_HOT_C)
    # Once told it stays until the camera is really cooler: at 79–80 °C it was noted again and again (O38).
    warm = CAMERA_WARM_C - (camera_temp.HEAT_BACK_C if station.get("cameraWasHot") else 0)
    if heat >= 1 or (temp is not None and temp >= warm):
        degrees = f": {temp:.0f} °C" if temp is not None else ""
        # The agent eases the video itself (audit №9). Never stopped: the picture stays.
        eased = " · відео полегшено" if heat >= 1 else ""
        alerts.append(
            {
                "code": "camera-hot",
                "level": "critical" if hot else "warning",
                "text": f"Камера {'перегрівається' if hot else 'гаряча'}{degrees}{eased}",
            }
        )
    return alerts


def _telemetry_alerts(telemetry, limits, session) -> list[dict[str, str]]:
    if not isinstance(telemetry, Mapping):
        return []
    if telemetry.get("connected") is False:
        return [{"code": "telemetry-lost", "level": "critical", "text": "Дані польотника втрачено"}]
    if telemetry.get("connected") is not True:
        return []

    alerts: list[dict[str, str]] = []
    if telemetry.get("health") == "stale":
        alerts.append({"code": "telemetry-stale", "level": "critical", "text": "Дані польотника не оновлюються"})

    mode = str(telemetry.get("flightMode") or "").strip().upper()
    if mode in FAILSAFE_MODES:
        alerts.append({"code": "failsafe", "level": "critical", "text": f"Фейлсейв дрона ({mode})"})
    elif mode in RETURN_MODES:
        alerts.append({"code": "return-home", "level": "critical", "text": "Дрон повертається додому"})

    quality = _fresh(telemetry, "linkQuality")  # only CRSF reports it: with control over IP there is none
    if limits["linkQualityMin"] and quality is not None and quality < limits["linkQualityMin"]:
        alerts.append(
            {"code": "link-quality-low", "level": "critical", "text": f"Слабкий радіолінк: LQ {quality:.0f}%"}
        )

    alerts.extend(_battery_alert(telemetry, limits, session))

    fix = _fresh(telemetry, "gpsFix")
    if session.get("gpsSeen") and not session.get("gpsQuiet") and fix is not None and fix < 3:
        alerts.append({"code": "gps-lost", "level": "warning", "text": "GPS втрачено: немає позиції на мапі"})

    distance = _fresh(telemetry, "homeDistance")
    if distance is None:  # MSP, CRSF: no distance from the controller, the station's own from the arming point
        distance = _number(session.get("homeDistanceM"))
    if limits["homeDistanceMax"] and distance is not None and distance > limits["homeDistanceMax"]:
        alerts.append({"code": "far-from-home", "level": "warning", "text": f"Далеко від дому: {_km(distance)}"})

    if session.get("disarmedRecently") == "air":
        height = _number(session.get("disarmedAtM"))
        text = "Мотори вимкнено у повітрі" + (f" · висота {height:.0f} м" if height is not None else "")
        alerts.append({"code": "disarmed-air", "level": "critical", "text": text})
    elif session.get("disarmedRecently"):
        alerts.append({"code": "disarmed", "level": "warning", "text": "Мотори вимкнено"})
    return alerts


def _volts(value: float) -> str:
    return f"{value:.1f} В".replace(".", ",")


def battery_cell_volts(battery: Mapping, cells) -> float | None:
    """Volts a cell of a battery that is not the first one. ``cells``: the first one's, when its own are not told; a figure
    no flying pack has means that it is another pack (a 3S beside a 6S) or nothing at all (an unused monitor). The most
    it ever showed (voltageMost) tells it: an emptied pack of the same size sinks under that figure too."""
    volts, own, cells = _number(battery.get("batteryVoltage")), _number(battery.get("cellCount")), _number(cells)
    if volts is None or volts <= 0 or not (own or cells or 0) > 0:
        return None
    cell = volts / (own or cells)
    return cell if own or _most(battery, volts) / cells >= EMPTY_CELL_V else None


def _most(battery: Mapping, volts: float) -> float:
    return max(volts, _number(battery.get("voltageMost")) or 0.0)


def _battery_alert(telemetry, limits, session) -> list[dict[str, str]]:
    """The emptiest battery's: a drone may fly on two."""
    found = [_one_battery_alert(telemetry, limits, session)]
    for other in telemetry.get("otherBatteries") or ():
        battery = {**telemetry, "batteryVoltage": None, **other, "freshness": {}}
        found.append(_one_battery_alert(battery, limits, session, None if other.get("cellCount") else EMPTY_CELL_V))
    found = [f for f in found if f]
    return [min(found, key=lambda f: f[0])[1]] if found else []


def _one_battery_alert(telemetry, limits, session, cell_least=None):
    """((rule, how low), alert) or None. ``cell_least``: its cells are not its own count, fewer volts a cell, at the
    most it ever showed, mean that they are not its (battery_cell_volts)."""
    voltage = _fresh(telemetry, "batteryVoltage")
    left = _fresh(telemetry, "batteryRemaining")
    # 0 is what a controller with no capacity set sends: not «empty».
    if telemetry.get("armed") is True and left is not None and 0 < left < EMPTY_PCT:
        return (0, left), {"code": "cell-voltage-low", "level": "critical", "text": f"Батарея розряджена: {left:.0f}%"}
    if not limits["cellVoltageMin"] or voltage is None or voltage <= 0:
        return None
    # An uncharged battery is told on the ground only before the first arm (owner 2026-12-23).
    if telemetry.get("armed") is False and session.get("armedSeen"):
        return None
    # On the ground (disarmed) only amber (owner 2026-12-21); in flight it stays critical.
    level = "warning" if telemetry.get("armed") is False else "critical"
    most = _most(telemetry, voltage) if cell_least else voltage
    cells = int(_number(telemetry.get("cellCount")) or 0) or limits["cellCount"]  # the controller's own count first
    guessed = ""
    if not 0 < cells <= MAX_CELLS:
        pack = _number(telemetry.get("fcLowVolt"))
        if pack is not None and pack > 0:  # the controller's own threshold for the whole pack: no cells needed
            if voltage >= pack or (cell_least and most / pack * limits["cellVoltageMin"] < cell_least):
                return None
            text = f"Низька напруга: {_volts(voltage)} (поріг польотника {_volts(pack)})"
            return (1, voltage / pack), {"code": "cell-voltage-low", "level": level, "text": text}
        cells = int(_number(session.get("cellsGuess")) or 0)
        guessed = f" ({cells}S за напругою)"
    if not 0 < cells <= MAX_CELLS or voltage / cells >= limits["cellVoltageMin"]:
        return None
    if cell_least and most / cells < cell_least:
        return None
    text = f"Низька напруга: {voltage / cells:.2f}".replace(".", ",") + f" В на банку{guessed}"
    return (1, voltage / cells), {"code": "cell-voltage-low", "level": level, "text": text}


def cells_from_voltage(volts) -> int:
    """The fewest cells this pack voltage can be (a cell is never over 4.35 V): right for a charged pack of any size,
    LiPo or LiHV. A pack plugged in half empty reads one cell short, which is why CellGuess keeps the most it saw and
    the settings show the count for the pilot to correct."""
    volts = _number(volts)
    return math.ceil(round(volts / FULL_CELL_V, 3)) if volts is not None and volts > 0 else 0


class CellGuess:
    """The cell count of a battery whose controller gives none: the most the voltage ever showed for this battery
    (a pack that sags is not a smaller, full one: audit 2.1.37; a landed, empty one neither). Started over when
    another battery may be in: no voltage for a while (the drone was off), or under 3 V a cell."""

    def __init__(self):
        self.cells = 0
        self._fed_at = None

    def reset(self):
        self.cells, self._fed_at = 0, None

    def feed(self, volts, now: float) -> int:
        volts = _number(volts)
        if volts is None or volts <= 0:
            return self.cells
        if self._fed_at is not None and now - self._fed_at > CELLS_FORGET_S:
            self.cells = 0
        self._fed_at = now
        seen = cells_from_voltage(volts)
        if self.cells and volts / self.cells < EMPTY_CELL_V:
            self.cells = 0  # no flying pack is that low: a smaller battery was put in
        self.cells = max(self.cells, seen)
        return self.cells


def distance_m(a, b) -> float:
    lat1, lon1, lat2, lon2 = map(math.radians, (*a, *b))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 6371000.0 * 2 * math.atan2(math.sqrt(h), math.sqrt(max(0.0, 1.0 - h)))


class HomeWatch:
    """How far the drone is from where it was armed, for a controller that gives a position and no distance
    (Betaflight / INAV over MSP, CRSF). None while it is not armed, has no 3D fix, or the position is stale."""

    def __init__(self):
        self._home = None

    def reset(self):
        self._home = None

    def feed(self, telemetry: Mapping[str, Any]) -> float | None:
        if telemetry.get("armed") is not True:
            if telemetry.get("armed") is False:
                self._home = None
            return None
        fix, lat, lon = (_fresh(telemetry, k) for k in ("gpsFix", "latitude", "longitude"))
        if fix is None or fix < 3 or lat is None or lon is None or not (lat or lon):
            return None
        if self._home is None:
            self._home = (lat, lon)
        return round(distance_m(self._home, (lat, lon)), 1)


def unavailable(telemetry: Mapping[str, Any] | None, seen: Mapping[str, Any] | None) -> dict[str, str]:
    """{switch name: why this drone cannot raise that alert}, for the settings: only while the controller's data come
    and it has never given what the alert needs (``seen``: modeSeen, positionSeen, voltageSeen since the station sees
    this drone). Nothing is said before the controller is heard: unknown is not «cannot»."""
    if not isinstance(telemetry, Mapping) or telemetry.get("connected") is not True:
        return {}
    seen = seen or {}
    notes = {}
    if not (seen.get("modeSeen") or str(telemetry.get("flightMode") or "").strip()):
        notes["showFailsafe"] = "цей польотник не передає станції режим польоту: про фейлсейв дрона вона не дізнається"
    position = _number(telemetry.get("homeDistance")) is not None or _number(telemetry.get("latitude")) is not None
    if not (seen.get("positionSeen") or position):
        notes["showFarFromHome"] = "позиції дрона ще немає (GPS без фіксу або його немає): відстань не рахується"
    if not (seen.get("voltageSeen") or (_number(telemetry.get("batteryVoltage")) or 0) > 0):
        notes["showCellVoltage"] = "польотник не передає напругу батареї"
    return notes


class DisarmWatch:
    """Where the drone was when its motors stopped: "air" / "ground" / "" (cannot tell), for any flight controller.

    Bench 2.1.45, bug 3: a drone with no height (the key was there, its value None) was «у повітрі» at every disarm. In
    the air is claimed only from the last seconds it was armed: the height over the take-off point (MAVLink, MSP with a
    barometer or GPS; else the plain altitude against the one it was armed at), and it did not stand still there (a
    landing on a hill or a roof). Data that stopped before the disarm prove nothing."""

    GROUND_M = 2.0  # up to this: a landing
    AIR_M = 5.0  # over this and not standing still: in the air; between them only when it moves
    MOVES_MS = 2.0
    RECENT_S = 3.0  # the last armed reading is at most this old at the disarm
    REST_S = 2.0  # stood still this long: attitude within REST_DEG, height within REST_M (a hovering drone never does)
    REST_DEG = 0.3
    REST_M = 0.3

    def __init__(self):
        self.reset()

    def reset(self):
        self._start = None  # the plain altitude at arming
        self._alive = False  # … and a plain altitude other than 0 was seen (0 for ever = no sensor behind it)
        self._seen: deque = deque()  # (t, height, roll, pitch, speed) while armed

    def note_armed(self, t: float, telemetry: Mapping[str, Any]):
        plain = _fresh(telemetry, "altitude")
        if plain is not None:
            self._alive = self._alive or plain != 0
            if self._start is None:
                self._start = plain
        height = _fresh(telemetry, "relativeAltitude")
        if height is None and "relativeAltitude" not in (telemetry.get("freshness") or {}):
            height = plain - self._start if plain is not None and self._alive else None
        self._seen.append((t, height, *(_fresh(telemetry, k) for k in ("roll", "pitch", "groundSpeed"))))
        while t - self._seen[0][0] > self.REST_S + 2:
            self._seen.popleft()

    def _rests(self, now: float) -> bool:
        last = [s for s in self._seen if now - s[0] <= self.REST_S + 1]
        if len(last) < 3 or last[-1][0] - last[0][0] < self.REST_S / 2:
            return False
        for column, limit in ((1, self.REST_M), (2, self.REST_DEG), (3, self.REST_DEG)):
            values = [s[column] for s in last if s[column] is not None]
            if len(values) < 3 or max(values) - min(values) > limit:
                return False
        return True

    def disarmed(self, t: float) -> tuple[str, float | None]:
        """(where, the height over the take-off point or None)."""
        if not self._seen or t - self._seen[-1][0] > self.RECENT_S:
            return "", None
        _, height, _, _, speed = self._seen[-1]
        if height is None:
            return "", None
        if height <= self.GROUND_M:
            return "ground", height
        if height > self.AIR_M:
            return ("" if self._rests(t) else "air"), height
        return ("air" if speed is not None and speed >= self.MOVES_MS else ""), height
