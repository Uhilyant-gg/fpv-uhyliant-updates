"""Even frame pacing (frame_pacing.py): each frame at its stream time + the smallest delay + a 10–30 ms buffer."""

import threading
import time

from frame_pacing import MAX_BUFFER_S, MIN_BUFFER_S, FramePacer, Presenter


def test_an_even_link_gets_the_smallest_buffer_and_frames_come_out_evenly():
    pacer = FramePacer()
    dues = [pacer.due(i / 30, now=100 + i / 30 + 0.002 * (i % 2)) for i in range(60)]
    assert pacer.buffer_s == MIN_BUFFER_S
    gaps = [b - a for a, b in zip(dues, dues[1:])]
    assert max(abs(g - 1 / 30) for g in gaps[5:]) < 1e-9  # arrivals 2 ms apart from even: shown evenly


def test_a_shaky_link_grows_the_buffer_up_to_its_ceiling_and_late_frames_are_never_held():
    pacer = FramePacer()
    for i in range(60):
        late = 0.020 if i % 3 == 0 else 0.0
        due = pacer.due(i / 30, now=100 + i / 30 + late)
        assert due >= 100 + i / 30  # never before the earliest the link brings it
    assert abs(pacer.buffer_s - 0.020) < 1e-9
    for i in range(60, 120):
        pacer.due(i / 30, now=100 + i / 30 + (0.200 if i % 2 else 0.0))
    assert pacer.buffer_s == MAX_BUFFER_S


def test_a_frame_without_a_stream_time_is_due_now_and_a_clock_jump_starts_over():
    pacer = FramePacer()
    assert pacer.due(None, now=5.0) == 5.0
    pacer.due(0.0, now=10.0)
    pacer.due(1 / 30, now=10.0 + 1 / 30 + 0.025)
    assert abs(pacer.due(5000.0, now=10.1) - (10.1 + MIN_BUFFER_S)) < 1e-6  # a new stream: its own clock


def test_the_presenter_shows_each_frame_at_its_moment_and_only_the_newest_of_those_overdue():
    shown, done = [], threading.Event()

    def show(item):
        shown.append((item, time.monotonic()))
        if item == "last":
            done.set()

    presenter = Presenter(show)
    try:
        start = time.monotonic()
        presenter.push(start - 0.050, "old")
        presenter.push(start - 0.040, "newer")  # both overdue: only this one
        presenter.push(start + 0.040, "last")
        assert done.wait(2)
        assert [item for item, _ in shown] == ["newer", "last"]
        assert shown[-1][1] >= start + 0.035
        assert presenter.dropped == 1
    finally:
        presenter.stop()


def test_a_ping_swinging_between_60_and_500_ms_never_holds_a_frame_more_than_the_buffer_ceiling():
    # Owner, 2026-12-05: in flight the ping moves between ~60 and ~500 ms. The pacing never waits that out: a
    # frame is shown at most MAX_BUFFER_S after it was decoded, and the buffer comes back down once it is calm.
    import math

    pacer = FramePacer()
    for i in range(600):
        delay = 0.060 + 0.220 * (1 + math.sin(i / 40))  # 60…500 ms
        now = 100 + i / 30 + delay
        assert pacer.due(i / 30, now=now) <= now + MAX_BUFFER_S + 1e-9
    for i in range(600, 700):
        pacer.due(i / 30, now=100 + i / 30 + 0.060)
    assert pacer.buffer_s == MIN_BUFFER_S
