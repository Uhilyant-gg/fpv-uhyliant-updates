"""«Захват цілі» on the flight screen's side panel (owner 2026-12-11): ONE tile switches capture on/off (T), its ⚙ sets
the zone at a capture and the mark's shape, colour, size (a slider: «ящик N м з 40 м» → px) and opacity (no preview: the
video shows it); kept by the station."""

import os
import subprocess
import sys
from pathlib import Path

SCRIPT = r"""
import os, sys
from pathlib import Path
from PySide6.QtCore import Property, QMetaObject, QObject, QUrl, Signal, Slot
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlComponent, QQmlEngine
from PySide6.QtQuick import QQuickWindow

MODE = sys.argv[1]
SHOT = sys.argv[2] if len(sys.argv) > 2 else ''
app = QGuiApplication(sys.argv)
calls = []


def prop(kind, name, notify):
    return Property(kind, lambda self: self.values[name], notify=notify)


class Zone(QObject):
    changed = Signal()
    values = {'available': MODE != 'old', 'enabled': True, 'active': True, 'zoom': 4.0, 'size': 30,
              'place': 'br', 'busy': False, 'mode': 'camera', 'showing': True, 'autoZoom': True, 'autoZoomNow': False,
              'info': 'зараз ×4,0 · без втрати чіткості до ×6,7 · процесор камери 7 %',
              'message': {'usb': 'Камері не вистачає ресурсу на дві картинки: USB-камера в пріоритеті. Вимкніть USB-картинку',
                          'old': 'Прошивка камери не має зони: оновіть Uhiles'}.get(MODE, ''), 'window': {'valid': False}}
    available = prop(bool, 'available', changed)
    enabled = prop(bool, 'enabled', changed)
    active = prop(bool, 'active', changed)
    zoom = prop(float, 'zoom', changed)
    size = prop(int, 'size', changed)
    place = prop(str, 'place', changed)
    busy = prop(bool, 'busy', changed)
    mode = prop(str, 'mode', changed)
    showing = prop(bool, 'showing', changed)
    info = prop(str, 'info', changed)
    message = prop(str, 'message', changed)
    window = prop('QVariantMap', 'window', changed)
    hasTarget = prop(bool, 'active', changed)
    autoZoom = prop(bool, 'autoZoom', changed)
    autoZoomNow = prop(bool, 'autoZoomNow', changed)

    @Slot(bool)
    def setAutoZoom(self, on):
        calls.append(('auto', on))

    @Slot()
    def toggle(self):
        calls.append('toggle')

    @Slot(bool)
    def setEnabled(self, on):
        calls.append(('enabled', on))

    @Slot(float)
    def setZoom(self, f):
        calls.append(('zoom', f))

    @Slot(int)
    def setSize(self, s):
        calls.append(('size', s))

    @Slot(str)
    def setPlace(self, p):
        calls.append(('place', p))

    @Slot()
    def clearTarget(self):
        calls.append('clear')

    @Slot(float)
    def zoomBy(self, s):
        calls.append(('zoomBy', s))


class Windows(QObject):
    changed = Signal()

    @Property('QVariantList', notify=changed)
    def sources(self):
        return [{'id': 'map', 'kind': 'map', 'name': 'Мапа', 'slot': -1, 'number': 0}]

    @Property('QVariantList', notify=changed)
    def windows(self):
        return []

    @Property(int, notify=changed)
    def openCount(self):
        return 0

    @Property(str, notify=changed)
    def mainId(self):
        return 'main'

    @Property(str, notify=changed)
    def mainDeviceId(self):
        return 'c1'

    @Property(str, notify=changed)
    def mainName(self):
        return 'Кам 1'

    @Slot(str, result=int)
    def open(self, stream):
        calls.append(('open', stream))
        return 0

    @Slot(int)
    def close(self, index):
        calls.append(('close', index))


class Simple(QObject):
    changed = Signal()

    def __init__(self, **values):
        super().__init__()
        self.values = values


def simple(**values):
    attrs = {k: Property(type(v) if not isinstance(v, dict) else 'QVariantMap',
                         (lambda name: lambda self: self.values[name])(k), notify=Simple.changed)
             for k, v in values.items()}
    attrs['toggle'] = Slot()(lambda self: None)
    attrs['toggleMute'] = Slot()(lambda self: None)
    attrs['setOSDEnabled'] = Slot(bool)(lambda self, on: None)
    cls = type('Fake', (Simple,), attrs)
    return cls(**values)


engine = QQmlEngine()
here = Path(os.environ['APP_DIR'])
engine.addImportPath(str(here))
ctx = engine.rootContext()
zone, windows = Zone(), Windows()
ctx.setContextProperty('cameraZone', zone)
import target_look
look = target_look.TargetLook(Path(os.environ['LOOK_PATH']))
ctx.setContextProperty('targetLook', look)
ctx.setContextProperty('cameraPip', None)
ctx.setContextProperty('extraWindows', windows)
ctx.setContextProperty('linkMonitor', simple(lost=False))
ctx.setContextProperty('streamWorkspace', simple(state={'primaryId': 'main'}))
ctx.setContextProperty('cameraAudio', simple(available=False, muted=False, playing=False, text=''))
ctx.setContextProperty('station', simple(osdEnabled=True))
ctx.setContextProperty('landingZoneRuntime', simple(enabled=False))
component = QQmlComponent(engine, QUrl.fromLocalFile(str(here / 'StreamsSidebar.qml')))
bar = component.create()
assert bar is not None, component.errorString()
window = QQuickWindow()
window.resize(460, 720)
window.setColor('#11161e')
bar.setParentItem(window.contentItem())
bar.setProperty('height', 720)
bar.setProperty('width', 64)
window.show()
for _ in range(20):
    app.processEvents()


def find(item, name):
    if item.objectName() == name:
        return item
    for child in item.childItems():
        hit = find(child, name)
        if hit is not None:
            return hit
    return None


def tiles(item, name, out):
    if item.objectName() == name:
        out.append(item)
    for child in item.childItems():
        tiles(child, name, out)
    return out



def pump(n=10):
    for _ in range(n):
        app.processEvents()


tile = find(bar, 'sideTarget')
assert tile is not None and tile.property('visible') and tile.property('iconKind') == 'target'
assert find(bar, 'sideZone') is None, 'one tile (owner 2026-12-11)'
assert tile.mapToItem(bar, 0, 0).y() > find(bar, 'sideMap').mapToItem(bar, 0, 0).y(), 'in the bottom group, below the map'
assert tile.property('on') and '(T)' in tile.property('hint')
QMetaObject.invokeMethod(tile, 'clicked')
pump()
assert not look.enabled and not tile.property('on'), 'a click switches capture off'
QMetaObject.invokeMethod(tile, 'clicked')
pump()
assert look.enabled
QMetaObject.invokeMethod(tile, 'settingsRequested')
pump(20)
popup = bar.findChild(QObject, 'targetPopup')
assert popup is not None and popup.property('visible')
top, h = popup.property('y'), popup.property('height')
assert top >= 0 and top + h <= 720 + 0.5, (top, h)
content = popup.property('contentItem')
size = find(content, 'targetSizeText')
assert 'ящик 1 м з 40 м' in size.property('text') and '≈14 px' in size.property('text'), size.property('text')
if SHOT:  # as it opens: the owner's defaults
    window.grabWindow().save(SHOT)
assert find(content, 'targetPreviewMark1') is None, 'no live preview (owner 2026-12-11): the video shows it'
assert find(content, 'targetPreset_2') is None and find(content, 'targetReset') is None, 'a slider only, no «Як із заводу»'
look.setMetres(2)
pump()
assert '≈28 px' in size.property('text'), size.property('text')
assert find(content, 'targetMetres').property('value') == 2.0
QMetaObject.invokeMethod(find(content, 'targetShape_circle'), 'clicked')
pump()
assert look.shape == 'circle' and find(content, 'targetShape_circle').property('highlighted')
green = find(content, 'targetColour_green')
assert green is not None and green.property('chosen'), 'green as before by default'
for key in ('white', 'yellow', 'cyan', 'red'):
    assert find(content, 'targetColour_' + key) is not None, key
look.setColour('red')
pump()
assert find(content, 'targetColour_red').property('chosen') and not green.property('chosen')
assert look.colourHex == '#ff6b6b'
look.setShape('corners'); look.setMetres(1); look.setColour('green')
pump(20)
print('OK')
"""


def test_the_target_tile_switches_capture_and_its_menu_sets_the_box(tmp_path):
    env = dict(
        os.environ,
        APP_DIR=str(Path(__file__).parent),
        LOOK_PATH=str(tmp_path / "target-look.json"),
        QT_QPA_PLATFORM=os.environ.get("QT_QPA_PLATFORM", "offscreen"),
    )
    shot = os.environ.get("TARGET_MENU_SHOT", "")
    done = subprocess.run(
        [sys.executable, "-c", SCRIPT, "camera", shot],
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        cwd=Path(__file__).parent,
    )
    assert done.returncode == 0 and "OK" in done.stdout, done.stdout + done.stderr
