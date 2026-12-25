"""The picture always comes back after the player opened again (owner's drone, 2026-12-09).

The station showed no picture for 5 minutes while the camera's video kept coming: the player had been opened again
(the link counted as lost for a moment), and a decoder that starts in the middle of the stream of our firmware gets
no full frame (intra refresh: one comes only when asked) and no parameter sets (they come only with a full frame).
FFmpeg then decodes nothing at all, and nobody asked the camera for a full frame while the link counted as lost.

Here the camera's stream (intra refresh, parameter sets only at the very start) goes through the station's real
relay over UDP, and the player's own opening (SDP, FFmpeg) joins it in the middle, as after a re-open.
"""

import os
import random
import socket
import sys
import threading
import time
from fractions import Fraction
from pathlib import Path
from types import SimpleNamespace

import psutil
import pytest

av = pytest.importorskip("av")
np = pytest.importorskip("numpy")

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tools.virtual_camera import video as vcam  # noqa: E402

import low_latency_player as llp  # noqa: E402
import push_video as pv  # noqa: E402
import rtp_relay  # noqa: E402

WAVE = 12
FRAMES = 180
JOIN_AT = 45


START = bytes([0, 0, 0, 1])  # an Annex B start code
ANSWER_AT = JOIN_AT + 12  # the full frame the camera sends when asked (in the clip: where it lands)


def encode(path, idr_at=None):
    """Like our firmware: a full frame (with VPS/SPS/PPS) only at the start and when asked, intra refresh between."""
    context = av.CodecContext.create("libx265", "w")
    context.width, context.height, context.pix_fmt = 320, 192, "yuv420p"
    context.time_base, context.framerate = Fraction(1, 30), Fraction(30)
    context.options = {
        "x265-params": f"keyint={WAVE}:min-keyint={WAVE}:intra-refresh=1:open-gop=0:bframes=0:rc-lookahead=0:"
        "scenecut=0:repeat-headers=1:log-level=error:frame-threads=1",
        "preset": "superfast",
        "tune": "zerolatency",
        "b": "500k",
        "forced-idr": "1",
    }
    yy, xx = np.mgrid[0:192, 0:320]
    data = b""
    for n in range(FRAMES):
        luma = ((xx + 2 * n) * 3 + yy) % 256
        picture = np.stack([luma, luma, luma], -1).astype(np.uint8)
        frame = av.VideoFrame.from_ndarray(picture, format="rgb24").reformat(format="yuv420p")
        frame.pts = n
        if n == idr_at:
            frame.pict_type = av.video.frame.PictureType.I
        data += b"".join(bytes(p) for p in context.encode(frame))
    data += b"".join(bytes(p) for p in context.encode(None))
    path.write_bytes(data)
    clip = vcam.Clip(path)
    assert len(clip.frames) == FRAMES
    keys = {0} | ({idr_at} if idr_at is not None else set())
    # Our firmware sends VPS/SPS/PPS only with a full frame.
    clip.frames = [
        f if n in keys else [x for x in f if not 32 <= (x[0] >> 1) & 0x3F <= 34] for n, f in enumerate(clip.frames)
    ]
    kinds = [{(x[0] >> 1) & 0x3F for x in f} for f in clip.frames]
    assert [n for n, k in enumerate(kinds) if any(16 <= t <= 21 for t in k)] == sorted(keys)
    reference = av.CodecContext.create("hevc", "r")
    clean = []
    for f in clip.frames:
        clean += [
            p.to_ndarray(format="gray").astype(float)
            for p in reference.decode(av.Packet(b"".join(START + x for x in f)))
        ]
    return clip, clean


@pytest.fixture(scope="module")
def camera_silent(tmp_path_factory):
    if "libx265" not in av.codecs_available:
        pytest.skip("this FFmpeg has no libx265")
    return encode(tmp_path_factory.mktemp("rejoin") / "silent.h265")


@pytest.fixture(scope="module")
def camera_answers(tmp_path_factory):
    if "libx265" not in av.codecs_available:
        pytest.skip("this FFmpeg has no libx265")
    return encode(tmp_path_factory.mktemp("rejoin") / "answers.h265", idr_at=ANSWER_AT)


def psnr(a, b):
    mse = ((a - b) ** 2).mean()
    return 99.0 if mse == 0 else 10 * np.log10(255**2 / mse)


def rtp_frames(clip):
    out, seq = [], 0
    for n, nals in enumerate(clip.frames):
        pieces = [p for nal in nals for p in vcam.payload_pieces(nal, clip.codec)]
        packets = []
        for i, piece in enumerate(pieces):
            packets.append(vcam.rtp_packet(piece, seq, n * 3000, i == len(pieces) - 1, 97, 0x55))
            seq = (seq + 1) & 0xFFFF
        out.append(packets)
    return out


def quiet_ports():
    """An even UDP port and the next one, free, where no system hands out ports by itself (Windows 49152…, Linux 32768…).
    A port of that kind, let go for FFmpeg to take, went to another copy of this test or another program meanwhile: one
    got the other's video, one got none, one could not open (four copies at once, 2026-12-25)."""
    while True:
        port = random.randrange(20000, 32000, 2)
        if pv.pair_is_free(port):
            return port


def held_port():
    """The relay's listening socket, bound here and never let go: nobody else can get the camera's packets."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4 * 1024 * 1024)
    sock.bind(("127.0.0.1", 0))
    return sock


def wait_for_player(port, gave_up, seconds=10):
    """Until FFmpeg (in this process) has both its ports: the stream goes on only then, however slow the PC is."""
    me, end = psutil.Process(os.getpid()), time.monotonic() + seconds
    while not gave_up.is_set() and time.monotonic() < end:
        if {port, port + 1} <= {c.laddr.port for c in me.net_connections("udp") if c.laddr}:
            return
        time.sleep(0.01)


def rejoin(clip, tmp_path, with_fix):
    """A player opened at frame JOIN_AT: ([(frame number, "held" by the relay / "corrupt" / "" = shown, luma,
    whether the relay noted this very frame as hidden)], key frame requests)."""
    forward = quiet_ports()
    sock = held_port()
    listen = sock.getsockname()[1]
    relay = rtp_relay.RtpRelay(listen, forward, smoothing=False, sock=sock)
    asked = []
    rtp_relay.DAMAGE["listener"] = lambda r: asked.append(time.monotonic())
    assert relay.start()
    relay.set_refresh(WAVE)
    frames = rtp_frames(clip)
    camera = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    joined, gave_up = threading.Event(), threading.Event()

    def send():
        for n, packets in enumerate(frames):
            if n == JOIN_AT:
                joined.wait(10)
                wait_for_player(forward, gave_up)
            for p in packets:
                camera.sendto(p, ("127.0.0.1", listen))
            time.sleep(1 / 30 if n >= JOIN_AT else 0.002)

    sender = threading.Thread(target=send, daemon=True)
    sender.start()
    while sender.is_alive() and not relay.parameter_sets():
        time.sleep(0.01)
    time.sleep(0.2)
    source = str(pv.write_sdp(tmp_path, "cam", forward))
    decoded, container = [], None
    hold = rtp_relay.DisplayHold()
    player = SimpleNamespace(_relay=lambda: relay, _hold=hold)
    try:
        if with_fix:
            source = llp.LowLatencyPlayer._join(relay, source)
        joined.set()
        container, stream = llp.LowLatencyPlayer._open(source)
        if with_fix:
            stream.codec_context.flags |= llp.OUTPUT_CORRUPT
        deadline = time.monotonic() + 10
        for packet in container.demux(stream):
            for frame in packet.decode():
                # What the player itself asks before it shows a frame (LowLatencyPlayer._put), both questions: when the
                # decoder starts late, the relay has already sent the full frame and the first answer is «not hidden»
                # for the wave's pictures before it; FFmpeg's «corrupt» mark on them is what keeps them off the screen.
                hidden = "held" if llp.LowLatencyPlayer._held(player, frame) else ""
                if not hidden and llp.LowLatencyPlayer._corrupt(player, frame):
                    hidden = "corrupt"
                decoded.append((round(frame.time * rtp_relay.CLOCK_HZ), hidden, frame.to_ndarray(format="gray")))
            if not sender.is_alive() or time.monotonic() > deadline:
                break
    except Exception:  # noqa: BLE001 - the old way: FFmpeg never gets a picture without parameter sets
        pass
    finally:
        joined.set()
        gave_up.set()
        sender.join(10)
        if container is not None:
            container.close()
        relay.stop()
        camera.close()
        rtp_relay.DAMAGE["listener"] = None
    # Numbered at the end: FFmpeg's first time is known exactly only once the decoder has caught up (DisplayHold).
    out = []
    for pts, hidden, luma in decoded:
        ts = (hold.base + pts) & rtp_relay.TS_MASK
        out.append((ts // 3000, hidden, luma.astype(float), relay.hides(relay.real_ts(ts))))
    return out, asked


def test_before_the_fix_a_player_opened_mid_stream_showed_nothing(camera_silent, tmp_path):
    clip, _ = camera_silent
    decoded, asked = rejoin(clip, tmp_path, with_fix=False)
    assert decoded == [] and asked == [], "the owner's 5 minutes: nothing decoded, nothing asked"


def test_the_camera_is_asked_and_its_full_frame_brings_a_clean_picture_back(camera_answers, tmp_path):
    clip, clean = camera_answers
    decoded, asked = rejoin(clip, tmp_path, with_fix=True)
    assert asked, "the camera was asked for a full frame as soon as the player opened again"
    shown = [(n, luma) for n, hidden, luma, _ in decoded if not hidden]
    assert shown, "the picture comes back"
    # Which picture each one is: the clean frame it matches best (FFmpeg's numbering may be a frame off).
    best = [max(range(len(clean)), key=lambda i: psnr(luma, clean[i])) for _, luma in shown]
    assert best[0] == ANSWER_AT, "on the screen from the camera's full frame on (0.4 s after the player opened)"
    assert min(psnr(luma, clean[i]) for (_, luma), i in zip(shown, best)) > 35, "and only the clean picture"
    assert [n for n, hidden, *_ in decoded if hidden and n < ANSWER_AT], "the wave's pictures before it stayed hidden"
    noted = [bool(hidden) for _, hidden, *_ in decoded]
    assert [
        n[3] for n in decoded
    ] == noted, "the relay by itself had noted exactly those, however late they were decoded"


def test_a_camera_that_never_answers_still_gets_a_picture_not_a_stuck_screen(camera_silent, tmp_path):
    clip, _ = camera_silent
    decoded, asked = rejoin(clip, tmp_path, with_fix=True)
    assert len(asked) >= 4, "asked again every half second while waiting"
    # The relay's own wait only, as this test always looked at. The player's pause for «corrupt» pictures begins after it
    # (CORRUPT_HIDE_MAX_S more): measured 2026-12-25, not judged here.
    shown = [n for n, hidden, *_ in decoded if hidden != "held"]
    assert shown, "never stuck: after JOIN_MAX_S the decoder's pictures are shown"
    assert shown[0] - JOIN_AT <= (rtp_relay.JOIN_MAX_S + 0.5) * 30


# --- The flight start that never showed a picture (owner's drone, 2026-12-09, «Тести 2.1.2»: 4 of 5 starts) ----------
# Uhiles' Waybeam sends the microphone's Opus (RTP type 98) in the video's own stream (type 97). The station learnt the
# video's payload type from whatever packet came last on the port, often a sound packet: the player's SDP then said the
# video was type 98, and FFmpeg's RTP demuxer drops every packet of another type, so the decoder never got one video
# packet and «Відео приходить, але не показується · чекаю повного кадру» stayed for minutes.

AUDIO = bytes([0xFC, 0xFF, 0xFE]) * 20  # an Opus-sized payload; FFmpeg must never see it as video


def camera_with_sound(clip, loops=3):
    """The camera's packets in order: the clip a few times over (its full frame with VPS/SPS/PPS at the start of each
    loop, as when the station asks), every video frame (type 97) followed by two sound packets (type 98)."""
    out, seq, aseq, n = [], 0, 0, 0
    for _ in range(loops):
        for nals in clip.frames:
            pieces = [p for nal in nals for p in vcam.payload_pieces(nal, clip.codec)]
            packets = []
            for i, piece in enumerate(pieces):
                packets.append(vcam.rtp_packet(piece, seq, n * 3000, i == len(pieces) - 1, 97, 0x55))
                seq += 1
            for _ in range(2):
                packets.append(vcam.rtp_packet(AUDIO, aseq, aseq * 960, True, rtp_relay.AUDIO_PT, 0x66))
                aseq += 1
            out.append(packets)
            n += 1
    return out


def start_flight(clip, tmp_path, stored_payload):
    """The station's own way at «Почати політ»: the push port's relay (connections_runtime), the SDP it writes from what
    it learnt, the player's opening (_join + _open), the camera streaming with sound. Decoded frames' lumas."""
    from PySide6.QtCore import QObject, Signal

    import connection_profiles as cp
    from connections_runtime import ConnectionsRuntime

    class Devices(QObject):
        changed = Signal()
        streamsChanged = Signal()
        items = [{"id": "cam", "host": "127.0.0.1", "onboardingState": "ready"}]
        streams = []
        homeItems = items

    listen = quiet_ports()
    store = cp.ConnectionStore(tmp_path / "c.json")
    store.save({"cam": {"pushPort": listen, "pushPayload": stored_payload, "pushCodec": "h265"}})
    relays = []

    def make_relay(port, forward, codec="h265"):
        relay = rtp_relay.RtpRelay(port, forward, codec=codec, smoothing=False)
        relays.append(relay)
        return relay

    rt = ConnectionsRuntime(
        Devices(), store, prober=lambda h, p: None, run_async=False, listen=False, sdp_folder=tmp_path, relay=make_relay
    )
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(pv, "free_loopback_port", quiet_ports)
        source = rt.push_url_for({"id": "cam"})
    assert relays and source
    relay = relays[0]
    camera = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    gave_up, decoded, container = threading.Event(), [], None

    def send():
        wait_for_player(relay.forward_port, gave_up)
        for packets in camera_with_sound(clip):
            for p in packets:
                camera.sendto(p, ("127.0.0.1", listen))
            time.sleep(1 / 120)

    sender = threading.Thread(target=send, daemon=True)
    sender.start()
    try:
        source = llp.LowLatencyPlayer._join(relay, source)
        container, stream = llp.LowLatencyPlayer._open(source)
        deadline = time.monotonic() + 6
        for packet in container.demux(stream):
            for frame in packet.decode():
                decoded.append(frame.to_ndarray(format="gray").astype(float))
            if not sender.is_alive() or time.monotonic() > deadline or len(decoded) >= 20:
                break
    except Exception:  # noqa: BLE001 - FFmpeg gives up (nothing it can read): no picture
        pass
    finally:
        gave_up.set()
        sender.join(10)
        if container is not None:
            container.close()
        relay.stop()
        camera.close()
        rtp_relay.DAMAGE["listener"] = None
    return decoded


@pytest.mark.parametrize("stored_payload", [98, 97, None])
def test_the_picture_comes_at_once_whatever_payload_type_the_station_learnt(camera_silent, tmp_path, stored_payload):
    clip, clean = camera_silent
    decoded = start_flight(clip, tmp_path, stored_payload)
    assert len(decoded) >= 10, f"the picture comes (learnt type {stored_payload}; before the fix 98 = nothing at all)"
    assert psnr(decoded[0], clean[0]) > 35, "from the camera's first full frame, clean"


def test_a_sound_packet_never_teaches_the_video_payload_type():
    video = vcam.rtp_packet(b"\x40\x01" + bytes(20), 1, 0, True, 97, 0x55)
    sound = vcam.rtp_packet(AUDIO, 1, 0, True, rtp_relay.AUDIO_PT, 0x66)
    assert pv.rtp_payload_type(video) == 97
    assert pv.rtp_payload_type(sound) is None, "the microphone's type 98 is not the video's"
