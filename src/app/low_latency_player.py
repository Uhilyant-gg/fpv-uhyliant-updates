"""The flight video's own player: FFmpeg (PyAV) without buffering, frames straight into the video output.

Owner, 2026-12-04 («бери затримку відео»): the station timed its own share of the video delay at 775 ms on
the owner's PC. Measured here with the same probe: Qt's MediaPlayer holds ~21 frames (714 ms); Qt 6.10/6.12's
«LowLatencyStreaming» made it worse (1.2–1.7 s, frames lost); FFmpeg opened without buffering, one decoding
thread, gives ~70 ms. So the main video is decoded here and every frame goes into the VideoOutput's own
QVideoSink: the recording, the broadcast, the link monitor, the zoom and the OSD keep working as before.

Kept like Qt's MediaPlayer for the QML around it: source, videoOutput (or videoSink), play(), stop(),
playing, playbackState (MediaPlayer's numbers), errorOccurred(error, errorString).
The decoder runs in its own thread; only the newest decoded frame waits for the screen (an old one is
dropped, never queued): the picture is never late because the screen was busy. A live stream's frames are paced
(frame_pacing.py, 2026-12-05): each is shown at its own time in the stream plus a 10–30 ms buffer that follows how
unevenly the frames come, so the picture moves evenly instead of in jerks.
"""

from __future__ import annotations

import os
import tempfile
import threading
import time
from urllib.parse import urlparse
from urllib.request import url2pathname

from PySide6.QtCore import Property, QObject, QSize, QUrl, Signal, Slot
from PySide6.QtMultimedia import QVideoFrame, QVideoFrameFormat, QVideoSink
from PySide6.QtQml import QmlElement

from frame_pacing import FramePacer, Presenter
from frame_tap import LatestFrame
import zone_tracker

QML_IMPORT_NAME = "Uhyliant.Video"
QML_IMPORT_MAJOR_VERSION = 1

STOPPED, PLAYING = 0, 1  # MediaPlayer.StoppedState, MediaPlayer.PlayingState
OPEN_TIMEOUT_S = 8.0
# Camera video always goes over UDP first (owner, 2026-12-04: no waiting for lost packets). When nothing comes
# over UDP this long (a router or firewall drops it), the same stream is opened over TCP as the spare way:
# the video plays with a bigger delay and the station says so (transport = "tcp").
UDP_OPEN_TIMEOUT_S = 4.0
# Owner, 2026-12-04 (option 1): when the video stops in flight, the next open tries UDP and TCP at once and
# takes the first picture (UDP when both come within PREFER_UDP_S); while on TCP, UDP is tried again in the
# background every UDP_RETRY_S and the picture moves back to it without a gap.
PREFER_UDP_S = 0.3
UDP_RETRY_S = 30.0


def _decode(packet):
    """The packet's frames; an error while the video card decodes turns hardware decoding off for this run."""
    try:
        return packet.decode()
    except Exception:
        if HW_DECODE["on"] and not HW_DECODE["failed"]:
            HW_DECODE["failed"] = True  # software from the next open (the station's recovery opens it again)
        raise


class _Cancelled(Exception):
    pass


def _close(container):
    if container is not None:
        try:
            container.close()
        except Exception:  # noqa: BLE001
            pass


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


# Hardware decoding (2026-12-05): on Windows the video card decodes (D3D11VA) and the frame comes back as NV12, which
# the video output takes as it is. Measured on the owner's PC at 720p: 5.9 ms a frame and steady (software: 7.1 ms,
# 11 ms at the 95th percentile), no frame held back. Where it cannot start, FFmpeg decodes in software by itself; a
# decoding error with it on turns it off for this run (the station's recovery opens the video again in software).
HW_DECODE = {"on": os.name == "nt", "failed": False}


def hwaccel():
    """FFmpeg's hardware decoding for av.open, or None (software)."""
    if not HW_DECODE["on"] or HW_DECODE["failed"]:
        return None
    try:
        from av.codec.hwaccel import HWAccel

        return HWAccel(device_type="d3d11va", allow_software_fallback=True)
    except Exception:  # noqa: BLE001 - an FFmpeg without it: software
        return None


def _hw_failure(error):
    """True when an open failed in FFmpeg's hardware decoding itself (no video card, remote desktop, old driver)."""
    import traceback

    return any("hwaccel" in (frame.filename or "") for frame in traceback.extract_tb(error.__traceback__))


def av_open(target, **kwargs):
    import av

    accel = hwaccel()
    if accel is None:
        return av.open(target, **kwargs)
    try:
        return av.open(target, hwaccel=accel, **kwargs)
    except Exception as error:  # noqa: BLE001 - the video card could not start: software for this run, at once
        if not _hw_failure(error):
            raise
        HW_DECODE["failed"] = True
    return av.open(target, **kwargs)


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


class _Pulled:
    """The camera's video over UDP through the station's own RTSP client and relay (spares rebuilt, in order),
    opened by FFmpeg from this PC; closing it ends the RTSP session and the relay too."""

    def __init__(self, container, session, relay, sdp_path):
        self.container, self.session, self.relay, self.sdp_path = container, session, relay, sdp_path
        self.primary = False

    @property
    def streams(self):
        return self.container.streams

    def demux(self, *args, **kwargs):
        return self.container.demux(*args, **kwargs)

    def make_primary(self):
        """The main player's video: its relay gives the link figures and the spares (rtp_relay.PULLED)."""
        import rtp_relay

        self.primary = True
        rtp_relay.PULLED["relay"] = self.relay

    def close(self):
        import rtp_relay

        _close(self.container)
        if rtp_relay.PULLED["relay"] is self.relay:
            rtp_relay.PULLED["relay"] = None
        self.relay.stop()
        self.session.close()
        try:
            os.remove(self.sdp_path)
        except OSError:
            pass


# The relay of the main flight video (main.py: the active camera's), asked which decoded frames it hid while the
# camera's intra refresh heals a lost packet (rtp_relay.DisplayHold): those are decoded, never shown. FFmpeg itself
# drops every frame after a lost one until the next full frame (they are «corrupt»), so with such a camera the
# decoder hands them out too (OUTPUT_CORRUPT, on only then: elsewhere the old wait for a full frame stays).
HOLD = {"relay": None}


class DecodeStats:
    """The main video's decoding since the last ``take()`` (the flight recorder, 10×/s): frames, time, late ones."""

    def __init__(self):
        self._lock = threading.Lock()
        self._reset()

    def _reset(self):
        self.frames, self.total_s, self.max_s, self.late = 0, 0.0, 0.0, 0

    decoder = ""  # "gpu" / "cpu" of the last frame (kept across take())

    def decoded(self, seconds: float, frames: int):
        with self._lock:
            self.frames += frames
            self.total_s += seconds
            self.max_s = max(self.max_s, seconds)

    def came_late(self):
        with self._lock:
            self.late += 1

    def take(self) -> dict:
        with self._lock:
            out = {
                "decodeMs": round(1000 * self.total_s / self.frames, 2) if self.frames else None,
                "decodeMaxMs": round(1000 * self.max_s, 2) if self.frames else None,
                "lateFrames": self.late,
                "decoder": self.decoder or None,
            }
            self._reset()
        return out


PRIMARY_STATS = DecodeStats()
OUTPUT_CORRUPT = 8  # AV_CODEC_FLAG_OUTPUT_CORRUPT

PLAY_AFTER_S = 0.15  # FFmpeg is listening on the relay's port by then


def open_pulled(target: str, options: dict):
    """RTSP over UDP the station's own way; None when the camera's RTSP did not go as expected (then FFmpeg's
    own way is tried, as before). Raises when the session started but no picture came (UDP blocked)."""
    import push_video as pv
    import rtsp_udp
    from rtp_relay import RtpRelay

    try:
        session = rtsp_udp.Session(target, timeout=UDP_OPEN_TIMEOUT_S).open(play=False)
    except rtsp_udp.RtspError:
        return None
    relay = None
    path = ""
    try:
        forward = pv.free_loopback_port()
        relay = RtpRelay(session.port, forward, codec=session.media["codec"], sock=session.hand_over(), smoothing=False)
        relay.start()
        folder = os.path.join(tempfile.gettempdir(), "fpv-uhyliant")
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, f"pull-{forward}.sdp")
        with open(path, "w", encoding="ascii") as f:
            f.write(rtsp_udp.loopback_sdp(forward, session.media))
        opts = {k: v for k, v in options.items() if k != "rtsp_transport"}
        # PLAY once FFmpeg listens on the relay's port: the camera's first packets (often a full frame) arrive.
        threading.Timer(PLAY_AFTER_S, session.play).start()
        container = av_open(path, format="sdp", options=opts, timeout=(UDP_OPEN_TIMEOUT_S, READ_TIMEOUT_S))
    except Exception:
        if relay is not None:
            relay.stop()
        session.close()
        if path:
            try:
                os.remove(path)
            except OSError:
                pass
        raise
    return _Pulled(container, session, relay, path)


QT_FORMATS = {
    "yuv420p": QVideoFrameFormat.PixelFormat.Format_YUV420P,
    "yuvj420p": QVideoFrameFormat.PixelFormat.Format_YUV420P,
    "nv12": QVideoFrameFormat.PixelFormat.Format_NV12,  # hardware decoding
}


def frame_to_qt(frame) -> QVideoFrame | None:
    """A decoded PyAV frame as a QVideoFrame (YUV 4:2:0 or NV12 as it comes), copying each plane row by row only
    when the line lengths differ."""
    name = frame.format.name
    if name not in QT_FORMATS:
        frame, name = frame.reformat(format="yuv420p"), "yuv420p"
    width, height = frame.width, frame.height
    out = QVideoFrame(QVideoFrameFormat(QSize(width, height), QT_FORMATS[name]))
    if not out.map(QVideoFrame.MapMode.WriteOnly):
        return None
    chroma_rows = (height + 1) // 2
    if name == "nv12":  # Y, then U and V side by side: a full-width half-height plane
        shapes = ((height, width), (chroma_rows, (width + 1) // 2 * 2))
    else:
        shapes = ((height, width), (chroma_rows, (width + 1) // 2), (chroma_rows, (width + 1) // 2))
    try:
        for index, (rows, row_bytes) in enumerate(shapes):
            plane = frame.planes[index]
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
    primaryChanged = Signal()
    decoderChanged = Signal()
    _frameReady = Signal(int)
    _ended = Signal(int, str, bool)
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
        # The last run that showed a picture ended by itself (the video stopped in flight): race next time.
        self._race_next = False
        self._primary = False  # the main flight video (Main.qml): its pulled relay feeds the link figures
        self.udp_retry_s = UDP_RETRY_S
        self.pacing = True  # even frame pacing for live streams (off: each frame shown the moment it is decoded)
        self._pacer = FramePacer()
        self._hold = None  # rtp_relay.DisplayHold of the main flight video
        self._heals = False  # the decoder hands out frames FFmpeg calls corrupt (intra refresh heals them)
        self._presenter = None  # the pacing thread, while a live stream plays
        self._direct_sink = None
        self._decoder = ""  # "gpu" / "cpu": who decoded the last frame («Обладнання»)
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
            self._direct_sink = None  # paced frames go the screen thread's way until the next play()
            self.videoOutputChanged.emit()

    videoOutput = Property(QObject, _get_output, _set_output, notify=videoOutputChanged)

    def _get_sink(self):
        return self.sink()

    def _set_sink(self, value):
        self._sink = value
        self._output = None
        self._direct_sink = None  # paced frames go the screen thread's way until the next play()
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

    def _get_primary(self):
        return self._primary

    def _set_primary(self, value):
        self._primary = bool(value)

    primary = Property(bool, _get_primary, _set_primary, notify=primaryChanged)

    @Property(str, notify=decoderChanged)
    def decoder(self):
        """Who decodes the video now: "gpu" (the video card: its frames come as NV12), "cpu" or "" (none yet)."""
        return self._decoder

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
        self._stop_presenter()
        target, fmt = media_target(self._source)
        if self.pacing and (fmt == "sdp" or "://" in target):  # live video; a recorded file plays as before
            self._pacer = FramePacer()
            # The paced frame goes into the video output from the pacing thread itself, as Qt's own players do:
            # a busy screen thread would otherwise shift it again. The sink is looked up here, on this thread.
            self._direct_sink = self.sink()
            self._presenter = Presenter(self._present_paced)
        self._set_state(PLAYING)
        threading.Thread(target=self._run, args=(generation, self._source), name="video-decoder", daemon=True).start()

    @Slot()
    def stop(self):
        self._generation += 1  # the running decoder sees it and ends; its frames are not shown any more
        self._stop_presenter()
        with self._lock:
            self._pending = None
        self._set_playing(False)
        self._set_state(STOPPED)
        self._set_transport("")

    # --- the decoder thread ---------------------------------------------------------------------------------
    @staticmethod
    def _open(source, transport=""):
        target, fmt = media_target(source)
        options = dict(DEMUX_OPTIONS)
        if fmt is None and "://" not in target:
            # A recorded file: «nobuffer» would drop what was read while probing (a live stream only loses
            # the packets before its next key frame).
            options.pop("fflags")
        open_timeout = OPEN_TIMEOUT_S
        if transport == "udp" and fmt is None and target.lower().startswith("rtsp://"):
            pulled = open_pulled(target, options)
            if pulled is not None:
                stream = pulled.streams.video[0]
                stream.codec_context.thread_type = "NONE"
                stream.codec_context.thread_count = 1
                return pulled, stream
        if transport:
            # Only this way: FFmpeg's own silent switch from UDP to TCP is off, the station decides.
            options["rtsp_transport"] = transport
            if transport == "udp":
                open_timeout = UDP_OPEN_TIMEOUT_S
        container = av_open(target, format=fmt, options=options, timeout=(open_timeout, READ_TIMEOUT_S))
        stream = container.streams.video[0]
        # One decoding thread: FFmpeg's frame threads hold one frame each, so more threads = more delay.
        stream.codec_context.thread_type = "NONE"
        stream.codec_context.thread_count = 1
        return container, stream

    def _run(self, generation, source):
        ways = transports_for(source)
        shown, error = False, ""
        if ways == [""]:
            session, error = self._start(generation, source, "")
        elif self._race_next:
            session, error = self._race(generation, source)
        else:
            session, error = self._start(generation, source, "udp")
            if session is None and generation == self._generation:
                session, error = self._start(generation, source, "tcp")
        if session is not None:
            shown, error = self._pump(generation, source, session, ways != [""])
        presenter = self._presenter
        if presenter is not None and generation == self._generation:
            presenter.flush()  # the last frame before the end is shown, then the end is reported
        self._ended.emit(generation, error, shown)

    def _start(self, generation, source, transport, cancel=None):
        """Opens one way and decodes up to its first picture: ((container, packets, transport, frame), "") or
        (None, error)."""
        container = None
        try:
            container, stream = self._opener(source, transport)
            if self._primary and isinstance(container, _Pulled):
                container.make_primary()
            packets = iter(container.demux(stream))
            for packet in packets:
                if generation != self._generation or (cancel is not None and cancel.is_set()):
                    raise _Cancelled()
                for frame in packet.decode():
                    return (container, packets, transport, frame), ""
            raise EOFError("Відеопотік закінчився.")
        except _Cancelled:
            _close(container)
            return None, ""
        except Exception as exc:  # noqa: BLE001 - whatever FFmpeg says, the station's recovery takes over
            _close(container)
            return None, str(exc) or exc.__class__.__name__

    def _race(self, generation, source):
        """UDP and TCP at once; the first picture wins (UDP when both come within PREFER_UDP_S)."""
        done = threading.Condition()
        results = {}  # transport -> (when, session or None, error)
        cancel = {"udp": threading.Event(), "tcp": threading.Event()}

        def attempt(transport):
            session, error = self._start(generation, source, transport, cancel[transport])
            with done:
                if session is not None and cancel[transport].is_set():
                    _close(session[0])  # the other way won meanwhile
                    session = None
                results[transport] = (time.monotonic(), session, error)
                done.notify_all()

        for transport in ("udp", "tcp"):
            threading.Thread(target=attempt, args=(transport,), name="video-" + transport, daemon=True).start()
        winner, deadline = None, None
        with done:
            while generation == self._generation:
                udp, tcp = results.get("udp"), results.get("tcp")
                if udp is not None and udp[1] is not None:
                    winner = "udp"
                    break
                if tcp is not None and tcp[1] is not None:
                    if udp is not None:  # UDP brought nothing
                        winner = "tcp"
                        break
                    deadline = deadline or tcp[0] + PREFER_UDP_S
                    if time.monotonic() >= deadline:
                        winner = "tcp"
                        break
                    done.wait(max(0.0, deadline - time.monotonic()))
                    continue
                if len(results) == 2:
                    break
                done.wait(0.1)
            for transport in ("udp", "tcp"):
                if transport != winner:
                    cancel[transport].set()
                    if transport in results and results[transport][1] is not None:
                        _close(results[transport][1][0])
            if winner is not None:
                return results[winner][1], ""
            errors = [results[t][2] for t in ("udp", "tcp") if t in results and results[t][2]]
            return None, errors[-1] if errors else ""

    def _pump(self, generation, source, session, retry_udp):
        """Plays a started session to its end; while on TCP, moves back to UDP when it gets through."""
        shown, error = False, ""
        container, packets, transport, frame = session
        probe = None  # {"cancel": Event, "result": session or None, "done": Event}
        next_try = time.monotonic() + self.udp_retry_s
        self._pacer.reset()  # a new stream: its clock starts anew
        self._heals = False  # a new decoder: FFmpeg's default
        if self._hold is not None:
            self._hold.reset()
        self._opened.emit(generation, transport)
        try:
            while True:
                if frame is not None:
                    shown = self._put(generation, frame) or shown
                    frame = None
                if retry_udp and transport == "tcp":
                    if probe is None and time.monotonic() >= next_try:
                        probe = {"cancel": threading.Event(), "done": threading.Event(), "result": None}

                        def try_udp(p=probe):
                            p["result"] = self._start(generation, source, "udp", p["cancel"])[0]
                            p["done"].set()

                        threading.Thread(target=try_udp, name="video-udp-retry", daemon=True).start()
                    elif probe is not None and probe["done"].is_set():
                        if probe["result"] is not None:  # UDP gets through again: the picture moves to it
                            _close(container)
                            container, packets, transport, frame = probe["result"]
                            self._pacer.reset()
                            self._heals = False
                            if self._hold is not None:
                                self._hold.reset()
                            self._opened.emit(generation, transport)
                            probe = None
                            continue
                        probe, next_try = None, time.monotonic() + self.udp_retry_s
                packet = next(packets, None)
                if packet is None:
                    if generation == self._generation:
                        error = "Відеопотік закінчився."
                    break
                if generation != self._generation:
                    break
                if self._primary:
                    self._heal_with(container)
                began = time.perf_counter()
                decoded = list(_decode(packet))
                if self._primary and decoded:
                    PRIMARY_STATS.decoded(time.perf_counter() - began, len(decoded))
                for frame_out in decoded:
                    if generation != self._generation:
                        break
                    shown = self._put(generation, frame_out) or shown
        except Exception as exc:  # noqa: BLE001 - whatever FFmpeg says, the station's recovery takes over
            error = str(exc) or exc.__class__.__name__
        finally:
            if probe is not None:
                probe["cancel"].set()
                if probe["done"].wait(0) and probe["result"] is not None:
                    _close(probe["result"][0])
            _close(container)
        return shown, error

    def _put(self, generation, frame):
        """The newest decoded frame waits for the screen; True when it was a picture."""
        if self._primary and self._held(frame):
            return True  # decoded to heal the picture (intra refresh), the screen keeps the last clean frame
        decoder = "gpu" if frame.format.name == "nv12" else "cpu"
        if self._primary:
            PRIMARY_STATS.decoder = decoder
        if decoder != self._decoder:
            self._decoder = decoder
            self.decoderChanged.emit()
        if self._primary:  # the zone window follows the ground in the main video (zone_tracker, its own thread)
            zone_tracker.offer(frame)
        qt_frame = frame_to_qt(frame)
        if qt_frame is None:
            return False
        if frame.time is not None:  # the frame's own time: which frame it is (the decode probe)
            qt_frame.setStartTime(int(frame.time * 1_000_000))
        presenter = self._presenter
        if presenter is not None:
            due = self._pacer.due(frame.time)
            if self._primary and due <= time.monotonic():
                PRIMARY_STATS.came_late()  # after its moment: shown at once (the network or decoding held it)
            presenter.push(due, (generation, qt_frame))
            return True
        self._present((generation, qt_frame))
        return True

    def _relay(self):
        lookup = HOLD["relay"]
        return lookup() if lookup is not None else None

    def _heal_with(self, container):
        """The decoder hands out «corrupt» frames only while the camera's intra refresh heals them."""
        relay = self._relay()
        want = bool(relay is not None and getattr(relay, "refresh_frames", None))
        if want == self._heals:
            return
        try:
            context = container.streams.video[0].codec_context
            context.flags = (context.flags | OUTPUT_CORRUPT) if want else (context.flags & ~OUTPUT_CORRUPT)
            self._heals = want
        except Exception:  # noqa: BLE001 - the old way: FFmpeg waits for a full frame
            pass

    def _held(self, frame) -> bool:
        relay = self._relay()
        if relay is None:
            return False
        if self._hold is None:
            import rtp_relay

            self._hold = rtp_relay.DisplayHold()
        try:
            return self._hold.hidden(relay, frame.time)
        except Exception:  # noqa: BLE001 - a doubt shows the frame
            return False

    def _present(self, item):
        """The frame's moment came (the pacing thread) or it is shown at once (the decoder thread)."""
        with self._lock:
            first = self._pending is None
            self._pending = item
        if first:
            self._frameReady.emit(item[0])

    def _present_paced(self, item):
        """The frame's moment came (the pacing thread): straight into the video output."""
        sink = self._direct_sink
        if sink is None:
            self._present(item)
            return
        if item[0] != self._generation:
            return
        try:
            sink.setVideoFrame(item[1])
        except RuntimeError:  # the video output was deleted meanwhile (the window closed)
            self._direct_sink = None
            return
        if not self._playing:
            self._present((item[0], None))  # the screen thread notes that the picture plays

    def _stop_presenter(self):
        presenter, self._presenter = self._presenter, None
        if presenter is not None:
            presenter.stop()

    # --- on the GUI thread ----------------------------------------------------------------------------------
    def _show(self, _generation):
        with self._lock:
            pending, self._pending = self._pending, None
        if pending is None or pending[0] != self._generation:
            return
        sink = self.sink()
        if sink is not None and pending[1] is not None:
            sink.setVideoFrame(pending[1])
        self._set_playing(True)

    def _on_opened(self, generation, transport):
        if generation == self._generation:
            self._set_transport(transport)

    def _on_ended(self, generation, error, shown):
        if shown:
            # A picture that stopped by itself (in flight): the next open races UDP and TCP.
            self._race_next = bool(error)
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


@QmlElement
class FrameMirror(QObject):
    """The main video's frames shown in one more video output too (the zone window, owner 2026-12-07).

    Nothing is decoded or received again: the same decoded frame (shared, not copied) goes into the other output,
    which may be in another Windows window (a second display). `source` and `target` are a VideoOutput or its
    QVideoSink. `mirrored(startTime)` says which frame (its time, µs) went in: the zone's cut takes the place found
    in that very frame (zone_tracker.showFrame).
    """

    mirrored = Signal("qint64", arguments=["startTime"])
    sourceChanged = Signal()
    targetChanged = Signal()
    activeChanged = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._source = None
        self._target = None
        self._frame_tap = LatestFrame(self._mirror, self)
        self._active = True

    @staticmethod
    def _sink_of(value):
        if isinstance(value, QVideoSink):
            return value
        if value is not None and hasattr(value, "property"):
            sink = value.property("videoSink")
            return sink if isinstance(sink, QVideoSink) else None
        return None

    def _rewire(self):
        sink = self._sink_of(self._source) if self._active else None
        if sink is self._frame_tap.sink:
            return
        self._frame_tap.watch(sink)  # only the newest frame waits (frame_tap)
        if sink is None:
            # Stopped: the target keeps no mirrored frame (a window reused for the map or another stream never
            # shows the zone's last picture).
            target = self._sink_of(self._target)
            if target is not None:
                target.setVideoFrame(QVideoFrame())
        if sink is not None:
            frame = sink.videoFrame()
            if frame.isValid():
                self._mirror(frame)

    @Slot(QVideoFrame)
    def _mirror(self, frame):
        target = self._sink_of(self._target)
        if target is not None and target is not self._frame_tap.sink:
            target.setVideoFrame(frame)
            self.mirrored.emit(int(frame.startTime()))

    def _get_source(self):
        return self._source

    def _set_source(self, value):
        if value is not self._source:
            self._source = value
            self._rewire()
            self.sourceChanged.emit()

    source = Property(QObject, _get_source, _set_source, notify=sourceChanged)

    def _get_target(self):
        return self._target

    def _set_target(self, value):
        if value is not self._target:
            self._target = value
            frame = self._frame_tap.sink.videoFrame() if self._frame_tap.sink is not None else None
            if frame is not None and frame.isValid():
                self._mirror(frame)
            self.targetChanged.emit()

    target = Property(QObject, _get_target, _set_target, notify=targetChanged)

    def _get_active(self):
        return self._active

    def _set_active(self, value):
        if bool(value) != self._active:
            self._active = bool(value)
            self._rewire()
            self.activeChanged.emit()

    active = Property(bool, _get_active, _set_active, notify=activeChanged)
