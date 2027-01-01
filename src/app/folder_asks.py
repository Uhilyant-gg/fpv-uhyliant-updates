"""Questions to the folders of recordings, never on the screen's thread (review of PR 1086).

A disk that is gone (a USB stick pulled out, a network folder) may hold whoever asks it for minutes. So every folder has
its own thread and every question its own limit: one folder never holds back another. A folder that did not answer in time
is ``NO_ANSWER`` at once for every next question until its one stuck question returns, so a dead disk holds one thread
and one more for the long lists (``slow``), however many times it is asked.
"""

from __future__ import annotations

import os
import time
from collections import deque

from PySide6.QtCore import QObject, QTimer, Signal

import gui_offload

ASK_S = 6.0  # a sleeping disk wakes in less
NO_ANSWER = object()


def folder_key(folder) -> str:
    """The same folder by its name alone: looking at the disk for it could hang."""
    return os.path.normcase(os.path.normpath(str(folder)))


class _Question:
    def __init__(self, work, done, limit_s, late, name):
        self.work, self.done, self.late, self.name = work, done, late, name
        self.until = time.monotonic() + limit_s
        self.answered = False
        self.value = None


class _Lane:
    """The questions of one folder, one after another."""

    def __init__(self, key):
        self.key = key
        self.running = None
        self.waiting = deque()
        self.silent = False  # the running one has overrun its limit
        self.missed = {}  # name -> the newest question that got no answer and still wants one


class FolderAsks(QObject):
    _came = Signal(object, object)  # (lane, its question), from the question's thread

    def __init__(self, submit=None):
        super().__init__()
        self._submit = submit or gui_offload.spawn
        self._lanes = {}
        self._came.connect(self._answered)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._look)

    def silent(self, folder) -> bool:
        """``folder`` has not answered yet: nothing is asked of it meanwhile."""
        lane = self._lanes.get((folder_key(folder), False))
        return lane is not None and lane.silent

    def ask(self, folder, work, done, limit_s=None, slow=False, late=None, name=""):
        """``done(work())`` on the screen's thread; ``done(NO_ANSWER)`` when the folder gives none within ``limit_s``
        (None: ``work`` failed). ``slow``: a long list, apart from the short questions. ``late``: what takes the answer
        that comes after all. Of the questions with one ``name`` only the newest matters. Returns what ``done`` returned
        when the answer came at once (a test's ``submit``), else True."""
        box = []
        question = _Question(work, lambda value: box.append(done(value)), limit_s or ASK_S, late, name)
        lane = self._lane(folder, slow)
        if lane.silent or (slow and self.silent(folder)):
            self._no_answer(lane, question)
        else:
            if name:
                lane.waiting = deque(q for q in lane.waiting if q.name != name)
            lane.waiting.append(question)
            self._next(lane)
            self._wait()
        return box[0] if box else True

    def _lane(self, folder, slow):
        key = folder_key(folder)
        return self._lanes.setdefault((key, bool(slow)), _Lane(key))

    def _next(self, lane):
        while lane.running is None and lane.waiting:
            question = lane.running = lane.waiting.popleft()

            def job(question=question):
                try:
                    question.value = question.work()
                except Exception:  # noqa: BLE001 - a disk's error is an answer too: None
                    question.value = None
                question.answered = True
                try:
                    self._came.emit(lane, question)
                except RuntimeError:
                    pass  # the station is closed

            try:
                self._submit(job)
            except RuntimeError:  # the system gives no thread: that says nothing of the folder
                lane.running = None
                self._no_answer(lane, question)

    def _no_answer(self, lane, question):
        if question.late is not None:
            lane.missed[question.name] = question
        if question.done is not None:
            question.done(NO_ANSWER)

    def _answered(self, lane, question):
        if lane.running is not question:
            return  # taken already (_look)
        lane.running = None
        was_silent, lane.silent = lane.silent, False
        if not was_silent:
            if question.done is not None:
                question.done(question.value)
            else:
                question.late(question.value)
        elif question.late is not None:
            if lane.missed.get(question.name) is question:
                del lane.missed[question.name]
            question.late(question.value)
        if was_silent:
            for slow in (False, True):
                other = self._lanes.get((lane.key, slow))
                if other is not None and not other.silent:
                    self._ask_missed(other)
        self._next(lane)
        self._wait()

    def _ask_missed(self, lane):
        """The folder answers again: what was asked last is asked now, for ``late``."""
        missed, lane.missed = lane.missed, {}
        for question in missed.values():
            lane.waiting.append(_Question(question.work, None, ASK_S, question.late, question.name))
        self._next(lane)

    def _wait(self):
        ends = [q.until for lane in self._lanes.values() if not lane.silent for q in (lane.running, *lane.waiting) if q]
        if ends:
            self._timer.start(max(0, int((min(ends) - time.monotonic()) * 1000) + 5))

    def _look(self):
        """Whose limit is over?"""
        now = time.monotonic()
        for lane in list(self._lanes.values()):
            question = lane.running
            if question is None or lane.silent:
                continue
            if question.answered:  # the screen's thread stood, not the disk: its answer waits in the line
                self._answered(lane, question)
                continue
            if question.until <= now:
                lane.silent = True
                waiting, lane.waiting = lane.waiting, deque()
                for late in (question, *waiting):
                    self._no_answer(lane, late)
                continue
            over = [q for q in lane.waiting if q.until <= now]
            if over:
                lane.waiting = deque(q for q in lane.waiting if q not in over)
                for late in over:
                    self._no_answer(lane, late)
        self._wait()
