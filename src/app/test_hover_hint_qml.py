"""HoverHint.qml: a long hint wraps instead of one line wider than half the screen (bench 2.1.45)."""

import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent

SCRIPT = r"""
import os, sys, time
from PySide6.QtCore import QObject, QPoint, QUrl
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuickControls2 import QQuickStyle
from PySide6.QtTest import QTest

QQuickStyle.setStyle('Basic')  # as main.py
app = QGuiApplication(sys.argv)
engine = QQmlApplicationEngine()
engine.loadData('''
import QtQuick
import QtQuick.Controls
ApplicationWindow {
 width: 1280; height: 720; visible: true
 Rectangle { x: 500; y: 300; width: 100; height: 30
  HoverHint { objectName: "long"; delay: 10; text: "Збільшена ціль. Колесо — збільшення, перетягніть — в інше місце (прилипає до країв і вікон), права кнопка — відпустити ціль." } }
 Rectangle { x: 500; y: 500; width: 100; height: 30
  HoverHint { objectName: "short"; delay: 10; text: "Закрити вікно" } }
}
'''.encode(), QUrl.fromLocalFile(os.environ['APP_DIR'] + '/'))
window = engine.rootObjects()[0]


def settle(seconds=0.2):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        app.processEvents()
        time.sleep(0.005)


settle(0.1)
found = {}
# A text nobody sees is not measured: 150 hidden hints did that again at every change of the page.
for name in ('long', 'short'):
    assert window.findChild(QObject, name).findChild(QObject, 'hoverHintTip').property('text') == ''
for name, y in (('long', 315), ('short', 515)):
    QTest.mouseMove(window, QPoint(540, y))
    QTest.mouseMove(window, QPoint(550, y))
    settle()
    tip = window.findChild(QObject, name).findChild(QObject, 'hoverHintTip')
    assert tip.property('opened'), name
    found[name] = (tip.property('width'), tip.property('height'), tip.property('contentItem').property('lineCount'))
assert found['long'][0] <= 420 and found['long'][2] >= 2 and found['long'][1] > found['short'][1], found
assert found['short'][2] == 1 and found['short'][0] < 200, found
print('ok')
"""


def test_a_long_hint_wraps_and_a_short_one_stays_short():
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", PYTHONIOENCODING="utf-8", APP_DIR=str(HERE))
    env.setdefault("QT_QUICK_BACKEND", "software")
    done = subprocess.run(
        [sys.executable, "-c", SCRIPT], capture_output=True, text=True, encoding="utf-8", env=env, cwd=HERE, timeout=90
    )
    assert done.returncode == 0 and "ok" in done.stdout, done.stdout + done.stderr[-3000:]
