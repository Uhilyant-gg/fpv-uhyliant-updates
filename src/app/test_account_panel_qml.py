"""«Акаунт» (owner, 2026-12-10): no «Зберегти» (saved by itself, «✓ Збережено» only when written), the cameras' password
on how many cameras, the encrypted copy's state with a button, deleting set apart and asked. UH_SHOT=<file> saves a picture."""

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

app = QGuiApplication(sys.argv)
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
Account = make('Account', {'displayName': str, 'callsign': str, 'email': str, 'hasPassword': bool, 'inFlight': bool,
                           'personId': str},
               {'save': ((str, str, str), bool, lambda self, c, e, n: (calls.append(('save', c, e)),
                          self.set(callsign=c.strip(), email=e.strip().lower()), self._v.get('ok', True))[-1]),
                'setPassword': ((str, str), str, lambda self, a, b: ''),
                'removePerson': ((str, str), str, lambda self, i, p: calls.append('remove') or '')})
Passwords = make('Passwords', {'coverage': 'QVariantMap'}, {})
Transfer = make('Transfer', {'lockedCopy': 'QVariantMap'},
                {'saveLockedCopy': ((), str, lambda self: (calls.append('copy'),
                  self.set(lockedCopy={'at': 1, 'when': 'сьогодні 14:05', 'needed': False}), '')[-1])})
account = Account(displayName='Ухилянт', callsign='Ухилянт', email='pasha@example.com', hasPassword=True,
                  inFlight=False, personId='p1')
passwords = Passwords(coverage={'on': 1, 'total': 3, 'keyOnly': 1})
transfer = Transfer(lockedCopy={'at': 0, 'when': '', 'needed': True})
Group = make('Group', {'leaving': bool, 'leaveError': str}, {})
group = Group(leaving=False, leaveError='of another button')
engine = QQmlEngine()
ctx = engine.rootContext()
for name, obj in (('account', account), ('cameraPasswords', passwords), ('dataTransfer', transfer), ('groupServer', group)):
    ctx.setContextProperty(name, obj)
component = QQmlComponent(engine, QUrl.fromLocalFile(str(Path('AccountPanel.qml').resolve())))
panel = component.create()
assert panel is not None, component.errors()
panel.setProperty('width', 700); panel.setProperty('height', 900)
app.processEvents()

def find(name):
    return panel.findChild(QObject, name)

def text(name):
    return find(name).property('text')

# 2: no «Зберегти»; a change is written by itself, «✓ Збережено» only when written, a red reason otherwise.
assert find('accountSave') is None
email = find('accountEmail')
email.setProperty('text', 'not-an-email')
QMetaObject.invokeMethod(panel, 'saveProfile')
assert not any(c[0] == 'save' for c in calls if isinstance(c, tuple)) and 'name@example.com' in text('accountEmailHint')
email.setProperty('text', '  Pasha@Example.COM ')
QMetaObject.invokeMethod(panel, 'saveProfile')
app.processEvents()
assert text('accountEmailHint') == '✓ Збережено', text('accountEmailHint')
assert account.property('email') == 'pasha@example.com' and email.property('text') == 'pasha@example.com'
account._v['ok'] = False
email.setProperty('text', 'other@example.com')
QMetaObject.invokeMethod(panel, 'saveProfile')
account.set(email='pasha@example.com')
assert text('accountEmailHint').startswith('Не вдалося'), text('accountEmailHint')
account._v['ok'] = True
email.setProperty('text', account.property('email'))
QMetaObject.invokeMethod(panel, 'saveProfile')
# 3: nothing about the cameras' passwords while all is well (owner 2026-12-23): no block, no «Копія даних».
assert find('accountCameraPassword') is None and find('accountCameraPasswordState') is None
assert find('accountCopyState') is None
# 4: a new password only on this PC (no cloud): one line and a button that makes the copy.
assert find('accountCopy').property('visible') and 'новий ПК не зайде на камери' in text('accountCopyHint')
QMetaObject.invokeMethod(find('accountCopyMake'), 'clicked')
app.processEvents()
assert 'copy' in calls and not find('accountCopy').property('visible')
# In the cloud the passwords sync: the same need says nothing.
Cloud = make('Cloud', {'available': bool, 'state': str, 'forgotten': bool, 'busy': bool}, {})
cloud = Cloud(available=True, state='on', forgotten=False, busy=False)
transfer2 = Transfer(lockedCopy={'at': 0, 'when': '', 'needed': True})
engine2 = QQmlEngine()
ctx2 = engine2.rootContext()
for name, obj in (('account', account), ('dataTransfer', transfer2), ('cloudAccount', cloud)):
    ctx2.setContextProperty(name, obj)
component2 = QQmlComponent(engine2, QUrl.fromLocalFile(str(Path('AccountPanel.qml').resolve())))
panel2 = component2.create()
assert panel2 is not None, component2.errors()
app.processEvents()
assert not panel2.findChild(QObject, 'accountCopy').property('visible')
cloud.set(state='off')
app.processEvents()
assert panel2.findChild(QObject, 'accountCopy').property('visible'), 'out of the cloud it is true again'
# 6: deleting the account is asked first.
QMetaObject.invokeMethod(find('accountRemove'), 'clicked')
app.processEvents()
assert 'remove' not in calls and find('accountDangerConfirm').property('visible')
# ... and its groups' stations come off this PC first: why not is said here, in the same window.
assert text('accountDangerError') == ''
QMetaObject.invokeMethod(find('accountDangerConfirm'), 'clicked')
group.set(leaving=True, leaveError='')
app.processEvents()
assert 'remove' in calls and text('accountDangerError') == 'Прибираю…' and not find('accountDangerConfirm').property('enabled')
group.set(leaving=False, leaveError='Зараз летить Орел.')
app.processEvents()
assert text('accountDangerError') == 'Зараз летить Орел.' and find('accountDangerConfirm').property('enabled')
# 5: as tall as its content.
assert 200 < panel.property('wantedHeight') < 750, panel.property('wantedHeight')
shot = os.environ.get('UH_SHOT')
if shot:
    transfer.set(lockedCopy={'at': 0, 'when': '', 'needed': True})
    passwords.set(coverage={'on': 1, 'total': 3, 'keyOnly': 1})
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
 AccountPanel { id: p; anchors.fill: parent; anchors.margins: 20 }
}
'''
    shot_component = QQmlComponent(engine)
    shot_component.setData(SHOT, QUrl.fromLocalFile(str(Path('AccountPanelShot.qml').resolve())))
    window = shot_component.create()
    assert window is not None, shot_component.errors()
    for _ in range(60): app.processEvents()
    window.grabWindow().save(shot)
print('ok')
"""


def test_account_panel():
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
