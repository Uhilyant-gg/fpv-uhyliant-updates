"""«Підсумок польоту» opens at EVERY exit from the flight screen (owner 2026-12-12: «при виході з польотного екрану
знову немає підсумку польоту, якщо немає проблем. він має бути завжди»).

The real FlightSummaryPopup and the real BlackBoxRuntime, wired like Main.qml: «⏏ Вийти» ends the flight, the black
box says «finished», the window opens. A clean long flight, a clean short look (under SHORT_FLIGHT_S, not kept in the
journal) and a double click on «⏏ Вийти» (its second click landed outside the just-opened window and closed it)."""

import os
import subprocess
import sys
from pathlib import Path

SCRIPT = r"""
import sys, tempfile
from datetime import datetime, timedelta
from pathlib import Path
from PySide6.QtCore import QObject, QPoint, QSettings, QUrl, Qt, Property
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtTest import QTest

import flight_files
import flight_log as fl

class Clock:
    t = 0.0
    def __call__(self): return self.t

class Devices(QObject):
    @Property("QVariantList", constant=True)
    def archivedItems(self): return []
    @Property("QVariantList", constant=True)
    def homeItems(self): return [{"id": "cam"}]

app = QGuiApplication(sys.argv)
tmp = Path(tempfile.mkdtemp())
clock = Clock()
box = fl.BlackBoxRuntime(
    lambda: {"fps": 30, "lost": False, "armed": False, "verdictLevel": "ok", "verdictText": "", "latencyMs": 12},
    lambda: {"camera": "CDA2F2", "cameraId": "cam"},
    settings=QSettings(str(tmp / "s.ini"), QSettings.IniFormat),
    default_folder=str(tmp / "box"),
    clock=clock,
    now=lambda: datetime(2026, 12, 12, 13, 14, 7) + timedelta(seconds=clock.t),
    open_url=lambda url: True,
)
devices = Devices()
engine = QQmlApplicationEngine()
engine.rootContext().setContextProperty("blackBox", box)
engine.rootContext().setContextProperty("devicesModel", devices)
engine.loadData('''
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
ApplicationWindow {
 id: w
 width: 1200; height: 800; visible: true
 Theme { id: theme }
 property bool connected: false
 property bool linkWatchActive: connected
 onLinkWatchActiveChanged: {
  blackBox.setActive(linkWatchActive);
  if (linkWatchActive) flightSummaryPopup.close();
 }
 StackLayout {
  anchors.fill: parent
  currentIndex: w.connected ? 1 : 0
  Item {}
  Item { Button { objectName: "leave"; x: 10; y: 5; width: 90; height: 40; text: "Вийти"; onClicked: w.connected = false } }
 }
 Connections { target: blackBox; function onFinished() { flightSummaryPopup.open(); } }
 property string reconnected: ""
 FlightSummaryPopup { id: flightSummaryPopup; onReconnect: function (id) { w.reconnected = id; w.connected = true } }
 Item { id: lostConfirm; function ask(a, b) {} }
 Item { id: flightsPopup; function open() {} }
}
'''.encode(), QUrl.fromLocalFile(str(Path("Main.qml").resolve())))
w = engine.rootObjects()[0]
popup = w.findChild(QObject, "flightSummaryPopup")
LEAVE = QPoint(50, 25)

def find(name):
    return w.findChild(QObject, name)

def fly(seconds, clicks=1):
    w.setProperty("connected", True)
    QTest.qWait(50)
    assert not popup.property("opened"), "the flight screen opens without the last flight's summary"
    for _ in range(seconds):
        clock.t += 1
        box.tick()
    for _ in range(clicks):
        QTest.mouseClick(w, Qt.LeftButton, Qt.NoModifier, LEAVE)
        QTest.qWait(80)
    QTest.qWait(400)

# 1. A clean long flight: green, with its files.
fly(fl.SHORT_FLIGHT_S + 124)
assert popup.property("opened"), "a clean long flight shows its summary"
assert popup.property("level") == "ok" and find("flightSummaryVerdict").property("visible")
assert "записано в польотні логи" in find("flightSummaryNote").property("text")
assert find("flightSummaryOpen").property("visible")
assert len(list((tmp / "box").iterdir())) == 1

# 2. A clean short look (no arming): the window opens too; nothing for the journal, so no file button.
fly(5)
assert popup.property("opened"), "a short clean flight shows its summary too"
assert popup.property("level") == "ok"
assert "коротший за 20 с" in find("flightSummaryNote").property("text")
assert not find("flightSummaryOpen").property("visible") and not find("flightSummaryChart").property("visible")
flight_files.settle(10)  # its folder goes in a thread
assert len(list((tmp / "box").iterdir())) == 1, "a short look is still not kept in the journal"

# 3. A double click on «Вийти»: the second click lands outside the window that just opened and must not close it.
fly(fl.SHORT_FLIGHT_S + 5, clicks=2)
assert popup.property("opened"), "the second click of a double click does not close the summary"
# Once it has stood a second, a click outside closes it as every window does (owner 2.1.15).
QTest.qWait(1100)
QTest.mouseClick(w, Qt.LeftButton, Qt.NoModifier, QPoint(20, 780))
QTest.qWait(300)
assert not popup.property("opened")

# 4. «Підключитися знову»: the window closes and the same camera's flight screen opens again.
fly(fl.SHORT_FLIGHT_S + 5)
button = find("flightSummaryReconnect")
assert popup.property("opened") and button.property("visible")
button.clicked.emit()
QTest.qWait(300)
assert w.property("reconnected") == "cam" and w.property("connected") and not popup.property("opened")
del button
print("ok", flush=True)
# QML goes first, the way main.py ends the station (os._exit with the engine alive crashes on PySide6 6.8.3).
w.deleteLater(); engine.deleteLater(); QTest.qWait(50)
del w, popup, engine
import os; os._exit(0)
"""


def test_the_summary_opens_after_every_exit_from_the_flight_screen():
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software", PYTHONIOENCODING="utf-8")
    result = subprocess.run(
        [sys.executable, "-"],
        input=SCRIPT,
        cwd=Path(__file__).resolve().parent,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=90,
    )
    assert result.returncode == 0 and "ok" in result.stdout, result.stdout[-3000:] + result.stderr[-3000:]
