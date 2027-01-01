"""The virtual camera's parts that need no root: the recording as RTP, majestic's settings, ``cli``, the link.

The whole camera against the station's own modules: test_e2e.py (VCAM_HOST set, the camera running)."""

from __future__ import annotations

import random
import shutil
import subprocess
import sys
from types import SimpleNamespace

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


def test_an_empty_majestic_yaml_runs_on_the_defaults_and_keeps_only_changes(tmp_path):
    """The owner's SSC30KQ (official 2.6.12.05-lite, 2026-12-07): /etc/majestic.yaml is 0 bytes; majestic runs on its
    built-in defaults and saves only what differs from them."""
    path = tmp_path / "majestic.yaml"
    path.write_text("", encoding="utf-8")
    store = majestic.Store(path)
    assert store.saved() == {} and store.live == majestic.default_config()
    assert store.get("video0", "size") == "2560x1920" and store.get("fpv", "enabled") is False
    store.apply({"video0": {"size": "1280x720", "gopSize": 1.0}, "watchdog": {"enabled": True}})
    assert majestic.parse(path.read_text(encoding="utf-8")) == {"video0": {"size": "1280x720"}}
    store.apply({"video0": {"size": "2560x1920"}})
    assert path.read_text(encoding="utf-8") == "", "back at the defaults: an empty file again"
    assert majestic.known("video0", "size") and majestic.known("outgoing", "servers")
    assert not majestic.known("p2p", "enabled") and not majestic.known("system", "autoUpdate")
    schema = majestic.schema()
    assert schema["properties"]["video0"]["properties"]["size"]["default"] == "2560x1920"


def test_majestic_api_on_the_camera_itself_needs_no_login(tmp_path):
    """From 127.0.0.1 (the station's wget over SSH) config.json, the schema and /api/v1/set answer without a login;
    from the network they ask for one. /api/v1/set: 404 for a key majestic lacks, 400 for a bad value."""
    import json
    import urllib.error
    import urllib.request

    class Camera:
        http_auth = "all"
        night = False
        ip = "10.0.0.9"  # the camera's own address: 127.0.0.1 is then «on the camera»

        def __init__(self):
            (tmp_path / "majestic.yaml").write_text("", encoding="utf-8")
            self.store = majestic.Store(tmp_path / "majestic.yaml")

        def claimed(self):
            return True

        def login_matches(self, password):
            return False

        def note_http(self, *a):
            pass

        def video_running(self):
            return False

    camera = Camera()
    server = majestic.serve(camera, "127.0.0.1", 0)
    base = f"http://127.0.0.1:{server.server_address[1]}"
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def get(path):
        try:
            with opener.open(base + path, timeout=5) as r:
                return r.status, r.read().decode()
        except urllib.error.HTTPError as e:
            return e.code, ""

    try:
        code, text = get("/api/v1/config.json")
        assert code == 200 and json.loads(text)["video0"]["size"] == "2560x1920", "every key, the defaults too"
        code, text = get("/api/v1/config.schema.json")
        assert code == 200 and "properties" in json.loads(text)
        assert get("/api/v1/set?video0.size=1280x720")[0] == 200
        assert camera.store.get("video0", "size") == "1280x720"
        assert "size: 1280x720" in (tmp_path / "majestic.yaml").read_text(encoding="utf-8")
        assert get("/api/v1/set?p2p.enabled=false")[0] == 404
        assert get("/api/v1/set?video0.bitrate=999999")[0] == 400
        camera.ip = "127.0.0.1"  # a camera AT 127.0.0.1: these requests come from the network side
        assert get("/api/v1/config.json")[0] == 401
    finally:
        server.shutdown()
        server.server_close()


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
    assert cli("-g", ".video0")[0] == 0 and "bitrate: 3000" in cli("-g", ".video0")[1]


@pytest.mark.skipif(sys.platform.startswith("win") or not shutil.which("sh"), reason="needs a POSIX shell")
def test_cli_on_an_empty_majestic_yaml_like_yaml_cli_0_0_4(tmp_path):
    """The owner's SSC30KQ: /etc/majestic.yaml 0 bytes; ``cli -g .video0`` / ``.outgoing`` / ``.system`` exit 1 with
    nothing printed."""
    yaml = tmp_path / "majestic.yaml"
    yaml.write_text("", encoding="utf-8")
    script = rootfs.CLI.replace("F=/etc/majestic.yaml", f"F={yaml}")

    def cli(*args):
        done = subprocess.run(["sh", "-c", script, "cli", *args], capture_output=True, text=True)
        return done.returncode, done.stdout.strip()

    for key in (".video0", ".outgoing", ".system", ".video0.size"):
        assert cli("-g", key) == (1, ""), key
    code, text = cli("--help")
    assert code == 0 and text.startswith("yaml-cli v0.0.4")
    assert cli("-s", ".video0.size", "1280x720")[0] == 0
    assert cli("-g", ".video0.size") == (0, "1280x720")
    other = tmp_path / "other.yaml"
    assert cli("-i", str(other), "-s", ".a.b", "1")[0] == 0 and "  b: 1" in other.read_text()
    assert cli("-d", ".video0")[0] == 0 and yaml.read_text().strip() == ""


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


def test_first_setup_page_like_the_official_firmware(tmp_path):
    """No factory password (official OpenIPC 2026-12+): every page but /metrics sends to /setup.html until a person
    saves a password there; /metrics names chip and sensor."""
    import urllib.error
    import urllib.parse
    import urllib.request

    class Camera:
        http_auth = "writes"
        night = False

        def __init__(self):
            self.password = ""
            self.store = majestic.Store(tmp_path / "majestic.yaml")
            self.store.apply(majestic.default_config())

        def claimed(self):
            return bool(self.password)

        def claim(self, password, ssh_key=""):
            if self.password:
                return False
            self.password = password
            return True

        def login_matches(self, password):
            return password == self.password

        def note_http(self, *a):
            pass

        def video_running(self):
            return False

    camera = Camera()
    server = majestic.serve(camera, "127.0.0.1", 0)
    base = f"http://127.0.0.1:{server.server_address[1]}"

    class Stay(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *a, **k):
            return None

    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), Stay)

    def status(path, form=None):
        data = urllib.parse.urlencode(form).encode() if form is not None else None
        try:
            with opener.open(urllib.request.Request(base + path, data=data), timeout=5) as r:
                return r.status, r.headers.get("Location"), r.read().decode()
        except urllib.error.HTTPError as e:
            return e.code, e.headers.get("Location"), ""

    try:
        assert status("/")[:2] == (302, "/setup.html")
        assert status("/api/v1/config.json")[:2] == (302, "/setup.html")
        assert status("/setup.html")[0] == 200
        code, _, text = status("/metrics")
        assert code == 200 and 'nodename="ssc30kq-imx335"' in text
        assert status("/setup", {"password": "abcdefgh", "password2": "abcdefgh"})[0] == 400, "licence not accepted"
        assert status("/setup", {"accept": "1", "password": "short", "password2": "short"})[0] == 400
        assert status("/setup", {"accept": "1", "password": "abcdefgh", "password2": "abcdefgh"})[:2] == (302, "/")
        assert camera.password == "abcdefgh"
        assert status("/")[0] == 200 and status("/setup.html")[0] == 404
    finally:
        server.shutdown()
        server.server_close()


def test_u_boot_settings_survive_like_the_camera_s():
    script = rootfs.FW_PRINTENV + rootfs.FW_SETENV
    assert rootfs.UBOOT_ENV in script and '"$1" = -n' in rootfs.FW_PRINTENV
    env = rootfs.uboot_env("02:00:00:00:00:01")
    assert "ethaddr=02:00:00:00:00:01" in env and "\nsoc=ssc30kq\n" in env and "\nsensor=imx335\n" in env
    assert "kernsize=0x200000" in env and "rootmtd=8192k" in env, "the split NOR layout of the real camera"
    assert "files[UBOOT_ENV] = uboot_env(mac)" in __import__("inspect").getsource(rootfs.build)
    assert "/usr/sbin/fw_setenv" in rootfs.scripts("02:00:00:00:00:01")


def test_majestic_keeps_outgoing_servers_as_a_list():
    # majestic 2026-08+: every destination is an entry of outgoing.servers; no section = publishes nowhere.
    assert "outgoing" not in majestic.default_config()
    text = "system:\n  webAdmin: enabled\noutgoing:\n  servers:\n    - udp://10.0.0.5:5600\n"
    config = majestic.parse(text)
    assert config["outgoing"]["servers"] == ["udp://10.0.0.5:5600"]
    assert majestic.parse(majestic.dump(config)) == config


# --- our own firmware («uhyliant» mode) -----------------------------------------------------------------------
POSIX = pytest.mark.skipif(sys.platform.startswith("win") or not shutil.which("sh"), reason="needs a POSIX shell")


def _json_cli(path):
    def run(*args):
        done = subprocess.run(["sh", "-c", rootfs.JSON_CLI, "json_cli", *args, "-i", str(path)], capture_output=True)
        return done.returncode, done.stdout.decode().strip()

    return run


@POSIX
def test_json_cli_gets_and_sets_like_our_image_s(tmp_path):
    import json

    from virtual_camera import waybeam

    path = tmp_path / "waybeam.json"
    path.write_text(waybeam.dump(waybeam.default_config()), encoding="utf-8")
    cli = _json_cli(path)
    assert cli("-g", ".outgoing.enabled") == (0, "false")
    assert cli("-g", ".video0.size") == (0, '"1280x720"')
    assert cli("-g", ".video0.nothing")[0] == 1 and cli("-g", ".nothing.at")[0] == 1
    assert cli("-s", ".outgoing.server", "udp://192.168.1.5:5600")[0] == 0, "a plain string"
    assert cli("-s", ".outgoing.enabled", "true")[0] == 0
    assert cli("-s", ".video0.bitrate", "3000")[0] == 0
    assert cli("-s", ".video0.note", 'say "hi" \\ there')[0] == 0
    assert cli("-s", ".new.key", "1.5")[0] == 0
    config = json.loads(path.read_text(encoding="utf-8"))
    assert config["outgoing"] == dict(
        waybeam.default_config()["outgoing"], enabled=True, server="udp://192.168.1.5:5600"
    )
    assert config["video0"]["bitrate"] == 3000 and config["video0"]["note"] == 'say "hi" \\ there'
    assert config["new"] == {"key": 1.5}
    assert waybeam.target(config) == ("192.168.1.5", 5600)
    # S01uhforget's own two lines: the station's address gone at every power-on.
    assert cli("-s", ".outgoing.enabled", "false")[0] == 0 and cli("-s", ".outgoing.server", '""')[0] == 0
    config = json.loads(path.read_text(encoding="utf-8"))
    assert config["outgoing"] == waybeam.default_config()["outgoing"] and waybeam.target(config) is None
    assert path.read_text(encoding="utf-8") == waybeam.dump(config), "the layout stays json.dumps(indent=2)"
    assert _json_cli(tmp_path / "missing.json")("-g", ".a.b")[0] == 1


@POSIX
def test_first_boot_of_our_image_takes_the_key_and_id_from_u_boot(tmp_path):
    env = tmp_path / "uboot.env"
    env.write_text("ethaddr=02:00:00:00:00:01\nuh_keys=ssh-ed25519 AAAA one;ssh-ed25519 BBBB two\nuh_id=cam-01\n")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for name, text in (("fw_printenv", rootfs.FW_PRINTENV), ("fw_setenv", rootfs.FW_SETENV)):
        (bin_dir / name).write_text(text.replace(rootfs.UBOOT_ENV, str(env)))
        (bin_dir / name).chmod(0o755)
    root = tmp_path / "root"
    script = rootfs.S02UHFIRSTBOOT.replace("/root/.ssh", f"{root}/.ssh").replace("/etc/uhyliant-id", f"{tmp_path}/id")
    import os

    path = f"{bin_dir}:{os.environ.get('PATH', '')}"
    done = subprocess.run(["sh", "-c", script, "S02uhfirstboot", "start"], env=dict(os.environ, PATH=path))
    assert done.returncode == 0
    assert (root / ".ssh/authorized_keys").read_text() == "ssh-ed25519 AAAA one\nssh-ed25519 BBBB two\n"
    assert (tmp_path / "id").read_text().strip() == "cam-01"
    assert env.read_text() == "ethaddr=02:00:00:00:00:01\n", "both deleted from U-Boot's settings"
    subprocess.run(["sh", "-c", script, "S02uhfirstboot", "start"], env=dict(os.environ, PATH=path))
    assert (root / ".ssh/authorized_keys").read_text().count("ssh-ed25519") == 2, "later starts change nothing"


def test_the_flashed_package_says_which_firmware_the_camera_gets():
    from virtual_camera import firmware

    assert firmware.kind_of(firmware.PACKAGE) == firmware.OFFICIAL
    assert firmware.kind_of(firmware.PACKAGE_OWN) == firmware.OURS
    assert firmware.kind_of(b"not a package") == firmware.OFFICIAL
    assert firmware.PACKAGE_OWN != firmware.PACKAGE and firmware.build(firmware.OURS) == firmware.PACKAGE_OWN
    own = firmware.info(firmware.OURS)
    assert own["path"] == "/vcam/firmware-uhyliant.tgz" and firmware.package(firmware.OURS) == firmware.PACKAGE_OWN
    assert firmware.info()["path"] == "/vcam/firmware.tgz"
    import sys as _sys

    _sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[2] / "src" / "app"))
    import nor_layout

    kernel, _ = nor_layout.unpack_firmware(firmware.PACKAGE_OWN, "ssc30kq")
    assert b"Linux-virtual-uhyliant" in kernel[:64], "the station's own package check takes it"


class _CopiesCamera:
    """What camera.Copies needs of the virtual camera."""

    def __init__(self, tmp_path):
        self.state, self.root, self.firmware = tmp_path, tmp_path / "rootfs", "uhyliant"
        self.booted_at, self.flashes, self.events, self.agent = 0.0, 0, [], 1
        for folder in ("etc/vcam", "tmp"):
            (self.root / folder).mkdir(parents=True)

    def _agent_pid(self):
        return self.agent

    def _event(self, kind, text):
        self.events.append(text)


def test_two_copies_the_trial_is_confirmed_or_the_camera_goes_back(tmp_path):
    import time

    from virtual_camera import firmware
    from virtual_camera.camera import Copies

    camera = _CopiesCamera(tmp_path)
    copies = Copies(camera)
    said = camera.root / "etc/vcam/copies"
    assert not copies.offered and firmware.has_copies(firmware.package(firmware.OURS, True))
    copies.command("так")
    copies.command("версія", "0.0-virtual")
    assert (
        "able=0" in said.read_text() and "UHYLIANT_VERSION=0.0-virtual" in (camera.root / "etc/os-release").read_text()
    )
    assert copies.take("probe") and copies.now["asked"] and not copies.take("reboot")
    for bad in (False, True):
        copies.set(version="0.0-virtual", bad=bad)
        assert copies.take("copies /tmp/x.tgz") and copies.version == "", "the new image runs now"
        camera.booted_at = time.time() - 30
        assert copies.judge() is bad
        if not bad:
            assert "waits=station" in said.read_text(), "nobody noted the arm state yet"
            (camera.root / "tmp/uh_station").write_text("at=5\narmed=0\n")
            assert not copies.judge() and "state=ok" in said.read_text()
    assert "state=trial" in said.read_text(), "the new copy still answers: «failed» is said after the restart only"
    copies.tell()  # the restart (VirtualCamera._place_copies)
    assert "state=failed" in said.read_text() and "why=video" in said.read_text() and copies.version == "0.0-virtual"
    assert Copies(camera).now == copies.now, "kept over a restart of this program"
    copies.command("ні")
    assert "able=1" in said.read_text() and "layout=one" in said.read_text()


def test_the_loader_s_answer_is_in_the_command_line_after_the_next_start(tmp_path):
    """The mounts stay from one start to the next: the line is written anew at each (e2e «two-copies», 2026-12-23)."""
    from virtual_camera import camera as vcam

    one = SimpleNamespace(root=tmp_path, copies=SimpleNamespace(now={"asked": False}), _mounts=["mounted already"])
    one._write_cmdline = lambda: vcam.VirtualCamera._write_cmdline(one)
    line = rootfs.inside(tmp_path, rootfs.CMDLINE_FILE)
    vcam.VirtualCamera._mount_all(one)
    assert line.read_text(encoding="utf-8") == rootfs.CMDLINE + "\n"
    one.copies.now["asked"] = True
    vcam.VirtualCamera._mount_all(one)
    assert line.read_text(encoding="utf-8").endswith(" uhprobe=ok\n")


@POSIX
def test_uhupgrade_s_stand_in_says_the_real_one_s_words(tmp_path):
    said, flag = tmp_path / "copies", tmp_path / "power"
    script = rootfs.UHUPGRADE.replace(rootfs.COPIES, str(said)).replace(rootfs.POWER_FLAG, str(flag))
    script = script.replace("/bin/busybox date", "date").replace("/proc/cmdline", str(tmp_path / "cmdline"))
    script = script.replace("sleep 1", ":")
    tool, package = tmp_path / "uhupgrade", tmp_path / "p.tgz"
    tool.write_text(script)
    from virtual_camera import firmware

    package.write_bytes(firmware.PACKAGE_COPIES)

    def run(*args):
        flag.unlink(missing_ok=True)
        done = subprocess.run(["sh", str(tool), *args], capture_output=True, text=True)
        return done.returncode, done.stdout, flag.read_text().strip() if flag.exists() else ""

    said.write_text("layout=one\nstarted=0\nable=1\nwhy=its loader\n")
    (tmp_path / "cmdline").write_text("root=x\n")
    assert "layout=one" in run("status")[1] and "up=" in run("status")[1]
    assert run("install", str(package)) == (1, "uhu: error=cannot its loader; nothing was written\n", "")
    said.write_text("layout=one\nstarted=0\nable=0\n")
    assert run("install", str(package))[1:] == ("uhu: done=probe\n", "probe")
    (tmp_path / "cmdline").write_text("root=x uhprobe=ok\n")
    code, out, power = run("install", str(package))
    assert code == 0 and "uhu: step=write percent=50" in out and out.endswith("uhu: done=reboot\n")
    assert power == f"copies {package}"
    said.write_text("layout=ab\nstate=ok\nstarted=0\n")
    assert run("sysupgrade", f"--archive={package}", "-z")[2] == f"copies {package}", "an older station's update"
    assert run("leave")[2] == "one-copy"
    said.write_text("layout=ab\nstate=trial\nstarted=0\n")
    assert run("install", str(package))[1].startswith("uhu: error=trial") and run("leave")[0] == 1


def test_our_image_s_os_release_is_taken_only_from_a_virtual_camera():
    import sys as _sys

    _sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[2] / "src" / "app"))
    import firmware_pin
    import own_firmware

    text = rootfs.os_release(rootfs.OURS)
    assert "BUILD_OPTION=uhyliant" in text and "UHYLIANT_VERSION=0.1-virtual" in text
    assert own_firmware.is_ours(firmware_pin.parse_release(text))
    assert firmware_pin.release_ok(text, virtual=True) and not firmware_pin.release_ok(text)
    assert not own_firmware.is_ours(firmware_pin.parse_release(rootfs.os_release()))
    assert not firmware_pin.release_ok(rootfs.os_release(), virtual=True), "the official build: only flashed over"


def test_our_image_has_waybeam_and_our_parts_and_no_majestic():
    ours = rootfs.scripts("02:00:00:00:00:01", rootfs.OURS)
    for path in (
        "/usr/bin/json_cli",
        "/usr/bin/waybeam",
        "/usr/bin/uhguard",
        "/etc/init.d/S00uhfc",
        "/etc/init.d/S01uhforget",
        "/etc/init.d/S02uhfirstboot",
        "/etc/init.d/S94uhfc",
        "/etc/init.d/S95waybeam",
        "/usr/sbin/fw_setenv",
        "/usr/bin/ipcinfo",
    ):
        assert path in ours, path
    assert not {"/usr/bin/majestic", "/etc/init.d/S95majestic", "/usr/bin/cli"} & set(ours)
    assert "/usr/bin/majestic" in rootfs.scripts("02:00:00:00:00:01")
    assert "/usr/bin/uhagent --scan-fc --hold" in ours["/etc/init.d/S00uhfc"]
    forget = ours["/etc/init.d/S01uhforget"]
    assert "json_cli -s .outgoing.enabled false -i /etc/waybeam.json" in forget
    assert "json_cli -s .outgoing.server '\"\"' -i /etc/waybeam.json" in forget
    assert 'echo "flash $archive"' in rootfs.SYSUPGRADE
    assert 'echo "update $archive"' in rootfs.SYSUPGRADE, "without -n: an update, the overlay kept"


def test_waybeam_api_sets_live_values_and_refuses_bad_ones(tmp_path):
    import json
    import urllib.error
    import urllib.request

    from virtual_camera import waybeam

    path = tmp_path / "waybeam.json"
    path.write_text(waybeam.dump(waybeam.default_config()), encoding="utf-8")

    flag = tmp_path / "waybeam-started"

    class Camera:
        encoder = waybeam.Encoder(path, start_flag=flag)
        idr = 0

        def note_http(self, *a):
            pass

        def request_idr(self):
            Camera.idr += 1

    camera = Camera()
    server = waybeam.serve(camera, "127.0.0.1", 0)
    base = f"http://127.0.0.1:{server.server_address[1]}"
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def get(p):
        try:
            with opener.open(base + p, timeout=5) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    try:
        assert get("/api/v1/set?video0.bitrate=3000") == (200, {"ok": True, "key": "video0.bitrate", "value": 3000})
        assert get("/api/v1/get?video0.bitrate")[1]["value"] == 3000
        assert get("/api/v1/set?video0.fps=30")[0] == 200 and camera.encoder.snapshot()["video0"]["fps"] == 30
        assert get("/api/v1/fps/live")[1]["data"]["fps"] == 30
        camera.encoder.sensor_fps = lambda: 25  # a sensor mode of 25: 60 asked, kept as asked, 25 delivered
        assert get("/api/v1/set?video0.fps=60")[0] == 200 and get("/api/v1/get?video0.fps")[1]["value"] == 60
        assert get("/api/v1/fps/live")[1]["data"]["fps"] == 25
        with opener.open(base + "/metrics/isp", timeout=5) as r:
            assert "isp_fps 25" in r.read().decode()
        assert get("/api/v1/set?video0.bitrate=999999")[0] == 409
        assert get("/api/v1/set?video0.size=big")[0] == 409
        assert get("/api/v1/set?video0.nothing=1")[0] == 409
        assert get("/request/idr") == (200, {"ok": True}) and Camera.idr == 1
        assert json.loads(path.read_text())["video0"]["bitrate"] == 3000, "saved like the real one (/api/v1/set)"
        # The video's address: live (the socket re-pointed), saved, no restart; several keys at once.
        server_url = "/api/v1/set?outgoing.server=udp%3A%2F%2F192.0.2.7%3A5600&outgoing.enabled=true"
        status, answer = get(server_url)
        assert status == 200 and "reinit_pending" not in answer.get("data", {})
        assert camera.encoder.target() == ("192.0.2.7", 5600) and not flag.exists()
        assert json.loads(path.read_text())["outgoing"] == dict(
            waybeam.default_config()["outgoing"], enabled=True, server="udp://192.0.2.7:5600"
        )
        assert get("/api/v1/set?outgoing.server=udp%3A%2F%2Fx%3B%20reboot%3A5600")[0] == 409
        # A key outside Waybeam's live groups: it starts itself again, even for the same value.
        status, answer = get("/api/v1/set?video0.size=1280x720")
        assert status == 200 and answer["data"]["reinit_pending"] is True and flag.exists()
        camera.encoder.reload()
        assert camera.encoder.snapshot()["video0"]["bitrate"] == 3000 and camera.encoder.target() == ("192.0.2.7", 5600)
    finally:
        server.shutdown()
        server.server_close()


def test_pip_stand_in_keeps_settings_and_reports_the_usb_camera(tmp_path):
    from virtual_camera import waybeam

    usb = {"kind": ""}
    path = tmp_path / "uhpip.conf"
    pip = waybeam.Pip(path, lambda: usb["kind"])
    status = pip.status()
    assert (status["enabled"], status["swap"], status["size"]) == (True, False, 30)
    assert status["usb"]["present"] is False and status["error"] == "no-usb" and status["active"] is False

    assert pip.apply("enabled=0&size=45&corner=bl")[0] == 200
    again = waybeam.Pip(path, lambda: usb["kind"]).status()
    assert (again["enabled"], again["size"], again["corner"]) == (False, 45, "bl")
    assert pip.apply("corner=middle")[0] == 400

    assert pip.apply("swap=toggle")[1]["swap"] is True
    assert pip.apply("size=99")[0] == 400
    assert pip.status()["size"] == 45

    usb["kind"] = "yuyv"
    pip.apply("enabled=1")
    status = pip.status()
    assert status["active"] is True and status["fps"] == 10.0 and status["usb"]["supported"] is True

    usb["kind"] = "h264"
    status = pip.status()
    assert status["usb"]["present"] is True and status["usb"]["supported"] is False
    assert status["error"] == "format" and status["active"] is False


OLD_ZONE_CONF = ("enabled=1", "size=15", "zoom=80", "place=free", "wx=100", "wy=700")


def test_zone_stand_in_keeps_settings_stays_put_flush_and_yields_to_the_usb_picture(tmp_path):
    from virtual_camera import waybeam

    usb = {"kind": ""}
    pip = waybeam.Pip(tmp_path / "uhpip.conf", lambda: usb["kind"])
    zone = waybeam.Zone(tmp_path / "uhzone.conf", pip)
    st = zone.status()
    assert st["enabled"] is False and st["active"] is False and st["error"] == ""
    st = zone.apply("enabled=1&zoom=60&size=25")[1]
    assert st["error"] == "no-target" and st["active"] is False
    assert waybeam.Zone(tmp_path / "uhzone.conf", pip).status()["zoom"] == 60  # kept
    st = zone.apply("x=2000&y=3000&vx=100&vy=-50")[1]
    assert st["active"] is True and st["target"] is True and zone.target == (2000, 3000, 100, -50)
    fw, fh = st["frame"]
    x, y, w, h = st["win"]
    assert (x + w, y + h) == (fw, fh)  # bottom-right, flush against both edges (Uhiles 0.2.17)
    assert st["native"] == 2592 * 10 // w and st["crop"][2] == 2592 * 10 // 60 // 2 * 2
    # the target in the bottom-right corner: the window stays where the pilot put it (owner 2026-12-10)
    st = zone.apply("x=9500&y=9300")[1]
    assert st["win"][:2] == [x, y]
    assert zone.apply("place=tl")[1]["win"][:2] == [0, 0]
    # corners only (owner 2026-12-10): an older station's dragged place goes to the nearest corner
    st = zone.apply("place=free&wx=740&wy=5")[1]
    assert st["place"] == "tr" and st["win"][:2] == [fw - w, 0]
    # size 20–50 %, ×2–×6: out of range is clamped
    assert zone.apply("zoom=99")[1]["zoom"] == 60 and zone.apply("x=20000")[0] == 400
    assert zone.apply("size=15")[1]["size"] == 20
    zone.apply("size=25")
    saved = (tmp_path / "uhzone.conf").read_text().splitlines()
    assert not any(line.startswith(("x=", "y=", "vx=")) for line in saved)  # the target is never saved
    # swapped, the main picture is capped at the sensor's own detail
    assert zone.apply("swap=1&zoom=60")[1]["zoomNow"] == 2592 * 10 // 1280
    # the USB picture wins: swapped it takes the second scaler
    usb["kind"] = "yuyv"
    pip.apply("enabled=1&swap=1")
    assert zone.status()["error"] == "usb-swap" and zone.status()["active"] is False
    pip.apply("swap=0")
    assert zone.status()["usb"] is True and zone.status()["active"] is True
    zone.fail = "usb-priority"
    assert zone.status()["error"] == "usb-priority"
    assert zone.apply("off=1")[1]["target"] is False
    # an older camera's conf: into the new ranges
    (tmp_path / "old.conf").write_text("".join(f"{line}\n" for line in OLD_ZONE_CONF))
    old = waybeam.Zone(tmp_path / "old.conf", pip).settings
    assert (old["size"], old["zoom"], old["place"]) == (20, 60, "bl")


def test_zone_stand_in_takes_the_captures_place_without_an_roi(tmp_path):
    """Uhiles 2.1.29+ (owner 2026-12-16): ``pt=1&x&y`` = the capture's place with the window off; ``pt=0`` / ``off=1`` =
    none. Uhiles 2.1.31+: no encoder ROI there (it made the frame grainy and froze the rest, E3822A 2026-12-16)."""
    from virtual_camera import waybeam

    zone = waybeam.Zone(tmp_path / "uhzone.conf")
    code, st = zone.apply("pt=1&x=3000&y=7000")
    assert code == 200 and st["pt"] == [3000, 7000] and st["roiOn"] is False and st["enabled"] is False
    assert st["roi"] == 0
    assert zone.target is None and zone.targets == 0, "a place is no window target"
    assert zone.apply("off=1")[1]["pt"] is None
    zone.apply("pt=1&x=100&y=200")
    st = zone.apply("pt=0")[1]
    assert st["pt"] is None and st["roiOn"] is False
    assert zone.apply("pt=2")[0] == 400


def test_zone_takes_the_agents_fast_path_on_udp(tmp_path):
    """uh_zone's UDP 127.0.0.1:5771 (the agent's type 6): the same query text; each target noted with its arrival."""
    import socket
    import time

    from virtual_camera import waybeam

    zone = waybeam.Zone(tmp_path / "uhzone.conf")
    zone.apply("enabled=1")
    probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    probe.bind(("127.0.0.1", 0))
    addr = probe.getsockname()
    probe.close()
    udp = waybeam.ZoneUdp(zone, addr)
    try:
        sender = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sender.sendto(b"x=1234&y=4321&vx=10&vy=-5", addr)
        end = time.monotonic() + 2
        while zone.target is None and time.monotonic() < end:
            time.sleep(0.01)
        assert zone.target == (1234, 4321, 10, -5) and zone.status()["active"] is True
        zone.apply("x=2000&y=2000")
        assert [a[1:] for a in zone.log()] == [["udp", 1234, 4321], ["http", 2000, 2000]]
        sender.sendto(b"off=1", addr)
        end = time.monotonic() + 2
        while zone.target is not None and time.monotonic() < end:
            time.sleep(0.01)
        assert zone.target is None
    finally:
        udp.close()


def test_fake_betaflight_answers_only_identity_questions():
    import sys as _sys

    _sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[2] / "src" / "app"))
    import fc_link
    from virtual_camera import fakefc

    bf = fakefc.FakeBetaflight.__new__(fakefc.FakeBetaflight)  # no pty: only the answers
    bf.asked = 0
    ask = bytes(int(x, 8) for x in fc_link.MSP_ASK.split("\\")[1:])
    reply = bf.answer(b"\x00" + ask + b"$M<\x00\x6c\x6c")  # «which FC?» + an attitude question it ignores
    assert fc_link.identify(reply) == {"protocol": "MSP", "detail": "Betaflight"} and bf.asked == 1
    assert fc_link.identify(fakefc.garbled(reply)) is None, "at the wrong speed it is garbage"


def test_waybeam_tells_its_intra_refresh_like_the_real_one():
    """GET /api/v1/intra/status: off by Waybeam's own default; our image's «uhyliant» = a 0.5 s wave (720p60: one row a
    frame, 23 frames); the station's camera_refresh reads it."""
    import sys as _sys

    _sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[2] / "src" / "app"))
    import camera_refresh

    from virtual_camera import waybeam

    config = waybeam.default_config()
    assert config["video0"]["resilience"] == "uhyliant", "our image's own (firmware post-build.sh)"
    config["video0"]["resilience"] = "off"  # Waybeam's own default
    assert camera_refresh.wave_frames(waybeam.intra_status(config)) is None
    config["video0"]["resilience"] = "uhyliant"
    assert camera_refresh.wave_frames(waybeam.intra_status(config)) == 23
    config["video0"].update(fps=30, size="960x540")
    assert camera_refresh.wave_frames(waybeam.intra_status(config)) == 9  # 17 rows, 2 a frame


def test_picture_stand_in_keeps_settings_like_uh_picture(tmp_path):
    from virtual_camera import waybeam

    pic = waybeam.Picture(tmp_path / "uhpicture.conf", tmp_path / "uhflicker.conf")
    st = pic.status()
    assert st["brightness"] == {"v": 50, "max": 100, "auto": True} and st["nr3d"] == {"on": True, "auto": True}
    assert pic.apply("brightness=60&nr3d=off&mirror=1")[0] == 200, "unknown keys (mirror) change nothing"
    assert pic.apply("saturation=128")[0] == 400 and pic.apply("wdr=2")[0] == 400
    again = waybeam.Picture(tmp_path / "uhpicture.conf", tmp_path / "uhflicker.conf")
    assert again.status()["brightness"] == {"v": 60, "max": 100, "auto": False}
    assert again.status()["nr3d"] == {"on": False, "auto": False}
    assert again.apply("brightness=auto")[1]["brightness"]["auto"] is True
    # Night mode's black and white (image v0.2.13+): colour by default, kept like the rest.
    assert st["mono"] == {"on": False, "auto": True} and again.apply("mono=on")[1]["mono"] == {
        "on": True,
        "auto": False,
    }
    assert pic.flicker("")[1]["hz"] == "50" and pic.flicker("hz=60")[1]["hz"] == "60"
    assert pic.flicker("hz=55")[0] == 400
    assert waybeam.Picture(tmp_path / "uhpicture.conf", tmp_path / "uhflicker.conf").flicker("")[1]["hz"] == "60"
    encoder = waybeam.Encoder(tmp_path / "waybeam.json")
    assert encoder.get("isp.shutterMaxUs")[1]["data"]["value"] == 0, "Waybeam's built-in: the camera's own"
    assert encoder.set("isp.shutterMaxUs", "2000")[0] == 200
    assert encoder.get("isp.shutterMaxUs")[1]["data"]["value"] == 2000


def test_our_image_sends_the_microphone_tone_in_the_video_stream():
    """Our image 0.2.8+ (owner, 2026-12-09): Opus every 20 ms as RTP type 98 to the video's own destination."""
    import time

    from virtual_camera import rtsp, waybeam

    class Link:
        def __init__(self):
            self.sent = []

        def send(self, send, data, *args):
            self.sent.append((data, args))

    assert waybeam.default_config()["audio"]["enabled"] is True
    assert waybeam.default_config()["outgoing"]["audioPort"] == 0
    packets = rtsp.tone_packets()
    assert 290 <= len(packets) <= 310 and all(0 < len(p) < 200 for p in packets)  # 6 s of ≈24 kbit/s Opus
    quiet = packets[150:]  # beeps 2 s, then the board's empty input: DTX (Uhiles 0.2.15)
    assert sum(1 for p in quiet if len(p) <= 2) > 0.8 * len(quiet), "most of the quiet part is DTX, never sent"
    link, on = Link(), [True]
    streamer = rtsp.AudioStreamer(link, lambda: ("127.0.0.1", 5600), lambda: on[0])
    streamer.start()
    time.sleep(0.25)
    on[0] = False  # audio.mute / no audio: nothing goes out
    time.sleep(0.1)
    count = len(link.sent)
    time.sleep(0.1)
    streamer.stop()
    assert 6 <= count == len(link.sent)
    first, second = link.sent[0][0], link.sent[1][0]
    assert first[1] == 98 and first[0] >> 6 == 2 and link.sent[0][1] == (("127.0.0.1", 5600),)
    assert int.from_bytes(second[4:8], "big") - int.from_bytes(first[4:8], "big") == 960


def test_silence_is_not_sent_and_its_time_still_passes():
    """Uhiles 0.2.15 (owner 2026-12-10: «вимикається сам і вмикається сам, якщо є звук»): an Opus DTX frame (2 bytes
    or less) never goes out; the next real one carries the RTP time of its own place and the next sequence number."""
    import time

    from virtual_camera import rtsp

    class Link:
        def __init__(self):
            self.sent = []

        def send(self, send, data, *args):
            self.sent.append(data)

    link = Link()
    clip = [b"A" * 40, b"", b"", b"", b"B" * 40]
    streamer = rtsp.AudioStreamer(link, lambda: ("127.0.0.1", 5600), lambda: True, packets=clip)
    streamer.start()
    time.sleep(0.35)
    streamer.stop()
    assert len(link.sent) >= 4 and all(len(d) == 12 + 40 for d in link.sent), "no DTX frame on the link"
    seqs = [int.from_bytes(d[2:4], "big") for d in link.sent]
    stamps = [int.from_bytes(d[4:8], "big") for d in link.sent]
    assert seqs == list(range(seqs[0], seqs[0] + len(seqs))), "the sequence stays unbroken: no loss for the station"
    steps = {b - a for a, b in zip(stamps, stamps[1:])}
    assert steps <= {960 * 4, 960}, steps
    after_quiet = [b - a for a, b, d in zip(stamps, stamps[1:], link.sent[1:]) if d[12:13] == b"B"]
    assert after_quiet and set(after_quiet) == {960 * 4}, "the sound after the silence sits at its own time"


def test_waybeam_never_runs_under_its_floor(tmp_path):
    """Waybeam's VENC_BITRATE_MIN_KBPS: 1000 on an image up to v0.2.10, 64 named in venc-min-kbps from v0.2.11; an
    encoder that refuses a lower rate makes our Waybeam run at 1000 and say so in /tmp/uhvenc-floor."""
    from virtual_camera import waybeam

    path = tmp_path / "waybeam.json"
    path.write_text(waybeam.dump(waybeam.default_config()))
    floor, seen = tmp_path / "venc-min-kbps", tmp_path / "uhvenc-floor"
    old = waybeam.Encoder(path, floor_file=floor, seen_file=seen)
    assert old.set("video0.bitrate", "512")[0] == 200
    assert old.get("video0.bitrate")[1]["value"] == 512 and old.running_kbps() == 1000, "an older image: 1000"
    floor.write_text("64\n")
    assert old.floor() == 64 and old.running_kbps() == 512, "our image v0.2.11+: really 512"
    old.refuse_below = 1000
    old.set("video0.bitrate", "300")
    assert seen.read_text().strip() == "1000" and old.running_kbps() == 1000, "refused: the old floor, said so"
    old.set("video0.bitrate", "2048")
    assert old.running_kbps() == 2048


def test_push_like_waybeam_connected_or_not_and_its_payload_size():
    """Our image 0.2.13+: unconnected UDP and payloads ≤ 1360 (a packet whole in the WireGuard tunnel). Waybeam's own
    connectedUdp re-points ONE connected socket (the source address of its first connect stays: 2026-12-10)."""
    import socket

    from virtual_camera import impair, rtsp, video, waybeam

    assert waybeam.default_config()["outgoing"]["connectedUdp"] is False
    assert waybeam.default_config()["outgoing"]["maxPayloadSize"] + 12 + 28 <= 1420
    for connected, payload in ((False, 1360), (True, 900)):
        receiver = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        receiver.bind(("127.0.0.1", 0))
        receiver.settimeout(0.5)
        target = ("127.0.0.1", receiver.getsockname()[1])
        streamer = rtsp.Streamer(video.Clip(), impair.Link("t"), lambda: target, lambda c=connected, p=payload: (c, p))
        streamer.start()
        sizes = []
        try:
            while len(sizes) < 60:
                try:
                    sizes.append(len(receiver.recv(4096)))
                except OSError:
                    break
        finally:
            streamer.stop()
            receiver.close()
        assert len(sizes) >= 60 and max(sizes) <= payload + 12, (connected, max(sizes, default=0))
        assert (streamer._connected.get(streamer._push) == target) is connected


def test_the_frames_really_delivered_are_written_like_sigmastars_proc(tmp_path):
    """The agent reads the delivered frames from /proc/mi_modules (real SSC30KQ 2026-12-10: 5 fps while Waybeam's API
    said 30): the virtual camera writes the same lines where the agent's config points, and slows its sensor down."""
    from virtual_camera import waybeam

    config = tmp_path / "waybeam.json"
    config.write_text('{"video0": {"fps": 30, "bitrate": 2048, "size": "1280x720"}}')
    mi, uhfps = tmp_path / "mi", tmp_path / "uhfps"
    enc = waybeam.Encoder(config, lambda: 30, mi_dir=mi, uhfps_file=uhfps)
    enc.publish_fps()
    venc = (mi / "mi_venc" / "mi_venc0").read_text()
    assert "Fps_1s" in venc and "30.00" in venc
    assert (mi / "mi_sensor" / "mi_sensor0").read_text().split("\n")[1].split()[2] == "30"
    assert uhfps.read_text().startswith("sensor 30 30 kicks 0")
    enc.sensor_slow = 5
    enc.publish_fps()
    assert enc.delivered() == (5.0, 5) and "5.00" in (mi / "mi_venc" / "mi_venc0").read_text()
    assert uhfps.read_text().startswith("sensor 5 30 kicks 1"), "the watcher tries to put it back"


def test_the_crsf_stand_in_decodes_the_agents_channel_frames():
    """The CRSF spec's well-known frame (16 channels at 992 = 1500 µs), one cut in two pieces, one with a bad CRC."""
    from virtual_camera import fakefc

    frame = bytes.fromhex("c81816e0031ff8c0073ef0810f7ce0031ff8c0073ef0810f7cad")
    assert fakefc.crsf_frame(0x16, frame[3:25]) == frame
    rx = fakefc.FakeCrsfRx.__new__(fakefc.FakeCrsfRx)  # no pty: only the decoding
    rx.frames, rx.bad, rx.channels, rx.last_at, rx._buf = 0, 0, [], 0.0, b""
    rx.take(fakefc.crsf_frame(0x08, bytes(8)) + frame[:10])  # telemetry is not a channel frame
    rx.take(frame[10:] + frame[:-1] + b"\x00")
    assert rx.frames == 1 and rx.bad == 1 and rx.channels == [1500] * 16
    ends = bytes.fromhex("c81816c00038f86cd48a89b362e2e0031ff8c0073ef0810f7c8c")
    rx.take(ends)
    assert rx.channels[:4] == [1000, 2000, 1500, 1234] and rx.frames == 2


def test_keys_on_request_sends_a_full_frame_only_when_asked():
    """Console `кадр на запит` (Uhiles' intra refresh): the clip's own full frames are left out; after an ask the next
    frame is a full one (the station's 12в power-on check measures its ask path with it)."""
    import time
    import types

    from virtual_camera import rtsp, video

    class Link:
        def __init__(self):
            self.sent = []

        def send(self, send, data, *args):
            self.sent.append(data)

    key, delta = [bytes([19 << 1, 1]) + b"K" * 20], [bytes([1 << 1, 1]) + b"P" * 20]
    clip = types.SimpleNamespace(codec="h265", fps=100, payload_type=97, frames=[key, delta, delta, delta])
    link = Link()
    streamer = rtsp.Streamer(clip, link, lambda: ("127.0.0.1", 5600))
    streamer.keys_on_request = True
    streamer.start()
    time.sleep(0.3)
    keys_before = sum(1 for d in link.sent if video.is_key([d[12:]], "h265"))
    streamer.idr()
    time.sleep(0.1)
    streamer.stop()
    keys_after = sum(1 for d in link.sent if video.is_key([d[12:]], "h265"))
    assert keys_before == 0 and keys_after == 1, (keys_before, keys_after)


def test_pip_stand_in_sends_the_usb_camera_as_its_own_stream_to_the_next_port(tmp_path):
    from virtual_camera import waybeam

    usb = {"kind": "yuyv"}
    pip = waybeam.Pip(tmp_path / "uhpip.conf", lambda: usb["kind"])
    assert pip.stream_step() == 0, "not asked: composed (an older station)"
    assert pip.apply("stream=1&pdelta=1")[1]["stream"]["on"] is True
    assert pip.stream_step() == 1 and pip.status()["active"] is False
    assert pip.apply("pdelta=3")[0] == 200 and pip.stream_step() == 3
    st = pip.apply("level=0")[1]
    assert (st["stream"]["paused"], st["stream"]["fps"], st["stream"]["kbps"], st["slow"]) == (False, 5.0, 64, "link")
    assert pip.stream_step() == 3, "a weak link: a crawl, never a pause"
    st = pip.apply("level=3&cap=200")[1]
    assert (st["cap"], st["full"], st["stream"]["kbps"], st["stream"]["fps"]) == (
        200,
        400,
        200,
        25.0,
    ), "the agent's share"
    assert pip.apply("level=3&cap=64")[1]["slow"] == "link" and pip.apply("level=3")[1]["stream"]["kbps"] == 400
    old = waybeam.Pip(tmp_path / "old.conf", lambda: "yuyv", old=True)
    assert old.apply("level=3&cap=200")[0] == 400 and "cap" not in old.status(), "an older firmware knows no share"
    old.apply("stream=1&pdelta=1")
    assert old.apply("level=0")[1]["stream"]["paused"] is True and old.stream_step() == 0 and "slow" not in old.status()
    assert pip.apply("level=3&preset=min")[1]["preset"] == "min" and pip.stream_step() == 3
    st = pip.status()
    assert st["devices"][0]["kind"] == "grabber" and st["usb"]["id"] == "534d:2109"
    assert "preset=min" in (tmp_path / "uhpip.conf").read_text(encoding="utf-8")
    assert "stream" not in (tmp_path / "uhpip.conf").read_text(encoding="utf-8"), "never kept on the camera"
    usb["kind"] = "h264"
    assert pip.stream_step() == 0 and pip.status()["devices"][0]["why"] == "h264"


def test_the_stand_in_really_sends_fewer_pictures_of_a_slowed_camera_2(tmp_path):
    from types import SimpleNamespace

    from virtual_camera import camera, waybeam

    load = {"now": ""}
    pip = waybeam.Pip(tmp_path / "uhpip.conf", lambda: "mjpg", lambda: load["now"])
    pip.apply("stream=1&pdelta=1")
    clip = SimpleNamespace(fps=30)
    cam = SimpleNamespace(pip=pip, clip=clip, _second_due=0.0, _outgoing=lambda: ("10.0.0.9", 5600))
    for level, load["now"], fps in ((3, "", 25), (0, "", 5), (3, "busy", 13), (3, "full", 5), (3, "hot", 0)):
        pip.apply(f"level={level}")
        sent = [camera.VirtualCamera._second_outgoing(cam) for _ in range(300)]  # 10 s of the clip
        assert abs(sum(t is not None for t in sent) - 10 * fps) <= 1, (level, load["now"])
        assert set(sent) <= {None, ("10.0.0.9", 5601)}


def test_pip_stand_in_swaps_its_usb_device_and_is_held_as_the_camera(tmp_path):
    """A capture card, a USB camera, the card again (owner 2026-12-22): the stream the station asked for goes on with
    whatever is plugged in; held, nothing is sent."""
    from virtual_camera import waybeam

    usb = {"kind": "card"}
    pip = waybeam.Pip(tmp_path / "uhpip.conf", lambda: usb["kind"])
    pip.apply("stream=1&pdelta=1")
    for usb["kind"], dev in (("card", "534d:0021"), ("", ""), ("mjpg", "32c9:2004"), ("card", "534d:0021")):
        st = pip.status()
        assert (st["usb"]["id"] or "") == dev and st["stream"]["on"] is bool(dev) and pip.stream_step() == bool(dev)
        assert ("mjpg" in st) is (usb["kind"] == "mjpg") and st["error"] == ("" if dev else "no-usb")
    st = pip.apply("hold=1")[1]
    assert st["hold"] is True and st["stream"]["on"] is False and st["active"] is False and pip.stream_step() == 0
    assert pip.apply("hold=0")[1]["stream"]["on"] is True and pip.stream_step() == 1
    assert "hold" not in pip.settings, "never kept on the camera"


def test_pip_stand_in_decodes_an_mjpg_camera_as_its_cpu_allows(tmp_path):
    """Owner 2026-12-22: a USB camera with MJPG only; the main video comes first, so fewer pictures; only an overheated chip
    stops it (a firmware up to 2.1.50 pauses it for a busy processor too)."""
    from virtual_camera import waybeam

    load = {"now": ""}
    pip = waybeam.Pip(tmp_path / "uhpip.conf", lambda: "mjpg", lambda: load["now"])
    st = pip.apply("stream=1&pdelta=1")[1]
    assert st["usb"]["supported"] and st["devices"][0]["kind"] == "thermal" and pip.stream_step() == 1
    assert st["offers"] == {"32c9:2004": "MJPG 640x512@50"} and st["stream"]["fps"] == 25.0
    assert (st["stream"]["w"], st["stream"]["h"], st["mjpg"]["why"]) == (640, 512, "")
    load["now"] = "busy"
    assert pip.status()["stream"]["fps"] == 13.0 and pip.stream_step() == 1
    load["now"] = "full"
    st = pip.status()
    assert st["stream"]["fps"] == 5.0 and not st["stream"]["paused"] and st["slow"] == "cpu" and pip.stream_step() == 1
    older = waybeam.Pip(tmp_path / "old.conf", lambda: "mjpg", lambda: load["now"], old=True)
    older.apply("stream=1&pdelta=1")
    for pip, load["now"], why in ((older, "full", "cpu"), (older, "hot", "heat"), (pip, "hot", "heat")):
        st = pip.status()
        assert st["stream"]["paused"] and st["mjpg"] == {"half": False, "fps": 0, "ms": 9.1, "bad": 0, "why": why}
        assert pip.stream_step() == 0 and st["level"] == 3, "not the link"
    assert "mjpg" not in waybeam.Pip(tmp_path / "uhpip.conf", lambda: "yuyv").status()


def _download(monkeypatch, answers):
    """rootfs.fetch against a server that gives ``answers`` in turn (bytes, an HTTP status to fail with, or a network error)."""
    import io
    import types
    import urllib.error
    import urllib.request

    asked, waits = [], []

    def urlopen(url, timeout=0):
        asked.append(url)
        answer = answers[min(len(asked), len(answers)) - 1]
        if isinstance(answer, int):
            raise urllib.error.HTTPError(url, answer, "refused", None, io.BytesIO(b""))
        if isinstance(answer, OSError):
            raise answer
        return io.BytesIO(answer)

    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    # Only rootfs gets this clock: time.sleep itself belongs to every thread, and a fake FC of another test still reading
    # its port put its own 0.02 s sleeps in the list (CI 2026-12-25, job 159977562231).
    monkeypatch.setattr(rootfs, "time", types.SimpleNamespace(sleep=waits.append))
    return asked, waits


def test_a_download_is_tried_again_when_the_file_server_is_overloaded(tmp_path, monkeypatch):
    """CI 2026-12-24: «HTTP Error 503: Backend.max_conn reached» from the file server failed a whole network job twice."""
    import hashlib
    import urllib.error

    text = b"#!/bin/sh\nexit 0\n"
    monkeypatch.setattr(rootfs, "UHWG_SHA256", hashlib.sha256(text).hexdigest())
    asked, waits = _download(monkeypatch, [503, 502, text])
    assert rootfs.uhwg_text(tmp_path / "a") == text.decode()
    assert len(asked) == 3 and len(waits) == 2
    # a server that stays down fails after a few tries, with its own error
    asked, waits = _download(monkeypatch, [503])
    with pytest.raises(urllib.error.HTTPError):
        rootfs.uhwg_text(tmp_path / "b")
    assert len(asked) == rootfs.FETCH_TRIES
    # «no such file» is an answer, not an overload: asked once
    asked, waits = _download(monkeypatch, [404])
    with pytest.raises(urllib.error.HTTPError):
        rootfs.uhwg_text(tmp_path / "c")
    assert len(asked) == 1 and waits == []


def test_a_download_is_tried_again_when_the_network_fails(tmp_path, monkeypatch):
    """One lost connection left the virtual camera without uhwg for a whole start (CI 2026-12-24, job 159725441864)."""
    import hashlib
    import urllib.error

    text = b"#!/bin/sh\nexit 0\n"
    monkeypatch.setattr(rootfs, "UHWG_SHA256", hashlib.sha256(text).hexdigest())
    fails = [urllib.error.URLError("no route"), TimeoutError("timed out"), ConnectionResetError("reset")]
    for n, fail in enumerate([*fails, 429]):
        asked, waits = _download(monkeypatch, [fail, text])
        assert rootfs.uhwg_text(tmp_path / str(n)) == text.decode()
        assert len(asked) == 2 and len(waits) == 1
    asked, waits = _download(monkeypatch, [fails[0]])
    with pytest.raises(urllib.error.URLError):
        rootfs.uhwg_text(tmp_path / "down")
    assert len(asked) == rootfs.FETCH_TRIES


def test_a_download_with_a_wrong_checksum_fails_and_is_not_asked_again(tmp_path, monkeypatch):
    asked, waits = _download(monkeypatch, [b"something else"])
    with pytest.raises(SystemExit):
        rootfs.uhwg_text(tmp_path / "a")
    assert len(asked) == 1 and waits == [] and not list((tmp_path / "a").glob("*")), "nothing is kept"


def test_a_camera_left_without_uhwg_says_so(tmp_path, monkeypatch):
    """CI 2026-12-24 (job 159725441864): the camera started without uhwg, «Підготовка» took it for an older firmware and
    gave no pass; the next start had uhwg, and the check failed two minutes later with «none»."""

    def refused(*_):
        raise OSError("503")

    monkeypatch.setattr(rootfs, "fetch", refused)
    said = []
    assert rootfs.install_wireguard(tmp_path / "root", tmp_path / "cache", said.append) is False
    assert "uhwg" in said[0] and "503" in said[0]


def _flight_log():
    """A log like the other system's: a datagram every 40 ms by the drone's clock, 10 s; second 3 lost every fourth
    one, seconds 5 and 6 are an outage, in second 8 every other one is 20 ms late; its own video delay once a second."""
    records, sent = {}, 5000.0
    base = 1_700_000_000_000_000
    for i in range(248):
        sent += 40.3
        second = i * 40_300 // 1_000_000
        if (second == 3 and i % 4 == 0) or second in (5, 6):
            continue
        late = 20_000 if second == 8 and i % 2 else 0
        records[str(base + i * 40_300 + late)] = {"PT": "net.tm2.event", "time": sent}
    for second in range(10):
        cams = [{"addr": 101, "net": {"avg": 999}}, {"addr": 100, "net": {"avg": 30 + second}}]
        records[str(base + second * 1_000_000 + 500)] = {"PT": "IF.TM", "link": {"cams": cams}, "starinfo": {"gps": 1}}
    return records


def test_starlink_profile_from_a_flight_log():
    from virtual_camera import starlink

    rows = starlink.from_log(_flight_log())
    assert len(rows) == 10
    assert [row[0] for row in rows] == [0, 0, 0, 0, 0, 1, 1, 0, 0, 0]
    assert rows[0][1] == rows[1][1] == rows[8][1] == 0  # nothing lost
    assert 2000 <= rows[3][1] <= 3000  # every fourth datagram
    assert rows[7][1] == 0  # the outage is an outage, not the loss of the second after it
    assert [row[2] for row in rows[:4]] == [30, 31, 32, 33]  # the main camera's delay, not the second camera's
    assert rows[1][3] == rows[7][3] == 0 and 10 <= rows[8][3] <= 20  # an even flow has no jitter, a late one has
    about = starlink.summary(rows)
    assert (about["outages"], about["outageSeconds"], about["longestOutage"]) == (1, 2, 2)
    with pytest.raises(ValueError):
        starlink.from_log({"1": {"PT": "IF.TM"}})
    # An outage from 3.5 s to 5.4 s: seconds 3 and 5 heard a part, and only their own empty part is their loss.
    records, sent = {}, 0.0
    for i in range(248):
        sent += 40.3
        if not 3500 <= i * 40.3 < 5400:
            records[str(i * 40_300)] = {"PT": "net.tm2.event", "time": sent}
    rows = starlink.from_log(records)
    assert [row[0] for row in rows] == [0, 0, 0, 0, 1, 0, 0, 0, 0, 0]
    assert 3500 <= rows[5][1] <= 4500  # 0.4 s of that second was empty, not the whole outage


def test_starlink_profiles_hold_four_numbers_a_second_and_nothing_of_the_flight():
    """The repository is public: no place, no terminal, no name of the log, only what the link did."""
    import json

    from virtual_camera import starlink

    assert starlink.names() == ["starlink-a", "starlink-b"]
    for name in starlink.names():
        whole = json.loads((starlink.PROFILES / f"{name}.json").read_text(encoding="utf-8"))
        assert sorted(whole) == ["columns", "name", "seconds", "summary"] and whole["name"] == name
        rows = starlink.load(name)
        assert len(rows) > 300 and whole["summary"] == starlink.summary(rows)
        for lost, loss100, ping, jitter in rows:
            assert lost in (0, 1) and 0 <= loss100 <= 10000 and 0 <= ping < 5000 and 0 <= jitter < 5000
            assert type(loss100) is type(ping) is type(jitter) is int
        assert whole["summary"]["outages"] >= 10  # a real flight: many short outages
    with pytest.raises(ValueError):
        starlink.load("../camera")


def test_starlink_profile_plays_on_the_video_link(monkeypatch):
    import time

    from virtual_camera import starlink
    from virtual_camera.__main__ import command

    assert starlink.link_settings([1, 10000, 40, 0]) == (100.0, 20.0, 0.0)
    assert starlink.link_settings([0, 250, 60, 10]) == (2.5, 30.0, 15.0)
    assert starlink.link_settings([0, 0, 30, 14]) == (0.0, 21.0, 21.0)  # the delay never under the spread

    rows = [[0, 500, 40, 10], [1, 10000, 40, 0], [0, 0, 30, 4]]
    monkeypatch.setattr(starlink, "load", lambda name: rows)
    monkeypatch.setattr(starlink, "names", lambda: ["starlink-a"])

    class Camera:
        video_link = impair.Link("відео")
        control_link = impair.Link("керування")

    camera = Camera()
    link = camera.video_link
    seen = []  # every second the player puts on the link

    class Link(impair.Link):
        def __setattr__(self, key, value):
            if key == "played" and "played" in self.__dict__:
                seen.append(tuple(value))
            super().__setattr__(key, value)

    link.__class__ = Link
    camera.link_profile = starlink.Player(link, second_s=0.02)
    command(camera, "відео втрати 7")  # set by hand: stays its own under the profile
    assert "обривів 1" in command(camera, "профіль starlink-a")
    deadline = time.monotonic() + 3
    while camera.link_profile.name and time.monotonic() < deadline:
        time.sleep(0.01)
    assert seen == [
        (5.0, 20.0, 15.0),
        (100.0, 20.0, 0.0),
        (0.0, 15.0, 6.0),
        (0.0, 0.0, 0.0),
    ]  # the flight, then nothing
    assert (link.loss, link.delay_ms, camera.control_link.loss) == (7, 0, 0)
    command(camera, "відео втрати 0")

    camera.link_profile.second_s = 5
    command(camera, "профіль starlink-a")
    assert camera.link_profile.describe()["name"] == "starlink-a"
    assert "вимкнено" in command(camera, "профіль вимк")
    assert link.played == (0.0, 0.0, 0.0) and not camera.link_profile.name
    assert "starlink-a" in command(camera, "профіль")


def test_a_played_link_goes_on_top_of_the_set_one():
    """A profile and a cut, a scenario or «відео втрати 5» at once: the worse loss counts, the delays add up, and
    neither wipes the other (a cut during a profile let the video through again; review of #1042)."""
    link = impair.Link("test", rng=random.Random(2))
    got = []
    link.played = (100.0, 0.0, 0.0)  # an outage of the profile
    for i in range(50):
        link.send(got.append, i)
    assert not got and link.loss == 0
    link.played = (0.0, 0.0, 0.0)
    link.set(100)  # a cut, while the profile says «clean»
    for i in range(50):
        link.send(got.append, i)
    assert not got
    link.set(0, 30)
    link.played = (0.0, 40.0, 0.0)
    import time

    start = time.monotonic()
    link.send(lambda: got.append(time.monotonic() - start))
    deadline = time.monotonic() + 2
    while not got and time.monotonic() < deadline:
        time.sleep(0.005)
    assert got and got[0] >= 0.065, got
