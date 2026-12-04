"""The flight video's own player: FFmpeg (PyAV) without buffering, frames straight into the video output.

Owner, 2026-12-04 («бери затримку відео»): the station timed its own share of the video delay at 775 ms on
the owner's PC. Measured here with the same probe: Qt's MediaPlayer holds ~21 frames (714 ms); Qt 6.10/6.12's
«LowLatencyStreaming» made it worse (1.2–1.7 s, frames lost); FFmpeg opened without buffering, one decoding
thread, gives ~70 ms. So the main video is decoded here and every frame goes into the VideoOutput's own
QVideoSink: the recording, the broadcast, the link monitor, the zoom and the OSD keep working as before.

Kept like Qt's MediaPlayer for the QML around it: source, videoOutput (or videoSink), play(), stop(),
playing, playbackState (MediaPlayer's numbers), errorOccurred(error, errorString).
The decoder runs in its own thread; only the newest decoded frame waits for the screen (an old one is
dropped, never queued): the picture is never late because the screen was busy.
"""

from __future__ import annotations

import threading
from urllib.parse import urlparse
from urllib.request import url2pathname

from PySide6.QtCore import Property, QObject, QSize, QUrl, Signal, Slot
from PySide6.QtMultimedia import QVideoFrame, QVideoFrameFormat, QVideoSink
from PySide6.QtQml import QmlElement

QML_IMPORT_NAME = "Uhyliant.Video"
QML_IMPORT_MAJOR_VERSION = 1

STOPPED, PLAYING = 0, 1  # MediaPlayer.StoppedState, MediaPlayer.PlayingState
OPEN_TIMEOUT_S = 8.0
# Camera video always goes over UDP first (owner, 2026-12-04: no waiting for lost packets). When nothing comes
# over UDP this long (a router or firewall drops it), the same stream is opened over TCP as the spare way:
# the video plays with a bigger delay and the station says so (transport = "tcp").
UDP_OPEN_TIMEOUT_S = 4.0
READ_TIMEOUT_S = 2.0  # no packet this long: the stream is gone, the station's recovery opens it again
# FFmpeg's own buffers off: no probing beyond the first packets, no reordering queue, frames out at once.
DEMUX_OPTIONS = {
    "fflags": "nobuffer",
    "flags": "low_delay",
    "probesize": "32",
    "analyzeduration": "0",
    "reorder_queue_size": "0",
    "protocol_whitelist": "file,crypto,data,rtsp,rtp,udp,tcp",
}


def media_target(source: str) -> tuple[str, str | None]:
    """(what FFmpeg opens, its format): an SDP file of pushed video, or a network address."""
    source = str(source or "").strip()
    if source.startswith("file:"):
        path = url2pathname(urlparse(source).path)
        if len(path) > 2 and path[0] in "/\\" and path[2] == ":":  # file:///C:/… on Windows
            path = path[1:]
        return path, "sdp" if path.lower().endswith(".sdp") else None
    if source.lower().endswith(".sdp"):
        return source, "sdp"
    return source, None


def transports_for(source: str) -> list[str]:
    """How a stream is tried: an RTSP camera over UDP, then TCP; anything else as it is."""
    target, _fmt = media_target(source)
    return ["udp", "tcp"] if target.lower().startswith(("rtsp://", "rtsps://")) else [""]


def frame_to_qt(frame) -> QVideoFrame | None:
    """A decoded PyAV frame as a QVideoFrame (YUV 4:2:0), copying each plane row by row only when the
    line lengths differ."""
    if frame.format.name not in ("yuv420p", "yuvj420p"):
        frame = frame.reformat(format="yuv420p")
    width, height = frame.width, frame.height
    out = QVideoFrame(QVideoFrameFormat(QSize(width, height), QVideoFrameFormat.PixelFormat.Format_YUV420P))
    if not out.map(QVideoFrame.MapMode.WriteOnly):
        return None
    try:
        for index, plane in enumerate(frame.planes[:3]):
            rows = height if index == 0 else (height + 1) // 2
            row_bytes = width if index == 0 else (width + 1) // 2
            src = memoryview(plane)
            dst = out.bits(index)
            src_line, dst_line = plane.line_size, out.bytesPerLine(index)
            if src_line == dst_line:
                size = min(len(src), len(dst), src_line * rows)
                dst[:size] = src[:size]
            else:
                # Qt rounds an odd height's chroma down: copy only the rows both sides hold.
                rows = min(rows, (len(dst) - row_bytes) // dst_line + 1, (len(src) - row_bytes) // src_line + 1)
                for row in range(rows):
                    dst[row * dst_line : row * dst_line + row_bytes] = src[row * src_line : row * src_line + row_bytes]
    finally:
        out.unmap()
    return out


@QmlElement
class LowLatencyPlayer(QObject):
    sourceChanged = Signal()
    videoOutputChanged = Signal()
    playingChanged = Signal()
    playbackStateChanged = Signal()
    errorOccurred = Signal(int, str)
    transportChanged = Signal()
    _frameReady = Signal(int)
    _ended = Signal(int, str)
    _opened = Signal(int, str)

    def __init__(self, parent=None, opener=None):
        super().__init__(parent)
        self._source = ""
        self._output = None
        self._sink = None
        self._state = STOPPED
        self._playing = False
        self._generation = 0
        self._lock = threading.Lock()
        self._pending = None  # (generation, QVideoFrame): only the newest waits for the screen
        self._opener = opener or self._open
        self._transport = ""
        self._frameReady.connect(self._show)
        self._ended.connect(self._on_ended)
        self._opened.connect(self._on_opened)

    # --- like MediaPlayer ---------------------------------------------------------------------------------
    def _get_source(self):
        return (
            QUrl(self._source)
            if "://" in self._source
            else QUrl.fromLocalFile(self._source)
            if self._source
            else QUrl()
        )

    def _set_source(self, value):
        text = value.toString() if isinstance(value, QUrl) else str(value or "")
        if text != self._source:
            self._source = text
            self.sourceChanged.emit()

    source = Property(QUrl, _get_source, _set_source, notify=sourceChanged)

    def _get_output(self):
        return self._output

    def _set_output(self, value):
        if value is not self._output:
            self._output = value
            self._sink = None
            self.videoOutputChanged.emit()

    videoOutput = Property(QObject, _get_output, _set_output, notify=videoOutputChanged)

    def _get_sink(self):
        return self.sink()

    def _set_sink(self, value):
        self._sink = value
        self._output = None
        self.videoOutputChanged.emit()

    videoSink = Property(QObject, _get_sink, _set_sink, notify=videoOutputChanged)

    def sink(self) -> QVideoSink | None:
        if self._sink is None and self._output is not None:
            sink = self._output.property("videoSink")
            self._sink = sink if isinstance(sink, QVideoSink) else None
        return self._sink

    @Property(bool, notify=playingChanged)
    def playing(self):
        return self._playing

    @Property(int, notify=playbackStateChanged)
    def playbackState(self):
        return self._state

    @Property(str, notify=transportChanged)
    def transport(self):
        """How the video comes now: "udp", "tcp" (the spare way, bigger delay) or "" (not playing / a file)."""
        return self._transport

    @Slot()
    def play(self):
        if not self._source:
            return
        self._generation += 1
        generation = self._generation
        self._set_state(PLAYING)
        threading.Thread(target=self._run, args=(generation, self._source), name="video-decoder", daemon=True).start()

    @Slot()
    def stop(self):
        self._generation += 1  # the running decoder sees it and ends; its frames are not shown any more
        with self._lock:
            self._pending = None
        self._set_playing(False)
        self._set_state(STOPPED)
        self._set_transport("")

    # --- the decoder thread ---------------------------------------------------------------------------------
    @staticmethod
    def _open(source, transport=""):
        import av

        target, fmt = media_target(source)
        options = dict(DEMUX_OPTIONS)
        if fmt is None and "://" not in target:
            # A recorded file: «nobuffer» would drop what was read while probing (a live stream only loses
            # the packets before its next key frame).
            options.pop("fflags")
        open_timeout = OPEN_TIMEOUT_S
        if transport:
            # Only this way: FFmpeg's own silent switch from UDP to TCP is off, the station decides.
            options["rtsp_transport"] = transport
            if transport == "udp":
                open_timeout = UDP_OPEN_TIMEOUT_S
        container = av.open(target, format=fmt, options=options, timeout=(open_timeout, READ_TIMEOUT_S))
        stream = container.streams.video[0]
        # One decoding thread: FFmpeg's frame threads hold one frame each, so more threads = more delay.
        stream.codec_context.thread_type = "NONE"
        stream.codec_context.thread_count = 1
        return container, stream

    def _run(self, generation, source):
        ways = transports_for(source)
        for number, transport in enumerate(ways):
            shown, error = self._play_once(generation, source, transport)
            # UDP gave no picture at all: the spare way, TCP. Once a picture came, an end is the station's
            # recovery's business (it opens the stream again, UDP first).
            if shown or not error or number + 1 == len(ways) or generation != self._generation:
                break
        self._ended.emit(generation, error)

    def _play_once(self, generation, source, transport):
        """Opens and plays the stream one way; returns (a frame was shown, error)."""
        container = None
        error = ""
        shown = False
        try:
            container, stream = self._opener(source, transport)
            self._opened.emit(generation, transport)
            for packet in container.demux(stream):
                if generation != self._generation:
                    break
                for frame in packet.decode():
                    if generation != self._generation:
                        break
                    qt_frame = frame_to_qt(frame)
                    if qt_frame is None:
                        continue
                    if frame.time is not None:  # the frame's own time: which frame it is (the decode probe)
                        qt_frame.setStartTime(int(frame.time * 1_000_000))
                    with self._lock:
                        first = self._pending is None
                        self._pending = (generation, qt_frame)
                    shown = True
                    if first:
                        self._frameReady.emit(generation)
            if generation == self._generation:
                error = "Відеопотік закінчився."
        except Exception as exc:  # noqa: BLE001 - whatever FFmpeg says, the station's recovery takes over
            error = str(exc) or exc.__class__.__name__
        finally:
            if container is not None:
                try:
                    container.close()
                except Exception:  # noqa: BLE001
                    pass
        return shown, error

    # --- on the GUI thread ----------------------------------------------------------------------------------
    def _show(self, _generation):
        with self._lock:
            pending, self._pending = self._pending, None
        if pending is None or pending[0] != self._generation:
            return
        sink = self.sink()
        if sink is not None:
            sink.setVideoFrame(pending[1])
        self._set_playing(True)

    def _on_opened(self, generation, transport):
        if generation == self._generation:
            self._set_transport(transport)

    def _on_ended(self, generation, error):
        if generation != self._generation:
            return  # stopped or started again meanwhile
        self._set_playing(False)
        self._set_state(STOPPED)
        self._set_transport("")
        if error:
            self.errorOccurred.emit(1, error)

    def _set_playing(self, value):
        if value != self._playing:
            self._playing = value
            self.playingChanged.emit()

    def _set_transport(self, value):
        if value != self._transport:
            self._transport = value
            self.transportChanged.emit()

    def _set_state(self, value):
        if value != self._state:
            self._state = value
            self.playbackStateChanged.emit()
