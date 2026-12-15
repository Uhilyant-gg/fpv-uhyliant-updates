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
def all_items(root):
    stack, out = [root], []
    while stack:
        it = stack.pop()
        out.append(it)
        stack += list(it.childItems())
    return out
def find(name):
    found = [o for o in hw.findChildren(QObject) if o.objectName() == name] or [o for o in all_items(hw) if o.objectName() == name]
    assert found, name
    return found[0]
def tile(key):
    return find('hardwareTile_' + key)
def choose(group, key):
    from PySide6.QtCore import QMetaObject, Q_ARG
    # The line under the group (a tile with a window of its own opens that window on a click: test_hardware_tile_windows_qml.py).
    same = hw.property('sel') == key
    hw.setProperty('sel', '' if same else key); hw.setProperty('selGroup', '' if same else group)
    app.processEvents()
def visible_lines():
    return sorted(o.objectName() for o in hw.findChildren(QObject) if o.metaObject().className().startswith('CompactLine') and o.property('visible'))

# 1. The verdict: one plain sentence + one short line (owner 2026-12-15).
assert find('hardwareTopText').property('text') == 'Летіти можна · усе працює', find('hardwareTopText').property('text')
assert find('hardwareTitle').property('text').startswith('Обладнання')
# 2. Four big numbers, real data only.
assert find('hardwareBig_battery').property('valueText') == '15,7 В', find('hardwareBig_battery').property('valueText')
assert find('hardwareBig_gps').property('valueText') == '12 сат.'
assert find('hardwareBig_camera').property('valueText') == '61 °C', find('hardwareBig_camera').property('valueText')
assert find('hardwareBig_record').property('valueText') == '3,1 ГБ', find('hardwareBig_record').property('valueText')
# 3. Three groups of four tiles; no row is shown until its tile is chosen.
for g in ('Камера', 'Дрон', 'ПК'):
    assert find('hardwareGroupBrief_' + g).property('text') == 'усе працює', g
    assert find('hardwareTiles_' + g).property('columns') == 4
for k in ('fc', 'power', 'gps', 'starlink', 'video', 'audio', 'firmware', 'agent', 'radio', 'ipc', 'rec', 'pc'):
    tile(k)
assert tile('fc').property('valueText') == 'є' and tile('power').property('valueText') == '15,7 В' and tile('gps').property('valueText') == '12 сат.'
assert tile('agent').property('valueText') == 'працює'
assert not find('hardwareCamera').property('visible') and not find('hardwareDetail_Камера').property('visible')
# The drone, 2.1.25: a tile's own «group» shadowed the card's id, every tile got "" and a click opened no line.
assert tile('video').property('groupName') == 'Камера' and tile('radio').property('groupName') == 'ПК', tile('video').property('groupName')
choose('Камера', 'video')
assert find('hardwareCamera').property('visible') and find('hardwareDetail_Камера').property('visible')
assert not find('hardwareFlightController').property('visible')
choose('Камера', 'video')
assert not find('hardwareCamera').property('visible'), 'a second click folds it'
arrows = [o.property('text') for o in hw.findChildren(QObject) if o.property('text') in ('▸', '▾')]
assert arrows == [], arrows
# A failing technical line colours its tile and the group; the verdict says it in plain words.
emit('cameraAgent', agentText='не відповідає')
assert tile('agent').property('valueText') == 'мовчить'
assert find('hardwareGroupBrief_Камера').property('text') == 'агент камери не відповідає'
assert find('hardwareTopText').property('text') == 'Летіти можна · агент камери не відповідає'
choose('Камера', 'agent')
assert find('hardwareCameraAgent').property('visible') and find('hardwareCameraAgent').property('detailShown')
choose('Камера', 'agent')
# 4. The station's fix is in the diagnostics (folded).
assert not find('hardwareDiagBody').property('visible')
hw.setProperty('diagOpen', True); app.processEvents()
assert find('hardwareDiagBody').property('visible') and find('hardwareFcLink').property('visible')
emit('hardwareAutoFix', working='запускаю агента камери знову')
assert find('hardwareAutoFix').property('visible') and find('hardwareAutoFix').property('text') == 'Виправляю сама: запускаю агента камери знову'
emit('cameraAgent', agentText='працює · відповідь 9 мс')
emit('hardwareAutoFix', working='', note='✓ виправлено: агент камери знову відповідає')
assert find('hardwareAutoFix').property('text') == '✓ виправлено: агент камери знову відповідає'
hw.setProperty('diagOpen', False); app.processEvents()
assert not find('hardwareDiagBody').property('visible')
# 5. «Що зробити перед зльотом»: hidden when all is fine; red = the same as «ARM заборонено», each row with its action.
assert not find('hardwareTodo').property('visible')
bad = [dict(i) for i in OK]
bad[3].update(level='bad', text='3,40 В/банку — замало для польоту')
emit('armBlock', reason='Батарея: 3,40 В/банку — замало для польоту', checklist=bad)
assert find('hardwareTopText').property('text') == 'Летіти не можна · Батарея: 3,40 В/банку — замало для польоту', find('hardwareTopText').property('text')
assert find('hardwareSummary').property('text').startswith('Замініть акумулятор.')
assert find('hardwareTodo').property('visible') and find('hardwareTodoItem_battery') is not None
assert find('hardwareTodoHow_battery').property('text') == 'Як?'
assert not find('hardwareTodoHowText_battery').property('visible')
find('hardwareTodoHow_battery').clicked.emit(); app.processEvents()
assert find('hardwareTodoHowText_battery').property('visible')
gps_bad = [dict(i) for i in OK]
gps_bad[4].update(level='warn', text='немає фіксу')
emit('armBlock', reason='', checklist=gps_bad)
assert find('hardwareTodoItem_gps') is not None
emit('armBlock', reason='', checklist=OK)
assert not find('hardwareTodo').property('visible')
# 6. Early warning by trend: in the verdict and under the temperature line.
assert find('hardwareTempSpark').property('points') is not None
emit('hardwareTrends', tempWarning='камера гріється: за ~3 хв буде перегріта (90 °C)', warning='камера гріється: за ~3 хв буде перегріта (90 °C)')
assert find('hardwareTopText').property('text') == 'Летіти можна · камера гріється'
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
    win = QQuickWindow(); win.resize(660, 1000); win.setColor('#121a23')
    hw.setProperty('parent', win.contentItem()); hw.setProperty('x', 10); hw.setProperty('y', 10); hw.setProperty('width', 640); hw.setProperty('height', 980)
    emit('armBlock', reason='', checklist=gps_bad)
    choose('Дрон', 'power')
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
