"""In-flight alerts from fresh telemetry against operator-configured thresholds.

Only fresh, known values can raise an alert; stale or missing values never do
(lost telemetry is its own alert). A threshold of 0 disables that alert. The
per-cell voltage alert needs the cell count from the operator or from the flight
controller: it is never guessed from the pack voltage.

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
from typing import Any, Mapping
import camera_temp

# name -> (default, minimum, maximum, integer)
THRESHOLD_SPEC = {
    "linkQualityMin": (50, 0, 100, True),
    "cellVoltageMin": (3.5, 0.0, 4.2, False),
    "cellCount": (0, 0, 12, True),
    "homeDistanceMax": (2000, 0, 50000, True),
}
# The «показувати» switches: (switch name, label in the OSD preset). 1 = shown, 0 = hidden.
SWITCHES = (
    ("showCellVoltage", "Низька напруга на банку"),
    ("showTelemetry", "Телеметрію втрачено або застаріла"),
    ("showFarFromHome", "Далеко від дому"),
    ("showFailsafe", "Failsafe: повернення додому"),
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
    "disarmed": "showDisarmed",
    "camera-hot": "showCameraHot",
}
FAILSAFE_MODES = {"RTL", "SMART_RTL", "FAILSAFE", "!FS!", "FS", "RTH", "GPS RESCUE", "GPS_RESCUE"}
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
    cells = int(cells) if cells is not None and cells == int(cells) and 0 < cells <= 12 else 0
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
    problem — no GPS on this drone, the pilot said so, or Starlink gives the position; disarmedRecently: the motors
    were switched off after being armed, within the last seconds). station: cameraTempC, cameraHeatLevel (the camera's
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
    if heat >= 1:
        # The agent eased the video itself (audit №9): what it did, in words. Never stopped: the picture stays.
        # Level 1 (from 87 °C) is «гаряча», amber; level 2 (from 100 °C) «перегріта», red.
        hot = heat >= 2
        eased = "бітрейт −50 %" if hot else "бітрейт −25 %"
        degrees = f": {temp:.0f} °C" if temp is not None else ""
        alerts.append(
            {
                "code": "camera-hot",
                "level": "critical" if hot else "warning",
                "text": (
                    f"Камера {'перегріта' if hot else 'гаряча'}{degrees}"
                    f" · відео полегшено ({eased}, ≤30 к/с){', дайте їй охолонути' if hot else ''}"
                ),
            }
        )
        return alerts
    if temp is not None and temp >= CAMERA_WARM_C:
        hot = temp >= CAMERA_HOT_C
        alerts.append(
            {
                "code": "camera-hot",
                "level": "critical" if hot else "warning",
                "text": (
                    f"Камера перегріта: {temp:.0f} °C · вона пригальмовує, дайте їй охолонути"
                    if hot
                    else f"Камера гаряча: {temp:.0f} °C · стежте, від {CAMERA_EASE_C} °C вона полегшує відео"
                ),
            }
        )
    return alerts


def _telemetry_alerts(telemetry, limits, session) -> list[dict[str, str]]:
    if not isinstance(telemetry, Mapping):
        return []
    if telemetry.get("connected") is False:
        return [{"code": "telemetry-lost", "level": "critical", "text": "Телеметрію втрачено"}]
    if telemetry.get("connected") is not True:
        return []

    alerts: list[dict[str, str]] = []
    if telemetry.get("health") == "stale":
        alerts.append({"code": "telemetry-stale", "level": "critical", "text": "Дані польотника не оновлюються"})

    mode = str(telemetry.get("flightMode") or "").strip().upper()
    if mode in FAILSAFE_MODES:
        alerts.append({"code": "failsafe", "level": "critical", "text": f"Failsafe: дрон повертається додому ({mode})"})

    quality = _fresh(telemetry, "linkQuality")  # only CRSF reports it: with control over IP there is none
    if limits["linkQualityMin"] and quality is not None and quality < limits["linkQualityMin"]:
        alerts.append(
            {"code": "link-quality-low", "level": "critical", "text": f"Слабкий радіолінк: LQ {quality:.0f}%"}
        )

    voltage = _fresh(telemetry, "batteryVoltage")
    cells = int(_number(telemetry.get("cellCount")) or 0) or limits["cellCount"]  # the controller's own count first
    if limits["cellVoltageMin"] and 0 < cells <= 12 and voltage is not None:
        per_cell = voltage / cells
        if per_cell < limits["cellVoltageMin"]:
            # On the ground (disarmed) only amber (owner 2026-12-21); in flight it stays critical.
            level = "warning" if telemetry.get("armed") is False else "critical"
            alerts.append(
                {"code": "cell-voltage-low", "level": level, "text": f"Низька напруга: {per_cell:.2f} В на банку"}
            )

    fix = _fresh(telemetry, "gpsFix")
    if session.get("gpsSeen") and not session.get("gpsQuiet") and fix is not None and fix < 3:
        alerts.append({"code": "gps-lost", "level": "warning", "text": "GPS втрачено: немає позиції на мапі"})

    distance = _fresh(telemetry, "homeDistance")
    if limits["homeDistanceMax"] and distance is not None and distance > limits["homeDistanceMax"]:
        alerts.append({"code": "far-from-home", "level": "warning", "text": f"Далеко від дому: {_km(distance)}"})

    if session.get("disarmedRecently"):
        alerts.append({"code": "disarmed", "level": "warning", "text": "Мотори вимкнено (disarm)"})
    return alerts
