"""«Обладнання» for a camera on OUR firmware (2.0.62 on the owner's drone): no password (key only) is not a failure
there (WireGuard only); the firmware is named by our version; the agent line follows it."""

import os
import subprocess
import sys
from pathlib import Path

import test_flight_bar_panels_qml as base

OURS = r"""
Prepare = make('Prepare', {'states': 'QVariantMap'},
               {'preparedFor': ((str,), 'QVariantMap', lambda self, d: self._v['prepared']),
                'stateText': ((str,), str, lambda self, d: '')})
Agent = make('Agent', {'agentText': str})
kept = []
def put(name, obj):
    kept.append(obj); ctx.setContextProperty(name, obj)
put('cameraPrepare', Prepare(states={}, prepared={
    'v': 3, 'ours': True, 'password': 'key', 'agent': True, 'guard': True,
    'wireguard': {'state': 'no-hub'}, 'video': True}))
put('cameraAgent', Agent(agentText='працює · відповідь 12 мс'))
put('connectionsRuntime', Connections(
    selected={'c1': 'local'}, statuses=statuses, types=types, ipv6={},
    cameraFacts={'c1': {'firmware': 'Uhiles', 'variant': 'uhyliant', 'version': '0.2.0-a1261e7'}}))
put('cameraFeatures', Features(
    features={'health': {'videoService': True, 'tempC': 58}}, healthText='відеосервіс працює · чип 58 °C · процесор 45 %',
    usbText='', softwareText='', softwareUpdate=False))
hw = load('HardwarePanel.qml', video={'streamId': 's1', 'state': 'playing', 'width': 1280, 'height': 720},
          telemetry={'connected': True, 'batteryVoltage': 16.4, 'satellites': 12})
app.processEvents()
hw.setProperty('cameraOpen', True); app.processEvents()
def find(name):
    stack = [hw]
    while stack:
        it = stack.pop()
        if it.objectName() == name:
            keep.append(it)
            return it
        stack += list(it.childItems())
assert find('hardwareCameraPrepare') is None, 'a finished preparation needs no line (owner 2026-12-23)'
texts = [o.property('text') for o in hw.findChildren(QObject)]
assert not any(isinstance(t, str) and ('пароль ✗' in t or 'ZeroTier' in t) for t in texts), texts
assert find('hardwareCameraSoftware').property('text') == 'Uhiles 0.2.0-a1261e7 · агент працює', find('hardwareCameraSoftware').property('text')
assert find('hardwareCameraRefused') is None
note = 'На камері немає вільного місця: нові налаштування не записано, діють старі.'
put('cameraPrepare', Prepare(states={}, prepared={'v': 3, 'ours': True, 'note': note}))
app.processEvents()
assert find('hardwareCameraRefused').property('text') == note, 'the camera refused the settings: said plainly'
import os
shot = os.environ.get('UH_SHOT')
if shot:
    from PySide6.QtQuick import QQuickWindow
    win = QQuickWindow(); win.resize(360, 900); win.setColor('#14181d')
    hw.setProperty('parent', win.contentItem()); hw.setProperty('width', 336); hw.setProperty('height', 900)
    win.show()
    for _ in range(40): app.processEvents()
    win.grabWindow().save(shot)
print('ok')
"""


def test_our_firmware_lines_are_not_failures():
    script = base.SCRIPT[: base.SCRIPT.index("bar = load(")] + OURS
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
