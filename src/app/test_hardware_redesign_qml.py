"""«Обладнання» redesign (owner 2026-12-10, all 7 points; 2026-12-12: nothing folds): the main thing on top, three
groups always open with every line shown, problems lifted to the top of their group, «Готовність до зльоту», the
station's fixes, sparklines with the trend warning and a hint on every line."""

import os
import subprocess
import sys
from pathlib import Path

import test_flight_bar_panels_qml as base

REDESIGN = r"""
import os
from PySide6.QtCore import QObject
Arm = make('Arm', {'reason': str, 'checklist': 'QVariantList'})
Trends = make('Trends', {'tempPoints': 'QVariantList', 'cellPoints': 'QVariantList', 'tempWarning': str,
                         'cellWarning': str, 'warning': str})
Fix = make('Fix', {'note': str, 'working': str})
Agent = make('Agent', {'agentText': str, 'enabled': bool})
OK = [{'key': k, 'label': l, 'level': 'ok', 'text': t} for k, l, t in (
    ('video', 'Відео', 'є'), ('control', 'Зв’язок', 'добрий'), ('fc', 'Польотник', 'дані надходять'),
    ('battery', 'Батарея', '3,92 В/банку'), ('gps', 'GPS', '3D-фікс'), ('temp', 'Камера', '61 °C'))]
kept = []
def put(name, obj):
    kept.append(obj); props[name] = obj; ctx.setContextProperty(name, obj)
put('armBlock', Arm(reason='', checklist=OK))
put('hardwareTrends', Trends(tempPoints=[58, 59, 59, 60, 61, 61], cellPoints=[3.95, 3.94, 3.93, 3.92],
                             tempWarning='', cellWarning='', warning=''))
put('hardwareAutoFix', Fix(note='', working=''))
put('cameraAgent', Agent(agentText='працює · відповідь 12 мс', enabled=False))
def emit(name, **values):
    props[name]._v.update(values); props[name].changed.emit(); app.processEvents()
emit('extraWindows', windows=[], sources=[])
tele = {'connected': True, 'batteryVoltage': 15.7, 'cellVoltage': 3.92, 'cellCount': 4, 'gpsFix': 3, 'satellites': 12}
hw = load('HardwarePanel.qml', video={'streamId': 's1', 'state': 'playing', 'width': 1280, 'height': 720}, telemetry=tele)
app.processEvents()
def find(name):
    found = [o for o in hw.findChildren(QObject) if o.objectName() == name]
    assert found, name
    return found[0]
def heads():
    return {g: find('hardwareGroupHead_' + g) for g in ('Камера', 'Дрон', 'ПК')}
def group_of(name):
    return find('hardwareGroupHead_' + name).parent()

# 1. The main thing on top in one line.
assert find('hardwareTopText').property('text') == '✓ Готово до польоту', find('hardwareTopText').property('text')
# 2. Three groups, always open (owner 2026-12-12: no ▾, no «Подробиці»), each one line of state.
for g in ('Камера', 'Дрон', 'ПК'):
    assert group_of(g).property('open') is None, 'no folding left: ' + g
    assert find('hardwareGroupBrief_' + g).property('text') == 'усе працює', g
assert not [o for o in hw.findChildren(QObject) if o.objectName().startswith('hardwareDetails_')], '«Подробиці» gone'
# 3. Every line shown, technical ones too, and no line folds (no ▸/▾ at its end).
for name in ('hardwareCamera', 'hardwareCameraSoftware', 'hardwareCameraAgent', 'hardwareRecording', 'hardwareFcLink'):
    assert find(name).property('visible'), name
arrows = [o.property('text') for o in hw.findChildren(QObject) if o.property('text') in ('▸', '▾')]
assert arrows == [], arrows
# A failing technical line goes to the top of its group with its explanation under it.
emit('cameraAgent', agentText='не відповідає')
agent_line = find('hardwareCameraAgent')
assert agent_line.property('visible') and agent_line.property('detailShown')
assert find('hardwareGroupBrief_Камера').property('text') == 'агент камери не відповідає'
assert find('hardwareTopText').property('text') == '⚠ агент камери не відповідає'
# 4. The station's fix, said in plain words.
emit('hardwareAutoFix', working='запускаю агента камери знову')
assert find('hardwareAutoFix').property('visible') and find('hardwareAutoFix').property('text') == 'Виправляю сама: запускаю агента камери знову'
emit('cameraAgent', agentText='працює · відповідь 9 мс')
emit('hardwareAutoFix', working='', note='✓ виправлено: агент камери знову відповідає')
assert find('hardwareAutoFix').property('text') == '✓ виправлено: агент камери знову відповідає'
# 5. «Готовність до зльоту»: one line of ticks; what is not fine shows under it; red = the same as «ARM заборонено».
ready = find('hardwareReadiness')
assert ready.property('visible') and ready.property('open') is None
assert find('hardwareReadinessList').property('count') == 0, 'all fine: only the ticks'
assert ready.property('ticks') == '✓ Відео  ✓ Зв’язок  ✓ Польотник  ✓ Батарея  ✓ GPS  ✓ Камера', ready.property('ticks')
bad = [dict(i) for i in OK]
bad[3].update(level='bad', text='3,40 В/банку — замало для польоту')
emit('armBlock', reason='Батарея: 3,40 В/банку — замало для польоту', checklist=bad)
top = find('hardwareTopText').property('text')
assert top == 'ARM заборонено: Батарея: 3,40 В/банку — замало для польоту → замініть акумулятор', top
assert find('hardwareArmBlock').property('visible')
assert '✗ Батарея' in ready.property('ticks') and '✓ Відео' in ready.property('ticks')
assert find('hardwareReadinessList').property('count') == 1, 'only the battery, under the ticks'
emit('armBlock', reason='', checklist=OK)
# 6. Sparklines and the early warning by trend.
assert find('hardwareTempSpark').property('points') is not None
emit('hardwareTrends', tempWarning='камера гріється: за ~3 хв буде перегріта (90 °C)', warning='камера гріється: за ~3 хв буде перегріта (90 °C)')
assert find('hardwareTopText').property('text') == '⚠ камера гріється: за ~3 хв буде перегріта (90 °C)'
assert find('hardwareTempTrend').property('text').startswith('камера гріється')
assert find('hardwareGroupBrief_Камера').property('text') == 'камера гріється'
# 7. A plain-words hint on every line.
lines = [o for o in hw.findChildren(QObject) if o.property('titleWidth') == 120]
assert len(lines) >= 12 and all(o.property('hint') for o in lines), [o.objectName() for o in lines if not o.property('hint')]
emit('hardwareTrends', tempWarning='', warning='')
emit('hardwareAutoFix', note='✓ виправлено: агент камери знову відповідає')
shot = os.environ.get('UH_SHOT')
if shot:
    from PySide6.QtQuick import QQuickWindow
    emit('hardwareTrends', cellWarning='батарея сідає: за ~4 хв буде 3,3 В на банку', warning='батарея сідає: за ~4 хв буде 3,3 В на банку',
         cellPoints=[3.98, 3.97, 3.97, 3.95, 3.94, 3.93, 3.91, 3.90, 3.88, 3.87, 3.85], tempPoints=[52, 53, 55, 55, 56, 58, 59, 60, 61, 61, 62])
    win = QQuickWindow(); win.resize(620, 900); win.setColor('#121a23')
    hw.setProperty('parent', win.contentItem()); hw.setProperty('width', 620); hw.setProperty('height', 900)
    win.show()
    for _ in range(60): app.processEvents()
    win.grabWindow().save(shot)
print('ok')
"""


def test_hardware_window_redesign():
    script = base.SCRIPT[: base.SCRIPT.index("bar = load(")] + REDESIGN
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software", PYTHONIOENCODING="utf-8")
    result = subprocess.run(
        [sys.executable, "-"],
        input=script,
        cwd=Path(__file__).resolve().parent,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "ok" in result.stdout
