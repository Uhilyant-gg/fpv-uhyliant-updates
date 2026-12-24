"""A camera 2 the drone had is not there (bench 2.1.50, fault B): its button stays in the side panel, dimmed, the reason
in its hint; «Обладнання» says it once; and the radio of this PC not answering is the red line of «Обладнання»."""

import os
import subprocess
import sys
from pathlib import Path

import test_flight_bar_panels_qml as base
import test_target_tile_qml as side

HERE = Path(__file__).resolve().parent
WHY = "не надсилає: USB-камера не відповідає, камера дрона пробує повернути її"

TILE = r"""
WHY = os.environ['CAM2_WHY']
THERE = {'id': 'uh-thermal', 'kind': 'thermal', 'name': 'Тепловізор · USB', 'slot': -1, 'number': 2, 'sending': False,
         'lost': False, 'why': 'не надсилає: вікно закрите, трафік зберігається'}
found = [dict(THERE)]
Windows.sources = Property('QVariantList', lambda self: found + [{'id': 'map', 'kind': 'map', 'name': 'Мапа', 'slot': -1, 'number': 0}],
                           notify=Windows.changed)
windows.changed.emit(); pump(20)
tile = tiles(bar, 'sideStream', [])
assert len(tile) == 1, len(tile)
tile = tile[0]
assert tile.property('opacity') == 1 and 'камера почне надсилати' in tile.property('hint')
found[0] = dict(THERE, lost=True, why=WHY)
windows.changed.emit(); pump(20)
tile = tiles(bar, 'sideStream', [])
assert len(tile) == 1, 'the button stays in its place'
tile = tile[0]
assert tile.property('opacity') == 0.5 and not tile.property('on'), 'dimmed'
hint = tile.property('hint')
assert 'USB-камера не відповідає, камера дрона пробує повернути її' in hint, hint
assert 'камера почне надсилати' not in hint and 'відео з’явиться саме' in hint, hint
QMetaObject.invokeMethod(tile, 'clicked'); pump()
assert calls[-1] == ('open', 'uh-thermal'), 'its window opens and says why'
print('OK')
"""

HARDWARE = r"""
Pip = make('Pip', {'noDevice': bool, 'available': bool, 'usbTrouble': str, 'usbTroubleTodo': str})
pip = Pip(noDevice=False, available=False, usbTrouble='USB-камера не відповідає', usbTroubleTodo='')
Model = make('Model', {'state': 'QVariantMap'})
model = Model(state={})
for name, obj in (('cameraPip', pip), ('linkPanel', model)):
    props[name] = obj
    ctx.setContextProperty(name, obj)
check = load('HardwareCheck.qml', video={'streamId': 's1', 'state': 'playing'}, telemetry={})
def line(name):
    v = check.property(name)
    return v.toVariant() if hasattr(v, 'toVariant') else v
def say(**state):
    model._v['state'] = state; model.changed.emit(); app.processEvents()
app.processEvents()
assert line('radio')['level'] == 'ok', line('radio')
# The radio of this PC does not answer: the cause is here, so its line is the red one (not grey «—»).
say(line='bad', controlsRed=True, controlsCause='radio', videoRed=False, videoCause='', places={'link': 'ok', 'hardware': 'bad'})
assert line('radio')['level'] == 'bad' and line('radio')['brief'] == 'пульт не відповідає', line('radio')
assert check.property('level') == 'problem'
# The path is the cause: what follows from it stays grey here, the red is the link's.
say(line='bad', controlsRed=True, controlsCause='link', videoRed=False, videoCause='', places={'link': 'bad', 'hardware': 'off'})
props['controllerRuntime']._v.update(health='problem', summary='не працює'); props['controllerRuntime'].changed.emit(); app.processEvents()
assert line('radio')['level'] == 'unknown', line('radio')
props['controllerRuntime']._v.update(health='ready', summary='Пульт готовий'); props['controllerRuntime'].changed.emit()
say()
# The camera itself sends no video (it answers): its own line is red; over a broken path it is grey.
check.setProperty('video', {'streamId': 's1', 'state': 'stalled'})
props['linkMonitor']._v.update(lost=True); props['linkMonitor'].changed.emit()
say(line='bad', videoRed=True, videoCause='camera', controlsRed=False, controlsCause='', places={'link': 'ok', 'hardware': 'bad'})
assert line('camera')['level'] == 'bad', line('camera')
say(line='bad', videoRed=True, videoCause='link', controlsRed=False, controlsCause='', places={'link': 'bad', 'hardware': 'off'})
assert line('camera')['level'] == 'unknown', line('camera')
props['linkMonitor']._v.update(lost=False); props['linkMonitor'].changed.emit()
check.setProperty('video', {'streamId': 's1', 'state': 'playing'})
say()
# Camera 2 deaf: said once. Its own window's line says it while that window is open, else the «USB» line.
WHY = os.environ['CAM2_WHY']
assert line('usb')['level'] == 'warn', line('usb')
lost = {'id': 'uh-thermal', 'kind': 'thermal', 'name': 'Камера 2 · USB', 'slot': 0, 'number': 2, 'sending': False, 'lost': True, 'why': WHY}
props['extraWindows']._v.update(windows=[{'open': True, 'kind': 'video', 'streamKind': 'thermal', 'fps': 0, 'why': WHY, 'rest': ''}], sources=[lost])
props['extraWindows'].changed.emit(); app.processEvents()
streams = line('streams')
assert line('usb')['level'] == 'off' and [s['level'] for s in streams] == ['warn'], (line('usb'), streams)
assert 'USB-камера не відповідає' in streams[0]['reason'], streams
assert check.property('level') == 'attention', 'amber, never red: the main video flies the drone'
print('OK')
"""


def run(script, *args):
    env = dict(
        os.environ,
        APP_DIR=str(HERE),
        CAM2_WHY=WHY,
        QT_QPA_PLATFORM="offscreen",
        QT_QUICK_BACKEND="software",
        PYTHONIOENCODING="utf-8",
    )
    return subprocess.run(
        [sys.executable, "-", *args],
        input=script,
        cwd=HERE,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=120,
    )


def test_a_lost_camera_2_keeps_its_dimmed_button_with_the_reason(tmp_path):
    script = side.SCRIPT[: side.SCRIPT.index("tile = find(bar, 'sideTarget')")] + TILE
    env_look = str(tmp_path / "target-look.json")
    os.environ["LOOK_PATH"] = env_look
    try:
        result = run(script, "camera")
    finally:
        os.environ.pop("LOOK_PATH", None)
    assert result.returncode == 0 and "OK" in result.stdout, result.stdout[-2000:] + result.stderr[-3000:]


def test_hardware_has_the_red_line_of_a_cause_that_is_hardware_and_says_camera_2_once():
    script = "import os\n" + base.SCRIPT[: base.SCRIPT.index("bar = load(")] + HARDWARE
    result = run(script)
    assert result.returncode == 0 and "OK" in result.stdout, result.stdout[-2000:] + result.stderr[-3000:]
