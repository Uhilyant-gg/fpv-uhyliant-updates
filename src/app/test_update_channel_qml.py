"""«Оновлення»: the switch «Отримувати тестові версії» (stable / test channel) and the line shown after a version did
not start on this PC and was rolled back (project audit 2.1.37, 2026-12-19)."""

import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent

SCRIPT = r"""
import os, sys
from pathlib import Path
from PySide6.QtCore import Property, QObject, QPointF, Qt, QUrl, Signal, Slot, qInstallMessageHandler
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlComponent, QQmlEngine
from PySide6.QtQuick import QQuickItem  # noqa: F401 - makes the window a QQuickWindow for Python
from PySide6.QtTest import QTest

warnings = []
qInstallMessageHandler(lambda kind, context, message: warnings.append(message))
app = QGuiApplication(sys.argv)


class Updater(QObject):
    changed = Signal()

    def __init__(self):
        super().__init__()
        self.test = False
        self.skipped = ''

    updateState = Property(str, lambda self: 'current', notify=changed)
    updateStatus = Property(str, lambda self: '', notify=changed)
    availableVersion = Property(str, lambda self: '', notify=changed)
    currentVersion = Property(str, lambda self: '2.1.37', notify=changed)
    progress = Property(int, lambda self: 0, notify=changed)
    busy = Property(bool, lambda self: False, notify=changed)
    installReady = Property(bool, lambda self: False, notify=changed)
    releaseNotes = Property('QVariantList', lambda self: [], notify=changed)
    testChannel = Property(bool, lambda self: self.test, notify=changed)
    skippedVersion = Property(str, lambda self: self.skipped, notify=changed)

    @Slot(bool)
    def setTestChannel(self, on):
        self.test = on
        self.changed.emit()

    @Slot()
    def install(self):
        pass


updater = Updater()
engine = QQmlEngine()
engine.rootContext().setContextProperty('updater', updater)
wrapper = '''
import QtQuick
import QtQuick.Controls
ApplicationWindow {
    width: 740; height: 360; visible: true
    Theme { id: theme }
    color: theme.bg
    UpdatePanel { anchors.fill: parent; anchors.margins: 18 }
}
'''
component = QQmlComponent(engine)
component.setData(wrapper.encode(), QUrl.fromLocalFile(str(Path('Wrapper.qml').resolve())))
root = component.create()
assert root is not None, [e.toString() for e in component.errors()]


def spin():
    for _ in range(30):
        app.processEvents()


def find(name):
    found = []

    def walk(it):
        for ch in it.childItems():
            if ch.objectName() == name:
                found.append(ch)
            walk(ch)

    walk(root.contentItem())
    return found[0]


spin()
box, state = find('testChannel'), find('updateState')
assert box.isVisible() and box.property('text') == 'Отримувати тестові версії' and not box.property('checked')
c = box.mapToScene(QPointF(12, box.height() / 2))
QTest.mouseClick(root, Qt.LeftButton, Qt.NoModifier, c.toPoint())
spin()
assert updater.test and box.property('checked')
assert state.property('text') == 'У вас найновіша версія.'
updater.skipped = '2.1.38'
updater.changed.emit()
spin()
assert '2.1.38 не запустилася' in state.property('text'), state.property('text')
if os.environ.get('UH_SHOT'):
    root.grabWindow().save(os.environ['UH_SHOT'])
bad = [m for m in warnings if 'UpdatePanel' in m or 'TypeError' in m or 'ReferenceError' in m]
assert not bad, bad
print('ok')
"""


def test_the_test_versions_switch_and_the_rolled_back_line():
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software", QT_QUICK_CONTROLS_STYLE="Basic")
    result = subprocess.run(
        [sys.executable, "-c", SCRIPT], cwd=HERE, env=env, capture_output=True, text=True, timeout=90
    )
    assert result.returncode == 0 and "ok" in result.stdout, result.stdout + result.stderr
