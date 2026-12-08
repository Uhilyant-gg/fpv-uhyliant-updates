"""The flight controller's OSD fonts: real glyph sheets, as the goggles draw them (owner, 2026-12-08: «шрифти не
оригінальні, а придумані» → «А»: every cell is the picture of the code the controller sent, no TTF look-alikes).

Built in (fonts/, built by tools/build_osd_fonts.py, licences in fonts/LICENSES.md):
* HD sheets of the HDZero goggles' firmware (MIT): 24×36 and 36×54 glyphs, colour, one set per firmware;
* the analogue MAX7456 fonts (`.mcm`, 12×18) of Betaflight, INAV and ArduPilot themselves (GPL-3.0, unchanged).
«Автоматично» (the default) takes the controller's own firmware (MSP_FC_VARIANT) and its HD set on an HD grid
(more than 30 columns), the analogue default on 30×16.

The operator's own fonts («Завантажити шрифт з окулярів»): a Walksnail `userfont` folder (font_update.ini + PNG
strips), DJI/WTFOS msp-osd PNGs, HDZero BMPs, MAX7456 `.mcm` — copied into the station's data folder
(ACCOUNT_DATA/osd-fonts), never into the program.

A sheet's layout is told by its size: one or more columns of glyphs side by side (Walksnail, msp-osd: a column is a
font page of 256), or HDZero's 16 glyphs a row. Sheets are read in any thread (Qt's image thread draws the OSD)
and kept once read.
"""

from __future__ import annotations

import configparser
import json
import math
import re
import shutil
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
DEFAULT_HD = {"BTFL": "hdzero-btfl", "INAV": "hdzero-inav", "ARDU": "hdzero-ardu"}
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
_ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")

# The licences of the built-in fonts (shown in the OSD settings, listed in fonts/LICENSES.md).
LICENCES = (
    ("HDZero (HD)", "MIT", "hdzero/LICENSE-MIT.txt"),
    ("Betaflight, INAV, ArduPilot (аналогові)", "GPL-3.0", "GPL-3.0.txt"),
)

MAX_FILE = 32 * 1024 * 1024
GREY_KEY = (127, 127, 127)  # HDZero's background: transparent

_lock = threading.RLock()
_user_dir: Path | None = None
_sheets: dict = {}  # path → Sheet (or None when unreadable)


# ---------------------------------------------------------------- the look


def validate_look(value) -> dict:
    """A complete, checked look or ValueError (a missing key takes its default). A font that is not there any more
    (a removed own font) is kept: drawing falls back to «Автоматично» (``resolve``)."""
    if not isinstance(value, dict):
        raise ValueError("fc-look-invalid")
    look = dict(DEFAULT_LOOK)
    if "font" in value:
        if not isinstance(value["font"], str) or not _ID.match(value["font"]):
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


def set_user_dir(path) -> None:
    """Where the operator's own fonts live (the station's data folder; tests: a temporary one)."""
    global _user_dir
    with _lock:
        _user_dir = Path(path) if path else None


def user_dir() -> Path:
    with _lock:
        if _user_dir is None:
            from app_paths import ACCOUNT_DATA

            set_user_dir(Path(ACCOUNT_DATA) / "osd-fonts")
        return _user_dir


def _index_path() -> Path:
    return user_dir() / "fonts.json"


def _user_fonts() -> dict:
    """id → (label, firmware, sheets: (absolute path, glyph width, glyph height))."""
    try:
        records = json.loads(_index_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    fonts = {}
    base = user_dir()
    for record in records if isinstance(records, list) else ():
        try:
            font_id, label, fc = str(record["id"]), str(record["label"]), str(record.get("fc", ""))
            sheets = tuple((str(base / font_id / s[0]), int(s[1]), int(s[2])) for s in record["sheets"])
        except (KeyError, TypeError, ValueError, IndexError):
            continue
        if _ID.match(font_id) and sheets:
            fonts[font_id] = (label, fc if fc in FC_NAMES else "", sheets)
    return fonts


def catalogue() -> list[dict]:
    """Every font to choose from: «Автоматично», the built-in ones, then the operator's own."""
    out = [{"value": AUTO, "label": "Автоматично (за польотником; HD на HD-сітці)", "fc": "", "own": False}]
    for font_id, (label, fc, _sheets) in BUILTIN.items():
        out.append({"value": font_id, "label": label, "fc": fc, "own": False})
    for font_id, (label, fc, _sheets) in sorted(_user_fonts().items(), key=lambda item: item[1][0].lower()):
        out.append({"value": font_id, "label": "Свій: " + label, "fc": fc, "own": True})
    return out


def font_fc(font_id: str) -> str:
    """The firmware a font is made for («» = unknown / automatic)."""
    if font_id in BUILTIN:
        return BUILTIN[font_id][1]
    entry = _user_fonts().get(font_id)
    return entry[1] if entry else ""


def resolve(font_id: str, variant: str = "", columns: int = 30):
    """(id, firmware, sheets with absolute paths) a screen is drawn with: the chosen font, or for «Автоматично» /
    a font that is gone the controller's own (its HD set on an HD grid)."""
    entry = None
    if font_id in BUILTIN:
        entry = BUILTIN[font_id]
    elif font_id != AUTO:
        entry = _user_fonts().get(font_id)
    if entry is None:
        fc = variant if variant in FC_NAMES else "BTFL"
        font_id = (DEFAULT_HD if columns > 30 else DEFAULT_SD)[fc]
        entry = BUILTIN[font_id]
    label, fc, sheets = entry
    if font_id in BUILTIN:
        sheets = tuple((str(FONT_DIR / name), gw, gh) for name, gw, gh in sheets)
    return font_id, fc, sheets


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
        if path.stat().st_size > MAX_FILE:
            sheet = None
        elif path.suffix.lower() == ".mcm":
            sheet = _mcm(path)
        else:
            sheet = _picture(path, gw, gh)
    except (OSError, ValueError, UnicodeDecodeError):
        sheet = None
    with _lock:
        _sheets[key] = sheet
    return sheet


# ---------------------------------------------------------------- the operator's own fonts

_SIZE_SUFFIX = re.compile(r"[_\- ]?(24|36|hd|sd|720|1080|720p|1080p)$", re.IGNORECASE)


def guess_fc(name: str) -> str:
    """The firmware a font file is for, by its name (WS_BFx4_…, font_inav_hd, ARDU_…, INAV_000 …); «» unknown."""
    upper = re.sub(r"[^A-Z0-9]+", " ", name.upper())
    words = set(upper.split())
    if "INAV" in upper:
        return "INAV"
    if "ARDU" in upper or "ARDUPILOT" in upper or "APC" in words or "AP" in words:
        return "ARDU"
    if "BTFL" in upper or "BETAFLIGHT" in upper or "BF" in words or any(w.startswith("BFX") for w in words):
        return "BTFL"
    return ""


def _slug(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:40]
    return "user-" + (slug or "font")


def _groups_from_ini(path: Path):
    """[(name, [(file, gw, gh)])] from a Walksnail font_update.ini."""
    parser = configparser.ConfigParser(strict=False, interpolation=None)
    parser.optionxform = str
    parser.read_string(path.read_text(encoding="utf-8", errors="replace"))
    names = []
    if parser.has_section("config"):
        config = parser["config"]
        names = [config[k].strip() for k in sorted((k for k in config if k.isdigit()), key=int)]
    names = names or [s for s in parser.sections() if s.lower() != "config"]
    groups = []
    for name in names:
        if not parser.has_section(name):
            continue
        section = parser[name]
        sheets = []
        for res in ("720", "1080"):
            image = section.get("imgname_" + res, "").strip()
            if not image:
                continue
            try:
                gw = int(section.get("font_width_" + res, 0)) or None
                gh = int(section.get("font_height_" + res, 0)) or None
            except ValueError:
                gw = gh = None
            sheets.append((path.parent / Path(image).name, gw, gh))
        if sheets:
            groups.append((name, sheets))
    return groups


def _groups_from_files(paths):
    """Font files grouped into fonts: «X_24.png» + «X_36.png», «font_btfl.png» + «font_btfl_hd.png» are one."""
    groups: dict[str, list] = {}
    for path in paths:
        stem = _SIZE_SUFFIX.sub("", path.stem) or path.stem
        groups.setdefault(stem, []).append((path, None, None))
    return list(groups.items())


def import_paths(paths) -> tuple[list[str], list[str]]:
    """Copies the picked font files (or a whole userfont folder through its font_update.ini) into the station's
    data folder. Returns (the new fonts' labels, the reasons of what was refused)."""
    files = []
    for raw in paths:
        path = Path(str(raw))
        if path.is_dir():
            ini = path / "font_update.ini"
            files.extend([ini] if ini.exists() else sorted(p for p in path.iterdir() if p.is_file()))
        elif path.is_file():
            files.append(path)
    inis = [p for p in files if p.suffix.lower() == ".ini"]
    sheets = [p for p in files if p.suffix.lower() in (".png", ".bmp", ".mcm")]
    groups, errors = [], []
    for ini in inis:
        try:
            groups.extend(_groups_from_ini(ini))
        except (OSError, configparser.Error) as exc:
            errors.append(f"{ini.name}: не вдалося прочитати ({exc.__class__.__name__})")
    covered = {str(f) for _name, group in groups for f, _w, _h in group}
    groups.extend(_groups_from_files([p for p in sheets if str(p) not in covered]))
    for p in files:
        if p.suffix.lower() not in (".ini", ".png", ".bmp", ".mcm"):
            errors.append(f"{p.name}: це не шрифт OSD (потрібні .ini, .png, .bmp або .mcm)")
    added = []
    for name, group in groups:
        good = []
        for path, gw, gh in group:
            sheet = read_sheet(path, gw, gh) if path.exists() else None
            if sheet is None:
                errors.append(f"{path.name}: не схоже на шрифт OSD")
            else:
                good.append((path, sheet.gw, sheet.gh))
        if good:
            _store(name, good)
            added.append(name)
    return added, errors


def _store(name: str, sheets):
    with _lock:
        base = user_dir()
        font_id = _slug(name)
        records = _records()
        records = [r for r in records if r.get("id") != font_id]
        target = base / font_id
        shutil.rmtree(target, ignore_errors=True)
        target.mkdir(parents=True, exist_ok=True)
        stored = []
        for path, gw, gh in sheets:
            shutil.copyfile(path, target / path.name)
            stored.append([path.name, gw, gh])
        fc = guess_fc(name) or next((guess_fc(p.name) for p, _w, _h in sheets if guess_fc(p.name)), "")
        records.append({"id": font_id, "label": name, "fc": fc, "sheets": stored})
        _write_records(records)
        for key in [k for k in _sheets if k[0].startswith(str(target))]:
            del _sheets[key]


def _records() -> list:
    try:
        records = json.loads(_index_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [r for r in records if isinstance(r, dict)] if isinstance(records, list) else []


def _write_records(records):
    path = _index_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(records, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(path)


def remove(font_id: str) -> bool:
    """Forgets one of the operator's own fonts (its files too)."""
    if not font_id.startswith("user-") or not _ID.match(font_id):
        return False
    with _lock:
        records = _records()
        kept = [r for r in records if r.get("id") != font_id]
        if len(kept) == len(records):
            return False
        _write_records(kept)
        shutil.rmtree(user_dir() / font_id, ignore_errors=True)
        for key in [k for k in _sheets if Path(k[0]).parent.name == font_id]:
            del _sheets[key]
    return True
