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

``stacks`` is for the third way: a watching thread that looks where the screen's thread stands holds its frame. When that
function returns meanwhile, everything its variables held last dies in the watching thread. An object with a timer of its own
connected to its own method then stops the station for good: its end waits for Python's lock, the screen's thread, which
has that lock, waits in ``connect`` for Qt's (2026-12-29, reproduced with gui_stall and gui_offload; the guard of the recorders and
``freed_on_screen`` do not help there). So nobody but ``stacks`` asks for other threads' frames.
"""

from __future__ import annotations

import gc
import linecache
import sys
import threading
from collections import deque

from PySide6.QtCore import QObject, QTimer

CHECK_MS = 100  # how often the counts are looked at: a gen-0 collection takes well under 1 ms


_installed = 0  # collectors that run now: without one nobody would let the kept objects go
_kept: deque = deque()  # objects whose last reference ended in a worker, until the main thread lets them go
_looked: deque = deque()  # lists of the frames a watching thread has looked at, emptied by the main thread only
_look = threading.Lock()  # one look at a time, and none half done when close() empties the list
_closed = False


def freed_on_screen(cls):
    """Class decorator for a QObject that its own worker threads hold: it dies on the main thread, never in a worker."""
    current, screen = threading.get_ident, threading.main_thread().ident  # still there when Python is closing

    def __del__(self):
        # Python calls this once per object: kept here, it is really gone when the main thread drops it (tick).
        if _installed and current() != screen:
            _kept.append(self)

    cls.__del__ = __del__
    return cls


def _frame_of(ident):
    """The frame a thread stands in now, or None. One call into C, so that no other thread runs between taking all the frames
    and letting the rest of them go: none of those can end here. (Kept, each look would hold the decoder's picture too.)"""
    return next(map(dict.get, iter(sys._current_frames, None), (ident,)))


def _stack(held, depth):
    """[(file, line, function)] from the last frame in ``held`` outwards. A frame goes into ``held`` before anything
    else touches it and never into a variable: a variable of the watching thread could be the last to hold it."""
    out = []
    while held[-1] is not None and (depth is None or len(out) < depth):
        code = held[-1].f_code
        linecache.lazycache(code.co_filename, held[-1].f_globals)  # as traceback does: the text of the line
        out.append((code.co_filename, held[-1].f_lineno, code.co_name))
        held.append(held[-1].f_back)
    out.reverse()
    return out


def stacks(only=None, depth=None) -> dict:
    """{thread: [(file, line, function)], outermost first} of every running thread, or of the thread ``only`` (missing when it
    does not run); the innermost ``depth`` lines. The frames looked at are let go by the main thread (tick), so until then
    everything their functions held stays: whoever looks often while the main thread stands looks ever more rarely.
    {} after close()."""
    with _look:
        if _closed:
            return {}
        held: list = []
        try:
            if only is None:
                held.append(sys._current_frames())
                idents = list(held[0])
            else:
                idents = [only]
            found = {}
            for ident in idents:
                held.append(_frame_of(ident) if only is not None else held[0][ident])
                if held[-1] is not None:
                    found[ident] = _stack(held, depth)
            return found
        finally:
            if _installed:
                _looked.append(held)
            else:
                held.clear()  # no collector: nobody would empty it


def close() -> None:
    """On the main thread when its event loop is over (no tick comes any more): no more looks, and what the last ones hold
    is let go. Otherwise main()'s own variables, the whole station, would outlive the Qt application."""
    global _closed
    with _look:
        _closed = True
    while _looked:
        _looked.popleft().clear()


def generation_due(counts, thresholds) -> int | None:
    """The oldest generation Python's own automatic collection would collect now; None: nothing is due."""
    if thresholds[0] <= 0 or counts[0] <= thresholds[0]:
        return None
    if counts[1] >= thresholds[1]:
        return 2 if counts[2] >= thresholds[2] else 1
    return 0


class MainThreadGc(QObject):
    def __init__(self, parent=None, interval_ms=CHECK_MS):
        global _installed, _closed
        super().__init__(parent)
        _installed += 1
        _closed = False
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
        while _looked:
            _looked.popleft().clear()  # emptied here: the watching thread may still hold the list itself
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
