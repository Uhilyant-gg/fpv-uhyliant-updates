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


def write_userfont(folder):
    """A Walksnail-style userfont folder with one font (BTFL_TEST, 24×36 and 36×54) and its font_update.ini."""
    from PySide6.QtGui import QGuiApplication

    QGuiApplication.instance() or QGuiApplication([])
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    _sheet_png(folder / "WS_BTFL_TEST_24.png", 24, 36)
    _sheet_png(folder / "WS_BTFL_TEST_36.png", 36, 54)
    ini = folder / "font_update.ini"
    ini.write_text(
        "[config]\ncount=1\n1=BTFL_TEST\n\n[BTFL_TEST]\nimgname_720=WS_BTFL_TEST_24.png\n"
        "imgname_1080=WS_BTFL_TEST_36.png\nfont_width_720=24\nfont_height_720=36\nfont_width_1080=36\n"
        "font_height_1080=54\n",
        encoding="utf-8",
    )
    return ini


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
    assert not list(osd_fonts.FONT_DIR.rglob("*.ttf")), "no look-alike TTF fonts any more"


def test_auto_takes_the_controllers_own_font_hd_on_an_hd_grid():
    assert osd_fonts.resolve("auto", "BTFL", 53)[0] == "hdzero-btfl"
    assert osd_fonts.resolve("auto", "BTFL", 30)[0] == "bf-default"
    assert osd_fonts.resolve("auto", "INAV", 53)[0] == "hdzero-inav"
    assert osd_fonts.resolve("auto", "ARDU", 30)[0] == "ardu-clarity"
    assert osd_fonts.resolve("auto", "", 30)[0] == "bf-default", "unknown: Betaflight's"
    assert osd_fonts.resolve("user-gone", "INAV", 30)[0] == "inav-default", "a removed own font: auto"
    assert osd_fonts.resolve("bf-bold", "ARDU", 53)[0] == "bf-bold", "a chosen font is kept"
    sheets = osd_fonts.resolve("hdzero-btfl")[2]
    assert osd_fonts.pick(sheets, 30)[2] == 36 and osd_fonts.pick(sheets, 60)[2] == 54


def test_the_look_is_checked():
    look = osd_fonts.validate_look({"font": "user-x", "color": "font", "outline": "thick", "opacity": 2})
    assert look == {**osd_fonts.DEFAULT_LOOK, "font": "user-x", "outline": "thick", "opacity": 1.0}
    for bad in ({"font": "../x"}, {"color": "pink"}, {"outline": "black"}, {"opacity": True}, []):
        try:
            osd_fonts.validate_look(bad)
            raise AssertionError(bad)
        except ValueError:
            pass
    assert osd_fonts.color_of({"color": "font"}) == "font" and osd_fonts.color_of({"color": "red"}) == "#ff4d4d"


def test_guess_the_firmware_of_a_font_file():
    assert osd_fonts.guess_fc("WS_BFx4_Sphere_24") == "BTFL"
    assert osd_fonts.guess_fc("font_inav_hd") == "INAV"
    assert osd_fonts.guess_fc("WS_APC_Europa") == "ARDU" and osd_fonts.guess_fc("ARDU_FLY") == "ARDU"
    assert osd_fonts.guess_fc("font_btfl") == "BTFL" and osd_fonts.guess_fc("nice") == ""


def test_import_a_userfont_folder_files_and_remove(tmp_path):
    osd_fonts.set_user_dir(tmp_path / "data")
    try:
        ini = write_userfont(tmp_path / "sd" / "userfont")
        added, errors = osd_fonts.import_paths([ini.parent])  # the folder: through its ini
        assert added == ["BTFL_TEST"] and errors == []
        stored = tmp_path / "data" / "user-btfl-test"
        assert sorted(p.name for p in stored.iterdir()) == ["WS_BTFL_TEST_24.png", "WS_BTFL_TEST_36.png"]
        own = [f for f in osd_fonts.catalogue() if f["own"]]
        assert own == [{"value": "user-btfl-test", "label": "Свій: BTFL_TEST", "fc": "BTFL", "own": True}]
        font_id, fc, sheets = osd_fonts.resolve("user-btfl-test", "BTFL", 53)
        assert (font_id, fc, [s[2] for s in sheets]) == ("user-btfl-test", "BTFL", [36, 54])
        # loose files: msp-osd pair = one font, a .mcm, and something that is no font
        _sheet_png(tmp_path / "font_inav.png", 36, 54, 512, columns=2)
        _sheet_png(tmp_path / "font_inav_hd.png", 24, 36, 512, columns=2)
        _mcm(tmp_path / "my.mcm")
        (tmp_path / "notes.txt").write_text("x")
        (tmp_path / "broken.png").write_bytes(b"x")
        added, errors = osd_fonts.import_paths(
            [tmp_path / n for n in ("font_inav.png", "font_inav_hd.png", "my.mcm", "notes.txt", "broken.png")]
        )
        assert sorted(added) == ["font_inav", "my"], added
        assert any("notes.txt" in e for e in errors) and any("broken.png" in e for e in errors), errors
        assert osd_fonts.font_fc("user-font-inav") == "INAV"
        assert osd_fonts.remove("user-btfl-test") and not stored.exists()
        assert not osd_fonts.remove("user-btfl-test") and not osd_fonts.remove("bf-default")
    finally:
        osd_fonts.set_user_dir(None)


DRAW = r"""
import sys
from pathlib import Path
from PySide6.QtGui import QGuiApplication
app = QGuiApplication([])
import osd_fonts
from osd_displayport import render
from test_osd_fonts import write_userfont

tmp = Path(sys.argv[1])
osd_fonts.set_user_dir(tmp / "data")
write_userfont(tmp / "sd")
added, errors = osd_fonts.import_paths([tmp / "sd" / "font_update.ini"])
assert added == ["BTFL_TEST"], (added, errors)

# Each cell is the glyph of its code: code 9 = a white bar 10 px wide (24×36 sheet at a 36 px cell).
cells = ((0x09, 0, 0x14),)
image = render(3, 1, cells, "font", "font", 667, "user-btfl-test", 36, "BTFL")
assert (image.width(), image.height()) == (3 * 24, 36), (image.width(), image.height())
def bar(img, cell, y=10, w=24):
    return [x for x in range(cell * w, (cell + 1) * w) if img.pixelColor(x, y).alpha() > 200]
assert len(bar(image, 0)) == 10 and bar(image, 1) == [] and len(bar(image, 2)) == 21, (bar(image, 0), bar(image, 2))
# the bigger sheet for a bigger cell on the screen
big = render(3, 1, cells, "font", "font", 667, "user-btfl-test", 60, "BTFL")
assert big.height() == 54 and len(bar(big, 0, 10, 36)) == 10
# tint: the white takes the ink, the black edge stays black
red = render(1, 1, ((0x09,),), "#ff0000", "font", 667, "user-btfl-test", 36, "BTFL")
c = red.pixelColor(6, 10)
assert c.red() > 240 and c.green() < 15 and c.blue() < 15, c.name()
edge = red.pixelColor(6, 2 + 18)
assert edge.alpha() > 240 and edge.red() < 15, edge.name()
# «thick» adds a dark surround, «box» a dark box behind a run
plain = render(1, 1, ((0x09,),), "font", "font", 667, "user-btfl-test", 36, "BTFL")
thick = render(1, 1, ((0x09,),), "font", "thick", 667, "user-btfl-test", 36, "BTFL")
assert plain.pixelColor(11, 10).alpha() == 0 and thick.pixelColor(11, 10).alpha() > 200
box = render(1, 1, ((0x09,),), "font", "box", 667, "user-btfl-test", 36, "BTFL")
assert box.pixelColor(20, 30).alpha() > 100 and plain.pixelColor(20, 30).alpha() == 0
# a narrow cell: the glyph is smaller as a whole, centred
narrow = render(1, 1, ((0x17,),), "font", "font", 250, "user-btfl-test", 36, "BTFL")
assert narrow.width() == 9 and len(bar(narrow, 0, 14, 9)) == 9 and bar(narrow, 0, 8, 9) == [], "smaller in height too"
# blank cells draw nothing; an INAV page-1 code takes glyph 256+ only in a 512 font, else the same code
assert render(2, 1, ((0x20, 0),), "font", "font", 667, "user-btfl-test", 36, "BTFL").pixelColor(5, 10).alpha() == 0
same = render(1, 1, ((0x109,),), "font", "font", 667, "user-btfl-test", 36, "BTFL")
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
