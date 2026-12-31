"""Sound from the camera's microphone, played on the station (owner, 2026-12-09: mandatory for Uhiles cameras).

Our firmware's Waybeam takes the microphone (SigmaStar mi_ai), encodes Opus (≈24 kbit/s with in-band FEC) and sends
it as RTP type 98 in the video's own stream: same socket, address and port as the video, so IPv6, WireGuard, NAT and
firewalls behave exactly as for the video. The station's video relay (rtp_relay) hands those packets here at once.

Nothing to set up (maximum automation): a camera that sends sound is heard; the pilot only turns the sound on/off
(M, the sound tile) and sets the loudness on this PC. The sound goes into the flight recording (DVR) and the broadcast
whether or not it is muted here: muting is for the pilot's speakers only.

Low delay: packets are decoded as they come (a gap waits at most JITTER_S for a late packet, then 20 ms of silence
stands in for each lost one); the PC's sound output keeps at most MAX_QUEUE_S: when it falls behind, newer sound wins.
The video's own delay on the station is of the same order (its smoothing 10–30 ms + decoding + one screen refresh),
so the two stay together without holding the sound back.

Silence costs (almost) nothing (owner 2026-12-10: «вимикається сам і вмикається сам, якщо є звук»): Uhiles 0.2.15
encodes with Opus DTX, so a board without a microphone or a quiet room sends one comfort-noise packet about every 0.4 s
instead of 50 a second, and real sound goes out again from its first 20 ms. Such a pause keeps the sequence unbroken
(no loss here) and is far shorter than PLAYING_S (no dropout); the decoded pieces are just fewer, the recording and the
broadcast put silence where none came, as for any gap.

A camera that sends no sound is said on «Обладнання» → «Звук», nothing breaks: an image older than Uhiles 0.2.8 has no
sound («оновіть прошивку камери»); on 0.2.8+ the board has no microphone (or none soldered on); unknown = plainly «не
надсилає звук».
"""

from __future__ import annotations

import ctypes
import queue
import struct
import sysconfig
import threading
import time
import weakref
from pathlib import Path

from PySide6.QtCore import Property, QObject, QThread, QTimer, Signal, Slot

import firmware_pin
from json_store import read_json, write_json_atomic

RATE = 48000  # Opus decodes at 48 kHz; the station plays, records and broadcasts 48 kHz mono 16-bit
FRAME_SAMPLES = RATE // 50  # one 20 ms Opus frame (Waybeam sends one a packet)
FRAME_BYTES = FRAME_SAMPLES * 2
JITTER_S = 0.04  # a late packet is waited for this long, then its place is filled with silence
MAX_GAP_FRAMES = 10  # more lost at once (a dropout, a restart): no silence stands in, the sound just goes on
MAX_QUEUE_S = 0.12  # the most sound waiting in the PC's output; more = behind, dropped so the sound never lags
PLAYING_S = 1.5  # sound within this long = «звук грає»
SOUND_FROM = (0, 2, 8)  # the first Uhiles image that sends the microphone's sound
SILENT_CAMERA_S = 5.0  # video comes, no sound this long = the camera sends none (an older image)
ATTACH_MS = 500  # how often the active camera's relay is looked at (it comes and goes with the flight)
LEVEL_FLOOR_DB = -60.0
LEVEL_EVERY_S = 0.1  # the meter moves at most 10×/s
# Only near-silence this long = the camera has no microphone (2.1.2, 2026-12-09: the owner's board has none, Waybeam
# still sends Opus of it; the tile showed and «Звук» never said why it was quiet). «Тести 2.1.3» (2026-12-10): the
# board's empty input is NOT digital zeros (the old limit, peak ≤ 4 = −78 dBFS, never caught it, muted or not): its
# own noise floor comes through. So every piece at or under SILENT_PEAK (−48 dBFS) for SILENCE_S counts; speech or
# motors near a real microphone are far louder. The level heard is said in the text (calibration on the test day).
# Real sound brings the tile back at once. Found from the decoded sound, whether the speakers are muted or not.
SILENCE_S = 10.0
SILENT_PEAK = 130  # ≈ −48 dBFS
# A quiet room looks the same (bench 2.1.48, bug 6: «немає мікрофона» with a working one): only the silence is said.
SILENT_TEXT = "зараз тихо: камера шле тишу"
# The tile shows only once REAL sound came (2.1.5 on the owner's drone, 2026-12-10: no microphone on the board, the tile
# flashed for the first SILENCE_S of every flight, until «no microphone» was proven): this many pieces in a row louder
# than SILENT_PEAK (2 × 20 ms; one odd sample of the board's noise is no sound).
REAL_SOUND_PIECES = 2


def parse(packet: bytes):
    """(sequence, timestamp, source id, Opus payload) of an RTP packet, None for anything else."""
    if len(packet) < 12 or packet[0] >> 6 != 2:
        return None
    first, _, seq, ts, ssrc = struct.unpack("!BBHII", packet[:12])
    offset = 12 + 4 * (first & 0x0F)
    if first & 0x10:  # header extension
        if len(packet) < offset + 4:
            return None
        offset += 4 + 4 * struct.unpack_from("!H", packet, offset + 2)[0]
    end = len(packet)
    if first & 0x20:  # padding
        end -= packet[-1]
    if offset >= end:
        return None
    return seq, ts, ssrc, packet[offset:end]


def pyav_decoder():
    """Opus → 48 kHz mono s16 bytes, through PyAV (FFmpeg's own Opus decoder)."""
    import av

    context = av.codec.CodecContext.create("opus", "r")
    context.sample_rate = RATE
    try:
        context.layout = "mono"
    except (AttributeError, ValueError):
        pass
    resampler = av.AudioResampler(format="s16", layout="mono", rate=RATE)

    def decode(payload: bytes) -> bytes:
        out = []
        for frame in context.decode(av.Packet(payload)):
            for piece in resampler.resample(frame):
                out.append(bytes(piece.planes[0])[: piece.samples * 2])
        return b"".join(out)

    return decode


def peak(pcm: bytes) -> int:
    """The loudest sample of a piece of sound (0 … 32768)."""
    import numpy as np

    if len(pcm) < 2:
        return 0
    return int(np.abs(np.frombuffer(pcm[: len(pcm) // 2 * 2], dtype="<i2").astype(np.int32)).max())


def level_db(pcm: bytes, top=None) -> float:
    """The loudest sample of a piece of sound, in dB of full scale (LEVEL_FLOOR_DB for silence)."""
    import math

    top = peak(pcm) if top is None else top
    return max(LEVEL_FLOOR_DB, 20 * math.log10(top / 32768)) if top else LEVEL_FLOOR_DB


def loudness_db(pcm: bytes) -> float:
    """How loud a piece of sound is (its RMS), in dB of full scale (LEVEL_FLOOR_DB for silence): the meter. The
    loudest sample alone (level_db) put a steady hiss at −10 dBFS and the bar stood full (2.1.31, owner: «дуже
    фонить», meter full with nothing to hear)."""
    import math

    import numpy as np

    if len(pcm) < 2:
        return LEVEL_FLOOR_DB
    x = np.frombuffer(pcm[: len(pcm) // 2 * 2], dtype="<i2").astype(np.float64)
    rms = float(np.sqrt(np.mean(x * x)))
    return max(LEVEL_FLOOR_DB, 20 * math.log10(rms / 32768)) if rms > 0 else LEVEL_FLOOR_DB


CLIP_PEAK = 32000  # a sample this loud = the camera's input ran out of room (≈ −0.2 dBFS)
CLIP_SHOW_S = 1.0  # the meter shows «перевантаження» this long after the last clipped piece


class NoiseCleaner:
    """Takes the steady hiss and hum out of the camera's microphone, on the station (2.1.31, owner: «звук є, але дуже
    фонить»; E3822A sent a steady broadband hiss at −19 dBFS RMS, 70 Hz…2 kHz, with nothing to hear).

    The camera cannot do it: SigmaStar's own noise suppression (mi_ai VQE: ANR/HPF/AGC) needs libAPC_LINUX.so, which
    neither the SDK OpenIPC ships nor our image has, and the camera's CPU is 85–98 % busy with the video. So the
    station does it, before everything that takes the sound (speakers, recording, broadcast): an STFT of 20 ms windows
    every 10 ms; below 60 Hz cut (rumble, mains hum, DC), full from 140 Hz; every frequency's steady noise floor is
    learnt (it follows the quiet parts, rises at most RISE_DB_S on its own, so sound that comes and goes stays), and
    what is not above it is turned down, at most by FLOOR_DB. Measured on E3822A's own recording: the hiss −19 → −32
    dBFS RMS; a voice 9 dB above the hiss kept within 2 dB. ≈1 % of one CPU core, 10 ms of delay.

    Maximum automation: nothing to set; any camera, any microphone."""

    WINDOW = 960  # 20 ms at 48 kHz
    HOP = 480  # 10 ms: the delay it adds
    FLOOR_DB = -18.0  # the most a frequency is turned down
    OVER = 1.5  # how much of the learnt noise is taken out
    QUIET = 4.0  # a frequency at most this × its noise floor counts as noise (the floor follows it)
    RISE_DB_S = 1.5  # the floor's own rise when nothing quiet comes (steady sound is slowly learnt as noise)
    LEARN_HOPS = 50  # the first 0.5 s: the floor is learnt from everything
    CUT_HZ, FULL_HZ = 60.0, 140.0

    def __init__(self):
        import numpy as np

        self._np = np
        n = self.WINDOW
        self._window = np.sqrt(np.hanning(n + 1)[:n])  # √(periodic Hann): analysis × synthesis sums to 1 at 50 %
        freqs = np.fft.rfftfreq(n, 1 / RATE)
        self._highpass = np.clip((freqs - self.CUT_HZ) / (self.FULL_HZ - self.CUT_HZ), 0.0, 1.0)
        self._floor = 10 ** (self.FLOOR_DB / 20)
        self._rise = 10 ** (self.RISE_DB_S / 10 / (RATE / self.HOP))
        self._frame = np.zeros(n)
        self._overlap = np.zeros(n)
        self._pending = np.zeros(0)
        self._ready = np.zeros(0)  # cleaned sound not handed out yet
        self._noise = None
        self._smooth = None
        self._gain = np.ones(len(freqs))
        self._hops = 0

    def _hop(self, samples):
        np = self._np
        self._frame = np.concatenate([self._frame[self.HOP :], samples])
        spectrum = np.fft.rfft(self._frame * self._window)
        power = spectrum.real**2 + spectrum.imag**2
        if not power.any():  # a gap filled with silence: nothing learnt from it
            self._overlap = np.concatenate([self._overlap[self.HOP :], np.zeros(self.HOP)])
            return self._overlap[: self.HOP].copy()
        self._smooth = power if self._smooth is None else 0.7 * self._smooth + 0.3 * power
        if self._noise is None:
            self._noise = self._smooth.copy()
        elif self._hops < self.LEARN_HOPS:
            self._noise = 0.9 * self._noise + 0.1 * power
        else:
            quiet = power < self.QUIET * self._noise
            self._noise = np.where(quiet, 0.95 * self._noise + 0.05 * power, self._noise * self._rise)
        self._hops += 1
        gain = np.maximum(self._floor, 1.0 - self.OVER * self._noise / np.maximum(self._smooth, 1e-9))
        gain = np.convolve(gain, (0.25, 0.5, 0.25), "same")  # no lone bins: less «musical» noise
        gain = np.maximum(gain, self._gain * 0.6)  # a frequency fades down over a few 10 ms, never at once
        self._gain = gain
        out = np.fft.irfft(spectrum * gain * self._highpass, self.WINDOW) * self._window
        self._overlap = np.concatenate([self._overlap[self.HOP :], np.zeros(self.HOP)]) + out
        return self._overlap[: self.HOP].copy()

    def clean(self, pcm: bytes) -> bytes:
        """The same length of sound, cleaned (10 ms later for the camera's 20 ms pieces: the window's second half)."""
        np = self._np
        x = np.frombuffer(pcm[: len(pcm) // 2 * 2], dtype="<i2").astype(np.float64)
        self._pending = np.concatenate([self._pending, x])
        pieces = [self._ready]
        while len(self._pending) >= self.HOP:
            pieces.append(self._hop(self._pending[: self.HOP]))
            self._pending = self._pending[self.HOP :]
        ready = np.concatenate(pieces)
        if len(ready) < len(x):  # a piece that is no whole number of 10 ms: the delay grows by the rest, once
            ready = np.concatenate([np.zeros(len(x) - len(ready)), ready])
        out, self._ready = ready[: len(x)], ready[len(x) :]
        return np.clip(np.rint(out), -32768, 32767).astype("<i2").tobytes()


class OpusStream:
    """RTP packets in (any order), 20 ms pieces of 48 kHz mono s16 out, in order, with silence for lost ones."""

    def __init__(self, decoder_factory=pyav_decoder):
        self._factory = decoder_factory
        self._decode = None
        self._ssrc = None
        self._next = None  # the sequence number expected next
        self._waiting: dict[int, tuple[bytes, float]] = {}  # packets ahead of a gap: seq → (payload, arrival)
        self.lost = 0
        self.received = 0

    def feed(self, packet: bytes, now: float) -> list[bytes]:
        parsed = parse(packet)
        if parsed is None:
            return []
        seq, _, ssrc, payload = parsed
        self.received += 1
        if ssrc != self._ssrc or self._decode is None:  # a new stream (the camera started again)
            self._ssrc, self._next, self._waiting = ssrc, seq, {}
            self._decode = self._factory()
        behind = (self._next - seq) & 0xFFFF
        if 0 < behind < 0x8000:
            return []  # late: its place was already filled
        self._waiting[seq] = (payload, now)
        return self._drain(now)

    def _drain(self, now: float) -> list[bytes]:
        out = []
        while self._waiting:
            if self._next in self._waiting:
                payload, _ = self._waiting.pop(self._next)
                out.append(self._safe_decode(payload))
                self._next = (self._next + 1) & 0xFFFF
                continue
            oldest = min(arrival for _, arrival in self._waiting.values())
            if now - oldest < JITTER_S:
                break  # wait a moment for the missing one
            gap = min((seq - self._next) & 0xFFFF for seq in self._waiting)
            self.lost += gap
            if gap <= MAX_GAP_FRAMES:
                out.extend(bytes(FRAME_BYTES) for _ in range(gap))
            self._next = (self._next + gap) & 0xFFFF
        return [piece for piece in out if piece]

    def _safe_decode(self, payload: bytes) -> bytes:
        try:
            return self._decode(payload)
        except Exception:  # noqa: BLE001 - one broken packet is 20 ms of silence, never the end of the sound
            return bytes(FRAME_BYTES)


# QMediaDevices::defaultAudioOutput() as Qt6Multimedia.dll exports it (MSVC x64: the answer goes where the first
# argument points; a QAudioDevice is one pointer).
_DEFAULT_OUTPUT = "?defaultAudioOutput@QMediaDevices@@SA?AVQAudioDevice@@XZ"
_listed = []  # the answer kept: asked once in the run, Qt keeps the list itself after that


def list_sound_outputs() -> bool:
    """The PC's sound outputs listed by Qt while Python runs on (call it off the screen's thread).

    The first such question takes Windows ~1 s, and PySide keeps Python's lock (the GIL) all that time, so the screen
    stood with it from any thread (bench 2.1.40: 1205 and 1253 ms, «увесь Python стояв 1020 мс»). The same question
    asked of the DLL itself lets the lock go; PySide's own call then answers at once from Qt's list. False = not
    asked (not Windows, another Qt): PySide asks as before."""
    if _listed or sysconfig.get_platform() != "win-amd64":
        return bool(_listed)
    try:
        from PySide6 import QtMultimedia  # noqa: F401, PLC0415 - loads Qt6Multimedia.dll and what it needs

        ask = ctypes.CDLL("Qt6Multimedia.dll")[_DEFAULT_OUTPUT]
        ask.restype, ask.argtypes = None, [ctypes.c_void_p]
        answer = (ctypes.c_void_p * 4)()
        ask(answer)
    except (ImportError, OSError, AttributeError, ValueError):
        return False
    _listed.append(answer)
    return True


def qt_sink(queue_s=MAX_QUEUE_S):
    """The PC's default sound output (48 kHz mono 16-bit), or None when it has none. ``queue_s``: how much may wait
    in it (the camera's sound keeps it short; link_panel_runtime's tones are handed over whole)."""
    from PySide6.QtMultimedia import QAudio, QAudioFormat, QAudioSink, QMediaDevices

    list_sound_outputs()  # the slow first look, without holding the whole station
    device = QMediaDevices.defaultAudioOutput()
    if device.isNull():
        return None
    fmt = QAudioFormat()
    fmt.setSampleRate(RATE)
    fmt.setChannelCount(1)
    fmt.setSampleFormat(QAudioFormat.Int16)
    sink = QAudioSink(device, fmt)
    size = int(RATE * 2 * queue_s)
    sink.setBufferSize(size)

    class Sink:
        def __init__(self):
            self.io = sink.start()

        def write(self, pcm):
            # Behind (more than MAX_QUEUE_S waiting): this piece is dropped instead of letting the sound lag.
            if self.io is not None and sink.bytesFree() >= len(pcm):
                self.io.write(pcm)

        def setVolume(self, volume):
            sink.setVolume(QAudio.convertVolume(volume, QAudio.LogarithmicVolumeScale, QAudio.LinearVolumeScale))

        def stop(self):
            sink.stop()

    return Sink()


class _SpeakerWorker(QObject):
    """Lives in the speakers' own thread: makes the PC's sound output there and writes to it there."""

    failed = Signal()

    def __init__(self, factory):
        super().__init__()
        self._factory = factory
        self._sink = None
        self._volume = 1.0

    @Slot(float)
    def open(self, volume):
        self._volume = volume
        if self._sink is not None:
            return
        try:
            self._sink = self._factory()
        except Exception:  # noqa: BLE001 - no sound device: said once, the rest goes on
            self._sink = None
        if self._sink is None:
            self.failed.emit()
            return
        self._sink.setVolume(volume)

    @Slot(bytes)
    def write(self, pcm):
        if self._sink is not None:
            self._sink.write(pcm)

    @Slot(float)
    def set_volume(self, volume):
        self._volume = volume
        if self._sink is not None:
            self._sink.setVolume(volume)

    @Slot()
    def close(self):
        """The sound output stopped, then this thread ends (after every piece handed over before it)."""
        if self._sink is not None:
            try:
                self._sink.stop()
            except Exception:  # noqa: BLE001
                pass
        self._sink = None
        QThread.currentThread().quit()


class ThreadedSink(QObject):
    """The PC's speakers in their own thread (2.1.2 on the owner's drone, 2026-12-09: the screen stood 1,3 s while the
    sound output started — QAudioSink.start ≈0,5 s here — and ~400 ms every ~15 s in its write). The interface thread
    only hands the pieces over; nothing it does waits for the sound device. Same write/setVolume/stop as a sink."""

    _open = Signal(float)
    _write = Signal(bytes)
    _volume = Signal(float)
    _close = Signal()

    def __init__(self, factory, volume, on_failed):
        super().__init__()
        self._thread = QThread()
        self._thread.setObjectName("camera-audio-out")
        self._worker = _SpeakerWorker(factory)
        self._worker.moveToThread(self._thread)
        self._open.connect(self._worker.open)
        self._write.connect(self._worker.write)
        self._volume.connect(self._worker.set_volume)
        self._close.connect(self._worker.close)
        self._worker.failed.connect(on_failed)  # back in the interface thread
        self._thread.start()
        _SPEAKERS.add(self)
        self._open.emit(float(volume))

    def write(self, pcm):
        self._write.emit(bytes(pcm))

    def setVolume(self, volume):
        self._volume.emit(float(volume))

    def stop(self, wait=False):
        """The sound output closed in its thread, then the thread ends. Not waited for (muting must not stand the
        screen while a start is still going on there): kept alive until its thread has finished; ``wait`` only when
        the station closes."""
        self._close.emit()  # the worker stops the sound output and ends its thread itself
        if wait:
            self._thread.wait(1000)
        if self._thread.isRunning():
            _CLOSING.add(self)
            self._thread.finished.connect(self._finished)  # queued to this object's (the interface) thread

    @Slot()
    def _finished(self):
        _CLOSING.discard(self)


_CLOSING: set = set()  # ThreadedSinks whose thread is still finishing (never destroyed while it runs)
_SPEAKERS: weakref.WeakSet = weakref.WeakSet()  # every ThreadedSink there is, whoever made it


def speakers_stopped():
    """False while a sound output's thread still runs (a sound device that hangs): Python must not destroy it."""
    return not any(sink._thread.isRunning() for sink in list(_SPEAKERS))


def none_text(version: str, enabled=None) -> str:
    """«Звук» when the camera sends none. The station cannot see a microphone on the board, only what it can tell:
    the image's version and Waybeam's audio.enabled (``enabled``: True / False / None = not known; live test
    2026-12-09: audio.enabled false on the camera, «немає мікрофона» was a guess). «Немає мікрофона» only when the
    sound is on and still nothing arrives."""
    have = firmware_pin._numbers(version) if version else None
    if have is not None and have < SOUND_FROM:
        return "камера не надсилає звук: оновіть прошивку камери (звук є з Uhiles 0.2.8)"
    if enabled is False:
        return "звук вимкнено в прошивці камери · оновіть прошивку"
    if have is None or enabled is not True:
        return "камера не надсилає звук"
    return "камера не надсилає звук: на платі камери немає мікрофона"


GAIN_MAX_DB = 24  # the most «Підсилення» adds, by hand or by itself
GAIN_MANUAL_DB = 12  # «Підсилення» by hand before the pilot ever set it


class SoundGain:
    """Makes the camera's sound louder, on the station, after the noise is taken out (owner 2026-12-17: «в звук додай
    підсилення, бо тихо чути»). The camera sends it at 0 dB since 2.1.32 (+12 dB there made the hiss loud) and this
    PC's loudness can only turn it down, so the station adds up to GAIN_MAX_DB here: speakers, recording and broadcast
    all get the same louder sound.

    «Авто» (the default): speech and the sound around are brought to about TARGET_DB (RMS) — a quiet microphone more,
    a loud one less, none above GAIN_MAX_DB. Slowly (DOWN_DB_S / UP_DB_S), so it never pumps. Only real sound counts:
    a piece no more than OPEN_DB above the noise floor left after cleaning (or under ABSOLUTE_GATE_DB) is not raised
    at all, so pauses and a board with no microphone stay as quiet as the cleaner left them. By hand: a fixed gain.

    Either way a limiter follows: nothing goes over CEILING_DB (motors, a shout, any microphone), with LOOK_BLOCKS ms
    of look-ahead (the gain is down before the loud sample comes) and a smooth return (RELEASE_S). ≈0.1 % of one CPU
    core, 2 ms of delay."""

    TARGET_DB = -20.0
    CEILING_DB = -1.0
    OPEN_DB = 6.0  # a piece at least this much above the noise floor is sound
    ABSOLUTE_GATE_DB = -55.0  # quieter than this is never raised
    FLOOR_RISE_DB_S = 0.5  # the noise floor follows the quietest pieces down at once, up only this fast
    LEVEL_UP_S, LEVEL_DOWN_S = 0.15, 1.5  # how fast the sound's measured loudness follows it up / down
    DOWN_DB_S, UP_DB_S = 30.0, 6.0  # «Авто» turns down fast (a loud sound came), up slowly
    HOLD_S = 0.3  # the gate stays open this long after the last sound (no flutter between words)
    GATE_OPEN_S, GATE_CLOSE_S = 0.02, 0.2
    BLOCK = RATE // 1000  # 1 ms: the limiter's step
    LOOK_BLOCKS = 2  # its look-ahead = the delay it adds
    RELEASE_S = 0.08

    def __init__(self):
        import numpy as np

        self._np = np
        self.auto_db = 0.0  # what «Авто» chose (for the window)
        self._floor_db = None  # the noise floor left after cleaning, RMS dB
        self._level_db = None  # how loud the real sound is, RMS dB
        self._gate = 0.0  # 0 … 1: how much of the gain is applied (0 = only noise now)
        self._hold = 0.0
        self._applied = 1.0  # the linear gain at the end of the last piece (ramped from it: no clicks)
        self._ceiling = 32768 * 10 ** (self.CEILING_DB / 20)
        self._delay = np.zeros(self.BLOCK * self.LOOK_BLOCKS)  # samples waiting for the look-ahead
        self._need = [1.0] * self.LOOK_BLOCKS  # the gain those blocks need to stay under the ceiling
        self._limit = 1.0
        self._ready = np.zeros(0)  # limited sound not handed out yet
        self._release = 1 - pow(2.718281828, -1 / (self.RELEASE_S * 1000))

    def _auto(self, rms_db, seconds):
        """«Авто»: the gain (dB) for this piece, from how loud it is."""
        if rms_db is None:  # digital silence (a lost piece, DTX): learn nothing, keep the gate as it is
            return self.auto_db * self._gate
        if self._floor_db is None or rms_db < self._floor_db:  # the first piece: what this microphone hears empty
            self._floor_db = rms_db
        else:
            self._floor_db += min(rms_db - self._floor_db, self.FLOOR_RISE_DB_S * seconds)
        sound = rms_db > max(self._floor_db + self.OPEN_DB, self.ABSOLUTE_GATE_DB)
        if sound:
            if self._level_db is None:
                self._level_db = rms_db
            else:
                tau = self.LEVEL_UP_S if rms_db > self._level_db else self.LEVEL_DOWN_S
                self._level_db += (rms_db - self._level_db) * min(1.0, seconds / tau)
            want = max(0.0, min(float(GAIN_MAX_DB), self.TARGET_DB - self._level_db))
            step = (self.DOWN_DB_S if want < self.auto_db else self.UP_DB_S) * seconds
            self.auto_db += max(-step, min(step, want - self.auto_db))
            self._hold = self.HOLD_S
            self._gate = min(1.0, self._gate + seconds / self.GATE_OPEN_S)
        elif self._hold > 0:
            self._hold -= seconds
        else:
            self._gate = max(0.0, self._gate - seconds / self.GATE_CLOSE_S)
        return self.auto_db * self._gate

    def process(self, pcm: bytes, auto=True, manual_db=0.0) -> bytes:
        """The same length of sound, louder and never over CEILING_DB (2 ms later)."""
        np = self._np
        x = np.frombuffer(pcm[: len(pcm) // 2 * 2], dtype="<i2").astype(np.float64)
        if not len(x):
            return b""
        seconds = len(x) / RATE
        if auto:
            rms = float(np.sqrt(np.mean(x * x)))
            gain_db = self._auto(20 * float(np.log10(rms / 32768)) if rms > 0 else None, seconds)
        else:
            gain_db = max(0.0, min(float(GAIN_MAX_DB), float(manual_db)))
        target = 10 ** (gain_db / 20)
        x = x * np.linspace(self._applied, target, len(x) + 1)[1:]
        self._applied = target
        return np.clip(np.rint(self._limit_all(x)), -32768, 32767).astype("<i2").tobytes()

    def _limit_all(self, x):
        """The limiter: block by block (1 ms), the gain ramps between block ends that are each under what this block
        and the next LOOK_BLOCKS need, so no sample is ever over the ceiling."""
        np = self._np
        buf = np.concatenate([self._delay, x])
        whole = len(buf) // self.BLOCK * self.BLOCK
        blocks = buf[:whole].reshape(-1, self.BLOCK)
        peaks = np.abs(blocks).max(axis=1)
        start = self._limit
        need = self._need[: self.LOOK_BLOCKS] + [
            min(1.0, self._ceiling / p) if p > 0 else 1.0 for p in peaks[self.LOOK_BLOCKS :].tolist()
        ]
        count = max(0, len(blocks) - self.LOOK_BLOCKS)
        ends = []
        for k in range(count):
            end = min(min(need[k : k + self.LOOK_BLOCKS + 1]), self._limit + (1.0 - self._limit) * self._release)
            ends.append(end)
            self._limit = end
        out = []
        if count:
            ends = np.array(ends)
            starts = np.concatenate([[start], ends[:-1]])
            ramp = np.arange(1, self.BLOCK + 1) / self.BLOCK
            out.append((blocks[:count] * (starts[:, None] + (ends - starts)[:, None] * ramp)).ravel())
        done = count * self.BLOCK
        self._need = need[len(blocks) - self.LOOK_BLOCKS :]
        self._delay = buf[done:]
        ready = np.concatenate([self._ready, *out])
        if len(ready) < len(x):  # a piece that is no whole number of ms: the delay grows by the rest, once
            ready = np.concatenate([np.zeros(len(x) - len(ready)), ready])
        y, self._ready = ready[: len(x)], ready[len(x) :]
        return np.clip(y, -self._ceiling, self._ceiling)


WARM_MS = 3000  # after the station's start: the sound output and the decoding made before any flight


class AudioRuntime(QObject):
    """«cameraAudio» in QML: the active camera's microphone on this PC, in the recording and in the broadcast."""

    changed = Signal()
    levelChanged = Signal()
    # Every decoded 20 ms piece (48 kHz mono s16) with the time it came (time.monotonic): the recording and the
    # broadcast take it; emitted in the interface thread.
    pcm = Signal(bytes, float)
    _decoded = Signal(str, bytes, float, int)  # device, the cleaned piece, when, the raw piece's loudest sample

    def __init__(
        self,
        devices,
        connections,
        store_path=None,
        sink_factory=qt_sink,
        decoder_factory=pyav_decoder,
        clock=time.monotonic,
        run_async=True,
        firmware_version=lambda: "",
        audio_enabled=lambda: None,
        cleaner_factory=NoiseCleaner,
        gain_factory=SoundGain,
    ):
        super().__init__()
        self._devices = devices
        self.firmware_version = firmware_version  # () -> the active camera's Uhiles version ("" = not known)
        self.audio_enabled = audio_enabled  # () -> Waybeam's audio.enabled on the active camera (None = not known)
        self._connections = connections
        self._store = Path(store_path) if store_path else None
        self._sink_factory = sink_factory
        self._decoder_factory = decoder_factory
        self._cleaner_factory = cleaner_factory  # None = the sound as decoded (tests)
        self._cleaner = None
        self._gain_factory = gain_factory  # None = no «Підсилення» (tests)
        self._gain = None
        self._clip_at = None  # clock() of the last piece the camera's input clipped in
        self._clock = clock
        self._run_async = run_async
        self._muted, self._volume, self._gain_auto, self._gain_db = self._load()
        self._sink = None
        self._closed = False
        self._no_output = False
        self._relay = None
        self._device = ""
        self._attached_at = None
        self._heard_at = None
        self._heard: set[str] = set()  # cameras that sent sound in this run
        self._real: set[str] = set()  # cameras whose sound was louder than their empty input (REAL_SOUND_PIECES)
        self._loud_run = 0  # loud pieces in a row now
        self._silence_from = None  # clock() since when every piece was near-silence (None: real sound)
        self._quiet_top = 0  # the loudest sample since then
        self._level = LEVEL_FLOOR_DB
        self._level_at = None
        self._stream = None
        self._queue: queue.Queue = queue.Queue(maxsize=200)
        self._worker = None
        self._state_key = None
        self._decoded.connect(self._take)
        self._timer = QTimer(self)
        self._timer.setInterval(ATTACH_MS)
        self._timer.timeout.connect(self._look)
        self._timer.start()
        if run_async:
            # Everything the first sound needs, made now on the home screen, not at the flight's start (owner's flight
            # 2026-12-17 18:18, the first after the station started: the screen stood 1,1 s and the first picture
            # came 1,2 s late while the sound output and the decoding were made for the first time).
            QTimer.singleShot(WARM_MS, self.warm_up)

    # --- saved choices --------------------------------------------------------------
    def _load(self):
        data = read_json(self._store, {}) if self._store else {}
        if not isinstance(data, dict):
            data = {}
        volume = data.get("volume", 80)
        volume = max(0, min(100, int(volume))) if isinstance(volume, (int, float)) else 80
        gain = data.get("gainDb", GAIN_MANUAL_DB)
        gain = max(0, min(GAIN_MAX_DB, int(gain))) if isinstance(gain, (int, float)) else GAIN_MANUAL_DB
        return bool(data.get("muted", False)), volume, bool(data.get("gainAuto", True)), gain

    def _save(self):
        if self._store is None:
            return
        try:
            write_json_atomic(
                self._store,
                {"muted": self._muted, "volume": self._volume, "gainAuto": self._gain_auto, "gainDb": self._gain_db},
            )
        except OSError:
            pass

    @Slot()
    def warm_up(self):
        """The PC's sound output opened (in its own thread) and kept for the run, the decoding's first use (PyAV's Opus,
        numpy, the cleaner, «Підсилення») done once in a thread of its own: the flight's start makes nothing new."""
        if self._closed:
            return
        self._ensure_sink()
        if self._run_async:
            threading.Thread(target=self.warm_parts, name="camera-audio-warm", daemon=True).start()
        else:
            self.warm_parts()

    def warm_parts(self):
        """Made once and thrown away (each camera's cleaner and «Авто» start afresh at the flight)."""
        try:
            silence = bytes(FRAME_BYTES)
            peak(silence)
            loudness_db(silence)
            if self._cleaner_factory is not None:
                self._cleaner_factory().clean(silence)
            if self._gain_factory is not None:
                self._gain_factory().process(silence, True, 0)
            self._decoder_factory()
        except Exception:  # noqa: BLE001 - only a warm-up: the flight makes them as before
            pass

    # --- the active camera's relay --------------------------------------------------------
    def _look(self):
        """Hook onto the relay the active camera's video comes through now (made at the flight's start)."""
        device = str(getattr(self._devices, "activeId", "") or "")
        relay = None
        if device:
            try:
                relay = self._connections.relay_for(device)
            except Exception:  # noqa: BLE001 - no relay = no sound, never an error
                relay = None
        if relay is not self._relay or device != self._device:
            old = self._relay
            if old is not None and getattr(old, "on_audio", None) is not None:
                old.on_audio = None
            self._relay, self._device = relay, device
            self._attached_at = self._clock() if relay is not None else None
            self._stream = OpusStream(self._decoder_factory)
            # Made by the decoding thread with the first sound (2.1.33 bench: numpy's first import ≈0,3 s stood the
            # screen when it was made here, on the interface thread, at the flight's start).
            self._cleaner = None
            self._gain = None  # «Авто» learns each camera's microphone afresh
            self._clip_at = None
            self._silence_from = None
            self._loud_run = 0
            if relay is not None:
                relay.on_audio = self._hear
        if relay is not None:
            # The speakers opened now, at the flight's start, whether muted or not (bench 2.1.32: the first unmute
            # stood the whole station 1,1 s while the PC's sound output opened). Sound on/off then only writes or not.
            self._ensure_sink()
        self._update()

    def _hear(self, packet: bytes, now: float):
        """In the relay's thread: never waits (the video goes on at once)."""
        try:
            self._queue.put_nowait((self._device, packet, now))
        except queue.Full:
            return
        if not self._run_async:
            self._work_once()
            return
        if self._worker is None or not self._worker.is_alive():
            self._worker = threading.Thread(target=self._work, name="camera-audio", daemon=True)
            self._worker.start()

    def _work(self):
        while True:
            try:
                device, packet, now = self._queue.get(timeout=5)
            except queue.Empty:
                return  # started again by the next packet
            self._decode_one(device, packet, now)

    def _work_once(self):
        while True:
            try:
                device, packet, now = self._queue.get_nowait()
            except queue.Empty:
                return
            self._decode_one(device, packet, now)

    def _decode_one(self, device, packet, now):
        stream, cleaner, gain = self._stream, self._cleaner, self._gain
        if stream is None:
            return
        if cleaner is None and self._cleaner_factory is not None:
            cleaner = self._cleaner = self._cleaner_factory()
        if gain is None and self._gain_factory is not None:
            gain = self._gain = self._gain_factory()
        for piece in stream.feed(packet, now):
            top = peak(piece)  # «is there a microphone» and clipping look at the sound as the camera sent it
            if cleaner is not None:
                piece = cleaner.clean(piece)
            if gain is not None:  # after the cleaner (the hiss is not raised), before everything that takes it
                piece = gain.process(piece, self._gain_auto, self._gain_db)
            self._decoded.emit(device, piece, now, top)

    def _take(self, device, piece, now, top=None):
        """In the interface thread: play it, hand it to the recording and the broadcast (the cleaned sound; top = the
        loudest sample of the piece as the camera sent it)."""
        if device != self._device:
            return
        self._heard_at = self._clock()
        first = device not in self._heard
        self._heard.add(device)
        if top is None:
            top = peak(piece)
        if top >= CLIP_PEAK:
            self._clip_at = self._heard_at
        if top > SILENT_PEAK:
            self._silence_from = None
            self._quiet_top = 0
            self._loud_run += 1
            if self._loud_run >= REAL_SOUND_PIECES and device not in self._real:
                self._real.add(device)
                first = True
        elif self._silence_from is None:
            self._loud_run = 0
            self._silence_from = self._heard_at
            self._quiet_top = top
        else:
            self._loud_run = 0
            self._quiet_top = max(self._quiet_top, top)
        self._level = loudness_db(piece)
        if self._level_at is None or self._heard_at - self._level_at >= LEVEL_EVERY_S:
            self._level_at = self._heard_at
            self.levelChanged.emit()
        if not self._muted:
            sink = self._ensure_sink()
            if sink is not None:
                sink.write(piece)
        self.pcm.emit(piece, now)
        self._update(force=first)  # only on a change: the first sound, silence found, real sound again

    def _ensure_sink(self):
        if self._sink is None and not self._no_output:
            if self._run_async:  # made, started and written in its own thread: the screen never waits for it
                self._sink = ThreadedSink(self._sink_factory, self._volume / 100, self._no_sound_output)
                return self._sink
            try:
                self._sink = self._sink_factory()
            except Exception:  # noqa: BLE001 - no sound device: said once, the rest goes on
                self._sink = None
            if self._sink is None:
                self._no_sound_output()
            else:
                self._sink.setVolume(self._volume / 100)
        return self._sink

    @Slot()
    def _no_sound_output(self):
        sink, self._sink = self._sink, None
        if isinstance(sink, ThreadedSink):
            sink.stop()
        self._no_output = True
        self._update(force=True)

    def _drop_sink(self, wait=False):
        if self._sink is not None:
            try:
                if isinstance(self._sink, ThreadedSink):
                    self._sink.stop(wait=wait)
                else:
                    self._sink.stop()
            except Exception:  # noqa: BLE001
                pass
        self._sink = None

    def _update(self, force=False):
        key = (self.state, self.available, self._muted, self._volume, self._gain_auto, self._gain_db)
        if force or key != self._state_key:
            self._state_key = key
            self.changed.emit()
            self.levelChanged.emit()

    def tick(self):
        """For tests and the level meter: the state follows the clock."""
        self._update()

    # --- what QML shows --------------------------------------------------------------
    @Property(str, notify=changed)
    def state(self) -> str:
        now = self._clock()
        if self._relay is None:
            return "off"
        if self._heard_at is not None and now - self._heard_at < PLAYING_S:
            if self._silence_from is not None and now - self._silence_from >= SILENCE_S:
                return "silent"  # nothing but silence for SILENCE_S: a quiet room, or no microphone on the board
            return "no-output" if self._no_output and not self._muted else "playing"
        if self._device in self._heard:
            return "waiting"  # it sent sound before: a dropout
        if self._attached_at is not None and now - self._attached_at >= SILENT_CAMERA_S:
            return "none"
        return "waiting"

    @Property(bool, notify=changed)
    def available(self) -> bool:
        """The active camera has sent REAL sound in this run (the sound tile shows only then): never for its empty
        input's silence or noise, not even in the first seconds before «no microphone» is proven."""
        return bool(self._device) and self._device in self._real and self.state != "silent"

    @Property(bool, notify=changed)
    def playing(self) -> bool:
        return self.state == "playing" and not self._muted

    @Property(bool, notify=changed)
    def muted(self) -> bool:
        return self._muted

    @Property(int, notify=changed)
    def volume(self) -> int:
        return self._volume

    @Property(bool, notify=changed)
    def gainAuto(self) -> bool:
        """«Підсилення» → «Авто»: the station brings the sound to a normal loudness by itself (the default)."""
        return self._gain_auto

    @Property(int, notify=changed)
    def gainDb(self) -> int:
        """«Підсилення» by hand, 0 … GAIN_MAX_DB dB (used when «Авто» is off)."""
        return self._gain_db

    @Property(int, notify=levelChanged)
    def gainNow(self) -> int:
        """The gain in dB the sound gets now: what «Авто» chose, or the one set by hand."""
        if not self._gain_auto:
            return self._gain_db
        gain = self._gain
        return int(round(gain.auto_db)) if gain is not None else 0

    @Property(int, constant=True)
    def gainMax(self) -> int:
        return GAIN_MAX_DB

    @Property(float, notify=levelChanged)
    def level(self) -> float:
        """The last piece's loudness (RMS, after the noise is taken out and «Підсилення», before this PC's loudness)
        in dB (−60 … 0): the meter beside the loudness slider."""
        return self._level if self.state == "playing" else LEVEL_FLOOR_DB

    @Property(bool, notify=levelChanged)
    def clipping(self) -> bool:
        """The camera's input clipped within CLIP_SHOW_S: the sound was too loud for it (the meter says so)."""
        return self.state == "playing" and self._clip_at is not None and self._clock() - self._clip_at < CLIP_SHOW_S

    def _firmware(self) -> str:
        try:
            return str(self.firmware_version() or "")
        except Exception:  # noqa: BLE001 - unknown version = the plain text
            return ""

    def _audio_enabled(self):
        try:
            value = self.audio_enabled()
        except Exception:  # noqa: BLE001 - unknown = the plain text
            return None
        return value if isinstance(value, bool) else None

    @Property(str, notify=changed)
    def text(self) -> str:
        state = self.state
        if state == "off":
            return "чекаю звук від камери"
        if state == "none":
            return none_text(self._firmware(), self._audio_enabled())
        if state == "silent":
            if self._quiet_top:
                db = round(level_db(b"", self._quiet_top))
                return f"зараз тихо: лише слабкий шум ({db} дБ)".replace("-", "−")
            return SILENT_TEXT
        if state == "no-output":
            return "на цьому ПК немає виходу звуку"
        if self._muted:
            return "звук вимкнено на станції (S)" if state == "playing" else "звук вимкнено на станції"
        if state == "playing" and self._device not in self._real:
            return "чекаю звук від камери"  # only its empty input so far: no microphone proven yet either way
        return "звук грає" if state == "playing" else "чекаю звук від камери"

    # --- control -------------------------------------------------------------------
    @Slot()
    def toggleMute(self):
        self.setMuted(not self._muted)

    @Slot(bool)
    def setMuted(self, muted):
        self._muted = bool(muted)
        if self._muted:
            self._drop_sink()  # nothing waits in the speakers: on again = the newest sound at once
            if self._relay is not None:
                self._ensure_sink()  # a fresh one right away (the PC's output may have changed): unmute opens nothing
        self._save()
        self._update(force=True)

    @Slot(int)
    def setVolume(self, volume):
        self._volume = max(0, min(100, int(volume)))
        if self._sink is not None:
            self._sink.setVolume(self._volume / 100)
        self._save()
        self._update(force=True)

    @Slot(bool)
    def setGainAuto(self, auto):
        auto = bool(auto)
        if self._gain_auto and not auto and self._gain is not None and self._gain.auto_db > 0:
            self._gain_db = int(round(self._gain.auto_db))  # «Авто» off: by hand from what it found, no jump
        self._gain_auto = auto
        self._save()
        self._update(force=True)

    @Slot(int)
    def setGainDb(self, db):
        self._gain_db = max(0, min(GAIN_MAX_DB, int(db)))
        self._save()
        self._update(force=True)

    @Slot()
    def shutdown(self):
        self._closed = True
        self._timer.stop()
        if self._relay is not None:
            self._relay.on_audio = None
        self._relay = None
        self._drop_sink(wait=True)
