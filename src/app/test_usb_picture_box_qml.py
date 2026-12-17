"""Camera 2's picture in its ⚙ (owner 2026-12-17): the USB device's own settings, adapted to it; what it lacks of
brightness/contrast/saturation on this PC, marked «Лише на цьому ПК · не в записі»."""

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
    def __init__(self):
        super().__init__()
        self.d = {'antifog': False}

    @Slot(str, result='QVariantMap')
    def display(self, stream):
        return dict(self.d)

    @Slot(str, str, 'QVariant')
    def setDisplay(self, stream, key, value):
        calls.append('pc:%s=%s' % (key, value))
        if value:
            self.d[key] = value
        else:
            self.d.pop(key, None)


GRABBER = [
    {'key': 'br', 'label': 'Яскравість', 'hint': '', 'kind': 'level', 'min': -128, 'max': 127, 'step': 1, 'autoKey': '',
     'applying': False, 'failed': '', 'auto': True, 'value': 0, 'text': '0'},
    {'key': 'co', 'label': 'Контраст', 'hint': '', 'kind': 'level', 'min': 0, 'max': 255, 'step': 1, 'autoKey': '',
     'applying': False, 'failed': '', 'auto': False, 'value': 160, 'text': '160'},
    {'key': 'sa', 'label': 'Насиченість', 'hint': '', 'kind': 'level', 'min': 0, 'max': 255, 'step': 1, 'autoKey': '',
     'applying': True, 'failed': '', 'auto': True, 'value': 128, 'text': '128'},
    {'key': 'hu', 'label': 'Відтінок', 'hint': '', 'kind': 'level', 'min': -128, 'max': 127, 'step': 1, 'autoKey': '',
     'applying': False, 'failed': '', 'auto': True, 'value': 0, 'text': '0'},
    {'key': 'bl', 'label': 'Компенсація засвітки', 'hint': '', 'kind': 'level', 'min': 0, 'max': 255, 'step': 1,
     'autoKey': '', 'applying': False, 'failed': '', 'auto': True, 'value': 0, 'text': '0'},
]


class UsbPic(QObject):
    changed = Signal()

    def __init__(self):
        super().__init__()
        self.v = {'known': True, 'old': False, 'rows': GRABBER, 'pcKeys': [], 'message': '', 'busy': False}
        self.watched = None

    @Property(int, notify=changed)
    def revision(self):
        return 0

    @Slot(result='QVariant')
    def view(self):
        return self.v

    @Slot(bool)
    def watch(self, on):
        self.watched = on

    @Slot(str, 'QVariant')
    def set(self, key, value):
        calls.append('usb:%s=%s' % (key, value))

    @Slot()
    def resetAll(self):
        calls.append('reset')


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
usbpic = UsbPic()
ctx.setContextProperty('usbPicture', usbpic)
windows = Windows()
ctx.setContextProperty('extraWindows', windows)
component = QQmlComponent(engine, QUrl.fromLocalFile(str(here / 'StreamSettingsPanel.qml')))
panel = component.create()
assert panel is not None, component.errorString()
panel.setProperty('stream', {'id': 'uh-thermal', 'deviceId': 'c1', 'name': 'Камера 2 · USB', 'kind': 'thermal'})
window = QQuickWindow()
window.resize(460, 900)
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



def settle(n=10):
    for _ in range(n):
        app.processEvents()


box = find(panel, 'usbPicture')
assert box is not None and box.property('visible'), 'camera 2 picture in its ⚙'
assert usbpic.watched is True, 'asked while the ⚙ is open'
for key in ('br', 'co', 'sa', 'hu', 'bl'):
    assert find(panel, 'usbPictureRow-' + key) is not None, key
assert find(panel, 'usbPictureLabel-bl').property('text') == 'Компенсація засвітки'
assert find(panel, 'usbPictureAuto-br').property('chosen') and not find(panel, 'usbPictureAuto-co').property('chosen')
assert not find(panel, 'usbPicturePc').property('visible'), 'the card has all three: nothing on this PC'
find(panel, 'usbPictureAuto-co').clicked.emit()
assert 'usb:co=auto' in calls, calls
find(panel, 'usbPictureReset').clicked.emit()
assert 'reset' in calls
if SHOT:
    panel.setProperty('height', panel.property('implicitHeight'))
    window.resize(460, int(panel.property('implicitHeight')))
    settle()
    window.grabWindow().save(SHOT)
# An older firmware: told to update, no half-working mode.
usbpic.v = {'known': True, 'old': True, 'rows': [], 'pcKeys': [], 'message': 'оновіть її до Uhiles 2.1.34', 'busy': False}
usbpic.changed.emit()
settle()
assert not find(panel, 'usbPicturePc').property('visible')
assert find(panel, 'usbPictureMessage').property('text') == 'оновіть її до Uhiles 2.1.34'
# A device without brightness/contrast/saturation: those three on this PC, clearly marked.
usbpic.v = {'known': True, 'old': False, 'rows': [], 'pcKeys': ['pcBrightness', 'pcContrast', 'pcSaturation'],
            'message': '', 'busy': False}
usbpic.changed.emit()
settle()
pc = find(panel, 'usbPicturePc')
assert pc.property('visible')
assert find(panel, 'usbPicturePcTitle').property('text') == 'Лише на цьому ПК · не в записі'
assert find(panel, 'usbPicturePcRow-pcContrast').property('visible')
find(panel, 'usbPictureAuto-pcBrightness').clicked.emit()
assert 'pc:pcBrightness=0' in calls, calls
usbpic.v = dict(usbpic.v, pcKeys=['pcSaturation'], rows=GRABBER[:2])
usbpic.changed.emit()
settle()
assert not find(panel, 'usbPicturePcRow-pcBrightness').property('visible'), 'never doubles a device control'
assert find(panel, 'usbPicturePcRow-pcSaturation').property('visible')
print('OK')
"""


def test_camera_2_picture_rows_follow_the_device():
    env = dict(
        os.environ, APP_DIR=str(Path(__file__).parent), QT_QPA_PLATFORM=os.environ.get("QT_QPA_PLATFORM", "offscreen")
    )
    done = subprocess.run(
        [sys.executable, "-c", SCRIPT, os.environ.get("USB_PICTURE_SHOT", "")],
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert done.returncode == 0 and "OK" in done.stdout, done.stdout + done.stderr
