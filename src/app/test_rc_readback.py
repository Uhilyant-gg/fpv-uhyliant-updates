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


# --- trial 2.1.54-rc1, fault 8: a cut stops the controller's answers and the old one stayed the evidence ------------
SAFE = [1500, 1500, 1000, 1500, 1000]
ARM_UP = [1500, 1500, 1000, 1500, 2000]


def looks(judge, until, sent_at, answer_at, start=0.0, cut=lambda t: False):
    """50 frames a second and a look every 0.5 s, as the station does. ``sent_at(t)`` = the frame sent then,
    ``answer_at(t)`` = (channels, when they came): the last answer the station holds, dropped after 8 s.
    When the verdict became False."""
    false_at = None
    for k in range(int(round((until - start) / 0.02))):
        t = start + k * 0.02
        judge.note_sent(t, sent_at(t))
        if k % 25 == 24:
            if cut(t):
                judge.cut()
            read, came = answer_at(t)
            if judge.note_read(t, read, "", came) is False and false_at is None:
                false_at = t
    return false_at


def polled(read_at, period, first=0.2, lost=lambda t: False):
    """The controller asked every ``period`` seconds from ``first`` on; the last answer that came is kept for 8 s."""

    def answer(t):
        came = [first + n * period for n in range(int(max(0.0, t - first) / period) + 1)]
        came = [c for c in came if t - 8 <= c <= t and not lost(c)]
        return (read_at(came[-1]), came[-1]) if came else (None, None)

    return answer


def arm_at_10(t):
    return SAFE if t < 10 else ARM_UP


PHASES = [k * 0.5 + 0.1 for k in range(7)]


def test_an_old_answer_is_no_evidence_when_the_answers_stop():
    for first in PHASES:
        judge = rb.TakesJudge()
        answers = polled(lambda c: arm_at_10(c - 0.1), 3.5, first, lost=lambda c: 9 < c < 17)
        assert looks(judge, 25, arm_at_10, answers) is None, "the drone obeys: never «Дрон не слухає пульт»"
        assert judge.verdict is True


def test_the_first_answer_after_a_cut_may_still_show_the_time_without_the_station():
    failsafe = [1500, 1500, 885, 1500, 1000]
    for first in PHASES:
        for end in (12.0, 20.0):  # a short cut (the last answer still kept) and a long one
            away = lambda t, end=end: 10 < t < end  # noqa: E731
            judge = rb.TakesJudge()
            first_back = next(first + n * 3.5 for n in range(99) if first + n * 3.5 >= end)
            read = lambda c, last=first_back: failsafe if 10 < c <= last else arm_at_10(c)  # noqa: E731
            assert looks(judge, 32, arm_at_10, polled(read, 3.5, first, lost=away), cut=away) is None, (first, end)
            assert judge.verdict is True


def test_one_wrong_answer_right_after_the_switch_on_is_no_verdict():
    """The controller still shows its failsafe values at the first question; then it obeys, or a cut follows."""
    obeys = polled(lambda c: SAFE if c < 2 else ARM_UP, 3.5, 1.2)
    assert looks(rb.TakesJudge(), 20, lambda t: ARM_UP, obeys) is None
    silent = polled(lambda c: SAFE, 3.5, 1.2, lost=lambda c: c > 2)
    assert looks(rb.TakesJudge(), 9, lambda t: ARM_UP, silent) is None


def test_a_controller_that_stops_taking_the_channels_is_told_as_fast_as_before():
    """15.5 s = what 2.1.53 needed: 1 s of frames, FAIL_S and a look after the switch moved, whatever the poll's phase."""
    for period in (0.2, 1.0, 3.5):  # MAVLink's stream, a quick poll, MSP's slow round
        for first in PHASES:
            false_at = looks(rb.TakesJudge(), 25, arm_at_10, polled(lambda c: SAFE, period, first))
            assert false_at is not None and false_at <= 15.5, (period, first)


def test_lost_answers_only_delay_the_true_verdict_to_the_next_one():
    for first in PHASES:
        half = polled(lambda c: SAFE, 7.0, first)  # every second answer of MSP's round lost
        false_at = looks(rb.TakesJudge(), 40, arm_at_10, half)
        assert false_at is not None and false_at <= 18.5, first


def test_a_controller_that_never_took_them_is_told():
    """Two wrong answers and FAIL_S, counted from the first answer when none was there at the switch-on."""
    for period in (0.2, 1.0, 3.5):
        for first in PHASES:
            false_at = looks(rb.TakesJudge(), 12, lambda t: ARM_UP, polled(lambda c: SAFE, period, first))
            assert false_at is not None and 4 <= false_at <= first + rb.FAIL_S + 0.5, (period, first)


def test_two_chance_matches_around_a_cut_do_not_clear_the_warning():
    """NEW 6: a controller that refuses, its channels for once where the sticks are, before a cut and after it."""
    judge = rb.TakesJudge()
    assert looks(judge, 12, lambda t: ARM_UP, polled(lambda c: SAFE, 3.5)) is not None
    judge.note_sent(13.0, SAFE)
    assert judge.note_read(13.1, SAFE, came=13.1) is False
    judge.cut()
    judge.note_sent(17.0, SAFE)
    assert judge.note_read(17.1, SAFE, came=17.1) is False, "one answer after the silence is no 2 s of following"
    judge.note_sent(19.1, SAFE)
    assert judge.note_read(19.2, SAFE, came=19.2) is True


def test_a_repaired_controller_clears_the_warning():
    judge = rb.TakesJudge()
    answers = polled(lambda c: SAFE if c < 12 else ARM_UP, 3.5)
    assert looks(judge, 12, lambda t: ARM_UP, answers) is not None
    looks(judge, 18, lambda t: ARM_UP, answers, start=12)
    assert judge.verdict is True
