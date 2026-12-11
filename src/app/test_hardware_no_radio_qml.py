"""«Обладнання» → «Дрон» without a radio on this PC (owner 2026-12-11: «пульт відсутній, а "дрон" жовте»): the line
«Керування пультом: пульт не підключено» has a grey dot and the group stays «усе працює»."""

import os
import subprocess
import sys
from pathlib import Path

import test_flight_bar_panels_qml as base

NO_RADIO = r"""
import os
from PySide6.QtCore import QObject
from PySide6.QtGui import QColor
Agent = make('Agent', {'agentText': str, 'enabled': bool, 'state': 'QVariantMap'})
kept = []
def put(name, obj):
    kept.append(obj); props[name] = obj; ctx.setContextProperty(name, obj)
put('cameraAgent', Agent(agentText='працює · відповідь 12 мс', enabled=False,
                         state={'text': 'пульт не підключено', 'level': 'off'}))
tele = {'connected': True, 'batteryVoltage': 48.9, 'cellVoltage': 4.08, 'cellCount': 12, 'gpsFix': 3, 'satellites': 12}
hw = load('HardwarePanel.qml', video={'streamId': 's1', 'state': 'playing', 'width': 1280, 'height': 720}, telemetry=tele)
app.processEvents()
def find(name):
    found = [o for o in hw.findChildren(QObject) if o.objectName() == name]
    assert found, name
    return found[0]
line = find('hardwareIpControl')
assert line.property('value') == 'пульт не підключено', line.property('value')
dot = QColor(line.property('dot')).name()
assert dot == QColor(hw.property('grey')).name(), (dot, 'grey')
assert dot != QColor(hw.property('amber')).name()
assert find('hardwareGroupBrief_Дрон').property('text') == 'усе працює'
shot = os.environ.get('UH_SHOT')
if shot:
    from PySide6.QtQuick import QQuickWindow
    find('hardwareGroupHead_Дрон').parent().setProperty('userOpen', True)
    win = QQuickWindow(); win.resize(620, 700); win.setColor('#14181d')
    hw.setProperty('parent', win.contentItem()); hw.setProperty('width', 620); hw.setProperty('height', 700)
    win.show()
    for _ in range(40): app.processEvents()
    win.grabWindow().save(shot)
print('ok')
"""


def test_no_radio_is_grey_not_amber():
    script = base.SCRIPT[: base.SCRIPT.index("bar = load(")] + NO_RADIO
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software")
    result = subprocess.run(
        [sys.executable, "-c", script],
        cwd=Path(__file__).resolve().parent,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "ok" in result.stdout
