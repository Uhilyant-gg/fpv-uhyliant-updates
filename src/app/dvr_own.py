"""The station's own flight recorder: ONE video file that opens after a crash or a power cut (owner, 2026-12-24).

It has the shape of ``dvr_runtime.QtRecorderPipeline``. The screen's thread only puts the picture's reference in a line
(``send``); a thread of its own takes the picture out of Qt, encodes it (own_encoder: the encoder that really works on this
PC) and puts it into the file (crash_mp4); a second one writes the disk. When the encoder fails, gets stuck or cannot keep
up, ``trouble`` says so and ``take_back`` gives back every picture and piece of sound that is not in the file, so dvr_runtime
goes on with the record in parts from exactly there.
"""

from __future__ import annotations

import threading
import time
from collections import deque
from fractions import Fraction

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtMultimedia import QVideoFrame, QVideoFrameFormat

import app_paths
import crash_mp4
import own_encoder

# Pictures waiting for the encoder: 1080p YUV is 3.1 MB, so 80 of them = 1.3 s at 60 fps. More = it does not keep up.
WAIT_FRAMES = 90
WAIT_BYTES = 256 * 1024 * 1024
STUCK_S = 3.0  # one picture that takes this long: the encoder hangs
STOP_S = 3.0  # finishing the file; longer = it is finished without the encoder, or left as after a crash (it plays) and
# mended later. All of it stays below the station's own 5 s at exit (DvrRuntime.shutdown).
SOUND_RATE = 48000
SOUND_PIECE = 1024
BITRATES = {"high": 12_000_000, "normal": 6_000_000, "low": 2_500_000}
SIZES = {"1080": (1920, 1080), "720": (1280, 720), "480": (854, 480)}

_F = QVideoFrameFormat.PixelFormat
# Qt's name -> (FFmpeg's, [(bytes a pixel, rows divided by, pixels divided by) of each plane])
LAYOUTS = {
    _F.Format_YUV420P: ("yuv420p", [(1, 1, 1), (1, 2, 2), (1, 2, 2)]),
    _F.Format_YUV422P: ("yuv422p", [(1, 1, 1), (1, 1, 2), (1, 1, 2)]),
    _F.Format_NV12: ("nv12", [(1, 1, 1), (2, 2, 2)]),
    _F.Format_NV21: ("nv21", [(1, 1, 1), (2, 2, 2)]),
    _F.Format_P010: ("p010le", [(2, 1, 1), (4, 2, 2)]),
    _F.Format_UYVY: ("uyvy422", [(4, 1, 2)]),
    _F.Format_YUYV: ("yuyv422", [(4, 1, 2)]),
    _F.Format_Y8: ("gray", [(1, 1, 1)]),
    _F.Format_RGBA8888: ("rgba", [(4, 1, 1)]),
    _F.Format_RGBX8888: ("rgb0", [(4, 1, 1)]),
    _F.Format_BGRA8888: ("bgra", [(4, 1, 1)]),
    _F.Format_BGRX8888: ("bgr0", [(4, 1, 1)]),
    _F.Format_ARGB8888: ("argb", [(4, 1, 1)]),
    _F.Format_XRGB8888: ("0rgb", [(4, 1, 1)]),
}
RGB = ("rgba", "rgb0", "bgra", "bgr0", "argb", "0rgb")

_picker = None


def picker() -> own_encoder.Picker:
    """One for the station: what was tried once is known for every record of this run."""
    global _picker
    if _picker is None:
        _picker = own_encoder.Picker(app_paths.BASE / "recorder-encoders.json")
    return _picker


def output_size(options, width, height):
    """The file's picture: the pilot's choice or the first picture's own size (even numbers: H.264 has no others)."""
    width, height = SIZES.get(options.get("size")) or (width, height)
    return max(2, width // 2 * 2), max(2, height // 2 * 2)


def source_name(frame) -> str:
    known = LAYOUTS.get(frame.pixelFormat())
    return known[0] if known else ""


def to_av(av, np, frame):
    """A copy of Qt's picture as FFmpeg's (whatever its format: one Qt alone knows goes through its own conversion)."""
    known = LAYOUTS.get(frame.pixelFormat())
    if known is None or not frame.map(QVideoFrame.MapMode.ReadOnly):
        from PySide6.QtGui import QImage  # noqa: PLC0415

        image = frame.toImage().convertToFormat(QImage.Format.Format_RGBA8888)
        if image.isNull():
            raise ValueError("a picture nobody can read")
        rows = np.frombuffer(image.constBits(), np.uint8).reshape(image.height(), image.bytesPerLine())
        return av.VideoFrame.from_ndarray(
            np.ascontiguousarray(rows[:, : image.width() * 4]).reshape(image.height(), image.width(), 4), format="rgba"
        )
    name, planes = known
    try:
        width, height = frame.width(), frame.height()
        out = av.VideoFrame(width, height, name)
        for index, (size, down, across) in enumerate(planes):
            row = (width + across - 1) // across * size
            to, line = out.planes[index], frame.bytesPerLine(index)
            source = np.frombuffer(frame.bits(index), np.uint8)
            target = np.frombuffer(to, np.uint8)
            rows = min(
                (height + down - 1) // down, (len(source) - row) // line + 1, (len(target) - row) // to.line_size + 1
            )
            step = np.lib.stride_tricks.as_strided
            np.copyto(
                step(target, (rows, row), (to.line_size, 1)), step(source, (rows, row), (line, 1), writeable=False)
            )
        return out
    finally:
        frame.unmap()


class OwnRecorderPipeline(QObject):
    """See the module's text. ``on_finished(failed)`` comes on the screen's thread, once."""

    absolute_sound = True  # send_audio takes the record's own time
    _over = Signal()

    def __init__(self, path, on_finished, encoders=None, disk_factory=crash_mp4.DiskFile):
        super().__init__()
        self.path = path
        self._on_finished = on_finished
        self._picker = encoders or picker()
        self._disk = disk_factory(path)
        self._options = {}
        self._cond = threading.Condition()
        self._line = deque()  # (frame, start_us, bytes) and (None, start_us, pcm)
        self._pictures = 0
        self._bytes = 0
        self._inside = deque()  # given to the encoder, their packets have not come yet
        self._cut = None  # the first picture given back: from it on nothing goes into this file any more
        self._writer = None
        self._busy_since = None
        self._stopping = self._given_back = self._last_chance = False
        self._problem = ""
        self.encoder = ""
        self.packets = 0
        self.whole = False  # the file is an ordinary finished MP4
        self.done = False
        self._thread = threading.Thread(target=self._run, name="recorder", daemon=True)
        self._over.connect(self._finish)
        self._limit = QTimer(self)
        self._limit.setSingleShot(True)
        self._limit.setInterval(int(STOP_S * 1000))
        self._limit.timeout.connect(self._give_up)

    # --- the screen's thread ---
    def configure(self, options):
        self._options = dict(options)

    def start(self):
        self._thread.start()

    def send(self, frame) -> bool:
        """Never waits. False = the picture was not taken (``trouble`` says why)."""
        size = frame.width() * frame.height() * (3 if source_name(frame) in ("yuv420p", "nv12", "nv21") else 8) // 2
        with self._cond:
            if self._stopping or self._given_back or self._problem:
                return False
            self._line.append((frame, frame.startTime(), size))
            self._pictures += 1
            self._bytes += size
            if self._pictures > WAIT_FRAMES or self._bytes > WAIT_BYTES:
                self._problem = "slow"  # this picture is in the line: take_back gives it back too
            self._cond.notify()
        return True

    def send_audio(self, pcm: bytes, start_us: int) -> bool:
        with self._cond:
            if self._stopping or self._given_back or self._options.get("sound") == "0":
                return False
            self._line.append((None, start_us, pcm))
            self._cond.notify()
        return True

    @property
    def trouble(self) -> str:
        """'' while all is well; 'slow', 'stuck', 'failed' (the encoder), 'disk', 'disk-full'."""
        if self._disk.problem:
            return self._disk.problem
        since = self._busy_since
        if not self._problem and since is not None and time.monotonic() - since > STUCK_S:
            self._problem = "stuck"
        return self._problem

    def take_back(self):
        """([(frame, start_us)], [(pcm, start_us)]): everything not in the file, in order. The recorder takes no more; it
        finishes the file with what it has."""
        with self._cond:
            self._given_back = True
            items = list(self._inside) + [(f, at) for f, at, _ in self._line if f is not None]
            sounds = [(pcm, at) for f, at, pcm in self._line if f is None]
            self._cut = items[0][1] if items else None
            self._inside.clear()
            self._line.clear()
            self._pictures = self._bytes = 0
            self._cond.notify()
        self._rescue(0.0 if self._problem == "stuck" else 1.0)
        if self.encoder:
            self._picker.bad(self.encoder)
        return items, sounds

    def stop(self):
        with self._cond:
            self._stopping = True
            self._cond.notify()
        if self.done:
            return
        if not self._thread.is_alive():
            self._over.emit()
        else:
            self._limit.start()

    def _give_up(self):
        """It hangs: what is on the disk is a file that plays; it is closed here and mended by dvr_runtime."""
        if not self._last_chance:
            self._last_chance = True
            if not self._given_back:  # else take_back has sent the rescuer already
                with self._cond:
                    self._given_back = True
                    self._line.clear()
                self._rescue(0.0)
            self._limit.start(1500)  # and if the disk hangs too, not longer than this
            return
        self._disk.finish()
        self._finish()

    def _rescue(self, wait_s):
        """The encoder's thread does not come back (it hangs inside its driver): the file, which it is not touching
        there, is finished without it."""

        def job():
            self._thread.join(wait_s)
            if not self._thread.is_alive():
                return  # it finished the file itself
            writer = self._writer
            try:
                if writer is not None and self.packets and writer.close(flush=False):
                    self._disk.finish(STOP_S)
                    self.whole = self._disk.closed and not self._disk.problem
            except Exception:  # noqa: BLE001 - it plays as after a crash
                pass
            self._disk.finish()
            self._over.emit()

        threading.Thread(target=job, name="recorder-rescue", daemon=True).start()

    def _finish(self):
        if self.done or not self._stopping:
            return
        self.done = True
        self._limit.stop()
        self._on_finished(bool(self._problem or self._disk.problem))

    # --- the recorder's thread ---
    def _run(self):
        writer = None
        try:
            import av  # noqa: PLC0415
            import numpy as np  # noqa: PLC0415

            while True:
                with self._cond:
                    while not self._line and not self._stopping and not self._given_back:
                        self._cond.wait()
                    if self._given_back or not self._line:
                        break
                    frame, at, rest = self._line.popleft()
                    if frame is not None:
                        self._pictures -= 1
                        self._bytes -= rest
                        self._inside.append((frame, at))
                if frame is None:
                    if writer is not None:
                        writer.sound(rest, at)
                    continue
                if writer is None:
                    writer = self._writer = _Writer(self, av, np, frame, at)
                self._busy_since = time.monotonic()
                writer.picture(frame, at)
                self._busy_since = None
                del frame
        except Exception:  # noqa: BLE001 - whatever broke, dvr_runtime goes on another way
            self._problem = self._problem or "failed"
        self._busy_since = None
        try:
            if writer is not None and self.packets:
                if writer.close(flush=not self._given_back and not self._problem):
                    self._disk.finish(STOP_S)
                    self.whole = self._disk.closed and not self._disk.problem
        except Exception:  # noqa: BLE001 - it plays as after a crash
            self._problem = self._problem or "failed"
        self._disk.finish()
        self._over.emit()

    def came_out(self, at) -> bool:
        """The picture shown at ``at`` left the encoder and need not be kept any more. False: it was given back
        meanwhile and is in the next file, so not in this one."""
        with self._cond:
            if self._given_back and (self._cut is None or at >= self._cut):
                return False
            if self._inside:
                self._inside.popleft()
            self.packets += 1
        return True


class _Writer:
    """The encoders and the file; lives in the recorder's thread."""

    def __init__(self, owner, av, np, frame, first_us):
        self._owner, self._av, self._np = owner, av, np
        self._file = threading.Lock()  # the container: this thread's, or the rescuer's when this one hangs
        self._shut = False
        self._times = deque()  # the record's times of the pictures inside the encoder
        options = owner._options
        self._first = first_us
        self._last = -1
        self._size = output_size(options, frame.width(), frame.height())
        self._source = source_name(frame)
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
            owner.encoder = name
            break
        else:
            raise RuntimeError("no encoder")
        self._audio = None
        if options.get("sound") != "0":
            self._audio = out.add_stream("aac", rate=SOUND_RATE, layout="mono")
            self._audio.codec_context.bit_rate = 96_000

    def picture(self, frame, at):
        out = to_av(self._av, self._np, frame)
        if (out.width, out.height) != self._size or out.format.name != self._context.pix_fmt:
            how = {"dst_colorspace": "ITU709", "dst_color_range": "MPEG"} if out.format.name in RGB else {}
            out = out.reformat(*self._size, format=self._context.pix_fmt, **how)
        pts = max(at - self._first, self._last + 1)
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
