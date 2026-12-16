"""«USB-пристрої» in the camera ⚙ (owner 2026-12-16): the devices the camera found (unsupported ones with the reason),
which one is used, «Окремим вікном» / «У кутку основного відео», the preset and the real numbers, a grabber's own name
(the real camera_pip against a fake camera with the second stream)."""

import os
import subprocess
import sys
from pathlib import Path

SCRIPT = r"""
import os, sys
from pathlib import Path
from PySide6.QtCore import QUrl
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlComponent, QQmlEngine
from PySide6.QtQuick import QQuickWindow

sys.path.insert(0, os.environ['APP_DIR'])
from camera_pip import CameraPip

SHOT = sys.argv[1] if len(sys.argv) > 1 else ''
app = QGuiApplication(sys.argv)


class Devices:
    activeId = 'E3822A'


class Connections:
    def control_host(self, camera):
        return '192.168.1.127'


DEVICES = [
    {'id': '534d:2109', 'name': 'USB Video', 'kind': 'grabber', 'ok': True, 'why': '', 'fmt': 'YUYV', 'w': 720,
     'h': 576, 'fps': 25},
    {'id': '0bda:5830', 'name': 'P2 Pro', 'kind': 'thermal', 'ok': True, 'why': '', 'fmt': 'Y16', 'w': 256, 'h': 192,
     'fps': 25},
    {'id': '046d:0825', 'name': 'HD Webcam', 'kind': 'camera', 'ok': False, 'why': 'mjpeg', 'fmt': 'MJPG',
     'w': 1280, 'h': 720, 'fps': 30},
]


class Thermal:
    def can_receive(self, camera):
        return True

    def silent_for(self):
        return 0.0

    def port_step(self, camera):
        return 1

    def full(self):
        return False

    def set_full(self, on):
        pass


class Camera:
    def __init__(self):
        self.calls = []
        self.grabber = True
        self.st = {'ok': True, 'enabled': True, 'swap': False, 'size': 30, 'corner': 'tr', 'active': False,
                   'error': '', 'httpStatus': 200, 'preset': 'auto', 'dev': '', 'level': 3,
                   'stream': {'wanted': False, 'on': False, 'pt': 99, 'kbps': 400, 'fps': 0, 'kbpsReal': 0,
                              'w': 0, 'h': 0, 'fpsSet': 25, 'paused': False, 'pdelta': 1, 'error': ''}}

    def runs_ours_at(self, host):
        return True

    def encoder_json(self, host, path):
        self.calls.append(path)
        for item in filter(None, path.partition('?')[2].split('&')):
            k, _, v = item.partition('=')
            if k == 'stream':
                on = v == '1'
                self.st['stream'] = {**self.st['stream'], 'wanted': on, 'on': on, 'fps': 24.6 if on else 0,
                                     'kbpsReal': 395 if on else 0, 'w': 720 if on else 0, 'h': 576 if on else 0}
                self.st['active'] = not on
            elif k == 'pdelta':
                self.st['stream']['pdelta'] = int(v)
            elif k in ('preset', 'dev', 'corner'):
                self.st[k.replace('%3A', ':')] = v.replace('%3A', ':')
            elif k == 'size':
                self.st[k] = int(v)
            else:
                self.st[k] = v == '1'
        used = next((d for d in DEVICES if d['id'] == self.st['dev']), DEVICES[0])
        usb = {'present': True, 'supported': True, 'name': used['name'], 'format': used['fmt'],
               'width': used['w'], 'height': used['h'], 'fps': used['fps'], 'kind': used['kind'], 'id': used['id']}
        return {**self.st, 'usb': usb, 'devices': DEVICES}


camera = Camera()
pip = CameraPip(Devices(), Connections(), camera, run_async=False, poll_ms=0)
pip.thermal = Thermal()
engine = QQmlEngine()
here = Path(os.environ['APP_DIR'])
engine.addImportPath(str(here))
engine.rootContext().setContextProperty('cameraPip', pip)
component = QQmlComponent(engine, QUrl.fromLocalFile(str(here / 'ThermalPipBox.qml')))
box = component.create()
assert box is not None, component.errorString()
box.setProperty('deviceId', 'E3822A')
window = QQuickWindow()
window.resize(460, 300)
box.setParentItem(window.contentItem())
box.setProperty('x', 14)
box.setProperty('y', 14)
box.setProperty('width', 432)
window.setColor('#1b2027')
window.show()


def settle():
    for _ in range(10):
        app.processEvents()


def find(item, name):
    if item.objectName() == name:
        return item
    for child in item.childItems():
        hit = find(child, name)
        if hit is not None:
            return hit
    return None


def click(item):
    from PySide6.QtCore import QPointF
    from PySide6.QtTest import QTest
    from PySide6.QtCore import Qt
    p = item.mapToScene(QPointF(item.width() / 2, item.height() / 2)).toPoint()
    QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, p)
    settle()


settle()
pip.refresh()
settle()
assert box.property('visible')
assert find(box, 'usbDevices').property('visible') and find(box, 'thermalEnabled').property('checked')
assert camera.calls[-1] == '/api/v1/pip?stream=1&pdelta=1', camera.calls  # its own window by default
names = [d['name'] for d in pip.devices]
assert names == ['Аналогова камера (граббер)', 'Тепловізор USB (P2 Pro)', 'USB-камера (HD Webcam)'], names
assert pip.devices[2]['why'].startswith('Не підтримується: дає лише MJPEG'), pip.devices[2]
assert not find(box, 'usbDevice-046d:0825').property('enabled'), 'unsupported: never picked'
assert find(box, 'usbDevice-534d:2109').property('chosen')
assert find(box, 'usbWindow').property('chosen') and not find(box, 'thermalCorners').property('visible')
assert '25 к/с · 395 кбіт/с · 720×576' == find(box, 'usbStreamInfo').property('text')
assert find(box, 'usbPreset-auto').property('chosen')

click(find(box, 'usbPreset-min'))
assert camera.calls[-1] == '/api/v1/pip?preset=min', camera.calls
assert pip.saved('E3822A')['preset'] == 'min'

# a grabber named by the pilot: the list and the window say so
find(box, 'usbName-534d:2109').setProperty('text', 'Тепловізор')
pip.rename('534d:2109', 'Тепловізор')
settle()
assert pip.deviceName == 'Тепловізор' and pip.devices[0]['name'] == 'Тепловізор'

# in the corner: composed by the camera, its corner and size shown, the stream asked off
click(find(box, 'usbCorner'))
assert camera.calls[-1] == '/api/v1/pip?stream=0&pdelta=1', camera.calls
assert find(box, 'thermalCorners').property('visible') and not find(box, 'usbPreset').property('visible')
click(find(box, 'usbWindow'))
assert camera.calls[-1] == '/api/v1/pip?stream=1&pdelta=1', camera.calls
settle()
window.resize(460, int(box.property('implicitHeight')) + 28)
settle()
if SHOT:
    window.grabWindow().save(SHOT)

# the USB thermal core (Y16): only its own window
click(find(box, 'usbDevice-0bda:5830'))
assert camera.calls[-1] == '/api/v1/pip?dev=0bda%3A5830', camera.calls
pip.refresh()
settle()
assert pip.rawOnly and not find(box, 'usbCorner').property('enabled')
assert pip.deviceName == 'Тепловізор USB (P2 Pro)'
print('OK')
"""


def test_usb_devices_section():
    env = dict(
        os.environ, APP_DIR=str(Path(__file__).parent), QT_QPA_PLATFORM=os.environ.get("QT_QPA_PLATFORM", "offscreen")
    )
    shot = os.environ.get("USB_DEVICES_SHOT", "")
    done = subprocess.run([sys.executable, "-c", SCRIPT, shot], env=env, capture_output=True, text=True, timeout=120)
    assert done.returncode == 0 and "OK" in done.stdout, done.stdout + done.stderr
