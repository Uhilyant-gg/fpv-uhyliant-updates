"""The broadcast encoder: ffmpeg arguments, steady frames, secrets kept out of logs, honest failures."""

import time
from pathlib import Path

import broadcast_encoder as be
import pytest
from PySide6.QtGui import QImage

_FFMPEG = Path('ffmpeg.exe')


@pytest.fixture(autouse=True)
def fake_ffmpeg(tmp_path):
    """A real file for the encoder to find; the fakes never execute it."""
    global _FFMPEG
    _FFMPEG = tmp_path / 'ffmpeg.exe'
    _FFMPEG.write_bytes(b'MZ fake encoder')
    yield _FFMPEG


class FakeStdin:
    def __init__(self):
        self.written = []
        self.closed = False

    def write(self, data):
        if self.closed:
            raise OSError('closed')
        self.written.append(data)

    def flush(self):
        pass

    def close(self):
        self.closed = True


class FakeErr:
    def __init__(self, lines=()):
        self._lines = [line.encode() for line in lines]

    def readline(self):
        return self._lines.pop(0) if self._lines else b''


class FakeProcess:
    def __init__(self, exit_code=None, stderr_lines=()):
        self.exit_code = exit_code
        self.stdin = FakeStdin()
        self.stderr = FakeErr(stderr_lines)
        self.terminated = False
        self.killed = False
        self.args = []

    def poll(self):
        return self.exit_code

    def wait(self, timeout=None):
        self.exit_code = self.exit_code if self.exit_code is not None else 0
        return self.exit_code

    def terminate(self):
        self.terminated = True
        self.exit_code = -1

    def kill(self):
        self.killed = True
        self.exit_code = -9


def output_format(args):
    """The format of the output (the last -f), whatever extra inputs come before it."""
    return args[len(args) - 1 - args[::-1].index('-f') + 1]


def image(width=64, height=36):
    picture = QImage(width, height, QImage.Format.Format_RGBA8888)
    picture.fill(0xFF336699)
    return picture


def encoder(process=None, destination='rtsp://example.test/live', **kwargs):
    process = process or FakeProcess()
    seen = {}

    def popen(args, **options):
        seen['args'] = args
        seen['options'] = options
        process.args = args
        return process

    instance = be.BroadcastEncoder(destination, ffmpeg=str(_FFMPEG), popen=popen, **kwargs)
    instance.seen = seen
    return instance


def test_encode_args_for_every_supported_destination():
    rtsp = be.encode_args('ffmpeg.exe', 'rtsp://host/live', 1280, 720, 30, 'normal')
    assert output_format(rtsp) == 'rtsp'
    assert '-rtsp_transport' in rtsp and rtsp[rtsp.index('-rtsp_transport') + 1] == 'tcp'
    assert rtsp[-1] == 'rtsp://host/live'
    assert '-s' in rtsp and rtsp[rtsp.index('-s') + 1] == '1280x720'
    assert '-c:v' in rtsp and rtsp[rtsp.index('-c:v') + 1] == 'h264_mf'
    srt = be.encode_args('ffmpeg.exe', 'srt://host:9000?mode=caller', 1280, 720, 30, 'low')
    assert output_format(srt) == 'mpegts'
    rtmp = be.encode_args('ffmpeg.exe', 'rtmp://a.rtmp.youtube.com/live2/key', 1280, 720, 30, 'high')
    assert output_format(rtmp) == 'flv'
    assert rtmp[rtmp.index('-b:v') + 1] == '4000000'
    # RTMP services expect sound: a silent track goes with the video; elsewhere no audio.
    assert 'anullsrc=r=44100:cl=stereo' in rtmp and rtmp[rtmp.index('-c:a') + 1] == 'aac'
    assert '-an' in rtsp and 'anullsrc=r=44100:cl=stereo' not in rtsp
    rtmps = be.encode_args('ffmpeg.exe', 'rtmps://live-api-s.facebook.com:443/rtmp/key', 1280, 720, 30, 'high')
    assert output_format(rtmps) == 'flv'
    rtsps = be.encode_args('ffmpeg.exe', 'rtsps://u:p@host:8322/live', 1280, 720, 30, 'high')
    assert rtsps[-1] == 'rtsps://u:p@host:8322/live'


def test_encode_args_refuse_an_unknown_destination():
    for destination in ('', 'http://example.test/live', 'udp://239.0.0.1:1234'):
        try:
            be.output_args(destination)
        except ValueError as exc:
            assert str(exc) == 'destination-invalid'
        else:
            raise AssertionError(destination)


def test_scaled_size_keeps_proportions_and_even_numbers():
    assert be.scaled_size(1920, 1080, 720) == (1280, 720)
    width, height = be.scaled_size(1365, 767, 720)
    assert width % 2 == 0 and height % 2 == 0
    assert be.scaled_size(3, 3, 720) == (2, 2)
    assert be.scaled_size(640, 360, 1080) == (640, 360), 'never upscale beyond the source'


def test_module_never_uses_a_gpl_codec_name():
    args = be.encode_args('ffmpeg.exe', 'rtsp://host/live', 640, 360, 30, 'normal')
    assert 'libx264' not in args and 'libx265' not in args


def test_available_requires_a_real_file(tmp_path):
    binary = tmp_path / 'later' / 'ffmpeg.exe'
    instance = be.BroadcastEncoder('rtsp://host/live', ffmpeg=str(binary), popen=lambda *a, **k: FakeProcess())
    assert instance.available() is False
    binary.parent.mkdir()
    binary.write_bytes(b'MZ')
    instance = be.BroadcastEncoder('rtsp://host/live', ffmpeg=str(binary), popen=lambda *a, **k: FakeProcess())
    assert instance.available() is True


def test_find_ffmpeg_prefers_an_explicit_path_and_the_environment(tmp_path, monkeypatch):
    binary = tmp_path / 'ffmpeg.exe'
    binary.write_bytes(b'MZ')
    assert be.find_ffmpeg(str(binary)) == str(binary)
    monkeypatch.setenv(be.FFMPEG_ENV, str(binary))
    assert be.find_ffmpeg('') == str(binary)


def test_start_without_ffmpeg_reports_missing_encoder():
    instance = be.BroadcastEncoder('rtsp://host/live', ffmpeg='', popen=lambda *a, **k: FakeProcess())
    instance._ffmpeg = ''
    assert instance.start() is False
    assert instance.snapshot()['state'] == 'error'
    assert instance.snapshot()['reasonCode'] == 'encoder-missing'


def test_first_picture_spawns_ffmpeg_with_the_scaled_size_and_reports_live():
    instance = encoder(target_height=720, fps=30)
    assert instance.start() is True
    assert instance.push_image(image(1920, 1080)) is True
    args = instance.seen['args']
    assert args[args.index('-s') + 1] == '1280x720'
    # Live only once ffmpeg has been up a moment and keeps taking frames.
    assert instance.snapshot()['state'] == 'connecting'
    instance._spawned_at -= be.SETTLE_SECONDS
    with instance._lock:
        instance._sent = 0
    assert instance.snapshot()['state'] == 'connecting', 'up, but no frames taken: still reaching the server'
    with instance._lock:
        instance._sent = 60
    snapshot = instance.snapshot()
    assert snapshot['state'] == 'live'
    assert snapshot['reasonCode'] == ''
    assert snapshot['bitrateKbps'] == 2500
    deadline = time.monotonic() + 1.0
    while time.monotonic() < deadline and instance.snapshot()['packets'] < 1:
        time.sleep(0.01)
    assert instance.snapshot()['packets'] >= 1


def test_pictures_are_scaled_to_one_fixed_size():
    instance = encoder(target_height=480)
    instance.start()
    assert instance.push_image(image(1920, 1080)) is True
    width, height = instance.size
    assert (width, height) == be.scaled_size(1920, 1080, 480)
    assert instance.push_image(image(1280, 720)) is True, 'a differently shaped picture is still accepted'


def test_a_dead_ffmpeg_turns_into_a_plain_reason():
    process = FakeProcess(exit_code=1, stderr_lines=('Failed to connect to rtsp://host: Connection refused',))
    instance = encoder(process=process)
    instance.start()
    instance.push_image(image())
    deadline = time.monotonic() + 1.0
    while time.monotonic() < deadline and instance.snapshot()['reasonCode'] in ('', 'destination-failed'):
        time.sleep(0.01)
    snapshot = instance.snapshot()
    assert snapshot['state'] == 'error'
    assert snapshot['reasonCode'] == 'destination-unreachable'


def test_a_refused_publish_reports_the_server_refusal():
    process = FakeProcess(exit_code=1, stderr_lines=('method ANNOUNCE failed: 401 Unauthorized',))
    instance = encoder(process=process)
    instance.start()
    instance.push_image(image())
    deadline = time.monotonic() + 1.0
    while time.monotonic() < deadline and instance.snapshot()['reasonCode'] in ('', 'destination-failed'):
        time.sleep(0.01)
    assert instance.snapshot()['reasonCode'] == 'destination-login'


def test_the_stream_key_never_stays_in_the_log():
    url = 'rtmp://a.rtmp.youtube.com/live2/abcd-401-tls-KEY'
    process = FakeProcess(exit_code=1, stderr_lines=(f'{url}: Input/output error',))
    instance = encoder(process=process, destination=url)
    instance.start()
    instance.push_image(image())
    instance._drain.join(timeout=1)
    assert all('abcd' not in line for line in instance._log)
    # Words inside the key are not mistaken for a server answer.
    assert instance.snapshot()['reasonCode'] == 'destination-failed'


def test_frames_keep_flowing_when_the_source_is_slower():
    instance = encoder(fps=30)
    instance.start()
    instance.push_image(image())
    deadline = time.monotonic() + 1.0
    while time.monotonic() < deadline and instance.snapshot()['packets'] < 5:
        time.sleep(0.01)
    assert instance.snapshot()['packets'] >= 5, 'the last picture is repeated at the broadcast rate'
    instance.stop()


def test_stop_closes_the_pipe_and_waits():
    process = FakeProcess()
    instance = encoder(process=process)
    instance.start()
    instance.push_image(image())
    instance.stop()
    assert process.stdin.closed is True
    assert instance.snapshot()['state'] == 'stopped'
    assert instance.push_image(image()) is False, 'no frames after a stop'


def test_stop_kills_a_process_that_does_not_exit():
    class Stubborn(FakeProcess):
        def wait(self, timeout=None):
            raise be.subprocess.TimeoutExpired('ffmpeg', timeout or 0)

    process = Stubborn()
    instance = encoder(process=process)
    instance.start()
    instance.push_image(image())
    instance.stop()
    assert process.terminated is True


def test_stop_does_not_hang_while_the_writer_is_inside_a_write():
    """A real pipe's close() waits for the writer's lock while ffmpeg does not read: end ffmpeg first."""
    import threading

    class BlockingStdin(FakeStdin):
        def __init__(self):
            super().__init__()
            self.lock = threading.Lock()
            self.release = threading.Event()
            self.inside = threading.Event()

        def write(self, data):
            with self.lock:
                self.inside.set()
                self.release.wait(5)
                raise OSError('broken pipe')

        def close(self):
            if self.lock.acquire(timeout=3):
                self.lock.release()
            self.closed = True

    class Stuck(FakeProcess):
        def __init__(self):
            super().__init__()
            self.stdin = BlockingStdin()

        def terminate(self):
            super().terminate()
            self.stdin.release.set()

    process = Stuck()
    instance = encoder(process=process)
    instance.start()
    instance.push_image(image())
    assert process.stdin.inside.wait(2)
    started = time.monotonic()
    instance.stop()
    assert time.monotonic() - started < 1.5, 'the interface thread is not held by the pipe'
    assert process.terminated is True
    assert instance.snapshot()['state'] == 'stopped'


def test_constructor_refuses_an_unusable_destination_before_any_process():
    try:
        be.BroadcastEncoder('http://example.test/live', ffmpeg='ffmpeg.exe', popen=lambda *a, **k: FakeProcess())
    except ValueError as exc:
        assert str(exc) == 'destination-invalid'
    else:
        raise AssertionError('an address we cannot publish to must be refused at once')


def test_reason_mapping_reads_the_log():
    assert be.reason_from_log(['Connection timed out']) == 'destination-timeout'
    assert be.reason_from_log(['Connection refused']) == 'destination-unreachable'
    assert be.reason_from_log(['403 Forbidden']) == 'destination-refused'
    assert be.reason_from_log(['Server returned 404 Not Found']) == 'destination-path'
    assert be.reason_from_log(['Error: stream is busy']) == 'destination-busy'
    assert be.reason_from_log(['protocol not found']) == 'destination-unsupported'
    assert be.reason_from_log(['something else']) == 'destination-failed'


def test_a_connection_that_never_moves_is_given_up():
    clock = [100.0]
    instance = encoder(clock=lambda: clock[0])
    instance.start()
    instance.push_image(image())
    instance._stop_requested = True  # keep the writer from counting frames in this test
    with instance._lock:
        instance._sent = 1
    clock[0] += be.CONNECT_TIMEOUT_SECONDS
    snapshot = instance.snapshot()
    assert snapshot['state'] == 'error' and snapshot['reasonCode'] == 'destination-timeout'
