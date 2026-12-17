"""VideoPresetsPanel.qml with the real presets runtime: apply a slot, edit and save another."""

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
assert not all_named('videoPresetsNow0'), 'no «ЗАРАЗ» block any more (owner 2026-12-10)'
assert all_named('videoPresetsAutoCard'), 'AUTO: a big card on top'
assert all_named('videoPresetsAutoHead')[0].property('text') == 'Авто вимкнено'
assert len(all_named('videoPresetQuality')) == 8 and len(all_named('videoPresetSmooth')) == 8, 'a bar each'
assert not all_named('videoPresetsMenu') and all_named('videoPresetsReset'), '«Скинути» in place of the ⚙ (owner 2026-12-11)'
assert len(all_named('autoMaxKbpsSlider')) == 1 and len(all_named('autoMaxDelaySlider')) == 1, 'AUTO: the limits as sliders'
all_named('autoReaction_fast')[0].clicked.emit()
app.processEvents()
assert runtime.autoLimits['reaction'] == 'fast'
assert [b.property('current') for b in (all_named('autoFec_auto')[0], all_named('autoFec_on')[0], all_named('autoFec_off')[0])] == [True, False, False], 'AUTO: «Захист від втрат», «Авто» by default'
all_named('autoFec_off')[0].clicked.emit()
app.processEvents()
assert runtime.autoLimits['fec'] == 'off' and all_named('autoFec_off')[0].property('current'), 'AUTO: the choice kept with its limits'
limits = all_named('videoPresetsAutoLimits')[0]
assert not limits.property('visible'), 'AUTO folds like the presets'
all_named('videoPresetsAutoTitle')[0].clicked.emit()
app.processEvents()
assert limits.property('visible'), 'a click opens its limits'
field = all_named('autoMinKbpsField')[0]
field.setProperty('text', '100')
field.accepted.emit()
app.processEvents()
assert runtime.autoLimits['minKbps'] == 100, 'a typed value is kept (from 100 kbit/s)'
field.setProperty('text', '50')
field.accepted.emit()
app.processEvents()
assert runtime.autoLimits['minKbps'] == 100 and field.property('text') == '100', 'a value out of the limits is not taken'
assert not all_named('autoMinFps') and not all_named('autoMaxFps'), 'no frame limits: frames follow the bitrate (owner 2026-12-10)'
assert runtime.autoLimits['minFps'] == 10, 'down to 100 kbit/s: 10 frames'
assert not all_named('videoPresetGop'), 'no «кадр кожні … с»'
assert all_named('autoFpsRule'), 'the rule is said in the window'
field = all_named('autoMaxKbpsField')[0]
field.setProperty('text', '4,5')
field.accepted.emit()
app.processEvents()
assert runtime.autoLimits['maxKbps'] == 4608, 'up to 12 means Mbit/s'
assert runtime.setAutoLimit('minKbps', 8192) and runtime.autoLimits['maxKbps'] == 8192, 'the lower limit takes the upper along'
rows[2].clicked.emit()
app.processEvents()
assert runtime.activeKey == '' and not sent, 'a click here opens the settings, it does not switch'
editors = all_named('videoPresetEditor')
assert len(editors) == 1 and editors[0].property('visible')
assert all_named('videoPresetName')[0].property('text') == 'Слабкий'
fps_box, bitrate_box = all_named('videoPresetFps')[0], all_named('videoPresetBitrate')[0]
fps_box.setProperty('currentIndex', runtime.fpsChoices.index(60))
fps_box.activated.emit(runtime.fpsChoices.index(60))
app.processEvents()
assert bitrate_box.property('value') == 4096, '60 frames lift the bitrate'
bitrate_box.setProperty('value', 150)
bitrate_box.valueModified.emit()
app.processEvents()
assert fps_box.property('currentText') == '10', 'less bitrate, fewer frames'
rows[7].clicked.emit()
app.processEvents()
assert len(all_named('videoPresetEditor')) == 1, 'one preset open at a time'
all_named('videoPresetName')[0].setProperty('text', 'Ніч')
fec = all_named('videoPresetFec')[0]
assert fec.property('currentValue') == 'auto', '«Захист від втрат»: «Авто» by default'
fec.setProperty('currentIndex', 2)
app.processEvents()
assert fec.property('currentValue') == 'off'
all_named('videoPresetSave')[0].clicked.emit()
app.processEvents()
assert runtime.slots[7]['name'] == 'Ніч' and runtime.slots[7]['size'] == '1280x720'
assert runtime.slots[7]['fec'] == 'off', 'the choice is kept in the preset'
assert not all_named('videoPresetEditor'), 'closed after saving'
assert not sent, 'nothing sent to the camera from this window'

# «Скинути» asks first (owner 2026-12-11): «Ні» keeps the edited preset, «Так» brings the station's 8 back.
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
assert runtime.slots[7]['name'] == 'Ніч' and not confirm.property('visible'), '«Ні» changes nothing'
all_named('videoPresetsReset')[0].clicked.emit()
app.processEvents()
in_confirm('videoPresetsResetYes').clicked.emit()
app.processEvents()
assert runtime.slots[7].get('name') != 'Ніч', '«Так» = the standard presets'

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
