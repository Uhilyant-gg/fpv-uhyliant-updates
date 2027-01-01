"""A drone may fly on two batteries: «Обладнання» hears the emptiest (review of PR 1091; it read the first one only)."""

import os
import subprocess
import sys
from pathlib import Path

import test_flight_bar_panels_qml as base

SCRIPT = r"""
check = load('HardwareCheck.qml', video={'streamId': 's1', 'state': 'playing'}, telemetry={})
def power(armed, *others, **first):
    first = {'batteryVoltage': 15.6, 'cellVoltage': 3.9, 'batteryRemaining': 90, **first}
    others = [{'batteryVoltage': 15.2, 'cellVoltage': cell, 'batteryRemaining': left} for cell, left in others]
    check.setProperty('telemetry', {'connected': True, 'armed': armed, **first, 'otherBatteries': others or None})
    app.processEvents()
    line = check.property('power')
    line = line.toVariant() if hasattr(line, 'toVariant') else line
    return line['level'], line['brief']
for args, first, want in (
    ((False,), {}, ('ok', '')),
    ((False, (3.9, 80)), {}, ('ok', '')),
    ((False, (None, None)), {}, ('ok', '')),
    ((False, (3.7, 12)), {}, ('warn', 'батарея: 12%')),
    ((False, (3.3, 40)), {}, ('warn', 'батарея: 3,30 В/банку')),
    ((True, (3.7, 8)), {}, ('bad', 'батарея: 8%')),
    ((True, (3.3, 40)), {}, ('bad', 'батарея: 3,30 В/банку')),
    ((True, (None, 0)), {}, ('warn', 'батарея: 0%')),
    ((False, (3.9, 80)), {'cellVoltage': 3.4}, ('warn', 'батарея: 3,40 В/банку')),
):
    got = power(*args, **first)
    assert got[0] == want[0] and (want[0] == 'ok' or got[1] == want[1]), (args, first, got)
# A second battery that tells only its total voltage, sinking, through the real runtime.
from test_mavlink_runtime import Tests as Drone
told = []
for cell, want in ((3.8, 'ok'), (3.3, 'bad'), (2.9, 'bad')):
    told += Drone.pair(6 * cell)
    check.setProperty('telemetry', Drone().battery_drone(told))
    app.processEvents()
    line = check.property('power')
    line = line.toVariant() if hasattr(line, 'toVariant') else line
    assert line['level'] == want and (want == 'ok' or f'{cell:.2f}'.replace('.', ',') in line['brief']), (cell, line)
print('ok')
"""


def test_hardware_hears_the_emptiest_of_two_batteries():
    script = base.SCRIPT[: base.SCRIPT.index("bar = load(")] + SCRIPT
    result = subprocess.run(
        [sys.executable, "-c", script],
        cwd=Path(__file__).resolve().parent,
        env=dict(os.environ, QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software"),
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "ok" in result.stdout
