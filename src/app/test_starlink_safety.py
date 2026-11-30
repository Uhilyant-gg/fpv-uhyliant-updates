"""The Starlink take-off gate: updates, reboot and the quiet clearing after a stable link."""

from pathlib import Path

import starlink_safety as ss


class Clock:
    def __init__(self, now=0.0):
        self.now = now

    def __call__(self):
        return self.now


def status(**values):
    base = {
        'software': '2026.11.1',
        'stateText': 'на зв’язку',
        'uptimeS': 1000,
        'softwareUpdateState': 1,
        'softwareUpdateProgress': 0,
        'updateRequiresReboot': False,
    }
    base.update(values)
    return base


def gate(now=0.0):
    clock = Clock(now)
    return ss.StarlinkUpdateGate(clock), clock


def test_a_healthy_dish_does_not_block():
    instance, _ = gate()
    result = instance.observe(True, status())
    assert result['blocked'] is False
    assert result['text'] == ''


def test_an_update_blocks_and_shows_its_percentage():
    instance, _ = gate()
    result = instance.observe(True, status(softwareUpdateState=2, softwareUpdateProgress=35))
    assert result['blocked'] is True
    assert result['reason'] == 'updating'
    assert result['text'] == 'Оновлення Starlink 35%'
    assert result['progress'] == 35
    result = instance.observe(True, status(softwareUpdateState=4, softwareUpdateProgress=80))
    assert result['text'] == 'Оновлення Starlink 80%'


def test_a_reboot_requirement_blocks_and_survives_the_dish_disappearing():
    instance, _ = gate()
    result = instance.observe(True, status(softwareUpdateState=6, updateRequiresReboot=True))
    assert result['blocked'] is True
    assert result['reason'] == 'reboot-required'
    assert result['rebootRequired'] is True
    assert 'перезавантаження' in result['text']
    offline = instance.observe(False, None)
    assert offline['blocked'] is True, 'the ban stays while the dish reboots'


def test_a_booting_dish_blocks_and_clears_only_after_a_stable_minute():
    instance, clock = gate(1000.0)
    booting = instance.observe(True, status(stateText='завантажується', uptimeS=20))
    assert booting['blocked'] is True
    assert booting['reason'] == 'rebooting'
    clock.now = 1030.0
    still = instance.observe(True, status(stateText='на зв’язку', uptimeS=50))
    assert still['blocked'] is True
    clock.now = 1092.0
    settled = instance.observe(True, status(stateText='на зв’язку', uptimeS=200))
    assert settled['blocked'] is True, 'the first stable sample starts the quiet minute'
    clock.now = 1153.0
    cleared = instance.observe(True, status(stateText='на зв’язку', uptimeS=261))
    assert cleared['blocked'] is False


def test_a_new_software_version_keeps_the_ban_until_the_link_is_stable():
    instance, clock = gate(0.0)
    first = instance.observe(True, status(software='2026.11.1', stateText='на зв’язку'))
    assert first['blocked'] is False
    clock.now = 10.0
    changed = instance.observe(True, status(software='2026.11.2', stateText='завантажується', uptimeS=5))
    assert changed['blocked'] is True
    clock.now = 100.0
    assert instance.observe(True, status(software='2026.11.2', stateText='на зв’язку', uptimeS=200))['blocked'] is True
    clock.now = 161.0
    assert instance.observe(True, status(software='2026.11.2', stateText='на зв’язку', uptimeS=261))['blocked'] is False


def test_a_faulted_update_blocks():
    instance, _ = gate()
    result = instance.observe(True, status(softwareUpdateState=8))
    assert result['blocked'] is True
    assert result['reason'] == 'faulted'


def test_an_unknown_dish_does_not_block_by_itself():
    instance, _ = gate()
    result = instance.observe(False, None)
    assert result['blocked'] is False


def test_the_gate_never_touches_vehicle_control():
    source = Path(__file__).with_name('starlink_safety.py').read_text(encoding='utf-8').lower()
    for token in ('pymavlink', 'mavutil', 'arm(', 'setmode', 'send_rc'):
        assert token.lower() not in source, token
