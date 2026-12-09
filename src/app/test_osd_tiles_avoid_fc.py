"""«OSD польотника + OSD станції»: the station's tiles never lie over the controller's own OSD elements (owner, live
test 2026-12-09: «ALT …M» over the FC's battery, «0KM» over its voltage, home distance over «NO FIX SATS 0»)."""

import os
import subprocess
import sys
from pathlib import Path

from osd_displayport import ATTR_BLINK, DisplayPortScreen
from test_osd_displayport import Clock, betaflight_frame, write

HERE = Path(__file__).resolve().parent


def test_busy_looks_only_at_the_part_asked_and_counts_a_blinking_cell_always():
    screen = DisplayPortScreen(Clock())
    screen.set_canvas(30, 16)
    betaflight_frame(screen, [write(0, 0, b"16.4V"), write(15, 20, b"SATS", ATTR_BLINK)])
    assert screen.busy(0, 0, 0.2, 0.1)  # «16.4V» top-left
    assert not screen.busy(0.5, 0.3, 0.9, 0.6)  # the middle is empty
    screen._blink_on = False  # the blinking «SATS» in its off half: still taken (no tile jumps with the blink)
    assert screen.busy(20 / 30, 15 / 16, 1, 1)
    assert not screen.busy(-1, -1, -0.5, -0.5)  # outside the grid


SCRIPT = r"""
import sys
from PySide6.QtCore import QEventLoop, QTimer, QUrl
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlComponent, QQmlEngine
from PySide6.QtQuick import QQuickWindow

app = QGuiApplication([])
from test_osd_displayport import Clock, DisplayPortScreen, betaflight_frame, write

def wait(ms):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()

W, H, COLS, ROWS = 1280, 720, 30, 16
screen = DisplayPortScreen(Clock())
screen.set_canvas(COLS, ROWS)
engine = QQmlEngine()
component = QQmlComponent(engine, QUrl.fromLocalFile(sys.argv[1]))
overlay = component.create()
assert overlay is not None, [e.toString() for e in component.errors()]
window = QQuickWindow()
overlay.setParentItem(window.contentItem())
window.resize(W, H); overlay.setWidth(W); overlay.setHeight(H)
overlay.setProperty("telemetry", {"connected": True, "armed": False, "flightMode": "ACRO", "batteryVoltage": 16.1,
                                  "gpsFix": 3, "altitude": 12, "groundSpeed": 3, "heading": 90, "homeDistance": 40})
overlay.setProperty("fcColumns", COLS)
overlay.setProperty("fcRows", ROWS)
window.show()
wait(50)

def tiles():
    return {c.objectName()[4:]: c for c in overlay.childItems()
            if c.property("osdTile") is True and c.isVisible()}

before = {n: (t.x(), t.y(), t.width(), t.height()) for n, t in tiles().items()}
assert "altitude" in before and "battery" in before, sorted(before)

def cells(rect):
    x, y, w, h = rect
    cw, ch = W / COLS, H / ROWS
    pad_x, pad_y = 9, 7
    return [(r, c) for r in range(int((y + pad_y) // ch), int(-(-(y + h - pad_y) // ch)))
            for c in range(int((x + pad_x) // cw), int(-(-(x + w - pad_x) // cw)))]

# The controller draws on every cell the station's tiles take now (as on the owner's screen).
used = sorted({cell for rect in before.values() for cell in cells(rect)})
betaflight_frame(screen, [write(r, c, [0x58]) for r, c in used])
overlay.setProperty("fcScreen", screen)
overlay.setProperty("fcActive", True)

# «Тільки OSD станції» / «OSD як на польотнику»: nothing moves (no tiles there or no controller OSD shown).
overlay.setProperty("source", "station")
wait(700)
assert {n: (t.x(), t.y()) for n, t in tiles().items()} == {n: r[:2] for n, r in before.items()}

overlay.setProperty("source", "both")
wait(700)
after = {n: (t.x(), t.y(), t.width(), t.height()) for n, t in tiles().items()}
for name, rect in after.items():
    assert not any(cell in used for cell in cells(rect)), (name, rect, before[name])
    assert 0 <= rect[0] and rect[0] + rect[2] <= W and 0 <= rect[1] and rect[1] + rect[3] <= H, (name, rect)
names = sorted(after)
for i, a in enumerate(names):
    for b in names[i + 1:]:
        ra, rb = after[a], after[b]
        assert not (ra[0] < rb[0] + rb[2] and ra[0] + ra[2] > rb[0] and ra[1] < rb[1] + rb[3] and ra[1] + ra[3] > rb[1]), (a, b)
# Nearby: a tile moves only a few cells away, not across the screen.
for name, rect in after.items():
    assert abs(rect[0] - before[name][0]) <= 10 * W / COLS and abs(rect[1] - before[name][1]) <= 8 * H / ROWS, name

# Back to «Тільки OSD станції»: every tile at its own place again.
overlay.setProperty("source", "station")
wait(100)
assert {n: (t.x(), t.y()) for n, t in tiles().items()} == {n: r[:2] for n, r in before.items()}
if len(sys.argv) > 2:
    overlay.setProperty("source", "both")
    wait(700)
    window.grabWindow().save(sys.argv[2])
print("ok")
"""


def test_station_tiles_step_off_the_controllers_osd_only_in_both_mode():
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software")
    result = subprocess.run(
        [sys.executable, "-c", SCRIPT, str(HERE / "OsdOverlay.qml")],
        cwd=HERE,
        env=env,
        capture_output=True,
        text=True,
        timeout=90,
    )
    assert result.returncode == 0, result.stderr + result.stdout
