"""The station's own RTSP client for pulled video over UDP (owner, 2026-12-05: spares in every way of
connecting).

FFmpeg used to open the camera's RTSP itself, so the RTP packets went straight into the decoder and the
camera's spare packets (video_fec) could not be used. Now, for UDP, the station asks the camera itself
(DESCRIBE, SETUP with its own pair of ports, PLAY), receives the RTP on its own socket and hands it to the
player through an RtpRelay on this PC (rebuilt from the spares, in order), exactly like pushed video. TCP, the
spare way, stays FFmpeg's own. Anything unexpected here → the old way (FFmpeg over UDP) takes over.

The session is kept alive (GET_PARAMETER, then OPTIONS) and the way through routers is kept open (a small
packet to the camera's RTP and RTCP ports every PUNCH_S); closing sends TEARDOWN. Never logs a password.
"""

from __future__ import annotations

import base64
import hashlib
import re
import socket
import struct
import threading
import time
from urllib.parse import unquote, urlsplit

KEEPALIVE_S = 20.0
PUNCH_S = 10.0
CODECS = {"H265": "h265", "HEVC": "h265", "H264": "h264"}


class RtspError(Exception):
    pass


def parse_sdp(text: str, base: str) -> dict:
    """The first video of an SDP: {payload, codec, encoding, fmtp, control (absolute)}."""
    video = None
    out = {}
    session_control = ""
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith("m="):
            if video is not None:
                break
            parts = line[2:].split()
            if parts and parts[0] == "video" and len(parts) >= 4:
                video = True
                out["payload"] = int(parts[3])
            continue
        if video is None:
            if line.startswith("a=control:"):
                session_control = line[len("a=control:") :].strip()
            continue
        if line.startswith("a=rtpmap:"):
            pt, _, rest = line[len("a=rtpmap:") :].partition(" ")
            if pt.strip() == str(out.get("payload")):
                name = rest.split("/")[0].upper()
                out["encoding"] = name
                out["codec"] = CODECS.get(name, "h265")
        elif line.startswith("a=fmtp:"):
            out["fmtp"] = line[len("a=fmtp:") :].partition(" ")[2].strip()
        elif line.startswith("a=control:"):
            out["control"] = line[len("a=control:") :].strip()
    if video is None or "payload" not in out:
        raise RtspError("no video in the camera's description")
    control = out.get("control") or session_control or ""
    if not control or control == "*":
        out["control"] = base
    elif "://" in control:
        out["control"] = control
    else:
        out["control"] = base.rstrip("/") + "/" + control.lstrip("/")
    out.setdefault("codec", "h265")
    out.setdefault("encoding", "H265" if out["codec"] == "h265" else "H264")
    return out


def loopback_sdp(port: int, media: dict) -> str:
    """What the player opens: the camera's video coming from this PC's relay."""
    pt = int(media["payload"])
    lines = [
        "v=0",
        "o=- 0 0 IN IP4 127.0.0.1",
        "s=FPV Uhyliant",
        "c=IN IP4 127.0.0.1",
        "t=0 0",
        f"m=video {int(port)} RTP/AVP {pt}",
        f"a=rtpmap:{pt} {media.get('encoding', 'H265')}/90000",
    ]
    fmtp = str(media.get("fmtp") or "")
    if fmtp and re.fullmatch(r"[A-Za-z0-9=;:,+/._ -]*", fmtp):
        lines.append(f"a=fmtp:{pt} {fmtp}")
    return "\r\n".join(lines) + "\r\n"


def parse_transport(value: str) -> dict:
    out = {}
    for part in value.split(";"):
        key, _, val = part.strip().partition("=")
        if key in ("server_port", "client_port") and val:
            a, _, b = val.partition("-")
            try:
                out[key] = (int(a), int(b or int(a) + 1))
            except ValueError:
                pass
    return out


def bind_pair(local: tuple):
    """Two UDP sockets on an even port and the next one (RTP, RTCP), on the station's address that talks to the
    camera (``local`` = the RTSP connection's own end, as getsockname gives it): only that network card
    receives them, not every one."""
    family = socket.AF_INET6 if len(local) == 4 else socket.AF_INET

    def at(port):
        return (local[0], port, local[2], local[3]) if family == socket.AF_INET6 else (local[0], port)

    for _ in range(30):
        probe = socket.socket(family, socket.SOCK_DGRAM)
        try:
            probe.bind(at(0))
            port = probe.getsockname()[1] & ~1
        finally:
            probe.close()
        if port < 1024:
            continue
        rtp = socket.socket(family, socket.SOCK_DGRAM)
        rtcp = socket.socket(family, socket.SOCK_DGRAM)
        try:
            for s in (rtp, rtcp):
                if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                    # Windows would let us share a port another program holds on one address (its packets
                    # would then go there, not here): only a port nobody uses.
                    s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            try:
                rtp.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4 * 1024 * 1024)
            except OSError:
                pass
            rtp.bind(at(port))
            rtcp.bind(at(port + 1))
            return rtp, rtcp, port
        except OSError:
            rtp.close()
            rtcp.close()
    raise RtspError("no free pair of UDP ports")


class Session:
    """One RTSP session with the camera; RTP arrives on ``sock`` (port ``port``)."""

    def __init__(self, url: str, timeout: float = 4.0, connect=None):
        parts = urlsplit(url)
        if parts.scheme.lower() != "rtsp" or not parts.hostname:
            raise RtspError("not an rtsp:// address")
        self.host = parts.hostname
        self.rtsp_port = parts.port or 554
        self.user = unquote(parts.username or "")
        self.password = unquote(parts.password or "")
        netloc = f"[{self.host}]" if ":" in self.host else self.host
        if parts.port:
            netloc += f":{parts.port}"
        self.url = f"rtsp://{netloc}{parts.path or '/'}" + (f"?{parts.query}" if parts.query else "")
        self.timeout = timeout
        self._connect = connect or (lambda: socket.create_connection((self.host, self.rtsp_port), timeout=timeout))
        self._cseq = 0
        self._auth = None  # ("basic", None) or ("digest", {realm, nonce, ...})
        self._session = ""
        self._tcp = None
        self._buffer = b""
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread = None
        self.sock = self.rtcp = None
        self.port = 0
        self.media: dict = {}
        self.server_ports = None
        self.session_timeout = 60.0
        self._handed = False

    # --- the RTSP conversation ----------------------------------------------------------------------------
    def _authorization(self, method: str, uri: str) -> str:
        if not self._auth or not self.user:
            return ""
        kind, params = self._auth
        if kind == "basic":
            token = base64.b64encode(f"{self.user}:{self.password}".encode()).decode()
            return f"Authorization: Basic {token}\r\n"
        realm, nonce = params.get("realm", ""), params.get("nonce", "")
        ha1 = hashlib.md5(f"{self.user}:{realm}:{self.password}".encode()).hexdigest()
        ha2 = hashlib.md5(f"{method}:{uri}".encode()).hexdigest()
        response = hashlib.md5(f"{ha1}:{nonce}:{ha2}".encode()).hexdigest()
        return (
            f'Authorization: Digest username="{self.user}", realm="{realm}", nonce="{nonce}", '
            f'uri="{uri}", response="{response}"\r\n'
        )

    def _read_reply(self):
        tcp = self._tcp
        while b"\r\n\r\n" not in self._buffer:
            chunk = tcp.recv(4096)
            if not chunk:
                raise RtspError("the camera closed the connection")
            self._buffer += chunk
            if len(self._buffer) > 65536:
                raise RtspError("too long an answer")
        head, _, rest = self._buffer.partition(b"\r\n\r\n")
        lines = head.decode("utf-8", "replace").split("\r\n")
        match = re.match(r"RTSP/1\.0 (\d{3})", lines[0])
        if not match:
            raise RtspError("not an RTSP answer")
        headers = {}
        for line in lines[1:]:
            key, _, value = line.partition(":")
            headers[key.strip().lower()] = value.strip()
        length = int(headers.get("content-length") or 0)
        while len(rest) < length:
            chunk = tcp.recv(4096)
            if not chunk:
                raise RtspError("the camera closed the connection")
            rest += chunk
        self._buffer = rest[length:]
        return int(match.group(1)), headers, rest[:length].decode("utf-8", "replace")

    def request(self, method: str, uri: str, extra: str = ""):
        with self._lock:
            for attempt in (0, 1):
                self._cseq += 1
                text = f"{method} {uri} RTSP/1.0\r\nCSeq: {self._cseq}\r\nUser-Agent: FPV-Uhyliant\r\n"
                if self._session:
                    text += f"Session: {self._session}\r\n"
                text += self._authorization(method, uri) + extra + "\r\n"
                self._tcp.sendall(text.encode())
                status, headers, body = self._read_reply()
                if status == 401 and attempt == 0 and self.user:
                    self._auth = self._challenge(headers.get("www-authenticate", ""))
                    if self._auth:
                        continue
                return status, headers, body
        return status, headers, body

    @staticmethod
    def _challenge(value: str):
        if value.lower().startswith("digest"):
            params = dict(re.findall(r'(\w+)="?([^",]*)"?', value[6:]))
            return ("digest", params)
        if value.lower().startswith("basic"):
            return ("basic", None)
        return None

    def open(self, play=True):
        """DESCRIBE and SETUP; PLAY too unless ``play`` is off (then play() once the player listens, so the
        camera's first packets are not lost)."""
        try:
            self._tcp = self._connect()
            self._tcp.settimeout(self.timeout)
            status, headers, body = self.request("DESCRIBE", self.url, "Accept: application/sdp\r\n")
            if status != 200:
                raise RtspError(f"DESCRIBE {status}")
            base = headers.get("content-base") or headers.get("content-location") or self.url
            self.media = parse_sdp(body, base)
            self.sock, self.rtcp, self.port = bind_pair(self._tcp.getsockname())
            status, headers, _ = self.request(
                "SETUP",
                self.media["control"],
                f"Transport: RTP/AVP;unicast;client_port={self.port}-{self.port + 1}\r\n",
            )
            if status != 200 or "session" not in headers:
                raise RtspError(f"SETUP {status}")
            session, _, params = headers["session"].partition(";")
            self._session = session.strip()
            match = re.search(r"timeout=(\d+)", params)
            if match:
                self.session_timeout = max(10.0, float(match.group(1)))
            self.server_ports = parse_transport(headers.get("transport", "")).get("server_port")
            self.punch()
            if play:
                self._play()
        except (OSError, ValueError) as error:
            self.close()
            raise RtspError(str(error) or error.__class__.__name__) from error
        except RtspError:
            self.close()
            raise
        self._thread = threading.Thread(target=self._keep_alive, name="rtsp-keepalive", daemon=True)
        self._thread.start()
        return self

    def _play(self):
        status, _, _ = self.request("PLAY", self.url, "Range: npt=0.000-\r\n")
        if status != 200:
            raise RtspError(f"PLAY {status}")

    def play(self) -> bool:
        """PLAY after open(play=False); False when the camera refused (the player then gets nothing)."""
        try:
            self._play()
            return True
        except (OSError, RtspError):
            return False

    def punch(self):
        """A small packet from our RTP and RTCP ports to the camera's: routers and firewalls let its video in."""
        if not self.server_ports or self.sock is None:
            return
        pt = int(self.media.get("payload") or 96) & 0x7F
        rtp = struct.pack("!BBHII", 0x80, pt, 0, 0, 0)
        rr = struct.pack("!BBHI", 0x80, 201, 1, 0)  # an empty RTCP receiver report
        try:
            self.sock.sendto(rtp, (self.host, self.server_ports[0]))
            self.rtcp.sendto(rr, (self.host, self.server_ports[1]))
        except OSError:
            pass

    def _keep_alive(self):
        method = "GET_PARAMETER"
        every = min(KEEPALIVE_S, self.session_timeout / 2)
        next_alive = time.monotonic() + every
        while not self._stop.wait(PUNCH_S if PUNCH_S < every else every):
            self.punch()
            if time.monotonic() < next_alive:
                continue
            next_alive = time.monotonic() + every
            try:
                status, _, _ = self.request(method, self.url)
                if status in (405, 501, 551) and method == "GET_PARAMETER":
                    method = "OPTIONS"
            except (OSError, RtspError):
                return  # the camera is gone: the player sees no packets and the station's recovery acts

    def close(self):
        self._stop.set()
        tcp, self._tcp = self._tcp, None
        if tcp is not None:
            if self._session:
                try:
                    tcp.settimeout(0.5)
                    self._tcp = tcp
                    self.request("TEARDOWN", self.url)
                except (OSError, RtspError):
                    pass
                self._tcp = None
            try:
                tcp.close()
            except OSError:
                pass
        if self.rtcp is not None:
            try:
                self.rtcp.close()
            except OSError:
                pass
            self.rtcp = None
        # self.sock belongs to the relay once it started; closed here only if never handed over
        if self.sock is not None and not self._handed:
            try:
                self.sock.close()
            except OSError:
                pass
            self.sock = None

    def hand_over(self):
        """The RTP socket now belongs to the relay (which closes it)."""
        self._handed = True
        return self.sock


def is_rtsp(target: str) -> bool:
    return str(target).lower().startswith("rtsp://")
