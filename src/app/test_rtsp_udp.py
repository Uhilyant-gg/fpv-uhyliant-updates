"""The station's own RTSP client for pulled video over UDP, against a stand-in camera on this PC: the RTSP
conversation, the camera's video arriving on the station's port, spares rebuilding lost packets, and the
player decoding a real H.265 stream through it."""

import re
import socket
import struct
import threading
import time
from pathlib import Path

import pytest

import rtsp_udp
import video_fec as vf

SDP = (
    "v=0\r\no=- 0 0 IN IP4 127.0.0.1\r\ns=cam\r\nt=0 0\r\na=control:*\r\n"
    "m=video 0 RTP/AVP 97\r\na=rtpmap:97 H265/90000\r\na=fmtp:97 sprop-vps=QAEMAf//\r\na=control:trackID=0\r\n"
)


class FakeCamera:
    """majestic's RTSP as far as the station uses it; on PLAY it sends ``packets`` (RTP) to the client's port."""

    def __init__(self, packets=(), auth=None, lose=(), spares=0, group=None, delay=0.0, sdp=SDP):
        self.sdp = sdp
        self.server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.server.bind(("127.0.0.1", 0))
        self.server.listen(4)
        self.port = self.server.getsockname()[1]
        # Like a real camera: its RTP and RTCP ports, both open (a punch to a closed port would come back).
        self.udp, self.udp_rtcp, _ = rtsp_udp.bind_pair(("127.0.0.1", 0))
        self.packets, self.auth, self.lose, self.spares = list(packets), auth, set(lose), spares
        self.group = group
        self.delay = delay
        self.methods = []
        self.punched = threading.Event()
        threading.Thread(target=self._serve, daemon=True).start()
        threading.Thread(target=self._punches, daemon=True).start()

    def _punches(self):
        try:
            self.udp.recvfrom(2048)
            self.punched.set()
        except OSError:
            pass

    def _serve(self):
        while True:
            try:
                conn, _ = self.server.accept()
            except OSError:
                return
            threading.Thread(target=self._talk, args=(conn,), daemon=True).start()

    def _talk(self, conn):
        buffer = b""
        client = None
        while True:
            try:
                chunk = conn.recv(4096)
            except OSError:
                return
            if not chunk:
                return
            buffer += chunk
            while b"\r\n\r\n" in buffer:
                head, _, buffer = buffer.partition(b"\r\n\r\n")
                lines = head.decode().split("\r\n")
                method = lines[0].split()[0]
                headers = {k.strip().lower(): v.strip() for k, _, v in (line.partition(":") for line in lines[1:])}
                self.methods.append(method)
                cseq = headers.get("cseq", "0")
                if self.auth and "authorization" not in headers:
                    conn.sendall(
                        f'RTSP/1.0 401 Unauthorized\r\nCSeq: {cseq}\r\nWWW-Authenticate: {self.auth}\r\n\r\n'.encode()
                    )
                    continue
                if method == "DESCRIBE":
                    body = self.sdp.encode()
                    conn.sendall(
                        f"RTSP/1.0 200 OK\r\nCSeq: {cseq}\r\nContent-Base: rtsp://127.0.0.1:{self.port}/stream=0/\r\n"
                        f"Content-Type: application/sdp\r\nContent-Length: {len(body)}\r\n\r\n".encode()
                        + body
                    )
                elif method == "SETUP":
                    self.setup_uri = lines[0].split()[1]
                    port = int(re.search(r"client_port=(\d+)", headers["transport"]).group(1))
                    client = ("127.0.0.1", port)
                    sp = self.udp.getsockname()[1]
                    conn.sendall(
                        f"RTSP/1.0 200 OK\r\nCSeq: {cseq}\r\nSession: 12345678;timeout=60\r\n"
                        f"Transport: RTP/AVP;unicast;client_port={port}-{port + 1};server_port={sp}-{sp + 1}\r\n\r\n".encode()
                    )
                elif method == "PLAY":
                    conn.sendall(f"RTSP/1.0 200 OK\r\nCSeq: {cseq}\r\nSession: 12345678\r\n\r\n".encode())
                    threading.Thread(target=self._send, args=(client,), daemon=True).start()
                else:
                    conn.sendall(f"RTSP/1.0 200 OK\r\nCSeq: {cseq}\r\nSession: 12345678\r\n\r\n".encode())

    def _send(self, client):
        sender = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        groups = self.group(self.packets) if self.group else [self.packets]
        index = 0
        for group in groups:
            for packet in group:
                if index not in self.lose:
                    sender.sendto(packet, client)
                index += 1
                if self.delay:
                    time.sleep(self.delay)
            if self.spares:
                for spare in vf.encode(group, vf.spares_for(len(group), self.spares)):
                    sender.sendto(spare, client)
        sender.close()

    def close(self):
        self.server.close()
        self.udp.close()
        self.udp_rtcp.close()


def rtp(seq, ts, marker=False, size=400):
    return struct.pack("!BBHII", 0x80, (0x80 if marker else 0) | 97, seq & 0xFFFF, ts, 0xABCD) + bytes(size)


def test_sdp_and_transport_are_read():
    media = rtsp_udp.parse_sdp(SDP, "rtsp://cam/stream=0/")
    assert media == {
        "payload": 97,
        "encoding": "H265",
        "codec": "h265",
        "fmtp": "sprop-vps=QAEMAf//",
        "control": "rtsp://cam/stream=0/trackID=0",
    }
    assert (
        rtsp_udp.parse_sdp(SDP.replace("a=control:trackID=0", "a=control:*"), "rtsp://c/s")["control"] == "rtsp://c/s"
    )
    assert rtsp_udp.parse_transport("RTP/AVP;unicast;client_port=5000-5001;server_port=6000-6001") == {
        "client_port": (5000, 5001),
        "server_port": (6000, 6001),
    }
    sdp = rtsp_udp.loopback_sdp(7000, media)
    assert "m=video 7000 RTP/AVP 97" in sdp and "a=fmtp:97 sprop-vps=QAEMAf//" in sdp
    assert "c=IN IP4 127.0.0.1" in sdp
    with pytest.raises(rtsp_udp.RtspError):
        rtsp_udp.parse_sdp("v=0\r\nm=audio 0 RTP/AVP 0\r\n", "rtsp://c/")


def test_the_session_gets_the_cameras_video_on_its_own_port_and_ends_with_teardown():
    camera = FakeCamera([rtp(i, 0, marker=i == 4) for i in range(5)])
    session = rtsp_udp.Session(f"rtsp://127.0.0.1:{camera.port}/stream=0").open()
    try:
        assert camera.methods[:3] == ["DESCRIBE", "SETUP", "PLAY"]
        assert camera.setup_uri == f"rtsp://127.0.0.1:{camera.port}/stream=0/trackID=0"
        assert camera.punched.wait(1), "a packet from our port opens the way through routers"
        session.sock.settimeout(1)
        got = [session.sock.recv(2048) for _ in range(5)]
        assert [struct.unpack_from("!H", g, 2)[0] for g in got] == [0, 1, 2, 3, 4]
        assert session.port % 2 == 0
    finally:
        session.close()
    time.sleep(0.1)
    assert camera.methods[-1] == "TEARDOWN"
    camera.close()


def test_a_camera_asking_for_a_password_gets_it_from_the_address_basic_and_digest():
    for challenge in ('Basic realm="cam"', 'Digest realm="cam", nonce="abc123"'):
        camera = FakeCamera(auth=challenge)
        session = rtsp_udp.Session(f"rtsp://root:secret@127.0.0.1:{camera.port}/stream=0").open()
        session.close()
        assert camera.methods.count("DESCRIBE") == 2
        camera.close()
    camera = FakeCamera(auth='Basic realm="cam"')
    with pytest.raises(rtsp_udp.RtspError):
        rtsp_udp.Session(f"rtsp://127.0.0.1:{camera.port}/stream=0").open()
    camera.close()


def test_spares_rebuild_lost_packets_on_the_way_through_the_relay():
    from rtp_relay import RtpRelay

    frames = [[rtp(i * 6 + k, i * 3000, marker=k == 5, size=300 + k) for k in range(6)] for i in range(20)]
    packets = [p for f in frames for p in f]
    # One or two in a frame: 18 % spares (2 per 6) mend them all. Not in the first frame: until the first spare
    # arrives the station does not know spares come, so it holds nothing (no wait for a camera without them).
    lose = {9, 14, 15, 40, 77, 101}
    # No pause between packets: a Windows sleep can last over 15 ms, longer than the station waits for a frame.
    camera = FakeCamera(packets, lose=lose, spares=18, group=lambda _: frames)
    out = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    out.bind(("127.0.0.1", 0))
    out.settimeout(1)
    session = rtsp_udp.Session(f"rtsp://127.0.0.1:{camera.port}/stream=0")
    session.open()
    # A clock 10× slower: the station's 15 ms wait becomes 150 ms, so a busy test machine pausing this thread
    # does not count as the network being late.
    relay = RtpRelay(
        session.port,
        out.getsockname()[1],
        sock=session.hand_over(),
        smoothing=False,
        clock=lambda: time.monotonic() / 10,
    )
    relay.start()
    try:
        got = []
        while len(got) < len(packets):
            try:
                got.append(out.recv(4096))
            except socket.timeout:
                break
        assert got == packets, "every packet in order, the lost ones rebuilt"
        counts = relay.fec_window()
        assert counts["recovered"] == len(lose) and counts["unrecovered"] == 0
        assert counts["lost"] == len(lose) and counts["scattered"] == len(lose)
        assert relay.window()["lossPct"] == 0.0, "the player saw no loss"
    finally:
        relay.stop()
        session.close()
        camera.close()


def h265_rtp_packets(seconds=2.0):
    """A real H.265 stream as RTP packets (the demo video through FFmpeg's own RTP muxer)."""
    av = pytest.importorskip("av")
    demo = Path(__file__).resolve().parent / "demo" / "demo-main.mp4"
    if not demo.is_file():
        pytest.skip("no demo video")
    catch = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    catch.bind(("127.0.0.1", 0))
    catch.settimeout(0.5)
    packets = []

    def collect():
        while True:
            try:
                packets.append(catch.recv(4096))
            except OSError:
                return

    thread = threading.Thread(target=collect, daemon=True)
    thread.start()
    src = av.open(str(demo))
    stream = src.streams.video[0]
    out = av.open(f"rtp://127.0.0.1:{catch.getsockname()[1]}?pkt_size=1200", "w", format="rtp")
    if "libx265" not in av.codecs_available:
        pytest.skip("no H.265 encoder in this FFmpeg")
    enc = out.add_stream("libx265", rate=30)
    enc.width, enc.height, enc.pix_fmt = 320, 180, "yuv420p"
    enc.options = {"x265-params": "keyint=30:bframes=0:log-level=none", "preset": "ultrafast", "tune": "zerolatency"}
    n = 0
    for frame in src.decode(stream):
        frame = frame.reformat(width=320, height=180, format="yuv420p")
        frame.pts = n
        for packet in enc.encode(frame):
            out.mux(packet)
            time.sleep(0.001)
        n += 1
        if n >= seconds * 30:
            break
    for packet in enc.encode():
        out.mux(packet)
    out.close()
    src.close()
    time.sleep(0.3)
    catch.close()
    thread.join(1)
    return [p for p in packets if len(p) > 12 and (p[1] & 0x7F) >= 96]


def frames_by_timestamp(packets):
    groups = []
    for p in packets:
        ts = struct.unpack_from("!I", p, 4)[0]
        if groups and struct.unpack_from("!I", groups[-1][0], 4)[0] == ts and len(groups[-1]) < vf.MAX_K:
            groups[-1].append(p)
        else:
            groups.append([p])
    return groups


@pytest.mark.parametrize("spares", [0, 25])
def test_the_player_decodes_a_real_stream_pulled_the_stations_own_way(spares):
    import low_latency_player as llp

    packets = h265_rtp_packets()
    if len(packets) < 60:
        pytest.skip("no H.265 encoder")
    groups = frames_by_timestamp(packets)
    # One lost packet in every fifth frame (not the first: the decoder needs the stream's start).
    lose = set()
    index = 0
    for g, group in enumerate(groups):
        if g and g % 5 == 0:
            lose.add(index + len(group) // 2)
        index += len(group)
    # The stream carries its parameter sets in-band (the stand-in's description has none).
    sdp = "\r\n".join(line for line in SDP.split("\r\n") if not line.startswith("a=fmtp"))
    camera = FakeCamera(packets, lose=lose, spares=spares, group=lambda _: groups, delay=0.0005, sdp=sdp)
    container, stream = llp.LowLatencyPlayer._open(f"rtsp://127.0.0.1:{camera.port}/stream=0", "udp")
    assert isinstance(container, llp._Pulled), "UDP goes the station's own way"
    decoded = damaged = 0
    try:
        for packet in container.demux(stream):
            if packet.is_corrupt:
                damaged += 1
            try:
                decoded += len(packet.decode())
            except Exception:  # noqa: BLE001 - a broken frame
                damaged += 1
            if decoded >= len(groups) - 3:
                break
    except Exception:  # noqa: BLE001 - the end of the stream (read timeout)
        pass
    finally:
        counts = container.relay.fec_window()
        container.close()
        camera.close()
    if spares:
        assert counts["recovered"] == len(lose) and counts["unrecovered"] == 0
        assert decoded >= len(groups) - 5 and damaged == 0
    else:
        assert counts["recovered"] == 0
