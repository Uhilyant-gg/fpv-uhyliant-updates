"""«Камера 2 · USB» in its ⚙ (owner 2026-12-16, «в налаштуваннях камери юсб те ж саме що і в основній камері»): the same
stream window as the main camera, with what applies to a USB camera — sending or not (and why) (no «Назва», no preset: owner 2026-12-17) —
and without the sensor's «Картинка» (brightness, exposure…), the corner, the size or «Показ»."""

import os
import subprocess
import sys
from pathlib import Path

SCRIPT = r"""
import os, sys
from pathlib import Path
from PySide6.QtCore import Property, QObject, QUrl, Signal, Slot
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlComponent, QQmlEngine
from PySide6.QtQuick import QQuickWindow

SHOT = sys.argv[1] if len(sys.argv) > 1 else ''
app = QGuiApplication(sys.argv)
calls = []


class Pip(QObject):
    changed = Signal()

    def __init__(self):
        super().__init__()
        self.v = {'available': True, 'supported': True, 'busy': False, 'sending': False, 'hasPreset': True,
                  'notSendingWhy': 'не надсилає: вікно закрите, трафік зберігається', 'streamInfo': '',
                  'preset': 'auto', 'ownName': '', 'usbName': 'USB Video', 'usbInfo': '720×576 · 25 к/с · YUYV',
                  'message': '', 'devices': [{'id': '534d:2109', 'name': 'Аналогова камера (граббер)', 'ok': True,
                  'why': '', 'info': '', 'active': True}]}

    def set(self, **kw):
        self.v.update(kw)
        self.changed.emit()

    available = Property(bool, lambda self: self.v['available'], notify=changed)
    supported = Property(bool, lambda self: self.v['supported'], notify=changed)
    busy = Property(bool, lambda self: self.v['busy'], notify=changed)
    sending = Property(bool, lambda self: self.v['sending'], notify=changed)
    hasPreset = Property(bool, lambda self: self.v['hasPreset'], notify=changed)
    notSendingWhy = Property(str, lambda self: self.v['notSendingWhy'], notify=changed)
    streamInfo = Property(str, lambda self: self.v['streamInfo'], notify=changed)
    preset = Property(str, lambda self: self.v['preset'], notify=changed)
    ownName = Property(str, lambda self: self.v['ownName'], notify=changed)
    usbName = Property(str, lambda self: self.v['usbName'], notify=changed)
    usbInfo = Property(str, lambda self: self.v['usbInfo'], notify=changed)
    message = Property(str, lambda self: self.v['message'], notify=changed)
    devices = Property('QVariantList', lambda self: self.v['devices'], notify=changed)

    @Slot(str)
    def setPreset(self, p):
        calls.append('preset=' + p)

    @Slot(str)
    def setName(self, n):
        calls.append('name=' + n)

    @Slot(str)
    def setDevice(self, d):
        calls.append('dev=' + d)


class Connections(QObject):
    changed = Signal()

    @Property('QVariantMap', notify=changed)
    def statuses(self):
        return {}

    @Slot(str, result=bool)
    def oursFor(self, device):
        return True


class Windows(QObject):
    @Slot(str, result='QVariantMap')
    def display(self, stream):
        return {'antifog': False}

    @Slot(str, str, 'QVariant')
    def setDisplay(self, stream, key, value):
        pass


class Picture(QObject):
    changed = Signal()

    @Property(int, notify=changed)
    def revision(self):
        return 0

    @Slot(str, result='QVariant')
    def stateFor(self, camera):
        calls.append('picture:' + camera)
        return {'known': False, 'busy': False, 'message': '', 'reason': ''}

    @Slot(str)
    def watch(self, camera):
        pass

    @Slot()
    def unwatch(self):
        pass


engine = QQmlEngine()
here = Path(os.environ['APP_DIR'])
engine.addImportPath(str(here))
pip = Pip()
ctx = engine.rootContext()
ctx.setContextProperty('cameraPip', pip)
ctx.setContextProperty('cameraPicture', Picture())
ctx.setContextProperty('connectionsRuntime', Connections())
ctx.setContextProperty('extraWindows', Windows())
component = QQmlComponent(engine, QUrl.fromLocalFile(str(here / 'StreamSettingsPanel.qml')))
panel = component.create()
assert panel is not None, component.errorString()
panel.setProperty('stream', {'id': 'uh-thermal', 'deviceId': 'c1', 'name': 'Камера 2 · USB', 'kind': 'thermal'})
window = QQuickWindow()
window.resize(460, 420)
panel.setParentItem(window.contentItem())
panel.setProperty('width', 460)
window.setColor('#1d2430')
window.show()
for _ in range(20):
    app.processEvents()
panel.setProperty('height', panel.property('implicitHeight'))


def find(item, name):
    if item.objectName() == name:
        return item
    for child in item.childItems():
        hit = find(child, name)
        if hit is not None:
            return hit
    return None


box = find(panel, 'usbCameraBox')
assert box is not None and box.property('visible'), 'the USB camera block in the same window'
picture = find(panel, 'cameraPicture')
assert picture is None or not picture.property('visible'), 'the sensor picture does not apply'
assert not find(panel, 'streamSettingsNotOurs').property('visible')
assert find(panel, 'pictureAntifog').property('visible'), '«Антитуман» as for the main camera'
assert find(panel, 'usbSending').property('text').startswith('не надсилає: вікно закрите')
assert find(panel, 'usbDevice').property('text') == 'USB Video · YUYV'
assert find(panel, 'streamSettingsHeader') is not None, 'the concept window header'
for gone in ('thermalCorners', 'thermalSmall', 'thermalLarge', 'thermalFull', 'usbDisplay', 'usbCorner', 'thermalEnabled'):
    assert find(panel, gone) is None, gone
assert find(panel, 'usbCameraName') is None, 'owner 2026-12-17: no name field in this window'
assert find(panel, 'usbPreset') is None, 'owner 2026-12-17: no video presets in this window (top bar menu)'
assert not find(panel, 'usbDevices').property('visible'), 'one device: picked by itself'
pip.set(sending=True, notSendingWhy='', streamInfo='25 к/с · 400 кбіт/с · 720×576')
for _ in range(5):
    app.processEvents()
assert find(panel, 'usbSending').property('text') == 'надсилає · 25 к/с · 400 кбіт/с · 720×576'
pip.set(devices=pip.v['devices'] + [{'id': '0bda:5830', 'name': 'USB-камера (HD)', 'ok': True, 'why': '', 'info': '',
                                     'active': False}])
for _ in range(5):
    app.processEvents()
assert find(panel, 'usbDevices').property('visible'), 'several devices: which one'
if SHOT:
    window.resize(460, int(panel.property('implicitHeight')))
    for _ in range(10):
        app.processEvents()
    window.grabWindow().save(SHOT)
print('OK')
"""


def test_camera_2_usb_has_the_same_settings_window_with_what_applies():
    env = dict(
        os.environ, APP_DIR=str(Path(__file__).parent), QT_QPA_PLATFORM=os.environ.get("QT_QPA_PLATFORM", "offscreen")
    )
    done = subprocess.run(
        [sys.executable, "-c", SCRIPT, os.environ.get("USB_BOX_SHOT", "")],
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert done.returncode == 0 and "OK" in done.stdout, done.stdout + done.stderr


def test_the_side_panel_has_no_usb_tile_and_green_means_sending():
    """Owner 2026-12-16: no separate «USB» button; «Камера 2 · USB» is an ordinary camera tile, green only while the
    camera sends its stream; U / Shift+U / the radio's switches act on it as on any second camera."""
    here = Path(__file__).parent
    side = (here / "StreamsSidebar.qml").read_text(encoding="utf-8")
    main = (here / "Main.qml").read_text(encoding="utf-8")
    assert "sideUsbPip" not in side and "pipPopup" not in side and "cameraPip" not in side
    assert 'on: source.kind === "map" ? source.slot >= 0 : source.sending === true' in side
    assert "onActivated: w.toggleUsbCamera()" in main and "cameraPip.toggle" not in main
    assert "cameraPip.setEnabled" not in main and "cameraPip.swap" not in main
    assert not (here / "ThermalPipBox.qml").exists()


def test_the_camera_2_tile_says_usb():
    """Owner 2026-12-16: «USB» on the camera 2 icon instead of suggesting a name."""
    side = (Path(__file__).parent / "StreamsSidebar.qml").read_text(encoding="utf-8")
    assert 'mark: source.id === "uh-thermal" ? "USB" : ""' in side
    assert 'objectName: "tileMark"' in side
