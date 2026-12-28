"""«Налаштування польотного екрана»: no simulation, only still sample numbers for the OSD (owner, 2026-12-05)."""

from pathlib import Path

from setup_screen import PLACEHOLDER, SetupScreen

HERE = Path(__file__).parent


def test_only_still_osd_numbers_while_setting_up():
    screen = SetupScreen()
    assert not screen.active and screen.telemetry == {} and screen.video == {}
    screen.start()
    assert screen.active and screen.telemetry == PLACEHOLDER and screen.video['state'] == 'playing'
    assert screen.telemetry == screen.telemetry, 'nothing moves'
    for key in ('latitude', 'longitude', 'homeLatitude', 'homeLongitude'):
        assert key not in screen.telemetry, 'no position: nothing on the map, no track'
    screen.stop()
    assert not screen.active and screen.telemetry == {}


def test_no_simulation_is_left_in_the_station():
    assert not (HERE / 'simulation.py').exists() and not (HERE / 'setup_sim.py').exists()
    for path in HERE.glob('*.py'):
        if path.name.startswith('test_'):
            continue
        text = path.read_text(encoding='utf-8')
        assert 'Simulated' not in text and 'self.simulating' not in text, path.name
    for path in HERE.glob('[!_]*.qml'):
        text = path.read_text(encoding='utf-8')
        assert 'setupSim' not in text, path.name
        assert 'симуляц' not in text.lower(), path.name
