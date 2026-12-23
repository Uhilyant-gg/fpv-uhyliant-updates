"""Work handed off the screen's thread without starting a thread each time.

Bench 2026-12-10 (2.1.15): ``wireguard_hub.netLook`` started a new thread every 2 s from a screen timer, and
``Thread.start()`` waits until the new thread runs: once that wait took 482 ms and the screen stood with it. A
``Worker`` is ONE long-lived thread fed by a queue: ``submit()`` only puts the job in (never waits), the thread is
started once, the first time.
"""

from __future__ import annotations

import queue
import threading

import job_faults
from typing import Callable


class Worker:
    """One daemon thread that runs the jobs given to ``submit`` one after another."""

    def __init__(self, name: str):
        self._name = name
        self._jobs: queue.SimpleQueue = queue.SimpleQueue()
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None

    def submit(self, job: Callable[[], object]) -> None:
        """Run ``job()`` in the worker's thread; returns at once. An exception in a job ends only that job."""
        self._jobs.put(job)
        if self._thread is None:
            with self._lock:
                if self._thread is None:
                    self._thread = threading.Thread(target=self._run, name=self._name, daemon=True)
                    self._thread.start()

    def _run(self):
        while True:
            job = self._jobs.get()
            try:
                job()
            except Exception as error:  # noqa: BLE001 - the next job still runs; the reason is kept (job_faults)
                job_faults.note(self._name, error)
