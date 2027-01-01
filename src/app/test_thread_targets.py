"""conftest's guard: a Qt object a test's thread held last is destroyed on the main thread, never in the thread that ends.

Without it the two can stop each other for good (180 s hangs in CI, see _what_a_thread_ran_is_let_go_on_the_main_thread).
"""

import threading

from PySide6.QtCore import QObject

destroyed_in = []


class Worker(QObject):
    def __init__(self, gate=None):
        super().__init__()
        self._gate = gate

    def work(self):
        if self._gate is not None:
            self._gate.wait(30)

    def __del__(self):
        destroyed_in.append(threading.current_thread())


gate = threading.Event()


def test_the_thread_that_ends_does_not_destroy_the_object():
    destroyed_in.clear()
    for make in (
        lambda: threading.Thread(target=Worker().work),
        lambda: threading.Thread(target=lambda worker: worker.work(), args=(Worker(),)),
        lambda: threading.Timer(0, Worker().work),
    ):
        thread = make()
        thread.start()
        thread.join(30)
        assert not thread.is_alive()
    assert destroyed_in == [], "still kept: nobody destroyed them in the thread"


def test_after_the_test_the_main_thread_destroyed_them():
    assert destroyed_in == [threading.main_thread()] * 3


def test_a_thread_that_runs_on_keeps_its_object():
    destroyed_in.clear()
    threading.Thread(target=Worker(gate).work, daemon=True, name="runs on").start()


def test_and_it_is_let_go_after_it_ended():
    assert destroyed_in == []
    gate.set()
    for thread in threading.enumerate():
        if thread.name == "runs on":
            thread.join(30)
    assert destroyed_in == []


def test_which_the_main_thread_did_too():
    assert destroyed_in == [threading.main_thread()]
