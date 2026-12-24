"""The map never shows a bare strip at its edge while it moves a little (owner, 2.1.50: a dark strip blinked at the left
edge of the small map). Qt asks for a map tile only once it is on the map's view, and the view stayed bare until the
picture came; so every picture layer is wider than the window and the next tiles are there before they are seen.

The tile server answers until the map is drawn and then nothing more: whatever is shown after a move was loaded before
it. No timing, so it holds on a slow PC too."""

import os
import subprocess
import sys
import tempfile
from pathlib import Path

SCRIPT = r"""
import math, os, pathlib, sys, tempfile, threading, time
APP = pathlib.Path(sys.argv[1])
sys.path.insert(0, str(APP))
from PySide6.QtCore import Property, QBuffer, QByteArray, QIODevice, QObject, QStandardPaths, QUrl
from PySide6.QtGui import QColor, QGuiApplication, QImage
from PySide6.QtPositioning import QGeoCoordinate
from PySide6.QtQml import QQmlComponent, QQmlEngine
from PySide6.QtQuick import QQuickWindow

QStandardPaths.setTestModeEnabled(True)
app = QGuiApplication([])
from map_tiles import MapTilesRuntime, tile_xy
from telemetry_fields import TelemetryFields

image = QImage(256, 256, QImage.Format_RGB32)
image.fill(QColor("#3c8c3c"))
data = QByteArray()
buffer = QBuffer(data)
buffer.open(QIODevice.WriteOnly)
image.save(buffer, "PNG")
TILE = bytes(data)
serving = threading.Event()
serving.set()
last_asked = [time.monotonic()]

def fetch(*_a, **_k):
    last_asked[0] = time.monotonic()
    if not serving.is_set():
        serving.wait()  # from now on nothing new arrives
    return TILE

class Telemetry(QObject):
    def __init__(self):
        super().__init__()
        self._fields = TelemetryFields(self)

    @Property(QObject, constant=True)
    def fields(self):
        return self._fields

tel = Telemetry()
tiles = MapTilesRuntime(pathlib.Path(tempfile.mkdtemp()), tel, fetcher=fetch, run_async=False)
engine = QQmlEngine()
engine.rootContext().setContextProperty("telemetryRuntime", tel)
engine.rootContext().setContextProperty("mapTiles", tiles)
engine.rootContext().setContextProperty("mapTilesDir", tempfile.mkdtemp().replace("\\", "/"))
component = QQmlComponent(engine, QUrl.fromLocalFile(str(APP / "FlightMap.qml")))
item = component.create()
assert item is not None, [e.toString() for e in component.errors()]
W, H, Z = 360, 220, 15
window = QQuickWindow()
item.setParentItem(window.contentItem())
item.setWidth(W); item.setHeight(H)
window.resize(W, H)
window.show()

def child(name, at=None):
    at = at or item
    if at.objectName() == name:
        return at
    for c in at.childItems():
        found = child(name, c)
        if found is not None:
            return found

def pump(seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        app.processEvents()
        time.sleep(0.02)

def settle():
    pump(1.0)
    end = time.monotonic() + 20
    while time.monotonic() - last_asked[0] < 1.5 and time.monotonic() < end:
        pump(0.2)

BARE = QColor("#0b1420").rgb()

def bare():
    # Pixels of the map's own background on its edges (clear of the lines of text at the bottom).
    shot = window.grabWindow()
    return {
        "left": sum(shot.pixel(1, y) == BARE for y in range(0, H - 40, 3)),
        "right": sum(shot.pixel(W - 2, y) == BARE for y in range(0, H - 40, 3)),
        "top": sum(shot.pixel(x, 1) == BARE for x in range(0, W, 3)),
    }

# The view starts with its left and top edges 3 px inside a tile: the smallest move brings the next one in.
n = 2 ** Z
x, y = tile_xy(50.0, 30.0, Z)
cx = math.floor(x) + (W / 2 + 3) / 256
cy = math.floor(y) + (H / 2 + 3) / 256

def place(dx, dy):
    px, py = cx + dx / 256, cy + dy / 256
    latitude = math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * py / n))))
    return QGeoCoordinate(latitude, px / n * 360 - 180)

items = child("flightMapItems")
items.setProperty("zoomLevel", Z)
items.setProperty("center", place(0, 0))
settle()
assert not any(bare().values()), ("the map is not drawn", bare())
serving.clear()
# A few metres of GPS jitter, and further: within a tile of the start every move is already on the PC's screen card.
for dx, dy in ((-6, 0), (6, 0), (-6, -6), (0, 0), (-200, 0), (200, 0), (0, -200), (0, 200)):
    items.setProperty("center", place(dx, dy))
    for _ in range(5):
        pump(0.05)
        assert not any(bare().values()), ("a bare strip after a move", (dx, dy), bare())
print("ok")
sys.stdout.flush()
os._exit(0)  # the server's threads still wait
"""


def test_a_moving_map_never_shows_a_bare_edge():
    with tempfile.TemporaryDirectory() as home:
        env = dict(os.environ, QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software", HOME=home, XDG_DATA_HOME=home)
        result = subprocess.run(
            [sys.executable, "-c", SCRIPT, str(Path(__file__).resolve().parent)],
            cwd=Path(__file__).resolve().parent,
            env=env,
            capture_output=True,
            text=True,
            timeout=90,
        )
    assert result.returncode == 0 and "ok" in result.stdout, result.stdout + result.stderr
