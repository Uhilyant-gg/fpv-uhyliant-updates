"""FrameMirror: the zone window shows the main video's own frames, nothing received or decoded again."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QCoreApplication, QSize  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402
from PySide6.QtMultimedia import QVideoFrame, QVideoFrameFormat, QVideoSink  # noqa: E402

from low_latency_player import FrameMirror  # noqa: E402


def _frame():
    return QVideoFrame(QVideoFrameFormat(QSize(16, 8), QVideoFrameFormat.PixelFormat.Format_BGRA8888))


def test_the_main_videos_frames_go_into_the_zone_window_too():
    app = QCoreApplication.instance() or QGuiApplication([])
    main, zone, other = QVideoSink(), QVideoSink(), QVideoSink()
    main.setVideoFrame(_frame())
    mirror = FrameMirror()
    mirror.target = zone
    mirror.source = main
    app.processEvents()
    assert zone.videoFrame().isValid(), "the frame already shown comes at once"
    assert zone.videoFrame().size() == QSize(16, 8)
    mirror.target = other
    assert other.videoFrame().isValid(), "another output (the window moved to a second display) gets it too"
    mirror.active = False
    other.setVideoFrame(QVideoFrame())
    main.setVideoFrame(_frame())
    app.processEvents()
    assert not other.videoFrame().isValid(), "a closed zone window takes nothing"
    mirror.active = True
    main.setVideoFrame(_frame())
    app.processEvents()
    assert other.videoFrame().isValid()


def test_the_zone_window_learns_which_frame_it_shows():
    # the zone's cut follows the place found in the very frame it shows (zone_tracker.showFrame, owner 2026-12-08)
    app = QCoreApplication.instance() or QGuiApplication([])
    main, zone = QVideoSink(), QVideoSink()
    mirror = FrameMirror()
    mirror.target = zone
    mirror.source = main
    shown = []
    mirror.mirrored.connect(shown.append)
    frame = _frame()
    frame.setStartTime(123_456)
    main.setVideoFrame(frame)
    app.processEvents()
    assert shown == [123_456]
