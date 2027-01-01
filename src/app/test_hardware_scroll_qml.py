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


WHEEL = r"""
hw.setProperty('height', 500); hw.setProperty('cameraOpen', True)
import time
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QWheelEvent
scroll = find('hardwareScroll'); flick = scroll.property('contentItem')
def spin(seconds):
    until = time.time() + seconds
    while time.time() < until: app.processEvents(); time.sleep(0.005)
def wheel(notch):
    at = QPointF(150, 300)
    event = QWheelEvent(at, QPointF(win.mapToGlobal(QPoint(150, 300))), QPoint(0, 0), QPoint(0, notch), Qt.NoButton,
                        Qt.NoModifier, Qt.NoScrollPhase, False)
    event.setTimestamp(int(time.monotonic() * 1000))  # without it Qt takes every notch but the first for a repeated one
    app.sendEvent(win, event)
def refresh(n):  # a hot camera has one line more: the height of the content changes
    hw.setProperty('telemetry', dict(tele, batteryVoltage=48.2 - n * 0.01, cellVoltage=4.02 - n * 0.001))
    emit('cameraFeatures', features={'health': {'videoService': True, 'tempC': 70 + n % 2 * 20, 'cpuBusy': 50 + n}, 'usb': {}}, healthText='чип %d' % n)
spin(0.5)
track, heights = [], {scroll.property('maxY')}
flick.contentYChanged.connect(lambda: track.append(flick.property('contentY')))
scroll.maxYChanged.connect(lambda: heights.add(scroll.property('maxY')))
n = whole = 0
for notch in (-120, 120):
    for _ in range(5 if notch < 0 else 4):
        start = flick.property('contentY'); track.clear()
        wheel(notch); spin(0.06); n += 1; refresh(n); spin(0.5)
        end = scroll.property('maxY')
        steps = [b - a for a, b in zip(track, track[1:])]
        back = [s for s in steps if s * notch > 0.5]
        # At the end of the content a shorter content moves the window with it: no jump.
        assert track and (not back or notch < 0 and abs(track[-1] - end) < 1), ('jumped back', n, notch, track, end)
        assert max(track) <= max(heights | {end}) + 0.5, ('past the end', track, heights)
        # …and the notch is not lost: every one goes the same way, unless the end is nearer.
        far = max(abs(y - start) for y in track)
        whole = whole or far
        assert far > whole - 2 or notch < 0 and any(abs(track[-1] - h) < 1 for h in heights), ('cut short', n, notch, start, track, whole)
assert len(heights) > 1, 'the height never changed: this test proves nothing'
# To the very end, and it stays there.
for _ in range(8): wheel(-120); spin(0.05)
spin(0.5)
assert abs(flick.property('contentY') - scroll.property('maxY')) < 1
assert abs(scroll.property('keptY') - scroll.property('maxY')) < 1, scroll.property('keptY')
print('ok')
"""


def test_the_mouse_wheel_is_not_put_back_by_a_refresh():
    """Trial 2.1.54-rc1: with «Камера» unfolded the wheel jumped back (the scroll bar did not): a refresh in the middle
    of the wheel's glide restored the position of a moment before."""
    script = (
        base.SCRIPT[: base.SCRIPT.index("bar = load(")]
        + panel.SCRIPT_TAIL[: panel.SCRIPT_TAIL.index("# The verdict")]
        + WHEEL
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


SHORTER = r"""
hw.setProperty('height', 500); hw.setProperty('cameraOpen', True)
import time
scroll = find('hardwareScroll'); flick = scroll.property('contentItem')
def spin(seconds):
    until = time.time() + seconds
    while time.time() < until: app.processEvents(); time.sleep(0.005)
def heat(hot):  # a hot camera has one line more
    emit('cameraFeatures', features={'health': {'videoService': True, 'tempC': 90 if hot else 70, 'cpuBusy': 50}, 'usb': {}}, healthText='чип')
def refresh(hot):  # the rows are built anew: shorter than the window for a moment, then with the line or without it
    hw.setProperty('cameraOpen', False); app.processEvents()
    heat(hot); hw.setProperty('cameraOpen', True); spin(0.6)
def comes(y, what):  # a slow PC takes longer to build the rows, and the place is given back 0.2 s after that
    until = time.time() + 15
    while abs(flick.property('contentY') - y()) >= 1 and time.time() < until: spin(0.05)
    assert abs(flick.property('contentY') - y()) < 1, (what, y(), [flick.property('contentY')] + [scroll.property(p) for p in ('maxY', 'keptY', 'clamped')])
heat(True); spin(0.5)
long = scroll.property('maxY')
flick.setProperty('contentY', long); spin(0.3)
assert abs(scroll.property('keptY') - long) < 1
refresh(False)
until = time.time() + 15
while not long - 60 < scroll.property('maxY') and time.time() < until: spin(0.05)
short = scroll.property('maxY')
assert long - 60 < short < long - 4, ('the line is the difference', long, short)
comes(lambda: scroll.property('maxY'), 'left the end')
refresh(True)
comes(lambda: long, 'as long as before: his own place')
# The rows come in two parts, the second at the very moment the window is put to the end of the first, and the list
# stays one line shorter: the end of the first part is not the pilot's place (CI, a slow PC, 2026-12-29).
hw.setProperty('fcOpen', True); spin(0.5)
both = scroll.property('maxY'); flick.setProperty('contentY', both); spin(0.3)
hw.setProperty('fcOpen', False); hw.setProperty('cameraOpen', False); heat(False); spin(0.05)
grown = []
def grow():
    if not grown and scroll.property('clamped') and scroll.property('maxY') > 50:
        grown.append(flick.property('contentY')); hw.setProperty('fcOpen', True); win.grabWindow()  # laid out before anything else runs
hw.setProperty('cameraOpen', True)
flick.contentYChanged.connect(grow)
until = time.time() + 15
while not grown and time.time() < until: spin(0.05)
assert grown and grown[0] < both - 20, ('put to the end of the first part', grown, both)
until = time.time() + 15
while scroll.property('maxY') < both - 60 and time.time() < until: spin(0.05)
assert scroll.property('maxY') < both - 4, ('one line shorter', scroll.property('maxY'), both)
comes(lambda: scroll.property('maxY'), 'the end of the first part was taken for his place')
assert abs(scroll.property('keptY') - both) < 1, scroll.property('keptY')
hw.setProperty('fcOpen', False); spin(0.5)
flick.setProperty('contentY', scroll.property('maxY')); spin(0.3)
# The same with the clamp itself: one section closes and, before anything else runs, a lower one opens.
heat(True); spin(0.5)
flick.setProperty('contentY', 0); spin(0.3)
flick.setProperty('contentY', scroll.property('maxY')); spin(0.3)
assert abs(scroll.property('keptY') - long) < 1 and not scroll.property('clamped')
clamp = []
def again():
    if not clamp and scroll.property('maxY') < long - 60:
        clamp.append(flick.property('contentY')); hw.setProperty('fcOpen', True)
scroll.maxYChanged.connect(again)
hw.setProperty('cameraOpen', False)
spin(0.3)
assert clamp and clamp[0] + 5 < scroll.property('maxY') < long - 4, ('a little shorter', clamp, scroll.property('maxY'), long)
assert abs(scroll.property('keptY') - long) < 1, ('the clamp was taken for his place', scroll.property('keptY'), long)
comes(lambda: scroll.property('maxY'), 'the clamp was taken for his place')
refresh(True)
comes(lambda: long, 'as long as before again')
# From that end the pilot goes up: the place is his, nothing brings him back down.
refresh(False)
flick.setProperty('contentY', short - 60); spin(0.3)
refresh(True)
assert abs(flick.property('contentY') - (short - 60)) < 1, flick.property('contentY')
print('ok')
"""


def test_the_end_stays_the_end_when_a_refresh_leaves_the_list_shorter():
    """Virtual camera, 2026-12-28: a few px shorter after a refresh, and the window stood about 270 px too high."""
    script = (
        base.SCRIPT[: base.SCRIPT.index("bar = load(")]
        + panel.SCRIPT_TAIL[: panel.SCRIPT_TAIL.index("# The verdict")]
        + SHORTER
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
