import gc
import threading
import weakref

import main_thread_gc
import pytest
from PySide6.QtCore import QCoreApplication, QObject, QTimer


@pytest.fixture
def app():
    return QCoreApplication.instance() or QCoreApplication([])


def test_generation_due_follows_python_s_own_thresholds():
    due = main_thread_gc.generation_due
    assert due((700, 0, 0), (700, 10, 10)) is None
    assert due((701, 0, 0), (700, 10, 10)) == 0
    assert due((701, 10, 0), (700, 10, 10)) == 1
    assert due((701, 10, 10), (700, 10, 10)) == 2
    assert due((5000, 0, 0), (0, 10, 10)) is None  # thresholds 0: collection was switched off on purpose


class Holder(QObject):
    """A Qt object with a running timer in a reference cycle (as CameraAgent: its own bound method connected)."""

    freed_in = []

    def __init__(self):
        super().__init__()
        self.timer = QTimer(self)
        self.timer.setInterval(10_000)
        self.timer.timeout.connect(self.tick)
        self.timer.start()
        self.me = self  # a cycle: only the collector frees it

    def tick(self):
        pass

    def __del__(self):
        Holder.freed_in.append(threading.current_thread().name)


def test_a_qt_object_in_a_cycle_is_freed_on_the_main_thread_never_in_a_worker(app):
    was = gc.isenabled()
    gc.enable()  # as in the station before the fix (conftest keeps it off for the suite)
    collector = main_thread_gc.install(app)
    try:
        Holder.freed_in.clear()
        ref = weakref.ref(Holder())
        assert ref() is not None

        def allocate():  # a busy worker: with automatic collection on, it would collect the Holder here
            kept = [[] for _ in range(20 * gc.get_threshold()[0])]
            del kept

        worker = threading.Thread(target=allocate, name="worker")
        worker.start()
        worker.join()
        assert ref() is not None and Holder.freed_in == []
        assert not gc.isenabled()

        gc.collect()  # what tick() does once the counts are due; tick() itself below
        assert ref() is None and Holder.freed_in == ["MainThread"]

        Holder()
        kept = [[] for _ in range(gc.get_threshold()[0] + 10)]  # alive: the gen-0 count is over its threshold
        assert collector.tick() is not None
        del kept
        assert Holder.freed_in == ["MainThread", "MainThread"]
    finally:
        collector.stop()
        collector.deleteLater()
        if not was:
            gc.disable()


def test_tick_in_a_worker_collects_nothing(app):
    collector = main_thread_gc.install(app)
    try:
        got = []
        worker = threading.Thread(target=lambda: got.append(collector.tick()))
        worker.start()
        worker.join()
        assert got == [None]
    finally:
        collector.stop()
        collector.deleteLater()


def test_install_refuses_a_worker_thread(app):
    errors = []

    def run():
        try:
            main_thread_gc.install(None)
        except RuntimeError as error:
            errors.append(error)

    worker = threading.Thread(target=run)
    worker.start()
    worker.join()
    assert errors
