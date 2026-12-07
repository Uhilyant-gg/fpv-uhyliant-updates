from PySide6.QtCore import QCoreApplication

from msp_runtime import MspRuntime
from osd_displayport import DRAW, MSP_DISPLAYPORT, MSP_OSD_CANVAS, OPTIONS, RELEASE, WRITE, CLEAR, DisplayPortScreen

APP = QCoreApplication.instance() or QCoreApplication([])


def frame(payload, command=MSP_DISPLAYPORT):
    size = len(payload)
    check = size ^ command
    for b in payload:
        check ^= b
    return b"$M>" + bytes([size, command]) + payload + bytes([check])


class Clock:
    t = 0.0

    def __call__(self):
        return self.t


def test_screen_is_drawn_from_clear_write_draw():
    clock = Clock()
    screen = DisplayPortScreen(clock)
    screen.handle(bytes([CLEAR]))
    screen.handle(bytes([WRITE, 1, 2, 0]) + b"14.8" + bytes([0x06]))
    screen.handle(bytes([WRITE, 15, 0, 0]) + bytes([0x9C]) + b"01:23")
    assert screen.lines == [], "nothing shows before the controller draws"
    screen.handle(bytes([DRAW]))
    assert screen.active and screen.lines[1] == "  14.8V" and screen.lines[15] == "✈01:23"
    clock.t = 10
    assert not screen.active and screen.lines == [], "an old screen is not shown as live"


def test_hd_resolution_and_writes_past_the_edge_are_cut():
    screen = DisplayPortScreen(Clock())
    screen.handle(bytes([OPTIONS, 0, 4]))  # INAV: 4 = 53x20 (Avatar / Betaflight HD)
    assert (screen.columns, screen.rows) == (53, 20)
    screen.handle(bytes([WRITE, 30, 0, 0]) + b"x")  # row outside the grid
    screen.handle(bytes([WRITE, 0, 50, 0]) + b"ABCDEF")
    screen.handle(bytes([DRAW]))
    assert screen.lines[0].strip() == "ABC" and len(screen.lines) == 20


def test_msp_stream_feeds_the_screen():
    rt = MspRuntime(Clock())
    rt.feed(frame(bytes([CLEAR])) + frame(bytes([WRITE, 0, 0, 0]) + b"ACRO") + frame(bytes([DRAW])))
    assert rt.displayport.lines[0] == "ACRO"


def write(row, col, codes, attr=0):
    return bytes([WRITE, row, col, attr]) + bytes(codes)


def betaflight_frame(screen, writes):
    """Betaflight's real order: clear, the elements, draw (no OPTIONS: it never announces its canvas)."""
    screen.handle(bytes([CLEAR]))
    for w in writes:
        screen.handle(w)
    screen.handle(bytes([DRAW]))


def test_betaflight_symbols_take_one_cell_each_and_keep_their_columns():
    screen = DisplayPortScreen(Clock())
    screen.set_variant("BTFL")
    betaflight_frame(
        screen,
        [
            write(0, 0, [0x97, 0x90] + list(b"16.4") + [0x06]),  # main battery, full icon, 16.4 V
            write(1, 0, list(b"1234") + [0x07] + list(b"X")),  # 1234 mAh: the unit is ONE cell
            write(2, 0, [0x01] + list(b"99")),  # RSSI
            write(3, 0, [0x7B] + list(b"100")),  # LQ
            write(4, 0, [0x1E, 0x1F] + list(b"12")),  # satellites (two cells)
            write(5, 0, [0x11, 0x68, 0x60, 0x64, 0x6C] + list(b"120") + [0x0C]),  # home, N S E W arrows
            write(6, 0, [0x70] + list(b"45") + [0x9E]),  # speed km/h
            write(7, 0, [0x7F] + list(b"12") + [0x0C]),  # altitude m
            write(8, 0, [0x9C] + list(b"01:23")),  # flight time
            write(9, 0, [0x89] + list(b"50.4501") + [0x98] + list(b"30.5234")),
            write(10, 0, [0x72, 0x73, 0x74]),  # crosshair
            write(11, 0, [0x80, 0x84, 0x88]),  # horizon line: top, middle, bottom of the cell
            write(12, 0, [0xA0, 0xA1]),  # logo: nothing
        ],
    )
    lines = screen.lines
    assert lines[0] == "▮█16.4V"
    assert lines[1] == "1234mAhX", "mAh is one cell: X stays in column 5"
    assert lines[2] == "RS99" and lines[3] == "LQ100" and lines[4] == "SAT 12", "the icon takes its two cells"
    assert lines[5] == "⌂↑↓→←120m", "Betaflight's arrows start at south"
    assert lines[6] == "»45km/h" and lines[7] == "↥12m" and lines[8] == "✈01:23"
    assert lines[9] == "LAT50.4501LON30.5234"
    assert lines[10] == "─✛─" and lines[11] == "⎺─⎽"
    assert lines[12] == ""
    _, _, cells = screen.picture()
    assert cells[1][:6] == ("1", "2", "3", "4", "mAh", "X")


def test_inav_font_page_1_is_codes_256_to_511():
    screen = DisplayPortScreen(Clock())
    screen.set_variant("INAV")
    betaflight_frame(
        screen,
        [
            write(0, 0, [0x3C, 0x40, 0x44, 0x48], attr=1),  # page 1: arrows up, right, down, left
            write(1, 0, [0x3C], attr=0),  # page 0: plain «<»
            write(2, 0, [0x66], attr=1),  # page 1: crosshair centre
            write(3, 0, [0x1F] + list(b"16.4") + [0x99], attr=0),  # INAV's own volt / mAh codes
        ],
    )
    assert screen.lines[:4] == ["↑→↓←", "<", "✛", "V16.4mAh"]


def test_betaflight_font_page_only_colours_the_same_symbol():
    screen = DisplayPortScreen(Clock())
    screen.set_variant("BTFL")
    betaflight_frame(screen, [write(0, 0, [0x06] + list(b"LOW"), attr=3)])  # «critical» font bank
    assert screen.lines[0] == "VLOW"


def test_ardupilot_font_and_its_resolution_numbers():
    screen = DisplayPortScreen(Clock())
    screen.set_variant("ARDU")
    screen.handle(bytes([OPTIONS, 0, 3]))  # ArduPilot OSD_TXT_RES 3 = 53x20
    assert (screen.columns, screen.rows) == (53, 20)
    betaflight_frame(screen, [write(0, 0, [0x60, 0x64] + list(b"12") + [0xB9] + [0xA1])])
    assert screen.lines[0] == "↑→12mkm/h", "ArduPilot's arrows start at up"
    screen.handle(bytes([OPTIONS, 0, 2]))
    assert (screen.columns, screen.rows) == (60, 22)


def test_the_variant_arriving_after_options_reads_them_again():
    screen = DisplayPortScreen(Clock())
    screen.handle(bytes([OPTIONS, 0, 3]))
    assert (screen.columns, screen.rows) == (60, 22), "INAV's numbering until told"
    screen.set_variant("ARDU")
    assert (screen.columns, screen.rows) == (53, 20)


def test_blink_bit_blinks_on_the_picture_only():
    screen = DisplayPortScreen(Clock())
    betaflight_frame(screen, [write(0, 0, list(b"BAT"), attr=0x40), write(1, 0, list(b"ACRO"))])
    assert screen.lines[:2] == ["BAT", "ACRO"]
    _, _, cells = screen.picture()
    assert cells[0][:3] == ("B", "A", "T")
    screen._blink()  # the 250 ms tick: off half
    _, _, cells = screen.picture()
    assert cells[0][:3] == ("", "", "") and cells[1][:4] == ("A", "C", "R", "O")
    screen._blink()
    assert screen.picture()[2][0][:3] == ("B", "A", "T")


def test_blinking_redraws_four_times_a_second_and_never_more_than_15():
    from PySide6.QtCore import QEventLoop, QTimer

    clock = Clock()
    screen = DisplayPortScreen(clock)
    betaflight_frame(screen, [write(0, 0, list(b"LOW BAT"), attr=0x40)])
    start = screen.published
    loop = QEventLoop()
    QTimer.singleShot(1000, loop.quit)
    loop.exec()
    told = screen.published - start
    assert 3 <= told <= 15, told
    screen.handle(bytes([RELEASE]))


def test_betaflight_hd_canvas_grows_without_wiping_the_screen():
    screen = DisplayPortScreen(Clock())
    screen.set_variant("BTFL")
    screen.handle(bytes([CLEAR]))
    screen.handle(write(0, 0, list(b"ACRO")))
    assert (screen.columns, screen.rows) == (30, 16)
    screen.handle(write(19, 45, list(b"12.6") + [0x06]))  # Betaflight HD: no OPTIONS, the write tells it
    screen.handle(bytes([DRAW]))
    assert (screen.columns, screen.rows) == (53, 20)
    assert screen.lines[0] == "ACRO", "what was drawn stays"
    assert screen.lines[19].strip() == "12.6V" and screen.lines[19].index("1") == 45
    screen.handle(write(21, 55, list(b"X")))
    assert (screen.columns, screen.rows) == (60, 22)
    screen.handle(write(200, 200, list(b"X")))  # a broken packet does not grow it further
    assert (screen.columns, screen.rows) == (60, 22)
    screen.handle(bytes([CLEAR]))
    assert (screen.columns, screen.rows) == (60, 22), "every frame's clear keeps the canvas"


def test_repeated_options_do_not_reset_the_grid():
    screen = DisplayPortScreen(Clock())
    screen.set_variant("ARDU")
    screen.handle(bytes([OPTIONS, 0, 3]))
    screen.handle(bytes([CLEAR]))
    screen.handle(write(0, 0, list(b"LOITER")))
    screen.handle(bytes([OPTIONS, 0, 3]))  # ArduPilot sends it before every clear
    screen.handle(bytes([DRAW]))
    assert screen.lines[0] == "LOITER"


def test_msp_runtime_tells_the_screen_its_firmware_and_canvas():
    rt = MspRuntime(Clock())
    rt.feed(frame(b"INAV", command=2))
    rt.feed(frame(bytes([50, 18]), command=MSP_OSD_CANVAS))
    assert (rt.displayport.columns, rt.displayport.rows) == (50, 18)
    rt.feed(frame(bytes([CLEAR])) + frame(write(0, 0, [0x3C], attr=1)) + frame(bytes([DRAW])))
    assert rt.displayport.lines[0] == "↑"
