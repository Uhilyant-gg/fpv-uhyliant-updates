"""Telemetry reaches the screen one value at a time, a limited number of times a second, and a flight
controller streaming its OSD never stalls the GUI (owner, 2026-12-07: «А» + «Б»; the station froze for 6 s)."""

import gc
import os
import struct
import subprocess
import sys
import threading
import time
from pathlib import Path

from PySide6.QtCore import QCoreApplication, QTimer

from msp_runtime import MSP_ATTITUDE, MSP_ANALOG, MspRuntime
from osd_displayport import CLEAR, DRAW, MSP_DISPLAYPORT, WRITE
from telemetry_fields import FIELDS, TelemetryFields
from telemetry_provider import MspProvider, TelemetryRouter

HERE = Path(__file__).resolve().parent


class Settings:
    def __init__(self, value="MSP"):
        self.value_ = value

    def value(self, key, default=None):
        return self.value_

    def setValue(self, key, value):
        self.value_ = value

    def sync(self):
        pass


def v1(command, payload):
    check = len(payload) ^ command
    for b in payload:
        check ^= b
    return b"$M>" + bytes((len(payload), command)) + payload + bytes((check,))


def osd_frame(n):
    """A whole DisplayPort screen: clear, 16 lines, draw (≈700 bytes, like Betaflight)."""
    out = v1(MSP_DISPLAYPORT, bytes((CLEAR,)))
    for row in range(16):
        out += v1(MSP_DISPLAYPORT, bytes((WRITE, row, 0, 0)) + (b"%02d 14.8V ALT %04d" % (row, n % 10000)))
    return out + v1(MSP_DISPLAYPORT, bytes((DRAW,)))


def signals_of(fields):
    told = {}
    for name in FIELDS:
        getattr(fields, name + "Changed").connect(lambda n=name: told.__setitem__(n, told.get(n, 0) + 1))
    return told


def test_one_changed_value_tells_only_its_own_bindings():
    fields = TelemetryFields()
    told = signals_of(fields)
    fields.update({"connected": True, "roll": 1.0, "batteryVoltage": 14.8})
    assert told == {"connected": 1, "roll": 1, "batteryVoltage": 1}
    told.clear()
    fields.update({"connected": True, "roll": 2.0, "batteryVoltage": 14.8})
    assert told == {"roll": 1}, "only the roll changed"
    told.clear()
    fields.update({"connected": True, "roll": 2.0, "batteryVoltage": 14.8, "freshness": {"roll": True}})
    fields.update({"connected": True, "roll": 2.0, "batteryVoltage": 14.8, "freshness": {"roll": True}})
    assert told == {"freshness": 1}, "the same value again tells nobody"
    told.clear()
    fields.update({"connected": 1, "roll": 2, "batteryVoltage": 14.8, "freshness": {"roll": True}})
    assert told == {"connected": 1}, "True → 1 is a change, 2.0 → 2 is not"
    assert fields.property("roll") == 2 and fields.property("connected") == 1


def settle(seconds=0.3):
    app = QCoreApplication.instance()
    end = time.monotonic() + seconds
    while app is not None and time.monotonic() < end:
        app.processEvents()


def test_the_router_fills_the_fields():
    runtime = MspRuntime()
    router = TelemetryRouter([MspProvider(runtime)], active="MSP", settings=Settings())
    told = signals_of(router.fields)
    runtime.feed(v1(MSP_ATTITUDE, struct.pack("<hhh", 50, -20, 90)))
    settle()
    assert router.fields.property("roll") == 5.0 and router.fields.property("pitch") == -2.0
    assert router.fields.property("provider") == "MSP" and router.fields.property("connected") is True
    told.clear()
    runtime.feed(v1(MSP_ATTITUDE, struct.pack("<hhh", 60, -20, 90)))
    settle()
    assert "roll" in told and "pitch" not in told and "batteryVoltage" not in told


def test_a_heavy_stream_from_the_reader_thread_never_stalls_the_gui():
    """Two seconds of a Betaflight streaming its OSD (≈40 screens a second) plus telemetry, fed from a thread
    like the camera reader: the GUI's 5 ms timer never waits more than 50 ms, the screen hears of the data at
    most 20 times a second, the OSD at most 15 times, and a value that did not change never fires."""
    app = QCoreApplication.instance() or QCoreApplication([])
    # Qt objects earlier tests left in reference cycles are freed here, on the GUI thread: the reader thread below
    # allocates a lot, and Python would otherwise free them there (their timers then crash the event loop on Linux,
    # see conftest._free_qt_objects_on_the_main_thread).
    gc.collect()
    runtime = MspRuntime()
    router = TelemetryRouter([MspProvider(runtime)], active="MSP", settings=Settings())
    told = signals_of(router.fields)
    osd_told = []
    runtime.displayport.changed.connect(lambda: osd_told.append(1))
    gaps, last = [], [time.perf_counter()]

    def tick():
        now = time.perf_counter()
        gaps.append(now - last[0])
        last[0] = now

    timer = QTimer()
    timer.setInterval(5)
    timer.timeout.connect(tick)
    timer.start()
    seconds = 2.0
    stop = threading.Event()

    def reader():
        n = 0
        while not stop.is_set():
            n += 1
            chunk = osd_frame(n) + v1(MSP_ATTITUDE, struct.pack("<hhh", n % 300, 0, 0))
            chunk += v1(MSP_ANALOG, struct.pack("<BHHH", 148, 0, 0, 0))  # the battery does not change
            for i in range(0, len(chunk), 512):
                runtime.feed(chunk[i : i + 512])
            time.sleep(0.025)

    worker = threading.Thread(target=reader, daemon=True)
    published0 = router.published
    start = time.perf_counter()
    worker.start()
    while time.perf_counter() - start < seconds:
        app.processEvents()
        time.sleep(0.001)
    stop.set()
    worker.join(2)
    timer.stop()
    elapsed = time.perf_counter() - start
    assert max(gaps[1:]) < 0.050, f"the GUI waited {max(gaps[1:]) * 1000:.0f} ms"
    published = router.published - published0
    assert 5 <= published <= elapsed * 20 + 2, published
    assert told.get("roll", 0) <= published and told.get("batteryVoltage", 0) <= 1, told
    assert told.get("satellites", 0) == 0 and told.get("latitude", 0) == 0
    assert 1 <= len(osd_told) <= elapsed * 15 + 3, len(osd_told)
    assert runtime.displayport.lines[0].startswith("00 14.8V")


def test_qml_bindings_re_evaluate_only_for_their_own_value():
    script = r"""
import sys
from PySide6.QtCore import QUrl
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlComponent, QQmlEngine
from telemetry_fields import TelemetryFields
app = QGuiApplication([])
fields = TelemetryFields()
fields.update({'connected': True, 'roll': 1.0, 'batteryVoltage': 14.8})
engine = QQmlEngine()
engine.rootContext().setContextProperty('fields', fields)
component = QQmlComponent(engine)
component.setData(b'''
import QtQuick
QtObject {
 property var telemetry: fields
 property int batteryRuns: 0
 property int rollRuns: 0
 property string battery: { batteryRuns++; return "AKB " + telemetry.batteryVoltage }
 property string roll: { rollRuns++; return "R " + telemetry.roll }
}
''', QUrl())
item = component.create()
assert item is not None, [e.toString() for e in component.errors()]
b0, r0 = item.property('batteryRuns'), item.property('rollRuns')
for value in range(2, 50):
    fields.update({'connected': True, 'roll': float(value), 'batteryVoltage': 14.8})
app.processEvents()
assert item.property('roll') == 'R 49', item.property('roll')
assert item.property('batteryRuns') == b0, 'the battery text was not re-evaluated for the roll'
assert item.property('rollRuns') - r0 == 48, item.property('rollRuns')
"""
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen")
    result = subprocess.run(
        [sys.executable, "-c", script], cwd=HERE, capture_output=True, text=True, env=env, timeout=60
    )
    assert result.returncode == 0, result.stderr


def test_one_snapshot_rebuilds_the_osd_tiles_once():
    """Each of its dozen values rebuilt the whole list with every tile: 115-230 ms of the screen's thread."""
    script = r"""
from PySide6.QtCore import QUrl
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlComponent, QQmlEngine
from PySide6.QtQuick import QQuickItem  # noqa: F401  (childItems)
from telemetry_fields import TelemetryFields
app = QGuiApplication([])
engine = QQmlEngine()
component = QQmlComponent(engine, QUrl.fromLocalFile('OsdOverlay.qml'))
def overlay(fields):
    item = component.createWithInitialProperties({'telemetry': fields, 'width': 1280, 'height': 720})
    assert item is not None, [e.toString() for e in component.errors()]
    return item
def tiles(item):
    shown = {}
    for c in item.childItems():
        if c.objectName().startswith('osd-') and c.property('tileText') is not None:
            shown[c.objectName()] = (c.isVisible(), c.property('tileText'), c.x(), c.y(), c.width())
    assert len(shown) == 16, shown
    return shown
DATA = dict(connected=True, armed=False, flightMode='STABILIZE', batteryVoltage=15.9, batteryRemaining=88, gpsFix=3,
            satellites=14, altitude=180.0, groundSpeed=4.0, heading=120, homeDistance=35.0, homeBearing=20.0,
            linkQuality=99, roll=1.0, pitch=2.0)
def same_as_fresh(live):
    fresh = TelemetryFields(); fresh.update(fields.snapshot())
    assert tiles(live) == tiles(overlay(fresh))
fields = TelemetryFields(); fields.update({'connected': False})
live = overlay(fields)
told = []
live.tilesChanged.connect(lambda: told.append(1))
def rebuilt(**values):
    told.clear(); fields.update(dict(fields.snapshot(), **values)); return len(told)
# Right after the call, without a turn of the loop: the tiles say what came, as if it had always been so.
assert rebuilt(**DATA) == 1, told
assert '15,9' in tiles(live)['osd-battery'][1], tiles(live)
same_as_fresh(live)
assert rebuilt(roll=3.0, pitch=4.0) == 0, 'no tile shows these'
assert rebuilt(batteryVoltage=15.1) == 1 and '15,1' in tiles(live)['osd-battery'][1]
assert rebuilt(armed=True, groundSpeed=9.0, altitude=181.0) == 1
same_as_fresh(live)
# A slot that updates again from inside: the last word still reaches the tiles.
def again():
    if fields.armed is False and fields.altitude != 7.0:
        fields.update(dict(fields.snapshot(), altitude=7.0))
fields.armedChanged.connect(again)
rebuilt(armed=False, batteryVoltage=14.0, groundSpeed=1.0)
assert ' 7 ' in tiles(live)['osd-altitude'][1], tiles(live)
same_as_fresh(live)
assert rebuilt(connected=False) == 1
same_as_fresh(live)
"""
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen")
    result = subprocess.run(
        [sys.executable, "-c", script], cwd=HERE, capture_output=True, text=True, encoding="utf-8", env=env, timeout=60
    )
    assert result.returncode == 0, result.stderr


def test_the_controller_osd_is_a_picture_drawn_off_the_gui_thread():
    script = r"""
import threading
from PySide6.QtGui import QGuiApplication
from osd_displayport import CLEAR, DRAW, WRITE, DisplayPortScreen, image_provider, render, CELL_W, CELL_H
app = QGuiApplication([])
screen = DisplayPortScreen()
screen.handle(bytes((CLEAR,)))
screen.handle(bytes((WRITE, 1, 2, 0)) + b'14.8V')
screen.handle(bytes((DRAW,)))
provider = image_provider(screen)
out = {}
def draw():
    out['image'] = provider.requestImage('1/ffe14d/1', None, None)
t = threading.Thread(target=draw); t.start(); t.join()
image = out['image']
assert (image.width(), image.height()) == (30 * CELL_W, 16 * CELL_H)
ink = [image.pixelColor(x, y) for x in range(2 * CELL_W, 7 * CELL_W) for y in range(CELL_H, 2 * CELL_H)]
assert any(c.alpha() > 200 and c.red() > 200 and c.green() > 180 and c.blue() < 150 for c in ink), 'yellow text'
assert any(c.alpha() > 150 and c.red() < 40 for c in ink), 'its black outline'
assert image.pixelColor(0, 0).alpha() == 0, 'transparent around it'
assert provider.requestImage('2/ffe14d/1', None, None) is image, 'the same screen is not drawn twice'
"""
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen")
    result = subprocess.run(
        [sys.executable, "-c", script], cwd=HERE, capture_output=True, text=True, env=env, timeout=60
    )
    assert result.returncode == 0, result.stderr
