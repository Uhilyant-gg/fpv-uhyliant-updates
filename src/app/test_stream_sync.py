import struct

import stream_sync as ss


class Clock:
    def __init__(self):
        self.t = 100.0

    def __call__(self):
        return self.t


class FakeSidecar:
    """The main video's frame times: its RTP time n*3000 was captured at camera µs = 1e6 + n*33333."""

    def __init__(self):
        self.offset_s = None
        self.camera_s = None
        self.watched = []

    def watch(self, host):
        self.watched.append(host)

    def capture_us(self, rtp_ts):
        return 1_000_000 + (rtp_ts // 3000) * 33_333


def second_ts(capture_us):
    return (capture_us * 9 // 100) & 0xFFFFFFFF


def run(sync, clock, main_late, second_late, frames=60, second=True, start=0):
    """Both streams' frames, each shown ``*_late`` s after its capture (camera µs = PC s − 99 here)."""
    waits = {"main": [], "second": []}
    for n in range(start, start + frames):
        capture_us = 1_000_000 + n * 33_333
        clock.t = 99.0 + capture_us / 1e6 + main_late
        due = clock.t
        waits["main"].append(sync.delay("main", n * 3000, due))
        if second:
            clock.t = 99.0 + capture_us / 1e6 + second_late
            waits["second"].append(sync.delay("second", second_ts(capture_us), clock.t))
    return waits


def test_the_faster_stream_waits_for_the_other_step_by_step():
    clock = Clock()
    sync = ss.StreamSync(FakeSidecar(), clock)
    waits = run(sync, clock, main_late=0.020, second_late=0.030)
    assert waits["second"][-1] < 0.0005
    assert abs(waits["main"][-1] - 0.010) < 0.001  # in step now
    steps = [b - a for a, b in zip(waits["main"], waits["main"][1:])]
    assert max(steps) <= ss.STEP_S + 1e-9  # never a jump


def test_the_main_video_never_waits_for_a_camera_2_far_behind():
    clock = Clock()
    sync = ss.StreamSync(FakeSidecar(), clock)
    waits = run(sync, clock, main_late=0.020, second_late=0.020 + ss.MAX_WAIT_S + 0.030)
    assert max(waits["main"]) == 0.0


def test_the_main_video_waits_at_most_15_ms_for_camera_2():
    clock = Clock()
    sync = ss.StreamSync(FakeSidecar(), clock)
    waits = run(sync, clock, main_late=0.020, second_late=0.060)  # camera 2 40 ms behind (bench 2.1.36)
    assert max(waits["main"]) <= ss.MAX_WAIT_MAIN_S + 1e-9
    assert abs(waits["main"][-1] - ss.MAX_WAIT_MAIN_S) < 0.001
    assert max(waits["second"]) == 0.0  # camera 2 stays later, it never waits too


def test_the_waits_never_creep_up_with_jitter():
    """Bench 2.1.36: both streams waited (main 42 → 53 ms, camera 2 up to 15 ms), each counting the other's wait in."""
    import random

    rnd = random.Random(7)
    clock = Clock()
    sync = ss.StreamSync(FakeSidecar(), clock)
    waits = {"main": [], "second": []}
    for n in range(30 * 180):  # three minutes, camera 2 ≈40 ms behind, 20 ms of jitter on each
        capture_us = 1_000_000 + n * 33_333
        clock.t = 99.0 + capture_us / 1e6 + 0.020 + rnd.uniform(0, 0.020)
        waits["main"].append(sync.delay("main", n * 3000, clock.t))
        clock.t = 99.0 + capture_us / 1e6 + 0.060 + rnd.uniform(0, 0.020)
        waits["second"].append(sync.delay("second", second_ts(capture_us), clock.t))
    assert max(waits["main"]) <= ss.MAX_WAIT_MAIN_S + 1e-9
    assert max(waits["second"]) == 0.0


def test_camera_2_waits_when_it_is_the_faster_one():
    clock = Clock()
    sync = ss.StreamSync(FakeSidecar(), clock)
    waits = run(sync, clock, main_late=0.045, second_late=0.025)
    assert abs(waits["second"][-1] - 0.020) < 0.001
    assert waits["main"][-1] < 0.0005


def test_a_stalled_or_closed_camera_2_lets_the_main_video_go_at_once():
    clock = Clock()
    sync = ss.StreamSync(FakeSidecar(), clock)
    run(sync, clock, main_late=0.020, second_late=0.050)
    # camera 2 stops: its last frame gets old
    later = run(sync, clock, main_late=0.020, second_late=0.050, frames=20, second=False, start=60)
    stale = int(ss.STALE_S / 0.0334) + 1
    assert later["main"][stale] == 0.0  # at once, not step by step


def test_without_the_main_video_s_frame_times_nothing_waits():
    class NoSidecar(FakeSidecar):
        def capture_us(self, rtp_ts):
            return None

    clock = Clock()
    sync = ss.StreamSync(NoSidecar(), clock)
    waits = run(sync, clock, main_late=0.020, second_late=0.050)
    assert max(waits["main"]) == 0.0 and max(waits["second"]) == 0.0


def test_off_it_only_measures():
    clock = Clock()
    sync = ss.StreamSync(FakeSidecar(), clock)
    sync.enabled = False
    waits = run(sync, clock, main_late=0.020, second_late=0.050)
    assert max(waits["main"]) == 0.0
    assert abs(sync.lags_ms()["apart"] - 30.0) < 1.0


def test_each_stream_s_delay_from_capture_to_screen():
    side = FakeSidecar()
    clock = Clock()
    sync = ss.StreamSync(side, clock)
    sync.enabled = False
    run(sync, clock, main_late=0.020, second_late=0.050)
    side.offset_s = -99.0  # camera clock − PC clock
    side.camera_s = 3.0
    lags = sync.lags_ms()
    assert abs(lags["main"] - 20.0) < 1.0 and abs(lags["second"] - 50.0) < 1.0


def test_the_sidecar_is_asked_only_while_camera_2_plays():
    side = FakeSidecar()
    clock = Clock()
    sync = ss.StreamSync(side, clock)
    sync.camera_host = "192.168.1.127"
    run(sync, clock, main_late=0.02, second_late=0.02, frames=3)
    assert "192.168.1.127" in side.watched
    clock.t += 10
    sync.delay("main", 0, clock.t)
    assert side.watched[-1] == ""


def test_the_sidecar_reads_frame_times_and_the_clock_exchange():
    clock = Clock()
    side = ss.Sidecar(clock)
    frame = struct.pack(
        ">IBBBBIIQQHHQQ", ss.SIDECAR_MAGIC, 1, 2, 0, 6, 1, 12345, 7, 5_000_100, 10, 11, 5_000_000, 5_000_200
    )
    side.take(frame, 100.0)
    assert side.capture_us(12345) == 5_000_000 and side.live
    t1 = int(99.998 * 1e6)
    sync = struct.pack(">IBBxxQQQ", ss.SIDECAR_MAGIC, 1, 4, t1, 5_000_000, 5_000_010)
    side.take(sync, 100.0)
    assert abs(side.offset_s - (5.000005 - 99.999)) < 1e-6 and side.rtt_ms == 2.0
    side.take(b"junk" * 10, 100.0)  # not the sidecar's: nothing


def test_an_ipv6_way_or_a_mapped_address():
    side = ss.Sidecar(Clock(), sock_factory=lambda: (_ for _ in ()).throw(OSError()))
    side.watch("::ffff:10.0.0.5")
    assert side._host == "10.0.0.5"
    side.watch("2001:db8::1")
    assert side._host == ""


def test_a_frame_after_its_moment_counts_by_when_it_is_really_shown():
    """A frame due in the past is shown at once: its delay is up to now, never «−450 мс» before it was captured."""
    side = FakeSidecar()
    clock = Clock()
    sync = ss.StreamSync(side, clock)
    sync.enabled = False
    for n in range(60):
        clock.t = 99.0 + 1.0 + n * 0.033333 + 0.040
        sync.delay("main", n * 3000, clock.t - 0.5)
    side.offset_s, side.camera_s = -99.0, 3.0
    assert abs(sync.lags_ms()["main"] - 40.0) < 1.0
