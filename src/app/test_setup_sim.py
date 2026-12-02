from setup_sim import SCENARIOS, SetupSimRuntime


def test_setup_data_moves_and_scenarios_show_their_warnings():
    now = [0.0]
    sim = SetupSimRuntime(clock=lambda: now[0])
    assert not sim.active
    sim.start()
    assert sim.active and sim.scenario == 'good' and sim.video['state'] == 'playing' and sim.linkFps == 30
    first = sim.telemetry['heading']
    now[0] += 3
    assert sim.telemetry['heading'] != first, 'the data moves'
    sim.setScenario('dropout')
    assert sim.linkLost and sim.video['state'] == 'lost' and sim.linkFps == 0 and sim.alertText
    sim.setScenario('battery')
    assert sim.telemetry['batteryRemaining'] == 22 and not sim.linkLost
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
