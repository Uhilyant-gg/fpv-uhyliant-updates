"""«Обладнання» keeps its scroll position when its numbers refresh (owner 2026-12-18: the window jumped back to the top
within a second, the bottom rows could not be reached)."""

import os
import subprocess
import sys
from pathlib import Path

import test_flight_bar_panels_qml as base
import test_hardware_panel_qml as panel

TAIL = r"""
hw.setProperty('height', 500); hw.setProperty('cameraOpen', True); hw.setProperty('fcOpen', True); hw.setProperty('broadcastOpen', True)
flick = find('hardwareScroll').property('contentItem')
import time
t1 = time.time()
while flick.property('contentHeight') <= 900 and time.time() - t1 < 3:
    app.processEvents(); time.sleep(0.01)
assert flick.property('contentHeight') > 900, flick.property('contentHeight')
bottom = flick.property('contentHeight') - flick.property('height')
flick.setProperty('contentY', bottom)
app.processEvents()
assert abs(flick.property('contentY') - bottom) < 1
# Every refresh of the camera numbers (the temperature moves, a new array of rows is built) must keep the position.
for t in (81, 82, 83, 84):
    emit('cameraFeatures', features={'health': {'videoService': True, 'tempC': t, 'cpuBusy': 50}, 'usb': {}}, healthText='чип %d °C' % t)
    for _ in range(5): app.processEvents()
    y = flick.property('contentY')
    assert y > bottom - 40, ('jumped back', t, y, bottom)
import time
trace = []
flick.contentYChanged.connect(lambda: trace.append(round(flick.property('contentY'))))
t0 = time.time(); n = 0
while time.time() - t0 < 2.0:
    n += 1
    hw.setProperty('telemetry', dict(tele, batteryVoltage=48.2 - n * 0.01, cellVoltage=4.02 - n * 0.001))
    hw.setProperty('video', {'streamId': 's1', 'state': 'playing', 'width': 1280, 'height': 720, 'n': n})
    emit('hardwareTrends', history=dict(HIST, temp=HIST['temp'] + [60.0 + n % 20]), tempArrow='↑' if n % 2 else '↓')
    emit('cameraFeatures', features={'health': {'videoService': True, 'tempC': 80 + n % 10, 'cpuBusy': 50 + n % 50}, 'usb': {}}, healthText='чип %d' % n)
    for _ in range(3): app.processEvents()
    time.sleep(0.03)
assert abs(flick.property('contentY') - bottom) < 2, ('TRACE', trace[:40], flick.property('contentY'), bottom)
print('ok')
"""


def test_hardware_window_keeps_its_scroll_position():
    script = (
        base.SCRIPT[: base.SCRIPT.index("bar = load(")]
        + panel.SCRIPT_TAIL[: panel.SCRIPT_TAIL.index("# The verdict")]
        + TAIL
    )
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software", PYTHONIOENCODING="utf-8")
    result = subprocess.run(
        [sys.executable, "-"],
        input=script,
        cwd=Path(__file__).resolve().parent,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=90,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "ok" in result.stdout


def test_hardware_scroll_comes_back_after_the_content_collapses_for_a_moment():
    tail = (
        TAIL.split("trace = []")[0]
        + """
# Simulate the transient: the content gets shorter than the window and grows back.
sc = find('hardwareScroll')
flick.setProperty('contentY', 0); app.processEvents()
keep.append(sc)
flick.setProperty('contentY', bottom); app.processEvents()
assert abs(sc.property('keptY') - bottom) < 1
hw.setProperty('cameraOpen', False); hw.setProperty('fcOpen', False); hw.setProperty('broadcastOpen', False)
t1 = time.time()
while flick.property('contentHeight') >= 1000 and time.time() - t1 < 3:
    app.processEvents(); time.sleep(0.01)
assert flick.property('contentY') < bottom, (flick.property('contentY'), bottom, flick.property('contentHeight'))
hw.setProperty('cameraOpen', True); hw.setProperty('fcOpen', True); hw.setProperty('broadcastOpen', True)
t1 = time.time()
while flick.property('contentHeight') < 1040 and time.time() - t1 < 3:
    app.processEvents(); time.sleep(0.01)
for _ in range(10): app.processEvents()
assert abs(flick.property('contentY') - bottom) < 2, (flick.property('contentY'), bottom, sc.property('keptY'), sc.property('maxY'), flick.property('contentHeight'))
print('ok')
"""
    )
    script = (
        base.SCRIPT[: base.SCRIPT.index("bar = load(")]
        + panel.SCRIPT_TAIL[: panel.SCRIPT_TAIL.index("# The verdict")]
        + tail
    )
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software", PYTHONIOENCODING="utf-8")
    result = subprocess.run(
        [sys.executable, "-"],
        input=script,
        cwd=Path(__file__).resolve().parent,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=90,
    )
    assert result.returncode == 0, result.stdout + result.stderr
