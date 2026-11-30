"""The broadcast runtime: clean passthrough, the composed picture, and honest states."""

import time

from PySide6.QtCore import QCoreApplication

from broadcast_runtime import BroadcastRuntime


class FakeSettings:
    def __init__(self, values=None):
        self.values = dict(values or {})

    def value(self, key, default=''):
        return self.values.get(key, default)

    def setValue(self, key, value):
        self.values[key] = value


class FakeTransport:
    def __init__(self, ok=True, state='live', reason=''):
        self.ok = ok
        self.state = state
        self.reason = reason
        self.started = False
        self.stopped = False
        self.live_seconds = 0
        self.packets = 0
        self.pushed = []

    def start(self):
        self.started = True
        return self.ok

    def stop(self):
        self.stopped = True

    def push_image(self, image):
        self.pushed.append(image)
        return True

    def send(self, packet):
        self.pushed.append(packet)
        return True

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


def runtime(values=None, encoder_available=True, passthrough=None, composed=None):
    app()
    settings = {'video-broadcast/destination': 'rtsp://example.test/live'}
    settings.update(values or {})
    passthrough = passthrough or FakeTransport()
    composed = composed or FakeTransport(state='connecting')
    return (
        BroadcastRuntime(
            FakeSettings(settings),
            passthrough_factory=lambda source, destination: passthrough,
            composed_factory=lambda destination, options: composed,
            encoder_available=encoder_available,
        ),
        passthrough,
        composed,
    )


def wait_live(instance, timeout=1.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        instance._tick()
        if instance.streaming:
            return True
        time.sleep(0.01)
    return False


def test_clean_broadcast_needs_camera_rtsp_and_rtsp_destination():
    instance, _, _ = runtime()
    instance.setVideoAvailable(True)
    instance.setSourceUrl('rtsp://camera/live')
    assert instance.options['content'] == 'clean'
    assert instance.canStart is True


def test_clean_broadcast_refuses_a_non_rtsp_destination():
    instance = BroadcastRuntime(
        FakeSettings({'video-broadcast/destination': 'srt://host:9000'}),
        encoder_available=True,
    )
    instance.setVideoAvailable(True)
    instance.setSourceUrl('rtsp://camera/live')
    assert instance.start() is False
    assert 'лише на RTSP' in instance.status


def test_clean_broadcast_requires_an_rtsp_source():
    instance, _, _ = runtime()
    instance.setVideoAvailable(True)
    instance.setSourceUrl('')
    assert instance.canStart is False
    assert instance.start() is False
    assert 'ще не знає формату відео' in instance.status


def test_clean_broadcast_taps_video_the_camera_pushes_when_rtsp_is_unavailable():
    instance, _, _ = runtime()
    tapped = FakeTransport(state='connecting')
    seen = []
    instance._tap_factory = lambda destination, codec: seen.append((destination, codec)) or tapped
    instance.setVideoAvailable(True)
    instance.setSourceUrl('')
    instance.setPushSource('h265')
    assert instance.canStart is True
    assert instance.start() is True
    assert wait_live(instance)
    assert seen == [('rtsp://example.test/live', 'h265')]
    packet = b'\x80\x60' + b'\x00' * 10
    assert instance.pushPacket(packet) is True
    assert tapped.pushed == [packet], 'the tapped packet goes to the same publisher'


def test_clean_broadcast_uses_the_passthrough_and_reports_live():
    instance, passthrough, _ = runtime()
    seen = []
    instance._passthrough_factory = lambda source, destination: seen.append((source, destination)) or passthrough
    instance.setVideoAvailable(True)
    instance.setSourceUrl('rtsp://camera:554/stream=0')
    assert instance.start() is True
    assert wait_live(instance)
    assert seen == [('rtsp://camera:554/stream=0', 'rtsp://example.test/live')]
    assert instance.status == 'Трансляція йде.'
    assert instance.needsFrames is False


def test_composed_broadcast_requires_the_shipped_encoder():
    instance, _, _ = runtime(encoder_available=False)
    instance.setVideoAvailable(True)
    instance.setOption('content', 'screen')
    assert instance.canStart is False
    assert instance.start() is False
    assert 'потрібен кодувальник' in instance.status


def test_composed_broadcast_uses_the_encoder_and_takes_pictures():
    instance, passthrough, composed = runtime()
    instance.setVideoAvailable(True)
    assert instance.setOption('content', 'screen') is True
    seen = []
    instance._composed_factory = lambda destination, options: seen.append((destination, options)) or composed
    assert instance.start() is True
    assert instance.composed is True
    assert instance.needsFrames is True
    assert wait_live(instance)
    assert seen and seen[0][0] == 'rtsp://example.test/live'
    assert seen[0][1]['content'] == 'screen'
    assert passthrough.started is False
    assert instance.pushImage('picture') is True
    assert composed.pushed == ['picture']


def test_composed_waits_for_the_first_picture_then_becomes_live():
    instance, _, composed = runtime()
    instance.setVideoAvailable(True)
    instance.setOption('content', 'screen')
    instance.start()
    assert wait_live(instance)
    assert instance.status == 'Чекаю перший кадр для трансляції…'
    composed.state = 'live'
    instance._tick()
    assert instance.status == 'Трансляція йде.'


def test_options_are_validated_saved_and_locked_while_streaming():
    settings = FakeSettings({'video-broadcast/destination': 'rtsp://example.test/live'})
    instance = BroadcastRuntime(
        settings,
        passthrough_factory=lambda s, d: FakeTransport(),
        composed_factory=lambda d, o: FakeTransport(),
        encoder_available=True,
    )
    assert instance.setOption('content', 'wat') is False
    assert instance.setOption('size', '720') is True
    assert settings.value('video-broadcast/size') == '720'
    assert instance.setOption('osd', '0') is True
    instance.setVideoAvailable(True)
    instance.setSourceUrl('rtsp://camera/live')
    instance.start()
    assert wait_live(instance)
    assert instance.setOption('size', '480') is False


def test_compose_fps_and_size_come_from_the_choices():
    instance, _, _ = runtime()
    assert instance.composeFps == 30
    instance.setOption('fps', '60')
    assert instance.composeFps == 60
    assert instance.options['size'] == '720'


def test_video_loss_stops_either_kind_of_broadcast():
    instance, passthrough, _ = runtime()
    instance.setVideoAvailable(True)
    instance.setSourceUrl('rtsp://camera/live')
    instance.start()
    assert wait_live(instance)
    instance.setVideoAvailable(False)
    assert passthrough.stopped is True
    assert instance.streaming is False
    assert 'Відео зникло' in instance.status


def test_encoder_error_is_reported_in_plain_words():
    instance, _, composed = runtime()
    instance.setVideoAvailable(True)
    instance.setOption('content', 'custom')
    instance.start()
    assert wait_live(instance)
    composed.state = 'error'
    composed.reason = 'destination-refused'
    instance._tick()
    assert instance.streaming is False
    assert instance.statusLevel == 'error'
    assert 'Сервер трансляції відмовив' in instance.status


def test_a_failed_handshake_never_claims_success():
    instance, _, _ = runtime()
    instance._composed_factory = lambda destination, options: BrokenTransport()
    instance.setVideoAvailable(True)
    instance.setOption('content', 'screen')
    instance.start()
    deadline = time.monotonic() + 1.0
    while time.monotonic() < deadline and instance.statusLevel != 'error':
        instance._tick()
        time.sleep(0.01)
    assert instance.streaming is False
    assert 'Сервер трансляції відмовив' in instance.status


def test_streaming_and_recording_are_independent():
    instance, _, _ = runtime()
    assert not hasattr(instance, 'recording')
    assert not hasattr(instance, 'setRecordingActive')
