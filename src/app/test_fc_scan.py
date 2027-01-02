"""The camera finds its flight controller itself at boot (uhagent --scan-fc, Uhiles S00uhfc; owner 2026-12-10:
«польотник визначався автоматично і бaудрейт його теж»). Flight controllers on pseudo-terminals that talk only when
the camera's side is at their speed (else garbage, like a wire)."""

from __future__ import annotations

import os
import struct
import subprocess
import threading
import time
from pathlib import Path

import pytest

SOURCE = Path(__file__).resolve().parents[1] / "agent" / "uhagent.c"
TCGETS2 = 0x802C542A  # _IOR('T', 0x2A, struct termios2): x86-64 / generic


@pytest.fixture(scope="module")
def binary(tmp_path_factory, request):
    if os.environ.get("UHAGENT_BINARY") and os.name != "nt":  # a build made elsewhere (zig, no gcc here)
        return Path(os.environ["UHAGENT_BINARY"])
    cc = request.getfixturevalue("agent_cc")  # conftest: the agent is a Linux program, a skip is named loudly
    out = tmp_path_factory.mktemp("agent") / "uhagent"
    subprocess.run([cc, "-Wall", "-Werror", "-O2", "-pthread", "-o", str(out), str(SOURCE)], check=True)
    return out


def msp_answer(cmd: int, payload: bytes) -> bytes:
    body = bytes([len(payload), cmd]) + payload
    x = 0
    for b in body:
        x ^= b
    return b"$M>" + body + bytes([x])


def crsf_frame(kind: int, payload: bytes) -> bytes:
    def crc8(data):
        c = 0
        for a in data:
            c ^= a
            for _ in range(8):
                c = ((c << 1) ^ 0xD5) & 0xFF if c & 0x80 else (c << 1) & 0xFF
        return c

    body = bytes([kind]) + payload
    return bytes([0xC8, len(body) + 1]) + body + bytes([crc8(body)])


class FakeFc:
    """One flight controller on a pseudo-terminal. kind: «msp» (Betaflight: quiet, answers MSP questions), «mavlink»
    (ArduPilot: a heartbeat a second and attitude 10×/s), «crsf» (a stream). Counts what the camera wrote to it."""

    def __init__(self, kind: str, baud: int):
        import tty

        self.kind, self.baud = kind, baud
        self.master, self.slave = os.openpty()
        tty.setraw(self.slave)
        os.set_blocking(self.master, False)
        self.path = os.ttyname(self.slave)
        self.written = b""
        self.stop = False
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def speed(self) -> int:
        import fcntl

        try:
            raw = fcntl.ioctl(self.slave, TCGETS2, bytes(44))
        except OSError:
            return 0
        return struct.unpack_from("<I", raw, 36)[0]

    def _send(self, data: bytes):
        if self.speed() != self.baud:
            data = bytes((b * 37 + 11) & 0xFF for b in data)  # a UART at the wrong speed: never a valid packet
        try:
            os.write(self.master, data)
        except OSError:
            pass

    def _run(self):
        from pymavlink.dialects.v20 import ardupilotmega as mavlink

        mav = mavlink.MAVLink(None, srcSystem=1, srcComponent=1)
        tick = 0
        while not self.stop:
            time.sleep(0.02)
            tick += 1
            try:
                got = os.read(self.master, 4096)
            except (BlockingIOError, OSError):
                got = b""
            if got:
                self.written += got
            if self.kind == "msp" and got and self.speed() == self.baud:
                if b"$M<\x00\x01\x01" in got:
                    self._send(msp_answer(1, bytes([0, 1, 46])))
                if b"$M<\x00\x02\x02" in got:
                    self._send(msp_answer(2, b"BTFL"))
            elif self.kind == "mavlink":
                if tick % 50 == 0:
                    self._send(mav.heartbeat_encode(2, 3, 81, 0, 3).pack(mav))
                if tick % 5 == 0:
                    self._send(mav.attitude_encode(tick, 0.1, 0.2, 0.3, 0, 0, 0).pack(mav))
            elif self.kind == "crsf" and tick % 2 == 0:
                self._send(crsf_frame(0x1E, bytes(6)))  # attitude
            elif self.kind == "crsfrx" and tick % 2 == 0:
                self._send(crsf_frame(0x16, bytes(22)))  # a radio receiver's channels, TO the camera

    def close(self):
        self.stop = True
        self.thread.join(1)
        for fd in (self.master, self.slave):
            try:
                os.close(fd)
            except OSError:
                pass


@pytest.fixture
def fcs():
    made = []

    def make(kind, baud):
        fc = FakeFc(kind, baud)
        made.append(fc)
        return fc

    yield make
    for fc in made:
        fc.close()


def scan(binary, tmp_path, ports, extra=()):
    (tmp_path / "bootid").write_text(getattr(scan, "boot", "boot-1") + "\n")
    args = [str(binary), "--scan-fc", "--ports", " ".join(ports)]
    for name in ("state", "conf", "list", "log", "avoid", "bootid"):
        args += [f"--{name}", str(tmp_path / name)]
    args += ["--listen", "150", "--probe", "200", "--slow-probe", "1100", *extra]
    started = time.monotonic()
    subprocess.run(args, check=True, timeout=60, capture_output=True)
    took = time.monotonic() - started
    state = {}
    found = []
    for line in (tmp_path / "state").read_text().splitlines():
        key, _, value = line.partition("=")
        if key == "found":
            found.append(value)
        else:
            state[key] = value
    state["found"] = found
    return state, took


def test_both_flight_controllers_are_found_with_their_speeds(binary, tmp_path, fcs):
    bf, ap, empty = fcs("msp", 115200), fcs("mavlink", 57600), fcs("none", 0)
    state, _took = scan(binary, tmp_path, [bf.path, ap.path, empty.path])
    assert state["status"] == "found" and state["quick"] == "0"
    assert state["port"] == bf.path and state["baud"] == "115200" and state["protocol"] == "MSP"
    assert state["variant"] == "BTFL"
    assert f"{bf.path} 115200 MSP BTFL" in state["found"]
    assert f"{ap.path} 57600 MAVLink ARDU" in state["found"]
    assert (tmp_path / "conf").read_text() == f"port={bf.path}\nbaud=115200\nprotocol=MSP\nvariant=BTFL\nrc=none\n"
    log = (tmp_path / "log").read_text()
    assert f"begin {ap.path} 57600" in log and f"end {ap.path} 57600" in log, "every change noted first"
    probes = b"$M<\x00\x01\x01$M<\x00\x02\x02"  # MSP_API_VERSION, MSP_FC_VARIANT (then MAVLink's request)
    for fc in (bf, ap, empty):  # nothing but the read-only questions is ever written to a port
        chunks = [c for c in fc.written.split(probes) if c]
        assert all(c[:1] == b"\xfd" and c[7] == 76 for c in chunks), fc.written  # COMMAND_LONG only


def test_a_saved_flight_controller_is_taken_in_under_a_second(binary, tmp_path, fcs):
    bf, ap = fcs("msp", 115200), fcs("mavlink", 57600)
    scan(binary, tmp_path, [bf.path, ap.path])
    log_before = (tmp_path / "log").read_text()
    conf_before = (tmp_path / "conf").stat().st_mtime_ns
    state, took = scan(binary, tmp_path, [bf.path, ap.path])
    assert state["status"] == "found" and state["quick"] == "1" and state["port"] == bf.path
    assert int(state["ms"]) < 1000 and took < 2
    assert (tmp_path / "conf").stat().st_mtime_ns == conf_before, "the flash is not written when nothing changed"
    assert (tmp_path / "log").read_text() == log_before, "already at its speed: no change at all"


def test_another_flight_controller_is_found_at_the_next_boot(binary, tmp_path, fcs):
    """Owner: «підключаєш будь-який польотник, камера сканує і зберігає»: the saved one gone, a CRSF one at 420000."""
    bf = fcs("msp", 115200)
    scan(binary, tmp_path, [bf.path])
    bf.close()
    crsf = fcs("crsf", 420000)
    (tmp_path / "conf").write_text(f"port={crsf.path}\nbaud=115200\nprotocol=MSP\nvariant=BTFL\n")
    state, _ = scan(binary, tmp_path, [crsf.path])
    assert state["status"] == "found" and state["quick"] == "0"
    assert state["protocol"] == "CRSF" and state["baud"] == "420000", state
    assert "baud=420000" in (tmp_path / "conf").read_text()


def test_a_reset_in_the_middle_of_a_change_is_never_repeated(binary, tmp_path, fcs):
    """A watchdog reset during detection must not loop: the «begin» left by the earlier boot = that port and speed are
    skipped from then on, and the state says so once."""
    ap = fcs("mavlink", 57600)
    (tmp_path / "log").write_text(f"boot-0 100 begin {ap.path} 57600\n")
    scan.boot = "boot-1"
    state, _ = scan(binary, tmp_path, [ap.path])
    assert state["hung"] == f"{ap.path} 57600" and state["status"] == "none", state
    assert (tmp_path / "avoid").read_text() == f"{ap.path} 57600\n"
    assert f"begin {ap.path} 57600" not in (tmp_path / "log").read_text().split("hung", 1)[1]
    scan.boot = "boot-2"
    state, _ = scan(binary, tmp_path, [ap.path])
    assert "hung" not in state and state["status"] == "none", "said once; still never tried"
    scan.boot = "boot-1"


def test_nothing_connected_says_none_and_lists_the_held_ports(binary, tmp_path, fcs):
    empty = fcs("none", 0)
    state, took = scan(binary, tmp_path, [empty.path], extra=("--hold", "--pid", str(tmp_path / "pid")))
    assert state["status"] == "none" and state["found"] == []
    assert not (tmp_path / "conf").exists()
    assert took < 8
    pid = int((tmp_path / "pid").read_text())
    try:
        held = [os.readlink(f"/proc/{pid}/fd/{fd}") for fd in os.listdir(f"/proc/{pid}/fd")]
        assert empty.path in held, "the port stays open for the rest of the boot"
        assert (tmp_path / "list").read_text().split()[0] == empty.path
    finally:
        os.kill(pid, 9)


def test_thirty_boots_in_a_row_take_the_saved_flight_controller_quickly(binary, tmp_path, fcs):
    """Peer request (2026-12-10): ≥30 boots with the flight controller connected, virtual first."""
    bf, ap = fcs("msp", 115200), fcs("mavlink", 57600)
    times = []
    try:
        for boot in range(30):
            scan.boot = f"boot-{boot + 10}"
            state, took = scan(binary, tmp_path, [bf.path, ap.path])
            assert state["status"] == "found" and state["port"] == bf.path and state["baud"] == "115200", (boot, state)
            assert state["quick"] == ("0" if boot == 0 else "1"), (boot, state)
            times.append(took)
    finally:
        scan.boot = "boot-1"
    assert max(times[1:]) < 2, times
    assert len((tmp_path / "log").read_text().splitlines()) <= 120, "the flash log stays small"
    assert not (tmp_path / "avoid").exists()


def test_resets_in_the_middle_of_a_scan_never_loop(binary, tmp_path, fcs):
    """A watchdog reset at any moment of the scan (killed here) and the next boot still finishes and finds the flight
    controller; a reset inside a speed change marks only that one change."""
    import random

    rng = random.Random(7)
    bf, ap = fcs("msp", 115200), fcs("mavlink", 57600)
    try:
        for boot in range(10):
            scan.boot = f"cut-{boot}"
            (tmp_path / "bootid").write_text(scan.boot + "\n")
            (tmp_path / "conf").unlink(missing_ok=True)  # a full scan every time: the long, risky one
            args = [str(binary), "--scan-fc", "--ports", f"{bf.path} {ap.path}"]
            for name in ("state", "conf", "list", "log", "avoid", "bootid"):
                args += [f"--{name}", str(tmp_path / name)]
            proc = subprocess.Popen(args + ["--listen", "150", "--probe", "200"], stdout=subprocess.DEVNULL)
            time.sleep(rng.uniform(0.05, 2.5))
            proc.kill()
            proc.wait()
            scan.boot = f"after-{boot}"
            state, took = scan(binary, tmp_path, [bf.path, ap.path])
            assert state["status"] in ("found", "none") and took < 15, (boot, state)
            avoided = (tmp_path / "avoid").read_text().splitlines() if (tmp_path / "avoid").exists() else []
            if f"{bf.path} 115200" not in avoided:
                assert state["port"] == bf.path, (boot, state)
            assert len(avoided) <= boot + 1, "at most the one change each reset was in"
    finally:
        scan.boot = "boot-1"


def test_the_flight_controllers_crsf_receiver_input_is_named_beside_its_msp_port(binary, tmp_path, fcs):
    """The owner's drone (2026-12-10): Betaflight's MSP on one UART, its CRSF receiver input on another («на польотнику
    режим crsf … на камері задіяно 2 порта»): the scan names the second as «rc=», where the channels go."""
    bf, crsf = fcs("msp", 115200), fcs("crsf", 420000)
    state, _ = scan(binary, tmp_path, [bf.path, crsf.path])
    assert state["port"] == bf.path and state["protocol"] == "MSP", "telemetry: MSP first"
    assert f"{crsf.path} 420000 CRSF -" in state["found"]
    assert state["rc"] == f"{crsf.path} 420000 CRSF"
    assert (tmp_path / "conf").read_text().endswith(f"rc={crsf.path} 420000 CRSF\n")
    # The next boot: both checked at their speeds, quickly; nothing written to the flash.
    conf_before = (tmp_path / "conf").stat().st_mtime_ns
    state, took = scan(binary, tmp_path, [bf.path, crsf.path])
    assert state["quick"] == "1" and state["rc"] == f"{crsf.path} 420000 CRSF" and took < 3, state
    assert (tmp_path / "conf").stat().st_mtime_ns == conf_before
    # The receiver input gone: a full scan, «rc» gone.
    crsf.close()
    state, _ = scan(binary, tmp_path, [bf.path])
    assert state["quick"] == "0" and "rc" not in state
    assert (tmp_path / "conf").read_text().endswith("rc=none\n")


def test_a_receiver_sending_its_channels_to_the_camera_is_never_the_receiver_input(binary, tmp_path, fcs):
    bf, rx = fcs("msp", 115200), fcs("crsfrx", 420000)
    state, _ = scan(binary, tmp_path, [bf.path, rx.path])
    assert f"{rx.path} 420000 CRSF RX" in state["found"] and "rc" not in state


def test_a_conf_from_an_older_scan_gets_one_full_scan(binary, tmp_path, fcs):
    """An older scanner saved no «rc=»: the first boot with this one scans every port once (a CRSF input beside the
    saved MSP port is found), then boots are quick again."""
    bf, crsf = fcs("msp", 115200), fcs("crsf", 420000)
    (tmp_path / "conf").write_text(f"port={bf.path}\nbaud=115200\nprotocol=MSP\nvariant=BTFL\n")
    state, _ = scan(binary, tmp_path, [bf.path, crsf.path])
    assert state["quick"] == "0" and state["rc"] == f"{crsf.path} 420000 CRSF"
    state, _ = scan(binary, tmp_path, [bf.path, crsf.path])
    assert state["quick"] == "1"


def test_msp_and_the_crsf_receiver_input_are_both_named_at_every_boot(binary, tmp_path, fcs):
    """Real drone 2026-12-10 (2.1.5 + Uhiles 0.2.14, 10 power cycles): the older quick path kept only the saved MSP
    port, the CRSF input was gone from boot 2 on. Now the conf keeps both and every quick boot checks and names both
    (the CRSF one by the same proof as the full scan: the flight controller's own CRSF frames, only listened to)."""
    bf, crsf = fcs("msp", 115200), fcs("crsf", 420000)
    for boot in range(1, 6):
        scan.boot = f"boot-{boot}"
        try:
            state, took = scan(binary, tmp_path, [bf.path, crsf.path])
        finally:
            del scan.boot
        assert state["quick"] == ("0" if boot == 1 else "1"), (boot, state)
        assert f"{bf.path} 115200 MSP BTFL" in state["found"], (boot, state)
        assert f"{crsf.path} 420000 CRSF -" in state["found"], (boot, state)
        assert state["port"] == bf.path and state["rc"] == f"{crsf.path} 420000 CRSF", (boot, state)
        if boot > 1:
            assert took < 3, (boot, took)


def held_scan(binary, tmp_path, ports, extra=()):
    """A boot's scan that keeps the ports open: {port: the speed it left it at} and the holder's pid."""
    state, _took = scan(binary, tmp_path, ports, extra=("--hold", "--pid", str(tmp_path / "pid"), *extra))
    listed = dict(line.split() for line in (tmp_path / "list").read_text().splitlines())
    for _ in range(50):
        if (tmp_path / "pid").exists() and (tmp_path / "pid").read_text().strip():
            break
        time.sleep(0.02)
    return state, listed, int((tmp_path / "pid").read_text())


def kernel_default(fc):
    """The port as the camera's kernel gives it at a boot: 9600."""
    import termios

    attr = termios.tcgetattr(fc.slave)
    attr[4] = attr[5] = termios.B9600
    termios.tcsetattr(fc.slave, termios.TCSANOW, attr)


def test_a_known_flight_controller_powered_after_the_camera_finds_its_ports_at_its_speeds(binary, tmp_path, fcs):
    """O15 / O16: a flight controller silent during the boot's scan (battery later, a slow start). Its ports used to go
    back to the speed they had, so the agent never read it: the station had one change of a speed a boot for it, made
    under the video. Now they wait at the saved speeds, set before the video starts, and nobody touches them again."""
    bf, crsf, empty = fcs("msp", 57600), fcs("crsf", 420000), fcs("none", 0)
    ports = [bf.path, crsf.path, empty.path]
    scan(binary, tmp_path, ports)
    conf = (tmp_path / "conf").read_text()
    assert conf == f"port={bf.path}\nbaud=57600\nprotocol=MSP\nvariant=BTFL\nrc={crsf.path} 420000 CRSF\n"
    bf.kind = crsf.kind = "none"  # the next boot: the flight controller has no power yet
    for fc in (bf, crsf, empty):
        kernel_default(fc)
    state, listed, pid = held_scan(binary, tmp_path, ports, ("--wake", "300"))
    try:
        assert state["status"] == "none" and "port" not in state and "rc" not in state
        assert state["waiting"] == f"{bf.path} 57600 MSP BTFL" and state["waiting_rc"] == f"{crsf.path} 420000 CRSF"
        assert (bf.speed(), crsf.speed()) == (57600, 420000), "left at another speed: the late one is garbage"
        assert listed == {bf.path: "57600", crsf.path: "420000", empty.path: "9600"}
        assert empty.speed() == 9600, "a port nobody was ever found on keeps its own"
        assert (tmp_path / "conf").read_text() == conf, "a silent boot never forgets the flight controller"
        # powered now: it is heard at once, at that speed, with no change of any port
        bf.kind, bf.written = "msp", b""
        crsf.written = b""
        agent = os.open(bf.path, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)  # as the agent reads it: no speed set
        os.write(agent, b"$M<\x00\x01\x01")
        time.sleep(0.8)
        heard = os.read(agent, 64)
        os.close(agent)
        assert heard == msp_answer(1, bytes([0, 1, 46]))
        assert set(crsf.written) == {0}, "the receiver input is kept awake for the one that comes later, and only that"
    finally:
        os.kill(pid, 9)


def test_a_controller_with_one_crsf_wire_is_waited_for_too(binary, tmp_path, fcs):
    """Its saved port and its receiver input are one port: named as waited for, and kept awake."""
    crsf = fcs("crsf", 420000)
    scan(binary, tmp_path, [crsf.path])
    assert f"port={crsf.path}\n" in (tmp_path / "conf").read_text()
    assert f"rc={crsf.path} 420000 CRSF\n" in (tmp_path / "conf").read_text()
    crsf.kind = "none"  # the next boot: no power yet
    kernel_default(crsf)
    state, listed, pid = held_scan(binary, tmp_path, [crsf.path], ("--wake", "300"))
    try:
        assert state["status"] == "none" and listed == {crsf.path: "420000"}
        assert state["waiting"].startswith(f"{crsf.path} 420000 CRSF "), state
        crsf.written = b""
        time.sleep(0.8)
        assert set(crsf.written) == {0}
    finally:
        os.kill(pid, 9)


def test_nothing_is_written_to_the_old_receiver_port_when_another_controller_answers(binary, tmp_path, fcs):
    """The drone got another flight controller on another port: the old one is not coming."""
    old, other = fcs("none", 0), fcs("msp", 115200)
    (tmp_path / "conf").write_text(
        f"port={old.path}\nbaud=420000\nprotocol=CRSF\nvariant=\nrc={old.path} 420000 CRSF\n"
    )
    state, _listed, pid = held_scan(binary, tmp_path, [old.path, other.path], ("--wake", "300"))
    try:
        assert state["status"] == "found" and state["port"] == other.path and "waiting" not in state
        old.written = b""
        time.sleep(0.8)
        assert old.written == b""
    finally:
        os.kill(pid, 9)


def test_a_speed_that_once_hung_the_camera_is_not_waited_at(binary, tmp_path, fcs):
    """The speed the camera hung on is left out; the same controller's other port still waits at its own."""
    hung, crsf = fcs("none", 0), fcs("none", 0)
    for fc in (hung, crsf):
        kernel_default(fc)
    (tmp_path / "conf").write_text(
        f"port={hung.path}\nbaud=57600\nprotocol=MAVLink\nvariant=ARDU\nrc={crsf.path} 420000 CRSF\n"
    )
    (tmp_path / "avoid").write_text(f"{hung.path} 57600\n")
    state, _took = scan(binary, tmp_path, [hung.path, crsf.path])
    assert hung.speed() == 9600 and "waiting" not in state
    assert crsf.speed() == 420000
