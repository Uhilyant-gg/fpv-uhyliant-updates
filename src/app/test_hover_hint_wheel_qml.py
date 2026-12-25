"""The mouse wheel scrolls a window also while a hint is open under the mouse (bench 2.1.53, F6: «Обладнання» with
«Камера» unfolded stood still, 70 steps of the wheel did nothing, the lower rows could not be reached)."""

import os
import subprocess
import sys
from pathlib import Path

SCRIPT = r"""
import os, sys, time
from pathlib import Path
from PySide6.QtCore import QObject, QPoint, QPointF, Qt, QUrl
from PySide6.QtGui import QGuiApplication, QWheelEvent
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuick import QQuickItem  # noqa: F401 - its converter
from PySide6.QtQuickControls2 import QQuickStyle
from PySide6.QtTest import QTest

QQuickStyle.setStyle('Basic')  # as main.py
app = QGuiApplication(sys.argv)
engine = QQmlApplicationEngine()
engine.loadData('''
import QtQuick
import QtQuick.Controls
ApplicationWindow {
 id: w; width: 400; height: 300; visible: true
 property color active: palette.active.toolTipText
 ScrollView {
  id: view; objectName: "view"; anchors.fill: parent; contentWidth: width
  Item {
   implicitHeight: 1200
   Rectangle { y: 120; width: 400; height: 60; color: "#234"
    HoverHint { objectName: "hint"; text: "Підказка рядка"; delay: 10 } }
  }
 }
}
'''.encode('utf-8'), QUrl.fromLocalFile(str(Path.cwd() / "probe.qml")))
assert engine.rootObjects(), "loads"
w = engine.rootObjects()[0]
flick = w.findChild(QObject, "view").property("contentItem")

def pump(s):
    end = time.monotonic() + s
    while time.monotonic() < end:
        app.processEvents(); time.sleep(0.005)

stamp = [1000]
def wheel(point):
    stamp[0] += 300
    p = QPointF(point)
    e = QWheelEvent(p, p, QPoint(0, 0), QPoint(0, -120), Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False)
    e.setTimestamp(stamp[0]); app.sendEvent(w, e); pump(0.4)

pump(0.2)
QTest.mouseMove(w, QPoint(190, 150)); QTest.mouseMove(w, QPoint(200, 150)); pump(0.3)
tip = w.findChild(QObject, "hint").findChild(QObject, "hoverHintTip")
assert tip.property("opened"), "the row's hint opens above it"
item = tip.property("contentItem")
assert item.property("color") == w.property("active"), "the hint's text is not greyed"
where = item.mapToScene(QPointF(item.width() / 2, item.height() / 2)).toPoint()
before = flick.property("contentY")
wheel(where)
assert flick.property("contentY") > before + 10, (before, flick.property("contentY"))
print("ok", flush=True)
os._exit(0)
"""


def test_an_open_hint_never_takes_the_wheel():
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software", PYTHONIOENCODING="utf-8")
    result = subprocess.run(
        [sys.executable, "-"],
        input=SCRIPT,
        cwd=Path(__file__).resolve().parent,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
    )
    assert result.returncode == 0 and "ok" in result.stdout, result.stdout[-3000:] + result.stderr[-3000:]
