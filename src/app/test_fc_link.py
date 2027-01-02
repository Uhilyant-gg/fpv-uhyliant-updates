import socket
import time

import pytest
from PySide6.QtCore import QCoreApplication

import fc_link as fl
from test_fc_probe_safety import Camera, Uart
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


def test_noise_and_a_stream_at_the_wrong_speed_are_never_crsf():
    """e2e 11а (2026-12-11): a MAVLink port heard at the wrong speed is noise, and the old check (any 2 frames with a
    matching one-byte CRC, no address) called ~7 % of 4 KB of noise «CRSF»."""
    import random

    for seed in range(300):
        rnd = random.Random(seed)
        noise = bytes(rnd.randrange(256) for _ in range(4096))
        assert fl.identify(noise) is None, seed
    # MAVLink 57600 read at 115200: each byte smeared into two; still nothing.
    wrong = bytes(b for byte in mavlink_bytes() * 40 for b in (byte | 0x80, (byte >> 4) | 0xF0))
    assert fl.identify(wrong) is None
    # Two lucky frames inside noise are still noise.
    battery = crsf_frame(0x08, b"\x00\x98\x00\x0c\x00\x00\x01\x4b")
    assert not fl.crsf_stream(bytes(1000) + battery * 2 + bytes(1000))


def test_a_real_crsf_stream_is_still_found_even_cut_mid_frame():
    battery = crsf_frame(0x08, b"\x00\x98\x00\x0c\x00\x00\x01\x4b")
    link = crsf_frame(0x14, bytes(10))
    stream = (battery + link) * 30
    assert fl.identify(stream[5:-3]) == {"protocol": "CRSF", "detail": ""}
    radio = bytes((0xEA,)) + crsf_frame(0x16, bytes(22))[1:]  # a receiver's channels to the radio's address
    assert fl.crsf_stream(radio * 5)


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


def Session(baud=57600):
    """A camera with an ArduPilot streaming on ttyS2 (at 57600 unless told otherwise; the port is at that speed)."""
    return Camera({"/dev/ttyS2": Uart(baud, stream=mavlink_bytes(), speed=baud)})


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


def set_found(rt, port, baud, protocol, device="cam"):
    """What the camera's scan (or the station's search) found, as the station keeps it."""
    found = {"port": port, "baud": baud, "protocol": protocol}
    rt._store[device] = {**rt._store.get(device, {}), "found": found, "scanAbsent": time.time()}


def test_no_search_while_armed_and_a_found_link_is_used(tmp_path):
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
    set_found(rt, "/dev/ttyS2", 57600, "MAVLink")
    rt._restart()
    assert calls, "found: no search needed, the data is brought at once"
    assert not hasattr(rt, "setManual"), "no port by hand (owner 2026-12-10)"


def test_msp_answers_reach_the_msp_reader_and_questions_are_asked(tmp_path):
    msp = MspRuntime()
    channel = Channel([msp_variant_reply(b"INAV")])
    rt = fl.FcLinkRuntime(
        Devices(), Connections(), lambda h: Shell(Session(), channel), tmp_path / "fc.json", msp=msp, run_async=False
    )
    set_found(rt, "/dev/ttyS2", 115200, "MSP")
    rt.setActive(True)
    assert msp.telemetry["link"]["fcVariant"] == "INAV"


def test_one_camera_from_its_settings_on_the_home_screen(tmp_path):
    """«Задати порт вручну…» and «Перевірити UART» are gone (owner 2026-12-10): the camera finds its flight controller
    itself; an old port set by hand is read and ignored; an image without the scanner is told to update."""
    rt = fl.FcLinkRuntime(Devices(), Connections(), lambda h: None, tmp_path / "fc.json", run_async=False)
    assert rt.hasFcFor("other") is False
    rt._store["other"] = {"manual": {"port": "/dev/ttyS2", "baud": 115200, "protocol": "MSP"}}
    assert rt.hasFcFor("other") is False and rt._link("other") == {}, "an old port by hand: ignored"
    for gone in ("setManualFor", "manualFor", "portsFor", "auditUartsFor", "uartAuditText"):
        assert not hasattr(rt, gone)
    rt._store["cam"] = {"scanAbsent": 1.0}
    rt._state = "none"
    assert "оновіть прошивку камери" in rt.lineFor("cam")["text"]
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


class BetaflightCamera(Camera):
    """A Betaflight that only answers MSP's question on ttyS3 at 115200, a little noise on ttyS2."""

    def __init__(self, busy=False):
        super().__init__(
            {
                "/dev/ttyS1": Uart(),
                "/dev/ttyS2": Uart(noise=b"\x00\xff"),
                "/dev/ttyS3": Uart(115200, answer=msp_variant_reply()),
            }
        )
        self.busy = busy

    def run(self, command):
        if command == fl.READER_BUSY:
            self.commands.append(command)
            return 0, "busy" if self.busy else ""
        return super().run(command)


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
    rt.leave_alone = lambda device: True
    rt.surveyOnce()
    assert not cameras["far"].commands and not cameras["cam"].commands, "another station flies them"
    rt.leave_alone = lambda device: False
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


class FakeAgent:
    """camera_agent.CameraAgent's side for fc_link: the data through it once it can."""

    def __init__(self, ready=True):
        self.ready, self.flowing = ready, True
        self.sink = None
        self.asked, self.started, self.stopped = [], 0, 0

    def fc_ready(self, link):
        return self.ready and link.get("port") == "/dev/ttyS2"

    def fc_flowing(self):
        return self.flowing

    def fc_start(self, sink):
        self.sink, self.started = sink, self.started + 1

    def fc_stop(self):
        self.sink, self.stopped = None, self.stopped + 1

    def fc_ask(self, command):
        self.asked.append(command)
        return True


def test_the_data_come_through_the_agent_without_ssh_when_it_can(tmp_path):
    msp = MspRuntime()
    shells = []

    def shell(host):
        shells.append(host)
        return Shell(Session(), Channel([]))

    rt = fl.FcLinkRuntime(Devices(), Connections(), shell, tmp_path / "fc.json", msp=msp, run_async=False)
    agent = FakeAgent()
    rt.use_agent(agent)
    set_found(rt, "/dev/ttyS2", 115200, "MSP")
    shells.clear()
    rt.setActive(True)
    assert shells == [] and rt.route == "agent", "no SSH session reads the port"
    rt._poll.stop()  # on a slow PC the 250 ms timer asks by itself and the count below is off
    agent.sink(msp_variant_reply(b"INAV"))
    APP.processEvents()
    assert msp.telemetry["link"]["fcVariant"] == "INAV" and rt.streaming
    assert rt.text.endswith("через камеру")
    rt._ask_msp()
    rt._ask_msp()
    assert agent.asked == [101, 34], "the station's MSP questions go to the agent: armed, then which switch is ARM"
    assert rt.write(b"$M<\x00\xc8\xc8") is False, "the agent writes nothing but read questions"
    # A configurator on the PC must write anything: the SSH reader takes over.
    rt.setExternal(True)
    assert agent.stopped == 1 and not rt._via_agent and shells, "SSH reader started"
    rt.setExternal(False)
    rt._check_route()
    assert rt.route == "agent" and agent.started == 2, "back to the agent when nothing writes"
    rt.setActive(False)
    assert agent.stopped == 2 and rt.route == ""


def test_the_ssh_reader_stays_while_the_agent_cannot_and_takes_over_when_it_stops(tmp_path):
    clock = [100.0]
    rt = fl.FcLinkRuntime(
        Devices(),
        Connections(),
        lambda h: Shell(Session(), Channel([])),
        tmp_path / "fc.json",
        run_async=False,
        clock=lambda: clock[0],
    )
    agent = FakeAgent(ready=False)
    rt.use_agent(agent)
    set_found(rt, "/dev/ttyS2", 115200, "MAVLink")
    channel = Channel([])
    rt._shell_for = lambda h: Shell(Session(), channel)
    rt.setActive(True)
    assert "exec cat /dev/ttyS2" in channel.command and agent.started == 0, "an older agent or none: SSH as before"
    channel.command = ""
    agent.ready = True
    rt._check_route()
    assert rt.route == "agent" and agent.started == 1
    agent.ready = agent.flowing = False
    clock[0] += 3
    rt._check_route()
    assert rt.route == "agent", "a short silence is waited out"
    clock[0] += fl.AGENT_GRACE_S
    rt._check_route()
    assert not rt._via_agent and agent.stopped == 1, "the agent stopped giving the data: SSH again"
    assert channel.command.count("exec cat") == 1 and agent.started == 1


class ReaderAgent(FakeAgent):
    """Another station of the group flies the camera: this station's agent session only reads (camera_agent reader)."""

    def __init__(self, link=None):
        super().__init__(ready=False)
        self.link = {"port": "/dev/ttyS2", "baud": 115200, "protocol": "MSP"} if link is None else link

    def reads_only(self, device_id):
        return device_id == "cam"

    def reader_link(self, device_id):
        return dict(self.link)

    def fc_ready(self, link):
        return self.ready and link == self.link

    def fc_ask(self, command):
        self.asked.append(command)
        return False

    def report_for(self, device_id):
        return {}


def test_a_reader_station_takes_the_data_from_the_pilots_agent_only(tmp_path):
    """Owner 2026-12-11: a station that only looks sees the flight too. Its flight controller's data come from the
    pilot station's agent (its port from the camera's session); never a search, a scan read or an SSH reader on the
    camera's port, also with no port known here and while that agent cannot give them yet."""
    msp, shells = MspRuntime(), []

    def shell(host):
        shells.append(host)
        return Shell(Session(), Channel([]))

    clock = [100.0]
    rt = fl.FcLinkRuntime(
        Devices(), Connections(), shell, tmp_path / "fc.json", msp=msp, run_async=False, clock=lambda: clock[0]
    )
    agent = ReaderAgent()
    rt.use_agent(agent)
    rt.setActive(True)  # no port known on this station: no search
    assert shells == [] and rt.route == "" and rt._state == "waiting"
    assert rt.text == "чекаю дані · MSP · порт ttyS2 · 115200"
    clock[0] += 60
    rt._after_wait()
    rt.refreshScan()
    assert shells == [], "still no login while the pilot's agent cannot give them"
    agent.ready = True
    rt._after_wait()
    assert rt.route == "agent" and agent.started == 1 and shells == []
    agent.sink(msp_variant_reply(b"BTFL"))
    APP.processEvents()
    assert msp.telemetry["link"]["fcVariant"] == "BTFL" and rt.streaming
    rt._check_route()
    assert rt.route == "agent", "the reader's link is the pilot agent's port: it stays"
    agent.link = {}
    rt._restart()
    assert shells == [] and rt.text == "чекаю дані від камери (керує інша станція)"
    rt.setActive(False)


class WaitChannel(Channel):
    """The SSH reader's command ends at once: the port's speed has to change and the camera is busy (WAIT_CODE)."""

    def recv_exit_status(self):
        return fl.WAIT_CODE


class ReportingAgent(FakeAgent):
    def __init__(self, busy=95, uptime=900):
        super().__init__(ready=False)
        self.report = {"load": 12.9, "cpuBusy": busy, "uptimeS": uptime}

    def report_for(self, device_id):
        return self.report


def test_no_ssh_reader_login_while_the_agent_answers(tmp_path):
    # 2.1.2 logged in every 30 s, 2.1.3 every 10 minutes only to hear «wait»; the third hang of «Тести 2.1.3»
    # (2026-12-10 01:03:11) came right in such a login's `stty -F /dev/ttyS3`. While the agent answers: never a login,
    # busy or calm; the data come through the agent once it has the port. The agent silent: the 30-s SSH retry.
    clock = [100.0]
    logins = []

    def shell(host):
        logins.append(clock[0])
        return Shell(Session(), WaitChannel([]))

    rt = fl.FcLinkRuntime(
        Devices(), Connections(), shell, tmp_path / "fc.json", run_async=False, clock=lambda: clock[0]
    )
    agent = ReportingAgent()
    rt.use_agent(agent)
    set_found(rt, "/dev/ttyS2", 115200, "MSP")
    rt.setActive(True)
    APP.processEvents()
    assert logins == [] and rt._calm_timer.isActive(), "the agent answers: no login at all"
    assert rt._state == "waiting"
    for second in range(3600):  # an hour: busy, then calm
        clock[0] += 1
        if second == 600:
            agent.report = {"load": 12.9, "cpuBusy": 12, "uptimeS": 1500}
        rt._after_wait()
    assert logins == [], "an hour, busy or calm: never a login while the agent answers"
    agent.ready = True  # the agent got the port: through it, still no SSH
    rt._after_wait()
    assert logins == [] and rt.route == "agent"
    rt.setActive(False)
    agent.ready = False
    agent.report = {}  # the agent silent: the old SSH reader, a login at once …
    rt.setActive(True)
    APP.processEvents()
    assert len(logins) == 1
    import camera_journal

    lines = [e for e in camera_journal.recent(rt._host()) if e["action"].startswith("fc-link: SSH-читач /dev/ttyS2")]
    assert lines and lines[-1]["result"].startswith("чекає спокійної камери"), "the reader's command in the black box"
    clock[0] += 10
    rt._after_wait()
    assert len(logins) == 1, "… and on «wait» again only after 30 s"
    rt.setActive(False)


def test_a_camera_that_scans_itself_is_never_read_over_ssh_while_its_agent_starts(tmp_path):
    """2.1.5 on the owner's drone: at every «Почати політ» the agent was not running yet (the station had stopped it
    at «Вийти») and the SSH reader opened /dev/ttyS3 for ~5 s, the open that hangs the SSC30KQ under Betaflight's
    stream ~1 in 10. A camera with S00uhfc's scan result is never read over SSH: the data wait for the agent."""
    import json
    import time as _time

    store = tmp_path / "fc.json"
    found = {"port": "/dev/ttyS2", "baud": 115200, "protocol": "MSP", "detail": "Betaflight"}
    scan = {"status": "found", "port": "/dev/ttyS2", "baud": "115200", "protocol": "MSP", "at": _time.time()}
    store.write_text(json.dumps({"cam": {"found": found, "scan": scan}}), encoding="utf-8")
    clock = [100.0]
    logins = []

    def shell(host):
        logins.append(clock[0])
        return Shell(Session(), Channel([]))

    rt = fl.FcLinkRuntime(Devices(), Connections(), shell, store, run_async=False, clock=lambda: clock[0])
    agent = FakeAgent(ready=False)  # started a moment ago: no answer, no report yet
    agent.report_for = lambda device_id: {}
    rt.use_agent(agent)
    rt.setActive(True)
    APP.processEvents()
    assert logins == [] and rt._state == "waiting" and rt._calm_timer.isActive(), "no SSH login to the FC's port"
    for _ in range(600):  # ten minutes without the agent: still never
        clock[0] += 1
        rt._after_wait()
        rt._start()
    assert logins == [], "the camera's FC port is opened only by the camera itself"
    agent.ready = True  # the agent answers with the port: the data through it
    rt._after_wait()
    assert logins == [] and rt.route == "agent" and agent.started == 1
    agent.ready = agent.flowing = False  # the agent stops giving the data: waits for it again, no SSH reader
    clock[0] += 3
    rt._check_route()
    clock[0] += fl.AGENT_GRACE_S
    rt._check_route()
    assert logins == [] and not rt._via_agent and rt._calm_timer.isActive()
    rt.setActive(False)


def test_a_camera_the_station_puts_its_agent_on_waits_for_it_before_any_ssh_reader(tmp_path):
    """2.1.5, 12:05:54: no scan result known yet, the SSH reader opened /dev/ttyS3 for 6 s while the agent started.
    A camera the station keeps its agent on waits for it; only after AGENT_START_WAIT_S in vain the SSH reader."""
    import json

    store = tmp_path / "fc.json"
    found = {"port": "/dev/ttyS2", "baud": 115200, "protocol": "MSP", "detail": "Betaflight"}
    store.write_text(json.dumps({"cam": {"found": found}}), encoding="utf-8")
    clock = [100.0]
    logins = []

    def shell(host):
        logins.append(clock[0])
        return Shell(Session(), Channel([]))

    rt = fl.FcLinkRuntime(Devices(), Connections(), shell, store, run_async=False, clock=lambda: clock[0])
    agent = FakeAgent(ready=False)
    agent.report_for = lambda device_id: {}
    agent.coming_for = lambda device_id: device_id == "cam"
    rt.use_agent(agent)
    rt.setActive(True)
    APP.processEvents()
    assert logins == [] and rt._state == "waiting", "no SSH login while the station's agent starts"
    for _ in range(int(fl.AGENT_START_WAIT_S) - 2):
        clock[0] += 1
        rt._after_wait()
    assert logins == []
    agent.ready = True  # the agent answers in time: its data, never an SSH reader
    rt._after_wait()
    assert logins == [] and rt.route == "agent"
    rt.setActive(False)

    agent.ready = False  # another flight: the agent never comes
    rt.setActive(True)
    APP.processEvents()
    for _ in range(int(fl.AGENT_START_WAIT_S) + 1):
        clock[0] += 1
        rt._after_wait()
    assert logins, "waited in vain: the SSH reader as the fallback"
    rt.setActive(False)


def test_with_no_agent_the_reader_retries_after_30_s_as_before(tmp_path):
    rt = fl.FcLinkRuntime(
        Devices(), Connections(), lambda h: Shell(Session(), WaitChannel([])), tmp_path / "fc.json", run_async=False
    )
    set_found(rt, "/dev/ttyS3", 115200, "MSP")
    rt.setActive(True)
    APP.processEvents()
    assert not rt._calm_timer.isActive()
    rt.setActive(False)


def _proc_stat_pair(tmp_path, busy, load="12.93"):
    """Two /proc/stat readings half a second apart with the CPU ``busy`` % busy (and a load average of the SSC30KQ's
    D-state threads, which must not matter)."""
    first, second = tmp_path / "stat1", tmp_path / "stat2"
    first.write_text("cpu  1000 0 500 8000 100 0 20 0 0 0\ncpu0 1000 0 500 8000 100 0 20 0 0 0\n")
    second.write_text(
        f"cpu  {1000 + busy} 0 500 {8000 + 100 - busy} 100 0 20 0 0 0\ncpu0 1000 0 500 8000 100 0 20 0 0 0\n"
    )
    (tmp_path / "loadavg").write_text(f"{load} 12.80 12.70 1/50 99\n")
    return first.as_posix(), second.as_posix()


def _stat_files(command, pair):
    """Every first read of /proc/stat in CPU_BUSY takes the first file, every second read the second."""
    parts = command.split("/proc/stat")
    out = parts[0]
    for index, part in enumerate(parts[1:]):
        out += pair[index % 2] + part
    return out


def _run_on_fake_camera(tmp_path, command, speed, uptime=500, busy=10, out=None):
    """Runs a speed command in a real POSIX shell against a stand-in `stty` that logs every call (paths moved into
    tmp_path; the port is /dev/null so `[ -c port ]` holds). ``busy``: the camera's CPU busy %, its load average
    stays 12.93 (the SSC30KQ's at rest)."""
    import shutil
    import subprocess

    import pytest

    sh = shutil.which("sh")
    if not sh:
        pytest.skip("no POSIX shell")
    calls, state = tmp_path / "calls", tmp_path / "speed"
    if not state.exists():
        state.write_text(str(speed))
    fake = (
        f'stty() {{ echo "$*" >> "{calls.as_posix()}"; if [ "$3" ] && [ "$3" != raw ]; then echo "$3" > '
        f'"{state.as_posix()}"; else echo "speed $(cat "{state.as_posix()}") baud; line = 0;"; fi; }}; '
        "logger() { :; }; sync() { :; }; "
    )
    (tmp_path / "uptime").write_text(f"{uptime}.27 400.00\n")
    pair = _proc_stat_pair(tmp_path, busy)
    command = (
        _stat_files(command, pair)
        .replace(fl.CHANGED_MARK, (tmp_path / "changed").as_posix())
        .replace(fl.SPEED_MARK, (tmp_path / "mark").as_posix())
        .replace(fl.UART_BOOT, (tmp_path / "uartboot").as_posix())
        .replace("/proc/uptime", (tmp_path / "uptime").as_posix())
        .replace("/proc/loadavg", (tmp_path / "loadavg").as_posix())
        .replace(fl.PROBE_LOG, (tmp_path / "probe.log").as_posix())
        .replace("/dev/ttyS3", "/dev/null")
    )
    done = subprocess.run([sh, "-c", fake + command], timeout=10, capture_output=True, text=True)
    if out is None:
        assert done.returncode == 0, done.stderr
    else:
        out.update(code=done.returncode, text=done.stdout)
    text = calls.read_text() if calls.exists() else ""
    calls.unlink(missing_ok=True)
    return text.splitlines()


def test_an_agent_restarted_in_the_same_boot_never_touches_the_fc_port(tmp_path):
    """Real camera 2026-12-08/09: the camera hung right after the agent's start touched ttyS3; «Тести 2.1.3» 01:03:11:
    it died during a mere `stty -F /dev/ttyS3` READ. The port is never opened to read its speed: unknown in this boot =
    set in one open (on a settled camera, once a boot); known = not touched at all."""
    once = fl.speed_once("/dev/ttyS3", 115200)
    assert _run_on_fake_camera(tmp_path, once, 115200) == [
        "-F /dev/null 115200 raw -echo -echoe -echok"
    ], "unknown: set once, never read first"
    assert _run_on_fake_camera(tmp_path, once, 115200) == [], "same boot: the port is not even opened"
    assert "begin /dev/null 115200" in (tmp_path / "probe.log").read_text(), "noted before the change"
    change = fl.probe_command("/dev/ttyS3", 57600, 115200, ask=False, guard=False)
    assert fl.SPEED_MARK in change.split("stty -F /dev/ttyS3 57600")[0], "a search's speed change forgets the mark"
    assert fl.UART_BOOT in change.split("stty -F /dev/ttyS3 57600")[0]
    # One change per PORT a boot: another port (the search found the FC elsewhere) may still be set once.
    (tmp_path / "speed").write_text("9600")
    other = fl.speed_once("/dev/ttyS2", 57600).replace("/dev/ttyS2", "/dev/zero")
    calls = _run_on_fake_camera(tmp_path, other, 9600)
    assert calls == ["-F /dev/zero 57600 raw -echo -echoe -echok"]
    assert (tmp_path / "mark").read_text().splitlines() == ["/dev/null 115200", "/dev/zero 57600"], "both kept"


def test_the_images_boot_speed_is_trusted_without_opening_the_port(tmp_path):
    """Uhiles 0.2.13 (S00uhuart) sets every UART but the console to 115200 raw at boot and lists it in UART_BOOT:
    the agent's start, the SSH reader and the search's speed look never open the port then, even on a young camera."""
    (tmp_path / "uartboot").write_text("/dev/ttyS2 115200\n/dev/null 115200\n")
    once = fl.speed_once("/dev/ttyS3", 115200, hold="echo HOLD")
    out = {}
    assert _run_on_fake_camera(tmp_path, once, 9600, uptime=20, busy=99, out=out) == []
    assert "HOLD" not in out["text"] and fl.parse_wait(out["text"]) is None, "young and busy: nothing to wait for"
    reader = fl.stty("/dev/ttyS3", 115200) + "; echo READ"
    assert _run_on_fake_camera(tmp_path, reader, 9600, uptime=20, busy=99, out=out) == []
    assert out["code"] == 0 and "READ" in out["text"]
    assert _run_on_fake_camera(tmp_path, fl.speed_command("/dev/ttyS3"), 9600, out=out) == []
    assert fl.parse_speed(out["text"]) == 115200, "the search reads the speed from the list, not the port"
    # Another speed wanted (an FC at 57600): changed once on a settled camera, the image's line for it gone.
    calls = _run_on_fake_camera(tmp_path, fl.speed_once("/dev/ttyS3", 57600), 115200, uptime=300)
    assert calls == ["-F /dev/null 57600 raw -echo -echoe -echok"]
    assert (tmp_path / "uartboot").read_text() == "/dev/ttyS2 115200\n", "only that port's line forgotten"
    assert _run_on_fake_camera(tmp_path, fl.speed_command("/dev/ttyS3"), 57600, out=out) == []
    assert fl.parse_speed(out["text"]) == 57600
    (tmp_path / "mark").unlink()
    (tmp_path / "uartboot").unlink()  # an older image, nothing known: the search reads the port as before
    assert _run_on_fake_camera(tmp_path, fl.speed_command("/dev/ttyS3"), 57600, out=out) == ["-F /dev/null"]


def test_a_young_or_busy_camera_never_gets_its_fc_port_speed_changed(tmp_path):
    """Real camera 2026-12-09 17:18 (and 2026-12-08 21:11/21:13): it hung ~70 s after power-on, CPU 100 %, right after
    the agent's start touched ttyS3. A speed change waits until the camera is up SETTLE_S with a calm CPU, and the
    agent's start changes it at most once a boot; meanwhile the agent starts without the port (hold) and the port is
    not even opened. Busy = the CPU («Тести 2.1.3»: the SSC30KQ's load average is 12–13 at rest)."""
    once = fl.speed_once("/dev/ttyS3", 115200, hold="echo HOLD")
    out = {}
    calls = _run_on_fake_camera(tmp_path, once, 57600, uptime=46, out=out)
    assert calls == [], "young: the port is not touched"
    assert "HOLD" in out["text"] and fl.parse_wait(out["text"]) == ("young", fl.SETTLE_S - 46 + 5)
    assert not (tmp_path / "probe.log").exists() and not (tmp_path / "mark").exists()
    calls = _run_on_fake_camera(tmp_path, once, 57600, uptime=300, busy=85, out=out)
    assert calls == [] and fl.parse_wait(out["text"]) == ("busy", fl.WAIT_S["busy"])
    calls = _run_on_fake_camera(tmp_path, once, 57600, uptime=300, busy=10)
    assert calls == ["-F /dev/null 115200 raw -echo -echoe -echok"], "settled (load 12.93, CPU 10 %): set in one open"
    (tmp_path / "mark").unlink()  # someone else put another speed on it in the same boot
    calls = _run_on_fake_camera(tmp_path, once, 57600, uptime=400, out=out)
    assert calls == [] and fl.parse_wait(out["text"])[0] == "once", "never a second change a boot"


def test_the_ssh_reader_waits_too_on_a_young_camera(tmp_path):
    reader = fl.stty("/dev/ttyS3", 115200) + "; echo READ"
    out = {}
    calls = _run_on_fake_camera(tmp_path, reader, 57600, uptime=40, out=out)
    assert out["code"] == fl.WAIT_CODE and "READ" not in out["text"] and calls == []
    calls = _run_on_fake_camera(tmp_path, reader, 57600, uptime=200, out=out)
    assert out["code"] == 0 and "READ" in out["text"] and calls == ["-F /dev/null 115200 raw -echo -echoe -echok"]
    calls = _run_on_fake_camera(tmp_path, reader, 115200, uptime=10, out=out)
    assert out["code"] == 0 and calls == [], "known at the right speed: read on a young camera too, no stty"
    change = fl.probe_command("/dev/ttyS3", 57600, 115200, ask=False, guard=False)
    assert change.index(fl.CALM) < change.index("stty -F /dev/ttyS3 57600"), "a search's change waits too"


def test_a_search_on_a_young_camera_waits_without_touching_a_port():
    assert fl.parse_settle("BOOT x\nUP 46 3") == fl.SETTLE_S - 46 + 5
    assert fl.parse_settle("BOOT x\nUP 400 85") == fl.WAIT_S["busy"], "the CPU 85 % busy"
    assert fl.parse_settle("BOOT x\nUP 400 13") == 0, "13 % busy is calm (the load average 13 is no CPU figure)"
    assert fl.parse_settle("BOOT x\nUP 400 0") == 0 and fl.parse_settle("BOOT x") == 0
    assert "loadavg" not in fl.HANG_COMMAND and "/proc/stat" in fl.HANG_COMMAND

    class Young:
        def __init__(self):
            self.ran = []

        def run(self, command):
            self.ran.append(command)
            return 0, "BOOT b\nUP 50 2"

    camera = Young()
    result = fl.survey(camera, ["/dev/ttyS2", "/dev/ttyS3"], pause=lambda s: None)
    assert result["found"] is None and result["wait"] == fl.SETTLE_S - 50 + 5
    assert camera.ran == [fl.HANG_COMMAND], "nothing listened to, nothing changed"
    assert fl.parse_hang("BOOT b\nb 1 begin /dev/ttyS3 57600\nUP 50 0") is None


def test_nothing_gates_on_the_load_average():
    """«Тести 2.1.3» (2026-12-10): the SSC30KQ with Waybeam idles at a load of 12–13 with the CPU 90 % idle (~12
    SigmaStar driver threads in D state), so «load < 2» kept the FC port at 9600 for good. Only the CPU busy % counts."""
    import inspect

    for command in (
        fl.CALM,
        fl.WHY_WAIT,
        fl.HANG_COMMAND,
        fl.speed_once("/dev/ttyS3", 115200),
        fl.stty("/dev/ttyS3", 9600),
    ):
        assert "loadavg" not in command, command
    assert not hasattr(fl, "BUSY_LOAD")
    assert "load" not in inspect.getsource(fl.camera_calm).split('"""')[-1]
    assert fl.camera_calm({"load": 12.93, "cpuBusy": 10, "uptimeS": 600})
    assert not fl.camera_calm({"load": 0.1, "cpuBusy": 95, "uptimeS": 600}), "busy CPU, whatever the load"
    assert not fl.camera_calm({"load": 0.1, "uptimeS": 600}), "no CPU figure: not known calm"
    assert not fl.camera_calm({"cpuBusy": 10, "uptimeS": 30}), "young"


def test_a_search_that_had_to_wait_is_tried_again_once_the_camera_settled(tmp_path):
    now = [1000.0]
    rt = fl.FcLinkRuntime(
        Devices(), Connections(), lambda h: None, tmp_path / "fc.json", run_async=False, clock=lambda: now[0]
    )
    item = {"id": "cam", "openipcIdentity": {"prepared": {"v": 3}}}
    rt._searched_at["cam"] = now[0]
    rt._apply_detected("cam", {"ports": ["/dev/ttyS3"], "found": None, "hung": None, "streams": [], "wait": 79})
    assert "cam" not in rt._store or not rt._store["cam"].get("ports"), "nothing searched: nothing noted"
    assert not rt._wants_survey(item), "not on a young camera"
    now[0] += 80
    assert rt._wants_survey(item), "once settled: again at once, not after 10 minutes"


SCAN_BETAFLIGHT = (
    "status=found\nquick=0\nms=4210\nports=3\nport=/dev/ttyS3\nbaud=115200\nprotocol=MSP\nvariant=BTFL\n"
    "found=/dev/ttyS3 115200 MSP BTFL\nfound=/dev/ttyS2 57600 MAVLink ARDU\n"
)


def scanning_station(tmp_path, scan, clock=None, agent=None):
    camera = BetaflightCamera()
    camera.scan = scan
    devices = HomeDevices([ready("cam")])
    conn = type("C", (), {"control_host": lambda _s, d: "10.0.0.9" if d == "cam" else ""})()
    clock = clock or [1000.0]
    rt = fl.FcLinkRuntime(
        devices,
        conn,
        lambda host: Shell(camera, Channel([])),
        tmp_path / "fc.json",
        run_async=False,
        clock=lambda: clock[0],
    )
    if agent is not None:
        rt.use_agent(agent)
    return rt, camera


def touched(camera):
    """Anything that opens a UART, listens to it or changes its speed."""
    return [c for c in camera.commands if c != fl.LIST_COMMAND and ("stty" in c or "/dev/ttyS" in c)]


def test_a_camera_that_scans_by_itself_is_only_read(tmp_path):
    """Uhiles 0.2.14 finds its flight controller at boot (owner 2026-12-10: «підключаєш будь-який польотник, камера
    сканує і зберігає»): the station reads the result and never searches, listens or changes a speed there."""
    rt, camera = scanning_station(tmp_path, SCAN_BETAFLIGHT)
    rt.surveyOnce()
    assert touched(camera) == [], camera.commands
    assert rt.hasFcFor("cam")
    assert rt._link("cam") == {"port": "/dev/ttyS3", "baud": 115200, "protocol": "MSP", "detail": "Betaflight"}
    assert rt.lineFor("cam") == {"text": "Betaflight (MSP) · ttyS3 · 115200 · камера знайшла сама", "ok": True}


def test_a_scan_still_running_is_read_again(tmp_path):
    clock = [1000.0]
    rt, camera = scanning_station(tmp_path, "", clock)
    rt.surveyOnce()
    assert not rt.hasFcFor("cam") and touched(camera) == []
    camera.scan = SCAN_BETAFLIGHT
    clock[0] += fl.SCAN_WAIT_S + 1
    rt.surveyOnce()
    assert rt.hasFcFor("cam")


def test_the_scan_saying_none_replaces_an_old_find_and_says_why(tmp_path):
    rt, camera = scanning_station(tmp_path, "status=none\nquick=0\nunknown=/dev/ttyS2 300\n")
    rt._store["cam"] = {"found": {"port": "/dev/ttyS3", "baud": 115200, "protocol": "MSP", "detail": ""}}
    rt._searched_at.clear()
    rt._active = True
    rt._search("cam", "10.0.0.9")
    assert not rt.hasFcFor("cam") and touched(camera) == []
    line = rt.lineFor("cam")
    assert line["ok"] is False
    # …with the speeds the camera tries and what to set in the controller (audit 2.1.48, U15: a port at 460800/921600)
    assert line["text"].startswith("не знайдено: на ttyS2 невідомий потік, а камера його не розпізнала. ")
    assert "921600" in line["text"] and "115200" in line["text"] and "наступного ввімкнення камери" in line["text"]
    rt._store["cam"]["scan"] = {"status": "none", "hung": "/dev/ttyS3 57600", "found": []}
    rt._store["cam"]["streams"] = []
    assert "зависла на ttyS3 57600" in rt.lineFor("cam")["text"]
    rt._store["cam"]["scan"] = {"status": "found", "found": [{"port": "/dev/ttyS1", "baud": 9600, "protocol": "LTM"}]}
    assert rt.lineFor("cam")["text"] == "не знайдено: на ttyS1 LTM (9600) — станція його не читає"


def test_a_known_flight_controller_silent_at_the_cameras_start_is_waited_for(tmp_path):
    """O15: the camera started before its flight controller (battery later). Its scan found nobody, but it keeps the saved
    controller's ports at its speeds and says so («waiting=»): the station keeps reading there, so the data come by
    themselves, with no search, no change of a speed and no restart of the camera."""
    scan = "status=none\nquick=0\nwaiting=/dev/ttyS3 115200 MSP BTFL\nwaiting_rc=/dev/ttyS2 420000 CRSF\n"
    agent = ReportingAgent(busy=10, uptime=900)
    agent.ready = True
    rt, camera = scanning_station(tmp_path, scan.replace("ttyS2", "ttyS1").replace("ttyS3", "ttyS2"), agent=agent)
    rt.surveyOnce()
    link = {"port": "/dev/ttyS2", "baud": 115200, "protocol": "MSP", "detail": "Betaflight"}
    assert rt._link("cam") == {**link, "rc": {"port": "/dev/ttyS1", "baud": 420000, "protocol": "CRSF"}}
    line = rt.lineFor("cam")
    assert line["ok"] is None and line["text"].endswith(" · чекаю дані"), line
    rt._devices.activeId = "cam"
    rt.setActive(True)
    assert rt.route == "agent" and not rt.streaming
    rt._state = "waiting"
    assert rt.lineFor("cam")["text"].endswith(" · чекаю дані"), "not «another controller»: this one has not spoken yet"
    agent.sink(msp_variant_reply(b"BTFL"))
    APP.processEvents()
    assert rt.streaming and touched(camera) == []
    rt.setActive(False)
    # one CRSF wire for both: one port, no receiver input beside it
    one = "scanner=1\nstatus=none\nwaiting=/dev/ttyS2 420000 CRSF -\nwaiting_rc=/dev/ttyS2 420000 CRSF\n"
    assert fl.scan_link(fl.parse_scan(one)) == {"port": "/dev/ttyS2", "baud": 420000, "protocol": "CRSF", "detail": ""}
    # what answered is always before what is waited for, and a broken line is nobody
    both = fl.parse_scan("scanner=1\n" + SCAN_BETAFLIGHT + "waiting=/dev/ttyS1 57600 MAVLink ARDU\n")
    assert fl.scan_link(both)["port"] == "/dev/ttyS3"
    for bad in ("", "/dev/ttyS3", "/dev/ttyS3 x MSP -", "/etc/passwd 115200 MSP -", "/dev/ttyS3 9600 LTM -"):
        assert fl.scan_link(fl.parse_scan(f"scanner=1\nstatus=none\nwaiting={bad}\n")) is None, bad


def test_no_data_from_a_scanned_flight_controller_says_so_without_an_order(tmp_path):
    rt, _camera = scanning_station(tmp_path, SCAN_BETAFLIGHT)
    rt.surveyOnce()
    rt._state = "waiting"
    said = rt.lineFor("cam")["text"]
    assert "даних немає: можливо, підключено інший польотник" in said and "ерезапустіть" not in said


SCAN_S2 = SCAN_BETAFLIGHT.replace("ttyS2", "ttyS1").replace("ttyS3", "ttyS2")  # the port FakeAgent reads


def test_the_data_come_back_after_the_camera_restarted_soon_after_the_start(tmp_path):
    """Bench 2.1.46, bug 2 (18:07:42): the camera restarted less than a minute after the flight's first look for the
    flight controller. Its scan was older than the restart, a new search was not due yet, and nothing tried again: no
    controller data until landing. A known port gives its data at once; the new scan is read beside it."""
    import time

    agent = ReportingAgent(busy=10, uptime=900)
    agent.ready = True
    clock = [1000.0]
    rt, camera = scanning_station(tmp_path, SCAN_S2, clock, agent=agent)
    rt.surveyOnce()
    rt._devices.activeId = "cam"
    rt._searched_at["cam"] = clock[0]  # the look at «▶»
    rt.setActive(True)
    assert rt.route == "agent" and agent.started == 1
    # The camera restarts in flight: its agent is silent, then its own one answers with the port of its config.
    clock[0] += 50
    agent.ready = agent.flowing = False
    agent.report = {}
    rt._check_route()
    clock[0] += fl.AGENT_GRACE_S + 1
    rt._check_route()
    assert rt.route == ""
    rt._store["cam"]["scan"]["at"] = time.time() - 120
    agent.report = {"uptimeS": 12, "cpuBusy": 60}
    agent.ready = agent.flowing = True
    clock[0] += 1
    rt._after_wait()
    assert rt.route == "agent" and agent.started == 2, "the data are back at once"
    assert touched(camera) == []
    rt.setActive(False)


def test_a_scan_that_missed_the_controller_does_not_stop_data_that_come(tmp_path):
    agent = ReportingAgent(busy=10, uptime=900)
    agent.ready = True
    rt, camera = scanning_station(tmp_path, SCAN_S2, [1000.0], agent=agent)
    rt.surveyOnce()
    rt._devices.activeId = "cam"
    rt.setActive(True)
    agent.sink(msp_variant_reply(b"BTFL"))
    APP.processEvents()
    assert rt.streaming
    rt._apply_scan_read("cam", {"found": None, "streams": [], "scan": {"status": "none", "at": 1.0, "found": []}})
    assert rt.streaming and rt.route == "agent" and rt.hasFcFor("cam")
    rt.setActive(False)


def test_a_look_that_failed_is_repeated_but_never_listens_on_the_ports_again(tmp_path):
    """No answer at «▶» (the camera busy, a lost packet): looked at again a minute later, only by reading the camera's own
    result; a camera without a scanner is not searched in flight, a drone without a controller not asked for ever."""
    clock = [1000.0]
    rt, camera = scanning_station(tmp_path, SCAN_BETAFLIGHT, clock)
    good, looks = rt._shell_for, []

    def fails(host):
        looks.append(host)
        raise OSError("no answer")

    rt._shell_for = fails
    rt._devices.activeId = "cam"
    rt.setActive(True)
    assert len(looks) == 1 and rt._retry.isActive()
    rt._start()
    assert len(looks) == 1 and rt._retry.isActive(), "not more than once a minute, and never a dead end"
    clock[0] += fl.SEARCH_EVERY_S + 1
    camera.scan = None  # an image without the scanner: its ports are not listened to now
    rt._shell_for = good
    rt._start()
    assert touched(camera) == [] and not rt.hasFcFor("cam")
    clock[0] += fl.SEARCH_EVERY_S + 1
    before = len(camera.commands)
    rt._start()
    assert len(camera.commands) == before, "answered: nothing new can come without a restart of the camera"
    rt.setActive(False)
    camera.scan = SCAN_BETAFLIGHT
    rt.setActive(True)
    assert rt.hasFcFor("cam"), "a new flight looks again"
    rt.setActive(False)


def test_the_scan_is_read_again_after_the_camera_restarted(tmp_path):
    import time

    class Agent:
        uptime = 10_000

        def report_for(self, _device):
            return {"uptimeS": self.uptime}

    agent = Agent()
    clock = [1000.0]
    rt, camera = scanning_station(tmp_path, SCAN_BETAFLIGHT, clock, agent=agent)
    rt.surveyOnce()
    assert not rt._scan_stale("cam"), "no restart since the read"
    agent.uptime = 5
    rt._store["cam"]["scan"]["at"] = time.time() - 120
    assert rt._scan_stale("cam")
    camera.scan = "status=found\nport=/dev/ttyS2\nbaud=57600\nprotocol=MAVLink\nfound=/dev/ttyS2 57600 MAVLink ARDU\n"
    rt._active = True
    clock[0] += 61
    rt._start()
    assert rt._link("cam")["port"] == "/dev/ttyS2" and rt._link("cam")["detail"] == "ArduPilot"
    assert touched(camera) == []


# The owner's drone (2.1.5 + Uhiles 0.2.14, 2026-12-10): Betaflight's MSP telemetry on ttyS3, its CRSF receiver input on
# ttyS2 (owner: «на польотнику режим crsf … на камері задіяно 2 порта»): the channels go there as CRSF.
SCAN_TWO_PORTS_OLD = (
    "status=found\nquick=0\nms=5120\nports=3\nport=/dev/ttyS3\nbaud=115200\nprotocol=MSP\nvariant=BTFL\n"
    "found=/dev/ttyS3 115200 MSP BTFL\nfound=/dev/ttyS2 420000 CRSF -\n"
)


def test_the_flight_controllers_crsf_receiver_port_is_where_the_channels_go():
    link = fl.scan_link(fl.parse_scan("scanner=1\n" + SCAN_TWO_PORTS_OLD))
    assert link["port"] == "/dev/ttyS3" and link["protocol"] == "MSP", "telemetry stays on MSP"
    assert link["rc"] == {"port": "/dev/ttyS2", "baud": 420000, "protocol": "CRSF"}
    new = fl.parse_scan("scanner=1\n" + SCAN_TWO_PORTS_OLD + "rc=/dev/ttyS2 420000 CRSF\n")
    assert fl.scan_link(new)["rc"] == link["rc"], "the scan's own «rc=» line (agents from 2026-12-10)"
    none = fl.parse_scan("scanner=1\n" + SCAN_TWO_PORTS_OLD.replace(" CRSF -", " CRSF RX") + "rc=none\n")
    assert "rc" not in fl.scan_link(none), "a receiver sending its channels TO the camera is never driven"
    old_rx = fl.parse_scan("scanner=1\n" + SCAN_TWO_PORTS_OLD.replace(" CRSF -", " CRSF RX"))
    assert "rc" not in fl.scan_link(old_rx)
    only = fl.parse_scan(
        "scanner=1\nstatus=found\nport=/dev/ttyS2\nbaud=420000\nprotocol=CRSF\nfound=/dev/ttyS2 420000 CRSF -\n"
    )
    assert fl.scan_link(only) == {
        "port": "/dev/ttyS2",
        "baud": 420000,
        "protocol": "CRSF",
        "detail": "",
    }, "a CRSF-only flight controller: the channels on its own port, no «rc»"


def test_the_line_names_the_receiver_port(tmp_path):
    rt, camera = scanning_station(tmp_path, SCAN_TWO_PORTS_OLD)
    rt.surveyOnce()
    assert touched(camera) == [], "only read: no port opened, no speed changed"
    assert rt._link("cam")["rc"] == {"port": "/dev/ttyS2", "baud": 420000, "protocol": "CRSF"}
    assert rt.lineFor("cam")["text"] == (
        "Betaflight (MSP) · ttyS3 · 115200 · приймач CRSF: ttyS2 · камера знайшла сама"
    )
    rt._store["cam"]["manual"] = {"port": "/dev/ttyS1", "baud": 115200, "protocol": "MSP"}
    assert rt._link("cam")["port"] == "/dev/ttyS3" and rt._link("cam")["rc"], "an old port by hand: ignored"


def test_a_flight_controller_from_the_stations_old_search_gets_the_cameras_receiver_input(tmp_path):
    """Owner's drone, 2.1.9 + Uhiles 0.2.14 (2026-12-10): the station kept ttyS3 MSP found by its own older SSH search
    (no scan record in fc-link.json), the camera had found and saved its CRSF receiver input on ttyS2, the controls
    went over MSP and Betaflight took no channel. The station now reads the camera's scan (read-only) for such a record,
    and again after every camera restart, never while a port is set by hand."""

    class Agent:
        uptime = None

        def report_for(self, _device):
            return {"uptimeS": self.uptime} if self.uptime else {}

        def fc_ready(self, _link):
            return False

    agent = Agent()
    clock = [1000.0]
    rt, camera = scanning_station(tmp_path, SCAN_TWO_PORTS_OLD + "rc=/dev/ttyS2 420000 CRSF\n", clock, agent=agent)
    rt._store["cam"] = {
        "ports": ["/dev/ttyS1", "/dev/ttyS2", "/dev/ttyS3"],
        "found": {"port": "/dev/ttyS3", "baud": 115200, "protocol": "MSP", "detail": ""},
        "streams": ["/dev/ttyS2"],
    }
    assert "rc" not in rt._link("cam")
    rt._active = True
    rt.refreshScan()
    assert camera.commands == [], "no login while the camera starts (its agent does not answer yet)"
    agent.uptime = 600
    rt.refreshScan()
    assert rt._link("cam")["rc"] == {"port": "/dev/ttyS2", "baud": 420000, "protocol": "CRSF"}
    assert touched(camera) == [], "only read: no port opened, no speed changed"
    assert rt._entry("cam")["scan"]["at"]
    reads = camera.commands.count(fl.SCAN_COMMAND)
    clock[0] += fl.SCAN_REFRESH_S + 1
    rt.refreshScan()
    assert camera.commands.count(fl.SCAN_COMMAND) == reads, "read once a boot"
    agent.uptime = 5  # the camera restarted: its scan may name another flight controller
    rt._store["cam"]["scan"]["at"] = time.time() - 120
    camera.scan = SCAN_BETAFLIGHT
    rt.refreshScan()
    assert camera.commands.count(fl.SCAN_COMMAND) == reads + 1
    assert "rc" not in rt._link("cam"), "the new boot's scan is the truth"
    assert touched(camera) == []


def test_an_image_without_the_scanner_keeps_the_stations_find_and_is_never_searched_again(tmp_path):
    clock = [1000.0]
    agent = type("A", (), {"report_for": lambda _s, _d: {"uptimeS": 600}, "fc_ready": lambda _s, _l: False})()
    rt, camera = scanning_station(tmp_path, None, clock, agent=agent)
    found = {"port": "/dev/ttyS3", "baud": 115200, "protocol": "MSP", "detail": ""}
    rt._store["cam"] = {"found": dict(found)}
    rt._active = True
    rt.refreshScan()
    assert rt._entry("cam")["found"] == found and rt._entry("cam")["scanAbsent"]
    clock[0] += fl.SCAN_REFRESH_S + 1
    rt.refreshScan()
    assert camera.commands.count(fl.SCAN_COMMAND) == 1 and touched(camera) == [], "no search, no second read"
    rt._store["cam"]["manual"] = {"port": "/dev/ttyS1", "baud": 115200, "protocol": "MSP"}
    rt._store["cam"].pop("scanAbsent")
    assert rt._scan_due("cam"), "an old port by hand is ignored (owner 2026-12-10: no port by hand)"


def test_peek_on_the_home_screen_reads_only_the_saved_port_never_searches(tmp_path):
    """Reopened in flight (owner 2026-12-11): the camera's flight controller is read on the home screen only to learn
    the arm state — its saved port, never a search (that listens on every port while the drone may fly)."""
    calls = []
    channel = Channel([])

    def shell(host):
        calls.append(host)
        return Shell(Session(), channel)

    home = type("Home", (), {"activeId": ""})()
    rt = fl.FcLinkRuntime(home, Connections(), shell, tmp_path / "fc.json", may_probe=lambda: True, run_async=False)
    rt.peek("cam")
    assert calls == [] and rt._state != "searching", "nothing saved: no search, even though probing is allowed"
    rt.peek("")
    set_found(rt, "/dev/ttyS2", 115200, "MAVLink")
    rt.peek("cam")
    assert calls and "exec cat /dev/ttyS2" in channel.command, "the saved port is read"
    rt.peek("")
    assert not rt._active and rt._device() == ""


class ParamAgent(FakeAgent):
    def __init__(self):
        super().__init__()
        self.params = []

    def fc_ask_params(self, indexes):
        self.params.append(list(indexes))
        return True


def test_ardupilots_parameters_are_read_through_the_agent(tmp_path):
    """Audit 2.1.37 Є: ArduPilot's ARM switch, rudder arming and battery limits only «went by» before; now the station
    reads them (8 a second through the agent, the whole list, then again a minute later). MSP drones: never."""
    from fc_failsafe import ACTION_PARAMS
    from fc_switches import MAV_PARAM_NAMES

    rt = fl.FcLinkRuntime(Devices(), Connections(), lambda host: None, tmp_path / "fc.json", run_async=False)
    said = type("Mavlink", (), {"telemetry": {"armed": False}, "configure": lambda *a, **k: None})()
    rt._mavlink = said
    agent = ParamAgent()
    rt.use_agent(agent)
    set_found(rt, "/dev/ttyS2", 115200, "MAVLink")
    rt.setActive(True)
    assert rt.route == "agent" and rt._params.isActive()
    rt._params.stop()
    for _ in range(6):
        rt._ask_params()
    asked = [i for batch in agent.params for i in batch]
    # what a vehicle does without a signal is not named any more: not asked (owner 2026-12-25)
    assert {MAV_PARAM_NAMES[i] for i in asked} == set(MAV_PARAM_NAMES) - set(ACTION_PARAMS)
    assert len(asked) == len(set(asked)) and all(len(b) <= 8 for b in agent.params)
    assert all(MAV_PARAM_NAMES[i].endswith("_OPTION") for i in asked[:16]), "which switch is ARM comes first"
    rt._ask_params()
    assert len(agent.params) == 6, "the whole list read: a pause"
    rt.setExternal(True)
    assert not rt._params.isActive(), "a configurator talks to the controller: no questions of ours"
    rt.setActive(False)


def test_the_knobs_are_read_last_and_never_hold_the_list_up(tmp_path):
    """Three more parameters (TUNE, TUNE_CHAN, ICE_START_CHAN): every other one is asked for at the moment it was, the whole
    list takes as many questions, and a controller that answers none of them gets no more than it did."""
    from fc_switches import KNOB_PARAMS, MAV_PARAM_NAMES

    names = [MAV_PARAM_NAMES[i] for i in fl.PARAM_ORDER]
    assert names[-3:] == list(KNOB_PARAMS)
    others = [i for i in range(44)]  # the list of 2.1.53, in its order
    first = lambda i: (  # noqa: E731
        0 if MAV_PARAM_NAMES[i].endswith("_OPTION") else 2 if MAV_PARAM_NAMES[i].endswith("_REVERSED") else 1
    )
    assert list(fl.PARAM_ORDER[:44]) == sorted(others, key=first)
    assert -(-44 // fl.PARAM_BATCH) == -(-len(names) // fl.PARAM_BATCH) == 6

    rt = fl.FcLinkRuntime(Devices(), Connections(), lambda host: None, tmp_path / "fc.json", run_async=False)
    rt._mavlink = type("Mavlink", (), {"telemetry": {}, "configure": lambda *a, **k: None, "switches_known": False})()
    agent = ParamAgent()
    rt.use_agent(agent)
    set_found(rt, "/dev/ttyS2", 115200, "MAVLink")
    rt.setActive(True)
    rt._params.stop()
    for _ in range(18 + fl.PARAM_SWEEP_S):
        rt._ask_params()
    assert len(agent.params) == 18, "three times the list, then the same pause as before"
    rt.setActive(False)


def test_right_after_the_flight_screen_opens_the_data_are_expected_not_missing(tmp_path):
    """Bench 2.1.46: amber «польотник не видно» for 2–5 s at every «▶» with everything fine."""
    rt = fl.FcLinkRuntime(Devices(), Connections(), lambda h: None, tmp_path / "fc.json", run_async=False)
    assert not rt.expecting
    rt.setActive(True)
    assert rt.expecting and rt._first_data.interval() <= 10_000
    rt._first_data.stop()
    assert not rt.expecting, "silence longer than that is said"
    rt.setActive(True)
    rt.setActive(False)
    assert not rt.expecting


# --- audit 2.1.48, S7: the pilot leaves the flight while the controller's SSH login still runs ------------------------
class SlowLogin(Shell):
    """A login (or a step after it) during which something else happens in the station."""

    def __init__(self, session, channel, meanwhile, at="login"):
        super().__init__(session, channel)
        self.closed = []
        channel.close = lambda: self.closed.append("channel")
        self.meanwhile, self.at = meanwhile, at
        if at == "command":
            real = channel.exec_command
            channel.exec_command = lambda command: (real(command), meanwhile())

    def __enter__(self):
        if self.at == "login":
            self.meanwhile()
        return self.session

    def __exit__(self, *exc):
        self.closed.append("shell")
        return False


@pytest.mark.parametrize("at", ["login", "command"])
def test_leaving_the_flight_during_the_login_never_blocks_the_next_flights_data(tmp_path, at):
    msp = MspRuntime()
    logins = []

    def shell(host):
        if not logins:
            late = SlowLogin(Session(), Channel([msp_variant_reply(b"OLD1")]), lambda: rt.setActive(False), at)
            logins.append(late)
            return late
        logins.append(Shell(Session(), Channel([msp_variant_reply(b"INAV")])))
        return logins[-1]

    rt = fl.FcLinkRuntime(Devices(), Connections(), shell, tmp_path / "fc.json", msp=msp, run_async=False)
    set_found(rt, "/dev/ttyS2", 115200, "MSP")
    rt.setActive(True)
    assert rt._channel is None and rt.route == "", "a flight that was left keeps no reader"
    assert logins[0].closed == ["channel", "shell"] or (at == "login" and logins[0].closed == ["shell"])
    if at == "login":
        assert logins[0].channel.command == "", "the port is not opened for a flight that is over"
    rt.setActive(True)
    assert len(logins) == 2, "the next flight logs in"
    assert msp.telemetry["link"]["fcVariant"] == "INAV"


def test_a_reader_that_fails_after_the_login_leaves_no_session_open(tmp_path):
    channel = Channel([])
    late = SlowLogin(Session(), channel, lambda: None)

    def refused(command):
        raise OSError("the camera went away")

    channel.exec_command = refused
    rt = fl.FcLinkRuntime(Devices(), Connections(), lambda h: late, tmp_path / "fc.json", run_async=False)
    set_found(rt, "/dev/ttyS2", 115200, "MSP")
    rt.setActive(True)
    assert "shell" in late.closed and rt._channel is None
