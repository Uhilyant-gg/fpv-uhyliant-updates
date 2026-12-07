"""«Обладнання» for a camera on OUR firmware (2.0.62 on the owner's drone): no password (key only) and no ZeroTier
(WireGuard only, owner 10Б) are not failures there; the firmware is named by our version; the agent line follows it."""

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
    'v': 3, 'ours': True, 'password': 'key', 'agent': True, 'guard': True, 'zerotier': 'none',
    'wireguard': {'state': 'no-hub'}, 'video': True}))
put('cameraAgent', Agent(agentText='працює · відповідь 12 мс'))
put('connectionsRuntime', Connections(
    selected={'c1': 'local'}, statuses=statuses, types=types, zerotierText='', zerotierState='ok', ipv6={},
    cameraFacts={'c1': {'firmware': 'Наша прошивка', 'variant': 'uhyliant', 'version': '0.2.0-a1261e7'}}))
put('cameraFeatures', Features(
    features={'health': {'videoService': True, 'tempC': 58}}, healthText='відеосервіс працює · чип 58 °C · навантаження 0,9',
    usbText='', audioText='', audioSupported=False, micEnabled=False, micRate=8000, micVolume=-1, message=''))
hw = load('HardwarePanel.qml', video={'streamId': 's1', 'state': 'playing', 'width': 1280, 'height': 720},
          telemetry={'connected': True, 'batteryVoltage': 16.4, 'satellites': 12})
app.processEvents()
texts = [o.property('text') for o in hw.findChildren(QObject)]
texts = [t for t in texts if isinstance(t, str) and t]
prepare = 'вхід ключем ✓ · агент ✓ · сторож ✓ · забування ✓ · WireGuard — (лише локальна мережа) · відео ✓'
assert prepare in texts, texts
assert not any('пароль ✗' in t or 'ZeroTier ✗' in t for t in texts), texts
assert 'Наша прошивка 0.2.0-a1261e7' in texts, texts
assert 'працює · відповідь 12 мс' in texts, texts
import os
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
