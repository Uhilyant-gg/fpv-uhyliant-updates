"""The broadcast runtime: honest states, a working transport, and plain reasons when it cannot run."""

import time

from PySide6.QtCore import QCoreApplication

from broadcast_runtime import BroadcastRuntime


class FakeSettings:
    def __init__(self, values=None):
        self.values = dict(values or {})

    def value(self, key, default=""):
        return self.values.get(key, default)


class FakeTransport:
    def __init__(self, ok=True, state='live', reason=''):
        self.ok = ok
        self.state = state
        self.reason = reason
        self.started = False
        self.stopped = False
        self.live_seconds = 0
        self.packets = 0

    def start(self):
        self.started = True
        return self.ok

    def stop(self):
        self.stopped = True

    def snapshot(self):
        return {
            'state': self.state,
            'reasonCode': self.reason,
            'liveSeconds': self.live_seconds,
            'packets': self.packets,
            'bytes': 0,
            'bitrateKbps': 0,
        }


class BrokenTransport(FakeTransport):
    def start(self):
        raise _error('destination-refused')


class _error(Exception):
    def __init__(self, code):
        super().__init__(code)
        self.code = code


def app():
    return QCoreApplication.instance() or QCoreApplication([])


def runtime(**values):
    app()
    settings = {'video-broadcast/destination': 'rtsp://example.test/live', 'video-broadcast/protocol': 'rtsp'}
    settings.update(values)
    return BroadcastRuntime(FakeSettings(settings))


def wait_live(instance, timeout=1.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        instance._tick()
        if instance.streaming:
            return True
        time.sleep(0.01)
    return False


def test_start_requires_live_video():
    instance = runtime()
    assert instance.start() is False
    assert instance.streaming is False
    assert 'Спочатку підключіть камеру' in instance.status


def test_start_requires_saved_destination():
    instance = runtime(**{'video-broadcast/destination': ''})
    instance.setVideoAvailable(True)
    instance.setSourceUrl('rtsp://camera/live')
    assert instance.start() is False
    assert 'Не задано адресу трансляції' in instance.status


def test_push_mode_has_no_rtsp_source():
    instance = runtime()
    instance.setVideoAvailable(True)
    instance.setSourceUrl('')
    assert instance.canStart is False
    assert instance.start() is False
    assert 'не по RTSP' in instance.status


def test_srt_is_not_supported_yet():
    instance = runtime(**{'video-broadcast/protocol': 'srt'})
    instance.setVideoAvailable(True)
    instance.setSourceUrl('rtsp://camera/live')
    assert instance.canStart is False
    assert instance.start() is False
    assert 'SRT ще не підтримується' in instance.status


def test_start_passes_both_addresses_and_reports_live():
    instance = runtime()
    seen = []
    instance._factory = lambda source, destination: seen.append((source, destination)) or FakeTransport()
    instance.setVideoAvailable(True)
    instance.setSourceUrl('rtsp://camera:554/stream=0')
    assert instance.canStart is True
    assert instance.start() is True
    assert 'Підключаюся' in instance.status
    assert wait_live(instance)
    assert seen == [('rtsp://camera:554/stream=0', 'rtsp://example.test/live')]
    assert instance.streaming is True
    assert instance.status == 'Трансляція йде.'
    assert instance.statusLevel == 'ok'


def test_live_seconds_and_elapsed_text_follow_transport():
    instance = runtime()
    transport = FakeTransport()
    instance._factory = lambda source, destination: transport
    instance.setVideoAvailable(True)
    instance.setSourceUrl('rtsp://camera/live')
    instance.start()
    assert wait_live(instance)
    transport.live_seconds = 75
    instance._tick()
    assert instance.liveSeconds == 75
    assert instance.elapsedText == '01:15'


def test_stop_tells_transport_and_clears_state():
    instance = runtime()
    transport = FakeTransport()
    instance._factory = lambda source, destination: transport
    instance.setVideoAvailable(True)
    instance.setSourceUrl('rtsp://camera/live')
    instance.start()
    assert wait_live(instance)
    events = []
    instance.streamingChanged.connect(lambda: events.append(instance.streaming))
    assert instance.stop() is True
    assert transport.stopped is True
    assert instance.streaming is False
    assert instance.liveSeconds == 0
    assert instance.status == 'Трансляцію зупинено.'
    assert events == [False]


def test_video_loss_stops_the_broadcast_with_a_plain_reason():
    instance = runtime()
    transport = FakeTransport()
    instance._factory = lambda source, destination: transport
    instance.setVideoAvailable(True)
    instance.setSourceUrl('rtsp://camera/live')
    instance.start()
    assert wait_live(instance)
    instance.setVideoAvailable(False)
    assert transport.stopped is True
    assert instance.streaming is False
    assert 'Відео зникло' in instance.status


def test_transport_error_is_reported_in_plain_words_and_stops():
    instance = runtime()
    transport = FakeTransport()
    instance._factory = lambda source, destination: transport
    instance.setVideoAvailable(True)
    instance.setSourceUrl('rtsp://camera/live')
    instance.start()
    assert wait_live(instance)
    transport.state = 'error'
    transport.reason = 'destination-refused'
    instance._tick()
    assert instance.streaming is False
    assert transport.stopped is True
    assert instance.statusLevel == 'error'
    assert 'Сервер трансляції відмовив' in instance.status


def test_failed_handshake_is_reported_without_claiming_success():
    instance = runtime()
    instance._factory = lambda source, destination: BrokenTransport()
    instance.setVideoAvailable(True)
    instance.setSourceUrl('rtsp://camera/live')
    instance.start()
    deadline = time.monotonic() + 1.0
    while time.monotonic() < deadline and instance.statusLevel != 'error':
        instance._tick()
        time.sleep(0.01)
    assert instance.streaming is False
    assert instance.statusLevel == 'error'
    assert 'Сервер трансляції відмовив' in instance.status


def test_streaming_and_recording_are_independent():
    instance = runtime()
    assert not hasattr(instance, 'recording')
    assert not hasattr(instance, 'setRecordingActive')
