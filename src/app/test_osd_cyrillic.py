"""Ukrainian capitals in the controllers' OSD fonts (owner 2026-12-11: «українізуй осд станції»)."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtGui import QGuiApplication

import osd_cyrillic
import osd_displayport
import osd_fonts

ALPHABET = "АБВГҐДЕЄЖЗИІЇЙКЛМНОПРСТУФХЦЧШЩЬЮЯ"


@pytest.fixture(scope="module", autouse=True)
def app():
    return QGuiApplication.instance() or QGuiApplication([])


def test_codes_use_latin_look_alikes_and_draw_the_rest():
    assert osd_cyrillic.codes("вис") == (ord("B"), osd_cyrillic.SYNTH_BASE + ord("И"), ord("C"))
    assert osd_cyrillic.codes("16.4В") == tuple(b"16.4B")
    assert osd_cyrillic.codes("зв’язок")[2] == ord("'")
    assert osd_cyrillic.codes("a☺b") == (ord("A"), ord("B"))  # nothing the fonts cannot draw
    assert len(osd_cyrillic.codes(ALPHABET)) == len(ALPHABET)


@pytest.mark.parametrize("font_id", sorted(osd_fonts.BUILTIN))
def test_every_ukrainian_capital_is_drawn_in_every_font(font_id):
    _id, _fc, sheets = osd_fonts.resolve(font_id)
    for path, gw, gh in sheets:
        sheet = osd_fonts.read_sheet(path, gw, gh)
        assert sheet is not None
        for letter in sorted(osd_cyrillic.DRAWN):
            glyph = osd_cyrillic.glyph(sheet, path, letter)
            assert glyph is not None, (font_id, letter)
            assert (glyph.width(), glyph.height()) == (sheet.gw, sheet.gh), (font_id, letter)
            ink = sum(
                1 for y in range(glyph.height()) for x in range(glyph.width()) if glyph.pixelColor(x, y).alpha() > 128
            )
            assert ink > sheet.gw * sheet.gh // 20, (font_id, letter, ink)


def test_a_ukrainian_line_is_drawn_whole():
    cells = osd_displayport.text_cells("МОТОРИ ВИМК")
    image = osd_displayport.render(len(cells), 1, (cells,), font="hdzero-btfl", cell_px=36)
    assert image.width() == len("МОТОРИ ВИМК") * osd_displayport.cell_width(600, 36)
    # «И» (drawn) has about as much ink as «К» (the font's own K): the same weight.
    w = osd_displayport.cell_width(600, 36)

    def ink(col):
        return sum(
            1
            for y in range(image.height())
            for x in range(col * w, (col + 1) * w)
            if image.pixelColor(x, y).alpha() > 200
        )

    assert 0.6 < ink(5) / ink(10) < 1.6  # И vs К
