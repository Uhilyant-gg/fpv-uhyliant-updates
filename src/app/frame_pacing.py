"""Even frame pacing for the flight video (owner, 2026-12-05: «максимально плавне відео … без ривків»).

The network and the decoder deliver frames unevenly: two frames close together, then a gap. Shown the moment they
are decoded, the picture stutters even when no frame is lost (one frame stays on screen twice, the next one is
skipped). So every frame gets a moment to be shown from its own time in the stream (the camera's clock), plus a
small buffer that follows how unevenly the frames arrive: 10 ms on a clean link, up to 30 ms on a shaky one. A
frame that comes later than its moment is shown at once (never held back further), the newest one wins when
several are due.

FramePacer is the clock arithmetic (no threads, tested on its own); Presenter is the thread that waits for each
frame's moment and hands the frame on.
"""

from __future__ import annotations

import threading
import time
from collections import deque

import thread_start

MIN_BUFFER_S = 0.010
MAX_BUFFER_S = 0.030
WINDOW_S = 2.0  # how far back the arrival times are looked at
JUMP_S = 1.0  # the stream's clock jumped (a new stream, the camera restarted): start over
QUEUE_MAX = 4  # frames waiting for their moment, at most (more: the oldest go)


class FramePacer:
    """When to show a frame: its stream time + the smallest network delay seen lately + the buffer."""

    def __init__(self, clock=time.monotonic, min_s=MIN_BUFFER_S, max_s=MAX_BUFFER_S, window_s=WINDOW_S):
        self._clock = clock
        self.min_s, self.max_s, self.window_s = min_s, max_s, window_s
        self._seen: deque = deque()  # (arrived, arrived − stream time)
        self.buffer_s = min_s

    def reset(self):
        self._seen.clear()
        self.buffer_s = self.min_s

    def due(self, media_time, now=None) -> float:
        """The monotonic moment to show the frame decoded ``now`` whose stream time is ``media_time`` (seconds);
        ``now`` when the frame has no stream time."""
        now = self._clock() if now is None else now
        if media_time is None:
            return now
        offset = now - float(media_time)
        if self._seen and abs(offset - min(o for _, o in self._seen)) > JUMP_S:
            self.reset()
        self._seen.append((now, offset))
        while self._seen and self._seen[0][0] < now - self.window_s:
            self._seen.popleft()
        base = min(o for _, o in self._seen)
        late = sorted(o - base for _, o in self._seen)
        # How late the frames come against the earliest: 95 of 100 fit into the buffer.
        self.buffer_s = min(self.max_s, max(self.min_s, late[int(0.95 * (len(late) - 1))]))
        return float(media_time) + base + self.buffer_s


class Presenter:
    """A thread that calls ``show(item)`` at each item's moment; when several are due at once, only the newest."""

    def __init__(self, show, clock=time.monotonic, sleep=time.sleep, name="video-pacer"):
        self._show, self._clock, self._sleep = show, clock, sleep
        self._queue: deque = deque()  # (due, item), in the order pushed
        self._wake = threading.Condition()
        self._stopped = False
        self.dropped = 0
        self._thread = threading.Thread(target=self._run, name=name, daemon=True)
        thread_start.start(self._thread)

    def push(self, due, item):
        with self._wake:
            self._queue.append((due, item))
            while len(self._queue) > QUEUE_MAX:
                self._queue.popleft()
                self.dropped += 1
            self._wake.notify()

    def flush(self):
        """The stream ended: its newest waiting frame is shown now (in the caller's thread), the rest dropped."""
        with self._wake:
            item = self._queue[-1][1] if self._queue else None
            self._queue.clear()
        if item is not None:
            self._show(item)

    def clear(self):
        with self._wake:
            self._queue.clear()

    def stop(self):
        with self._wake:
            self._stopped = True
            self._queue.clear()
            self._wake.notify()

    def _run(self):
        while True:
            with self._wake:
                while not self._queue and not self._stopped:
                    self._wake.wait()
                if self._stopped:
                    return
                due = self._queue[0][0]
            wait = due - self._clock()
            if wait > 0:
                # time.sleep is precise to ~1 ms (a high-resolution timer on Windows since Python 3.11), a
                # condition's timeout is not. A frame pushed meanwhile is always due later than this one.
                self._sleep(min(wait, MAX_BUFFER_S * 4))
                continue
            with self._wake:
                now, item = self._clock(), None
                while self._queue and self._queue[0][0] <= now:
                    if item is not None:
                        self.dropped += 1
                    item = self._queue.popleft()[1]
            if item is not None:
                self._show(item)
