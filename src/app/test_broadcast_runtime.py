"""The broadcast runtime: the pilot's choice of picture, no second camera connection, a secret
address, honest states, retries after a drop and waiting for the video to come back."""

from PySide6.QtCore import QCoreApplication

import broadcast_runtime
from broadcast_runtime import RETRY_SECONDS, TEXT, BroadcastRuntime


class FakeSettings:
    def __init__(self, values=None):
        self.values = dict(values or {})

    def value(self, key, default=''):
        return self.values.get(key, default)

    def setValue(self, key, value):
        self.values[key] = value

    def remove(self, key):
        self.values.pop(key, None)


class FakeVault:
    available = True

    def __init__(self):
        self.data = {}

    def put(self, key, value):
        self.data[key] = bytes(value)

    def get(self, key):
        return self.data.get(key)

    def delete(self, key):
        self.data.pop(key, None)


class FakeTransport:
    def __init__(self, ok=True, state='live', reason=''):
        self.ok = ok
        self.state = state
        self.reason = reason
        self.started = False
        self.stopped = False
        self.live_seconds = 0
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
        return {'state': self.state, 'reasonCode': self.reason, 'liveSeconds': self.live_seconds}


class Clock:
    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now


def app():
    return QCoreApplication.instance() or QCoreApplication([])


def make(settings=None, url='rtmp://a.rtmp.youtube.com/live2/SECRET-KEY', encoder=True, transports=None):
    app()
    made = []
    queue = list(transports or [])

    def factory(*args):
        transport = queue.pop(0) if queue else FakeTransport()
        made.append((args, transport))
        return transport

    clock = Clock()
    vault = FakeVault()
    runtime = BroadcastRuntime(
        settings=FakeSettings(settings),
        vault=vault,
        encoder_factory=factory,
        tap_factory=factory,
        encoder_available=encoder,
        clock=clock,
    )
    if url:
        assert runtime.saveDestination(url)
    return runtime, made, clock, vault


def settle(runtime):
    """Let the worker thread finish opening, then apply its result as the timer would."""
    import time

    for _ in range(100):
        with runtime._lock:
            if runtime._result is not None:
                break
        time.sleep(0.01)
    runtime._tick()


def test_the_address_is_a_secret_and_shown_masked():
    runtime, _, _, vault = make(url='rtsp://pilot:hunter2@media.example:8554/drone1')
    settings = runtime._settings.values
    assert vault.data['broadcast/destination'] == b'rtsp://pilot:hunter2@media.example:8554/drone1'
    assert all('hunter2' not in str(value) for value in settings.values())
    assert runtime.destinationMasked == 'rtsp://pilot:•••@media.example:8554/drone1'
    assert 'hunter2' not in runtime.destinationMasked
    assert runtime.protocol == 'rtsp'


def test_rtmp_stream_key_and_srt_options_are_hidden():
    runtime, _, _, _ = make()
    assert runtime.destinationMasked == 'rtmp://a.rtmp.youtube.com/live2/•••'
    assert runtime.saveDestination('srt://srt.example:9000?streamid=publish:drone&passphrase=topsecret')
    assert runtime.destinationMasked == 'srt://srt.example:9000?•••'


def test_old_plain_address_moves_into_the_vault():
    runtime, _, _, vault = make(settings={'video-broadcast/destination': 'rtmp://x.example/app/KEY'}, url='')
    assert vault.data['broadcast/destination'] == b'rtmp://x.example/app/KEY'
    assert 'video-broadcast/destination' not in runtime._settings.values
    assert runtime.destinationSet


def test_without_a_vault_the_address_is_kept_for_this_session_only():
    app()
    settings = FakeSettings()
    runtime = BroadcastRuntime(settings=settings, encoder_available=True)
    assert runtime.saveDestination('rtmp://x.example/app/KEY')
    assert runtime.status == TEXT['saved-session']
    assert all('KEY' not in str(v) for v in settings.values.values())
    assert not runtime.destinationPersistent


def test_bad_addresses_are_explained():
    runtime, _, _, _ = make(url='')
    assert not runtime.saveDestination('http://example.com/live')
    assert 'rtsp://' in runtime.status and 'srt://' in runtime.status
    assert runtime.checkDestination('srt://example.com') != ''  # SRT needs a port
    assert runtime.checkDestination('rtmps://live-api-s.facebook.com:443/rtmp/KEY') == ''
    assert not runtime.destinationSet


def test_the_live_button_toggles():
    runtime, made, _, _ = make()
    runtime.setVideoAvailable(True)
    runtime.toggle()
    assert runtime.active
    settle(runtime)
    assert made and made[0][1].started
    runtime.toggle()
    assert not runtime.active and made[0][1].stopped


def test_three_choices_of_what_goes_on_air():
    runtime, made, _, _ = make()
    runtime.setVideoAvailable(True)
    for content, osd, windows in (('clean', False, False), ('osd', True, False), ('screen', True, True)):
        assert runtime.setOption('content', content)
        assert (runtime.withOsd, runtime.withWindows) == (osd, windows)
    runtime.setOption('content', 'osd')
    runtime.start()
    settle(runtime)
    assert runtime.needsFrames  # the flight screen composes video + OSD for the broadcast
    assert runtime.pushImage('picture')
    assert made[0][1].pushed == ['picture']


def test_options_from_older_versions_are_mapped():
    runtime, _, _, _ = make(settings={'video-broadcast/content': 'custom', 'video-broadcast/overlays': '1'})
    assert runtime.options['content'] == 'screen'
    runtime, _, _, _ = make(settings={'video-broadcast/content': 'custom', 'video-broadcast/osd': '1'})
    assert runtime.options['content'] == 'osd'
    runtime, _, _, _ = make(settings={'video-broadcast/fps': 'source'})
    assert runtime.options['fps'] == '30'


def test_clean_video_never_opens_a_second_camera_connection():
    runtime, made, _, _ = make()
    runtime.setSourceUrl('rtsp://192.168.1.10/stream=0')  # ignored on purpose
    runtime.setVideoAvailable(True)
    runtime.start()
    settle(runtime)
    args, _ = made[0]
    assert args[0] == 'rtmp://a.rtmp.youtube.com/live2/SECRET-KEY'
    assert '192.168.1.10' not in repr(args)
    assert runtime._mode == 'clean'
    assert not runtime.needsFrames  # clean frames come from the player, not the composition


class Frame:
    def __init__(self, tag):
        self.tag = tag

    def toImage(self):
        return 'image-' + self.tag


def test_clean_frames_come_from_the_main_player_at_the_broadcast_rate():
    runtime, made, clock, _ = make()
    runtime.setVideoAvailable(True)
    runtime.start()
    settle(runtime)
    runtime._sink_frame(Frame('a'))
    clock.now += 0.001
    runtime._sink_frame(Frame('b'))  # too soon for 30 fps: skipped
    clock.now += 0.04
    runtime._sink_frame(Frame('c'))
    assert made[0][1].pushed == ['image-a', 'image-c']


def test_pushed_camera_packets_go_out_untouched_to_a_plain_rtsp_server():
    runtime, made, _, _ = make(url='rtsp://media.example:8554/drone1')
    runtime.setPushSource('h265')
    runtime.setVideoAvailable(True)
    runtime.start()
    settle(runtime)
    assert runtime._mode == 'tap'
    assert made[0][0] == ('rtsp://media.example:8554/drone1', 'h265')
    assert runtime.pushPacket(b'rtp')


def test_pushed_video_to_rtmp_or_a_login_is_encoded_from_frames():
    for url in ('rtmp://x.example/app/KEY', 'rtsp://u:p@media.example/drone', 'rtsps://media.example/drone'):
        runtime, _, _, _ = make(url=url)
        runtime.setPushSource('h265')
        runtime.setVideoAvailable(True)
        runtime.start()
        settle(runtime)
        assert runtime._mode == 'clean', url


def test_live_only_when_the_transport_says_so():
    connecting = FakeTransport(state='connecting')
    runtime, _, _, _ = make(transports=[connecting])
    runtime.setVideoAvailable(True)
    runtime.start()
    settle(runtime)
    assert runtime.active and not runtime.streaming
    connecting.state = 'live'
    connecting.live_seconds = 65
    runtime._tick()
    assert runtime.streaming and runtime.status == TEXT['live']
    assert runtime.elapsedText == '01:05'


def test_a_dropped_server_is_retried_every_five_seconds():
    first = FakeTransport()
    second = FakeTransport(state='connecting')  # never reaches the server: the count goes on
    runtime, made, clock, _ = make(transports=[first, second])
    runtime.setVideoAvailable(True)
    runtime.start()
    settle(runtime)
    runtime._tick()
    assert runtime.streaming
    first.state, first.reason = 'error', 'destination-unreachable'
    runtime._tick()
    assert runtime.active and not runtime.streaming
    assert RETRY_SECONDS == 5
    assert '5 с' in runtime.status and 'спроба 1' in runtime.status
    runtime._tick()
    assert len(made) == 1  # waits for the pause
    clock.now += RETRY_SECONDS
    runtime._tick()
    settle(runtime)
    assert len(made) == 2 and second.started
    # The pause stays 5 s however many attempts fail.
    second.state, second.reason = 'error', 'destination-unreachable'
    runtime._tick()
    assert '5 с' in runtime.status and 'спроба 2' in runtime.status


def test_what_waiting_cannot_fix_stops_the_broadcast():
    broken = FakeTransport(ok=True, state='error', reason='destination-invalid')
    runtime, _, _, _ = make(transports=[broken])
    runtime.setVideoAvailable(True)
    runtime.start()
    settle(runtime)
    runtime._tick()
    assert not runtime.active
    assert runtime.status == broadcast_runtime.REASONS['destination-invalid']


def test_lost_video_pauses_and_returning_video_resumes():
    first, second = FakeTransport(), FakeTransport()
    runtime, made, _, _ = make(transports=[first, second])
    runtime.setVideoAvailable(True)
    runtime.start()
    settle(runtime)
    runtime.setVideoAvailable(False)
    assert first.stopped and runtime.active
    assert runtime.status == TEXT['video-lost']
    runtime.setVideoAvailable(True)
    settle(runtime)
    assert len(made) == 2 and second.started


def test_start_before_the_video_waits_for_it():
    runtime, made, _, _ = make()
    runtime.start()
    assert runtime.active and runtime.status == TEXT['waiting-video'] and not made
    runtime.setVideoAvailable(True)
    settle(runtime)
    assert made


def test_no_address_or_no_encoder_is_explained():
    runtime, _, _, _ = make(url='')
    assert not runtime.start()
    assert runtime.status == TEXT['no-destination']
    runtime, made, _, _ = make(encoder=False)
    runtime.setVideoAvailable(True)
    runtime.start()
    assert not runtime.active and runtime.status == TEXT['no-encoder'] and not made


def test_settings_and_address_are_locked_while_broadcasting():
    runtime, _, _, _ = make()
    runtime.start()
    assert not runtime.setOption('quality', 'high')
    assert not runtime.saveDestination('rtmp://other.example/app/KEY')
    assert not runtime.clearDestination()
    runtime.stop()
    assert runtime.setOption('quality', 'high')
    assert runtime.clearDestination() and not runtime.destinationSet
