"""The lock of the flight screen's windows (owner 2026-12-16): locked by default, dragging an edge changes no size;
unlocked, every edge and corner resizes into any shape; an edge sticks to the area's edge and to the next window."""

import os
import subprocess
import sys
from pathlib import Path

SCRIPT = r"""
import os, sys, tempfile, time
from pathlib import Path
from PySide6.QtCore import QObject, QPoint, Qt, QUrl, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuick import QQuickItem  # noqa: F401 (the window's contentItem)
from PySide6.QtTest import QTest

app = QGuiApplication(sys.argv)
import low_latency_player  # noqa: F401 - Uhyliant.Video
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

def drag(a, b, held=Qt.NoModifier):
    a, b = QPoint(int(a[0]), int(a[1])), QPoint(int(b[0]), int(b[1]))
    QTest.mouseMove(window, a); pump(0.1)
    QTest.mousePress(window, Qt.LeftButton, held, a); pump(0.05)
    for k in range(1, 11):
        QTest.mouseMove(window, QPoint(a.x() + (b.x() - a.x()) * k // 10, a.y() + (b.y() - a.y()) * k // 10)); pump(0.02)
    QTest.mouseRelease(window, Qt.LeftButton, held, b); pump(0.3)

def click(name):
    item = find(name)
    assert item is not None and item.isVisible(), name
    p = item.mapToScene(item.boundingRect().center()).toPoint()
    QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, p); pump(0.3)

pump(0.4)
a = rt.open("demo-thermal")
pump(0.5)
x, y, w, h = box(a)

# Locked (default): no handles; dragging the left edge only moves (or nothing), the size stays.
assert find("extraResize%d-l" % a) is None or not find("extraResize%d-l" % a).isVisible()
drag((x + 2, y + h / 2), (x - 150, y + h / 2))
assert abs(box(a)[2] - w) < 0.5 and abs(box(a)[3] - h) < 0.5, ("locked: same size", box(a), (w, h))
x, y, w, h = box(a)

# Unlock with the button.
QTest.mouseMove(window, QPoint(int(x + w / 2), int(y + h / 2))); pump(0.2)
click("extraLock%d" % a)
assert rt.windows[a]["locked"] is False

# With Shift (a free shape): the left edge alone makes it wider, not taller.
x, y, w, h = box(a)
drag((x + 2, y + h / 2), (x - 148, y + h / 2), Qt.ShiftModifier)
nx, ny, nw, nh = box(a)
assert nw > w + 130 and abs(nh - h) < 1 and abs((nx + nw) - (x + w)) < 1, (box(a), (x, y, w, h))
# The bottom edge alone: taller, not wider.
x, y, w, h = box(a)
drag((x + w / 2, y + h - 2), (x + w / 2, y + h + 118), Qt.ShiftModifier)
assert abs(box(a)[2] - w) < 1 and box(a)[3] > h + 100, box(a)
assert rt.windows[a]["h"] is not None
# The corner: to within a few pixels of the area's left and bottom edge, it sticks.
x, y, w, h = box(a)
drag((x + 2, y + h - 2), (7, 594), Qt.ShiftModifier)
nx, ny, nw, nh = box(a)
assert abs(nx) < 0.5 and abs(ny + nh - 600) < 0.5, box(a)

# Locked again: nothing changes.
QTest.mouseMove(window, QPoint(int(nx + nw / 2), int(ny + nh / 2))); pump(0.2)
click("extraLock%d" % a)
assert rt.windows[a]["locked"] is True
before = box(a)
drag((before[0] + before[2] - 2, before[1] + before[3] / 2), (before[0] + before[2] - 200, before[1] + before[3] / 2))
assert abs(box(a)[2] - before[2]) < 0.5, box(a)
print("ok", flush=True)
os._exit(0)
"""


def test_a_locked_window_keeps_its_size_and_an_unlocked_one_takes_any_shape():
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


ZOOM = r"""
import os, sys, tempfile, time
from pathlib import Path
from PySide6.QtCore import Property, QObject, QPoint, Qt, QUrl, Signal, Slot
from PySide6.QtGui import QGuiApplication
from PySide6.QtQuick import QQuickItem, QQuickView
from PySide6.QtTest import QTest
from target_look import TargetLook

app = QGuiApplication(sys.argv)

class Zone(QObject):
    changed = Signal()
    hasTarget = Property(bool, lambda self: True, notify=changed)
    kind = Property(str, lambda self: "point", notify=changed)
    searching = Property(bool, lambda self: False, notify=changed)

class Tracker(QObject):
    changed = Signal()
    shown = Property("QVariantMap", lambda self: {"valid": True, "x": 0.45, "y": 0.45, "w": 0.1, "h": 0.1}, notify=changed)
    lost = Property(bool, lambda self: False, notify=changed)

path = Path("_zoom_lock_scene.qml")
path.write_bytes(b'''
import QtQuick
Item {
 id: area
 width: 1200; height: 600
 Image { id: photo; anchors.fill: parent; source: "setup-field.jpg"; fillMode: Image.PreserveAspectFit }
 Rectangle { id: other; x: 800; y: 0; width: 300; height: 200; color: "gray" }
 TargetZoom { objectName: "targetZoom"; video: photo; area: area; obstacles: [other] }
}
''')
try:
    zone, tracker = Zone(), Tracker()
    look = TargetLook(Path(tempfile.mkdtemp()) / "look.json")
    view = QQuickView()
    ctx = view.rootContext()
    ctx.setContextProperty("cameraZone", zone)
    ctx.setContextProperty("zoneTracker", tracker)
    ctx.setContextProperty("targetLook", look)
    view.setSource(QUrl.fromLocalFile(str(path.resolve())))
    assert view.status() == QQuickView.Ready, [e.toString() for e in view.errors()]
    view.show()
    box = view.rootObject().findChild(QQuickItem, "targetZoom")

    def pump(seconds=0.3):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            app.processEvents(); time.sleep(0.01)

    def geo():
        return box.x(), box.y(), box.width(), box.height()

    def drag(a, b):
        a, b = QPoint(int(a[0]), int(a[1])), QPoint(int(b[0]), int(b[1]))
        QTest.mouseMove(view, a); pump(0.1)
        QTest.mousePress(view, Qt.LeftButton, Qt.NoModifier, a); pump(0.05)
        for k in range(1, 11):
            QTest.mouseMove(view, QPoint(a.x() + (b.x() - a.x()) * k // 10, a.y() + (b.y() - a.y()) * k // 10)); pump(0.02)
        QTest.mouseRelease(view, Qt.LeftButton, Qt.NoModifier, b); pump(0.5)

    pump(0.6)
    x, y, w, h = geo()
    assert look.zoomLocked and (x, y) == (0, 0), geo()
    drag((x + w - 2, y + h / 2), (x + w + 150, y + h / 2))
    assert geo()[2:] == (w, h), ("locked: same size", geo())
    # (locked, the drag moved it: it may stand in another corner now)
    look.setZoomLocked(False)
    look.setZoomCorner("tl"); pump(0.8)
    x, y, w, h = geo()
    drag((x + w - 2, y + h / 2), (x + w + 150, y + h / 2))
    nx, ny, nw, nh = geo()
    # as the video windows: the shape it had stays (Shift = free), the dragged edge stays put
    assert nw > w + 130 and abs(nw / nh - w / h) < 0.03 and abs(nx - x) < 1, (geo(), (x, y, w, h))
    drag((nx + nw / 2, ny + nh - 2), (nx + nw / 2, ny + nh + 60))
    assert geo()[3] > nh + 40 and abs(geo()[2] / geo()[3] - w / h) < 0.03, geo()
    assert abs(look.zoomW - geo()[2] / 1200) < 1e-3 and abs(look.zoomH - geo()[3] / 600) < 1e-3
    # dragged near another window it sticks to its side already while moving, and stays there (owner 2026-12-17)
    look.setZoomLocked(True)
    x, y, w, h = geo()
    a = (x + w / 2, y + h / 2)
    b = (a[0] + 800 - 6 - (x + w), a[1] + 5)
    QTest.mouseMove(view, QPoint(int(a[0]), int(a[1]))); pump(0.1)
    QTest.mousePress(view, Qt.LeftButton, Qt.NoModifier, QPoint(int(a[0]), int(a[1]))); pump(0.05)
    for k in range(1, 11):
        QTest.mouseMove(view, QPoint(int(a[0] + (b[0] - a[0]) * k / 10), int(a[1] + (b[1] - a[1]) * k / 10))); pump(0.02)
    gx, gy, gw, gh = geo()
    assert abs(gx + gw - 800) < 0.5 and abs(gy) < 0.5, ("stuck while dragged", geo())
    QTest.mouseRelease(view, Qt.LeftButton, Qt.NoModifier, QPoint(int(b[0]), int(b[1]))); pump(0.5)
    gx, gy, gw, gh = geo()
    assert abs(gx + gw - 800) < 0.5 and abs(gy) < 0.5 and look.zoomCorner == "place", ("stays there", geo())
    print("ok", flush=True)
finally:
    path.unlink(missing_ok=True)
os._exit(0)
"""


def test_the_zoom_window_resizes_only_unlocked():
    env = dict(os.environ, QT_QUICK_BACKEND="software")
    env.setdefault("QT_QPA_PLATFORM", "offscreen")
    result = subprocess.run(
        [sys.executable, "-c", ZOOM],
        cwd=Path(__file__).resolve().parent,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode == 0 and "ok" in result.stdout, result.stdout[-3000:] + result.stderr[-3000:]
