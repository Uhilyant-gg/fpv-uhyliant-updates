"""Target capture on/off, the zone at a capture and the look of the held target's box (owner 2026-12-11: «додай кнопку
для вмикання функції, налаштування форми захвату та розміру»; then ONE tile «Захват цілі» whose ⚙ holds the zone too).

One station-wide setting, kept in ACCOUNT_DATA/target-look.json (it is the pilot's, not a camera's):

- ``enabled``: a left click on the main video captures a target (default on). Off = the click captures nothing and a
  held target is released at once (``released`` → camera_zone.clearTarget). The «Захват цілі» tile and the T key.
- ``zone``: «Показувати зону (збільшення) при захваті» (default on): the camera lays its zoom window into the video
  while a target is held. Off = only the mark on the video, the camera's window is never opened (camera_zone).
- ``colour``: the mark's colour, ``green`` (default, as before) / ``white`` / ``yellow`` / ``cyan`` / ``red``; a lost
  target is always amber.
- ``shape``: ``corners`` (default, four thin corner marks), ``frame`` (a thin square), ``circle``, ``cross`` (a small
  plus), ``dot``.
- ``metres``: the box's size in the owner's own unit — the size an object of N metres has 40 m away through the lens
  (a slider 0.25…8; default 1). The box on the screen is ``side_fraction(metres)`` of the
  picture's width: ``metres / 2 / 40 / tan(HFOV / 2)``, HFOV the station's assumed 120° (as the OSD horizon and the
  landing area), never under ``MIN_PX``.
- ``opacity``: 20…100 % (default 60).
"""

from __future__ import annotations

import math
from pathlib import Path

from PySide6.QtCore import Property, QObject, Signal, Slot

import json_store

SHAPES = ("corners", "frame", "circle", "cross", "dot")
SHAPE_NAMES = {"corners": "Кутики", "frame": "Рамка", "circle": "Коло", "cross": "Хрестик", "dot": "Крапка"}
COLOURS = {"green": "#9cf0b4", "white": "#f4f7fb", "yellow": "#ffd23f", "cyan": "#6fe3ff", "red": "#ff6b6b"}
COLOUR_NAMES = {"green": "Зелений", "white": "Білий", "yellow": "Жовтий", "cyan": "Блакитний", "red": "Червоний"}
METRES_MIN, METRES_MAX = 0.25, 8.0
OPACITY_MIN, OPACITY_MAX = 20, 100
DISTANCE_M = 40.0
LENS_HFOV_DEG = 120.0
MIN_PX = 12.0
DEFAULTS = {"enabled": True, "zone": True, "colour": "green", "shape": "corners", "metres": 1.0, "opacity": 60}


def side_fraction(metres: float, hfov_deg: float = LENS_HFOV_DEG, distance: float = DISTANCE_M) -> float:
    """The part of the picture's width an object of ``metres`` takes ``distance`` metres away."""
    return metres / 2.0 / distance / math.tan(math.radians(hfov_deg) / 2.0)


def side_px(metres: float, width_px: float) -> float:
    return max(MIN_PX, side_fraction(metres) * width_px)


def _metres(value) -> float | None:
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(v):
        return None
    return round(min(METRES_MAX, max(METRES_MIN, v)), 2)


def _opacity(value) -> int | None:
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(v):
        return None
    return int(round(min(OPACITY_MAX, max(OPACITY_MIN, v))))


class TargetLook(QObject):
    changed = Signal()
    released = Signal()  # capture switched off: the held target goes

    def __init__(self, store_path: Path | None = None, parent=None):
        super().__init__(parent)
        self._path = Path(store_path) if store_path else None
        self._v = dict(DEFAULTS)
        saved = json_store.read_json_dict(self._path) if self._path is not None else {}
        for key in ("enabled", "zone"):
            if isinstance(saved.get(key), bool):
                self._v[key] = saved[key]
        if saved.get("colour") in COLOURS:
            self._v["colour"] = saved["colour"]
        if saved.get("shape") in SHAPES:
            self._v["shape"] = saved["shape"]
        m = _metres(saved.get("metres"))
        if m is not None:
            self._v["metres"] = m
        o = _opacity(saved.get("opacity"))
        if o is not None:
            self._v["opacity"] = o

    def _set(self, key, value):
        if self._v.get(key) == value:
            return False
        self._v[key] = value
        if self._path is not None:
            try:
                json_store.write_json_atomic(self._path, dict(self._v), ensure_ascii=False, indent=1)
            except OSError:
                pass
        self.changed.emit()
        return True

    @Property(bool, notify=changed)
    def enabled(self):
        return bool(self._v["enabled"])

    @Property(bool, notify=changed)
    def zone(self):
        """The camera's zoom window opens at a capture (else only the mark)."""
        return bool(self._v["zone"])

    @Property(str, notify=changed)
    def colour(self):
        return self._v["colour"]

    @Property(str, notify=changed)
    def colourHex(self):
        return COLOURS[self._v["colour"]]

    @Property("QVariantList", constant=True)
    def colourChoices(self):
        return [{"key": k, "name": COLOUR_NAMES[k], "hex": v} for k, v in COLOURS.items()]

    @Property(str, notify=changed)
    def shape(self):
        return self._v["shape"]

    @Property(float, notify=changed)
    def metres(self):
        return float(self._v["metres"])

    @Property(int, notify=changed)
    def opacity(self):
        return int(self._v["opacity"])

    @Property(float, notify=changed)
    def sideFraction(self):
        return side_fraction(self.metres)

    @Property(float, constant=True)
    def lensHfovDeg(self):
        return LENS_HFOV_DEG

    @Property(float, constant=True)
    def minPx(self):
        return MIN_PX

    @Property("QVariantList", constant=True)
    def shapeChoices(self):
        return [{"key": k, "name": SHAPE_NAMES[k]} for k in SHAPES]

    @Property(float, constant=True)
    def metresMin(self):
        return METRES_MIN

    @Property(float, constant=True)
    def metresMax(self):
        return METRES_MAX

    @Slot(float, result=float)
    def pxFor(self, width_px):
        """The box's side on a picture ``width_px`` wide (the ⚙ shows it for a 1920 px wide video)."""
        try:
            return side_px(self.metres, float(width_px))
        except (TypeError, ValueError):
            return MIN_PX

    @Slot(bool)
    def setEnabled(self, on):
        on = bool(on)
        if self._set("enabled", on) and not on:
            self.released.emit()

    @Slot()
    def toggle(self):
        self.setEnabled(not self.enabled)

    @Slot(bool)
    def setZone(self, on):
        self._set("zone", bool(on))

    @Slot()
    def toggleZone(self):
        self.setZone(not self.zone)

    @Slot(str)
    def setColour(self, colour):
        if colour in COLOURS:
            self._set("colour", colour)

    @Slot(str)
    def setShape(self, shape):
        if shape in SHAPES:
            self._set("shape", shape)

    @Slot(float)
    def setMetres(self, metres):
        m = _metres(metres)
        if m is not None:
            self._set("metres", m)

    @Slot(float)
    def setOpacity(self, percent):
        o = _opacity(percent)
        if o is not None:
            self._set("opacity", o)
