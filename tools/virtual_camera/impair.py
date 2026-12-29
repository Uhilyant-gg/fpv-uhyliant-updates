"""A bad radio link on purpose: packet loss, delay and jitter for the video and the control path.

Every packet the virtual camera sends (video) or passes between the station and the agent (control) goes through
a Link. loss = % of packets dropped at random, delay = ms added to every packet, jitter = ± ms at random on top.
"""

from __future__ import annotations

import heapq
import itertools
import random
import threading
import time


class Link:
    def __init__(self, name: str, loss=0.0, delay_ms=0.0, jitter_ms=0.0, rng=None):
        self.name = name
        self.loss, self.delay_ms, self.jitter_ms = float(loss), float(delay_ms), float(jitter_ms)
        # A recorded link played on top (starlink.Player): (loss %, delay ms, ± jitter ms). What is set by hand, by a
        # scenario or by a cut stays its own: the worse loss of the two counts, the delays add up.
        self.played = (0.0, 0.0, 0.0)
        self.passed = self.dropped = 0
        self._rng = rng or random.Random()
        self._queue: list = []
        self._order = itertools.count()
        self._wake = threading.Condition()
        self._thread = None

    def set(self, loss=None, delay_ms=None, jitter_ms=None):
        if loss is not None:
            self.loss = max(0.0, min(100.0, float(loss)))
        if delay_ms is not None:
            self.delay_ms = max(0.0, float(delay_ms))
        if jitter_ms is not None:
            self.jitter_ms = max(0.0, float(jitter_ms))

    def describe(self) -> str:
        return f"{self.name}: втрати {self.loss:g} %, затримка {self.delay_ms:g} мс, тремтіння ±{self.jitter_ms:g} мс"

    def send(self, send, *args):
        """Calls send(*args) now, later or never, as the link says. Never raises."""
        more_loss, more_delay, more_jitter = self.played
        loss, jitter = max(self.loss, more_loss), max(self.jitter_ms, more_jitter)
        if loss and self._rng.random() * 100 < loss:
            self.dropped += 1
            return
        self.passed += 1
        wait = self.delay_ms + more_delay + (self._rng.uniform(-jitter, jitter) if jitter else 0.0)
        if wait <= 0:
            _call(send, args)
            return
        with self._wake:
            heapq.heappush(self._queue, (time.monotonic() + wait / 1000, next(self._order), send, args))
            if self._thread is None:
                self._thread = threading.Thread(target=self._run, name=f"link-{self.name}", daemon=True)
                self._thread.start()
            self._wake.notify()

    def _run(self):
        while True:
            with self._wake:
                while not self._queue:
                    self._wake.wait()
                at, _, send, args = self._queue[0]
                left = at - time.monotonic()
                if left > 0:
                    self._wake.wait(left)
                    continue
                heapq.heappop(self._queue)
            _call(send, args)


def _call(send, args):
    try:
        send(*args)
    except OSError:
        pass
