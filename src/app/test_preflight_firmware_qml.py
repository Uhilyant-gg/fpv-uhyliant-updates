"""An out-of-date camera does not fly: the preflight check shows it in red with one «Оновити зараз»
(owner, 2.0.45 tests)."""

import subprocess
import sys
from pathlib import Path

SCRIPT = r"""
import sys
from pathlib import Path
from PySide6.QtCore import Property, QObject, QUrl, Signal, Slot
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlComponent, QQmlEngine

app = QGuiApplication([])

class Devices(QObject):
    changed = Signal()
    @Property('QVariantList', notify=changed)
    def items(self):
        return []
    @Property(str, notify=changed)
    def activeId(self):
        return 'c1'

class Firmware(QObject):
    changed = Signal()
    rows = []
    @Property('QVariantMap', notify=changed)
    def status(self):
        return {}
    @Slot(result='QVariantList')
    def deviceRows(self):
        return self.rows

devices, firmware = Devices(), Firmware()
engine = QQmlEngine()
engine.rootContext().setContextProperty('devicesModel', devices)
engine.rootContext().setContextProperty('firmwareAcquisition', firmware)

def prop(item, name):
    v = item.property(name)
    return v.toVariant() if hasattr(v, 'toVariant') else v

def load(rows):
    firmware.rows = rows
    component = QQmlComponent(engine, QUrl.fromLocalFile(str(Path('PreflightPanel.qml').resolve())))
    item = component.create()
    assert item is not None, [e.toString() for e in component.errors()]
    return component, item

text = 'Застаріла прошивка: оновіть перед польотом (потрібна від 01.01.2025)'
keep = load([{'id': 'c1', 'state': 'required', 'text': text}])
item = keep[1]
labels = [c['label'] for c in prop(item, 'checks')]
assert labels[1] == 'Прошивка камери', labels
assert prop(item, 'checks')[1]['state'] == 'error'
assert prop(item, 'recommended')['action'] == 'camera-update'
opened = []
item.openFirmwareFor.connect(opened.append)
item.runRecommended()
assert opened == ['c1'], opened

keep2 = load([{'id': 'c1', 'state': 'needed', 'text': 'Є новіша'}])
assert 'Прошивка камери' not in [c['label'] for c in prop(keep2[1], 'checks')], 'a newer firmware does not block'
assert prop(keep2[1], 'recommended')['action'] != 'camera-update'
print('ok')
"""


def test_an_outdated_camera_is_red_in_the_preflight_check_with_one_update_button():
    result = subprocess.run(
        [sys.executable, "-c", SCRIPT],
        cwd=Path(__file__).parent,
        capture_output=True,
        text=True,
        timeout=60,
        env={**__import__("os").environ, "QT_QPA_PLATFORM": "offscreen"},
    )
    assert result.returncode == 0 and "ok" in result.stdout, result.stdout + result.stderr
