"""The camera's microphone on the station (camera_audio): Opus in the video's stream → played, recorded, broadcast."""

import socket
import struct
import sysconfig
import time
from pathlib import Path

import pytest
from PySide6.QtCore import QCoreApplication

import camera_audio as ca
import rtp_relay

APP = QCoreApplication.instance() or QCoreApplication([])
TONE = Path(__file__).resolve().parents[2] / "tools" / "virtual_camera" / "tone.opus"


def tone_packets():
    data, out, i = TONE.read_bytes(), [], 0
    while i < len(data):
        (n,) = struct.unpack_from("!H", data, i)
        out.append(data[i + 2 : i + 2 + n])
        i += 2 + n
    return out


def rtp(seq, payload, ssrc=7, pt=98):
    return struct.pack("!BBHII", 0x80, pt, seq & 0xFFFF, seq * 960, ssrc) + payload


def fake_decoder():
    return lambda payload: payload[:1] * ca.FRAME_BYTES  # a piece «decoded» from its first byte


class Clock:
    def __init__(self):
        self.t = 100.0

    def __call__(self):
        return self.t


class Sink:
    def __init__(self):
        self.data = b""
        self.volume = None
        self.stopped = False

    def write(self, pcm):
        self.data += pcm

    def setVolume(self, volume):
        self.volume = volume

    def stop(self):
        self.stopped = True


class Relay:
    on_audio = None


class Devices:
    activeId = "cam"


class Connections:
    def __init__(self, relay):
        self.relay = relay

    def relay_for(self, device_id):
        return self.relay


def runtime(tmp_path, relay=None, sinks=None, clock=None):
    sinks = sinks if sinks is not None else []

    def make_sink():
        sinks.append(Sink())
        return sinks[-1]

    r = ca.AudioRuntime(
        Devices(),
        Connections(relay),
        store_path=tmp_path / "camera-audio.json",
        sink_factory=make_sink,
        decoder_factory=fake_decoder,
        clock=clock or Clock(),
        run_async=False,
        cleaner_factory=None,  # the fake decoder's bytes as they are
        gain_factory=None,
    )
    r._look()
    return r, sinks


# --- the stream itself ----------------------------------------------------------------------------------------


def test_real_opus_from_the_virtual_camera_decodes_to_the_beeping_tone():
    stream = ca.OpusStream()
    pieces = []
    sent = [payload for payload in tone_packets() if len(payload) > 2]  # DTX frames never leave the camera
    for k, payload in enumerate(sent):
        pieces += stream.feed(rtp(k, payload), k * 0.02)
    assert len(pieces) >= 95 and all(len(p) == ca.FRAME_BYTES for p in pieces)
    levels = [ca.level_db(p) for p in pieces[2:30]]
    assert max(levels) > -15  # the beep (0.3 of full scale ≈ −10 dB)
    assert min(levels) == ca.LEVEL_FLOOR_DB  # and the silence between beeps


def test_packets_out_of_order_come_out_in_order_and_a_lost_one_is_silence():
    stream = ca.OpusStream(fake_decoder)
    out = stream.feed(rtp(0, b"\x01"), 0.0)
    out += stream.feed(rtp(2, b"\x03"), 0.001)  # 1 is late
    assert [p[:1] for p in out] == [b"\x01"]
    out += stream.feed(rtp(1, b"\x02"), 0.005)  # it came: both in order
    assert [p[:1] for p in out] == [b"\x01", b"\x02", b"\x03"]
    out = stream.feed(rtp(5, b"\x06"), 0.010)  # 3 and 4 never come
    assert out == []
    out = stream.feed(rtp(6, b"\x07"), 0.010 + ca.JITTER_S + 0.001)
    assert [p[:1] for p in out] == [b"\x00", b"\x00", b"\x06", b"\x07"]
    assert stream.lost == 2
    assert stream.feed(rtp(4, b"\x05"), 0.2) == []  # too late: its place was filled


def test_a_long_dropout_brings_no_burst_of_silence_and_a_new_stream_starts_again():
    stream = ca.OpusStream(fake_decoder)
    stream.feed(rtp(0, b"\x01"), 0.0)
    out = stream.feed(rtp(500, b"\x02"), 1.0)
    assert out == []
    out = stream.feed(rtp(501, b"\x03"), 1.0 + ca.JITTER_S + 0.01)
    assert [p[:1] for p in out] == [b"\x02", b"\x03"]  # no 10 s of silence queued up
    out = stream.feed(rtp(9, b"\x04", ssrc=99), 2.0)  # the camera started again
    assert [p[:1] for p in out] == [b"\x04"]


def test_the_relay_hands_sound_aside_and_keeps_it_out_of_the_video():
    receiver = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    receiver.bind(("127.0.0.1", 0))
    receiver.settimeout(2)
    probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    probe.bind(("127.0.0.1", 0))
    port = probe.getsockname()[1]
    probe.close()
    relay = rtp_relay.RtpRelay(port, receiver.getsockname()[1])
    heard = []
    relay.on_audio = lambda data, now: heard.append(data)
    assert relay.start()
    try:
        sender = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sender.sendto(rtp(1, b"opus"), ("127.0.0.1", port))
        video = struct.pack("!BBHII", 0x80, 0x80 | 97, 1, 0, 5) + b"\x26\x01" + b"x" * 50
        sender.sendto(video, ("127.0.0.1", port))
        got, _ = receiver.recvfrom(2048)
        assert got[1] & 0x7F == 97  # only the video reaches the player
        deadline = time.monotonic() + 2
        while not heard and time.monotonic() < deadline:
            time.sleep(0.01)
        assert heard and heard[0].endswith(b"opus")
    finally:
        relay.stop()
        receiver.close()


def test_the_agent_never_protects_the_sound():
    source = (Path(__file__).resolve().parents[1] / "agent" / "uhagent.c").read_text(encoding="utf-8")
    assert "#define AUDIO_PT 98" in source
    assert "(rtp[1] & 0x7F) == AUDIO_PT ||" in source and "== THERMAL_PT) return;" in source


# --- the runtime (QML's cameraAudio) -------------------------------------------------------------------------


def test_sound_plays_records_and_broadcasts_and_mute_is_for_the_speakers_only(tmp_path):
    relay = Relay()
    r, sinks = runtime(tmp_path, relay)
    assert r.state == "waiting" and not r.available
    assert relay.on_audio is not None  # hooked onto the active camera's relay
    handed = []
    r.pcm.connect(lambda pcm, at: handed.append(pcm))
    relay.on_audio(rtp(0, b"\x05"), 1.0)
    assert r.state == "playing" and not r.available, "one loud piece is no sound yet: the tile waits"
    relay.on_audio(rtp(1, b"\x05"), 1.02)
    assert r.state == "playing" and r.available and r.playing and r.text == "звук грає"
    assert sinks[0].data[:1] == b"\x05" and sinks[0].volume == 0.8
    r.setMuted(True)
    assert sinks[0].stopped and r.text.startswith("звук вимкнено на станції")
    relay.on_audio(rtp(2, b"\x06"), 1.04)
    assert len(sinks) == 2 and sinks[1].data == b""  # muted: nothing to the speakers (a fresh one already open)…
    assert [p[:1] for p in handed] == [b"\x05", b"\x05", b"\x06"]  # …but the recording and the broadcast get it
    r.setMuted(False)
    r.setVolume(35)
    relay.on_audio(rtp(3, b"\x07"), 1.06)
    assert sinks[-1].data[:1] == b"\x07" and sinks[-1].volume == 0.35
    again, _ = runtime(tmp_path, Relay())
    assert (again.muted, again.volume) == (False, 35)  # remembered


def test_a_camera_without_sound_says_so_and_no_relay_means_off(tmp_path):
    clock = Clock()
    r, _ = runtime(tmp_path, Relay(), clock=clock)
    clock.t += ca.SILENT_CAMERA_S + 0.1
    r.tick()
    assert r.state == "none" and not r.available
    assert r.text == "камера не надсилає звук", "the image's version unknown: no guess"
    # Live test 2026-12-09: Waybeam's audio.enabled false = the encoder never sends sound, no microphone guess.
    r.firmware_version = lambda: "0.2.8-9452956"
    r.audio_enabled = lambda: False
    assert r.text == "звук вимкнено в прошивці камери · оновіть прошивку"
    r.audio_enabled = lambda: None
    assert r.text == "камера не надсилає звук", "audio.enabled unknown: no microphone guess"
    # Sound on in Waybeam and still none on Uhiles 0.2.8 = no microphone on the board.
    r.audio_enabled = lambda: True
    assert r.text == "камера не надсилає звук: на платі камери немає мікрофона"
    r.firmware_version = lambda: "0.2.6-1a2b3c4"
    assert "оновіть прошивку камери" in r.text
    off, _ = runtime(tmp_path, None)
    assert off.state == "off" and off.text == "звук з’явиться в польоті"


def test_sound_that_stops_is_waiting_again_and_no_sound_device_is_said(tmp_path):
    clock = Clock()
    relay = Relay()
    r, _ = runtime(tmp_path, relay, clock=clock)
    relay.on_audio(rtp(0, b"\x05"), 1.0)
    relay.on_audio(rtp(1, b"\x05"), 1.02)
    clock.t += ca.PLAYING_S + 0.1
    r.tick()
    assert r.state == "waiting" and r.available  # the tile stays; «Обладнання» warns
    nothing = ca.AudioRuntime(
        Devices(), Connections(Relay()), sink_factory=lambda: None, decoder_factory=fake_decoder, run_async=False
    )
    nothing._look()
    nothing._relay.on_audio(rtp(0, b"\x05"), 1.0)
    assert nothing.state == "no-output" and nothing.text == "на цьому ПК немає виходу звуку"


def test_another_camera_gets_its_own_stream_and_the_old_relay_is_let_go(tmp_path):
    first = Relay()
    r, _ = runtime(tmp_path, first)
    second = Relay()
    r._connections.relay = second
    r._look()
    assert first.on_audio is None and second.on_audio is not None
    r.shutdown()
    assert second.on_audio is None


def pump(until, seconds=3.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end and not until():
        APP.processEvents()
        time.sleep(0.01)
    return until()


def test_the_speakers_start_and_play_in_their_own_thread_the_screen_never_waits():
    # 2.1.2, 2026-12-09: the screen stood 1,3 s while the sound output started and ~400 ms every ~15 s in its write.
    import threading

    class SlowSink(Sink):
        def __init__(self):
            super().__init__()
            self.thread = threading.current_thread()
            time.sleep(0.4)  # QAudioSink.start ≈0,5 s on Windows

        def write(self, pcm):
            time.sleep(0.2)  # a slow sound device
            super().write(pcm)

    made = []
    failed = []
    sink = ca.ThreadedSink(lambda: made.append(SlowSink()) or made[-1], 0.5, lambda: failed.append(1))
    start = time.monotonic()
    sink.write(b"\x01" * 10)
    sink.write(b"\x02" * 10)
    sink.setVolume(0.3)
    assert time.monotonic() - start < 0.1  # nothing waited for the device
    assert pump(lambda: made and made[0].volume == 0.3 and len(made[0].data) == 20)
    assert made[0].thread is not threading.main_thread() and not failed
    sink.stop(wait=True)
    assert made[0].stopped


def test_the_sound_outputs_are_listed_off_the_screen_thread_before_pyside_asks(monkeypatch, gui_thread_guard):
    # Bench 2.1.40: PySide's first QMediaDevices.defaultAudioOutput() keeps Python's lock ~1 s, so the whole station
    # stood at its start although the speakers have their own thread.
    import sys
    import threading
    from types import SimpleNamespace

    asked, done = [], threading.Event()

    def listing():
        gui_thread_guard.blocking("sound outputs")
        asked.append("native")

    class Devices_:
        @staticmethod
        def defaultAudioOutput():
            asked.append("pyside")
            done.set()
            return SimpleNamespace(isNull=lambda: True)

    fake = SimpleNamespace(QAudio=None, QAudioFormat=None, QAudioSink=None, QMediaDevices=Devices_)
    monkeypatch.setitem(sys.modules, "PySide6.QtMultimedia", fake)
    monkeypatch.setattr(ca, "list_sound_outputs", listing)
    r = ca.AudioRuntime(Devices(), Connections(Relay()), decoder_factory=fake_decoder, run_async=True)
    with gui_thread_guard():
        r.warm_up()
        assert done.wait(10)  # the speakers' thread needs no turn of the screen's
    assert asked == ["native", "pyside"]
    r.shutdown()


@pytest.mark.skipif(sysconfig.get_platform() != "win-amd64", reason="Qt6Multimedia.dll, Windows x64")
def test_the_pinned_qt_still_exports_the_sound_output_question():
    # A PySide6 upgrade that renames it would bring the ~1 s stall back without a word.
    assert ca.list_sound_outputs()


def test_no_sound_device_in_the_speakers_thread_is_said(tmp_path):
    r = ca.AudioRuntime(
        Devices(), Connections(Relay()), sink_factory=lambda: None, decoder_factory=fake_decoder, run_async=True
    )
    r._look()
    r._take("cam", b"\x05" * ca.FRAME_BYTES, 1.0)
    assert pump(lambda: r.state == "no-output")
    r.shutdown()


def test_a_camera_sending_only_silence_has_no_microphone_and_no_tile(tmp_path):
    # 2.1.2, 2026-12-09: the owner's board has no microphone, Waybeam sends Opus of zeros; the tile showed and «Звук»
    # never said why nothing was heard.
    clock = Clock()
    relay = Relay()
    r, _ = runtime(tmp_path, relay, clock=clock)
    told = []
    r.changed.connect(lambda: told.append(r.state))
    seq = 0

    def send(byte, seconds):
        nonlocal seq
        for _ in range(int(seconds / 0.02)):
            relay.on_audio(rtp(seq, byte), clock.t)
            seq += 1
            clock.t += 0.02

    send(b"\x00", 5)
    # 2.1.5 on the owner's drone: the tile flashed in the first seconds of every flight until «no microphone» was
    # proven. Silence is no sound: no tile from the first piece on, only the verdict waits.
    assert r.state == "playing" and not r.available, "a few quiet seconds: no verdict, and no tile either"
    assert r.text == "чекаю звук від камери"
    send(b"\x00", ca.SILENCE_S)
    assert r.state == "silent" and not r.available and not r.playing
    assert r.text == "камера шле тишу — мабуть, немає мікрофона" and "silent" in told
    send(b"\x05", 0.04)  # real sound: the tile is back at once
    assert r.state == "playing" and r.available and r.text == "звук грає"


def test_a_board_without_microphone_sends_its_noise_floor_and_muting_changes_nothing(tmp_path):
    """«Тести 2.1.3» (2026-12-10): with the station muted (M) «Звук» said «звук вимкнено на станції (M)» and the tile
    stayed. Muting was not it (the decoded sound is looked at either way): the board's empty input is no digital zeros,
    its noise floor (here −55 dBFS) passed the old «peak ≤ 4» test."""
    import struct

    noise = struct.pack("<4h", 60, -58, 41, -60) * (ca.FRAME_BYTES // 8)
    loud = struct.pack("<4h", 3000, -2800, 900, -3100) * (ca.FRAME_BYTES // 8)
    pieces = {b"n": noise, b"l": loud}
    clock, relay = Clock(), Relay()
    r = ca.AudioRuntime(
        Devices(),
        Connections(relay),
        store_path=tmp_path / "camera-audio.json",
        sink_factory=Sink,
        decoder_factory=lambda: lambda payload: pieces[payload[:1]],
        clock=clock,
        run_async=False,
    )
    r._look()
    r.setMuted(True)
    seq = 0

    def send(byte, seconds):
        nonlocal seq
        for _ in range(int(seconds / 0.02)):
            relay.on_audio(rtp(seq, byte), clock.t)
            seq += 1
            clock.t += 0.02

    send(b"n", ca.SILENCE_S + 1)
    assert r.state == "silent" and not r.available, "muted or not: no microphone wins"
    assert r.text == "камера шле лише шум (−55 дБ) — мабуть, немає мікрофона", r.text
    send(b"l", 0.04)
    assert r.state == "playing" and r.available and r.text == "звук вимкнено на станції (S)"
    r.shutdown()


def test_the_tile_never_flashes_for_a_board_without_microphone_at_any_flight_start(tmp_path):
    """2.1.5 on the owner's drone (no microphone on the board): the sound tile showed for the first seconds of EVERY
    «Почати політ» (the relay is made again each flight) until 10 s of silence proved there was none. Now it shows
    only once real sound came; the board's noise and a lone loud piece never show it."""
    import struct

    noise = struct.pack("<4h", 60, -58, 41, -60) * (ca.FRAME_BYTES // 8)
    spike = struct.pack("<4h", 60, 900, 41, -60) * (ca.FRAME_BYTES // 8)  # one odd piece of the board's noise
    loud = struct.pack("<4h", 3000, -2800, 900, -3100) * (ca.FRAME_BYTES // 8)
    pieces = {b"n": noise, b"s": spike, b"l": loud}
    clock = Clock()
    connections = Connections(Relay())
    r = ca.AudioRuntime(
        Devices(),
        connections,
        store_path=tmp_path / "camera-audio.json",
        sink_factory=Sink,
        decoder_factory=lambda: lambda payload: pieces[payload[:1]],
        clock=clock,
        run_async=False,
    )
    r._look()
    shown = []
    r.changed.connect(lambda: shown.append(r.available))
    seq = 0

    def send(byte, seconds):
        nonlocal seq
        for _ in range(max(1, int(seconds / 0.02))):
            connections.relay.on_audio(rtp(seq, byte), clock.t)
            seq += 1
            clock.t += 0.02

    for _flight in range(3):
        connections.relay = Relay()  # «Почати політ»: a new relay for this flight
        r._look()
        send(b"n", 3)
        assert not r.available
        send(b"s", 0.02)
        send(b"n", ca.SILENCE_S + 1)
        assert r.state == "silent"
    assert shown and not any(shown), "the tile never showed, not even for a moment"
    send(b"l", 0.04)
    assert r.available and r.state == "playing", "real sound shows it at once"
    r.shutdown()


def opus_with_dtx(frames):
    """Opus as Uhiles 0.2.15 sends it (``frames``: the encoder's packets, 20 ms each, DTX ones included): a frame of 2
    bytes or less is not sent, its 20 ms still move the RTP time on, the sequence stays unbroken. Returns (RTP packet,
    its place in seconds) for the packets that go out."""
    out, seq = [], 0
    for k, payload in enumerate(frames):
        if len(payload) > 2:
            out.append((struct.pack("!BBHII", 0x80, 98, seq & 0xFFFF, k * 960, 7) + payload, k * 0.02))
            seq += 1
    return out


def test_silence_costs_almost_nothing_and_the_tile_hides_and_comes_back_by_itself(tmp_path):
    """Owner 2026-12-10: «вимикається сам і вмикається сам, якщо є звук». A board without a microphone sent Opus of
    its empty input 50 times a second (≈19 kbit/s on a LAN, ≈43 over WireGuard); with Uhiles 0.2.15's DTX a silence
    is a packet about every 0.4 s. The station: those pauses are no loss and no dropout, the tile hides after
    SILENCE_S of silence and is back with the first real sound."""
    # The virtual camera's clip, encoded with our firmware's libopus settings + DTX (build_tone.py; CI's PyAV may not
    # take the «dtx» option, so never encoded here): beeps 2 s, the board's empty input (−60 dBFS) 4 s. Its steady
    # quiet part (from 3 s on) is repeated to 13 s of silence, then the beeps again.
    clip = tone_packets()
    frames = clip[:300] + clip[150:300] * 3 + clip[:50]
    assert sum(1 for f in clip[150:300] if len(f) <= 2) > 120, "the clip carries DTX"
    packets = opus_with_dtx(frames)
    clock, relay = Clock(), Relay()
    r = ca.AudioRuntime(
        Devices(),
        Connections(relay),
        store_path=tmp_path / "camera-audio.json",
        sink_factory=Sink,
        clock=clock,
        run_async=False,
    )
    r._look()
    start = clock.t
    states, tile_at, hidden_at = set(), None, None
    shown_first = False
    for data, place in packets:
        clock.t = start + place
        relay.on_audio(data, clock.t)
        r.tick()
        if place < 2:
            shown_first = shown_first or r.available
            continue
        states.add(r.state)
        if place < 15:
            hidden_at = hidden_at or (place if not r.available else None)
        elif tile_at is None and r.available:
            tile_at = place

    quiet = [(data, place) for data, place in packets if 4 <= place < 15]
    cost = sum(len(data) + 28 for data, _ in quiet) * 8 / 11 / 1000
    assert cost < 3, f"the silence costs {cost:.1f} kbit/s with IP/UDP/RTP headers"
    assert r._stream.lost == 0, "DTX pauses are no lost packets"
    assert "waiting" not in states, "a DTX pause is no dropout: the sound is still there"
    assert shown_first, "the beeps show the tile"
    assert hidden_at is not None and hidden_at - 2 <= ca.SILENCE_S + 1.5, "the tile hides after the silence"
    assert tile_at is not None and tile_at - 15 < 0.1, "the first real sound shows it again"
    assert r.state == "playing" and r.text == "звук грає"
    r.shutdown()


# --- the hiss taken out, an honest meter (2.1.31, owner: «звук є, але дуже фонить») ------------------------------


def _pcm(x):
    import numpy as np

    return np.clip(np.rint(x), -32768, 32767).astype("<i2").tobytes()


def _samples(pcm):
    import numpy as np

    return np.frombuffer(pcm, dtype="<i2").astype(np.float64)


def _rms_db(x):
    import numpy as np

    return 20 * np.log10(np.sqrt(np.mean(np.asarray(x) ** 2)) / 32768)


def _hiss(seconds, db, seed=1):
    """A steady hiss like E3822A's (broadband, most of it 200 Hz…2 kHz) at db dBFS RMS."""
    import numpy as np

    rng = np.random.default_rng(seed)
    n = int(seconds * ca.RATE)
    white = rng.standard_normal(n + 64)
    shaped = np.convolve(white, np.hanning(24), "same")[:n]  # gently low-passed, like the microphone's
    return shaped / np.sqrt(np.mean(shaped**2)) * 32768 * 10 ** (db / 20)


def _clean_all(x, piece=ca.FRAME_SAMPLES):
    cleaner = ca.NoiseCleaner()
    out = [cleaner.clean(_pcm(x[k : k + piece])) for k in range(0, len(x), piece)]
    return _samples(b"".join(out))


def test_the_cleaner_turns_a_steady_hiss_down_and_keeps_the_sound_above_it():
    import numpy as np

    hiss = _hiss(8, -19)
    t = np.arange(len(hiss)) / ca.RATE
    voice = sum(np.sin(2 * np.pi * 150 * h * t) / h for h in range(1, 15))
    on = ((t % 1.0) < 0.3) & (t > 4)  # 300 ms of «voice» every second from 4 s on, 9 dB above the hiss
    voice = voice / np.sqrt(np.mean(voice**2)) * 32768 * 10 ** (-10 / 20) * on
    delay = ca.NoiseCleaner.HOP
    out = _clean_all(hiss)
    late = np.arange(len(out)) > 2 * ca.RATE
    assert _rms_db(out[late]) < _rms_db(hiss) - 10, "the hiss is at least 10 dB quieter"
    mixed = _clean_all(hiss + voice)[delay:]
    on = on[: len(mixed)] & late[: len(mixed)]
    assert abs(_rms_db(mixed[on]) - _rms_db((hiss + voice)[: len(mixed)][on])) < 3, "the voice stays"


def test_the_cleaner_cuts_mains_hum_and_dc_and_keeps_length_and_a_10_ms_delay():
    import numpy as np

    t = np.arange(3 * ca.RATE) / ca.RATE
    hum = 8000 * np.sin(2 * np.pi * 50 * t) + 2000  # 50 Hz hum on a DC offset
    out = _clean_all(hum, piece=700)  # pieces of any size
    assert len(out) == len(hum)
    assert _rms_db(out[ca.RATE :]) < _rms_db(hum) - 20
    tone = 8000 * np.sin(2 * np.pi * 1000 * t[: ca.RATE // 2])
    click = np.zeros(ca.RATE // 2)
    click[1000] = 20000
    cleaner = ca.NoiseCleaner()
    cleaner.clean(_pcm(tone))  # the floor learnt from a tone (nothing to learn from silence)
    moved = _samples(cleaner.clean(_pcm(click)))
    assert abs(int(np.argmax(np.abs(moved))) - (1000 + ca.NoiseCleaner.HOP)) <= 2


def test_lost_pieces_stay_silent_and_teach_the_cleaner_nothing():
    cleaner = ca.NoiseCleaner()
    hiss = _hiss(2, -25)
    cleaner.clean(_pcm(hiss))
    learnt = cleaner._noise.copy()
    tail = _samples(cleaner.clean(bytes(ca.FRAME_BYTES * 2)))  # the hiss still in the window comes out
    learnt = cleaner._noise.copy()
    silence = _samples(cleaner.clean(bytes(ca.FRAME_BYTES * 20)))
    assert tail.any() and not silence.any()
    assert (cleaner._noise == learnt).all()


def test_the_meter_shows_how_loud_not_the_loudest_sample_and_clipping_is_said(tmp_path):
    """2.1.31 on the owner's drone: the meter stood full green with nothing to hear (the loudest sample of a steady
    hiss is −10 dBFS). Now it is the RMS of what is heard, and a clipped input is shown."""
    import struct

    hiss = struct.pack("<4h", 3000, -3000, 3000, -3000) * (ca.FRAME_BYTES // 8)  # −20.8 dBFS, its peak −20.8 too
    spiky = (struct.pack("<h", 30000) + bytes(2 * 99)) * (ca.FRAME_SAMPLES // 100)  # a peak of −0.8 dBFS, RMS −21
    clipped = struct.pack("<4h", 32767, -32768, 32767, -32768) * (ca.FRAME_BYTES // 8)
    pieces = {b"h": hiss, b"s": spiky, b"c": clipped}
    clock, relay = Clock(), Relay()
    r = ca.AudioRuntime(
        Devices(),
        Connections(relay),
        store_path=tmp_path / "camera-audio.json",
        sink_factory=Sink,
        decoder_factory=lambda: lambda payload: pieces[payload[:1]],
        clock=clock,
        run_async=False,
        cleaner_factory=None,
        gain_factory=None,
    )
    r._look()
    seq = 0

    def send(byte):
        nonlocal seq
        relay.on_audio(rtp(seq, byte), clock.t)
        seq += 1
        clock.t += 0.2  # every piece moves the meter

    send(b"h")
    send(b"s")
    assert -22 < r.level < -19, "the RMS, not the one loud sample"
    assert not r.clipping
    send(b"c")
    assert r.clipping and r.level > -1
    send(b"h")
    clock.t += ca.CLIP_SHOW_S
    r.tick()
    assert not r.clipping, "said for a moment after the last clipped piece"
    r.shutdown()


def test_what_is_played_recorded_and_broadcast_is_the_cleaned_sound(tmp_path):
    hiss = _pcm(_hiss(0.02 * 200, -19))
    pieces = [hiss[k : k + ca.FRAME_BYTES] for k in range(0, len(hiss), ca.FRAME_BYTES)]
    relay = Relay()
    r = ca.AudioRuntime(
        Devices(),
        Connections(relay),
        store_path=tmp_path / "camera-audio.json",
        sink_factory=Sink,
        decoder_factory=lambda: lambda payload: pieces[payload[0]],
        clock=Clock(),
        run_async=False,
    )
    r._look()
    handed = []
    r.pcm.connect(lambda pcm, at: handed.append(pcm))
    for seq in range(200):
        relay.on_audio(rtp(seq, bytes([seq])), 1.0 + seq * 0.02)
    assert len(handed) == 200 and all(len(p) == ca.FRAME_BYTES for p in handed)
    assert _rms_db(_samples(b"".join(handed[100:]))) < -29, "the hiss is taken out before the recording too"
    assert r.available, "the camera's own sound (not the cleaned one) proves the microphone"
    r.shutdown()


def test_the_noise_cleaner_is_made_by_the_decoding_thread_not_the_screen(tmp_path):
    # Bench 2.1.33: NoiseCleaner() imports numpy (≈0,3 s cold) — made in _look it stood the screen at the flight's start.
    import threading

    made = []

    def cleaner():
        made.append(threading.current_thread())
        return ca.NoiseCleaner()

    relay = Relay()
    r = ca.AudioRuntime(
        Devices(),
        Connections(relay),
        store_path=tmp_path / "audio.json",
        sink_factory=Sink,
        decoder_factory=fake_decoder,
        run_async=False,  # decoded in the thread the packet came in: here the relay's
        cleaner_factory=cleaner,
    )
    r._look()
    assert relay.on_audio is not None and not made, "attaching to the relay makes no cleaner"
    for seq in range(2):
        packet = threading.Thread(target=relay.on_audio, args=(rtp(seq, b"x"), 1.0 + seq * 0.02), name="rtp-relay")
        packet.start()
        packet.join()
    assert [t.name for t in made] == ["rtp-relay"], "made once, by the thread that decodes"
    r.shutdown()


def test_the_speakers_open_at_flight_start_so_unmute_never_opens_the_device_on_the_screen_thread(tmp_path):
    # Bench 2.1.32: the first sound-on of a session stood the station 1,1 s while the PC's sound output opened.
    import threading

    made = []

    def factory():
        made.append(threading.current_thread())
        return Sink()

    store = tmp_path / "audio.json"
    store.write_text('{"muted": true, "volume": 60}', encoding="utf-8")
    r = ca.AudioRuntime(
        Devices(),
        Connections(Relay()),
        store_path=store,
        sink_factory=factory,
        decoder_factory=fake_decoder,
        run_async=True,
    )
    assert r.muted and not made
    r._look()  # the flight's start: the relay is there
    assert pump(lambda: len(made) == 1)
    assert made[0] is not threading.main_thread()
    r.setMuted(False)
    r._take("cam", b"\x05" * ca.FRAME_BYTES, 1.0)
    time.sleep(0.05)
    assert len(made) == 1  # unmute and the first piece opened nothing
    r.setMuted(True)  # a fresh sink right away, in its own thread
    assert pump(lambda: len(made) == 2) and made[1] is not threading.main_thread()
    r.setMuted(False)
    time.sleep(0.05)
    assert len(made) == 2
    r.shutdown()


# --- «Підсилення» (owner 2026-12-17: «в звук додай підсилення, бо тихо чути») ------------------------------------


def _voice(seconds, db, every=1.0, share=0.5, start=1.0):
    """A «voice» (150 Hz and its harmonics) at db dBFS RMS while it sounds: share of every period from start on."""
    import numpy as np

    t = np.arange(int(seconds * ca.RATE)) / ca.RATE
    voice = sum(np.sin(2 * np.pi * 150 * h * t) / h for h in range(1, 15))
    on = ((t % every) < share * every) & (t >= start)
    return voice / np.sqrt(np.mean(voice**2)) * 32768 * 10 ** (db / 20) * on, on


def _gain_all(x, auto=True, db=0, piece=ca.FRAME_SAMPLES, gain=None):
    gain = gain or ca.SoundGain()
    out = [gain.process(_pcm(x[k : k + piece]), auto, db) for k in range(0, len(x), piece)]
    return _samples(b"".join(out)), gain


CEILING = 32768 * 10 ** (ca.SoundGain.CEILING_DB / 20)


def test_auto_raises_any_quiet_microphone_to_a_normal_loudness():
    import numpy as np

    for db in (-44, -36, -28):  # a quiet board, a normal one: all come to about −20 dBFS
        voice, on = _voice(14, db)
        out, gain = _gain_all(_hiss(14, -60) + voice)
        late = on & (np.arange(len(out)) > 10 * ca.RATE)
        assert -24 < _rms_db(out[late]) < -17, (db, _rms_db(out[late]))
        assert 0 < gain.auto_db <= ca.GAIN_MAX_DB
    loud, on = _voice(6, -12)
    out, gain = _gain_all(loud)
    assert gain.auto_db == 0 and abs(_rms_db(out[on]) - _rms_db(loud[on])) < 0.5, "a loud microphone is not raised"


def test_auto_never_raises_silence_or_the_noise_left_after_cleaning():
    import numpy as np

    for db in (-50, -40, -30):
        hiss = _hiss(6, db)
        out, gain = _gain_all(hiss)
        assert gain.auto_db == 0 and abs(_rms_db(out[ca.RATE :]) - db) < 0.5, db
    out, gain = _gain_all(np.zeros(3 * ca.RATE))
    assert not out.any(), "no sound stays no sound"
    # Between words the gain is let go again: a long pause stays as quiet as it came.
    voice, on = _voice(12, -40, every=3.0, share=0.3)
    hiss = _hiss(12, -55)
    out, gain = _gain_all(hiss + voice)
    t = np.arange(len(out)) / ca.RATE
    pause = (t % 3.0 > 2.2) & (t > 6)  # 1.3 s after the word ended
    assert gain.auto_db > 10
    assert _rms_db(out[pause]) < _rms_db(hiss[pause]) + 1, "the pause is not raised"


def test_the_limiter_keeps_any_sound_under_the_ceiling():
    import numpy as np

    t = np.arange(3 * ca.RATE) / ca.RATE
    square = 32767 * np.sign(np.sin(2 * np.pi * 120 * t))  # motors at full scale, raised +24 dB by hand
    out, _ = _gain_all(square, auto=False, db=ca.GAIN_MAX_DB)
    assert np.abs(out).max() <= CEILING + 1
    assert np.abs(out[ca.RATE :]).max() > CEILING - 300, "held just under it, not turned far down"
    # «Авто» raised a quiet voice, then the motors start at once: not one sample over.
    voice, _ = _voice(8, -42)
    burst = np.zeros(len(voice))
    burst[7 * ca.RATE :] = 30000 * np.sin(2 * np.pi * 900 * t[: ca.RATE])
    out, gain = _gain_all(voice + burst)
    assert np.abs(out).max() <= CEILING + 1
    click = np.zeros(ca.RATE)
    click[5000] = 32767  # one sample alone, odd piece sizes
    out, _ = _gain_all(click, auto=False, db=ca.GAIN_MAX_DB, piece=700)
    assert np.abs(out).max() <= CEILING + 1


def test_by_hand_the_gain_is_exact_with_2_ms_of_delay_and_the_same_length():
    import numpy as np

    t = np.arange(2 * ca.RATE) / ca.RATE
    tone = 1000 * np.sin(2 * np.pi * 440 * t)  # −30 dBFS RMS
    out, _ = _gain_all(tone, auto=False, db=12, piece=700)
    assert len(out) == len(tone)
    assert abs(_rms_db(out[ca.RATE // 2 :]) - (_rms_db(tone) + 12)) < 0.2
    click = np.zeros(ca.RATE // 10)
    click[1000] = 1000
    out, _ = _gain_all(click, auto=False, db=0)
    delay = ca.SoundGain.BLOCK * ca.SoundGain.LOOK_BLOCKS
    assert int(np.argmax(np.abs(out))) == 1000 + delay and delay <= ca.RATE * 0.002


def test_the_gain_is_heard_recorded_broadcast_and_on_the_meter_and_the_choice_is_kept(tmp_path):
    voice, _ = _voice(10, -40, share=0.8, every=2.0)
    pcm = _pcm(voice + _hiss(10, -65))[: int(9.5 * ca.RATE) * 2]  # ends while the voice sounds
    pieces = [pcm[k : k + ca.FRAME_BYTES] for k in range(0, len(pcm), ca.FRAME_BYTES)]
    clock, relay = Clock(), Relay()
    store = tmp_path / "camera-audio.json"

    def make():
        r = ca.AudioRuntime(
            Devices(),
            Connections(relay),
            store_path=store,
            sink_factory=Sink,
            decoder_factory=lambda: lambda payload: pieces[struct.unpack("!H", payload[:2])[0]],
            clock=clock,
            run_async=False,
            cleaner_factory=None,
        )
        r._look()
        return r

    r = make()
    assert r.gainAuto and r.gainDb == ca.GAIN_MANUAL_DB and r.gainNow == 0 and r.gainMax == ca.GAIN_MAX_DB
    handed = []
    r.pcm.connect(lambda piece, at: handed.append(piece))
    for seq in range(len(pieces)):
        relay.on_audio(rtp(seq, struct.pack("!HB", seq, 1)), clock.t)
        clock.t += 0.02
    assert -24 < _rms_db(_samples(b"".join(handed[-25:]))) < -17, "the recording and broadcast get it louder too"
    assert -24 < r.level < -17, "the meter shows the sound after «Підсилення»"
    assert r.gainNow > 15
    found = r.gainNow
    r.setGainAuto(False)
    assert not r.gainAuto and r.gainDb == found, "by hand from what «Авто» found: no jump"
    r.setGainDb(40)
    assert r.gainDb == ca.GAIN_MAX_DB and r.gainNow == ca.GAIN_MAX_DB
    r.setGainDb(5)
    r.shutdown()
    again = make()
    assert not again.gainAuto and again.gainDb == 5, "kept on this station like the loudness"
    again.setGainAuto(True)
    assert again.gainAuto
    again.shutdown()
    store.write_text('{"gainDb": "loud", "gainAuto": true}', encoding="utf-8")
    broken = make()
    assert broken.gainDb == ca.GAIN_MANUAL_DB
    broken.shutdown()


def test_the_gain_is_made_by_the_decoding_thread_and_afresh_for_another_camera(tmp_path):
    made = []
    relay = Relay()
    r = ca.AudioRuntime(
        Devices(),
        Connections(relay),
        store_path=tmp_path / "audio.json",
        sink_factory=Sink,
        decoder_factory=fake_decoder,
        run_async=False,
        cleaner_factory=None,
        gain_factory=lambda: made.append(1) or ca.SoundGain(),
    )
    r._look()
    assert not made
    relay.on_audio(rtp(0, b"x"), 1.0)
    relay.on_audio(rtp(1, b"x"), 1.02)
    assert len(made) == 1
    r._connections.relay = Relay()  # another flight: the next camera's microphone is learnt afresh
    r._look()
    r._relay.on_audio(rtp(0, b"x"), 2.0)
    assert len(made) == 2
    r.shutdown()


def test_the_sound_output_and_decoding_are_made_before_the_flight(tmp_path):
    """Owner's flight 2026-12-17 18:18 (the first after the station started): 1,1 s stall while they were made."""
    made = []
    sinks = []

    def make_sink():
        sinks.append(Sink())
        return sinks[-1]

    class Cleaner:
        def __init__(self):
            made.append("cleaner")

        def clean(self, pcm):
            return pcm

    class Gain:
        def __init__(self):
            made.append("gain")

        def process(self, pcm, auto, db):
            return pcm

    def decoder():
        made.append("decoder")
        return lambda payload: b""

    r = ca.AudioRuntime(
        Devices(),
        Connections(Relay()),
        store_path=tmp_path / "camera-audio.json",
        sink_factory=make_sink,
        decoder_factory=decoder,
        clock=Clock(),
        run_async=False,
        cleaner_factory=Cleaner,
        gain_factory=Gain,
    )
    r.warm_up()  # on the home screen: no camera, no relay yet
    assert len(sinks) == 1 and sorted(made) == ["cleaner", "decoder", "gain"]
    assert r.state == "off"
    r._look()
    assert len(sinks) == 1, "the flight's start opens nothing new"
    r.shutdown()
    r.warm_up()
    assert len(sinks) == 1, "never after the station closed"
