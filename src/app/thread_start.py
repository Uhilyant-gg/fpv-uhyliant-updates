"""A background thread's start on a PC whose memory runs out.

``Thread.start()`` raises there («can't start new thread»). Out of a slot called by QML the error ends the whole QML
handler: on «Почати політ» everything after that line was skipped (the flight controller's data, the PC's network, the
alerts), and the job's «busy» flag stayed set, so that job never ran again in the flight.

``start(thread)`` never raises that: a thread Windows refuses is tried again every RETRY_MS by the screen's thread until
it starts, as a slow start; the reason goes to job_faults. Work the flight can do without (the recorder) guards itself.
"""

from __future__ import annotations

import threading

import job_faults

RETRY_MS = 500
NO_THREAD = (RuntimeError, MemoryError)  # what Thread.start() raises when there is no memory for a new thread

_pending: set = set()  # threads Windows refused, waiting for their next try


_again = None


def _later(thread) -> bool:
    """Another try in RETRY_MS, by the screen's thread: a worker that was refused a thread has no timers of its own.
    False: no Qt here (the tools use some of these modules without it), nobody to try again."""
    global _again
    try:
        from PySide6.QtCore import QCoreApplication, QObject, Qt, QTimer, Signal
    except ImportError:
        return False
    app = QCoreApplication.instance()
    if app is None:
        return False
    if _again is None:

        class Again(QObject):
            asked = Signal(object)

            def wait(self, waiting):
                QTimer.singleShot(RETRY_MS, lambda: _try(waiting) if waiting in _pending else None)

        _again = Again()
        _again.moveToThread(app.thread())
        _again.asked.connect(_again.wait, Qt.ConnectionType.QueuedConnection)
    _again.asked.emit(thread)
    return True


def _try(thread) -> None:
    try:
        thread.start()
    except NO_THREAD as error:
        if thread.ident is None:  # else it runs: the memory ended just after its start
            _pending.add(thread)
            job_faults.note(thread.name, error)
            if _later(thread):
                return
            _pending.discard(thread)
            raise
    _pending.discard(thread)


def start(thread: threading.Thread) -> threading.Thread:
    """Start it now, or as soon as Windows gives a thread."""
    _try(thread)
    return thread


def up(thread) -> bool:
    """It runs, or waits for its start: no second one is needed."""
    return thread is not None and (thread in _pending or thread.is_alive())


def join(thread, timeout=None) -> None:
    """Wait for its end; one that has not started yet never will."""
    _pending.discard(thread)
    if thread.ident is not None:
        thread.join(timeout)
