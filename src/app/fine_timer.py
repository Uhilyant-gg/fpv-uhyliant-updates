"""Precise waits for the control frames and the video pacer (code audit 2.1.26, D1/D2).

Windows wakes a waiting thread on its timer tick, 15.6 ms by default: ``Event.wait(0.005)`` measured 15.9 ms and a
condition's or a socket's timeout rounds up the same way, so the 20-ms control frames went out ~15 / 31 ms apart.
``time.sleep`` is precise to ~1 ms (a high-resolution timer since Python 3.11), and ``timeBeginPeriod(1)`` makes every
other wait of the process (socket timeouts, Qt's timers) 1-ms grained too. Measured on the owner's PC: ``Event.wait(5 ms)``
15.9 ms before, 5.1 ms after; ``time.sleep(5 ms)`` 5.5 ms.

Deadlines are on ``time.perf_counter``: before Python 3.13 ``time.monotonic`` on Windows is GetTickCount64 and moves
in 15.6-ms steps, so a 5-ms sleep "until monotonic reaches X" lasted a whole tick (verify on Python 3.11, 2026-12-16:
the copy frame 16.2 ms after its frame).
"""

from __future__ import annotations

import atexit
import sys
import threading
import time

SLICE_S = 0.05  # the longest single sleep: a stop is seen within this
_state = {"on": False}
_lock = threading.Lock()


def enable(platform: str | None = None, winmm=None) -> bool:
    """Windows' timer at 1 ms for this process (once; given back at exit). True when it is on."""
    if (platform or sys.platform) != "win32":
        return False
    with _lock:
        if _state["on"]:
            return True
        try:
            if winmm is None:
                import ctypes

                winmm = ctypes.WinDLL("winmm")
            if winmm.timeBeginPeriod(1) != 0:  # TIMERR_NOERROR
                return False
        except (OSError, AttributeError):
            return False
        _state["on"] = True
        atexit.register(_disable, winmm)
        return True


def _disable(winmm):
    with _lock:
        if _state["on"]:
            _state["on"] = False
            try:
                winmm.timeEndPeriod(1)
            except (OSError, AttributeError):
                pass


# How long a thread that needs Python waits before the one that computes must let it in. Python's own 5 ms is waited by
# every single value QML reads from Python, and by every control frame: 24 values took 225 ms beside one busy thread, 62 ms
# with 1 ms (owner's PC, 2027-01-02). Never below 1 ms: Windows rounds that to no wait at all, and every waiting thread then
# burns a whole processor core.
SWITCH_S = 0.001


def share_python():
    """After enable(): without the 1-ms timer Windows makes a whole tick, 15.6 ms, of this wait as well."""
    sys.setswitchinterval(SWITCH_S)


def sleep_until(
    deadline: float, stop: threading.Event | None = None, clock=time.perf_counter, sleep=time.sleep
) -> bool:
    """Sleep until ``clock()`` reaches ``deadline`` with ``time.sleep`` (never an Event's tick-rounded timeout), in
    slices of at most SLICE_S so a ``stop`` is seen soon. True when ``stop`` was set."""
    while True:
        if stop is not None and stop.is_set():
            return True
        left = deadline - clock()
        if left <= 0:
            return False
        sleep(min(left, SLICE_S))


THREAD_PRIORITY_HIGHEST = 2  # Windows: above every normal thread of the PC (the video's decoder, the screen), below
#                             TIME_CRITICAL, which could starve the station's own threads on a busy PC


def raise_this_thread(platform: str | None = None, kernel32=None) -> bool:
    """The calling thread above the PC's normal ones (owner 2026-12-16: «телеметрія має мати максимальний пріоритет і
    відвалюватись остання»): the control frames' thread is never held back by the video's decoder or the screen on a
    busy PC. Windows only (elsewhere a raise needs root); True when it took."""
    if (platform or sys.platform) != "win32":
        return False
    try:
        if kernel32 is None:
            import ctypes

            # The types are a must: without them the thread's handle was cut to 32 bits, Windows refused it (error 6) and
            # the controls flew at the normal priority from 2.1.32 to 2.1.52 (found 2026-12-25).
            kernel32 = ctypes.WinDLL("kernel32")
            kernel32.GetCurrentThread.restype = ctypes.c_void_p
            kernel32.SetThreadPriority.argtypes = [ctypes.c_void_p, ctypes.c_int]
        return bool(kernel32.SetThreadPriority(kernel32.GetCurrentThread(), THREAD_PRIORITY_HIGHEST))
    except (OSError, AttributeError):
        return False
