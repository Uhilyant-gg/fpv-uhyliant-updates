"""The flight bar's «Обладнання» and «Зв’язок» say the worst of what their panels show (owner, 2026-12-05);
both panels can be open side by side, the last one opened at the right edge."""

import os
import subprocess
import sys
from pathlib import Path

from source_text import main_qml_text

from test_flight_bar_panels_qml import SCRIPT as PANELS_SCRIPT

# The mocked station (everything up to the first flight bar) is shared with test_flight_bar_panels_qml.
MOCKS = PANELS_SCRIPT[: PANELS_SCRIPT.index("bar = load(")]

SCRIPT = (
    MOCKS
    + r"""
from PySide6.QtCore import QObject
def emit(name, **values):
    props[name]._v.update(values)
    props[name].changed.emit()
    app.processEvents()

Diag = make('Diag', {'snapshot': 'QVariantMap'})
props['diagnosticsRuntime'] = Diag(snapshot={})
ctx.setContextProperty('diagnosticsRuntime', props['diagnosticsRuntime'])
video = {'streamId': 's1', 'state': 'playing', 'width': 1280, 'height': 720}
tele = {'connected': True, 'batteryVoltage': 16.4, 'freshness': {}}
emit('starlinkDish', status=dict(props['starlinkDish']._v['status'], alerts=[]))
emit('extraWindows', sources=[{'id': 'thermal', 'kind': 'thermal', 'name': 'Кам 2', 'number': 2, 'slot': 0}])
bar = load('FlightBar.qml', linkKind='local', linkKindLabel='Локальна мережа', linkStatus=statuses['c1']['local'],
           linkFps=30, video=video, telemetry=tele)
bar.setProperty('width', 1600)
hw = load('HardwarePanel.qml', video=video, telemetry=tele)
cp = load('ConnectionPanel.qml')
app.processEvents()
block = child(bar, 'flightBarHardware')
link = child(bar, 'flightBarLink')
hwcheck = [o for o in hw.findChildren(QObject) if o.property('reasons') is not None and o.property('pc') is not None][0]
def lvl(name):
    # the level of one of HardwareCheck's lines (the rows of the window are groups of them)
    value = hwcheck.property(name)
    value = value.toVariant() if hasattr(value, 'toVariant') else value
    return value['level']
def row_text(name):
    hw.setProperty('cameraOpen', True)
    app.processEvents()
    return child(hw, name).property('text')
def chain_link(key):
    from PySide6.QtQuick import QQuickItem
    stack = [cp.findChild(QQuickItem, 'connectionChain')]
    while stack:
        it = stack.pop()
        if it.objectName() == 'chainLink_' + key:
            keep.append(it)
            return it
        stack.extend(it.childItems())
    raise AssertionError(key)
red, amber, green, grey = (bar.property(n).name() for n in ('red', 'amber', 'green', 'sub'))

# Everything the panel shows is fine: the bar says so.
assert block.property('level') == 'ready' and block.property('value') == 'усе працює', block.property('value')
assert child(hw, 'hardwareTopText').property('text') == 'Летіти можна · усе працює'
assert child(hw, 'hardwareCamera').property('level') == 'ok' and lvl('camera') == 'ok'
# Who decodes the video (owner, 2026-12-06): the video card or the processor, on the camera's line.
hw.setProperty('decoder', 'gpu')
app.processEvents()
assert 'відеокарта' in row_text('hardwareCameraVideo'), row_text('hardwareCameraVideo')
hw.setProperty('decoder', 'cpu')
app.processEvents()
assert 'процесор' in row_text('hardwareCameraVideo')

# A red line in the panel = red «Обладнання» with the reason (owner's screenshot: «усе працює» over a red line).
bar.setProperty('video', {})
hw.setProperty('video', {})
app.processEvents()
assert child(hw, 'hardwareCamera').property('level') == 'bad' and lvl('camera') == 'bad'
assert block.property('level') == 'problem' and block.property('value') == 'камера: немає відео', block.property('value')

# Battery and GPS count too (CLAUDE.md: «the dot ignores battery/GPS»).
bar.setProperty('video', video); hw.setProperty('video', video)
low = dict(tele, cellVoltage=3.42, cellCount=4, gpsFix=1)
bar.setProperty('telemetry', low); hw.setProperty('telemetry', low)
app.processEvents()
assert lvl('power') == 'warn' and lvl('gps') == 'warn'
assert block.property('level') == 'attention' and block.property('value') == 'батарея: 3,42 В/банку (+1)', block.property('value')
empty = dict(low, cellVoltage=3.2)
bar.setProperty('telemetry', empty); hw.setProperty('telemetry', empty)
app.processEvents()
assert lvl('power') == 'warn' and block.property('level') == 'attention', 'on the ground only amber (owner 2026-12-21)'
bar.setProperty('telemetry', dict(empty, armed=True)); hw.setProperty('telemetry', dict(empty, armed=True))
app.processEvents()
assert lvl('power') == 'bad' and block.property('value') == 'батарея: 3,20 В/банку', block.property('value')
# П4: the station does not repair a battery.
assert child(hw, 'hardwareSummary').property('text') == 'Батарея розряджена: 3,20 В/банку.', child(hw, 'hardwareSummary').property('text')
# Н6 (audit 2.1.52): judged by the threshold of the battery message: Li-Ion at 3,2 V with 2,9 set is fine.
limits = make('Limits', {'alertThresholds': 'QVariantMap'})(alertThresholds={'cellVoltageMin': 2.9})
keep.append(limits); ctx.setContextProperty('station', limits); app.processEvents()
assert lvl('power') == 'ok' and block.property('level') != 'problem', (lvl('power'), block.property('value'))
limits._v['alertThresholds'] = {'cellVoltageMin': 3.6}; limits.changed.emit()
bar.setProperty('telemetry', dict(empty, armed=True, cellVoltage=3.55)); hw.setProperty('telemetry', dict(empty, armed=True, cellVoltage=3.55))
app.processEvents()
assert lvl('power') == 'bad', 'red in flight as its message'
bar.setProperty('telemetry', dict(empty, armed=False, cellVoltage=3.55)); hw.setProperty('telemetry', dict(empty, armed=False, cellVoltage=3.55))
app.processEvents()
assert lvl('power') == 'warn'
limits._v['alertThresholds'] = {'cellVoltageMin': 3.5}; limits.changed.emit()
bar.setProperty('telemetry', tele); hw.setProperty('telemetry', tele)
app.processEvents()

# A grey «ще не перевірено» is not «усе працює».
emit('cameraFeatures', features={'usb': {'device': 'P2 Pro', 'enabled': True}, 'health': {}}, healthText='ще не перевірено')
assert lvl('cameraHealth') == 'unknown'
assert block.property('level') == 'unknown' and block.property('value') == 'ще перевіряю', block.property('value')
assert 'Ще не все перевірено' in child(hw, 'hardwareSummary').property('text')
emit('cameraFeatures', features={'usb': {'device': 'P2 Pro', 'enabled': True}, 'health': {'videoService': True, 'tempC': 61}})
assert block.property('level') == 'ready'

# A camera window with frames: «усе працює» (the old «Зона» source is gone, owner 2026-12-16).
thermal_win = {'open': True, 'kind': 'video', 'streamId': 'thermal', 'number': 2, 'name': 'Кам 2', 'fps': 25}
thermal_src = {'id': 'thermal', 'kind': 'thermal', 'name': 'Кам 2', 'number': 2, 'slot': 0}
emit('extraWindows', windows=[thermal_win], sources=[thermal_src])
assert block.property('level') == 'ready' and block.property('value') == 'усе працює', block.property('value')
# A camera stream of its own without frames still says so.
emit('extraWindows', windows=[dict(thermal_win, fps=0)])
assert block.property('level') == 'attention' and block.property('value') == 'Кам 2: немає кадрів', block.property('value')
# Camera 2 cannot send at all, or the camera paused it, and the reason is known: it is told, never «підключення…» and
# «відновлює потік сама» (bench 2.1.47, a USB camera with MJPG only).
def said():
    lines = [str(r) for r in (hwcheck.property('reasons').toVariant() if hasattr(hwcheck.property('reasons'), 'toVariant') else hwcheck.property('reasons'))]
    s = hwcheck.property('streams')
    s = (s.toVariant() if hasattr(s, 'toVariant') else s)[0]
    row = child(hw, 'hardwareStreamRow2').property('value')
    hw.setProperty('expanded', True); app.processEvents()
    return ' | '.join(lines + [s['todo'], row])
no_way = 'не надсилає: ця USB-камера дає лише MJPG завеликого розміру'
emit('extraWindows', windows=[dict(thermal_win, fps=0, why=no_way)])
assert block.property('level') == 'attention' and block.property('value') == 'Кам 2: не надсилає', block.property('value')
assert no_way in said() and 'підключення' not in said() and 'сама' not in said(), said()
assert child(hw, 'hardwareTopText').property('text') == 'Летіти можна · Кам 2: не надсилає'
def todo():
    s = hwcheck.property('streams')
    return (s.toVariant() if hasattr(s, 'toVariant') else s)[0]['todo']
assert todo() == 'Ця USB-камера дає лише MJPG завеликого розміру. Для польоту камера 2 не потрібна.', todo()
pause = 'пауза — процесор камери зайнятий основним відео; повернеться саме'
emit('extraWindows', windows=[dict(thermal_win, fps=0, why='', rest=pause)])
assert block.property('level') == 'attention' and block.property('value') == 'Кам 2: пауза', block.property('value')
assert pause in said() and 'підключення' not in said() and 'перевірте' not in said(), said()
assert todo() == 'Процесор камери зайнятий основним відео; повернеться саме.', todo()
hot = 'зупинено — камера дрона перегрілась; повернеться саме, коли охолоне'
emit('extraWindows', windows=[dict(thermal_win, fps=0, why='', rest=hot)])
assert block.property('value') == 'Кам 2: зупинено' and hot in said() and 'пауза' not in said(), said()
assert todo() == 'Камера дрона перегрілась; повернеться саме, коли охолоне.', todo()
emit('extraWindows', windows=[dict(thermal_win, why='', rest='')])
assert block.property('level') == 'ready' and '25 к/с' in said(), said()
emit('extraWindows', windows=[thermal_win], sources=[dict(thermal_src, slot=-1)])
assert block.property('level') == 'ready'
# The USB device's line follows camera 2's own stream (2.1.33 bench: the camera no longer sends usb.enabled, and
# «USB-відео не працює» showed while camera 2 gave 25 fps).
emit('cameraFeatures', features={'usb': {'device': 'P2 Pro'}, 'health': {'videoService': True, 'tempC': 61}})
emit('extraWindows', windows=[thermal_win], sources=[thermal_src])
assert lvl('usb') == 'ok' and block.property('value') == 'усе працює', block.property('value')
emit('extraWindows', windows=[thermal_win], sources=[dict(thermal_src, slot=-1)])
assert lvl('usb') == 'off' and block.property('level') == 'ready'
emit('extraWindows', windows=[], sources=[])
assert lvl('usb') == 'warn' and block.property('value') == 'камера 2: немає відео', block.property('value')
# Camera 2 swapped in flight (owner 2026-12-22): the camera was read once, with the capture card in; the lines are about
# the device that is there now, and while none is, nobody is sent to check a cable.
Pip = make('Pip', {'noDevice': bool, 'available': bool, 'cameraId': str, 'deviceName': str, 'summary': str, 'lagging': bool, 'receivedKbps': int})
props['cameraPip'] = Pip(noDevice=True, available=False, cameraId='c1', deviceName='', summary='', lagging=False, receivedKbps=0)
ctx.setContextProperty('cameraPip', props['cameraPip'])
emit('cameraFeatures', usbText='USB Video · режими: 720x576 25 к/с')
app.processEvents()
assert lvl('usb') == 'off' and block.property('level') == 'ready', (lvl('usb'), block.property('value'))
usb_src = {'id': 'uh-thermal', 'kind': 'thermal', 'number': 2, 'slot': 0}
usb_win = {'open': True, 'kind': 'video', 'streamId': 'uh-thermal', 'number': 2, 'fps': 25}
def camera2():
    rows = hw.property('cameraRows')
    rows = rows.toVariant() if hasattr(rows, 'toVariant') else rows
    row = [r for r in rows if r['obj'] == 'hardwareCameraUsb'][0]
    stream = child(hw, 'hardwareStreamRow2')
    return stream.property('name'), row['k'], stream.property('value')
for label, device in (('Тепловізор · USB', 'Тепловізор USB (ircam-composite)'), ('Камера 2 · USB', 'Аналогова камера (граббер)')):
    emit('cameraPip', noDevice=False, available=True, deviceName=device)
    emit('extraWindows', windows=[dict(usb_win, name=label)], sources=[dict(usb_src, name=label)])
    assert camera2() == (label, device, '25 к/с'), camera2()
ctx.setContextProperty('cameraPip', None)
emit('cameraFeatures', features={'usb': {}, 'health': {'videoService': True, 'tempC': 61}})
assert lvl('usb') == 'off' and block.property('level') == 'ready'
emit('extraWindows', windows=[thermal_win], sources=[thermal_src])

# «Зв’язок»: an amber or red line of its panel is named in the link block's hint (the colours of the bar are
# link_panel.py's since 2026-12-23).
def now_said():
    hint = link.property('hint')
    return hint.split('Зараз: ')[1].split('. ')[0] if 'Зараз: ' in hint else ''
assert 'пінг до дрона 3 мс' in link.property('hint') and now_said() == '', link.property('hint')
emit('linkDoctor', delaySplit={'channel': 290, 'pc': 100, 'total': 390, 'measured': False, 'words': ''})
assert chain_link('channel').property('dot').name() == red and chain_link('channel').property('reason') == 'затримка по мережі 290 мс'
assert now_said() == 'затримка по мережі 290 мс', link.property('hint')
emit('linkDoctor', delaySplit={'channel': 29, 'pc': 100, 'total': 129, 'measured': False, 'words': ''})
assert now_said() == ''

# Setting up the flight screen: no drone, and both the panel and the bar say just that (nothing red).
emit('setupScreen', active=True)
bar.setProperty('video', {}); hw.setProperty('video', {}); bar.setProperty('telemetry', {}); hw.setProperty('telemetry', {})
app.processEvents()
assert lvl('camera') == 'off' and lvl('fc') == 'off'
assert child(hw, 'hardwareCamera').property('value') == 'дрона немає · налаштування екрана'
assert block.property('level') == 'unknown' and block.property('value') == 'дрона немає', block.property('value')
assert not link.property('visible'), 'no drone: nothing of a drone on the bar'
assert chain_link('channel').property('dot').name() == grey and chain_link('channel').property('reason') == 'не підключено'
assert chain_link('camera').property('dot').name() == grey and chain_link('pc').property('reason') == 'не підключено'
# «Виправлення» left the flight screen (owner, 2026-12-05): a fix the diagnostics know changes nothing here.
emit('diagnosticsRuntime', snapshot={'networkHealth': {'remediation': {'title': 'Оновити стан мережі'}}})
assert not link.property('visible')
emit('setupScreen', active=False)
print('ok')
"""
)

SHEETS = r"""
import sys
from pathlib import Path
from PySide6.QtCore import QObject, QUrl
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlComponent, QQmlEngine

app = QGuiApplication(sys.argv)
engine = QQmlEngine()
qml = '''
import QtQuick
import QtQuick.Controls
ApplicationWindow {
    id: w
    width: WIDTH; height: 900; visible: true
    Theme { id: theme }
    Item { id: flightBar; height: 44; visible: true }
    property var sideSheets: []
''' + MAIN_FUNCTIONS + '''
    SideSheet { id: a; objectName: "a" }
    SideSheet { id: b; objectName: "b" }
    SideSheet { id: c; objectName: "c" }
}
'''
def window(width):
    component = QQmlComponent(engine)
    component.setData(qml.replace('WIDTH', str(width)).encode(), QUrl.fromLocalFile(str(Path('Main.qml').resolve())))
    win = component.create()
    assert win is not None, [e.toString() for e in component.errors()]
    return component, win

def sheets(win):
    return [win.findChild(QObject, n) for n in 'abc']

def call(item, name):
    from PySide6.QtCore import QMetaObject
    QMetaObject.invokeMethod(item, name)
    app.processEvents()

keep = window(1920)
a, b, c = sheets(keep[1])
call(a, 'open')
assert a.property('x') == 1920 - 12 - 640, a.property('x')
call(b, 'open')
# The one opened last is at the right edge, the other to its left, both whole, no overlap.
assert b.property('x') == 1920 - 12 - 640 and a.property('x') == 1920 - 12 - 640 - 8 - 640, (a.property('x'), b.property('x'))
assert a.property('opened') and b.property('opened')
call(b, 'close')
assert a.property('x') == 1920 - 12 - 640, 'closing one moves the other back to the edge'
call(b, 'open'); call(c, 'open')
assert not a.property('opened') and b.property('opened') and c.property('opened'), 'at most two: the oldest closes'
# A smaller window: two still fit, each narrower.
small = window(1280)
a, b, c = sheets(small[1])
call(a, 'open'); call(b, 'open')
assert a.property('width') == b.property('width') == (1280 - 32) // 2, a.property('width')
assert a.property('x') + a.property('width') + 8 == b.property('x') and a.property('x') >= 0
# Too narrow for two: the new one replaces the old one.
tiny = window(800)
a, b, c = sheets(tiny[1])
call(a, 'open'); call(b, 'open')
assert not a.property('opened') and b.property('opened')
print('ok')
"""


def run(script):
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software")
    return subprocess.run(
        [sys.executable, "-c", script],
        cwd=Path(__file__).resolve().parent,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )


def test_bar_says_the_worst_of_its_panel():
    result = run(SCRIPT)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "ok" in result.stdout


def test_two_side_windows_side_by_side():
    main = main_qml_text()
    start = main.index("    function sideSheetOpened(")
    end = main.index("    // A block on the flight bar opens its window")
    script = "MAIN_FUNCTIONS = " + repr(main[start:end]) + "\n" + SHEETS
    result = run(script)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "ok" in result.stdout
