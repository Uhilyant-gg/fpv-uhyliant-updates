"""A background thread's start on a PC whose memory runs out.

``Thread.start()`` raises there («can't start new thread»). Out of a slot called by QML the error ends the whole QML
handler: on «Почати політ» everything after that line was skipped (the flight controller's data, the PC's network, the
alerts), and the job's «busy» flag stayed set, so that job never ran again in the flight.

``start(thread)`` never raises that: a thread Windows refuses is tried again every RETRY_MS by the screen's thread until
it starts, as a slow start; the reason goes to job_faults. Only for work that looks at the state when it runs (loops,
reads for the screen). Memory may come back minutes later, with the drone armed, another camera or another pilot.

``start(thread, refused)`` is for a job decided by the state of now (an agent's start, a search on the camera's ports,
a note on the camera): refused, it is never run. ``refused()`` is called by the screen's thread in RETRY_MS and tells
the job's usual failure, so the station decides anew. Work the flight can do without (the recorder) guards itself.

``Thread.start()`` returns only after the new thread ran its first lines, and a busy new thread then keeps Python's lock
for 5 ms or longer: «Почати політ» starts 12 threads, 30–130 ms of the screen's thread went there. ``lets_go`` makes a
thread started by the screen's thread give the lock back first.
"""

from __future__ import annotations

import threading
import time

import job_faults

RETRY_MS = 500
LET_GO_S = 0.001
TURN_S = 0.02  # a thread waits at most this long for the one started before it (that one may never have started)
# Threads that steer: what sends the sticks, the camera agent's and the flight controller's sessions, the radio's reader.
CONTROLS = frozenset({"control", "camera-agent", "fc-agent", "fc-link", "radio"})
NO_THREAD = (RuntimeError, MemoryError)  # what Thread.start() raises when there is no memory for a new thread

_pending: set = set()  # threads Windows refused, waiting for their next try


_again = None
_before = threading.Event()  # the thread the screen's thread started last has begun its work
_before.set()


def _later(call) -> bool:
    """``call`` in RETRY_MS, by the screen's thread: a worker that was refused a thread has no timers of its own.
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

            def wait(self, call):
                QTimer.singleShot(RETRY_MS, call)

        _again = Again()
        _again.moveToThread(app.thread())
        _again.asked.connect(_again.wait, Qt.ConnectionType.QueuedConnection)
    _again.asked.emit(call)
    return True


def _again_if_wanted(thread) -> None:
    if thread in _pending:  # else join() gave it up
        _try(thread)


def lets_go(thread: threading.Thread) -> threading.Thread:
    """Before its start: started by the screen's thread, it gives Python's lock back for LET_GO_S, then works.
    They begin in the order they were started: Windows wakes two sleepers as it likes. CONTROLS are outside that order:
    they wait for no other thread and none waits for them."""
    global _before
    if threading.current_thread() is threading.main_thread() and "run" not in vars(thread):
        run = thread.run
        before, begun = None, threading.Event()
        if thread.name not in CONTROLS:
            before, _before = _before, begun

        def soon():
            del thread.run  # its own again
            time.sleep(LET_GO_S)
            if before is not None:
                before.wait(TURN_S)
            begun.set()
            run()

        thread.run = soon
    return thread


def _try(thread, refused=None) -> None:
    lets_go(thread)
    try:
        thread.start()
    except NO_THREAD as error:
        if thread.ident is None:  # else it runs: the memory ended just after its start
            job_faults.note(thread.name, error)
            if refused is not None:
                if not _later(refused):
                    refused()
                return
            _pending.add(thread)
            if _later(lambda: _again_if_wanted(thread)):
                return
            _pending.discard(thread)
            raise
    _pending.discard(thread)


def start(thread: threading.Thread, refused=None) -> threading.Thread:
    """Start it now, or as soon as Windows gives a thread; with ``refused``: now or never."""
    _try(thread, refused)
    return thread


def up(thread) -> bool:
    """It runs, or waits for its start: no second one is needed."""
    return thread is not None and (thread in _pending or thread.is_alive())


def join(thread, timeout=None) -> None:
    """Wait for its end; one that has not started yet never will."""
    _pending.discard(thread)
    if thread.ident is not None:
        thread.join(timeout)
