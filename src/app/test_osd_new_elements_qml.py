"""2.1.14 OSD elements on a real overlay: the compass tape with home and map points, «Скільки ще летіти», and every
reticle and horizon kind drawn without a QML error (the horizon turned and moved by the drone's attitude)."""

import os
import subprocess
import sys
from pathlib import Path

SCRIPT = r"""
import math, sys
from PySide6.QtCore import QUrl, QTimer, QEventLoop
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlComponent, QQmlEngine
from PySide6.QtQuick import QQuickItem, QQuickWindow

app = QGuiApplication([])
errors = []
engine = QQmlEngine()
engine.warnings.connect(lambda ws: errors.extend(w.toString() for w in ws))
component = QQmlComponent(engine, QUrl.fromLocalFile(sys.argv[1]))
overlay = component.create()
assert overlay is not None, [e.toString() for e in component.errors()]
window = QQuickWindow()
window.resize(1280, 720)
overlay.setParentItem(window.contentItem())
overlay.setWidth(1280); overlay.setHeight(720)
overlay.setProperty("source", "station")
overlay.setProperty("enabledElements", {"timeLeft": True, "reticle": True, "horizon": True})
tel = {"connected": True, "armed": True, "heading": 90, "roll": 20, "pitch": -10, "batteryVoltage": 15.2}
overlay.setProperty("telemetry", tel)
overlay.setProperty("timeLeft", {"available": True, "text": "1:35", "osdText": "FLY 1:35", "level": "warn", "rough": False,
                                 "hint": "Оцінка за струмом (20,0 А, заряд 60 %)"})
overlay.setProperty("compassMarks", [
    {"name": "Дім", "kind": "home", "bearing": 250, "distance": 872, "distanceText": "872 м"},
    {"name": "1", "kind": "point", "bearing": 100, "distance": 1400, "distanceText": "1,4 км"},
])
window.show()

def wait(ms):
    loop = QEventLoop(); QTimer.singleShot(ms, loop.quit); loop.exec()

def find(name, item=None):
    # Visual children too: a Repeater's items have no QObject parent.
    for child in (item or overlay).childItems():
        if child.objectName() == name:
            return child
        found = find(name, child)
        if found is not None:
            return found
    return overlay.findChild(QQuickItem, name) if item is None else None

wait(300)
compass = find("osd-compass")
assert compass.isVisible() and compass.property("grey") is False
assert find("osd-compass-heading").property("text") == "90°"
ppd = compass.property("ppd")
point, home = find("osd-compass-mark-1"), find("osd-compass-mark-home")
assert abs(point.x() - (compass.width() / 2 + 10 * ppd)) < 1.5, (point.x(), compass.width(), ppd)
assert point.property("edge") == 0
assert home.property("edge") == 1, home.property("r")  # 160° to the right: an arrow at the right edge
assert compass.y() < 720 * 0.2  # at the top
# Owner 2026-12-16 («Автоперевірка 2.1.31»): the station's banners go under the compass strip, never over it — the
# compass stays put whatever the banners' column (topInset) is; the corners' tiles stay while a banner fits between.
top = compass.y()
bottom = overlay.property("compassBottom")
assert abs(bottom - (compass.y() + compass.height())) < 0.5 and bottom < 720 * 0.25, bottom
corners_y = {c.objectName(): c.y() for c in overlay.childItems() if c.property("osdTile") is True and c.isVisible()}
overlay.setProperty("bannerWidth", 300)
overlay.setProperty("topInset", bottom + 60)
wait(50)
assert compass.y() == top, "a banner never pushes the compass"
assert overlay.property("cornersClear") is True
assert {c.objectName(): c.y() for c in overlay.childItems() if c.property("osdTile") is True and c.isVisible()} == corners_y
overlay.setProperty("bannerWidth", 5000)  # wider than the room between the corners: they go under the banners
wait(50)
assert overlay.property("cornersClear") is False and compass.y() == top
overlay.setProperty("bannerWidth", 0)
overlay.setProperty("topInset", 0)
wait(50)

# «Скільки ще летіти»: amber, its hint.
tile = find("osd-timeLeft")
assert tile.isVisible() and "1:35" in tile.property("tileText"), tile.property("tileText")
assert overlay.tileLevel("timeLeft") == "warn"

# The same look told again draws nothing again (the compass scale was drawn three times at every opening of a flight).
drawn = []
for canvas in ("osd-compass-scale", "osd-compass-pointer", "osd-horizon-canvas", "osd-horizon-fixed"):
    find(canvas).keyChanged.connect(lambda canvas=canvas: drawn.append(canvas))
overlay.setProperty("enabledElements", {"timeLeft": True, "reticle": True, "horizon": True})
overlay.setProperty("scaleFactor", overlay.property("scaleFactor"))
overlay.setProperty("marks", {"horizon": {"tilt": 0}})
overlay.setProperty("marks", {})
wait(50)
assert not drawn, drawn

# The horizon follows roll and pitch: turned by -roll, below/above the centre by f·tan(elevation).
attitude = find("osd-horizon-attitude")
horizon = find("osd-horizon")
assert abs(attitude.property("rotation") + 20) < 0.5, attitude.property("rotation")
focal = horizon.property("focal")
expect = focal * math.tan(math.radians(-10))
assert abs(horizon.property("offset") - expect) < 0.5, (horizon.property("offset"), expect)
# The camera's up-tilt moves it: level drone, camera 30° up = the horizon 30° below the centre.
overlay.setProperty("telemetry", dict(tel, roll=0, pitch=0))
overlay.setProperty("marks", {"horizon": {"tilt": 30}})
wait(100)
assert abs(horizon.property("offset") - focal * math.tan(math.radians(30))) < 0.5

# Every kind draws (the window is grabbed after each) without a QML error.
for kind in ("wings", "ladder", "rollarc", "hud", "sidebars"):
    overlay.setProperty("marks", {"horizon": {"type": kind}, "reticle": {"shape": "cross"}})
    wait(60); window.grabWindow()
for shape in ("cross", "dot", "circle", "brackets", "fpm", "ticks"):
    overlay.setProperty("marks", {"reticle": {"shape": shape}})
    wait(60); window.grabWindow()

# Owner 2026-12-15: the heading in its box above the scale, the marks under it, nothing over the box, no band.
box, tape, note = find("osd-compass-box"), find("osd-compass-tape"), find("osd-compass-note")
assert box.y() + box.height() <= tape.y() and point.y() >= tape.y() + tape.height()
assert not note.isVisible(), "no words with GPS and a heading"

# The wind: an arrow over the scale where it blows from, its speed at the box's left; hidden when not known.
overlay.setProperty("compassWind", {"fromDeg": 100, "speedMs": 6.2, "source": "forecast", "text": "вітер 6 м/с · прогноз"})
wait(50)
arrow, words = find("osd-compass-wind"), find("osd-compass-wind-text")
assert arrow.isVisible() and words.isVisible() and words.property("text") == "вітер 6 м/с · прогноз"
assert abs(arrow.x() + arrow.width() / 2 - (compass.width() / 2 + 10 * ppd)) < 1.5
assert words.x() + words.width() <= box.x() and words.y() + words.height() <= tape.y() + 1, (words.y(), words.height())
# The pilot's choice in the OSD settings (marks.compassMarks.<kind>): each kind hidden on its own.
overlay.setProperty("marks", {"compassMarks": {"wind": False, "marks": False}})
wait(50)
assert not arrow.isVisible() and find("osd-compass-mark-1") is None and find("osd-compass-mark-home") is not None
overlay.setProperty("marks", {})
overlay.setProperty("compassWind", {})
wait(50)
assert not arrow.isVisible()

# No heading: grey, «—» in the box and a few words beside it (never under the compass).
overlay.setProperty("telemetry", {"connected": True})
wait(50)
assert compass.property("grey") is True
assert find("osd-compass-heading").property("text") == "—"
assert note.isVisible() and note.property("text") == "немає напрямку"
assert note.x() >= box.x() + box.width() and note.y() + note.height() <= tape.y()
# Without GPS, the position from the drone's Starlink: a plain note, the tape white; «ДОДОМУ» from the station.
overlay.setProperty("telemetry", tel)
overlay.setProperty("compassNote", "позиція: Starlink")
overlay.setProperty("compassHome", {"distance": 431.6, "bearing": 250})
overlay.setProperty("enabledElements", {"homeDistance": True})
wait(50)
assert compass.property("grey") is False and note.isVisible() and note.property("text") == "позиція: Starlink"
assert overlay.property("homeDistanceValue") == 432
# Neither GPS nor Starlink: the marks gone, the tape still white (its heading is right), a short note.
overlay.setProperty("compassMarks", [])
overlay.setProperty("compassHome", {})
overlay.setProperty("compassReason", "немає позиції")
overlay.setProperty("compassNote", "немає позиції")
wait(50)
assert compass.property("grey") is False and note.property("text") == "немає позиції"
# Owner 2026-12-15: no compass on the drone — the heading from its Starlink dish less the mount angle, said so.
overlay.setProperty("compassHeadingSource", "starlink")
overlay.setProperty("compassHeading", 45)
overlay.setProperty("compassNote", "курс: Starlink · позиція: Starlink")
wait(300)
assert compass.property("grey") is False and find("osd-compass-heading").property("text") == "45°"
assert note.property("text") == "курс: Starlink · позиція: Starlink"
# Neither a real controller heading nor the dish's: «немає напрямку», not the gyro's drifting number.
overlay.setProperty("compassHeadingSource", "")
overlay.setProperty("compassHeading", -1)
wait(50)
assert compass.property("grey") is True and find("osd-compass-heading").property("text") == "—"
assert note.property("text") == "немає напрямку"
assert not errors, errors
print("ok")
"""


def test_new_osd_elements_render():
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software")
    path = str(Path(__file__).with_name("OsdOverlay.qml").resolve())
    result = subprocess.run([sys.executable, "-c", SCRIPT, path], capture_output=True, text=True, env=env, timeout=90)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "ok" in result.stdout
