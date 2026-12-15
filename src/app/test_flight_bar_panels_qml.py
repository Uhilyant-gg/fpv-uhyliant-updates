"""Flight bar: one link block, one flight-controller block, the rest in the menu; hardware and Starlink panels."""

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

app = QGuiApplication(sys.argv)
from PySide6.QtQuickControls2 import QQuickStyle
QQuickStyle.setStyle('Basic')  # the station's style (main.py)

class Obj(QObject):
    changed = Signal()
    def __init__(self, **values):
        super().__init__()
        self._v = values

def make(cls_name, fields, slots=None):
    attrs = {'changed': Signal()}
    for name, kind in fields.items():
        attrs[name] = Property(kind, (lambda n: lambda self: self._v[n])(name), notify=attrs['changed'])
    for name, (args, result, fn) in (slots or {}).items():
        fn.__name__ = name  # the slot is registered under the function's name
        attrs[name] = Slot(*args, result=result)(fn)
    attrs['__init__'] = lambda self, **v: (QObject.__init__(self), setattr(self, '_v', v))[0]
    return type(cls_name, (QObject,), attrs)

Devices = make('Devices', {'activeId': str, 'activeName': str})
refreshed = []
ipv6_asked = []
Connections = make('Connections', {'selected': 'QVariantMap', 'statuses': 'QVariantMap', 'cameraFacts': 'QVariantMap',
                                   'types': 'QVariantList', 'ipv6': 'QVariantMap'},
                   {'addressFor': ((str, str), str, lambda self, d, k: '2001:db8::10'),
                    'checkIpv6': ((str,), None, lambda self, d: ipv6_asked.append(d)),
                    'refresh': ((), None, lambda self: refreshed.append(1))})
Link = make('Link', {'history': 'QVariantList', 'fps': int, 'lost': bool, 'lostSeconds': int, 'frameSize': str})
Dvr = make('Dvr', {'recording': bool, 'canStart': bool, 'elapsedText': str, 'freeSpaceText': str, 'lowSpace': bool},
           {'toggle': ((), None, lambda self: None)})
Ctl = make('Ctl', {'health': str, 'summary': str, 'absent': bool})
Audio = make('Audio', {'state': str, 'text': str, 'available': bool, 'playing': bool, 'muted': bool, 'volume': int,
                       'level': float}, {'toggleMute': ((), None, lambda self: None)})
watching = []
Actions = make('Actions', {'via': str, 'channels': 'QVariantList', 'actions': 'QVariantList'},
               {'setWatching': ((bool,), None, lambda self, v: watching.append(v))})
Broadcast = make('Broadcast', {'streaming': bool, 'active': bool, 'canStart': bool, 'elapsedText': str, 'status': str,
                               'statusLevel': str, 'destinationSet': bool, 'destinationMasked': str, 'contentLabel': str, 'bitrateText': str},
                 {'toggle': ((), None, lambda self: broadcast_toggles.append(1))})
broadcast_toggles = []
SkyControl = make('SkyControl', {'targets': 'QVariantList', 'actions': 'QVariantList', 'target': str},
                  {'question': ((str, 'QVariant'), 'QVariantMap', lambda self, k, v: {}), 'run': ((str, 'QVariant'), None, lambda self, k, v: None),
                   'setTarget': ((str,), None, lambda self, t: None)})
Dish = make('Dish', {'control': QObject, 'available': bool, 'status': 'QVariantMap', 'reason': str, 'lastOutageCause': str, 'safety': 'QVariantMap',
                    'position': 'QVariantMap', 'skyMap': 'QVariantMap', 'skyReset': 'QVariantMap', 'quality': 'QVariantMap', 'events': 'QVariantList'},
            {'poll': ((), None, lambda self: polled.append(1)), 'refreshSkyMap': ((), None, lambda self: polled.append('sky'))})
polled = []
_dishes = []
_dish_init = Dish.__init__
Dish.__init__ = lambda self, **v: (_dish_init(self, **v), _dishes.append(self))[0]
NOW0 = {'size': '1280x720', 'fps': 30, 'bitrateKbps': 2048, 'codec': 'h265', 'known': True}
VP = make('VP', {'busy': bool, 'label': str},
          {'stepBitrateFor': ((int, int), bool, lambda self, c, d: steps.append((c, d)) or True),
           'autoFor': ((int,), bool, lambda self, c: False),
           'shortLabelFor': ((int,), str, lambda self, c: 'Середній' if c == 0 else ''),
           'notAppliedFor': ((int,), str, lambda self, c: ''),
           'presetsFor': ((int,), 'QVariantList', lambda self, c: [{'key': '6', 'name': 'Середній', 'active': True, 'size': '1280x720', 'fps': 30, 'bitrateKbps': 2048}]),
           'nowFor': ((int,), 'QVariantMap', lambda self, c: dict(NOW0) if c == 0 else {}),
           'wantFor': ((int,), 'QVariantMap', lambda self, c: {'name': 'Середній', 'size': '1920x1080', 'fps': 30, 'bitrateKbps': 2048} if c == 0 else {}),
           'autoLimitsFor': ((int,), 'QVariantMap', lambda self, c: {'maxKbps': 6144, 'minKbps': 512, 'maxFps': 60, 'minFps': 15, 'maxDelayMs': 150, 'reaction': 'normal'}),
           'chooseFor': ((int, str), bool, lambda self, c, k: chosen.append((c, k)) or True)})
chosen = []
Windows = make('Windows', {'windows': 'QVariantList', 'sources': 'QVariantList'})
Group = make('Group', {'serverPingMs': int}, {'measurePing': ((), None, lambda self: pings.append(1))})
pings = []
steps = []
Metrics = make('Metrics', {'sent': 'QVariantMap'})
Doctor = make('Doctor', {'details': 'QVariantMap', 'text': str, 'level': str, 'delaySplit': 'QVariantMap', 'advice': 'QVariantList'})
Features = make('Features', {'features': 'QVariantMap', 'usbText': str, 'healthText': str,
                             'softwareText': str, 'softwareUpdate': bool})
FcLink = make('FcLink', {'text': str, 'streaming': bool, 'manual': 'QVariantMap', 'bauds': 'QVariantList', 'ports': 'QVariantList', 'auditBusy': bool, 'uartAuditText': str},
               {'search': ((), None, lambda self: None), 'setManual': ((str, int, str), None, lambda self, p, b, pr: manual_set.append((p, b, pr)))})
manual_set = []
SetupScreen = make('SetupScreen', {'active': bool})
Guard = make('Guard', {'report': 'QVariantList', 'reportText': str, 'message': str, 'busy': bool}, {'check': ((), None, lambda self: None), 'reboot': ((), None, lambda self: None)})
Fec = make('Fec', {'status': 'QVariantMap'})
Station = make('Station', {'osdEnabled': bool}, {'setOSDEnabled': ((bool,), None, lambda self, v: None)})
ArmBlockFake = make('ArmBlockFake', {'reason': str})
Preflight = make('Preflight', {'problems': 'QVariantList', 'running': bool},
                 {'problemsFor': ((str,), 'QVariantList', lambda self, g: [p for p in self._v['problems'] if p['group'] == g])})

types = [{'key': 'local', 'label': 'Локальна мережа'}, {'key': 'starlink', 'label': 'Starlink IPv6'}]
statuses = {'c1': {'local': {'state': 'available', 'latencyMs': 3, 'label': '3 мс'},
                   'starlink': {'state': 'available', 'latencyMs': 58, 'label': '58 мс'}}}
engine = QQmlEngine()
ctx = engine.rootContext()
props = dict(
    cameraAudio=Audio(state='playing', text='звук грає', available=True, playing=True, muted=False, volume=80,
                      level=-12.0),
    devicesModel=Devices(activeId='c1', activeName='Квадрик'),
    connectionsRuntime=Connections(selected={'c1': 'local'}, statuses=statuses,
                                   cameraFacts={'c1': {'summary': 'OpenIPC fpv', 'firmware': 'OpenIPC', 'variant': 'fpv', 'version': '2.6.11.25', 'starlinkFromCamera': True, 'video': {'codec': 'h265', 'size': '1920x1080', 'fps': 60, 'bitrateKbps': 4096, 'gopS': 1}}},
                                   types=types,
                                   ipv6={'c1': {'state': 'attention', 'text': 'є на ПК і на камері · прямий шлях закритий (роутер або оператор)',
                                                 'pc': '2a0d:3341:aa::1', 'internet': True, 'camera': '2a0d:3341:bb::ee0d',
                                                 'cameraKnown': True, 'direct': False}}),
    linkMonitor=Link(history=[30, 30, 0, 12, 30], fps=30, lost=False, lostSeconds=0, frameSize='1280×720'),
    dvrRuntime=Dvr(recording=False, canStart=True, elapsedText='', freeSpaceText='вільно 3,1 ГБ', lowSpace=False),
    broadcastRuntime=Broadcast(streaming=False, active=False, canStart=False, elapsedText='', status='', statusLevel='',
                               destinationSet=False, destinationMasked='', contentLabel='чисте відео камери', bitrateText='2,5 Мбіт/с'),
    controllerRuntime=Ctl(health='ready', summary='Пульт готовий', absent=False),
    controllerActions=Actions(via='script', channels=[1500] * 16,
                              actions=[{'name': 'Запис', 'assigned': True, 'channel': 7},
                                       {'name': 'Зум основного відео', 'assigned': False, 'channel': -1}]),
    station=Station(osdEnabled=True),
    preflightCheck=Preflight(problems=[], running=False),
    armBlock=ArmBlockFake(reason=''),
    videoFec=Fec(status={'state': 'ready', 'text': 'Авто · запас 12 % бітрейту · відновлено 37 пак.'}),
    setupScreen=SetupScreen(active=False),
    videoPresets=VP(busy=False, label='6'),
    extraWindows=Windows(windows=[{'open': True, 'kind': 'video', 'streamId': 'thermal', 'number': 2, 'name': 'Тепловізор', 'fps': 25},
                                  {'open': False, 'kind': 'video', 'streamId': '', 'number': 0, 'name': ''}],
                         sources=[{'id': 'thermal', 'channel': -1}]),
    groupServer=Group(serverPingMs=41),
    starlinkDish=Dish(control=SkyControl(targets=[{'side': 'drone'}], target='drone', actions=[{'key': 'skyMap', 'kind': 'button', 'title': 'Скинути мапу неба', 'button': 'Скинути', 'hint': 'Антена збере мапу заново', 'state': '', 'busy': False, 'locked': False, 'danger': False, 'result': '', 'reason': ''}]), available=True, status={'stateText': 'на зв’язку', 'latencyMs': 42, 'dropPct': 0.5, 'obstructedPct': 3.1, 'currentlyObstructed': False, 'downMbps': 85.3, 'upMbps': 12.4, 'alerts': ['антена перегріта, швидкість знижена'], 'alertsShort': ['гаряча, повільно']}, reason='', lastOutageCause='перешкода в небі (дерева, будівлі, корпус дрона)', safety={'blocked': False, 'text': '', 'progress': 0}, quality={}, events=[],
                     position={}, skyMap={'rows': 2, 'cols': 2, 'snr': [1.0, 0.1, -1.0, 0.8]}, skyReset={}),
    cameraFeatures=Features(features={'usb': {'device': 'P2 Pro', 'enabled': True}, 'health': {'videoService': True, 'tempC': 61}}, healthText='відеосервіс працює · чип 61 °C · процесор 40 %', usbText='P2 Pro: камера кодує, потік на бічній панелі',
                            softwareText='', softwareUpdate=False),
    fcLink=FcLink(text='дані надходять · MAVLink · порт ttyS2 · 57600 · ArduPilot', streaming=True, manual={}, bauds=[115200, 57600], ports=['/dev/ttyS2'], auditBusy=False, uartAuditText=''),
    cameraGuard=Guard(report=[{'name': 'Відео-сервіс', 'ok': True, 'text': 'працює'}, {'name': 'Пам’ять камери', 'ok': False, 'text': 'помилок: 3'}],
                      reportText='⚠ Пам’ять камери: помилок: 3', message='Перевірено о 12:00', busy=False),
    cameraMetrics=Metrics(sent={'0': 4000}),
    linkDoctor=Doctor(details={'internet': False, 'hasStream': True, 'lossPct': 2.5, 'jitterMs': 4.2, 'kbps': 3200, 'codec': 'H.265', 'keyframeS': 1.0}, text='', level='ok',
                      delaySplit={'channel': 29, 'pc': 100, 'total': 129, 'measured': False, 'words': 'Більша частина — цей ПК.'},
                      advice=['Втрачається 2,5% пакетів по дорозі від дрона → знизьте пресет (менший бітрейт) або увімкніть «Авто».']),
)
Watch = make('Watch', {'graph': 'QVariantMap', 'longGraph': 'QVariantMap', 'worsening': bool, 'trendText': str})
import math as _m
_long_delay = [None if 120 <= i < 130 else round(90 + 40 * _m.sin(i / 17) + (180 if 200 <= i < 215 else 0)) for i in range(300)]
props['linkWatch'] = Watch(longGraph={'delay': _long_delay, 'lost': [120 <= i < 130 for i in range(300)], 'at': ['12:00:00'] * 300, 'bands': [150.0, 300.0]},
                           graph={'lost': [False, False, True, False], 'at': ['12:00:01', '12:00:02', '12:00:03', '12:00:04'],
                                  'loss': {'values': [0.0, 4.0, None, 12.0], 'levels': ['ok', 'warn', '', 'bad']},
                                  'delay': {'values': [90.0, 200.0, None, 400.0], 'levels': ['ok', 'warn', '', 'bad'],
                                            'bands': [150.0, 300.0], 'normal': 145.0, 'spike': True},
                                  # The bar shows the network's ping alone (owner 2026-12-11), never the screen estimate.
                                  'ping': {'values': [90.0, 200.0, None, 400.0], 'levels': ['ok', 'warn', '', 'bad'],
                                           'bands': [100.0, 200.0], 'normal': 145.0, 'spike': True}},
                           worsening=False, trendText='')
for name, obj in props.items():
    ctx.setContextProperty(name, obj)

keep = []
def load(name, **init):
    component = QQmlComponent(engine, QUrl.fromLocalFile(str(Path(name).resolve())))
    item = component.createWithInitialProperties(init) if init else component.create()
    assert item is not None, [e.toString() for e in component.errors()]
    QQmlEngine.setObjectOwnership(item, QQmlEngine.CppOwnership)
    keep.append((component, item))
    return item

def child(item, name):
    found = item.findChild(QObject, name)
    if found is None:
        # Rows made by a Repeater are in the item tree only: the flight bar's stream rows.
        from PySide6.QtQuick import QQuickItem
        col = item.findChild(QQuickItem, 'flightBarStreams')
        rows = col.childItems() if col is not None else []
        keep.append(rows)  # PySide would let go of the rows' wrappers otherwise
        for row in rows:
            found = row if row.objectName() == name else row.findChild(QObject, name)
            if found is not None:
                break
    if found is None:
        # Chips made by a Repeater inside a Flow are in the item tree only.
        stack = [item]
        while stack and found is None:
            it = stack.pop()
            if it.objectName() == name:
                found = it
            stack.extend(it.childItems())
        keep.append(found)
    assert found is not None, name
    return found

bar = load('FlightBar.qml', linkKind='starlink', linkKindLabel='Starlink IPv6', linkStatus=statuses['c1']['starlink'],
           linkHistory=[30, 0, 30], linkFps=30, video={'state': 'playing'},
           telemetry={'connected': True, 'batteryVoltage': 16.42, 'freshness': {}})
bar.setProperty('width', 1366)
app.processEvents()
link = child(bar, 'flightBarLink')
# Owner (2026-12-10): no strips under «Зв’язок»; right of the preset a line of the delay's minute + the delay right now.
assert bar.findChild(QObject, 'flightBarLinkStrips') is None
pulse = child(bar, 'flightBarLatency')
assert pulse.property('visible') and pulse.property('lineShown') and pulse.property('count') == 4
now = child(pulse, 'latencyPulseNow')
# Owner (2026-12-11, «збільш його розмір»): the line ≈2× wider and the bar's full height, the number large and bold.
_line = child(pulse, 'latencyPulseLine')
assert _line.property('width') >= 170, _line.property('width')
assert pulse.property('height') >= bar.property('height') - 10 and _line.property('height') == pulse.property('height'), (pulse.property('height'), bar.property('height'))
_label = now.findChildren(QObject)[0]
assert _label.property('font').pixelSize() >= 20 and _label.property('font').bold(), _label.property('font')
assert now.property('height') <= pulse.property('height'), 'the number stays inside the bar'
# A narrow bar: the number only, a little smaller; the bar stays one line.
bar.setProperty('width', 1000); app.processEvents()
assert not pulse.property('lineShown') and not _line.property('visible') and _label.property('font').pixelSize() < 20
assert pulse.property('width') == now.property('width'), 'no room taken by the hidden line'
bar.setProperty('width', 1366); app.processEvents()
assert _line.property('visible') and _label.property('font').pixelSize() >= 20
assert now.property('text') == '400 мс' and now.property('level') == 'bad' and pulse.property('spike'), now.property('text')
from PySide6.QtCore import QMetaObject, Q_RETURN_ARG, Q_ARG
_desc = QMetaObject.invokeMethod(pulse, 'describe', Q_RETURN_ARG('QVariant'), Q_ARG('QVariant', 2))
assert '12:00:03' in _desc and 'обрив' in _desc, _desc
_desc = QMetaObject.invokeMethod(pulse, 'describe', Q_RETURN_ARG('QVariant'), Q_ARG('QVariant', 3))
assert 'втрати 12 %' in _desc and 'пінг 400 мс' in _desc, _desc
# All three sit in the bar's one row: their x is in the same frame.
from PySide6.QtQuick import QQuickItem
_streams = bar.findChild(QQuickItem, 'flightBarStreams')  # as an item first: PySide keeps the first wrapper's type
assert _streams.property('x') + _streams.property('width') <= pulse.property('x') < link.property('x'), 'right of the preset, before «Зв’язок»'
# A jump above the minute's normal is lit even while still green; an outage right now says so.
_g = props['linkWatch']._v['graph']
props['linkWatch']._v['graph'] = dict(_g, lost=[False] * 4, delay=dict(_g['delay'], values=[999.0] * 4), ping=dict(_g['ping'], values=[50.0, 50.0, 50.0, 110.0], levels=['ok'] * 4, spike=True))
props['linkWatch'].changed.emit(); app.processEvents()
assert now.property('level') == 'warn' and now.property('text') == '110 мс'
props['linkWatch']._v['graph'] = dict(_g, lost=[False, False, False, True], ping=dict(_g['ping'], values=[50.0, 50.0, 50.0, None], spike=False))
props['linkWatch'].changed.emit(); app.processEvents()
assert now.property('text') == 'обрив' and now.property('level') == 'bad'
props['linkWatch']._v['graph'] = _g
props['linkWatch'].changed.emit(); app.processEvents()
# The bar's «Зв’язок» is the worst of the panel's link lines (owner, 2026-12-05): the dish's alert is amber there.
# (the dish is on the way only over the internet: not for a local connection)
props['connectionsRuntime']._v['selected'] = {'c1': 'starlink'}
_doc = props['linkDoctor']._v['details']
props['linkDoctor']._v['details'] = dict(_doc, internet=True)
props['connectionsRuntime'].changed.emit(); props['linkDoctor'].changed.emit(); app.processEvents()
# The bar says only the facts (owner 2026-12-09: «скороти опис»); the whole alert is in the panel's chain.
assert link.property('level') == 'attention' and link.property('value') == 'Starlink: гаряча, повільно', link.property('value')
_alerts = props['starlinkDish']._v['status']
props['starlinkDish']._v['status'] = dict(_alerts, alerts=[])
props['starlinkDish'].changed.emit(); app.processEvents()
assert link.property('caption') == 'Зв’язок · Starlink IPv6' and link.property('value') == 'дрон 58 мс · сервер 41 мс', link.property('value')
assert link.property('level') == 'ready'
props['starlinkDish']._v['status'] = _alerts
props['starlinkDish'].changed.emit(); app.processEvents()
props['connectionsRuntime']._v['selected'] = {'c1': 'local'}
props['linkDoctor']._v['details'] = _doc
props['connectionsRuntime'].changed.emit(); props['linkDoctor'].changed.emit(); app.processEvents()
assert pings, 'the group server delay is measured'
assert bar.findChild(QObject, 'flightBarFc') is None, 'the battery lives in the OSD'
# One row per stream: the main one and the thermal window.
rows = bar.property('streamRows').toVariant()
assert [r['number'] for r in rows] == [1, 2] and rows[1]['fps'] == 25 and rows[1]['channel'] == -1, rows
from PySide6.QtCore import QMetaObject
# Owner (2026-12-07): the row is only «Кодек · кадри · бітрейт · затримка»; − / + are keys (Main.qml), not buttons.
for gone in ('flightBarBitrateDown1', 'flightBarBitrateUp1', 'flightBarLock1', 'flightBarStreamSize1'):
    assert bar.findChild(QObject, gone) is None, gone
# Owner (2026-12-10): only preset · frames · Mbit/s on the row, readable; the codec and the delay are in the hint.
cells = [child(bar, n + '1').property('text') for n in ('flightBarStreamFps', 'flightBarStreamKbps')]
assert cells[0] == '30 к/с' and cells[1].endswith('Мбіт/с'), cells
for gone in ('flightBarStreamCodec1', 'flightBarStreamDelay1'):
    assert bar.findChild(QObject, gone) is None, gone
assert child(bar, 'flightBarStreamFps1').property('font').pixelSize() >= 13, 'readable'
from PySide6.QtGui import QColor
assert QColor(child(bar, 'flightBarStreamFps1').property('color')) == QColor(child(bar, 'flightBarStreamPreset1').property('color')), 'no colour while all is well'
def codec_hint():
    return child(bar, 'flightBarStreamHint1').property('text')
# Owner (2026-12-08): the preset's name first on a camera's row.
assert child(bar, 'flightBarStreamPreset1').property('text') == 'Середній'
assert child(bar, 'flightBarStreamPreset1').property('visible')
assert child(bar, 'flightBarStreamBadge1').property('visible'), 'two streams: numbered'
assert not child(bar, 'flightBarTcp1').property('visible'), 'TCP only when the video really goes over TCP'
hint1 = child(bar, 'flightBarStreamHint1').property('text')
assert 'пресет «Середній»' in hint1 and 'розмір 1280×720' in hint1 and 'не зашифровано' in hint1, hint1
assert 'кодек H.265' in hint1 and 'пінг до дрона ' in hint1, hint1
# The presets menu marks only the preset in use, from the station's state (not from clicks).
menu = child(bar, 'flightBarPresetMenu')
menu.setProperty('channel', 0)
QMetaObject.invokeMethod(menu, 'refresh')
items = menu.property('items')
items = items.toVariant() if hasattr(items, 'toVariant') else items
assert [i['key'] for i in items if i['active']] == ['6'] and not menu.property('auto'), items
assert child(bar, 'flightBarPresetAuto').property('text') == '     1 · Авто  —  0,5…6 Мбіт/с · 15…60 к/с · пінг до 150 мс', 'the key that picks it: 1, with its limits'
assert 'кодек H.265' in codec_hint()
assert 'жовте камера тримає інакше' in child(bar, 'flightBarStreamHint1').property('text'), 'not the preset size: said in the hint'
# The camera's codec unknown (our firmware): the decoder's, never «—» while the video plays.
_had = props['linkDoctor']._v['details']; props['linkDoctor']._v['details'] = dict(_had, codec='')
NOW0.pop('codec'); props['linkDoctor'].changed.emit(); props['videoPresets'].changed.emit(); app.processEvents()
assert 'кодек' not in codec_hint()
props['linkDoctor']._v['details'] = dict(props['linkDoctor']._v['details'], codec='H.265')
props['linkDoctor'].changed.emit(); props['videoPresets'].changed.emit(); app.processEvents()
assert 'кодек H.265' in codec_hint(), 'what the decoder sees'
NOW0['codec'] = 'h265'; props['linkDoctor']._v['details'] = _had
props['linkDoctor'].changed.emit(); props['videoPresets'].changed.emit(); app.processEvents()
assert child(bar, 'flightBarHardware').property('caption') == 'Обладнання', 'the hardware block in the style of «Зв’язок» (owner)'
# No «Передпольотна перевірка» window (owner, 2026-12-08): the silent check's problems are on the bar's blocks.
hw, ln = child(bar, 'flightBarHardware'), child(bar, 'flightBarLink')
before = (hw.property('level'), ln.property('level'))
# The real problems (preflight_check.problems): the bar says only the facts, ≤ 30 characters (owner 2026-12-09:
# «GPS: немає фіксу: дрон не знає, де він…» was cut off, «скороти опис, тільки конкретика»).
import preflight_check
_found = preflight_check.problems(
    {'level': 'bad', 'cause': 'відео зникало 6 с', 'title': 'Зв’язок поганий'},
    {'connected': True, 'cellVoltage': 3.4, 'gpsFix': 0, 'provider': 'MSP'}, {}, retesting=True)
props['preflightCheck']._v['problems'] = _found
props['preflightCheck'].changed.emit(); app.processEvents()
assert hw.property('level') == 'problem' and hw.property('value') == 'Батарея: 3,40 В/банку', hw.property('value')
assert ln.property('level') == 'problem' and ln.property('value') == 'відео зникало 6 с', ln.property('value')
assert [p['short'] for p in _found if p['label'] == 'GPS'] == ['GPS: немає фіксу']
hint = hw.findChildren(QObject)
assert any('«додому» не повернеться' in str(o.property('text') or '') for o in hint), 'the whole cause stays in the hint'
props['preflightCheck']._v['problems'] = []
props['preflightCheck'].changed.emit(); app.processEvents()
assert (hw.property('level'), ln.property('level')) == before, 'cleared: the blocks show their own state again'
# The Starlink block's hint reads the block's own «safety» (2.1.2: «ReferenceError: safety is not defined»).
_sl_block = child(bar, 'flightBarStarlinkStatus')
props['starlinkDish']._v['safety'] = {'blocked': True, 'text': 'Антена оновлюється', 'short': 'оновлення', 'progress': 40}
props['starlinkDish'].changed.emit(); app.processEvents()
assert any(str(o.property('text') or '').startswith('Антена оновлюється: зліт заборонено.')
           for o in _sl_block.findChildren(QObject)), 'the dish blocking the take-off is in its hint'
props['starlinkDish']._v['safety'] = {'blocked': False, 'text': '', 'progress': 0}
props['starlinkDish'].changed.emit(); app.processEvents()
# «Заборона арму» (owner, 2026-12-08): a critical problem = red «Обладнання» with the reason.
props['armBlock']._v['reason'] = 'відео втрачено'
props['armBlock'].changed.emit(); app.processEvents()
assert hw.property('level') == 'problem' and hw.property('value') == 'ARM заборонено: відео втрачено', hw.property('value')
props['armBlock']._v['reason'] = ''
props['armBlock'].changed.emit(); app.processEvents()
assert hw.property('level') == before[0]
for gone in ('flightBarPreflight', 'flightBarOsd', 'flightBarVideo', 'flightBarStarlink', 'flightBarVehicle'):
    assert bar.findChild(QObject, gone) is None, gone + ' moved to the menu'
# No free-space display on the bar (owner 2026-12-10); REC shows the recording's time.
assert bar.findChild(QObject, 'flightBarLowSpace') is None
rec = child(bar, 'dvrToggle')
assert rec.property('text') == '● REC'
props['dvrRuntime']._v.update(recording=True, elapsedText='12:34', lowSpace=True)
props['dvrRuntime'].changed.emit(); app.processEvents()
assert rec.property('text') == '● REC 12:34', rec.property('text')
assert not any('вільно' in str(o.property('text') or '') for o in rec.findChildren(QObject))
props['dvrRuntime']._v.update(recording=False, elapsedText='')  # lowSpace stays: «ПК» in «Обладнання» stays open below
props['dvrRuntime'].changed.emit(); app.processEvents()
# The broadcast button is always beside REC; without an address it opens the broadcast settings.
live = child(bar, 'broadcastToggle')
assert live.property('visible') and live.property('enabled') and not live.property('ready')
live.clicked.emit()
assert broadcast_toggles == [], 'not set up: the click opens the settings, nothing starts'
props['broadcastRuntime']._v.update(destinationSet=True, destinationMasked='rtmp://example.test/live/•••', canStart=True)
props['broadcastRuntime'].changed.emit()
app.processEvents()
assert live.property('visible') and live.property('enabled')
live.clicked.emit()
assert broadcast_toggles == [1], broadcast_toggles
props['broadcastRuntime']._v.update(active=True, canStart=False, status='Підключаюся до сервера трансляції…', statusLevel='info')
props['broadcastRuntime'].changed.emit()
assert live.property('text') == '◉ …', live.property('text')
assert live.property('enabled'), 'a started broadcast can always be stopped'
props['broadcastRuntime']._v.update(streaming=True, elapsedText='00:42', status='Трансляція йде.', statusLevel='ok')
props['broadcastRuntime'].changed.emit()
app.processEvents()
assert live.property('text') == '◉ LIVE 00:42'
props['broadcastRuntime']._v.update(streaming=False, active=False, canStart=True, status='Не вдалося почати трансляцію', statusLevel='error')
props['broadcastRuntime'].changed.emit()
app.processEvents()
assert child(bar, 'broadcastNotice').property('visible')
assert child(bar, 'broadcastNotice').property('text') == 'Не вдалося почати трансляцію'
opened = []
bar.openHardware.connect(lambda: opened.append('hardware'))
bar.openConnection.connect(lambda: opened.append('connection'))
link.clicked.emit()
child(bar, 'flightBarHardware').clicked.emit()
assert opened == ['connection', 'hardware'], opened
# A second of the link goes into the history: the ping graph and the «Зв’язок» charts.
import time as _t
_end = _t.monotonic() + 1.2
while _t.monotonic() < _end:
    app.processEvents(); _t.sleep(0.02)
hist = bar.property('history').toVariant()
assert hist['drone'][-1] == 58 and hist['fps'][-1] == 30 and hist['server'][-1] == 41, hist
assert hist['loss'][-1] == 2.5 and hist['kbps'][-1] == 3200, hist
cp = load('ConnectionPanel.qml', history=hist, outages=2, linkLabel='Starlink IPv6', lastCause='перешкода в небі', starlink=True)
assert child(cp, 'connectionSummary').property('text') == 'Обривів: 2 · останній: перешкода в небі'
# 2026-12-09: «Обривів за політ: 4» over 2 rows — the count is the list's; more than 8 rows says how many more.
_o = {'time': '17:49:03', 'seconds': 1, 'side': 'камера', 'cause': ''}
cp2 = load('ConnectionPanel.qml', outages=4, outageList=[_o, _o])
# Owner 2026-12-10: one line («щоб не займало багато місця»), the list unfolds on a click.
# Owner 2026-12-15: the outages are always listed (time · seconds · short cause · side), no fold.
assert child(cp2, 'connectionSummary').property('text') == 'Обриви'
assert child(cp2, 'connectionOutages').property('visible')
assert not child(cp2, 'connectionOutagesMore').property('visible')
assert child(cp2, 'tileOutages').property('valueText') == '2'
cp3 = load('ConnectionPanel.qml', outages=3, outageList=[_o] * 11)
assert child(cp3, 'tileOutages').property('valueText') == '11'
assert child(cp3, 'connectionOutagesMore').property('text') == 'і ще 3 раніше'
assert child(cp, 'chartPing').property('current') == 'дрон 58 · сервер 41'
assert not child(cp, 'connectionCharts').property('visible'), '«Для діагностики» is folded'
cp.setProperty('diagOpen', True); app.processEvents()
assert child(cp, 'chartStarlink').property('visible')
# Owner 2026-12-09: a red bar over a green chain — the panel says why (the preflight link test's cause).
assert not child(cp, 'connectionPreflight').property('visible')
props['preflightCheck']._v['problems'] = [{'label': 'Зв’язок', 'text': 'відео зникало 6 с · перевіряю ще раз',
    'short': 'відео зникало 6 с', 'group': 'link', 'level': 'problem', 'detail': 'Краще не летіти. Відео зникало на 6 с за тест.'}]
props['preflightCheck'].changed.emit(); app.processEvents()
assert child(cp, 'connectionPreflight').property('visible')
assert child(cp, 'connectionPreflight').property('firstLine') == 'Зв’язок: відео зникало 6 с · перевіряю ще раз'
assert ln.property('value') == 'відео зникало 6 с', 'the bar: only the facts; «перевіряю ще раз» in the panel'
props['armBlock']._v['reason'] = 'Зв’язок: відео зникало 6 с · перевіряю ще раз'
props['armBlock'].changed.emit(); app.processEvents()
assert hw.property('value') == 'ARM заборонено: зв’язок', 'the bar: the block in one word, the reason in the panel'
props['preflightCheck']._v['problems'] = []
props['preflightCheck'].changed.emit(); app.processEvents()
assert not child(cp, 'connectionPreflight').property('visible')
def chain_link(panel, key, missing=False):
    from PySide6.QtQuick import QQuickItem
    stack = [panel.findChild(QQuickItem, 'connectionChain')]
    while stack:
        it = stack.pop()
        if it.objectName() == 'chainLink_' + key:
            keep.append(it)
            return it
        stack.extend(it.childItems())
    if missing:
        return None
    raise AssertionError(key)
def unfold(panel, key):
    panel.setProperty('openKey', key)
    app.processEvents()
    from PySide6.QtQuick import QQuickItem
    out, stack = [], [panel.findChild(QQuickItem, 'connectionNumbers')]
    while stack:
        it = stack.pop()
        if it.objectName() == 'connectionNumber':
            out.append((it.property('label'), it.property('text')))
        stack.extend(it.childItems())
    keep.append(out)
    return dict(out)
# «Зв’язок» as a chain (owner, 2026-12-05, option «В»): the channel is named by the station, each link coloured.
assert chain_link(cp, 'camera').property('level') == 'ok' and chain_link(cp, 'camera').property('reason') == '30 к/с' and chain_link(cp, 'camera').property('value') == 'відео є'
# R2 ideas 1 and 8: the delay in two parts (under «ПК») and the advice.
assert unfold(cp, 'pc')['Затримка відео'] == '≈ 129 мс: канал 29 · цей ПК 100'
assert child(cp, 'connectionMeasureDelay').property('visible'), '«Виміряти точно» stays inside «ПК»'
cp.setProperty('openKey', '')
def _items(it):
    out = [it]
    for c in it.childItems():
        out += _items(c)
    return out
_advice = [i for i in _items(child(cp, 'connectionHeadline')) if i.objectName() == 'connectionAdviceLine']
keep.append(_advice)
assert len(_advice) == 1 and _advice[0].property('text').startswith('Знизьте пресет')
assert child(cp, 'connectionAdviceAuto').property('visible'), 'the advice says «Авто»: the button is right there'
# R2 idea 7: the lock beside the camera, open over Starlink.
bar.setProperty('linkKind', 'cloud'); bar.setProperty('linkKindLabel', 'Через WireGuard')
app.processEvents()
assert 'канал зашифровано (WireGuard)' in child(bar, 'flightBarStreamHint1').property('text'), 'the real tunnel, no lock icon'
# 2.0.45: the camera sends 4,0 Mbit/s, 3,2 arrive → the received number turns amber.
kbps = child(bar, 'flightBarStreamKbps1')
assert kbps.property('text') == '3,2 Мбіт/с'
ok_color = kbps.property('color').name()
for _ in range(3):  # short in 3 readings in a row
    props['cameraMetrics'].changed.emit()
    app.processEvents()
assert kbps.property('color').name() != ok_color, 'amber after 3 short readings'
lost_color = kbps.property('color').name()
props['cameraMetrics']._v['sent'] = {'0': 3300}
props['cameraMetrics'].changed.emit()
app.processEvents()
assert kbps.property('color').name() != lost_color, 'within 10 % is not a loss'
bar.setProperty('linkKind', 'starlink')
bar.setProperty('linkLost', True)
bar.setProperty('linkLostSeconds', 4)
app.processEvents()
assert link.property('value') == 'немає відео 4 с'
# Owner (2026-12-02): no flight-screen menu; leaving is one button on the bar.
assert bar.findChild(QObject, 'flightMenuToggle') is None, 'no ☰ menu'
assert child(bar, 'flightBarLeave').property('text').startswith('⏏')
# Owner (2026-12-08): «⚠ Втрачено» left the flight bar for «Підсумок польоту».
assert bar.findChild(QObject, 'flightBarLost') is None
# Owner (2026-12-06): the window moves to another display from the flight screen too, only with two displays.
screen_btn = child(bar, 'flightBarScreen')
assert not screen_btn.property('visible'), 'one display: no button'
bar.setProperty('screenCount', 2)
app.processEvents()
moved = []
bar.moveToScreenRequested.connect(lambda: moved.append(1))
assert screen_btn.property('visible')
screen_btn.clicked.emit()
assert moved == [1]

hw = load('HardwarePanel.qml', video={'streamId': 's1', 'state': 'playing', 'width': 1280, 'height': 720},
          telemetry={'connected': True, 'batteryVoltage': 16.4, 'satellites': 12})
app.processEvents()
# Owner (2026-12-05, «менше кнопок»): «Обладнання» is state only; the actions are in the camera's ⚙ on the home screen.
for gone in ('hardwareReboot', 'hardwareRebootYes', 'cameraCheck', 'hardwareCameraReport', 'hardwarePrepareAgain',
             'fcUartAudit', 'fcLinkManualToggle', 'fcLinkApply', 'hardwarePreflight'):
    assert hw.findChild(QObject, gone) is None, gone
hw.setProperty('telemetry', {'connected': True, 'batteryVoltage': 16.4, 'satellites': 12, 'armed': False})
app.processEvents()
# «ARM заборонено» names its whole reason at the top of «Обладнання» (owner 2026-12-09).
# Redesign (owner 2026-12-10): the main thing in one line on top, with what to do about it.
# Rebuilt 2026-12-15: «Летіти не можна · <причина>» (red) and what to do under it.
assert child(hw, 'hardwareTopText').property('text') == 'Летіти не можна · Зв’язок: відео зникало 6 с · перевіряю ще раз', child(hw, 'hardwareTopText').property('text')
assert child(hw, 'hardwareSummary').property('text').startswith('Подробиці — у «Зв’язок».')
props['armBlock']._v['reason'] = ''
props['armBlock'].changed.emit(); app.processEvents()
assert not child(hw, 'hardwareTopText').property('text').startswith('Летіти не можна')
assert hw.findChild(QObject, 'hardwareCameraUpdate') is None, 'the camera update lives on its home card and in the preflight check'
def value_texts(item):
    texts = [o.property('text') for o in item.findChildren(QObject)]
    return [t for t in texts if isinstance(t, str) and t]
texts = value_texts(hw)
assert 'H.265 · 1280×720 · 30 к/с · 3,2 Мбіт/с' in texts, texts
assert any(t.endswith('повний кадр кожні 1 с · у камері задано: 1920×1080, 60 к/с, 4,1 Мбіт/с, повний кадр кожні 1 с') for t in texts), texts
assert 'Кам 1' in texts and 'Пульт готовий' in texts and any('OpenIPC fpv' in t for t in texts), texts
assert 'дані надходять' in texts and '16,4 В' in texts, texts
# Owner (2026-12-02): the network and the link moved to «Зв’язок»; «Обладнання» is the hardware only.
for gone in ('hardwareLink', 'hardwareInternet', 'hardwareZeroTier', 'hardwareStarlinkDish', 'hardwareNetworkDetails', 'hardwareStarlink'):
    assert hw.findChild(QObject, gone) is None, gone
# Owner (2026-12-02): groups, one line each, no «Перевірити зараз», «Шукати знову» or «Сховати справне».
for gone in ('hardwareShowOk', 'hardwareCheckNow', 'fcLinkSearch'):
    assert hw.findChild(QObject, gone) is None, gone
assert not child(hw, 'hardwareCamera').property('visible'), 'a row shows when its tile is chosen'
def choose(panel, group, key):
    from PySide6.QtCore import QMetaObject, Q_ARG
    # Shows the line under the group; a click on such a tile opens its window (test_hardware_tile_windows_qml.py).
    panel.setProperty('sel', key); panel.setProperty('selGroup', group)
    app.processEvents()
choose(hw, 'Камера', 'video')
assert child(hw, 'hardwareCamera').property('visible')
assert hw.findChild(QObject, 'fcLinkMore') is None and hw.findChild(QObject, 'cameraHealthMore') is None, 'no hidden «⋯» menus'
# «Пульт» left the flight bar: a line in «Обладнання»; «Налаштувати» opens the sticks and switches.
assert bar.findChild(QObject, 'flightBarController') is None, '«Пульт» is not on the bar'
opened = []
hw.openController.connect(lambda: opened.append(1))
line = child(hw, 'hardwareController')
choose(hw, 'ПК', 'radio')
setup_btn = child(hw, 'hardwareControllerSetup')
assert setup_btn.property('text') == 'Налаштувати'
setup_btn.clicked.emit()
assert opened == [1]
# Nothing folds (owner 2026-12-12): how the radio is connected, its channels and switches show under the line; the
# channels are read while the window is shown.
info = child(hw, 'hardwareControllerInfo')
assert not line.property('opens') and not line.property('foldable') and info.property('visible')
assert watching == [True], watching
assert info.property('text').split('\n') == ['Підключення: наш скрипт uhpult (USB Serial), станція бачить усі канали',
                                             'Каналів: 16', 'Перемикачі: Запис — канал 8'], info.property('text')
assert opened == [1], 'never opens the window'
# R2 idea 6: the camera's software, the firmware updated by one press.
sw = child(hw, 'hardwareCameraSoftware')
assert sw.property('value') == 'OpenIPC fpv 2.6.11.25', sw.property('value')
# Our firmware (2026-12-07: «версію ще не прочитано» there): its own version from /etc/os-release.
props['cameraFeatures']._v['softwareText'] = 'Uhiles 0.2.1 · перевірена'
props['cameraFeatures'].changed.emit(); app.processEvents()
assert sw.property('value') == 'Uhiles 0.2.1 · перевірена', sw.property('value')
props['cameraFeatures']._v['softwareText'] = ''
props['cameraFeatures'].changed.emit(); app.processEvents()

# «Зв’язок»: a local flight — no «Інтернет» link; the channel's numbers unfold under it.
assert chain_link(cp, 'channel').property('reason') == '3 мс' and chain_link(cp, 'channel').property('value') == '3 мс' and chain_link(cp, 'channel').property('level') == 'ok'
assert chain_link(cp, 'internet', missing=True) is None, 'a local flight does not need the internet'
nums = unfold(cp, 'channel')
assert nums['Втрати'] == '2,5 %' and nums['Нерівність'] == '4 мс' and nums['Бітрейт'] == '3,2 Мбіт/с', nums
assert 'ZeroTier' not in nums, 'no ZeroTier (removed 2026-12-08)'
# «Захист від втрат» (owner, 2026-12-05): only shows what the station decided and what was rebuilt.
assert nums['Захист від втрат'] == 'Авто · запас 12 % бітрейту · відновлено 37 пак.', nums
# «IPv6» (owner, 2026-12-05): only shows; asked when the window opens.
# Plain words, the addresses only on hover (owner 2026-12-12).
assert nums['IPv6 камери'] == 'є · прямий шлях закритий (роутер або оператор)' and nums['IPv6 ПК'] == 'є', nums
assert not any('2a0d' in v for v in nums.values()), nums
assert ipv6_asked and ipv6_asked[0] == 'c1'
# No lines with buttons for what the station does by itself (owner, 2026-12-05).
for gone in ('connectionVideoDelay', 'connectionDnsPing', 'connectionDnsPingRun', 'connectionFix', 'connectionReportFix', 'connectionNetworkFix'):
    assert cp.findChild(QObject, gone) is None, gone
# The DNS ping (every 30 s by itself) moved under «▸ Для діагностики» (owner 2026-12-15), not in «ПК».
nums = unfold(cp, 'pc')
assert 'Мережа ПК' in nums and 'DNS' not in nums, nums
cp.setProperty('diagOpen', True); app.processEvents()
_diag = [i for i in _items(child(cp, 'connectionCharts')) if i.objectName() == 'diagNetRow']
keep.append(_diag)
assert _diag and any(r.childItems()[0].property('text') == 'DNS' for r in _diag), 'DNS in the diagnostics'
cp.setProperty('diagOpen', False)
assert child(cp, 'connectionActions').property('text') == 'Станція: захист від втрат 12 %'
cp.setProperty('openKey', '')
props['connectionsRuntime']._v['selected'] = {'c1': 'starlink'}
props['connectionsRuntime'].changed.emit()
app.processEvents()
# Over the internet: the dish's alert is on the channel, the PC without internet is the red link.
assert chain_link(cp, 'channel').property('reason') == 'Starlink: антена перегріта, швидкість знижена'
assert chain_link(cp, 'channel').property('level') == 'warn'
assert chain_link(cp, 'internet').property('level') == 'bad' and chain_link(cp, 'internet').property('reason') == 'Інтернет ПК: немає' and chain_link(cp, 'internet').property('value') == 'немає'
assert unfold(cp, 'internet')['Інтернет ПК'] == 'немає · перевірте роутер або провайдера'
props['connectionsRuntime']._v['selected'] = {'c1': 'static'}
props['connectionsRuntime']._v['statuses'] = {'c1': {'static': {'state': 'available', 'latencyMs': None, 'label': 'камера надсилає'}}}
props['connectionsRuntime'].changed.emit()
app.processEvents()
assert chain_link(cp, 'channel').property('level') in ('ok', 'warn')
assert 'Затримка до камери' not in unfold(cp, 'channel'), 'a static IP has no latency to show: the video arriving is the answer'
cp.setProperty('openKey', '')
props['connectionsRuntime']._v['selected'] = {'c1': 'starlink'}
props['connectionsRuntime']._v['statuses'] = statuses
props['connectionsRuntime'].changed.emit()
sl = load('StarlinkPanel.qml')
app.processEvents()
assert child(sl, 'starlinkState').property('text') == 'На зв’язку · антена перегріта, швидкість знижена', 'one sentence: the state and the reason'
assert child(sl, 'starlinkAdvice').property('text').startswith('Летіти можна. Дайте антені охолонути')
assert sl.property('statusLevel') == 'attention'
_tiles = {t['key']: t for t in sl.property('tiles').toVariant()}
assert [t for t in _tiles] == ['temp', 'sky', 'power', 'test'] and _tiles['temp']['value'] == 'гаряча' and _tiles['sky']['value'] == 'закрито 3,1%', _tiles
assert [b['label'] for b in sl.property('bigNumbers').toVariant()] == ['Якість', 'Затримка антени', 'Швидкість ↓/↑', 'Обриви']
sl.setProperty('tileOpen', 'temp'); app.processEvents()
assert child(sl, 'starlinkTileDetail').property('text') == 'антена перегріта, швидкість знижена.'
sl.setProperty('tileOpen', '')
assert sl.findChild(QObject, 'starlinkRow') is None, 'the link, video and control are not in the Starlink menu'
# Owner (2026-12-04): no «Деталі» / «Перевірити зараз»; the address is a row in the facts.
assert sl.findChild(QObject, 'starlinkCheckNow') is None and sl.findChild(QObject, 'starlinkDetailsToggle') is None
from PySide6.QtQuick import QQuickItem
def tree_texts(item):
    out = [item.property('text')]
    for c in item.childItems():
        out += tree_texts(c)
    return out
assert not [t for t in tree_texts(sl) if '2001:db8' in str(t)], 'no raw address in Starlink: it is in «Зв’язок» → «IPv6 камери» (2026-12-12)'
assert child(sl, 'starlinkFacts').property('visible') is True, 'every reading the dish gives, «—» for the rest'
assert child(sl, 'starlinkSkyMap').property('visible') is True, 'the sky map from the dish'
# Owner (2026-12-12): the link quality is a line like the power chart, red where the sky was blocked.
props['starlinkDish']._v['quality'] = {'pct': 96, 'series': [{'q': 100}, {'q': 40, 'blocked': True}, {'q': 80}, {'q': 100}], 'downMbps': 3.37, 'upMbps': 0.22, 'mb': 134.6}
props['starlinkDish'].changed.emit(); app.processEvents()
qchart = child(sl, 'starlinkQualityChart')
assert [round(v) for v in qchart.property('series').toVariant()] == [100, 40, 80, 100] and qchart.property('maxValue') == 100
_texts = tree_texts(child(sl, 'starlinkBigNumbers'))
assert '96%' in _texts and '42 мс' in _texts and '85 / 12' in _texts and 'Мбіт/с' in _texts, _texts
# Owner (2026-12-12): the dish's outage list shows the 4 newest, the rest under «▸ Ще N».
props['starlinkDish']._v['events'] = [{'time': f'13:0{i}', 'text': f'обрив {i}', 'kind': 'outage', 'seconds': 0.5, 'side': 'Starlink'} for i in range(7)]
props['starlinkDish'].changed.emit(); app.processEvents()
def event_rows():
    return [t for t in tree_texts(child(sl, 'starlinkEvents')) if isinstance(t, str) and t.startswith('обрив')]
more = child(sl, 'starlinkEventsMore')
assert event_rows() == ['обрив 0', 'обрив 1', 'обрив 2', 'обрив 3'] and more.property('text') == '▸ Ще 3'
more.parentItem().setProperty('unfolded', True); app.processEvents()
assert len(event_rows()) == 7 and more.property('text') == '▾ Згорнути'
assert child(sl, 'starlinkLastOutage').property('text') == 'Останній обрив: перешкода в небі', 'a short reason, no long brackets'
# Owner (2026-12-15): the sky map is folded by default and nothing in it leaves its card, at the side window's width and at
# half the screen (two windows open).
from PySide6.QtCore import QPointF as _P
_sky = child(sl, 'starlinkSkyMap')
assert child(sl, 'starlinkSkyToggle').property('text') == '▸ Мапа неба' and not child(sl, 'starlinkSkyBody').property('visible')
_sky.setProperty('open', True)
from PySide6.QtQuick import QQuickWindow
_win = QQuickWindow(); _win.resize(660, 1420); _win.setColor('#101923')
sl.setProperty('parent', _win.contentItem()); sl.setProperty('x', 16); sl.setProperty('y', 16)
_win.show()
def inside_card(card):
    bad = []
    stack = list(card.childItems())
    while stack:
        it = stack.pop()
        stack += it.childItems()
        if not it.property('visible') or it.property('width') <= 0:
            continue
        p = it.mapToItem(card, _P(0, 0))
        if p.x() < -0.5 or p.x() + it.property('width') > card.property('width') + 0.5:
            bad.append((it.objectName() or it.metaObject().className(), round(p.x()), round(it.property('width')), round(card.property('width'))))
    return bad
for _w in (608, 438):
    sl.setProperty('width', _w); sl.setProperty('height', 1380)
    for _ in range(10): app.processEvents()
    assert _sky.property('width') > _w - 80, (_w, _sky.property('width'))
    assert inside_card(_sky) == [], (_w, inside_card(_sky))
    assert child(sl, 'starlinkSkyBody').property('visible') and child(sl, 'starlinkMountText').property('visible')
    def _find_item(root, name):
        for it in root.childItems():
            if it.objectName() == name:
                return it
            f = _find_item(it, name)
            if f is not None:
                return f
    _reset = _find_item(_sky, 'starlinkActionButton-skyMap')
    assert _reset is not None and _reset.property('visible'), 'the reset button stands in the sky map card'
    _p = _reset.mapToItem(_sky, _P(0, 0))
    assert _p.y() > child(sl, 'starlinkSkyCanvas').mapToItem(_sky, _P(0, 0)).y() + 100 and _p.y() + _reset.property('height') <= _sky.property('height'), 'under the map, inside the card'
    child(sl, 'starlinkFactsToggle').parentItem().setProperty('open', True); app.processEvents()
    for _ in range(10): app.processEvents()
    _win.grabWindow()  # a Flow lays out on the next frame
    for _card in ('starlinkQuality', 'starlinkEvents', 'starlinkSkyMap', 'starlinkStatus', 'starlinkBigNumbers', 'starlinkAntenna', 'starlinkFacts', 'starlinkHeader'):
        assert inside_card(child(sl, _card)) == [], (_w, _card, inside_card(child(sl, _card)))
child(sl, 'starlinkFactsToggle').parentItem().setProperty('open', False)
# After «Скинути мапу неба» the old map is gone at once: an empty disc and «заповнює заново»; the card stays (with its
# button) although the dish has no map yet; a dish that still sends the old map is told honestly.
_d = _dishes[0]
assert not child(sl, 'starlinkSkyResetText').property('visible')
_d._v['skyMap'] = {}; _d._v['skyReset'] = {'state': 'waiting', 'text': 'Мапу неба скинуто. Антена заповнює мапу заново…'}
_d.changed.emit()
for _ in range(5): app.processEvents()
assert _sky.property('visible') is True, 'the card stays while the map is empty after a reset'
assert child(sl, 'starlinkSkyResetText').property('visible') and 'заповнює мапу заново' in child(sl, 'starlinkSkyResetText').property('text')
assert _find_item(_sky, 'starlinkActionButton-skyMap') is not None, 'the reset button is still there'
_d._v['skyReset'] = {'state': 'stale', 'text': 'Антена ще віддає стару мапу: скидання не підтвердилось.'}
_d.changed.emit(); app.processEvents()
assert 'ще віддає стару мапу' in child(sl, 'starlinkSkyResetText').property('text')
_d._v['skyReset'] = {}; _d._v['skyMap'] = {'rows': 2, 'cols': 2, 'snr': [1.0, 0.1, -1.0, 0.8]}
_d.changed.emit(); app.processEvents()
assert not child(sl, 'starlinkSkyResetText').property('visible')
assert child(sl, 'starlinkQualityChart').property('chartHeight') >= 90 and child(sl, 'starlinkQualityChart').property('showScale') is True
import os as _os
if _os.environ.get('STARLINK_SHOT'):
    sl.setProperty('width', 608); sl.setProperty('height', 1260); _win.resize(640, 1292)
    for _ in range(30): app.processEvents()
    _win.grabWindow().save(_os.environ['STARLINK_SHOT'])
# Owner (2026-12-15): «Зв’язок» is rebuilt: the verdict, four numbers, the strip, one chart, the outages. Nothing leaves its
# card at the side window's width and at half the screen; the strip's boxes are equal and one line of words each.
_cp = load('ConnectionPanel.qml', history=hist, outages=2, linkLabel='Starlink IPv6', starlink=True, outageList=[
    {'time': '17:49:03', 'seconds': 1, 'side': 'камера', 'cause': 'камера не відповідала · ще деталі'},
    {'time': '17:52:40', 'seconds': 12, 'side': 'тарілка', 'cause': ''}])
_cp.setProperty('parent', _win.contentItem()); _cp.setProperty('x', 16); _cp.setProperty('y', 16)
sl.setProperty('visible', False)
assert child(_cp, 'connectionTitle').property('text') == 'Зв’язок · Starlink IPv6'
_verdict = child(_cp, 'connectionVerdict').property('text')
assert _verdict == 'Проблема: інтернет ПК: немає' and child(_cp, 'connectionHeadline').property('level') == 'bad', _verdict
assert child(_cp, 'connectionVerdictLine').property('text') != ''
_vals = {n: child(_cp, n).property('valueText') for n in ('tileDelay', 'tileLoss', 'tileOutages')}
assert _vals['tileDelay'] == '129 мс' and _vals['tileOutages'] == '2' and _vals['tileLoss'].endswith('%'), _vals
_boxes = [chain_link(_cp, k) for k in ('camera', 'channel', 'internet', 'pc')]
assert [b.property('value') for b in _boxes][1] != '' and all(len(b.property('value')) <= 16 for b in _boxes), [b.property('value') for b in _boxes]
assert child(_cp, 'latencyChart').property('visible') and child(_cp, 'latencyNow').property('text') == 'зараз 129 мс'
_rows = [i for i in _items(child(_cp, 'connectionOutages')) if i.objectName() == 'connectionOutageRow']
keep.append(_rows)
assert len(_rows) == 2
for _w in (576, 406):
    _cp.setProperty('width', _w); _cp.setProperty('height', 1300)
    _cp.setProperty('openKey', 'channel')
    for _ in range(10): app.processEvents()
    _win.grabWindow()
    for _name in ('connectionHeadline', 'connectionTiles', 'connectionChain', 'connectionNumbers', 'connectionGraph', 'connectionOutages'):
        _card = child(_cp, _name)
        assert inside_card(_card) == [], (_w, _name, inside_card(_card))
    _hs = {b.parentItem().property('height') for b in _boxes}
    _ws = {round(b.property('width')) for b in _boxes[1:]}
    assert all(b.property('height') == 32 for b in _boxes), 'chips are one low line'
    assert all(child(_cp, n).property('height') == 32 for n in ('tileDelay', 'tileLoss', 'tileOutages')), 'one low row of numbers, not tall cards'
    assert _cp.findChild(QObject, 'tileFps') is None, 'fps lives in «Обладнання»'
if _os.environ.get('CONNECTION_SHOT'):
    _cp.setProperty('width', 576); _cp.setProperty('height', 1180); _win.resize(640, 1230)
    _cp.setProperty('openKey', 'channel'); _cp.setProperty('diagOpen', False)
    for _ in range(30): app.processEvents()
    _win.grabWindow().save(_os.environ['CONNECTION_SHOT'])
_cp.setProperty('openKey', ''); _cp.setProperty('visible', False); sl.setProperty('visible', True); app.processEvents()
_sky.setProperty('open', False); app.processEvents()
assert 'відеосервіс працює · чип 61 °C · процесор 40 %' in value_texts(hw)
assert 'дані надходять · MAVLink · порт ttyS2 · 57600 · ArduPilot' in value_texts(hw)
assert hw.findChild(QObject, 'fcLinkPort') is None, 'no port by hand at all (owner 2026-12-10)'
assert 'P2 Pro: камера кодує, потік на бічній панелі' in value_texts(hw)
assert 'звук грає' in value_texts(hw), 'the camera microphone (Uhiles 0.2.8+, owner 2026-12-09): the «Звук» line'

# Setting up the flight screen: no simulation (owner, 2026-12-05) — the panels show the real camera's state.
props['setupScreen']._v['active'] = True
props['setupScreen'].changed.emit(); app.processEvents()
assert child(bar, 'setupOsd').property('visible'), 'the OSD settings on the bar'
props['extraWindows']._v.update(windows=[{'open': True, 'kind': 'video', 'streamId': 'thermal', 'number': 2, 'name': 'Кам 2', 'fps': 25, 'channel': 2}],
                                sources=[{'id': 'thermal', 'name': 'Кам 2', 'kind': 'thermal', 'number': 2, 'slot': 0, 'channel': 2}])
props['extraWindows'].changed.emit(); app.processEvents()
assert bar.property('streamRows').toVariant()[1]['fps'] == 25, 'only the window count, nothing made up'
props['setupScreen']._v['active'] = False
props['setupScreen'].changed.emit(); app.processEvents()
assert not child(bar, 'setupOsd').property('visible')

# The title and «Закрити» stand still while the content scrolls under them (owner 2.1.14: «Обладнання» scrolled down
# could not be closed).
from PySide6.QtCore import QPointF
def header_stays(panel, scroll_name, close_name):
    panel.setProperty('width', 420); panel.setProperty('height', 150)
    app.processEvents()
    scroll = child(panel, scroll_name)
    flick = scroll if scroll.property('contentY') is not None else scroll.property('contentItem')
    bottom = flick.property('contentHeight') - flick.property('height')
    assert bottom > 10, (scroll_name, 'the content is taller than the window', bottom)
    flick.setProperty('contentY', bottom); app.processEvents()
    assert flick.property('contentY') > 10, scroll_name
    close = child(panel, close_name)
    top = close.mapToItem(panel, QPointF(0, 0)).y()
    assert 0 <= top and top + close.property('height') <= panel.property('height'), (close_name, top, panel.property('height'), close.property('height'), bottom)
    assert close.property('visible'), close_name
for panel, scroll_name, close_name in ((hw, 'hardwareScroll', 'closeHardware'), (cp, 'connectionScroll', 'closeConnection'),
                                       (sl, 'starlinkScroll', 'closeStarlink')):
    header_stays(panel, scroll_name, close_name)
# «Обладнання» hidden: the radio's channels are no longer read for it.
hw.setProperty('visible', False)
app.processEvents()
assert watching[-1] is False, watching
print('ok')
"""


def test_flight_bar_link_graph_and_panels():
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software", PYTHONIOENCODING="utf-8")
    result = subprocess.run(
        # Through stdin: the script is longer than a Windows command line takes.
        [sys.executable, "-"],
        input=SCRIPT,
        cwd=Path(__file__).resolve().parent,
        env=env,
        capture_output=True,
        text=True,
        # Windows: the script holds Ukrainian text; the default code page cannot carry it (2.0.64 release).
        encoding="utf-8",
        timeout=60,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "ok" in result.stdout
    assert "ReferenceError" not in result.stderr, result.stderr


HOVER = r"""
from PySide6.QtQuick import QQuickWindow
from PySide6.QtCore import QPointF, QPoint
from PySide6.QtTest import QTest
import time
win = QQuickWindow(); win.resize(1366, 60)
bar.setProperty("parent", win.contentItem()); win.show()
for _ in range(30): app.processEvents()
for name, start in (('flightBarStreamKbps1', 'До станції доходить 3,2'),):
    it = child(bar, name)
    p = it.mapToScene(QPointF(it.property('width') / 2, it.property('height') / 2))
    QTest.mouseMove(win, QPoint(5, 55)); QTest.mouseMove(win, QPoint(int(p.x()), int(p.y())))
    end = time.time() + 1.5
    while time.time() < end: app.processEvents(); time.sleep(0.02)
    tips = [o.property('text') for o in it.findChildren(QObject) if 'ToolTip' in o.metaObject().className() and o.property('visible')]
    assert tips and tips[0].startswith(start), (name, tips)
print('ok')
"""


def test_the_bitrate_shows_its_own_hint():
    # Owner, 2.0.45 tests: the row's hint lay on top and took the mouse from them.
    script = SCRIPT[: SCRIPT.index("link = child(bar, 'flightBarLink')")] + HOVER
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software", PYTHONIOENCODING="utf-8")
    result = subprocess.run(
        # Through stdin: the script is longer than a Windows command line takes.
        [sys.executable, "-"],
        input=script,
        cwd=Path(__file__).resolve().parent,
        env=env,
        capture_output=True,
        text=True,
        # Windows: the script holds Ukrainian text; the default code page cannot carry it (2.0.64 release).
        encoding="utf-8",
        timeout=60,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "ok" in result.stdout


def test_starlink_window_has_the_same_width_as_connection_and_hardware():
    # Owner 2026-12-15: «Зв’язок», «Starlink» and «Обладнання» are one size: SideSheet's own width, no override.
    import re

    root = Path(__file__).resolve().parent
    for name in ("StarlinkPopup.qml", "ConnectionSheet.qml", "HardwareSheet.qml"):
        text = (root / name).read_text(encoding="utf-8")
        assert re.search(r"^SideSheet \{", text, re.M), name
        assert not re.search(r"^\s*(width|height|x|y)\s*:", text, re.M), (name, "own size")
    assert "anchors.margins: 16" in (root / "StarlinkPopup.qml").read_text(encoding="utf-8")
