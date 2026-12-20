"""The map's ⚙ on the «Мапа» tile of the side panel (owner 2026-12-10): the base («Супутник» / «Схема»), the layers
ticked over it one by one and «Затемнення мапи», kept by the station (mapTiles)."""

import os
import subprocess
import sys
import tempfile
from pathlib import Path

SCRIPT = r"""
import os, sys, tempfile
from pathlib import Path
from PySide6.QtCore import Property, QMetaObject, QObject, QUrl, Signal, Slot
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlComponent, QQmlEngine
from PySide6.QtQuick import QQuickWindow

app = QGuiApplication(sys.argv)
here = Path(os.environ['APP_DIR'])
sys.path.insert(0, str(here))
from map_tiles import MapTilesRuntime


class Telemetry:
    telemetry = {}


class Windows(QObject):
    changed = Signal()
    sources = Property('QVariantList', lambda self: [{'id': 'map', 'kind': 'map', 'name': 'Мапа', 'slot': -1}], notify=changed)
    windows = Property('QVariantList', lambda self: [], notify=changed)
    openCount = Property(int, lambda self: 0, notify=changed)
    mainId = Property(str, lambda self: 'main', notify=changed)
    mainDeviceId = Property(str, lambda self: 'c1', notify=changed)
    mainName = Property(str, lambda self: 'Кам 1', notify=changed)


class Simple(QObject):
    changed = Signal()

    def __init__(self, **values):
        super().__init__()
        self.values = values


def simple(**values):
    attrs = {k: Property(type(v) if not isinstance(v, dict) else 'QVariantMap',
                         (lambda name: lambda self: self.values[name])(k), notify=Simple.changed)
             for k, v in values.items()}
    return type('Fake', (Simple,), attrs)(**values)


ini = str(Path(tempfile.mkdtemp()) / 'flight-map.ini')
tiles = MapTilesRuntime(Path(tempfile.mkdtemp()), Telemetry(), serve=False, run_async=False, look_path=ini)
engine = QQmlEngine()
engine.addImportPath(str(here))
ctx = engine.rootContext()
ctx.setContextProperty('mapTiles', tiles)
ctx.setContextProperty('cameraZone', None)
ctx.setContextProperty('cameraPip', None)
kept = {
    'extraWindows': Windows(),
    'linkMonitor': simple(lost=False),
    'streamWorkspace': simple(state={'primaryId': 'main'}),
    'cameraAudio': simple(available=False, muted=False, playing=False, text=''),
    'station': simple(osdEnabled=True),
    'landingZoneRuntime': simple(enabled=False),
}
for name, obj in kept.items():
    ctx.setContextProperty(name, obj)
component = QQmlComponent(engine, QUrl.fromLocalFile(str(here / 'StreamsSidebar.qml')))
bar = component.create()
assert bar is not None, component.errorString()
window = QQuickWindow()
window.resize(420, 640)
bar.setParentItem(window.contentItem())
bar.setProperty('height', 640)
bar.setProperty('width', 64)
window.show()


def pump(n=10):
    for _ in range(n):
        app.processEvents()


def find(item, name):
    if item.objectName() == name:
        return item
    for child in item.childItems():
        hit = find(child, name)
        if hit is not None:
            return hit
    return None


pump(20)
tile = find(bar, 'sideMap')
assert tile.property('settings'), 'the map tile has a gear'
assert 'вигляд мапи: супутник' in tile.property('hint')
QMetaObject.invokeMethod(tile, 'settingsRequested')
pump()
popup = bar.findChild(QObject, 'mapPopup')
assert popup.property('opened'), 'the gear opens the map look'
content = popup.property('contentItem')
assert find(content, 'mapBase_imagery').property('highlighted') and not find(content, 'mapBase_streets').property('highlighted')
roads = find(content, 'mapLayer_roads')
assert not roads.property('checked')
assert [c['name'] for c in tiles.layerChoices] == ['Дороги', 'Назви і кордони']
assert find(content, 'mapLayer_places') is not None
QMetaObject.invokeMethod(find(content, 'mapBase_streets'), 'clicked')
roads.setProperty('checked', True)
QMetaObject.invokeMethod(roads, 'toggled')
pump()
assert tiles.baseMap == 'streets' and tiles.layers == ['roads']
assert find(content, 'mapBase_streets').property('highlighted')
bright = find(content, 'mapBrightness')
assert bright.property('value') == 100
bright.setProperty('value', 60)
QMetaObject.invokeMethod(bright, 'moved')
pump()
assert tiles.brightness == 60 and tiles.dim == 40
trail = find(content, 'mapTrail')
assert trail.property('checked') and find(content, 'mapTrailLen_10').property('highlighted')
QMetaObject.invokeMethod(find(content, 'mapTrailLen_2'), 'clicked')
trail.setProperty('checked', False)
QMetaObject.invokeMethod(trail, 'toggled')
pump()
assert tiles.trailMinutes == 2 and not tiles.showTrail
assert find(content, 'mapTrailLen_2').property('highlighted')
for name, getter in (('mapObstacles', lambda: tiles.overlays.showObstacles), ('mapWeather_rain', lambda: tiles.overlays.showRain),
                     ('mapWeather_cloud', lambda: tiles.overlays.showCloud), ('mapWeather_wind', lambda: tiles.overlays.showWind)):
    sw = find(content, name)
    assert not sw.property('checked') and not getter(), name
    sw.setProperty('checked', True)
    QMetaObject.invokeMethod(sw, 'toggled')
    pump()
    assert getter(), name
assert tiles.overlays.showRain and tiles.overlays.showCloud and tiles.overlays.showWind, 'all three weather switches at once'
reset = find(content, 'mapBrightnessReset')
QMetaObject.invokeMethod(reset, 'clicked')
pump()
assert tiles.brightness == 100
bright.setProperty('value', 60)
QMetaObject.invokeMethod(bright, 'moved')
again = MapTilesRuntime(Path(tempfile.mkdtemp()), Telemetry(), serve=False, run_async=False, look_path=ini)
assert (again.baseMap, again.layers, again.brightness) == ('streets', ['roads'], 60), 'the station remembers the look'
assert (again.showTrail, again.trailMinutes) == (False, 2)
print('ok')
"""


def test_the_map_tiles_gear_sets_the_base_layers_and_dimming():
    with tempfile.TemporaryDirectory() as home:
        env = dict(
            os.environ,
            APP_DIR=str(Path(__file__).parent),
            QT_QPA_PLATFORM=os.environ.get("QT_QPA_PLATFORM", "offscreen"),
            HOME=home,
        )
        done = subprocess.run([sys.executable, "-c", SCRIPT], env=env, capture_output=True, text=True, timeout=120)
    assert done.returncode == 0 and "ok" in done.stdout, done.stdout + done.stderr
