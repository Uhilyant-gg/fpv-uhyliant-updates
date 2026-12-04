from setup_sim import SCENARIOS, SetupSimRuntime


def test_setup_data_moves_and_scenarios_show_their_warnings():
    now = [0.0]
    sim = SetupSimRuntime(clock=lambda: now[0])
    assert not sim.active
    sim.start()
    assert sim.active and sim.scenario == 'good' and sim.video['state'] == 'playing' and sim.linkFps == 30
    first = sim.telemetry['latitude']
    now[0] += 3
    sim._tick()
    assert sim.telemetry['latitude'] != first, 'the data moves'
    sim.setScenario('dropout')
    assert sim.linkLost and sim.video['state'] == 'lost' and sim.linkFps == 0 and sim.alertText
    sim.setScenario('battery')
    assert sim.telemetry['batteryRemaining'] == 18 and not sim.linkLost
    sim.setScenario('nonsense')
    assert sim.scenario == 'battery'
    assert [s['key'] for s in sim.scenarios] == list(SCENARIOS)
    sim.stop()
    assert not sim.active


def test_starlink_state_follows_the_scenario():
    sim = SetupSimRuntime()
    sim.start()
    assert sim.starlinkText == 'на зв’язку'
    sim.setScenario('obstruction')
    assert sim.starlinkText == 'перешкода в небі'
    sim.stop()


def test_the_sound_panel_only_looks_real_while_setting_up():
    sim = SetupSimRuntime()
    sim.setAudio('muted', True)
    sim.setAudio('volume', '35')
    sim.setAudio('rate', 'x')
    sim.setAudio('unknown', 1)
    assert sim.audio['muted'] is True and sim.audio['volume'] == 35 and sim.audio['rate'] == 8000
    assert 'unknown' not in sim.audio


def test_scenarios_combine_pause_and_tour():
    now, wall = [0.0], [1000.0]
    sim = SetupSimRuntime(clock=lambda: now[0], wall=lambda: wall[0])
    sim.start()
    sim.toggleScenario('battery')
    sim.toggleScenario('loss')
    assert sim.activeScenarios == ['battery', 'loss'], 'they combine'
    assert sim.telemetry['batteryRemaining'] == 18 and sim.linkWarning and sim.videoEffect['blocks'] == 1.0
    assert 'Низький заряд' in sim.alertText and 'Втрати пакетів' in sim.alertText
    sim.toggleScenario('battery')
    assert sim.activeScenarios == ['loss']
    sim.clearScenarios()
    assert sim.scenario == 'good' and sim.alertText == ''
    # Pause: the flight stands still; the videos move on by as long as it stood.
    stood = []
    sim.resumed.connect(stood.append)
    sim.togglePause()
    lat = sim.telemetry['latitude']
    wall[0] += 5
    now[0] += 5
    sim._tick()
    assert sim.paused and sim.telemetry['latitude'] == lat
    sim.togglePause()
    assert not sim.paused and stood == [5000.0]
    # The tour goes through every scenario by itself.
    sim.toggleTour()
    first = sim.scenario
    now[0] += 16
    sim._tick()
    assert sim.touring and sim.scenario != first
    sim.toggleScenario('hot')
    assert not sim.touring, 'a scenario picked by hand ends the tour'
    sim.stop()


def test_every_data_source_gets_simulated_values():
    now = [0.0]
    sim = SetupSimRuntime(clock=lambda: now[0])
    sim.start()
    for name in (
        'telemetry',
        'linkMonitor',
        'linkDoctor',
        'starlinkDish',
        'connections',
        'cameraFeatures',
        'fcLink',
        'controller',
        'groupServer',
        'videoPresets',
        'dvr',
        'broadcast',
    ):
        assert sim.values(name), name
    sim.toggleScenario('dishUpdate')
    now[0] += 30
    sim._tick()
    safety = sim.values('starlinkDish')['safety']
    assert safety['blocked'] and safety['progress'] == 50 and 'Оновлення Starlink 50%' == safety['text']
    sim.toggleScenario('gpsLost')
    assert sim.telemetry['latitude'] is None and sim.telemetry['gpsFix'] == 1
    sim.toggleScenario('telemetry')
    assert sim.values('telemetry')['available'] is False and sim.telemetry['freshness']['altitude'] is False
    # REC and LIVE are shown only: the times run, nothing is written or sent.
    sim.toggleRecording()
    sim.toggleBroadcast()
    now[0] += 65
    sim._tick()
    assert sim.values('dvr')['recording'] and sim.values('dvr')['elapsedText'] == '01:05'
    assert sim.values('broadcast')['streaming'] and sim.values('dvr')['composed'] is False
    assert sim.values('broadcast')['needsFrames'] is False, 'no frames are grabbed for a fake broadcast'
    sim.stop()
    assert sim.values('telemetry') == {}


def test_sources_show_simulated_values_only_while_it_runs():
    from PySide6.QtCore import Property, QObject, Signal

    import simulation
    from simulation import NOT_SIMULATED, Simulated

    class Source(Simulated, QObject):
        changed = Signal()

        @Property(int, notify=changed)
        def fps(self):
            if (v := self.simulated('fps')) is not NOT_SIMULATED:
                return v
            return 7

    sim = SetupSimRuntime()
    source = Source()
    simulation.wire(sim, {'linkMonitor': source})
    assert source.fps == 7
    sim.start()
    assert source.fps == 30
    sim.setScenario('dropout')
    assert source.fps == 0
    sim.stop()
    assert source.fps == 7 and not source.simulating


def test_the_teaching_track_follows_the_video_and_closes_round_the_pilot():
    from setup_sim import TRACK

    from demo_track import DemoTrack

    track = DemoTrack(TRACK)
    assert 38 < track.duration < 40, 'one lap = the teaching video'
    d = track.duration
    a, b = track.state(d - 0.05), track.state(d + 0.05)
    assert abs(a['east'] - b['east']) < 3 and abs(a['north'] - b['north']) < 3, 'no jump at the seam'
    start, end = track.state(0), track.state(track.laps * d - 0.05)
    assert abs(start['east'] - end['east']) < 5 and abs(start['north'] - end['north']) < 5, 'eight laps close'
    distances = [track.state(k * d + d / 2)['homeDistance'] for k in range(track.laps)]
    assert all(300 < x < 2000 for x in distances), 'round the pilot, never over them'
    assert abs(start['latitude'] - 50.41) < 0.05, 'fields west of Kyiv'


def test_high_latency_ending_never_moves_the_drone_backwards():
    # Owner (2026-12-02): the trail ran past the arrow on the map: the data jumped 0.8 s back.
    from setup_sim import LATENCY_AHEAD_S

    now = [0.0]
    sim = SetupSimRuntime(clock=lambda: now[0])
    sim.start()
    now[0] = 5.0
    sim.toggleScenario('latency')
    sim._tick()
    ahead = sim._data_t
    sim.toggleScenario('latency')
    now[0] = 5.2
    sim._tick()
    assert sim._data_t == ahead, 'the data wait for the picture instead of going back'
    now[0] = 5.0 + LATENCY_AHEAD_S + 0.3
    sim._tick()
    assert sim._data_t > ahead, 'then they go on with the picture'
    sim.stop()


def test_the_simulation_shows_this_pcs_real_share_of_the_delay():
    sim = SetupSimRuntime()
    sim.start()
    assert sim.values('linkDoctor')['delaySplit']['pcTimed'] is False, 'not timed yet: the estimate'
    sim.decode_ms = lambda: 180
    sim._tick()
    split = sim.values('linkDoctor')['delaySplit']
    assert split['pcTimed'] and split['pc'] == 180 + split['smoothingMs']


def test_lost_telemetry_freezes_the_position():
    now, wall = [0.0], [1000.0]
    sim = SetupSimRuntime(clock=lambda: now[0], wall=lambda: wall[0])
    sim.start()
    now[0] += 2
    sim._tick()
    sim.setScenario('telemetry')
    frozen = sim.telemetry['latitude']
    now[0] += 3
    sim._tick()
    assert (
        sim.telemetry['latitude'] == frozen and sim.telemetry['health'] == 'stale'
    ), 'the arrow stays where the trail ends'
