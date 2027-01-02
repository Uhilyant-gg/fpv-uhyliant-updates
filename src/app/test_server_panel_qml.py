"""«Налаштування сервера» (owner, 2026-12-10, all 8 points): one status line on top checked from outside, the router's
help folded, «Новий код» beside the copy button and asked first, the station list by the station's own name, the
dangerous action set apart. UH_SHOT=<file> saves a picture of the window."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = r"""
import os, sys
from pathlib import Path
from PySide6.QtCore import Property, QMetaObject, QObject, QUrl, Signal, Slot
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlComponent, QQmlEngine

app = QGuiApplication(sys.argv)
from cloud_groups import leave_view
from PySide6.QtQuickControls2 import QQuickStyle
QQuickStyle.setStyle('Basic')

def make(cls_name, fields, slots=None):
    attrs = {'changed': Signal()}
    for name, kind in fields.items():
        attrs[name] = Property(kind, (lambda n: lambda self: self._v[n])(name), notify=attrs['changed'])
    for name, (args, result, fn) in (slots or {}).items():
        fn.__name__ = name
        attrs[name] = Slot(*args, result=result)(fn)
    attrs['__init__'] = lambda self, **v: (QObject.__init__(self), setattr(self, '_v', v))[0]
    attrs['set'] = lambda self, **v: (self._v.update(v), self.changed.emit())
    return type(cls_name, (QObject,), attrs)

calls = []
Account = make('Account', {'stationName': str, 'servers': 'QVariantList', 'hasServer': bool, 'inFlight': bool,
                           'mode': str, 'localSummary': 'QVariantMap'},
               {'saveStationName': ((str,), bool, lambda self, n: calls.append(('name', n)) or True)})
Group = make('Group', {'role': str, 'status': str, 'message': str, 'serverName': str, 'inviteCode': str,
                       'requests': 'QVariantList', 'pilots': 'QVariantList', 'members': 'QVariantList',
                       'wireguardState': str, 'wireguardText': str, 'inCloud': bool, 'cloudRole': str,
                       'canManage': bool, 'cloudMessage': str, 'cameras': 'QVariantList', 'cameraNotes': 'QVariantList',
                       'accessTaken': 'QVariantList', 'waitingStations': 'QVariantList',
                       'leaveView': 'QVariantMap', 'leaving': bool, 'leaveError': str},
             {'newInviteCode': ((), None, lambda self: calls.append('newcode')),
              'allowStation': ((str, bool), None, lambda self, n, yes: calls.append(('allow', n, yes))),
              'handOver': ((str,), None, lambda self, a: calls.append(('owner', a))),
              'removePilot': ((str,), None, lambda self, e: calls.append(('remove', e))),
              'removeMember': ((str,), None, lambda self, n: calls.append(('unstation', n))),
              'copyInviteCode': ((), None, lambda self: calls.append('copy')),
              'askLeave': ((str,), None, lambda self, i: calls.append(('ask', i))),
              'deleteGroupForAll': ((), bool, lambda self: calls.append('deleteall') or True),
              'leaveServer': ((), bool, lambda self: calls.append('leave') or True)})
Hub = make('Hub', {'state': str, 'message': str, 'reach': 'QVariantMap', 'canInstall': bool, 'groupReach': 'QVariantMap',
                   'turnKey': str, 'turnHelpUrl': str},
           {'setUp': ((str,), bool, lambda self, shown: calls.append(('setup', shown)) or True), 'checkGroupReach': ((), None, lambda self: None)})

STEPS = ['Натисніть «Відкрити налаштування роутера» (192.168.0.1) і увійдіть.', 'Знайдіть розділ «Переадресація портів».',
         'Додайте правило: протокол UDP, порт 51847, адреса ПК 192.168.0.20.']
CLOSED = {'state': 'closed', 'ok': False, 'message': 'Роутер не пропускає дрони з інтернету до цього ПК.',
          'gateway': '192.168.0.1', 'steps': STEPS, 'port': 51847, 'lan': '192.168.0.20', 'publicIp': '93.184.216.34'}
account = Account(stationName='протидія', servers=[{'name': 'Захід', 'active': True}], hasServer=True, inFlight=False,
                  mode='owner', localSummary={})
group = Group(role='owner', status='ready', message='Сервер групи працює', serverName='Захід', inviteCode='Wabc',
              requests=[], pilots=[{'callsign': 'Ухилянт', 'owner': True, 'email': 'o@example.com', 'stations': 1}],
              members=[{'callsign': 'Ухилянт', 'role': 'owner', 'stationName': 'протидія', 'nodeId': 'n0'}],
              wireguardState='bad', wireguardText='…', inCloud=False, cloudRole='owner', canManage=True,
              cloudMessage='', cameras=[], cameraNotes=[], accessTaken=[], waitingStations=[], leaveView=leave_view('owner'),
              leaving=False, leaveError='')
hub = Hub(state='ready', message='', reach=CLOSED, canInstall=False, groupReach={}, turnKey='',
          turnHelpUrl='https://example.test/README_UA.md')

engine = QQmlEngine()
ctx = engine.rootContext()
for name, obj in (('account', account), ('groupServer', group), ('wireguardHub', hub)):
    ctx.setContextProperty(name, obj)
WRAP = b'''import QtQuick
ServerPanel {
 property var found: []
 function walk(it, out) {
  if (it.visible && typeof it.text === "string" && it.text) out.push((it.objectName || "") + "|" + it.text)
  for (var i = 0; i < it.children.length; i++) walk(it.children[i], out)
 }
 function collect() { var out = []; walk(this, out); found = out }
 property string wanted: ""
 property string pressedText: ""
 function pick(it, out) {
  if (it.visible && it.objectName === wanted) out.push(it)
  for (var i = 0; i < it.children.length; i++) pick(it.children[i], out)
 }
 // The first visible item named wanted is pressed (delegates of a Repeater are not found by findChild).
 function press() { var out = []; pick(this, out); pressedText = out.length ? out[0].text : ""; if (out.length) out[0].clicked() }
}
'''
component = QQmlComponent(engine)
component.setData(WRAP, QUrl.fromLocalFile(str(Path('ServerPanelWrap.qml').resolve())))
panel = component.create()
assert panel is not None, component.errors()
panel.setProperty('width', 700); panel.setProperty('height', 900)
app.processEvents()

def find(name):
    return panel.findChild(QObject, name)

def found():
    QMetaObject.invokeMethod(panel, 'collect')
    return [str(x).split('|', 1) for x in panel.property('found').toVariant()] if hasattr(panel.property('found'), 'toVariant') else [str(x).split('|', 1) for x in panel.property('found')]

def texts():
    return [t for _, t in found()]

def named(name):
    return [t for n, t in found() if n == name]

# 6: one line on top; no green «Сервер групи працює» next to the red error, no «WireGuard · UDP 51847» in it.
status = find('groupNetStatus').property('text')
assert status == '⚠ Лише локальна мережа: Роутер не пропускає дрони з інтернету до цього ПК.', status
assert 'Сервер групи працює' not in texts(), texts()
assert 'UDP' not in status and 'WireGuard' not in status
# 5: the router's settings in one press, the steps folded.
assert find('openRouter').property('visible') is True
assert find('routerSteps').property('visible') is False
QMetaObject.invokeMethod(find('routerHow'), 'clicked')
app.processEvents()
assert find('routerSteps').property('visible') is True
assert any(t.startswith('3. Додайте правило: протокол UDP') for t in texts()), texts()
# 1: the station's own name first, the pilot after it.
assert named('memberStation') == ['протидія · Ухилянт · сервер'], named('memberStation')
# 7: «Новий код» beside the copy button, asked first.
assert find('inviteNew').property('visible') is True and 'старий код перестане діяти' in texts()
QMetaObject.invokeMethod(find('inviteNew'), 'clicked')
app.processEvents()
assert 'newcode' not in calls and find('inviteNewAsk').property('visible') is True
QMetaObject.invokeMethod(find('inviteNewConfirm'), 'clicked')
app.processEvents()
assert calls.count('newcode') == 1
# 8: deleting the group asks first.
QMetaObject.invokeMethod(find('accountLeaveStart'), 'clicked')
app.processEvents()
assert 'leave' not in calls and find('accountLeaveConfirm').property('visible') is True
QMetaObject.invokeMethod(panel.findChild(QObject, 'accountLeaveConfirm'), 'clicked')
app.processEvents()
assert calls.count('leave') == 1
assert ('ask', '') in calls, 'the cloud is asked whose the group is now'
# Whose the group is in the cloud decides, not this PC: a member's station whose account was given the group.
def given(me, **more):
    record = {'name': 'Захід', 'me': me, 'hub': {'account': 'a'}, 'members': [
        {'id': 'a', 'callsign': 'Ухилянт', 'role': 'pilot', 'since': 1}, {'id': 'b', 'callsign': 'Орел', 'role': 'owner', 'since': 2},
        {'id': 'c', 'callsign': 'Грім', 'role': 'pilot', 'since': 3}]}
    return dict(record, role=next(m['role'] for m in record['members'] if m['id'] == me), **more)
def text(name):
    app.processEvents()
    return find(name).property('text')
account.set(mode='member')
group.set(role='member', leaveView=leave_view('member', given('b')))
# a member's PC without a hub of its own version: the text names this button, so it is there too
hub.set(state='absent', canInstall=True, message='Чий це хаб.')
app.processEvents()
assert find('groupNetSetUp').property('visible') is True
find('groupNetSetUp').clicked.emit()
assert calls.pop() == ('setup', '⚠ Мережа групи не працює: Чий це хаб.'), 'the press says what was written above it'
hub.set(state='ready', canInstall=False)
app.processEvents()
assert find('groupNetSetUp').property('visible') is False
assert text('accountLeaveStart') == 'Вийти з сервера…' and find('groupDeleteStart').property('visible') is True
QMetaObject.invokeMethod(find('accountLeaveStart'), 'clicked')
assert 'її власником стане Ухилянт. ' in text('accountLeaveText'), text('accountLeaveText')
QMetaObject.invokeMethod(find('accountLeaveConfirm'), 'clicked')
assert calls.count('leave') == 2 and 'deleteall' not in calls
QMetaObject.invokeMethod(find('groupDeleteStart'), 'clicked')
assert text('accountLeaveConfirm') == 'Видалити групу для всіх' and 'зникне для всіх' in text('accountLeaveText')
QMetaObject.invokeMethod(find('accountLeaveConfirm'), 'clicked')
assert calls.count('leave') == 2 and calls.count('deleteall') == 1
# The cloud's answer changes what the button does while the question is open: it is closed and asked anew.
QMetaObject.invokeMethod(find('accountLeaveStart'), 'clicked')
app.processEvents()
assert find('accountLeaveConfirm').property('visible') is True
group.set(leaveView=leave_view('owner', dict(given('b'), hub={'account': 'b'})))
assert text('accountLeaveStart') == 'Видалити сервер групи…' and find('accountLeaveConfirm').property('visible') is False
# Not known yet whose it is: nothing to press; the answer lets it be asked.
group.set(leaveView=leave_view('member', {}))
app.processEvents()
QMetaObject.invokeMethod(find('accountLeaveStart'), 'clicked')
assert 'вийти поки не можна' in text('accountLeaveText') and find('accountLeaveConfirm').property('enabled') is False
group.set(leaveView=leave_view('member', given('c')))
assert 'її власник — Орел' in text('accountLeaveText') and find('accountLeaveConfirm').property('enabled') is True
assert find('groupDeleteStart').property('visible') is False
QMetaObject.invokeMethod(find('accountLeaveConfirm'), 'clicked')
group.set(leaveError='Немає зв’язку з хмарою, тому нічого не змінено.')
assert text('accountLeaveError') and find('accountLeaveError').property('visible') is True
account.set(mode='owner')
group.set(role='owner', leaveView=leave_view('owner'), leaveError='')
# Shared address (Starlink/SIM): no forwarding advice at all.
hub.set(reach={'state': 'cgnat', 'ok': False, 'message': 'Спільна адреса.', 'cgnatHelp': 'Порт тут відкрити не можна.',
               'steps': [], 'gateway': '192.168.1.1'})
app.processEvents()
assert find('openRouter').property('visible') is False and find('routerHow').property('visible') is False
assert find('groupNetCgnat').property('visible') is True
# The relay for CGNAT on both ends: without the rendezvous' TURN key the window says so and how to set it.
assert find('groupNetTurn').property('visible') is False
hub.set(turnKey='missing')
app.processEvents()
assert find('groupNetTurn').property('visible') is True and find('turnHow').property('text') == 'Як поставити ключ'
assert any('Запасний сервер не налаштований' in t for t in texts()), texts()
hub.set(turnKey='ok')
app.processEvents()
assert find('groupNetTurn').property('visible') is False
# Checked from outside: green, one line.
hub.set(reach={'state': 'open', 'ok': True, 'message': 'Перевірено ззовні: дрони з’єднуються з цим ПК через інтернет.'})
app.processEvents()
assert find('groupNetStatus').property('text') == '✓ Дрони з’єднуються через інтернет'
assert find('groupNetDetail').property('visible') is True
# The window is as tall as its content.
assert 200 < panel.property('wantedHeight') < 700, panel.property('wantedHeight')
# The group in the cloud: its owner and its members, no other roles (owner 2026-12-23). The group is handed over only
# after two «так», a person loses access after one question, a PC in one press; a member's station shows no management.
group.set(inCloud=True, inviteCode='UH-ABCD-EFGH-JKLM', pilots=[
    {'id': 'a' * 32, 'callsign': 'Ухилянт', 'owner': True, 'me': True,
     'email': 'o@example.com', 'stations': 1, 'removable': False, 'canHandOver': False},
    {'id': 'b' * 32, 'callsign': 'Орел', 'owner': False, 'me': False,
     'email': 'p@example.com', 'stations': 1, 'removable': True, 'canHandOver': True}],
    members=[{'callsign': 'Ухилянт', 'role': 'owner', 'stationName': 'протидія', 'nodeId': 'n0', 'removable': True, 'own': True},
             {'callsign': 'Орел', 'role': 'pilot', 'stationName': 'Ноут', 'nodeId': 'n1', 'removable': True, 'own': False}],
    cloudMessage='Немає зв’язку з хмарою: група працює з копією на цьому ПК. Зміни дійдуть, коли буде інтернет.')
app.processEvents()
rows = named('pilotRow')
assert rows == ['Ухилянт · власник (ви) · o@example.com · станцій: 1', 'Орел · p@example.com · станцій: 1'], rows
assert not any('адмін' in t.lower() for t in texts()), 'no roles anywhere'
assert any(t.startswith('Немає зв’язку з хмарою') for t in named('cloudGroupMessage'))
# The group's cameras and whose they are; one the cloud refused is said, not hidden.
assert named('groupCamera') == [] and not any(t.startswith('Камери групи') for t in texts())
group.set(cameras=[{'id': 'c1', 'name': 'Ніс', 'callsign': 'Ухилянт', 'me': True},
                   {'id': 'c2', 'name': 'Хвіст', 'callsign': 'Орел', 'me': False}],
          cameraNotes=['«Крило» уже в іншій вашій групі.'])
app.processEvents()
assert 'Камери групи (2)' in texts()
assert named('groupCamera') == ['Ніс · Ухилянт (ви)', 'Хвіст · Орел'], named('groupCamera')
assert named('groupCameraNote') == ['«Крило» уже в іншій вашій групі.']
def press(name):
    panel.setProperty('wanted', name)
    QMetaObject.invokeMethod(panel, 'press')
    app.processEvents()
    return panel.property('pressedText')

# One button takes a PC's access away, at once; a person is asked about once.
assert named('pilotRole') == [] and named('stationRemove') == ['Забрати доступ'], named('stationRemove')
assert press('stationRemove') == 'Забрати доступ' and ('unstation', 'n1') in calls
assert press('pilotRemove') == 'Забрати доступ' and not any(c[0] == 'remove' for c in calls if isinstance(c, tuple))
assert any(t.startswith('Забрати доступ у Орел?') for t in texts()), texts()
assert press('pilotRemoveConfirm') == 'Забрати доступ' and ('remove', 'p@example.com') in calls
# «Доступ забрано»: a line per camera until each has said it is done; a PC the owner took off can be let back.
assert named('takenStation') == [] and 'Доступ забрано' not in texts()
group.set(accessTaken=[{'node': 'n1', 'title': 'Орел · Ноут', 'barred': True, 'lines': [
    {'text': 'Ніс: доступ забрано ✓', 'done': True}, {'text': 'Хвіст: камера ще не виходила на зв’язок', 'done': False},
    {'text': 'Крило: забере після посадки', 'done': False}, {'text': 'ПК групи ще не забрав: вимкнений або забере за хвилину', 'done': False}]},
    {'node': 'n5', 'title': 'Грім · Старий ноут', 'barred': True, 'lines': []}],
    waitingStations=[{'node': 'n2', 'title': 'Орел · Новий ноут'}])
app.processEvents()
assert 'Доступ забрано' in texts() and named('takenStation') == ['Орел · Ноут', 'Грім · Старий ноут']
assert [t.strip() for t in named('takenLine')] == [
    'Ніс: доступ забрано ✓', 'Хвіст: камера ще не виходила на зв’язок', 'Крило: забере після посадки', 'ПК групи ще не забрав: вимкнений або забере за хвилину']
assert press('takenReturn') == 'Повернути доступ' and ('allow', 'n1', True) in calls
assert named('waitingStation') == ['Орел · Новий ноут'] and 'Нові ПК чекають дозволу' in texts()
assert press('waitingAllow') == 'Дозволити' and ('allow', 'n2', True) in calls
assert press('waitingDecline') == 'Відхилити' and ('allow', 'n2', False) in calls
assert press('pilotHandOver') == 'Передати групу'
assert press('pilotHandOverConfirm') == 'Так, передати'
assert not any(c[0] == 'owner' for c in calls if isinstance(c, tuple)), 'asked twice'
assert any(t.startswith('Точно передати?') for t in texts()), texts()
assert press('pilotHandOverConfirm') == 'Передати остаточно' and ('owner', 'b' * 32) in calls
group.set(cloudRole='pilot', canManage=False, requests=[])
app.processEvents()
assert find('inviteNew').property('visible') is False
group.set(cloudRole='owner', canManage=True, cloudMessage='')
app.processEvents()
shot = os.environ.get('UH_SHOT')
if shot:
    hub.set(reach={'state': 'cgnat', 'ok': False, 'message': 'Спільна (сіра) адреса, як у Starlink чи SIM.', 'cgnatHelp': 'Порт тут відкрити не можна.', 'steps': []}, turnKey='missing')
    SHOT = b'''import QtQuick
import QtQuick.Controls
ApplicationWindow {
 Theme { id: theme }
 visible: true; width: 760; height: Math.ceil(p.wantedHeight) + 40; color: theme.surface
 font.family: theme.font; font.pixelSize: 14
 palette.window: theme.surface; palette.windowText: theme.text; palette.text: theme.text
 palette.buttonText: theme.text; palette.button: theme.surface2; palette.base: theme.surface
 palette.mid: theme.lineStrong; palette.midlight: theme.hover; palette.dark: theme.lineStrong; palette.light: theme.hover
 palette.highlight: theme.accent; palette.placeholderText: theme.textFaint
 ServerPanel { id: p; anchors.fill: parent; anchors.margins: 20 }
}
'''
    shot_component = QQmlComponent(engine)
    shot_component.setData(SHOT, QUrl.fromLocalFile(str(Path('ServerPanelShot.qml').resolve())))
    window = shot_component.create()
    assert window is not None, shot_component.errors()
    for _ in range(60): app.processEvents()
    window.grabWindow().save(shot)
print('ok')
"""


# «✕» in the list of servers (HomePanel): the popup itself, taken out of its big file.
REMOVE = r"""
import re, sys
from pathlib import Path
from PySide6.QtCore import QMetaObject, QObject, QUrl, Signal, Slot, Property
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlComponent, QQmlEngine

app = QGuiApplication(sys.argv)
from cloud_groups import leave_view
from PySide6.QtQuickControls2 import QQuickStyle
QQuickStyle.setStyle('Basic')

home = Path('HomePanel.qml').read_text(encoding='utf-8').split('\n')
start = next(i for i, line in enumerate(home) if 'id: serverRemove' in line) - 1
end = next(i for i in range(start, len(home)) if home[i] == ' }')
popup = '\n'.join(home[start:end + 1])
assert popup.startswith(' Popup {'), popup[:80]

def record(role, hub):
    return {'name': 'Захід', 'me': 'b', 'role': role, 'hub': {'account': hub}, 'members': [
        {'id': 'a', 'callsign': 'Ухилянт', 'role': 'pilot', 'since': 1}, {'id': 'b', 'callsign': 'Орел', 'role': role, 'since': 2}]}

class Group(QObject):
    changed = Signal()
    leaving = Property(bool, lambda self: self.busy, notify=changed)
    leaveError = Property(str, lambda self: self.error, notify=changed)
    busy, error, view, calls = False, '', leave_view('member', {}), []
    @Slot(str)
    def askLeave(self, i): self.calls.append(('ask', i))
    @Slot(str, result='QVariantMap')
    def leaveInfo(self, i): return self.view
    @Slot(str, result=bool)
    def removeServer(self, i):
        self.calls.append(('remove', i)); self.busy = True; self.changed.emit(); return True

group = Group()
engine = QQmlEngine()
engine.rootContext().setContextProperty('groupServer', group)
component = QQmlComponent(engine)
component.setData(('import QtQuick\nimport QtQuick.Controls\nimport QtQuick.Layouts\nApplicationWindow {\n id: root; visible: true; width: 700; height: 500\n'
    ' Theme { id: theme }\n Popup { id: serversPopup }\n function ask(m) { serverRemove.ask({id: "s1", name: "Захід", mode: m}) }\n'
    ' property bool shown: serverRemove.opened\n property string error: serverRemove.error\n' + popup + '\n}\n').encode(),
    QUrl.fromLocalFile(str(Path('ServerRemoveWrap.qml').resolve())))
window = component.create()
assert window is not None, component.errors()

def walk(item, name):
    if item.objectName() == name:
        return item
    for child in item.childItems():
        found = walk(child, name)
        if found is not None:
            return found

def item(name):
    app.processEvents()
    return walk(window.findChild(QObject, 'serverRemovePopup').property('contentItem'), name)

def ask(mode):
    from PySide6.QtCore import Q_ARG
    QMetaObject.invokeMethod(window, 'ask', Q_ARG('QVariant', mode))
    app.processEvents()

def answer(**values):
    for name, value in values.items():
        setattr(group, name, value)
    group.changed.emit()
    app.processEvents()

ask('member')
assert group.calls == [('ask', 's1')] and window.property('shown') is True
assert item('serverRemoveConfirm').property('enabled') is False, 'whose the group is, the cloud has not said yet'
answer(view=leave_view('member', record('owner', 'a')))
assert 'її власником стане Ухилянт' in item('serverRemoveText').property('text')
assert item('serverRemoveConfirm').property('text') == 'Вийти з групи' and item('serverRemoveConfirm').property('enabled') is True
QMetaObject.invokeMethod(item('serverRemoveConfirm'), 'clicked')
assert group.calls[-1] == ('remove', 's1') and window.property('shown') is True, 'it waits for the cloud'
assert item('serverRemoveConfirm').property('enabled') is False
answer(busy=False, error='Немає зв’язку з хмарою, тому нічого не змінено.')
assert window.property('shown') is True and window.property('error').startswith('Немає зв’язку')
answer(error='')
QMetaObject.invokeMethod(item('serverRemoveConfirm'), 'clicked')
answer(busy=False)
assert window.property('shown') is False, 'done: the question closes'
group.view = leave_view('owner', record('owner', 'b'))
ask('owner')
assert item('serverRemoveConfirm').property('text') == 'Видалити' and 'зникне для всіх' in item('serverRemoveText').property('text')
print('ok')
"""


@pytest.mark.parametrize("script", [SCRIPT, REMOVE], ids=["panel", "remove-from-the-list"])
def test_server_panel(script):
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software")
    result = subprocess.run(
        [sys.executable, "-c", script],
        cwd=Path(__file__).resolve().parent,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "ok" in result.stdout
