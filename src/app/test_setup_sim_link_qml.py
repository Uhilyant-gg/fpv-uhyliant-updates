"""«Польотний екран з симуляцією», the link scenarios: the flight bar, «Зв’язок» and «Обладнання» show the very
numbers the simulation gives (owner, 2026-12-05: every indicator everywhere follows the scenario)."""

import os
import subprocess
import sys
from pathlib import Path

from test_flight_bar_panels_qml import SCRIPT

CHECKS = r"""
from setup_sim import LINK_KIND, SetupSimRuntime
Alerts = make('Alerts', {'telemetrySeen': bool})
alerts = Alerts(telemetrySeen=True)  # kept: the context does not own it
ctx.setContextProperty('flightAlerts', alerts)
props['setupSim']._v['active'] = True
props['setupSim'].changed.emit()
now = [0.0]
sim = SetupSimRuntime(clock=lambda: now[0])
sim.start()
sbar = load('FlightBar.qml', width=1366)
cp = load('ConnectionPanel.qml', starlink=True, linkLabel='Starlink')
hw = load('HardwarePanel.qml', video={'streamId': 'setup', 'state': 'playing', 'width': 1280, 'height': 720})

def show(*keys):
    sim.clearScenarios()
    for key in keys:
        sim.toggleScenario(key)
    doctor = sim.values('linkDoctor')
    props['linkDoctor']._v.update(details=doctor['details'], text=doctor['text'], level=doctor['level'],
                                  delaySplit=doctor['delaySplit'], advice=doctor['advice'])
    props['cameraMetrics']._v['sent'] = sim.values('cameraMetrics')['sent']
    conn = sim.values('connections')
    props['connectionsRuntime']._v.update(selected=conn['selected'], statuses=conn['statuses'])
    for name in ('linkDoctor', 'cameraMetrics', 'connectionsRuntime'):
        props[name].changed.emit()
    for item in (sbar, hw):
        item.setProperty('telemetry', sim.telemetry)
        item.setProperty('video', sim.video)
    sbar.setProperty('linkStatus', conn['statuses'][''][LINK_KIND])
    sbar.setProperty('linkKind', LINK_KIND)
    sbar.setProperty('linkLost', sim.linkLost)
    sbar.setProperty('linkLostSeconds', sim.linkLostSeconds)
    sbar.setProperty('linkFps', sim.linkFps)
    sbar.setProperty('linkWarning', sim.linkWarning)
    app.processEvents()
    return doctor

def mbps(kbps):
    return ('%.1f' % (kbps / 1000)).replace('.', ',') + ' Мбіт/с'

link = child(sbar, 'flightBarLink')
sentence = child(sbar, 'flightBarSentence')
hardware = child(sbar, 'flightBarHardware')
fc = child(hw, 'hardwareFlightController')
channel = child(cp, 'connectionChannel')
delay = child(cp, 'connectionVideoDelay')

doctor = show()
assert link.property('value').startswith('дрон 48 мс'), link.property('value')
assert channel.property('value') == 'затримка 48 мс', channel.property('value')
assert sentence.property('text') == '' and hardware.property('level') == 'ready'
assert fc.property('value') == 'дані надходять'

doctor = show('latency')
split = doctor['delaySplit']
assert link.property('value').startswith('дрон 190 мс'), 'the bar shows the simulated ping, not a fixed 48 ms'
assert channel.property('value') == 'затримка 190 мс', channel.property('value')
assert split['channel'] == 95 and delay.property('value') == '≈ %d мс: канал 95 · цей ПК %d' % (split['total'], split['pc'])

doctor = show('loss')
kbps = child(sbar, 'flightBarStreamKbps1')
assert kbps.property('text') == mbps(doctor['details']['kbps']), kbps.property('text')
assert 'втрачено 6% пакетів' in channel.property('detail'), channel.property('detail')
assert doctor['text'].startswith('Втрачається 6% пакетів')
assert any(a.startswith('Втрачається 6% пакетів') for a in doctor['advice']), doctor['advice']

for key in ('loss', 'weak'):
    doctor = show(key)
    ms = sim.values('connections')['statuses'][''][LINK_KIND]['latencyMs']
    assert ms > 48, 'the ping follows the scenario'
    assert link.property('value').startswith('дрон %d мс' % ms), link.property('value')
    assert channel.property('value') == 'затримка %d мс' % ms, channel.property('value')
    assert doctor['delaySplit']['channel'] == round(ms / 2)
assert 'втрачено 2% пакетів' in channel.property('detail'), channel.property('detail')

doctor = show('telemetry')
assert sentence.property('text') == 'Відео є, даних польотника немає', sentence.property('text')
assert hardware.property('level') == 'problem' and fc.property('value') == 'дані не оновлюються'
assert link.property('value').startswith('дрон 48 мс'), 'the IP link itself still works'

doctor = show('dropout')
assert link.property('value') == 'немає відео 0 с', link.property('value')
assert sentence.property('text') == 'Немає ні відео, ні даних польотника · відновлюю зв’язок', sentence.property('text')
assert channel.property('value') == 'недоступно' and delay.property('value') == '—', delay.property('value')
assert fc.property('value') == 'дані не оновлюються' and hardware.property('level') == 'problem'
print('ok')
"""


def test_link_scenarios_agree_on_the_bar_in_connection_and_hardware():
    script = SCRIPT[: SCRIPT.index("link = child(bar, 'flightBarLink')")] + CHECKS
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
