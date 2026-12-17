"""A window over the flight screen closes on a click outside it or on Esc, and that click does nothing else (owner
2.1.14: «Обладнання» scrolled down could not be closed; a click on the flight screen should close it).

The real SideSheet, FlightCatcher and TargetKeys, laid out like Main.qml: the flight bar on top, the video under it."""

import os
import subprocess
import sys
from pathlib import Path

SCRIPT = r"""
import sys, time
from pathlib import Path
from PySide6.QtCore import QObject, QPoint, QUrl, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtTest import QTest

app = QGuiApplication(sys.argv)
engine = QQmlApplicationEngine()
engine.loadData('''
import QtQuick
import QtQuick.Controls
ApplicationWindow {
 id: w
 width: 1200; height: 700; visible: true
 property int videoPresses: 0
 property int barPresses: 0
 property int buttonClicks: 0
 property int flightEscapes: 0
 property int leaves: 0
 property var sideSheets: []
 function sideSheetOpened(s) { sideSheets = sideSheets.filter(function (x) { return x !== s }).concat([s]) }
 function sideSheetClosed(s) { sideSheets = sideSheets.filter(function (x) { return x !== s }) }
 Theme { id: theme }
 Item {
  id: flightPage
  anchors.fill: parent
  Rectangle {
   id: flightBar
   anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top
   height: 48; color: "#123"
   MouseArea { anchors.fill: parent; acceptedButtons: Qt.AllButtons; onPressed: w.barPresses++ }
   Button { id: leave; objectName: "leave"; x: 500; y: 4; width: 90; height: 40; text: "Вийти"; onClicked: w.leaves++ }
  }
  Item {
   anchors.left: parent.left; anchors.right: parent.right; anchors.bottom: parent.bottom; anchors.top: flightBar.bottom
   MouseArea { anchors.fill: parent; acceptedButtons: Qt.AllButtons; onPressed: w.videoPresses++ }
   Button { objectName: "videoButton"; x: 20; y: 20; width: 120; height: 40; text: "x"; onClicked: w.buttonClicks++ }
  }
  FlightCatcher {
   id: catcher
   objectName: "flightCatcher"
   anchors.fill: parent
   anchors.topMargin: w.sideSheets.length > 0 ? flightBar.height : 0
   popups: [sheet, menu]
   passThrough: [leave]
  }
 }
 TargetKeys { active: !catcher.anyOpen; onEscaped: w.flightEscapes++ }
 SideSheet {
  id: sheet
  objectName: "sheet"
  contentItem: Item {
   Button { objectName: "askButton"; text: "Видалити?"; onClicked: confirm.open() }
   Popup {
    id: confirm
    objectName: "confirm"
    modal: true
    anchors.centerIn: parent
    width: 200; height: 80
   }
  }
 }
 property bool blockIt: false
 property bool saveOk: true
 property int saves: 0
 CenterPopup {
  id: center
  objectName: "center"
  contentItem: Item {
   property bool closeBlocked: w.blockIt
   function saveBeforeClose() { w.saves++; return w.saveOk }
  }
 }
 Popup {
  id: menu
  objectName: "menu"
  closePolicy: Popup.NoAutoClose
  x: 60; y: 200; width: 200; height: 150
 }
}
'''.encode('utf-8'), QUrl.fromLocalFile(str(Path.cwd() / "probe.qml")))
assert engine.rootObjects(), "loads"
w = engine.rootObjects()[0]
w.requestActivate(); QTest.qWaitForWindowActive(w)

def pump(seconds=0.15):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        app.processEvents(); time.sleep(0.01)

sheet = w.findChild(QObject, "sheet"); menu = w.findChild(QObject, "menu"); confirm = w.findChild(QObject, "confirm")
VIDEO = QPoint(300, 400)       # the video, left of the side window
BUTTON = QPoint(80, 88)        # a button on the video
BAR = QPoint(300, 20)          # the flight bar
def opened(p):
    return bool(p.property("opened"))
def click(point, button=Qt.LeftButton):
    QTest.mouseClick(w, button, Qt.NoModifier, point); pump()
def key_esc():
    QTest.keyClick(w, Qt.Key_Escape); pump()

# Nothing open: the video takes its clicks.
click(VIDEO)
assert w.property("videoPresses") == 1

for button in (Qt.LeftButton, Qt.RightButton):
    sheet.open(); pump(0.3)
    assert opened(sheet)
    click(VIDEO, button)
    assert not opened(sheet), "a click on the flight screen closes the window"
    assert w.property("videoPresses") == 1, "and never reaches the video (no zone target, no OSD drag)"

sheet.open(); pump(0.3)
click(BUTTON)
assert not opened(sheet) and w.property("buttonClicks") == 0, "a button under the click is not pressed"

# The flight bar keeps its clicks while a side window is open (its blocks toggle the windows).
sheet.open(); pump(0.3)
click(BAR)
assert opened(sheet) and w.property("barPresses") == 1

# A click inside the window stays in it.
inside = sheet.property("x") + 60, sheet.property("y") + 300
click(QPoint(int(inside[0]), int(inside[1])))
assert opened(sheet), "a click inside the window keeps it open"

# Esc closes the window, not the flight screen's own Esc; with nothing open Esc is the flight screen's again.
key_esc()
assert not opened(sheet), "Esc closes the window"
assert w.property("flightEscapes") == 0
key_esc()
assert w.property("flightEscapes") == 1, "the flight screen's Esc works again"

# A pending confirmation inside the window: the click outside closes only it.
sheet.open(); pump(0.3)
confirm.open(); pump(0.3)
assert opened(confirm)
click(VIDEO)
assert not opened(confirm), "the confirmation closes"
assert opened(sheet), "the window under it stays"
assert w.property("videoPresses") == 1
click(VIDEO)
assert not opened(sheet)

# The side panel's menus close the same way, also over the flight bar.
menu.open(); pump(0.3)
click(VIDEO)
assert not opened(menu) and w.property("videoPresses") == 1
menu.open(); pump(0.3)
click(BAR)
assert not opened(menu) and w.property("barPresses") == 1, "a menu alone: the bar's click only closes it"
menu.open(); pump(0.3)
key_esc()
assert not opened(menu) and w.property("flightEscapes") == 1
# «Вийти» leaves at the first click also with a menu open (bench 2026-12-10: the first click only closed the menu).
menu.open(); pump(0.3)
click(QPoint(545, 24))
assert not opened(menu) and w.property("leaves") == 1, "the menu closes and «Вийти» is pressed, one click"
assert w.property("barPresses") == 1, "the bar's other clicks still only close the menu"

# A window in the middle (CenterPopup, every other window of the station): the same, typed text saved first.
SIDE = QPoint(100, 400)       # the video, beside the window in the middle
center = w.findChild(QObject, "center")
center.open(); pump(0.3)
click(SIDE)
assert not opened(center) and w.property("videoPresses") == 1, "closed by the click, which went nowhere else"
assert w.property("saves") == 1, "what was typed is saved first"
center.open(); pump(0.3)
key_esc()
assert not opened(center) and w.property("flightEscapes") == 1, "Esc closes it, not the flight screen's Esc"
w.setProperty("saveOk", False)
center.open(); pump(0.3)
key_esc(); pump(0.3)
assert opened(center), "what could not be saved keeps the window open"
w.setProperty("saveOk", True)
w.setProperty("blockIt", True)
click(SIDE); key_esc()
assert opened(center), "an irreversible step or a «Точно…?» question: only its own buttons"
assert w.property("videoPresses") == 1 and w.property("flightEscapes") == 1
w.setProperty("blockIt", False)
key_esc()
assert not opened(center)
print("ok", flush=True)
import os; os._exit(0)
"""


def test_a_click_outside_or_esc_closes_the_window_and_nothing_else():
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


def test_main_puts_every_flight_window_under_the_catcher():
    here = Path(__file__).resolve().parent
    main = (here / "Main.qml").read_text(encoding="utf-8")
    start = main.index("FlightCatcher {")
    block = main[start : main.index("}", start)]
    for popup in (
        "hardwarePopup",
        "connectionPopup",
        "controllerSidePopup",
        "videoPresetsPopup",
        "starlinkPopup",
        "streamSettingsPopup",
        "audioPopup",
        "streamsSidebar.menus",
    ):
        assert popup in block, popup
    assert "!w.flightPopupOpen" in main, "the flight screen's own Esc waits while a window is open"
    for name in ("SideSheet.qml", "StreamsSidebar.qml"):
        assert "CloseOnEscape" not in (here / name).read_text(encoding="utf-8"), name


def test_every_window_has_its_close_button_above_what_scrolls():
    """«Закрити» / ✕ stands in the header, never inside what scrolls (owner 2.1.14: scrolled down, the window could not
    be closed). The behaviour is checked on the real panels in their own tests; this keeps every window in line."""
    import re

    here = Path(__file__).resolve().parent
    windows = (
        "AccountPanel",
        "ServerPanel",
        "HardwarePanel",
        "ConnectionPanel",
        "VideoPresetsPanel",
        "StarlinkPanel",
        "ControllerPanel",
        "OsdSettingsPanel",
        "InstructionsPanel",
        "WhatsNewPanel",
        "UpdatePanel",
        "DevicesPanel",
        "CameraFlashPanel",
        "CameraSettingsDialog",
        "ArchiveDialog",
    )
    for name in windows:
        text = (here / (name + ".qml")).read_text(encoding="utf-8")
        # The approved design's WindowHeader carries the × (2026-12-15).
        close = min(
            i
            for i in (
                text.find('text: "Закрити"'),
                text.find('text: "✕"'),
                text.find("WindowHeader {"),
                text.find('objectName: "osdClose"'),
            )
            if i >= 0
        )
        scroll = re.search(r"\b(Flickable|ScrollView|ListView) \{", text)
        assert scroll is not None and close < scroll.start(), name
