import socket

from PySide6.QtCore import QCoreApplication

import fc_link as fl
from msp_runtime import MspRuntime

APP = QCoreApplication.instance() or QCoreApplication([])


def mavlink_bytes(n=3):
    from pymavlink.dialects.v20 import ardupilotmega as mavlink

    m = mavlink.MAVLink(None, srcSystem=1, srcComponent=1)
    out = b""
    for _ in range(n):
        out += m.heartbeat_encode(mavlink.MAV_TYPE_QUADROTOR, mavlink.MAV_AUTOPILOT_ARDUPILOTMEGA, 0, 0, 0).pack(m)
        out += m.attitude_encode(0, 0.1, 0.2, 0.3, 0, 0, 0).pack(m)
    return out


def msp_variant_reply(name=b"BTFL"):
    payload = name
    checksum = len(payload) ^ 2
    for b in payload:
        checksum ^= b
    return b"$M>" + bytes((len(payload), 2)) + payload + bytes((checksum,))


def crsf_frame(frame_type, payload):
    from crsf_runtime import crc8_dvb_s2

    body = bytes((frame_type,)) + payload
    return bytes((0xC8, len(body) + 1)) + body + bytes((crc8_dvb_s2(body),))


def test_ports_skip_the_console_and_bad_names():
    text = "/dev/ttyAMA0\n/dev/ttyAMA1\n/dev/ttyS2\n/dev/tty;rm\n---\nmem=64M console=ttyAMA0,115200 root=/dev/mtd"
    assert fl.parse_ports(text) == ["/dev/ttyAMA1", "/dev/ttyS2"]


def test_protocols_are_named_by_valid_packets_only():
    assert fl.identify(mavlink_bytes()) == {"protocol": "MAVLink", "detail": "ArduPilot"}
    assert fl.identify(b"\x00\xff" + msp_variant_reply()) == {"protocol": "MSP", "detail": "Betaflight"}
    battery = crsf_frame(0x08, b"\x00\x98\x00\x0c\x00\x00\x01\x4b")
    assert fl.identify(battery * 2) == {"protocol": "CRSF", "detail": ""}
    assert fl.identify(bytes(range(256))) is None, "random bytes are nothing"
    assert fl.identify(b"") is None


def test_commands_take_only_checked_ports_and_speeds():
    command = fl.sample_command("/dev/ttyS2", 115200)
    assert "stty -F /dev/ttyS2 115200 raw" in command and fl.STOP_OLD in command
    assert "exec cat /dev/ttyS2" in fl.stream_command("/dev/ttyS2", 57600)
    for port, baud in (("/dev/ttyS2; reboot", 115200), ("/dev/ttyS2", 12345)):
        try:
            fl.sample_command(port, baud)
            raise AssertionError("refused")
        except ValueError:
            pass
    assert fl.parse_hex(" 24 4d 3e\n 04 02") == b"$M>\x04\x02"


class Session:
    """A camera with an ArduPilot on ttyS2 (57600 unless told otherwise)."""

    def __init__(self, baud=57600):
        self.commands = []
        self.baud = baud

    def run(self, command):
        self.commands.append(command)
        if command == fl.LIST_COMMAND:
            return 0, "/dev/ttyAMA0\n/dev/ttyS2\n---\nconsole=ttyAMA0,115200"
        if f"/dev/ttyS2 {self.baud}" in command:
            return 0, " ".join(f"{b:02x}" for b in mavlink_bytes())
        return 0, " ".join(f"{b:02x}" for b in bytes(range(40)))


def test_detect_tries_ports_and_speeds_until_one_speaks():
    session = Session()
    found = fl.detect(session, bauds=fl.BAUDS, pause=lambda s: None)
    assert found == {"port": "/dev/ttyS2", "baud": 57600, "protocol": "MAVLink", "detail": "ArduPilot"}
    assert not any("/dev/ttyAMA0" in c and "stty" in c for c in session.commands), "the console is never touched"
    assert fl.link_text(found) == "MAVLink · порт ttyS2 · 57600 · ArduPilot"


class Channel:
    def __init__(self, chunks):
        self.chunks = list(chunks)
        self.sent = []
        self.command = ""

    def exec_command(self, command):
        self.command = command

    def recv(self, n):
        return self.chunks.pop(0) if self.chunks else b""

    def sendall(self, data):
        self.sent.append(data)

    def close(self):
        pass


class Shell:
    def __init__(self, session, channel):
        self.session = session
        self.channel = channel
        transport = type("T", (), {"open_session": lambda _s: channel})()
        session.client = type("C", (), {"get_transport": lambda _s: transport})()

    def __enter__(self):
        return self.session

    def __exit__(self, *exc):
        return False


class Devices:
    activeId = "cam"


class Connections:
    def control_host(self, device_id):
        return "192.168.1.10"


class Router:
    def __init__(self):
        self.selected = []

    def select(self, name):
        self.selected.append(name)
        return True


def test_found_mavlink_is_brought_to_the_station_over_ssh(tmp_path, monkeypatch):
    listener = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    listener.bind(("127.0.0.1", 0))
    listener.settimeout(2)
    monkeypatch.setattr(fl, "MAVLINK_LOCAL_PORT", listener.getsockname()[1])
    channel = Channel([mavlink_bytes(1)])
    router = Router()
    armed = [False]
    rt = fl.FcLinkRuntime(
        Devices(),
        Connections(),
        lambda host: Shell(Session(115200), channel),
        tmp_path / "fc.json",
        router=router,
        may_probe=lambda: not armed[0],
        run_async=False,
    )
    rt.setActive(True)
    assert router.selected == ["MAVLink"]
    assert "exec cat /dev/ttyS2" in channel.command and "115200" in channel.command
    assert listener.recv(4096) == mavlink_bytes(1)
    again = fl.FcLinkRuntime(Devices(), Connections(), lambda h: None, tmp_path / "fc.json")
    assert again.text == "MAVLink · порт ttyS2 · 115200 · ArduPilot", "remembered for this camera"


def test_no_search_while_armed_and_manual_settings(tmp_path):
    calls = []
    armed = [True]

    def shell(host):
        calls.append(host)
        return Shell(Session(), Channel([]))

    rt = fl.FcLinkRuntime(
        Devices(), Connections(), shell, tmp_path / "fc.json", may_probe=lambda: not armed[0], run_async=False
    )
    rt.setActive(True)
    assert calls == [], "listening on the ports only while the drone is not armed"
    rt.setManual("/dev/ttyS2", 57600, "MAVLink")
    assert calls, "set by hand: no search needed, the data is brought at once"
    assert rt.manual == {"port": "/dev/ttyS2", "baud": 57600, "protocol": "MAVLink"}


def test_msp_answers_reach_the_msp_reader_and_questions_are_asked(tmp_path):
    msp = MspRuntime()
    channel = Channel([msp_variant_reply(b"INAV")])
    rt = fl.FcLinkRuntime(
        Devices(), Connections(), lambda h: Shell(Session(), channel), tmp_path / "fc.json", msp=msp, run_async=False
    )
    rt.setManual("/dev/ttyS2", 115200, "MSP")
    rt.setActive(True)
    assert msp.telemetry["link"]["fcVariant"] == "INAV"


def test_one_camera_from_its_settings_on_the_home_screen(tmp_path):
    """«Менше кнопок» (owner, 2026-12-05): «Задати порт вручну…» and «Перевірити UART» moved to the camera's ⚙,
    shown only while the station found no flight controller for that camera."""
    rt = fl.FcLinkRuntime(Devices(), Connections(), lambda h: None, tmp_path / "fc.json", run_async=False)
    assert rt.hasFcFor("other") is False
    rt.setManualFor("other", "/dev/ttyS2", 115200, "MSP")
    assert rt.hasFcFor("other") is True and rt.manualFor("other")["protocol"] == "MSP"
    assert rt.manual == {}, "the flying camera's settings are its own"
    rt.setManualFor("other", "", 0, "")
    assert rt.hasFcFor("other") is False
    rt._store["found-one"] = {"found": {"port": "/dev/ttyS2", "baud": 57600, "protocol": "MAVLink"}}
    assert rt.hasFcFor("found-one") is True


def unknown_mavlink(n=3):
    """MAVLink v2 frames with a message id no dialect has: pymavlink passes them without a CRC check."""
    out = b""
    for i in range(n):
        payload = bytes((i, 1, 2))
        out += bytes((0xFD, len(payload), 0, 0, i, 1, 1, 0x34, 0x12, 0x00)) + payload + b"\x00\x00"
    return out


def test_line_noise_is_not_mavlink():
    """Measured on the real camera (2026-12-07): noise on ttyS2 at 460800 gave two «unknown» MAVLink messages."""
    assert fl.identify(unknown_mavlink()) is None
    assert fl.identify(unknown_mavlink() + mavlink_bytes()) == {"protocol": "MAVLink", "detail": "ArduPilot"}


class BetaflightCamera:
    """Our firmware on the owner's drone: noise on ttyS2, Betaflight MSP on ttyS3 at 115200."""

    def __init__(self, busy=False):
        self.commands = []
        self.busy = busy

    def run(self, command):
        self.commands.append(command)
        if command == fl.READER_BUSY:
            return 0, "busy" if self.busy else ""
        if command == fl.LIST_COMMAND:
            return 0, "/dev/ttyS0\n/dev/ttyS1\n/dev/ttyS2\n/dev/ttyS3\n---\nconsole=ttyS0,115200"
        if "/dev/ttyS3 115200" in command:
            return 0, " ".join(f"{b:02x}" for b in msp_variant_reply())
        if "/dev/ttyS2" in command:
            return 0, " ".join(f"{b:02x}" for b in unknown_mavlink())
        return 0, "00"


def test_each_speed_on_all_ports_first():
    camera = BetaflightCamera()
    found = fl.detect(camera, pause=lambda s: None)
    assert found == {"port": "/dev/ttyS3", "baud": 115200, "protocol": "MSP", "detail": "Betaflight"}
    sampled = [c for c in camera.commands if "stty" in c]
    assert len(sampled) == 3 and all(" 115200 " in c for c in sampled), "the port that answered keeps its speed"


class HomeDevices:
    activeId = "cam"

    def __init__(self, items):
        self.items = items


def ready(device_id, **extra):
    return {"id": device_id, "onboardingState": "ready", "openipcIdentity": {"prepared": {"v": 1}}, **extra}


def test_ground_search_finds_the_betaflight_by_itself(tmp_path):
    """Our firmware has no msposd (owner's drone, 2026-12-07): the station finds the flight controller on the
    ground, without a flight being started, and remembers it for the camera."""
    clock = [1000.0]
    armed = [False]
    cameras = {"cam": BetaflightCamera(), "far": BetaflightCamera(busy=True)}
    hosts = {"cam": "192.168.0.9", "far": "192.168.0.7"}
    by_host = {h: cameras[d] for d, h in hosts.items()}
    devices = HomeDevices(
        [ready("far"), ready("cam"), ready("old", archived=True), {"id": "new", "onboardingState": "found"}]
    )
    conn = type("C", (), {"control_host": lambda _s, d: hosts.get(d, "")})()
    rt = fl.FcLinkRuntime(
        devices,
        conn,
        lambda host: Shell(by_host[host], Channel([])),
        tmp_path / "fc.json",
        may_probe=lambda: not armed[0],
        run_async=False,
        clock=lambda: clock[0],
    )
    rt.surveyOnce()
    assert not any("stty" in c for c in cameras["far"].commands), "another reader uses its ports: left alone"
    assert rt.hasFcFor("far") is False
    rt.surveyOnce()
    assert rt.hasFcFor("cam") is True
    assert rt.text == "MSP · порт ttyS3 · 115200 · Betaflight"
    written = [c for c in cameras["cam"].commands if "printf" in c]
    assert written and all(c.count("printf") == 1 and fl.MSP_ASK in c for c in written), "only «which FC are you?»"
    before = len(cameras["far"].commands)
    rt.surveyOnce()
    assert len(cameras["far"].commands) == before, "not again within 10 minutes"
    clock[0] += fl.SURVEY_EVERY_S + 1
    armed[0] = True
    rt.surveyOnce()
    assert len(cameras["far"].commands) == before, "never while armed"
    armed[0] = False
    rt.surveyOnce()
    assert len(cameras["far"].commands) > before


def test_a_port_with_a_stream_never_gets_another_speed():
    """The real camera hung when its Betaflight port (streaming at 115200) was switched to 57600 (2026-12-07)."""

    class Streaming:
        def __init__(self):
            self.commands = []

        def run(self, command):
            self.commands.append(command)
            if "/dev/ttyS3 115200" in command:
                return 0, " ".join("5a" for _ in range(600))  # a stream the station does not know
            return 0, "00"

    camera = Streaming()
    pauses = []
    assert fl.detect(camera, ["/dev/ttyS2", "/dev/ttyS3"], fl.BAUDS, pause=pauses.append) is None
    assert [c for c in camera.commands if "stty -F /dev/ttyS3" in c] == [camera.commands[1]], "ttyS3 only at 115200"
    assert any("stty -F /dev/ttyS2 57600" in c for c in camera.commands), "a quiet port is tried at every speed"
    assert pauses and all(p == fl.PROBE_PAUSE_S for p in pauses)


def test_the_station_by_itself_tries_only_115200():
    """The owner's SSC30KQ hung twice on 2026-12-07 while its UARTs went to other speeds: by itself only 115200."""
    session = Session()
    assert fl.detect(session, pause=lambda s: None) is None, "the ArduPilot at 57600 needs the pilot's setting"
    speeds = [c for c in session.commands if "stty -F" in c]
    assert speeds and all(" 115200 " in c for c in speeds)
