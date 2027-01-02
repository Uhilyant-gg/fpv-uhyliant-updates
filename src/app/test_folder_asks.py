"""folder_asks: every folder has its own thread and limit, and one that hangs costs one thread (and one for its lists)."""

import gc
import threading
import time
import weakref
from functools import partial

import pytest
from PySide6.QtCore import QCoreApplication, QObject, QTimer

import folder_asks
from folder_asks import NO_ANSWER, FolderAsks


@pytest.fixture
def until():
    app = QCoreApplication.instance() or QCoreApplication([])

    def run(true, seconds=3.0):
        end = time.monotonic() + seconds
        while not true() and time.monotonic() < end:
            app.processEvents()
            time.sleep(0.002)
        return true()

    return run


class Disk:
    def __init__(self):
        self.goes_on, self.asked, self.standing = threading.Event(), [], 0

    def work(self, value):
        def ask():
            self.asked.append(value)
            self.standing += 1
            self.goes_on.wait(20)
            self.standing -= 1
            return value

        return ask


@pytest.fixture
def disk():
    disk = Disk()
    yield disk
    disk.goes_on.set()


def threads_of(kept):
    def submit(job):
        kept.append(threading.Thread(target=job, name="disk"))
        kept[-1].start()

    return submit


def test_one_folder_never_holds_back_another(until, disk):
    asks, got = FolderAsks(timer=QTimer()), []
    asks.ask("E:/rec", disk.work(1), got.append, 0.1)
    asks.ask("C:/rec", lambda: 2, got.append, 0.1)
    assert until(lambda: got == [2, NO_ANSWER])
    assert asks.silent("e:\\rec\\") == asks.silent("E:/rec") or folder_asks.os.name != "nt"


def test_a_question_without_a_thread_is_asked_again_by_itself(until, monkeypatch):
    """NEW 10 of 2.1.54: nobody else asked that folder, so its records were not shown until the next start."""
    monkeypatch.setattr(folder_asks, "THREAD_AGAIN_S", 0.1, raising=False)
    tries, got, late = [], [], []

    def submit(job):
        tries.append(time.monotonic())
        if len(tries) < 4:
            raise RuntimeError("can't start new thread")
        threading.Thread(target=job).start()

    timer = QTimer()
    asks = FolderAsks(submit, timer)
    asks.ask("E:/rec", lambda: "videos", got.append, 5, slow=True, late=late.append, name="videos")
    assert got == [NO_ANSWER]
    assert until(lambda: late == ["videos"]) and got == [NO_ANSWER]
    assert len(tries) == 4 and tries[-1] - tries[0] >= 0.25, "not at every look"
    assert until(lambda: not timer.isActive())


def test_a_silent_folder_is_asked_again_only_when_its_question_returns(until, disk):
    asks, got, late = FolderAsks(timer=QTimer()), [], []
    asks.ask("E:/rec", disk.work("first"), got.append, 0.05, late=late.append, name="a")
    asks.ask("E:/rec", disk.work("behind it"), got.append, 0.05)
    assert until(lambda: got == [NO_ANSWER, NO_ANSWER])
    began = time.monotonic()
    for number in range(50):
        asks.ask("E:/rec", disk.work(number), got.append, 5, late=late.append, name="a")
        asks.ask("E:/rec", disk.work(number), got.append, 5, slow=True, late=late.append, name="list")
    assert time.monotonic() - began < 1 and got == [NO_ANSWER] * 102, "at once"
    assert disk.standing == 1 and disk.asked == ["first"]
    disk.goes_on.set()
    assert until(lambda: len(late) == 3)
    assert late[0] == "first" and disk.asked == ["first", 49, 49], "then only the newest of each name"
    assert not asks.silent("E:/rec") and len(got) == 102, "nobody is answered twice"
    assert asks.ask("E:/rec", lambda: "well", got.append) and until(lambda: got[-1] == "well")


def test_a_long_list_does_not_hold_back_a_short_question(until, disk):
    asks, got = FolderAsks(timer=QTimer()), []
    asks.ask("E:/rec", disk.work("list"), got.append, 5, slow=True)
    asks.ask("E:/rec", lambda: "short", got.append, 5)
    assert until(lambda: got == ["short"])


def test_a_question_that_waited_too_long_behind_another_is_asked_after_all(until, disk):
    """Third review of PR 1086: the folder was not silent, so nobody asked it again and its list was never shown."""
    asks, got, late = FolderAsks(timer=QTimer()), [], []
    asks.ask("E:/rec", disk.work("long"), got.append, 5, slow=True, name="leftovers")
    asks.ask("E:/rec", lambda: "videos", got.append, 0.05, slow=True, late=late.append, name="videos")
    assert until(lambda: got == [NO_ANSWER]) and not asks.silent("E:/rec")
    disk.goes_on.set()
    assert until(lambda: late == ["videos"]) and got == [NO_ANSWER, "long"]


def test_who_asked_never_ends_in_the_question_s_thread(until, disk):
    """CI of PR 1086: a Qt object with a timer whose last reference goes in a worker stops the whole station."""
    until(lambda: True)
    ended, threads = [], []

    class Owner(QObject):
        def __init__(self):
            super().__init__()
            self.asks = FolderAsks(threads_of(threads), QTimer(self))

        def took(self, _value):
            pass

        def __del__(self):
            ended.append(threading.current_thread().name)

    owner = Owner()
    asks = weakref.ref(owner.asks)
    owner.asks.ask("E:/rec", disk.work("x"), owner.took, 0.05, late=owner.took)
    assert until(partial(owner.asks.silent, "E:/rec"))
    del owner
    gc.collect()
    assert ended == [threading.main_thread().name] and asks() is None, "nobody in the thread holds who asked"
    disk.goes_on.set()
    for thread in threads:
        thread.join(5)
    until(lambda: False, 0.05)
    assert ended == [threading.main_thread().name]


def test_a_screen_that_stood_does_not_blame_the_disk(until):
    asks, got, over = FolderAsks(timer=QTimer()), [], threading.Event()
    asks.ask("E:/rec", lambda: over.set() or "in time", got.append, 0.05)
    assert over.wait(2)
    time.sleep(0.2)  # the screen's thread is busy past the limit: the answer waits for it
    asks._look()
    assert got == ["in time"] and not asks.silent("E:/rec")
    until(lambda: False, 0.05)
    assert got == ["in time"]


def test_an_error_is_an_answer_and_a_thread_that_does_not_start_is_not_the_folders_fault():
    got = []
    asks = FolderAsks(lambda job: job())
    assert asks.ask("E:/rec", lambda: 1 / 0, lambda value: got.append(value) or "told") == "told" and got == [None]

    def none_left(job):
        raise RuntimeError("can't start new thread")

    asks = FolderAsks(none_left, QTimer())
    asks.ask("E:/rec", lambda: 1, got.append)
    assert got[-1] is NO_ANSWER and not asks.silent("E:/rec")


def test_only_the_silence_of_the_disk_counts(until, monkeypatch):
    """Review of PR 1094: a flight of 21 MB was «Диск не відповідає» at 6.0 s, though the disk gave it line by line."""
    monkeypatch.setattr(folder_asks, "ASK_S", 0.1)
    said, stands, got, next_got = [time.monotonic()], threading.Event(), [], []
    asks = FolderAsks(timer=QTimer())

    def long():
        for _ in range(20):
            time.sleep(0.02)
            said[0] = time.monotonic()
        return "read"

    def silence():
        return time.monotonic() - said[0]

    asks.ask("box", long, got.append, silence=silence)
    asks.ask("box", lambda: "next", next_got.append)
    assert until(lambda: next_got) and (got, next_got) == (["read"], ["next"])
    said[0] = time.monotonic()
    asks.ask("box", lambda: stands.wait(20), got.append, silence=silence)
    assert until(lambda: len(got) == 2) and got[1] is NO_ANSWER
    stands.set()
    assert until(lambda: not any(lane.running for lane in asks._lanes.values()))
