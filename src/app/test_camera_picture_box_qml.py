"""The flight screen's stream ⚙ «Камера» block («Тести 2.1.3», 2026-12-10): it asks the CAMERA's id (the main stream's
⚙ gave the stream's own id and the block never showed), and when it cannot show its controls it says why in one line
instead of hiding."""

import os
import subprocess
import sys
from pathlib import Path

SCRIPT = r"""
import os, sys
from pathlib import Path
from PySide6.QtCore import Property, QObject, QUrl, Signal, Slot
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlComponent, QQmlEngine
from PySide6.QtQuick import QQuickItem, QQuickWindow

READY = sys.argv[1] == 'ready'
SHOT = sys.argv[2] if len(sys.argv) > 2 else ''
app = QGuiApplication(sys.argv)
asked = []


class Picture(QObject):
    changed = Signal()

    @Property(int, notify=changed)
    def revision(self):
        return 0

    @Slot(str, result='QVariant')
    def stateFor(self, camera):
        asked.append(camera)
        if not READY:
            return {'known': False, 'busy': False, 'message': '',
                    'reason': 'Агент камери ще не відповідає: налаштування з’являться, щойно він запрацює.'}
        return {'known': True, 'busy': False, 'message': '', 'keys': ['brightness', 'contrast', 'saturation', 'nr3d',
                'wdr', 'flicker', 'shutter'], 'brightness': 'auto', 'contrast': 60, 'saturation': 100, 'nr3d': 'auto',
                'nr3dOn': True, 'wdr': 0, 'flicker': '50', 'shutter': 0}

    @Slot(str)
    def watch(self, camera):
        asked.append('watch:' + camera)

    @Slot()
    def unwatch(self):
        pass

    @Slot(str, str, 'QVariant')
    def set(self, camera, key, value):
        pass

    @Slot(str)
    def resetAll(self, camera):
        pass


class Connections(QObject):
    changed = Signal()

    @Property('QVariantMap', notify=changed)
    def statuses(self):
        return {}

    @Slot(str, result=bool)
    def oursFor(self, device):
        return True


class Windows(QObject):
    @Slot(str, result='QVariantMap')
    def display(self, stream):
        return {}

    @Slot(str, str, 'QVariant')
    def setDisplay(self, stream, key, value):
        pass


engine = QQmlEngine()
here = Path(os.environ['APP_DIR'])
engine.addImportPath(str(here))
picture, connections, windows = Picture(), Connections(), Windows()
ctx = engine.rootContext()
ctx.setContextProperty('cameraPicture', picture)
ctx.setContextProperty('connectionsRuntime', connections)
ctx.setContextProperty('extraWindows', windows)
component = QQmlComponent(engine, QUrl.fromLocalFile(str(here / 'StreamSettingsPanel.qml')))
panel = component.create()
assert panel is not None, component.errorString()
panel.setProperty('stream', {'id': '5f0c-stream-uuid', 'deviceId': 'c1', 'name': 'Кам 1', 'kind': 'main'})
window = QQuickWindow()
window.resize(460, 720 if READY else 520)
panel.setParentItem(window.contentItem())
panel.setProperty('width', 440)
panel.setProperty('height', panel.property('implicitHeight'))
window.setColor('#1d2430')
window.show()
for _ in range(20):
    app.processEvents()
def find(item, name):
    if item.objectName() == name:
        return item
    for child in item.childItems():
        hit = find(child, name)
        if hit is not None:
            return hit
    return None


box = find(panel, 'cameraPicture')
reason = find(panel, 'pictureReason')
assert box is not None and box.property('visible'), 'the block is there for a camera of ours'
assert 'c1' in asked and '5f0c-stream-uuid' not in asked, asked
assert 'watch:c1' in asked, asked
if READY:
    assert not reason.property('visible')
    assert find(panel, 'pictureLevel-brightness').property('visible')
else:
    assert reason.property('visible') and 'Агент камери' in reason.property('text')
    assert not find(panel, 'pictureLevel-brightness').property('visible')
    assert not find(panel, 'pictureReset').property('visible')
if SHOT:
    window.grabWindow().save(SHOT)
print('OK')
"""


def _run(mode, shot=""):
    env = dict(
        os.environ, APP_DIR=str(Path(__file__).parent), QT_QPA_PLATFORM=os.environ.get("QT_QPA_PLATFORM", "offscreen")
    )
    done = subprocess.run(
        [sys.executable, "-c", SCRIPT, mode, shot], env=env, capture_output=True, text=True, timeout=120
    )
    assert done.returncode == 0 and "OK" in done.stdout, done.stdout + done.stderr


def test_the_block_says_why_it_has_no_controls():
    _run("reason", os.environ.get("PICTURE_BOX_SHOT", ""))


def test_the_block_shows_the_controls_for_the_camera():
    _run("ready", os.environ.get("PICTURE_BOX_SHOT_READY", ""))
