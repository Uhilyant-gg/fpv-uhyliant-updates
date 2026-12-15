"""«Обладнання» without a radio on this PC. Owner 2026-12-11: «пульт відсутній, а "дрон" жовте» — the «Дрон» group
stays «усе працює». Owner 2026-12-15 (rebuilt window): «Летіти можна · пульт не підключено» in yellow, the radio in «Що зробити перед зльотом»
with «Налаштувати», the «Пульт» tile and the «ПК» group amber; no two cards overlap."""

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
def items(root):
    stack, out = [root], []
    while stack:
        it = stack.pop()
        out.append(it)
        stack += list(it.childItems())
    return out
def find(name):
    found = [o for o in hw.findChildren(QObject) if o.objectName() == name] or [o for o in items(hw) if o.objectName() == name]
    assert found, name
    return found[0]
def choose(group, key):
    from PySide6.QtCore import QMetaObject, Q_ARG
    # The line under the group (a tile with a window of its own opens that window on a click: test_hardware_tile_windows_qml.py).
    same = hw.property('sel') == key
    hw.setProperty('sel', '' if same else key); hw.setProperty('selGroup', '' if same else group)
    app.processEvents()
amber = QColor(hw.property('amber')).name()
# The verdict names it plainly, yellow, and flying is allowed.
assert find('hardwareTopText').property('text') == 'Летіти можна · пульт не підключено', find('hardwareTopText').property('text')
assert QColor(find('hardwareTopText').property('color')).name() == amber
assert find('hardwareGroupBrief_ПК').property('text') == 'пульт не підключено'
assert find('hardwareGroupBrief_Дрон').property('text') == 'усе працює'
assert find('hardwareTile_radio').property('valueText') == 'немає'
# «Що зробити перед зльотом» has the radio with «Налаштувати».
assert find('hardwareTodo').property('visible') and find('hardwareTodoAction_radio').property('text') == 'Налаштувати'
opened = []
hw.openController.connect(lambda: opened.append(1))
find('hardwareTodoAction_radio').clicked.emit()
assert opened == [1]
# Its tile opens the old line with «Налаштувати» and how to connect.
choose('ПК', 'radio')
line = find('hardwareController')
assert line.property('visible')
assert line.property('value') == '⚠ Пульт не підключено: станція не керує дроном, лише дивиться', line.property('value')
assert QColor(line.property('dot')).name() == amber
assert line.property('detailShown') and line.property('detail').startswith('Пульт не знайдено'), 'how to connect stays'
assert find('hardwareControllerSetup').property('visible'), '«Налаштувати» stays'
choose('ПК', 'ipc')
ip = find('hardwareIpControl')
assert ip.property('value') == 'пульт не підключено', ip.property('value')
assert QColor(ip.property('dot')).name() == QColor(hw.property('grey')).name()
# The radio comes: the verdict and «ПК» are fine, the to-do row goes.
props['controllerRuntime']._v.update(health='ready', summary='Пульт підключено через наш скрипт: станція бачить усі канали.', absent=False)
props['controllerRuntime'].changed.emit(); app.processEvents()
assert find('hardwareGroupBrief_ПК').property('text') == 'усе працює'
assert find('hardwareTopText').property('text') == 'Летіти можна · усе працює'
assert not find('hardwareTodo').property('visible')
assert find('hardwareTile_radio').property('valueText') == 'є'
props['controllerRuntime']._v.update(health='unknown', summary='Пульт не знайдено. Підключіть його кабелем USB.', absent=True)
props['controllerRuntime'].changed.emit(); app.processEvents()
# Starlink on the drone too: its tile and line sit in «Дрон», nothing overlaps.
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
assert find('hardwareTile_starlink').property('valueText') == 'ок'
choose('Дрон', 'starlink')
assert find('hardwareStarlinkHealth').property('visible')
shown = [o for o in hw.findChildren(QObject) if o.property('titleWidth') == 120 and o.property('visible')]
assert len(shown) == 1, [o.objectName() for o in shown]
# Two cards never overlap.
cards = [find(n) for n in ('hardwareTop', 'hardwareNumbers', 'hardwareGroup_Дрон', 'hardwareGroup_Камера', 'hardwareGroup_ПК', 'hardwareTodo', 'hardwareDiag')]
boxes = []
for o in cards:
    if not o.property('visible'): continue
    p = o.mapToScene(QPointF(0, 0))
    boxes.append((o.objectName(), p.y(), p.y() + o.property('height')))
for i, a in enumerate(boxes):
    for b in boxes[i + 1:]:
        assert a[2] <= b[1] + 0.5 or b[2] <= a[1] + 0.5, ('overlap', a, b)
assert len(boxes) == 7, boxes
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
