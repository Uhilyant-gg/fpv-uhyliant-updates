"""The flight bar by the owner's design of 2026-12-23: fixed places, one message. A standing picture is red on «Зв’язок»
and «Обладнання» at once (owner 2026-12-24), every other cause on one of them.

The bar is fed by the real model (link_panel.py); the event is the owner's «це жах»: the camera stops sending video
while the controls work, the controller's data go with it and ARM is held for it. Before: five red places."""

import os
import subprocess
import sys
from pathlib import Path

import test_flight_bar_panels_qml as base

HERE = Path(__file__).resolve().parent

SCENE = r"""
from link_panel import LinkPanel
from PySide6.QtCore import QMetaObject, Q_RETURN_ARG
from PySide6.QtQuick import QQuickItem, QQuickWindow

Monitor = make('Monitor', {'history': 'QVariantList', 'fps': int, 'lost': bool, 'lostSeconds': int, 'frameSize': str,
                           'rebooting': bool, 'cameraRestarting': bool, 'text': str, 'justRestored': bool, 'held': bool,
                           'lastFrameShown': bool, 'lastFramePhoto': bool, 'photoSeconds': int})
Words = make('Words', {'details': 'QVariantMap', 'text': str, 'level': str, 'delaySplit': 'QVariantMap', 'advice': 'QVariantList'})
Alerts = make('Alerts', {'active': bool, 'level': str, 'text': str, 'alerts': 'QVariantList', 'telemetrySeen': bool,
                         'linkQualitySeen': bool})
Thresholds = make('Thresholds', {'alertThresholds': 'QVariantMap', 'osdEnabled': bool})
Model = make('Model', {'state': 'QVariantMap', 'sound': bool})
monitor = Monitor(history=[30, 30], fps=30, lost=False, lostSeconds=0, frameSize='1280×720', rebooting=False,
                  cameraRestarting=False, text='', justRestored=False, held=False, lastFrameShown=False,
                  lastFramePhoto=False, photoSeconds=0)
words = Words(details={'hasStream': True, 'kbps': 4200, 'lossPct': 0.0}, text='', level='ok',
              delaySplit={'total': 95}, advice=[])
alerts = Alerts(active=False, level='warning', text='', alerts=[], telemetrySeen=True, linkQualitySeen=False)
thresholds = Thresholds(alertThresholds={'showLink': 1}, osdEnabled=True)
Agent = make('Agent', {'enabled': bool, 'agentText': str, 'stuckText': str, 'controlOff': 'QVariantMap'})  # the station holds ARM itself: the chip was red for this event
# camera_pip: a camera 2 this drone had is not there (lostText), bench 2.1.50
Pip = make('Pip', {'lostText': str, 'lagging': bool, 'usbTrouble': str, 'usbTroubleTodo': str, 'noDevice': bool})
pip = Pip(lostText='', lagging=False, usbTrouble='', usbTroubleTodo='', noDevice=False)
props['cameraPip'] = pip
ctx.setContextProperty('cameraPip', pip)
model = LinkPanel()
linked = Model(state={}, sound=True)
for name, obj in (('linkMonitor', monitor), ('linkDoctor', words), ('flightAlerts', alerts), ('station', thresholds),
                  ('linkPanel', linked), ('cameraAgent', Agent(enabled=True, agentText='працює', stuckText='', controlOff={}))):
    props[name] = obj
    ctx.setContextProperty(name, obj)
GOOD = dict(frameAge=0.03, seenFrame=True, videoMs=95, fps=30, lossPct=0.0, frozenMs=0, controls=True, lostWhy='',
            silentS=0.1, agentState='active', rttMs=40, ctrlLossPct=0.0, holdS=None, restarting=False, key='c1')
clock = [0.0]
def run_model(seconds, **change):
    for _ in range(int(round(seconds / 0.2))):
        clock[0] += 0.2
        sample = dict(GOOD, **change)
        if change.get('frameAge'):
            sample['frameAge'] = change['frameAge'] + run_model.gone
            run_model.gone += 0.2
        linked._v['state'] = model.update(clock[0], sample)
run_model.gone = 0.0

def emit(obj, **values):
    obj._v.update(values)
    obj.changed.emit()
    app.processEvents()

video = {'streamId': 's1', 'state': 'playing', 'width': 1280, 'height': 720}
tele = {'connected': True, 'batteryVoltage': 16.4, 'freshness': {}}
props['extraWindows']._v.update(windows=[], sources=[])
# Every line of «Обладнання» is well: «Усе працює» is said only then (audit 2.1.52, П3).
props['cameraFeatures']._v['features'] = {'usb': {}, 'health': {'videoService': True, 'tempC': 61}}
bar = load('FlightBar.qml', linkKind='local', linkKindLabel='Локальна мережа', linkStatus=statuses['c1']['local'],
           linkFps=30, video=video, telemetry=tele)
messages = load('FlightMessages.qml')
win = QQuickWindow(); win.resize(1366, 60); win.setColor('#0b0f14')
bar.setProperty('parent', win.contentItem()); bar.setProperty('width', 1366); win.show()

def settle():
    for obj in (linked, alerts, monitor, words, props['armBlock']):
        obj.changed.emit()
    bar.setProperty('messages', messages.property('items'))
    import time
    end = time.monotonic() + 0.12
    while time.monotonic() < end:
        app.processEvents(); time.sleep(0.01)

def good():
    run_model(20)
    settle()

def camera_stopped():
    run_model(2, frameAge=0.4, fps=0, videoMs=None)
    emit(monitor, lost=True, lostSeconds=2, fps=0, text='Відео немає: камера не шле відео')
    emit(words, text='камера не шле відео', level='bad', details={'hasStream': False, 'kbps': 0, 'lossPct': 0.0})
    critical = {'code': 'telemetry-lost', 'level': 'critical', 'text': 'Телеметрію втрачено'}
    emit(alerts, active=True, level='critical', text=critical['text'], alerts=[critical])
    emit(props['armBlock'], reason='відео втрачено', zone='other')
    bar.setProperty('linkLost', True); bar.setProperty('linkLostSeconds', 2); bar.setProperty('linkFps', 0)
    bar.setProperty('video', dict(video, state='stalled')); bar.setProperty('telemetry', {'connected': False})
    settle()
"""

CHECKS = r"""
RED = QColor(bar.property('red')).name()
from PySide6.QtCore import Property, Signal
class Pilot(QObject):
    changed = Signal()
    controlRole = Property(str, lambda s: 'pilot', notify=changed)
    stations = Property('QVariantList', lambda s: [{'id': 'b', 'station': 'ПК Б', 'pilot': '', 'label': 'станція «ПК Б»'}] * 2, notify=changed)
    offer = Property('QVariantMap', lambda s: {}, notify=changed)
def walk(item):
    yield item
    for c in item.childItems():
        yield from walk(c)
def part(name):
    found = bar.findChild(QQuickItem, name) or next((o for o in walk(bar) if o.objectName() == name), None)
    assert found is not None, name
    keep.append(found)
    return found
def places():
    out = {}
    for name in ('flightBarStreams', 'flightBarLink', 'flightBarChartsOpen', 'flightBarLinkOpen', 'flightBarHardware', 'dvrToggle',
                 'broadcastToggle', 'flightBarLeave'):
        it = part(name)
        out[name] = (round(it.mapToScene(QPointF(0, 0)).x()), round(it.property('width')))
    return out
def red_texts():
    return [str(o.property('text')) for o in walk(bar) if o.property('text') and o.property('visible')
            and o.property('color') is not None and hasattr(o.property('color'), 'name') and o.property('color').name() == RED]
def told():
    return part('messageLineText').property('text')
def value(row):
    return part(row).findChild(QObject, 'linkValue').property('text')

good()
assert told() == 'Усе працює', told()
assert (value('flightBarLinkControls'), value('flightBarLinkVideo')) == ('40 мс', '95 мс'), (value('flightBarLinkControls'), value('flightBarLinkVideo'), linked._v['state'])
assert part('flightBarLine').property('color').name() == QColor(bar.property('green')).name()
# The «Зв’язок» button (owner 2026-12-23): beside Starlink and «Обладнання», opens its window, never a second red.
opened = []
bar.openConnection.connect(lambda: opened.append(1))
part('flightBarLinkOpen').clicked.emit()
assert opened == [1] and part('flightBarLinkOpen').property('caption') == 'Зв’язок'
# The graphs' button (owner 2026-12-23): one click to «Графіки потоків».
charts = []
bar.openCharts.connect(lambda: charts.append(1))
part('flightBarChartsOpen').clicked.emit()
assert charts == [1] and part('flightBarChartsOpen').property('caption') == 'Графіки потоків'
# Green, yellow (a trouble that does not stop the flight) or red (critical): owner 2026-12-23.
assert part('flightBarLinkOpen').property('stateless') is False and part('flightBarLinkOpen').property('level') == 'ready'
# Every message is in the one slot (owner 2026-12-23): no ARM chip beside it.
assert bar.findChild(QQuickItem, 'flightBarArmChip') is None
calm = places()
def lines():
    out = QMetaObject.invokeMethod(bar, 'lineItems', Q_RETURN_ARG('QVariant'))
    out = out.toVariant() if hasattr(out, 'toVariant') else out
    return [(m['level'], m['text']) for m in out]
# The link window's button is yellow for a yellow link.
linked._v['state'] = dict(linked._v['state'], line='warn', places={'link': 'warn', 'hardware': 'off'}); linked.changed.emit(); settle()
assert part('flightBarLinkOpen').property('level') == 'attention', (lines(), part('flightBarLinkOpen').property('level'))
good()
# A ban of its own (never a low battery: that one blocks nothing, owner 2026-12-21) is a message there: red while the station holds ARM.
emit(props['armBlock'], reason='камера: ще не готова', zone='other')
settle()
assert told() == 'ARM заборонено: камера: ще не готова', told()
assert places() == calm, (calm, places())
emit(props['cameraAgent'], enabled=False)  # control goes past the station: it can only ask
settle()
assert lines()[0] == ('warn', 'ARM заборонено: камера: ще не готова'), lines()
emit(props['cameraAgent'], enabled=True)
emit(props['armBlock'], reason='', zone='')
settle()
assert told() == 'Усе працює', told()
assert red_texts() == [], red_texts()  # REC is never red (owner 2026-12-25)
# Another alert in the line does not hide that the controller's data are missing; a telemetry alert says it itself.
bar.setProperty('telemetry', {'connected': False}); settle()
for _code, _hidden in (('cell-voltage-low', False), ('telemetry-lost', True)):
    emit(alerts, active=True, level='critical', text=_code, alerts=[{'code': _code, 'level': 'critical', 'text': _code}]); settle()
    assert (('warn', 'Відео є, даних польотника немає') not in lines()) is _hidden, (_code, lines())
emit(alerts, active=False, level='warning', text='', alerts=[])
bar.setProperty('telemetry', tele); settle(); good()

# The cause decides the place (owner 2026-12-23, bench 2.1.50: he switched his radio off and the red went to «Зв’язок»):
# this PC's radio is hardware. One red place: the message names the radio, «Обладнання» is red, «Зв’язок» stays green.
ANTENNA = '\ueccb'
run_model(4, lostWhy='пульт не відповідає'); settle()
assert told().startswith('Пульт не відповідає') and told().endswith('команди не доходять · відео є'), told()
assert value('flightBarLinkControls') == 'немає' and value('flightBarLinkVideo') == '95 мс'
assert part('flightBarLine').property('color').name() == RED
assert part('flightBarHardware').property('level') == 'problem', part('flightBarHardware').property('level')
assert part('flightBarHardware').property('value') == told()
assert part('flightBarLinkOpen').property('level') == 'ready', part('flightBarLinkOpen').property('level')
assert ANTENNA not in red_texts() and 'немає' in red_texts() and told() in red_texts(), red_texts()
assert places() == calm, (calm, places())
if os.environ.get('UH_TOPBAR_SHOT'):
    win.grabWindow().save(os.environ['UH_TOPBAR_SHOT'] + '-radio.png')
good()
assert told() == 'Усе працює' and part('flightBarHardware').property('level') != 'problem', told()

# A camera 2 this drone had went deaf or left the bus (bench 2.1.50: «Усе працює», a green line, its button gone): one
# amber message in the slot, never red (the main video flies the drone), gone by itself with its picture.
DEAF = 'Камера 2 не відповідає · камера дрона пробує повернути її'
emit(pip, lostText=DEAF); settle()
assert told() == DEAF and lines() == [('warn', DEAF)], lines()
assert part('messageLineText').property('color').name() == QColor(bar.property('amber')).name()
assert part('flightBarLine').property('color').name() == QColor(bar.property('green')).name(), 'the line is the link\'s'
assert part('flightBarLinkOpen').property('level') == 'ready' and red_texts() == [], red_texts()
assert places() == calm, (calm, places())
if os.environ.get('UH_TOPBAR_SHOT'):
    win.grabWindow().save(os.environ['UH_TOPBAR_SHOT'] + '-camera2.png')
run_model(4, lostWhy='пульт не відповідає'); settle()  # a red cause: it comes first
assert told().startswith('Пульт не відповідає') and ('warn', DEAF) in lines(), lines()  # both are true (bench 2.1.53, F7)
good(); run_model(3, frameAge=3, fps=0, videoMs=None); settle()
assert not any(t == DEAF for _level, t in lines()), ('the flown video is lost: the same cause', lines())
good()
assert told() == DEAF
emit(pip, lostText=''); settle()
assert told() == 'Усе працює', told()

# Audit 2.1.52. Н1: «Чистий екран» opens the bar for every red message, those the bar makes itself too, alone and with
# «Керування з пульта втрачено» of flightMessages.
assert bar.property('hasBad') is False
CONTROL_LOST = [{'key': 'control', 'order': 0, 'level': 'bad', 'text': 'Керування з пульта втрачено', 'detail': ''}]
def with_control(on):
    bar.setProperty('messages', CONTROL_LOST if on else []); app.processEvents()
for together in (False, True):
    for cause, first in ((dict(silentS=3), 'Немає відповіді від камери'), (dict(frameAge=3, fps=0, videoMs=None), 'Картинка стоїть')):
        good(); run_model(3, **cause); settle(); with_control(together)
        assert bar.property('hasBad') is True and any(first in t for _l, t in lines()), (cause, together, lines())
    good()
    emit(props['cameraAgent'], enabled=True); emit(props['armBlock'], reason='камера: перегрів', zone='other'); settle(); with_control(together)
    assert bar.property('hasBad') is True and any('ARM заборонено' in t for _l, t in lines()), (together, lines())
    emit(props['armBlock'], reason='', zone=''); emit(props['cameraAgent'], enabled=False)
good()
assert bar.property('hasBad') is False and told() == 'Усе працює', lines()
# Н3: no button of the bar keeps the keyboard (the space bar pressed REC again).
for name in ('flightBarStream1', 'flightBarLink', 'messageLine', 'flightBarChartsOpen', 'flightBarHardware', 'dvrToggle',
             'broadcastToggle', 'flightBarLeave', 'flightBarHide'):
    policy = part(name).property('focusPolicy')
    assert getattr(policy, 'value', policy) == 0, (name, policy)
# П3: «Усе працює» is never said beside a coloured icon.
emit(props['dvrRuntime'], lowSpace=True); settle()
assert part('flightBarHardware').property('level') == 'attention' and told() == '', told()
emit(props['dvrRuntime'], lowSpace=False); settle()
assert told() == 'Усе працює', told()
# П6: the station's own restart is blue on «Зв’язок» too.
emit(monitor, lost=True, rebooting=True, cameraRestarting=True); bar.setProperty('linkLost', True); settle()
assert part('flightBarLinkOpen').property('level') == 'busy', part('flightBarLinkOpen').property('level')
emit(monitor, lost=False, rebooting=False, cameraRestarting=False); bar.setProperty('linkLost', False); good()
run_model.gone = 0.0

camera_stopped()
assert told().startswith('Картинка стоїть 2 с') and told().endswith('керування працює'), told()
assert value('flightBarLinkVideo') == 'немає' and value('flightBarLinkControls') == '40 мс'
assert part('flightBarLine').property('color').name() == RED
assert places() == calm, (calm, places())
assert part('flightBarLinkOpen').property('level') == 'problem' and part('flightBarLinkOpen').property('stateless') is False
assert not any('ARM' in text for _level, text in lines()), ('held for the same cause: nothing more to say', lines())
assert part('flightBarHardware').property('level') == 'problem', part('flightBarHardware').property('value')
assert part('flightBarStreamKbps1').property('text') == '— Мбіт/с'
assert sorted(t for t in red_texts() if t != '✕') == sorted(['немає', told(), '\ueccb', '\uef8e']), red_texts()  # and the icons of the two buttons

# What happened AND the state of the other channel are both seen on a laptop: the message takes a second line.
import time as _time
_end = _time.monotonic() + 3
while part('messageLineText').property('truncated') and _time.monotonic() < _end:
    app.processEvents(); _time.sleep(0.01)
assert not part('messageLineText').property('truncated'), (told(), part('messageLineText').property('width'))

# A very long message is cut in its own place; no element moves or changes width.
emit(alerts, alerts=[{'code': 'x', 'level': 'critical', 'text': 'Дуже довге попередження ' * 12}])
linked._v['state'] = dict(linked._v['state'], message={'level': 'bad', 'text': 'Картинка стоїть 2 с · ' * 12, 'detail': ''})
settle()
long = places()
assert long == calm, (calm, long)

# The same places on a narrow and a wide window: everything stays inside, the message gives way.
for width in (1000, 1366, 1920):
    win.resize(width, 60); bar.setProperty('width', width); settle()
    last = part('flightBarHide')
    assert last.mapToScene(QPointF(last.property('width'), 0)).x() <= width + 0.5, width
# A narrow window (1366 at 150 %) gives the message a line of its own under the bar; a wide one keeps it in the row.
line = part('messageLine')
for width, narrow in ((911, True), (1366, False), (911, True), (1920, False)):
    win.resize(width, 100); bar.setProperty('width', width); settle()
    assert bar.property('narrowMessage') is narrow, (width, line.property('width'))
    assert (line.property('width') == width - 16) is narrow, (width, line.property('width'))
    below = line.mapToItem(bar, QPointF(0, 0)).y() >= part('flightBarHide').mapToItem(bar, QPointF(0, part('flightBarHide').property('height'))).y()
    assert below is narrow, (width, line.mapToItem(bar, QPointF(0, 0)).y())
    assert bar.property('implicitHeight') == (76 if narrow else 50), bar.property('implicitHeight')
# At a fixed width near the limit the height stays, whatever the row's items do.
for width, height in ((1365, 76), (1367, 50)):
    win.resize(width, 100); bar.setProperty('width', width)
    seen = set()
    for _text, _seen_fc, _lost in (('', True, False), ('Дуже довге попередження ' * 8, False, True), ('коротко', True, False)):
        emit(alerts, active=bool(_text), level='critical', text=_text, telemetrySeen=_seen_fc,
             alerts=[{'code': 'x', 'level': 'critical', 'text': _text}] if _text else [])
        bar.setProperty('linkLost', _lost); bar.setProperty('linkFps', 0 if _lost else 30)
        for _extra in (False, True):
            emit(props['cameraAgent'], enabled=_extra)
            settle()
            seen.add((bar.property('implicitHeight'), round(part('messageSlot').property('width'))))
    assert {h for h, _ in seen} == {height}, (width, seen)
    print('SLOT', width, sorted({w for _, w in seen}))
# The longest alarms are read whole on every window (audit of small screens 2026-12-31: cut between 1100 and 1350).
said = part('messageLineText')
for width in (1024, 1100, 1180, 1241, 1280, 1365, 1366, 1440, 1536):
    win.resize(width, 100); bar.setProperty('width', width)
    for text in ('ФЕЙЛСЕЙВ: дрон без керування, повертається додому',
                 'Пульт не відповідає 12 с · станція тримає останні команди, далі фейлсейв дрона'):
        emit(alerts, active=True, level='critical', text=text, alerts=[{'code': 'x', 'level': 'critical', 'text': text}])
        linked._v['state'] = dict(linked._v['state'], message={'level': 'bad', 'text': text, 'detail': ''})
        settle()
        assert said.property('text') == text, (width, said.property('text'))
        assert not said.property('truncated'), (width, text)
        assert said.property('height') <= part('messageLine').property('height') + 0.5, (width, said.property('height'))
# Another station watches (owner 2026-12-25): the eye takes the message's room, no icon moves, all stay on the bar.
def widths_with_eye():
    out = []
    for width in (911, 1024, 1093, 1366, 1920):
        win.resize(width, 100); bar.setProperty('width', width)
        viewers.setProperty('agent', None); settle()
        still = places()
        viewers.setProperty('agent', pilot); settle()
        last = part('flightBarHide')
        out.append((width, viewers.property('visible'), places() == still, last.mapToScene(QPointF(last.property('width'), 0)).x() <= width + 0.5))
    return out
viewers = part('viewersButton')
pilot = Pilot()
seen = widths_with_eye()
assert all(row[1:] == (True, True, True) for row in seen), seen
viewers.setProperty('agent', None); settle()
emit(alerts, active=False, level='warning', text='', alerts=[], telemetrySeen=True)
bar.setProperty('linkLost', False); bar.setProperty('linkFps', 30); good()
# Camera 2 (USB): sent video and stopped: told in the slot (owner 2026-12-23), never «Усе працює» over it.
import time
def second(fps):
    emit(props['extraWindows'], windows=[{'open': True, 'kind': 'video', 'channel': 1, 'number': 2, 'name': 'Камера 2', 'fps': fps, 'kbps': fps * 40}], sources=[])
def wait(seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        app.processEvents(); time.sleep(0.05)
def silent():
    return [t for level, t in lines() if t == 'Камера 2 не шле відео']
bar.setProperty('linkLost', False)  # the earlier scene's lost video is over
good(); second(0); wait(3.5)
assert not silent(), 'never sent anything yet: it may still be starting'
second(25); wait(0.3); second(0); wait(1.0)
assert not silent(), 'a short gap is not told'
wait(2.6)
assert silent() and ('warn', 'Камера 2 не шле відео') in lines() and 'Усе працює' not in [t for _, t in lines()], lines()
second(25); wait(0.2)
assert not silent(), lines()
second(0); wait(3.5); emit(props['extraWindows'], windows=[], sources=[]); wait(0.2)
assert not silent(), 'the window was closed'
# A camera restart: camera 2 comes a moment after the main video, no «не шле відео» for that second (bench 2.1.51).
second(25); wait(0.2); second(0)
emit(monitor, cameraRestarting=True); bar.setProperty('linkLost', True); wait(3.5)
emit(monitor, cameraRestarting=False); bar.setProperty('linkLost', False); wait(4.0)
assert not silent(), 'still starting after the restart'
wait(5.0)
assert silent(), 'a camera 2 that really stays silent is still told'
# «Як у камері» is read whole beside camera 2's number and a two-digit bitrate (small screens audit F8: «Як у кам…»).
second(25)
for width in (1440, 1536, 1920):
    win.resize(width, 100); bar.setProperty('width', width); settle()
    name, rate = part('flightBarStreamPreset1'), part('flightBarStreamKbps1')
    name.setProperty('text', 'Як у камері'); rate.setProperty('text', '12,3 Мбіт/с'); settle()
    assert not name.property('truncated'), (width, name.property('width'), name.property('implicitWidth'))
print('ok')
"""


def run(script, cwd=HERE):
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software", PYTHONIOENCODING="utf-8")
    if sys.platform == "win32":
        env.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")  # else no text has any width there, and none is ever cut
    return subprocess.run(
        [sys.executable, "-"],
        input=script,
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
    )


def test_one_event_one_red_place_and_nothing_moves():
    mocks = base.SCRIPT[: base.SCRIPT.index("bar = load(")]
    imports = "import os\nfrom PySide6.QtCore import QPointF\nfrom PySide6.QtGui import QColor\n"
    result = run(mocks + imports + SCENE + CHECKS)
    assert result.returncode == 0, result.stdout[-3000:] + result.stderr[-3000:]
    assert "ok" in result.stdout
