"""The server wizard: «Далі» on «Мережа» waits while the group is still being created (owner, «Тести 2.0.50» test 5);
«Мережа групи» (owner, 2026-12-07): the station's hint, WireGuard only where this PC can be reached."""

import os
import subprocess
import sys
from pathlib import Path

SCRIPT = r"""
import sys
from pathlib import Path
from PySide6.QtCore import Property, QObject, QUrl, Signal, Slot
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlComponent, QQmlEngine
from PySide6.QtQuick import QQuickWindow

app = QGuiApplication(sys.argv)

def make(cls_name, fields, slots=None):
    attrs = {'changed': Signal()}
    for name, kind in fields.items():
        attrs[name] = Property(kind, (lambda n: lambda self: self._v[n])(name),
                               (lambda n: lambda self, v: (self._v.__setitem__(n, v), self.changed.emit()))(name),
                               notify=attrs['changed'])
    for name, (args, result, fn) in (slots or {}).items():
        fn.__name__ = name
        attrs[name] = Slot(*args, result=result)(fn)
    attrs['__init__'] = lambda self, **v: (QObject.__init__(self), setattr(self, '_v', v))[0]
    return type(cls_name, (QObject,), attrs)

set_up = []
networks = []
Account = make('Account', {'activeId': str, 'callsign': str, 'displayName': str, 'lastCreatedId': str, 'stationName': str},
               {'createServer': ((str, str), str, lambda self, c, e: ''),
                'setGroupNetwork': ((str, str), bool, lambda self, i, n: networks.append(n) or True),
                'createPerson': ((str, str, str), str, lambda self, a, b, c: ''),
                'dismissSetup': ((), None, lambda self: None),
                'saveStationName': ((str,), None, lambda self, n: None),
                'switchAccount': ((str, str), None, lambda self, a, p: None),
                'switchTo': ((str,), None, lambda self, a: None)})
Group = make('Group', {'status': str, 'message': str},
             {'setUp': ((str, str), None, lambda self, a, p: set_up.append(a))})
Zt = make('Zt', {'canInstall': bool, 'message': str, 'state': str},
          {'fix': ((str,), None, lambda self, s: None), 'openSite': ((), None, lambda self: None)})
Conn = make('Conn', {'zerotierState': str}, {'refresh': ((), None, lambda self: None)})
Devices = make('Devices', {'items': 'QVariantList'})
checks = []
Hub = make('Hub', {'groupReach': 'QVariantMap'}, {'checkGroupReach': ((), None, lambda self: checks.append(1))})

engine = QQmlEngine()
ctx = engine.rootContext()
group = Group(status='', message='')
hub = Hub(groupReach={})
conn = Conn(zerotierState='ok')
keep = dict(account=Account(activeId='a1', callsign='Сокіл', displayName='Сокіл', lastCreatedId='s2', stationName=''),
            groupServer=group, zerotierSetup=Zt(canInstall=True, message='', state=''),
            connectionsRuntime=conn, devicesModel=Devices(items=[]), wireguardHub=hub)
for name, obj in keep.items():
    ctx.setContextProperty(name, obj)

window = QQuickWindow()
window.resize(900, 700)
component = QQmlComponent(engine, QUrl.fromLocalFile(str(Path('FirstRunWizard.qml').resolve())))
wizard = component.createWithInitialProperties({'parent': window.contentItem()})
assert wizard is not None, [e.toString() for e in component.errors()]

def deep(item, name):
    if item.objectName() == name:
        return item
    for kid in item.childItems():
        found = deep(kid, name)
        if found is not None:
            return found
    return None

def child(name):
    found = wizard.findChild(QObject, name) or wizard.property('contentItem').findChild(QObject, name)
    assert found is not None, name
    return found

wizard.setProperty('choice', 'owner')
wizard.beginServer()
wizard.setProperty('choice', 'owner')
app.processEvents()
nxt = child('wizardNext')
nxt.clicked.emit()  # «Сервер» → «Мережа групи»: the station checks this PC by itself
app.processEvents()
assert wizard.property('page') == 'groupnet', wizard.property('page')
assert checks, 'the reach check starts by itself'
choice = deep(window.contentItem(), 'groupNetwork-wireguard')
assert not choice.property('enabled'), 'WireGuard waits for the check'
hub.setProperty('groupReach', {'state': 'cgnat', 'ok': False, 'message': 'Цей ПК недосяжний з інтернету.'})
app.processEvents()
assert not choice.property('enabled'), 'WireGuard cannot be chosen where it would not work'
hub.setProperty('groupReach', {'state': 'upnp', 'ok': True, 'message': 'Роутер сам відкрив порт 51847.'})
app.processEvents()
assert choice.property('enabled')
if len(sys.argv) > 1:
    window.show()
    for _ in range(20):
        app.processEvents()
    window.grabWindow().save(sys.argv[1])
nxt.clicked.emit()  # WireGuard (recommended once it works here) → «Дані»: no ZeroTier needed
app.processEvents()
assert wizard.property('page') == 'details' and wizard.property('netChoice') == 'wireguard', wizard.property('page')
wizard.back()
app.processEvents()
assert wizard.property('page') == 'groupnet'
deep(window.contentItem(), 'groupNetwork-zerotier').clicked.emit()
conn.setProperty('zerotierState', 'missing')
app.processEvents()
nxt.clicked.emit()  # ZeroTier chosen and missing: its page first
app.processEvents()
assert wizard.property('page') == 'zerotier', wizard.property('page')
conn.setProperty('zerotierState', 'ok')
app.processEvents()
assert wizard.property('page') == 'details', wizard.property('page')
group.setProperty('status', 'creating')
group.setProperty('message', 'Створюю сервер групи і його мережу…')
nxt.clicked.emit()  # creates the group: «Мережа»
app.processEvents()
assert wizard.property('page') == 'network' and set_up == ['s2'] and networks == ['zerotier']
assert not nxt.property('enabled') and child('wizardGroupWait').property('visible'), 'waits while the network is being made'
wizard.next()  # even if called: stays
assert wizard.property('page') == 'network'
for state in ('joining', 'moving'):
    group.setProperty('status', state)
    app.processEvents()
    assert not nxt.property('enabled'), state
group.setProperty('status', 'failed')
app.processEvents()
assert nxt.property('enabled') and not child('wizardGroupWait').property('visible'), 'an error ends the step too'
group.setProperty('status', 'ready')
app.processEvents()
assert nxt.property('enabled')
nxt.clicked.emit()
app.processEvents()
assert wizard.property('page') == 'done'
print('ok')
"""


def test_next_waits_while_the_group_network_is_being_made():
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software")
    result = subprocess.run(
        [sys.executable, "-c", SCRIPT],
        cwd=Path(__file__).resolve().parent,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "ok" in result.stdout
