"""The account on screen (owner 2026-12-21, scheme «Б», plan step 2 «один акаунт»): «Акаунт» with the cloud in it (no
switch), «Забули пароль?» in it, «Вийти на всіх інших ПК», signing in and «Забули пароль?» (the letter's code and a new password), the
first-start wizard (e-mail, password, call sign, then the letter's code).
UH_SHOT=<file> saves a picture of «Акаунт», UH_SHOT_SIGNIN=<file> one of the sign-in after «Забули пароль?»,
UH_SHOT_WIZARD=<file> one of the wizard's account page, UH_SHOT_FORGOT=<file> «Акаунт» after «Забули пароль?»."""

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

app = QGuiApplication(sys.argv)
from PySide6.QtQuickControls2 import QQuickStyle
QQuickStyle.setStyle('Basic')

def make(cls_name, fields, slots=None):
    attrs = {'created': Signal(str, str), 'changed': Signal(), 'passwordSet': Signal()}
    for name, kind in fields.items():
        attrs[name] = Property(kind, (lambda n: lambda self: self._v[n])(name), notify=attrs['changed'])
    for name, (args, result, fn) in (slots or {}).items():
        fn.__name__ = name
        attrs[name] = Slot(*args, result=result)(fn)
    attrs['__init__'] = lambda self, **v: (QObject.__init__(self), setattr(self, '_v', v))[0]
    attrs['set'] = lambda self, **v: (self._v.update(v), self.changed.emit())
    return type(cls_name, (QObject,), attrs)

calls = []
def said(name):
    return lambda self, *a: calls.append((name, *a))

Cloud = make('Cloud', {'available': bool, 'state': str, 'status': str, 'message': str, 'note': str,
                       'busy': bool, 'codeSent': bool, 'confirming': bool, 'forgotten': bool},
             {'forgotPassword': ((), None, said('forgotPassword')), 'cancelForgotten': ((), None, said('cancelForgotten')),
              'newPassword': ((str, str), None, said('newPassword')),
              'enable': ((str,), None, said('enable')), 'setInvite': ((str,), str, lambda self, c: ''),
              'create': ((str, str, str), None, said('create')), 'sendAgain': ((), None, said('sendAgain')),
              'deleteAccount': ((str,), str, lambda self, p: (calls.append(('delete', p)), self._v.get('refuse', ''))[1]),
              'logoutOthers': ((str, str), str, lambda self, a, b: (calls.append(('logoutOthers', a, b)), '')[1]),
              'signIn': ((str, str), None, said('signIn')), 'forgot': ((str,), None, said('forgot')),
              'resetPassword': ((str, str, str), None, said('reset')),
              'confirm': ((str,), None, said('confirm')),
              'changePassword': ((str, str), str, lambda self, a, b: (calls.append(('change', a, b)), '')[1])})
Account = make('Account', {'displayName': str, 'callsign': str, 'email': str, 'hasPassword': bool, 'inFlight': bool,
                           'personId': str, 'stationName': str, 'lastCreatedId': str, 'activeId': str},
               {'save': ((str, str, str), bool, lambda self, c, e, n: True),
                'setPassword': ((str, str), str, lambda self, a, b: (calls.append(('setPassword',)), '')[1]),
                'createPerson': ((str, str, str), str, lambda self, a, b, c: self.set(email=b) or ''),
                'saveStationName': ((str,), None, lambda self, n: None),
                'dismissSetup': ((), None, lambda self: None)})
Devices = make('Devices', {'items': 'QVariantList'})
Group = make('Group', {'status': str, 'message': str})
Rotation = make('Rotation', {'state': 'QVariantMap'})
cloud = Cloud(available=True, state='off', status='Введіть пароль акаунта — і акаунт буде на будь-якому вашому ПК.',
              message='', note='Хмара: введіть пароль акаунта в «Акаунті».', busy=False, codeSent=False, confirming=False, forgotten=False)
Passwords = make('Passwords', {'coverage': 'QVariantMap'})
rotation = Rotation(state={'at': 0, 'left': []})
account = Account(displayName='Ухилянт', callsign='Ухилянт', email='pilot@example.com', hasPassword=True,
                  inFlight=False, personId='p1', stationName='', lastCreatedId='', activeId='a')
engine = QQmlEngine()
ctx = engine.rootContext()
keep = {'account': account, 'cloudAccount': cloud, 'devicesModel': Devices(items=[]),
        'groupServer': Group(status='', message=''), 'keyRotation': rotation, 'cameraPasswords': Passwords(coverage={'total': 2, 'on': 2})}
for name, obj in keep.items():
    ctx.setContextProperty(name, obj)

def load(file, **props):
    component = QQmlComponent(engine, QUrl.fromLocalFile(str(Path(file).resolve())))
    item = component.createWithInitialProperties(props)
    assert item is not None, [e.toString() for e in component.errors()]
    return component, item

# --- the windows ---
def find(root, name):
    found = root.findChild(QObject, name)
    assert found is not None, name
    return found

def click(root, name):
    QMetaObject.invokeMethod(find(root, name), 'clicked')
    app.processEvents()

# «Акаунт»: the cloud is part of the account, no switch.
_c, panel = load('AccountPanel.qml', width=700, height=1300)
app.processEvents()
assert find(panel, 'cloudStatus').property('text').startswith('Введіть пароль акаунта')
assert panel.findChild(QObject, 'cloudOff') is None, 'no «Вимкнути на цьому ПК»'
assert find(panel, 'cloudEnablePassword').property('visible'), 'an account made before: its password once'
find(panel, 'cloudEnablePassword').setProperty('text', 'very secret words')
click(panel, 'cloudEnable')
assert ('enable', 'very secret words') in calls
assert find(panel, 'cloudEnablePassword').property('text') == '', 'the password does not stay in the field'
# A new account: the code from the letter, then it is in the cloud.
cloud.set(confirming=True, note='Хмара: введіть код із листа, надісланого на pilot@example.com.',
          status='Введіть код із листа, надісланого на pilot@example.com.')
app.processEvents()
assert find(panel, 'cloudConfirmCode').property('visible')
assert not find(panel, 'cloudEnablePassword').property('visible'), 'the code, not the password again'
find(panel, 'cloudConfirmCode').setProperty('text', 'AB12CD34')
click(panel, 'cloudConfirm')
assert ('confirm', 'AB12CD34') in calls
click(panel, 'cloudSendAgain')
assert ('sendAgain',) in calls

# «Забули пароль?»: where the password is asked, beside «Змінити пароль» and where the current one is asked.
shown = lambda name: find(panel, name).property('visible')
assert shown('accountForgotPassword'), 'also while the first letter is awaited'
cloud.set(confirming=False, note='Хмара: введіть пароль акаунта в «Акаунті».')
app.processEvents()
assert shown('cloudForgotPassword') and not shown('accountForgotPassword'), 'one such button at a time'
find(panel, 'cloudEnablePassword').setProperty('text', 'not that one')
calls.clear()
click(panel, 'cloudForgotPassword')
assert calls == [('forgotPassword',)] and find(panel, 'cloudEnablePassword').property('text') == ''
cloud.set(state='on', note='')
app.processEvents()
assert shown('accountForgotPassword') and not shown('cloudForgotPassword')
click(panel, 'accountPasswordChange')
assert shown('accountForgotCurrent') and shown('accountOldPassword')
find(panel, 'accountOldPassword').setProperty('text', 'cannot remember')
calls.clear()
click(panel, 'accountForgotCurrent')
assert calls == [('forgotPassword',)]
assert not shown('cloudForgottenCode'), 'the code is asked once the letter went'
cloud.set(forgotten=True, note='Хмара: введіть код із листа, надісланого на pilot@example.com.',
          status='Введіть код із листа, надісланого на pilot@example.com, і новий пароль.')
app.processEvents()
assert shown('cloudForgottenCode') and shown('cloudForgottenPassword')
for name in ('accountOldPassword', 'accountPasswordChange', 'accountForgotCurrent', 'cloudEnablePassword', 'cloudConfirmCode'):
    assert not shown(name), name + ': the code and the new password only'
assert find(panel, 'accountEmail').property('readOnly'), 'the letter went to this e-mail'
assert not find(panel, 'cloudForgottenSet').property('enabled'), 'both are needed'
find(panel, 'cloudForgottenCode').setProperty('text', 'AB12CD34')
find(panel, 'cloudForgottenPassword').setProperty('text', 'brand new words')
app.processEvents()
assert find(panel, 'cloudForgottenSet').property('enabled')
account.set(inFlight=True)
app.processEvents()
assert not find(panel, 'cloudForgottenSet').property('enabled') and not find(panel, 'cloudForgottenAgain').property('enabled')
account.set(inFlight=False)
app.processEvents()
calls.clear()
click(panel, 'cloudForgottenSet')
assert calls == [('newPassword', 'AB12CD34', 'brand new words')]
cloud.set(message='Код із листа неправильний або застарів.')
app.processEvents()
assert find(panel, 'cloudForgottenPassword').property('text') == 'brand new words', 'only the code is typed again'
click(panel, 'cloudForgottenAgain')
click(panel, 'cloudForgottenCancel')
assert calls[1:] == [('forgotPassword',), ('cancelForgotten',)]
cloud.set(forgotten=False, message='✓ Новий пароль задано.', note='')
cloud.passwordSet.emit()
app.processEvents()
assert find(panel, 'cloudForgottenPassword').property('text') == '' and find(panel, 'cloudForgottenCode').property('text') == ''
assert shown('accountPasswordChange') and not shown('accountOldPassword'), 'nothing more to type'
account.set(inFlight=True)
app.processEvents()
assert not find(panel, 'accountForgotPassword').property('enabled'), 'never in flight'
account.set(email='')
app.processEvents()
assert not shown('accountForgotPassword'), 'no e-mail: nowhere to send the letter'
account.set(email='pilot@example.com')
cloud.set(confirming=False, message='', state='off', note='', status='Немає інтернету: станція працює, хмара підключиться сама, щойно він з’явиться.')
app.processEvents()
assert not find(panel, 'cloudEnablePassword').property('visible'), 'no internet: nothing is asked'
assert not find(panel, 'accountEmail').property('readOnly')
assert not find(panel, 'accountLogoutOthersStart').property('enabled'), 'not in the cloud yet'
cloud.set(state='on', status='✓ Синхронізовано о 12:00')
app.processEvents()
assert find(panel, 'accountEmail').property('readOnly'), 'the account is known by its e-mail'
assert not find(panel, 'cloudEnablePassword').property('visible')
# A sign-in held in memory fills the note while it is on (or offline): nothing is asked any more.
for state in ('on', 'offline'):
    cloud.set(state=state, note='Хмара: Windows не дає зберегти вхід на цьому ПК…', status='Увімкнено, але…')
    app.processEvents()
    assert not shown('cloudEnablePassword') and not shown('cloudForgotPassword'), state
cloud.set(state='on', note='', status='✓ Синхронізовано о 12:00')
app.processEvents()
for gone in ('recoveryCode', 'cloudNewCode', 'cloudOff'):
    assert panel.findChild(QObject, gone) is None, gone
# A new password goes through the cloud.
panel.setProperty('changingPassword', True)
find(panel, 'accountOldPassword').setProperty('text', 'very secret words')
find(panel, 'accountNewPassword').setProperty('text', 'another long one')
find(panel, 'accountRepeatPassword').setProperty('text', 'another long one')
click(panel, 'accountPasswordSave')
assert ('change', 'very secret words', 'another long one') in calls and ('setPassword',) not in calls
# «Вийти на всіх інших ПК»: the current and a new password; never in flight.
account.set(inFlight=True)
app.processEvents()
assert not find(panel, 'accountLogoutOthersStart').property('enabled')
account.set(inFlight=False)
app.processEvents()
assert find(panel, 'accountLogoutOthersStart').property('enabled')
click(panel, 'accountLogoutOthersStart')
assert find(panel, 'accountLogoutNew').property('visible')
find(panel, 'accountLogoutOld').setProperty('text', 'another long one')
find(panel, 'accountLogoutNew').setProperty('text', 'brand new words')
click(panel, 'accountLogoutConfirm')
assert ('logoutOthers', 'another long one', 'brand new words') in calls
assert not find(panel, 'accountLogoutNew').property('visible') and find(panel, 'accountLogoutNew').property('text') == ''
assert not find(panel, 'accountRotationWaits').property('visible'), 'no group waits: nothing is said'
rotation.set(state={'at': 1800000000, 'left': ['Ніс', 'Хвіст'], 'waits': 'Сервер групи «Альфа» ще не прибрав станції ваших '
                    'інших ПК: він вимкнений, без інтернету або зі старою версією. Станція завершить це сама й ще раз змінить ключі.'})
app.processEvents()
assert find(panel, 'accountRotationWaits').property('visible')
assert 'Ніс, Хвіст' in find(panel, 'accountRotationState').property('text')
cloud.set(message='✓ Інші ПК вийшли з акаунта. Ключі станції й пароль камер змінено; камери отримають їх самі, щойно будуть на зв’язку на землі.')
app.processEvents()

# «Видалити акаунт назавжди»: apart from «Прибрати з цього ПК», asked first with what is erased and the password again.
assert find(panel, 'accountRemove').property('text') == 'Прибрати з цього ПК…'
account.set(inFlight=True)
app.processEvents()
assert not find(panel, 'accountForeverStart').property('enabled'), 'never in flight'
account.set(inFlight=False)
app.processEvents()
click(panel, 'accountForeverStart')
assert not any(c[0] == 'delete' for c in calls) and panel.property('closeBlocked')
assert not find(panel, 'accountRemove').property('visible'), 'one question at a time'
what = find(panel, 'accountForeverWhat').property('text')
for part in ('без повернення', 'pilot@example.com', 'паролі камер', 'звільняться для нового власника', 'перейде найдавнішому учаснику',
             'Мережа групи', 'На інших ваших ПК лишиться копія'):
    assert part in what, part
assert not find(panel, 'accountForeverConfirm').property('enabled'), 'only with the password'
cloud._v['refuse'] = 'Пароль неправильний.'
find(panel, 'accountForeverPassword').setProperty('text', 'wrong one')
app.processEvents()
click(panel, 'accountForeverConfirm')
assert find(panel, 'accountForeverError').property('text') == 'Пароль неправильний.'
assert find(panel, 'accountForeverPassword').property('text') == '', 'the password does not stay in the field'
cloud._v['refuse'] = ''
find(panel, 'accountForeverPassword').setProperty('text', 'another long one')
click(panel, 'accountForeverConfirm')
assert calls[-1] == ('delete', 'another long one')
cloud.set(busy=True)
app.processEvents()
assert find(panel, 'accountForeverError').property('text') == 'Видаляю…'
cloud.set(busy=False, message='Немає зв’язку з хмарою: працюємо з копією на цьому ПК.')
app.processEvents()
assert find(panel, 'accountForeverError').property('text').startswith('Немає зв’язку з хмарою')
cloud.set(state='off', message='')
app.processEvents()
assert not find(panel, 'accountForever').property('visible'), 'not in the cloud: nothing to delete there'
assert find(panel, 'accountRemove').property('text') == 'Видалити акаунт…'
cloud.set(state='on')
app.processEvents()

shot = os.environ.get('UH_SHOT')
if shot:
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
    click(window, 'accountForeverStart')
    for _ in range(60): app.processEvents()
    window.grabWindow().save(shot)

forgot_shot = os.environ.get('UH_SHOT_FORGOT')
if forgot_shot:
    cloud.set(forgotten=True, message='', status='Введіть код із листа, надісланого на pilot@example.com, і новий пароль.')
    FORGOT = b'''import QtQuick
import QtQuick.Controls
ApplicationWindow {
 Theme { id: theme }
 visible: true; width: 760; height: 420; color: theme.surface
 font.family: theme.font; font.pixelSize: 14
 palette.window: theme.surface; palette.windowText: theme.text; palette.text: theme.text
 palette.buttonText: theme.text; palette.button: theme.surface2; palette.base: theme.surface
 palette.mid: theme.lineStrong; palette.midlight: theme.hover; palette.dark: theme.lineStrong; palette.light: theme.hover
 palette.highlight: theme.accent; palette.placeholderText: theme.textFaint
 AccountPanel { id: p; anchors.fill: parent; anchors.margins: 20 }
}
'''
    forgot_component = QQmlComponent(engine)
    forgot_component.setData(FORGOT, QUrl.fromLocalFile(str(Path('AccountForgotShot.qml').resolve())))
    forgot_window = forgot_component.create()
    assert forgot_window is not None, forgot_component.errors()
    for _ in range(60): app.processEvents()
    forgot_window.grabWindow().save(forgot_shot)
    cloud.set(forgotten=False)

# Signing in on a new PC.
calls.clear()
_c2, sign = load('CloudSignIn.qml', width=600)
find(sign, 'cloudEmail').setProperty('text', 'pilot@example.com')
find(sign, 'cloudPassword').setProperty('text', 'very secret words')
click(sign, 'cloudSubmit')
assert calls[-1] == ('signIn', 'pilot@example.com', 'very secret words')
click(sign, 'cloudForgot')
click(sign, 'cloudSubmit')
assert calls[-1] == ('forgot', 'pilot@example.com')
cloud.set(codeSent=True)
app.processEvents()
assert sign.findChild(QObject, 'cloudRecovery') is None, 'no recovery code in scheme «Б»'
find(sign, 'cloudLetterCode').setProperty('text', 'AB12CD34')
find(sign, 'cloudPassword').setProperty('text', 'brand new words')
signin_shot = os.environ.get('UH_SHOT_SIGNIN')
if signin_shot:
    SIGNIN = b'''import QtQuick
import QtQuick.Controls
ApplicationWindow {
 Theme { id: theme }
 visible: true; width: 560; height: s.implicitHeight + 40; color: theme.surface
 font.family: theme.font; font.pixelSize: 14
 palette.window: theme.surface; palette.windowText: theme.text; palette.text: theme.text
 palette.buttonText: theme.text; palette.button: theme.surface2; palette.base: theme.surface
 palette.mid: theme.lineStrong; palette.midlight: theme.hover; palette.dark: theme.lineStrong; palette.light: theme.hover
 palette.highlight: theme.accent; palette.placeholderText: theme.textFaint
 CloudSignIn { id: s; forgotten: true; x: 20; y: 20; width: parent.width - 40 }
}
'''
    signin_component = QQmlComponent(engine)
    signin_component.setData(SIGNIN, QUrl.fromLocalFile(str(Path('CloudSignInShot.qml').resolve())))
    signin_window = signin_component.create()
    assert signin_window is not None, signin_component.errors()
    for _ in range(60): app.processEvents()
    signin_window.grabWindow().save(signin_shot)
click(sign, 'cloudSubmit')
assert calls[-1] == ('reset', 'pilot@example.com', 'AB12CD34', 'brand new words')

# The first start: «У мене вже є акаунт»; a new account: e-mail, password, call sign, then the letter's code.
cloud.set(codeSent=False, state='off', message='', note='', status='', confirming=False)
window = QQuickWindow()
window.resize(900, 800)
_c3, wizard = load('FirstRunWizard.qml', parent=window.contentItem())
wizard.begin(False)
app.processEvents()

def child(name):
    found = wizard.findChild(QObject, name) or wizard.property('contentItem').findChild(QObject, name)
    assert found is not None, name
    return found

child('wizardSignIn').clicked.emit()
app.processEvents()
assert wizard.property('page') == 'signin'
assert child('wizardNext').property('visible') is False
child('wizardBack').clicked.emit()
app.processEvents()
assert wizard.property('page') == 'welcome'
calls.clear()
child('wizardNext').clicked.emit()
pages = wizard.property('pages')
assert (pages.toVariant() if hasattr(pages, 'toVariant') else pages) == ['welcome', 'account', 'code', 'done']
for gone in ('wizardPasswordRepeat', 'wizardStation'):
    assert wizard.findChild(QObject, gone) is None and wizard.property('contentItem').findChild(QObject, gone) is None, gone
child('wizardCallsign').setProperty('text', 'Сокіл')
child('wizardPassword').setProperty('text', 'very secret words')
child('wizardNext').clicked.emit()
app.processEvents()
assert wizard.property('page') == 'account' and 'пошту' in child('wizardError').property('text'), 'the e-mail is needed'
child('wizardEmail').setProperty('text', 'new@example.com')
child('wizardPassword').setProperty('text', 'very secret words')
wizard_shot = os.environ.get('UH_SHOT_WIZARD')
if wizard_shot:
    WIZARD = b'''import QtQuick
import QtQuick.Controls
ApplicationWindow {
 Theme { id: theme }
 visible: true; width: 820; height: 560; color: theme.bg
 font.family: theme.font; font.pixelSize: 14
 palette.window: theme.surface; palette.windowText: theme.text; palette.text: theme.text
 palette.buttonText: theme.text; palette.button: theme.surface2; palette.base: theme.surface
 palette.mid: theme.lineStrong; palette.midlight: theme.hover; palette.dark: theme.lineStrong; palette.light: theme.hover
 palette.highlight: theme.accent; palette.placeholderText: theme.textFaint
 FirstRunWizard { id: w }
 Component.onCompleted: { w.begin(false); w.next() }
}
'''
    wizard_component = QQmlComponent(engine)
    wizard_component.setData(WIZARD, QUrl.fromLocalFile(str(Path('WizardShot.qml').resolve())))
    wizard_window = wizard_component.create()
    assert wizard_window is not None, wizard_component.errors()
    for _ in range(60): app.processEvents()
    wizard_window.grabWindow().save(wizard_shot)
child('wizardNext').clicked.emit()
app.processEvents()
assert calls[-1][0] == 'create' and calls[-1][3] == 'very secret words', calls
assert wizard.property('page') == 'account', 'the cloud is asked first whether the e-mail has an account'
cloud.created.emit('made', '')
app.processEvents()
assert wizard.property('page') == 'code'
assert child('wizardPassword').property('text') == '', 'the password does not stay in the field'
cloud.set(busy=True)
app.processEvents()
assert not child('wizardNext').property('enabled'), 'the cloud is still at work'
assert 'Підключаю' in child('wizardCloudState').property('text')
cloud.set(busy=False, confirming=True, message='Лист із кодом відправлено на new@example.com. Введіть код із нього.')
app.processEvents()
assert child('wizardNext').property('enabled') and child('wizardNext').property('text') == 'Пізніше'
assert 'Лист із кодом' in child('wizardCloudState').property('text')
child('wizardCloudCode').setProperty('text', 'ZX98')
child('wizardCloudConfirm').clicked.emit()
app.processEvents()
assert calls[-1] == ('confirm', 'ZX98'), calls
cloud.set(confirming=False, message='', state='on')
app.processEvents()
assert child('wizardCloudState').property('text').startswith('✓') and child('wizardNext').property('text') == 'Далі'
child('wizardNext').clicked.emit()
app.processEvents()
assert wizard.property('page') == 'done'
# No internet: the account is made and the station goes on; the cloud follows by itself.
cloud.set(state='off', status='Немає інтернету: станція працює, хмара підключиться сама, щойно він з’явиться.')
wizard.begin(False)
child('wizardNext').clicked.emit()
for field, value in (('wizardEmail', 'new@example.com'), ('wizardPassword', 'very secret words'), ('wizardCallsign', 'Сокіл')):
    child(field).setProperty('text', value)
child('wizardNext').clicked.emit()
cloud.created.emit('made', '')
app.processEvents()
assert 'Немає інтернету' in child('wizardCloudState').property('text') and child('wizardNext').property('enabled')
# «＋ Додати акаунт»: that account goes to the cloud once the station runs it.
calls.clear()
account.set(lastCreatedId='p2')
wizard.begin(True)
for field, value in (('wizardEmail', 'two@example.com'), ('wizardPassword', 'other secret words'), ('wizardCallsign', 'Яструб')):
    child(field).setProperty('text', value)
child('wizardNext').clicked.emit()
app.processEvents()
assert calls == [('create', 'Яструб', 'two@example.com', 'other secret words')], calls
cloud.created.emit('made', '')
app.processEvents()
assert wizard.property('page') == 'done' and wizard.property('newPassword') == 'other secret words'
print('ok')
"""


# In a process of its own: windows closed earlier in the long script leave dead objects behind.
SIGN_IN_INSTEAD = (
    SCRIPT[: SCRIPT.index("# --- the windows ---")]
    + r"""
window = QQuickWindow()
window.resize(900, 800)
_c, wizard = load('FirstRunWizard.qml', parent=window.contentItem())

def child(name):
    found = wizard.findChild(QObject, name) or wizard.property('contentItem').findChild(QObject, name)
    assert found is not None, name
    return found

# «＋ Додати акаунт» on a station with no account (the first window was closed): signing in is there too, and «Назад»
# returns to the form. With an account on the station it is not: the cloud's sign-in brings the first one only.
account.set(personId='')
wizard.begin(True)
app.processEvents()
child('wizardPassword').setProperty('text', 'half typed')
assert child('wizardSignInInstead').property('visible') is True
child('wizardSignInInstead').clicked.emit()
app.processEvents()
assert wizard.property('page') == 'signin' and child('wizardPassword').property('text') == ''
form = child('wizardCloudSignIn')
form.findChild(QObject, 'cloudEmail').setProperty('text', 'pilot@example.com')
form.findChild(QObject, 'cloudPassword').setProperty('text', 'very secret words')
calls.clear()
form.findChild(QObject, 'cloudSubmit').clicked.emit()
assert calls == [('signIn', 'pilot@example.com', 'very secret words')], calls
child('wizardBack').clicked.emit()
app.processEvents()
assert wizard.property('page') == 'account' and wizard.property('addMode') is True
account.set(personId='p1')
app.processEvents()
assert child('wizardSignInInstead').property('visible') is False

# The e-mail has an account with another password: said at once, nothing is made, and signing in has the e-mail already.
account.set(personId='')
wizard.begin(True)
for field, value in (('wizardEmail', 'used@example.com'), ('wizardPassword', 'not the same one'), ('wizardCallsign', 'Яструб')):
    child(field).setProperty('text', value)
calls.clear()
child('wizardNext').clicked.emit()
app.processEvents()
assert calls == [('create', 'Яструб', 'used@example.com', 'not the same one')], calls
assert 'Перевіряю' in child('wizardNext').property('text') and not child('wizardEmail').property('enabled')
wizard.next()  # Enter meanwhile asks nothing twice
assert len(calls) == 1 and wizard.property('checking') is True and wizard.property('canLeave') is False
cloud.created.emit('taken', 'На цій пошті вже є акаунт.')
app.processEvents()
assert wizard.property('page') == 'account' and wizard.property('error') == 'На цій пошті вже є акаунт.'
assert child('wizardEmail').property('enabled') and child('wizardPassword').property('text') == 'not the same one'
if os.environ.get('UH_SHOT_TAKEN'):
    import cloud_runtime
    window.show()
    wizard.setProperty('error', cloud_runtime.TAKEN[True])
    for _ in range(60): app.processEvents()
    window.grabWindow().save(os.environ['UH_SHOT_TAKEN'])
child('wizardSignInInstead').clicked.emit()
app.processEvents()
assert wizard.property('page') == 'signin' and wizard.property('error') == ''
forms = wizard.findChildren(QObject, 'wizardCloudSignIn') or wizard.property('contentItem').findChildren(QObject, 'wizardCloudSignIn')
mails = [f.findChild(QObject, 'cloudEmail').property('text') for f in forms]
assert 'used@example.com' in mails, mails
# The same password: that account comes to the station, the window closes.
child('wizardBack').clicked.emit()
child('wizardPassword').setProperty('text', 'very secret words')
child('wizardNext').clicked.emit()
cloud.created.emit('arrived', '')
for _ in range(60): app.processEvents()
assert not wizard.property('opened') and child('wizardPassword').property('text') == ''
print('ok')
"""
)


def run(script):
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software")
    result = subprocess.run(
        [sys.executable, "-c", script],
        cwd=Path(__file__).resolve().parent,
        env=env,
        capture_output=True,
        text=True,
        timeout=90,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "ok" in result.stdout


def test_cloud_ui():
    run(SCRIPT)


def test_signing_in_from_add_account_on_a_station_with_none():
    run(SIGN_IN_INSTEAD)
