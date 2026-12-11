"""The zone composed on the camera in the flight screen's side panel: ONE tile «Захват цілі» (owner 2026-12-11, the
«Зона» tile is gone); its ⚙ holds «Показувати зону (збільшення) при захваті» and the zone's zoom, size and corner."""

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
ctx.setContextProperty('cameraZone', zone)  # 'old': a camera whose image has no zone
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


def pump(n=10):
    for _ in range(n):
        app.processEvents()


assert not [t for t in tiles(bar, 'sideStream', []) if t.property('iconKind') == 'zone'], 'not among the streams'
assert find(bar, 'sideZone') is None, 'one tile (owner 2026-12-11): no «Зона» tile any more'
tile = find(bar, 'sideTarget')
QMetaObject.invokeMethod(tile, 'settingsRequested')
pump(20)
popup = bar.findChild(QObject, 'targetPopup')
assert popup is not None and popup.property('visible'), 'the ⚙ opens the one menu'
assert bar.findChild(QObject, 'zonePopup') is None
content = popup.property('contentItem')
switch = find(content, 'targetZone')
assert switch.property('checked') and find(content, 'targetZoneBlock').property('visible'), 'the zone is on by default'
if MODE == 'old':
    # an image without the zone: its settings cannot go to the camera, the menu says why
    assert not find(content, 'zoneZoom').property('enabled')
    msg = find(content, 'zoneMessage')
    assert msg.property('visible') and 'оновіть Uhiles' in msg.property('text')
    print('OK')
    sys.exit(0)
pump()
top, h = popup.property('y'), popup.property('height')
assert top >= 0 and top + h <= 640 + 0.5, (top, h)
assert popup.property('background').property('color').alphaF() == 1.0, 'opaque'
assert find(content, 'zoneEnabled') is None and find(content, 'zoneSwap') is None
QMetaObject.invokeMethod(find(content, 'zonePlace_tl'), 'clicked')
assert ('place', 'tl') in calls, calls
assert find(content, 'zonePlace_br').property('highlighted')
auto = find(content, 'zoneAutoZoom')
assert auto.property('checked'), '«Збільшення: Авто» by default'
assert find(content, 'zoneAutoPaused').property('visible'), 'the pilot zoomed himself: says when «Авто» comes back'
QMetaObject.invokeMethod(auto, 'toggle')
QMetaObject.invokeMethod(auto, 'toggled')
assert ('auto', False) in calls, calls
assert find(content, 'zoneInfo').property('visible')
assert find(content, 'zoneMessage').property('visible') == (MODE == 'usb')
# the zone switched off: only the mark (kept by the station), the zone's own settings fold away
QMetaObject.invokeMethod(switch, 'toggle')
QMetaObject.invokeMethod(switch, 'toggled')
pump()
assert not look.zone and not find(content, 'targetZoneBlock').property('visible')
look.setZone(True)
pump()
# a window lower than the menu: it stays inside and scrolls
popup.close()
window.resize(420, 300)
bar.setProperty('height', 300)
pump()
QMetaObject.invokeMethod(tile, 'settingsRequested')
pump(20)
top, h = popup.property('y'), popup.property('height')
assert top >= 0 and top + h <= 300 + 0.5, (top, h)
scroll = find(popup.property('contentItem'), 'targetPopupScroll')
assert scroll.property('contentHeight') > scroll.property('height') + 1, 'the rest scrolls'
popup.close()
window.resize(420, 640)
bar.setProperty('height', 640)
print('OK')
"""


def _run(mode, tmp_path):
    env = dict(
        os.environ,
        APP_DIR=str(Path(__file__).parent),
        LOOK_PATH=str(tmp_path / "target-look.json"),
        QT_QPA_PLATFORM=os.environ.get("QT_QPA_PLATFORM", "offscreen"),
    )
    done = subprocess.run([sys.executable, "-c", SCRIPT, mode], env=env, capture_output=True, text=True, timeout=120)
    assert done.returncode == 0 and "OK" in done.stdout, done.stdout + done.stderr


def test_the_one_target_menu_holds_the_zone_and_sets_it(tmp_path):
    _run("camera", tmp_path)


def test_the_menu_says_when_the_usb_picture_took_the_camera(tmp_path):
    _run("usb", tmp_path)


def test_an_image_without_the_zone_says_why(tmp_path):
    _run("old", tmp_path)
