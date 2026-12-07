from __future__ import annotations

import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from firmware_compare import compare, rtp_stats  # noqa: E402
from virtual_camera import video  # noqa: E402

CLIP = HERE.parent / "virtual_camera" / "flight.h265"


def packets_of_clip(seconds=4, fps=30, start_seq=65500):
    """The virtual camera's clip as RTP the way it pushes it, with arrival times (seq wraps past 65535)."""
    data = CLIP.read_bytes()
    units = video.access_units(video.nal_units(data), "h265")[: seconds * fps]
    out, seq = [], start_seq
    for index, unit in enumerate(units):
        arrival = index / fps
        pieces = [p for nal in unit for p in video.payload_pieces(nal, "h265")]
        for n, piece in enumerate(pieces):
            packet = video.rtp_packet(piece, seq & 0xFFFF, index * 3000, n == len(pieces) - 1, 96, 7)
            out.append((arrival + n * 0.0002, packet))
            seq += 1
    return out


def test_summary_reads_bitrate_frames_and_key_frames():
    packets = packets_of_clip()
    stats = rtp_stats.summary(packets[::-1], requests=[0.5])  # arrival order does not matter, seq wrap handled
    assert stats["lost"] == 0 and stats["frames"] == 120
    assert 25 <= stats["fps"] <= 35 and stats["kbps"] > 0 and stats["keyFrames"] >= 1
    assert stats["keyAnswerMs"][0] is None or stats["keyAnswerMs"][0] >= 0
    lossy = [p for i, p in enumerate(packets) if i % 10 != 3]
    assert rtp_stats.summary(lossy)["lossPct"] == pytest.approx(10, abs=0.5)


def test_annexb_rebuilds_the_stream_and_a_loss_spoils_less_than_everything():
    pytest.importorskip("av")
    packets = packets_of_clip()
    clean = rtp_stats.annexb(packets)
    assert clean.startswith(rtp_stats.START)
    effect = compare.loss_effect(packets, losses=(5.0,), ffmpeg="")
    assert effect["pictures"] >= 100
    row = effect["loss5"]
    assert row["psnr"] is not None and 0 <= row["spoiledPct"] <= 100


def test_camera_samples_give_cpu_memory_and_temperature():
    first = compare.parse_sample(
        "cpu  100 0 100 800 0 0 0 0 0 0\n0.50 0.40 0.30 1/40 99\nMemTotal: 51200 kB\nMemAvailable: 20480 kB\n"
        "48.5\nproc majestic 10 10"
    )
    last = compare.parse_sample(
        "cpu  200 0 200 1600 0 0 0 0 0 0\n0.70 0.40 0.30 1/40 99\nMemTotal: 51200 kB\nMemAvailable: 18432 kB\n"
        "52000\nproc majestic 60 10"
    )
    load = compare.camera_load([first, last])
    assert load == {
        "cpuPct": 20.0,
        "cpu_majestic": 5.0,
        "load": 0.6,
        "memFreeMb": 18.0,
        "memTotalMb": 50.0,
        "tempMaxC": 52.0,
    }


def test_push_commands_save_and_restore_the_cameras_own_setting():
    official = compare.push_command("official", "udp://192.168.1.5:5640")
    assert official.startswith("cp /etc/majestic.yaml /tmp/uh-compare.saved") and "192.168.1.5:5640" in official
    own = compare.push_command("uhyliant", "udp://192.168.1.5:5640")
    assert "json_cli -s .outgoing.server 'udp://192.168.1.5:5640'" in own
    for kind in compare.KINDS:
        with pytest.raises(ValueError):
            compare.push_command(kind, "udp://1.2.3.4:5640; reboot")
        assert "/tmp/uh-compare.saved" in compare.restore_command(kind)


def test_report_is_one_ukrainian_page_with_the_better_value_marked():
    a = {"label": "офіційна", "kind": "official", "latencyMs": 90, "video": {"kbps": 4000, "kbpsCv": 0.3}}
    b = {
        "label": "наша",
        "kind": "uhyliant",
        "latencyMs": 70,
        "video": {"kbps": 4100, "kbpsCv": 0.1},
        "release": {"BUILD_OPTION": "uhyliant", "UHYLIANT_VERSION": "0.1.0"},
    }
    page = compare.report([a, b])
    assert page.startswith("<!DOCTYPE html>") and 'lang="uk"' in page
    assert "<td class=best>70 мс</td>" in page and "<td class=best>0.1 </td>" in page
    assert "Процесор камери" not in page  # nothing measured = no row
    assert "0.1.0 uhyliant" in page


def test_measure_against_a_local_pusher(monkeypatch, tmp_path):
    """The whole «measure» path with a fake camera session: video pushed to the tool's port, samples, restore."""
    import socket
    import threading
    import time

    packets = packets_of_clip(seconds=2)
    commands = []

    class FakeSession:
        def run(self, command, timeout=15):
            commands.append(command)
            if command.startswith("cp /etc/majestic.yaml"):
                port = int(command.split("udp://", 1)[1].split(":", 1)[1].split("'", 1)[0])

                def push():
                    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                    for number, (_arrival, data) in enumerate(packets):
                        sock.sendto(data, ("127.0.0.1", port))
                        if number % 20 == 19:
                            time.sleep(0.002)  # a burst of ~400 datagrams overflows a CI runner's socket buffer
                    sock.close()

                threading.Thread(target=push).start()
            if command == compare.SAMPLE:
                return 0, "cpu  1 0 1 8 0 0 0\n0.1 0.1 0.1 1/1 1\nMemTotal: 1 kB\nMemAvailable: 1 kB"
            return 0, "BUILD_OPTION=lite" if "os-release" in command else ""

        def close(self):
            pass

    monkeypatch.setattr(compare, "connect", lambda host, kind, key=None: (FakeSession(), ""))
    monkeypatch.setattr(compare, "local_address", lambda host: "127.0.0.1")
    monkeypatch.setattr(compare, "ask_key_frame", lambda *a: compare.time.monotonic())
    monkeypatch.setattr(compare, "loss_effect", lambda packets, ffmpeg="": {"pictures": 1})
    out = tmp_path / "a.json"
    code = compare.main(
        ["measure", "--host", "127.0.0.1", "--kind", "official", "--seconds", "3", "--port", "56401", "--out", str(out)]
    )
    assert code == 0
    assert commands[-1].startswith("[ -f /tmp/uh-compare.saved ]")
    result = compare.json.loads(out.read_text(encoding="utf-8"))
    assert len(packets) * 0.97 <= result["video"]["packets"] <= len(packets), "a datagram may still drop on CI"
    assert result["release"] == {"BUILD_OPTION": "lite"}


def test_our_firmware_logs_in_with_the_station_key_and_never_makes_one():
    import station_ssh_key

    class Vault:
        available = True

        def __init__(self):
            self.data = {}

        def get(self, key):
            return self.data.get(key)

        def put(self, key, value):
            self.data[key] = bytes(value)

    empty = Vault()
    assert compare.station_key(empty) is None and empty.data == {}, "a new key would open no camera"
    vault = Vault()
    line = station_ssh_key.StationSshKey(vault).public_line()
    key = compare.station_key(vault)
    assert key is not None and line.split()[1] == key.get_base64()
