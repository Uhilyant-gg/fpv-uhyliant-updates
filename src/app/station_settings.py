"""Station settings that make up a vehicle preset: OSD layout/style and alert thresholds.

Pure validation shared by the Station (Qt) object and the preset store, so a
preset file from disk or from another computer is checked the same way as a
value set from the UI.
"""

from __future__ import annotations

import math
from typing import Any, Mapping

import osd_elements
import osd_fonts
from flight_alerts import FC_THRESHOLDS, THRESHOLD_SPEC, validate_threshold

# The elements and their defaults come from one registry (osd_elements: name, group, data source, hint).
ELEMENT_NAMES = osd_elements.NAMES
# "corners" spreads the tiles over three corners, keeping bottom-right free for the flight buttons;
# the other values stack every tile in one corner.
POSITIONS = ("corners", "top-left", "top-right", "bottom-left", "bottom-right")
DEFAULT_ELEMENT_VISIBILITY = dict(osd_elements.DEFAULT_VISIBILITY)
DEFAULT_OPACITY = 0.58
DEFAULT_SCALE = 1.0
DEFAULT_POSITION = "corners"
# What the station draws over the video (owner, 2026-12-07: three choices; 2026-12-10: «Авто» first, the default):
# "auto" = the controller's own OSD over the whole picture when it sends one, else the station's tiles; then the
# controller's OSD ("fc", as in goggles; data tiles when the controller sends no OSD screen), the controller's OSD
# and the station's tiles ("both"), or only the station's tiles ("station").
SOURCES = ("auto", "fc", "both", "station")
DEFAULT_SOURCE = "auto"
# Choices taken away: a saved one becomes this ("video", the station drawing nothing, was dropped by the owner
# on 2026-12-07; the controller's own OSD is the nearest to «only what the drone shows»).
FONT_COLORS = ("auto", "white", "yellow", "green", "cyan")
# The whole look of the station's OSD (owner 2026-12-11, three concepts approved): «Класичний» = the tiles in the
# OSD font as before; «Кутки» / «HUD» / «Кільця» = icon + number, moving gauges (OsdIconStyle.qml). A station that
# already had OSD settings keeps «Класичний»; a new one starts with «Кутки».
STYLES = ("classic", "corners", "hud", "rings")
DEFAULT_STYLE = "corners"
OLD_STYLE = "classic"  # an OSD preset / settings saved before styles existed
DEFAULT_FONT_COLOR = "auto"  # owner 2026-12-09: «Авто» as the recommended OSD look
SCALE_MIN, SCALE_MAX = 0.7, 2.0

# The reticle and the horizon line: always in the centre of the picture, their look chosen by the
# pilot (owner decision). Kept in the OSD preset with the rest of the OSD.
# 2.1.14 (owner: «топові зручні варіанти»): six reticles and five horizons, each distinct (MarkPainter.qml).
RETICLE_SHAPES = ("cross", "dot", "circle", "brackets", "fpm", "ticks")
HORIZON_TYPES = ("wings", "ladder", "rollarc", "hud", "sidebars")
# Kinds taken out of the choice: a saved one becomes the nearest kept one, instead of resetting every mark
# ("skyground", the sky and ground tint, removed by the owner 2026-12-02; near-duplicates dropped in 2.1.14).
RETIRED_MARKS = {
    ("horizon", "type", "skyground"): "wings",
    ("horizon", "type", "dotted"): "wings",
    ("reticle", "shape", "tee"): "cross",
    ("reticle", "shape", "chevron"): "fpm",
    ("reticle", "shape", "diamond"): "circle",
}
# How far up the camera looks from the drone's body, degrees (only the pilot knows it): the horizon is drawn
# where the real one lies in the picture.
TILT_MAX = 60
MARK_COLORS = ("white", "green", "yellow", "text")
MARK_SIZES = ("small", "medium", "large")
MARK_THICKNESS = ("thin", "normal", "thick")
DEFAULT_MARKS = {
    "reticle": {"shape": "cross", "color": "white", "size": "medium", "thickness": "normal", "opacity": 0.9},
    "horizon": {"type": "wings", "color": "white", "size": "medium", "thickness": "normal", "opacity": 0.8, "tilt": 0},
    # What the compass strip shows (all on until the pilot switches one off); read by OsdOverlay.compassShows.
    "compassMarks": dict.fromkeys(("cardinal", "degrees", "wind", "home", "landing", "marks", "targets"), True),
}
_MARK_CHOICES = {
    "reticle": {"shape": RETICLE_SHAPES},
    "horizon": {"type": HORIZON_TYPES},
}


def default_marks() -> dict[str, dict[str, Any]]:
    return {name: dict(values) for name, values in DEFAULT_MARKS.items()}


def validate_mark(element: str, key: str, value: Any) -> Any:
    """One setting of the reticle or the horizon, or ValueError."""
    if element == "compassMarks":
        if key not in DEFAULT_MARKS[element] or not isinstance(value, bool):
            raise ValueError("station-settings-invalid")
        return value
    choices = {**_MARK_CHOICES.get(element, {}), "color": MARK_COLORS, "size": MARK_SIZES, "thickness": MARK_THICKNESS}
    if element not in DEFAULT_MARKS or key not in DEFAULT_MARKS[element]:
        raise ValueError("station-settings-invalid")
    if key == "opacity":
        return round(_number(value, 0.1, 1.0), 2)
    if key == "tilt":
        return int(round(_number(value, 0, TILT_MAX)))
    if value not in choices[key]:
        raise ValueError("station-settings-invalid")
    return value


def default_settings() -> dict[str, Any]:
    return {
        "osd": {
            "enabled": True,
            "opacity": DEFAULT_OPACITY,
            "scale": DEFAULT_SCALE,
            "position": DEFAULT_POSITION,
            "elements": {},
            "elementVisibility": dict(DEFAULT_ELEMENT_VISIBILITY),
            "source": DEFAULT_SOURCE,
            "fontColor": DEFAULT_FONT_COLOR,
            "style": DEFAULT_STYLE,
            "outline": True,
            "marks": default_marks(),
            "fcLook": dict(osd_fonts.DEFAULT_LOOK),
        },
        "alerts": {**{name: spec[0] for name, spec in THRESHOLD_SPEC.items()}, "manual": []},
    }


def _number(value: Any, low: float, high: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)):
        raise ValueError("station-settings-invalid")
    if not low <= float(value) <= high:
        raise ValueError("station-settings-invalid")
    return float(value)


def validate_station_settings(value: Any) -> dict[str, Any]:
    """Return a complete, normalized settings dict or raise ValueError.

    Missing keys take defaults (older files stay usable); unknown keys are
    ignored; a present but invalid value rejects the whole settings object.
    """
    if not isinstance(value, Mapping):
        raise ValueError("station-settings-invalid")
    result = default_settings()
    osd = value.get("osd", {})
    alerts = value.get("alerts", {})
    if not isinstance(osd, Mapping) or not isinstance(alerts, Mapping):
        raise ValueError("station-settings-invalid")

    out = result["osd"]
    if "enabled" in osd:
        if not isinstance(osd["enabled"], bool):
            raise ValueError("station-settings-invalid")
        out["enabled"] = osd["enabled"]
    if "opacity" in osd:
        out["opacity"] = _number(osd["opacity"], 0.0, 1.0)
    if "scale" in osd:
        out["scale"] = _number(osd["scale"], SCALE_MIN, SCALE_MAX)
    if "position" in osd:
        if osd["position"] not in POSITIONS:
            raise ValueError("station-settings-invalid")
        out["position"] = osd["position"]
    for key, allowed in (("source", SOURCES), ("fontColor", FONT_COLORS), ("style", STYLES)):
        if key in osd:
            if osd[key] not in allowed:
                raise ValueError("station-settings-invalid")
            out[key] = osd[key]
    if "style" not in osd and osd:
        out["style"] = OLD_STYLE  # saved before styles: the look it had
    if "outline" in osd:
        if not isinstance(osd["outline"], bool):
            raise ValueError("station-settings-invalid")
        out["outline"] = osd["outline"]
    if "elements" in osd:
        elements = osd["elements"]
        if not isinstance(elements, Mapping):
            raise ValueError("station-settings-invalid")
        for name, position in elements.items():
            if name not in ELEMENT_NAMES:
                continue
            if (
                not isinstance(position, (list, tuple))
                or len(position) != 2
                or not all(
                    isinstance(n, (int, float)) and not isinstance(n, bool) and math.isfinite(n) and 0 <= n <= 100
                    for n in position
                )
            ):
                raise ValueError("station-settings-invalid")
            out["elements"][name] = [position[0], position[1]]
    if "marks" in osd:
        marks = osd["marks"]
        if not isinstance(marks, Mapping):
            raise ValueError("station-settings-invalid")
        for element, values in marks.items():
            if element not in DEFAULT_MARKS:
                continue
            if not isinstance(values, Mapping):
                raise ValueError("station-settings-invalid")
            for key, value in values.items():
                if key in DEFAULT_MARKS[element]:
                    value = RETIRED_MARKS.get((element, key, value), value) if isinstance(value, str) else value
                    out["marks"][element][key] = validate_mark(element, key, value)
    if "fcLook" in osd:
        if not isinstance(osd["fcLook"], Mapping):
            raise ValueError("station-settings-invalid")
        try:
            out["fcLook"] = osd_fonts.validate_look(dict(osd["fcLook"]))
        except ValueError:
            raise ValueError("station-settings-invalid") from None
    if "elementVisibility" in osd:
        visibility = osd["elementVisibility"]
        if not isinstance(visibility, Mapping):
            raise ValueError("station-settings-invalid")
        for name, shown in visibility.items():
            if name not in ELEMENT_NAMES:
                continue
            if not isinstance(shown, bool):
                raise ValueError("station-settings-invalid")
            out["elementVisibility"][name] = shown

    # The thresholds the pilot typed over the flight controller's own (owner 2026-12-10): kept with the preset.
    manual = alerts.get("manual", [])
    result["alerts"]["manual"] = (
        sorted({str(n) for n in manual if n in FC_THRESHOLDS}) if isinstance(manual, list) else []
    )
    for name in THRESHOLD_SPEC:
        if name in alerts:
            try:
                result["alerts"][name] = validate_threshold(name, alerts[name])
            except ValueError:
                raise ValueError("station-settings-invalid") from None
    return result
