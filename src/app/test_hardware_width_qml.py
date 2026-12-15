"""«Обладнання» rebuilt (owner 2026-12-15): at the side window's width and at half the screen nothing leaves its card,
the cards do not overlap, text is at least 13 px (main text 14+), the extra camera is a small group of its own."""

import os
import subprocess
import sys
from pathlib import Path

import test_flight_bar_panels_qml as base

WIDTH = r"""
import os
from PySide6.QtCore import QObject, QPointF, QMetaObject, Q_ARG
from PySide6.QtQuick import QQuickWindow
Arm = make('Arm', {'reason': str, 'checklist': 'QVariantList'})
Agent = make('Agent', {'agentText': str, 'enabled': bool})
kept = []
def put(name, obj):
    kept.append(obj); props[name] = obj; ctx.setContextProperty(name, obj)
bad = [{'key': 'battery', 'label': 'Батарея', 'level': 'bad', 'text': '3,40 В/банку — замало для польоту'},
       {'key': 'control', 'label': 'Зв’язок', 'level': 'warn', 'text': 'Starlink: антена оновлюється, відео може зникати'},
       {'key': 'gps', 'label': 'GPS', 'level': 'warn', 'text': 'немає фіксу'}]
put('armBlock', Arm(reason='Батарея: 3,40 В/банку — замало для польоту', checklist=bad))
put('cameraAgent', Agent(agentText='працює · відповідь 12 мс', enabled=True))
props['extraWindows']._v.update(windows=[{'open': True, 'kind': 'video', 'streamId': 'thermal', 'number': 2, 'name': 'Кам 2', 'fps': 25, 'channel': 2}],
                                sources=[{'id': 'thermal', 'name': 'Кам 2', 'kind': 'thermal', 'number': 2, 'slot': 0, 'channel': 2}])
props['extraWindows'].changed.emit(); app.processEvents()
tele = {'connected': True, 'batteryVoltage': 48.9, 'batteryRemaining': 78, 'cellVoltage': 4.08, 'cellCount': 12, 'gpsFix': 3, 'satellites': 12}
hw = load('HardwarePanel.qml', video={'streamId': 's1', 'state': 'playing', 'width': 1280, 'height': 720}, telemetry=tele)
win = QQuickWindow(); win.resize(660, 1500); win.setColor('#101923')
hw.setProperty('parent', win.contentItem()); hw.setProperty('x', 10); hw.setProperty('y', 10)
win.show()
def items(root):
    stack, out = [root], []
    while stack:
        it = stack.pop()
        out.append(it)
        stack += list(it.childItems())
    return out
def find(name):
    found = [o for o in items(hw) if o.objectName() == name]
    assert found, name
    return found[0]
def choose(group, key):
    QMetaObject.invokeMethod(hw, 'pick', Q_ARG('QVariant', group), Q_ARG('QVariant', key))
    app.processEvents()
def inside_card(card):
    out = []
    for it in items(card):
        if it is card or not it.property('visible') or it.property('width') <= 0:
            continue
        p = it.mapToItem(card, QPointF(0, 0))
        if p.x() < -0.5 or p.x() + it.property('width') > card.property('width') + 0.5:
            out.append((it.objectName() or it.metaObject().className(), round(p.x()), round(it.property('width')), round(card.property('width'))))
    return out
hw.setProperty('diagOpen', True)
assert find('hardwareTile_stream2').property('valueText') == '25 к/с'
assert find('hardwareGroup_Інші камери').property('visible')
assert find('hardwareTodoItem_battery') is not None and find('hardwareTodoAction_control').property('text') == 'Відкрити Starlink'
opened = []
hw.openStarlink.connect(lambda: opened.append('starlink'))
find('hardwareTodoAction_control').clicked.emit()
assert opened == ['starlink']
cards = ('hardwareTop', 'hardwareNumbers', 'hardwareGroup_Дрон', 'hardwareGroup_Камера', 'hardwareGroup_ПК', 'hardwareGroup_Інші камери', 'hardwareTodo', 'hardwareDiag')
for w in (608, 438):
    hw.setProperty('width', w); hw.setProperty('height', 1480)
    for key_group, key in (('Дрон', 'starlink'), ('Камера', 'video'), ('ПК', 'radio'), ('Інші камери', 'stream2'), ('Дрон', 'gps')):
        choose(key_group, key)
        for _ in range(6): app.processEvents()
        win.grabWindow()
        for name in cards:
            card = find(name)
            assert inside_card(card) == [], (w, key, name, inside_card(card))
        boxes = []
        for name in cards:
            c = find(name)
            p = c.mapToItem(hw, QPointF(0, 0))
            boxes.append((name, p.y(), p.y() + c.property('height')))
        boxes.sort(key=lambda b: b[1])
        for a, b in zip(boxes, boxes[1:]):
            assert a[2] <= b[1] + 0.5, ('overlap', w, key, a, b)
    small = [(o.property('text'), o.property('pixelSize') or o.property('font').pixelSize()) for o in items(hw)
             if o.metaObject().className() == 'QQuickText' and o.property('visible') and o.property('text') and o.property('font').pixelSize() < 13]
    assert small == [], (w, small)
shot = os.environ.get('UH_SHOT')
if shot:
    hw.setProperty('width', 640); hw.setProperty('height', 1480)
    choose('Дрон', 'power')
    for _ in range(40): app.processEvents()
    win.grabWindow().save(shot)
print('ok')
"""


def test_hardware_cards_hold_at_both_widths():
    script = base.SCRIPT[: base.SCRIPT.index("bar = load(")] + WIDTH
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software", PYTHONIOENCODING="utf-8")
    result = subprocess.run(
        [sys.executable, "-"],
        input=script,
        cwd=Path(__file__).resolve().parent,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=90,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "ok" in result.stdout
