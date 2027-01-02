"""Even frame pacing for the flight video (owner, 2026-12-05: «максимально плавне відео … без ривків»).

The network and the decoder deliver frames unevenly: two frames close together, then a gap. Shown the moment they
are decoded, the picture stutters even when no frame is lost (one frame stays on screen twice, the next one is
skipped). So every frame gets a moment to be shown from its own time in the stream (the camera's clock), plus a
small buffer that follows how unevenly the frames arrive: 10 ms on a clean link, up to 30 ms on a shaky one. A
frame that comes later than its moment is shown at once (never held back further), the newest one wins when
several are due.

The stream's clock is not always real time: the camera's encoder steps it by the SENSOR's frame for every frame it
sends, so at 15 of 30 frames a second it runs at half speed (at 10 at a third). Taken as real time, every frame was due
up to a second ago, shown at once and unevenly (every flight at 15 frames, 2026-12-28…2027-01-01). Its rate is
therefore measured from the same two seconds of arrivals.

The moments are on CLOCK, time.perf_counter: time.monotonic moves in steps of 15.6 ms on Windows (Python 3.11), a whole
frame at 60 a second, and the pacing itself then made an even stream uneven (O7).

FramePacer is the clock arithmetic (no threads, tested on its own); Presenter is the thread that waits for each
frame's moment and hands the frame on.
"""

from __future__ import annotations

import threading
import time
from collections import deque

import thread_start

CLOCK = time.perf_counter  # every moment here, in stream_sync and in the player is on this clock
MIN_BUFFER_S = 0.010
MAX_BUFFER_S = 0.030
WINDOW_S = 2.0  # how far back the arrival times are looked at
JUMP_S = 1.0  # the stream's clock jumped (a new stream, the camera restarted): start over
RATE_SPAN_S = 0.5  # the stream's rate is measured over at least this long
QUEUE_MAX = 4  # frames waiting for their moment, at most (more: the oldest go)


class FramePacer:
    """When to show a frame: its stream time + the smallest network delay seen lately + the buffer."""

    def __init__(self, clock=CLOCK, min_s=MIN_BUFFER_S, max_s=MAX_BUFFER_S, window_s=WINDOW_S):
        self._clock = clock
        self.min_s, self.max_s, self.window_s = min_s, max_s, window_s
        self._seen: deque = deque()  # (arrived, stream time)
        self.buffer_s = min_s

    def reset(self):
        self._seen.clear()
        self.buffer_s = self.min_s

    def due(self, media_time, now=None) -> float:
        """The moment (on CLOCK) to show the frame decoded ``now`` whose stream time is ``media_time`` (seconds);
        ``now`` when the frame has no stream time."""
        now = self._clock() if now is None else now
        if media_time is None:
            return now
        media = float(media_time)
        if self._seen:
            arrived, before = self._seen[-1]
            if abs((now - media) - (arrived - before)) > JUMP_S:
                self.reset()
        self._seen.append((now, media))
        while self._seen and self._seen[0][0] < now - self.window_s:
            self._seen.popleft()
        base, late = self._lateness(media, 1.0)
        if late > self.min_s:
            # Another clock rate only when it explains at least half of the lateness: a network delay that steps or
            # swings does not become a clock. Either way no frame is due later than now + the buffer.
            rate = self._rate()
            if rate is not None:
                other, less = self._lateness(media, rate)
                if less < late / 2:
                    base, late = other, less
        self.buffer_s = min(self.max_s, max(self.min_s, late))
        return base + self.buffer_s

    def _lateness(self, media, rate) -> tuple[float, float]:
        """(the earliest moment the link brings the frame of ``media``, by how much 95 of 100 frames come later than
        that), with ``rate`` seconds of real time in a second of the stream."""
        at = [arrived + rate * (media - m) for arrived, m in self._seen]
        base = min(at)
        late = sorted(t - base for t in at)
        return base, late[int(0.95 * (len(late) - 1))]

    def _rate(self):
        """Seconds of real time in a second of the stream (least squares over the window); None = too little seen."""
        seen = self._seen
        if seen[-1][0] - seen[0][0] < RATE_SPAN_S:
            return None
        mean_t = sum(t for t, _ in seen) / len(seen)
        mean_m = sum(m for _, m in seen) / len(seen)
        spread = sum((m - mean_m) ** 2 for _, m in seen)
        if spread <= 0:
            return None
        rate = sum((t - mean_t) * (m - mean_m) for t, m in seen) / spread
        return rate if rate > 0 else None


class Presenter:
    """A thread that calls ``show(item)`` at each item's moment; when several are due at once, only the newest."""

    def __init__(self, show, clock=CLOCK, sleep=time.sleep, name="video-pacer"):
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
