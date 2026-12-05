"""The virtual camera's parts that need no root: the recording as RTP, majestic's settings, ``cli``, the link.

The whole camera against the station's own modules: test_e2e.py (VCAM_HOST set, the camera running)."""

from __future__ import annotations

import random
import shutil
import subprocess
import sys

import pytest

from virtual_camera import impair, majestic, rootfs, video


def test_clip_splits_into_frames_starting_with_a_key_frame():
    clip = video.Clip()
    assert clip.codec == "h265" and len(clip.frames) > 30
    assert video.is_key(clip.frames[0], "h265")
    assert 500 < clip.kbps < 10000


def test_the_camera_sends_a_plain_picture_not_the_decode_probe():
    """Owner, 2026-12-05: a white rectangle flashed in the middle of the simulator's video every 0.5 s. The camera
    sent the station's decode-probe clip, whose timing square is on every 15th frame; it has its own clip now."""
    av = pytest.importorskip("av")
    from virtual_camera import e2e

    assert video.DEFAULT_CLIP.name == "flight.h265" and video.DEFAULT_CLIP == e2e.CLIP
    with av.open(str(video.DEFAULT_CLIP), format="hevc") as container:
        frames = list(container.decode(video=0))
    assert len(frames) >= 90
    assert not [i for i, f in enumerate(frames) if e2e.flat_white_middle(f)]
    # The check itself: the decode probe's square is found.
    with av.open(str(e2e.APP / "probe" / "decode-probe.h265"), format="hevc") as container:
        probe = [i for i, f in enumerate(container.decode(video=0)) if e2e.flat_white_middle(f)]
    assert probe[:2] == [7, 22]


def test_big_nal_units_become_fragments_that_join_back():
    nal = bytes([0x26, 0x01]) + bytes(range(256)) * 20  # an IDR slice (type 19)
    pieces = video.payload_pieces(nal, "h265", mtu=1000)
    assert len(pieces) > 1 and all(len(p) <= 1000 for p in pieces)
    assert all((p[0] >> 1) & 0x3F == 49 for p in pieces)
    assert pieces[0][2] & 0x80 and pieces[-1][2] & 0x40
    joined = bytes([(pieces[0][0] & 0x81) | (pieces[0][2] & 0x3F) << 1, pieces[0][1]])
    joined += b"".join(p[3:] for p in pieces)
    assert joined == nal


def test_h264_fragments():
    nal = bytes([0x65]) + bytes(3000)
    pieces = video.payload_pieces(nal, "h264", mtu=1400)
    assert all(p[0] & 0x1F == 28 and p[1] & 0x1F == 5 for p in pieces)
    assert bytes([0x65]) + b"".join(p[2:] for p in pieces) == nal


def test_rtp_header():
    packet = video.rtp_packet(b"x", 65535, 90000, True, 97, 1)
    assert packet[0] == 0x80 and packet[1] == 0x80 | 97 and packet[2:4] == b"\xff\xff"


def test_majestic_settings_round_trip_and_checks():
    config = majestic.default_config()
    assert majestic.parse(majestic.dump(config)) == config
    assert majestic.check({"video0": {"bitrate": 3000, "size": "1280x720", "fps": 60, "rcMode": "cbr"}}) == ""
    assert majestic.check({"video0": {"bitrate": 999999}}) == "video0.bitrate"
    assert majestic.check({"video0": {"size": "big"}}) == "video0.size"
    assert majestic.check({}) == "body"


def test_store_applies_saved_and_live(tmp_path):
    path = tmp_path / "majestic.yaml"
    path.write_text(majestic.dump(majestic.default_config()), encoding="utf-8")
    store = majestic.Store(path)
    store.apply({"video0": {"bitrate": 2500}})
    assert store.get("video0", "bitrate") == 2500
    assert majestic.parse(path.read_text(encoding="utf-8"))["video0"]["bitrate"] == 2500


def test_link_drops_about_the_set_share():
    link = impair.Link("test", loss=30, rng=random.Random(1))
    got = []
    for i in range(2000):
        link.send(got.append, i)
    assert 0.65 < len(got) / 2000 < 0.75
    assert link.dropped + link.passed == 2000


def test_link_delays():
    import time

    link = impair.Link("test", delay_ms=60)
    got = []
    start = time.monotonic()
    link.send(lambda: got.append(time.monotonic() - start))
    deadline = time.monotonic() + 2
    while not got and time.monotonic() < deadline:
        time.sleep(0.01)
    assert got and got[0] >= 0.055


@pytest.mark.skipif(sys.platform.startswith("win") or not shutil.which("sh"), reason="needs a POSIX shell")
def test_cli_gets_sets_and_deletes_like_openipc(tmp_path):
    yaml = tmp_path / "majestic.yaml"
    yaml.write_text(majestic.dump(majestic.default_config()), encoding="utf-8")
    script = rootfs.CLI.replace("F=/etc/majestic.yaml", f"F={yaml}")

    def cli(*args):
        done = subprocess.run(["sh", "-c", script, "cli", *args], capture_output=True, text=True)
        return done.returncode, done.stdout.strip()

    assert cli("-g", ".video0.codec") == (0, "h265")
    assert cli("-s", ".video0.bitrate", "3000")[0] == 0
    assert cli("-g", ".video0.bitrate") == (0, "3000")
    assert cli("-s", ".outgoing.server", "udp://10.0.0.5:5600")[0] == 0
    assert cli("-s", ".newsection.key", "v")[0] == 0
    assert cli("-g", ".newsection.key") == (0, "v")
    assert cli("-d", ".outgoing.server")[0] == 0
    assert cli("-g", ".outgoing.server")[0] == 1
    config = majestic.parse(yaml.read_text(encoding="utf-8"))
    assert config["video0"]["bitrate"] == 3000 and "server" not in config["outgoing"]


def test_console_commands_change_the_links():
    from virtual_camera.__main__ import command

    class Camera:
        video_link = impair.Link("відео")
        control_link = impair.Link("керування")

    camera = Camera()
    assert "5" in command(camera, "відео втрати 5 затримка 40 тремтіння 10")
    assert (camera.video_link.loss, camera.video_link.delay_ms, camera.video_link.jitter_ms) == (5, 40, 10)
    command(camera, "керування втрати 2,5")
    assert camera.control_link.loss == 2.5
    assert "Команди" in command(camera, "допомога")


def _drone_packets(drone, ticks=10):
    from virtual_camera import fakefc

    fc = fakefc.FakeFc.__new__(fakefc.FakeFc)  # no pty: only the packing
    fc.drone, fc.channels, fc._seq, fc._tick = drone, [1500, 1500, 1000, 1500, 2000], 0, 0
    return b"".join(b"".join(fc.packets(1000 + i * 100)) for i in range(ticks))


def test_fake_flight_controller_speaks_mavlink_that_pymavlink_reads():
    mavlink = pytest.importorskip("pymavlink.dialects.v20.ardupilotmega")
    from virtual_camera import fakefc

    drone = fakefc.Drone()
    drone.set("flight", True)
    for _ in range(200):
        drone.step(0.1)
    parser = mavlink.MAVLink(None)
    parser.robust_parsing = True
    got = {}
    for message in parser.parse_buffer(_drone_packets(drone)) or []:
        got[message.get_type()] = message
    for name in ("HEARTBEAT", "SYS_STATUS", "BATTERY_STATUS", "GPS_RAW_INT", "GLOBAL_POSITION_INT"):
        assert name in got, name
    for name in ("ATTITUDE", "VFR_HUD", "HOME_POSITION", "RC_CHANNELS"):
        assert name in got, name
    assert got["HEARTBEAT"].base_mode & 128 and got["HEARTBEAT"].autopilot == 3
    assert got["GPS_RAW_INT"].fix_type == 3 and got["GLOBAL_POSITION_INT"].relative_alt > 10000
    assert got["BATTERY_STATUS"].voltages[:5] == [got["BATTERY_STATUS"].voltages[0]] * 4 + [65535]
    assert got["HOME_POSITION"].latitude == int(fakefc.HOME[0] * 1e7)
    assert got["RC_CHANNELS"].chan5_raw == 2000


def test_fake_flight_controller_reads_the_agents_rc_override():
    from virtual_camera import fakefc

    mavlink = pytest.importorskip("pymavlink.dialects.v20.ardupilotmega")
    out = mavlink.MAVLink(None, srcSystem=255, srcComponent=190)
    data = b"junk" + out.rc_channels_override_encode(1, 1, 1500, 1600, 1000, 1500, 1800, 0, 0, 0, 1700).pack(out)
    packets, rest = fakefc.parse(data)
    assert rest == b"" and [p[0] for p in packets] == [fakefc.RC_OVERRIDE]
    fc = fakefc.FakeFc.__new__(fakefc.FakeFc)
    fc.channels, fc.frames, fc.last_at = [], 0, 0.0
    fc.take(*packets[0])
    assert fc.channels == [1500, 1600, 1000, 1500, 1800, 0, 0, 0, 1700] and fc.frames == 1


def test_fake_drone_scenarios():
    from virtual_camera import fakefc

    drone = fakefc.Drone()
    drone.set("flight", True)
    drone.set("battery", True)
    for _ in range(300):
        drone.step(0.1)
    assert drone.armed and drone.up > 50 and drone.cell() < fakefc.FULL_CELL - 0.1
    drone.set("far", True)
    for _ in range(3000):
        drone.step(0.1)
    assert drone.describe()["homeM"] > 2000
    drone.set("failsafe", True)
    assert drone.describe()["mode"] == "RTL"
    for _ in range(6000):
        drone.step(0.1)
        if not drone.armed:
            break
    assert not drone.armed and drone.up == 0 and drone.describe()["homeM"] <= 2
    drone.set("failsafe", False)
    drone.set("far", False)
    assert drone.armed
    for _ in range(300):
        drone.step(0.1)
    drone.set("disarm", True)
    for _ in range(200):
        drone.step(0.1)
    assert not drone.armed and drone.up == 0
    drone.set("noGps", True)
    assert not drone.gps_ok()


def test_scenarios_change_the_links_and_the_flight_controller(tmp_path):
    from virtual_camera import scenarios
    from virtual_camera.__main__ import command

    class Fc:
        def __init__(self):
            self.on = {}

        def set(self, key, on):
            self.on[key] = on

    class Camera:
        root = tmp_path
        video_link = impair.Link("відео")
        control_link = impair.Link("керування")
        fc = Fc()
        events = []

        def _event(self, kind, text):
            self.events.append(text)

    camera = Camera()
    camera.scenarios = scenarios.Scenarios(camera)
    assert "увімкнено" in command(camera, "сценарій flight")
    assert camera.fc.on == {"flight": True}
    command(camera, "сценарій videoLoss")
    command(camera, "сценарій delay")
    assert (camera.video_link.loss, camera.video_link.delay_ms, camera.control_link.delay_ms) == (5, 300, 300)
    command(camera, "сценарій outage")
    assert camera.video_link.loss == 100 and camera.control_link.loss == 100
    command(camera, "сценарій outage вимк")
    assert camera.video_link.loss == 5 and camera.control_link.loss == 0
    command(camera, "сценарій hot")
    assert rootfs.inside(tmp_path, rootfs.TEMP_FILE).read_text().strip() == "90"
    on = {s["key"] for s in camera.scenarios.describe() if s["on"]}
    assert on == {"flight", "videoLoss", "delay", "hot"}
    assert "вимкнено" in command(camera, "сценарій усі вимк")
    assert camera.video_link.loss == 0 and camera.fc.on["flight"] is False
    with pytest.raises(ValueError):
        command(camera, "сценарій немає")
