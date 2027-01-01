"""Work handed off the screen's thread without starting a thread each time.

Bench 2026-12-10 (2.1.15): ``wireguard_hub.netLook`` started a new thread every 2 s from a screen timer, and
``Thread.start()`` waits until the new thread runs: once that wait took 482 ms and the screen stood with it. A
``Worker`` is ONE long-lived thread fed by a queue: ``submit()`` only puts the job in (never waits), the thread is
started once, the first time.

A job that never ends (audit 2.1.48, L18: a sleeping disk, a driver, a name lookup) used to stop its queue until the
station was restarted, without a word. One watching thread for all workers looks every few seconds: a job that has run
longer than its worker's ``limit_s`` is written down with the place where it stands (job_faults), its owner is told
(``gave_up``), and a new thread goes on with the queue. The stuck thread, should it ever come back, takes no more jobs.
"""

from __future__ import annotations

import _thread
import queue
import threading
import time
import weakref
from typing import Callable

import job_faults
import thread_start

LIMIT_S = 180.0  # far over the longest honest job (network answers have time limits of seconds)
LOOK_S = 5.0
REPLACED_MAX = 5  # threads given up per worker: a job that hangs every time must not gather threads for ever


class JobStuck(RuntimeError):
    """A background job ran longer than its worker allows."""


def spawn(job: Callable[[], object]) -> None:
    """A thread of its own for one long job, started without waiting until it runs (``Thread.start()`` waits, see above):
    for the screen's thread on a busy PC."""
    _thread.start_new_thread(job, ())


class Worker:
    """One daemon thread that runs the jobs given to ``submit`` one after another.

    ``limit_s`` None: never watched (a job that may honestly take many minutes)."""

    def __init__(self, name: str, limit_s: float | None = LIMIT_S):
        self._name = name
        self._limit = limit_s
        self._jobs: queue.SimpleQueue = queue.SimpleQueue()
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._running = None  # (the thread, since when, gave_up) of the job that runs now
        self._replaced = 0

    def submit(self, job: Callable[[], object], gave_up: Callable[[], object] | None = None) -> None:
        """Run ``job()`` in the worker's thread; returns at once. An exception in a job ends only that job.
        ``gave_up()`` is called (from the watching thread) when the job hangs: the caller's «busy» flag goes."""
        self._jobs.put((job, gave_up))
        if self._thread is None:
            with self._lock:
                if self._thread is None:
                    self._start()
                    if self._limit is not None:
                        _WATCH.add(self, self._limit)

    def _start(self):
        self._thread = threading.Thread(target=self._run, name=self._name, daemon=True)
        thread_start.start(self._thread)

    def _run(self):
        me = threading.current_thread()
        while True:
            job, gave_up = self._jobs.get()
            with self._lock:
                self._running = (me, time.monotonic(), gave_up)
            try:
                job()
            except Exception as error:  # noqa: BLE001 - the next job still runs; the reason is kept (job_faults)
                job_faults.note(self._name, error)
            job = gave_up = None  # nothing of a finished job is held while waiting for the next
            with self._lock:
                if self._thread is not me:
                    return  # given up meanwhile: another thread has the queue
                self._running = None

    def look(self) -> None:
        """The watching thread: is the job that runs now stuck?"""
        with self._lock:
            if self._running is None or time.monotonic() - self._running[1] < self._limit:
                return
            stuck, since, gave_up = self._running
            self._running = None
            if self._replaced < REPLACED_MAX:
                self._replaced += 1
                self._start()
        place = ""
        try:
            from main_thread_gc import stacks

            for path, line, name in stacks(stuck.ident, 1).get(stuck.ident, ()):
                place = f" ({path.replace(chr(92), '/').rsplit('/', 1)[-1]}:{line} {name})"
        except ImportError:
            pass  # a tool without Qt: the job is named, not the place
        job_faults.note(self._name, JobStuck(f"stuck for {round(time.monotonic() - since)} s{place}"))
        if gave_up is not None:
            try:
                gave_up()
            except Exception as error:  # noqa: BLE001 - its owner may be gone
                job_faults.note(self._name, error)


class _Watch:
    """One thread looks at every worker there is; it starts with the first one."""

    def __init__(self):
        self._workers: weakref.WeakSet = weakref.WeakSet()
        self._lock = threading.Lock()
        self._wake = threading.Event()
        self._every = LOOK_S
        self._thread = None

    def add(self, worker, limit_s):
        with self._lock:
            self._workers.add(worker)
            self._every = min(self._every, max(0.05, limit_s / 4))
            if self._thread is None:
                self._thread = threading.Thread(target=self._run, name="worker-watch", daemon=True)
                thread_start.start(self._thread)
        self._wake.set()

    def _run(self):
        while True:
            self._wake.wait(self._every)
            self._wake.clear()
            with self._lock:
                workers = list(self._workers)
            for worker in workers:
                worker.look()
            del workers


_WATCH = _Watch()
