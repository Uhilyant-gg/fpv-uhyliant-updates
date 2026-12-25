"""A recorder is a Qt object of the screen's thread whose work runs in threads of its own. Python destroys an object where
its last reference goes, and that used to be the recorder's thread, which ends a moment after the screen has let go: 17 to 24 of
40 records of 2.1.53 (measured 2026-12-25). Qt forbids that: an event on its way to the object can then reach freed memory
and end the whole station. So a recorder is kept here until its threads are gone, and let go on the screen's thread."""

from __future__ import annotations

import threading
from typing import Callable

from PySide6.QtCore import QObject, QTimer

import gui_offload
import job_faults

_LOOK_MS = 50
_LOOK_SLOW_MS = 1000  # a thread that hangs in a driver may never end; then its recorder is never destroyed either

_kept: set = set()


class _Count:
    """Of the threads that run now. Not a part of the recorder: the thread may touch it after letting the recorder go."""

    def __init__(self):
        self.lock = threading.Lock()
        self.running = 0


def _shell(box, count, name):
    try:
        box.pop()()  # taken out of the box, so that nothing here holds the recorder when it returns
    except Exception as error:  # noqa: BLE001 - only this job ends; the reason is kept
        job_faults.note(name, error)
    with count.lock:
        count.running -= 1


class ThreadedRecorder(QObject):
    """The base of both recorders. The one that made it calls ``_let_go()`` on the screen's thread when it is over."""

    def __init__(self):
        super().__init__()
        self._count = _Count()
        self._looks = 0

    def _in_thread(self, job: Callable[[], object], name: str) -> None:
        """Run ``job`` in a thread of its own; never waits for it to start."""
        _kept.add(self)
        count = self._count
        with count.lock:
            count.running += 1
        box = [job]
        del job
        gui_offload.spawn(lambda: _shell(box, count, name))

    def _busy(self) -> bool:
        with self._count.lock:
            return self._count.running > 0

    def _let_go(self) -> None:
        if self._busy():
            self._looks += 1
            QTimer.singleShot(_LOOK_MS if self._looks < 100 else _LOOK_SLOW_MS, self._let_go)
        else:
            _kept.discard(self)
