"""The flight screen's windows on screen: a window dragged onto another lands there and the other moves aside; a
resize stops at the neighbour (owner, 2026-12-07: «вікна ніколи не накладаються»)."""

import os
import subprocess
import sys
from pathlib import Path

SCRIPT = r"""
import sys, tempfile, time
from pathlib import Path
from PySide6.QtCore import QObject, QPoint, Qt, QUrl, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuick import QQuickItem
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

def frames():
    out = []
    for i in range(3):
        f = find("extraWindowFrame%d" % i)
        if f is not None and f.isVisible() and rt.windows[i]["open"]:
            out.append((i, f.x(), f.y(), f.width(), f.height()))
    return out

def apart(boxes):
    for n, a in enumerate(boxes):
        for b in boxes[n + 1:]:
            if a[1] < b[1] + b[3] and b[1] < a[1] + a[3] and a[2] < b[2] + b[4] and b[2] < a[2] + a[4]:
                return False
    return all(b[1] >= -0.5 and b[2] >= -0.5 and b[1] + b[3] <= 1200.5 and b[2] + b[4] <= 600.5 for b in boxes)

pump(0.4)
a = rt.open("zone"); b = rt.open("map")
pump(0.5)
boxes = frames()
assert len(boxes) == 2 and apart(boxes), boxes

# Drag the map by its top strip right onto the zone.
fa = [x for x in boxes if x[0] == a][0]; fb = [x for x in boxes if x[0] == b][0]
start = QPoint(int(fb[1] + fb[3] / 2), int(fb[2] + 10))
end = QPoint(int(fa[1] + fa[3] / 2), int(fa[2] + fa[4] / 2 + 10))
QTest.mouseMove(window, start); pump(0.1)
QTest.mousePress(window, Qt.LeftButton, Qt.NoModifier, start); pump(0.05)
for k in range(1, 11):
    QTest.mouseMove(window, QPoint(start.x() + (end.x() - start.x()) * k // 10, start.y() + (end.y() - start.y()) * k // 10)); pump(0.02)
QTest.mouseRelease(window, Qt.LeftButton, Qt.NoModifier, end); pump(0.4)
after = frames()
assert apart(after), after
fb2 = [x for x in after if x[0] == b][0]
assert abs(fb2[2] - fa[2]) < 60, ("the map lands where it was dropped", fa, fb2)

# «Вільне розміщення»: the zone dragged half over the map stops right next to it; the map stays.
rt.setFreePlacement(True); pump(0.2)
boxes = frames()
fz = [x for x in boxes if x[0] == a][0]; fm = [x for x in boxes if x[0] == b][0]
start = QPoint(int(fz[1] + fz[3] / 2), int(fz[2] + fz[4] / 2))
end = QPoint(int(fm[1] - 150 + fz[3] / 2), int(fm[2] + fm[4] / 2 + 40))
QTest.mouseMove(window, start); pump(0.1)
QTest.mousePress(window, Qt.LeftButton, Qt.NoModifier, start); pump(0.05)
for k in range(1, 11):
    QTest.mouseMove(window, QPoint(start.x() + (end.x() - start.x()) * k // 10, start.y() + (end.y() - start.y()) * k // 10)); pump(0.02)
QTest.mouseRelease(window, Qt.LeftButton, Qt.NoModifier, end); pump(0.4)
after = frames()
assert apart(after), after
fm2 = [x for x in after if x[0] == b][0]
assert abs(fm2[1] - fm[1]) < 1 and abs(fm2[2] - fm[2]) < 1, ("the map never moves in free placement", fm, fm2)
fz2 = [x for x in after if x[0] == a][0]
assert abs(fz2[1] + fz2[3] - fm[1]) < 12, ("the zone stops right next to the map", fz2, fm)

# A smaller flight area: still apart.
window.setProperty("height", 380); pump(0.4)
assert apart(frames()), frames()
print("ok", flush=True)
import os; os._exit(0)
"""


def test_windows_never_overlap_on_the_flight_screen():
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
