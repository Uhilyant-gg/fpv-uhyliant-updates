"""«Обладнання»: a tile that has a window of its own opens it on a real click (owner 2026-12-15: «Пульт» did nothing);
the others show their line under the group."""

import os
import subprocess
import sys
from pathlib import Path

import test_flight_bar_panels_qml as base

SCRIPT_TAIL = r"""
from PySide6.QtCore import QObject, Qt, QPoint
from PySide6.QtQuick import QQuickWindow
from PySide6.QtTest import QTest
Agent = make('Agent', {'agentText': str, 'enabled': bool})
Arm = make('Arm', {'reason': str, 'checklist': 'QVariantList'})
Trends = make('Trends', {'tempPoints': 'QVariantList', 'cellPoints': 'QVariantList', 'tempWarning': str, 'cellWarning': str, 'warning': str})
Fix = make('Fix', {'note': str, 'working': str})
kept = []
def put(name, obj):
    kept.append(obj); props[name] = obj; ctx.setContextProperty(name, obj)
put('cameraAgent', Agent(agentText='працює · відповідь 12 мс', enabled=False))
put('armBlock', Arm(reason='', checklist=[]))
put('hardwareTrends', Trends(tempPoints=[], cellPoints=[], tempWarning='', cellWarning='', warning=''))
put('hardwareAutoFix', Fix(note='', working=''))
props['extraWindows']._v.update(windows=[], sources=[]); props['extraWindows'].changed.emit(); app.processEvents()
tele = {'connected': True, 'batteryVoltage': 15.7, 'cellVoltage': 3.92, 'cellCount': 4, 'gpsFix': 3, 'satellites': 12}
hw = load('HardwarePanel.qml', video={'streamId': 's1', 'state': 'playing', 'width': 1280, 'height': 720}, telemetry=tele)
win = QQuickWindow(); win.resize(660, 1100); win.setColor('#101923')
hw.setProperty('parent', win.contentItem()); hw.setProperty('x', 10); hw.setProperty('y', 10); hw.setProperty('width', 640); hw.setProperty('height', 1080)
win.show()
for _ in range(20): app.processEvents()
opened = []
for sig in ('openController', 'openStarlink', 'openRecording', 'openPresets'):
    getattr(hw, sig).connect(lambda s=sig: opened.append(s))
def tile(key):
    stack = [hw]
    while stack:
        it = stack.pop()
        if it.objectName() == 'hardwareTile_' + key:
            keep.append(it)
            return it
        stack += list(it.childItems())
    raise AssertionError(key)
def click(key):
    it = tile(key)
    from PySide6.QtCore import QPointF
    p = it.mapToScene(QPointF(it.property('width') / 2, it.property('height') / 2)).toPoint()
    QTest.mouseClick(win, Qt.LeftButton, Qt.NoModifier, p)
    for _ in range(5): app.processEvents()
for key, sig in (('radio', 'openController'), ('ipc', 'openController'), ('starlink', 'openStarlink'), ('rec', 'openRecording'), ('video', 'openPresets')):
    opened.clear()
    click(key)
    assert opened == [sig], (key, opened)
    assert hw.property('sel') == '', (key, 'a window opened: nothing unfolds under the group')
# Tiles without a window of their own show their details.
for key in ('fc', 'power', 'gps', 'audio', 'firmware', 'agent', 'pc'):
    opened.clear()
    click(key)
    assert opened == [] and hw.property('sel') == key, (key, opened, hw.property('sel'))
print('ok')
"""


def test_tiles_with_a_window_open_it_on_click():
    script = base.SCRIPT[: base.SCRIPT.index("bar = load(")] + SCRIPT_TAIL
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
