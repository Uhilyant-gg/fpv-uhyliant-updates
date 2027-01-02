"""The camera's new frame rate in the parameter sets, ahead of a picture that is no full one (owner's drone 2027-01-01:
the picture stood for a moment 30 s after every change of the rate, at 0 % loss)."""

import base64
import sys
from fractions import Fraction
from pathlib import Path

import pytest
from PySide6.QtCore import QCoreApplication

av = pytest.importorskip("av")
np = pytest.importorskip("numpy")

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tools.virtual_camera import video as vcam  # noqa: E402

import low_latency_player  # noqa: E402
import steady_sets  # noqa: E402

CODE = b"\0\0\0\1"
CHANGE = 20  # the frame that brings the new sets

# The main video's sets as our camera wrote them at 30, 15 and 5 fps.
CAMERA_VPS = "QAEMAf//AWAAAAMAAAMAAAMAAAMAlqwJ"
CAMERA_SPS = {
    30: "QgEBAWAAAAMAAAMAAAMAAAMAlqACgIAtFja5JMmuWcAgAAB9IAAOqcE=",
    15: "QgEBAWAAAAMAAAMAAAMAAAMAlqACgIAtFja5JMmuWcAgAAB9IAAHVOE=",
    5: "QgEBAWAAAAMAAAMAAAMAAAMAlqACgIAtFja5JMmuWcAgAAB9IAACcaE=",
}


def encoded(fps, count, width=320, height=192, extra=""):
    """[NAL units of a frame]: one full frame, then only predicted ones."""
    if "libx265" not in av.codecs_available:
        pytest.skip("this FFmpeg has no libx265")
    context = av.CodecContext.create("libx265", "w")
    context.width, context.height, context.pix_fmt = width, height, "yuv420p"
    context.time_base, context.framerate = Fraction(1, fps), Fraction(fps)
    context.options = {
        "x265-params": "keyint=-1:bframes=0:rc-lookahead=0:scenecut=0:repeat-headers=1:log-level=error:frame-threads=1"
        + extra,
        "preset": "superfast",
        "tune": "zerolatency",
    }
    out = []
    for n in range(count):
        luma = np.full((height, width, 3), 60, np.uint8)
        luma[40:150, (n * 5) % 200 : (n * 5) % 200 + 40] = 200
        picture = av.VideoFrame.from_ndarray(luma, format="rgb24").reformat(format="yuv420p")
        picture.pts = n
        out.append(vcam.nal_units(b"".join(bytes(p) for p in context.encode(picture))))
    return out


def kind(nal):
    return (nal[0] >> 1) & 0x3F


def sets_of(frame):
    return [n for n in frame if kind(n) in (32, 33, 34)]


def played(path, frames):
    """What the station's player does with the stream: [(corrupt, mean brightness, size)], as its decoder gives it."""
    path.write_bytes(b"".join(CODE + n for frame in frames for n in frame))
    player = low_latency_player.LowLatencyPlayer()
    session, error = player._start(player._generation, str(path), "")
    assert session is not None, error
    container, packets, _, first = session
    container.streams.video[0].codec_context.flags |= low_latency_player.OUTPUT_CORRUPT  # as _heal_with does
    got = [first]
    for packet in packets:
        got += low_latency_player._decode(packet)
    shown = [(f.is_corrupt, float(f.to_ndarray(format="gray").mean()), (f.width, f.height)) for f in got]
    container.close()
    return shown


@pytest.fixture(autouse=True)
def software(monkeypatch):
    QCoreApplication.instance() or QCoreApplication([])
    monkeypatch.setitem(low_latency_player.HW_DECODE, "on", False)


def test_a_new_rate_without_a_full_frame_never_breaks_the_picture(tmp_path):
    frames = encoded(30, 40)
    new = sets_of(encoded(15, 1)[0])
    assert new != sets_of(frames[0]), "the rate is in the sets"
    plain = played(tmp_path / "plain.hevc", frames)
    frames[CHANGE] = new + frames[CHANGE]
    shown = played(tmp_path / "rate.hevc", frames)
    assert len(shown) == 40
    assert not any(corrupt for corrupt, *_ in shown), "the decoder started anew in the middle of the stream"
    assert shown == plain, "picture for picture what the same stream gives without the note"


def test_another_picture_size_still_reaches_the_decoder(tmp_path):
    frames = encoded(30, 10) + encoded(30, 10, width=256, height=128)
    shown = played(tmp_path / "size.hevc", frames)
    assert [size for *_, size in shown] == [(320, 192)] * 10 + [(256, 128)] * 10


def test_a_lost_full_frame_is_still_seen(tmp_path):
    """Sets that say more than another rate, and the full frame that belongs to them never came."""
    frames = encoded(30, 20) + encoded(15, 20, extra=":no-sao=1:no-amp=1:ref=2")
    frames[20] = sets_of(frames[20])
    shown = played(tmp_path / "lost.hevc", frames)
    assert any(corrupt for corrupt, *_ in shown[20:]) or len(shown) < 39


def hevc_stream(tmp_path):
    path = tmp_path / "any.hevc"
    path.write_bytes(b"".join(CODE + n for frame in encoded(30, 3) for n in frame))
    return av.open(str(path))


def test_the_cameras_own_sets_differ_in_the_rate_alone(tmp_path):
    vps, sps = base64.b64decode(CAMERA_VPS), {k: base64.b64decode(v) for k, v in CAMERA_SPS.items()}
    with hevc_stream(tmp_path) as container:
        sets = steady_sets.SteadySets(container.streams.video[0])
        tail = b"\x44\x01\xe0\x76\xb0\x26\x40"

        def through(fps, picture=b"\x02\x01\xd0rest"):
            packet = av.Packet(CODE + vps + CODE + sps[fps] + CODE + tail + CODE + picture)
            packet.pts, packet.dts, packet.time_base = 900, 900, Fraction(1, 90000)
            return packet, sets.packet(packet)

        came, given = through(30)
        assert given is came, "the first ones are the decoder's"
        for fps in (15, 5):
            came, given = through(fps)
            assert bytes(given) == bytes(through(30)[0]), "the sets the decoder has, the picture untouched"
            assert (given.pts, given.dts, given.time_base) == (900, 900, Fraction(1, 90000))
        assert through(30)[1] is not None


def test_sets_nobody_can_read_go_through(tmp_path):
    with hevc_stream(tmp_path) as container:
        sets = steady_sets.SteadySets(container.streams.video[0])
        odd = av.Packet(CODE + b"\x40\x01v" + CODE + b"\x42\x01s" + CODE + b"\x02\x01\xd0x")
        assert sets.packet(odd) is odd
        none = av.Packet(CODE + b"\x02\x01\xd0x" * 9)
        assert sets.packet(none) is none
