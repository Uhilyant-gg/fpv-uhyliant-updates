"""Even frame pacing (frame_pacing.py): each frame at its stream time + the smallest delay + a 10–30 ms buffer."""

import threading
import time

import stream_sync
from frame_pacing import CLOCK, MAX_BUFFER_S, MIN_BUFFER_S, FramePacer, Presenter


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
        shown.append((item, CLOCK()))
        if item == "last":
            done.set()

    presenter = Presenter(show)
    try:
        start = CLOCK()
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


def _played(pacer, sent_fps, clock_rate, frames, delay=lambda i: 0.0, first=0, at=100.0, media=0.0):
    """[(arrived, due)] of an even stream whose time runs ``clock_rate`` times as fast as real time."""
    out = []
    for i in range(first, first + frames):
        now = at + (i - first) / sent_fps + delay(i)
        out.append((now, pacer.due(media + (i - first) / sent_fps * clock_rate, now=now)))
    return out


def test_fewer_frames_than_the_sensor_gives_are_paced_evenly_too():
    """The camera steps its stream time by the sensor's frame for every frame it SENDS: 15 of 30 frames a second = a clock
    at half speed. Each such frame was due up to a second ago (all of them counted as late, the flight's figure «основне
    −450 мс», 2026-12-28…2027-01-01), so none was paced."""
    for sent, sensor in ((15, 30), (10, 30), (25, 30), (29, 30), (60, 30), (30, 60)):
        pacer = FramePacer()
        played = _played(pacer, sent, sent / sensor, sent * 20, lambda i: 0.003 * (i % 2))
        settled = played[sent * 2 :]
        assert all(now <= due <= now + MAX_BUFFER_S + 1e-9 for now, due in settled), (sent, sensor)
        gaps = [b[1] - a[1] for a, b in zip(settled, settled[1:])]
        assert max(abs(gap - 1 / sent) for gap in gaps) < 0.001, (sent, sensor)
        assert abs(pacer.buffer_s - MIN_BUFFER_S) < 0.001, (sent, sensor)


def test_when_the_frames_a_second_change_the_pacing_follows_and_never_holds_a_frame_longer():
    pacer = FramePacer()
    slow = _played(pacer, 15, 0.5, 150)
    fast = _played(pacer, 30, 1.0, 300, at=110.0, media=5.0)
    assert all(due <= now + MAX_BUFFER_S + 1e-9 for now, due in slow + fast)
    assert all(due >= now for now, due in fast[75:])  # the two seconds looked back at are of the new clock only


def test_a_delay_that_steps_up_is_not_taken_for_another_clock():
    pacer = FramePacer()
    played = _played(pacer, 30, 1.0, 180, lambda i: 0.120 if i >= 90 else 0.0)
    for (_, before), (_, due) in zip(played[85:140], played[86:141]):
        assert abs(due - before - 1 / 30) < 0.021  # only the buffer grows (10 → 30 ms); the smallest delay stays
    assert all(abs(due - now - MIN_BUFFER_S) < 1e-6 for now, due in played[160:])


def test_the_pacing_reads_a_clock_much_finer_than_a_frame():
    """time.monotonic moves in steps of 15.6 ms on Windows: frames that came evenly were paced unevenly (O7)."""
    presenter = Presenter(lambda item: None)
    try:
        clocks = [FramePacer()._clock, presenter._clock, stream_sync.SYNC._clock, stream_sync.SYNC.sidecar._clock]
    finally:
        presenter.stop()
    assert len(set(clocks)) == 1  # one chain of moments: they are compared with each other
    clock, steps, end = clocks[0], [], time.perf_counter() + 0.2
    last = clock()
    while time.perf_counter() < end:
        now = clock()
        if now != last:
            steps.append(now - last)
            last = now
    assert sorted(steps)[len(steps) // 2] < 0.001
