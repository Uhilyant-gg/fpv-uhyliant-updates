"""Target capture on/off, what a capture does and the look of the held target's frame (owner 2026-12-11: «додай кнопку
для вмикання функції, налаштування форми захвату та розміру»; ONE tile «Захват цілі» and its ⚙; the tile's name since 2026-12-25: «Супровід об'єкта»).

One station-wide setting, kept in ACCOUNT_DATA/target-look.json (it is the pilot's, not a camera's):

- ``enabled``: a right click on the main video (or the radio's switch) captures a target (default on). Off = nothing is
  captured and a held target is released at once (``released`` → camera_zone.clearTarget). The tile and the T key.
- ``mode``: «Що робить захват» (owner 2026-12-16), for the mouse and the radio alike: ``track`` «Вести об'єкт»
  (default: the camera's tracker follows the object, the frame goes with it, the encoder gives it more quality) or
  ``point`` «Точка на екрані» (the frame stays where it was put, nothing is tracked, the encoder gives that place more
  quality). Changeable on the ground and in flight (camera_zone.setMode).
- ``colour``: the mark's colour, ``green`` (default, as before) / ``white`` / ``yellow`` / ``cyan`` / ``red``; a lost
  target is always amber.
- ``shape``: ``corners`` (default, four thin corner marks), ``frame`` (a thin square), ``circle``, ``cross`` (a small
  plus), ``dot``.
- ``metres``: the box's size in the owner's own unit — the size an object of N metres has 40 m away through the lens
  (a slider 0.25…8; default 1). The box on the screen is ``side_fraction(metres)`` of the
  picture's width: ``metres / 2 / 40 / tan(HFOV / 2)``, HFOV the station's assumed 120° (as the OSD horizon and the
  landing area), never under ``MIN_PX``.
- ``opacity``: 20…100 % (default 60).
- ``zoom``: the zoom window that comes with a capture (owner 2026-12-16 «Разом із захватом»: no toggle of its own),
  ×2…×8, default ×3; the mouse wheel over the window changes it, remembered.
- ``zoomCorner``: where the zoom window stands: ``auto`` (default: the free corner, never over the thermal picture or
  the OSD), a corner (``tl`` / ``tr`` / ``bl`` / ``br``) or ``place``: where the pilot dropped it (``zoomX`` /
  ``zoomY``, fractions of the flight area). Like the other windows (owner 2026-12-17 «не прилягає до країв екрану і
  не магнітиться до інших вікон»): flush with the area's edges, stuck to the other windows' sides while dragged
  (``zoomSpot``), never over them where it lands; its edges stick the same way while resized (``zoomResize``).
- ``zoomW`` / ``zoomH``: the zoom window's size as fractions of the flight area (0 = its own size);
  ``zoomLocked`` (default): the size cannot be changed until the pilot unlocks it (owner 2026-12-16).
"""

from __future__ import annotations

import math
from pathlib import Path

from PySide6.QtCore import Property, QObject, Signal, Slot

import json_store
import window_layout as layout

SHAPES = ("corners", "frame", "circle", "cross", "dot")
SHAPE_NAMES = {"corners": "Кутики", "frame": "Рамка", "circle": "Коло", "cross": "Хрестик", "dot": "Крапка"}
COLOURS = {"green": "#9cf0b4", "white": "#f4f7fb", "yellow": "#ffd23f", "cyan": "#6fe3ff", "red": "#ff6b6b"}
COLOUR_NAMES = {"green": "Зелений", "white": "Білий", "yellow": "Жовтий", "cyan": "Блакитний", "red": "Червоний"}
METRES_MIN, METRES_MAX = 0.25, 8.0
OPACITY_MIN, OPACITY_MAX = 20, 100
DISTANCE_M = 40.0
LENS_HFOV_DEG = 120.0
MIN_PX = 12.0
MODES = ("track", "point")
MODE_NAMES = {"track": "Вести об’єкт", "point": "Точка на екрані"}
MODE_HINTS = {
    "track": "Станція веде об’єкт, на який ви клікнули: рамка й вікно зуму йдуть за ним, також коли він сам рухається.",
    "point": "Рамка стоїть там, де ви клікнули (тумблер — центр екрана). Нічого не відстежується.",
}
ZOOM_MIN, ZOOM_MAX = 2.0, 8.0
ZOOM_CORNERS = ("auto", "tl", "tr", "bl", "br", "place")
DEFAULTS = {
    "enabled": True,
    "mode": "track",
    "colour": "green",
    "shape": "corners",
    "metres": 1.0,
    "opacity": 60,
    "zoom": 3.0,
    "zoomCorner": "auto",
    "zoomX": 0.0,
    "zoomY": 0.0,
    "zoomW": 0.0,
    "zoomH": 0.0,
    "zoomLocked": True,
}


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


def _zoom(value) -> float | None:
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(v):
        return None
    return round(min(ZOOM_MAX, max(ZOOM_MIN, v)), 2)


FLUSH_REACH = 0.12  # a slit this narrow (fractions of the area) between the zoom window and a neighbour is closed


def _boxes(others) -> list:
    """[x, y, w, h] lists from QML as window_layout boxes; anything else left out."""
    out = []
    for o in others or []:
        try:
            box = tuple(float(v) for v in o)
        except (TypeError, ValueError):
            continue
        if len(box) == 4 and all(math.isfinite(v) for v in box) and box[2] > 0 and box[3] > 0:
            out.append(box)
    return out


def _share(value) -> float | None:
    """A window's width or height as a fraction of the flight area; 0 = its own size."""
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(v):
        return None
    return round(min(1.0, max(0.0, v)), 6)


class TargetLook(QObject):
    changed = Signal()
    released = Signal()  # capture switched off: the held target goes

    def __init__(self, store_path: Path | None = None, parent=None):
        super().__init__(parent)
        self._path = Path(store_path) if store_path else None
        self._v = dict(DEFAULTS)
        saved = json_store.read_json_dict(self._path) if self._path is not None else {}
        if isinstance(saved.get("enabled"), bool):
            self._v["enabled"] = saved["enabled"]
        if saved.get("mode") in MODES:
            self._v["mode"] = saved["mode"]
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
        z = _zoom(saved.get("zoom"))
        if z is not None:
            self._v["zoom"] = z
        if saved.get("zoomCorner") in ZOOM_CORNERS:
            self._v["zoomCorner"] = saved["zoomCorner"]
        zx, zy = _share(saved.get("zoomX")), _share(saved.get("zoomY"))
        if zx is not None and zy is not None:
            self._v["zoomX"], self._v["zoomY"] = zx, zy
        elif self._v["zoomCorner"] == "place":
            self._v["zoomCorner"] = "auto"
        if isinstance(saved.get("zoomLocked"), bool):
            self._v["zoomLocked"] = saved["zoomLocked"]
        zw, zh = _share(saved.get("zoomW")), _share(saved.get("zoomH"))
        if zw and zh:
            self._v["zoomW"], self._v["zoomH"] = zw, zh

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

    @Property(str, notify=changed)
    def mode(self):
        """«Що робить захват»: "track" / "point"."""
        return self._v["mode"]

    @Property("QVariantList", constant=True)
    def modeChoices(self):
        return [{"key": k, "name": MODE_NAMES[k], "hint": MODE_HINTS[k]} for k in MODES]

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
    def zoom(self):
        """The zoom window's magnification, ×2…×8."""
        return float(self._v["zoom"])

    @Property(float, constant=True)
    def zoomMin(self):
        return ZOOM_MIN

    @Property(float, constant=True)
    def zoomMax(self):
        return ZOOM_MAX

    @Property(str, notify=changed)
    def zoomCorner(self):
        """ "auto" or the corner the pilot dragged the zoom window to."""
        return self._v["zoomCorner"]

    @Property(float, notify=changed)
    def zoomX(self):
        return float(self._v["zoomX"])

    @Property(float, notify=changed)
    def zoomY(self):
        return float(self._v["zoomY"])

    @Property(bool, notify=changed)
    def zoomLocked(self):
        return bool(self._v["zoomLocked"])

    @Property(float, notify=changed)
    def zoomW(self):
        return float(self._v["zoomW"])

    @Property(float, notify=changed)
    def zoomH(self):
        return float(self._v["zoomH"])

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

    @Slot(str)
    def setMode(self, mode):
        if mode in MODES:
            self._set("mode", mode)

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

    @Slot(float)
    def setZoom(self, factor):
        z = _zoom(factor)
        if z is not None:
            self._set("zoom", z)

    @Slot(str)
    def setZoomCorner(self, corner):
        if corner in ZOOM_CORNERS:
            self._set("zoomCorner", corner)

    @Slot(float, float)
    def setZoomPlace(self, x, y):
        """Where the pilot dropped the zoom window (its top left corner, fractions of the flight area)."""
        zx, zy = _share(x), _share(y)
        if zx is not None and zy is not None:
            self._set("zoomX", zx)
            self._set("zoomY", zy)
            self._set("zoomCorner", "place")

    @Slot(float, float, float, float, "QVariantList", float, bool, result="QVariantMap")
    def zoomSpot(self, x, y, w, h, others, aspect, free):
        """The zoom window at (x, y, w, h) (fractions of its area, whose width / height is `aspect`): stuck to the
        area's edges and to the sides of `others` (the windows and panels around it, [x, y, w, h] each) as the other
        windows are (window_layout.snap); `free`: where it lands, moved to the nearest place over none of them."""
        boxes = _boxes(others)
        aspect = aspect if aspect > 0 else 16 / 9
        rect = layout.snap((x, y, w, h), boxes, aspect)
        if free:
            rect = layout.nearest_free(rect, boxes, aspect) or rect
        return {"x": rect[0], "y": rect[1]}

    @Slot(float, float, float, float, float, float, float, float, "QVariantList", float, result="QVariantMap")
    def zoomResize(self, x, y, w, h, nx, ny, nw, nh, others, aspect):
        """While the zoom window's edges are dragged from (x, y, w, h) to (nx, ny, nw, nh): each moving edge sticks to
        the area's edges and to `others`, and never goes past one (window_layout.resize)."""
        aspect = aspect if aspect > 0 else 16 / 9
        out = layout.resize((x, y, w, h), (nx, ny, nw, nh), _boxes(others), aspect)
        return dict(zip(("x", "y", "w", "h"), out))

    @Slot(float, float, float, float, "QVariantList", float, result="QVariantMap")
    def zoomFlush(self, x, y, w, h, others, aspect):
        """The zoom window the station placed itself (a corner, not the pilot's drop) lies flush against a window or
        panel that faces it: a slit up to FLUSH_REACH of the area between them is closed (2.1.36 bench: ≈50 px of
        slit under the map). Only along the axis where they face each other, and only into a place that stays free."""
        boxes = _boxes(others)
        aspect = aspect if aspect > 0 else 16 / 9
        rect = layout.snap((x, y, w, h), boxes, aspect)
        rx, ry = rect[0], rect[1]
        for ox, oy, ow, oh in boxes:
            if min(rx + w, ox + ow) - max(rx, ox) > 1e-6:  # they face each other up and down
                if 0 < ry - (oy + oh) <= FLUSH_REACH * aspect:
                    ry = oy + oh
                elif 0 < oy - (ry + h) <= FLUSH_REACH * aspect:
                    ry = oy - h
            if min(ry + h, oy + oh) - max(ry, oy) > 1e-6:  # side by side
                if 0 < rx - (ox + ow) <= FLUSH_REACH:
                    rx = ox + ow
                elif 0 < ox - (rx + w) <= FLUSH_REACH:
                    rx = ox - w
        if layout.is_free((rx, ry, w, h), boxes, aspect):
            return {"x": rx, "y": ry}
        return {"x": rect[0], "y": rect[1]}

    @Slot(float, float, float, float, float, str, "QVariantList", float, result="QVariantMap")
    def zoomKeepShape(self, x, y, w, h, ratio, sides, others, aspect):
        """A resized zoom window keeps the shape it had (`ratio`: width / height in pixels) unless Shift is held, as
        the video windows keep their picture's (window_layout.keep_aspect). `sides`: the edges dragged."""
        aspect = aspect if aspect > 0 else 16 / 9
        if not ratio > 0:
            return {"x": x, "y": y, "w": w, "h": h}
        out = layout.keep_aspect((x, y, w, h), ratio, str(sides), _boxes(others), aspect)
        return dict(zip(("x", "y", "w", "h"), out))

    @Slot(bool)
    def setZoomLocked(self, on):
        self._set("zoomLocked", bool(on))

    @Slot(float, float)
    def setZoomSize(self, width, height):
        """The zoom window's size (fractions of the flight area), only while it is unlocked."""
        w, h = _share(width), _share(height)
        if not self.zoomLocked and w and h:
            self._set("zoomW", w)
            self._set("zoomH", h)
