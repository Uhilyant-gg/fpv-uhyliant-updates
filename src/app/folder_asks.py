"""Questions to the folders of recordings, never on the screen's thread (review of PR 1086).

A disk that is gone (a USB stick pulled out, a network folder) may hold whoever asks it for minutes. So every folder has
its own thread and every question its own limit: one folder never holds back another. A folder that did not answer in time
is ``NO_ANSWER`` at once for every next question until its one stuck question returns, so a dead disk holds one thread
and one more for the long lists (``slow``), however many times it is asked.

Nothing here is a Qt object, and a question's thread holds only the work and the place for its answer, never who asked:
an object with a timer whose last reference goes in such a thread stops the whole station (main_thread_gc). The screen's
timer, made by the owner that lives as long as the station, comes for the answers.
"""

from __future__ import annotations

import os
import threading
import time
import weakref
from collections import deque

import gui_offload

ASK_S = 6.0  # a sleeping disk wakes in less
LOOK_S = 0.01  # how often the answers are looked for while a question runs
SILENT_LOOK_S = 0.1  # of a folder that is silent
THREAD_AGAIN_S = 1.0  # the system had no thread for a question: it is tried again this much later
NO_ANSWER = object()


def folder_key(folder) -> str:
    """The same folder by its name alone: looking at the disk for it could hang."""
    return os.path.normcase(os.path.normpath(str(folder)))


class _Answer:
    """All that the question's thread holds."""

    def __init__(self, work):
        self.work, self.value, self.ready = work, None, False

    def find(self):
        try:
            self.value = self.work()
        except Exception:  # noqa: BLE001 - a disk's error is an answer too: None
            self.value = None
        self.ready = True


class _Question:
    def __init__(self, work, done, limit_s, late, name, silence=None):
        self.work, self.done, self.late, self.name = work, done, late, name
        self.limit_s, self.silence = limit_s, silence
        self.until = time.monotonic() + limit_s
        self.answer = _Answer(work)

    def over(self, now) -> bool:
        return self.until <= now if self.silence is None else self.silence() >= self.limit_s


class _Lane:
    """The questions of one folder, one after another."""

    def __init__(self, key):
        self.key = key
        self.running = None
        self.waiting = deque()
        self.silent = False  # the running one has overrun its limit
        self.missed = {}  # name -> the newest question that got no answer and still wants one
        self.again_at = None  # there was no thread for one of them: nobody else would ask it again


def _job(answer, asks):
    """What runs in the question's thread. ``asks`` is a weak reference, looked at only on the screen's own thread (a
    test's ``submit`` that runs the work at once)."""
    screen = threading.get_ident()

    def job():
        answer.find()
        if threading.get_ident() == screen:
            owner = asks()
            if owner is not None:
                owner._look()

    return job


class FolderAsks:
    """``timer``: a QTimer of the owner's; without one only for a ``submit`` that runs the work at once."""

    def __init__(self, submit=None, timer=None):
        self._submit = submit or gui_offload.spawn
        self._lanes = {}
        self._timer = timer
        if timer is not None:
            timer.timeout.connect(self._look)

    def silent(self, folder) -> bool:
        """``folder`` has not answered yet: nothing is asked of it meanwhile."""
        lane = self._lanes.get((folder_key(folder), False))
        return lane is not None and lane.silent

    def ask(self, folder, work, done, limit_s=None, slow=False, late=None, name="", silence=None):
        """``done(work())`` on the screen's thread; ``done(NO_ANSWER)`` when the folder gives none within ``limit_s``
        (None: ``work`` failed). ``slow``: a long list, apart from the short questions. ``late``: what takes the answer
        that comes after all. Of the questions with one ``name`` only the newest matters. ``silence``: () -> how
        long the disk has told ``work`` nothing: for a long one, so that the limit counts only that. Returns what ``done`` returned
        when the answer came at once (a test's ``submit``), else True."""
        box = []
        question = _Question(work, lambda value: box.append(done(value)), limit_s or ASK_S, late, name, silence)
        lane = self._lane(folder, slow)
        if lane.silent or (slow and self.silent(folder)):
            self._no_answer(lane, question)
        else:
            if name:
                lane.missed.pop(name, None)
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
            try:
                self._submit(_job(question.answer, weakref.ref(self)))
            except RuntimeError:  # the system gives no thread: that says nothing of the folder
                lane.running = None
                if question.late is not None:
                    lane.again_at = time.monotonic() + THREAD_AGAIN_S
                self._no_answer(lane, question)

    def _no_answer(self, lane, question):
        if question.late is not None:
            lane.missed[question.name] = question
        if question.done is not None:
            question.done(NO_ANSWER)

    def _answered(self, lane, question):
        lane.running = None
        was_silent, lane.silent = lane.silent, False
        if not was_silent:
            if question.done is not None:
                question.done(question.answer.value)
            else:
                question.late(question.answer.value)
        elif question.late is not None:
            if lane.missed.get(question.name) is question:
                del lane.missed[question.name]
            question.late(question.answer.value)
        if was_silent:
            for slow in (False, True):
                other = self._lanes.get((lane.key, slow))
                if other is not None and not other.silent:
                    self._ask_missed(other)
        else:
            self._ask_missed(lane)  # those whose limit was over while they waited behind this one
        self._next(lane)
        self._wait()

    def _ask_missed(self, lane):
        """The folder answers again: what was asked last is asked now, for ``late``."""
        missed, lane.missed = lane.missed, {}
        for question in missed.values():
            lane.waiting.append(_Question(question.work, None, ASK_S, question.late, question.name, question.silence))
        self._next(lane)

    def _wait(self):
        running = [lane.silent for lane in self._lanes.values() if lane.running is not None]
        if self._timer is None:
            return
        if not running:
            if all(lane.again_at is None for lane in self._lanes.values()):
                self._timer.stop()
                return
            wait = int(THREAD_AGAIN_S * 1000)
        else:
            wait = int((SILENT_LOOK_S if all(running) else LOOK_S) * 1000)
        if not self._timer.isActive() or self._timer.interval() != wait:
            self._timer.start(wait)  # it repeats: whatever one look ends with, the next one comes

    def _look(self):
        """Who has answered, and whose limit is over?"""
        now = time.monotonic()
        for lane in list(self._lanes.values()):
            if lane.again_at is not None and lane.again_at <= now and lane.running is None:
                lane.again_at = None
                self._ask_missed(lane)
            question = lane.running
            if question is None:
                continue
            if question.answer.ready:  # first: when the screen's thread stood, it was not the disk
                self._answered(lane, question)
                continue
            if lane.silent:
                continue
            if question.over(now):
                lane.silent = True
                waiting, lane.waiting = lane.waiting, deque()
                for late in (question, *waiting):
                    self._no_answer(lane, late)
                continue
            if question.silence is not None:
                for waiting in lane.waiting:  # the disk works, for the one before them
                    waiting.until = max(waiting.until, now + waiting.limit_s)
                continue
            over = [q for q in lane.waiting if q.over(now)]
            if over:
                lane.waiting = deque(q for q in lane.waiting if q not in over)
                for late in over:
                    self._no_answer(lane, late)
        self._wait()
