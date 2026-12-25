"""The broadcast runtime: the pilot's choice of picture, no second camera connection, a secret
address, honest states, retries after a drop, and a broadcast that survives a lost drone signal."""

import pytest
from PySide6.QtCore import QCoreApplication

import broadcast_runtime
import camera_only
from broadcast_runtime import RETRY_SECONDS, TEXT, BroadcastRuntime

# Every runtime a test makes is kept until the process ends. A runtime's connecting thread holds it; when that thread
# dropped the last reference, Python destroyed the QObject and its timer IN THAT THREAD, and a later test's Qt event
# loop crashed (access violation on the Windows release runner, 2.1.10). In the station the runtime lives as long as
# the program, so only the tests let go of it.
_KEPT: list = []


@pytest.fixture(autouse=True)
def _kept_until_the_end(monkeypatch):
    original = BroadcastRuntime.__init__

    def init(self, *args, **kwargs):
        original(self, *args, **kwargs)
        _KEPT.append(self)

    monkeypatch.setattr(BroadcastRuntime, '__init__', init)
    yield
    for runtime in _KEPT:
        runtime._timer.stop()  # on the main thread, where the timer lives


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
        placeholder=lambda width, height, seconds: ('card', width, height, seconds),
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


def test_without_a_vault_the_address_is_kept_for_this_session_only():
    app()
    settings = FakeSettings()
    runtime = BroadcastRuntime(settings=settings, encoder_available=True)
    assert runtime.saveDestination('rtmp://x.example/app/KEY')
    assert runtime.status == TEXT['saved-session']
    assert all('KEY' not in str(v) for v in settings.values.values())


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


def test_everything_as_on_the_screen_has_camera_2_too():
    runtime, _, _, _ = make()
    runtime.setOption('second', '0')
    for content, second in (('screen', True), ('osd', False), ('clean', False)):
        runtime.setOption('content', content)
        assert runtime.withSecond is second, content


def test_the_viewers_see_the_map_until_the_pilot_hides_it():
    """Owner 2026-12-24: «ні, типово не прихована». May change while on air; a saved choice stays."""
    assert make({'video-broadcast/content': 'screen'})[0].withMap, 'a new station'
    assert not make({'video-broadcast/content': 'screen', 'video-broadcast/map': '0'})[0].withMap, 'hidden by the pilot'
    # a station updated from before the switch: only the old choices are stored
    runtime, _, _, _ = make({'video-broadcast/content': 'screen', 'video-broadcast/second': '1'})
    assert runtime.withWindows and runtime.withMap
    runtime.setVideoAvailable(True)
    runtime.start()
    settle(runtime)
    assert runtime.setOption('map', '0') and not runtime.withMap
    assert runtime.setOption('map', '1') and runtime.withMap
    runtime.stop()
    for content in ('clean', 'osd'):
        runtime.setOption('content', content)
        assert not runtime.withMap, 'a mode without windows never has it'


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


def test_an_unknown_frame_rate_falls_back():
    runtime, _, _, _ = make(settings={'video-broadcast/fps': 'source'})
    assert runtime.options['fps'] == '30'


def test_clean_video_never_opens_a_second_camera_connection():
    runtime, made, _, _ = make()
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


def test_lost_drone_signal_never_stops_the_broadcast():
    transport = FakeTransport()
    transport.size = (1280, 720)
    runtime, made, clock, _ = make(transports=[transport])
    runtime.setVideoAvailable(True)
    runtime.start()
    settle(runtime)
    runtime._tick()
    assert runtime.streaming
    runtime.setVideoAvailable(False)
    assert runtime.active and runtime.streaming and not transport.stopped
    assert runtime.status == TEXT['video-lost']
    assert transport.pushed[-1] == ('card', 1280, 720, 0), 'viewers see the no-signal card at once'
    clock.now += 12
    runtime._tick()
    assert transport.pushed[-1] == ('card', 1280, 720, 12), 'the card shows the time since the loss'
    # Frames of a frozen or black picture are not sent while the signal is lost.
    runtime._last_sink_frame = 0
    runtime._sink_frame(Frame('frozen'))
    assert 'image-frozen' not in transport.pushed
    runtime.setVideoAvailable(True)
    assert runtime.status == TEXT['live'] and len(made) == 1, 'the same broadcast goes on'


def test_a_broadcast_started_without_video_goes_on_air_with_the_card():
    runtime, made, _, _ = make()
    runtime.start()
    settle(runtime)
    transport = made[0][1]
    assert transport.pushed and transport.pushed[0][0] == 'card'
    assert transport.pushed[0][1:3] == (1280, 720), 'a 16:9 card at the chosen height'


def test_composed_pictures_wait_while_the_signal_is_lost():
    runtime, made, _, _ = make()
    runtime.setOption('content', 'screen')
    runtime.setVideoAvailable(True)
    runtime.start()
    settle(runtime)
    assert runtime.needsFrames and runtime.pushImage('screen-picture')
    runtime.setVideoAvailable(False)
    assert not runtime.needsFrames, 'the flight screen stops composing for the broadcast'
    assert not runtime.pushImage('frozen-picture')
    assert 'frozen-picture' not in made[0][1].pushed


def test_a_minimised_window_does_not_stop_the_broadcasts_picture(monkeypatch):
    from PySide6.QtGui import QImage

    monkeypatch.setattr('camera_only.draw_mark', lambda *a: None)
    monkeypatch.setattr('camera_only.MAKER', camera_only.Maker(submit=lambda job, gave_up: job()))  # at once, no thread

    class Camera:
        def toImage(self):
            image = QImage(192, 108, QImage.Format.Format_RGB32)
            image.fill(0xFF00FF00)
            return image

    runtime, made, _, _ = make()
    runtime.setOption('content', 'screen')
    runtime.setVideoAvailable(True)
    runtime.start()
    settle(runtime)
    pushed = made[0][1].pushed
    screen = QImage(640, 400, QImage.Format.Format_RGB32)
    assert runtime.pushImage(screen)
    runtime._sink_frame(Camera())
    assert pushed[-1] is screen, 'the screen is drawn: only its own pictures'
    runtime.setScreenHidden(True)
    runtime._sink_frame(Camera())
    assert pushed[-1] is not screen and (pushed[-1].width(), pushed[-1].height()) == (640, 400)
    count = len(pushed)
    runtime.setVideoAvailable(False)
    runtime._sink_frame(Camera())
    assert not any(getattr(p, 'width', None) for p in pushed[count:]), 'no signal: the card, never an old picture'


def test_the_no_signal_card_draws():
    """Drawn in a GUI application of its own, as in the station."""
    import os
    import subprocess
    import sys
    from pathlib import Path

    script = (
        "from PySide6.QtGui import QGuiApplication\n"
        "app = QGuiApplication([])\n"
        "import broadcast_runtime\n"
        "image = broadcast_runtime.placeholder_image(640, 360, 75)\n"
        "plain = image.pixelColor(5, 5).name()\n"
        "inked = sum(image.pixelColor(x, y).name() != plain for x in range(0, 640, 4) for y in range(150, 210, 3))\n"
        "print(image.width(), image.height(), inked)\n"
    )
    env = dict(os.environ, QT_QPA_PLATFORM='offscreen')
    out = subprocess.run(
        [sys.executable, '-c', script], cwd=Path(__file__).parent, env=env, capture_output=True, text=True, timeout=60
    )
    assert out.returncode == 0, out.stderr
    width, height, inked = map(int, out.stdout.split()[-3:])
    assert (width, height) == (640, 360)
    assert inked > 20, 'the card carries its text'


class Awake:
    def __init__(self):
        self.states = []

    def set(self, active):
        self.states.append(bool(active))
        return True


def test_windows_stays_awake_while_live_is_on():
    app()
    awake = Awake()
    runtime = BroadcastRuntime(
        settings=FakeSettings(),
        encoder_available=True,
        keep_awake=awake,
        encoder_factory=lambda *a: FakeTransport(),
        placeholder=None,
    )
    runtime.saveDestination('rtmp://x.example/app/KEY')
    runtime.start()
    runtime.stop()
    assert awake.states == [True, False]


def test_a_slow_uplink_restarts_the_broadcast_at_a_lower_bitrate():
    first, second = FakeTransport(), FakeTransport()
    runtime, made, clock, _ = make(transports=[first, second])
    runtime.setVideoAvailable(True)
    runtime.start()
    settle(runtime)
    assert made[0][0][1]['bitrate'] == 2_500_000
    first.packets = 0
    first.snapshot = lambda: {'state': 'live', 'reasonCode': '', 'liveSeconds': 1, 'packets': first.packets}
    for _ in range(20):
        clock.now += 1
        first.packets += 10  # 10 of 30 frames a second get through
        runtime._tick()
        if len(made) > 1 or first.stopped:
            break
    settle(runtime)
    assert first.stopped and len(made) == 2
    assert made[1][0][1]['bitrate'] == 1_500_000
    assert runtime.bitrateText == '1,5 Мбіт/с'


def test_an_address_that_cannot_be_parsed_is_explained_not_raised():
    import broadcast_destination as bd

    assert bd.problem('rtsp://[') == 'host'
    assert bd.masked('rtsp://[') == 'rtsp://•••'
    runtime, _, _, _ = make(settings={'video-broadcast/destination': 'rtsp://['}, url='')
    assert not runtime.destinationSet, 'a broken old address is dropped, the station still starts'


def test_a_refused_delete_is_reported_and_the_address_kept():
    runtime, _, _, vault = make()

    def refuse(key):
        raise OSError('CredDeleteW failed')

    vault.delete = refuse
    assert not runtime.clearDestination()
    assert runtime.status == TEXT['clear-failed']
    assert runtime.destinationSet


def test_a_cancelled_attempt_is_never_taken_for_a_newer_one():
    import threading

    gate = threading.Event()
    slow, fresh = FakeTransport(), FakeTransport()
    order = [slow, fresh]

    def factory(*args):
        transport = order.pop(0)
        if transport is slow:
            gate.wait(2)
        return transport

    app()
    runtime = BroadcastRuntime(
        settings=FakeSettings(), encoder_factory=factory, encoder_available=True, placeholder=None, clock=Clock()
    )
    runtime.saveDestination('rtmp://x.example/app/KEY')
    runtime.setVideoAvailable(True)
    runtime.start()  # the first attempt hangs while opening
    runtime.stop()
    runtime.start()
    settle(runtime)
    assert runtime._transport is fresh
    gate.set()
    import time

    for _ in range(100):
        if slow.stopped:
            break
        time.sleep(0.01)
    assert slow.stopped, 'the cancelled attempt closes its own transport'
    runtime._tick()
    assert runtime._transport is fresh


def test_the_usb_cameras_window_on_air_only_when_chosen():
    import broadcast_runtime as br

    assert br.DEFAULTS['second'] == '0'
    assert br.BroadcastRuntime._choose_mode({'content': 'clean', 'second': '0'}) == 'clean'
    # «основне + тепловізор» with clean video: its window composed over the main video
    assert br.BroadcastRuntime._choose_mode({'content': 'clean', 'second': '1'}) == 'composed'


def test_the_cameras_sound_on_air_is_a_choice_on_by_default_and_changes_live():
    """Owner 2026-12-16: «Передавати звук». Off: the camera's sound never reaches the encoder (its track carries
    silence, RTMP servers expect one); it may change while on air."""
    import broadcast_runtime as br

    assert br.DEFAULTS['sound'] == '1'
    runtime, made, _, _ = make()
    assert runtime.options['sound'] == '1'
    runtime.setVideoAvailable(True)
    runtime.start()
    settle(runtime)
    transport = made[0][1]
    heard = []
    transport.push_audio = heard.append
    runtime.pushAudio(b'\x01\x02' * 960, 0.0)
    assert len(heard) == 1
    assert runtime.setOption('sound', '0'), 'live, unlike the other settings'
    assert not runtime.setOption('quality', 'high')
    runtime.pushAudio(b'\x01\x02' * 960, 0.0)
    assert len(heard) == 1, 'off: nothing of the camera\'s sound on air'
    assert runtime.setOption('sound', '1')
    runtime.pushAudio(b'\x01\x02' * 960, 0.0)
    assert len(heard) == 2
    runtime.stop()
