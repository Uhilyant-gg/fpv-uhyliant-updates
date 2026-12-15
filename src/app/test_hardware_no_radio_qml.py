"""«Обладнання» without a radio on this PC. Owner 2026-12-11: «пульт відсутній, а "дрон" жовте» — the «Дрон» group
stays «усе працює». Owner 2026-12-12: the «Пульт» line and the «ПК» group are AMBER («станція не керує дроном, лише
дивиться»), «✓ Готово до польоту» stays green; «Керування пультом» moved to «ПК» beside «Пульт»; no two lines overlap."""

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
Dish = make('Dish', {'details': 'QVariantMap', 'status': 'QVariantMap', 'ground': 'QVariantMap'})
put('cameraAgent', Agent(agentText='працює · відповідь 12 мс', enabled=False,
                         state={'text': 'пульт не підключено', 'level': 'off'}))
props['controllerRuntime']._v.update(health='unknown', summary='Пульт не знайдено. Підключіть його кабелем USB.', absent=True)
props['extraWindows']._v.update(windows=[], sources=[]); props['extraWindows'].changed.emit()
tele = {'connected': True, 'batteryVoltage': 48.9, 'cellVoltage': 4.08, 'cellCount': 12, 'gpsFix': 3, 'satellites': 12}
hw = load('HardwarePanel.qml', video={'streamId': 's1', 'state': 'playing', 'width': 1280, 'height': 720}, telemetry=tele)
app.processEvents()
def find(name):
    found = [o for o in hw.findChildren(QObject) if o.objectName() == name]
    assert found, name
    return found[0]
line = find('hardwareIpControl')
assert line.property('value') == 'пульт не підключено', line.property('value')
assert QColor(line.property('dot')).name() == QColor(hw.property('grey')).name()
amber = QColor(hw.property('amber')).name()
radio = find('hardwareController')
assert radio.property('value') == '⚠ Пульт не підключено: станція не керує дроном, лише дивиться', radio.property('value')
assert QColor(radio.property('dot')).name() == amber
assert radio.property('detailShown') and radio.property('detail').startswith('Пульт не знайдено'), 'how to connect stays'
assert find('hardwareControllerSetup').property('visible'), '«Налаштувати» stays'
assert find('hardwareGroupBrief_ПК').property('text') == 'пульт не підключено'
assert find('hardwareGroupBrief_Дрон').property('text') == 'усе працює'
assert find('hardwareTopText').property('text').startswith('⚠ пульт не підключено'), find('hardwareTopText').property('text')
# «Керування пультом» is in «ПК», right under «Пульт».
pc_group = find('hardwareGroupHead_ПК').parent()
drone_group = find('hardwareGroupHead_Дрон').parent()
def inside(item, group):
    p = item.parent()
    while p is not None and p != group:
        p = p.parent()
    return p == group
assert inside(line, pc_group) and inside(radio, pc_group) and not inside(line, drone_group)
# The radio comes: grey «Пульт» lines go, «ПК» fine.
props['controllerRuntime']._v.update(health='ready', summary='Пульт підключено через наш скрипт: станція бачить усі канали.', absent=False)
props['controllerRuntime'].changed.emit(); app.processEvents()
assert find('hardwareGroupBrief_ПК').property('text') == 'усе працює'
assert QColor(radio.property('dot')).name() != amber
props['controllerRuntime']._v.update(health='unknown', summary='Пульт не знайдено. Підключіть його кабелем USB.', absent=True)
props['controllerRuntime'].changed.emit(); app.processEvents()
# Starlink on the drone too (2026-12-12: its line was drawn over «Керування пультом»): no two lines overlap.
put('starlinkDish', Dish(details={'side': 'drone', 'sideText': 'Starlink', 'selfTest': 'passed', 'power': {'nowW': 38, 'maxW': 75}},
                         status={'alerts': [], 'alertsShort': []}, ground={}))
hw.deleteLater(); app.processEvents()
hw = load('HardwarePanel.qml', video={'streamId': 's1', 'state': 'playing', 'width': 1280, 'height': 720}, telemetry=tele)
from PySide6.QtQuick import QQuickWindow
from PySide6.QtCore import QPointF
win = QQuickWindow(); win.resize(620, 1000); win.setColor('#14181d')
hw.setProperty('parent', win.contentItem()); hw.setProperty('width', 620); hw.setProperty('height', 1000)
win.show()
for _ in range(40): app.processEvents()
lines = [o for o in hw.findChildren(QObject) if o.property('titleWidth') == 120 and o.property('visible')]
assert find('hardwareStarlinkHealth').property('visible')
boxes = []
for o in lines:
    p = o.mapToScene(QPointF(0, 0))
    boxes.append((o.objectName(), p.y(), p.y() + o.property('height'), p.x()))
for i, a in enumerate(boxes):
    for b in boxes[i + 1:]:
        assert a[2] <= b[1] + 0.5 or b[2] <= a[1] + 0.5, ('overlap', a, b)
assert len(boxes) >= 10, boxes
y = {n: top for n, top, _, _ in boxes}
assert y['hardwareController'] < y['hardwareIpControl'] < y['hardwareRecording'], 'amber «Пульт» first, then its control'
assert y['hardwareGps'] < y['hardwareStarlinkHealth'] < y['hardwareFcLink'], y
shot = os.environ.get('UH_SHOT')
if shot:
    win.grabWindow().save(shot)
print('ok')
"""


def test_no_radio_amber_in_pc_only():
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
