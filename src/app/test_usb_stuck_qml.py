"""«Обладнання» on the top bar says a USB camera that does not answer after a restart (bench 2.1.48, bug 2: «усе працює»)."""

import os
import subprocess
import sys
from pathlib import Path

import test_flight_bar_panels_qml as base

STUCK = r"""
Pip = make('Pip', {'noDevice': bool, 'available': bool, 'usbTrouble': str, 'usbTroubleTodo': str})
pip = Pip(noDevice=True, available=False, usbTrouble='', usbTroubleTodo='Вимкніть і ввімкніть живлення дрона.')
ctx.setContextProperty('cameraPip', pip)
check = load('HardwareCheck.qml', video={'streamId': 's1', 'state': 'playing'},
             telemetry={'connected': True, 'armed': False})  # on the ground: the power advice may be said
def usb():
    v = check.property('usb')
    return v.toVariant() if hasattr(v, 'toVariant') else v
app.processEvents()
assert usb()['level'] == 'off', usb()
pip._v.update(usbTrouble='USB-камера не відповідає'); pip.changed.emit(); app.processEvents()
assert usb()['level'] == 'warn' and usb()['brief'] == 'USB-камера не відповідає' and 'живлення' in usb()['todo'], usb()
assert check.property('level') in ('attention', 'problem'), check.property('level')
print('ok')
"""


def test_the_bar_is_never_green_over_a_usb_camera_that_does_not_answer():
    script = base.SCRIPT[: base.SCRIPT.index("bar = load(")] + STUCK
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software", PYTHONIOENCODING="utf-8")
    result = subprocess.run(
        [sys.executable, "-c", script],
        cwd=Path(__file__).resolve().parent,
        env=env,
        capture_output=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stderr.decode("utf-8", "replace")[-2500:]
