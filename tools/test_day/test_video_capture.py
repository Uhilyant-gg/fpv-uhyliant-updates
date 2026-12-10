"""video_capture without the camera: the virtual camera's clip as RTP, a lost packet, a frame the camera skipped."""

from __future__ import annotations

import socket
import threading
import time
from pathlib import Path

from test_day import video_capture
from virtual_camera import video

CLIP = Path(__file__).resolve().parent.parent / "virtual_camera" / "flight.h265"


def _packets(frames=60, drop_seq=None, skip_frame=None, audio=True):
    clip = video.Clip(CLIP)
    out, seq = [], 65500  # passes 65535 on the way
    for n, frame in enumerate(clip.frames[:frames]):
        ts = n * 3000
        pieces = [p for nal in frame for p in video.payload_pieces(nal, "h265")]
        for i, piece in enumerate(pieces):
            packet = video.rtp_packet(piece, seq, ts, i == len(pieces) - 1, 97, 0x1234)
            if n != skip_frame and seq & 0xFFFF != drop_seq:
                out.append(packet)
            if n != skip_frame:
                seq += 1
        if audio:
            out.append(video.rtp_packet(b"\xf8\xff\xfe", 7, ts, True, 98, 0x1234))
    return clip, out


def _dump(tmp_path, packets) -> Path:
    path = tmp_path / "c.rtpdump"
    with open(path, "wb") as f:
        for i, p in enumerate(packets):
            f.write(video_capture.RECORD.pack(i * 0.001, len(p)) + p)
    return path


def test_whole_stream_comes_back_frame_for_frame(tmp_path):
    clip, packets = _packets()
    info = video_capture.frames_of(_dump(tmp_path, packets))
    assert info["lost"] == 0 and info["missing"] == 0 and info["audio"] == 60
    assert len(info["frames"]) == 60 and info["step"] == 3000
    expected = b"".join(b"\x00\x00\x00\x01" + nal for frame in clip.frames[:60] for nal in frame)
    assert info["annexb"] == expected


def test_lost_packet_and_skipped_frame_are_told_apart(tmp_path):
    _clip, packets = _packets(drop_seq=5, skip_frame=30)
    info = video_capture.frames_of(_dump(tmp_path, packets))
    assert info["lost"] == 1  # a hole in the numbers = the network
    assert info["missing"] == 1  # a jump in the camera's clock with no hole = the camera did not send it


def test_analyze_decodes_in_software(tmp_path):
    _clip, packets = _packets(frames=30)
    r = video_capture.analyze(_dump(tmp_path, packets), tmp_path / "out", hw=False)
    assert len(r["software"]["frames"]) == 30
    text = (tmp_path / "out" / "summary.md").read_text(encoding="utf-8")
    assert "Загублено в мережі: 0" in text and (tmp_path / "out" / "video.h265").stat().st_size > 0


def test_capture_takes_what_reaches_the_port(tmp_path):
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    _clip, packets = _packets(frames=5, audio=False)
    out = tmp_path / "live.rtpdump"

    def send():
        time.sleep(0.3)
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            for p in packets:
                s.sendto(p, ("127.0.0.1", port))

    threading.Thread(target=send, daemon=True).start()
    r = video_capture.capture(port, 1.5, out, bind="127.0.0.1")
    assert r["packets"] == len(packets)
    assert [p for _t, p in video_capture.read_dump(out)] == packets
