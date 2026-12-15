"""Owner 2026-12-15: «ну хіба це має писатися в зв’язку?» — a camera overloaded is «Обладнання»'s verdict; «Зв’язок» keeps
its own colour and only shows a small link chip. «Перед польотом» is for the ground, not for a flight."""

import os
import subprocess
import sys
from pathlib import Path

import test_flight_bar_panels_qml as base

SCRIPT = r"""
Doc2 = make('Doc2', {'details': 'QVariantMap', 'text': str, 'level': str, 'delaySplit': 'QVariantMap', 'advice': 'QVariantList', 'code': str})
doc = Doc2(details={'internet': True, 'hasStream': True, 'lossPct': 0.0, 'jitterMs': 3, 'kbps': 3200, 'codec': 'H.265'}, text='', level='ok', code='ok',
           delaySplit={'channel': 20, 'pc': 70, 'total': 90, 'measured': False, 'words': ''}, advice=[])
ctx.setContextProperty('linkDoctor', doc)
Tele = make('Tele', {'fields': 'QVariantMap'})
tele = Tele(fields={'armed': False})
ctx.setContextProperty('telemetryRuntime', tele)
Feat = make('Feat', {'features': 'QVariantMap', 'healthText': str, 'usbText': str, 'softwareText': str})
feat = Feat(features={'health': {'videoService': True, 'tempC': 55, 'cpuOverloaded': False}}, healthText='', usbText='', softwareText='')
ctx.setContextProperty('cameraFeatures', feat)
app.processEvents()
cp = load('ConnectionPanel.qml', transport='udp')
hw = load('HardwareCheck.qml', video={'streamId': 's1', 'state': 'playing'}, telemetry={})
cc = load('ConnectionCheck.qml', video={'state': 'playing'})
app.processEvents()

def level(item, prop):
    v = item.property(prop)
    return v.toVariant() if hasattr(v, 'toVariant') else v

head = child(cp, 'connectionHeadline')
assert head.property('level') == 'ok' and not child(cp, 'connectionOtherArea').property('visible')

# The camera is overloaded: «Обладнання» is amber with the advice; «Зв’язок» stays green with a one-line chip.
doc._v.update(code='camera-health', level='warning', text='Камера перевантажена · можливі посмикування відео'); doc.changed.emit()
feat._v['features'] = {'health': {'videoService': True, 'tempC': 55, 'cpuOverloaded': True}}; feat.changed.emit()
app.processEvents()
assert head.property('level') == 'ok', head.property('level')
assert 'камера' not in child(cp, 'connectionVerdict').property('text').lower(), child(cp, 'connectionVerdict').property('text')
chip = child(cp, 'connectionOtherArea')
assert chip.property('visible') and chip.property('text') == 'Камера перевантажена → Обладнання ›', chip.property('text')
assert cc.property('level') == 'ready' and cc.property('reason') == '', (cc.property('level'), cc.property('reason'))
cam = level(hw, 'cameraHealth')
assert cam['level'] == 'warn' and cam['brief'] == 'камера перевантажена' and 'пресет' in cam['todo'], cam
assert hw.property('level') == 'attention'

import os
shot = os.environ.get('UH_SHOT')
if shot:
    from PySide6.QtQuick import QQuickWindow
    win = QQuickWindow(); win.resize(620, 330); win.setColor('#14181d')
    cp.setProperty('parent', win.contentItem()); cp.setProperty('width', 620); cp.setProperty('height', 330)
    cp.setProperty('linkLabel', 'Через WireGuard')
    win.show()
    for _ in range(40): app.processEvents()
    win.grabWindow().save(shot)

# Back to normal: the chip is gone.
doc._v.update(code='ok', level='ok', text=''); doc.changed.emit()
feat._v['features'] = {'health': {'videoService': True, 'tempC': 55, 'cpuOverloaded': False}}; feat.changed.emit()
app.processEvents()
assert not child(cp, 'connectionOtherArea').property('visible')
assert level(hw, 'cameraHealth')['level'] == 'ok'

# «Перед польотом» only on the ground.
btn = [b for b in cp.findChildren(QObject, 'connectionPreflight') if b.property('text')]
assert btn and btn[0].property('visible'), 'on the ground the link is there'
tele._v['fields'] = {'armed': True}; tele.changed.emit(); app.processEvents()
assert not btn[0].property('visible'), 'in flight the link is gone'
print('ok')
"""


def test_camera_overload_goes_to_hardware_not_to_the_link_window():
    script = base.SCRIPT[: base.SCRIPT.index("bar = load(")] + SCRIPT
    env = {"QT_QPA_PLATFORM": "offscreen", "QT_QUICK_BACKEND": "software", **os.environ}
    result = subprocess.run(
        [sys.executable, "-c", script],
        cwd=Path(__file__).resolve().parent,
        env=env,
        capture_output=True,
        text=True,
        timeout=90,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "ok" in result.stdout
