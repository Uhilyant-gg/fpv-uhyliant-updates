"""The flight bar's message line (owner 2026-12-16: «ці вікна попередження потрібно прибрати з відео», «в зоні між
затримкою і плиткою зв'язку додамо строку повідомлень»): the most serious message with «+N», a click lists them all
with times, the text cut to the room left; FlightMessages.qml turns what the banners said into that list."""

import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent

SCRIPT = r"""
import os, sys
from PySide6.QtCore import Property, QMetaObject, QObject, QUrl, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuick import QQuickWindow  # noqa: F401 — the root is a QQuickWindow

SHOT = sys.argv[1] if len(sys.argv) > 1 else ''
app = QGuiApplication(sys.argv)


def fake(**values):
    attrs = {'changed': Signal()}
    for k, v in values.items():
        kind = 'QVariantMap' if isinstance(v, dict) else ('QVariantList' if isinstance(v, list) else type(v))
        attrs[k] = Property(kind, (lambda n: lambda self: self.v[n])(k), notify=attrs['changed'])
    obj = type('Fake_' + '_'.join(values), (QObject,), attrs)()
    obj.v = dict(values)
    return obj


def emit(obj, **values):
    obj.v.update(values)
    obj.changed.emit()
    pump()


dish = fake(safety={'blocked': False, 'text': ''}, lastOutageCause='')
alerts = fake(active=False, level='warning', text='', alerts=[])
monitor = fake(lost=False, justRestored=False, text='', held=False, lastFrameShown=False, lastFramePhoto=False, photoSeconds=0)
doctor = fake(level='ok', text='')
station = fake(alertThresholds={'showLink': 1})
engine = QQmlApplicationEngine()
here = os.environ['APP_DIR']
engine.addImportPath(here)
notice = fake(message={})
agent = fake(idleNote='')
black_box = fake(notice='')
ctx = engine.rootContext()
ctx.setContextProperty('controlNotice', notice)
ctx.setContextProperty('cameraAgent', agent)
ctx.setContextProperty('blackBox', black_box)
for name, obj in (('starlinkDish', dish), ('flightAlerts', alerts), ('linkMonitor', monitor), ('linkDoctor', doctor), ('station', station)):
    ctx.setContextProperty(name, obj)
engine.loadData(b'''
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
ApplicationWindow {
 width: 760; height: 300; visible: true
 property string acted: ""
 color: "#11161e"
 Theme { id: theme }
 FlightMessages { id: messages; objectName: "messages" }
 RowLayout {
  x: 0; y: 6; width: parent.width; height: 34
  Rectangle { objectName: "rows"; Layout.preferredWidth: 220; Layout.fillHeight: true; color: "#1c2530" }
  MessageLine { id: line; Layout.fillWidth: true; Layout.minimumWidth: 0; items: messages.items; onActionRequested: function (key) { acted = key } }
  Rectangle { objectName: "tiles"; Layout.preferredWidth: 200; Layout.minimumWidth: 200; Layout.fillHeight: true; color: "#1c2530" }
 }
}
''', QUrl.fromLocalFile(here + '/'))
assert engine.rootObjects(), 'QML did not load'
window = engine.rootObjects()[0]


def find_all(item, name, out=None):
    out = [] if out is None else out
    if item.objectName() == name:
        out.append(item)
    for child in item.childItems():
        find_all(child, name, out)
    return out


def pump(n=15):
    for _ in range(n):
        app.processEvents()


def find(item, name):
    if item.objectName() == name:
        return item
    for child in item.childItems():
        hit = find(child, name)
        if hit is not None:
            return hit
    return None


pump()
root = window.contentItem()
line = find(root, 'messageLine')
messages = window.findChild(QObject, 'messages')
text = find(line, 'messageLineText')
def alarms():
    chip = find(line, 'messageLineCount')
    return (find(line, 'messageLineCountText').property('text'), chip.property('color').name()) if chip.property('visible') else None
assert line is not None and not line.property('enabled') and text.property('text') == '', 'calm: an empty line'
assert not messages.property('visible'), 'the list is drawn nowhere itself'

# Control from the USB radio came on (control_notice.py): an info line.
emit(notice, message={'level': 'info', 'text': 'Керування з пульта ввімкнено · COM19'})
assert text.property('text') == 'Керування з пульта ввімкнено · COM19' and line.property('enabled')
if os.environ.get('CONTROL_SHOT'):
    window.grabWindow().save(os.environ['CONTROL_SHOT'])
emit(notice, message={})
assert text.property('text') == ''

# This pilot does not steer and another station may take the drone (audit 2026-12-31, M2): amber while it is so.
emit(agent, idleNote='Ви не керуєте дроном: інша станція може його забрати')
assert text.property('text').startswith('Ви не керуєте дроном'), text.property('text')
emit(agent, idleNote='')
assert text.property('text') == ''

# The disk does not take this flight's journal (audit 2026-12-31): said in flight, while it is so.
emit(black_box, notice='Журнал польоту не записується')
assert text.property('text') == 'Журнал польоту не записується', text.property('text')
emit(black_box, notice='')
assert text.property('text') == ''

# One warning: amber.
emit(alerts, active=True, level='warning', text='Камера гаряча: 85 °C', alerts=[{'code': 'camera-hot', 'level': 'warning', 'text': 'Камера гаряча: 85 °C'}])
assert text.property('text').startswith('Камера гаряча: 85 °C')
def plain(v):
    return v.toVariant() if hasattr(v, 'toVariant') else v
assert plain(line.property('first'))['level'] == 'warn'
assert alarms() is None, 'one alarm: no number'

# The link lost on top of it: the red one is shown, the other on a click.
emit(monitor, lost=True, text='Зв’язок втрачено')
emit(doctor, text='Starlink: перешкода')
assert text.property('text') == 'Зв’язок втрачено', text.property('text')
assert messages.property('hasBad'), 'red: the bar is shown even in «Чистий екран»'
# The number of all the alarms, in the most serious one's colour (owner 2026-12-25); a note is not counted.
assert alarms() == ('2', '#ff5d5d'), alarms()
emit(notice, message={'level': 'info', 'text': 'Керування з пульта ввімкнено'})
assert alarms() == ('2', '#ff5d5d'), alarms()
emit(notice, message={})

# A click lists them all, the most serious first, with times; under the line.
QMetaObject.invokeMethod(line, 'clicked')
pump()
popup = window.findChild(QObject, 'messageList')
assert popup.property('visible') and popup.property('y') >= line.property('height')
rows = find_all(window.contentItem().parentItem() or window.contentItem(), 'messageListRow')
assert len(rows) == 2, len(rows)
texts = [[c.property('text') for c in r.childItems()] for r in rows]
assert texts[0][0] == '✕' and texts[0][2].startswith('Зв’язок втрачено\nStarlink: перешкода'), texts[0]
assert texts[1][0] == '!' and texts[1][2].startswith('Камера гаряча'), texts[1]
assert all(len(t[1]) == 8 and t[1][2] == ':' for t in texts), 'hh:mm:ss'
if SHOT:
    window.grabWindow().save(SHOT)
popup.close()
pump()

# The Starlink ban (#713) stands beside the flight alert, never instead of it; its row opens the Starlink window's controls.
emit(dish, safety={'blocked': True, 'text': 'Антена оновлюється', 'message': 'Starlink оновлюється: 42 % · арм заборонено'})
assert sorted(m['key'] for m in plain(messages.property('items'))) == ['flightAlert_camera-hot', 'link', 'starlinkBan']
# The banner's colour follows the cause: a process is info, a restart wanted is a warning, a failed update is an error.
for _reason, _level in (('updating', 'info'), ('rebooting', 'info'), ('reboot-required', 'warn'), ('faulted', 'bad')):
    emit(dish, safety={'blocked': True, 'reason': _reason, 'text': 'Антена', 'message': 'Starlink: ' + _reason})
    assert plain(messages.property('items'))[0]['level'] == _level, _reason
emit(dish, safety={'blocked': True, 'text': 'Антена оновлюється', 'message': 'Starlink оновлюється: 42 % · арм заборонено'})
assert text.property('text') == 'Starlink оновлюється: 42 % · арм заборонено' or text.property('text') == 'Зв’язок втрачено'
QMetaObject.invokeMethod(line, 'clicked')
pump()
button = find_all(window.contentItem().parentItem() or window.contentItem(), 'messageAction_starlinkBan')
assert button and button[0].property('visible') and button[0].property('text') == 'Керування антеною ›'
QMetaObject.invokeMethod(button[0], 'clicked')
pump()
assert window.property('acted') == 'starlinkBan' and not popup.property('opened'), 'the list closes, the Starlink window opens'
emit(dish, safety={'blocked': False, 'text': ''})
emit(monitor, lost=False, text='')
assert text.property('text').startswith('Камера гаряча')
emit(notice, message={'level': 'warn', 'text': 'Пульт вимкнено'})
assert alarms() == ('2', '#f2c037'), alarms()
emit(notice, message={})
emit(alerts, active=False, text='', alerts=[])
assert text.property('text') == '' and not line.property('enabled') and not messages.property('hasBad')

def crit(code, said):
    return {'code': code, 'level': 'critical', 'text': said}
several = [crit('camera-hot', 'Камера перегрівається: 91 °C'), crit('cell-voltage-low', 'Низька напруга: 3,20 В на банку'),
           crit('return-home', 'Дрон повертається додому')]
emit(alerts, active=True, level='critical', text='', alerts=several)
emit(monitor, lost=True, text='Зв’язок втрачено')
emit(dish, safety={'blocked': True, 'reason': 'faulted', 'message': 'Starlink: оновлення не вдалося'})
assert [m['text'] for m in plain(line.property('sorted'))] == [
    'Дрон повертається додому', 'Низька напруга: 3,20 В на банку', 'Камера перегрівається: 91 °C', 'Зв’язок втрачено',
    'Starlink: оновлення не вдалося'], plain(line.property('sorted'))
# A more important red alert taking the first place is a new message: its own key, its own time.
import time as _t
emit(monitor, lost=False, text='')
emit(dish, safety={'blocked': False, 'text': ''})
emit(alerts, alerts=[several[1]])
before = plain(line.property('first'))
top = line.property('topKey')
_t.sleep(0.05)
emit(alerts, alerts=[several[1], several[2]])
first = plain(line.property('first'))
assert first['text'] == 'Дрон повертається додому' and line.property('topKey') != top, (top, line.property('topKey'))
assert first['since'] > before['since'], (first, before)
emit(notice, message={'level': 'bad', 'text': 'Дрон не слухає пульт'})
assert text.property('text') == 'Дрон не слухає пульт', text.property('text')
emit(notice, message={})
emit(dish, safety={'blocked': False, 'text': ''})
emit(monitor, lost=False, text='')
emit(alerts, active=False, level='warning', text='', alerts=[])

# Elide: a long message is cut in the room left, the whole of it in the hint; the line gives way first.
long_text = 'Зв’язок погіршується: ' + 'дуже довгий опис причини, ' * 8
emit(doctor, level='warning', text=long_text)
assert text.property('text') == long_text
assert line.property('width') <= 760 - 420, 'the rows and the tiles keep their room'
hint = [o.property('text') for o in line.findChildren(QObject) if 'HoverHint' in o.metaObject().className()]
assert hint and hint[0].startswith(long_text), 'the whole text in the hint'
if text.property('implicitWidth') > 20:  # real fonts (a test machine without them gives every text 1 px)
    assert text.property('truncated') and text.property('width') < text.property('implicitWidth')
window.setProperty('width', 430)
pump()
assert find(root, 'tiles').property('width') == 200, 'the tiles keep their size, the line shrinks'
print('ok')
"""


def run(shot=""):
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", PYTHONIOENCODING="utf-8", APP_DIR=str(HERE))
    env.setdefault("QT_QUICK_BACKEND", "software")
    return subprocess.run(
        [sys.executable, "-", shot],
        input=SCRIPT,
        cwd=HERE,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
    )


def test_the_line_shows_the_worst_message_and_lists_the_rest():
    result = run(os.environ.get("MESSAGE_LINE_SHOT", ""))
    assert result.returncode == 0 and "ok" in result.stdout, result.stdout[-3000:] + result.stderr[-3000:]


def test_the_flight_bar_carries_the_line_between_the_link_and_the_icons():
    bar = (HERE / "FlightBar.qml").read_text(encoding="utf-8")
    link, line, icons = (
        bar.index('objectName: "flightBarLink"'),
        bar.index("id: messageSlot"),  # its room in the row
        bar.index('objectName: "flightBarStarlinkStatus"'),
    )
    assert link < line < icons
    assert (
        "items: root.lineItems()" in bar[bar.index("MessageLine {") :] and "root.sentence()" in bar
    ), "what is missing is one of them"
    assert 'objectName: "flightBarSentence"' not in bar
