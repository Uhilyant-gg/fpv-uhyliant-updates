"""The station's record written with the FFmpeg libraries (PyAV): an encoder, the sound and an MP4 that opens after a crash.

No Qt here: it runs in the station (dvr_own) and, for the spare recorder, in a process of its own (recorder_helper).
"""

from __future__ import annotations

import threading
from collections import deque
from fractions import Fraction

import crash_mp4
import own_encoder

SOUND_RATE = 48000
SOUND_PIECE = 1024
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
        self._times = deque()  # the record's times of the pictures inside the encoder
        options = owner._options
        self._first = first_us
        self._last = -own_encoder.US.denominator
        self._size = output_size(options, frame.width, frame.height)
        self._source = frame.format.name
        fps = float(options.get("rate") or 60)
        bitrate = BITRATES.get(options.get("quality"), BITRATES["high"])
        self._samples = 0
        self._pcm = bytearray()
        for name in owner._picker.names(*self._size, fps, bitrate, self._source):
            out = crash_mp4.open_output(av, owner._disk)
            try:
                video = out.add_stream(name, rate=max(1, round(fps)))
                context = own_encoder.prepare(video.codec_context, name, *self._size, fps, bitrate, self._source)
                video.time_base = own_encoder.US
                if self._source in RGB:
                    context.colorspace, context.color_range = 1, 1  # BT.709, TV levels: what the conversion below makes
                context.open()
            except Exception:  # noqa: BLE001 - the next one
                owner._picker.bad(name)
                continue
            self._out, self._video, self._context = out, video, context
            self._step = own_encoder.STEP_US.get(name, 1)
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
        pts = max(at - self._first, self._last + self._step)
        self._last = pts
        out.pts, out.time_base = pts, own_encoder.US
        self._times.append(at)
        self._put(self._context.encode(out))

    def _put(self, packets):
        for packet in packets:
            if self._owner.came_out(self._times.popleft()):  # no B-frames: they come out in order
                packet.stream = self._video
                self._mux(packet)

    def _mux(self, packet):
        with self._file:
            if not self._shut:
                self._out.mux(packet)

    def sound(self, pcm, at):
        if self._audio is None:
            return
        have = self._samples + len(self._pcm) // 2
        begins = (at - self._first) * SOUND_RATE // 1_000_000
        if begins > have + SOUND_RATE // 1000:  # a hole nobody filled: silence, so the sound stays in step
            self._pcm += bytes(2 * (begins - have))
        elif begins < have:
            pcm = pcm[(have - begins) * 2 :]
        self._pcm += pcm
        while len(self._pcm) >= SOUND_PIECE * 2:
            self._piece(bytes(self._pcm[: SOUND_PIECE * 2]))
            del self._pcm[: SOUND_PIECE * 2]

    def _piece(self, pcm):
        samples = self._np.frombuffer(pcm, "<i2").reshape(1, -1)
        frame = self._av.AudioFrame.from_ndarray(samples, format="s16", layout="mono")
        frame.sample_rate, frame.pts, frame.time_base = SOUND_RATE, self._samples, Fraction(1, SOUND_RATE)
        self._samples += samples.shape[1]
        for packet in self._audio.encode(frame):
            self._mux(packet)

    def close(self, flush=True) -> bool:
        """The file gets its end. False when somebody else did it, or its thread hangs in the file itself."""
        if flush:
            self._put(self._context.encode(None))
        if self._audio is not None:
            if self._pcm:
                self._piece(bytes(self._pcm))
            for packet in self._audio.encode(None):
                self._mux(packet)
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
