"""Sending the composed flight picture to a broadcast server through ffmpeg.

The station already composes what the pilot sees (the main video, the station OSD and the extra
stream windows) for recording. Broadcasting that same picture needs an encoder, and the station
carries one: `ffmpeg.exe` ships with the package (LGPL build, no GPL codecs). Frames arrive from the
flight screen as pictures, are scaled once to the chosen height, and go to ffmpeg through a pipe;
ffmpeg encodes H.264 (Media Foundation when the machine has it, OpenH264 otherwise) and publishes
to RTSP, SRT or RTMP.

Clean camera video does not go through here: it is republished packet by packet without decoding
(`rtsp_publish.py`) and costs almost no CPU.

Nothing here proves a real broadcast: the station reports only what the encoder process says.
"""

from __future__ import annotations

import os
import queue
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QImage

FFMPEG_ENV = 'FPV_FFMPEG'
QUALITY_BITRATES = {'high': 4_000_000, 'normal': 2_500_000, 'low': 1_200_000}
TARGET_HEIGHTS = {'1080': 1080, '720': 720, '480': 480}
STATE_CONNECTING = 'connecting'
STATE_LIVE = 'live'
STATE_STOPPED = 'stopped'
STATE_ERROR = 'error'

ERROR_HINTS = (
    ('401', 'destination-refused'),
    ('403', 'destination-refused'),
    ('unauthorized', 'destination-refused'),
    ('forbidden', 'destination-refused'),
    ('connection refused', 'destination-unreachable'),
    ('failed to connect', 'destination-unreachable'),
    ('connection timed out', 'destination-unreachable'),
    ('no route to host', 'destination-unreachable'),
    ('name or service not known', 'destination-unreachable'),
    ('protocol not found', 'destination-unsupported'),
    ('unknown encoder', 'encoder-missing'),
)


def find_ffmpeg(explicit=''):
    """Where ffmpeg lives: the setting, the environment, the package, this checkout, then PATH."""
    for candidate in (explicit, os.environ.get(FFMPEG_ENV, '')):
        path = str(candidate or '').strip()
        if path and Path(path).is_file():
            return path
    if getattr(sys, 'frozen', False):
        base = Path(getattr(sys, '_MEIPASS', Path(sys.executable).resolve().parent))
    else:
        base = Path(__file__).resolve().parent
    for candidate in (
        base / 'ffmpeg' / 'ffmpeg.exe',
        base / 'ffmpeg.exe',
        base.parent.parent / 'third_party' / 'ffmpeg' / 'bin' / 'ffmpeg.exe',
    ):
        if candidate.is_file():
            return str(candidate)
    found = shutil.which('ffmpeg')
    return found or ''


def output_args(destination):
    """Publishing options for the destination's scheme; raises ValueError for anything else."""
    url = str(destination or '').strip()
    lower = url.lower()
    if lower.startswith(('rtsp://', 'rtsps://')):
        return ['-f', 'rtsp', '-rtsp_transport', 'tcp', url]
    if lower.startswith('srt://'):
        return ['-f', 'mpegts', url]
    if lower.startswith(('rtmp://', 'rtmps://')):
        return ['-f', 'flv', url]
    raise ValueError('destination-invalid')


def encode_args(ffmpeg, destination, width, height, fps, quality, codec='h264_mf'):
    bitrate = int(QUALITY_BITRATES.get(str(quality), QUALITY_BITRATES['normal']))
    return [
        str(ffmpeg),
        '-hide_banner',
        '-nostdin',
        '-loglevel',
        'error',
        '-f',
        'rawvideo',
        '-pix_fmt',
        'rgba',
        '-s',
        f'{int(width)}x{int(height)}',
        '-r',
        str(int(fps)),
        '-i',
        'pipe:0',
        '-an',
        '-c:v',
        codec,
        '-b:v',
        str(bitrate),
        '-g',
        str(max(2, int(fps) * 2)),
        '-pix_fmt',
        'yuv420p',
        *output_args(destination),
    ]


def scaled_size(width, height, target_height):
    """A target size with an even width and height, keeping the picture's proportions."""
    width, height = int(width), int(height)
    if width < 2 or height < 2:
        return 0, 0
    target_height = max(2, min(int(target_height), height))
    scaled_width = max(2, round(width * target_height / height))
    return scaled_width - scaled_width % 2, target_height - target_height % 2


def reason_from_log(lines):
    text = ' '.join(lines).lower()
    for needle, code in ERROR_HINTS:
        if needle in text:
            return code
    return 'destination-failed'


class BroadcastEncoder:
    """One ffmpeg process fed with composed frames from a worker thread."""

    def __init__(
        self,
        destination,
        quality='normal',
        target_height=720,
        fps=30,
        ffmpeg='',
        popen=None,
        clock=time.monotonic,
    ):
        self.destination = str(destination or '').strip()
        output_args(self.destination)  # fail early on an address we cannot publish to
        self._quality = str(quality)
        self._height = int(target_height)
        self._fps = max(5, min(int(fps), 60))
        self._ffmpeg = str(ffmpeg or '') or find_ffmpeg()
        self._popen = popen or subprocess.Popen
        self._clock = clock
        self._process = None
        self._frames = queue.Queue(maxsize=3)
        self._writer = None
        self._drain = None
        self._log = []
        self._state = STATE_CONNECTING
        self._reason = ''
        self._size = (0, 0)
        self._sent = 0
        self._started = None
        self._stop_requested = False
        self._lock = threading.Lock()

    @property
    def size(self):
        return self._size

    @property
    def state(self):
        return self._state

    def available(self):
        return bool(self._ffmpeg) and Path(self._ffmpeg).is_file()

    def start(self):
        """Accepts the broadcast; ffmpeg starts as soon as the first picture arrives."""
        if not self.available():
            self._state, self._reason = STATE_ERROR, 'encoder-missing'
            return False
        self._state, self._reason = STATE_CONNECTING, ''
        return True

    def push_image(self, image):
        if self._state not in (STATE_CONNECTING, STATE_LIVE) or image is None or image.isNull():
            return False
        if self._process is None and not self._spawn(image):
            return False
        width, height = self._size
        if (image.width(), image.height()) != (width, height):
            image = image.scaled(width, height, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
        data = image.convertToFormat(QImage.Format.Format_RGBA8888)
        raw = bytes(data.constBits())
        try:
            self._frames.put_nowait(raw)
        except queue.Full:
            try:
                self._frames.get_nowait()
            except queue.Empty:
                pass
            try:
                self._frames.put_nowait(raw)
            except queue.Full:
                return False
        if self._state == STATE_CONNECTING:
            self._state = STATE_LIVE
            self._started = self._clock()
        return True

    def _spawn(self, image):
        width, height = scaled_size(image.width(), image.height(), self._height)
        if width < 2 or height < 2:
            return False
        self._size = (width, height)
        args = encode_args(self._ffmpeg, self.destination, width, height, self._fps, self._quality)
        try:
            self._process = self._popen(
                args,
                stdin=subprocess.PIPE,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
            )
        except OSError:
            self._state, self._reason = STATE_ERROR, 'encoder-missing'
            return False
        self._writer = threading.Thread(target=self._write_loop, name='broadcast-writer', daemon=True)
        self._writer.start()
        self._drain = threading.Thread(target=self._drain_log, name='broadcast-log', daemon=True)
        self._drain.start()
        return True

    def _write_loop(self):
        process = self._process
        while process is not None and not self._stop_requested:
            try:
                raw = self._frames.get(timeout=0.5)
            except queue.Empty:
                continue
            try:
                process.stdin.write(raw)
                process.stdin.flush()
            except (OSError, ValueError):
                self._fail()
                return
            with self._lock:
                self._sent += 1

    def _drain_log(self):
        process = self._process
        if process is None or process.stderr is None:
            return
        for raw in iter(process.stderr.readline, b''):
            line = raw.decode(errors='replace').strip()
            if not line:
                continue
            self._log.append(line)
            del self._log[:-5]

    def _fail(self):
        if self._state != STATE_ERROR:
            self._state = STATE_ERROR
            self._reason = reason_from_log(self._log)

    def snapshot(self):
        process = self._process
        if process is not None and process.poll() is not None and not self._stop_requested:
            self._fail()
        if self._state == STATE_ERROR and not self._reason:
            self._reason = reason_from_log(self._log)
        live_seconds = int(self._clock() - self._started) if self._started is not None else 0
        with self._lock:
            sent = self._sent
        bitrate = (
            int(QUALITY_BITRATES.get(self._quality, QUALITY_BITRATES['normal']) / 1000)
            if self._state == STATE_LIVE
            else 0
        )
        return {
            'state': self._state,
            'reasonCode': self._reason,
            'packets': sent,
            'bytes': sent,
            'bitrateKbps': bitrate,
            'startedAt': self._started,
            'liveSeconds': live_seconds,
        }

    def stop(self):
        self._stop_requested = True
        process, self._process = self._process, None
        if process is not None:
            try:
                if process.stdin is not None:
                    process.stdin.close()
            except (OSError, ValueError):
                pass
            try:
                process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                process.terminate()
                try:
                    process.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    process.kill()
        self._state = STATE_STOPPED
