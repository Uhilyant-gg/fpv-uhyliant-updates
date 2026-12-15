"""The controller's OSD fonts (owner, 2026-12-08: real glyph sheets, no TTF look-alikes): reading every format the
goggles use, choosing the controller's own font, the operator's own fonts, drawing each cell from its code.

The sheets here are synthetic (made by the test); no font of anyone's is copied into the tests."""

import os
import subprocess
import sys
from pathlib import Path

import osd_fonts

HERE = Path(__file__).resolve().parent


def _sheet_png(path, gw, gh, count=256, columns=1, grid=False):
    """A synthetic sheet: glyph i is a white bar i % gw + 1 pixels wide with a black edge under it, on transparency
    (grid: HDZero's 16 a row on its grey)."""
    from PySide6.QtGui import QColor, QImage, QPainter

    if grid:
        cols, rows = 16, count // 16
    else:
        cols, rows = columns, count // columns
    image = QImage(cols * gw, rows * gh, QImage.Format_ARGB32)
    image.fill(QColor(127, 127, 127) if grid else QColor(0, 0, 0, 0))
    painter = QPainter(image)
    for i in range(count):
        row, col = divmod(i, cols) if grid else (i % rows, i // rows)
        x, y = col * gw, row * gh
        painter.fillRect(x, y + 2, i % gw + 1, gh // 2, QColor(255, 255, 255))
        painter.fillRect(x, y + 2 + gh // 2, i % gw + 1, 2, QColor(0, 0, 0))
    painter.end()
    image.save(str(path))
    return path


def add_test_font(folder):
    """A synthetic font (24×36 and 36×54 sheets) added to the built-in list for this process only."""
    from PySide6.QtGui import QGuiApplication

    QGuiApplication.instance() or QGuiApplication([])
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    small = _sheet_png(folder / "test_24.png", 24, 36)
    big = _sheet_png(folder / "test_36.png", 36, 54)
    osd_fonts.BUILTIN["test-font"] = ("Test", "BTFL", ((str(small), 24, 36), (str(big), 36, 54)))
    return "test-font"


def _mcm(path, count=256):
    """A synthetic MAX7456 font: glyph i has its first i % 12 + 1 pixels of row 0 white, pixel (1, 0) black."""
    lines = ["MAX7456"]
    for i in range(count):
        pixels = [[1] * 12 for _ in range(18)]  # 01 = transparent
        for x in range(i % 12 + 1):
            pixels[0][x] = 2
        pixels[1][0] = 0
        data = []
        for row in pixels:
            for k in range(0, 12, 4):
                data.append("".join(format(p, "02b") for p in row[k : k + 4]))
        lines += data + ["01010101"] * 10
    path.write_text("\r\n".join(lines) + "\r\n", encoding="ascii")
    return path


def test_layout_of_every_sheet_kind():
    assert osd_fonts.layout(24, 36 * 256) == (24, 36, 1, 256, False)  # Walksnail 720p
    assert osd_fonts.layout(36, 54 * 256) == (36, 54, 1, 256, False)  # Walksnail 1080p, msp-osd
    assert osd_fonts.layout(72, 54 * 256) == (36, 54, 2, 256, False)  # INAV side by side
    assert osd_fonts.layout(24 * 4, 36 * 256) == (24, 36, 4, 256, False)  # Betaflight 4 colour pages
    assert osd_fonts.layout(24, 36 * 512) == (24, 36, 1, 512, False)  # INAV stacked
    assert osd_fonts.layout(384, 1152) == (24, 36, 16, 32, True)  # HDZero 720p
    assert osd_fonts.layout(576, 1728) == (36, 54, 16, 32, True)  # HDZero 1080p
    assert osd_fonts.layout(640, 480) is None and osd_fonts.layout(24, 36 * 10) is None


def test_reading_a_synthetic_mcm_png_and_bmp(tmp_path):
    from PySide6.QtGui import QGuiApplication

    QGuiApplication.instance() or QGuiApplication([])
    mcm = osd_fonts.read_sheet(_mcm(tmp_path / "a.mcm"))
    assert (mcm.gw, mcm.gh, mcm.count) == (12, 18, 256)
    x, y, _w, _h = mcm.rect(5)
    assert mcm.image.pixelColor(x + 5, y).alpha() == 255 and mcm.image.pixelColor(x + 5, y).red() == 255
    assert mcm.image.pixelColor(x + 6, y).alpha() == 0, "01 is transparent"
    assert mcm.image.pixelColor(x, y + 1).red() == 0 and mcm.image.pixelColor(x, y + 1).alpha() == 255, "00 black"
    assert osd_fonts.read_sheet(_mcm(tmp_path / "inav.mcm", 512)).count == 512
    png = osd_fonts.read_sheet(_sheet_png(tmp_path / "a.png", 24, 36))
    assert png.rect(3) == (0, 3 * 36, 24, 36)
    bmp = osd_fonts.read_sheet(_sheet_png(tmp_path / "a.bmp", 24, 36, 512, grid=True))
    assert (bmp.cols, bmp.rows, bmp.grid) == (16, 32, True) and bmp.rect(17) == (24, 36, 24, 36)
    assert bmp.image.pixelColor(23, 35).alpha() == 0, "HDZero's grey is transparent"
    (tmp_path / "bad.png").write_bytes(b"not a picture")
    assert osd_fonts.read_sheet(tmp_path / "bad.png") is None


def test_every_builtin_font_is_there_and_readable():
    from PySide6.QtGui import QGuiApplication

    QGuiApplication.instance() or QGuiApplication([])
    for font_id, (_label, fc, _sheets) in osd_fonts.BUILTIN.items():
        assert fc in osd_fonts.FC_NAMES
        for path, gw, gh in osd_fonts.resolve(font_id)[2]:
            sheet = osd_fonts.read_sheet(path, gw, gh)
            assert sheet is not None and sheet.count >= 256, path
    text = (osd_fonts.FONT_DIR / "LICENSES.md").read_text(encoding="utf-8")
    for name in ("GPL-3.0.txt", "hdzero/LICENSE-MIT.txt"):
        assert (osd_fonts.FONT_DIR / name).exists() and name in text
    # No look-alike TTF of the controller's OSD; the only TTFs are the icon styles' figures font (owner 2026-12-11), OFL,
    # and the windows' icon subset (Tabler, MIT, approved window design 2026-12-15).
    ttf = sorted(p.relative_to(osd_fonts.FONT_DIR).as_posix() for p in osd_fonts.FONT_DIR.rglob("*.ttf"))
    assert ttf == ["fira/FiraSansCondensed-SemiBold.ttf", "tabler/tabler-icons-subset.ttf"], ttf
    assert (osd_fonts.FONT_DIR / "tabler/LICENSE").exists() and "tabler" in text
    assert (osd_fonts.FONT_DIR / "fira/OFL.txt").exists() and "fira/OFL.txt" in text


def test_auto_takes_the_controllers_own_font_hd_on_an_hd_grid():
    assert osd_fonts.resolve("auto", "BTFL", 53)[0] == "hdzero-btfl"
    assert osd_fonts.resolve("auto", "BTFL", 30)[0] == "bf-clarity"
    assert osd_fonts.resolve("auto", "INAV", 53)[0] == "inav-hd"
    assert osd_fonts.resolve("auto", "INAV", 30)[0] == "inav-clarity"
    assert osd_fonts.resolve("auto", "ARDU", 53)[0] == "hdzero-ardu"
    assert osd_fonts.resolve("auto", "ARDU", 30)[0] == "ardu-clarity"
    assert osd_fonts.resolve("auto", "", 30)[0] == "bf-clarity", "unknown: Betaflight's"
    assert osd_fonts.resolve("bf-bold", "INAV", 30)[0] == "inav-clarity", "a font no longer shipped: auto"
    sheets = osd_fonts.resolve("hdzero-btfl")[2]
    assert osd_fonts.pick(sheets, 30)[2] == 36 and osd_fonts.pick(sheets, 60)[2] == 54


def test_only_the_best_fonts_one_hd_and_one_analogue_per_firmware():
    """Owner 2026-12-09: «прибрати лишні шрифти, залишити самі топові» — six fonts, nothing else in the package."""
    assert set(osd_fonts.BUILTIN) == set(osd_fonts.DEFAULT_HD.values()) | set(osd_fonts.DEFAULT_SD.values())
    assert len(osd_fonts.BUILTIN) == 6
    shipped = {
        p.relative_to(osd_fonts.FONT_DIR).as_posix()
        for p in osd_fonts.FONT_DIR.rglob("*")
        if p.suffix in (".png", ".mcm")
    }
    used = {name for _label, _fc, sheets in osd_fonts.BUILTIN.values() for name, _w, _h in sheets}
    assert shipped == used, shipped ^ used
    fonts = osd_fonts.catalogue()
    assert fonts[0]["value"] == "auto" and [f["value"] for f in fonts[1:]] == list(osd_fonts.BUILTIN)


def test_the_look_is_checked():
    # An older look (also inside an OSD preset): retired keys dropped, retired choices back to the default.
    look = osd_fonts.validate_look(
        {"font": "inav-hd", "color": "red", "outline": "thick", "opacity": 0.5, "custom": "#123456"}
    )
    assert look == {"font": "inav-hd", "color": "font", "outline": "thick"}
    assert osd_fonts.validate_look({"font": "bf-bold", "outline": "shadow", "color": "cyan"}) == {
        "font": "auto",
        "color": "cyan",
        "outline": "font",
    }, "a font no longer shipped: automatic"
    for bad in ({"color": "pink"}, {"outline": "black"}, {"color": ["x"]}, {"font": "../x"}, {"font": 5}, []):
        try:
            osd_fonts.validate_look(bad)
            raise AssertionError(bad)
        except ValueError:
            pass
    assert osd_fonts.color_of({"color": "font"}) == "font" and osd_fonts.color_of({"color": "cyan"}) == "#6fe7ff"


def test_every_firmware_has_its_own_hd_and_analogue_font():
    for fc in osd_fonts.FC_NAMES:
        assert (
            osd_fonts.BUILTIN[osd_fonts.DEFAULT_HD[fc]][1] == fc
            and osd_fonts.BUILTIN[osd_fonts.DEFAULT_SD[fc]][1] == fc
        )
    assert not hasattr(osd_fonts, "import_paths"), "no loading of own fonts (owner: «не потрібно кнопку»)"


DRAW = r"""
import sys
from pathlib import Path
from PySide6.QtGui import QGuiApplication
app = QGuiApplication([])
import osd_fonts
from osd_displayport import render
from test_osd_fonts import add_test_font

tmp = Path(sys.argv[1])
add_test_font(tmp)

# Each cell is the glyph of its code: code 9 = a white bar 10 px wide (24×36 sheet at a 36 px cell).
cells = ((0x09, 0, 0x14),)
image = render(3, 1, cells, "font", "font", 667, "test-font", 36, "BTFL")
assert (image.width(), image.height()) == (3 * 24, 36), (image.width(), image.height())
def bar(img, cell, y=10, w=24):
    return [x for x in range(cell * w, (cell + 1) * w) if img.pixelColor(x, y).alpha() > 200]
assert len(bar(image, 0)) == 10 and bar(image, 1) == [] and len(bar(image, 2)) == 21, (bar(image, 0), bar(image, 2))
# the bigger sheet for a bigger cell on the screen
big = render(3, 1, cells, "font", "font", 667, "test-font", 60, "BTFL")
assert big.height() == 54 and len(bar(big, 0, 10, 36)) == 10
# tint: the white takes the ink, the black edge stays black
red = render(1, 1, ((0x09,),), "#ff0000", "font", 667, "test-font", 36, "BTFL")
c = red.pixelColor(6, 10)
assert c.red() > 240 and c.green() < 15 and c.blue() < 15, c.name()
edge = red.pixelColor(6, 2 + 18)
assert edge.alpha() > 240 and edge.red() < 15, edge.name()
# «thick» adds a dark surround, «box» a dark box behind a run
plain = render(1, 1, ((0x09,),), "font", "font", 667, "test-font", 36, "BTFL")
thick = render(1, 1, ((0x09,),), "font", "thick", 667, "test-font", 36, "BTFL")
assert plain.pixelColor(11, 10).alpha() == 0 and thick.pixelColor(11, 10).alpha() > 200
box = render(1, 1, ((0x09,),), "font", "box", 667, "test-font", 36, "BTFL")
assert box.pixelColor(20, 30).alpha() > 100 and plain.pixelColor(20, 30).alpha() == 0
# a narrow cell: the glyph is smaller as a whole, centred
narrow = render(1, 1, ((0x17,),), "font", "font", 250, "test-font", 36, "BTFL")
assert narrow.width() == 9 and len(bar(narrow, 0, 14, 9)) == 9 and bar(narrow, 0, 8, 9) == [], "smaller in height too"
# blank cells draw nothing; an INAV page-1 code takes glyph 256+ only in a 512 font, else the same code
assert render(2, 1, ((0x20, 0),), "font", "font", 667, "test-font", 36, "BTFL").pixelColor(5, 10).alpha() == 0
same = render(1, 1, ((0x109,),), "font", "font", 667, "test-font", 36, "BTFL")
assert len(bar(same, 0)) == 10, "Betaflight's colour page: the same glyph in a one-page font"
# the built-in fonts: Betaflight's analogue default at 30×16 is 12×18 pixels enlarged ×2
sd = render(30, 16, ((0x41,) * 30,) * 16, "font", "font", 600, "auto", 36, "BTFL")
assert (sd.width(), sd.height()) == (30 * 22, 16 * 36)
hd = render(53, 20, ((0x41,) * 53,) * 20, "font", "font", 667, "auto", 36, "BTFL")
assert (hd.width(), hd.height()) == (53 * 24, 20 * 36)
print("ok")
"""


def test_cells_are_drawn_from_the_glyphs_of_their_codes(tmp_path):
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen")
    result = subprocess.run(
        [sys.executable, "-c", DRAW, str(tmp_path)], cwd=HERE, capture_output=True, text=True, env=env, timeout=120
    )
    assert result.returncode == 0, result.stderr[-3000:] + result.stdout[-1000:]


def test_drawing_a_full_hd_screen_is_fast():
    script = r"""
import time
from PySide6.QtGui import QGuiApplication
app = QGuiApplication([])
from osd_displayport import render
cells = tuple(tuple(0x30 + (r + c) % 40 for c in range(53)) for r in range(20))
render(53, 20, cells, "#ffe14d", "thick", 667, "auto", 36, "BTFL")  # glyphs made once
start = time.perf_counter()
for _ in range(10):
    render(53, 20, cells, "#ffe14d", "thick", 667, "auto", 36, "BTFL")
took = (time.perf_counter() - start) / 10
assert took < 0.05, took
print("ok", took)
"""
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen")
    result = subprocess.run(
        [sys.executable, "-c", script], cwd=HERE, capture_output=True, text=True, env=env, timeout=120
    )
    assert result.returncode == 0, result.stderr[-3000:]
