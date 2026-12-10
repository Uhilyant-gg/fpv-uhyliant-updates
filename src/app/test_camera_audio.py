"""The camera's microphone on the station (camera_audio): Opus in the video's stream → played, recorded, broadcast."""

import socket
import struct
import time
from pathlib import Path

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
    assert "(rtp[1] & 0x7F) == AUDIO_PT) return;" in source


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
    assert len(sinks) == 1  # muted: nothing to the speakers…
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
        decoder_factory=lambda: (lambda payload: pieces[payload[:1]]),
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
    assert r.state == "playing" and r.available and r.text == "звук вимкнено на станції (M)"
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
        decoder_factory=lambda: (lambda payload: pieces[payload[:1]]),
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


def opus_with_dtx(parts):
    """Real Opus as Uhiles 0.2.15 sends it: our libopus settings with DTX (fpv-uhyliant-firmware apply.py); a frame of
    2 bytes or less is not sent, its 20 ms still move the RTP time on, the sequence stays unbroken. ``parts``: (kind,
    seconds) with kind "beeps" (440 Hz, 0.25 s on/off) or "empty" (a board's empty input: noise at −60 dBFS).
    Returns (RTP packet, its place in seconds) for the packets that go out."""
    import math
    from fractions import Fraction

    import av
    import numpy as np

    rng = np.random.default_rng(5)
    signal = []
    for kind, seconds in parts:
        t = np.arange(int(ca.RATE * seconds)) / ca.RATE
        if kind == "beeps":
            signal.append(0.3 * np.sin(2 * math.pi * 440 * t) * ((np.floor(t / 0.25) % 2) == 0))
        else:
            signal.append(rng.standard_normal(len(t)) * 10 ** (-60 / 20) / 3)
    pcm = (np.concatenate(signal) * 32767).astype("<i2")
    encoder = av.codec.CodecContext.create("libopus", "w")
    encoder.sample_rate, encoder.layout, encoder.format, encoder.bit_rate = ca.RATE, "mono", "s16", 24000
    encoder.time_base = Fraction(1, ca.RATE)
    encoder.options = {
        "frame_duration": "20", "application": "audio", "fec": "1", "packet_loss": "10",
        "compression_level": "3", "dtx": "1",
    }  # fmt: skip
    out, seq = [], 0
    for k, i in enumerate(range(0, len(pcm) - ca.FRAME_SAMPLES + 1, ca.FRAME_SAMPLES)):
        frame = av.AudioFrame.from_ndarray(pcm[i : i + ca.FRAME_SAMPLES].reshape(1, -1), format="s16", layout="mono")
        frame.sample_rate, frame.pts, frame.time_base = ca.RATE, i, Fraction(1, ca.RATE)
        for packet in encoder.encode(frame):
            payload = bytes(packet)
            if len(payload) > 2:
                out.append((struct.pack("!BBHII", 0x80, 98, seq & 0xFFFF, k * 960, 7) + payload, k * 0.02))
                seq += 1
    return out


def test_silence_costs_almost_nothing_and_the_tile_hides_and_comes_back_by_itself(tmp_path):
    """Owner 2026-12-10: «вимикається сам і вмикається сам, якщо є звук». A board without a microphone sent Opus of
    its empty input 50 times a second (≈19 kbit/s on a LAN, ≈43 over WireGuard); with Uhiles 0.2.15's DTX a silence
    is a packet about every 0.4 s. The station: those pauses are no loss and no dropout, the tile hides after
    SILENCE_S of silence and is back with the first real sound."""
    packets = opus_with_dtx([("beeps", 2), ("empty", ca.SILENCE_S + 4), ("beeps", 1)])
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
        if place < 2 + ca.SILENCE_S + 4:
            hidden_at = hidden_at or (place if not r.available else None)
        elif tile_at is None and r.available:
            tile_at = place

    quiet = [(data, place) for data, place in packets if 4 <= place < 2 + ca.SILENCE_S + 4]
    cost = sum(len(data) + 28 for data, _ in quiet) * 8 / (ca.SILENCE_S + 2) / 1000
    assert cost < 3, f"the silence costs {cost:.1f} kbit/s with IP/UDP/RTP headers"
    assert r._stream.lost == 0, "DTX pauses are no lost packets"
    assert "waiting" not in states, "a DTX pause is no dropout: the sound is still there"
    assert shown_first, "the beeps show the tile"
    assert hidden_at is not None and hidden_at - 2 <= ca.SILENCE_S + 1.5, "the tile hides after the silence"
    assert tile_at is not None and tile_at - (2 + ca.SILENCE_S + 4) < 0.1, "the first real sound shows it again"
    assert r.state == "playing" and r.text == "звук грає"
    r.shutdown()
