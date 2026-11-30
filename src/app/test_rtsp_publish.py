"""Local tests for the RTSP broadcast transport.

Two tiny fake RTSP servers on 127.0.0.1: a camera (OPTIONS/DESCRIBE/SETUP/PLAY
plus interleaved RTP packets) and a publishing destination (OPTIONS/ANNOUNCE/
SETUP/RECORD/GET_PARAMETER/TEARDOWN, collecting interleaved frames). Everything
is plain sockets on the loopback interface - no external network and no Qt.
"""

import contextlib
import socket
import socketserver
import struct
import threading
import time

import pytest

from rtsp_publish import (
    BroadcastTransport,
    RtspError,
    RtspPublisher,
    RtspSource,
    parse_sdp,
    publish_sdp,
    split_url,
)

CAMERA_SESSION = "12345678"
DEST_SESSION = "87654321"

H264_SDP = (
    "v=0\r\n"
    "o=- 0 0 IN IP4 127.0.0.1\r\n"
    "s=FPV camera\r\n"
    "c=IN IP4 127.0.0.1\r\n"
    "t=0 0\r\n"
    "m=video 0 RTP/AVP 96\r\n"
    "a=rtpmap:96 H264/90000\r\n"
    "a=fmtp:96 sprop-parameter-sets=Z0LgHtoCgPaBAAA=,aM48gA==;packetization-mode=1\r\n"
    "a=control:trackID=0\r\n"
)

# The same track as some cameras write it: spaces after the comma and the semicolon.
SPACED_H264_SDP = (
    "v=0\r\n"
    "o=- 0 0 IN IP4 127.0.0.1\r\n"
    "s=FPV camera\r\n"
    "t=0 0\r\n"
    "m=video 0 RTP/AVP 96\r\n"
    "a=rtpmap:96 H264/90000\r\n"
    "a=fmtp:96 sprop-parameter-sets=Z0LgHtoCgPaBAAA=, aM48gA== ; packetization-mode=1\r\n"
)

H265_SDP = (
    "v=0\r\n"
    "o=- 0 0 IN IP4 127.0.0.1\r\n"
    "s=FPV camera\r\n"
    "c=IN IP4 127.0.0.1\r\n"
    "t=0 0\r\n"
    "m=video 0 RTP/AVP 97\r\n"
    "a=rtpmap:97 H265/90000\r\n"
    "a=fmtp:97 sprop-vps=QAEMAf//AWAAAAMAkAAAAwAAAwAAlGQ=;sprop-sps=QgEBAWAAAAMAkAAAAwAAAwAAlKA=\r\n"
    "a=control:trackID=0\r\n"
)


def rtp_packet(sequence, payload_type=96):
    header = struct.pack("!BBHII", 0x80, payload_type, sequence & 0xFFFF, (sequence * 3000) & 0xFFFFFFFF, 0x0BADF00D)
    return header + bytes([0x65, 0x01]) + bytes((sequence + index) & 0xFF for index in range(14))


RTP_PACKETS = [rtp_packet(sequence) for sequence in (1, 2, 3)]


def interleave(channel, payload):
    return b"$" + bytes([channel]) + struct.pack("!H", len(payload)) + payload


def reply(status=200, headers=None, body=b"", after=b"", close=False):
    return {
        "status": status,
        "headers": headers or {},
        "body": body if isinstance(body, bytes) else str(body).encode(),
        "after": after,
        "close": close,
    }


class _Reader:
    """Reads RTSP requests and interleaved frames from one server connection."""

    def __init__(self, sock):
        self.sock = sock
        self.buf = b""

    def _fill(self):
        try:
            chunk = self.sock.recv(65_536)
        except OSError:
            return False
        if not chunk:
            return False
        self.buf += chunk
        return True

    def item(self):
        while True:
            if self.buf[:1] == b"$":
                while len(self.buf) < 4:
                    if not self._fill():
                        return None
                length = int.from_bytes(self.buf[2:4], "big")
                while len(self.buf) < 4 + length:
                    if not self._fill():
                        return None
                channel = self.buf[1]
                payload = self.buf[4 : 4 + length]
                self.buf = self.buf[4 + length :]
                return ("frame", channel, payload)
            end = self.buf.find(b"\r\n\r\n")
            if end < 0:
                if not self._fill():
                    return None
                continue
            head = self.buf[:end]
            length = 0
            for line in head.split(b"\r\n")[1:]:
                name, _, value = line.partition(b":")
                if name.strip().lower() == b"content-length":
                    try:
                        length = max(0, int(value.strip() or b"0"))
                    except ValueError:
                        length = 0
            while len(self.buf) < end + 4 + length:
                if not self._fill():
                    return None
            body = self.buf[end + 4 : end + 4 + length]
            self.buf = self.buf[end + 4 + length :]
            return ("message", head, body)


class _Handler(socketserver.BaseRequestHandler):
    def handle(self):
        server = self.server
        self.request.settimeout(5)
        reader = _Reader(self.request)
        while True:
            item = reader.item()
            if item is None:
                return
            if item[0] == "frame":
                server.frames.append((item[1], bytes(item[2])))
                continue
            head, body = item[1], item[2]
            lines = head.split(b"\r\n")
            try:
                method, url, _ = lines[0].decode("ascii").split(" ", 2)
            except (UnicodeDecodeError, ValueError):
                return
            headers = {}
            for line in lines[1:]:
                name, _, value = line.partition(b":")
                headers[name.strip().decode("ascii", "replace").lower()] = value.strip().decode("ascii", "replace")
            request = {"method": method, "url": url, "headers": headers, "body": body}
            server.requests.append(request)
            answer = server.on_request(server, request)
            if answer is None:
                return
            head_lines = [f"RTSP/1.0 {answer['status']} OK", f"CSeq: {headers.get('cseq', '1')}"]
            for name, value in answer["headers"].items():
                head_lines.append(f"{name}: {value}")
            if answer["body"]:
                head_lines.append(f"Content-Length: {len(answer['body'])}")
            data = ("\r\n".join(head_lines) + "\r\n\r\n").encode() + answer["body"] + answer["after"]
            self.request.sendall(data)
            if answer["close"]:
                return


class _FakeRtsp(socketserver.ThreadingTCPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, on_request):
        super().__init__(("127.0.0.1", 0), _Handler)
        self.on_request = on_request
        self.requests = []
        self.frames = []
        self._serve = threading.Thread(target=self.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
        self._serve.start()

    @property
    def port(self):
        return self.server_address[1]

    def url(self, path="/stream"):
        return f"rtsp://127.0.0.1:{self.port}{path}"

    def methods(self):
        return [request["method"] for request in self.requests]

    def request_for(self, method):
        return next((request for request in self.requests if request["method"] == method), None)

    def stop(self):
        self.shutdown()
        self.server_close()


@contextlib.contextmanager
def fake(on_request):
    server = _FakeRtsp(on_request)
    try:
        yield server
    finally:
        server.stop()


def camera(after_play=None, close_after_play=False):
    """A camera that answers the four pull requests and then sends the packets."""

    def handler(server, request):
        method = request["method"]
        if method == "OPTIONS":
            return reply(headers={"Public": "OPTIONS, DESCRIBE, SETUP, PLAY, TEARDOWN"})
        if method == "DESCRIBE":
            base = f"rtsp://127.0.0.1:{server.port}/stream/"
            return reply(headers={"Content-Type": "application/sdp", "Content-Base": base}, body=H264_SDP.encode())
        if method == "SETUP":
            return reply(headers={"Session": CAMERA_SESSION, "Transport": "RTP/AVP/TCP;unicast;interleaved=0-1"})
        if method == "PLAY":
            packets = RTP_PACKETS if after_play is None else after_play
            frames = b"".join(interleave(0, packet) for packet in packets)
            return reply(headers={"Session": CAMERA_SESSION}, after=frames, close=close_after_play)
        return reply(headers={"Session": CAMERA_SESSION})

    return handler


def camera_refusing(status):
    def handler(server, request):
        if request["method"] == "OPTIONS":
            return reply()
        return reply(status=status)

    return handler


def stalling_camera(stall):
    def handler(server, request):
        if request["method"] == "OPTIONS":
            return reply()
        stall.wait(3.0)
        return reply()

    return handler


def destination(server, request):
    """A publishing server: it records the ANNOUNCE body and collects the frames."""
    method = request["method"]
    if method == "OPTIONS":
        return reply(headers={"Public": "OPTIONS, ANNOUNCE, SETUP, RECORD, GET_PARAMETER, TEARDOWN"})
    if method == "ANNOUNCE":
        base = f"rtsp://127.0.0.1:{server.port}/live/"
        return reply(headers={"Session": DEST_SESSION, "Content-Base": base})
    if method in ("SETUP", "RECORD", "GET_PARAMETER", "TEARDOWN"):
        return reply(headers={"Session": DEST_SESSION})
    return reply(status=404)


def refusing_destination(server, request):
    if request["method"] == "OPTIONS":
        return reply()
    return reply(status=500)


def wait_for(predicate, timeout=3.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.01)
    return predicate()


def free_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def test_parse_sdp_h264_keeps_format_parameters_with_or_without_spaces():
    info = parse_sdp(SPACED_H264_SDP)
    assert info["codec"] == "h264"
    assert info["payloadType"] == 96
    assert info["clockRate"] == 90000
    assert info["fmtp"]["sprop-parameter-sets"] == "Z0LgHtoCgPaBAAA=,aM48gA=="
    assert info["fmtp"]["packetization-mode"] == "1"
    assert info["control"] == ""
    assert info["sdp"] == SPACED_H264_SDP
    plain = parse_sdp(H264_SDP)
    assert plain["fmtp"] == {"sprop-parameter-sets": "Z0LgHtoCgPaBAAA=,aM48gA==", "packetization-mode": "1"}
    assert plain["control"] == "trackID=0"


def test_parse_sdp_h265_and_the_hevc_alias():
    h265 = parse_sdp(H265_SDP)
    assert h265["codec"] == "h265"
    assert h265["payloadType"] == 97
    assert h265["clockRate"] == 90000
    assert h265["fmtp"]["sprop-vps"].startswith("QAEMAf")
    assert parse_sdp(H265_SDP.replace("H265/90000", "HEVC/90000"))["codec"] == "h265"


@pytest.mark.parametrize(
    "text",
    [
        "v=0\r\nm=audio 0 RTP/AVP 0\r\na=rtpmap:0 PCMU/8000\r\n",
        "v=0\r\nm=video 0 RTP/AVP 98\r\na=rtpmap:98 MP4V-ES/90000\r\n",
        "v=0\r\nm=video 0 RTP/AVP 96\r\n",
        "v=0\r\nm=video 0 RTP/AVP x\r\n",
        "v=0\r\nm=video 0 RTP/AVP 96\r\na=rtpmap:97 H264/90000\r\n",
    ],
)
def test_parse_sdp_rejects_what_it_cannot_pass_through(text):
    with pytest.raises(RtspError) as error:
        parse_sdp(text)
    assert error.value.code == "sdp-invalid"


def test_publish_sdp_carries_the_camera_track_as_sendonly():
    text = publish_sdp(parse_sdp(H264_SDP))
    lines = text.split("\r\n")
    assert "v=0" in lines
    assert "o=- 0 0 IN IP4 0.0.0.0" in lines
    assert "s=FPV Uhyliant" in lines
    assert "c=IN IP4 0.0.0.0" in lines
    assert "t=0 0" in lines
    assert "m=video 0 RTP/AVP 96" in lines
    assert "a=rtpmap:96 H264/90000" in lines
    assert "a=fmtp:96 sprop-parameter-sets=Z0LgHtoCgPaBAAA=,aM48gA==;packetization-mode=1" in lines
    assert lines[-3] == "a=sendonly"
    assert lines[-2] == "a=control:trackID=0"
    assert lines[-1] == ""
    assert text.endswith("\r\n")


def test_publish_sdp_maps_h265_to_the_h265_rtpmap():
    lines = publish_sdp(parse_sdp(H265_SDP)).split("\r\n")
    assert "m=video 0 RTP/AVP 97" in lines
    assert "a=rtpmap:97 H265/90000" in lines
    assert "a=sendonly" in lines


def test_publish_sdp_refuses_a_codec_it_cannot_carry():
    with pytest.raises(RtspError) as error:
        publish_sdp({"codec": "vp8", "payloadType": 100})
    assert error.value.code == "unsupported-codec"


def test_split_url_accepts_ipv6_and_fills_defaults():
    assert split_url("rtsp://[fd00::1]:8554/live") == ("fd00::1", 8554, "/live")
    assert split_url("rtsp://[fd00::1]/live") == ("fd00::1", 554, "/live")
    assert split_url("rtsp://192.168.1.10:554/stream") == ("192.168.1.10", 554, "/stream")
    assert split_url("rtsp://camera.local") == ("camera.local", 554, "/")


@pytest.mark.parametrize(
    "url",
    [
        "http://example.test/live",
        "",
        "rtsp://user:secret@example.test/live",
        "rtsp://",
        "rtsp://host:bad/live",
        "rtsp://host:70000/live",
    ],
)
def test_split_url_rejects_what_it_cannot_use(url):
    with pytest.raises(ValueError):
        split_url(url)


def test_source_reads_the_packets_and_says_goodbye():
    with fake(camera()) as server:
        source = RtspSource("127.0.0.1", server.port, "/stream", timeout=2.0)
        info = source.open()
        assert info["codec"] == "h264" and info["payloadType"] == 96
        assert source.session == CAMERA_SESSION
        packets = [source.read_packet(timeout=2.0) for _ in range(len(RTP_PACKETS))]
        source.close()
        assert server.methods()[:4] == ["OPTIONS", "DESCRIBE", "SETUP", "PLAY"]
        describe = server.request_for("DESCRIBE")
        assert describe["headers"]["accept"] == "application/sdp"
        setup = server.request_for("SETUP")
        assert setup["headers"]["transport"] == "RTP/AVP/TCP;unicast;interleaved=0-1"
        assert setup["url"] == f"rtsp://127.0.0.1:{server.port}/stream/trackID=0"
        assert server.request_for("TEARDOWN") is not None
    assert packets == RTP_PACKETS


def test_source_on_a_closed_port_is_unreachable():
    with pytest.raises(RtspError) as error:
        RtspSource("127.0.0.1", free_port(), "/stream", timeout=2.0).open()
    assert error.value.code == "camera-unreachable"


@pytest.mark.parametrize("status", [401, 404])
def test_source_refusal_is_a_refused_camera(status):
    with fake(camera_refusing(status)) as server:
        with pytest.raises(RtspError) as error:
            RtspSource("127.0.0.1", server.port, "/stream", timeout=2.0).open()
    assert error.value.code == "camera-refused"


def test_source_that_never_answers_is_a_timeout():
    stall = threading.Event()
    try:
        with fake(stalling_camera(stall)) as server:
            with pytest.raises(RtspError) as error:
                RtspSource("127.0.0.1", server.port, "/stream", timeout=0.3).open()
            assert error.value.code == "camera-timeout"
    finally:
        stall.set()


def test_source_read_times_out_with_none_while_the_camera_is_quiet():
    with fake(camera(after_play=[])) as server:
        source = RtspSource("127.0.0.1", server.port, "/stream", timeout=2.0)
        source.open()
        started = time.monotonic()
        try:
            assert source.read_packet(timeout=0.3) is None
            assert source.eof is False, "a quiet camera is not a closed camera"
            assert time.monotonic() - started < 2.0
        finally:
            source.close()


def test_source_refuses_the_udp_transport_it_does_not_implement():
    with pytest.raises(ValueError):
        RtspSource("127.0.0.1", 554, "/stream", transport="udp")


def test_publisher_announces_and_forwards_the_packets_byte_for_byte():
    info = parse_sdp(H264_SDP)
    with fake(destination) as server:
        publisher = RtspPublisher(server.url("/live"), info, timeout=2.0)
        assert publisher.open() is True
        assert publisher.session == DEST_SESSION
        for packet in RTP_PACKETS:
            publisher.send(packet)
        publisher.keepalive()
        publisher.close()
        assert wait_for(lambda: len(server.frames) == len(RTP_PACKETS))
        assert server.frames == [(0, packet) for packet in RTP_PACKETS], "same bytes, channel 0"
        announce = server.request_for("ANNOUNCE")
        assert announce["body"] == publish_sdp(info).encode()
        assert announce["headers"]["content-type"] == "application/sdp"
        setup = server.request_for("SETUP")
        assert setup["headers"]["transport"] == "RTP/AVP/TCP;unicast;interleaved=0-1;mode=record"
        assert setup["headers"]["session"] == DEST_SESSION
        assert setup["url"] == f"rtsp://127.0.0.1:{server.port}/live/{info['control']}"
        assert server.request_for("RECORD")["headers"]["session"] == DEST_SESSION
        assert server.request_for("GET_PARAMETER")["headers"]["session"] == DEST_SESSION
        assert server.request_for("TEARDOWN")["headers"]["session"] == DEST_SESSION
        methods = server.methods()
        assert methods.index("ANNOUNCE") < methods.index("SETUP") < methods.index("RECORD")
        assert publisher.sent_packets == len(RTP_PACKETS)
        assert publisher.sent_bytes == sum(len(packet) for packet in RTP_PACKETS)


def test_publisher_refused_by_the_destination():
    with fake(refusing_destination) as server:
        publisher = RtspPublisher(server.url("/live"), parse_sdp(H264_SDP), timeout=2.0)
        with pytest.raises(RtspError) as error:
            publisher.open()
        publisher.close()
    assert error.value.code == "destination-refused"


def test_publisher_on_a_closed_port_is_unreachable():
    with pytest.raises(RtspError) as error:
        RtspPublisher(f"rtsp://127.0.0.1:{free_port()}/live", parse_sdp(H264_SDP), timeout=2.0).open()
    assert error.value.code == "destination-unreachable"


@pytest.mark.parametrize("url", ["http://example.test/live", "rtsp://user:secret@example.test/live", ""])
def test_publisher_rejects_a_destination_url_it_cannot_use(url):
    with pytest.raises(RtspError) as error:
        RtspPublisher(url, parse_sdp(H264_SDP))
    assert error.value.code == "destination-unreachable"


def test_transport_goes_live_forwards_packets_and_stops_cleanly():
    states = []
    with fake(camera()) as camera_server, fake(destination) as server:
        transport = BroadcastTransport(
            camera_server.url("/stream"), server.url("/live"), timeout=2.0, on_state=states.append
        )
        try:
            assert transport.start() is True
            assert transport.state == "live"
            assert wait_for(lambda: transport.snapshot()["packets"] == len(RTP_PACKETS))
            assert wait_for(lambda: len(server.frames) == len(RTP_PACKETS))
            snapshot = transport.snapshot()
            assert snapshot["state"] == "live"
            assert snapshot["packets"] == len(RTP_PACKETS)
            assert snapshot["bytes"] == sum(len(packet) for packet in RTP_PACKETS)
            assert snapshot["reasonCode"] == ""
            assert snapshot["startedAt"] is not None
            assert snapshot["liveSeconds"] >= 0
            assert snapshot["bitrateKbps"] >= 0
            assert [payload for _, payload in server.frames] == RTP_PACKETS
            assert [channel for channel, _ in server.frames] == [0, 0, 0]
            assert server.request_for("ANNOUNCE")["body"] == publish_sdp(parse_sdp(H264_SDP)).encode()
            started = time.monotonic()
            transport.stop()
            elapsed = time.monotonic() - started
        finally:
            transport.stop()
        assert elapsed < 2.0, "stop() is quick because every read waits at most a second"
        assert transport.state == "stopped"
        assert transport.snapshot()["state"] == "stopped"
        assert states[0] == "connecting"
        assert "live" in states
        assert states[-1] == "stopped"
        assert "TEARDOWN" in camera_server.methods()
        assert "TEARDOWN" in server.methods()


def test_transport_reports_a_destination_error_with_a_reason_code():
    states = []
    with fake(camera()) as camera_server, fake(refusing_destination) as server:
        transport = BroadcastTransport(camera_server.url("/stream"), server.url("/live"), on_state=states.append)
        try:
            assert transport.start() is False
            snapshot = transport.snapshot()
            assert snapshot["state"] == "error"
            assert snapshot["reasonCode"] == "destination-refused"
        finally:
            transport.stop()
    assert transport.state == "stopped"
    assert states == ["connecting", "error", "stopped"]


def test_transport_reports_a_camera_that_leaves():
    with fake(camera(close_after_play=True)) as camera_server, fake(destination) as server:
        transport = BroadcastTransport(camera_server.url("/stream"), server.url("/live"), timeout=2.0)
        try:
            assert transport.start() is True
            assert wait_for(lambda: transport.state == "error")
            snapshot = transport.snapshot()
            assert snapshot["reasonCode"] == "camera-unreachable"
            assert transport.state == "error"
        finally:
            transport.stop()


def test_transport_reports_an_unusable_source_url_as_a_camera_failure():
    transport = BroadcastTransport("http://example.test/live", "rtsp://127.0.0.1:9/live")
    try:
        assert transport.start() is False
        assert transport.snapshot()["state"] == "error"
        assert transport.snapshot()["reasonCode"] == "camera-unreachable"
    finally:
        transport.stop()


def test_transport_snapshot_before_start_is_empty():
    transport = BroadcastTransport("rtsp://127.0.0.1:9/live", "rtsp://127.0.0.1:9/live")
    snapshot = transport.snapshot()
    assert snapshot["state"] == "idle"
    assert snapshot["packets"] == 0 and snapshot["bytes"] == 0
    assert snapshot["reasonCode"] == ""
    assert snapshot["startedAt"] is None
    assert snapshot["liveSeconds"] == 0.0
    transport.stop()
    assert transport.snapshot()["state"] == "stopped"
