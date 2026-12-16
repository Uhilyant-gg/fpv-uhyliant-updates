"""A click or the wheel inside any window drawn over the flight screen's video (side sheets, popups, menus) stays in that
window (owner, 2.1.25: «при натисканні по вікну проходять кліки і викликають зону»): the video below must not capture a
target nor zoom. One central check in VideoZoom (`covered`), so a new window cannot bring the bug back."""

import os
import subprocess
import sys
from pathlib import Path

SCRIPT = r"""
import sys, time
from pathlib import Path
from PySide6.QtCore import QObject, QPoint, QPointF, QUrl, Qt
from PySide6.QtGui import QGuiApplication, QWheelEvent
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuick import QQuickItem  # noqa: F401
from PySide6.QtTest import QTest

app = QGuiApplication(sys.argv)
engine = QQmlApplicationEngine()
engine.loadData(b'''
import QtQuick
import QtQuick.Window
import QtQuick.Controls
Window {
 id: w
 width: 1200; height: 700; visible: true
 property int picks: 0
 property var sideSheets: []
 Theme { id: theme }
 Item { id: flightBar; visible: false; height: 0 }
 function sideSheetOpened(s) {}
 function sideSheetClosed(s) {}
 Item {
  anchors.fill: parent
  Rectangle {
   anchors.fill: parent; color: "black"
   VideoZoom { id: mainZoom; objectName: "mainZoom"; pickEnabled: true; onPicked: w.picks++ }
  }
  // a window of the flight screen that is not a popup: no mouse area of its own
  Rectangle { id: plainPanelItem; objectName: "plainPanel"; x: 20; y: 300; width: 200; height: 150; color: "gray"; z: 50 }
  Component.onCompleted: mainZoom.blockers = [plainPanelItem]
 }
 SideSheet { id: sheet; objectName: "sheet"; Text { text: "x" } }
 Popup {
  id: plain; objectName: "plain"; closePolicy: Popup.NoAutoClose; x: 20; y: 20; width: 250; height: 200; padding: 0
  background: Rectangle { color: "#333" }
  contentItem: Item {}
 }
 Popup {
  id: lone; objectName: "lone"; closePolicy: Popup.NoAutoClose; x: 300; y: 20; width: 250; height: 200
 }
 function openAll() { w.sideSheets = [sheet]; sheet.open(); plain.open(); lone.open() }
 function closeAll() { w.sideSheets = []; sheet.close(); plain.close(); lone.close() }
}
''', QUrl.fromLocalFile(str(Path.cwd() / "probe.qml")))
assert engine.rootObjects(), "the probe loads"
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

def click(x, y, button=Qt.RightButton):
    QTest.mouseClick(window, button, Qt.NoModifier, QPoint(int(x), int(y))); pump(0.15)

def wheel(x, y):
    p = QPoint(int(x), int(y))
    ev = QWheelEvent(QPointF(p), QPointF(window.mapToGlobal(p)), QPoint(0, 0), QPoint(0, 240),
                     Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False)
    QGuiApplication.sendEvent(window, ev); pump(0.4)

pump(0.3)
zoom = find("mainZoom")
def picks():
    return window.property("picks")

click(1000, 650)
assert picks() == 1, ("the bare video still captures", picks())

def popup_rect(name):
    p = window.findChild(QObject, name)
    return p, QPointF(p.property("x"), p.property("y")), p.property("width"), p.property("height")

def check(label, origin, pw, ph):
    base = picks()
    for fx, fy in ((0.5, 0.5), (0.1, 0.1), (0.9, 0.9), (0.1, 0.9), (0.9, 0.1)):
        px, py = origin.x() + pw * fx, origin.y() + ph * fy
        click(px, py)
        click(px, py, Qt.LeftButton)
        wheel(px, py)
        assert picks() == base, (label, "a click reached the video", fx, fy)
        assert abs(zoom.property("targetFactor") - 1) < 1e-6, (label, "the wheel reached the video", fx, fy)

panel = find("plainPanel")
o = panel.mapToScene(QPointF(0, 0))
check("a plain panel over the video", o, panel.width(), panel.height())

window.metaObject().invokeMethod(window, "openAll"); pump(0.6)
for name in ("sheet", "plain", "lone"):
    p, o, pw, ph = popup_rect(name)
    assert p.property("opened"), name
    check(name, o, pw, ph)

# after the windows close the bare video captures again
window.metaObject().invokeMethod(window, "closeAll"); pump(0.5)
n = picks()
click(1000, 650)
assert picks() == n + 1, "the bare video captures again"
print("ok", flush=True)
import os; os._exit(0)
"""


def test_clicks_and_wheel_inside_any_overlay_never_reach_the_video():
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
