"""The camera agent: the real C program (built natively here) takes the station's frames and feeds the
flight controller; its failsafe; the key; the station side."""

import os
import shutil
import socket
import struct
import subprocess
import time
from pathlib import Path

import pytest
from PySide6.QtCore import QCoreApplication

import camera_agent as ca

app = QCoreApplication.instance() or QCoreApplication([])
ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "src" / "agent" / "uhagent.c"
KEY = bytes(range(16))


@pytest.fixture(scope="module")
def agent_binary(tmp_path_factory):
    cc = shutil.which("gcc") or shutil.which("cc") or shutil.which("clang")
    if not cc or os.name == "nt":  # the agent is a Linux program
        pytest.skip("no C compiler")
    out = tmp_path_factory.mktemp("agent") / "uhagent"
    subprocess.run([cc, "-Wall", "-Werror", "-O2", "-o", str(out), str(SOURCE)], check=True)
    return out


def free_port():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def start(tmp_path, binary, protocol="MSP", failsafe="stop", values=None):
    out = tmp_path / "uart"
    out.write_bytes(b"")
    port = free_port()
    conf = ca.config_text({"port": str(out), "baud": 115200, "protocol": protocol}, KEY, failsafe, values or [])
    conf = conf.replace(f"udp={ca.UDP_PORT}", f"udp={port}")
    (tmp_path / "conf").write_text(conf)
    proc = subprocess.Popen([str(binary), str(tmp_path / "conf")])
    time.sleep(0.2)
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.settimeout(1)
    return proc, sock, ("127.0.0.1", port), out


def msp_frames(data):
    frames, i = [], 0
    while i + 6 <= len(data):
        assert data[i : i + 3] == b"$M<"
        size, cmd = data[i + 3], data[i + 4]
        payload = data[i + 5 : i + 5 + size]
        check = 0
        for b in data[i + 3 : i + 5 + size]:
            check ^= b
        assert check == data[i + 5 + size] and cmd == 200
        frames.append(list(struct.unpack(f"<{size // 2}H", payload)))
        i += 6 + size
    return frames


def status(sock, addr, seq):
    sock.sendto(ca.build_frame(seq, [], KEY, kind=2), addr)
    return ca.parse_status(sock.recv(64))


def test_msp_channels_then_stop_failsafe(tmp_path, agent_binary):
    proc, sock, addr, out = start(tmp_path, agent_binary)
    try:
        assert status(sock, addr, 1)["state"] == "idle"
        assert out.read_bytes() == b"", "nothing on the wire before the station sends"
        for seq in range(2, 12):
            sock.sendto(ca.build_frame(seq, [1500, 1600, 1000, 1400, 2000, 1000], KEY), addr)
            time.sleep(0.02)
        st = status(sock, addr, 12)
        assert st["state"] == "active" and st["frames"] == 10 and st["ageMs"] < 200
        frames = msp_frames(out.read_bytes())
        assert frames and frames[-1] == [1500, 1600, 1000, 1400, 2000, 1000]
        time.sleep(0.8)
        assert status(sock, addr, 13)["state"] == "failsafe"
        size = len(out.read_bytes())
        time.sleep(0.3)
        assert len(out.read_bytes()) == size, "«Без сигналу»: nothing is sent, the FC's own failsafe"
    finally:
        proc.kill()


def test_wrong_key_and_old_frames_are_refused(tmp_path, agent_binary):
    proc, sock, addr, out = start(tmp_path, agent_binary)
    try:
        sock.sendto(ca.build_frame(5, [1500] * 4, bytes(16)), addr)
        sock.sendto(ca.build_frame(5, [1500] * 4, KEY), addr)
        sock.sendto(ca.build_frame(4, [1900] * 4, KEY), addr)  # older: refused
        time.sleep(0.1)
        st = status(sock, addr, 6)
        assert st["frames"] == 1 and st["rejected"] == 2
        assert msp_frames(out.read_bytes())[-1] == [1500] * 4
        sock.sendto(ca.build_frame(7, [1500] * 4, bytes(16), kind=2), addr)
        with pytest.raises(socket.timeout):
            sock.recv(64)  # no status without the key
    finally:
        proc.kill()


def test_values_failsafe(tmp_path, agent_binary):
    proc, sock, addr, out = start(tmp_path, agent_binary, failsafe="values", values=[1500, 1500, 988, 1500, 2000])
    try:
        sock.sendto(ca.build_frame(1, [1700] * 5, KEY), addr)
        time.sleep(0.9)
        assert status(sock, addr, 2)["state"] == "failsafe"
        assert msp_frames(out.read_bytes())[-1] == [1500, 1500, 988, 1500, 2000]
    finally:
        proc.kill()


def test_hold_then_nothing(tmp_path, agent_binary):
    proc, sock, addr, out = start(tmp_path, agent_binary, failsafe="hold")
    try:
        sock.sendto(ca.build_frame(1, [1600] * 4, KEY), addr)
        time.sleep(0.8)
        assert status(sock, addr, 2)["state"] == "hold"
        assert msp_frames(out.read_bytes())[-1] == [1600] * 4
        time.sleep(1.0)
        assert status(sock, addr, 3)["state"] == "failsafe"
        size = len(out.read_bytes())
        time.sleep(0.2)
        assert len(out.read_bytes()) == size
    finally:
        proc.kill()


def test_mavlink_override_parses(tmp_path, agent_binary):
    from pymavlink.dialects.v20 import ardupilotmega as mav

    proc, sock, addr, out = start(tmp_path, agent_binary, protocol="MAVLink")
    try:
        sock.sendto(ca.build_frame(1, [1100, 1200, 1300, 1400, 1500, 1600, 1700, 1800, 1900, 2000], KEY), addr)
        time.sleep(0.1)
    finally:
        proc.kill()
    parser = mav.MAVLink(None)
    msgs = [m for m in parser.parse_buffer(out.read_bytes()) or []]
    assert msgs, "valid MAVLink 2 frames (CRC with CRC_EXTRA)"
    m = msgs[-1]
    assert m.get_type() == "RC_CHANNELS_OVERRIDE" and m.target_system == 1
    assert [m.chan1_raw, m.chan8_raw, m.chan9_raw, m.chan10_raw, m.chan11_raw] == [1100, 1800, 1900, 2000, 65535]


# --- the station side -----------------------------------------------------------------------
class Shell:
    def __init__(self):
        self.ran, self.files = [], {}

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def run(self, command):
        self.ran.append(command)
        return (0, "")

    def put(self, path, data, mode):
        self.files[path] = (data, mode)


class Obj:
    def __init__(self, **kw):
        self.__dict__.update(kw)


class Fc:
    def __init__(self, protocol="MSP"):
        self.protocol = protocol

    def _link(self):
        return {"port": "/dev/ttyS2", "baud": 115200, "protocol": self.protocol} if self.protocol else {}


class Sock:
    def __init__(self):
        self.sent = []

    def sendto(self, data, addr):
        self.sent.append((data, addr))

    def recv(self, n):
        raise BlockingIOError

    def close(self):
        pass


def make(tmp_path, armed=False, via="script", protocol="MSP", binary=True):
    shell, sock = Shell(), Sock()
    exe = tmp_path / "uhagent-armv7"
    if binary:
        exe.write_bytes(b"\x7fELF fake")
    telemetry = Obj(telemetry={"armed": armed, "rcChannels": [1500, 1600, 1000, 1400]})
    actions = Obj(via=via, channels=[1500, 1600, 1000, 1400])
    agent = ca.CameraAgent(
        Obj(activeId="cam"),
        Obj(control_host=lambda d: "10.1.1.2"),
        lambda h: shell,
        Fc(protocol),
        actions,
        telemetry,
        settings_path=tmp_path / "agent.json",
        binary=exe,
        run_async=False,
        socket_factory=lambda h: sock,
        random=lambda n: b"k" * n,
    )
    return agent, shell, sock, telemetry, actions


def test_station_refuses_unsafe_or_impossible(tmp_path):
    agent, shell, *_ = make(tmp_path, armed=True)
    agent.setEnabled(True)
    assert not agent.enabled and "на землі" in agent.message and not shell.files
    agent, *_ = make(tmp_path, via="joystick")
    agent.setEnabled(True)
    assert not agent.enabled and "скрипт" in agent.message
    agent, *_ = make(tmp_path, protocol="CRSF")
    agent.setEnabled(True)
    assert not agent.enabled and "MSP або MAVLink" in agent.message


def test_station_installs_sends_and_checks(tmp_path):
    agent, shell, sock, telemetry, actions = make(tmp_path)
    agent.setFailsafe("values")
    agent.captureFailsafe()
    agent.setEnabled(True)
    assert agent.enabled and agent.failsafe == "values"
    conf = shell.files[ca.CONF][0].decode()
    assert shell.files[ca.CONF][1] == 0o600 and "key=" + "6b" * 16 in conf and "failsafe=values" in conf
    assert "fs=1500,1600,1000,1400" in conf and "protocol=msp" in conf and "port=/dev/ttyS2" in conf
    assert shell.files[ca.AGENT][1] == 0o755 and any("restart" in c for c in shell.ran)
    agent._send()
    data, addr = sock.sent[-1]
    assert addr == ("10.1.1.2", ca.UDP_PORT) and data.endswith(b"k" * 16) and data[3] == 1
    assert agent.takes is True
    telemetry.telemetry = {"armed": False, "rcChannels": [1500, 1500, 1500, 1500]}
    assert agent.takes is False and "MSP RX" in agent.fixHint
    telemetry.telemetry = {"armed": True}
    agent.setEnabled(False)
    assert agent.enabled, "never switched off in the air"
    telemetry.telemetry = {"armed": False}
    agent.setEnabled(False)
    assert not agent.enabled and any("killall uhagent" in c for c in shell.ran)
    # The failsafe stays; control itself is off at the next start.
    again, *_ = make(tmp_path)
    assert again.failsafe == "values" and again.failsafeValues == [1500, 1600, 1000, 1400] and not again.enabled


def test_nothing_sent_without_the_radio(tmp_path):
    agent, shell, sock, telemetry, actions = make(tmp_path)
    agent.setEnabled(True)
    actions.via = ""
    agent._send()
    assert sock.sent == [], "no radio: nothing sent, the agent's failsafe takes over"


def test_status_parse_roundtrip():
    raw = b"UH\x01\x82" + struct.pack("<IBIIHB", 9, 1, 120, 2, 35, 0)
    assert ca.parse_status(raw) == {
        "seq": 9,
        "state": "active",
        "frames": 120,
        "rejected": 2,
        "ageMs": 35,
        "failsafe": "stop",
    }
    assert ca.parse_status(b"junk") is None
