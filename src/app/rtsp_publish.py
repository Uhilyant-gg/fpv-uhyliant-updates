"""Broadcast the station's video to a media server without touching the pixels.

Note: the station no longer pulls a second camera session for a broadcast (it would double the
video traffic on the drone link). It uses ``RtspPublisher`` for camera packets it already relays
(``rtp_broadcast.py``); ``RtspSource``/``BroadcastTransport`` remain for tests and tools.

The station already pulls the camera's RTSP stream. To broadcast, it opens a
second RTSP session to the camera, asks for the video track and republishes
those same RTP packets to a destination RTSP server that accepts publishing
(OPTIONS, ANNOUNCE, SETUP, RECORD). Nothing is decoded or re-encoded: H.264 and
H.265 pass through byte for byte, so the broadcast costs almost nothing on the
station and cannot make the picture worse.

The pieces:

* ``parse_sdp``/``publish_sdp`` - the two small parts of SDP needed to carry a
  camera's video track to a publishing server.
* ``RtspSource`` - the pull side (a camera's RTSP server).
* ``RtspPublisher`` - the push side (the destination media server).
* ``BroadcastTransport`` - both sides on one daemon thread, with counters and a
  state the UI can show.
* ``split_url`` - the one place an ``rtsp://`` URL is validated.

Deliberate limits:

* Video only, H.264/H.265 only: audio is not carried.
* RTP travels inside the RTSP TCP connection
  (``RTP/AVP/TCP;unicast;interleaved=0-1``). UDP transport, reconnection after a
  drop and RTSP Basic/Digest authentication are out of scope. A URL carrying
  ``user:password@`` is rejected rather than quietly used, because this module
  has no way to keep such a secret out of logs.
* No packet payload and no URL is logged. Counters live in ``snapshot()``; the
  sentence shown to the pilot is built in the UI layer from ``RtspError.code``.

Hardware validation is still required: the code follows RFC 2326/7826 closely
and is covered by tests against local fake camera and destination servers, but
it has not yet been run against a real camera and a real media server.
"""

from __future__ import annotations

import socket
import threading
import time
import urllib.parse

RTP_CLOCK = 90_000
VIDEO_CHANNEL = 0
DEFAULT_RTSP_PORT = 554
KEEPALIVE_S = 20.0
READ_WAIT_S = 1.0
CLOSE_WAIT_S = 0.5
MAX_HEADER_BYTES = 65_536
USER_AGENT = "FPV-Uhyliant broadcast"

STATES = ("idle", "connecting", "live", "stopped", "error")

ERROR_CODES = (
    "camera-unreachable",
    "camera-refused",
    "camera-timeout",
    "sdp-invalid",
    "destination-unreachable",
    "destination-refused",
    "destination-timeout",
    "unsupported-codec",
)

CODEC_RTPMAP = {"h264": "H264", "h265": "H265"}
CODEC_ALIASES = {"h264": "h264", "h265": "h265", "hevc": "h265"}


class RtspError(Exception):
    """An RTSP failure with one code from ``ERROR_CODES``.

    The code is the whole contract with the UI: it is stable, the same on both
    sides of the transport (``camera-*`` while pulling, ``destination-*`` while
    pushing) and never contains an address, a credential or a packet.
    """

    CODES = ERROR_CODES

    def __init__(self, code: str, detail: str = ""):
        if code not in ERROR_CODES:
            raise ValueError(f"unknown RtspError code: {code}")
        super().__init__(detail or code)
        self.code = code
        self.detail = detail


def split_url(url) -> tuple[str, int, str]:
    """``rtsp://host[:port]/path`` as ``(host, port, path)``.

    The port defaults to 554 and the path to ``/``. IPv6 literals must be in
    brackets (``rtsp://[fd00::1]:8554/live``) and come back without them, ready
    for ``socket``. A query string stays on the path.

    Invalid input raises a plain ``ValueError`` - not ``RtspError`` - so the
    caller can attach the code that fits its side: ``"url-scheme"`` for a
    non-RTSP URL, ``"url-invalid"`` for anything else. ``RtspPublisher`` maps
    both to ``destination-unreachable`` and ``BroadcastTransport`` maps the
    source URL to ``camera-unreachable``.
    """
    text = str(url or "").strip()
    if not text:
        raise ValueError("url-invalid")
    parts = urllib.parse.urlsplit(text)
    if parts.scheme.lower() != "rtsp":
        raise ValueError("url-scheme")
    host = parts.hostname
    if not host:
        raise ValueError("url-invalid")
    if parts.username or parts.password:
        raise ValueError("url-invalid")
    try:
        port = parts.port
    except ValueError:
        raise ValueError("url-invalid") from None
    port = DEFAULT_RTSP_PORT if port is None else port
    if not 1 <= port <= 65535:
        raise ValueError("url-invalid")
    if parts.fragment:
        raise ValueError("url-invalid")
    path = parts.path or "/"
    if parts.query:
        path += "?" + parts.query
    if not path.startswith("/"):
        path = "/" + path
    return host, port, path


def _url_host(host: str) -> str:
    """IPv6 literals need brackets inside a URL."""
    text = str(host).strip()
    return f"[{text}]" if ":" in text and not text.startswith("[") else text


def _join_url(base: str, control: str) -> str:
    """The URL of one media control, from the answer's Content-Base and ``a=control``."""
    control = str(control or "").strip()
    if control in ("", "*"):
        return base
    if control.lower().startswith("rtsp://"):
        return control
    if control.startswith("/"):
        scheme, _, rest = base.partition("://")
        if rest:
            return f"{scheme}://{rest.split('/', 1)[0]}{control}"
        return control
    prefix = base if base.endswith("/") else base.rsplit("/", 1)[0] + "/"
    return prefix + control


def _session_token(value: str) -> str:
    """The session id from ``Session: 12345678;timeout=60``."""
    return str(value or "").split(";", 1)[0].strip()


def _publish_track_url(base: str, control: str) -> str:
    """The SETUP URL of a publishing track: the server's base plus the track control."""
    control = str(control or "").strip()
    if control.lower().startswith("rtsp://"):
        return control
    if control.startswith("/"):
        scheme, _, rest = base.partition("://")
        return f"{scheme}://{rest.split('/', 1)[0]}{control}" if rest else control
    return base.rstrip("/") + "/" + control


def _parse_fmtp(text: str) -> dict:
    """``sprop-parameter-sets=Z0L...,aM4...; packetization-mode=1`` as a dict.

    Whitespace inside a value is removed: these parameters carry base64, numbers
    and identifiers only, and cameras disagree about spaces after ``;`` and
    after the comma. Keys keep the camera's spelling and order so ``publish_sdp``
    can send the line back as it arrived.
    """
    result = {}
    for item in str(text).split(";"):
        key, _, value = item.partition("=")
        key = key.strip()
        if not key:
            continue
        result[key] = "".join(value.split())
    return result


def parse_sdp(text) -> dict:
    """The video track of a DESCRIBE answer, or ``sdp-invalid``.

    Returns ``{"codec", "payloadType", "clockRate", "fmtp", "control", "sdp"}``
    where ``codec`` is ``h264`` or ``h265`` (``HEVC/90000`` counts as ``h265``),
    ``fmtp`` maps the camera's format parameters, ``control`` is the media-level
    ``a=control`` value (``""`` when the server names no track) and ``sdp`` is
    the answer as received.

    ``RtspError("sdp-invalid")`` means the camera answered with something this
    module cannot pass through: no video media section, no rtpmap for the
    payload types on the ``m=video`` line, a payload type that is not a number,
    or a video codec other than H.264/H.265. ``unsupported-codec`` is reserved
    for a codec the caller asks for explicitly (``publish_sdp``): an answer the
    camera gives us is either usable or invalid, there is no third state.
    """
    if isinstance(text, (bytes, bytearray)):
        original = bytes(text).decode("utf-8", "replace")
    else:
        original = str(text or "")
    lines = [line.strip() for line in original.replace("\r\n", "\n").replace("\r", "\n").split("\n")]

    start = None
    for index, line in enumerate(lines):
        if line.lower().startswith("m=video"):
            start = index
            break
    if start is None:
        raise RtspError("sdp-invalid", "no video section")

    payloads = []
    for token in lines[start].split()[3:]:
        if not token.isdigit():
            raise RtspError("sdp-invalid", "non-numeric payload type")
        payloads.append(int(token))
    if not payloads:
        raise RtspError("sdp-invalid", "no payload type")

    attributes = []
    for line in lines[start + 1 :]:
        if line.lower().startswith("m="):
            break
        if line[:2].lower() == "a=":
            attributes.append(line[2:].strip())

    rtpmap = {}
    for attribute in attributes:
        if not attribute.lower().startswith("rtpmap:"):
            continue
        number, _, spec = attribute.split(":", 1)[1].strip().partition(" ")
        if not number.strip().isdigit():
            continue
        parts = spec.strip().split("/")
        name = parts[0].strip().lower()
        clock = int(parts[1]) if len(parts) > 1 and parts[1].strip().isdigit() else RTP_CLOCK
        if name:
            rtpmap[int(number)] = (name, clock)

    chosen = None
    for payload in payloads:
        entry = rtpmap.get(payload)
        codec = CODEC_ALIASES.get(entry[0]) if entry is not None else None
        if codec is not None:
            chosen = (codec, payload, entry[1])
            break
    if chosen is None:
        raise RtspError("sdp-invalid", "no supported video rtpmap")
    codec, payload, clock = chosen

    fmtp = {}
    control = ""
    for attribute in attributes:
        lower = attribute.lower()
        if lower.startswith("fmtp:"):
            number, _, params = attribute.split(":", 1)[1].strip().partition(" ")
            if not number.strip().isdigit() and ";" in number:
                # A camera that writes "a=fmtp:96;sprop-..." without the space.
                head, _, extra = number.partition(";")
                params = extra + (";" + params if params else "")
                number = head
            if number.strip().isdigit() and int(number) == payload and params.strip():
                fmtp = _parse_fmtp(params)
        elif lower.startswith("control:"):
            control = attribute.split(":", 1)[1].strip()

    return {
        "codec": codec,
        "payloadType": payload,
        "clockRate": clock,
        "fmtp": fmtp,
        "control": control,
        "sdp": original,
    }


def publish_sdp(info) -> str:
    """The SDP an ANNOUNCE carries: the same track, marked ``sendonly``."""
    info = info or {}
    codec = str(info.get("codec") or "").strip().lower()
    if codec not in CODEC_RTPMAP:
        raise RtspError("unsupported-codec", "only H.264 and H.265 are passed through")
    try:
        payload = int(info.get("payloadType"))
    except (TypeError, ValueError):
        raise RtspError("sdp-invalid", "payload type") from None
    if not 0 <= payload <= 127:
        raise RtspError("sdp-invalid", "payload type")
    try:
        clock = int(info.get("clockRate") or RTP_CLOCK)
    except (TypeError, ValueError):
        clock = RTP_CLOCK
    lines = [
        "v=0",
        "o=- 0 0 IN IP4 0.0.0.0",
        "s=FPV Uhyliant",
        "c=IN IP4 0.0.0.0",
        "t=0 0",
        f"m=video 0 RTP/AVP {payload}",
        f"a=rtpmap:{payload} {CODEC_RTPMAP[codec]}/{clock}",
    ]
    fmtp = info.get("fmtp") or {}
    if isinstance(fmtp, dict) and fmtp:
        lines.append(f"a=fmtp:{payload} " + ";".join(f"{key}={value}" for key, value in fmtp.items()))
    elif isinstance(fmtp, str) and fmtp.strip():
        lines.append(f"a=fmtp:{payload} {fmtp.strip()}")
    lines.append("a=sendonly")
    lines.append("a=control:" + str(info.get("control") or "streamid=0"))
    return "\r\n".join(lines) + "\r\n"


class _Response:
    """One RTSP answer: status, headers (lower-case names) and body."""

    def __init__(self, status: int, reason: str, headers: dict, body: bytes):
        self.status = status
        self.reason = reason
        self.headers = headers
        self.body = body

    def header(self, name: str, default: str = "") -> str:
        return self.headers.get(name.lower(), default)

    def text(self) -> str:
        return self.body.decode("utf-8", "replace")


class _Link:
    """One RTSP connection: requests out, answers and interleaved frames in.

    The socket is buffered here because responses and RTP frames share it: a
    read must never leave half a frame for the other reader.
    """

    def __init__(self, host: str, port: int, timeout: float, role: str):
        self.host = str(host)
        self.port = int(port)
        self.timeout = float(timeout)
        self.role = role
        self.sock: socket.socket | None = None
        self.eof = False
        self._buf = b""
        self._cseq = 0

    def error(self, kind: str, detail: str = "") -> RtspError:
        return RtspError(f"{self.role}-{kind}", detail)

    def connect(self):
        self.close()
        try:
            self.sock = socket.create_connection((self.host, self.port), timeout=self.timeout)
        except OSError:
            # A connection that never opens is "unreachable" whatever the OS says:
            # a refused port (camera off), a dropped SYN (a firewall), a name that
            # does not resolve, or the connect timeout Windows reports for a closed
            # loopback port. "-timeout" is kept for a server that did accept the
            # connection and then did not answer.
            raise self.error("unreachable", "connect failed") from None
        try:
            self.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        except OSError:
            pass
        self.eof = False
        self._buf = b""

    def close(self):
        sock, self.sock = self.sock, None
        if sock is None:
            return
        try:
            sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        try:
            sock.close()
        except OSError:
            pass

    def send(self, data: bytes):
        if self.sock is None:
            raise self.error("unreachable", "not connected")
        try:
            self.sock.settimeout(self.timeout)
            self.sock.sendall(data)
        except OSError:
            raise self.error("unreachable", "send failed") from None

    def request(self, method: str, url: str, headers=None, body=None, wait=None) -> _Response:
        """Send one request and return its answer (interleaved frames skipped)."""
        self._cseq += 1
        lines = [f"{method} {url} RTSP/1.0", f"CSeq: {self._cseq}", f"User-Agent: {USER_AGENT}"]
        for name, value in (headers or {}).items():
            if value is not None:
                lines.append(f"{name}: {value}")
        payload = b""
        if body is not None:
            payload = body.encode("utf-8") if isinstance(body, str) else bytes(body)
            lines.append(f"Content-Length: {len(payload)}")
        self.send(("\r\n".join(lines) + "\r\n\r\n").encode("utf-8") + payload)
        deadline = time.monotonic() + (self.timeout if wait is None else float(wait))
        while True:
            item = self._next_item(deadline)
            if item is None:
                raise self.error("unreachable" if self.eof else "timeout", f"{method} answer")
            if item[0] == "message":
                return item[1]

    def check(self, response: _Response, what: str):
        """A non-2xx answer means the server refused this step."""
        if not 200 <= response.status < 300:
            raise self.error("refused", f"{what} answered {response.status}")

    def next_frame(self, deadline: float):
        """One interleaved frame as ``(channel, payload)``, skipping RTSP messages."""
        while True:
            item = self._next_item(deadline)
            if item is None:
                return None
            if item[0] == "frame":
                return item[1], item[2]

    def _fill(self, deadline: float) -> bool:
        if self.sock is None:
            return False
        wait = deadline - time.monotonic()
        if wait <= 0:
            return False
        try:
            self.sock.settimeout(max(0.001, wait))
            chunk = self.sock.recv(65_536)
        except TimeoutError:
            return False
        except OSError:
            raise self.error("unreachable", "read failed") from None
        if not chunk:
            self.eof = True
            return False
        self._buf += chunk
        return True

    def _next_item(self, deadline: float):
        while True:
            while self._buf[:2] == b"\r\n":
                self._buf = self._buf[2:]
            if not self._buf:
                if not self._fill(deadline):
                    return None
                continue
            if self._buf[0:1] == b"$":
                frame = self._read_frame(deadline)
                if frame is None:
                    return None
                return ("frame", frame[0], frame[1])
            message = self._read_message(deadline)
            if message is None:
                return None
            return ("message", message)

    def _read_frame(self, deadline: float):
        """One whole ``$<channel><length><payload>`` frame, or None.

        The frame is taken from the buffer only when all of it is there, so a
        short wait can never leave the buffer halfway inside a frame.
        """
        while len(self._buf) < 4:
            if not self._fill(deadline):
                return None
        length = int.from_bytes(self._buf[2:4], "big")
        while len(self._buf) < 4 + length:
            if not self._fill(deadline):
                return None
        channel = self._buf[1]
        payload = bytes(self._buf[4 : 4 + length])
        self._buf = self._buf[4 + length :]
        return channel, payload

    def _read_message(self, deadline: float):
        while True:
            end = self._buf.find(b"\r\n\r\n")
            if end >= 0:
                head = bytes(self._buf[:end])
                length = 0
                for line in head.split(b"\r\n")[1:]:
                    name, _, value = line.partition(b":")
                    if name.strip().lower() == b"content-length":
                        try:
                            length = max(0, int(value.strip() or b"0"))
                        except ValueError:
                            length = 0
                total = end + 4 + length
                while len(self._buf) < total:
                    if not self._fill(deadline):
                        return None
                body = bytes(self._buf[end + 4 : total])
                self._buf = self._buf[total:]
                return self._parse(head, body)
            if len(self._buf) > MAX_HEADER_BYTES:
                raise self.error("refused", "answer too long")
            if not self._fill(deadline):
                return None

    def _parse(self, head: bytes, body: bytes) -> _Response:
        lines = head.decode("utf-8", "replace").split("\r\n")
        parts = lines[0].split(" ", 2)
        if len(parts) < 2 or not parts[0].startswith("RTSP/"):
            raise self.error("refused", "not an RTSP answer")
        try:
            status = int(parts[1])
        except ValueError:
            raise self.error("refused", "not an RTSP answer") from None
        headers = {}
        for line in lines[1:]:
            name, _, value = line.partition(":")
            if name.strip():
                headers[name.strip().lower()] = value.strip()
        return _Response(status, parts[2].strip() if len(parts) > 2 else "", headers, body)


class RtspSource:
    """The pull side: one RTP video track from a camera.

    ``open()`` runs OPTIONS, DESCRIBE, SETUP and PLAY and returns the parsed SDP.
    ``read_packet()`` hands over the camera's RTP packets exactly as they arrive
    inside the RTSP connection; ``close()`` sends TEARDOWN and drops the socket.

    Failures carry ``camera-*`` codes: a connection that never opens is
    ``camera-unreachable`` (a closed port on this PC is exactly this case), a
    stall is ``camera-timeout``, and any non-2xx answer is ``camera-refused``.
    ``read_packet`` returns None on a quiet moment and on a closed connection;
    ``eof`` says which, so a transport can tell "no packet yet" from "gone".
    """

    def __init__(self, host, port=554, path="/", timeout=5.0, transport="tcp"):
        if str(transport).lower() != "tcp":
            raise ValueError("only interleaved RTP over the RTSP TCP connection is implemented")
        self.host = str(host).strip()
        self.port = int(port)
        self.path = str(path or "").strip()
        if not self.path.startswith("/"):
            self.path = "/" + self.path
        self.timeout = float(timeout)
        self.url = f"rtsp://{_url_host(self.host)}:{self.port}{self.path}"
        self.session = ""
        self.info: dict = {}
        self._link = _Link(self.host, self.port, self.timeout, "camera")
        self._base = self.url
        self._setup_url = self.url

    @property
    def eof(self) -> bool:
        """True once the camera closed the connection (a quiet moment is not this)."""
        return self._link.eof

    def open(self) -> dict:
        self.close()
        self._link.connect()
        self._link.check(self._link.request("OPTIONS", self.url), "OPTIONS")
        response = self._link.request("DESCRIBE", self.url, {"Accept": "application/sdp"})
        self._link.check(response, "DESCRIBE")
        info = parse_sdp(response.text())
        self._base = response.header("content-base") or response.header("location") or self.url
        self._setup_url = _join_url(self._base, info.get("control") or "")
        setup = self._link.request("SETUP", self._setup_url, {"Transport": "RTP/AVP/TCP;unicast;interleaved=0-1"})
        self._link.check(setup, "SETUP")
        session = _session_token(setup.header("session"))
        if not session:
            raise self._link.error("refused", "SETUP without a session")
        self.session = session
        self._link.check(self._link.request("PLAY", self._base, {"Session": session}), "PLAY")
        self.info = info
        return info

    def read_packet(self, timeout=None) -> bytes | None:
        """One interleaved RTP packet of the video track, or None.

        ``timeout=None`` uses the connection timeout. RTCP frames (channel 1)
        are skipped; a camera that puts an RTSP message on the video socket does
        not disturb the packets.
        """
        if self._link.sock is None:
            return None
        wait = self.timeout if timeout is None else float(timeout)
        deadline = time.monotonic() + max(0.0, wait)
        while True:
            frame = self._link.next_frame(deadline)
            if frame is None:
                return None
            if frame[0] == VIDEO_CHANNEL and frame[1]:
                return frame[1]

    def close(self):
        """TEARDOWN when there is a session, then close the socket. Never raises."""
        if self.session and self._link.sock is not None:
            try:
                self._link.request("TEARDOWN", self._base, {"Session": self.session}, wait=CLOSE_WAIT_S)
            except (RtspError, OSError):
                pass
        self.session = ""
        self._link.close()
        self._link.eof = False


class RtspPublisher:
    """The push side: the same RTP packets, recorded by a destination server.

    ``open()`` runs OPTIONS, ANNOUNCE (our SDP), SETUP on the server's
    Content-Base/Location and RECORD. ``send()`` writes one interleaved frame per
    packet, ``keepalive()`` refreshes the session with GET_PARAMETER and
    ``close()`` sends TEARDOWN. Failures carry ``destination-*`` codes, mapped
    like the camera side: unreachable, timeout, refused (including a malformed
    destination URL, which this module cannot use at all).
    """

    def __init__(self, url, info, timeout=5.0):
        try:
            host, port, _ = split_url(url)
        except ValueError as error:
            raise RtspError("destination-unreachable", f"destination URL: {error}") from None
        self.url = str(url).strip()
        self.info = dict(info or {})
        self.timeout = float(timeout)
        self.session = ""
        self.publish_url = self.url
        self.sent_packets = 0
        self.sent_bytes = 0
        self._link = _Link(host, port, self.timeout, "destination")

    def open(self) -> bool:
        sdp = publish_sdp(self.info).encode("utf-8")
        self._link.connect()
        self._link.check(self._link.request("OPTIONS", self.url), "OPTIONS")
        announce = self._link.request("ANNOUNCE", self.url, {"Content-Type": "application/sdp"}, body=sdp)
        self._link.check(announce, "ANNOUNCE")
        base = announce.header("content-base") or announce.header("location") or self.url
        session = _session_token(announce.header("session"))
        setup_url = _publish_track_url(base, str(self.info.get("control") or "streamid=0"))
        setup_headers = {"Transport": "RTP/AVP/TCP;unicast;interleaved=0-1;mode=record"}
        if session:
            setup_headers["Session"] = session
        setup = self._link.request("SETUP", setup_url, setup_headers)
        self._link.check(setup, "SETUP")
        session = _session_token(setup.header("session")) or session
        if not session:
            raise self._link.error("refused", "SETUP without a session")
        self.session = session
        self.publish_url = base
        record = self._link.request("RECORD", base, {"Session": session, "Range": "npt=0.000-"})
        self._link.check(record, "RECORD")
        return True

    def send(self, packet: bytes):
        """One RTP packet as ``$<0x00><length big endian><rtp>``."""
        packet = bytes(packet)
        if len(packet) > 0xFFFF:
            raise RtspError("destination-refused", "packet does not fit interleaved framing")
        self._link.send(b"$" + bytes([VIDEO_CHANNEL]) + len(packet).to_bytes(2, "big") + packet)
        self.sent_packets += 1
        self.sent_bytes += len(packet)

    def keepalive(self):
        if not self.session:
            raise self._link.error("refused", "no session")
        response = self._link.request("GET_PARAMETER", self.publish_url, {"Session": self.session})
        self._link.check(response, "GET_PARAMETER")

    def close(self):
        """TEARDOWN when there is a session, then close the socket. Never raises."""
        if self.session and self._link.sock is not None:
            try:
                self._link.request("TEARDOWN", self.publish_url, {"Session": self.session}, wait=CLOSE_WAIT_S)
            except (RtspError, OSError):
                pass
        self.session = ""
        self._link.close()


class BroadcastTransport:
    """A camera's video republished to a destination server, on one daemon thread.

    States are exactly ``idle``, ``connecting``, ``live``, ``stopped`` and
    ``error``. ``start()`` opens both sides (the destination's RECORD answer is
    what makes the station ``live``) and then starts the reader thread, which
    forwards one packet at a time and refreshes the destination session every
    ``KEEPALIVE_S`` seconds. ``stop()`` returns the state to ``stopped`` after
    TEARDOWN to both servers, and completes in about a second because every read
    waits at most ``READ_WAIT_S``.

    Transport problems become state ``error`` plus a ``reasonCode`` from
    ``ERROR_CODES``; the pilot's sentence is the UI layer's business. A camera
    or server that goes silent without closing is noticed at the next keepalive
    (at most 20 s), because a quiet camera is not by itself a failure.
    """

    def __init__(self, source_url, destination_url, timeout=5.0, clock=time.monotonic, on_state=None):
        self.source_url = str(source_url or "").strip()
        self.destination_url = str(destination_url or "").strip()
        self.timeout = float(timeout)
        self._clock = clock
        self._on_state = on_state
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread = None
        self._source = None
        self._publisher = None
        self._state = "idle"
        self._reason = ""
        self._packets = 0
        self._bytes = 0
        self._live_at = None
        self._ended_at = None
        self._started_at = None

    @property
    def state(self) -> str:
        return self._state

    def start(self) -> bool:
        with self._lock:
            if self._thread is not None and self._state in ("connecting", "live"):
                return True
            self._stop.clear()
            self._reason = ""
            self._packets = 0
            self._bytes = 0
            self._live_at = None
            self._ended_at = None
            self._started_at = None
        self._set_state("connecting")
        if self._stop.is_set():
            # The UI answered the "connecting" callback with stop() straight away.
            return False
        source = None
        publisher = None
        try:
            host, port, path = split_url(self.source_url)
            source = RtspSource(host, port, path, timeout=self.timeout)
            info = source.open()
            publisher = RtspPublisher(self.destination_url, info, timeout=self.timeout)
            publisher.open()
        except RtspError as error:
            _quiet_close(source, publisher)
            self._fail(error.code)
            return False
        except (OSError, ValueError):
            _quiet_close(source, publisher)
            self._fail("camera-unreachable")
            return False
        self._source = source
        self._publisher = publisher
        self._live_at = self._clock()
        self._started_at = time.time()
        self._set_state("live")
        if self._stop.is_set():
            # stop() arrived while both sides were still opening.
            _quiet_close(*self._take_transports())
            self._set_state("stopped")
            return False
        thread = threading.Thread(target=self._run, name="rtsp-broadcast", daemon=True)
        self._thread = thread
        thread.start()
        return True

    def stop(self, message: str = ""):
        """Stop forwarding and TEARDOWN both sides.

        ``message`` is accepted for symmetry with the runtime's ``stop(message)``
        and is not used here: this module never writes text for the pilot.
        """
        self._stop.set()
        thread, self._thread = self._thread, None
        if thread is not None and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=READ_WAIT_S + 1.0)
        source, publisher = self._take_transports()
        _quiet_close(source, publisher)
        with self._lock:
            self._ended_at = self._clock()
        self._set_state("stopped")

    def snapshot(self) -> dict:
        """Counters and state for the UI; safe to call from any thread.

        ``packets``/``bytes`` count forwarded RTP packets and their payload bytes
        (the interleaved framing is not included). ``bitrateKbps`` is the average
        over ``liveSeconds``. ``startedAt`` is the wall-clock time the broadcast
        went live, and ``reasonCode`` is the last failure code (empty when there
        was none; cleared by the next ``start()``).
        """
        with self._lock:
            state = self._state
            reason = self._reason
            packets = self._packets
            total = self._bytes
            live_at = self._live_at
            ended_at = self._ended_at
            started_at = self._started_at
        if live_at is None:
            live = 0.0
        else:
            live = max(0.0, (ended_at if ended_at is not None else self._clock()) - live_at)
        return {
            "state": state,
            "reasonCode": reason,
            "packets": packets,
            "bytes": total,
            "bitrateKbps": round(total * 8 / 1000 / live) if live > 0 else 0,
            "startedAt": started_at,
            "liveSeconds": round(live, 1),
        }

    def _run(self):
        source = self._source
        publisher = self._publisher
        next_keepalive = self._clock() + KEEPALIVE_S
        while not self._stop.is_set():
            try:
                packet = source.read_packet(timeout=READ_WAIT_S)
            except RtspError as error:
                self._fail(error.code)
                return
            except OSError:
                self._fail("camera-unreachable")
                return
            if self._stop.is_set():
                return
            if packet is None:
                if source.eof:
                    self._fail("camera-unreachable")
                    return
            else:
                try:
                    publisher.send(packet)
                except RtspError as error:
                    self._fail(error.code)
                    return
                except OSError:
                    self._fail("destination-unreachable")
                    return
                with self._lock:
                    self._packets += 1
                    self._bytes += len(packet)
            if self._clock() >= next_keepalive:
                try:
                    publisher.keepalive()
                except RtspError as error:
                    self._fail(error.code)
                    return
                except OSError:
                    self._fail("destination-unreachable")
                    return
                next_keepalive = self._clock() + KEEPALIVE_S

    def _take_transports(self):
        with self._lock:
            source, publisher = self._source, self._publisher
            self._source = None
            self._publisher = None
        return source, publisher

    def _fail(self, code: str):
        with self._lock:
            self._reason = code
            self._ended_at = self._clock()
        _quiet_close(*self._take_transports())
        self._set_state("error")

    def _set_state(self, state: str):
        with self._lock:
            if self._state == state:
                return
            self._state = state
        callback = self._on_state
        if callback is None:
            return
        try:
            callback(state)
        except Exception:  # a UI callback must never break the broadcast
            pass


def _quiet_close(*clients):
    for client in clients:
        if client is None:
            continue
        try:
            client.close()
        except (RtspError, OSError, ValueError):
            pass
