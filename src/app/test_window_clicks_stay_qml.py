"""A click or the wheel inside a flight-screen window (map, camera stream) stays in that window (owner, 2.1.0:
«при натисканні на карту правою кнопкою паралельно з'являється вікно призумлювання»): the right click on the map
also reached the main video below and opened «Зона»; the wheel there must not zoom the main video either."""

import os
import subprocess
import sys
from pathlib import Path

SCRIPT = r"""
import sys, tempfile, time
from pathlib import Path
from PySide6.QtCore import QObject, QPoint, QPointF, QUrl, Qt, Signal
from PySide6.QtGui import QColor, QGuiApplication, QImage, QWheelEvent
from PySide6.QtMultimedia import QVideoFrame
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuick import QQuickItem  # noqa: F401 - the window as a QQuickWindow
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

from PySide6.QtCore import Property, Slot

class Marks(QObject):
    changed = Signal()
    def __init__(self):
        super().__init__(); self.added = 0
    @Property("QVariantList", notify=changed)
    def marks(self):
        return []
    @Slot(float, float, result=bool)
    def addAt(self, lat, lon):
        self.added += 1; return False
    @Slot(str)
    def copyText(self, text):
        pass

marks = Marks()
rt = ExtraWindowsRuntime(Devices(), Workspace(), Path(tempfile.mkdtemp()) / "w.json")
rt.setDemo(False)
engine = QQmlApplicationEngine()
ctx = engine.rootContext()
ctx.setContextProperty("extraWindows", rt)
ctx.setContextProperty("mapMarks", marks)
ctx.setContextProperty("station", {"videoSharpen": False, "osdSourceMode": "station", "osdFontColor": "white",
    "osdOutline": True, "alertThresholds": {}, "osdElements": {}, "osdEnabledElements": [], "osdPosition": "",
    "osdMarks": [], "osdOpacity": 1, "osdScale": 1})
engine.loadData(b'''
import QtQuick
import QtQuick.Window
import QtMultimedia
Window {
 width: 1200; height: 600; visible: true
 property int picks: 0
 Item {
  anchors.fill: parent
  onWidthChanged: extraWindows.setAspect(width / height)
  onHeightChanged: extraWindows.setAspect(width / height)
  VideoOutput {
   id: mainOut; objectName: "mainOut"; anchors.fill: parent
   VideoZoom { objectName: "mainZoom"; pickEnabled: true; onPicked: picks++ }
  }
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

image = QImage(320, 180, QImage.Format_RGB32); image.fill(QColor("orange"))
find("mainOut").property("videoSink").setVideoFrame(QVideoFrame(image))
pump(0.3)

def middle(slot):
    f = find("extraWindowFrame%d" % slot)
    p = f.mapToScene(QPointF(f.width() / 2, f.height() / 2 + 20))
    return QPoint(int(p.x()), int(p.y()))

def right_click(point):
    QTest.mouseClick(window, Qt.RightButton, Qt.NoModifier, point); pump(0.3)

def left_click(point):
    QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, point); pump(0.3)

def middle_click(point):
    QTest.mouseClick(window, Qt.MiddleButton, Qt.NoModifier, point); pump(0.3)

def wheel(point):
    ev = QWheelEvent(QPointF(point), QPointF(window.mapToGlobal(point)), QPoint(0, 0), QPoint(0, 240),
                     Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False)
    QGuiApplication.sendEvent(window, ev); pump(0.4)

main_zoom = find("mainZoom")
def picks():
    return window.property("picks")

# Outside every window the main video takes the right click (the target capture, owner 2026-12-16) and the wheel; a
# left click there captures nothing.
outside = QPoint(30, 560)
left_click(outside)
assert picks() == 0, ("a left click on the main video captures nothing", picks())
right_click(outside)
assert picks() == 1, ("a right click on the main video captures the target", picks())

m = rt.open("map")
# The map's Loader is asynchronous (made over several frames): on a slow runner it took longer than a fixed 0.6 s
# (Windows CI, 2026-12-21), so wait for the map itself, then let it settle.
deadline = time.monotonic() + 30
while find("extraMap%d" % m).property("item") is None and time.monotonic() < deadline:
    pump(0.05)
assert find("extraMap%d" % m).property("item") is not None, "the map is there"
pump(0.3)
right_click(middle(m))
assert picks() == 1, "a right click on the map never reaches the main video below"
assert marks.added == 1, ("the map itself still takes the right click (a point)", marks.added)
left_click(middle(m))
assert picks() == 1, "a left click on the map never reaches the main video below"
middle_click(middle(m))
assert picks() == 1
wheel(middle(m))
assert abs(main_zoom.property("targetFactor") - 1) < 1e-6, "the wheel over the map never zooms the main video"

wheel(outside)
assert main_zoom.property("targetFactor") > 1.2, "the wheel on the main video still zooms it"
print("ok", flush=True)
import os; os._exit(0)
"""


def test_clicks_and_wheel_inside_a_window_never_reach_the_main_video():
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
