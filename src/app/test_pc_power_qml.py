"""«Обладнання» → «Запис відео» (owner 2026-12-17: the row «ПК» gave way to it): the PC kept awake is said only when
Windows refused it — «ПК може заснути», amber (pc_power)."""

import os
import subprocess
import sys
from pathlib import Path

import test_flight_bar_panels_qml as base

PC = r"""
import os
Pc = make('Pc', {'level': str, 'text': str, 'brief': str, 'restartPending': bool, 'pendingText': str})
kept = []
def put(name, obj):
    kept.append(obj); ctx.setContextProperty(name, obj)
put('pcPower', Pc(level=os.environ['PC_LEVEL'], text=os.environ['PC_TEXT'], brief=os.environ['PC_BRIEF'],
                  restartPending=False, pendingText=''))
hw = load('HardwarePanel.qml', video={'streamId': 's1', 'state': 'playing', 'width': 1280, 'height': 720},
          telemetry={'connected': True, 'batteryVoltage': 16.4, 'satellites': 12})
app.processEvents()
line = [o for o in hw.findChildren(QObject) if o.objectName() == 'hardwareRecord'][0]
assert line.property('name') == 'Запис відео', line.property('name')
assert not [o for o in hw.findChildren(QObject) if o.objectName() == 'hardwarePc'], 'no row «ПК» any more'
want = 'вимкнено' + ('' if os.environ['PC_LEVEL'] == 'ok' else ' · ПК може заснути')
assert line.property('value') == want, line.property('value')
assert line.property('dots') is not None
check = [o for o in hw.findChildren(QObject) if o.property('reasons') is not None and o.property('pc') is not None][0]
pc = check.property('pc').toVariant() if hasattr(check.property('pc'), 'toVariant') else check.property('pc')
assert pc['level'] == os.environ['PC_EXPECT'], pc
shot = os.environ.get('UH_SHOT')
if shot:
    from PySide6.QtQuick import QQuickWindow
    win = QQuickWindow(); win.resize(760, 900); win.setColor('#14181d')
    hw.setProperty('parent', win.contentItem()); hw.setProperty('width', 760); hw.setProperty('height', 900)
    win.show()
    for _ in range(40): app.processEvents()
    win.grabWindow().save(shot)
print('ok')
"""


def run(level, text, brief, expect):
    script = base.SCRIPT[: base.SCRIPT.index("bar = load(")] + PC
    env = dict(
        os.environ,
        QT_QPA_PLATFORM="offscreen",
        QT_QUICK_BACKEND="software",
        PC_LEVEL=level,
        PC_TEXT=text,
        PC_BRIEF=brief,
        PC_EXPECT=expect,
    )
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


def test_pc_line_in_flight():
    run("ok", "не засне й не перезавантажиться під час польоту", "", "ok")


def test_pc_line_amber_when_windows_refused():
    run("warn", "Windows не дала заборонити сон — ПК може заснути", "ПК: може заснути", "warn")
