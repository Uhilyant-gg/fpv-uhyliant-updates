"""Code audit 2.1.26 (D1/D2): precise waits for the control frames and the video pacer."""

import statistics
import sys
import threading
import time

import pytest

import fine_timer


def test_sleep_until_reaches_the_deadline_in_slices_and_sees_a_stop():
    now, slept = [0.0], []

    def sleep(s):
        slept.append(s)
        now[0] += s

    assert fine_timer.sleep_until(0.12, clock=lambda: now[0], sleep=sleep) is False
    assert now[0] == pytest.approx(0.12) and max(slept) <= fine_timer.SLICE_S
    stop = threading.Event()
    stop.set()
    assert fine_timer.sleep_until(10.0, stop, clock=lambda: now[0], sleep=sleep) is True


def test_windows_timer_is_set_once_and_only_on_windows(monkeypatch):
    calls = []

    class Winmm:
        def timeBeginPeriod(self, ms):  # noqa: N802 - the Windows name
            calls.append(ms)
            return 0

        def timeEndPeriod(self, ms):  # noqa: N802
            calls.append(-ms)
            return 0

    monkeypatch.setattr(fine_timer, "_state", {"on": False})
    monkeypatch.setattr(fine_timer.atexit, "register", lambda *a: None)
    assert fine_timer.enable("linux", Winmm()) is False and calls == []
    winmm = Winmm()
    assert fine_timer.enable("win32", winmm) and fine_timer.enable("win32", winmm)
    assert calls == [1], "once per process"
    fine_timer._disable(winmm)
    assert calls == [1, -1]


def test_threads_share_python_every_millisecond():
    before = sys.getswitchinterval()
    try:
        fine_timer.share_python()
        assert sys.getswitchinterval() == pytest.approx(0.001)
    finally:
        sys.setswitchinterval(before)


def test_control_frames_go_every_20_ms_and_their_copy_5_ms_later(monkeypatch):
    """The frames' own timing (D1): Event.wait rounded 5 ms up to 15.9 ms and 20 ms to 31 ms on Windows.

    time.monotonic is made as coarse as on Windows before Python 3.13 (GetTickCount64, 15.6-ms steps; the station and CI
    run 3.11): the loop must not time itself by it (verify 2026-12-16: the copy 16.2 ms after, on 3.11 only)."""
    from camera_agent import ControlLoop

    real, monotonic = time.perf_counter, time.monotonic

    def coarse():
        return real() // 0.015625 * 0.015625

    monkeypatch.setattr(time, "monotonic", coarse)
    # Defaults bound at import (sleep_until's clock) are made just as coarse.
    defaults = tuple(coarse if d is monotonic else d for d in fine_timer.sleep_until.__defaults__)
    monkeypatch.setattr(fine_timer.sleep_until, "__defaults__", defaults)

    ticks, copies = [], []

    class Agent:
        def tick(self):
            ticks.append(time.perf_counter())

        def copy(self):
            copies.append(time.perf_counter())

    agent = Agent()
    loop = ControlLoop(agent.tick, agent.copy, every_s=0.02, copy_s=0.005)
    loop.start()
    time.sleep(0.75)
    loop.stop()
    time.sleep(0.05)
    assert len(ticks) >= 25
    gaps = [b - a for a, b in zip(ticks, ticks[1:])]
    delays = [c - t for t, c in zip(ticks, copies)]
    span = (ticks[-1] - ticks[0]) / (len(ticks) - 1)
    assert 0.018 <= span <= 0.023, f"drift-free: {span * 1000:.1f} ms a frame"
    assert statistics.median(gaps) < 0.025, f"{statistics.median(gaps) * 1000:.1f} ms"
    assert statistics.median(delays) < 0.010, f"the copy {statistics.median(delays) * 1000:.1f} ms after"


@pytest.mark.skipif(sys.platform != "win32", reason="Windows' timer tick")
def test_windows_timer_is_on_in_the_station():
    assert fine_timer.enable()


def test_the_control_thread_is_raised_on_windows_only():
    calls = []

    class Kernel:
        def GetCurrentThread(self):  # noqa: N802 - Windows' name
            return "this"

        def SetThreadPriority(self, thread, level):  # noqa: N802
            calls.append((thread, level))
            return 1

    assert fine_timer.raise_this_thread("win32", Kernel())
    assert calls == [("this", fine_timer.THREAD_PRIORITY_HIGHEST)]
    assert not fine_timer.raise_this_thread("linux", Kernel()) and len(calls) == 1
