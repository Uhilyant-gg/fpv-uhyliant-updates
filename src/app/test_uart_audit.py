"""The camera UART audit: what each serial port carries and whether an RC input is visible."""

from PySide6.QtCore import QCoreApplication

import uart_audit as ua


def fl_bauds():
    import fc_link

    return fc_link.BAUDS


APP = QCoreApplication.instance() or QCoreApplication([])

INFO = (
    "MODEL:OpenIPC SSC338Q\n"
    "ARCH:aarch64\n"
    "MEM:118MB total, 41MB free\n"
    "KERNEL:4.9.37\n"
    "PORTS:\n"
    "/dev/ttyAMA0\n"
    "/dev/ttyS2\n"
    "/dev/ttyS3\n"
    "---\n"
    "CMDLINE:console=ttyAMA0,115200 root=/dev/mtdblock3"
)


def mavlink_hex(n=3):
    from pymavlink.dialects.v20 import ardupilotmega as mavlink

    m = mavlink.MAVLink(None, srcSystem=1, srcComponent=1)
    out = b""
    for _ in range(n):
        out += m.heartbeat_encode(mavlink.MAV_TYPE_QUADROTOR, mavlink.MAV_AUTOPILOT_ARDUPILOTMEGA, 0, 0, 0).pack(m)
        out += m.attitude_encode(0, 0.1, 0.2, 0.3, 0, 0, 0).pack(m)
    return " ".join(f"{b:02x}" for b in out)


def msp_hex(name=b"BTFL"):
    payload = name
    checksum = len(payload) ^ 2
    for b in payload:
        checksum ^= b
    data = b"$M>" + bytes((len(payload), 2)) + payload + bytes((checksum,))
    return " ".join(f"{b:02x}" for b in b"\x00\xff" + data)


def crsf_hex():
    from crsf_runtime import crc8_dvb_s2

    body = bytes((0x08,)) + b"\x00\x98\x00\x0c\x00\x00\x01\x4b"
    frame = bytes((0xC8, len(body) + 1)) + body + bytes((crc8_dvb_s2(body),))
    return " ".join(f"{b:02x}" for b in frame * 2)


class Session:
    def __init__(self, ports: dict):
        self.ports = ports
        self.commands = []

    def run(self, command):
        self.commands.append(command)
        if command == ua.INFO_COMMAND:
            return 0, INFO
        for (port, baud), payload in self.ports.items():
            if f"{port} {baud}" in command:
                return 0, payload
        return 0, "00 ff 00 ff"


def test_a_telemetry_port_and_an_rc_input_are_told_apart():
    session = Session({("/dev/ttyS2", 57600): mavlink_hex(), ("/dev/ttyS3", 420000): crsf_hex()})
    report = ua.audit(session, bauds=fl_bauds(), pause=lambda s: None)
    protocols = {row["port"]: row["protocol"] for row in report["rows"]}
    assert protocols == {"/dev/ttyS2": "MAVLink", "/dev/ttyS3": "CRSF"}
    assert report["verdict"]["control"] is True and report["verdict"]["telemetry"] is True
    assert "два UART" in report["text"]
    assert "RC-вхід" in report["text"]
    assert "ttyAMA0" not in protocols, "the camera console is never touched"


def test_betaflight_gives_msp_and_its_name():
    session = Session({("/dev/ttyS2", 115200): msp_hex(b"BTFL")})
    report = ua.audit(session, bauds=fl_bauds(), pause=lambda s: None)
    row = next(r for r in report["rows"] if r["protocol"])
    assert row["protocol"] == "MSP" and row["detail"] == "Betaflight"
    assert report["verdict"]["control"] is False
    assert "телеметрію/OSD" in report["verdict"]["text"]


def test_silence_is_reported_as_silence_not_as_a_guess():
    session = Session({})
    report = ua.audit(session, bauds=fl_bauds(), pause=lambda s: None)
    assert all(row["protocol"] == "" for row in report["rows"])
    assert "тихо" in report["text"]


def test_closed_ports_are_reported_as_no_access():
    class Closed(Session):
        def run(self, command):
            if command == ua.INFO_COMMAND:
                return 0, INFO
            return 3, ""

    report = ua.audit(Closed({}), pause=lambda s: None)
    assert all(row["denied"] for row in report["rows"])
    assert "недоступні" in report["verdict"]["text"]


def test_the_audit_sends_no_control_frames():
    from fc_link import MSP_ASK

    session = Session({("/dev/ttyS2", 57600): mavlink_hex()})
    ua.audit(session, pause=lambda s: None)
    for command in session.commands:
        if "printf" not in command:
            continue
        # The only bytes written are the short MSP "who are you?" question, never an RC frame.
        assert command.count("printf") == 1 and f"printf '{MSP_ASK}' >&4" in command, command


def test_an_unknown_stream_is_reported_and_never_switched():
    import fc_link
    from test_fc_probe_safety import Camera, Uart, mavlink_bytes

    camera = Camera({"/dev/ttyS2": Uart(57600, stream=mavlink_bytes(), speed=115200), "/dev/ttyS3": Uart()})
    camera.run_info = camera.run

    def run(command):
        if command == ua.INFO_COMMAND:
            return 0, INFO
        return camera.run_info(command)

    camera.run = run
    report = ua.audit(camera, bauds=fc_link.AUTO_BAUDS, pause=lambda s: None)
    row = next(r for r in report["rows"] if r["port"] == "/dev/ttyS2")
    assert row["stream"] and not row["protocol"]
    assert camera.under_stream == []
    assert "невідомий потік" in report["text"] and "вручну" in report["verdict"]["text"]


def test_info_is_parsed_without_guessing():
    info = ua.parse_info(INFO)
    assert info["model"] == "OpenIPC SSC338Q"
    assert info["arch"] == "aarch64"
    assert info["ports"] == ["/dev/ttyS2", "/dev/ttyS3"]
    assert "console=ttyAMA0" in info["cmdline"]


def test_the_station_shows_the_audit_report(tmp_path):
    import fc_link as fl

    class Shell:
        def __init__(self, session):
            self.session = session

        def __enter__(self):
            return self.session

        def __exit__(self, *exc):
            return False

    class Devices:
        activeId = "cam"

    class Connections:
        def control_host(self, device_id):
            return "192.168.1.10"

    session = Session({("/dev/ttyS2", 115200): mavlink_hex(), ("/dev/ttyS3", 115200): crsf_hex()})
    runtime = fl.FcLinkRuntime(
        Devices(),
        Connections(),
        lambda host: Shell(session),
        tmp_path / "fc.json",
        may_probe=lambda: True,
        run_async=False,
    )
    runtime.auditUarts()
    assert runtime.auditBusy is False
    assert "RC-вхід" in runtime.uartAuditText
    assert runtime.uartAudit["verdict"]["control"] is True
    assert {row["port"] for row in runtime.uartAudit["rows"]} == {"/dev/ttyS2", "/dev/ttyS3"}


def test_audit_of_another_camera_from_its_settings(tmp_path):
    import fc_link as fl

    class Shell:
        def __init__(self, session):
            self.session = session

        def __enter__(self):
            return self.session

        def __exit__(self, *exc):
            return False

    hosts = []

    class Devices:
        activeId = ""

    class Connections:
        def control_host(self, device_id):
            return {"other": "192.168.1.20"}.get(device_id, "")

    session = Session({("/dev/ttyS2", 57600): mavlink_hex()})

    def shell(host):
        hosts.append(host)
        return Shell(session)

    runtime = fl.FcLinkRuntime(
        Devices(), Connections(), shell, tmp_path / "fc.json", may_probe=lambda: True, run_async=False
    )
    runtime.auditUartsFor("other")
    assert hosts == ["192.168.1.20"] and runtime.uartAuditFor == "other" and runtime.uartAudit["rows"]
