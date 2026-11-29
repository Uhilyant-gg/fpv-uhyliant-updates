from PySide6.QtCore import QCoreApplication

from msp_runtime import MspRuntime
from osd_displayport import DRAW, MSP_DISPLAYPORT, OPTIONS, WRITE, CLEAR, DisplayPortScreen

APP = QCoreApplication.instance() or QCoreApplication([])


def frame(payload):
    size = len(payload)
    check = size ^ MSP_DISPLAYPORT
    for b in payload:
        check ^= b
    return b"$M>" + bytes([size, MSP_DISPLAYPORT]) + payload + bytes([check])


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
    screen.handle(bytes([OPTIONS, 0, 3]))
    assert (screen.columns, screen.rows) == (53, 20)
    screen.handle(bytes([WRITE, 30, 0, 0]) + b"x")  # row outside the grid
    screen.handle(bytes([WRITE, 0, 50, 0]) + b"ABCDEF")
    screen.handle(bytes([DRAW]))
    assert screen.lines[0].strip() == "ABC" and len(screen.lines) == 20


def test_msp_stream_feeds_the_screen():
    rt = MspRuntime(Clock())
    rt.feed(frame(bytes([CLEAR])) + frame(bytes([WRITE, 0, 0, 0]) + b"ACRO") + frame(bytes([DRAW])))
    assert rt.displayport.lines[0] == "ACRO"
