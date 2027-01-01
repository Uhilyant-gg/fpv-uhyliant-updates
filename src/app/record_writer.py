"""The station's record written with the FFmpeg libraries (PyAV): an encoder, the sound and an MP4 that opens after a crash.

No Qt here: it runs in the station (dvr_own) and, for the spare recorder, in a process of its own (recorder_helper).
"""

from __future__ import annotations

import threading
import time
from collections import deque
from fractions import Fraction

import crash_mp4
import own_encoder

SOUND_RATE = 48000
SOUND_PIECE = 1024
# After a long break a minute of its silence is written, little by little, and the sound's time steps over the rest. The whole
# of it does not work: each half a second is a fragment, dearer the longer the file (2 h took 40 s), and until the sound has
# caught up FFmpeg holds the new pictures in memory: a crash took them all.
SOUND_TURN_S = 0.003  # with each picture and each piece of sound
SOUND_END_S = 0.5  # at the end of the file; what is left then is a step in the sound's time
QUIET_PIECES = 6  # after so many silent pieces the encoder's packets are all the same silence
QUIET_TURN = 12  # packets between two looks at the clock: half a fragment
QUIET_MOST = 60 * SOUND_RATE // SOUND_PIECE  # silent packets written for one break
SOUND_AHEAD_US = 10_000_000  # after a break the sound may come this much before the first picture
BITRATES = {"high": 12_000_000, "normal": 6_000_000, "low": 2_500_000}
SIZES = {"1080": (1920, 1080), "720": (1280, 720), "480": (854, 480)}
RGB = ("rgba", "rgb0", "bgra", "bgr0", "argb", "0rgb")


def output_size(options, width, height):
    """The file's picture: the pilot's choice or the first picture's own size (even numbers: H.264 has no others)."""
    width, height = SIZES.get(options.get("size")) or (width, height)
    return max(2, width // 2 * 2), max(2, height // 2 * 2)


class Writer:
    """The encoders and the file; lives in one thread. ``owner`` gives ``_options``, ``_disk``, ``_picker``, hears the
    encoder's name (``encoder``) and every picture that came out (``came_out``). Pictures come as FFmpeg's (av.VideoFrame)
    with their time on the record's clock, sound as 48 kHz mono 16-bit pieces."""

    def __init__(self, owner, av, np, frame, first_us):
        self._owner, self._av, self._np = owner, av, np
        self._file = threading.Lock()  # the container: this thread's, or the rescuer's when this one hangs
        self._shut = False
        self._ears = threading.Lock()  # the sound's encoder: two threads in it at once would take the program down
        self._times = deque()  # the pictures inside the encoder: their times on the record's clock and in the file
        options = owner._options
        self._first = first_us
        self._last = -own_encoder.US.denominator
        self._size = output_size(options, frame.width, frame.height)
        self._source = frame.format.name
        fps = float(options.get("rate") or 60)
        bitrate = BITRATES.get(options.get("quality"), BITRATES["high"])
        self._samples = 0
        self._pcm = bytearray()
        self._due = deque()  # sound not written yet: bytes, or a number of silent samples
        self._have = 0  # samples given so far, written or due
        self._quiet = 0  # silent pieces in a row
        self._hush = None  # the encoder's newest packet: (bytes, time in samples)
        self._apart = 0  # samples in the file that did not go through the encoder
        for name in owner._picker.names(*self._size, fps, bitrate, self._source):
            out = crash_mp4.open_output(av, owner._disk)
            try:
                video = out.add_stream(name, rate=max(1, round(fps)))
                context = own_encoder.prepare(video.codec_context, name, *self._size, fps, bitrate, self._source)
                video.time_base = crash_mp4.CLOCK
                if self._source in RGB:
                    context.colorspace, context.color_range = 1, 1  # BT.709, TV levels: what the conversion below makes
                context.open()
            except Exception:  # noqa: BLE001 - the next one
                owner._picker.bad(name)
                continue
            self._out, self._video, self._context = out, video, context
            self._step = own_encoder.STEP_US.get(name, own_encoder.STEP_LEAST_US)
            self._gap = round(own_encoder.GAP_S.get(name, crash_mp4.GAP_MAX_S) * 1_000_000)
            owner.encoder = name
            break
        else:
            raise RuntimeError("no encoder")
        self._audio = None
        if options.get("sound") != "0":
            self._audio = out.add_stream("aac", rate=SOUND_RATE, layout="mono")
            self._audio.codec_context.bit_rate = 96_000

    def picture(self, out, at):
        if (out.width, out.height) != self._size or out.format.name != self._context.pix_fmt:
            how = {"dst_colorspace": "ITU709", "dst_color_range": "MPEG"} if out.format.name in RGB else {}
            out = out.reformat(*self._size, format=self._context.pix_fmt, **how)
        if self._last >= 0:
            self._step_clock(at, self._gap)
        pts = max(at - self._first, self._last + self._step)
        self._last = pts
        out.pts, out.time_base = pts, own_encoder.US
        self._times.append((at, pts))
        self._put(self._context.encode(out))
        self.catch_up()

    def _step_clock(self, at, most):
        """A break longer than the file can say: the record's clock steps, for the pictures and the sound together."""
        self._first += max(0, at - self._first - self._last - most)

    def _put(self, packets):
        for packet in packets:
            at, pts = self._times.popleft()  # no B-frames: they come out in order
            if self._owner.came_out(at):
                if self._times:
                    # Its true length, for when a fragment ends with it (the silence of a break closes them while the encoder
                    # holds its newest pictures): FFmpeg would guess 1/60 s, and the next picture would stand off its time.
                    packet.duration = round((self._times[0][1] - pts) * own_encoder.US / packet.time_base)
                self._mux(packet, self._video)

    def _mux(self, packet, stream):
        with self._file:
            if not self._shut:
                packet.stream = stream  # only here: PyAV refuses a stream of a file that a rescuer has closed
                self._out.mux(packet)

    def sound(self, pcm, at):
        """The sound heard at ``at``; b"" = silence up to there."""
        if self._audio is None:
            return
        with self._ears:
            if self._last >= 0:  # before the picture that ends the break: the sound must not run ahead of its step
                self._step_clock(at, self._gap - SOUND_AHEAD_US)
            self._due_at(pcm, (at - self._first) * SOUND_RATE // 1_000_000)
            self._write_due(SOUND_TURN_S)

    def _due_at(self, pcm, begins):
        hole = begins - self._have
        if hole > SOUND_RATE // 1000:  # a hole nobody filled: silence, so the sound stays in step
            self._due.append(hole)
            self._have += hole
        elif hole < 0:
            pcm = pcm[-hole * 2 :]
        if pcm:
            self._due.append(bytes(pcm))
            self._have += len(pcm) // 2

    @property
    def behind(self) -> bool:
        return bool(self._due)

    def catch_up(self):
        if self._due:
            with self._ears:
                self._write_due(SOUND_TURN_S)

    def _write_due(self, turn_s, last=False):
        """What is due, in its order, for ``turn_s`` at most. ``last``: all of it; silence that takes longer is left out
        and the sound's time steps over it."""
        end = time.perf_counter() + turn_s
        while self._due:
            late = time.perf_counter() > end
            if late and not last:
                return
            item = self._due.popleft()
            if isinstance(item, bytes):
                self._pcm += item
                self._pieces()
                continue
            whole = item // SOUND_PIECE
            if whole and self._quiet >= QUIET_PIECES and not self._pcm and self._hush is not None:
                over = whole if late else max(0, whole - QUIET_MOST)
                if over:
                    self._hush = self._hush[0], self._hush[1] + over * SOUND_PIECE
                else:
                    self._copy_silence(over := min(whole, QUIET_TURN))
                self._apart += over * SOUND_PIECE
                item -= over * SOUND_PIECE
            else:
                some = min(item, SOUND_PIECE - len(self._pcm) // 2)
                self._pcm += bytes(2 * some)
                item -= some
                self._pieces()
            if item:
                self._due.appendleft(item)

    def _copy_silence(self, count):
        """The encoder's own packet of silence once more: about eight times faster than encoding it."""
        data, at = self._hush
        for _ in range(count):
            at += SOUND_PIECE
            packet = self._av.Packet(data)
            packet.pts = packet.dts = at
            packet.duration, packet.time_base = SOUND_PIECE, Fraction(1, SOUND_RATE)
            packet.is_keyframe = True
            self._mux(packet, self._audio)
        self._hush = data, at

    def _pieces(self):
        while len(self._pcm) >= SOUND_PIECE * 2:
            self._piece(bytes(self._pcm[: SOUND_PIECE * 2]))
            del self._pcm[: SOUND_PIECE * 2]

    def _piece(self, pcm):
        self._quiet = 0 if pcm.strip(b"\0") else self._quiet + 1
        samples = self._np.frombuffer(pcm, "<i2").reshape(1, -1)
        frame = self._av.AudioFrame.from_ndarray(samples, format="s16", layout="mono")
        frame.sample_rate, frame.pts, frame.time_base = SOUND_RATE, self._samples, Fraction(1, SOUND_RATE)
        self._samples += samples.shape[1]
        self._encode_sound(frame)

    def _encode_sound(self, frame):
        with self._file:  # PyAV's encoder of a closed file refuses too, so a rescuer may not close it in between
            packets = [] if self._shut else self._audio.encode(frame)
        for packet in packets:
            packet.pts += self._apart
            packet.dts = packet.pts
            self._hush = bytes(packet), packet.pts
            self._mux(packet, self._audio)

    def close(self, flush=True) -> bool:
        """The file gets its end. False when somebody else did it, or its thread hangs in the file itself."""
        if flush:
            self._put(self._context.encode(None))
        # A rescuer never waits for the recorder's thread, nor meets it in the sound's encoder: the file ends without the rest.
        if self._audio is not None and self._ears.acquire(blocking=False):
            try:
                self._write_due(SOUND_END_S if flush else 0.0, last=True)
                if self._pcm:
                    self._piece(bytes(self._pcm))
                    self._pcm.clear()
                self._encode_sound(None)
            finally:
                self._ears.release()
        if not self._file.acquire(timeout=1.0):
            return False
        try:
            if self._shut:
                return False
            self._shut = True
            self._out.close()
            return True
        finally:
            self._file.release()
