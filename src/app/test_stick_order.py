"""stick_order: which channel each stick drives, learned from the radio (owner, 2026-12-08: his radio is RETA)."""

import math

from stick_order import StickOrder


def _sweep(order, stick, channel, sticks_rest=(0.0, 0.0, -1.0, 0.0), radio=None, reverse=False):
    """Move one stick through a full sweep; the radio puts it on ``channel`` (others stay)."""
    changed = False
    for step in range(60):
        value = math.sin(step / 6.0)
        sticks = list(sticks_rest)
        sticks[stick] = value
        channels = [1500.0] * 16
        channels[2] = 1000.0  # throttle resting low wherever it is
        out = (-value if reverse else value) * 0.8
        channels[channel] = 1500.0 + out * 500
        changed |= order.feed(channels, sticks)
    return changed


def test_aetr_until_a_stick_moves():
    assert StickOrder().channels() == {"крен": 0, "тангаж": 1, "газ": 2, "рискання": 3}


def test_reta_radio_is_learned():
    order = StickOrder()
    assert _sweep(order, 0, 3)  # ail → CH4
    assert _sweep(order, 3, 0)  # rud → CH1
    assert order.channels() == {"крен": 3, "тангаж": 1, "газ": 2, "рискання": 0}


def test_reversed_channel_still_found():
    order = StickOrder()
    _sweep(order, 1, 5, reverse=True)
    assert order.channels()["тангаж"] == 5


def test_still_sticks_teach_nothing():
    order = StickOrder()
    for _ in range(50):
        assert not order.feed([1500.0] * 8, [0.0, 0.0, -1.0, 0.0])
    assert order.mapping == {}


def test_saved_mapping_is_used_and_bad_values_ignored():
    order = StickOrder({"крен": 3, "рискання": 0, "газ": "x", "чужий": 1})
    assert order.channels() == {"крен": 3, "рискання": 0, "тангаж": 1, "газ": 2}
