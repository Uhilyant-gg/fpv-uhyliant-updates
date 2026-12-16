"""A left click on the bare main video captures the target again (owner 2.1.27: «ліва кнопка мишки перестала працювати для
захвату цілі»). Since #641 the main video's own buttons (MainVideoTools) were listed among the windows over the video
whole, and that item fills the video: every click was «in a window» and went nowhere (the radio's switch, which picks
the centre directly, still worked). Only the buttons' row blocks now, and only while it is shown; a click on a window
over the video still stays in that window (#641), and the wheel zooms the bare video again."""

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
 property var picks: []
 property int fills: 0
 Theme { id: theme }
 Item {
  anchors.fill: parent
  Rectangle {
   anchors.fill: parent; color: "black"
   VideoZoom {
    id: mainZoom; objectName: "mainZoom"; pickEnabled: true
    blockers: [mainVideoTools.buttons]
    onPicked: function (fx, fy) { w.picks = w.picks.concat([[Math.round(fx * 100) / 100, Math.round(fy * 100) / 100]]) }
   }
  }
  // laid out as in Main.qml: over the video area, under the small windows
  MainVideoTools { id: mainVideoTools; z: 29; onFillToggled: w.fills++ }
 }
 Popup {
  id: card; objectName: "card"; closePolicy: Popup.NoAutoClose; x: 400; y: 200; width: 300; height: 200
  contentItem: Item {}
 }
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

def click(x, y):
    QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, QPoint(int(x), int(y))); pump(0.15)

def picks():
    return [tuple(p) for p in window.property("picks").toVariant()]

pump(0.3)
zoom = find("mainZoom")
assert zoom.property("blockers").toVariant() == [find("mainVideoTools")], "the buttons' row is the one blocker"

# The bare video: a left click captures the object under it (a quarter across, three quarters down).
click(300, 525)
assert picks() == [(0.25, 0.75)], ("a left click on the bare video captures", picks())
# Just beside the buttons' corner too (the mouse moving there shows the buttons: only they keep their clicks).
click(30, 120)
assert len(picks()) == 2, ("the video beside its buttons captures", picks())

# The buttons shown (the mouse moved over the video): a click on one presses it, no capture under it.
QTest.mouseMove(window, QPoint(600, 350)); pump(0.1)
QTest.mouseMove(window, QPoint(610, 355)); pump(0.4)
fit = find("mainVideoFit")
assert find("mainVideoTools").property("visible"), "the buttons show while the mouse moves over the video"
p = fit.mapToScene(QPointF(fit.width() / 2, fit.height() / 2))
click(p.x(), p.y())
assert window.property("fills") == 1, "the button is pressed"
assert len(picks()) == 2, ("a click on the video's button captures nothing", picks())

# A window over the video keeps its clicks (#641).
window.findChild(QObject, "card").open(); pump(0.4)
for x, y in ((550, 300), (410, 210), (690, 390)):
    click(x, y)
assert len(picks()) == 2, ("a click on a window over the video never reaches it", picks())
window.findChild(QObject, "card").close(); pump(0.4)
click(550, 300)
assert len(picks()) == 3, ("the bare video captures again once the window closed", picks())

# The wheel over the bare video zooms it again.
at = QPointF(800, 500)
ev = QWheelEvent(at, QPointF(window.mapToGlobal(QPoint(800, 500))), QPoint(0, 0), QPoint(0, 240), Qt.NoButton,
                 Qt.NoModifier, Qt.NoScrollPhase, False)
QGuiApplication.sendEvent(window, ev); pump(0.4)
assert zoom.property("targetFactor") > 1.2, ("the wheel zooms the bare video", zoom.property("targetFactor"))
print("ok", flush=True)
import os; os._exit(0)
"""


def test_a_left_click_on_the_bare_video_captures_and_a_window_over_it_keeps_its_click():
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


def test_main_lists_only_the_buttons_of_the_main_video_as_a_window_over_it():
    """Main.qml's VideoZoom blockers: never an item that fills the whole video (MainVideoTools' own area)."""
    main = (Path(__file__).resolve().parent / "Main.qml").read_text(encoding="utf-8")
    start = main.index("blockers: [")
    line = main[start : main.index("]", start)]
    assert "mainVideoTools.buttons" in line, line
    names = [n.strip() for n in line[len("blockers: [") :].split(",")]
    assert "mainVideoTools" not in names, line
