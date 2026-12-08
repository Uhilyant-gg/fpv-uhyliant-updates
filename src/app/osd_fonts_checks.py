"""The controller's OSD look (owner, 2026-12-08): every font draws every OSD sign, every look draws, never slower.

Run by test_osd_fonts.py in a process of its own (it needs a QGuiApplication; other tests make a QCoreApplication).
"""

import os
import time

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QGuiApplication, QRawFont  # noqa: E402

import osd_displayport  # noqa: E402
import osd_fonts  # noqa: E402
import osd_symbols  # noqa: E402

APP = QGuiApplication.instance() or QGuiApplication([])
osd_fonts.load()


def _all_signs():
    chars = {chr(c) for c in range(0x20, 0x7F)}
    for table in osd_symbols.TABLES.values():
        for sign in table.values():
            if sign and not sign.startswith((osd_symbols.HORIZON, osd_symbols.VERTICAL)):
                chars.update(sign)
    return sorted(chars)


def test_licences_lie_next_to_every_bundled_font():
    for spec in osd_fonts.FONTS.values():
        if spec[1]:
            assert (osd_fonts.FONT_DIR / spec[1]).is_file(), spec[1]
    for name in osd_fonts.FALLBACK_FILES:
        assert (osd_fonts.FONT_DIR / name).is_file(), name
    for _name, licence, file in osd_fonts.LICENCES:
        text = (osd_fonts.FONT_DIR / file).read_text(encoding="utf-8", errors="replace")
        assert "SIL OPEN FONT LICENSE" in text.upper() and licence == "SIL OFL 1.1"
    assert (osd_fonts.FONT_DIR / "LICENSES.md").is_file()


@pytest.mark.parametrize("font", list(osd_fonts.FONTS))
def test_every_font_has_every_betaflight_inav_ardupilot_sign(font):
    """No «empty box»: each sign is in the style's own font or in the bundled symbol fonts (system font only
    for Betaflight's Consolas, which the shared fonts back up)."""
    raws = [QRawFont(str(path), 36) for path in osd_fonts.files_for(font)]
    assert all(raw.isValid() for raw in raws)
    missing = [c for c in _all_signs() if not any(raw.supportsCharacter(ord(c)) for raw in raws)]
    assert not missing, (font, "".join(missing))


def test_qt_uses_the_bundled_families():
    for font in osd_fonts.FONTS:
        families = osd_fonts.families(font)
        assert "Noto Sans Symbols 2" in families and "Noto Sans Math" in families, families
    assert osd_fonts.families("segment")[0] == "DSEG14 Classic"
    assert osd_fonts.families("betaflight")[0] == "Consolas"


@pytest.mark.parametrize("font", list(osd_fonts.FONTS))
@pytest.mark.parametrize("color", list(osd_fonts.COLORS) + ["custom"])
@pytest.mark.parametrize("outline", osd_fonts.OUTLINES)
def test_every_look_draws_the_sample_screen(font, color, outline):
    ink = osd_fonts.color_of({"color": color, "custom": "#ff8800"})
    image = osd_displayport.render(30, 16, osd_displayport.sample_cells(), ink, outline, 28, font)
    assert (image.width(), image.height()) == (30 * 28, 16 * osd_displayport.CELL_H)
    # The battery sign's cell (row 0, col 23) has the ink; an empty cell stays clear.
    inked = [image.pixelColor(23 * 28 + x, y) for x in range(28) for y in range(36)]
    want = (int(ink[1:3], 16), int(ink[3:5], 16), int(ink[5:7], 16))
    assert any(
        p.alpha() > 200
        and abs(p.red() - want[0]) < 40
        and abs(p.green() - want[1]) < 40
        and abs(p.blue() - want[2]) < 40
        for p in inked
    ), (font, color, outline)
    assert image.pixelColor(5 * 28 + 14, 10 * 36 + 18).alpha() == 0
    box = [image.pixelColor(3 * 28, 13 * 36 + 3).alpha()]  # between «0» and «2», above them
    assert (box[0] > 0) == (outline == "box"), (outline, box)


def test_the_old_address_still_means_black_and_none():
    assert osd_displayport.look_from_address(["ffffff", "1", "600"])[1] == "black"
    assert osd_displayport.look_from_address(["ffffff", "0", "600"])[1] == "none"
    assert osd_displayport.look_from_address(["ffffff", "shadow", "600", "dji"])[1:] == ("shadow", 22, "dji")
    assert osd_displayport.look_from_address(["ffffff", "x", "600", "comic"])[3] == "betaflight"


def test_look_is_checked():
    assert osd_fonts.validate_look({}) == osd_fonts.DEFAULT_LOOK
    assert osd_fonts.validate_look({"opacity": 0.1})["opacity"] == 0.3
    assert osd_fonts.validate_look({"opacity": 2})["opacity"] == 1.0
    for bad in ({"font": "x"}, {"color": "pink"}, {"outline": "glow"}, {"custom": "#12345"}, {"opacity": "1"}):
        with pytest.raises(ValueError):
            osd_fonts.validate_look(bad)
    assert osd_fonts.color_of({"color": "custom", "custom": "#ABCDEF"}) == "#abcdef"


def _old_render(columns, rows, cells, color, cell_w):
    """The drawing before 2026-12-08 (Consolas, every outline drawn eight times), for the time comparison."""
    from PySide6.QtCore import QRectF, Qt
    from PySide6.QtGui import QColor, QFont, QFontMetricsF, QImage, QPainter

    image = QImage(columns * cell_w, rows * 36, QImage.Format_ARGB32_Premultiplied)
    image.fill(0)
    painter = QPainter(image)
    font = QFont("Consolas")
    font.setBold(True)
    font.setPixelSize(32)
    painter.setFont(font)
    metrics = QFontMetricsF(font)
    offsets = ((-2, 0), (2, 0), (0, -2), (0, 2), (-1, -1), (1, 1), (-1, 1), (1, -1))
    for row, line in enumerate(cells):
        for col, text in enumerate(line):
            if not text or text.startswith((osd_symbols.HORIZON, osd_symbols.VERTICAL)):
                continue
            width = max(21.0, metrics.horizontalAdvance(text))
            box = QRectF(col * cell_w + cell_w / 2 - width / 2, row * 36, width, 36)
            painter.setPen(QColor(0, 0, 0, 230))
            for dx, dy in offsets:
                painter.drawText(box.translated(dx, dy), Qt.AlignCenter, text)
            painter.setPen(QColor(color))
            painter.drawText(box, Qt.AlignCenter, text)
    painter.end()
    return image


def _ms(fn, n=20):
    fn()
    start = time.perf_counter()
    for _ in range(n):
        fn()
    return (time.perf_counter() - start) / n * 1000


def test_drawing_is_never_slower_than_before():
    cells = osd_displayport.sample_cells()
    before = _ms(lambda: _old_render(30, 16, cells, "#ffffff", 28))
    for font in osd_fonts.FONTS:
        for outline in osd_fonts.OUTLINES:
            now = _ms(lambda: osd_displayport.render(30, 16, cells, "#ffffff", outline, 28, font))
            assert now <= before * 1.1 + 0.5, (font, outline, now, before)
