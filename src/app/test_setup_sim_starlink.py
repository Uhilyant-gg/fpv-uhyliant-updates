"""«Польотний екран з симуляцією», group Starlink: every Starlink place agrees with the scenarios.

«Перешкода в небі» and «Оновлення антени» (alone, together, with others) and the plain simulation: the
panel, the OSD tiles, the flight bar, the take-off ban, «Зв’язок» and the map read one and the same dish.
"""

import os
import subprocess
import sys
from pathlib import Path

import link_advice
import simulation
import starlink_dish
from link_doctor import SIDE_BY_STARLINK
from setup_sim import DISH_MOUNT_DEG, OBSTRUCTED_CAUSE, SetupSimRuntime
from starlink_runtime import StarlinkRuntime
from starlink_safety import StarlinkUpdateGate


def _sim(now=None, wall=None):
    now = now if now is not None else [100.0]
    sim = SetupSimRuntime(clock=lambda: now[0], wall=(lambda: wall[0]) if wall else (lambda: 1_700_000_000.0))
    sim.start()
    return sim, now


def _dish(sim):
    dish = StarlinkRuntime(devices=None, connections=None, shell_for=None, run_async=False)
    simulation.wire(sim, {'starlinkDish': dish})()
    return dish


def test_the_plain_simulation_shows_a_healthy_dish_everywhere():
    sim, now = _sim()
    now[0] += 30
    sim._tick()
    dish = _dish(sim)
    status, safety, quality = dish.status, dish.safety, dish.quality
    assert dish.available and status['stateText'] == 'на зв’язку' == sim.starlinkText
    assert not status['currentlyObstructed'] and status['snrAboveNoise'] and status['alerts'] == []
    assert not safety['blocked'] and safety['text'] == '' and safety['progress'] == 0
    assert status['softwareUpdateText'] == starlink_dish.SOFTWARE_UPDATE_TEXT[status['softwareUpdateState']]
    assert starlink_dish.warning(status) == '', 'the link doctor hears nothing from the dish'
    assert sim.values('linkDoctor')['code'] != 'starlink'
    assert not any(p['blocked'] for p in quality['series']) and quality['pct'] >= 90
    assert quality['series'][-1]['ms'] == status['latencyMs'], 'the graph ends where the panel stands'
    # One traffic: the panel's facts, the OSD tile and the panel's traffic line.
    assert (quality['downMbps'], quality['upMbps']) == (status['downMbps'], status['upMbps'])
    assert 3.5 < status['upMbps'] < 5, 'the video goes up to the satellite'
    # The «Останній обрив» line names the newest outage of «Зв’язок» (the dish worked then).
    newest = sim.values('linkDoctor')['outages'][-1]
    assert dish.lastOutageCause == newest['cause'] and SIDE_BY_STARLINK[newest['cause']] == newest['side']
    sim.stop()
    assert not dish.simulating and dish.status == {} and not dish.available, 'the real dish again'


def test_the_dish_flies_with_the_drone():
    sim, now = _sim()
    for _ in range(3):
        now[0] += 7
        sim._tick()
        dish = _dish(sim)
        tel = sim.telemetry
        # The map: the dish's own place is the drone's, its heading (less the mount angle) the drone's.
        assert (
            abs(dish.position['lat'] - tel['latitude']) < 1e-6 and abs(dish.position['lon'] - tel['longitude']) < 1e-6
        )
        assert abs(dish.droneHeading - tel['heading']) <= 1
        assert abs((dish.dishHeading - dish.droneHeading) % 360 - DISH_MOUNT_DEG) < 0.2
        assert dish.mount['angle'] == DISH_MOUNT_DEG
        status = dish.status
        assert status['dishYawDeg'] == status['azimuthDeg'] == dish.dishHeading
        assert abs(status['tiltDeg'] - (abs(tel['roll']) ** 2 + abs(tel['pitch']) ** 2) ** 0.5) < 0.2
        assert status['elevationDeg'] == round(90 - status['tiltDeg'])
    # Without the flight controller's GPS the dish still knows where it is (the map's fallback).
    sim.toggleScenario('gpsLost')
    dish = _dish(sim)
    assert sim.telemetry['latitude'] is None and dish.position['lat'] is not None and dish.droneHeading >= 0


def test_obstruction_agrees_in_every_place():
    sim, now = _sim(wall=[1_700_000_000.0])
    now[0] += 200
    sim._tick()
    sim.toggleScenario('obstruction')
    now[0] += 40
    sim._tick()
    dish = _dish(sim)
    status, quality = dish.status, dish.quality
    # The panel, the OSD tiles and «Зв’язок» read these: the state, the sky, the signal.
    assert status['currentlyObstructed'] and status['obstructedPct'] == 14.0 and not status['snrAboveNoise']
    assert sim.starlinkText == status['stateText'] == 'перешкода в небі', 'the flight bar says what the panel says'
    assert not dish.safety['blocked'], 'an obstruction does not ban the take-off'
    # The sky map shows the blocked sector.
    assert min(v for v in dish.skyMap['snr'] if v >= 0) < 0.35
    # The 5-minute graph: blocked only since the scenario was switched on (40 s = 8 or 9 points), the
    # flight bar's % from the same points.
    blocked = [p['blocked'] for p in quality['series']]
    assert blocked[-1] and not blocked[0] and 8 <= sum(blocked) <= 9 and blocked == sorted(blocked)
    assert quality['pct'] == round(sum(p['q'] for p in quality['series'][-12:]) / 12) and quality['pct'] < 90
    assert all(p['drop'] == status['dropPct'] for p in quality['series'] if p['blocked'])
    assert quality['series'][-1]['ms'] == status['latencyMs']
    # The link doctor's verdict: the station's own words for the dish's warning.
    doctor = sim.values('linkDoctor')
    assert doctor['code'] == 'starlink' and doctor['text'] == starlink_dish.warning(status)
    # «Зв’язок»: the newest outage is the obstruction, on the dish's side, as the panel's «Останній обрив».
    newest = doctor['outages'][-1]
    assert newest['cause'] == OBSTRUCTED_CAUSE == dish.lastOutageCause and newest['side'] == 'тарілка'
    assert newest['time'] == __import__('time').strftime('%H:%M:%S', __import__('time').localtime(1_700_000_000.0 - 40))
    assert any('Starlink' in tip for tip in doctor['advice'])
    # With «Втрати пакетів» too: the loss wins the verdict, the advice still names the dish (two of its outages).
    sim.toggleScenario('loss')
    doctor = sim.values('linkDoctor')
    assert doctor['code'] == 'loss' and any('Starlink' in tip for tip in doctor['advice'])
    assert doctor['advice'] == link_advice.advice(
        doctor['code'], doctor['details'], doctor['outages'], 'starlink', doctor['delaySplit'] or None
    )
    assert _dish(sim).status['dropPct'] == 6.0 and _dish(sim).lastOutageCause == OBSTRUCTED_CAUSE
    # Switched off: healthy again everywhere.
    sim.clearScenarios()
    dish = _dish(sim)
    assert not dish.status['currentlyObstructed'] and dish.lastOutageCause != OBSTRUCTED_CAUSE
    assert sim.values('linkDoctor')['outages'][-1]['cause'] != OBSTRUCTED_CAUSE
    assert not any(p['blocked'] for p in dish.quality['series'])


def test_the_dish_update_bans_the_take_off_with_one_percent():
    sim, now = _sim()
    sim.toggleScenario('dishUpdate')
    now[0] += 24
    sim._tick()
    dish = _dish(sim)
    status, safety = dish.status, dish.safety
    # The banner, the flight bar and the OSD tile show safety['text']; the panel shows the progress row.
    assert safety['blocked'] and safety['progress'] == 40 == status['softwareUpdateProgress']
    assert safety['text'] == 'Оновлення Starlink 40%'
    assert safety == StarlinkUpdateGate(lambda: 0).observe(True, status), 'the station’s own rule'
    assert status['softwareUpdateState'] in (2, 3, 4), 'the panel shows «Прогрес» for these states only'
    assert status['softwareUpdateText'] == starlink_dish.SOFTWARE_UPDATE_TEXT[status['softwareUpdateState']]
    now[0] += 60
    sim._tick()
    assert _dish(sim).safety['text'] == 'Оновлення Starlink 100%'
    # Together with an obstruction: both are shown, the ban wins the flight bar.
    sim.toggleScenario('obstruction')
    dish = _dish(sim)
    assert dish.safety['blocked'] and dish.status['currentlyObstructed'] and dish.lastOutageCause == OBSTRUCTED_CAUSE
    # Switched off: the ban ends at once (a scenario, not a real dish that must stay stable for a minute).
    sim.toggleScenario('dishUpdate')
    dish = _dish(sim)
    assert not dish.safety['blocked'] and dish.status['softwareUpdateProgress'] == 0
    assert sim.starlinkText == 'перешкода в небі'


QML = r"""
import sys
from pathlib import Path
from PySide6.QtCore import Property, QObject, QUrl, Signal, Slot
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlComponent, QQmlEngine
from PySide6.QtQuick import QQuickWindow

import simulation
from setup_sim import SetupSimRuntime
from simulation import NOT_SIMULATED, Simulated
from starlink_runtime import StarlinkRuntime

app = QGuiApplication(sys.argv)


def source(cls_name, fields, defaults=None, slots=None):
    # A data source that, like the station's own, shows the simulation's values while it runs.
    attrs = {'changed': Signal()}
    for name, kind in fields.items():
        def get(self, n=name):
            v = self.simulated(n)
            return (defaults or {}).get(n) if v is NOT_SIMULATED else v
        attrs[name] = Property(kind, get, notify=attrs['changed'])
    for name, (args, result, fn) in (slots or {}).items():
        fn.__name__ = name
        attrs[name] = Slot(*args, result=result)(fn)
    return type(cls_name, (Simulated, QObject), attrs)


now = [100.0]
sim = SetupSimRuntime(clock=lambda: now[0], wall=lambda: 1_700_000_000.0)
dish = StarlinkRuntime(devices=None, connections=None, shell_for=None, run_async=False)
Doctor = source('Doctor', {'details': 'QVariantMap', 'text': str, 'level': str, 'code': str, 'delaySplit': 'QVariantMap',
                           'advice': 'QVariantList', 'outages': 'QVariantList'})
Monitor = source('Monitor', {'lost': bool, 'fps': int, 'lostSeconds': int, 'history': 'QVariantList', 'frameSize': str})
Conn = source('Conn', {'selected': 'QVariantMap', 'statuses': 'QVariantMap', 'cameraFacts': 'QVariantMap'},
              slots={'addressFor': ((str, str), str, lambda self, d, k: '')})
Devices = type('Devices', (QObject,), {'changed': Signal(), 'activeId': Property(str, lambda self: '', constant=True)})
Ctl = source('Ctl', {'health': str, 'summary': str})
doctor, monitor, conn, ctl = Doctor(), Monitor(), Conn(), Ctl()
simulation.wire(sim, {'starlinkDish': dish, 'linkDoctor': doctor, 'linkMonitor': monitor, 'connections': conn,
                      'controller': ctl})
devices = Devices()
engine = QQmlEngine()
ctx = engine.rootContext()
for name, obj in dict(starlinkDish=dish, linkDoctor=doctor, linkMonitor=monitor, connectionsRuntime=conn,
                      devicesModel=devices, controllerRuntime=ctl).items():
    ctx.setContextProperty(name, obj)
keep = []


def load(name, **init):
    component = QQmlComponent(engine, QUrl.fromLocalFile(str(Path(name).resolve())))
    item = component.createWithInitialProperties(init) if init else component.create()
    assert item is not None, [e.toString() for e in component.errors()]
    QQmlEngine.setObjectOwnership(item, QQmlEngine.CppOwnership)
    keep.append((component, item))
    return item


def find(item, name):
    found = item.findChild(QObject, name)
    if found is None:
        def walk(node):
            for c in node.childItems():
                if c.objectName() == name:
                    return c
                hit = walk(c)
                if hit is not None:
                    return hit
            return None
        found = walk(item)
    assert found is not None, name
    return found


sim.start()
panel = load('StarlinkPanel.qml')
window = QQuickWindow()
window.resize(1280, 720)
osd = load('OsdOverlay.qml')
osd.setParentItem(window.contentItem())
osd.setWidth(1280)
osd.setHeight(720)
osd.setProperty('telemetry', {'connected': True})
osd.setProperty('enabledElements', {'starlink': True, 'starlinkQuality': True, 'starlinkSignal': True})
window.show()
conn_panel = load('ConnectionPanel.qml', starlink=True, linkLabel='Starlink')


def show(scenarios, seconds=30):
    sim.clearScenarios()
    for key in scenarios:
        sim.toggleScenario(key)
    now[0] += seconds
    sim._tick()
    # What Main.qml binds: the OSD reads the dish, «Зв’язок» its outages and last cause.
    osd.setProperty('starlinkAvailable', dish.available)
    osd.setProperty('starlinkStatus', dish.status)
    osd.setProperty('starlinkSafety', dish.safety)
    conn_panel.setProperty('outageList', doctor.outages)
    conn_panel.setProperty('lastCause', dish.lastOutageCause)
    for _ in range(5):
        app.processEvents()
    return dish.status


def num(v):
    return str(round(float(v) * 10) / 10).rstrip('0').rstrip('.').replace('.', ',') if float(v) != int(v) else str(int(v))


for scenarios in ((), ('obstruction',), ('dishUpdate',), ('obstruction', 'dishUpdate'), ('obstruction', 'loss', 'latency')):
    st = show(scenarios)
    tile = find(osd, 'osd-starlink').property('tileText')
    quality_tile = find(osd, 'osd-starlinkQuality').property('tileText')
    signal_tile = find(osd, 'osd-starlinkSignal').property('tileText')
    panel_state = find(panel, 'starlinkDishState').property('text')
    conn_row = find(conn_panel, 'connectionStarlink').property('value')
    safety = dish.safety
    # One latency, one sky and one loss in the panel, the OSD and «Зв’язок».
    assert f"{st['latencyMs']} мс" in panel_state and f"{st['latencyMs']} мс" in conn_row, (panel_state, conn_row)
    assert f"небо {num(st['obstructedPct'])}%" in quality_tile and f"закрите {num(st['obstructedPct'])}%" in conn_row
    assert f"втрати {num(st['dropPct'])}%" in quality_tile and f"втрати {num(st['dropPct'])}%" in panel_state
    assert ('слабкий' in signal_tile) == ('obstruction' in scenarios), signal_tile
    if 'dishUpdate' in scenarios:
        # The OSD says what the red banner and the flight bar say; the panel's progress is the same number.
        assert tile == 'Starlink: ' + safety['text'] and f"{safety['progress']}%" in safety['text'], tile
        assert safety['progress'] == st['softwareUpdateProgress'] == 50
    else:
        assert tile == f"Starlink: {st['stateText']} · {st['latencyMs']} мс", tile
        assert not safety['blocked']
    state = find(panel, 'starlinkState').property('text')
    assert state == 'Антена: ' + st['stateText'], state
    last = find(panel, 'starlinkLastOutage')
    outages = doctor.outages
    if 'obstruction' in scenarios:
        # The state line names the obstruction unless the update (which bans the take-off) is said first.
        assert st['stateText'] == ('оновлення ПЗ' if 'dishUpdate' in scenarios else 'перешкода в небі')
        assert st['currentlyObstructed'] and last.property('text') == 'Останній обрив: ' + dish.lastOutageCause
        assert outages[-1]['cause'] == dish.lastOutageCause and outages[-1]['side'] == 'тарілка'
        assert find(panel, 'starlinkSkyMap').property('visible')
    # «Зв’язок» lists the outages; the newest is the one the dish explains.
    assert find(conn_panel, 'connectionOutages').property('visible')
print('ok')
"""


def test_the_panel_the_osd_and_the_link_window_show_the_same_dish_qml():
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software")
    result = subprocess.run(
        [sys.executable, "-c", QML],
        cwd=Path(__file__).resolve().parent,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "ok" in result.stdout
