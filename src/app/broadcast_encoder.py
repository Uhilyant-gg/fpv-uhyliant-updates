"""Encoding the broadcast picture with the bundled ffmpeg and publishing it.

The pictures come from the station itself, never from a second connection to the camera: the
clean camera picture from the main player, or the flight screen composed with the station OSD
and, if chosen, every extra video window. So broadcasting never adds traffic on the drone link.

`ffmpeg.exe` ships with the package: a narrow LGPL build (see `.github/actions/build-ffmpeg`) with
the Windows Media Foundation H.264 encoder and the RTSP/RTSPS, RTMP/RTMPS and SRT outputs.

Pictures are queued as they come; a writer thread scales and converts them off the interface
thread and hands ffmpeg exactly `fps` frames a second, repeating the last picture when the source
is slower, so servers always receive a steady stream. RTMP servers (YouTube, Facebook) expect an
audio track, so a silent one is added there.

Nothing here proves a real broadcast: the station reports only what the encoder process says.
The address is never logged: ffmpeg's last lines are kept only to pick one plain reason.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QImage

import broadcast_destination

FFMPEG_ENV = 'FPV_FFMPEG'
QUALITY_BITRATES = {'high': 4_000_000, 'normal': 2_500_000, 'low': 1_200_000}
STATE_CONNECTING = 'connecting'
STATE_LIVE = 'live'
STATE_STOPPED = 'stopped'
STATE_ERROR = 'error'
# Live only once ffmpeg has been up a moment AND keeps taking frames: while it is still reaching the
# server it stops reading, so frames taken prove the stream is moving. A connection that does not
# start moving in time is given up (and retried by the runtime).
SETTLE_SECONDS = 3.0
PROGRESS_SECONDS = 2.0  # frames worth of this many seconds must have gone into ffmpeg
CONNECT_TIMEOUT_SECONDS = 20.0

ERROR_HINTS = (
    ('protocol not found', 'destination-unsupported'),
    ('401', 'destination-login'),
    ('unauthorized', 'destination-login'),
    ('authentication', 'destination-login'),
    ('auth failed', 'destination-login'),
    ('403', 'destination-refused'),
    ('forbidden', 'destination-refused'),
    ('already publishing', 'destination-busy'),
    ('stream is busy', 'destination-busy'),
    ('already in use', 'destination-busy'),
    ('404', 'destination-path'),
    ('not found', 'destination-path'),
    ('certificate', 'destination-tls'),
    ('tls', 'destination-tls'),
    ('ssl', 'destination-tls'),
    ('connection refused', 'destination-unreachable'),
    ('failed to resolve', 'destination-unreachable'),
    ('name or service not known', 'destination-unreachable'),
    ('no route to host', 'destination-unreachable'),
    ('network is unreachable', 'destination-unreachable'),
    ('timed out', 'destination-timeout'),
    ('timeout', 'destination-timeout'),
    ('rejected', 'destination-refused'),
    ('unknown encoder', 'encoder-missing'),
    ('could not open encoder', 'encoder-missing'),
    ('error while opening encoder', 'encoder-missing'),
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
    if broadcast_destination.problem(url):
        raise ValueError('destination-invalid')
    scheme = broadcast_destination.scheme_of(url)
    if scheme in ('rtsp', 'rtsps'):
        return ['-f', 'rtsp', '-rtsp_transport', 'tcp', url]
    if scheme == 'srt':
        return ['-f', 'mpegts', url]
    return ['-f', 'flv', url]  # rtmp, rtmps


def wants_audio(destination) -> bool:
    return broadcast_destination.scheme_of(destination) in ('rtmp', 'rtmps')


def encode_args(ffmpeg, destination, width, height, fps, quality, codec='h264_mf', bitrate=None):
    bitrate = int(bitrate or QUALITY_BITRATES.get(str(quality), QUALITY_BITRATES['normal']))
    fps = int(fps)
    args = [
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
        str(fps),
        '-i',
        'pipe:0',
    ]
    audio = wants_audio(destination)
    if audio:
        args += ['-f', 'lavfi', '-i', 'anullsrc=r=44100:cl=stereo']
    args += ['-map', '0:v']
    if audio:
        args += ['-map', '1:a', '-c:a', 'aac', '-b:a', '64k']
    else:
        args += ['-an']
    args += [
        '-c:v',
        codec,
        '-rate_control',
        'cbr',
        '-b:v',
        str(bitrate),
        '-maxrate',
        str(bitrate),
        '-bufsize',
        str(bitrate),
        '-g',
        str(max(2, fps * 2)),
        '-pix_fmt',
        'yuv420p',
        *output_args(destination),
    ]
    return args


def scaled_size(width, height, target_height):
    """A target size with an even width and height, keeping the picture's proportions."""
    width, height = int(width), int(height)
    if width < 2 or height < 2:
        return 0, 0
    target_height = max(2, min(int(target_height), height))
    scaled_width = max(2, round(width * target_height / height))
    return scaled_width - scaled_width % 2, target_height - target_height % 2


URL_PATTERN = re.compile(r'[a-z][a-z0-9+.-]*://\S+', re.IGNORECASE)


def scrub(line, destination=''):
    """An ffmpeg log line without any address in it (stream keys and passwords live there)."""
    text = str(line or '')
    if destination:
        text = text.replace(destination, '<url>')
    return URL_PATTERN.sub('<url>', text)


def reason_from_log(lines):
    text = ' '.join(lines).lower()
    for needle, code in ERROR_HINTS:
        if needle in text:
            return code
    return 'destination-failed'


class BroadcastEncoder:
    """One ffmpeg process fed at a steady frame rate from a writer thread."""

    def __init__(
        self,
        destination,
        quality='normal',
        target_height=720,
        fps=30,
        bitrate=None,
        ffmpeg='',
        popen=None,
        clock=time.monotonic,
        sleep=time.sleep,
    ):
        self.destination = str(destination or '').strip()
        output_args(self.destination)  # fail early on an address we cannot publish to
        self._quality = str(quality)
        # bits/s: the quality's rate, or a lower one the station chose for a slow uplink
        self._bitrate = int(bitrate or QUALITY_BITRATES.get(self._quality, QUALITY_BITRATES['normal']))
        self._height = int(target_height)
        self._fps = max(5, min(int(fps), 60))
        self._ffmpeg = str(ffmpeg or '') or find_ffmpeg()
        self._popen = popen or subprocess.Popen
        self._clock = clock
        self._sleep = sleep
        self._process = None
        self._latest = None  # the newest picture, converted by the writer thread
        self._new = threading.Event()
        self._writer = None
        self._drain = None
        self._log = []
        self._state = STATE_CONNECTING
        self._reason = ''
        self._size = (0, 0)
        self._sent = 0
        self._spawned_at = None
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
        """Keep the newest picture; cheap, so it can be called from the interface thread."""
        if self._state not in (STATE_CONNECTING, STATE_LIVE) or image is None or image.isNull():
            return False
        if self._process is None and not self._spawn(image):
            return False
        with self._lock:
            self._latest = image
        self._new.set()
        return True

    def _spawn(self, image):
        width, height = scaled_size(image.width(), image.height(), self._height)
        if width < 2 or height < 2:
            return False
        self._size = (width, height)
        args = encode_args(
            self._ffmpeg, self.destination, width, height, self._fps, self._quality, bitrate=self._bitrate
        )
        kwargs = {}
        if sys.platform == 'win32':
            kwargs['creationflags'] = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
        try:
            self._process = self._popen(
                args,
                stdin=subprocess.PIPE,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                **kwargs,
            )
        except OSError:
            self._state, self._reason = STATE_ERROR, 'encoder-missing'
            return False
        self._spawned_at = self._clock()
        self._writer = threading.Thread(target=self._write_loop, name='broadcast-writer', daemon=True)
        self._writer.start()
        self._drain = threading.Thread(target=self._drain_log, name='broadcast-log', daemon=True)
        self._drain.start()
        return True

    def _convert(self, image):
        width, height = self._size
        if (image.width(), image.height()) != (width, height):
            image = image.scaled(width, height, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
        data = image.convertToFormat(QImage.Format.Format_RGBA8888)
        if data.bytesPerLine() == width * 4:
            return bytes(data.constBits())[: width * height * 4]
        rows = data.constBits()
        stride = data.bytesPerLine()
        return b''.join(bytes(rows[y * stride : y * stride + width * 4]) for y in range(height))

    def _write_loop(self):
        """Steady frames: a new picture when there is one, else the last one again."""
        process = self._process
        period = 1.0 / self._fps
        raw = None
        self._new.wait(timeout=5)
        next_at = self._clock()
        while process is not None and not self._stop_requested:
            if self._new.is_set():
                self._new.clear()
                with self._lock:
                    image = self._latest
                if image is not None:
                    try:
                        raw = self._convert(image)
                    except Exception:
                        raw = raw
            if raw is not None:
                try:
                    process.stdin.write(raw)
                    process.stdin.flush()
                except (OSError, ValueError, AttributeError):
                    if not self._stop_requested:
                        self._fail()
                    return
                with self._lock:
                    self._sent += 1
            next_at += period
            delay = next_at - self._clock()
            if delay > 0:
                self._sleep(delay)
            elif delay < -1.0:
                next_at = self._clock()  # far behind (a slow PC): do not burst to catch up

    def _drain_log(self):
        process = self._process
        if process is None or process.stderr is None:
            return
        for raw in iter(process.stderr.readline, b''):
            line = scrub(raw.decode(errors='replace').strip(), self.destination)
            if not line:
                continue
            self._log.append(line)
            del self._log[:-8]

    def _fail(self):
        if self._state != STATE_ERROR:
            self._state = STATE_ERROR
            self._reason = reason_from_log(self._log)

    def snapshot(self):
        process = self._process
        if process is not None and process.poll() is not None and not self._stop_requested:
            if self._drain is not None:
                self._drain.join(timeout=0.5)
            self._fail()
        if self._state == STATE_CONNECTING and self._spawned_at is not None:
            waited = self._clock() - self._spawned_at
            with self._lock:
                taken = self._sent
            if waited >= SETTLE_SECONDS and taken >= self._fps * PROGRESS_SECONDS:
                self._state = STATE_LIVE
                self._started = self._clock()
            elif waited >= CONNECT_TIMEOUT_SECONDS:
                self._state, self._reason = STATE_ERROR, 'destination-timeout'
        if self._state == STATE_ERROR and not self._reason:
            self._reason = reason_from_log(self._log)
        live_seconds = int(self._clock() - self._started) if self._started is not None else 0
        with self._lock:
            sent = self._sent
        bitrate = self._bitrate // 1000 if self._state == STATE_LIVE else 0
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
        """Never blocks the interface thread for long: ffmpeg is ended first (closing its input while the
        writer thread is inside a write would wait on the pipe's lock until ffmpeg exits), then the pipe."""
        self._stop_requested = True
        self._new.set()
        process, self._process = self._process, None
        if process is not None:
            try:
                process.terminate()
            except OSError:
                pass
            try:
                process.wait(timeout=0.5)
            except subprocess.TimeoutExpired:
                try:
                    process.kill()
                    process.wait(timeout=0.5)
                except (OSError, subprocess.TimeoutExpired):
                    pass
            writer = self._writer
            if writer is not None and writer is not threading.current_thread():
                writer.join(timeout=0.5)
            if writer is None or not writer.is_alive():
                try:
                    if process.stdin is not None:
                        process.stdin.close()
                except (OSError, ValueError):
                    pass
        self._state = STATE_STOPPED
