"""«Обладнання» says when the camera gives fewer frames than set, and why (real SSC30KQ 2026-12-10 on «Максимум»: 5 fps
for minutes after a watchdog reboot, only the bar's figures showed it)."""

import os
import subprocess
import sys
from pathlib import Path

import test_flight_bar_panels_qml as base

FEWER = r"""
VPF = make('VPF', {'busy': bool, 'label': str, 'fpsNote': str, 'fpsBrief': str})
note = 'камера дає 5 к/с замість 30: сенсор сповільнився — камера сама повертає його частоту'
vpf = VPF(busy=False, label='0 · Максимум · 6 Мбіт/с · 5 к/с', fpsNote=note, fpsBrief='камера: 5 к/с замість 30')
ctx.setContextProperty('videoPresets', vpf)
hw = load('HardwarePanel.qml', video={'streamId': 's1', 'state': 'playing', 'width': 1280, 'height': 720},
          telemetry={'connected': True, 'batteryVoltage': 16.4, 'satellites': 12})
app.processEvents()
check = load('HardwareCheck.qml', video={'streamId': 's1', 'state': 'playing'}, telemetry={})
cam = check.property('camera')
cam = cam.toVariant() if hasattr(cam, 'toVariant') else cam
assert cam['level'] == 'warn' and cam['reason'] == note and cam['brief'] == 'камера: 5 к/с замість 30', cam
line = hw.findChild(QObject, 'hardwareCamera')
assert line is not None and line.property('value') == note, line.property('value')
assert line.property('detail').startswith('H.265 · 1280×720'), line.property('detail')
import os
shot = os.environ.get('UH_SHOT')
if shot:
    from PySide6.QtQuick import QQuickWindow
    win = QQuickWindow(); win.resize(760, 700); win.setColor('#14181d')
    hw.setProperty('parent', win.contentItem()); hw.setProperty('width', 760); hw.setProperty('height', 700)
    win.show()
    for _ in range(40): app.processEvents()
    win.grabWindow().save(shot)
vpf._v.update(fpsNote='', fpsBrief=''); vpf.changed.emit(); app.processEvents()
cam = check.property('camera')
cam = cam.toVariant() if hasattr(cam, 'toVariant') else cam
assert cam['level'] == 'ok', cam
assert line.property('value').startswith('H.265'), line.property('value')
print('ok')
"""


def test_fewer_frames_than_set_show_on_the_camera_line():
    script = base.SCRIPT[: base.SCRIPT.index("bar = load(")] + FEWER
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software")
    result = subprocess.run(
        [sys.executable, "-c", script],
        cwd=Path(__file__).resolve().parent,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "ok" in result.stdout
