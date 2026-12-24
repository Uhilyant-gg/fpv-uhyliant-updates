"""«Обладнання»: a flight controller that is there and sends no data says what to switch on (audit 2.1.48)."""

import os
import subprocess
import sys
from pathlib import Path

import fc_advice
import test_flight_bar_panels_qml as base

SCRIPT = r"""
def level(item, prop):
    v = item.property(prop)
    return v.toVariant() if hasattr(v, 'toVariant') else v

live = {'connected': True, 'health': 'ok', 'armed': False, 'provider': 'MAVLink', 'link': {'onlyHeartbeat': False, 'quietAdvice': ''}}
hw = load('HardwareCheck.qml', video={'streamId': 's1', 'state': 'playing'}, telemetry=live)
app.processEvents()
assert level(hw, 'fc')['level'] == 'ok', level(hw, 'fc')
quiet = dict(live, link={'onlyHeartbeat': True, 'quietAdvice': ADVICE})
hw.setProperty('telemetry', quiet)
app.processEvents()
fc = level(hw, 'fc')
assert fc['level'] == 'warn' and fc['brief'] == 'польотник: без даних' and fc['todo'] == ADVICE, fc
assert len(fc['brief']) <= 26
# a controller of another protocol has no such field: green as before
hw.setProperty('telemetry', {'connected': True, 'health': 'ok', 'provider': 'MSP'})
app.processEvents()
assert level(hw, 'fc')['level'] == 'ok'
print('ok')
"""


def test_a_controller_that_sends_only_heartbeats_is_amber_with_the_step():
    head = base.SCRIPT[: base.SCRIPT.index("bar = load(")]
    script = head + f"ADVICE = {fc_advice.QUIET_ADVICE!r}\n" + SCRIPT
    env = {"QT_QPA_PLATFORM": "offscreen", "QT_QUICK_BACKEND": "software", **os.environ}
    result = subprocess.run(
        [sys.executable, "-c", script],
        cwd=Path(__file__).resolve().parent,
        env=env,
        capture_output=True,
        encoding="utf-8",
        timeout=90,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "ok" in result.stdout
