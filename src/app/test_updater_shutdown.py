import threading
import unittest

from PySide6.QtCore import QCoreApplication, QThread

import updater_engine


class _BlockingWorker(QThread):
    def __init__(self):
        super().__init__()
        self.release = threading.Event()

    def run(self):
        while not self.isInterruptionRequested() and not self.release.wait(0.01):
            pass


class _Stubborn(QThread):
    """Blocked in the network: does not look at the interruption request."""

    def __init__(self):
        super().__init__()
        self.release = threading.Event()

    def run(self):
        self.release.wait(5)


class UpdaterShutdownTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QCoreApplication.instance() or QCoreApplication([])

    def test_network_disabled_check_starts_no_worker(self):
        updater = updater_engine.Updater(network=False)
        updater.check()
        self.assertIsNone(updater.w)
        self.assertEqual(updater.updateState, 'idle')
        self.assertFalse(updater.busy)

    def test_shutdown_without_worker_is_noop(self):
        self.assertTrue(updater_engine.Updater().shutdown())

    def test_shutdown_interrupts_and_waits_for_running_worker(self):
        updater = updater_engine.Updater()
        worker = _BlockingWorker()
        updater.w = worker
        worker.start()
        self.assertTrue(updater.shutdown(timeout_ms=2000))
        self.assertFalse(worker.isRunning())
        self.assertTrue(updater.stopped())

    def test_a_worker_that_does_not_stop_in_time_is_reported(self):
        updater = updater_engine.Updater()
        self.assertTrue(updater.stopped())
        worker = _Stubborn()
        updater.w = worker
        worker.start()
        try:
            self.assertFalse(updater.shutdown(timeout_ms=50))
            self.assertFalse(updater.stopped(), 'the station then ends its process instead of crashing')
        finally:
            worker.release.set()
            worker.wait(2000)


if __name__ == '__main__':
    unittest.main()
