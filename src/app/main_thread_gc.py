"""Python's cycle collection only on the screen's (Qt main) thread.

Automatic collection runs in whichever thread allocates next: a worker (the agent's FC thread, a search, a video
decoder). A Qt object left in a reference cycle (a CameraAgent and its QTimers: bound-method connections are cycles)
is then destroyed in that worker. Qt cannot stop the object's timers from there («QObject::killTimer: Timers cannot be
stopped from another thread»), they stay registered on the main thread, and its next event loop delivers a timer to a
deleted object: a segfault. CI's virtual-camera e2e died this way 4 times on 2026-12-17 (exit 139 in agent_ask's
processEvents, right after those two Qt warnings); the unit tests had the same crash on 2026-12-07 and 2026-12-16
(conftest turns automatic collection off for them).

Here automatic collection is off and a main-thread timer collects the generations Python itself would have
(gen 0 over its threshold, gen 1 / 2 when theirs are reached too). Worker threads never collect.

``freed_on_screen`` is for the other way a Qt object dies in a worker: without a cycle, when the worker's own reference
is the last one. PySide then takes the Python side away at once and leaves the C++ side for the main thread; a queued
signal that the main thread is just delivering finds no Python object and reads address 8 inside
``PyObject_GetAttrString``: the station is gone (trial 2.1.54-rc4 on a slow PC, 2026-12-28, python311.dll+0x311ca: the
video player of decode_probe, dropped while its decoder was still opening).
"""

from __future__ import annotations

import gc
import threading
from collections import deque

from PySide6.QtCore import QObject, QTimer

CHECK_MS = 100  # how often the counts are looked at: a gen-0 collection takes well under 1 ms


_installed = 0  # collectors that run now: without one nobody would let the kept objects go
_kept: deque = deque()  # objects whose last reference ended in a worker, until the main thread lets them go


def freed_on_screen(cls):
    """Class decorator for a QObject that its own worker threads hold: it dies on the main thread, never in a worker."""
    current, screen = threading.get_ident, threading.main_thread().ident  # still there when Python is closing

    def __del__(self):
        # Python calls this once per object: kept here, it is really gone when the main thread drops it (tick).
        if _installed and current() != screen:
            _kept.append(self)

    cls.__del__ = __del__
    return cls


def generation_due(counts, thresholds) -> int | None:
    """The oldest generation Python's own automatic collection would collect now; None: nothing is due."""
    if thresholds[0] <= 0 or counts[0] <= thresholds[0]:
        return None
    if counts[1] >= thresholds[1]:
        return 2 if counts[2] >= thresholds[2] else 1
    return 0


class MainThreadGc(QObject):
    def __init__(self, parent=None, interval_ms=CHECK_MS):
        global _installed
        super().__init__(parent)
        _installed += 1
        self._thresholds = gc.get_threshold()
        self.collections = 0
        self._was_enabled = gc.isenabled()
        gc.disable()
        self._timer = QTimer(self)
        self._timer.setInterval(interval_ms)
        self._timer.timeout.connect(self.tick)
        self._timer.start()

    def tick(self) -> int | None:
        """Collects what is due; on any other thread nothing (the point is that only this thread collects)."""
        if threading.current_thread() is not threading.main_thread():
            return None
        while _kept:
            _kept.popleft()  # the last reference: gone here, together with the signals still on their way to it
        generation = generation_due(gc.get_count(), self._thresholds)
        if generation is not None:
            gc.collect(generation)
            self.collections += 1
        return generation

    def stop(self):
        """Automatic collection as it was before (tests)."""
        global _installed
        self._timer.stop()
        _installed -= 1
        if self._was_enabled:
            gc.enable()


def install(app=None) -> MainThreadGc:
    """Called once on the main thread right after the Qt application exists; the object lives with ``app``."""
    if threading.current_thread() is not threading.main_thread():
        raise RuntimeError("main_thread_gc.install must run on the main thread")
    return MainThreadGc(app)
