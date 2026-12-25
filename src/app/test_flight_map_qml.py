"""The map draws the drone from its flight controller's GPS, its trail and home, and follows it."""

import os
import subprocess
import sys
import tempfile
from pathlib import Path

SCRIPT = r"""
import sys, time
from PySide6.QtCore import Property, QObject, QPointF, QRectF, QUrl, Signal, QStandardPaths
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlComponent, QQmlEngine
from PySide6.QtQuick import QQuickWindow

QStandardPaths.setTestModeEnabled(True)
app = QGuiApplication([])

class Telemetry(QObject):
    changed = Signal()
    def __init__(self):
        super().__init__()
        self._t = {"connected": False}
        sys.path.insert(0, str(__import__("pathlib").Path(sys.argv[1]).parent))
        from telemetry_fields import TelemetryFields
        self._fields = TelemetryFields(self)
        self._fields.update(self._t)
    @Property("QVariantMap", notify=changed)
    def telemetry(self):
        return self._t
    @Property(QObject, constant=True)
    def fields(self):
        return self._fields
    def set(self, **t):
        self._t = t
        self._fields.update(t)
        self.changed.emit()

tel = Telemetry()

class Dish(QObject):
    changed = Signal()
    def __init__(self):
        super().__init__()
        self._p = {}
    @Property("QVariantMap", notify=changed)
    def position(self):
        return self._p

dish = Dish()

class Compass(QObject):  # osd_compass.OsdCompassRuntime: the one heading the compass and the map's arrow share
    changed = Signal()
    def __init__(self):
        super().__init__()
        self.source, self.value = "fc", -1.0  # a drone with a compass: the controller's heading
    @Property(str, notify=changed)
    def headingSource(self):
        return self.source
    @Property(float, notify=changed)
    def heading(self):
        return self.value

compass = Compass()
class Wind(QObject):  # wind_runtime.WindRuntime, a forecast at the drone's height
    changed = Signal()
    @Property(bool, notify=changed)
    def available(self):
        return True
    @Property("QVariantMap", notify=changed)
    def wind(self):
        return {"fromDeg": 90, "speedMs": 0.4, "gustMs": 0.6, "levelM": 10}
    @Property(str, notify=changed)
    def text(self):
        return "Вітер"

wind = Wind()
engine = QQmlEngine()
engine.rootContext().setContextProperty("windRuntime", wind)
engine.rootContext().setContextProperty("osdCompass", compass)
engine.rootContext().setContextProperty("telemetryRuntime", tel)
engine.rootContext().setContextProperty("starlinkDish", dish)
import tempfile, pathlib
sys.path.insert(0, str(pathlib.Path(sys.argv[1]).parent))
from map_marks import MapMarksRuntime
marks = MapMarksRuntime(pathlib.Path(tempfile.mkdtemp()) / "marks.json")
engine.rootContext().setContextProperty("mapMarks", marks)
from flight_track import FlightTrackRuntime
track = FlightTrackRuntime(tel, interval_ms=100)
engine.rootContext().setContextProperty("flightTrack", track)
from map_tiles import MapTilesRuntime
tiles = MapTilesRuntime(pathlib.Path(tempfile.mkdtemp()), tel, serve=False, run_async=False, fetcher=lambda *a, **k: b"")
engine.rootContext().setContextProperty("mapTiles", tiles)
track.setActive(True)
component = QQmlComponent(engine, QUrl.fromLocalFile(sys.argv[1]))
item = component.create()
assert item is not None, [e.toString() for e in component.errors()]
window = QQuickWindow()
item.setParentItem(window.contentItem())
item.setWidth(640); item.setHeight(360)
window.resize(640, 360)
window.show()

def child(name):
    def walk(i):
        if i.objectName() == name:
            return i
        for c in i.childItems():
            f = walk(c)
            if f is not None:
                return f
    return walk(item)

def pump(seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        app.processEvents()
        time.sleep(0.02)

pump(0.3)
# What lies over what: the reverse order of a «parent:» binding drew the trail over the arrow, the weather over all (F11).
drawn = [i.objectName() for i in sorted(child("flightMapItems").childItems(), key=lambda i: i.z())]
assert drawn.index("flightMapTrail") < drawn.index("flightMapHome") < drawn.index("flightMapDrone") < drawn.index("flightMapLostSeconds"), drawn
assert drawn[0] == "" and drawn.count("") >= 5 and drawn[1] == "flightMapTrail", ("the weather is under the trail", drawn)
assert not item.property("hasDrone")
assert child("flightMapNoDrone").isVisible(), "the pilot is told the map waits for coordinates"
# No GPS fix (indoors): the flight controller's 0, 0 is no place; the map stays and says why in one line.
tel.set(connected=True, latitude=0, longitude=0, gpsFix=0)
pump(0.5)
assert not item.property("hasDrone") and item.property("noFix")
assert child("flightMapNoDrone").isVisible()
assert child("flightMapNoDrone").property("text").startswith("GPS: ")
assert abs(item.property("centerLatitude")) > 1, "the map did not fly to 0, 0"
tel.set(connected=False)
pump(0.2)

tel.set(connected=True, latitude=50.45, longitude=30.52, heading=90, homeLatitude=50.44, homeLongitude=30.52)
pump(0.3)
assert item.property("hasDrone") and item.property("hasHome")
assert not child("flightMapNoDrone").isVisible()
assert item.property("zoom") >= 13, "from the country-wide view straight to where the drone is"
assert abs(item.property("centerLatitude") - 50.45) < 1e-6 and abs(item.property("centerLongitude") - 30.52) < 1e-6, "the map follows the drone"
assert child("flightMapView") is not None
tel.set(connected=True, latitude=50.46, longitude=30.52, heading=90, homeLatitude=50.44, homeLongitude=30.52)
pump(1.3)
assert item.property("trailLength") == 3, "the station's two points, then the arrow itself"

course = item.findChild(QObject, "flightMapCourseUp")
course.clicked.emit()
pump(0.2)
assert abs(item.property("mapBearing") - 90) < 0.5, "course up: the map turns with the drone"
course.clicked.emit()
pump(0.2)

# The wheel zooms one step a notch; while following, around the drone.
from PySide6.QtCore import QPointF
zoom = item.property("zoom")
item.zoomAt(-2, QPointF(100, 100))
pump(0.2)
assert abs(item.property("zoom") - (zoom - 2)) < 0.01, (zoom, item.property("zoom"))
assert abs(item.property("centerLatitude") - 50.46) < 1e-6, "following: the drone stays in the middle"
assert item.findChild(QObject, "flightMapFollow").property("on"), "a zoom is not a pan"
pump(0.4)

# Real wheel events while following (owner, 2.1.40: scrolling out jumped back in): a mouse notch is 120, a
# precision touchpad sends small fractions of it. The scale goes one way only, the follow timer keeps it.
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QWheelEvent

def wheel(angle=0, pixels=0):
    at = QPointF(200, 150)
    app.sendEvent(window, QWheelEvent(at, at, QPoint(0, pixels), QPoint(0, angle), Qt.NoButton, Qt.NoModifier,
                                      Qt.NoScrollPhase, False))
    pump(0.05)
    return item.property("zoom")

def one_way(levels, direction):
    assert all((b - a) * direction > 0 for a, b in zip(levels, levels[1:])), levels

for event in ({"angle": -120}, {"angle": -30}, {"pixels": -20}):
    item.zoomAt(16 - item.property("zoom"), QPointF(100, 100))
    step = abs(event.get("angle", 0) / 120 or event["pixels"] / 60)
    levels = [item.property("zoom")] + [wheel(**event) for _ in range(int(6 / step))]
    one_way(levels, -1)
    assert abs(levels[-1] - 10) < 0.01, (event, levels)
    pump(1.3)  # the once-a-second follow
    assert abs(item.property("zoom") - 10) < 0.01, ("following keeps the pilot's scale", item.property("zoom"))
    assert abs(child("flightMapLayer_imagery").property("zoomLevel") - item.property("zoom")) < 1e-6, "tiles at the same level"
    assert abs(item.property("centerLatitude") - 50.46) < 1e-6
    one_way([levels[-1]] + [wheel(**{k: -v for k, v in event.items()}) for _ in range(int(3 / step))], 1)
# «Стежити за дроном» pressed on a wide view still brings the map close to the drone.
follow = item.findChild(QObject, "flightMapFollow")
item.zoomAt(8 - item.property("zoom"), QPointF(100, 100))
follow.clicked.emit(); pump(0.1)
assert not follow.property("on") and abs(item.property("zoom") - 8) < 0.01
follow.clicked.emit(); pump(0.2)
assert follow.property("on") and abs(item.property("zoom") - 16) < 0.01, item.property("zoom")
pump(0.4)

assert item.findChild(QObject, "flightMapZoomIn") is None and item.findChild(QObject, "flightMapZoomOut") is None, (
    "no «+»/«−»: the mouse wheel zooms (owner 2026-12-10)"
)

# A pan by the pilot turns following off.
item.panTo(50.0, 30.0)
pump(0.6)
assert not item.findChild(QObject, "flightMapFollow").property("on")
# Points by MGRS: typed in the panel, drawn on the map, the drone's own MGRS shown.
assert child("flightMapDroneMgrs").isVisible()
item.setProperty("marksOpen", False)  # remembered between runs (flight-map.ini): start closed
pump(0.1)
item.findChild(QObject, "flightMapMarks").clicked.emit()
pump(0.2)
assert child("flightMapMarksPanel").isVisible()
field = item.findChild(QObject, "flightMapMgrsField")
field.setProperty("text", "36U UA 24182 91607")
item.findChild(QObject, "flightMapMgrsAdd").clicked.emit()
pump(0.2)
assert [m["name"] for m in marks.marks] == ["1"] and field.property("text") == ""
m = marks.marks[0]
assert abs(item.property("centerLatitude") - m["lat"]) < 1e-6 and abs(item.property("centerLongitude") - m["lon"]) < 1e-6, "the map goes to the typed point"
assert item.property("zoom") >= 15 and not item.property("follow")

# A right click on a flag removes it at once (the flag wins over adding); «Скасувати» brings it back.
from PySide6.QtTest import QTest
from PySide6.QtCore import Qt, QPoint
item.findChild(QObject, "flightMapMarks").clicked.emit()
pump(0.2)
p = item.markPoint(0)
QTest.mouseMove(window, QPoint(int(p.x()), int(p.y())))
pump(0.3)
assert item.property("hoveredMark") == 0, "the flag under the pointer is lit"
QTest.mouseClick(window, Qt.RightButton, Qt.NoModifier, QPoint(int(p.x()), int(p.y())))
pump(0.3)
assert marks.marks == [] and child("flightMapUndo").isVisible(), "removed at once, no new point, «Скасувати» offered"
item.findChild(QObject, "flightMapUndoButton").clicked.emit()
pump(0.2)
assert [x["name"] for x in marks.marks] == ["1"] and not child("flightMapUndo").isVisible()
QTest.mouseClick(window, Qt.RightButton, Qt.NoModifier, QPoint(600, 320))
pump(0.3)
assert len(marks.marks) == 2, "a right click on the empty map still adds a point"
# «Прибрати всі (2)» asks first; «Ні» keeps them, «Так» clears, «Скасувати» brings them back.
item.findChild(QObject, "flightMapMarks").clicked.emit()
pump(0.2)
clear = item.findChild(QObject, "flightMapMarksClear")
assert clear.property("text") == "Прибрати всі (2)"
clear.clicked.emit(); pump(0.1)
assert item.property("clearAsked")
item.findChild(QObject, "flightMapMarksClearNo").clicked.emit(); pump(0.1)
assert len(marks.marks) == 2 and not item.property("clearAsked")
clear.clicked.emit(); pump(0.1)
item.findChild(QObject, "flightMapMarksClearYes").clicked.emit(); pump(0.2)
assert marks.marks == [] and child("flightMapUndo").isVisible()
item.findChild(QObject, "flightMapUndoButton").clicked.emit(); pump(0.2)
assert len(marks.marks) == 2

# Dragging moves the map with the pointer and it stops where it is let go (no throw, no tilt).
from PySide6.QtTest import QTest
from PySide6.QtCore import Qt, QPoint
z = item.property("zoom")
lon0 = item.property("centerLongitude")
QTest.mousePress(window, Qt.LeftButton, Qt.NoModifier, QPoint(320, 180))
for i in range(1, 4):
    QTest.mouseMove(window, QPoint(320 + 50 * i, 180), 16)
    pump(0.02)
QTest.mouseRelease(window, Qt.LeftButton, Qt.NoModifier, QPoint(470, 180))
lon1 = item.property("centerLongitude")
pump(0.8)
expected = 150 * 360 / (256 * 2 ** z)
assert abs((lon0 - lon1) - expected) < expected * 0.05, (lon0 - lon1, expected)
assert abs(item.property("centerLongitude") - lon1) < 1e-9, "the map does not slide on after the mouse is let go"
# Coordinates: a click copies MGRS, the right button latitude, longitude.
item.copy(child("flightMapDroneMgrs").property("mgrs"))
assert QGuiApplication.clipboard().text().startswith("36U") and child("flightMapCopied").isVisible()
# The home point can be hidden; there is no line home.
assert item.findChild(QObject, "flightMapHomeLine") is None
assert child("flightMapHome").isVisible()
item.findChild(QObject, "flightMapShowHome").clicked.emit()
pump(0.2)
assert not child("flightMapHome").isVisible()
item.findChild(QObject, "flightMapShowHome").clicked.emit()
# The position lost: the last known one stays, grey, with the seconds since.
tel.set(connected=False)
pump(2.5)
assert item.property("hasDrone") and item.property("lastKnown") and not item.property("fromStarlink")
assert child("flightMapLostSeconds").isVisible() and item.property("lostSeconds") >= 2
assert item.property("trailLength") == 3, "the trail stays and still reaches the grey arrow"
# «Слід дрона»: switched off nothing is drawn (not even the piece to the arrow), back on it is the same line again.
shown = item.property("trailLength")
assert shown == 3 and child("flightMapTrail").property("visible"), shown
tiles.setShowTrail(False)
pump(0.3)
assert item.property("trailLength") == 0 and not child("flightMapTrail").isVisible()
tiles.setShowTrail(True)
tiles.setTrailMinutes(0)
pump(0.3)
assert item.property("trailLength") == shown and child("flightMapTrail").isVisible()
tiles.setTrailMinutes(2)
pump(0.3)
assert item.property("trailLength") == shown, "the points are seconds old: all inside the last 2 minutes"
# Leaving the flight screen forgets it.
track.setActive(False)
pump(0.2)
assert not item.property("lastKnown") and item.property("trailLength") == 0
# No GPS from the flight controller: the dish's own position, marked as such.
tel.set(connected=False)
dish._p = {"lat": 48.5, "lon": 35.0, "alt": 150.0}
dish.changed.emit()
pump(0.3)
assert item.property("hasDrone") and item.property("fromStarlink")
assert not child("flightMapNoDrone").isVisible(), "Starlink shows the drone: no «no GPS» line over the map"
assert child("flightMapDroneMgrs").childItems()[0].property("text").endswith("джерело: Starlink"), "the source, said once"
assert child("flightMapFromStarlink") is None
tel.set(connected=True, latitude=50.45, longitude=30.52, heading=90)
pump(0.2)
assert not item.property("fromStarlink"), "the flight controller's GPS comes first"
# The arrow turns by the shared heading: none → a ring; the dish's less the mount angle; the controller's own value.
compass.source = ""
compass.changed.emit()
pump(0.1)
assert not item.property("hasHeading") and child("flightMapDrone") is not None
compass.source, compass.value = "starlink", 45.0
compass.changed.emit()
pump(0.1)
assert item.property("hasHeading") and abs(item.property("heading") - 45.0) < 1e-6
compass.source = "fc"
compass.changed.emit()
pump(0.1)
assert abs(item.property("heading") - 90.0) < 1e-6, "the controller's own value, not the dish's"
compass.source, compass.value = "fc", -1.0
compass.changed.emit()
pump(0.1)
# The map's look (the ⚙ of the «Мапа» tile): the base, layers ticked over it, the dimming under the drone.
assert child("flightMapLayer_imagery") is not None and child("flightMapLayer_roads") is None
assert not child("flightMapDim").isVisible()
tiles.setLayer("roads", True)
tiles.setLayer("places", True)
pump(0.3)
assert child("flightMapLayer_roads").isVisible() and child("flightMapLayer_places").isVisible()
tiles.setBaseMap("streets")
pump(0.3)
assert child("flightMapLayer_streets") is not None and child("flightMapLayer_imagery") is None, "only the chosen base"
assert child("flightMapLayer_roads") is not None, "the layers stay over the new base"
tiles.setLayer("roads", False)
tiles.setDim(50)
pump(0.3)
assert child("flightMapLayer_roads") is None and child("flightMapLayer_places") is not None
dim = child("flightMapDim")
assert dim.isVisible() and abs(dim.property("opacity") - 0.5) < 1e-6
order = child("flightMapView").childItems()
assert order.index(dim) < order.index(child("flightMapItems")), "the drone, trail and marks stay bright over the dimming"
assert child("flightMapDrone").isVisible()
assert child("flightMapCredit").childItems()[0].property("text").startswith("© Esri, HERE")
# Never deeper than Esri has pictures where the map looks.
tiles._detail = 17
tiles.detailChanged.emit()
item.zoomAt(5, QPointF(100, 100))
pump(0.3)
assert item.property("zoom") <= 17.001, item.property("zoom")
tiles._detail = 15
tiles.detailChanged.emit()
pump(0.3)
assert item.property("zoom") <= 15.001, ("a map already deeper pulls back", item.property("zoom"))
# No two of the map's labels cross, at the smallest window and at a large one (owner 2026-12-16).
tel.set(connected=False)
tiles._detail = 17
track.setActive(True)
def boxes():
    found = []
    for name in ("flightMapWind", "flightMapUndo", "flightMapCopied", "flightMapNoDrone", "flightMapAhead",
                 "flightMapDroneMgrs", "flightMapCredit"):
        it = child(name)
        if it is not None and it.isVisible():
            found.append((name, it.mapRectToItem(item, QRectF(0, 0, it.width(), it.height()))))
    return found
tel.set(connected=True, latitude=0, longitude=0, gpsFix=0)
for position in ({"lat": 48.5, "lon": 35.0, "alt": 150.0}, {}):
    dish._p = position
    dish.changed.emit()
    marks.addMgrs(marks.mgrsOf(48.5, 35.0), "x")
    marks.remove(0)
    item.setProperty("marksOpen", False)
    item.setProperty("copiedText", "37U CQ 71115 12471")
    for w, h in ((240, 135), (360, 220), (900, 600), (480, 270), (700, 500)):
        item.setWidth(w); item.setHeight(h); window.resize(w, h)
        pump(0.3)
        # The picture layers reach one tile beyond the window on every side, centred on it (test_flight_map_edge_qml).
        spare = item.property("overscan")
        for nm, out in (("flightMapLayer_streets", spare), ("flightMapLayer_places", spare), ("flightMapItems", 0)):
            m = child(nm)
            assert abs(m.property("width") - w - 2 * out) < 0.5 and abs(m.property("height") - h - 2 * out) < 0.5, (nm, w, h)
            corner = m.mapToScene(QPointF(0, 0))
            assert abs(corner.x() + out) < 0.5 and abs(corner.y() + out) < 0.5, (nm, "centred on the window", w, h)
        lay, top = child("flightMapLayer_streets"), child("flightMapItems")
        assert abs(lay.property("zoomLevel") - top.property("zoomLevel")) < 1e-6, "layer zoom follows the map"
    for w, h in ((240, 135), (360, 220), (900, 600)):
        item.setWidth(w); item.setHeight(h); window.resize(w, h)
        pump(0.3)
        shown = boxes()
        assert {"flightMapCredit", "flightMapWind", "flightMapUndo"} <= {n for n, _ in shown}, shown
        for i, (name, a) in enumerate(shown):
            assert a.left() >= -0.5 and a.right() <= w + 0.5, (w, h, name, a)
            for other, b in shown[i + 1:]:
                if h < 200 and "flightMapWind" in (name, other):
                    continue  # three passing messages at once do not fit the smallest window under the wind
                assert not a.intersects(b), (w, h, name, other, a, b)
print("ok")
"""


def test_flight_map_shows_and_follows_the_drone():
    with tempfile.TemporaryDirectory() as home:
        env = dict(os.environ, QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software", HOME=home, XDG_DATA_HOME=home)
        result = subprocess.run(
            [sys.executable, "-c", SCRIPT, str(Path(__file__).resolve().parent / "FlightMap.qml")],
            cwd=Path(__file__).resolve().parent,
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
        )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "ok" in result.stdout
