"""The channels on a port slower than they are (audit 2.1.48 F6): 50 frames a second at 9600 filled the kernel's queue, and
the ARM the pilot had lowered went on for seconds, as the frames did after the link was gone. The real agent on a
pseudo-terminal, and the station that does not steer over such a port at all."""

import os
import socket
import struct
import subprocess
import threading
import time
from pathlib import Path

import pytest

import camera_agent as ca
from camera_agent_wire import slow_port
from udp_ports import free_udp_port, wait_listening

KEY = bytes(range(16))
SOURCE = Path(__file__).resolve().parents[2] / "src" / "agent" / "uhagent.c"


@pytest.fixture(scope="module")
def agent_binary(tmp_path_factory, agent_cc):
    out = tmp_path_factory.mktemp("agent") / "uhagent"
    subprocess.run([agent_cc, "-Wall", "-Werror", "-O2", "-pthread", "-o", str(out), str(SOURCE)], check=True)
    return out


class Line:
    """The agent on a pseudo-terminal at ``baud``; every MSP channels frame with its time and its ARM channel."""

    def __init__(self, tmp_path, binary, baud):
        import termios

        from test_camera_agent import open_pty

        self.master, self.slave, path = open_pty(getattr(termios, f"B{baud}"))
        self.addr = ("127.0.0.1", free_udp_port())
        conf = ca.config_text({"port": path, "baud": baud, "protocol": "MSP"}, KEY, "stop", [], control=True)
        (tmp_path / "conf").write_text(conf.replace(f"udp={ca.UDP_PORT}", f"udp={self.addr[1]}"), encoding="utf-8")
        self.proc = subprocess.Popen([str(binary), str(tmp_path / "conf")], stderr=subprocess.DEVNULL)
        wait_listening(self.addr[1], self.proc)
        self.sock, self.seq, self.frames, self.bytes, self.run = (
            socket.socket(socket.AF_INET, socket.SOCK_DGRAM),
            0,
            [],
            0,
            True,
        )
        self.reader = threading.Thread(target=self._read, daemon=True)
        self.reader.start()

    def _read(self):
        buf = b""
        while self.run:
            try:
                data = os.read(self.master, 4096)
            except BlockingIOError:
                time.sleep(0.002)
                continue
            self.bytes += len(data)
            buf += data
            while len(buf) >= 38:
                assert buf[:5] == b"$M<\x20\xc8", "whole frames only"
                self.frames.append((time.monotonic(), struct.unpack_from("<H", buf, 5 + 8)[0]))
                buf = buf[38:]

    def send(self, seconds, arm):
        for _ in range(int(seconds * 50)):
            self.seq += 1
            self.sock.sendto(ca.build_frame(self.seq, [1500, 1500, 1000, 1500, arm] + [1500] * 11, KEY), self.addr)
            time.sleep(0.02)

    def close(self):
        self.proc.kill()
        self.proc.wait()
        self.run = False
        self.reader.join()
        os.close(self.master)
        os.close(self.slave)


@pytest.mark.parametrize("baud", [9600, 19200, 115200])
def test_only_what_the_port_carries_goes_out_and_the_newest_first(tmp_path, agent_binary, baud):
    line = Line(tmp_path, agent_binary, baud)
    try:
        start = time.monotonic()
        line.send(1.5, 1900)
        lowered = time.monotonic()
        line.send(0.5, 1000)
        spent, sent = time.monotonic() - start, line.bytes
        time.sleep(0.8)
    finally:
        line.close()
    assert sent <= baud / 10 * spent + 3 * 38, "never more than the line takes: nothing old waits in the kernel"
    up = [t for t, arm in line.frames if arm > 1700]
    assert up and up[-1] - lowered < 0.1, "the lowered ARM is the very next frame"
    assert len(line.frames) >= min(50, baud / 10 / 38) * spent * 0.75, "and the port is still used"


# --- the station -----------------------------------------------------------------------------------------------------
def link(baud, protocol, rc=None):
    out = {"port": "/dev/ttyS2", "baud": baud, "protocol": protocol}
    if rc:
        out["rc"] = {"port": "/dev/ttyS1", "baud": rc, "protocol": "CRSF"}
    return out


@pytest.mark.parametrize(
    "where, slow",
    [
        (link(9600, "MSP"), 9600),
        (link(19200, "MSP"), 0),
        (link(115200, "MSP"), 0),
        (link(9600, "MAVLink"), 9600),
        (link(19200, "MAVLink"), 19200),
        (link(38400, "MAVLink"), 0),
        (link(57600, "MAVLink"), 0),
        (link(9600, "CRSF"), 9600),
        (link(420000, "CRSF"), 0),
        (link(9600, "MSP", rc=420000), 0),  # the data on a slow port, the channels on the receiver input
        (None, 0),
    ],
)
def test_which_ports_are_too_slow_for_the_channels(where, slow):
    assert slow_port(where) == slow


def test_the_station_refuses_the_controls_there_and_says_what_to_do(tmp_path):
    from test_control_handover import World, station

    world = World()
    a, _shell, sock = station(tmp_path, world, "ПК А", b"a" * 32, 0x11)
    a._fc_link._link = lambda *_: link(9600, "MSP")
    a._ensure()
    for _ in range(3):
        a._auto_next = 0.0
        a._ask_status()
        a._read_answers()
    assert a._session and not a.enabled and not [d for d in sock.sent if d[3] == 1]
    assert "9600" in a.auto_reason() and "115200" in a.auto_reason()
    off = a.control_off()
    assert off["level"] == "bad" and "9600" in off["text"] and len(off["brief"]) <= 26
    assert a.state_line()["level"] == "bad"
    a.setEnabled(True)
    assert not a.enabled and "9600" in a.message
