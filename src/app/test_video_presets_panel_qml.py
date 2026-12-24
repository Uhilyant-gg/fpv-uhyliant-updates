"""VideoPresetsPanel.qml («Відеопотоки») with the real presets runtime: the station's one set, only set up here."""

import os
import subprocess
import sys
from pathlib import Path

SCRIPT = r"""
import sys, tempfile
from pathlib import Path
from PySide6.QtCore import QObject, Signal, QUrl
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlComponent, QQmlEngine
from PySide6.QtQuick import QQuickItem
import video_presets as vp

app = QGuiApplication(sys.argv)

class Devices(QObject):
    changed = Signal()
    def __init__(self):
        super().__init__()
        self.activeId = 'c1'
    def get_name(self):
        return 'Квадрик'

class DevicesModel(QObject):
    changed = Signal()

class Connections:
    def control_host(self, device_id):
        return '10.147.17.5'

sent = []
class Agent(QObject):
    changed = Signal()
    def set_presets_table(self, text, table_id):
        pass
    def set_video(self, device, want):
        if want is not None:
            sent.append(want)
    def video_state(self):
        return None
runtime = vp.VideoPresetsRuntime(vp.VideoPresetStore(Path(tempfile.mkdtemp()) / 'v.json'), Devices(), Connections(), Agent())
from PySide6.QtCore import Property
from PySide6.QtQuick import QQuickView
class Model(QObject):
    changed = Signal()
    @Property(str, notify=changed)
    def activeName(self):
        return 'Квадрик'
model = Model()
view = QQuickView()
view.rootContext().setContextProperty('videoPresets', runtime)
view.rootContext().setContextProperty('devicesModel', model)
view.setResizeMode(QQuickView.SizeRootObjectToView)
view.setSource(QUrl.fromLocalFile(str(Path('VideoPresetsPanel.qml').resolve())))
assert view.status() == QQuickView.Ready, [e.toString() for e in view.errors()]
view.resize(860, 760)
view.show()
for _ in range(5):
    app.processEvents()
panel = view.rootObject()

def all_named(name):
    found = []
    def walk(item):
        if item.objectName() == name:
            found.append(item)
        for child in item.childItems() if isinstance(item, QQuickItem) else item.findChildren(QQuickItem):
            walk(child)
    walk(panel)
    return found

rows = all_named('videoPresetEdit')
assert len(rows) == 8, len(rows)
# Owner 2026-12-17: one set, only set up here; steps named by their bitrate, no «Мінімум…Максимум», no «AUTO».
assert [all_named('videoPresetRate' + k)[0].property('text') for k in vp.KEYS] == ['0,1 Мбіт/с', '0,2 Мбіт/с', '0,3 Мбіт/с', '0,6 Мбіт/с', '1 Мбіт/с', '1,9 Мбіт/с', '3,4 Мбіт/с', '6 Мбіт/с']
assert all_named('videoPresetsAutoCard1') and all_named('videoPresetsAutoCard2') and not all_named('videoPresetsAutoTitle') and not all_named('streamCards')
assert all_named('autoMax1')[0].property('text') == '6' and all_named('autoMax2')[0].property('text') == '1,2'
# Each «Авто» its own settings (owner 2026-12-17: «налаштування не мають бути спільні для обох авто»).
all_named('auto1Reaction_fast')[0].clicked.emit()
app.processEvents()
assert runtime.autoLimitsAll['1']['reaction'] == 'fast' and all_named('auto1Reaction_fast')[0].property('chosen')
assert runtime.autoLimitsAll['2']['reaction'] == 'normal' and not all_named('auto2Reaction_fast')[0].property('chosen')
all_named('auto2Fec_off')[0].clicked.emit()
all_named('auto2Delay_300')[0].clicked.emit()
app.processEvents()
assert runtime.autoLimitsAll['2']['fec'] == 'off' and runtime.autoLimitsAll['2']['maxDelayMs'] == 300
assert runtime.autoLimitsAll['1']['fec'] == 'auto' and runtime.autoLimitsAll['1']['maxDelayMs'] == 150
def type_into(name, text):
    f = all_named(name)[0]
    f.setProperty('text', text)
    f.editingFinished.emit()
    app.processEvents()
    return f

# Keyboard entry (comma decimal, one tenth of Mbit/s): saved and applied at once.
f = type_into('autoMin2', '0,3')
assert runtime.autoKbpsAll['2']['minKbps'] == 307 and f.property('text') == '0,3'
# A bad value goes back to the last good one, nothing saved.
for bad in ('abc', '', ',', '1,2,3'):
    f = type_into('autoMin2', bad)
    assert f.property('text') == '0,3' and runtime.autoKbpsAll['2']['minKbps'] == 307, bad
# Out of the station's range (0,1…12 Mbit/s): refused with a red hint, the old value stays, nothing is sent.
before = dict(runtime.autoKbpsAll['2'])
for out_of_range in ('99', '0', '13'):
    f = type_into('autoMax2' if out_of_range != '0' else 'autoMin2', out_of_range)
    assert runtime.autoKbpsAll['2'] == before, out_of_range
    assert all_named('autoHint2')[0].property('visible') and 'Дозволено' in all_named('autoHint2')[0].property('text')
# The limits cannot cross: min >= max and max <= min are refused (not clamped), old text stays, red hint, nothing sent.
type_into('autoMax2', '1,2')
before = dict(runtime.autoKbpsAll['2'])
f = type_into('autoMin2', '5')
assert runtime.autoKbpsAll['2'] == before and f.property('text') == '0,3', runtime.autoKbpsAll['2']
assert all_named('autoHint2')[0].property('visible') and 'Мінімум' in all_named('autoHint2')[0].property('text')
f = type_into('autoMax2', '0,2')
assert runtime.autoKbpsAll['2'] == before and f.property('text') == '1,2'
assert 'Максимум' in all_named('autoHint2')[0].property('text')
# A good value clears the hint.
type_into('autoMin2', '0,4')
assert not all_named('autoHint2')[0].property('visible')
# «Авто 1» is its own.
assert runtime.autoKbpsAll['1']['maxKbps'] == 6144
# Bench 2.1.51 M4: what is being typed stays when the station's data comes again (every second in flight).
view.requestActivate()
f = all_named('autoMax2')[0]
f.forceActiveFocus()
app.processEvents()
assert f.property('activeFocus'), 'typing needs the focus'
f.setProperty('text', '1,')
for _ in range(3):
    runtime.changed.emit()
    app.processEvents()
assert f.property('text') == '1,', f.property('text')
f.setProperty('text', '1,5')
runtime.setAutoSetting(2, 'reaction', 'slow')
app.processEvents()
assert f.property('text') == '1,5'
f.editingFinished.emit()
app.processEvents()
assert runtime.autoKbpsAll['2']['maxKbps'] == 1536 and f.property('text') == '1,5'
# Limits changed elsewhere still show, also in a field that has the focus with nothing being typed.
runtime.setAutoKbps(2, 'maxKbps', 3072)
app.processEvents()
assert f.property('text') == '3', f.property('text')
panel.forceActiveFocus()
# The slider follows the fields.
r = all_named('autoRange2')[0]
assert r.property('lowPos') < r.property('highPos')
# A click on a step opens its bitrate; a typed one is kept (Mbit/s up to 12), a bad one is not taken.
editors = all_named('videoPresetEditor')
assert not any(e.property('visible') for e in editors)
rows[5].clicked.emit()
app.processEvents()
open_ = [e for e in all_named('videoPresetEditor') if e.property('visible')]
assert len(open_) == 1
field = [f for f in all_named('videoPresetBitrate') if f.property('visible')][0]
assert field.property('text') == '1,9'
field.setProperty('text', '2,')
runtime.changed.emit()
app.processEvents()
field = [f for f in all_named('videoPresetBitrate') if f.property('visible')][0]
assert field.property('text') == '2,', 'the station\'s data comes every second: the typing stays'
field.setProperty('text', '50000')
app.processEvents()
assert not [b for b in all_named('videoPresetSave') if b.property('visible')][0].property('enabled'), 'out of range'
field.setProperty('text', '2,5')
field.accepted.emit()
app.processEvents()
assert runtime.slots[5]['bitrateKbps'] == 2560 and all_named('videoPresetRate8')[0].property('text') == '2,5 Мбіт/с'
assert not any(e.property('visible') for e in all_named('videoPresetEditor')), 'closed after saving'
assert not sent, 'nothing sent to the camera from this window'

# «Скинути» asks first: «Ні» keeps the edited step, «Так» brings 0,1 … 6 back.
confirm = panel.findChild(QObject, 'videoPresetsResetConfirm')
def in_confirm(name):
    found = []
    def walk(item):
        if item.objectName() == name:
            found.append(item)
        for child in item.childItems():
            walk(child)
    walk(confirm.property('contentItem'))
    return found[0]
all_named('videoPresetsReset')[0].clicked.emit()
app.processEvents()
assert confirm.property('opened') or confirm.property('visible'), 'a question first'
in_confirm('videoPresetsResetNo').clicked.emit()
app.processEvents()
assert runtime.slots[5]['bitrateKbps'] == 2560 and not confirm.property('visible'), '«Ні» changes nothing'
all_named('videoPresetsReset')[0].clicked.emit()
app.processEvents()
in_confirm('videoPresetsResetYes').clicked.emit()
app.processEvents()
assert runtime.stepsKbps == list(vp.LADDER_KBPS), "«Так» = the station's steps"

# The title and «Закрити» stand still while the presets scroll under them (owner 2.1.14).
from PySide6.QtCore import QPointF
view.resize(860, 260)
for _ in range(5):
    app.processEvents()
flick = all_named('videoPresetsScroll')[0].property('contentItem')
flick.setProperty('contentY', flick.property('contentHeight') - flick.property('height'))
app.processEvents()
assert flick.property('contentY') > 100, flick.property('contentY')
close = all_named('closeVideoPresets')[0]
top = close.mapToItem(panel, QPointF(0, 0)).y()
assert 0 <= top and top + close.property('height') <= panel.property('height'), top
print('ok')
"""


def test_video_presets_panel():
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software")
    result = subprocess.run(
        [sys.executable, "-c", SCRIPT],
        cwd=Path(__file__).resolve().parent,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "ok" in result.stdout
