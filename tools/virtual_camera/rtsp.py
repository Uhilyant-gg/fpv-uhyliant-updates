"""The camera's video: RTSP on 554 (/stream=0, also /, /stream=1) over UDP or TCP, and majestic's «outgoing»
stream (RTP over UDP to the station's address, the first udp entry of outgoing.servers). Every packet goes through the
video link (loss, delay, jitter)."""

from __future__ import annotations

import socket
import socketserver
import struct
import threading
import time
import uuid
from pathlib import Path

from . import video

SSRC = 0x56434D30


class Streamer:
    """Plays the recording at its frame rate for as long as the camera is on; sends each frame to every viewer."""

    def __init__(
        self,
        clip: video.Clip,
        link,
        outgoing=lambda: None,
        settings=lambda: (False, video.MTU_PAYLOAD),
        payload_type=None,
        ssrc=None,
    ):
        """settings() → (connected, payload): how Waybeam sends the push (waybeam.Encoder.send_settings).
        payload_type / ssrc: another stream than the main video (our image's USB camera: type 99, its own source id)."""
        self.clip, self.link, self.outgoing, self.settings = clip, link, outgoing, settings
        self.payload_type = clip.payload_type if payload_type is None else payload_type
        self.ssrc = SSRC if ssrc is None else ssrc
        self.viewers: dict[str, callable] = {}
        self.seq = 0
        self.timestamp = 0
        self.frames_sent = 0
        self._index = 0
        # Uhiles (intra refresh): a full frame only when asked (console `кадр на запит`); the clip's own ones are left
        # out then, the next one after an ask goes.
        self.keys_on_request = False
        self._key_asked = False
        self._keys = [i for i, f in enumerate(clip.frames) if video.is_key(f, clip.codec)] or [0]
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread = None
        self._push = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self._push6 = None  # our firmware's «IPv6»: Waybeam to udp://[v6]:port
        self._connected = {}  # socket → the target it is connect()ed to

    def _sender(self, target, connected=False):
        """send(packet, target) for the push. Connected like Waybeam's connectedUdp: a new target is connect()ed on
        the SAME socket (Waybeam's output_socket_configure), and the kernel keeps the source address the socket's
        first connect() chose (the camera's LAN address even toward the WireGuard tunnel)."""
        if ":" not in str(target[0]):
            sock = self._push
        else:
            if self._push6 is None:
                self._push6 = socket.socket(socket.AF_INET6, socket.SOCK_DGRAM)
            sock = self._push6
        if not connected:
            return sock.sendto
        if self._connected.get(sock) != target:
            try:
                sock.connect(target)
            except OSError:  # no route yet: Waybeam sends unconnected then
                self._connected.pop(sock, None)
                return sock.sendto
            self._connected[sock] = target
        return lambda packet, _target: sock.send(packet)

    def start(self):
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="video", daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
        with self._lock:
            self.viewers.clear()

    @property
    def running(self):
        return self._thread is not None and self._thread.is_alive() and not self._stop.is_set()

    def add(self, name, send):
        with self._lock:
            self.viewers[name] = send
        self.idr()

    def remove(self, name):
        with self._lock:
            self.viewers.pop(name, None)

    def idr(self):
        """The next frame is a key frame (the last one before now: the clip goes back a little)."""
        with self._lock:
            self._index = max((k for k in self._keys if k <= self._index), default=0)
            self._key_asked = True

    def _run(self):
        step = 1.0 / self.clip.fps
        tick = step * video.CLOCK
        nxt = time.monotonic()
        while not self._stop.is_set():
            nxt += step
            with self._lock:
                frame = self.clip.frames[self._index]
                self._index = (self._index + 1) % len(self.clip.frames)
                skip = False
                if self.keys_on_request and video.is_key(frame, self.clip.codec):
                    skip, self._key_asked = not self._key_asked, False
                viewers = list(self.viewers.values())
            target = self.outgoing()
            connected, payload = self.settings()
            if (viewers or target) and not skip:
                pieces = [p for nal in frame for p in video.payload_pieces(nal, self.clip.codec, payload)]
                for i, piece in enumerate(pieces):
                    packet = video.rtp_packet(
                        piece, self.seq, int(self.timestamp), i == len(pieces) - 1, self.payload_type, self.ssrc
                    )
                    self.seq = (self.seq + 1) & 0xFFFF
                    for send in viewers:
                        self.link.send(send, packet)
                    if target:
                        self.link.send(self._sender(target, connected), packet, target)
                self.frames_sent += 1
            self.timestamp = (self.timestamp + tick) % (1 << 32)
            wait = nxt - time.monotonic()
            if wait > 0:
                self._stop.wait(wait)
            elif wait < -1:
                nxt = time.monotonic()


AUDIO_SSRC = 0x56434D41
THERMAL_SSRC = 0x56434D54
THERMAL_PT = 99  # our image's USB camera as its own stream (uh_thermal), to the video's port + pdelta
AUDIO_PT = 98  # Waybeam's Opus
TONE = Path(__file__).with_name("tone.opus")  # build_tone.py: Opus packets, each after its 2-byte length


def tone_packets(path=TONE) -> list[bytes]:
    data = Path(path).read_bytes()
    out, i = [], 0
    while i + 2 <= len(data):
        (n,) = struct.unpack_from("!H", data, i)
        out.append(data[i + 2 : i + 2 + n])
        i += 2 + n
    return out


class AudioStreamer:
    """Our image's microphone: Opus every 20 ms (RTP type 98, its own source id) to the video's own destination, the
    way Waybeam sends it (outgoing.audioPort 0). The sound is a looped test clip (build_tone.py: beeps, then the board's
    empty input). Uhiles 0.2.15's DTX: a packet of 2 bytes or less is not sent, its 20 ms still move the RTP time on and
    the sequence stays unbroken (fpv-uhyliant-firmware uhyliant/waybeam/apply.py)."""

    def __init__(self, link, outgoing, enabled, packets=None):
        self.link, self.outgoing, self.enabled = link, outgoing, enabled
        self.packets = packets if packets is not None else tone_packets()
        self.seq = 0
        self.timestamp = 0
        self.sent = 0
        self._stop = threading.Event()
        self._thread = None
        self._push = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self._push6 = None

    def _sender(self, target):
        if ":" not in str(target[0]):
            return self._push.sendto
        if self._push6 is None:
            self._push6 = socket.socket(socket.AF_INET6, socket.SOCK_DGRAM)
        return self._push6.sendto

    def start(self):
        if not self.packets:
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="audio", daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()

    def _run(self):
        nxt = time.monotonic()
        index = 0
        while not self._stop.is_set():
            nxt += 0.02
            target = self.outgoing()
            if len(self.packets[index]) <= 2:
                pass  # DTX: nothing on the link
            elif target and self.enabled():
                header = struct.pack("!BBHII", 0x80, AUDIO_PT, self.seq, self.timestamp, AUDIO_SSRC)
                self.link.send(self._sender(target), header + self.packets[index], target)
                self.seq = (self.seq + 1) & 0xFFFF
                self.sent += 1
            index = (index + 1) % len(self.packets)
            self.timestamp = (self.timestamp + 960) % (1 << 32)  # RFC 7587: 48 kHz clock, 20 ms a packet
            wait = nxt - time.monotonic()
            if wait > 0:
                self._stop.wait(wait)
            elif wait < -1:
                nxt = time.monotonic()


def _udp_pair(host):
    """An even RTP port with the RTCP port after it, both bound (a closed RTCP port upsets some players)."""
    for _ in range(50):
        rtp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        rtp.bind((host, 0))
        port = rtp.getsockname()[1]
        if port % 2 == 0:
            rtcp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            try:
                rtcp.bind((host, port + 1))
                return rtp, rtcp
            except OSError:
                rtcp.close()
        rtp.close()
    raise OSError("no RTP ports")


class RtspServer(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(self, camera, host, port=554):
        self.camera = camera
        self.rtp, self.rtcp = _udp_pair(host)
        threading.Thread(target=self._drain_rtcp, daemon=True).start()
        super().__init__((host, port), RtspHandler)

    def _drain_rtcp(self):
        while True:
            try:
                self.rtcp.recvfrom(2048)
            except OSError:
                return

    def server_close(self):
        super().server_close()
        for s in (self.rtp, self.rtcp):
            s.close()


PATHS = ("", "/", "/stream=0", "/stream=1")


class RtspHandler(socketserver.BaseRequestHandler):
    def setup(self):
        self.session = ""
        self.lock = threading.Lock()
        self.alive = True

    def _path(self, url: str) -> str:
        if url.startswith("rtsp://"):
            url = "/" + url[7:].split("/", 1)[1] if "/" in url[7:] else "/"
        return url.split("?", 1)[0].rstrip("/").removesuffix("/trackID=0") or "/"

    def _reply(self, cseq, status="200 OK", headers=None, body=""):
        lines = [f"RTSP/1.0 {status}", f"CSeq: {cseq}", "Server: majestic (virtual camera)"]
        for k, v in (headers or {}).items():
            lines.append(f"{k}: {v}")
        data = body.encode()
        if data:
            lines.append(f"Content-Length: {len(data)}")
        with self.lock:
            self.request.sendall(("\r\n".join(lines) + "\r\n\r\n").encode() + data)

    def _send_tcp(self, channel, packet):
        if not self.alive:
            return
        with self.lock:
            try:
                self.request.sendall(b"$" + bytes([channel]) + len(packet).to_bytes(2, "big") + packet)
            except OSError:
                self.alive = False

    def handle(self):
        server: RtspServer = self.server
        camera = server.camera
        buffer = b""
        try:
            while True:
                while buffer.startswith(b"$"):  # RTCP from a TCP viewer: skipped
                    if len(buffer) < 4:
                        break
                    size = int.from_bytes(buffer[2:4], "big")
                    if len(buffer) < 4 + size:
                        break
                    buffer = buffer[4 + size :]
                if b"\r\n\r\n" not in buffer:
                    chunk = self.request.recv(65536)
                    if not chunk:
                        return
                    buffer += chunk
                    continue
                head, _, buffer = buffer.partition(b"\r\n\r\n")
                lines = head.decode("utf-8", "replace").split("\r\n")
                headers = {}
                for line in lines[1:]:
                    k, _, v = line.partition(":")
                    headers[k.strip().lower()] = v.strip()
                length = int(headers.get("content-length") or 0)
                while len(buffer) < length:
                    chunk = self.request.recv(65536)
                    if not chunk:
                        return
                    buffer += chunk
                buffer = buffer[length:]
                parts = lines[0].split()
                if len(parts) < 2:
                    continue
                self._answer(camera, server, parts[0].upper(), parts[1], headers)
                if headers.get("connection", "").lower() == "close":
                    return
        except OSError:
            pass
        finally:
            self.alive = False
            if self.session:
                camera.streamer.remove(self.session)

    def _answer(self, camera, server, method, url, headers):
        cseq = headers.get("cseq", "0")
        camera.note_rtsp(method, self._path(url))
        if method == "OPTIONS":
            return self._reply(
                cseq, headers={"Public": "OPTIONS, DESCRIBE, SETUP, PLAY, PAUSE, TEARDOWN, GET_PARAMETER"}
            )
        if method in ("DESCRIBE", "SETUP", "PLAY") and self._path(url) not in PATHS:
            return self._reply(cseq, "404 Not Found")
        if method == "DESCRIBE":
            host = self.request.getsockname()[0]
            return self._reply(
                cseq,
                headers={"Content-Type": "application/sdp", "Content-Base": url.rstrip("/") + "/"},
                body=camera.clip.sdp(host),
            )
        if method == "SETUP":
            transport = headers.get("transport", "")
            self.session = self.session or uuid.uuid4().hex[:12]
            if "TCP" in transport.upper():
                self.mode = ("tcp", 0)
                reply = "RTP/AVP/TCP;unicast;interleaved=0-1"
            else:
                ports = transport.split("client_port=", 1)[-1].split(";", 1)[0].split("-")
                try:
                    client = int(ports[0])
                except ValueError:
                    return self._reply(cseq, "461 Unsupported Transport")
                self.mode = ("udp", (self.client_address[0], client))
                own = server.rtp.getsockname()[1]
                reply = f"RTP/AVP;unicast;client_port={client}-{client + 1};server_port={own}-{own + 1};ssrc={SSRC:08X}"
            return self._reply(cseq, headers={"Transport": reply, "Session": f"{self.session};timeout=60"})
        if method == "PLAY":
            if not self.session or not hasattr(self, "mode"):
                return self._reply(cseq, "455 Method Not Valid in This State")
            kind, where = self.mode
            if kind == "tcp":
                camera.streamer.add(self.session, lambda p: self._send_tcp(where, p))
            else:
                camera.streamer.add(self.session, lambda p: server.rtp.sendto(p, where))
            info = f"url={url};seq={camera.streamer.seq};rtptime={int(camera.streamer.timestamp)}"
            return self._reply(cseq, headers={"Session": self.session, "Range": "npt=0.000-", "RTP-Info": info})
        if method == "TEARDOWN":
            camera.streamer.remove(self.session)
            self._reply(cseq, headers={"Session": self.session})
            self.session = ""
            return
        if method in ("GET_PARAMETER", "SET_PARAMETER", "PAUSE"):
            return self._reply(cseq, headers={"Session": self.session} if self.session else None)
        return self._reply(cseq, "501 Not Implemented")


def serve(camera, host, port=554) -> RtspServer:
    server = RtspServer(camera, host, port)
    threading.Thread(target=server.serve_forever, name="rtsp", daemon=True).start()
    return server
