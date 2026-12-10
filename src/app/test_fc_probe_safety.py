"""The flight-controller search never changes a speed under a stream (the owner's SSC30KQ hung that way, 2026-12-07).

A model camera: every UART has a speed (what stty set last) and maybe a flight controller at its own speed, which
streams (MAVLink, Betaflight's OSD) or only answers MSP's question. Bytes at a wrong speed are garbage, as on a wire.
"""

import re

from PySide6.QtCore import QCoreApplication

import fc_link as fl

APP = QCoreApplication.instance() or QCoreApplication([])


def mavlink_bytes(n=3):
    from pymavlink.dialects.v20 import ardupilotmega as mavlink

    m = mavlink.MAVLink(None, srcSystem=1, srcComponent=1)
    out = b""
    for _ in range(n):
        out += m.heartbeat_encode(mavlink.MAV_TYPE_QUADROTOR, mavlink.MAV_AUTOPILOT_ARDUPILOTMEGA, 0, 0, 0).pack(m)
        out += m.attitude_encode(0, 0.1, 0.2, 0.3, 0, 0, 0).pack(m)
    return out


def msp_reply(command=2, payload=b"BTFL"):
    checksum = len(payload) ^ command
    for b in payload:
        checksum ^= b
    return b"$M>" + bytes((len(payload), command)) + payload + bytes((checksum,))


DISPLAYPORT = msp_reply(182, b"\x03\x00\x05\x00ARM") * 40  # Betaflight's OSD stream (MSP DisplayPort)
GARBAGE = bytes(range(7, 250, 3)) * 4


class Uart:
    def __init__(self, fc_baud=0, stream=b"", answer=b"", speed=9600, noise=b"", settable=None):
        self.fc_baud, self.stream, self.answer, self.speed, self.noise = fc_baud, stream, answer, speed, noise
        self.settable = settable or {b for b in fl.BAUDS if b != 420000}  # busybox's stty: standard speeds only

    def output(self, ask):
        if self.stream:
            return self.stream if self.speed == self.fc_baud else GARBAGE
        if ask and self.fc_baud and self.speed == self.fc_baud:
            return self.answer
        return self.noise


class Camera:
    def __init__(self, uarts, hang_log=""):
        self.uarts = uarts
        self.hang_log = hang_log
        self.commands = []
        self.changes = []  # (port, old, new)
        self.under_stream = []  # speed changes while that port's flight controller streamed

    def run(self, command):
        self.commands.append(command)
        if command == fl.LIST_COMMAND:
            return 0, "/dev/ttyS0\n" + "\n".join(self.uarts) + "\n---\nconsole=ttyS0,115200"
        if command == fl.HANG_COMMAND:
            return 0, self.hang_log
        if command == fl.SCAN_COMMAND:  # an image that scans by itself (Uhiles 0.2.13+) answers with its result
            scan = getattr(self, "scan", None)  # None: an older image without the scanner
            return (1, "") if scan is None else (0, "scanner=1\n" + scan)
        if command == fl.READER_BUSY:
            return 0, ""
        assert "/dev/ttyS0" not in command, "the console is never touched"
        speed = re.search(r"stty -F (\S+) 2>/dev/null \| head -n 1", command)
        if speed:
            uart = self.uarts.get(speed.group(1))
            return (0, f"speed {uart.speed} baud; line = 0;") if uart else (3, "")
        port = re.search(r"exec 4<>(\S+)", command).group(1)
        uart = self.uarts.get(port)
        if uart is None:
            return 3, ""
        target = re.search(rf"stty -F {re.escape(port)} (\d+) raw", command)
        if target:
            target = int(target.group(1))
            if "BUSY" in command and len(uart.output(False)) >= fl.QUIET_BYTES:
                return 4, "BUSY"
            assert command.index("begin") < command.index(f"stty -F {port} {target}"), "noted before the change"
            if target not in uart.settable:
                return 3, ""
            if uart.stream and target != uart.speed:
                self.under_stream.append((port, uart.speed, target))
            self.changes.append((port, uart.speed, target))
            uart.speed = target
        data = uart.output("printf" in command)
        return 0, " ".join(f"{b:02x}" for b in data)


def no_pause(_s):
    pass


def owners_drone():
    """Our firmware on the owner's drone: Betaflight's OSD streaming on ttyS3 at 115200, a little noise on ttyS2."""
    return Camera(
        {
            "/dev/ttyS1": Uart(),
            "/dev/ttyS2": Uart(noise=b"\x00\xff"),
            "/dev/ttyS3": Uart(115200, stream=DISPLAYPORT, speed=115200),
        }
    )


def test_a_streaming_betaflight_is_found_by_listening_only():
    camera = owners_drone()
    found = fl.detect(camera, pause=no_pause)
    assert found == {"port": "/dev/ttyS3", "baud": 115200, "protocol": "MSP", "detail": ""}
    assert not any("printf" in c for c in camera.commands), "nothing written"
    assert {new for _p, _o, new in camera.changes} <= {115200}, "no speed but 115200"
    assert camera.under_stream == []


def test_mavlink_at_its_own_speed_is_found_without_any_change():
    camera = Camera({"/dev/ttyS2": Uart(57600, stream=mavlink_bytes(), speed=57600)})
    found = fl.detect(camera, pause=no_pause)
    assert found == {"port": "/dev/ttyS2", "baud": 57600, "protocol": "MAVLink", "detail": "ArduPilot"}
    assert camera.changes == []


def test_a_stream_at_another_speed_is_never_switched_and_the_pilot_is_told():
    """The hang case: an ArduPilot streaming at 57600 on a port at 115200. The station leaves it alone."""
    camera = Camera({"/dev/ttyS1": Uart(), "/dev/ttyS2": Uart(57600, stream=mavlink_bytes(), speed=115200)})
    report = {}
    assert fl.detect(camera, pause=no_pause, report=report) is None
    assert [c for c in camera.changes if c[0] == "/dev/ttyS2"] == []
    assert camera.under_stream == []
    assert report["rows"]["/dev/ttyS2"]["kind"] == "stream"
    assert not any("printf" in c and "/dev/ttyS2" in c for c in camera.commands), "nothing written to it"


def test_a_quiet_betaflight_is_asked_at_every_speed_one_change_at_a_time():
    camera = Camera(
        {
            "/dev/ttyS2": Uart(speed=38400),
            "/dev/ttyS3": Uart(57600, answer=msp_reply(), speed=9600),
        }
    )
    pauses = []
    found = fl.detect(camera, pause=pauses.append)
    assert found == {"port": "/dev/ttyS3", "baud": 57600, "protocol": "MSP", "detail": "Betaflight"}
    asked = [c for c in camera.commands if "printf" in c]
    assert all(c.count("printf") == 1 and fl.MSP_ASK in c for c in asked), "only «which FC are you?»"
    first_57600 = next(i for i, c in enumerate(camera.commands) if "stty -F /dev/ttyS2 57600" in c)
    assert any("printf" in c and "ttyS3" in c for c in camera.commands[:first_57600]), "115200 on all ports first"
    for command in camera.commands:
        if re.search(r"stty -F \S+ \d+ raw", command) and "printf" in command:
            assert "BUSY" in command, "listened again just before the change"
    assert camera.uarts["/dev/ttyS2"].speed == 38400, "the quiet port got its old speed back"
    assert pauses and all(p == fl.PROBE_PAUSE_S for p in pauses)


def test_nothing_found_puts_every_old_speed_back():
    camera = Camera({"/dev/ttyS1": Uart(speed=9600), "/dev/ttyS2": Uart(speed=115200)})
    assert fl.detect(camera, pause=no_pause) is None
    assert camera.uarts["/dev/ttyS1"].speed == 9600 and camera.uarts["/dev/ttyS2"].speed == 115200
    tried = {new for port, _o, new in camera.changes if port == "/dev/ttyS2"}
    assert {57600, 230400, 921600, 460800, 38400, 19200, 9600} <= tried


def test_a_port_that_comes_alive_is_not_switched():
    camera = Camera({"/dev/ttyS2": Uart(speed=115200)})
    original = camera.run

    def run(command):
        if "BUSY" in command:  # the flight controller was just powered: it streams now at 230400
            uart = camera.uarts["/dev/ttyS2"]
            uart.fc_baud, uart.stream = 230400, mavlink_bytes()
        return original(command)

    camera.run = run
    report = {}
    assert fl.detect(camera, pause=no_pause, report=report) is None
    assert camera.changes == [] and report["rows"]["/dev/ttyS2"]["kind"] == "stream"


def test_the_speed_change_the_camera_hung_on_is_never_sent_again(tmp_path):
    log = "BOOT new-boot\nold-boot 1765100000 begin /dev/ttyS3 57600\n"
    assert fl.parse_hang(log) == ("/dev/ttyS3", 57600)
    assert fl.parse_hang("BOOT b1\nb1 1765100000 begin /dev/ttyS3 57600\n") is None, "same boot: the SSH just dropped"
    assert fl.parse_hang("BOOT b2\nb1 1765100000 end /dev/ttyS3 57600\n") is None
    camera = Camera({"/dev/ttyS3": Uart(57600, answer=msp_reply(), speed=115200)}, hang_log=log)
    rt = fl.FcLinkRuntime(
        type("D", (), {"activeId": "cam"})(),
        type("C", (), {"control_host": lambda _s, d: "192.168.0.9"})(),
        lambda host: Shell(camera),
        tmp_path / "fc.json",
        run_async=False,
    )
    rt.search()
    rt.setActive(True)
    assert all(new != 57600 for _p, _o, new in camera.changes)
    assert rt._entry("cam")["avoid"] == [["/dev/ttyS3", 57600]]
    camera.hang_log, camera.changes = "BOOT x\n", []
    rt._searched_at.clear()
    rt._state = "idle"
    rt._start()
    assert all(new != 57600 for _p, _o, new in camera.changes), "remembered by the station, not only the log"


class Shell:
    def __init__(self, session):
        self.session = session

    def __enter__(self):
        return self.session

    def __exit__(self, *exc):
        return False


def test_the_pilot_s_own_speed_is_set_even_under_a_stream():
    """By hand the pilot chose the speed: the station sets it (the first speed of the search) and finds it."""
    camera = Camera({"/dev/ttyS2": Uart(57600, stream=mavlink_bytes(), speed=115200)})
    found = fl.detect(camera, ["/dev/ttyS2"], (57600,), pause=no_pause)
    assert found["baud"] == 57600 and found["protocol"] == "MAVLink"


def test_420000_that_stty_cannot_set_is_skipped():
    camera = Camera({"/dev/ttyS2": Uart(speed=115200)})
    assert fl.detect(camera, pause=no_pause) is None
    assert all(new != 420000 for _p, _o, new in camera.changes)


def test_every_speed_change_is_in_the_camera_s_log_before_and_after():
    command = fl.probe_command("/dev/ttyS3", 57600, 115200, ask=True, guard=True)
    begin, change, end = command.index("begin"), command.index("stty -F /dev/ttyS3 57600"), command.rindex("end ")
    assert command.index("BUSY") < begin < change < end and "sync" in command[begin:change]
    same = fl.probe_command("/dev/ttyS3", 115200, 115200, ask=False, guard=False)
    assert "begin" not in same and "printf" not in same and "stty -F /dev/ttyS3 raw" in same
    for port, baud in (("/dev/ttyS2; reboot", 115200), ("/dev/ttyS2", 12345)):
        try:
            fl.probe_command(port, baud, 115200, ask=False, guard=False)
            raise AssertionError("refused")
        except ValueError:
            pass


def test_the_stream_hint_on_the_flight_controller_line(tmp_path):
    camera = Camera({"/dev/ttyS2": Uart(57600, stream=mavlink_bytes(), speed=115200)})
    rt = fl.FcLinkRuntime(
        type("D", (), {"activeId": "cam"})(),
        type("C", (), {"control_host": lambda _s, d: "192.168.0.9"})(),
        lambda host: Shell(camera),
        tmp_path / "fc.json",
        run_async=False,
    )
    rt.setActive(True)
    assert "ttyS2" in rt.text and "оновіть прошивку" in rt.text and "вручну" not in rt.text


def test_a_fast_mavlink_stream_without_a_heartbeat_in_the_first_look_is_still_named():
    """2048 bytes of a fast ArduPilot stream may miss its once-a-second HEARTBEAT (e2e on CI, 2026-12-07)."""
    from pymavlink.dialects.v20 import ardupilotmega as mavlink

    m = mavlink.MAVLink(None, srcSystem=1, srcComponent=1)
    no_beat = b"".join(m.attitude_encode(0, 0.1, 0.2, 0.3, 0, 0, 0).pack(m) for _ in range(5))

    class FastMavlink(Uart):
        def output(self, ask):
            return mavlink_bytes() if self.long_look else no_beat

    uart = FastMavlink(115200, stream=no_beat, speed=115200)
    camera = Camera({"/dev/ttyS2": uart})
    original_run = camera.run

    def run(command):
        uart.long_look = "head -c 65536" in command
        return original_run(command)

    camera.run = run
    found = fl.detect(camera, bauds=(115200,), pause=no_pause)
    assert found["protocol"] == "MAVLink" and found["detail"] == "ArduPilot"
    assert camera.changes == [], "the second look changes no speed"
