"""A busy screen thread never piles up the video's frames or the flight controller's bytes (2.0.62: +5 GB in an hour).

The owner's station grew to gigabytes while the screen's thread was busy with the MSP stream: every decoded frame
the pacing thread put into the video output became a queued event holding the whole picture, for each watcher.
"""

import os
import threading

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QCoreApplication, QSize  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402
from PySide6.QtMultimedia import QVideoFrame, QVideoFrameFormat, QVideoSink  # noqa: E402

import fc_link as fl  # noqa: E402
from frame_tap import LatestFrame  # noqa: E402
from link_monitor import LinkMonitor  # noqa: E402

APP = QCoreApplication.instance() or QGuiApplication([])


def _frame(n):
    frame = QVideoFrame(QVideoFrameFormat(QSize(64, 36), QVideoFrameFormat.PixelFormat.Format_BGRA8888))
    frame.setStartTime(n)
    return frame


def _from_another_thread(work):
    thread = threading.Thread(target=work)
    thread.start()
    thread.join()


def test_frames_from_the_pacing_thread_wait_one_at_a_time_while_the_screen_is_busy():
    sink, got = QVideoSink(), []
    tap = LatestFrame(lambda frame: got.append(frame.startTime()))
    tap.watch(sink)
    # The screen's thread processes nothing meanwhile (busy), as with the MSP flood.
    _from_another_thread(lambda: [sink.setVideoFrame(_frame(n)) for n in range(500)])
    assert tap.replaced == 499, "each newer frame replaced the waiting one: one frame held, not 500"
    APP.processEvents()
    assert got == [499], "the screen's thread gets the newest frame once"
    APP.processEvents()
    assert got == [499]


def test_on_the_screens_own_thread_a_frame_is_handled_at_once():
    sink, got = QVideoSink(), []
    tap = LatestFrame(lambda frame: got.append(frame.startTime()))
    tap.watch(sink)
    sink.setVideoFrame(_frame(7))
    assert got == [7]
    tap.watch(None)
    sink.setVideoFrame(_frame(8))
    APP.processEvents()
    assert got == [7], "a sink no longer watched gives nothing"


def test_the_link_monitor_holds_one_frame_however_many_came():
    sink = QVideoSink()
    monitor = LinkMonitor()
    monitor.setVideoSink(sink)
    _from_another_thread(lambda: [sink.setVideoFrame(_frame(n)) for n in range(300)])
    APP.processEvents()
    assert monitor._count == 1
    assert monitor._snapshot.startTime() == 299, "the newest frame is the one kept for «last frame»"


class Devices:
    activeId = "cam"


class Connections:
    def control_host(self, device_id):
        return "192.168.1.10"


class Msp:
    def __init__(self):
        self.fed = []

    def feed(self, data):
        self.fed.append(bytes(data))


def test_the_flight_controllers_bytes_are_joined_and_bounded_while_the_screen_is_busy(tmp_path):
    msp = Msp()
    rt = fl.FcLinkRuntime(Devices(), Connections(), lambda h: None, tmp_path / "fc.json", msp=msp, run_async=False)
    rt.setManual("/dev/ttyS2", 115200, "MSP")
    rt._generation = 3
    chunk = bytes(range(256)) * 16  # 4 KB, as the reading thread gets them
    count = fl.WAITING_MAX // len(chunk) * 3
    _from_another_thread(lambda: [rt._received(3, chunk) for _ in range(count)])
    assert len(rt._waiting) == fl.WAITING_MAX, "the waiting bytes stop growing (the oldest are dropped)"
    assert rt.dropped_bytes == count * len(chunk) - fl.WAITING_MAX
    APP.processEvents()
    assert [len(b) for b in msp.fed] == [fl.WAITING_MAX], "one wake-up, all the waiting bytes at once"
    assert len(rt._waiting) == 0
