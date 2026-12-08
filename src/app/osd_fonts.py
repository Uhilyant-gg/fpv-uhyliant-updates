"""How the flight controller's OSD looks (owner, 2026-12-08): its font, colour, outline and transparency.

The fonts are open (SIL OFL 1.1, licences in fonts/, built by tools/build_osd_fonts.py); «у стилі Walksnail /
DJI» are open fonts of a similar look, nothing of DJI's or Walksnail's own fonts. The OSD's symbols (battery,
satellites, arrows, the plane …) come from the same bundled fallback fonts in every style, so no style ever
draws an empty box (test_osd_fonts).

Loaded once on the GUI thread (``load``) before QML asks for a picture; drawing (osd_displayport.render) runs in
Qt's image-loading thread and only builds QFonts from the registered families.
"""

from __future__ import annotations

import re
import threading
from pathlib import Path

FONT_DIR = Path(__file__).resolve().parent / "fonts"

# name → (label, font file or None for a system font, system family, weight, size of a cell's height)
FONTS = {
    "betaflight": ("Betaflight (як зараз)", None, "Consolas", 700, 0.9),
    "walksnail": ("У стилі Walksnail", "Nunito-ExtraBold.ttf", "", 800, 0.86),
    "dji": ("У стилі DJI", "Barlow-SemiBold.ttf", "", 600, 0.92),
    "segment": ("Цифровий «табло»", "DSEG14Classic-Bold.ttf", "", 700, 0.66),
    "mono": ("Цифровий HD", "JetBrainsMono-ExtraBold.ttf", "", 800, 0.84),
}
# Every style falls back to these, in order, for a sign its own font lacks (one look for the symbols everywhere).
FALLBACK_FILES = (
    "JetBrainsMono-ExtraBold.ttf",
    "NotoSansMath-OsdSymbols.ttf",
    "NotoSansSymbols2-OsdSymbols.ttf",
    "NotoSansSymbols-OsdSymbols.ttf",
)
COLORS = {
    "white": "#ffffff",
    "green": "#5cf08f",
    "yellow": "#ffe14d",
    "cyan": "#6fe7ff",
    "red": "#ff4d4d",
}
COLOR_CHOICES = tuple(COLORS) + ("custom",)
OUTLINES = ("black", "thin", "shadow", "box", "none")
OPACITY_MIN, OPACITY_MAX = 0.3, 1.0
DEFAULT_LOOK = {"font": "betaflight", "color": "white", "custom": "#ff9f1a", "outline": "black", "opacity": 1.0}
_HEX = re.compile(r"^#[0-9a-fA-F]{6}$")

# The licences of the bundled fonts (shown in the OSD settings, listed in fonts/LICENSES.md).
LICENCES = (
    ("Nunito", "SIL OFL 1.1", "OFL-Nunito.txt"),
    ("Barlow", "SIL OFL 1.1", "OFL-Barlow.txt"),
    ("DSEG", "SIL OFL 1.1", "OFL-DSEG.txt"),
    ("JetBrains Mono", "SIL OFL 1.1", "OFL-JetBrainsMono.txt"),
    ("Noto Sans Math / Symbols / Symbols 2", "SIL OFL 1.1", "OFL-NotoSansSymbols.txt"),
)

_lock = threading.Lock()
_families: dict[str, str] = {}  # file → family registered with Qt


def validate_look(value) -> dict:
    """A complete, checked look or ValueError (a missing key takes its default)."""
    if not isinstance(value, dict):
        raise ValueError("fc-look-invalid")
    look = dict(DEFAULT_LOOK)
    for key in ("font", "color", "outline"):
        if key in value:
            allowed = {"font": FONTS, "color": COLOR_CHOICES, "outline": OUTLINES}[key]
            if value[key] not in allowed:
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
    """The look's ink as #rrggbb."""
    if look.get("color") == "custom":
        custom = str(look.get("custom", ""))
        return custom.lower() if _HEX.match(custom) else COLORS["white"]
    return COLORS.get(look.get("color"), COLORS["white"])


def load():
    """Registers the bundled fonts with Qt (GUI thread, once; a missing file is skipped: the system font draws)."""
    from PySide6.QtGui import QFontDatabase

    with _lock:
        files = [spec[1] for spec in FONTS.values() if spec[1]] + list(FALLBACK_FILES)
        for name in files:
            if name in _families:
                continue
            font_id = QFontDatabase.addApplicationFont(str(FONT_DIR / name))
            families = QFontDatabase.applicationFontFamilies(font_id) if font_id >= 0 else []
            if families:
                _families[name] = families[0]
    return dict(_families)


def families(font: str) -> list[str]:
    """The family list for a style: its own font first, then the shared symbol fonts."""
    spec = FONTS.get(font, FONTS["betaflight"])
    with _lock:
        own = spec[2] if spec[1] is None else _families.get(spec[1], "")
        fallbacks = [_families[name] for name in FALLBACK_FILES if name in _families]
    chain = [own] if own else []
    return chain + [family for family in fallbacks if family not in chain]


def qfont(font: str, pixel_size: float):
    """The QFont a style draws with at a cell's height (any thread, after ``load``)."""
    from PySide6.QtGui import QFont

    spec = FONTS.get(font, FONTS["betaflight"])
    q = QFont()
    q.setFamilies(families(font))
    q.setWeight(QFont.Weight(spec[3]))
    q.setPixelSize(max(1, round(pixel_size * spec[4])))
    return q


def files_for(font: str) -> list[Path]:
    """The font files a style draws with, own first (tests check every sign is in one of them)."""
    spec = FONTS.get(font, FONTS["betaflight"])
    own = [FONT_DIR / spec[1]] if spec[1] else []
    return own + [FONT_DIR / name for name in FALLBACK_FILES]
