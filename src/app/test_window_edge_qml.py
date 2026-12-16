"""The flight screen's windows (owner 2026-12-16): a locked window has no outline, an unlocked one a thin line only
under the mouse (gone 2 s after it left); a resized video window takes its picture's shape unless Shift is held."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

import window_layout as wl
from test_extra_windows import make

WIDE = 1200 / 600
FOUR_THREE = 4 / 3


def ratio_of(rect, aspect=WIDE):
    return rect[2] * aspect / rect[3]


def test_a_dragged_side_edge_keeps_the_width_and_the_height_follows():
    out = wl.keep_aspect((0.2, 0.2, 0.3, 0.2), FOUR_THREE, "r", [], WIDE)
    assert out == pytest.approx((0.2, 0.2, 0.3, 0.45))


def test_a_dragged_bottom_edge_keeps_the_height():
    out = wl.keep_aspect((0.2, 0.2, 0.5, 0.3), FOUR_THREE, "b", [], WIDE)
    assert out[1] == pytest.approx(0.2) and out[3] == pytest.approx(0.3)
    assert ratio_of(out) == pytest.approx(FOUR_THREE)


def test_a_dragged_corner_shrinks_to_the_picture_and_stays():
    out = wl.keep_aspect((0.2, 0.2, 0.4, 0.3), FOUR_THREE, "rb", [], WIDE)
    assert ratio_of(out) == pytest.approx(FOUR_THREE)
    assert out[2] <= 0.4 and out[3] <= 0.3 + 1e-9, "never larger than what was dragged"
    assert (out[0] + out[2], out[1] + out[3]) == pytest.approx((0.6, 0.5)), "the dragged corner"


def test_a_window_at_the_screen_edge_stays_there():
    out = wl.keep_aspect((0.6, 0.6, 0.4, 0.4), FOUR_THREE, "lt", [], WIDE)
    assert (out[0] + out[2], out[1] + out[3]) == pytest.approx((1.0, 1.0))


def test_it_never_grows_over_a_neighbour():
    below = (0.0, 0.45, 1.0, 0.5)
    out = wl.keep_aspect((0.2, 0.2, 0.3, 0.2), FOUR_THREE, "r", [below], WIDE)
    assert out[3] <= 0.2 + 1e-9 and ratio_of(out) == pytest.approx(FOUR_THREE)


def test_the_runtime_snaps_to_the_picture_unless_shift_was_held(tmp_path):
    rt, _ = make(tmp_path)
    rt.setAspect(WIDE)
    i = rt.open("thermal")
    rt.setLocked(i, False)
    rt.finishResize(i, 0.2, 0.2, 0.3, 0.2, FOUR_THREE, "r", False)
    assert rt.windows[i]["h"] == pytest.approx(0.45)
    rt.finishResize(i, 0.2, 0.2, 0.3, 0.2, FOUR_THREE, "r", True)
    assert rt.windows[i]["h"] == pytest.approx(0.2)
    rt.fitPicture(i, FOUR_THREE)
    assert rt.windows[i]["h"] == pytest.approx(0.2), "a free shape stays"
    again, _ = make(tmp_path)
    again.restoreSession()
    assert again.windows[0]["free"] is True


def test_a_locked_window_of_another_shape_is_fitted_to_its_picture(tmp_path):
    rt, _ = make(tmp_path)
    rt.setAspect(WIDE)
    i = rt.open("thermal")
    w = rt.windows[i]["w"]
    rt.fitPicture(i, FOUR_THREE)
    assert rt.windows[i]["w"] == pytest.approx(w) and rt.windows[i]["h"] == pytest.approx(
        w * WIDE / FOUR_THREE, abs=1e-5
    )


SCRIPT = r"""
import os, sys, tempfile, time
from pathlib import Path
from PySide6.QtCore import QObject, QPoint, Qt, QUrl, Signal
from PySide6.QtGui import QGuiApplication, QImage
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuick import QQuickItem  # noqa: F401
from PySide6.QtTest import QTest

app = QGuiApplication(sys.argv)
import low_latency_player  # noqa: F401
from extra_windows import ExtraWindowsRuntime

class Devices(QObject):
    changed = Signal()
    activeId = ""
    activeStreams = []

class Workspace(QObject):
    changed = Signal()
    state = {}

rt = ExtraWindowsRuntime(Devices(), Workspace(), Path(tempfile.mkdtemp()) / "w.json")
rt.setDemo(True)
engine = QQmlApplicationEngine()
ctx = engine.rootContext()
ctx.setContextProperty("extraWindows", rt)
ctx.setContextProperty("station", {"videoSharpen": False, "osdSourceMode": "station", "osdFontColor": "white",
    "osdOutline": True, "alertThresholds": {}, "osdElements": {}, "osdEnabledElements": [], "osdPosition": "",
    "osdMarks": [], "osdOpacity": 1, "osdScale": 1})
engine.loadData(b'''
import QtQuick
import QtQuick.Window
Window {
 width: 1200; height: 600; visible: true
 Item {
  anchors.fill: parent
  onWidthChanged: extraWindows.setAspect(width / height)
  onHeightChanged: extraWindows.setAspect(width / height)
  Repeater {
   model: 3
   ExtraVideoWindow { slot: index; win: extraWindows.windows[index] || ({}); baseZ: 30 + index * 4 }
  }
 }
}
''', QUrl.fromLocalFile(str(Path.cwd() / "probe.qml")))
assert engine.rootObjects(), "the windows load"
window = engine.rootObjects()[0]
photo = QImage("setup-field-thermal.jpg")
ratio = photo.width() / photo.height()

def pump(seconds=0.2):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        app.processEvents(); time.sleep(0.01)

def find(name, item=None):
    item = item or window.contentItem()
    if item.objectName() == name:
        return item
    for child in item.childItems():
        found = find(name, child)
        if found is not None:
            return found
    return None

def box(i):
    f = find("extraWindowFrame%d" % i)
    return f.x(), f.y(), f.width(), f.height()

def drag(a, b, modifiers=Qt.NoModifier):
    a, b = QPoint(int(a[0]), int(a[1])), QPoint(int(b[0]), int(b[1]))
    QTest.mouseMove(window, a); pump(0.1)
    QTest.mousePress(window, Qt.LeftButton, modifiers, a); pump(0.05)
    for k in range(1, 11):
        QTest.mouseMove(window, QPoint(a.x() + (b.x() - a.x()) * k // 10, a.y() + (b.y() - a.y()) * k // 10)); pump(0.02)
    QTest.mouseRelease(window, Qt.LeftButton, modifiers, b); pump(0.4)

def shape(i):
    return box(i)[2] / box(i)[3]

pump(0.4)
a = rt.open("demo-thermal")
pump(0.8)
border = find("extraEdge%dBorder" % a)
assert abs(shape(a) - ratio) < 0.02, ("no bands from the start", shape(a), ratio)

def over():
    x, y, w, h = box(a)
    QTest.mouseMove(window, QPoint(int(x + w / 2), int(y + h / 2))); pump(0.4)

def away():
    QTest.mouseMove(window, QPoint(5, 595)); pump(0.3)

# Locked: no outline, also under the mouse.
over()
assert border.opacity() == 0, "locked: no border"
rt.setLocked(a, False); pump(0.4)
away(); pump(2.6)
assert border.opacity() == 0, "unlocked, mouse away: no border"
over()
assert border.opacity() == 1, "unlocked, under the mouse"
away()
assert border.opacity() == 1, "still there just after the mouse left"
pump(2.4)
assert border.opacity() == 0, "gone 2 s later"

# A resize snaps to the picture's shape; the dragged edge stays.
x, y, w, h = box(a)
drag((x + 2, y + h / 2), (x - 148, y + h / 2))
nx, ny, nw, nh = box(a)
assert nw > w + 130 and abs(nw / nh - ratio) < 0.02 and abs(nx + nw - x - w) < 1, (box(a), (x, y, w, h))
# Shift keeps the free shape, and it stays.
x, y, w, h = box(a)
drag((x + w / 2, y + h - 2), (x + w / 2, y + h + 118), Qt.ShiftModifier)
assert box(a)[3] > h + 100 and abs(box(a)[2] - w) < 1, (box(a), (w, h))
pump(0.5)
assert abs(box(a)[2] - w) < 1 and rt.windows[a]["free"] is True
# Without Shift again: the picture's shape.
x, y, w, h = box(a)
drag((x + 2, y + h / 2), (x + 62, y + h / 2))
assert abs(shape(a) - ratio) < 0.02 and rt.windows[a]["free"] is False, box(a)
print("ok", flush=True)
os._exit(0)
"""


def test_the_outline_and_the_shape_of_a_window_on_screen():
    env = dict(os.environ, QT_QUICK_BACKEND="software")
    env.setdefault("QT_QPA_PLATFORM", "offscreen")
    result = subprocess.run(
        [sys.executable, "-c", SCRIPT],
        cwd=Path(__file__).resolve().parent,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode == 0 and "ok" in result.stdout, result.stdout[-3000:] + result.stderr[-3000:]
