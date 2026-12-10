"""No grey «haze» when the decoder loses a reference nobody counted (owner's drone 2026-12-10, 2.1.14 on a LAN).

The picture turned grey and washed out with smeared blocks for many seconds at 0 % loss and healed only at a preset
change: every packet reached the station, yet the decoder lacked a reference frame and FFmpeg drew each following
frame over its grey stand-in (the camera's intra refresh never cleans that, as the owner's drone showed on 12-09).
Here a real H.265 encoder like the camera's (one full frame, then intra refresh; a full frame only when asked) and a
real decoder: one frame is lost AFTER the station's gate (the gate sees no gap). The player's check (FFmpeg's own
«corrupt» mark → rtp_relay decoder_frame) must hide every grey frame, ask the camera at once, and the picture must be
back within a second of the loss.
"""

import sys
from fractions import Fraction
from pathlib import Path

import pytest

av = pytest.importorskip("av")
np = pytest.importorskip("numpy")

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tools.virtual_camera import video as vcam  # noqa: E402

import low_latency_player  # noqa: E402
import rtp_relay  # noqa: E402
from test_clean_video import depacketize  # noqa: E402

FPS = 30
LOST = 40  # the frame the decoder never gets (lost inside the PC: the gate passed it whole)
SCENE = 22  # a dark wall, as on the owner's drone (the haze is FFmpeg's grey, ≈128)


class Camera:
    """libx265 like Waybeam's «uhyliant» preset: intra refresh, no periodic full frame, one when asked."""

    def __init__(self):
        if "libx265" not in av.codecs_available:
            pytest.skip("this FFmpeg has no libx265")
        self.context = av.CodecContext.create("libx265", "w")
        self.context.width, self.context.height, self.context.pix_fmt = 320, 192, "yuv420p"
        self.context.time_base, self.context.framerate = Fraction(1, FPS), Fraction(FPS)
        self.context.options = {
            "x265-params": "keyint=15:min-keyint=15:intra-refresh=1:open-gop=0:bframes=0:rc-lookahead=0:"
            "scenecut=0:repeat-headers=1:log-level=error:frame-threads=1",
            "preset": "superfast",
            "tune": "zerolatency",
            "forced-idr": "1",
            "b": "500k",
        }
        self.key_asked = False
        self.full_frames = []

    def frame(self, n) -> list[bytes]:
        luma = np.full((192, 320), SCENE, np.uint8)
        luma[40:150, (n * 3) % 280 : (n * 3) % 280 + 40] = 90  # something moving
        picture = av.VideoFrame.from_ndarray(np.stack([luma] * 3, -1), format="rgb24").reformat(format="yuv420p")
        picture.pts = n
        if self.key_asked:
            picture.pict_type = av.video.frame.PictureType.I
            self.key_asked = False
            self.full_frames.append(n)
        data = b"".join(bytes(p) for p in self.context.encode(picture))
        return vcam.nal_units(data)


def fly(check=True, frames=120):
    """The station's path: gate → (one frame lost after it) → decoder → the player's check. Returns what the pilot
    saw: [(n, mean luma, corrupt)] of the frames on the screen, the asks, the gate, the camera."""
    camera, gate = Camera(), rtp_relay.FrameGate()
    gate.refresh_frames = 15
    decoder = av.CodecContext.create("hevc", "r")
    decoder.flags |= low_latency_player.OUTPUT_CORRUPT
    shown, asks, seq = [], [], 0
    for n in range(frames):
        now = n / FPS
        pieces = [p for nal in camera.frame(n) for p in vcam.payload_pieces(nal, "h265")]
        passed, hidden = [], False
        for i, piece in enumerate(pieces):
            packet = vcam.rtp_packet(piece, seq, n * 3000, i == len(pieces) - 1, 97, 0x55)
            seq = (seq + 1) & 0xFFFF
            got, h = gate.feed(packet, now, now)
            passed += [p for p, _ in got]
            hidden = hidden or h
        if hidden:  # the DAMAGE listener → key_frame → /request/idr
            asks.append(n)
            camera.key_asked = True
        if n == LOST or not passed:
            continue
        for picture in decoder.decode(av.Packet(depacketize(passed))):
            corrupt = picture.is_corrupt
            if check:
                hide, ask = gate.decoder_frame(corrupt, now)
                if ask:
                    asks.append(n)
                    camera.key_asked = True
                if hide or gate.hides(n * 3000):
                    continue
            shown.append((n, float(picture.to_ndarray(format="gray").mean()), corrupt))
    return shown, asks, gate, camera


def test_without_the_check_the_pilot_sees_the_grey_haze_for_ever():
    shown, asks, _, _ = fly(check=False)
    haze = [n for n, luma, corrupt in shown if n > LOST and corrupt]
    assert asks == [], "nothing on the way was lost: nobody asked for a full frame"
    assert len(haze) == 120 - LOST - 1, "every frame after the lost one is drawn over FFmpeg's grey stand-in"
    after = [luma for n, luma, _ in shown if n > LOST]
    assert after[0] > 100 > SCENE + 30, "grey, not the dark wall"
    assert max(after[:5]) > 90, "and it stays grey (x265's wave cleans it only slowly; the camera's never did)"


def test_the_haze_is_never_shown_and_a_full_frame_heals_it_within_a_second():
    shown, asks, gate, camera = fly()
    assert asks and asks[0] == LOST + 1, "the camera is asked at the first corrupt frame"
    assert camera.full_frames and camera.full_frames[0] == LOST + 2, "its full frame comes with the next frame"
    assert not [n for n, _, corrupt in shown if corrupt], "no grey frame on the screen"
    assert all(luma < SCENE + 30 for _, luma, _ in shown), "only the real (dark) picture"
    back = min(n for n, _, _ in shown if n > LOST)
    assert (back - LOST) / FPS <= 1.0, f"the picture is back {(back - LOST) / FPS:.2f} s after the loss"
    assert gate.corrupt_runs == 1
    assert not gate.corrupt_hidden(back / FPS), "the pause ended with the clean frame"


def test_the_pause_is_counted_and_shown_as_held():
    gate = rtp_relay.FrameGate()
    assert gate.decoder_frame(True, 10.0) == (True, True)
    assert gate.decoder_frame(True, 10.1) == (True, False), "asked once; the gate asks again every KEY_ASK_S"
    assert gate.corrupt_hidden(10.2)
    window = gate.window(10.5)
    assert window["hiddenFrames"] == 2 and window["freezes"] == 1 and window["frozenMs"] == 500
    assert gate.decoder_frame(False, 10.8) == (False, False)
    assert gate.window(11.0)["frozenMs"] == 300
    assert not gate.corrupt_hidden(10.9)


def test_the_gate_asks_again_while_the_decoder_stays_corrupt():
    gate = rtp_relay.FrameGate()
    gate.refresh_frames = 15
    gate.decoder_frame(True, 1.0)
    packet = vcam.rtp_packet(b"\x02\x01\xd0", 1, 3000, True, 97, 0x55)  # a whole P-frame, nothing missing
    assert gate.feed(packet, 1.2, 1.2)[1] is False, "asked at 1.0: not again within KEY_ASK_S"
    packet = vcam.rtp_packet(b"\x02\x01\xd0", 2, 6000, True, 97, 0x55)
    assert gate.feed(packet, 1.6, 1.6)[1] is True, "asked again after KEY_ASK_S"
    assert gate.key_wait_s(1.6) == pytest.approx(0.6)


def test_never_stuck_when_no_full_frame_comes():
    gate = rtp_relay.FrameGate()
    gate.decoder_frame(True, 0.0)
    assert gate.decoder_frame(True, rtp_relay.CORRUPT_HIDE_MAX_S)[0] is True
    assert gate.decoder_frame(True, rtp_relay.CORRUPT_HIDE_MAX_S + 0.1)[0] is False, "shown again, still asking"


def test_relay_frozen_and_paused_follow_the_corrupt_pause():
    relay = rtp_relay.RtpRelay(0, 0, clock=lambda: 5.0)
    relay._stats._last_at = 5.0  # the camera's packets come (a pause needs them: RtpRelay.paused)
    called = []
    rtp_relay.DAMAGE["listener"] = called.append
    try:
        assert relay.decoder_frame(True) is True
        assert called == [relay], "the first corrupt frame asks at once"
        assert relay.frozen and relay.paused() == (True, True)
        assert relay.decoder_frame(False) is False
        assert not relay.frozen and relay.paused() == (False, True)
    finally:
        rtp_relay.DAMAGE["listener"] = None
