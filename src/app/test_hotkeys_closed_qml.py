"""The closed «Гарячі клавіші» does not follow the page: its whole list was built anew in the moment a flight opened."""

import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent

SCRIPT = r"""
import os, sys
from PySide6.QtCore import QMetaObject, QObject, QUrl
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuickControls2 import QQuickStyle

QQuickStyle.setStyle('Basic')
app = QGuiApplication(sys.argv)
engine = QQmlApplicationEngine()
engine.loadData('''
import QtQuick
import QtQuick.Controls
ApplicationWindow {
 id: w
 width: 1280; height: 720; visible: true
 Theme { id: theme }
 property alias page: pages.currentIndex
 property bool panelInFlight: keys.contentItem.flight
 function openKeys() { keys.open() }
 function closeKeys() { keys.close() }
 QtObject { id: pages; property int currentIndex: 0 }
 HotkeysPopup { id: keys; enter: null; exit: null }
}
'''.encode(), QUrl.fromLocalFile(os.environ['APP_DIR'] + '/'))
w = engine.rootObjects()[0]


def call(name):
    QMetaObject.invokeMethod(w, name)
    app.processEvents()


w.setProperty('page', 1)
app.processEvents()
assert not w.property('panelInFlight'), 'closed: nothing is built'
call('openKeys')
assert w.property('panelInFlight'), 'opened in flight: the keys of the flight first'
call('closeKeys')
w.setProperty('page', 0)
app.processEvents()
assert w.property('panelInFlight')
call('openKeys')
assert not w.property('panelInFlight')
print('ok')
"""


def test_the_closed_window_does_not_follow_the_page():
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", PYTHONIOENCODING="utf-8", APP_DIR=str(HERE))
    env.setdefault("QT_QUICK_BACKEND", "software")
    done = subprocess.run(
        [sys.executable, "-c", SCRIPT], cwd=HERE, env=env, capture_output=True, text=True, encoding="utf-8", timeout=60
    )
    assert done.returncode == 0 and "ok" in done.stdout, done.stdout + done.stderr
