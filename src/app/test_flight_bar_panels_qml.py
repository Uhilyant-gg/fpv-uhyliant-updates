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
Link = make('Link', {'history': 'QVariantList', 'fps': int, 'lost': bool, 'lostSeconds': int, 'frameSize': str,
                     'rebooting': bool, 'cameraRestarting': bool})
Dvr = make('Dvr', {'recording': bool, 'canStart': bool, 'elapsedText': str, 'freeSpaceText': str, 'lowSpace': bool},
           {'toggle': ((), None, lambda self: None)})
Ctl = make('Ctl', {'health': str, 'summary': str, 'absent': bool})
Audio = make('Audio', {'state': str, 'text': str, 'available': bool, 'playing': bool, 'muted': bool, 'volume': int,
                       'level': float, 'clipping': bool}, {'toggleMute': ((), None, lambda self: None)})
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
                    'position': 'QVariantMap', 'skyMap': 'QVariantMap', 'skyReset': 'QVariantMap', 'mount': 'QVariantMap', 'quality': 'QVariantMap',
                    'positionState': 'QVariantMap', 'dishHeading': float, 'droneHeading': float, 'events': 'QVariantList', 'details': 'QVariantMap'},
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
           'wantFor': ((int,), 'QVariantMap', lambda self, c: {'name': 'Середній', 'size': '1920x1080', 'fps': 30, 'bitrateKbps': 2048, 'heldWhy': 'тепловізор у кадрі — до 30 к/с'} if c == 0 else {}),
           'autoLimitsFor': ((int,), 'QVariantMap', lambda self, c: {'maxKbps': 6144, 'minKbps': 512, 'maxFps': 60, 'minFps': 15, 'maxDelayMs': 150, 'reaction': 'normal'}),
           'autoRowsFor': ((int,), 'QVariantList', lambda self, c: [{'key': '1', 'title': 'Авто 1', 'details': '0,5…6 Мбіт/с · пінг до 150 мс', 'chosen': False},
                                                                   {'key': '2', 'title': 'Авто 2', 'details': '0,1…1,2 Мбіт/с · пінг до 150 мс', 'chosen': False}]),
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
ArmBlockFake = make('ArmBlockFake', {'reason': str, 'zone': str})
Preflight = make('Preflight', {'problems': 'QVariantList', 'running': bool},
                 {'problemsFor': ((str,), 'QVariantList', lambda self, g: [p for p in self._v['problems'] if p['group'] == g])})

types = [{'key': 'local', 'label': 'Локальна мережа'}, {'key': 'starlink', 'label': 'Starlink IPv6'}]
statuses = {'c1': {'local': {'state': 'available', 'latencyMs': 3, 'label': '3 мс'},
                   'starlink': {'state': 'available', 'latencyMs': 58, 'label': '58 мс'}}}
engine = QQmlEngine()
ctx = engine.rootContext()
props = dict(
    cameraAudio=Audio(state='playing', text='звук грає', available=True, playing=True, muted=False, volume=80,
                      level=-12.0, clipping=False),
    devicesModel=Devices(activeId='c1', activeName='Квадрик'),
    connectionsRuntime=Connections(selected={'c1': 'local'}, statuses=statuses,
                                   cameraFacts={'c1': {'summary': 'OpenIPC fpv', 'firmware': 'OpenIPC', 'variant': 'fpv', 'version': '2.6.11.25', 'starlinkFromCamera': True, 'video': {'codec': 'h265', 'size': '1920x1080', 'fps': 60, 'bitrateKbps': 4096, 'gopS': 1}}},
                                   types=types,
                                   ipv6={'c1': {'state': 'attention', 'text': 'є на ПК і на камері · прямий шлях закритий (роутер або оператор)',
                                                 'pc': '2a0d:3341:aa::1', 'internet': True, 'camera': '2a0d:3341:bb::ee0d',
                                                 'cameraKnown': True, 'direct': False}}),
    linkMonitor=Link(history=[30, 30, 0, 12, 30], fps=30, lost=False, lostSeconds=0, frameSize='1280×720',
                     rebooting=False, cameraRestarting=False),
    dvrRuntime=Dvr(recording=False, canStart=True, elapsedText='', freeSpaceText='вільно 3,1 ГБ', lowSpace=False),
    broadcastRuntime=Broadcast(streaming=False, active=False, canStart=False, elapsedText='', status='', statusLevel='',
                               destinationSet=False, destinationMasked='', contentLabel='чисте відео камери', bitrateText='2,5 Мбіт/с'),
    controllerRuntime=Ctl(health='ready', summary='Пульт готовий', absent=False),
    controllerActions=Actions(via='script', channels=[1500] * 16,
                              actions=[{'name': 'Запис', 'assigned': True, 'channel': 7},
                                       {'name': 'Зум основного відео', 'assigned': False, 'channel': -1}]),
    station=Station(osdEnabled=True),
    preflightCheck=Preflight(problems=[], running=False),
    armBlock=ArmBlockFake(reason='', zone=''),
    videoFec=Fec(status={'state': 'ready', 'text': 'Авто · запас 12 % бітрейту · відновлено 37 пак.'}),
    setupScreen=SetupScreen(active=False),
    videoPresets=VP(busy=False, label='6'),
    extraWindows=Windows(windows=[{'open': True, 'kind': 'video', 'streamId': 'thermal', 'number': 2, 'name': 'Тепловізор', 'fps': 25},
                                  {'open': False, 'kind': 'video', 'streamId': '', 'number': 0, 'name': ''}],
                         sources=[{'id': 'thermal', 'channel': -1}]),
    groupServer=Group(serverPingMs=41),
    starlinkDish=Dish(control=SkyControl(targets=[{'side': 'drone'}], target='drone', actions=[{'key': 'skyMap', 'kind': 'button', 'title': 'Скинути мапу неба', 'button': 'Скинути', 'hint': 'Антена збере мапу заново', 'state': '', 'busy': False, 'locked': False, 'danger': False, 'result': '', 'reason': ''}]), available=True, status={'stateText': 'на зв’язку', 'latencyMs': 42, 'dropPct': 0.5, 'obstructedPct': 3.1, 'currentlyObstructed': False, 'downMbps': 85.3, 'upMbps': 12.4, 'alerts': ['антена перегріта, швидкість знижена'], 'alertsShort': ['гаряча, повільно']}, reason='', lastOutageCause='перешкода в небі (дерева, будівлі, корпус дрона)', safety={'blocked': False, 'text': '', 'progress': 0}, quality={}, events=[],
                     position={}, positionState={}, dishHeading=-1.0, droneHeading=-1.0, details={}, skyMap={'rows': 2, 'cols': 2, 'snr': [1.0, 0.1, -1.0, 0.8]}, skyReset={}, mount={}),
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
SP = make('SP', {'available': bool, 'auto': bool, 'shortLabel': str, 'presets': 'QVariantList', 'autoShare': 'QVariantMap', 'autoRows': 'QVariantList'},
          {'choose': ((str,), bool, lambda self, k: second_chosen.append(k) or True)})
second_chosen = []
props['secondPresets'] = SP(available=True, auto=False, shortLabel='Високий',
                            autoShare={'text': 'до 0,4 Мбіт/с · канал ділить з Кам 1, поступається першою'},
                            autoRows=[{'key': '1', 'title': 'Авто 1', 'details': '0,1…6 Мбіт/с', 'chosen': False},
                                      {'key': '2', 'title': 'Авто 2', 'details': '0,1…1,2 Мбіт/с · до 0,4 Мбіт/с · канал ділить з Кам 1, поступається першою', 'chosen': False}],
                            presets=[{'key': '2', 'name': 'Мінімум', 'size': '352x288', 'fps': 15, 'bitrateKbps': 100, 'active': False, 'nearest': ''},
                                     {'key': '7', 'name': 'Високий', 'size': '720x576', 'fps': 25, 'bitrateKbps': 4096, 'active': True, 'nearest': ''}])
Watch = make('Watch', {'graph': 'QVariantMap', 'longGraph': 'QVariantMap', 'history': 'QVariantMap', 'worsening': bool, 'trendText': str})
import math as _m
_long_delay = [None if 120 <= i < 130 else round(90 + 40 * _m.sin(i / 17) + (180 if 200 <= i < 215 else 0)) for i in range(300)]
props['linkWatch'] = Watch(history={'step': 5, 'span': 900, 'lost': [False, False, True, False], 'delay': [80.0, 90.0, None, 100.0],
                                    'loss': [0.0, 1.0, None, 0.5], 'kbps': [3000.0, 3200.0, None, 3100.0],
                                    'delay2': [95.0, 110.0, None, 120.0], 'loss2': [0.0, 4.0, None, 2.0], 'kbps2': [400.0, 420.0, None, 380.0]},
                           longGraph={'delay': _long_delay, 'lost': [120 <= i < 130 for i in range(300)], 'at': ['12:00:00'] * 300, 'bands': [150.0, 300.0]},
                           graph={'lost': [False, False, True, False], 'at': ['12:00:01', '12:00:02', '12:00:03', '12:00:04'],
                                  'loss': {'values': [0.0, 4.0, None, 12.0], 'levels': ['ok', 'warn', '', 'bad'], 'now': 12.0, 'level': 'bad'},
                                  'delay': {'values': [90.0, 200.0, None, 400.0], 'levels': ['ok', 'warn', '', 'bad'],
                                            'bands': [150.0, 300.0], 'normal': 145.0, 'spike': True},
                                  # The bar shows the network's ping alone (owner 2026-12-11), never the screen estimate.
                                  'ping': {'values': [90.0, 200.0, None, 400.0], 'levels': ['ok', 'warn', '', 'bad'],
                                           'bands': [100.0, 200.0], 'normal': 145.0, 'spike': True, 'now': 400.0, 'level': 'bad'},
                                  # Camera 2's own lines (owner 2026-12-16): blue beside camera 1's.
                                  'ping2': {'values': [110.0, 120.0, None, 130.0], 'levels': ['warn', 'warn', '', 'warn'], 'now': 130.0, 'level': 'warn'},
                                  'loss2': {'values': [0.0, 0.0, None, 1.0], 'levels': ['ok', 'ok', '', 'ok'], 'now': 1.0, 'level': 'ok'}},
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
# Owner (2026-12-16): only the graph — no big number on its right (each stream's row says its own delay now).
assert bar.findChild(QObject, 'latencyPulseNow') is None, 'the number on the right is gone'
# Owner (2026-12-11, «збільш його розмір»): the line ≈2× wider and the bar's full height.
_line = child(pulse, 'latencyPulseLine')
assert pulse.property('implicitWidth') >= 170 and _line.property('width') >= 90, _line.property('width')
assert pulse.property('height') >= bar.property('height') - 10 and _line.property('height') == pulse.property('height'), (pulse.property('height'), bar.property('height'))
assert pulse.property('width') == _line.property('width'), 'the graph alone'
# A narrow bar: a shorter line, still the graph; the bar stays one line.
bar.setProperty('width', 1000); app.processEvents()
assert _line.property('visible') and 90 <= _line.property('width') < 170 and pulse.property('implicitWidth') < 170
bar.setProperty('width', 1366); app.processEvents()
assert pulse.property('implicitWidth') >= 170
assert pulse.property('nowText') == '400 мс' and pulse.property('nowLevel') == 'bad' and pulse.property('spike')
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
assert pulse.property('nowLevel') == 'warn' and pulse.property('nowText') == '110 мс'
props['linkWatch']._v['graph'] = dict(_g, lost=[False, False, False, True], ping=dict(_g['ping'], values=[50.0, 50.0, 50.0, None], spike=False))
props['linkWatch'].changed.emit(); app.processEvents()
assert pulse.property('nowText') == 'обрив' and pulse.property('nowLevel') == 'bad'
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
assert bar.findChild(QObject, 'flightBarStreamCodec1') is None
# Owner (2026-12-16): each row its own delay now, «30 к/с · 4,3 Мбіт/с · 45 мс», lit by the chain's thresholds.
_d1 = child(bar, 'flightBarStreamDelay1')
assert _d1.property('text') == '400 мс' and _d1.property('level') == 'bad', _d1.property('text')
_l1 = child(bar, 'flightBarStreamLoss1')
assert _l1.property('visible') and _l1.property('text') == 'втрати 12 %' and _l1.property('level') == 'bad', _l1.property('text')
# Camera 2 (owner 2026-12-16): its own row — blue badge, its own delay, its own preset from its own menu.
_wins = props['extraWindows']._v['windows']
props['extraWindows']._v['windows'] = [dict(_wins[0], channel=1)] + _wins[1:]
props['extraWindows'].changed.emit(); app.processEvents()
from PySide6.QtGui import QColor as _QC
_badge2 = child(bar, 'flightBarStreamBadge2')
_c2, _c1 = _QC(_badge2.property('color')), _QC(child(bar, 'flightBarStreamBadge1').property('color'))
assert _c2.blue() > _c2.red() and _c2.blue() > _c2.green(), 'camera 2 is blue'
assert _c1.green() > _c1.red() and _c1.green() > _c1.blue(), 'camera 1 keeps its green'
_d2 = child(bar, 'flightBarStreamDelay2')
assert _d2.property('text') == '130 мс' and _d2.property('level') == 'warn', _d2.property('text')
assert not child(bar, 'flightBarStreamLoss2').property('visible'), '1 % is no problem: not shown'
assert child(bar, 'flightBarStreamPreset2').property('text') == 'Високий'
from PySide6.QtCore import QMetaObject
menu = child(bar, 'flightBarPresetMenu')
menu.setProperty('channel', 1)
QMetaObject.invokeMethod(menu, 'refresh')
items = menu.property('items')
items = items.toVariant() if hasattr(items, 'toVariant') else items
assert [i['key'] for i in items] == ['2', '7'] and [i['key'] for i in items if i['active']] == ['7'], items
assert 'поступається першою' in child(bar, 'flightBarPresetAuto2').property('text')
assert child(bar, 'flightBarPresetAuto').property('text') == 'Авто 1: 0,1…6 Мбіт/с'
# Owner (2026-12-17): camera 2's menu has its own «Налаштування» — its card in «Відеопотоки», not camera 1's window.
assert menu.property('hasSettings'), 'camera 2 has its settings too'
assert child(bar, 'flightBarPresetTitle').property('text') == 'Камера 2 · USB'
_opened2 = []
bar.openPresets.connect(lambda stream, name: _opened2.append(stream))
QMetaObject.invokeMethod(child(bar, 'flightBarPresetSettings'), 'triggered')
assert _opened2 == [2], _opened2
QMetaObject.invokeMethod(child(bar, 'flightBarPresetAuto'), 'triggered')
QMetaObject.invokeMethod(child(bar, 'flightBarPresetAuto2'), 'triggered')
assert second_chosen == ['1', '2'] and chosen == [], 'camera 2\'s menu never chooses the main camera\'s preset'
menu.setProperty('channel', 0)
props['extraWindows']._v['windows'] = _wins
props['extraWindows'].changed.emit(); app.processEvents()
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
_auto = child(bar, 'flightBarPresetAuto')
assert _auto.property('text') == 'Авто 1: 0,5…6 Мбіт/с · пінг до 150 мс', 'with its limits, no long dashes'
assert _auto.property('key') == '1' and not _auto.property('chosen'), 'the key that picks it: 1'
_auto2 = child(bar, 'flightBarPresetAuto2')
assert _auto2.property('text') == 'Авто 2: 0,1…1,2 Мбіт/с · пінг до 150 мс' and _auto2.property('key') == '2', 'owner 2026-12-17'
assert child(bar, 'flightBarPreset6').property('chosen') and child(bar, 'flightBarPreset6').property('title') == 'Середній'
assert child(bar, 'flightBarPresetTitle').property('text') == 'Камера 1'
assert menu.property('hasSettings'), 'camera 1: its settings at the bottom'
menu.setProperty('channel', -1)
assert not menu.property('hasSettings'), 'a stream the station cannot change: no settings'
menu.setProperty('channel', 0)
opened = []
bar.openPresets.connect(lambda stream, name: opened.append(stream))
QMetaObject.invokeMethod(child(bar, 'flightBarPresetSettings'), 'triggered')
assert opened == [1], opened
assert 'кодек H.265' in codec_hint()
assert 'жовте камера тримає інакше' in child(bar, 'flightBarStreamHint1').property('text'), 'not the preset size: said in the hint'
assert 'Мбіт/с) — тепловізор у кадрі — до 30 к/с' in child(bar, 'flightBarStreamHint1').property('text'), 'why the camera holds less, for a fixed preset too'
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
assert [(p['short'], p['level']) for p in _found if p['label'] == 'Батарея'] == [('Батарея: 3,40 В/банку', 'attention')]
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
# One event, one place (audit 2026-12-19): «Starlink оновлюється 25 %» forbids ARM, but only the Starlink tile speaks;
# «Зв’язок» and «Обладнання» keep their own colour (the link and the hardware are fine).
_own = (hw.property('level'), ln.property('level'), hw.property('value'))
props['starlinkDish']._v['safety'] = {'blocked': True, 'reason': 'updating', 'text': 'Оновлення Starlink 25%', 'short': 'оновлення 25%', 'progress': 25}
props['armBlock']._v['reason'] = 'Starlink: оновлення 25%'; props['armBlock']._v['zone'] = 'starlink'
props['armBlock'].changed.emit(); props['starlinkDish'].changed.emit(); app.processEvents()
assert _sl_block.property('level') == 'busy', 'an update is a process, not a fault'
assert (hw.property('level'), ln.property('level'), hw.property('value')) == _own, 'Обладнання and Зв’язок are not red'
_chip = child(bar, 'flightBarArmChip')
assert _chip.property('visible') and _chip.property('level') == 'attention', 'the station holds nothing here (no agent): amber'
assert any('Starlink: оновлення 25%' in str(o.property('text') or '') for o in _chip.findChildren(QObject)), 'the reason is in the chip hint'
props['starlinkDish']._v['safety'] = {'blocked': True, 'reason': 'faulted', 'text': 'Помилка оновлення Starlink', 'short': 'помилка', 'progress': 0}
props['starlinkDish'].changed.emit(); app.processEvents()
assert _sl_block.property('level') == 'problem', 'a failed update is red, on the Starlink tile only'
assert (hw.property('level'), ln.property('level')) == _own[:2]
props['armBlock']._v['reason'] = ''; props['armBlock']._v['zone'] = ''
props['armBlock'].changed.emit(); app.processEvents()
assert not _chip.property('visible'), 'no block, no chip'
props['starlinkDish']._v['safety'] = {'blocked': False, 'text': '', 'progress': 0}
props['starlinkDish'].changed.emit(); props['armBlock'].changed.emit(); app.processEvents()
# «Заборона арму» (owner, 2026-12-08): a critical problem = red «Обладнання» with the reason.
props['armBlock']._v['reason'] = 'відео втрачено'
props['armBlock'].changed.emit(); app.processEvents()
assert hw.property('level') == 'problem' and hw.property('value') == 'Відео втрачено', hw.property('value')
props['armBlock']._v['reason'] = ''
props['armBlock'].changed.emit(); app.processEvents()
assert hw.property('level') == before[0]
# The restart the station itself ordered (bench 2.1.44, bug 3): calm everywhere, ARM still held; then the real alarm.
def camera_restart(on, zone, reason):
    props['linkMonitor']._v.update(lost=True, lostSeconds=12, rebooting=on, cameraRestarting=on)
    props['armBlock']._v.update(reason=reason, zone=zone)
    bar.setProperty('linkLost', True)
    props['linkMonitor'].changed.emit(); props['armBlock'].changed.emit(); app.processEvents()
camera_restart(True, 'restart', 'камера перезавантажується')
link = bar.findChild(QObject, 'flightBarLink')
assert (hw.property('level'), hw.property('value')) == ('busy', 'Камера перезавантажується'), (hw.property('level'), hw.property('value'))
assert (link.property('level'), link.property('value')) == ('busy', 'камера перезавантажується'), (link.property('level'), link.property('value'))
chip = bar.findChild(QObject, 'flightBarArmChip')
assert chip.property('visible') and chip.property('level') != 'problem'
# Bench 2.1.45, bug 1: «обрив» and red numbers on the stream's row, and yellow «Немає ні відео, ні даних польотника» after
# the video was back but not yet the controller's data.
from PySide6.QtCore import Q_RETURN_ARG
_red = QColor(bar.property('red'))
def row1():
    fps, delay = child(bar, 'flightBarStreamFps1'), child(bar, 'flightBarStreamDelay1')
    return delay.property('text'), QColor(fps.property('color')) == _red, QColor(delay.property('color')) == _red
def words():
    return QMetaObject.invokeMethod(bar, 'sentence', Q_RETURN_ARG('QVariant'))
_tele, _alerted = bar.property('telemetry'), make('SeenAlerts', {'telemetrySeen': bool})(telemetrySeen=True)
_tele = _tele.toVariant() if hasattr(_tele, 'toVariant') else _tele
ctx.setContextProperty('flightAlerts', _alerted)
bar.setProperty('telemetry', {'connected': False}); app.processEvents()
assert row1()[0] != 'обрив' and not row1()[1], row1()
assert words() == '', words()
bar.setProperty('linkLost', False)
props['linkMonitor']._v.update(lost=False, rebooting=False); props['linkMonitor'].changed.emit(); app.processEvents()
assert words() == '', words()
props['linkMonitor']._v.update(cameraRestarting=False); props['linkMonitor'].changed.emit(); app.processEvents()
assert 'даних польотника' in words(), 'the restart is over: what is missing is said'
camera_restart(False, 'other', 'відео втрачено')
assert row1() == ('обрив', True, True), row1()
bar.setProperty('telemetry', _tele)
ctx.setContextProperty('flightAlerts', None); app.processEvents()
assert hw.property('level') == 'problem' and link.property('level') == 'problem', 'it did not come back: the real alarm'
props['linkMonitor']._v.update(lost=False, lostSeconds=0)
bar.setProperty('linkLost', False)
props['armBlock']._v.update(reason='', zone='')
props['linkMonitor'].changed.emit(); props['armBlock'].changed.emit(); app.processEvents()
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
assert child(cp, 'tileOutages').property('valueText') == '2', 'the bar’s count when the doctor has no list'
# 2026-12-09: «Обривів за політ: 4» over 2 rows — the count is the list's; more than 8 rows says how many more.
_o = {'time': '17:49:03', 'seconds': 1, 'side': 'камера', 'cause': ''}
cp2 = load('ConnectionPanel.qml', outages=4, outageList=[_o, _o])
# The approved design (2026-12-15): the outages are this flight's events, always listed (the newest three; all when unfolded).
assert child(cp2, 'connectionOutages').property('visible')
assert not child(cp2, 'connectionOutagesMore').property('visible')
assert child(cp2, 'tileOutages').property('valueText') == '2'
cp3 = load('ConnectionPanel.qml', outages=3, outageList=[_o] * 11)
assert child(cp3, 'tileOutages').property('valueText') == '11'
assert child(cp3, 'connectionOutagesMore').property('text') == 'і ще 8 раніше'
cp3.setProperty('diagOpen', True); app.processEvents()
assert child(cp3, 'connectionOutagesMore').property('text') == 'і ще 3 раніше', 'unfolded: eight rows'
assert not child(cp, 'connectionDiag').property('visible'), '«Для діагностики» is folded'
for gone in ('chartPing', 'chartFps', 'chartJitter', 'chartStarlink', 'connectionSummary'):
    assert cp.findChild(QObject, gone) is None, gone + ': the 60-s charts left with the design (the Starlink chart is in «Starlink»)'
# Owner 2026-12-09: a red bar over a green chain — the panel says why (the preflight link test's cause).
assert not child(cp, 'connectionPreflightCard').property('visible')
props['preflightCheck']._v['problems'] = [{'label': 'Зв’язок', 'text': 'відео зникало 6 с · перевіряю ще раз',
    'short': 'відео зникало 6 с', 'group': 'link', 'level': 'problem', 'detail': 'Краще не летіти. Відео зникало на 6 с за тест.'}]
props['preflightCheck'].changed.emit(); app.processEvents()
assert child(cp, 'connectionPreflightCard').property('visible')
assert child(cp, 'connectionPreflightCard').property('firstLine') == 'Зв’язок: відео зникало 6 с · перевіряю ще раз'
assert ln.property('value') == 'відео зникало 6 с', 'the bar: only the facts; «перевіряю ще раз» in the panel'
props['armBlock']._v['reason'] = 'Зв’язок: відео зникало 6 с · перевіряю ще раз'
props['armBlock'].changed.emit(); app.processEvents()
assert hw.property('value') == 'Зв’язок', 'the bar: the block in one word, the reason in the panel'
props['preflightCheck']._v['problems'] = []
props['preflightCheck'].changed.emit(); app.processEvents()
assert not child(cp, 'connectionPreflightCard').property('visible')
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
    out, stack = [], [chain_link(panel, key)]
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
# E3822A 2026-12-16: 30 kbit/s arrived and the row said «0,0 Мбіт/с» (read as «nothing»): under 1 Mbit/s in kbit/s.
for _value, _text in ((30, '30 кбіт/с'), (999.6, '1,0 Мбіт/с'), (4963, '5,0 Мбіт/с'), (3200, '3,2 Мбіт/с')):
    props['linkDoctor']._v['details'] = dict(props['linkDoctor']._v['details'], kbps=_value)
    props['linkDoctor'].changed.emit(); app.processEvents()
    assert kbps.property('text') == _text, (_value, kbps.property('text'))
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
# Except «Перезавантажити камеру», which the owner asked back here (2026-12-16; test_hardware_panel_qml).
for gone in ('cameraCheck', 'hardwareCameraReport', 'hardwarePrepareAgain',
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
# The camera row unfolds its numbers (the rebuilt window, 2026-12-15): H.265 · size · fps · speed.
hw.setProperty('cameraOpen', True); app.processEvents()
assert child(hw, 'hardwareCameraVideo').property('text') == 'H.265 · 1280×720 · 30 к/с · 3,2 Мбіт/с', child(hw, 'hardwareCameraVideo').property('text')
texts = value_texts(hw)
assert 'Камера' in texts, texts
assert child(hw, 'hardwareTileBattery').property('valueText') == '16,4', 'the voltage once: in its tile'
assert hw.findChild(QObject, 'hardwarePower') is None and hw.findChild(QObject, 'hardwareDiag') is None, 'no «Для діагностики»'
# Owner (2026-12-02): the network and the link moved to «Зв’язок»; «Обладнання» is the hardware only.
for gone in ('hardwareLink', 'hardwareInternet', 'hardwareZeroTier', 'hardwareStarlinkDish', 'hardwareNetworkDetails', 'hardwareStarlink'):
    assert hw.findChild(QObject, gone) is None, gone
# Owner (2026-12-02): groups, one line each, no «Перевірити зараз», «Шукати знову» or «Сховати справне».
for gone in ('hardwareShowOk', 'hardwareCheckNow', 'fcLinkSearch'):
    assert hw.findChild(QObject, gone) is None, gone
hw.setProperty('cameraOpen', False); app.processEvents()
assert child(hw, 'hardwareCamera').property('visible') and hw.property('cameraOpen') is False, 'a row unfolds its numbers on a click'
child(hw, 'hardwareCamera').toggled.emit(); app.processEvents()
assert hw.property('cameraOpen') is True
assert hw.findChild(QObject, 'fcLinkMore') is None and hw.findChild(QObject, 'cameraHealthMore') is None, 'no hidden «⋯» menus'
# «Пульт» left the flight bar: its row in «Обладнання» opens the sticks and switches; the flight controller's row its own.
assert bar.findChild(QObject, 'flightBarController') is None, '«Пульт» is not on the bar'
opened = []
hw.openController.connect(lambda: opened.append(1))
child(hw, 'hardwareRadioRow').activated.emit()
assert opened == [1]
child(hw, 'hardwareFcRow').toggled.emit(); app.processEvents()
assert opened == [1] and hw.property('fcOpen') is True, '«Польотник» unfolds its own data, not the radio'
hw.setProperty('fcOpen', False); app.processEvents()
assert hw.property('radioValue').startswith('готовий'), hw.property('radioValue')
# R2 idea 6: the camera's software, the firmware updated by one press.
sw = child(hw, 'hardwareCameraSoftware')
assert sw.property('text') == 'OpenIPC fpv 2.6.11.25', sw.property('text')
# Our firmware (2026-12-07: «версію ще не прочитано» there): its own version from /etc/os-release.
props['cameraFeatures']._v['softwareText'] = 'Uhiles 0.2.1 · перевірена'
props['cameraFeatures'].changed.emit(); app.processEvents()
sw = child(hw, 'hardwareCameraSoftware')  # the model changed: the rows are made anew
assert sw.property('text') == 'Uhiles 0.2.1 · перевірена', sw.property('text')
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
assert _diag and any(r.property('label') == 'DNS' for r in _diag), 'DNS in the diagnostics'
assert any(r.property('label') == 'Станція' and r.property('text') == 'захист від втрат 12 %' for r in _diag), [(r.property('label'), r.property('text')) for r in _diag]
cp.setProperty('diagOpen', False)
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
from PySide6.QtQuick import QQuickWindow
# Five path chips in a narrow window: an even grid of three a row, never a lone chip below (owner 2026-12-16).
grid_items = [{'key': k, 'label': t, 'obj': 'chipT_' + k} for k, t in (('auto', 'Авто'), ('wg', 'WireGuard'), ('lan', 'Локальна'), ('st', 'Адреса станції'), ('v6', 'IPv6'))]
for grid_w, grid_rows in ((120, 2), (900, 1)):
    grid_sw = load('ChipSwitcher.qml', width=grid_w, items=grid_items)
    grid_cwin = QQuickWindow(); grid_cwin.resize(grid_w, 120); grid_sw.setParentItem(grid_cwin.contentItem()); grid_cwin.show()  # a Row is laid out in a window
    for _ in range(20): app.processEvents()
    grid_chips = [c for c in grid_sw.childItems() if str(c.objectName()).startswith('chipT_')]
    assert len({round(c.y()) for c in grid_chips}) == grid_rows if grid_rows == 1 else len({round(c.y()) for c in grid_chips}) >= grid_rows, (grid_w, [(c.x(), c.y(), c.width()) for c in grid_chips])
    assert all(c.x() + c.width() <= grid_w for c in grid_chips), grid_w
    if grid_rows == 2:
        assert len({round(c.width()) for c in grid_chips}) == 1, 'equal cells'
sl = load('StarlinkPanel.qml')
app.processEvents()
from PySide6.QtQuick import QQuickItem
def named(root, name):
    out, stack = [], [root]
    while stack:
        it = stack.pop()
        if it.objectName() == name:
            out.append(it)
        stack.extend(it.childItems())
    return out
def tree_texts(item):
    out = [item.property('text')]
    for c in item.childItems():
        out += tree_texts(c)
    return out
# Owner (2026-12-15, approved design 3-starlink-full.html): the verdict, eight numbers, four charts, the cards.
assert child(sl, 'starlinkState').property('text') == 'Антена на зв’язку · летіти можна', 'the verdict title'
assert child(sl, 'starlinkAdvice').property('text').startswith('Антена перегріта, швидкість знижена · небо чисте'), child(sl, 'starlinkAdvice').property('text')
assert sl.property('statusText') == 'На зв’язку · антена перегріта, швидкість знижена', 'the state and the reason, as before'
assert sl.property('adviceText').startswith('Летіти можна. Дайте антені охолонути')
assert sl.property('statusLevel') == 'attention'
_tiles = sl.property('tiles').toVariant()
assert [t['label'] for t in _tiles] == ['Якість', 'Затримка антени', 'Втрати', 'Обриви', 'Вниз', 'Вгору', 'Температура', 'Живлення'], _tiles
assert _tiles[6]['value'] == 'гаряча', 'the dish says only hot / not hot, never degrees'
assert child(sl, 'starlinkHeader') is not None and child(sl, 'starlinkTitle').property('text') == 'Starlink'
assert sl.findChild(QObject, 'starlinkRow') is None, 'the link, video and control are not in the Starlink menu'
assert not [t for t in tree_texts(sl) if '2001:db8' in str(t)], 'no raw address in Starlink: it is in «Зв’язок» → «IPv6 камери» (2026-12-12)'
assert child(sl, 'starlinkFacts').property('visible') is True, 'every reading the dish gives, «—» for the rest'
assert child(sl, 'starlinkSkyMap').property('visible') is True, 'the sky map from the dish'
for _chart in ('starlinkChartQuality', 'starlinkChartLatency', 'starlinkChartDown', 'starlinkChartUp'):
    assert child(sl, _chart).property('capacity') == 180, _chart
# The quality line falls back to the 5-minute series until the dish's 15-minute history comes.
props['starlinkDish']._v['quality'] = {'pct': 96, 'series': [{'q': 100}, {'q': 40, 'blocked': True}, {'q': 80}, {'q': 100}], 'downMbps': 3.37, 'upMbps': 0.22, 'mb': 134.6}
props['starlinkDish'].changed.emit(); app.processEvents()
assert [round(v) for v in child(sl, 'starlinkChartQuality').property('values').toVariant()] == [100, 40, 80, 100]
assert child(sl, 'starlinkQualityPct').property('text') == '96' and child(sl, 'starlinkBigValueLatency').property('text') == '42'
assert child(sl, 'starlinkBigValueDown').property('text') == '85' and child(sl, 'starlinkBigValueUp').property('text') == '12'
# A failed self-test is never «усе гаразд» (owner 2026-12-16): the card turns amber with the verdict.
props['starlinkDish']._v['details'] = {'selfTest': 'failed'}
props['starlinkDish'].changed.emit(); app.processEvents()
assert sl.property('statusLevel') == 'attention' and sl.property('stateWord') == 'є зауваження', sl.property('stateWord')
props['starlinkDish']._v['details'] = {}
props['starlinkDish'].changed.emit(); app.processEvents()
# The dish's outage list: a row each (the 8 newest), the last one in «Стан».
props['starlinkDish']._v['events'] = [{'time': f'13:0{i}:00', 'text': f'обрив {i}', 'kind': 'outage', 'seconds': 0.5, 'side': 'Starlink'} for i in range(7)]
props['starlinkDish'].changed.emit(); app.processEvents()
assert len(named(child(sl, 'starlinkEvents'), 'starlinkEventRow')) == 7
# The events stand right under the route card and inside their own card (owner 2026-12-16: an empty gap, times on the edge).
assert [r['k'] for r in sl.property('routeRows').toVariant()] == ['Пінг до станції Starlink'], 'no rows that are always «—»'
# 192.168.100.1 is the dish's own address, not the router's (2.1.32 bench: «Підключено до роутера: 192.168.100.1»).
_diag_k = [r['k'] for r in sl.property('diagRows').toVariant()]
assert 'Адреса антени' in _diag_k and 'Кабель до роутера' in _diag_k and 'Підключено до роутера' not in _diag_k, _diag_k
from PySide6.QtCore import QPointF
for _w in (420, 640):
    sl.setProperty('width', _w); sl.setProperty('height', 2000)
    for _ in range(5): app.processEvents()
    _route, _events = child(sl, 'starlinkRouteCard'), child(sl, 'starlinkEvents')
    _gap = _events.mapToItem(sl, QPointF(0, 0)).y() - _route.mapToItem(sl, QPointF(0, 0)).y() - _route.height()
    assert 0 <= _gap <= 10, (_w, _gap)
    assert _route.height() < 90, (_w, _route.height())
    for _row in named(_events, 'starlinkEventRow'):
        _at = _row.mapToItem(_events, QPointF(0, 0))
        assert _at.x() >= 10 and _at.x() + _row.width() <= _events.width() - 9, (_w, _at.x(), _row.width(), _events.width())
        assert _at.y() + _row.height() <= _events.height(), (_w, _at.y(), _events.height())
assert sl.property('stateRows').toVariant()[-1] == {'k': 'Останній обрив', 'v': '13:00 · 0,5 с'}, sl.property('stateRows').toVariant()[-1]
# The sky map is always shown (no fold); its numbers and the angle are rows.
assert child(sl, 'starlinkSkyBody').property('visible') and child(sl, 'starlinkMountText').property('text') == 'не визначено · 0 з 40'
from PySide6.QtCore import QPointF as _P
from PySide6.QtQuick import QQuickWindow
_sky = child(sl, 'starlinkSkyMap')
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
    assert _sky.property('width') > _w / 2 - 40, (_w, _sky.property('width'))
    _reset = named(_sky, 'starlinkActionButton-skyMap')
    assert _reset and _reset[0].property('visible'), 'the reset button stands in the sky map card'
    _p = _reset[0].mapToItem(_sky, _P(0, 0))
    assert _p.y() + _reset[0].property('height') <= _sky.property('height'), 'inside the card'
    for _ in range(10): app.processEvents()
    _win.grabWindow()  # a Flow lays out on the next frame
    for _card in ('starlinkSkyMap', 'starlinkStatus', 'starlinkBigNumbers', 'starlinkEvents', 'starlinkFacts'):
        assert inside_card(child(sl, _card)) == [], (_w, _card, inside_card(child(sl, _card)))
# After «Скинути мапу» the old map is gone at once: an empty disc and «заповнює заново»; the card stays (with its
# button) although the dish has no map yet; a dish that still sends the old map is told honestly.
_d = _dishes[0]
assert not child(sl, 'starlinkSkyResetText').property('visible')
_d._v['skyMap'] = {}; _d._v['skyReset'] = {'state': 'waiting', 'text': 'Мапу неба скинуто. Антена заповнює мапу заново…'}
_d.changed.emit()
for _ in range(5): app.processEvents()
assert _sky.property('visible') is True, 'the card stays while the map is empty after a reset'
assert child(sl, 'starlinkSkyResetText').property('visible') and 'заповнює мапу заново' in child(sl, 'starlinkSkyResetText').property('text')
assert named(_sky, 'starlinkActionButton-skyMap'), 'the reset button is still there'
_d._v['skyReset'] = {'state': 'stale', 'text': 'Антена ще віддає стару мапу: скидання не підтвердилось.'}
_d.changed.emit(); app.processEvents()
assert 'ще віддає стару мапу' in child(sl, 'starlinkSkyResetText').property('text')
_d._v['skyReset'] = {}; _d._v['skyMap'] = {'rows': 2, 'cols': 2, 'snr': [1.0, 0.1, -1.0, 0.8]}
_d.changed.emit(); app.processEvents()
assert not child(sl, 'starlinkSkyResetText').property('visible')
# The dish on the drone (owner 2026-12-16): the arrow and the words follow «Кут до носа», clockwise = to the right.
# The map and the drone stand still; with no angle yet there is no arrow.
_arrow, _words = child(sl, 'starlinkDishArrow'), child(sl, 'starlinkDishWords')
assert _arrow.property('visible') is False and _words.property('text') == 'Поворот Starlink ще не визначено'
for _angle, _turn, _text in ((0, 0, 'Starlink дивиться по носу дрона'),
                             (35, 35, 'Starlink повернутий на 35° праворуч від носа'),
                             (325, 325, 'Starlink повернутий на 35° ліворуч від носа'),  # −35°: the station keeps it as 325
                             (180, 180, 'Starlink повернутий на 180° — назад, до хвоста')):
    _d._v['mount'] = {'angle': _angle, 'source': 'manual'}; _d.changed.emit(); app.processEvents()
    assert _words.property('text') == _text, (_angle, _words.property('text'))
    assert _arrow.property('visible') is (_turn >= 0), _angle
    if _turn >= 0:
        assert round(_arrow.property('rotation')) == _turn, (_angle, _arrow.property('rotation'))
        assert child(sl, 'starlinkSkyCanvas').property('rotation') == 0, 'the map stands still'
# «Позиція» (owner 2.1.31: «немає» over real coordinates): the header is the position's own state, not the GPS fix.
_status = _d._v['status']
_d._v['status'] = dict(_status, gpsValid=False, gpsSats=5, gpsInhibited=True)
_d._v['position'] = {'lat': 48.5, 'lon': 35.0, 'alt': 120.0, 'sigmaM': 0.33, 'source': 5}
_d._v['positionState'] = {'word': 'є · від Starlink', 'level': 'ok', 'source': 'супутники Starlink'}
_d._v['dishHeading'] = 330.0; _d._v['droneHeading'] = 299.0
_d.changed.emit(); app.processEvents()
_pos = sl.property('posState')  # a QJSValue or already a dict, by the PySide version
assert getattr(_pos, 'toVariant', lambda: _pos)()['word'] == 'є · від Starlink'
_rows = {r['k']: r['v'] for r in sl.property('positionRows').toVariant()}
assert _rows['Джерело'] == 'супутники Starlink' and _rows['Точність'] == '±0,3 м', _rows
assert _rows['Супутники GPS'] == '5 · GPS вимкнено («Ігнорувати GPS»)', _rows
_rows = {r['k']: r['v'] for r in sl.property('attitudeRows').toVariant()}
assert _rows['Азимут'] == '330°' and _rows['Курс дрона'] == '299° · з антени', _rows
_d._v['status'] = _status; _d._v['position'] = {}; _d._v['positionState'] = {}
_d.changed.emit(); app.processEvents()
import os as _os
_d._v['mount'] = {'angle': int(_os.environ.get('STARLINK_ANGLE', '35')), 'source': 'manual'}; _d.changed.emit(); app.processEvents()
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
assert child(_cp, 'connectionTitle').property('text') == 'Зв’язок', 'the path is in the verdict and the chips'
_verdict = child(_cp, 'connectionVerdict').property('text')
assert _verdict == 'Проблема: інтернет ПК: немає' and child(_cp, 'connectionHeadline').property('level') == 'bad', _verdict
assert child(_cp, 'connectionVerdictLine').property('text') != ''
_vals = {n: child(_cp, n).property('valueText') for n in ('tileDelay', 'tileLoss', 'tileOutages')}
assert _vals['tileDelay'] == '129' and _vals['tileOutages'] == '2' and _vals['tileLoss'] == '2,5', _vals
_boxes = [chain_link(_cp, k) for k in ('camera', 'channel', 'internet', 'pc')]
assert [b.property('value') for b in _boxes][1] != '' and all(len(b.property('value')) <= 16 for b in _boxes), [b.property('value') for b in _boxes]
assert child(_cp, 'latencyChart').property('visible') and child(_cp, 'lossChart').property('visible'), 'the delay and the loss, 15 minutes'
# Owner 2026-12-16: camera 2's own line, blue, on the delay, loss and bitrate charts; its value now beside camera 1's.
for _name, _now2 in (('latencyChart', 'Кам 2 120'), ('lossChart', 'Кам 2 2,0'), ('bitrateChart', 'Кам 2 0,4')):
    _ch = child(_cp, _name)
    assert _ch.property('visible') and _ch.property('hasSecond'), _name
    assert child(_ch, 'chartNow2').property('text') == _now2, (_name, child(_ch, 'chartNow2').property('text'))
    assert child(_ch, 'chartNow').property('text').startswith('Кам 1 '), _name
assert child(_cp, 'bitrateChart').property('values').toVariant()[-1] == 3.1, 'Mbit/s'

_rows = [i for i in _items(child(_cp, 'connectionOutages')) if i.objectName() == 'connectionOutageRow']
keep.append(_rows)
assert len(_rows) == 2
for _w in (576, 406):
    _cp.setProperty('width', _w); _cp.setProperty('height', 1300)
    _cp.setProperty('openKey', 'channel')
    for _ in range(10): app.processEvents()
    _win.grabWindow()
    for _name in ('connectionHeadline', 'connectionTiles', 'connectionChain', 'latencyChart', 'connectionOutages'):
        _card = child(_cp, _name)
        assert inside_card(_card) == [], (_w, _name, inside_card(_card))
    assert len({round(child(_cp, n).property('width')) for n in ('tileDelay', 'tileLoss', 'tileOutages')}) == 1, 'three equal tiles a row'
    assert _cp.findChild(QObject, 'tileFps') is None, 'fps lives in «Обладнання»'
if _os.environ.get('CONNECTION_SHOT'):
    _cp.setProperty('width', 576); _cp.setProperty('height', 1180); _win.resize(640, 1230)
    _cp.setProperty('openKey', 'channel'); _cp.setProperty('diagOpen', False)
    for _ in range(30): app.processEvents()
    _win.grabWindow().save(_os.environ['CONNECTION_SHOT'])
_cp.setProperty('openKey', ''); _cp.setProperty('visible', False); sl.setProperty('visible', True); app.processEvents()
_sky.setProperty('open', False); app.processEvents()
_hw_rows = [r['v'] for r in hw.property('cameraRows').toVariant()]
assert hw.findChild(QObject, 'fcLinkPort') is None, 'no port by hand at all (owner 2026-12-10)'
assert 'звук грає' in _hw_rows, 'the camera microphone (Uhiles 0.2.8+, owner 2026-12-09): the «Звук» line'

# Setting up the flight screen: no simulation (owner, 2026-12-05) — the panels show the real camera's state.
props['setupScreen']._v['active'] = True
props['setupScreen'].changed.emit(); app.processEvents()
assert child(bar, 'setupOsd').property('visible'), 'the OSD settings on the bar'
# Nothing of a drone without a drone (owner 2026-12-23): only the settings and «Вийти».
for _gone in ('flightBarStreams', 'flightBarLatency', 'flightBarLink', 'flightBarHardware', 'dvrToggle', 'broadcastToggle'):
    assert not child(bar, _gone).property('visible'), _gone
assert child(bar, 'flightBarLeave').property('visible')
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

# The three state tiles are one size whatever they say (owner 2026-12-16: «зменш розміри плиток, зроби їх однаковими
# по розміру»): a long value is cut with «…» (the whole of it in the hint), «(+N)» stays seen, no Starlink = the same size.
from PySide6.QtQuick import QQuickWindow as _QW
_tiles_win = _QW(); _tiles_win.resize(1600, 60)
bar.setProperty('parent', _tiles_win.contentItem()); _tiles_win.show()
def tiles():
    return [child(bar, n) for n in ('flightBarLink', 'flightBarStarlinkStatus', 'flightBarHardware')]
def sizes():
    app.processEvents()
    return {(t.property('width'), t.property('height')) for t in tiles() if t.property('visible')}
def text_of(tile, name):
    return next(o for o in tile.findChildren(QObject) if o.objectName() == name)
def settled(text, truncated):
    # A layout gives a Text its new width only when the window is polished, some milliseconds later: right after one
    # processEvents() the width is still the previous word's (CI flake: ('flightBarStarlinkStatus', 'треба рестарт')).
    # Wait for the layout; a word that really does not fit stays cut and fails after the 3 s.
    import time
    end = time.monotonic() + 3
    app.processEvents()
    while text.property('truncated') != truncated and time.monotonic() < end:
        time.sleep(0.01)
        app.processEvents()
    return text.property('truncated') == truncated
# The words the bar itself puts into the three tiles are never cut at the laptop's 1366 px (audit 2026-12-19: «Starlink:
# оновлення …», «ARM заборонено: sta…» were): the tile's value fits, whatever the cause (the link tile's own «дрон · сервер»
# line is cut by design, its whole text is in the hint).
bar.setProperty('width', 1366)
_link, _dish, _hard = tiles()
for _tile, _words in ((_dish, ('оновлення 25%', 'перезапуск', 'треба рестарт', 'помилка', 'на зв’язку')),
                      (_hard, ('Відео втрачено', 'Батарея', 'Камера', 'Зв’язок', 'Польотник', 'усе працює')),
                      (_link, ('дрон 58 мс',))):
    for _word in _words:
        _tile.setProperty('value', _word); app.processEvents()
        _v = text_of(_tile, 'infoValue')
        if _v.property('implicitWidth') > 20:  # real fonts only
            assert settled(_v, False), (_tile.objectName(), _word)
for width in (1600, 1000):
    bar.setProperty('width', width)
    link, dish, hard = tiles()
    link.setProperty('value', 'дрон 3 мс')
    hard.setProperty('value', 'усе працює')
    calm = sizes()
    assert len(calm) == 1, (width, calm)
    link.setProperty('value', 'Через WireGuard — дрон 3 мс · сервер тут, а ще дуже довгий хвіст тексту')
    hard.setProperty('value', 'камера гаряча 85 °C, дуже довгий опис проблеми (+3)')
    dish.setProperty('value', 'на зв’язку · 100%')
    assert sizes() == calm, (width, sizes(), calm)
    w, h = calm.pop()
    assert w <= 190 and h <= 44, ('compact', w, h)
    assert text_of(hard, 'infoTail').property('text') == ' (+3)'
    # Cut or not needs real fonts (here a test machine without them may give every text 1 px).
    if width >= 1100 and text_of(hard, 'infoValue').property('implicitWidth') > 20:
        assert text_of(hard, 'infoTail').property('visible') and text_of(hard, 'infoTail').property('text') == ' (+3)'
        assert settled(text_of(hard, 'infoValue'), True), 'the long value is cut inside the tile'
        assert hard.property('cutText').startswith(' Повністю: Обладнання — камера гаряча 85 °C'), hard.property('cutText')
        hint = [o.property('text') for o in hard.findChildren(QObject) if 'HoverHint' in o.metaObject().className()]
        assert hint and hint[0].endswith('Повністю: Обладнання — ' + hard.property('value') + '.'), 'the whole text in the hint'
    for t in tiles():
        assert min(o.property('font').pixelSize() for o in t.findChildren(QObject)
                   if o.metaObject().className() == 'QQuickText' and o.property('visible')) >= 12, 'no font under 12 px (#677)'
    dish.setProperty('visible', False)
    assert sizes() == {(w, h)}, 'no Starlink: the others keep their size'
    dish.setProperty('visible', True)
    hard.clicked.emit(); link.clicked.emit(); app.processEvents()

# A click on the delay graph opens «Графіки потоків» (owner 2026-12-16); the hand and «Більше графіків» say so.
from PySide6.QtCore import Qt as _Qt
bar.setProperty('width', 1600); _tiles_win.resize(1600, 60)
for _ in range(20): app.processEvents()
charts = []
bar.openCharts.connect(lambda: charts.append('charts'))
pulse = child(bar, 'flightBarLatency')
# The graph's own tap handler (a real mouse click is not reliable on a headless CI screen).
from PySide6.QtGui import QEventPoint as _EP
_tap = [o for o in pulse.findChildren(QObject) if o.metaObject().className() == 'QQuickTapHandler'][0]
_tap.tapped.emit(_EP(), _Qt.LeftButton)
for _ in range(10): app.processEvents()
assert charts == ['charts'], charts
_area = [o for o in pulse.findChildren(QObject) if o.metaObject().className() == 'QQuickMouseArea'][0]
assert _area.property('cursorShape') == _Qt.PointingHandCursor
_tip = [o for o in pulse.findChildren(QObject) if o.objectName() == 'latencyPulseTip'][0]
_lines = _tip.property('text').split('\n')
assert len(_lines) == 3, _lines  # 2.1.36 bench: a small three-line tip, not six
assert 'натисніть' in _lines[2] and 'зелена' in _lines[1], _lines
# Audit «empty band»: nothing measured yet — no empty strip in the bar.
pulse.setProperty('graph', {}); app.processEvents()
assert pulse.property('empty') and not pulse.property('visible')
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
    assert "anchors.margins" not in (root / "StarlinkPopup.qml").read_text(encoding="utf-8") and "sheetWidth: 760" in (
        root / "StarlinkPopup.qml"
    ).read_text(encoding="utf-8")


def test_starlink_window_scroll_stops_at_the_end():
    # 2.1.32 bench: the wheel ran past «Скопіювати звіт» into an empty band that sprang back.
    text = (Path(__file__).resolve().parent / "StarlinkPanel.qml").read_text(encoding="utf-8")
    assert "scroll.contentItem.boundsBehavior = Flickable.StopAtBounds" in text
