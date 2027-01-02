"""The camera ⚙ «Налаштування камери»: Uhiles shows, never asks to type (owner «Б», 2026-12-08); official OpenIPC keeps
its address fields."""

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

OURS = sys.argv[1].startswith('ours')
OLD_FIRMWARE = sys.argv[1] == 'ours-old'
UPDATE = sys.argv[1] == 'ours-update'
SILENT = sys.argv[1] == 'ours-silent'
restarts = []
app = QGuiApplication(sys.argv)

def make(cls_name, fields, slots=None):
    attrs = {'changed': Signal()}
    for name, kind in fields.items():
        attrs[name] = Property(kind, (lambda n: lambda self: self._v[n])(name), notify=attrs['changed'])
    for name, (args, result, fn) in (slots or {}).items():
        fn.__name__ = name
        attrs[name] = Slot(*args, result=result)(fn)
    attrs['__init__'] = lambda self, **v: (QObject.__init__(self), setattr(self, '_v', v))[0]
    return type(cls_name, (QObject,), attrs)

selected = {'c1': 'local'}
PICKS = {'n': 0}
chosen, went_to = [], []
LINKS = {'chosen': 'local',
         'local': {'address': '192.168.1.10', 'state': 'available', 'ok': True, 'reason': '', 'label': 'Локальна мережа'},
         'cloud': {'address': '10.47.1.0', 'state': 'unavailable', 'ok': False, 'reason': 'недоступно', 'label': 'Через WireGuard'},
         'starlink': {'address': '', 'state': 'unconfigured', 'ok': False, 'reason': 'у камери немає IPv6', 'label': 'IPv6'},
         # «Адреса станції» on a grey network (station_reach, owner 2026-12-10): greyed with the reason.
         'static': {'address': '100.71.4.9:5600', 'state': 'unsupported', 'ok': False, 'blocked': True, 'level': 'bad',
                    'short': 'сіра адреса провайдера', 'label': 'Адреса станції',
                    'reason': 'Сіра адреса від провайдера (Starlink/SIM) — «Адреса станції» не працюватиме, виберіть WireGuard.',
                    'text': 'Сіра адреса від провайдера (Starlink/SIM) — «Адреса станції» не працюватиме, виберіть WireGuard.'},
         'video': 'Локальна мережа → цей ПК ✓', 'videoWhere': '192.168.1.5:5600'}
LINKS['local'].update(pcAddress='192.168.1.5', sameSubnet=True, latencyMs=4)
LINKS['starlink'].update(pcAddress='')
LINKS['cloud'].update(handshakeAt=-1)
LINKS['static'].update(steps=['Відкрийте роутер', 'Перекиньте порт 5600'], gateway='192.168.1.1', detail='', outside='')
PREFS = {'order': ['local', 'starlink', 'cloud', 'static'], 'allowed': {'local': True, 'starlink': True, 'cloud': True, 'static': True}}
pref_calls = []
AUTO = {'on': False}
def set_auto(self, d, on):
    pref_calls.append(('auto', on))
    AUTO['on'] = on
    self.changed.emit()
def move(self, d, k, delta):
    pref_calls.append(('move', k, delta))
    order = PREFS['order']; i = order.index(k); j = i + delta
    order[i], order[j] = order[j], order[i]
    self.changed.emit()
def allow(self, d, k, on):
    pref_calls.append(('allow', k, on))
    PREFS['allowed'][k] = on
    self.changed.emit()
Connections = make('Connections', {'presence': 'QVariantMap', 'statuses': 'QVariantMap', 'selected': 'QVariantMap', 'cameraFacts': 'QVariantMap',
                                   'cameraSetup': 'QVariantMap', 'bindStatus': 'QVariantMap', 'ipv6': 'QVariantMap'},
                   {'oursFor': ((str,), bool, lambda self, d: OURS),
                    'linksFor': ((str,), 'QVariantMap', lambda self, d: dict(LINKS)),
                    'select': ((str, str), bool, lambda self, d, k: chosen.append(k) or went_to.append((d, k)) or True),
                    'addressFor': ((str, str), str, lambda self, d, k: ''),
                    'pushPortFor': ((str,), int, lambda self, d: 5600),
                    'linkPrefsFor': ((str,), 'QVariantMap', lambda self, d: {'order': list(PREFS['order']), 'allowed': dict(PREFS['allowed'])}),
                    'picksFor': ((str,), int, lambda self, d: PICKS['n']),
                    'autoFor': ((str,), bool, lambda self, d: AUTO['on']),
                    'setAuto': ((str, bool), None, set_auto),
                    'moveKind': ((str, str, int), None, move),
                    'setAllowed': ((str, str, bool), None, allow),
                    'recheckKind': ((str, str), None, lambda self, d, k: pref_calls.append(('recheck', k))),
                    'refresh': ((), None, lambda self: None)})
watched = []
HELD = ['']
Agent = make('Agent', {'report': 'QVariantMap'},
             {'restartWhy': ((str,), str, lambda self, d: HELD[0]),
              'healthFor': ((str, bool, 'QVariantMap'), str,
                            lambda self, d, on, v: 'На зв’язку · чип 47 °C · процесор 12 % · працює 2 год 5 хв · 3,9 Мбіт/с · 60 к/с'),
              'numbersFor': ((str, 'QVariantMap'), 'QVariantMap',
                             lambda self, d, v: ({'tempC': None, 'cpu': None, 'uptimeText': '', 'heatLevel': 0, 'fps': 60, 'reason': 'агент камери не відповідає', 'silent': True, 'canRestart': True} if SILENT else {'tempC': 47.0, 'cpu': 12, 'uptimeText': '2 год 5 хв', 'heatLevel': 1, 'fps': 60, 'reason': '', 'silent': False, 'canRestart': False})),
              'restartFor': ((str,), None, lambda self, d: restarts.append(d)),
              'watchFor': ((str,), None, lambda self, d: watched.append(d))})
FcLink = make('FcLink', {'text': str},
              {'lineFor': ((str,), 'QVariantMap', lambda self, d: {'text': 'Betaflight (MSP) · ttyS3 · 115200 ✓ · через агента камери', 'ok': True}),
               'plainFor': ((str,), 'QVariantMap', lambda self, d: {'plain': 'Betaflight · працює', 'tech': 'ttyS3 · 115200 · через агента камери'}),
               'hasFcFor': ((str,), bool, lambda self, d: True)})
Guard = make('Guard', {'busy': bool, 'reportFor': str, 'message': str})
renamed = []
Devices = make('Devices', {'items': 'QVariantList'},
               {'lastSeenText': ((str,), str, lambda self, d: ''),
                'updateDevice': ((str, str, str, int, str), bool, lambda self, d, n, h, p, t: renamed.append((d, n)) or True)})
Station = make('Station', {'videoSharpen': bool})
Night = make('Night', {'busy': bool, 'mode': str, 'message': str})
PICTURE = {'known': True, 'busy': False, 'message': '',
           'keys': ['flicker', 'shutter'] if OLD_FIRMWARE else ['brightness', 'contrast', 'saturation', 'nr3d', 'wdr', 'flicker', 'shutter'],
           'brightness': 60, 'contrast': 'auto', 'saturation': 120, 'nr3d': 0, 'wdr': 'auto', 'wdrOn': False,
           'flicker': '50', 'shutter': 4000}
picture_calls = []
Picture = make('Picture', {'revision': int},
               {'stateFor': ((str,), 'QVariantMap', lambda self, d: dict(PICTURE)),
                'set': ((str, str, 'QVariant'), None, lambda self, d, k, v: picture_calls.append((d, k, v))),
                'watch': ((str,), None, lambda self, d: picture_calls.append(('watch', d))),
                'unwatch': ((), None, lambda self: picture_calls.append(('unwatch',))),
                'resetAll': ((str,), None, lambda self, d: picture_calls.append(('reset', d)))})
hub_calls, HUB_OK = [], [False]
Hub = make('Hub', {'state': str, 'canInstall': bool, 'turnKey': str, 'reach': 'QVariantMap', 'kept': bool, 'message': str},
           {'setUpAlone': ((), None, lambda self: (hub_calls.append('alone'), self._v.update(state='installing'), self.changed.emit()) and None),
            'setUp': ((str,), bool, lambda self, shown: hub_calls.append(shown) or HUB_OK[0]),
            'reconnect': ((), None, lambda self: pref_calls.append(('reconnect',))),
            'relayFor': ((str,), 'QVariantMap', lambda self, d: {'on': False})})
Reach = make('Reach', {'revision': int},
             {'checkOutside': ((str,), None, lambda self, d: pref_calls.append(('outside', d))),
              'outsideChecking': ((str,), bool, lambda self, d: False)})
Zone = make('Zone', {'info': str}, {})
prepared = []
Prepare = make('Prepare', {'states': 'QVariantMap'},
               {'blockFor': ((str,), 'QVariantMap', lambda self, d: {'state': 'update', 'update': {'label': 'Uhiles v2.1.28-rc2'}} if UPDATE else {'state': 'ready'})})
Add = make('Add', {'updating': bool, 'deviceId': str}, {'update': ((str,), None, lambda self, d: prepared.append(d))})
stock_calls = []
REFLASH = {}
CLOUD_NOTE = {'text': ''}
Reflash = make('Reflash', {'states': 'QVariantMap'},
               {'stateFor': ((str,), 'QVariantMap', lambda self, d: dict(REFLASH)),
                'cloudNote': ((str,), str, lambda self, d: CLOUD_NOTE['text']),
                'restoreStock': ((str,), None, lambda self, d: stock_calls.append(d))})

statuses = {'c1': {'local': {'state': 'available', 'label': '4 мс'}}}
facts = {'c1': {'summary': 'Uhiles 0.2.6 · флеш 16 МБ' if OURS else 'OpenIPC lite 2.6', 'firmware': 'Uhiles 0.2.6', 'freeMb': 8.5,
                'video': {'fps': 60, 'bitrateKbps': 4096}, 'clockOffsetS': -37.4, 'clockSynced': True}}
objs = dict(
    connectionsRuntime=Connections(presence={'c1': 'online'}, statuses=statuses, selected=selected, cameraFacts=facts, cameraSetup={},
                                   bindStatus={}, ipv6={'c1': {'pc': '', 'camera': '', 'direct': False}}),
    stationReach=Reach(revision=0), cameraZone=Zone(info=''),
    cameraPrepare=Prepare(states={}), cameraAdd=Add(updating=False, deviceId=''), cameraReflash=Reflash(states={}),
    devicesModel=Devices(items=[]), cameraAgent=Agent(report={}),
    fcLink=FcLink(text=''), cameraGuard=Guard(busy=False, reportFor='', message=''),
    station=Station(videoSharpen=True), cameraNight=Night(busy=False, mode='day', message='День'),
    wireguardHub=Hub(state='ready', canInstall=False, turnKey='missing', reach={}, kept=False, message=''), cameraPicture=Picture(revision=0))
engine = QQmlEngine()
for name, obj in objs.items():
    engine.rootContext().setContextProperty(name, obj)
engine.rootContext().setContextProperty('groupServer', None)
win = QQuickWindow(); win.resize(600, int(os.environ.get('UH_HEIGHT', '900'))); win.setColor('#14181d')
component = QQmlComponent(engine, QUrl.fromLocalFile(str(Path('CameraSettingsDialog.qml').resolve())))
dialog = component.create()
assert dialog is not None, [e.toString() for e in component.errors()]
dialog.setParentItem(win.contentItem()) if hasattr(dialog, 'setParentItem') else dialog.setProperty('parent', win.contentItem())
win.show()
dialog.show({'id': 'c1', 'name': 'Квадрик', 'host': '192.168.1.10', 'code': 'K7Q2'}, '')
for _ in range(20): app.processEvents()

def walk(node, out):
    out.append(node)
    for child in node.childItems():
        walk(child, out)
    return out
def item(name):
    found = [o for o in walk(dialog.property('contentItem'), []) if o.objectName() == name]
    found = found or dialog.findChildren(QObject, name)
    assert found, name
    return found[0]
visible = lambda name: item(name).property('visible')
texts = [o.property('text') for o in dialog.findChildren(QObject)]
texts = [t for t in texts if isinstance(t, str)]

assert not dialog.findChildren(QObject, 'cameraPicture'), '«Картинка» moved to the stream ⚙ (owner, 2026-12-09)'
assert visible('cameraHealth') and item('cameraHealth').property('text') == 'На зв’язку · відео по локальній мережі · 60 к/с'
assert watched == ['c1'], 'the open ⚙ has the agent started for its camera (2.1.13: all «—» on the home screen)'
if SILENT:
    # The agent is silent: amber «Прошивка камери не відповідає» + «Перезапустити службу камери» instead of «—» tiles (2.1.40).
    assert visible('cameraAgentSilent') and item('cameraAgentSilent').property('title') == 'Прошивка камери не відповідає'
    assert not [o for o in walk(dialog.property('contentItem'), []) if o.objectName() in ('cameraNumber-temp', 'cameraNumber-cpu', 'cameraNumber-uptime')]
    assert visible('cameraNumber-flash')
    assert not dialog.findChildren(QObject, 'cameraNumbersReason') or not visible('cameraNumbersReason')
    item('cameraAgentRestart').clicked.emit()
    assert restarts == ['c1'], restarts
    print('ok')
    sys.exit(0)
# The numbers row: chip (amber at heat level 1), CPU, free flash, uptime.
assert [item('cameraNumber-' + k).property('visible') for k in ('temp', 'cpu', 'flash', 'uptime')] == [True] * 4
tiles = {k: item('cameraNumber-' + k) for k in ('temp', 'cpu', 'flash', 'uptime')}
number_texts = [(t.property('label'), t.property('valueText')) for t in tiles.values()]
assert number_texts == [('Чип', '47'), ('Процесор', '12'), ('Флеш вільно', '8,5'), ('Працює', '2 год 5 хв')], number_texts
unit_texts = [o.property('text') for o in walk(item('cameraNumber-temp'), []) if o.property('text') in ('°C ↑', '°C')]
assert unit_texts == ['°C ↑'], unit_texts  # amber heat level: the arrow beside the unit
assert item('cameraFirmwareName').property('text') == 'Uhiles 0.2.6' and not dialog.findChildren(QObject, 'cameraFactsSummary')
assert not visible('cameraAgentSilent'), 'the agent answers: no warning'
if UPDATE:
    # The camera's firmware is older than the station's: «↑ Оновити до X», the same update as the device card.
    assert visible('cameraUpdate') and item('cameraUpdate').property('text') == '↑ Оновити прошивку до 2.1.28-rc2'
    item('cameraUpdate').clicked.emit()
    assert prepared == ['c1']
    print('ok')
    sys.exit(0)
assert not item('cameraUpdate').property('visible'), 'no newer firmware: no «↑»'
# Name and ID in one row, the placeholder just «Без назви».
assert item('cameraNameField').property('placeholderText') == 'Без назви'
assert item('cameraCode').property('text') == 'ID K7Q2 · не змінюється'
assert item('cameraNameField').parent() == item('cameraCode').parent()
# The networks ONCE: one row each (the old «Тип підключення» buttons and the «Зв’язок» list are one now).
assert item('cameraLinkChoice-local').property('mark') == 'ok' and item('cameraLinkChoice-local').property('chosen')
assert item('cameraLink-local').property('text') == 'Локальна — працює'
assert item('cameraLinkActive-local').property('visible') and not item('cameraLinkActive-cloud').property('visible'), 'the «активна зараз» mark is apart from the state'
assert item('cameraLink-cloud').property('text') == 'WireGuard — не працює'
assert item('cameraLink-starlink').property('text') == 'IPv6 — немає'
assert item('cameraLink-static').property('text') == 'Адреса станції — сіра адреса провайдера'
# Not working but not needed (another works): grey, never red.
from PySide6.QtGui import QColor
for kind in ('cloud', 'starlink', 'static'):
    assert item('cameraLinkChoice-' + kind).property('tone') == QColor('#8a97a6'), kind
assert visible('cameraOursLinks'), 'nothing typed for Uhiles'
for name in ('cameraOfficialAddresses', 'cameraStarlinkField', 'cameraStaticField', 'cameraBindNetwork'):
    assert not dialog.findChildren(QObject, name), name + ': gone with the official firmware (2026-12-08)'
shown = [o.property('text') for o in walk(dialog.property('contentItem'), []) if o.property('visible')]
shown = [t for t in shown if isinstance(t, str)]
assert not any('ZeroTier' in t or 'статичний IP' in t for t in shown), shown
assert '2001:db8' not in ' '.join(shown), 'no fake IPv6 example'
assert not dialog.findChildren(QObject, 'cameraVideoNow') and not dialog.findChildren(QObject, 'cameraOursMaintenanceText')
import re
raw = [t for t in shown if re.search(r'\d+\.\d+\.\d+\.\d+|[0-9a-f]{1,4}:[0-9a-f]{1,4}:', t)]
# The addresses live only in the hover hints (owner 2026-12-12), never in the lines themselves.
assert len(raw) == 4 and all(('192.168.1.10' in t or '100.71.4.9:5600' in t or '10.47.1.0' in t or '192.168.1.5:5600' in t) for t in raw), raw
assert not any(re.search(r'\d+\.\d+\.\d+\.\d+', t) for t in [item('cameraLink-' + k).property('text') for k in ('local', 'cloud', 'starlink', 'static')])
assert item('cameraFcLine').property('text') == 'Польотник: Betaflight · працює', 'plain words; ports are in the diagnostics (owner 2026-12-20)'
assert item('cameraLinkChoice-local').property('highlighted'), 'the pilot\'s choice is marked'
assert item('cameraLinkChoice-cloud').property('choosable'), 'configured WireGuard can be chosen'
assert not item('cameraLinkChoice-starlink').property('choosable'), 'IPv6 greyed: the camera has none'
item('cameraLinkChoice-starlink').clicked.emit()
assert chosen == [], 'a network that cannot work is not chosen'
# 2.1.36 bench: a network marked «не працює» is never taken without an explicit «Так».
item('cameraLinkChoice-cloud').clicked.emit()
for _ in range(5): app.processEvents()
assert chosen == [] and visible('cameraBrokenAsk'), chosen
item('cameraBrokenNo').clicked.emit()
for _ in range(5): app.processEvents()
assert chosen == [] and not visible('cameraBrokenAsk')
item('cameraLinkChoice-cloud').clicked.emit()
item('cameraBrokenYes').clicked.emit()
for _ in range(5): app.processEvents()
assert chosen == ['cloud'], chosen
del chosen[:]
# A station without a group: the hub of another station of this PC is taken back here, only by the named button.
was_cloud, hub_was = LINKS['cloud'], objs['wireguardHub']
def set_hub(**v):
    hub_was._v.update(v); hub_was.changed.emit()
LINKS['cloud'] = {'state': 'unconfigured', 'ok': False}
set_hub(state='absent', canInstall=True, kept=True, message='Хаб іншої станції.')
objs['connectionsRuntime'].changed.emit()
for _ in range(5): app.processEvents()
assert item('cameraLinkChoice-cloud').property('choosable')
item('cameraLinkChoice-cloud').clicked.emit()
for _ in range(5): app.processEvents()
assert visible('cameraHubAsk') and hub_calls == [] and chosen == []
item('cameraHubYes').clicked.emit()
for _ in range(5): app.processEvents()
assert hub_calls == ['Хаб іншої станції.'] and visible('cameraHubAsk') and chosen == [], 'refused: asked again'
HUB_OK[0] = True
for state, said in (('absent', 'Зараз летить дрон іншої станції.'), ('failed', 'Windows не дала дозволу. Хаб іншої станції.')):
    item('cameraHubYes').clicked.emit()
    set_hub(state='installing', message='Налаштовую.')
    for _ in range(5): app.processEvents()
    assert chosen == [] and visible('cameraHubAsk') and not item('cameraHubYes').property('enabled'), 'not before it is done'
    set_hub(state=state, message=said)
    for _ in range(5): app.processEvents()
    assert chosen == [] and visible('cameraHubAsk') and item('cameraHubAsk').property('title') == said
item('cameraHubNo').clicked.emit()
for _ in range(5): app.processEvents()
assert not visible('cameraHubAsk') and item('cameraLinkChoice-cloud').property('choosable'), 'a failed try may be repeated'
item('cameraLinkChoice-cloud').clicked.emit()
item('cameraHubYes').clicked.emit()
set_hub(state='installing')
set_hub(state='ready')
for _ in range(5): app.processEvents()
assert not visible('cameraHubAsk') and chosen == ['cloud']
set_hub(state='absent')
del chosen[:], hub_calls[:]
set_hub(kept=False)
item('cameraLinkChoice-cloud').clicked.emit()
def steps(*states):
    for state in states:
        set_hub(state=state)
        for _ in range(5): app.processEvents()
# Nobody else has it: no question, and the camera too goes over only when the setup is done.
assert hub_calls == ['alone'] and chosen == [], chosen
steps('installing')
assert chosen == [] and not visible('cameraHubAsk')
set_hub(message='Windows не дала дозволу.')
steps('failed')
assert chosen == [] and item('cameraHubAsk').property('title') == 'Windows не дала дозволу.' and visible('cameraHubAsk')
item('cameraHubYes').clicked.emit()
steps('installing', 'ready')
assert chosen == ['cloud'] and not visible('cameraHubAsk')
del chosen[:]
# «Скасувати» while Windows asks, or a flight opened meanwhile: the camera stays where it is.
set_hub(state='absent', kept=True)
item('cameraLinkChoice-cloud').clicked.emit()
item('cameraHubYes').clicked.emit()
steps('installing')
item('cameraHubNo').clicked.emit()
steps('ready')
assert chosen == [] and not visible('cameraHubAsk')
# Another network, or «Авто», picked meanwhile is the last word; WireGuard pressed again waits for the end as well.
set_hub(kept=False)
for other in ('cameraLinkChoice-local', 'cameraLinkMode-auto'):
    steps('absent')
    item('cameraLinkChoice-cloud').clicked.emit()
    item(other).clicked.emit()
    steps('ready')
    assert 'cloud' not in chosen, (other, chosen)
    AUTO['on'] = False; objs['connectionsRuntime'].changed.emit()
    del chosen[:]
# … also when it was picked past this window (the home card), here or by «Авто».
# What the station finds by itself meanwhile (the first answer in the LAN) is nobody's choice.
for change, went in ((lambda: PICKS.update(n=PICKS['n'] + 1), []), (lambda: selected.update(c1='static'), ['cloud'])):
    steps('absent')
    item('cameraLinkChoice-cloud').clicked.emit()
    change()
    steps('ready')
    assert chosen == went, chosen
    del chosen[:]
    selected['c1'] = 'local'; objs['connectionsRuntime'].changed.emit()
# «Дозволено» taken off WireGuard while the setup runs is the later word too.
steps('absent')
item('cameraLinkChoice-cloud').clicked.emit()
PREFS['allowed']['cloud'] = False
steps('ready')
assert chosen == [], chosen
PREFS['allowed']['cloud'] = True
# Two cameras asked for it during one setup: both go over, and one that changed its mind stays.
here = dialog.property('deviceId')
for second_stays in (False, True):
    steps('absent')
    item('cameraLinkChoice-cloud').clicked.emit()
    del went_to[:]
    dialog.setProperty('deviceId', 'c2')
    LINKS['cloud'] = {'address': '10.47.1.1', 'state': 'unavailable', 'ok': True}  # this one is in the tunnel's list already
    objs['connectionsRuntime'].changed.emit()
    for _ in range(5): app.processEvents()
    item('cameraLinkChoice-cloud').clicked.emit()
    if second_stays:
        item('cameraLinkChoice-local').clicked.emit()
    dialog.setProperty('deviceId', here)
    LINKS['cloud'] = {'state': 'unconfigured', 'ok': False}
    objs['connectionsRuntime'].changed.emit()
    steps('ready')
    assert sorted(went_to) == [(here, 'cloud'), ('c2', 'local' if second_stays else 'cloud')], went_to
    del chosen[:]
# The question about another station's hub goes with the choice: nothing is said over a hub that works.
set_hub(state='absent', kept=True)
item('cameraLinkChoice-cloud').clicked.emit()
item('cameraHubYes').clicked.emit()
steps('installing')
item('cameraLinkChoice-local').clicked.emit()
set_hub(kept=False)
steps('ready')
assert chosen == ['local'] and not visible('cameraHubAsk')
del chosen[:]
steps('absent')
item('cameraLinkChoice-cloud').clicked.emit()
item('cameraLinkChoice-local').clicked.emit()
LINKS['cloud'] = {'address': '10.47.1.0', 'state': 'unavailable', 'ok': True}
objs['connectionsRuntime'].changed.emit()
for _ in range(5): app.processEvents()
item('cameraLinkChoice-cloud').clicked.emit()
assert chosen == ['local'], ('the setup still runs', chosen)
steps('ready')
assert chosen == ['local', 'cloud']
del chosen[:]
LINKS['cloud'] = {'state': 'unconfigured', 'ok': False}
set_hub(state='absent', kept=True)
objs['connectionsRuntime'].changed.emit()
for _ in range(5): app.processEvents()
Account = make('Account', {'inFlight': bool})
flight = Account(inFlight=True)
engine.rootContext().setContextProperty('account', flight)
set_hub(state='absent')
item('cameraLinkChoice-cloud').clicked.emit()
item('cameraHubYes').clicked.emit()
steps('installing', 'ready')
assert chosen == [] and not visible('cameraHubAsk')
flight._v['inFlight'] = False
set_hub(kept=False)
LINKS['cloud'] = was_cloud
set_hub(state='ready', canInstall=False, message='')
objs['connectionsRuntime'].changed.emit()
for _ in range(5): app.processEvents()
# Fewer buttons (owner 2026-12-10): the station does these by itself; the home card keeps «Оновити».
for gone in ('cameraFirmware', 'cameraCheck', 'cameraPrepareAgain', 'fcUartAudit', 'fcLinkManualToggle',
             'fcLinkManualBox', 'cameraSettingsSave', 'cameraMaintenance'):
    assert not dialog.findChildren(QObject, gone), gone
assert not any(t in ('Зберегти', 'Перевірити камеру', 'Задати порт вручну…') for t in texts), texts
assert visible('cameraArchive') and visible('cameraReboot') and visible('cameraNameField')
assert not visible('cameraRebootHeld') and item('cameraReboot').property('enabled')
item('cameraReboot').clicked.emit(); app.processEvents()
assert visible('cameraRebootRow') and item('cameraRebootYes').property('enabled')
HELD[0] = 'Дроном керує інша станція'; objs['cameraAgent']._v['report'] = {'x': 1}; objs['cameraAgent'].changed.emit(); app.processEvents()
assert visible('cameraRebootHeld') and item('cameraRebootHeld').property('text') == HELD[0]
assert not item('cameraReboot').property('enabled')
assert not item('cameraRebootYes').property('enabled'), 'another one took off while it asked'
dialog.setProperty('confirmReboot', False)
HELD[0] = ''; objs['cameraAgent']._v['report'] = {}; objs['cameraAgent'].changed.emit(); app.processEvents()
assert not visible('cameraRebootHeld') and item('cameraReboot').property('enabled')
assert item('cameraArchive').property('text') == 'Прибрати пристрій' and item('cameraArchive').property('danger')
assert not item('cameraNameField').property('activeFocus'), 'no focus in the name field on open (owner 2026-12-20)'
assert item('cameraSettingsHeader').property('subtitle') == '', 'the name is not repeated in the title'
assert item('cameraFcTech').property('text') == 'ttyS3 · 115200 · через агента камери' if dialog.findChildren(QObject, 'cameraFcTech') else True
item('cameraArchive').clicked.emit()
for _ in range(5): app.processEvents()
assert visible('cameraArchiveRow') and dialog.property('visible'), 'asks first'
item('cameraArchiveNo').clicked.emit()
for _ in range(5): app.processEvents()
assert not visible('cameraArchiveRow') and dialog.property('visible')
# «Повернути стандартну прошивку» (owner 2026-12-21): asked first, says what goes and that the licence stays.
assert visible('cameraRestoreStock') and not visible('cameraRestoreStockAsk')
item('cameraRestoreStock').clicked.emit()
for _ in range(5): app.processEvents()
assert visible('cameraRestoreStockAsk') and not visible('cameraRestoreStock') and stock_calls == []
what = item('cameraRestoreStockWhat').property('text')
assert 'Захист Uhiles буде знято' in what and 'Ліцензія лишається' in what and 'безкоштовно' in what, what
assert 'хмарі' not in what, 'the cloud does not know this camera: nothing is promised'
stock_shot = os.environ.get('UH_STOCK_SHOT')
if stock_shot:
    flick = item('cameraSettingsScroll')
    for _ in range(10): app.processEvents()
    flick.setProperty('contentY', max(0, flick.property('contentHeight') - flick.property('height')))
    for _ in range(40): app.processEvents()
    win.grabWindow().save(stock_shot)
    item('cameraSettingsScroll').setProperty('contentY', 0)
# The question comes into view whole, and nothing else can be asked beside it (audit 2.1.52).
from PySide6.QtTest import QTest
def in_view(name):
    from PySide6.QtCore import QPointF
    flick, it = item('cameraSettingsScroll'), item(name)
    top = flick.mapToScene(QPointF(0, 0)).y(); y = it.mapToScene(QPointF(0, 0)).y()
    return top - 1 <= y and y + it.height() <= top + flick.height() + 1
for _ in range(40):  # a slow CI computer
    QTest.qWait(50)
    if in_view('cameraRestoreStockYes') and in_view('cameraRestoreStockNo'): break
assert in_view('cameraRestoreStockYes') and in_view('cameraRestoreStockNo')
assert not visible('cameraReboot')
item('cameraRestoreStockNo').clicked.emit()
for _ in range(5): app.processEvents()
assert not visible('cameraRestoreStockAsk') and stock_calls == []
CLOUD_NOTE['text'] = 'У хмарі камера вийде з групи.'
item('cameraRestoreStock').clicked.emit()
for _ in range(5): app.processEvents()
assert item('cameraRestoreStockWhat').property('text').endswith(' У хмарі камера вийде з групи.')
item('cameraRestoreStockYes').clicked.emit()
for _ in range(5): app.processEvents()
assert stock_calls == ['c1'] and not visible('cameraRestoreStockAsk')
REFLASH.update(state='done', stock=True, text='Камеру повернуто на стандартну прошивку OpenIPC 2.6.12.05')
objs['cameraReflash'].changed.emit()
for _ in range(5): app.processEvents()
assert item('cameraRestoreStockState').property('text').startswith('Камеру повернуто'), 'what came of it, here'
REFLASH.clear(); objs['cameraReflash'].changed.emit()
for _ in range(5): app.processEvents()
assert not visible('cameraRestoreStockState')
assert not any('Станція сама перевіряє' in t or t == 'Обслуговування' for t in shown), shown
# «Мережі камери» (owner 2026-12-16): rows in «Авто»'s order, ↑↓, each unfolds, «Дозволено».
def row_order():
    rows = [o for o in walk(item('cameraOursLinks'), []) if str(o.objectName()).startswith('cameraLinkChoice-')]
    rows.sort(key=lambda o: o.mapToScene(QPointF(0, 0)).y())
    return [str(o.objectName()).split('-')[1] for o in rows]
from PySide6.QtCore import QPointF
assert row_order() == ['local', 'starlink', 'cloud', 'static'], row_order()
# «Вручну» (the default here): no numbers and no arrows; «Авто»: the order with ↑↓, a click does not choose.
assert not item('cameraLinkNumber-local').property('visible')
assert not item('cameraLinkMove-starlink-down').parentItem().property('visible')
item('cameraLinkMode-auto').clicked.emit()
for _ in range(5): app.processEvents()
assert AUTO['on'] and item('cameraLinkNumber-local').property('visible') and item('cameraLinkMove-starlink-down').parentItem().property('visible')
item('cameraLinkChoice-cloud').clicked.emit()
for _ in range(5): app.processEvents()
assert chosen == [] and not visible('cameraBrokenAsk'), 'in «Авто» a click only unfolds'
item('cameraLinkChoice-cloud').clicked.emit()
item('cameraLinkMove-starlink-down').clicked.emit()
for _ in range(5): app.processEvents()
assert ('move', 'starlink', 1) in pref_calls and row_order() == ['local', 'cloud', 'starlink', 'static'], row_order()
assert item('cameraLinkMove-local-up').property('opacity') < 1, 'the first row has no ↑'
def move_enabled(name):
    return item('cameraLinkMove-' + name).property('enabled')
assert not move_enabled('local-up') and not move_enabled('static-down'), 'greyed at the edges'
assert move_enabled('local-down') and move_enabled('static-up') and move_enabled('cloud-up') and move_enabled('cloud-down')
assert item('cameraLinkMove-local-up').property('width') >= 32 and item('cameraLinkMove-local-up').property('height') >= 32
assert item('cameraLinkNumber-cloud').property('text') == '2.'
# A real click on an arrow (a greyed one too) never chooses the network under it.
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
for _ in range(10): app.processEvents()
win.grabWindow()
moves = len([c for c in pref_calls if c[0] == 'move'])
for name in ('cloud-down', 'local-up'):
    button = item('cameraLinkMove-' + name)
    at = button.mapToScene(QPointF(button.width() / 2, button.height() / 2))
    QTest.mouseClick(win, Qt.LeftButton, Qt.NoModifier, QPoint(round(at.x()), round(at.y())))
    for _ in range(5): app.processEvents()
assert len([c for c in pref_calls if c[0] == 'move']) == moves + 1 and row_order() == ['local', 'starlink', 'cloud', 'static'], (row_order(), pref_calls)
assert chosen == [] and not visible('cameraAllowAsk'), chosen
# A real click on «›» only unfolds the row (2.1.30 tests: it chose WireGuard too).
for opened in (True, False):
    chevron = item('cameraLinkOpen-cloud')
    at = chevron.mapToScene(QPointF(chevron.width() / 2, chevron.height() / 2))
    QTest.mouseClick(win, Qt.LeftButton, Qt.NoModifier, QPoint(round(at.x()), round(at.y())))
    for _ in range(5): app.processEvents()
    assert item('cameraLinkDetails-cloud').property('visible') is opened and chosen == [], chosen
item('cameraLinkMove-starlink-down').clicked.emit()
for _ in range(5): app.processEvents()
for kind in ('local', 'starlink', 'static', 'cloud'):
    assert not item('cameraLinkDetails-' + kind).property('visible')
    item('cameraLinkOpen-' + kind).clicked.emit()
for _ in range(5): app.processEvents()
for kind in ('local', 'starlink', 'static', 'cloud'):
    assert item('cameraLinkDetails-' + kind).property('visible'), kind
def inside(kind, name):
    found = [o for o in walk(item('cameraLinkDetails-' + kind), []) if o.objectName() == name]
    assert found, (kind, name)
    return found[0]
assert inside('local', 'cameraLocalSubnet').property('text') == 'так'
assert item('cameraLinkWhy-starlink').property('text') == 'У провайдера ПК немає IPv6: цим шляхом відео не піде.'
assert inside('cloud', 'cameraWgHandshake').property('text') == 'ще не було'
assert inside('cloud', 'cameraWgRelayOff').property('visible'), 'relay off without the TURN key: said'
assert not inside('local', 'cameraWgRelayOff').property('visible')
assert inside('static', 'cameraStaticRouterHelp').property('visible') and inside('static', 'cameraStaticRouter').property('visible')
assert not inside('cloud', 'cameraStaticRouter').property('visible'), 'only on «Адреса станції»'
inside('starlink', 'cameraIpv6Check').clicked.emit(); inside('static', 'cameraStaticOutsideCheck').clicked.emit()
inside('cloud', 'cameraWgReconnect').clicked.emit()
assert ('recheck', 'starlink') in pref_calls and ('outside', 'c1') in pref_calls and ('reconnect',) in pref_calls
assert not [n for n in ('cameraLocalFind', 'cameraLanSearch') if dialog.findChildren(QObject, n)], 'no «find again» (D6)'
assert not dialog.findChildren(QObject, 'cameraTracker'), 'no tracker line in ⚙ (owner 2026-12-16: «прибери це»)'
assert visible('cameraDiagnostics') and item('cameraClockOffset').property('text') == 'відставав від ПК на 37 с · виправлено'
shot = os.environ.get('UH_SHOT')
if shot:
    for _ in range(40): app.processEvents()
    win.grabWindow().save(shot)
item('cameraLinkAllowed-cloud').toggle(); item('cameraLinkAllowed-cloud').toggled.emit()
for _ in range(5): app.processEvents()
assert ('allow', 'cloud', False) in pref_calls
assert item('cameraLink-cloud').property('text') == 'WireGuard — вимкнено (не дозволено)'
item('cameraLinkMode-manual').clicked.emit()
for _ in range(5): app.processEvents()
assert not AUTO['on'] and not visible('cameraAllowAsk')
item('cameraLinkChoice-cloud').clicked.emit()
for _ in range(5): app.processEvents()
assert chosen == [] and visible('cameraAllowAsk'), 'a kind that is not allowed: asked once, not taken'
item('cameraAllowYes').clicked.emit()
for _ in range(5): app.processEvents()
assert ('allow', 'cloud', True) in pref_calls and chosen == ['cloud'] and not visible('cameraAllowAsk')
chosen.clear()
# «Чіткість відео» is always on (owner 2026-12-12, «А») and «Шторка» goes by the remote only: neither is in the ⚙.
for gone in ('videoSharpen', 'videoSharpenHint', 'videoSharpenNote', 'cameraNightRow', 'nightDay', 'nightNight', 'nightMessage'):
    assert not dialog.findChildren(QObject, gone) and not [o for o in walk(dialog.property('contentItem'), []) if o.objectName() == gone], gone
assert not any('Чіткість' in t or 'Шторка' in t for t in texts), texts
# «Прибрати пристрій» is apart from the restart (owner 2026-12-20).
assert item('cameraArchive').property('parent') != item('cameraReboot').property('parent')
# The title and ✕ stand still while the rest scrolls (owner 2.1.14).
win.resize(600, 300)
for _ in range(10): app.processEvents()
flick = item('cameraSettingsScroll')
flick.setProperty('contentY', flick.property('contentHeight') - flick.property('height'))
for _ in range(5): app.processEvents()
assert flick.property('contentY') > 50, flick.property('contentY')
head = item('cameraSettingsHeader')
from PySide6.QtCore import QPointF
top = head.mapToScene(QPointF(0, 0)).y()
assert 0 <= top < 80, ('the header stays at the top of the window', top)
# The name is kept when the window closes: no «Зберегти».
item('cameraNameField').setProperty('text', 'Розвідник')
dialog.close()
for _ in range(5): app.processEvents()
assert renamed == [('c1', 'Розвідник')], renamed
assert watched == ['c1', ''], 'closed: the agent no longer follows this window'
assert chosen == [], 'nothing switched by itself'

print('ok')
"""


def _run(kind, extra_env=None):
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", PYTHONUTF8="1", QT_QUICK_BACKEND="software")
    env.update(extra_env or {})
    result = subprocess.run(
        [sys.executable, "-", kind],
        cwd=Path(__file__).resolve().parent,
        env=env,
        capture_output=True,
        input=SCRIPT,  # longer than a command line of Windows may be
        encoding="utf-8",
        timeout=60,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "ok" in result.stdout


def test_uhiles_camera_settings_are_shown_not_typed():
    _run("ours")


def test_silent_agent_is_said_once_with_a_restart():
    _run("ours-silent")


def test_update_button_only_for_older_firmware():
    _run("ours-update")


def test_restore_stock_screenshot(tmp_path):
    """One screenshot of the ⚙ with «Повернути стандартну прошивку» asked (UH_STOCK_SHOT_KEEP keeps it)."""
    shot = os.environ.get("UH_STOCK_SHOT_KEEP") or str(tmp_path / "stock.png")
    _run("ours", {"UH_STOCK_SHOT": shot, "UH_HEIGHT": "1100"})
    assert Path(shot).stat().st_size > 1000
