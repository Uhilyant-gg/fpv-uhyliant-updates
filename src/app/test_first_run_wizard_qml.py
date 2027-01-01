"""The server wizard: «Далі» on «Мережа» waits while the group is still being created (owner, «Тести 2.0.50» test 5);
the group is WireGuard only (2026-12-08): the station says whether this PC can be reached, never blocks."""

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

set_up, moved, flies = [], [], ['Зараз через цей ПК летить Орел.']
Account = make('Account', {'activeId': str, 'callsign': str, 'displayName': str, 'lastCreatedId': str, 'stationName': str},
               {'createServer': ((str, str), str, lambda self, c, e: ''),
                'createPerson': ((str, str, str), str, lambda self, a, b, c: ''),
                'dismissSetup': ((), None, lambda self: None),
                'saveStationName': ((str,), None, lambda self, n: None),
                'switchAccount': ((str, str), None, lambda self, a, p: None),
                'whyNotSwitch': ((), str, lambda self: flies[0]),
                'switchTo': ((str,), None, lambda self, a: moved.append(a))})
Group = make('Group', {'status': str, 'message': str},
             {'setUp': ((str, str), None, lambda self, a, p: set_up.append(a))})
Conn = make('Conn', {'selected': 'QVariantMap'}, {'refresh': ((), None, lambda self: None)})
Devices = make('Devices', {'items': 'QVariantList'})
checks = []
Hub = make('Hub', {'groupReach': 'QVariantMap'}, {'checkGroupReach': ((), None, lambda self: checks.append(1))})

engine = QQmlEngine()
ctx = engine.rootContext()
group = Group(status='', message='')
hub = Hub(groupReach={})
conn = Conn(selected={})
keep = dict(account=Account(activeId='a1', callsign='Сокіл', displayName='Сокіл', lastCreatedId='s2', stationName=''),
            groupServer=group,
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
nxt.clicked.emit()  # «Сервер» → «Дані»: the station checks this PC by itself
app.processEvents()
assert wizard.property('page') == 'details', wizard.property('page')
assert checks, 'the reach check starts by itself'
status = deep(window.contentItem(), 'groupReachStatus')
hub.setProperty('groupReach', {'state': 'cgnat', 'ok': False, 'message': 'Цей ПК недосяжний з інтернету.'})
app.processEvents()
assert 'недосяжний' in status.property('text') and nxt.property('enabled'), 'said, never a block'
hub.setProperty('groupReach', {'state': 'upnp', 'ok': True, 'message': 'Роутер сам відкрив порт 51847.'})
app.processEvents()
assert status.property('text').startswith('✓')
if len(sys.argv) > 1:
    window.show()
    for _ in range(20):
        app.processEvents()
    window.grabWindow().save(sys.argv[1])
group.setProperty('status', 'creating')
group.setProperty('message', 'Створюю сервер групи і його мережу…')
nxt.clicked.emit()  # creates the group: «Мережа»
app.processEvents()
assert wizard.property('page') == 'network' and set_up == ['s2']
assert not nxt.property('enabled') and child('wizardGroupWait').property('visible'), 'waits while the network is being made'
wizard.next()  # even if called: stays
assert wizard.property('page') == 'network'
for state in ('joining',):
    group.setProperty('status', state)
    app.processEvents()
    assert not nxt.property('enabled'), state
group.setProperty('status', 'failed')
app.processEvents()
assert nxt.property('enabled') and not child('wizardGroupWait').property('visible'), 'an error ends the step too'
retry = child('wizardGroupRetry')
assert retry.property('visible') and '«Сервери»' in retry.property('text'), 'where the button of the message is'
if len(sys.argv) > 2:
    group.setProperty('message', 'Немає зв’язку з хмарою.')
    for _ in range(20):
        app.processEvents()
    window.grabWindow().save(sys.argv[2])
group.setProperty('status', 'ready')
app.processEvents()
assert nxt.property('enabled') and not retry.property('visible')
nxt.clicked.emit()
app.processEvents()
assert wizard.property('page') == 'done'
nxt.clicked.emit()  # «Готово» while another PC flies over this one: said, and the window can still be closed
app.processEvents()
assert 'летить Орел' in child('wizardError').property('text') and moved == []
flies[0] = ''
nxt.clicked.emit()
app.processEvents()
assert moved == ['s2'], moved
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


INVITE_SCRIPT = r"""
import sys
from pathlib import Path
from PySide6.QtCore import Property, QObject, QUrl, Signal, Slot
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlComponent, QQmlEngine
from PySide6.QtQuick import QQuickWindow

app = QGuiApplication(sys.argv)
from PySide6.QtQuickControls2 import QQuickStyle
QQuickStyle.setStyle('Basic')

def make(cls_name, fields, slots=None):
    attrs = {'changed': Signal(), 'created': Signal(str, str)}
    for name, kind in fields.items():
        attrs[name] = Property(kind, (lambda n: lambda self: self._v[n])(name), notify=attrs['changed'])
    for name, (args, result, fn) in (slots or {}).items():
        fn.__name__ = name
        attrs[name] = Slot(*args, result=result)(fn)
    attrs['__init__'] = lambda self, **v: (QObject.__init__(self), setattr(self, '_v', v))[0]
    return type(cls_name, (QObject,), attrs)

calls = []
def create(self, callsign, email, password):
    calls.append(('create', email))
    self.created.emit('made', '')
def set_invite(self, code):
    calls.append(('invite', code))
    return '' if code in ('', 'UH-ABCD-EFGH-JKLM') else 'Код запрошення неправильний.'
Account = make('Account', {'activeId': str, 'callsign': str, 'displayName': str, 'lastCreatedId': str, 'stationName': str},
               {'createServer': ((str, str), str, lambda self, c, e: ''),
                'createPerson': ((str, str, str), str, lambda self, a, b, c: calls.append(('person', b)) or ''),
                'dismissSetup': ((), None, lambda self: None),
                'switchAccount': ((str, str), None, lambda self, a, p: None),
                'switchTo': ((str,), None, lambda self, a: None)})
Cloud = make('Cloud', {'available': bool, 'busy': bool, 'state': str, 'confirming': bool, 'message': str, 'status': str},
             {'setInvite': ((str,), str, set_invite),
              'create': ((str, str, str), None, create),
              'confirm': ((str,), None, lambda self, c: None),
              'sendAgain': ((), None, lambda self: None)})
Group = make('Group', {'status': str, 'message': str}, {'setUp': ((str, str), None, lambda self, a, p: None)})

engine = QQmlEngine()
ctx = engine.rootContext()
keep = dict(account=Account(activeId='a1', callsign='', displayName='', lastCreatedId='s2', stationName=''),
            groupServer=Group(status='', message=''),
            cloudAccount=Cloud(available=True, busy=False, state='off', confirming=True, message='',
                               status='Лист із кодом відправлено.'))
for name, obj in keep.items():
    ctx.setContextProperty(name, obj)

window = QQuickWindow()
window.resize(900, 640)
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

wizard.begin(False)
wizard.next()  # «Вітання» → «Акаунт»
app.processEvents()
assert wizard.property('page') == 'account'
root = window.contentItem()
field = deep(root, 'wizardInvite')
assert field is not None and field.property('visible'), 'one optional field for the invitation code'
deep(root, 'wizardEmail').setProperty('text', 'pilot@example.com')
deep(root, 'wizardPassword').setProperty('text', 'very secret words')
deep(root, 'wizardCallsign').setProperty('text', 'Грім')
field.setProperty('text', 'UH-1111')
wizard.next()
app.processEvents()
assert wizard.property('page') == 'account' and 'неправильний' in wizard.property('error'), 'a wrong code is said plainly'
assert ('create', 'pilot@example.com') not in calls, 'nothing is made with a wrong code'
field.setProperty('text', 'UH-ABCD-EFGH-JKLM')
wizard.setProperty('error', '')
if len(sys.argv) > 1:
    window.show()
    for _ in range(20):
        app.processEvents()
    window.grabWindow().save(sys.argv[1])
wizard.next()
app.processEvents()
assert calls[-2:] == [('invite', 'UH-ABCD-EFGH-JKLM'), ('create', 'pilot@example.com')], calls
assert wizard.property('page') == 'code', 'then the letter’s code as always'
# Without a code nothing changes.
calls.clear()
wizard.begin(False)
wizard.next()
for name, value in (('wizardEmail', 'p2@example.com'), ('wizardPassword', 'very secret words')):
    deep(root, name).setProperty('text', value)
wizard.next()
app.processEvents()
assert calls[0] == ('invite', '') and wizard.property('page') == 'code', calls
print('ok')
"""


def test_the_first_run_wizard_takes_an_optional_invitation_code():
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software")
    shot = os.environ.get("UH_SHOT")
    result = subprocess.run(
        [sys.executable, "-c", INVITE_SCRIPT, *([shot] if shot else [])],
        cwd=Path(__file__).resolve().parent,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "ok" in result.stdout
