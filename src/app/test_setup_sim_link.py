"""«Польотний екран з симуляцією», the link scenarios: every data source tells the same story (owner, 2026-12-05)."""

from link_doctor import outage_side
from setup_sim import ALERTS, LATENCY_MS, LINK_KIND, LOSS_PCT, WEAK_LOSS_PCT, SetupSimRuntime


def _sim():
    now, wall = [0.0], [1000.0]
    sim = SetupSimRuntime(clock=lambda: now[0], wall=lambda: wall[0])
    sim.start()
    return sim, now


def _link(sim):
    return sim.values('connections')['statuses'][''][LINK_KIND]


def test_packet_loss_is_one_number_everywhere():
    sim, _ = _sim()
    sim.setScenario('loss')
    doctor = sim.values('linkDoctor')
    details = doctor['details']
    assert details['lossPct'] == LOSS_PCT and '6 %' in ALERTS['loss']
    assert doctor['level'] == 'warning' and doctor['text'].startswith('Втрачається 6% пакетів'), 'the banner'
    assert any(a.startswith('Втрачається 6% пакетів') for a in doctor['advice']), doctor['advice']
    # What reaches the station is what the camera sends less the lost packets: the bar's Mbit/s agree.
    sent = sim.values('cameraMetrics')['sent']['0']
    assert abs(details['kbps'] - sent * (1 - LOSS_PCT / 100)) <= 1
    assert sim.linkWarning and sim.videoEffect['blocks'] == 1.0
    # Combined with a weak signal the larger loss is the one shown.
    sim.toggleScenario('weak')
    assert sim.values('linkDoctor')['details']['lossPct'] == LOSS_PCT


def test_high_latency_is_the_same_ping_on_the_bar_and_in_the_delay_split():
    sim, _ = _sim()
    assert _link(sim)['latencyMs'] == 48 and _link(sim)['label'] == '48 мс'
    sim.setScenario('latency')
    doctor = sim.values('linkDoctor')
    assert _link(sim)['state'] == 'available' and _link(sim)['latencyMs'] == LATENCY_MS == 190
    assert _link(sim)['label'] == '190 мс' and '190 мс' in ALERTS['latency']
    split = doctor['delaySplit']
    assert split['channel'] == LATENCY_MS // 2 and split['total'] == split['channel'] + split['pc']


def test_loss_and_weak_signal_move_the_ping_and_it_agrees_everywhere():
    # Owner (2026-12-05): «коли я натискаю втрати пакетів чи слабкий сигнал, то пінг не міняється».
    for key, low, high in (('loss', 75, 170), ('weak', 100, 265)):
        sim, now = _sim()
        sim.setScenario(key)
        seen = set()
        for _ in range(60):
            now[0] += 0.37
            sim._tick()
            ms = _link(sim)['latencyMs']
            assert low <= ms <= high, (key, ms)
            assert _link(sim)['label'] == f'{ms} мс'
            assert sim.values('linkDoctor')['delaySplit']['channel'] == round(ms / 2), 'the delay split uses it'
            seen.add(ms)
        assert len(seen) > 10 and max(seen) - min(seen) > 40, (key, 'jumpy', sorted(seen))
        assert min(seen) > 48, 'always above a good link'
    sim, _ = _sim()
    sim.setScenario('latency')
    assert _link(sim)['latencyMs'] == LATENCY_MS, 'high latency stays 190 ms'


def test_weak_signal_loses_some_packets_and_the_radio_link_is_low():
    sim, _ = _sim()
    sim.setScenario('weak')
    doctor = sim.values('linkDoctor')
    assert doctor['details']['lossPct'] == WEAK_LOSS_PCT and doctor['code'] == 'jitter'
    assert any(a.startswith('Втрачається 2% пакетів') for a in doctor['advice']), doctor['advice']
    assert sim.telemetry['linkQuality'] < 50 and sim.videoEffect['noise'] == 1.0


def test_lost_telemetry_stops_the_flight_controller_only():
    sim, _ = _sim()
    sim.setScenario('telemetry')
    assert sim.telemetry['health'] == 'stale' and sim.values('telemetry')['available'] is False
    assert sim.values('fcLink')['streaming'] is False and sim.values('fcLink')['text'].startswith('даних немає')
    assert _link(sim)['state'] == 'available' and not sim.linkLost, 'the video and the IP link still work'
    assert sim.values('linkDoctor')['code'] == 'ok'


def test_video_dropout_is_a_lost_link_everywhere_then_one_outage():
    sim, now = _sim()
    sim.setScenario('dropout')
    doctor = sim.values('linkDoctor')
    monitor = sim.values('linkMonitor')
    assert monitor['lost'] and monitor['lastFrameShown'] and monitor['lastFrameUrl'] == ''
    assert doctor['level'] == 'lost' and doctor['code'] == 'camera-unreachable' and 'Starlink' in doctor['text']
    assert outage_side(doctor['code'], LINK_KIND) == 'тарілка'
    assert not doctor['details']['hasStream'] and doctor['delaySplit'] == {}
    assert _link(sim)['state'] == 'unavailable' and _link(sim)['latencyMs'] is None, 'no ping to the drone'
    # The flight controller's data and the dish come through the camera: they stop too.
    assert sim.telemetry['health'] == 'stale' and sim.values('fcLink')['streaming'] is False
    assert sim.values('starlinkDish')['available'] is False and sim.starlinkText == ''
    assert sim.values('cameraMetrics')['sent'] == {} and sim.linkFps == 0
    effect = sim.videoEffect
    assert effect['frozen'] and effect['lastFrame'] and not effect['lost']
    now[0] += 2
    sim._tick()
    assert sim.videoEffect['lost'] and sim.videoEffect['frozen'], 'the other windows go black, nothing moves'
    before = len(sim.values('linkDoctor')['outages'])
    sim.toggleScenario('dropout')
    doctor = sim.values('linkDoctor')
    assert len(doctor['outages']) == before + 1
    last = doctor['outages'][-1]
    assert last['side'] == 'тарілка' and last['seconds'] == 2
    assert sim.values('linkMonitor')['justRestored'], '«Зв’язок відновлено»'
    assert any('Starlink' in a for a in doctor['advice']), 'two outages on the dish side now'
    assert _link(sim)['state'] == 'available' and sim.telemetry['health'] == 'ok'
    now[0] += 4
    sim._tick()
    assert not sim.values('linkMonitor')['justRestored']


def test_this_pcs_network_and_dns_are_simulated_and_nothing_is_reached():
    import simulation
    from dns_ping import DnsPingRuntime
    from pc_network import PcNetwork

    measured = []
    dns = DnsPingRuntime(measure_fn=lambda: measured.append(1) or [])
    pc = PcNetwork(reader=lambda: [])
    sim, _ = _sim()
    simulation.wire(sim, {'dnsPing': dns, 'pcNetwork': pc})
    sim.changed.emit()
    assert pc.state['state'] == 'ready' and not pc.state['fix']
    assert dns.summary.startswith('Інтернет працює') and len(dns.results) == 3
    dns.run()
    assert not measured and not dns.running, 'the simulation pings no server'
    sim.stop()
    assert dns.results == [] and pc.state['state'] == 'unknown'


def test_control_over_ip_follows_the_link():
    """OSD «Керування по IP» (P0.12 step 1) in the simulation: fresh and lossless when the link is good, the
    same loss as the video when packets are lost, the camera silent when the video is lost."""
    sim, _ = _sim()
    agent = sim.values('cameraAgent')
    assert agent['enabled'] and agent['link']['answering'] and agent['link']['state'] == 'active'
    assert agent['link']['ageMs'] < 100 and agent['link']['lossPct'] == 0.0
    sim.setScenario('loss')
    assert sim.values('cameraAgent')['link']['lossPct'] == LOSS_PCT
    sim.setScenario('dropout')
    link = sim.values('cameraAgent')['link']
    assert not link['answering'] and link['ageMs'] is None
