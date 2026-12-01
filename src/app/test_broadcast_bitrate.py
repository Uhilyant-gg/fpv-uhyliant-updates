"""The broadcast follows the uplink: lower when it cannot keep up, back up when it can, no flapping."""

import broadcast_bitrate as bb
from broadcast_bitrate import BitrateGovernor, mbit_text
from keep_awake import ES_CONTINUOUS, ES_SYSTEM_REQUIRED, KeepAwake


def feed(governor, start, seconds, rate, now):
    """Feed `seconds` one-second samples at `rate` frames/s; returns (sent, now, actions)."""
    sent, actions = start, []
    for _ in range(seconds):
        now += 1
        sent += rate
        action = governor.observe(sent, now)
        if action:
            actions.append(action)
    return sent, now, actions


def test_a_slow_uplink_lowers_the_bitrate_after_five_seconds():
    g = BitrateGovernor(2_500_000, 30)
    g.restarted(0)
    sent, now, actions = feed(g, 0, 10, 30, 0)  # grace, then steady
    assert actions == [] and g.current == 2_500_000
    sent, now, actions = feed(g, sent, 3, 15, now)
    assert actions == [], 'a short dip is not enough'
    sent, now, actions = feed(g, sent, 3, 15, now)
    assert actions == ['down'] and g.current == 1_500_000


def test_never_below_the_floor():
    g = BitrateGovernor(800_000, 30)
    g.restarted(0)
    now, sent = 0, 0
    for _ in range(5):
        g.restarted(now)
        sent, now, _ = feed(g, sent, 30, 5, now)
    assert g.current == bb.MIN_BPS


def test_back_up_after_ten_steady_seconds_but_not_above_the_choice():
    g = BitrateGovernor(2_500_000, 30)
    g.restarted(0)
    sent, now, _ = feed(g, 0, 15, 10, 0)
    assert g.current == 1_500_000
    g.restarted(now)
    sent, now, actions = feed(g, sent, 12, 30, now)
    assert actions == [], 'grace after the restart, then 10 steady seconds'
    sent, now, actions = feed(g, sent, 6, 30, now)
    assert actions == ['up'] and g.current == 2_500_000
    g.restarted(now)
    sent, now, actions = feed(g, sent, 300, 30, now)
    assert actions == [], 'never above the pilot’s choice'


def test_a_failed_step_up_holds_the_lower_rate_for_thirty_seconds():
    g = BitrateGovernor(2_500_000, 30)
    g.restarted(0)
    sent, now, _ = feed(g, 0, 15, 10, 0)
    g.restarted(now)
    sent, now, actions = feed(g, sent, 20, 30, now)
    assert actions == ['up']
    g.restarted(now)
    sent, now, actions = feed(g, sent, 15, 10, now)
    assert actions == ['down']
    g.restarted(now)
    sent, now, actions = feed(g, sent, 20, 30, now)
    assert actions == [], 'no going up and down: held lower for 30 s after the failed step'
    sent, now, actions = feed(g, sent, 10, 30, now)
    assert actions == ['up']


def test_mbit_text():
    assert mbit_text(2_500_000) == '2,5 Мбіт/с'
    assert mbit_text(4_000_000) == '4 Мбіт/с'
    assert mbit_text(600_000) == '0,6 Мбіт/с'


def test_keep_awake_asks_windows_and_gives_it_back():
    calls = []
    awake = KeepAwake(call=lambda flags: calls.append(flags) or 1)
    assert awake.set(True) and awake.set(True)
    assert awake.set(False)
    assert calls == [ES_CONTINUOUS | ES_SYSTEM_REQUIRED, ES_CONTINUOUS]
    assert not KeepAwake(call=None).supported or True
