"""«Обладнання» and «Зв’язок» never advise cutting power or restarting unless the drone is known disarmed on fresh data
(bench 2.1.51, M6: «вимкніть і ввімкніть дрон» about 7 s after the link was lost)."""

import os
import subprocess
import sys
from pathlib import Path

import test_flight_bar_panels_qml as base

SCRIPT = r"""
import re
CUT = re.compile('вимкн|увімкніть|перезавантаж|перезапуст|прошийте', re.I)
Monitor = make('Monitor', {'lost': bool, 'lostSeconds': int, 'cameraRestarting': bool})
monitor = Monitor(lost=False, lostSeconds=0, cameraRestarting=False)
Agent = make('Agent', {'agentText': str, 'stuckText': str, 'controlOff': 'QVariantMap'})
agent = Agent(agentText='не відповідає', stuckText='', controlOff={})
Fc = make('Fc', {'streaming': bool, 'text': str, 'expecting': bool})
fc = Fc(streaming=False, text='не знайдено: на портах камери нічого не відповідає', expecting=False)
Vp = make('Vp', {'fpsNote': str, 'fpsBrief': str})
vp = Vp(fpsNote='камера дає 5 к/с замість 30', fpsBrief='камера: 5 к/с замість 30')
Pip = make('Pip', {'noDevice': bool, 'available': bool, 'usbTrouble': str, 'usbTroubleTodo': str})
pip = Pip(noDevice=True, available=False,
          usbTrouble='USB-камера не відповідає: вимкніть і ввімкніть її живлення (живлення дрона)',
          usbTroubleTodo='Вимкніть і ввімкніть живлення USB-камери (або всього дрона).')
for name, obj in (('linkMonitor', monitor), ('cameraAgent', agent), ('fcLink', fc), ('videoPresets', vp), ('cameraPip', pip)):
    ctx.setContextProperty(name, obj)
check = load('HardwareCheck.qml', video={'streamId': 's1', 'state': 'playing'}, telemetry={})

def plain(v):
    return v.toVariant() if hasattr(v, 'toVariant') else v

def texts():
    app.processEvents()
    out = []
    for l in plain(check.property('all')):
        l = plain(l)
        out += [l.get(k, '') for k in ('reason', 'brief', 'todo', 'verdict')]
    return out

def advised():
    return [t for t in texts() if CUT.search(t)]

live = {'connected': True, 'health': 'ok'}
quiet = {'quietAdvice': 'ArduPilot: поставте SRn_EXTRA1 = 2 і перезавантажте польотник.'}
cases = {
    'unknown': ({}, False),
    'armed': (dict(live, armed=True), False),
    'armed unknown': (dict(live), False),
    'stale': ({'connected': True, 'health': 'stale', 'armed': False}, False),
    'armed not fresh': (dict(live, armed=False, freshness={'armed': False}), False),
    'armed, quiet controller': (dict(live, armed=True, link=quiet), False),
    'disarmed, link lost': (dict(live, armed=False), True),
}
for name, (telemetry, lost) in cases.items():
    for stuck in ('', 'агент камери не відповідає станції'):
        monitor._v.update(lost=lost, lostSeconds=7 if lost else 0); monitor.changed.emit()
        agent._v.update(stuckText=stuck); agent.changed.emit()
        check.setProperty('telemetry', telemetry)
        assert not advised(), (name, advised())
# The link is lost: the agent line says so, and that the station reconnects by itself.
monitor._v.update(lost=True); monitor.changed.emit(); agent._v.update(stuckText=''); agent.changed.emit()
todo = plain(check.property('agent'))['todo']
assert 'Зв’язок з камерою втрачено' in todo and 'сама' in todo, todo
# Known disarmed on fresh data: the advice is there.
monitor._v.update(lost=False); monitor.changed.emit()
check.setProperty('telemetry', dict(live, armed=False))
for line in ('camera', 'agent', 'usb'):
    got = plain(check.property(line))
    assert CUT.search(got['todo']), (line, got)
    # the station restarts the camera itself: the drone's power is never asked for while its button does it
    assert line == 'usb' or ('«Перезапустити камеру»' in got['todo'] and 'вимкніть' not in got['todo'].lower()), got
# Nothing comes because another station has the camera: the pilot is told to leave it, not that the station goes on trying.
check.setProperty('telemetry', {})
agent._v.update(stuckText='камерою керує інша станція («ПК 2»): цю камеру не чіпаю'); agent.changed.emit()
assert 'Нічого не робіть' in plain(check.property('fc'))['todo'], plain(check.property('fc'))
agent._v.update(stuckText=''); agent.changed.emit()
check.setProperty('telemetry', dict(live, armed=False, link=quiet))
assert 'перезавантажте польотник' in plain(check.property('fc'))['todo']
print('ok')
"""


def test_power_advice_only_for_a_drone_known_disarmed():
    script = base.SCRIPT[: base.SCRIPT.index("bar = load(")] + SCRIPT
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software", PYTHONIOENCODING="utf-8")
    result = subprocess.run(
        [sys.executable, "-c", script],
        cwd=Path(__file__).resolve().parent,
        env=env,
        capture_output=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stderr.decode("utf-8", "replace")[-2500:]
