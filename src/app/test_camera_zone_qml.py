"""The zone composed on the camera in the flight screen's side panel (owner, 2026-12-10): the «Зона» tile switches the
camera's window, its ⚙ opens the same kind of menu as the USB picture's (on/off, zoom, size, corner, swap)."""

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
    values = {'available': MODE != 'old', 'enabled': True, 'active': True, 'swapped': False, 'zoom': 4.0, 'size': 30,
              'place': 'br', 'busy': False, 'mode': 'camera', 'showing': True, 'autoZoom': True, 'autoZoomNow': False,
              'info': 'зараз ×4,0 · без втрати чіткості до ×6,7 · процесор камери 7 %',
              'message': {'usb': 'Камері не вистачає ресурсу на дві картинки: USB-камера в пріоритеті. Вимкніть USB-картинку',
                          'old': 'Прошивка камери не має зони: оновіть Uhiles'}.get(MODE, ''), 'window': {'valid': False}}
    available = prop(bool, 'available', changed)
    enabled = prop(bool, 'enabled', changed)
    active = prop(bool, 'active', changed)
    swapped = prop(bool, 'swapped', changed)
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
    def swap(self):
        calls.append('swap')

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
ctx.setContextProperty('cameraZone', zone)  # 'old': a camera whose image has no zone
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
window.resize(420, 640)
window.setColor('#11161e')
bar.setParentItem(window.contentItem())
bar.setProperty('height', 640)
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


assert not [t for t in tiles(bar, 'sideStream', []) if t.property('iconKind') == 'zone'], 'not among the streams'
zone_tile = find(bar, 'sideZone')  # owner 2026-12-10: in the bottom group, with the map and the OSD
assert zone_tile is not None and zone_tile.property('iconKind') == 'zone'
assert zone_tile.mapToItem(bar, 0, 0).y() > find(bar, 'sideMap').mapToItem(bar, 0, 0).y()
QMetaObject.invokeMethod(zone_tile, 'clicked')
for _ in range(5):
    app.processEvents()
if MODE == 'old':
    # an image without the zone: no window of the station's (owner 2026-12-10: one zoom window, the camera's); the
    # click opens the zone's ⚙, which says why
    assert calls == [], calls
    assert not zone_tile.property('on') and zone_tile.property('muted') and zone_tile.property('settings')
    for _ in range(20):
        app.processEvents()
    popup = bar.findChild(QObject, 'zonePopup')
    assert popup is not None and popup.property('visible'), 'the ⚙ opens and says why'
    msg = find(popup.property('contentItem'), 'zoneMessage')
    assert msg.property('visible') and 'оновіть Uhiles' in msg.property('text')
    print('OK')
    sys.exit(0)
assert calls == ['toggle'], calls
assert zone_tile.property('on') and zone_tile.property('settings')
QMetaObject.invokeMethod(zone_tile, 'settingsRequested')
for _ in range(20):
    app.processEvents()
popup = bar.findChild(QObject, 'zonePopup')
assert popup is not None and popup.property('visible'), 'the ⚙ opens the zone menu'
# Owner 2.1.13: opened from the bottom tile the menu ran off the screen and the FC OSD showed through it.
for _ in range(10):
    app.processEvents()
top, h = popup.property('y'), popup.property('height')
assert top >= 0 and top + h <= 640 + 0.5, (top, h)
assert popup.property('background').property('color').alphaF() == 1.0, 'opaque'
content = popup.property('contentItem')
assert find(content, 'zoneEnabled') is None, 'no on/off switch: the tile click does it (owner 2026-12-10)'
place = find(content, 'zonePlace_tl')
QMetaObject.invokeMethod(place, 'clicked')
QMetaObject.invokeMethod(find(content, 'zoneSwap'), 'clicked')
assert ('place', 'tl') in calls and 'swap' in calls, calls
assert find(content, 'zonePlace_br').property('highlighted')
auto = find(content, 'zoneAutoZoom')
assert auto.property('checked'), '«Збільшення: Авто» by default'
assert find(content, 'zoneAutoPaused').property('visible'), 'the pilot zoomed himself: says when «Авто» comes back'
QMetaObject.invokeMethod(auto, 'toggle')
QMetaObject.invokeMethod(auto, 'toggled')
assert ('auto', False) in calls, calls
assert find(content, 'zoneInfo').property('visible')
assert find(content, 'zoneMessage').property('visible') == (MODE == 'usb')
# a window lower than the menu: it stays inside and scrolls
popup.close()
window.resize(420, 300)
bar.setProperty('height', 300)
for _ in range(10):
    app.processEvents()
QMetaObject.invokeMethod(zone_tile, 'settingsRequested')
for _ in range(20):
    app.processEvents()
top, h = popup.property('y'), popup.property('height')
assert top >= 0 and top + h <= 300 + 0.5, (top, h)
scroll = find(popup.property('contentItem'), 'zonePopupScroll') or popup.property('contentItem')
assert scroll.property('contentHeight') > scroll.property('height') + 1, 'the rest scrolls'
popup.close()
window.resize(420, 640)
bar.setProperty('height', 640)
QMetaObject.invokeMethod(zone_tile, 'settingsRequested')
if SHOT:
    for _ in range(10):
        app.processEvents()
    window.grabWindow().save(SHOT)
print('OK')
"""


def _run(mode, shot=""):
    env = dict(
        os.environ, APP_DIR=str(Path(__file__).parent), QT_QPA_PLATFORM=os.environ.get("QT_QPA_PLATFORM", "offscreen")
    )
    done = subprocess.run(
        [sys.executable, "-c", SCRIPT, mode, shot], env=env, capture_output=True, text=True, timeout=120
    )
    assert done.returncode == 0 and "OK" in done.stdout, done.stdout + done.stderr


def test_the_zone_tile_switches_the_cameras_window_and_its_menu_sets_it():
    _run("camera", os.environ.get("ZONE_MENU_SHOT", ""))


def test_the_menu_says_when_the_usb_picture_took_the_camera():
    _run("usb")


def test_an_image_without_the_zone_says_why_and_opens_no_window():
    _run("old")
