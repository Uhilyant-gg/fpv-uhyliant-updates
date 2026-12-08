"""The flight controller's OSD fonts: real glyph sheets, as the goggles draw them (owner, 2026-12-08: «шрифти не
оригінальні, а придумані» → «А»: every cell is the picture of the code the controller sent, no TTF look-alikes).

Only built-in fonts that may be shipped (owner 2026-12-08: no loading of own fonts, «не потрібно кнопку»; fonts/,
built by tools/build_osd_fonts.py, licences in fonts/LICENSES.md), each tied to its firmware's character map:
* INAV's own HD font (INAV Configurator, GPL-3.0), 24×36 and 36×54, composed from its per-glyph pictures;
* HD sheets of the HDZero goggles' firmware (MIT): 24×36 and 36×54 glyphs, colour, for BTFL / INAV / ARDU;
* the analogue MAX7456 fonts (`.mcm`, 12×18) of Betaflight, INAV and ArduPilot themselves (GPL-3.0, unchanged).
«Автоматично» (the default) takes the controller's own firmware (MSP_FC_VARIANT) and its HD set on an HD grid
(more than 30 columns), the analogue default on 30×16.

A sheet's layout is told by its size: one or more columns of glyphs side by side (Walksnail, msp-osd: a column is a
font page of 256), or HDZero's 16 glyphs a row. Sheets are read in any thread (Qt's image thread draws the OSD)
and kept once read.
"""

from __future__ import annotations

import math
import re
import threading
from pathlib import Path

FONT_DIR = Path(__file__).resolve().parent / "fonts"
AUTO = "auto"
FC_NAMES = {"BTFL": "Betaflight", "INAV": "INAV", "ARDU": "ArduPilot"}

# id → (label, firmware, sheets: (file under fonts/, glyph width, glyph height))
BUILTIN = {
    "hdzero-btfl": (
        "Betaflight · HD (HDZero)",
        "BTFL",
        (("hdzero/BTFL_000.png", 24, 36), ("hdzero/BTFL_FHD_000.png", 36, 54)),
    ),
    "bf-default": ("Betaflight · default (аналоговий)", "BTFL", (("betaflight/default.mcm", 12, 18),)),
    "bf-bold": ("Betaflight · bold (аналоговий)", "BTFL", (("betaflight/bold.mcm", 12, 18),)),
    "bf-large": ("Betaflight · large (аналоговий)", "BTFL", (("betaflight/large.mcm", 12, 18),)),
    "bf-clarity": ("Betaflight · clarity (аналоговий)", "BTFL", (("betaflight/clarity.mcm", 12, 18),)),
    "bf-impact": ("Betaflight · impact (аналоговий)", "BTFL", (("betaflight/impact.mcm", 12, 18),)),
    "bf-vision": ("Betaflight · vision (аналоговий)", "BTFL", (("betaflight/vision.mcm", 12, 18),)),
    "inav-hd": ("INAV · HD (шрифт INAV)", "INAV", (("inav/hd_24x36.png", 24, 36), ("inav/hd_36x54.png", 36, 54))),
    "hdzero-inav": (
        "INAV · HD (HDZero)",
        "INAV",
        (("hdzero/INAV_000.png", 24, 36), ("hdzero/INAV_FHD_000.png", 36, 54)),
    ),
    "inav-default": ("INAV · default (аналоговий)", "INAV", (("inav/default.mcm", 12, 18),)),
    "inav-bold": ("INAV · bold (аналоговий)", "INAV", (("inav/bold.mcm", 12, 18),)),
    "inav-clarity": ("INAV · clarity (аналоговий)", "INAV", (("inav/clarity.mcm", 12, 18),)),
    "inav-vision": ("INAV · vision (аналоговий)", "INAV", (("inav/vision.mcm", 12, 18),)),
    "hdzero-ardu": (
        "ArduPilot · HD (HDZero)",
        "ARDU",
        (("hdzero/ARDU_000.png", 24, 36), ("hdzero/ARDU_FHD_000.png", 36, 54)),
    ),
    "ardu-clarity": ("ArduPilot · clarity (аналоговий)", "ARDU", (("ardupilot/clarity.mcm", 12, 18),)),
    "ardu-clarity-medium": (
        "ArduPilot · clarity medium (аналоговий)",
        "ARDU",
        (("ardupilot/clarity_medium.mcm", 12, 18),),
    ),
    "ardu-bfstyle": ("ArduPilot · bfstyle (аналоговий)", "ARDU", (("ardupilot/bfstyle.mcm", 12, 18),)),
    "ardu-bold": ("ArduPilot · bold (аналоговий)", "ARDU", (("ardupilot/bold.mcm", 12, 18),)),
}
DEFAULT_HD = {"BTFL": "hdzero-btfl", "INAV": "inav-hd", "ARDU": "hdzero-ardu"}
DEFAULT_SD = {"BTFL": "bf-default", "INAV": "inav-default", "ARDU": "ardu-clarity"}

COLORS = {
    "white": "#ffffff",
    "green": "#5cf08f",
    "yellow": "#ffe14d",
    "cyan": "#6fe7ff",
    "red": "#ff4d4d",
}
FONT_COLOR = "font"  # the sheet's own colours
COLOR_CHOICES = (FONT_COLOR,) + tuple(COLORS) + ("custom",)
OUTLINES = ("font", "thick", "shadow", "box")
OPACITY_MIN, OPACITY_MAX = 0.3, 1.0
DEFAULT_LOOK = {"font": AUTO, "color": FONT_COLOR, "custom": "#ff9f1a", "outline": "font", "opacity": 1.0}
_HEX = re.compile(r"^#[0-9a-fA-F]{6}$")

# The licences of the built-in fonts (shown in the OSD settings, listed in fonts/LICENSES.md).
LICENCES = (
    ("HDZero (HD)", "MIT", "hdzero/LICENSE-MIT.txt"),
    ("INAV (HD), Betaflight, INAV, ArduPilot (аналогові)", "GPL-3.0", "GPL-3.0.txt"),
)

GREY_KEY = (127, 127, 127)  # HDZero's background: transparent

_lock = threading.RLock()
_sheets: dict = {}  # path → Sheet (or None when unreadable)


# ---------------------------------------------------------------- the look


def validate_look(value) -> dict:
    """A complete, checked look or ValueError (a missing key takes its default)."""
    if not isinstance(value, dict):
        raise ValueError("fc-look-invalid")
    look = dict(DEFAULT_LOOK)
    if "font" in value:
        if value["font"] != AUTO and value["font"] not in BUILTIN:
            raise ValueError("fc-look-invalid")
        look["font"] = value["font"]
    for key in ("color", "outline"):
        if key in value:
            if value[key] not in {"color": COLOR_CHOICES, "outline": OUTLINES}[key]:
                raise ValueError("fc-look-invalid")
            look[key] = value[key]
    if "custom" in value:
        if not isinstance(value["custom"], str) or not _HEX.match(value["custom"]):
            raise ValueError("fc-look-invalid")
        look["custom"] = value["custom"].lower()
    if "opacity" in value:
        opacity = value["opacity"]
        if isinstance(opacity, bool) or not isinstance(opacity, (int, float)) or opacity != opacity:
            raise ValueError("fc-look-invalid")
        look["opacity"] = round(max(OPACITY_MIN, min(OPACITY_MAX, float(opacity))), 2)
    return look


def color_of(look: dict) -> str:
    """The look's ink as #rrggbb, or «font» for the sheet's own colours."""
    color = look.get("color", FONT_COLOR)
    if color == FONT_COLOR:
        return FONT_COLOR
    if color == "custom":
        custom = str(look.get("custom", ""))
        return custom.lower() if _HEX.match(custom) else COLORS["white"]
    return COLORS.get(color, COLORS["white"])


# ---------------------------------------------------------------- the catalogue


def catalogue() -> list[dict]:
    """Every font to choose from: «Автоматично», then the built-in ones ({value, label, fc})."""
    out = [{"value": AUTO, "label": "Автоматично (за польотником; HD на HD-сітці)", "fc": ""}]
    for font_id, (label, fc, _sheets) in BUILTIN.items():
        out.append({"value": font_id, "label": label, "fc": fc})
    return out


def font_fc(font_id: str) -> str:
    """The firmware a font is made for («» = unknown / automatic)."""
    return BUILTIN[font_id][1] if font_id in BUILTIN else ""


def resolve(font_id: str, variant: str = "", columns: int = 30):
    """(id, firmware, sheets with absolute paths) a screen is drawn with: the chosen font, or for «Автоматично» /
    an unknown id the controller's own (its HD set on an HD grid)."""
    if font_id not in BUILTIN:
        fc = variant if variant in FC_NAMES else "BTFL"
        font_id = (DEFAULT_HD if columns > 30 else DEFAULT_SD)[fc]
    _label, fc, sheets = BUILTIN[font_id]
    return font_id, fc, tuple((str(FONT_DIR / name), gw, gh) for name, gw, gh in sheets)


def pick(sheets, cell_px: float):
    """The sheet whose glyph height is nearest to the cell's height on the screen (by ratio)."""
    target = max(1.0, float(cell_px or 36))
    return min(sheets, key=lambda s: abs(math.log(s[2] / target)))


# ---------------------------------------------------------------- reading sheets


class Sheet:
    """A font's glyphs as one transparent picture; ``rect(code)`` is a glyph's place in it (None: not there)."""

    def __init__(self, image, gw, gh, cols, rows, grid):
        self.image, self.gw, self.gh, self.cols, self.rows, self.grid = image, gw, gh, cols, rows, grid
        self.count = cols * rows

    def rect(self, index):
        if not 0 <= index < self.count:
            return None
        if self.grid:
            row, col = divmod(index, self.cols)
        else:
            col, row = divmod(index, self.rows)
        return col * self.gw, row * self.gh, self.gw, self.gh


def layout(width, height, gw=None, gh=None):
    """(glyph width, glyph height, columns, rows, grid) of a sheet by its size, or None when it is no font sheet.
    Columns of 256 or 512 glyphs side by side (Walksnail, msp-osd; a column a font page), or 16 a row (HDZero)."""
    sizes = [(gw, gh)] if gw and gh else [(36, 54), (24, 36), (12, 18)]
    for w, h in sizes:
        if not w or not h or width % w or height % h:
            continue
        cols, rows = width // w, height // h
        if cols * rows < 256 or (cols * rows) % 256:
            continue
        if cols == 16 and rows in (16, 32, 64):
            return w, h, cols, rows, True
        if rows in (256, 512) and cols <= 8:
            return w, h, cols, rows, False
    return None


def _mcm(path: Path):
    """A MAX7456 font: «MAX7456» then 64 lines of 8 bits a glyph (54 used: 18 rows of 12 pixels, 2 bits a pixel:
    00 black, 10 white, x1 transparent)."""
    import numpy as np
    from PySide6.QtGui import QImage

    lines = path.read_text(encoding="ascii", errors="strict").split()
    if not lines or lines[0].strip().upper() != "MAX7456":
        return None
    data = [ln for ln in lines[1:] if ln]
    count = len(data) // 64
    if count < 256 or any(len(ln) != 8 or set(ln) - {"0", "1"} for ln in data[: count * 64]):
        return None
    raw = np.array([int(ln, 2) for ln in data[: count * 64]], dtype=np.uint8).reshape(count, 64)[:, :54]
    pairs = np.stack([(raw >> shift) & 3 for shift in (6, 4, 2, 0)], axis=-1).reshape(count, 18, 12)
    rgba = np.zeros((count, 18, 12, 4), dtype=np.uint8)
    white, black = pairs == 2, pairs == 0
    rgba[white] = (255, 255, 255, 255)
    rgba[black] = (0, 0, 0, 255)
    pixels = np.ascontiguousarray(rgba.reshape(count * 18, 12, 4))
    image = QImage(pixels.data, 12, count * 18, 48, QImage.Format_RGBA8888).copy()
    return Sheet(image.convertToFormat(QImage.Format_ARGB32_Premultiplied), 12, 18, 1, count, False)


def _picture(path: Path, gw=None, gh=None):
    import numpy as np
    from PySide6.QtGui import QImage

    image = QImage(str(path))
    if image.isNull():
        return None
    found = layout(image.width(), image.height(), gw, gh)
    if found is None:
        return None
    image = image.convertToFormat(QImage.Format_RGBA8888)
    pixels = np.frombuffer(image.constBits(), dtype=np.uint8).reshape(image.height(), image.bytesPerLine())
    rgba = pixels[:, : image.width() * 4].reshape(image.height(), image.width(), 4).copy()
    key = (rgba[..., 0] == GREY_KEY[0]) & (rgba[..., 1] == GREY_KEY[1]) & (rgba[..., 2] == GREY_KEY[2])
    rgba[key] = 0
    keyed = QImage(rgba.data, image.width(), image.height(), image.width() * 4, QImage.Format_RGBA8888).copy()
    w, h, cols, rows, grid = found
    return Sheet(keyed.convertToFormat(QImage.Format_ARGB32_Premultiplied), w, h, cols, rows, grid)


def read_sheet(path, gw=None, gh=None):
    """The sheet of one font file (kept once read; None when it cannot be read)."""
    path = Path(path)
    key = (str(path), gw, gh)
    with _lock:
        if key in _sheets:
            return _sheets[key]
    try:
        if path.suffix.lower() == ".mcm":
            sheet = _mcm(path)
        else:
            sheet = _picture(path, gw, gh)
    except (OSError, ValueError, UnicodeDecodeError):
        sheet = None
    with _lock:
        _sheets[key] = sheet
    return sheet
