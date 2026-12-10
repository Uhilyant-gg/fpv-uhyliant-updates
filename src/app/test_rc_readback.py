"""The «польотник бере канали» check: order, CRSF's 11 bits, the read-back's delay (2.1.12 false warning)."""

import rc_readback as rb

# The owner's TX16S sends RETA (1 = рискання, 2 = тангаж, 3 = газ, 4 = крен); a radio may send TAER or AETR.
RETA_TO_AETR = (3, 1, 2, 0)  # the FC's channel i (AETR) = the radio's channel RETA_TO_AETR[i]
TAER_TO_AETR = (1, 2, 0, 3)


def fc_reads(sent, order=(0, 1, 2, 3), protocol="", aux_off=0):
    """What the flight controller reports (AETR, after its map) for a sent frame."""
    seen = [rb.fc_sees(v, protocol) for v in sent]
    return [seen[order[i]] for i in range(4)] + [v + aux_off for v in seen[4:]]


def run(judge, frames, read_for, protocol="", step=0.02, lag=0.4, every=0.5):
    """Send frames at 50 Hz; look at the FC every 0.5 s, its read-back `lag` seconds old."""
    t, last_look, history = 0.0, 0.0, []
    for frame in frames:
        judge.note_sent(t, frame)
        history.append((t, frame))
        if t - last_look >= every:
            last_look = t
            old = [f for ft, f in history if ft <= t - lag] or [history[0][1]]
            judge.note_read(t, read_for(old[-1]), protocol)
        t += step
    return judge.verdict


def throttle_sweep(order_of_throttle=2, seconds=6):
    """A radio frame (RETA by default: throttle on 3) with the throttle going up and down."""
    frames = []
    for k in range(int(seconds / 0.02)):
        thr = 1000 + abs((k % 200) - 100) * 8
        frame = [1500, 1500, 1500, 1500, 1000, 1800, 1500, 1500]
        frame[order_of_throttle] = thr
        frames.append(frame)
    return frames


def test_crsf_values_come_back_within_a_microsecond_and_clamped():
    assert abs(rb.fc_sees(1500, "CRSF") - 1500) <= 1
    assert abs(rb.fc_sees(1000, "CRSF") - 1000) <= 1
    assert abs(rb.fc_sees(2000, "CRSF") - 2000) <= 1
    assert rb.fc_sees(900, "CRSF") == 988 and rb.fc_sees(2100, "CRSF") == 2012  # CRSF's 172…1811
    assert rb.fc_sees(900, "MSP") == 900


def test_crsf_with_a_reta_radio_and_the_fc_mapping_to_aetr_is_taken():
    """The owner's case: CRSF to Betaflight, the radio RETA, the FC reports AETR (yaw ≠ roll on the trims)."""
    frames = [[1520] + f[1:3] + [1480] + f[4:] for f in throttle_sweep()]
    verdict = run(rb.TakesJudge(), frames, lambda s: fc_reads(s, RETA_TO_AETR, "CRSF"), "CRSF")
    assert verdict is True


def test_crsf_with_taer_is_taken():
    frames = throttle_sweep(order_of_throttle=0)
    assert run(rb.TakesJudge(), frames, lambda s: fc_reads(s, TAER_TO_AETR, "CRSF"), "CRSF") is True


def test_crsf_with_aetr_and_ends_past_crsf_range_is_taken():
    frames = [[1500, 1500, 900 + (k % 100) * 12, 1500, 900, 2100] for k in range(300)]
    assert run(rb.TakesJudge(), frames, lambda s: fc_reads(s, protocol="CRSF"), "CRSF") is True


def test_msp_is_taken_and_still_sticks_need_two_seconds():
    judge = rb.TakesJudge()
    frame = [1500, 1500, 1000, 1500, 1000]
    judge.note_sent(0.0, frame)
    assert judge.note_read(0.1, frame) is None, "one match is no proof"
    judge.note_sent(1.9, frame)
    assert judge.note_read(2.0, frame) is None
    judge.note_sent(2.1, frame)
    assert judge.note_read(2.2, frame) is True
    assert run(rb.TakesJudge(), throttle_sweep(), lambda s: list(s)) is True


def test_an_fc_that_ignores_the_channels_still_warns():
    """Its own receiver's / failsafe values: sticks 1500, throttle 885, whatever the station sends."""
    failsafe = [1500, 1500, 885, 1500, 1000, 1000, 1500, 1500]
    assert run(rb.TakesJudge(), throttle_sweep(), lambda s: failsafe, "CRSF") is False
    # Another radio on the FC, a stick of its own moving: never matches ours.
    assert run(rb.TakesJudge(), throttle_sweep(), lambda s: [1500, 1500, 1200, 1500, 2000, 1000, 1500, 1500]) is False


def test_a_wrong_aux_is_a_mismatch_and_a_short_one_is_no_verdict():
    assert rb.channels_match([1500, 1500, 1000, 1500, 1000], [1500, 1500, 1000, 1500, 2000]) is False
    judge = rb.TakesJudge()
    frame = [1500, 1500, 1000, 1500, 1000]
    for t in (0.0, 0.5, 1.0, 1.5, 2.0):
        judge.note_sent(t, frame)
        judge.note_read(t, [1500, 1500, 1500, 1500, 1000])
    assert judge.verdict is None, "under FAIL_S: no warning yet"


def test_a_late_read_back_of_a_moving_stick_is_no_mismatch():
    """The old check compared «right now»: the throttle moving made it fail at every look."""
    assert run(rb.TakesJudge(), throttle_sweep(), lambda s: fc_reads(s, RETA_TO_AETR), lag=0.8) is True


def test_nothing_sent_lately_keeps_the_verdict():
    judge = rb.TakesJudge()
    judge.note_sent(0.0, [1500] * 4)
    assert judge.note_read(5.0, [1000] * 4) is None
