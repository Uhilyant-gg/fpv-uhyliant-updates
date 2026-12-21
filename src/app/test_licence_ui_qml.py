"""Licences on screen (owner 2026-12-21, licences.py): the line under «Камеру буде прошито…», «Ліцензії: N» and
«Панель розробника» (only the developer account). LICENCE_CONFIRM_SHOT / DEVELOPER_PANEL_SHOT=<file> save pictures."""

import os
import subprocess
import sys
from pathlib import Path

SCRIPT = r"""
import os, sys
from pathlib import Path
from types import SimpleNamespace
from PySide6.QtCore import QObject, QUrl
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlComponent
from PySide6.QtQuick import QQuickView
from PySide6.QtQuickControls2 import QQuickStyle
import camera_add, licences, test_camera_add as t

app = QGuiApplication(sys.argv)
QQuickStyle.setStyle('Basic')
calls = []

class Client:
    def __init__(self, me):
        self.mine = me
    def info(self):
        return {'on': True, 'currency': 'UAH', 'payment': False,
                'packs': [{'licences': 1, 'price': 400}, {'licences': 5, 'price': 1800}, {'licences': 10, 'price': 3400}, {'licences': 50, 'price': None}]}
    def me(self, session):
        return dict(self.mine)
    def admin(self, session, action, body=None):
        calls.append((action, body))
        if action == 'accounts':
            return {'accounts': [
                {'email': 'pilot@example.com', 'balance': 4, 'free': False, 'spent': 1, 'devices': 1},
                {'email': 'tester@example.com', 'balance': 0, 'free': True, 'spent': 0, 'devices': 2},
                {'email': 'unit7@example.com', 'balance': 20, 'free': False, 'spent': 30, 'devices': 30}]}
        if action.startswith('history'):
            return {'history': [
                {'at': 1766300000, 'kind': 'spend', 'n': 1, 'label': 'Камера E3822A', 'balance': 4},
                {'at': 1766290000, 'kind': 'grant', 'n': 5, 'by': 'owner@example.com', 'balance': 5}]}
        return {}

session = SimpleNamespace(email='pilot@example.com', token='t')
def station(me, items=()):
    made = licences.Licences('http://x', lambda: session, SimpleNamespace(items=list(items)), Path(os.environ['TMP_DIR']) / (me.get('name', 'a') + '.json'), run_async=False, client=Client(me))
    made.refresh()
    return made

def find(item, name, out=None):
    out = [] if out is None else out
    if item.objectName() == name: out.append(item)
    for c in item.childItems(): find(c, name, out)
    return out
def settle():
    for _ in range(10): app.processEvents()

# The one question before a new camera is flashed: «Прошивка використає 1 ліцензію (залишиться N−1)».
pilot = station({'name': 'p', 'balance': 3, 'developer': False, 'free': False, 'history': [], 'bound': []})
devices, prepare, reflash = t.Devices(), t.Prepare(), t.Reflash()
add = camera_add.CameraAdd(devices, prepare, reflash, timer=False)
v = QQuickView(); v.setResizeMode(QQuickView.SizeRootObjectToView)
v.rootContext().setContextProperty('cameraAdd', add)
v.rootContext().setContextProperty('licences', pilot)
v.setSource(QUrl.fromLocalFile(str(Path('CameraAddDialog.qml').resolve())))
assert v.status() == QQuickView.Ready, [e.toString() for e in v.errors()]
v.setColor('#121a23'); v.resize(600, 560); v.show()
add.start('c1'); prepare.say('c1', 'needs-flash'); settle()
root = v.rootObject()
line = find(root, 'cameraAddLicence')[0]
assert line.property('text') == 'Прошивка використає 1 ліцензію (залишиться 2).', line.property('text')
assert find(root, 'cameraAddConfirm')[0].property('enabled')
shot = os.environ.get('LICENCE_CONFIRM_SHOT')
if shot:
    v.grabWindow().save(shot)
# 0 licences: said plainly, «Так, прошити» off.
pilot._client.mine['balance'] = 0
pilot.refresh(); settle()
assert line.property('text') == licences.TEXT['none'], line.property('text')
assert not find(root, 'cameraAddConfirm')[0].property('enabled')
add.close()

# «Ліцензії: N» beside the account; «Панель розробника» only for the developer.
from PySide6.QtQml import QQmlEngine
engine = QQmlEngine()
engine.rootContext().setContextProperty('licences', pilot)
def load(file, **props):
    component = QQmlComponent(engine, QUrl.fromLocalFile(str(Path(file).resolve())))
    item = component.createWithInitialProperties(props)
    assert item is not None, [e.toString() for e in component.errors()]
    return component, item
def child(root, name):
    found = root.findChild(QObject, name)
    assert found is not None, name
    return found
_c, plain = load('LicenceLine.qml', width=600)
assert child(plain, 'licenceCount').property('text') == 'Ліцензії: 0'
assert not child(plain, 'developerPanelOpen').property('visible')
owner = station({'name': 'o', 'balance': 0, 'developer': True, 'free': False, 'history': [], 'bound': []})
engine.rootContext().setContextProperty('licences', owner)
_c2, dev = load('LicenceLine.qml', width=600)
assert child(dev, 'licenceCount').property('text') == 'Ліцензії: без обмежень'
assert child(dev, 'developerPanelOpen').property('visible')

owner.adminShow('pilot@example.com')
_c3, panel = load('DeveloperPanel.qml', width=800, height=700)
app.processEvents()
assert child(panel, 'developerAccounts').property('count') == 3
assert child(panel, 'developerHistory').property('count') == 2
assert child(panel, 'developerEmail').property('text') == 'pilot@example.com'
child(panel, 'developerCount').setProperty('text', '5')
child(panel, 'developerGrant').clicked.emit()
assert ('grant', {'email': 'pilot@example.com', 'n': 5}) in calls, calls
assert child(panel, 'developerMessage').property('text') == 'Видано 5 → pilot@example.com'
child(panel, 'developerTake').clicked.emit()
assert ('take', {'email': 'pilot@example.com', 'n': 5}) in calls
child(panel, 'developerFreeOn').clicked.emit()
assert ('free', {'email': 'pilot@example.com', 'on': True}) in calls

shot = os.environ.get('DEVELOPER_PANEL_SHOT')
if shot:
    SHOT = b'''import QtQuick
import QtQuick.Controls
ApplicationWindow {
 Theme { id: theme }
 visible: true; width: 820; height: 700; color: theme.winBg
 font.family: theme.font; font.pixelSize: 14
 palette.window: theme.surface; palette.windowText: theme.text; palette.text: theme.text
 palette.buttonText: theme.text; palette.button: theme.surface2; palette.base: theme.surface
 palette.mid: theme.lineStrong; palette.midlight: theme.hover; palette.dark: theme.lineStrong; palette.light: theme.hover
 palette.highlight: theme.accent; palette.placeholderText: theme.textFaint
 DeveloperPanel { anchors.fill: parent }
}
'''
    owner.adminShow('pilot@example.com')
    shot_component = QQmlComponent(engine)
    shot_component.setData(SHOT, QUrl.fromLocalFile(str(Path('DeveloperPanelShot.qml').resolve())))
    window = shot_component.create()
    assert window is not None, shot_component.errors()
    for _ in range(60): app.processEvents()
    window.grabWindow().save(shot)
print('ok')
"""


def test_licence_ui(tmp_path):
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software", TMP_DIR=str(tmp_path))
    result = subprocess.run(
        [sys.executable, "-c", SCRIPT],
        cwd=Path(__file__).resolve().parent,
        env=env,
        capture_output=True,
        text=True,
        timeout=90,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "ok" in result.stdout
