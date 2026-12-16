"""«Тепловізор» in the camera ⚙ and the flight screen's USB menu (owner 2026-12-16, E3822A): shown only while a
thermal grabber is plugged into the camera; a corner click, «Велика», «На весь екран» and the switch go to the camera
(the real camera_pip against a fake camera)."""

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


class Camera:
    def __init__(self):
        self.calls = []
        self.grabber = False
        self.st = {'ok': True, 'enabled': True, 'swap': False, 'size': 30, 'corner': 'tr', 'active': True,
                   'error': '', 'httpStatus': 200}

    def runs_ours_at(self, host):
        return True

    def encoder_json(self, host, path):
        self.calls.append(path)
        for item in filter(None, path.partition('?')[2].split('&')):
            k, _, v = item.partition('=')
            self.st[k] = int(v) if k == 'size' else (v if k == 'corner' else v == '1')
        usb = {'present': self.grabber, 'supported': self.grabber, 'name': 'USB Video', 'format': 'YUYV',
               'width': 720, 'height': 576, 'fps': 25}
        return {**self.st, 'usb': usb}


camera = Camera()
pip = CameraPip(Devices(), Connections(), camera, run_async=False, poll_ms=0)
engine = QQmlEngine()
here = Path(os.environ['APP_DIR'])
engine.addImportPath(str(here))
engine.rootContext().setContextProperty('cameraPip', pip)
component = QQmlComponent(engine, QUrl.fromLocalFile(str(here / 'ThermalPipBox.qml')))
box = component.create()
assert box is not None, component.errorString()
box.setProperty('deviceId', 'E3822A')
window = QQuickWindow()
window.resize(420, 300)
box.setParentItem(window.contentItem())
box.setProperty('x', 14)
box.setProperty('y', 14)
box.setProperty('width', 392)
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
assert not box.property('visible'), 'no grabber: no block'
camera.grabber = True
pip._asked_at = -1e9
pip.refresh()
settle()
assert box.property('visible'), 'a grabber: the block'
assert find(box, 'thermalEnabled').property('checked')
assert 'обмеження' not in find(box, 'thermalFpsNote').property('text')
assert '30 к/с' in find(box, 'thermalFpsNote').property('text')
assert find(box, 'thermalCorner-tr').property('chosen')

# another camera's ⚙: not this one's grabber
box.setProperty('deviceId', 'OTHER')
settle()
assert not box.property('visible')
box.setProperty('deviceId', 'E3822A')
settle()

click(find(box, 'thermalCorner-bl'))
assert camera.calls[-1] == '/api/v1/pip?corner=bl', camera.calls
assert find(box, 'thermalCorner-bl').property('chosen')
click(find(box, 'thermalLarge'))
assert camera.calls[-1] == '/api/v1/pip?size=40', camera.calls
click(find(box, 'thermalFull'))
assert camera.calls[-1] == '/api/v1/pip?swap=1', camera.calls
assert 'увімкнено' in find(box, 'thermalFull').property('text')
click(find(box, 'thermalFull'))
assert camera.calls[-1] == '/api/v1/pip?swap=0', camera.calls
settle()
window.resize(420, int(box.property('implicitHeight')) + 28)
settle()
if SHOT:
    window.grabWindow().save(SHOT)

find(box, 'thermalEnabled').toggle()
find(box, 'thermalEnabled').toggled.emit()
settle()
assert camera.calls[-1] == '/api/v1/pip?enabled=0', camera.calls
assert 'обмеження 30 к/с знято' in find(box, 'thermalFpsNote').property('text')
assert not find(box, 'thermalCorners').property('visible') or not find(box, 'thermalFull').property('visible')

# a firmware without corners (Uhiles 2.1.29): no corner screen, size still there
camera.st.pop('corner')
camera.st['enabled'] = True
pip.refresh()
settle()
assert not find(box, 'thermalCorners').property('visible')
assert find(box, 'thermalLarge').property('visible')
print('OK')
"""


def test_thermal_block_only_with_a_grabber_and_its_commands():
    env = dict(
        os.environ, APP_DIR=str(Path(__file__).parent), QT_QPA_PLATFORM=os.environ.get("QT_QPA_PLATFORM", "offscreen")
    )
    shot = os.environ.get("THERMAL_BOX_SHOT", "")
    done = subprocess.run([sys.executable, "-c", SCRIPT, shot], env=env, capture_output=True, text=True, timeout=120)
    assert done.returncode == 0 and "OK" in done.stdout, done.stdout + done.stderr
