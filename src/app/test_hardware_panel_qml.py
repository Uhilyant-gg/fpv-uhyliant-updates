"""«Обладнання» in the approved design (owner 2026-12-15, docs/design/windows-concept): the verdict, six numbers, two
15-minute charts, one row per part (a click unfolds or opens its window), «Для діагностики» folded; everything stays inside
the 336 px of the 360 px side window and nothing overlaps."""

import os
import subprocess
import sys
from pathlib import Path

import test_flight_bar_panels_qml as base

SCRIPT_TAIL = r"""
import os
from PySide6.QtCore import QObject, QPointF
from PySide6.QtQuick import QQuickWindow
Trends = make('Trends', {'history': 'QVariantMap', 'tempArrow': str, 'cellArrow': str, 'tempWarning': str, 'cellWarning': str,
                         'warning': str, 'cellNow': float})
Left = make('Left', {'state': 'QVariantMap'})
Bc = make('Bc', {'streaming': bool, 'active': bool, 'elapsedText': str, 'bitrateText': str, 'destinationSet': bool,
                 'destinationMasked': str, 'protocol': str, 'options': 'QVariantMap'},
           {'stop': ((), None, lambda self: stops.append(1))})
Agent = make('Agent', {'agentText': str, 'enabled': bool, 'state': 'QVariantMap', 'report': 'QVariantMap', 'stuckText': str,
                       'controlOff': 'QVariantMap'},
             {'restartWhy': ((str,), str, lambda self, d: HELD[0]),
              'numbersFor': ((str, 'QVariant'), 'QVariantMap', lambda self, d, v: {'uptimeText': '37 хв', 'cpu': 64})})
Arm = make('Arm', {'reason': str, 'zone': str, 'checklist': 'QVariantList', 'holdNote': str})
stops = []
HELD = ['']
reboots = []
kept = []
def put(name, obj):
    kept.append(obj); props[name] = obj; ctx.setContextProperty(name, obj)
def emit(name, **values):
    props[name]._v.update(values); props[name].changed.emit(); app.processEvents()
HIST = {'temp': [58.0, 66.0, 80.0], 'cell': [4.2, 4.1, 4.02], 'step': 5, 'span': 900}
put('hardwareTrends', Trends(history=HIST, tempArrow='↑', cellArrow='↓', tempWarning='', cellWarning='', warning='', cellNow=4.02))
put('flightTimeLeft', Left(state={'available': True, 'seconds': 540.0, 'text': '9:00', 'level': 'warn', 'hint': ''}))
put('broadcastRuntime', Bc(streaming=True, active=True, elapsedText='18:04', bitrateText='2,5 Мбіт/с', destinationSet=True,
                           destinationMasked='youtube.com/live2/…', protocol='rtmp', options={'size': '720'}))
put('cameraAgent', Agent(agentText='працює · відповідь 12 мс', enabled=False, state={}, report={}, stuckText='', controlOff={}))
put('armBlock', Arm(reason='', zone='', checklist=[], holdNote=''))
Guard = make('Guard', {'rebooting': bool}, {'rebootConfirmed': ((), None, lambda self: reboots.append(1))})
put('cameraGuard', Guard(rebooting=False))
props['extraWindows']._v.update(windows=[], sources=[]); props['extraWindows'].changed.emit()
emit('cameraFeatures', features={'health': {'videoService': True, 'tempC': 80, 'cpuBusy': 96}, 'usb': {}}, healthText='чип 80 °C')
emit('controllerRuntime', health='ready', summary='Пульт готовий', absent=False)
tele = {'connected': True, 'batteryVoltage': 48.2, 'cellVoltage': 4.02, 'cellCount': 12, 'gpsFix': 3, 'satellites': 12}
hw = load('HardwarePanel.qml', video={'streamId': 's1', 'state': 'playing', 'width': 1280, 'height': 720}, telemetry=tele)
win = QQuickWindow(); win.resize(360, 1500); win.setColor('#1b2027')
hw.setProperty('parent', win.contentItem()); hw.setProperty('x', 12); hw.setProperty('y', 12); hw.setProperty('width', 336); hw.setProperty('height', 1400)
win.show()
for _ in range(20): app.processEvents()
def items(root):
    stack, out = [root], []
    while stack:
        it = stack.pop()
        out.append(it)
        stack += list(it.childItems())
    return out
def find(name):
    found = [o for o in items(hw) if o.objectName() == name]
    assert found, name
    keep.append(found[0])
    return found[0]
def tile(name):
    return find(name).property('valueText')

# The verdict: the same words as the flight bar; the header says the camera.
assert find('hardwareTitle').property('text') == 'Обладнання'
assert find('hardwareTopText').property('text') == 'Летіти можна · камера гаряча 80 °C', find('hardwareTopText').property('text')
assert find('hardwareSummary').property('text').startswith('Дайте камері охолонути')
# Six numbers, real data only («—» when not known).
assert [tile(n) for n in ('hardwareTileBattery', 'hardwareTileCell', 'hardwareTileLeft', 'hardwareTileTemp', 'hardwareTileCpu', 'hardwareTileRecord')] \
    == ['48,2', '4,02', '~9', '80', '96', '3,1'], [tile(n) for n in ('hardwareTileBattery', 'hardwareTileCell', 'hardwareTileLeft', 'hardwareTileTemp', 'hardwareTileCpu', 'hardwareTileRecord')]
emit('flightTimeLeft', state={'available': False, 'seconds': None, 'text': '—', 'level': '', 'hint': 'Дрон не летить'})
assert tile('hardwareTileLeft') == '—'
hw.setProperty('telemetry', {})
app.processEvents()
assert tile('hardwareTileBattery') == '—' and tile('hardwareTileCell') == '—'
hw.setProperty('telemetry', tele)
# Two charts of the last 15 minutes, from the runtime's short list.
assert find('tempChart').property('title') == 'Температура камери' and find('batteryChart').property('title') == 'Батарея на елемент'
assert len(find('tempChart').property('values')) == 3 and find('batteryChart').property('inverted') is True
assert find('tempChart').property('capacity') == 180

# Rows: the camera unfolds, the flight controller / Starlink / PC open their windows.
opened = []
for sig in ('openController', 'openStarlink', 'openRecording', 'openCameraSettings'):
    getattr(hw, sig).connect(lambda s=sig: opened.append(s))
assert hw.property('cameraOpen') is False and not hw.property('expanded')
find('hardwareCamera').toggled.emit(); app.processEvents()
assert hw.property('cameraOpen') is True and hw.property('expanded')
assert find('hardwareCameraUptime').property('text') == '37 хв'
assert find('hardwareCameraVideo').property('text') == 'H.265 · 1280×720 · 30 к/с · 3,2 Мбіт/с', find('hardwareCameraVideo').property('text')
assert not [o for o in items(hw) if o.objectName() == 'hardwareCameraMemory'], 'no camera reports memory: no empty row'
# A warn «камера гаряча» names itself (and what to do) when the row is unfolded, plus a «Температура» row.
_att = find('hardwareCameraAttention0').property('text')
assert _att.startswith('Камера гаряча 80 °C') and 'охолонути' in _att, _att
# Every number once (owner 2026-12-23): temperature, CPU and preset are not repeated under the tiles.
assert not [o for o in items(hw) if o.objectName() in ('hardwareCameraTemp', 'hardwareCameraCpu', 'hardwareCameraPreset', 'hardwareCameraPresets')]
assert not find('hardwareCameraSettings').property('visible'), '«⚙ Камера» only when the sheet can open it'
hw.setProperty('cameraSettingsWired', True); app.processEvents()
assert find('hardwareCameraSettings').property('visible')
find('hardwareCameraSettings').clicked.emit()
find('hardwareStarlinkRow').activated.emit(); find('hardwareRecord').activated.emit()
assert opened == ['openCameraSettings', 'openStarlink', 'openRecording'], opened
# Each device row does its own thing (owner 2026-12-16: «Польотник» opened the radio's settings).
def row_opens(name):
    del opened[:]
    row = find(name)
    (row.activated if row.property('opens') else row.toggled).emit()
    app.processEvents()
    return list(opened)
assert row_opens('hardwareFcRow') == [] and hw.property('fcOpen') is True, '«Польотник» unfolds, never the radio'
assert find('hardwareFcProtocol') is not None and find('hardwareFcArm') is not None and find('hardwareFcData').property('text') == 'надходять'
assert row_opens('hardwareRadioRow') == ['openController']
assert row_opens('hardwareStarlinkRow') == ['openStarlink']
assert row_opens('hardwareRecord') == ['openRecording']
hw.setProperty('fcOpen', False); app.processEvents()
# «Перезапустити камеру»: always asks; in the air the warning is stronger, never blocked (owner 2026-12-16).
def inside(name):
    found = hw.findChild(QObject, name) or [o for o in items(win.contentItem()) if o.objectName() == name][0]
    keep.append(found)
    return found
hw.setProperty('cameraOpen', True); app.processEvents()
for armed, button in ((False, 'Перезапустити'), (True, 'Перезапустити в польоті')):
    hw.setProperty('telemetry', dict(tele, armed=armed)); app.processEvents()
    find('hardwareCameraReboot').clicked.emit(); app.processEvents()
    assert inside('hardwareRebootDialog').property('visible') and reboots == ([] if not armed else [])
    assert inside('hardwareRebootYes').property('text') == button, inside('hardwareRebootYes').property('text')
    said = inside('hardwareRebootText').property('text')
    assert said.startswith('Дрон у повітрі') == armed and '~60 с' in said or not armed and 'на 60 с' in said, said
    inside('hardwareRebootCancel').clicked.emit(); app.processEvents()
    assert reboots == []
assert find('hardwareCameraReboot').property('enabled'), 'never blocked in the air'
find('hardwareCameraReboot').clicked.emit(); app.processEvents()
inside('hardwareRebootYes').clicked.emit(); app.processEvents()
assert reboots == [1]
assert not find('hardwareRebootHeld').property('visible')
find('hardwareCameraReboot').clicked.emit(); HELD[0] = 'Дроном керує інша станція'; emit('cameraAgent', report={'x': 1})
assert not inside('hardwareRebootYes').property('enabled'), 'the controls were handed over while it asked'
assert not find('hardwareCameraReboot').property('enabled') and find('hardwareRebootHeld').property('visible')
assert find('hardwareRebootHeld').property('text') == HELD[0]
inside('hardwareRebootCancel').clicked.emit(); HELD[0] = ''; emit('cameraAgent', report={})
assert find('hardwareCameraReboot').property('enabled')
emit('cameraGuard', rebooting=True)
assert find('hardwareCamera').property('value') == 'перезапускається…' and not find('hardwareCameraReboot').property('enabled')
emit('cameraGuard', rebooting=False)
assert find('hardwareCamera').property('value') != 'перезапускається…'
hw.setProperty('telemetry', tele); app.processEvents()
# The broadcast: its numbers, «Зупинити».
assert find('hardwareBroadcast').property('value') == '18:04 · 2,5 Мбіт/с'
find('hardwareBroadcast').toggled.emit(); app.processEvents()
# The broadcast settings are one click from the unfolded row, and «Пульт» has its own row (owner 2026-12-16).
_asked = []
hw.openBroadcast.connect(lambda: _asked.append('broadcast'))
hw.openController.connect(lambda: _asked.append('radio'))
find('hardwareBroadcastSettings').clicked.emit(); find('hardwareRadioRow').activated.emit()
assert _asked == ['broadcast', 'radio'], _asked
assert find('hardwareBroadcastWhere').property('text') == 'RTMP · youtube.com/live2/…'
assert find('hardwareBroadcastQuality').property('text') == '720p · 2,5 Мбіт/с'
assert find('hardwareBroadcastDelay').property('text') == '—', 'viewers and their delay are not known to the station'
assert find('hardwareBroadcastStop').property('visible')
find('hardwareBroadcastStop').clicked.emit()
assert stops == [1]
emit('broadcastRuntime', streaming=False, active=False)
assert find('hardwareBroadcast').property('value') == 'вимкнено' and not find('hardwareBroadcastStop').property('visible')
emit('broadcastRuntime', destinationSet=False)
assert find('hardwareBroadcast').property('value') == 'немає адреси'
# No «Для діагностики» any more.
assert not [o for o in items(hw) if o.objectName() in ('hardwareDiag', 'hardwareDiagBody', 'hardwareSoftwareInfo')]

# Nothing leaves the 336 px of the window.
for it in items(hw):
    if it.property('visible') and it.property('width') and it.metaObject().className().startswith('QQuick'):
        p = it.mapToItem(hw, QPointF(0, 0))
        # + 3 px: the × of the header sits that far out on purpose
        assert p.x() >= -0.5 and p.x() + it.property('width') <= 336 + 3.5, (it.objectName() or it.metaObject().className(), p.x(), it.property('width'))
assert hw.property('fitHeight') > 300

# ARM blocked: red, the reason and what to do.
emit('armBlock', reason='камера: готую камеру', checklist=[{'key': 'video', 'label': 'Відео', 'level': 'bad', 'text': 'камера: готую камеру'}])
assert find('hardwareTopText').property('text') == 'Летіти не можна · камера: готую камеру'
assert find('hardwareSummary').property('text').startswith('Станція готує камеру сама.')
assert 'напряму' not in find('hardwareSummary').property('text'), 'nothing says how the radio is wired'
# Steered through the station: it says «станція тримає ARM» only when it does.
emit('cameraAgent', enabled=True)
assert 'Станція тримає тумблер ARM' in find('hardwareSummary').property('text')
emit('armBlock', holdNote='Станція його не втримає. Не вмикайте ARM.')
assert find('hardwareSummary').property('text').endswith('Станція його не втримає. Не вмикайте ARM.')
emit('cameraAgent', enabled=False)
assert 'Керування йде не через станцію' in find('hardwareSummary').property('text')
emit('armBlock', reason='', checklist=[], holdNote='')

# The restart the station ordered (bench 2.1.44, bug 3): no «Летіти не можна», no advice to power-cycle the drone.
def texts():
    return ' | '.join(str(i.property('text')) for i in items(hw) if i.property('visible') and i.property('text'))
emit('linkMonitor', lost=True, lostSeconds=20, rebooting=True, cameraRestarting=True)
emit('cameraAgent', agentText='не відповідає')
emit('armBlock', reason='камера перезапускається', zone='restart')
hw.setProperty('telemetry', {'connected': False}); app.processEvents()
assert find('hardwareTopText').property('text') == 'Камера перезапускається', find('hardwareTopText').property('text')
assert 'саме' in find('hardwareSummary').property('text') or 'самі' in find('hardwareSummary').property('text')
said = texts()
assert 'имкніть і ввімкніть дрон' not in said and 'Летіти не можна' not in said and 'немає кадрів' not in said, said
# It did not come back: the real alarm, with what to do.
# Bench 2.1.47, bug 8: a green dot next to «Польотник: немає даних» (the port's own state still said «дані надходять»).
put('flightAlerts', make('SeenFc', {'telemetrySeen': bool})(telemetrySeen=True))
put('fcLink', make('PortFc', {'expecting': bool, 'text': str, 'streaming': bool, 'manual': 'QVariantMap', 'bauds': 'QVariantList', 'ports': 'QVariantList', 'auditBusy': bool, 'uartAuditText': str}, {})(
    expecting=False, text='дані надходять', streaming=True, manual={}, bauds=[], ports=[], auditBusy=False, uartAuditText=''))
hw.setProperty('telemetry', {}); hw.setProperty('telemetry', {'connected': False}); app.processEvents()
def fc_dot():
    dots = find('hardwareFcRow').property('dots')
    return (dots.toVariant() if hasattr(dots, 'toVariant') else dots)[0]
assert hw.property('fcWord') == 'немає даних' and fc_dot() == 'unknown', (hw.property('fcWord'), fc_dot())
hw.setProperty('telemetry', tele); app.processEvents()
assert fc_dot() == 'ok', 'its data come: green again'
hw.setProperty('telemetry', {'connected': False}); app.processEvents()
emit('linkMonitor', rebooting=False, cameraRestarting=False)
emit('armBlock', reason='відео втрачено', zone='other')
assert find('hardwareTopText').property('text') == 'Летіти не можна · відео втрачено'
emit('linkMonitor', lost=False, lostSeconds=0)
emit('cameraAgent', agentText='працює · відповідь 12 мс')
emit('armBlock', reason='', zone='')
hw.setProperty('telemetry', tele); app.processEvents()

emit('cameraFeatures', features={'health': {'videoService': True, 'tempC': 61, 'cpuBusy': 30}, 'usb': {}})
# No radio on this PC: amber, in plain words, with a way to set it up.
emit('controllerRuntime', health='unknown', summary='Пульт не знайдено', absent=True)
assert find('hardwareTopText').property('text') == 'Летіти можна · пульт не підключено', find('hardwareTopText').property('text')
assert hw.property('radioValue') == 'не підключено'
assert find('hardwareRecord').property('dots') is not None
# A low battery on the ground is only amber, even below 3,3 V, and ARM stays free (owner 2026-12-21).
emit('controllerRuntime', health='ready', summary='Пульт готовий', absent=False)
for cell in (3.47, 3.2):
    hw.setProperty('telemetry', dict(tele, armed=False, cellVoltage=cell, batteryVoltage=cell * 12)); app.processEvents()
    said = find('hardwareTopText').property('text')
    assert said == 'Летіти можна · батарея: %s В/банку — низька' % ('%.2f' % cell).replace('.', ','), said
    assert find('hardwareSummary').property('text') == 'Замініть акумулятор на заряджений перед польотом.'
# In flight a flat battery stays red.
hw.setProperty('telemetry', dict(tele, armed=True, cellVoltage=3.2)); app.processEvents()
assert find('hardwareTopText').property('text').startswith('Є несправність · батарея')
hw.setProperty('telemetry', tele); app.processEvents()
# An old «the video service does not run» never outvotes the picture on the screen (bench 2.1.53, F1).
good_features = {'health': {'videoService': True, 'tempC': 61, 'cpuBusy': 30}, 'usb': {}}
emit('cameraFeatures', features=dict(good_features, health={'videoService': False, 'tempC': 61, 'cpuBusy': 30}))
assert 'відеосервіс' not in find('hardwareTopText').property('text'), find('hardwareTopText').property('text')
playing = hw.property('video')
hw.setProperty('video', {'streamId': 's1', 'state': 'connecting'}); app.processEvents()
assert find('hardwareTopText').property('text') == 'Є несправність · відеосервіс камери впав', find('hardwareTopText').property('text')
hw.setProperty('video', playing); emit('cameraFeatures', features=good_features)
# The ARM switch was up before «▶» (bench 2.1.45, bug 2): the drone does not listen to a radio that is itself fine.
from camera_agent_wire import CONTROL_ARM_UP
emit('controllerRuntime', health='ready', summary='Пульт готовий', absent=False)
emit('cameraAgent', controlOff=dict(CONTROL_ARM_UP))
assert find('hardwareTopText').property('text') == 'Летіти не можна · вимкніть ARM на пульті', find('hardwareTopText').property('text')
assert find('hardwareSummary').property('text') == CONTROL_ARM_UP['todo'], find('hardwareSummary').property('text')
assert hw.property('radioValue') == 'вимкніть ARM на пульті', hw.property('radioValue')
if os.environ.get('UH_SHOT_ARM'):
    win.grabWindow().save(os.environ['UH_SHOT_ARM'])
# The controller would not notice a lost link: red, but a warning only (owner 2026-12-24), so never «Летіти не можна».
import fc_failsafe
hole = fc_failsafe.line(fc_failsafe.FS_THR)
emit('cameraAgent', controlOff=hole)
assert find('hardwareTopText').property('text') == 'Летіти небезпечно · увімкніть FS_THR_ENABLE', find('hardwareTopText').property('text')
assert find('hardwareSummary').property('text') == hole['todo'], find('hardwareSummary').property('text')
if os.environ.get('UH_SHOT_FAILSAFE'):
    win.grabWindow().save(os.environ['UH_SHOT_FAILSAFE'])
# Crossed sticks (stick_axes): the pair by name, a warning only.
from stick_axes import StickAxes
crossed = StickAxes()
crossed.wrong = {'крен': 'рискання', 'рискання': 'крен'}
emit('cameraAgent', controlOff=crossed.line())
assert find('hardwareTopText').property('text') == 'Летіти небезпечно · крен і рискання переплутані', find('hardwareTopText').property('text')
if os.environ.get('UH_SHOT_STICKS'):
    win.grabWindow().save(os.environ['UH_SHOT_STICKS'])
emit('cameraAgent', controlOff=fc_failsafe.line(fc_failsafe.UNKNOWN))
assert find('hardwareTopText').property('text') == 'Летіти можна · перевірте фейлсейв дрона', find('hardwareTopText').property('text')
# Which switch is ARM is not known yet (bench 2.1.46, bug 1): no green over controls that are off, and no alarm.
from camera_agent_wire import CONTROL_MAP_WAIT
emit('cameraAgent', controlOff=dict(CONTROL_MAP_WAIT))
assert find('hardwareTopText').property('text') == 'Перевіряю обладнання…', find('hardwareTopText').property('text')
emit('cameraAgent', controlOff={})
# The camera is back after a restart in flight, the controller's data are not (bench 2.1.46, bug 2): never green.
Seen = make('Seen', {'telemetrySeen': bool})
put('flightAlerts', Seen(telemetrySeen=True))
emit('linkMonitor', lost=False, lostSeconds=0, rebooting=False, cameraRestarting=True)
hw.setProperty('telemetry', {'connected': False}); app.processEvents()
assert find('hardwareTopText').property('text') == 'Перевіряю обладнання…', find('hardwareTopText').property('text')
emit('linkMonitor', cameraRestarting=False)
# П5 (audit 2.1.52): amber as its message, and never «Летіти можна» over it.
assert find('hardwareTopText').property('text') == 'Немає даних польотника' and find('hardwareTop').property('level') == 'attention', find('hardwareTopText').property('text')
# «▶» just pressed: the controller's data are due in a few seconds, no amber «польотник не видно» yet (bench 2.1.46).
put('flightAlerts', Seen(telemetrySeen=False))
Expecting = make('Expecting', {'expecting': bool, 'text': str, 'streaming': bool, 'manual': 'QVariantMap', 'bauds': 'QVariantList', 'ports': 'QVariantList', 'auditBusy': bool, 'uartAuditText': str}, {})
put('fcLink', Expecting(expecting=True, text='чекаю дані', streaming=False, manual={}, bauds=[], ports=[], auditBusy=False, uartAuditText=''))
hw.setProperty('telemetry', {}); hw.setProperty('telemetry', {'connected': False}); app.processEvents()
assert find('hardwareTopText').property('text') == 'Перевіряю обладнання…', find('hardwareTopText').property('text')
emit('fcLink', expecting=False)
assert 'польотник не видно' in find('hardwareTopText').property('text'), find('hardwareTopText').property('text')
emit('fcLink', streaming=True, text='дані надходять')
put('flightAlerts', Seen(telemetrySeen=True))
hw.setProperty('telemetry', tele); app.processEvents()
# All is well again.
emit('controllerRuntime', health='ready', summary='Пульт готовий', absent=False)
assert find('hardwareTopText').property('text') == 'Летіти можна · усе працює', find('hardwareTopText').property('text')
shot = os.environ.get('UH_SHOT')
if shot:
    win.grabWindow().save(shot)
print('ok')
"""


def test_hardware_window_in_the_approved_design():
    script = base.SCRIPT[: base.SCRIPT.index("bar = load(")] + SCRIPT_TAIL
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
