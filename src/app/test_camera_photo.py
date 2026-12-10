import time

from PySide6.QtCore import QCoreApplication, QObject, Signal

import camera_photo
from link_monitor import LOST_AFTER_S, PHOTO_EVERY_S, LinkMonitor

JPEG = b"\xff\xd8\xff\xe0" + b"x" * 5000 + b"\xff\xd9"


def answer(status=b"200 OK", body=JPEG, length=True):
    head = b"HTTP/1.1 " + status + b"\r\nContent-Type: image/jpeg\r\n"
    if length:
        head += b"Content-Length: " + str(len(body)).encode() + b"\r\n"
    return head + b"\r\n" + body


class Channel:
    def __init__(self, data, chunk=1000):
        self.data, self.chunk, self.sent, self.closed = data, chunk, b"", False

    def settimeout(self, _t):
        pass

    def sendall(self, data):
        self.sent += data

    def recv(self, _n):
        piece, self.data = self.data[: self.chunk], self.data[self.chunk :]
        return piece

    def close(self):
        self.closed = True


class Shell:
    def __init__(self, channel):
        self.channel, self.opened = channel, None

    def open_tcp(self, host, port, timeout=5.0):
        self.opened = (host, port)
        return self.channel


def test_the_photo_comes_from_the_encoders_local_api_through_the_login():
    channel = Channel(answer())
    shell = Shell(channel)
    assert camera_photo.fetch(shell) == JPEG
    assert shell.opened == ("127.0.0.1", 80), "Waybeam listens on the camera's 127.0.0.1 only"
    assert channel.sent.startswith(b"GET /api/v1/snapshot.jpg HTTP/1.0\r\n") and channel.closed


def test_a_snapshot_switched_off_or_a_cut_answer_gives_no_photo():
    assert camera_photo.parse(answer(b"503 Service Unavailable", b'{"error":"snapshot_disabled"}')) is None
    assert camera_photo.parse(answer(b"404 Not Found", b"")) is None
    assert camera_photo.parse(answer()[:-10]) is None, "cut short"
    assert camera_photo.parse(answer(body=b"<html>")) is None, "not a JPEG"
    assert camera_photo.parse(answer(length=False)) == JPEG, "no length: up to the closed connection"


class Sink(QObject):
    videoFrameChanged = Signal(object)


class Frame:
    def isValid(self):
        return True

    def width(self):
        return 1280

    def height(self):
        return 720

    def toImage(self):
        from PySide6.QtGui import QColor, QImage

        image = QImage(1280, 720, QImage.Format.Format_RGB32)
        image.fill(QColor("red"))
        return image


class Clock:
    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now


def wait_for(cond, seconds=3.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        QCoreApplication.processEvents()
        if cond():
            return True
        time.sleep(0.01)
    return False


def lost_monitor(tmp_path, photo):
    QCoreApplication.instance() or QCoreApplication([])
    clock = Clock()
    monitor = LinkMonitor(clock=clock, snapshot_dir=tmp_path, run_async=False)
    monitor.photo = photo
    sink = Sink()
    monitor.setVideoSink(sink)
    monitor.setActive(True)
    sink.videoFrameChanged.emit(Frame())
    clock.now += LOST_AFTER_S + 0.5
    monitor.evaluate()
    return monitor, sink, clock


def test_the_cameras_photo_replaces_the_last_video_frame(tmp_path):
    asked = []
    monitor, sink, clock = lost_monitor(tmp_path, lambda: asked.append(1) or JPEG)
    assert monitor.lost and "fpv-last-frame" in monitor.lastFrameUrl, "the video frame at once"
    assert wait_for(lambda: monitor.lastFramePhoto)
    assert "fpv-camera-photo" in monitor.lastFrameUrl
    assert (tmp_path / "fpv-camera-photo-1.jpg").read_bytes() == JPEG
    clock.now += 4
    monitor.evaluate()
    assert monitor.photoSeconds == 4 and len(asked) == 1
    clock.now += PHOTO_EVERY_S
    monitor.evaluate()
    assert wait_for(lambda: len(asked) == 2), "a newer photo while the video stays lost"
    sink.videoFrameChanged.emit(Frame())
    assert monitor.lastFrameUrl == "" and not monitor.lastFramePhoto, "the video is back"


def test_a_silent_camera_keeps_the_video_frame(tmp_path):
    def silent():
        raise OSError("no route")

    monitor, sink, clock = lost_monitor(tmp_path, silent)
    wait_for(lambda: not monitor._photo_busy)
    assert monitor.lost and "fpv-last-frame" in monitor.lastFrameUrl and not monitor.lastFramePhoto


def test_a_photo_arriving_after_the_video_came_back_is_dropped(tmp_path):
    import threading

    gate = threading.Event()

    def slow():
        gate.wait(3)
        return JPEG

    monitor, sink, clock = lost_monitor(tmp_path, slow)
    sink.videoFrameChanged.emit(Frame())
    gate.set()
    wait_for(lambda: not monitor._photo_busy)
    assert not monitor.lost and monitor.lastFrameUrl == "" and not monitor.lastFramePhoto


class LoginShell:
    """A camera_setup.CameraShell stand-in: a login, a live transport, each photo a fresh channel."""

    def __init__(self, logins):
        self.logins, self.exited, self.active = logins, False, True
        transport = type("T", (), {"is_active": lambda _s: self.active})()
        self.client = type("C", (), {"get_transport": lambda _s: transport})()

    def __enter__(self):
        self.logins.append(self)
        return self

    def __exit__(self, *exc):
        self.exited = True
        return False

    def open_tcp(self, host, port, timeout=5.0):
        return Channel(answer())


class Timer:
    made = []

    def __init__(self, seconds, action):
        self.seconds, self.action, self.cancelled, self.daemon = seconds, action, False, False
        Timer.made.append(self)

    def start(self):
        pass

    def cancel(self):
        self.cancelled = True


def test_the_photos_while_the_video_is_lost_share_one_login():
    # 2.1.2 on the owner's drone, 2026-12-09: a new SSH login every 10 s the whole time the video was gone.
    logins = []
    kept = camera_photo.KeptLogin(lambda host: LoginShell(logins), timer=Timer)
    for _ in range(6):  # one minute of a lost video
        assert kept.fetch("10.47.1.0") == JPEG
    assert len(logins) == 1 and not logins[0].exited
    Timer.made[-1].action()  # KEEP_S after the last photo: the login closes
    assert logins[0].exited
    assert kept.fetch("10.47.1.0") == JPEG and len(logins) == 2
    logins[1].active = False  # the session died (the camera restarted): a new login
    assert kept.fetch("10.47.1.0") == JPEG and len(logins) == 3 and logins[1].exited
    assert kept.fetch("192.168.1.20") == JPEG and len(logins) == 4 and logins[2].exited, "another camera: its own"
    kept.close()
    assert logins[3].exited
