"""The station's SSH work spaced out on a camera that has just booted.

Owner's SSC30KQ, 2026-12-09 17:17:54–58: about 46 s after power-on, its CPU at 100 %, the station fired some 20
commands and 16 logins in 4 s (preparation, features, guard, picture-in-picture, the agent's start) and the camera hung
(watchdog reset). While a camera is young (its uptime below YOUNG_S) every login and command to it waits its turn: one at
a time, at least GAP_S between their starts. The uptime is learnt from the agent's status (2×/s), the black box and,
when nothing told it lately, one `cut /proc/uptime` right after a login.

The steps that bring the controls up (and the video's address) go first (``first``): while they last, the side questions
wait. Bench 2.1.53: the agent's start took turns with a dozen of them, and the controls came 12–15 s after the picture.

Only worker threads wait: the GUI thread is never held up here.
"""

from __future__ import annotations

import threading
import time

YOUNG_S = 120.0  # a camera booted less than this ago is young
GAP_S = 0.5  # between two logins or commands on a young camera
FRESH_S = 30.0  # an uptime heard this recently needs no look of its own
FIRST_MAX_S = 15.0  # the side questions wait no longer than this for one piece of the first work (a login that hangs)
UPTIME_COMMAND = "cut -d. -f1 /proc/uptime"

_lock = threading.Lock()
_booted: dict[str, float] = {}  # host → clock() of its boot
_heard: dict[str, float] = {}  # host → clock() its uptime was last heard
_free = threading.Condition(_lock)
_running: set[str] = set()  # hosts with a login or command going on (or waiting out its gap)
_first: dict[str, list] = {}  # host → the pieces of first work going on (class first)
_mine = threading.local()  # .hosts: the hosts this thread does first work on
_last: dict[str, float] = {}  # host → clock() of the last start of a login or command
clock = time.monotonic
sleep = time.sleep


def note_uptime(host: str, seconds) -> None:
    """The camera at host has been up this many seconds (the agent's status, the black box, a login's look)."""
    try:
        seconds = float(seconds)
    except (TypeError, ValueError):
        return
    if not host or seconds < 0:
        return
    now = clock()
    with _lock:
        _booted[host] = now - seconds
        _heard[host] = now


def booted_all() -> dict[str, float]:
    """host → clock() of its boot, as last told (camera_blackbox sees a restart no agent told: the boot moved on)."""
    with _lock:
        return dict(_booted)


def needs_look(host: str) -> bool:
    """Nothing told the camera's uptime lately: a login reads it once."""
    with _lock:
        return clock() - _heard.get(host, -1e9) > FRESH_S


def young(host: str) -> bool:
    with _lock:
        booted = _booted.get(host)
    return booted is not None and clock() - booted < YOUNG_S


class first:
    """with first(host): this thread's logins and commands there go before every other thread's (on a young camera; a
    settled one has no turns). The spacing stays. ``end()``: done before the block is."""

    def __init__(self, host: str):
        self.host = host
        self.until = None

    def __enter__(self):
        with _free:
            self.until = clock() + FIRST_MAX_S
            _first.setdefault(self.host, []).append(self)
        _mine.hosts = getattr(_mine, "hosts", ()) + (self.host,)
        return self

    def end(self):
        if self.until is None:
            return
        self.until = None
        hosts = list(getattr(_mine, "hosts", ()))
        if self.host in hosts:
            hosts.remove(self.host)
        _mine.hosts = tuple(hosts)
        with _free:
            _first[self.host].remove(self)
            _free.notify_all()

    def __exit__(self, *exc):
        self.end()
        return False


class turn:
    """with turn(host): one login or command, spaced on a young camera (a no-op otherwise and on the GUI thread)."""

    def __init__(self, host: str):
        self.host = host
        self.held = False

    def _must_wait(self, mine) -> bool:
        if self.host in _running:
            return True
        return not mine and any(clock() < work.until for work in _first.get(self.host, ()))

    def __enter__(self):
        if not young(self.host) or threading.current_thread() is threading.main_thread():
            return self
        mine = self.host in getattr(_mine, "hosts", ())
        with _free:
            while self._must_wait(mine):
                _free.wait(0.25)  # looked at again by itself: first work that hangs runs out (FIRST_MAX_S)
            _running.add(self.host)
            self.held = True
            wait = GAP_S - (clock() - _last.get(self.host, -1e9))
        if wait > 0:
            sleep(wait)
        with _lock:
            _last[self.host] = clock()
        return self

    def __exit__(self, *exc):
        if self.held:
            self.held = False
            with _free:
                _running.discard(self.host)
                _free.notify_all()
        return False


def reset() -> None:
    """For the tests."""
    with _lock:
        _booted.clear()
        _heard.clear()
        _running.clear()
        _first.clear()
        _last.clear()
