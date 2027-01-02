"""The camera agent: the real C program (built natively here) takes the station's frames and feeds the
flight controller; its failsafe; the key; the station side."""

import json
import os
import re
import shutil
import socket
import struct
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest
from PySide6.QtCore import QCoreApplication, QObject, Signal

import camera_agent as ca
import fc_link as fl
from udp_ports import ANSWER_S, assert_silent, free_udp_port, wait_listening

app = QCoreApplication.instance() or QCoreApplication([])
ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "src" / "agent" / "uhagent.c"
KEY = bytes(range(16))


@pytest.fixture(scope="module")
def agent_binary(tmp_path_factory, agent_cc):
    cc = agent_cc  # conftest: the agent is a Linux program, a skip is named loudly
    out = tmp_path_factory.mktemp("agent") / "uhagent"
    subprocess.run([cc, "-Wall", "-Werror", "-O2", "-pthread", "-o", str(out), str(SOURCE)], check=True)
    return out


free_port = free_udp_port


def start(
    tmp_path,
    binary,
    protocol="MSP",
    failsafe="stop",
    values=None,
    control=True,
    extra="",
    switchable=False,
    env=None,
    hold_ms=1000,
):
    out = tmp_path / "uart"
    out.write_bytes(b"")
    port = free_port()
    link = {"port": str(out), "baud": 115200, "protocol": protocol}
    conf = ca.config_text(link, KEY, failsafe, values or [], control=control, switchable=switchable, hold_ms=hold_ms)
    conf = conf.replace(f"udp={ca.UDP_PORT}", f"udp={port}") + extra
    (tmp_path / "conf").write_text(conf)
    proc = subprocess.Popen([str(binary), str(tmp_path / "conf")], env=env)
    wait_listening(port, proc)
    time.sleep(0.2)
    sock = QuietSocket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.settimeout(ANSWER_S)
    return proc, sock, ("127.0.0.1", port), out


class QuietSocket(socket.socket):
    """The test's station socket: the agent's calls (hello, sent after 2 s without a request) are skipped unless
    ``hellos`` is set, so the older tests' pauses read the answers they wait for."""

    hellos = False

    def recv(self, n, *flags):
        while True:
            data = super().recv(n, *flags)
            if self.hellos or not (len(data) == ca.HELLO_LEN + ca.MAC_LEN and data[3] == 0x86):
                return data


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
    return ca.parse_status(sock.recv(2048), KEY)


def wait_until(check, timeout=3.0, every=0.02):
    """Audit 2.1.26 E3: poll ``check`` until it is true or ``timeout`` runs out (its last result), instead of a fixed
    sleep that is too short on a loaded CI runner and too long everywhere else."""
    end = time.monotonic() + timeout
    while True:
        got = check()
        if got or time.monotonic() >= end:
            return got
        time.sleep(every)


class Numbers:
    """Rising sequence numbers for a test's status requests (polling asks many times)."""

    def __init__(self, start):
        self.n = start - 1

    def __call__(self):
        self.n += 1
        return self.n


def state_becomes(sock, addr, seq, want, timeout=3.0):
    """Poll the agent's state until it is ``want``; the last state seen."""
    seen = {}

    def look():
        seen["state"] = status(sock, addr, seq())["state"]
        return seen["state"] == want

    wait_until(look, timeout, every=0.05)
    return seen.get("state")


def test_msp_channels_then_stop_failsafe(tmp_path, agent_binary):
    proc, sock, addr, out = start(tmp_path, agent_binary)
    try:
        assert status(sock, addr, 1)["state"] == "idle"
        assert out.read_bytes() == b"", "nothing on the wire before the station sends"
        for seq in range(2, 12):
            sock.sendto(ca.build_frame(seq, [1500, 1600, 1000, 1400, 2000, 1000], KEY), addr)
            time.sleep(0.02)
        seq = Numbers(12)
        st = wait_until(lambda: (lambda st: st if st["frames"] == 10 else None)(status(sock, addr, seq())))
        assert st and st["state"] == "active" and st["ageMs"] < 200
        want = [1500, 1600, 1000, 1400, 2000, 1000]
        assert wait_until(lambda: (msp_frames(out.read_bytes()) or [None])[-1] == want)
        assert state_becomes(sock, addr, seq, "failsafe") == "failsafe"
        size = len(out.read_bytes())
        time.sleep(0.3)
        assert len(out.read_bytes()) == size, "«Без сигналу»: nothing is sent, the FC's own failsafe"
    finally:
        proc.kill()


def test_control_is_switched_by_the_status_request_without_a_restart(tmp_path, agent_binary):
    # Real camera 2026-12-08: every restart to switch control touched the FC's UART while Betaflight streamed and the
    # SSC30KQ hung. control=2: one agent, its port kept, the controls on/off by a signed bit of the status request.
    proc, sock, addr, out = start(
        tmp_path, agent_binary, control=False, switchable=True, failsafe="values", values=[1500, 1500, 988, 1500]
    )

    def ask(seq, on):
        sock.sendto(ca.build_status_request(seq, 0, KEY, control=on), addr)
        return ca.parse_status(sock.recv(2048), KEY)

    try:
        st = ask(1, False)
        assert st["switchable"] and not st["control"]
        sock.sendto(ca.build_frame(2, [1700] * 4, KEY), addr)
        time.sleep(0.1)
        assert out.read_bytes() == b"", "off: the channels are not taken, nothing goes to the flight controller"
        assert ask(3, True)["control"]
        for seq in range(4, 9):
            sock.sendto(ca.build_frame(seq, [1600] * 4, KEY), addr)
            time.sleep(0.02)
        assert wait_until(lambda: (msp_frames(out.read_bytes()) or [None])[-1] == [1600] * 4)
        st = ask(9, False)
        assert not st["control"] and st["state"] == "idle", "off: from idle, no failsafe positions either"
        size = len(out.read_bytes())
        time.sleep(0.8)
        assert len(out.read_bytes()) == size, "nothing written after it went off"
        assert proc.poll() is None, "the same agent all along"
        fds = Path(f"/proc/{proc.pid}/fd")
        if fds.is_dir():
            open_files = {os.path.realpath(fds / n) for n in os.listdir(fds)}
            assert os.path.realpath(out) in open_files, "the flight controller's port stays open (no new open)"
    finally:
        proc.kill()


def test_wrong_key_and_old_frames_are_refused(tmp_path, agent_binary):
    proc, sock, addr, out = start(tmp_path, agent_binary)
    try:
        sock.sendto(ca.build_frame(5, [1500] * 4, bytes(16)), addr)
        sock.sendto(ca.build_frame(5, [1500] * 4, KEY), addr)
        sock.sendto(ca.build_frame(4, [1900] * 4, KEY), addr)  # older: refused
        seq = Numbers(6)
        st = wait_until(lambda: (lambda st: st if st["rejected"] >= 2 else None)(status(sock, addr, seq())))
        assert st and st["frames"] == 1 and st["rejected"] == 2
        assert wait_until(lambda: (msp_frames(out.read_bytes()) or [None])[-1] == [1500] * 4)
        sock.sendto(ca.build_frame(seq(), [1500] * 4, bytes(16), kind=2), addr)
        assert_silent(sock)  # no status without the key
    finally:
        proc.kill()


def test_the_key_never_goes_on_the_wire_and_old_frames_never_come_back(tmp_path, agent_binary):
    frame = ca.build_frame(1, [1500] * 4, KEY)
    assert KEY not in frame and len(frame) == 9 + 8 + ca.MAC_LEN
    proc, sock, addr, out = start(tmp_path, agent_binary)
    try:
        # 26 channels: the tag's message crosses the SHA-256 padding boundary (C and Python must agree).
        sock.sendto(ca.build_frame(1, list(range(1000, 1026)), KEY), addr)
        sock.sendto(ca.build_frame(2, [1500] * 4, KEY), addr)
        time.sleep(2.3)  # the old agent took any count again after 2 s of silence
        sock.sendto(ca.build_frame(2, [1900] * 4, KEY), addr)  # replay of seq 2
        sock.sendto(ca.build_frame(1, [1900] * 4, KEY), addr)
        tampered = bytearray(ca.build_frame(3, [1500] * 4, KEY))
        tampered[9] ^= 1
        sock.sendto(bytes(tampered), addr)
        time.sleep(0.1)
        st = status(sock, addr, 4)
        assert st["frames"] == 2 and st["rejected"] == 3
        sock.sendto(ca.build_frame(4, [], KEY, kind=2), addr)  # a replayed status request: no answer
        assert_silent(sock)
        assert ca.parse_status(b"UH" + bytes([ca.VERSION, 0x82]) + bytes(59 + ca.MAC_LEN), KEY) is None  # untagged
    finally:
        proc.kill()


def test_a_status_request_that_overtook_a_channel_frame_never_drops_it(tmp_path, agent_binary):
    """Audit 2.1.26 A10: the station numbers channels, status requests and path probes from one counter. A probe that
    overtook a channel frame on the way made the agent drop that frame (one count for all). Channels count apart now;
    each kind still refuses its own old numbers and copies."""
    proc, sock, addr, out = start(tmp_path, agent_binary)
    try:
        sock.sendto(ca.build_frame(5, [1500] * 4, KEY), addr)
        assert status(sock, addr, 7)["frames"] == 1  # numbered after the next frame, arrives first
        sock.sendto(ca.build_frame(6, [1600] * 4, KEY), addr)  # the overtaken frame: taken
        sock.sendto(ca.build_frame(6, [1600] * 4, KEY), addr)  # its copy: dropped quietly
        sock.sendto(ca.build_frame(5, [1900] * 4, KEY), addr)  # an old channel frame: refused
        seq = Numbers(8)
        st = wait_until(lambda: (lambda st: st if st["frames"] == 2 else None)(status(sock, addr, seq())))
        assert st and st["rejected"] == 1 and st["copies"] == 1
        assert wait_until(lambda: (msp_frames(out.read_bytes()) or [None])[-1] == [1600] * 4)
        sock.sendto(ca.build_frame(7, [], KEY, kind=2), addr)  # an old status request: no answer
        assert_silent(sock)
    finally:
        proc.kill()


def test_status_only_never_writes_to_the_flight_controller_and_reports_the_camera(tmp_path, agent_binary):
    import http.server
    import threading

    class Metrics(http.server.BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802 - the http.server name
            body = b"# HELP venc0_bitrate_kbps\nvenc0_bitrate_kbps 4012\nisp_again 3\nvenc1_bitrate_kbps 900\n"
            self.send_response(200 if self.path == "/metrics" else 404)
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), Metrics)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    extra = f"metrics=127.0.0.1:{server.server_address[1]}\ntemp_cmd=echo 47.5\n"
    proc, sock, addr, out = start(tmp_path, agent_binary, control=False, extra=extra)
    try:
        for seq in range(1, 6):
            sock.sendto(ca.build_frame(seq, [1500] * 4, KEY), addr)
            time.sleep(0.02)
        time.sleep(2.3)  # the health thread reads once a second; CPU busy needs two readings
        st = status(sock, addr, 10)
        assert not st["control"] and st["frames"] == 5
        assert out.read_bytes() == b"", "without control nothing goes to the flight controller"
        assert st["tempC"] == 47.5 and st["load"] is not None and st["uptimeS"] > 0
        assert st["metricsOk"] and st["sent"] == {"0": 4012, "1": 900}, "only the encoder's lines"
        assert st["cpuBusy"] is not None and 0 <= st["cpuBusy"] <= 100, "the real CPU busy % from /proc/stat"
    finally:
        proc.kill()
        server.shutdown()


def test_the_agent_notes_when_it_last_heard_the_station(tmp_path, agent_binary):
    """Uhiles' uhguard (0.2.21) counts the station as there while its signed status requests come, not only while
    the SSH note /tmp/uh_station is fresh."""
    heard = tmp_path / "heard"
    proc, sock, addr, _out = start(tmp_path, agent_binary, control=False, extra=f"heard={heard}\n")
    try:
        sock.sendto(ca.build_frame(1, [], b"x" * 16, kind=2), addr)  # wrong key: not the station
        time.sleep(0.3)
        assert not heard.exists()
        status(sock, addr, 2)
        up = float(Path("/proc/uptime").read_text().split()[0])
        line = heard.read_text()
        assert line.startswith("at=") and line.endswith("\n")
        assert abs(int(line[3:]) - up) <= 2, "the camera's uptime, the clock uhguard reads"
        heard.unlink()
        status(sock, addr, 3)
        assert not heard.exists(), "at most every 5 s"
    finally:
        proc.kill()


def test_values_failsafe(tmp_path, agent_binary):
    proc, sock, addr, out = start(tmp_path, agent_binary, failsafe="values", values=[1500, 1500, 988, 1500, 2000])
    try:
        sock.sendto(ca.build_frame(1, [1700] * 5, KEY), addr)
        assert state_becomes(sock, addr, Numbers(2), "failsafe") == "failsafe"
        assert wait_until(lambda: (msp_frames(out.read_bytes()) or [None])[-1] == [1500, 1500, 988, 1500, 2000])
    finally:
        proc.kill()


def test_the_hold_time_changes_live_from_the_status_request(tmp_path, agent_binary):
    """Owner 2026-12-10: «тримання останніх команд пульта в секундах», 3 s recommended. The station sends it in every
    status request: the running agent takes it at once (no restart, in the air too)."""
    proc, sock, addr, out = start(tmp_path, agent_binary, failsafe="hold", hold_ms=3000)

    def ask(seq, hold):
        sock.sendto(ca.build_status_request(seq, 0, KEY, hold_ms=hold), addr)
        return ca.parse_status(sock.recv(2048), KEY)

    try:
        seq = Numbers(1)
        assert ask(seq(), 300)["holdLive"], "this agent takes the hold time live"
        sent = time.monotonic()
        sock.sendto(ca.build_frame(seq(), [1600] * 4, KEY), addr)
        assert wait_until(lambda: ask(seq(), 300)["state"] == "hold", 2.0), "silent 0.5 s: holding"
        assert wait_until(lambda: ask(seq(), 300)["state"] == "failsafe", 3.0)
        assert time.monotonic() - sent < 2.5, "0.5 s + the new 0.3 s, not the config's 3 s"
        sock.sendto(ca.build_frame(seq(), [1600] * 4, KEY), addr)
        assert ask(seq(), 20000)["holdMs"] == 20000
        time.sleep(1.5)
        assert ask(seq(), 20000)["state"] == "hold", "still holding after 1.5 s"
    finally:
        proc.kill()


def test_a_hold_that_ended_does_not_come_back_when_the_hold_time_grows(tmp_path, agent_binary):
    """The failsafe stays until new channels come: a longer hold asked later never sends the old sticks again."""
    proc, sock, addr, out = start(tmp_path, agent_binary, failsafe="hold", hold_ms=3000)

    def ask(seq, hold):
        sock.sendto(ca.build_status_request(seq, 0, KEY, hold_ms=hold), addr)
        return ca.parse_status(sock.recv(2048), KEY)

    try:
        seq = Numbers(1)
        ask(seq(), 300)
        sock.sendto(ca.build_frame(seq(), [1600] * 4, KEY), addr)
        assert wait_until(lambda: ask(seq(), 300)["state"] == "failsafe", 3.0)
        time.sleep(0.1)
        size = out.stat().st_size
        assert ask(seq(), 20000)["holdMs"] == 20000
        time.sleep(0.3)
        assert ask(seq(), 20000)["state"] == "failsafe", "the hold that ended stays ended"
        assert out.stat().st_size == size, "the old sticks do not go to the flight controller again"
        sock.sendto(ca.build_frame(seq(), [1200] * 4, KEY), addr)
        assert ask(seq(), 20000)["state"] == "active", "new channels: the controls are back"
        time.sleep(1.0)
        assert ask(seq(), 20000)["state"] == "hold", "and these are held for the new time"
        assert msp_frames(out.read_bytes())[-1][:4] == [1200] * 4
    finally:
        proc.kill()


def _asks(sock, addr, seq, *tail, hold=None):
    """A status request with values 11… given by hand (a newer, older or broken station)."""
    values = [0] * 11 + list(tail)
    body = b"UH" + bytes([ca.VERSION, 2]) + struct.pack(f"<IB{len(values)}H", seq, len(values), *values)
    sock.sendto(body + ca.mac(KEY, body), addr)
    return ca.parse_status(sock.recv(2048), KEY)["holdMs"]


def test_the_agent_holds_up_to_600_s_and_never_longer_than_chosen(tmp_path, agent_binary):
    """Owner 2026-12-24. An old station's request, a damaged and an overflown one: never longer than its own field says."""
    proc, sock, addr, out = start(tmp_path, agent_binary, failsafe="hold", hold_ms=3000)
    try:
        sock.sendto(ca.build_status_request(1, 0, KEY, hold_ms=600000), addr)
        assert ca.parse_status(sock.recv(2048), KEY)["holdMs"] == 600000
        assert _asks(sock, addr, 2, 3000) == 3000, "an older station: as today, the long one is not kept"
        assert _asks(sock, addr, 3, 10000, 0) == 10000
        assert _asks(sock, addr, 4, 65535) == 10000
        assert _asks(sock, addr, 5, 3000, 0, 6000) == 3000, "the two do not fit together: the shorter one"
        assert _asks(sock, addr, 6, 10000, 0, 6001) == 10000, "over 600 s: not taken"
        assert _asks(sock, addr, 7, 10000, 0, 65535) == 10000
        assert _asks(sock, addr, 8, 10000, 0, 50) == 10000
        assert _asks(sock, addr, 9, 10000, 0, 6000) == 600000
    finally:
        proc.kill()


@pytest.mark.parametrize(
    "lines, held",
    [
        ("hold_ms=10000\nhold_long_ms=600000\n", 600000),
        ("hold_long_ms=600000\nhold_ms=10000\n", 600000),
        ("hold_ms=3000\nhold_long_ms=600000\n", 3000),
        ("hold_ms=10000\nhold_long_ms=600001\n", 10000),
        ("hold_ms=10000\nhold_long_ms=4294967296000\n", 10000),
        ("hold_ms=10000\nhold_long_ms=-5\n", 10000),
        ("hold_ms=10000\nhold_long_ms=99x\n", 10000),
        ("hold_ms=600000\n", 10000),
    ],
)
def test_the_hold_time_of_the_config(tmp_path, agent_binary, lines, held):
    proc, sock, addr, out = start(tmp_path, agent_binary, failsafe="hold", extra=lines)
    try:
        sock.sendto(ca.build_status_request(1, 0, KEY), addr)
        assert ca.parse_status(sock.recv(2048), KEY)["holdMs"] == held
    finally:
        proc.kill()


def test_a_long_hold_goes_past_ten_seconds_with_the_last_sticks_and_new_ones_end_it(tmp_path, agent_binary):
    proc, sock, addr, out = start(tmp_path, agent_binary, failsafe="hold", hold_ms=600000)
    try:
        for seq in range(1, 6):
            sock.sendto(ca.build_frame(seq, [1600, 1700, 1300, 1450], KEY), addr)
            time.sleep(0.02)
        time.sleep(11.2)  # past the old limit (0.5 + 10 s)
        size = out.stat().st_size
        time.sleep(0.3)
        frames = msp_frames(out.read_bytes()[size - size % 14 :])
        assert frames and all(f[:4] == [1600, 1700, 1300, 1450] for f in frames)
        assert status(sock, addr, 10)["state"] == "hold"
        sock.sendto(ca.build_frame(11, [1200, 1200, 1200, 1200], KEY), addr)
        assert status(sock, addr, 12)["state"] == "active"  # answered after them: the agent has the new sticks
        size = out.stat().st_size - out.stat().st_size % 14
        wait_until(lambda: len(msp_frames(out.read_bytes()[size:])) >= 10)
        frames = msp_frames(out.read_bytes()[size:])
        assert len(frames) >= 10 and all(f[:4] == [1200] * 4 for f in frames[1:]), "at once: its fresh sticks"
    finally:
        proc.kill()


def test_an_older_agent_is_never_told_more_than_ten_seconds():
    """It would clamp the field, but refuse the controls (take_controls: hold > 10000), and its pilot reads what it does."""
    link = {"port": "/dev/ttyS2", "baud": 115200, "protocol": "MSP"}
    for text in (
        ca.config_text(link, KEY, "hold", [], hold_ms=600000),
        ca.take_text("0" * 32, bytes(16), link, "hold", 600000, "ab" * 40),
    ):
        lines = text.splitlines()
        assert "hold_ms=10000" in lines and "hold_long_ms=600000" in lines
    assert len(ca.build_take(1, ca.take_text("0" * 32, bytes(16), link, "hold", 600000, "ab" * 40), KEY)) > 0
    short = ca.config_text(link, KEY, "hold", [], hold_ms=10000)
    assert "hold_ms=10000" in short and "hold_long_ms" not in short, "up to 10 s: exactly as before"
    values = lambda ms, **kw: struct.unpack_from(  # noqa: E731
        f"<{ca.build_status_request(1, 0, KEY, hold_ms=ms, **kw)[8]}H",
        ca.build_status_request(1, 0, KEY, hold_ms=ms, **kw),
        9,
    )
    assert values(600000)[11:] == (10000, 0, 6000) and values(600000, follow_port=5600)[11:] == (10000, 5600, 6000)
    assert values(10000)[11:] == (10000,) and values(10100)[11:] == (10000, 0, 101)
    assert values(10**9)[13] == 6000


def test_the_pilot_reads_how_long_this_camera_really_holds(tmp_path):
    agent, *_ = make(tmp_path)
    agent.setHoldSeconds(600)
    assert agent.holdNote == "" and agent.held_seconds() == 600, "no camera yet: nothing to say"
    agent._session, agent._status = True, {"holdLive": True, "holdMs": None}
    assert "триматиме 10 с" in agent.holdNote and agent.held_seconds() == 10
    agent.setHoldSeconds(8)
    assert agent.holdNote == "" and agent.held_seconds() == 8
    agent._status = {"holdLive": True, "holdMs": 600000}
    agent.setHoldSeconds(600)
    assert agent.holdNote == "" and agent.held_seconds() == 600


def test_the_time_of_the_former_pilots_sticks_is_believed_only_while_they_go_out(tmp_path):
    """The answer that named it may be old: this station's own sticks took their place, and the camera holds those for the
    pilot's own time (review of PR 1099: «ще 2,5 с» beside 20). Never said too short."""
    agent, *_ = make(tmp_path)
    agent.setHoldSeconds(20)

    def said(held):
        agent._session, agent._status = True, {"holdLive": True, "holdMs": 20000, "heldMs": held}
        agent._status_at = time.monotonic()

    said(2500)
    assert agent.holdNote == "" and agent.held_seconds() == 2.5, "the former pilot's sticks are held for their own time"
    agent._steered_at = time.monotonic()
    assert agent.held_seconds() == 20, "this station's own channels went out since"
    agent._steered_at = agent._status_at - 5
    agent._status_at = time.monotonic() - ca.ANSWER_MAX_AGE - 1
    assert agent.held_seconds() == 20, "an old answer"
    said(60000)
    agent._steered_at = time.monotonic()
    assert agent.held_seconds() == 60, "those own channels may not have arrived: the longer time"


def test_the_status_request_carries_the_hold_time_after_the_presets_block():
    raw = ca.build_status_request(1, 0, KEY, hold_ms=3000)
    count = raw[8]
    values = struct.unpack_from(f"<{count}H", raw, 9)
    assert count == 12 and values[2] == 0 and values[11] == 3000, "number 0 = no preset chosen; the hold last"
    video = ca.build_status_request(1, 0, KEY, video={"number": 3, "own": (1, 2)}, hold_ms=99999)
    values = struct.unpack_from(f"<{video[8]}H", video, 9)
    assert len(values) == 14 and values[2] == 3 and values[11] == 10000, "never more than an older agent knows"
    assert values[12] == 0 and values[13] == 999
    assert ca.build_status_request(1, 0, KEY)[8] == 2, "nothing more without it (older callers)"


def test_hold_then_nothing(tmp_path, agent_binary):
    proc, sock, addr, out = start(tmp_path, agent_binary, failsafe="hold")
    try:
        sock.sendto(ca.build_frame(1, [1600] * 4, KEY), addr)
        seq = Numbers(2)
        assert state_becomes(sock, addr, seq, "hold") == "hold"
        assert wait_until(lambda: (msp_frames(out.read_bytes()) or [None])[-1] == [1600] * 4)
        assert state_becomes(sock, addr, seq, "failsafe") == "failsafe"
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
        # a busy machine wrote its first frame later than the 0.1 s waited here (CI 2026-12-31)
        wait_until(lambda: b"\xfd" in out.read_bytes() and mav.MAVLink(None).parse_buffer(out.read_bytes()))
    finally:
        proc.kill()
    msgs = mav.MAVLink(None).parse_buffer(out.read_bytes()) or []
    assert msgs, "valid MAVLink 2 frames (CRC with CRC_EXTRA)"
    m = msgs[-1]
    assert m.get_type() == "RC_CHANNELS_OVERRIDE" and m.target_system == 1
    assert [m.chan1_raw, m.chan8_raw, m.chan9_raw, m.chan10_raw, m.chan11_raw] == [1100, 1800, 1900, 2000, 65535]


# --- the station side -----------------------------------------------------------------------
def _said(command):
    """A camera where nothing of ours runs: its clock is all the session look brings."""
    return (0, "now=900\n" if command == ca.READ_SESSION else "")


class Shell:
    def __init__(self):
        self.ran, self.files = [], {}

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def run(self, command):
        self.ran.append(command)
        return _said(command)

    def put(self, path, data, mode):
        self.files[path] = (data, mode)


class Obj:
    def __init__(self, **kw):
        self.__dict__.update(kw)


class Fc:
    def __init__(self, protocol="MSP", rc=None):
        self.protocol = protocol
        self.rc = rc

    def _link(self):
        if not self.protocol:
            return {}
        link = {"port": "/dev/ttyS2", "baud": 115200, "protocol": self.protocol}
        if self.rc:
            link["rc"] = dict(self.rc)
        return link


class Sock:
    def __init__(self):
        self.sent = []

    def sendto(self, data, addr):
        self.sent.append((data, addr))

    def recv(self, n):
        raise BlockingIOError

    def close(self):
        pass


class FlightStartDevices(QObject):
    """The devices model at «Почати політ» (module level: a QObject class with a Signal made again inside every test
    run crashed PySide on Windows, 2.1.10's release: the same class name in a dozen test files)."""

    changed = Signal()

    def __init__(self):
        super().__init__()
        self.activeId = ""
        self.items = [{"id": "cam", "host": "10.1.1.2", "openipcIdentity": {"prepared": {"ours": True}}}]


def make(tmp_path, armed=False, via="script", protocol="MSP", binary=True, auto=False, vault=None, wall=None):
    shell, sock = Shell(), Sock()
    exe = tmp_path / "uhagent-armv7"
    if binary:
        exe.write_bytes(b"\x7fELF fake")
    telemetry = Obj(telemetry={"armed": armed, "rcChannels": [1500, 1600, 1000, 1400]})
    actions = Obj(via=via, channels=[1500, 1600, 1000, 1400, 1000], age=0.02, feeding=None)
    actions.channelsAge = lambda: actions.age
    actions.setFeeding = lambda on: setattr(actions, "feeding", on)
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
        vault=vault,
        wall=wall or time.time,
    )
    # The controls come on by themselves (owner 2026-12-10); the older tests here drive them by hand.
    agent._held_off = not auto
    agent._map_wait_s = 0  # the wait for the controller's switches has its own tests (test_control_off)
    return agent, shell, sock, telemetry, actions


def _ran(shell):
    """What ran on the camera, without the check of whose agent it is before STOP and PARK."""
    return [next((c for c in (ca.STOP, ca.PARK) if command.endswith(c)), command) for command in shell.ran]


@pytest.mark.parametrize("parks", (True, False))
@pytest.mark.parametrize("late", ("", "given up", "another station may have it"))
def test_a_login_that_comes_after_the_quit_does_nothing_on_the_camera(tmp_path, monkeypatch, parks, late):
    """The closed station's process may live on while the new one loads: its slow login must not stop or park an agent
    that flies by now."""
    agent, shell, sock, telemetry, actions = make(tmp_path, vault=Vault() if parks else None)
    agent._ensure()
    shell.ran.clear()
    goes, real = threading.Event(), agent._shell_for

    def slow(host):
        goes.wait(10)
        return real(host)

    agent._run_async, agent._shell_for = True, slow
    worker = agent.close(0)
    assert worker.is_alive() and not shell.ran
    if late == "given up":
        agent.closing_over()
    elif late:
        now = time.monotonic() + ca.PARKED_S
        monkeypatch.setattr(ca.time, "monotonic", lambda: now)
    goes.set()
    worker.join(10)
    assert not worker.is_alive()
    assert _ran(shell) == ([] if late else [ca.PARK if parks else ca.STOP])


@pytest.mark.parametrize("late", ("", "the station quit", "another station may have it"))
def test_a_login_too_late_after_another_camera_was_opened_does_nothing(tmp_path, monkeypatch, late):
    agent, shell, *_ = make(tmp_path)
    agent._ensure()
    shell.ran.clear()
    waiting = []
    agent._run = lambda work, *_: waiting.append(work)
    agent._stop_on_camera("drop")
    if late == "the station quit":
        agent.closing_over()
    elif late:
        now = time.monotonic() + ca.PARKED_S
        monkeypatch.setattr(ca.time, "monotonic", lambda: now)
    for work in waiting:
        work()
    assert len(waiting) == 1 and _ran(shell) == ([] if late else [ca.STOP])


def test_station_refuses_unsafe_or_impossible(tmp_path):
    agent, shell, *_ = make(tmp_path, armed=True)
    agent.setEnabled(True)
    assert not agent.enabled and "на землі" in agent.message and not shell.files
    agent, *_ = make(tmp_path, via="joystick")
    agent.setEnabled(True)
    assert not agent.enabled and "скрипт" in agent.message
    agent, *_ = make(tmp_path, protocol="")
    agent.setEnabled(True)
    assert not agent.enabled and "MSP, MAVLink або CRSF" in agent.message


def test_station_switches_control_without_restarting_the_agent(tmp_path):
    agent, shell, sock, telemetry, actions = make(tmp_path)
    agent._ensure()  # the status-only agent every connected camera gets
    conf = shell.files[ca.CONF][0].decode()
    assert "control=2" in conf, "started with the controls off, switchable later"
    agent._status = {"switchable": True}
    shell.ran.clear()
    agent.setEnabled(True)
    assert agent.enabled and shell.ran == [], "no SSH, no restart, no stty: only the status request's bit"
    data, _ = sock.sent[-1]
    assert data[3] == 2 and struct.unpack_from("<H", data, 11)[0] & 2
    agent._send()
    assert sock.sent[-1][0][3] == 1 and actions.feeding is True
    agent.setEnabled(False)
    assert not agent.enabled and shell.ran == [] and actions.feeding is False
    data, _ = sock.sent[-1]
    assert data[3] == 2 and not struct.unpack_from("<H", data, 11)[0] & 2
    assert agent._session, "the agent goes on with the status"
    agent.setFailsafe("hold")  # the running agent has the old failsafe: switched on by a restart with the new one
    agent._status = {"switchable": True}
    agent.setEnabled(True)
    assert agent.enabled and "failsafe=hold" in shell.files[ca.CONF][0].decode()
    assert any("start-stop-daemon" in c for c in shell.ran)
    telemetry.telemetry = {"armed": False}
    agent.setEnabled(False)  # (that agent ran control=1: off by a restart, back to control=2)
    agent._status = {"switchable": True}
    shell.ran.clear()
    agent.setEnabled(True)
    assert agent.enabled and shell.ran == [], "the same failsafe again: no restart"
    agent.setEnabled(False)
    agent._status = {}  # an older agent (no control=2): switched the old way, by a restart
    agent.setEnabled(True)
    assert agent.enabled and any("start-stop-daemon" in c for c in shell.ran)


def test_no_note_is_left_when_it_is_not_true_any_more(tmp_path):
    """Bench 2.1.53, F9: under «Якщо зв’язок зник» stood a choice «ще не діє» after it was put back, and «Камера не
    підключена.» with everything working."""
    agent, *_ = make(tmp_path)
    sock = AnswerSock()
    agent._socket_factory = lambda h: sock
    agent._ensure()
    agent.setEnabled(True)
    assert agent.enabled and agent.message == ""
    agent.setFailsafe("hold")
    assert agent.message == ca.FAILSAFE_LATER, "the running agent has the old one"
    agent.setFailsafe("stop")
    assert agent.message == "", "back to what already works"
    agent._refuse(ca.NOT_CONNECTED)
    assert agent.message == ca.NOT_CONNECTED
    agent._ask_status()
    agent._read_timer.timeout.emit()
    assert agent.message == "", "the camera answers"


def test_station_installs_sends_and_checks(tmp_path):
    agent, shell, sock, telemetry, actions = make(tmp_path)
    agent.setFailsafe("hold")
    agent.setEnabled(True)
    assert agent.enabled and agent.failsafe == "hold"
    conf = shell.files[ca.CONF][0].decode()
    assert shell.files[ca.CONF][1] == 0o600 and "key=" + "6b" * 16 in conf and "failsafe=hold" in conf
    assert "fs=" not in conf and "protocol=msp" in conf and "port=/dev/ttyS2" in conf
    assert shell.files[ca.AGENT][1] == 0o755 and ca.INIT not in shell.files, "nothing starts it at boot"
    start_cmd = next(c for c in shell.ran if "start-stop-daemon" in c)
    assert f"rm -f {ca.CONF}" in start_cmd and f"rm -f {ca.INIT}" in start_cmd, "the key does not stay on disk"
    assert actions.feeding is True, "the radio is read all the time while the agent is on"
    agent._send()
    data, addr = sock.sent[-1]
    assert addr == ("10.1.1.2", ca.UDP_PORT) and b"k" * 16 not in data and data[3] == 1
    assert data[-ca.MAC_LEN :] == ca.mac(b"k" * 16, data[: -ca.MAC_LEN])
    assert agent.takes is None, "one look is no evidence"
    now = time.monotonic()
    agent._judge_read(now)
    agent._judge.note_sent(now + 2.5, agent._sent)
    agent._judge_read(now + 2.5)  # read back the same for 2 s+
    assert agent.takes is True
    telemetry.telemetry = {"armed": False, "rcChannels": [1500, 1500, 1500, 1500]}
    agent._send()
    now = time.monotonic()
    agent._judge_read(now)
    agent._judge.note_sent(now + 4.5, agent._sent)
    agent._judge_read(now + 4.5)
    assert agent.takes is False and "MSP RX" in agent.fixHint
    telemetry.telemetry = {"armed": True}
    agent.setEnabled(False)
    assert agent.enabled, "never switched off in the air"
    telemetry.telemetry = {"armed": False}
    agent.setEnabled(False)
    assert not agent.enabled and any(ca.KILL_AGENTS in c and ca.CONF in c for c in shell.ran)
    assert actions.feeding is False
    # The failsafe stays; control itself is off at the next start.
    again, *_ = make(tmp_path)
    assert again.failsafe == "hold" and not again.enabled


def test_every_control_frame_goes_twice(tmp_path):
    agent, shell, sock, telemetry, actions = make(tmp_path)
    agent.setEnabled(True)
    agent._send()
    assert len(sock.sent) == 1 and agent._copy_timer.isActive() and agent._copy_timer.interval() == ca.COPY_MS
    agent._send_copy()
    assert len(sock.sent) == 2 and sock.sent[0] == sock.sent[1], "the same frame, same seq: the camera drops the copy"
    agent._send_copy()
    assert len(sock.sent) == 2, "one copy only"


def test_nothing_sent_without_the_radio(tmp_path):
    agent, shell, sock, telemetry, actions = make(tmp_path)
    agent.setEnabled(True)
    actions.via = ""
    agent._send()
    assert sock.sent == [], "no radio: nothing sent, the agent's failsafe takes over"


def test_unknown_arm_state_switches_nothing(tmp_path):
    agent, shell, sock, telemetry, actions = make(tmp_path)
    telemetry.telemetry = {"armed": None}
    agent.setEnabled(True)
    assert not agent.enabled and "не знає" in agent.message and not shell.files
    telemetry.telemetry = {"armed": False}
    agent.setEnabled(True)
    telemetry.telemetry = {}
    agent.setEnabled(False)
    assert agent.enabled, "no telemetry = maybe in the air: control stays"


def test_old_channels_are_not_sent(tmp_path):
    agent, shell, sock, telemetry, actions = make(tmp_path)
    agent.setEnabled(True)
    actions.age = 0.5  # the radio stopped giving channels
    agent._send()
    actions.age = None  # nobody reads the radio any more
    agent._send()
    assert sock.sent == [], "frozen channels never go to the drone"
    actions.age = 0.05
    agent._send()
    assert len(sock.sent) == 1


def test_no_failsafe_positions_any_more(tmp_path):
    """«Задані положення» + «Запам’ятати положення» are gone (owner 2026-12-10); an old saved choice reads as «stop»."""
    agent, shell, sock, telemetry, actions = make(tmp_path)
    agent.setFailsafe("values")
    assert agent.failsafe == "stop" and not hasattr(agent, "captureFailsafe")
    agent._settings_path.write_text('{"failsafe": "values", "values": [1500, 1500]}', encoding="utf-8")
    assert agent._load() == "stop"


def test_agent_follows_a_new_camera_address(tmp_path):
    agent, shell, sock, telemetry, actions = make(tmp_path)
    agent.setEnabled(True)
    agent._send()
    seq = agent._seq
    agent._connections.control_host = lambda d: "fd00::5"
    agent._ask_status()
    agent._send()
    assert sock.sent[-1][1] == ("fd00::5", ca.UDP_PORT) and agent._seq == seq + 2 and agent._key == b"k" * 16


def test_close_stops_the_agent_on_the_ground_and_forgets_it_in_the_air(tmp_path):
    agent, shell, sock, telemetry, actions = make(tmp_path)
    agent.setEnabled(True)
    shell.ran.clear()
    agent.close()
    assert _ran(shell) == [ca.STOP] and not agent.enabled
    agent, shell, sock, telemetry, actions = make(tmp_path)
    agent.setEnabled(True)
    telemetry.telemetry = {"armed": True}
    shell.ran.clear()
    agent.close()
    assert shell.ran == [], "maybe in the air: nothing on the camera, its failsafe until the station is back"


def status_bytes(
    seq,
    state=1,
    frames=0,
    age=12,
    control=1,
    temp=0x7FFF,
    load=0xFFFF,
    metrics=b"",
    key=KEY,
    fec=(0, 0, 0, 0, 0, 0),
    fc=(0, 0, 0, 0, 0),
    metrics_ok=None,
    uptime=3600,
):
    pct, flags, flows, data, spares, copies = fec
    head = (
        b"UH"
        + bytes([ca.VERSION, 0x82])
        + struct.pack(
            "<IBIIHBBhHIBBBIIIBIIIIH",
            seq,
            state,
            frames,
            0,
            age,
            0,
            control,
            temp,
            load,
            uptime,
            (int(bool(metrics)) if metrics_ok is None else int(metrics_ok)) | flags,
            pct,
            flows,
            data,
            spares,
            copies,
            *fc,
            len(metrics),
        )
    )
    body = head + metrics
    return body + ca.mac(key, body)


def test_status_parse_roundtrip():
    raw = status_bytes(9, frames=120, age=35, temp=625, load=87, metrics=b"venc0_bitrate_kbps 4012\n")
    assert ca.parse_status(raw, bytes(16)) is None, "an answer without our key is not trusted"
    assert ca.parse_status(raw, KEY) == {
        "roam": None,
        "seq": 9,
        "state": "active",
        "frames": 120,
        "rejected": 0,
        "ageMs": 35,
        "failsafe": "stop",
        "control": True,
        "tempC": 62.5,
        "load": 0.87,
        "uptimeS": 3600,
        "cpuBusy": None,
        "metricsOk": True,
        "encoderBridge": False,
        "switchable": False,
        "rcBad": False,
        "holdLive": False,
        "holdMs": None,
        "heldMs": None,
        "sent": {"0": 4012},
        "fec": {"pct": 0, "watching": False, "samePort": False, "flows": 0, "data": 0, "spares": 0},
        "copies": 0,
        "video": {"presets": False},
        "fps": {},
        "boot": {},
        "heat": {},
        "videoPause": None,
        "take": "",
        "start": "",
        "fcArmed": None,
        "latency": {},
        "zoneFast": False,
        "cameraTracker": False,
        "slots": {},
        "fc": {
            "configured": False,
            "reading": False,
            "speedBad": False,
            "openFailed": False,
            "protocol": "",
            "rcCrsf": False,
            "bytes": 0,
            "packets": 0,
            "asks": 0,
            "refused": 0,
        },
    }
    fec = ca.parse_status(status_bytes(2, fec=(18, 6, 1, 900, 120, 77)), KEY)
    assert fec["fec"] == {"pct": 18, "watching": True, "samePort": True, "flows": 1, "data": 900, "spares": 120}
    assert fec["copies"] == 77
    unknown = ca.parse_status(status_bytes(1, control=0), KEY)
    assert unknown["tempC"] is None and unknown["load"] is None and unknown["sent"] == {} and not unknown["control"]
    assert ca.parse_status(b"junk", KEY) is None
    # The agent's real CPU busy % comes as its own line after the /metrics lines, also when /metrics gave nothing.
    cpu = ca.parse_status(status_bytes(3, load=1303, metrics=b"uh_cpu_busy_pct 58\n", metrics_ok=False), KEY)
    assert cpu["cpuBusy"] == 58 and cpu["sent"] == {} and cpu["load"] == 13.03
    both = ca.parse_status(status_bytes(4, metrics=b"venc0_bitrate_kbps 4012\nuh_cpu_busy_pct 97\n"), KEY)
    assert both["cpuBusy"] == 97 and both["sent"] == {"0": 4012}, "the CPU line is no bitrate"
    # The frames the camera really gives and why fewer (agents from 2026-12-10): its own line, no bitrate either.
    fps = ca.parse_status(status_bytes(5, metrics=b"venc0_bitrate_kbps 1065\nuh_fps 50 5 30 1 2\n"), KEY)
    assert fps["fps"] == {"realFps": 5.0, "sensorFps": 5, "wantFps": 30, "fpsReason": "sensor-fixing", "fpsFixes": 2}
    assert fps["sent"] == {"0": 1065}
    unknown_fps = ca.parse_status(status_bytes(6, metrics=b"uh_fps -1 30 0 0 0\n"), KEY)["fps"]
    assert unknown_fps["realFps"] is None and unknown_fps["wantFps"] is None and unknown_fps["fpsReason"] == ""
    assert ca.parse_status(status_bytes(7), KEY)["fps"] == {}, "an older agent"
    # Power-on → first frame and the latency's parts (agents from 2026-12-15): own lines, no bitrate either.
    timing = ca.parse_status(
        status_bytes(8, metrics=b"venc0_bitrate_kbps 3000\nuh_boot 23 612\nuh_lat 333 500 1000\n"), KEY
    )
    assert timing["boot"] == {"firstFrameS": 23, "uptimeS": 612}
    assert timing["latency"] == {"frameMs": 33.3, "healMs": 500, "frameKbit": 100.0}
    assert timing["sent"] == {"0": 3000}
    unknown = ca.parse_status(status_bytes(9, metrics=b"uh_boot -1 5\nuh_lat 333 -1 -1\n"), KEY)
    assert unknown["boot"]["firstFrameS"] is None and unknown["latency"]["healMs"] is None
    assert unknown["latency"]["frameKbit"] is None
    older = ca.parse_status(status_bytes(10), KEY)
    assert older["boot"] == {} and older["latency"] == {}, "an older agent"
    # The video eased for the chip's heat (agents from 2026-12-15, audit №9): its own line, no bitrate either.
    heat = ca.parse_status(status_bytes(11, metrics=b"venc0_bitrate_kbps 2000\nuh_heat 1 900 1000 3\n"), KEY)
    assert heat["heat"] == {"level": 1, "warmC": 90.0, "hotC": 100.0, "rises": 3} and heat["sent"] == {"0": 2000}
    assert older["heat"] == {}, "an older agent"
    # The composed USB picture and its 30-frame cap are gone (owner 2026-12-16): an older agent's line is not read.
    usb = ca.parse_status(status_bytes(11, metrics=b"uh_heat 0 900 1000 0\nuh_usbpic 1 30\n"), KEY)
    assert "usbPic" not in usb and usb["heat"]["level"] == 0
    # «Обладнання» → «Камера»: the frames really delivered, not the setting.
    line = ca.health_line(True, {}, {"fps": 30, "realFps": 4.99})
    assert line.endswith("· 5 к/с"), line
    assert ca.parse_status(raw[:-1], KEY) is None, "a cut answer"


def test_disconnecting_the_camera_switches_control_off_on_the_ground_only(tmp_path):
    agent, shell, sock, telemetry, actions = make(tmp_path)
    agent.setEnabled(True)
    telemetry.telemetry = {"armed": True}
    agent._devices.activeId = ""
    agent._ask_status()
    assert agent.enabled, "maybe in the air: control stays"
    telemetry.telemetry = {"armed": False}
    shell.ran.clear()
    agent._ask_status()
    assert not agent.enabled and _ran(shell) == [ca.STOP] and actions.feeding is False


def test_the_status_agent_stays_on_the_camera_at_vyity_and_is_not_started_again_for_the_next_flight(tmp_path):
    """2.1.5 on the owner's drone: `pidof uhagent` was empty at every «Почати політ». The station killed the agent at
    every «Вийти» (the active camera cleared) and started it again at the next flight (one more open of the FC's
    UART), and fc_link meanwhile logged in to read the port over SSH. Now the status-only agent stays and keeps
    answering on the home screen; the next flight takes it as it is (no SSH at all)."""
    agent, shell, sock, telemetry, actions = make(tmp_path)
    agent._ensure()
    assert agent._session and any("start-stop-daemon" in c for c in shell.ran)
    agent._status, agent._status_at = {"switchable": True, "uptimeS": 900}, time.monotonic()
    shell.ran.clear()
    sent = len(sock.sent)
    agent._devices.activeId = ""  # «Вийти»
    agent._ask_status()
    assert shell.ran == [] and agent._session, "no STOP: the agent stays"
    assert len(sock.sent) == sent + 1 and sock.sent[-1][0][3] == 2, "the status goes on"
    agent._devices.activeId = "cam"  # «Почати політ» again
    agent._ensure()
    agent._ask_status()
    assert shell.ran == [], "the running agent is taken as it is: no restart, no login"
    # Control on (switched live) and «Вийти» on the ground: only the bit goes off, the agent stays.
    agent.setEnabled(True)
    assert agent.enabled and shell.ran == []
    agent._devices.activeId = ""
    agent._ask_status()
    assert not agent.enabled and agent._session and shell.ran == [] and actions.feeding is False
    data, _ = sock.sent[-1]
    assert data[3] == 2 and not struct.unpack_from("<H", data, 11)[0] & 2, "the control bit went off"
    # Another camera picked: the old one's agent stops as before, once it has said that the controls are off.
    agent._devices.activeId = "other"
    agent._ask_status()
    assert shell.ran == []
    agent._off_done()
    agent._devices.activeId = "other"
    agent._ask_status()
    assert _ran(shell) == [ca.STOP] and not agent._session


def test_the_camera_settings_window_shows_numbers_on_the_home_screen(tmp_path):
    """2.1.13 on the owner's drone: the camera ⚙ on the home screen read «чип — · процесор — · … — к/с» while the
    camera answered: no camera is flown there, so the agent ran nowhere. Now the open ⚙ has the agent started for its
    camera; until it answers the line says why, never a row of dashes."""
    agent, shell, sock, telemetry, actions = make(tmp_path)
    agent._devices.activeId = ""  # the home screen
    agent._ensure()
    assert not agent._session and shell.ran == [], "nothing flown, no window open: no agent"
    assert agent.healthFor("cam", True, {}) == "На зв’язку · запускаю прошивку камери…"
    agent.watchFor("cam")
    agent._ensure()
    assert agent._session and agent._device == "cam" and any("start-stop-daemon" in c for c in shell.ran)
    assert agent.healthFor("cam", True, {}) == "На зв’язку · запускаю прошивку камери…", "started, not answered yet"
    agent._status = {
        "tempC": 52.0,
        "cpuBusy": 18,
        "uptimeS": 400,
        "sent": {"0": 2048},
        "video": {"presets": True, "fps": 30, "bitrateKbps": 2048},
        "fps": {"realFps": 29.9},
    }
    agent._status_at = time.monotonic()
    line = agent.healthFor("cam", True, {})
    assert line == "На зв’язку · чип 52 °C · процесор 18 % · працює 6 хв · 2,0 Мбіт/с · 30 к/с", line
    # The window closed: the status-only agent stays (as after «Вийти»), nothing stopped.
    shell.ran.clear()
    agent.watchFor("")
    agent._ask_status()
    assert shell.ran == [] and agent._session
    # In flight on another camera: that camera's ⚙ says where the numbers are.
    agent._devices.activeId = "other"
    assert agent.healthFor("cam2", True, {}) == "На зв’язку · цифри — лише з камери, на якій зараз політ"
    agent._status_at, agent._started_at = 1.0, 0.5  # answered once, then went silent
    agent._devices.activeId = "cam"
    assert agent.healthFor("cam", True, {}) == "На зв’язку · прошивка камери не відповідає"
    # The ⚙ tiles: a status that is late (5 s) keeps its numbers instead of «—» (2.1.40); then silent = amber + restart.
    agent._devices.activeId = ""
    agent._status = {"tempC": 52.0, "cpuBusy": 18, "uptimeS": 400}
    agent._status_at = time.monotonic() - 5
    late = agent.numbersFor("cam", {})
    assert late["tempC"] == 52.0 and not late["silent"] and late["reason"] == ""
    agent._status_at = time.monotonic() - 30
    silent = agent.numbersFor("cam", {})
    assert silent["tempC"] is None and silent["silent"] and silent["canRestart"]
    assert not agent.numbersFor("cam2", {})["canRestart"], "only the camera this station's agent runs on"
    installs = []
    agent._install = lambda link, control, kill: installs.append((control, kill))
    agent.restartFor("cam2")
    assert installs == []
    agent.restartFor("cam")
    assert installs == [(False, True)]
    agent._devices.activeId = "cam"  # in flight: never restarted from here
    agent.restartFor("cam")
    assert installs == [(False, True)] and not agent.numbersFor("cam", {})["canRestart"]


def test_control_loss_from_the_counts():
    assert ca.control_loss([]) is None and ca.control_loss([(10, 10)]) is None
    assert ca.control_loss([(0, 0), (20, 20)]) is None, "too few frames sent to tell"
    assert ca.control_loss([(0, 0), (100, 100)]) == 0.0
    assert ca.control_loss([(0, 0), (50, 48), (200, 194)]) == 3.0
    assert ca.control_loss([(0, 0), (100, 105)]) == 0.0, "never below zero"


class AnswerSock(Sock):
    """Answers each status request the way the agent does: its state, the frames taken, the age."""

    def __init__(self):
        super().__init__()
        self.answers = []
        self.taken = 0
        self.frames = 0
        self.age = 12
        self.state = 1

    def sendto(self, data, addr):
        super().sendto(data, addr)
        if data[3] == 1:
            self.frames += 1
            self.taken += 1 if self.frames % 50 else 0  # one frame in 50 lost on the way
        if data[3] == 2:
            seq = struct.unpack_from("<I", data, 4)[0]
            self.answers.append(
                status_bytes(
                    seq, self.state, self.taken, self.age, temp=480, metrics=b"venc0_bitrate_kbps 3000\n", key=b"k" * 16
                )
            )

    def recv(self, n):
        if not getattr(self, "answers", None):
            raise BlockingIOError
        return self.answers.pop(0)


def test_osd_control_link_age_and_loss(tmp_path):
    agent, shell, _, telemetry, actions = make(tmp_path)
    sock = AnswerSock()
    agent._socket_factory = lambda h: sock
    assert agent.link == {"on": False}
    agent.setEnabled(True)
    link = agent.link
    assert link["on"] and not link["answering"] and link["ageMs"] is None, "no answer yet"
    for _ in range(4):
        for _ in range(25):
            agent._send()
        agent._ask_status()
        agent._read_answers()
    link = agent.link
    assert link["answering"] and link["state"] == "active" and link["ageMs"] == 12
    assert link["lossPct"] == 2.7 and link["rttMs"] is not None
    sock.state, sock.age = 3, 900
    agent._ask_status()
    agent._read_answers()
    assert agent.link["state"] == "failsafe" and agent.link["ageMs"] == 900
    agent._status_at -= ca.ANSWER_MAX_AGE + 0.1
    assert not agent.link["answering"] and agent.link["ageMs"] is None, "an old answer is not shown as fresh"


class Feed:
    def __init__(self):
        self.reports = []

    def take_agent_report(self, report):
        self.reports.append(report)


def test_the_agent_runs_on_every_connected_camera_with_status_only(tmp_path):
    agent, shell, _, telemetry, actions = make(tmp_path)
    sock = AnswerSock()
    agent._socket_factory = lambda h: sock
    feed = Feed()
    agent.attach(feed)
    agent._ensure()
    conf = shell.files[ca.CONF][0].decode()
    assert "control=2" in conf and "port=/dev/ttyS2" in conf, "status only: the FC's port read, steered only once on"
    start = next(c for c in shell.ran if "start-stop-daemon" in c)
    guard, start = start.split(f"> {ca.CLAIM}; ", 1)
    assert guard.startswith("uh_me="), "whose agent runs there is looked at in the same command as the kill"
    assert start.startswith(
        fl.speed_once("/dev/ttyS2", 115200, hold=ca.NO_FC)
    ), "the port is never opened only to read its speed: known = untouched, else set in one open"
    assert "grep -qx '/dev/ttyS2 115200'" in start and "stty -F /dev/ttyS2 2>" not in start
    assert "stty -F /dev/ttyS2 115200 raw" in start and "begin /dev/ttyS2 115200" in start
    assert any("start-stop-daemon" in c for c in shell.ran) and not agent.enabled
    assert actions.feeding is None, "the radio is not read for the status alone"
    agent._ask_status()
    agent._read_answers()
    report = agent.report
    assert report["tempC"] == 48.0 and report["sent"] == {"0": 3000} and report["metricsOk"]
    assert feed.reports[-1] == report, "the flight bar and the temperature get it"
    assert agent.agentText.startswith("працює")
    shell.ran.clear()
    agent._ensure()
    assert not shell.ran, "an answering agent is left as it is"
    # Control on and off restart it with a fresh config; the status goes on.
    agent.setEnabled(True)
    assert agent.enabled and "control=1" in shell.files[ca.CONF][0].decode()
    agent.setEnabled(False)
    assert not agent.enabled and "control=2" in shell.files[ca.CONF][0].decode() and agent._session
    assert actions.feeding is False
    shell.ran.clear()
    agent.close()
    assert _ran(shell) == [ca.STOP], "the station quits: the status agent stops"


def test_an_agent_left_running_is_not_touched_while_the_drone_may_fly(tmp_path):
    (tmp_path / "agent.json").write_text('{"steering": true}')  # the station's last agent had the controls
    agent, shell, *_ = make(tmp_path, armed=None)
    shell.run = lambda command: (
        shell.ran.append(command),
        (0, "812\n") if command == ca.STEERING_PIDS else _said(command),
    )[1]
    agent._ensure()  # the key on the camera first (none here)
    agent._ensure()
    assert shell.ran == [ca.READ_SESSION, ca.STEERING_PIDS] and not shell.files, "nothing killed, nothing written"
    assert not agent._session and agent._next_try > time.monotonic()
    shell.ran.clear()
    agent._ensure()
    assert not shell.ran, "it waits before looking again"


def test_the_images_fc_scanner_is_no_agent_and_a_status_agent_is_replaced_without_telemetry(tmp_path):
    """2.1.5 + Uhiles 0.2.14 on the owner's drone, 10 of 10 boots: S00uhfc's `uhagent --scan-fc --hold` stays after
    boot holding the UARTs; the station's `pidof uhagent` saw it, took it for a running agent «that may fly the drone»
    (no telemetry: with no agent none comes) and never started its own: no answer to /request/idr, no picture ever.
    Now: the scanner is never an agent (its cmdline), never killed by the station, and an agent the station never gave
    the controls is replaced even with the arm state unknown."""
    import shutil
    import subprocess
    import sys

    agent, shell, _sock, telemetry, _actions = make(tmp_path, armed=None)
    agent._ensure()
    assert any("start-stop-daemon" in c for c in shell.ran), "no telemetry, no steering agent: ours is started"
    assert any(ca.KILL_AGENTS in c for c in shell.ran) and "killall" not in ca.START + ca.STOP
    assert "-p /tmp/uhagent.pid" in ca.START, "start-stop-daemon matches our pid file, not /usr/bin/uhagent"
    telemetry.telemetry = {"armed": False}
    agent.setEnabled(True)
    assert agent._steering and '"steering": true' in (tmp_path / "agent.json").read_text()
    agent.setEnabled(False)
    assert not agent._steering, "controls off: a left agent steers nothing"
    sh = shutil.which("sh")
    if not sh or not Path("/proc/self/cmdline").exists():
        return  # the shell part needs Linux's /proc (CI)
    # The shell part on a real shell: a scanner and an agent both called uhagent; only the agent is listed and killed.
    sleeper = "import time; time.sleep(30)"
    scanner = subprocess.Popen([sys.executable, "-c", sleeper, "--scan-fc", "--hold"])
    steering = subprocess.Popen([sys.executable, "-c", sleeper, "/etc/uhagent.conf"])
    try:
        time.sleep(0.2)
        fake_pidof = f"pidof() {{ echo {scanner.pid} {steering.pid}; }}; "
        out = subprocess.run([sh, "-c", fake_pidof + ca.AGENT_PIDS], capture_output=True, text=True).stdout.split()
        assert out == [str(steering.pid)], (out, scanner.pid, steering.pid)
        # The image's boot start (status only) is never one that may steer: replaced like any status-only agent.
        boot = subprocess.Popen([sys.executable, "-c", sleeper, "/tmp/uhagent.boot.conf"])
        time.sleep(0.2)
        both = f"pidof() {{ echo {scanner.pid} {steering.pid} {boot.pid}; }}; "
        out = subprocess.run([sh, "-c", both + ca.STEERING_PIDS], capture_output=True, text=True).stdout.split()
        boot.kill()
        assert out == [str(steering.pid)], (out, boot.pid)
        subprocess.run([sh, "-c", fake_pidof + ca.KILL_AGENTS], check=True)
        steering.wait(5)
        assert scanner.poll() is None, "the scanner keeps holding the ports"
    finally:
        for proc in (scanner, steering):
            proc.kill()


def test_a_silent_agent_is_started_again(tmp_path):
    agent, shell, *_ = make(tmp_path)
    agent._ensure()
    assert agent._session
    agent._started_at -= ca.SILENT_S + 1
    shell.ran.clear()
    agent._ensure()
    assert not shell.ran, "never answered since it was started: not restarted every 20 s (it only loads the camera)"
    assert agent.agentText == "не відповідає"
    agent._started_at -= ca.RETRY_FAILED_S
    agent._ensure()
    assert any("start-stop-daemon" in c for c in shell.ran), "no answer for long: the camera may have restarted"
    # It answered once and then went silent: started again after SILENT_S. A second to either side of the limit: exactly
    # on it (as here up to 2026-12-25) the rounding of (t + 1) - (SILENT_S + 1) decided, when the clock had not moved.
    agent._status_at = time.monotonic() - (ca.SILENT_S - 1)
    agent._started_at = agent._status_at - 1
    shell.ran.clear()
    agent._ensure()
    assert not shell.ran, "not silent for long enough yet"
    agent._status_at = time.monotonic() - (ca.SILENT_S + 1)
    agent._started_at = agent._status_at - 1
    agent._ensure()
    assert any("start-stop-daemon" in c for c in shell.ran)


def test_agent_line_says_starting_on_our_firmware_and_working_while_it_answers(tmp_path):
    agent, shell, *_ = make(tmp_path)
    agent._busy = True
    assert agent.agentText == "ставлю на камеру…"
    agent._runs_ours = lambda device: True
    assert agent.agentText == "запускаю…", "our firmware carries the agent: it is started, not put on"
    agent._session = True
    assert agent.agentText == "не відповідає · перезапускаю…"
    agent._status, agent._status_at = {"metricsOk": True}, time.monotonic()
    assert agent.agentText.startswith("працює"), "a fresh answer wins over a restart in progress"


def test_a_copy_of_a_control_frame_is_dropped_quietly_and_never_applied_twice(tmp_path, agent_binary):
    proc, sock, addr, out = start(tmp_path, agent_binary)
    try:
        first = ca.build_frame(1, [1500] * 4, KEY)
        sock.sendto(first, addr)
        sock.sendto(first, addr)  # the station's copy, 5 ms later
        second = ca.build_frame(2, [1600] * 4, KEY)
        sock.sendto(second, addr)
        sock.sendto(first, addr)  # a late copy of an older frame: refused, it never goes back
        sock.sendto(second, addr)
        time.sleep(0.1)
        st = status(sock, addr, 3)
        assert st["frames"] == 2 and st["copies"] == 2 and st["rejected"] == 1
        assert wait_until(lambda: (msp_frames(out.read_bytes()) or [None])[-1] == [1600] * 4)
        frames = msp_frames(out.read_bytes())
        assert [1500] * 4 not in frames[frames.index([1600] * 4) :], "the late copy of the older frame"
    finally:
        proc.kill()


def rtp_packet(seq, ts, marker=False, size=300, ssrc=0x1234):
    import random

    header = struct.pack("!BBHII", 0x80, (0x80 if marker else 0) | 97, seq & 0xFFFF, ts, ssrc)
    return header + bytes(random.getrandbits(8) for _ in range(size))


def test_spares_for_the_video_match_the_station_and_rebuild_lost_packets(tmp_path, agent_binary):
    import video_fec as vf

    station = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    station.bind(("127.0.0.1", 0))
    station.settimeout(ANSWER_S)
    video_port = free_port()
    extra = f"fec_test={video_port}\nfec_to=127.0.0.1:{station.getsockname()[1]}\n"
    proc, sock, addr, out = start(tmp_path, agent_binary, control=False, extra=extra)
    camera = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.sendto(ca.build_status_request(1, 25, KEY), addr)
        assert ca.parse_status(sock.recv(2048), KEY)["fec"]["pct"] == 25
        # A first frame whole: until the station has seen spares it holds nothing back (no wait without them).
        first = [rtp_packet(65520 + i, 8000, marker=i == 9, size=300) for i in range(10)]
        frame = [rtp_packet(65530 + i, 9000, marker=i == 9, size=200 + 37 * i) for i in range(10)]
        for packet in first + frame:
            camera.sendto(packet, ("127.0.0.1", video_port))
        got = [station.recv(4096) for _ in range(6)]  # 25 % of 10 packets = 3 spares a frame
        assert got == vf.encode(first, 3) + vf.encode(frame, 3), "the camera's spares are the station's own math"
        spares = got[3:]
        receiver = vf.FecReceiver()
        passed = []
        for packet in first:
            passed += receiver.feed(packet, 0.0)
        for spare in got[:3]:
            passed += receiver.spare(spare, 0.0)
        assert [p for p, _ in passed] == first
        passed = []
        for i, packet in enumerate(frame):
            if i not in (2, 3, 7):  # lost on the way
                passed += receiver.feed(packet, 0.001)
        for spare in spares:
            passed += receiver.spare(spare, 0.002)
        assert [p for p, _ in passed] == frame, "every lost packet rebuilt, the order kept"
        # Off: no spares any more.
        sock.sendto(ca.build_status_request(2, 0, KEY), addr)
        st = ca.parse_status(sock.recv(2048), KEY)
        assert st["fec"]["pct"] == 0 and st["fec"]["data"] == 20 and st["fec"]["spares"] == 6
        camera.sendto(rtp_packet(1, 10000, marker=True), ("127.0.0.1", video_port))
        assert_silent(station)
    finally:
        proc.kill()
        camera.close()
        station.close()


def test_encoder_request_roundtrip_and_refusals():
    raw = ca.build_encoder_request(7, "/request/idr", KEY)
    assert raw[3] == 3 and raw[8] == 6 and raw[9:21] == b"/request/idr"
    for bad in ("/metrics", "/api/v1/set?a=1 b", "/api/v1/" + "x" * 60, "http://x/api/v1/"):
        with pytest.raises(ValueError):
            ca.build_encoder_request(1, bad, KEY)
    body = b"UH" + bytes([ca.VERSION, 0x83]) + struct.pack("<IHH", 7, 200, 2) + b"ok"
    answer = body + ca.mac(KEY, body)
    assert ca.parse_encoder_answer(answer, KEY) == {"seq": 7, "status": 200, "body": "ok"}
    assert ca.parse_encoder_answer(answer, b"x" * 16) is None, "another key"
    assert ca.parse_encoder_answer(answer[:-1], KEY) is None


def test_the_agent_passes_encoder_requests_and_counts_the_video(tmp_path, agent_binary):
    """Our firmware: Waybeam's API only on the camera itself; the station reaches it through the agent, and the
    agent counts the video's bitrate itself (Waybeam has no /metrics)."""
    import http.server
    import threading

    seen = []

    class Encoder(http.server.BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802 - the http.server name
            if self.path not in ("/metrics", "/api/v1/pip"):  # the agent's own polls (metrics 1 s, USB picture 2 s)
                seen.append(self.path)
            ok = self.path.startswith("/api/v1/set") or self.path == "/request/idr"
            self.send_response(200 if ok else 404)
            self.end_headers()
            self.wfile.write(b'{"ok":true}' if ok else b"no")

        def log_message(self, *a):
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), Encoder)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    video_port = free_port()
    extra = (
        f"encoder=127.0.0.1:{server.server_address[1]}\nmetrics=127.0.0.1:{server.server_address[1]}\n"
        f"watch=1\nfec_test={video_port}\nfec_to=127.0.0.1:9\n"
    )
    proc, sock, addr, out = start(tmp_path, agent_binary, control=False, extra=extra)
    camera = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.sendto(ca.build_encoder_request(1, "/api/v1/set?video0.bitrate=4096", KEY), addr)
        answer = ca.parse_encoder_answer(sock.recv(2048), KEY)
        assert answer == {"seq": 1, "status": 200, "body": '{"ok":true}'}
        sock.sendto(ca.build_encoder_request(2, "/request/idr", KEY), addr)
        assert ca.parse_encoder_answer(sock.recv(2048), KEY)["status"] == 200
        assert seen == ["/api/v1/set?video0.bitrate=4096", "/request/idr"]
        # A path the station's helper would never build is refused by the agent too.
        body = b"UH" + bytes([ca.VERSION, 3]) + struct.pack("<IB", 3, 4) + b"/metrics"
        sock.sendto(body + ca.mac(KEY, body), addr)
        assert ca.parse_encoder_answer(sock.recv(2048), KEY)["status"] == 400
        assert len(seen) == 2
        # ≈1 Mbit/s of video: the agent reports the bitrate it counted (the encoder has no /metrics).
        stop = threading.Event()

        def video():
            while not stop.is_set():
                camera.sendto(rtp_packet(1, 1000, size=1000), ("127.0.0.1", video_port))
                # camera 2's own stream (RTP type 99), four times as much: counted apart (bench 2.1.51 M5)
                second = bytearray(rtp_packet(1, 1000, size=1000))
                second[1] = second[1] & 0x80 | 99
                for _ in range(4):
                    camera.sendto(bytes(second), ("127.0.0.1", video_port))
                time.sleep(0.008)

        sender = threading.Thread(target=video, daemon=True)
        sender.start()
        time.sleep(2.5)
        st = status(sock, addr, 10)
        stop.set()
        sender.join()
        assert st["encoderBridge"] and st["metricsOk"]
        assert 300 <= st["sent"]["0"] <= 1500, st["sent"]
        assert 3 <= st["sent"]["1"] / st["sent"]["0"] <= 5, st["sent"]
    finally:
        proc.kill()
        camera.close()
        server.shutdown()


def test_config_on_our_firmware_bridges_the_encoder():
    conf = ca.config_text(None, KEY, "stop", [], control=False, ours=True)
    assert "encoder=127.0.0.1:80" in conf and "watch=1" in conf
    assert "encoder=" not in ca.config_text(None, KEY, "stop", [], control=False)


class EncoderSock(AnswerSock):
    """Status answers with the encoder bridge on, and the agent's answers to encoder requests."""

    def __init__(self, refuse=()):
        super().__init__()
        self.paths, self.refuse = [], refuse

    def sendto(self, data, addr):
        if data[3] == 2:
            seq = struct.unpack_from("<I", data, 4)[0]
            Sock.sendto(self, data, addr)
            self.answers.append(status_bytes(seq, control=0, key=b"k" * 16, fec=(0, 8, 0, 0, 0, 0)))
            return
        if data[3] == 3:
            Sock.sendto(self, data, addr)
            seq, count = struct.unpack_from("<IB", data, 4)
            path = data[9 : 9 + 2 * count].rstrip(b"\0").decode()
            self.paths.append(path)
            status = 409 if any(r in path for r in self.refuse) else 200
            body = b"{}"
            head = b"UH" + bytes([ca.VERSION, 0x83]) + struct.pack("<IHH", seq, status, len(body))
            self.answers.append(head + body + ca.mac(b"k" * 16, head + body))
            return
        super().sendto(data, addr)


def ours_agent(tmp_path, sock):
    agent, shell, *_ = make(tmp_path)
    agent._socket_factory = lambda h: sock
    agent._devices.items = [{"id": "cam", "openipcIdentity": {"prepared": {"ours": True}}}]
    agent._ensure()
    assert "encoder=127.0.0.1:80" in shell.files[ca.CONF][0].decode()
    agent._ask_status()
    agent._read_answers()
    return agent


def test_key_frames_go_to_our_firmware_through_the_agent(tmp_path):
    sock = EncoderSock()
    agent = ours_agent(tmp_path, sock)
    assert agent.runs_ours_at("10.1.1.2") and not agent.runs_ours_at("10.1.1.9")
    assert agent.encoder_call("10.1.1.9", "/request/idr")["state"] == "unsupported", "another camera"
    assert agent.encoder_call("10.1.1.2", "/request/idr") == {"state": "applied"}, "main thread: sent, not waited"
    assert sock.paths[-1] == "/request/idr"


def test_a_full_frame_goes_over_ssh_too_when_the_agent_went_silent(tmp_path):
    """Owner's drone 2026-12-10, a power cycle in flight: the station's session still stood (20 s) and every ask waited
    for an agent that was gone; the picture came 9 s after the camera answered. The ask goes to the agent at once, never
    waiting, and an agent silent IDR_SSH_AFTER_S gets it over SSH too (a thread of its own)."""
    import threading

    sock = EncoderSock()
    agent = ours_agent(tmp_path, sock)
    shell = agent._shell_for("10.1.1.2")
    shell.ran.clear()
    agent._status_at -= ca.IDR_SSH_AFTER_S + 1  # no status answer since: the camera restarted
    agent._started_at = agent._status_at
    out = {}
    started = time.monotonic()
    worker = threading.Thread(target=lambda: out.update(r=agent.encoder_call("10.1.1.2", "/request/idr")))
    worker.start()
    worker.join(5)
    assert out["r"] == {"state": "applied"} and time.monotonic() - started < 0.5, "never waited for the silent agent"
    assert agent.idr_direct == 1 and sock.paths[-1] == "/request/idr", "the agent is asked at once anyway"
    end = time.monotonic() + 3
    while shell.ran != [ca.SSH_IDR] and time.monotonic() < end:
        time.sleep(0.01)
    assert shell.ran == [ca.SSH_IDR], shell.ran
    agent._status_at = time.monotonic()
    agent._idr_ssh_left = ca.SSH_IDR_TRIES
    assert agent._answering("10.1.1.2"), "answering again: the agent carries the asks"


def test_a_full_frame_never_waits_for_the_stations_own_thread(tmp_path):
    """Owner's bench 2026-12-16 («▶ Політ»: video at 1.1 s, picture at 2.5–2.8 s): the ask waited for the station's own
    thread (busy opening the flight screen) and then went over SSH. Now it goes to the agent from the asking thread,
    with no SSH while the agent answers, even with no status read for a while (that thread busy)."""
    import threading

    sock = EncoderSock()
    agent = ours_agent(tmp_path, sock)
    shell = agent._shell_for("10.1.1.2")
    shell.ran.clear()
    agent._status_at -= ca.ANSWER_MAX_AGE + 0.5  # the station's thread did not read the answers meanwhile
    sent = len(sock.paths)
    out = {}
    worker = threading.Thread(target=lambda: out.update(r=agent.encoder_call("10.1.1.2", "/request/idr")))
    worker.start()
    worker.join(5)
    assert out["r"] == {"state": "applied"} and sock.paths[sent:] == ["/request/idr"]
    time.sleep(0.1)
    assert shell.ran == [] and agent.idr_over_ssh == 0, "no SSH login while the agent may well answer"


def test_official_firmware_takes_nothing(tmp_path):
    sock = EncoderSock()
    agent, shell, *_ = make(tmp_path)
    agent._socket_factory = lambda h: sock
    agent._devices.items = [{"id": "cam", "openipcIdentity": {"prepared": {}}}]
    agent._ensure()
    agent._ask_status()
    agent._read_answers()
    assert agent.encoder_call("10.1.1.2", "/request/idr")["state"] == "unsupported" and not sock.paths


def test_ircut_pins_go_to_our_agent_only_when_known():
    conf = ca.config_text(None, KEY, "stop", [], control=False, ours=True, ircut_pins=[78, 79])
    assert "ircut=78,79" in conf
    for bad in ([], [78], [78, 78], [78, "79"], [True, 79], [78, 900]):
        assert "ircut=" not in ca.config_text(None, KEY, "stop", [], control=False, ours=True, ircut_pins=bad)
    assert "ircut=" not in ca.config_text(
        None, KEY, "stop", [], control=False, ircut_pins=[78, 79]
    ), "official: majestic"
    for path in ("/night/on", "/night/off"):
        assert ca.parse_encoder_answer(b"", KEY) is None and ca.build_encoder_request(1, path, KEY)
    with pytest.raises(ValueError):
        ca.build_encoder_request(1, "/night/blink", KEY)


def test_the_agent_switches_the_ircut_filter_itself(tmp_path, agent_binary):
    """Our firmware has no majestic: /night/on|off is answered by the agent (a pulse on the filter's pins)."""
    proc, sock, addr, out = start(tmp_path, agent_binary, control=False, extra="ircut=500,501\n")
    try:
        sock.sendto(ca.build_encoder_request(1, "/night/on", KEY), addr)
        assert ca.parse_encoder_answer(sock.recv(2048), KEY)["status"] == 200
        sock.sendto(ca.build_encoder_request(2, "/night/off", KEY), addr)
        assert ca.parse_encoder_answer(sock.recv(2048), KEY)["status"] == 200
    finally:
        proc.kill()
    proc, sock, addr, out = start(tmp_path, agent_binary, control=False)
    try:
        sock.sendto(ca.build_encoder_request(1, "/night/on", KEY), addr)
        assert ca.parse_encoder_answer(sock.recv(2048), KEY)["status"] == 404, "pins unknown: no night mode"
    finally:
        proc.kill()


def test_without_pins_from_the_station_the_agent_asks_the_camera(tmp_path, agent_binary):
    """Uhiles v0.2.8 knows its own pins (uhircut): a fresh camera the station never read them from has night mode."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "uhircut").write_text("#!/bin/sh\necho 500\necho 501\necho led=502\n")
    (bin_dir / "uhircut").chmod(0o755)
    env = dict(os.environ, PATH=f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}")
    proc, sock, addr, out = start(tmp_path, agent_binary, control=False, env=env)
    try:
        sock.sendto(ca.build_encoder_request(1, "/night/on", KEY), addr)
        assert ca.parse_encoder_answer(sock.recv(2048), KEY)["status"] == 200
    finally:
        proc.kill()


def test_our_firmware_starts_its_own_agent_without_a_build_and_never_falls_back_to_http(tmp_path):
    """The owner's SSC30KQ on our firmware (2026-12-07): /usr/bin/uhagent is there; a station without its own ARM
    build starts that one (nothing uploaded), and while it does not answer nothing goes to port 80 over the LAN."""
    agent, shell, *_ = make(tmp_path, binary=False)
    agent._devices.items = [{"id": "cam", "host": "10.1.1.2", "openipcIdentity": {"prepared": {}}}]
    agent._ensure()
    assert not shell.ran, "official firmware without a build: nothing to put there"
    assert agent.encoder_call("10.1.1.2", "/request/idr")["state"] == "unsupported", "not Uhiles: nothing"
    agent._devices.items[0]["openipcIdentity"]["prepared"]["ours"] = True
    assert agent.available
    assert agent.encoder_call("10.1.1.2", "/request/idr")["state"] == "failed", "ours, no agent yet: no HTTP"
    agent._ensure()
    assert any("start-stop-daemon" in c for c in shell.ran) and ca.AGENT not in shell.files
    assert "control=2" in shell.files[ca.CONF][0].decode()


def test_status_only_answers_are_read_without_any_control_frame(tmp_path):
    """Control off: no channel is ever sent, yet every answer is read (the real camera, 2.0.63: «не відповідає»)."""
    agent, shell, *_ = make(tmp_path)
    sock = AnswerSock()
    agent._socket_factory = lambda h: sock
    agent._ensure()
    assert agent._session and not agent.enabled and not agent._send_timer.isActive()
    assert agent._read_timer.isActive(), "the answers are read while the agent runs"
    agent._ask_status()
    agent._read_timer.timeout.emit()
    assert agent.report.get("tempC") == 48.0 and agent.agentText.startswith("працює")
    agent.close()
    assert not agent._read_timer.isActive()


def fc_piece(seq, data, key=KEY):
    head = b"UH" + bytes([ca.VERSION, 0x84]) + struct.pack("<IH", seq, len(data))
    return head + data + ca.mac(key, head + data)


def test_flight_controller_pieces_are_checked_and_put_in_order():
    assert ca.parse_fc_data(fc_piece(3, b"abc"), KEY) == (3, b"abc")
    assert ca.parse_fc_data(fc_piece(3, b"abc"), bytes(16)) is None, "not tagged with our key"
    assert ca.parse_fc_data(fc_piece(3, b"abc")[:-1], KEY) is None
    clock = [0.0]
    order = ca.FcOrder(hold_s=0.05, clock=lambda: clock[0])
    assert order.push(5, b"a") == [b"a"]
    assert order.push(7, b"c") == [], "waits for the one it overtook"
    assert order.push(6, b"b") == [b"b", b"c"]
    assert order.push(6, b"b") == [] and order.push(2, b"x") == [], "repeated or old"
    assert order.push(9, b"e") == []
    clock[0] = 0.06
    assert order.flush() == [b"e"] and order.lost == 1, "a lost piece is given up on"
    order.reset()
    assert order.push(1, b"new") == [b"new"], "a new session: its count from 1"


def test_msp_questions_are_read_only():
    frame = ca.build_msp_ask(4, [110, 108], KEY)
    assert frame[3] == 4 and struct.unpack_from("<IB2H", frame, 4) == (4, 2, 110, 108)
    for bad in ([200], [], [1, 250]):
        with pytest.raises(ValueError):
            ca.build_msp_ask(5, bad, KEY)


def test_ardupilot_parameter_reads_are_indexes_into_a_fixed_list():
    from fc_switches import MAV_PARAM_NAMES

    frame = ca.build_param_ask(4, [0, 1], KEY)
    assert frame[3] == 4 and struct.unpack_from("<IB2H", frame, 4) == (4, 2, 0x100, 0x101)
    for bad in ([len(MAV_PARAM_NAMES)], [], [-1]):
        with pytest.raises(ValueError):
            ca.build_param_ask(5, bad, KEY)


class FcSock(AnswerSock):
    """Status answers saying the agent reads the FC port, and its pieces of the data."""

    def __init__(self):
        super().__init__()
        self.wanted = []

    def sendto(self, data, addr):
        if data[3] == 2:
            seq, count = struct.unpack_from("<IB", data, 4)
            want = count >= 2 and struct.unpack_from("<H", data, 11)[0] & 1
            self.wanted.append(bool(want))
            Sock.sendto(self, data, addr)
            self.answers.append(
                status_bytes(seq, control=0, key=b"k" * 16, fc=(1 | (2 if want else 0) | 16, 0, 0, 0, 0))
            )
            return
        super().sendto(data, addr)


def test_the_flight_controller_data_through_the_agent(tmp_path):
    agent, shell, *_ = make(tmp_path)
    sock = FcSock()
    agent._socket_factory = lambda h: sock
    agent._ensure()
    link = {"port": "/dev/ttyS2", "baud": 115200, "protocol": "MSP"}
    agent._ask_status()
    agent._read_answers()
    assert agent.fc_ready(link) and not agent.fc_ready({**link, "port": "/dev/ttyS3"})
    got = []
    agent.fc_start(got.append)
    assert sock.wanted[-1] is True, "asked at once, not at the next half second"
    sock.answers += [fc_piece(1, b"hello", b"k" * 16), fc_piece(3, b"world", b"k" * 16), fc_piece(2, b" ", b"k" * 16)]
    agent._read_answers()
    assert b"".join(got) == b"hello world"
    assert agent.fc_ask(110) and sock.sent[-1][0][3] == 4
    assert not agent.fc_ask(200), "never a write command"
    agent.fc_stop()
    agent._ask_status()
    assert sock.wanted[-1] is False
    sock.answers.append(fc_piece(4, b"late", b"k" * 16))
    agent._read_answers()
    assert b"".join(got) == b"hello world", "nothing after the stop"


def test_a_flight_controller_found_later_goes_into_the_agents_config_on_the_ground(tmp_path):
    agent, shell, _, telemetry, _ = make(tmp_path)
    agent._fc_link.protocol = ""  # not found yet
    sock = AnswerSock()
    agent._socket_factory = lambda h: sock
    agent._ensure()
    assert "port=" not in shell.files[ca.CONF][0].decode()
    agent._ask_status()
    agent._read_answers()
    agent._fc_link.protocol = "MAVLink"
    telemetry.telemetry = {"armed": True}
    shell.ran.clear()
    agent._ensure()
    assert not shell.ran, "maybe flying: the agent is not restarted"
    telemetry.telemetry = {"armed": False}
    agent._ensure()
    conf = shell.files[ca.CONF][0].decode()
    assert "port=/dev/ttyS2" in conf and "protocol=mavlink" in conf and "control=2" in conf
    assert agent._fc_conf == {"port": "/dev/ttyS2", "baud": 115200, "protocol": "MAVLink"}


def open_pty(baud=None):
    import termios
    import tty

    master, slave = os.openpty()
    tty.setraw(slave)
    if baud is not None:
        attrs = termios.tcgetattr(slave)
        attrs[4] = attrs[5] = baud
        termios.tcsetattr(slave, termios.TCSANOW, attrs)
    os.set_blocking(master, False)
    return master, slave, os.ttyname(slave)


def read_all(fd, wait=0.3):
    time.sleep(wait)
    out = b""
    while True:
        try:
            chunk = os.read(fd, 4096)
        except (BlockingIOError, OSError):
            return out
        if not chunk:
            return out
        out += chunk


def fc_ask_raw(seq, ids, key=KEY):
    """An MSP question frame as anyone could build it (the station's builder refuses writes)."""
    body = b"UH" + bytes([ca.VERSION, 4]) + struct.pack(f"<IB{len(ids)}H", seq, len(ids), *ids)
    return body + ca.mac(key, body)


def fc_status(sock, addr, seq, want):
    sock.sendto(ca.build_status_request(seq, 0, KEY, fc_data=want), addr)
    while True:
        data = sock.recv(4096)
        st = ca.parse_status(data, KEY)
        if st is not None:
            return st


def test_on_a_mavlink_port_the_agent_writes_only_parameter_reads(tmp_path, agent_binary):
    """Audit 2.1.37 Є: an ArduPilot's parameters are READ by name (PARAM_REQUEST_READ, index −1); MSP ids, unknown
    indexes and anything else are refused."""
    import termios

    from pymavlink.dialects.v20 import ardupilotmega as mavlink

    master, slave, path = open_pty(termios.B115200)
    port = free_port()
    link = {"port": path, "baud": 115200, "protocol": "MAVLink"}
    conf = ca.config_text(link, KEY, "stop", [], control=False).replace(f"udp={ca.UDP_PORT}", f"udp={port}")
    (tmp_path / "conf").write_text(conf)
    proc = subprocess.Popen([str(agent_binary), str(tmp_path / "conf")])
    wait_listening(port, proc)
    time.sleep(0.2)
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.settimeout(1)
    addr = ("127.0.0.1", port)
    try:
        st = fc_status(sock, addr, 1, True)
        assert st["fc"]["reading"]
        sock.sendto(fc_ask_raw(2, [0x101, 110, 0x100 + 999, 0x125, 0x126, 0x127]), addr)  # at most 8 in one request
        sock.sendto(fc_ask_raw(3, [0x128, 0x129, 0x12A, 0x12B, 0x12C, 0x12D, 0x12E, 0x12F]), addr)
        raw = read_all(master)
        parser = mavlink.MAVLink(None)
        got = [m for m in parser.parse_buffer(raw) or []]
        assert [(m.get_type(), m.param_id, m.param_index) for m in got] == [
            ("PARAM_REQUEST_READ", "ARMING_RUDDER", -1),
            ("PARAM_REQUEST_READ", "RC16_REVERSED", -1),
            ("PARAM_REQUEST_READ", "FS_THR_ENABLE", -1),
            ("PARAM_REQUEST_READ", "THR_FAILSAFE", -1),
            ("PARAM_REQUEST_READ", "FS_LONG_ACTN", -1),
            ("PARAM_REQUEST_READ", "FS_ACTION", -1),
            ("PARAM_REQUEST_READ", "Q_ENABLE", -1),
            ("PARAM_REQUEST_READ", "MODE_CH", -1),
            ("PARAM_REQUEST_READ", "TUNE", -1),
            ("PARAM_REQUEST_READ", "TUNE_CHAN", -1),
            ("PARAM_REQUEST_READ", "ICE_START_CHAN", -1),
        ], raw  # 0x12F is past the last name: refused
        st = fc_status(sock, addr, 4, True)
        assert st["fc"]["asks"] == 11 and st["fc"]["refused"] == 3
    finally:
        proc.kill()
        os.close(master)
        os.close(slave)


def test_an_agent_without_the_newest_names_answers_all_the_others(tmp_path, agent_cc):
    """A new station with the camera's older agent: it refuses the three it does not have, and nothing else of that
    request (the station's own order, the whole list)."""
    import termios

    from pymavlink.dialects.v20 import ardupilotmega as mavlink

    from fc_link import PARAM_BATCH, PARAM_ORDER
    from fc_switches import KNOB_PARAMS, MAV_PARAM_NAMES

    source = (Path(__file__).resolve().parents[1] / "agent" / "uhagent.c").read_text(encoding="utf-8")
    older = source.replace(', "TUNE", "TUNE_CHAN", "ICE_START_CHAN"};', "};")
    assert older != source
    (tmp_path / "older.c").write_text(older, encoding="utf-8")
    binary = tmp_path / "older"
    subprocess.run([agent_cc, "-O2", "-pthread", "-o", str(binary), str(tmp_path / "older.c")], check=True)
    master, slave, path = open_pty(termios.B115200)
    port = free_port()
    link = {"port": path, "baud": 115200, "protocol": "MAVLink"}
    conf = ca.config_text(link, KEY, "stop", [], control=False).replace(f"udp={ca.UDP_PORT}", f"udp={port}")
    (tmp_path / "conf").write_text(conf)
    proc = subprocess.Popen([str(binary), str(tmp_path / "conf")])
    wait_listening(port, proc)
    time.sleep(0.2)
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.settimeout(1)
    addr = ("127.0.0.1", port)
    try:
        assert fc_status(sock, addr, 1, True)["fc"]["reading"]
        raw = b""
        for n in range(0, len(PARAM_ORDER), PARAM_BATCH):
            sock.sendto(ca.build_param_ask(10 + n, PARAM_ORDER[n : n + PARAM_BATCH], KEY), addr)
            raw += read_all(master)
        got = mavlink.MAVLink(None).parse_buffer(raw) or []
        assert {m.get_type() for m in got} == {"PARAM_REQUEST_READ"}
        assert [m.param_id for m in got] == [
            MAV_PARAM_NAMES[i] for i in PARAM_ORDER if MAV_PARAM_NAMES[i] not in KNOB_PARAMS
        ]
        st = fc_status(sock, addr, 100, True)
        assert st["fc"]["refused"] == 3 and st["fc"]["asks"] == len(MAV_PARAM_NAMES) - 3
    finally:
        proc.kill()
        os.close(master)
        os.close(slave)


def test_the_agent_reads_the_flight_controller_and_asks_only_msp_reads(tmp_path, agent_binary):
    import termios

    master, slave, path = open_pty(termios.B115200)
    port = free_port()
    link = {"port": path, "baud": 115200, "protocol": "MSP"}
    conf = ca.config_text(link, KEY, "stop", [], control=False).replace(f"udp={ca.UDP_PORT}", f"udp={port}")
    (tmp_path / "conf").write_text(conf)
    proc = subprocess.Popen([str(agent_binary), str(tmp_path / "conf")])
    wait_listening(port, proc)
    time.sleep(0.2)
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.settimeout(1)
    addr = ("127.0.0.1", port)
    try:
        st = fc_status(sock, addr, 1, False)
        assert st["fc"]["configured"] and st["fc"]["protocol"] == "MSP" and not st["fc"]["reading"]
        os.write(master, b"before")  # not asked for yet: never sent
        st = fc_status(sock, addr, 2, True)
        assert st["fc"]["reading"] and not st["fc"]["speedBad"]
        blob = bytes(range(256)) * 12  # 3 KB: more than one piece
        os.write(master, blob)
        got, deadline = {}, time.monotonic() + 2
        while sum(map(len, got.values())) < len(blob) and time.monotonic() < deadline:
            piece = ca.parse_fc_data(sock.recv(4096), KEY)
            if piece:
                got[piece[0]] = piece[1]
        assert b"".join(got[k] for k in sorted(got)) == blob, "every byte, in order, nothing old"
        assert max(map(len, got.values())) <= 1200 and len(got) >= 3
        # MSP questions: read-only ids only, the frame built by the agent.
        sock.sendto(fc_ask_raw(3, [110, 200, 108]), addr)
        assert read_all(master) == b"$M<\x00\x6e\x6e" + b"$M<\x00\x6c\x6c", "MSP_SET_RAW_RC (200) is never written"
        st = fc_status(sock, addr, 4, True)
        assert st["fc"]["asks"] == 2 and st["fc"]["refused"] == 1
        st = fc_status(sock, addr, 5, False)
        assert not st["fc"]["reading"]
        sock.sendto(fc_ask_raw(6, [110]), addr)
        assert read_all(master) == b"", "not asked for the data: no question is written (the port stays open)"
    finally:
        proc.kill()
        os.close(master)
        os.close(slave)


def test_the_agent_never_writes_to_mavlink_and_never_reads_a_port_at_another_speed(tmp_path, agent_binary):
    import termios

    for protocol, speed, bad in (("MAVLink", termios.B115200, False), ("MSP", termios.B57600, True)):
        master, slave, path = open_pty(speed)
        port = free_port()
        link = {"port": path, "baud": 115200, "protocol": protocol}
        conf = ca.config_text(link, KEY, "stop", [], control=False).replace(f"udp={ca.UDP_PORT}", f"udp={port}")
        (tmp_path / "conf").write_text(conf)
        proc = subprocess.Popen([str(agent_binary), str(tmp_path / "conf")])
        wait_listening(port, proc)
        time.sleep(0.2)
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.settimeout(1)
        addr = ("127.0.0.1", port)
        try:
            st = fc_status(sock, addr, 1, True)
            assert st["fc"]["speedBad"] is bad and st["fc"]["reading"] is not bad
            sock.sendto(fc_ask_raw(2, [110]), addr)
            assert read_all(master) == b"", "MAVLink is only read; a port at another speed is not used"
            attrs = termios.tcgetattr(slave)
            assert attrs[4] == speed, "the agent never changes the port's speed"
        finally:
            proc.kill()
            os.close(master)
            os.close(slave)


def test_a_port_the_boot_scan_holds_is_never_set_by_the_agent(tmp_path, agent_binary):
    """The camera's boot scan (`uhagent --scan-fc --hold`) set every port raw at its speed and holds it open; the
    station's agent starts beside it (2.1.7). On the SSC30KQ ANY tcsetattr reprograms the UART's divisor and LCR, the
    race under a flight controller's stream that hung the camera: the agent never sets a held port's line, it only
    opens it and checks it. A held port that is not raw is left as it is and not used (rcBad); a port nobody holds is
    made raw once, as before (an image without the scanner)."""
    import termios

    def run(held, raw):
        tel_master, tel_slave, tel_path = open_pty(termios.B115200)
        rc_master, rc_slave, rc_path = open_pty(termios.B115200)
        for fd in (tel_slave, rc_slave):  # as the scan leaves its ports: raw, receiving, no modem lines
            attrs = termios.tcgetattr(fd)
            attrs[2] |= termios.CLOCAL | termios.CREAD
            termios.tcsetattr(fd, termios.TCSANOW, attrs)
        if not raw:
            attrs = termios.tcgetattr(rc_slave)
            attrs[1] |= termios.OPOST | termios.ONLCR
            attrs[3] |= termios.ECHO | termios.ICANON
            termios.tcsetattr(rc_slave, termios.TCSANOW, attrs)
        before = termios.tcgetattr(rc_slave)
        (tmp_path / "held").write_text(f"{tel_path} 115200\n{rc_path} 115200\n" if held else "")
        port = free_port()
        link = {"port": tel_path, "baud": 115200, "protocol": "MSP"}
        conf = ca.config_text(link, KEY, "stop", [], control=True).replace(f"udp={ca.UDP_PORT}", f"udp={port}")
        conf += f"rc_port={rc_path}\nrc_baud=115200\nrc_protocol=crsf\nheld={tmp_path / 'held'}\n"
        (tmp_path / "conf").write_text(conf)
        proc = subprocess.Popen([str(agent_binary), str(tmp_path / "conf")])
        wait_listening(port, proc)
        time.sleep(0.2)
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.settimeout(1)
        addr = ("127.0.0.1", port)
        try:
            for seq in range(1, 16):
                sock.sendto(ca.build_frame(seq, [1500] * 8, KEY), addr)
                time.sleep(0.02)
            st = status(sock, addr, 16)
            return st, read_all(rc_master), before, termios.tcgetattr(rc_slave), read_all(tel_master)
        finally:
            proc.kill()
            for fd in (tel_master, tel_slave, rc_master, rc_slave):
                os.close(fd)

    st, wire, before, after, tel = run(held=True, raw=True)
    assert after == before, "a held raw port: its line settings untouched"
    assert len(crsf_channels(wire)) >= 5 and not st["rcBad"], "the channels go out as CRSF"
    assert tel == b"", "no MSP_SET_RAW_RC on the telemetry port beside CRSF"
    st, wire, before, after, _tel = run(held=True, raw=False)
    assert after == before, "a held port that is not raw is left as it is"
    assert wire == b"" and st["rcBad"], "and nothing is written to it (never mangled frames on the receiver input)"
    st, wire, before, after, _tel = run(held=False, raw=False)
    assert after != before and not after[3] & termios.ECHO, "a port nobody holds is made raw (an image without scan)"
    assert len(crsf_channels(wire)) >= 5 and not st["rcBad"]


# --- video presets on the camera (owner, 2026-12-09, roadmap items 5 and 6) ---------------------------------------
def video_block(
    table_id=0, number=0, flags=1, w=1280, h=720, fps=30, kbps=2048, enc=2048, share=0, reason=0, why=0, trend=0
):
    return struct.pack("<IBBHHBHHBBBB", table_id, number, flags, w, h, fps, kbps, enc, share, reason, why, trend)


def status_with_video(seq, block, key=KEY):
    raw = bytearray(status_bytes(seq, control=0, key=key, fec=(0, 8, 0, 0, 0, 0))[: -ca.MAC_LEN])
    raw[29] |= 32
    body = bytes(raw) + block
    return body + ca.mac(key, body)


def test_the_chosen_preset_and_the_links_figures_go_in_the_status_request():
    video = {"number": 11, "own": (1536, 30, 1280, 720), "report": {"lossPct": 2.5, "jitterMs": 31, "latencyMs": 412}}
    raw = ca.build_status_request(7, 12, KEY, fc_data=True, video=video)
    seq, count = struct.unpack_from("<IB", raw, 4)
    values = struct.unpack_from(f"<{count}H", raw, 9)
    assert seq == 7 and count == 11 and raw[-ca.MAC_LEN :] == ca.mac(KEY, raw[: -ca.MAC_LEN])
    assert values == (12, 1, 11, 250, 31, 412, 1, 1536, 30, 1280, 720)
    no_figures = struct.unpack_from("<11H", ca.build_status_request(8, 0, KEY, video={"number": 1}), 9)
    assert no_figures[2:7] == (1, 0, 0, 0xFFFF, 0), "no figures this second: «Авто» on the camera holds"
    lost = struct.unpack_from("<11H", ca.build_status_request(9, 0, KEY, video={"number": 1, "report": {"lost": 1}}), 9)
    assert lost[6] == 3
    assert ca.build_status_request(10, 0, KEY)[8] == 2, "without presets: the old two values"


def test_each_second_of_figures_carries_its_own_number():
    """Audit 2.1.37 Є: the request goes 2×/s (and on each path probed) with the same second; «Авто» on the camera
    counted requests, so one bad second could count twice. Each second now carries a number (flag bit 2, bits 8–15);
    older agents read bits 0–1 only."""
    numbered = {"number": 1, "report": {"lossPct": 0, "jitterMs": 2, "latencyMs": 40, "second": 0x1A5}}
    flags = struct.unpack_from("<11H", ca.build_status_request(1, 0, KEY, video=numbered), 9)[6]
    assert flags & 3 == 1 and flags & 4 and flags >> 8 == 0xA5
    lost = {"number": 1, "report": {"lost": 1, "second": 3}}
    assert struct.unpack_from("<11H", ca.build_status_request(2, 0, KEY, video=lost), 9)[6] == 3 | 4 | 3 << 8
    old = {"number": 1, "report": {"lossPct": 0}}
    assert struct.unpack_from("<11H", ca.build_status_request(3, 0, KEY, video=old), 9)[6] == 1, "no number: as before"
    none = {"number": 1, "report": {}}
    assert struct.unpack_from("<11H", ca.build_status_request(4, 0, KEY, video=none), 9)[6] == 0


def test_the_presets_table_fits_one_tagged_packet():
    raw = ca.build_presets_table(3, "id=0000abcd\nlim=512 6144 10 60 150 1\n", KEY)
    assert raw[3] == 5 and raw[8] == (len(raw) - 9 - ca.MAC_LEN) // 2 and raw[-ca.MAC_LEN :] == ca.mac(KEY, raw[:-16])
    assert raw[9:-16].rstrip(b"\0").decode() == "id=0000abcd\nlim=512 6144 10 60 150 1\n"
    with pytest.raises(ValueError):
        ca.build_presets_table(4, "x" * 511, KEY)


def test_the_status_says_what_the_camera_holds():
    st = ca.parse_status(
        status_with_video(5, video_block(0xABCD, 1, 3, kbps=512, enc=448, share=12, reason=7, trend=1)), KEY
    )
    assert st["video"] == {
        "presets": True,
        "tableId": 0xABCD,
        "number": 1,
        "known": True,
        "noStation": True,
        "failed": False,
        "size": "1280x720",
        "fps": 30,
        "bitrateKbps": 512,
        "encoderKbps": 448,
        "sharePct": 12,
        "reason": 7,
        "why": 0,
        "trend": "down",
    }
    assert ca.parse_status(status_bytes(5), KEY)["video"] == {"presets": False}, "an older agent keeps none"
    raw = bytearray(status_with_video(5, video_block()))
    raw[29] &= ~32
    assert ca.parse_status(bytes(raw[:-16]) + ca.mac(KEY, bytes(raw[:-16])), KEY) is None, "a block needs its flag"


class PresetsSock(EncoderSock):
    """Status answers of an agent that keeps the presets: the table it holds, the number asked."""

    def __init__(self, presets=True):
        super().__init__()
        self.presets, self.table_id, self.tables = presets, 0, []

    def sendto(self, data, addr):
        if data[3] == 5:
            Sock.sendto(self, data, addr)
            text = data[9:-16].rstrip(b"\0").decode()
            self.tables.append(text)
            self.table_id = int(text.split("\n")[0][3:], 16)
            return
        if data[3] == 2 and self.presets:
            Sock.sendto(self, data, addr)
            seq, count = struct.unpack_from("<IB", data, 4)
            number = struct.unpack_from(f"<{count}H", data, 9)[2] if count >= 11 else 0
            self.answers.append(status_with_video(seq, video_block(self.table_id, number), key=b"k" * 16))
            return
        super().sendto(data, addr)


def test_the_table_goes_when_the_camera_holds_another_and_the_number_with_every_request(tmp_path, monkeypatch):
    sock = PresetsSock()
    agent = ours_agent(tmp_path, sock)
    agent.set_presets_table("id=000000aa\nlim=512 6144 10 60 150 1\n2=1280x720 30 512\n", 0xAA)
    assert sock.tables == ["id=000000aa\nlim=512 6144 10 60 150 1\n2=1280x720 30 512\n"]
    agent.set_video("cam", {"number": 2})
    agent.set_video_report({"lossPct": 0, "jitterMs": 3, "latencyMs": 40})
    agent._ask_status()
    agent._read_answers()
    request = [d for d, _ in sock.sent if d[3] == 2][-1]
    assert struct.unpack_from("<11H", request, 9)[2:6] == (2, 0, 3, 40)
    first = struct.unpack_from("<11H", request, 9)[6]
    agent._ask_status()
    again = struct.unpack_from("<11H", [d for d, _ in sock.sent if d[3] == 2][-1], 9)[6]
    assert first & 4 and again == first, "the same second in the next request: the same number"
    agent.set_video_report({"lossPct": 5, "jitterMs": 3, "latencyMs": 40})
    agent._ask_status()
    same = struct.unpack_from("<11H", [d for d, _ in sock.sent if d[3] == 2][-1], 9)[6]
    assert same >> 8 == first >> 8, "figures twice within a second: still that second (e2e 10d+++)"
    agent._video_report_no_at -= ca.REPORT_SECOND_S + 0.1  # a margin: now - (now - 0.9) may round to under 0.9
    agent.set_video_report({"lossPct": 0, "jitterMs": 3, "latencyMs": 40})
    agent._ask_status()
    later = struct.unpack_from("<11H", [d for d, _ in sock.sent if d[3] == 2][-1], 9)[6]
    assert later >> 8 == ((first >> 8) + 1) & 0xFF, "the next second: the next number"
    for big in (True, False):  # the camera on the pilot's full screen (owner 2026-12-24), with every request
        agent.set_camera_two_big(big)
        agent._ask_status()
        flags = struct.unpack_from("<11H", [d for d, _ in sock.sent if d[3] == 2][-1], 9)[6]
        assert flags == (later | 8 if big else later)
    agent._read_answers()
    state = agent.video_state()
    assert state["presets"] and state["number"] == 2 and state["tableOk"] and state["bitrateKbps"] == 2048
    agent._ask_status()
    agent._read_answers()
    assert len(sock.tables) == 1, "the camera holds it: not sent again"
    # Owner 2026-12-17: the station is the one source — a camera back with another table (restarted, flown from
    # another station) gets the station's again, only then.
    sock.table_id = 0x55
    agent._table_sent_at -= 5
    agent._ask_status()
    agent._read_answers()
    assert len(sock.tables) == 2 and sock.table_id == 0xAA, "another table on the camera: the station's goes again"
    agent.set_video("other", {"number": 5})
    agent._ask_status()
    request = [d for d, _ in sock.sent if d[3] == 2][-1]
    assert struct.unpack_from("<11H", request, 9)[2] == 0, "another camera's choice never goes to this one"
    agent._devices.activeId = "other"
    assert agent.video_state() is None


def test_an_agent_without_presets_is_replaced_on_the_ground(tmp_path):
    sock = PresetsSock(presets=False)
    agent = ours_agent(tmp_path, sock)
    shell = agent._shell_for("10.1.1.2")
    assert agent.video_state() == {"presets": False, "at": agent.video_state()["at"]}
    starts = len([c for c in shell.ran if "start-stop-daemon" in c])
    agent._telemetry.telemetry["armed"] = True
    agent._ensure()
    assert len([c for c in shell.ran if "start-stop-daemon" in c]) == starts, "maybe flying: left alone"
    agent._telemetry.telemetry["armed"] = False
    agent._ensure()
    assert len([c for c in shell.ran if "start-stop-daemon" in c]) == starts + 1, "on the ground: our build replaces it"


class CameraTwo:
    """Camera 2 of our Waybeam (/api/v1/pip) as the agent sees it. cap=False: firmware 2.1.51, levels only."""

    def __init__(self, preset="auto", full=3037, cap=True, amax=6144):
        self.preset, self.full, self.takes_cap, self.amax = preset, full, cap, amax
        self.level, self.cap, self.on = 3, 0, True
        self.log = []  # (time, kbps): every change

    @property
    def kbps(self):
        if self.preset != "auto":
            return int(self.preset[1:]) if self.level else 64
        if not self.level:
            return 64
        whole = self.amax >> (3 - self.level)
        return min(whole, self.cap) if self.cap else whole

    def ask(self, query):
        said = dict(item.split("=") for item in query.split("&") if item)
        if "level" in said:
            assert "cap" not in said or self.takes_cap, "an older firmware refuses the whole request"
            before = self.kbps
            self.level, self.cap = int(said["level"]), int(said.get("cap", 0))
            if self.kbps != before or not self.log:
                self.log.append((time.monotonic(), self.kbps))
        usb = {"present": True, "supported": True, "width": 720, "height": 576, "fps": 25}
        stream = {"wanted": True, "on": self.on, "kbps": self.kbps, "paused": False}
        full = self.full if self.preset == "auto" else int(self.preset[1:])
        extra = {"cap": self.cap, "full": full} if self.takes_cap else {}
        return {
            "ok": True,
            "usb": usb,
            "stream": stream,
            "preset": self.preset,
            "amin": 100,
            "amax": self.amax,
            "level": self.level,
            **extra,
        }


class FakeWaybeam:
    """Waybeam's local API as the agent uses it: /api/v1/set and /get of video0.*, /request/idr."""

    def __init__(self, sensor_fps=0, refuse_below=0, seen_file=None):
        import threading
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
        from urllib.parse import unquote

        self.values = {"video0.size": "1280x720", "video0.fps": 60, "video0.bitrate": 4096}
        # The sensor mode's most frames (0: no limit): like Waybeam, video0.fps keeps what was asked, the stream (and
        # /api/v1/fps/live) runs at most this many.
        self.sensor_fps = sensor_fps
        # Our Waybeam (image v0.2.11+) when the SigmaStar encoder refuses a rate under refuse_below: it runs at 1000
        # and writes /tmp/uhvenc-floor (here seen_file) before it answers; the config keeps the number asked for.
        self.refuse_below, self.seen_file = refuse_below, seen_file
        self.log = []
        # Our Waybeam's picture-in-picture (/api/v1/pip): None = an image without it (404), else «active» now.
        self.pip = None
        # Waybeam starting (its API not up yet, or starting itself again): every request answered 503 until then.
        self.down_until = 0.0
        # video0.size is not one of Waybeam's live keys: setting it makes Waybeam start itself again (this long down).
        self.restart_s = 0.0
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                path, _, query = self.path.partition("?")
                body, code = b'{"ok":true}', 200
                if time.monotonic() < outer.down_until:
                    outer.log.append(("down", path))
                    self.send_response(503)
                    self.end_headers()
                    return
                if path == "/api/v1/set":
                    key, _, value = unquote(query).partition("=")
                    outer.values[key] = int(value) if value.isdigit() else value
                    outer.log.append((key, outer.values[key]))
                    if key == "video0.bitrate" and int(value) < outer.refuse_below and outer.seen_file:
                        outer.seen_file.write_text("1000\n")
                    if key == "video0.size" and outer.restart_s:
                        outer.down_until = time.monotonic() + outer.restart_s
                elif path == "/api/v1/get":
                    value = outer.values.get(query)
                    body = json.dumps({"ok": True, "key": query, "value": value}).encode()
                elif path == "/request/idr":
                    outer.log.append(("idr", 1))
                elif path == "/api/v1/pip" and isinstance(outer.pip, CameraTwo):
                    body = json.dumps(outer.pip.ask(query), separators=(",", ":")).encode()
                elif path == "/api/v1/pip" and outer.pip is not None:
                    body = json.dumps({"ok": True, "usb": {"present": True}, "active": outer.pip}).encode()
                elif path == "/api/v1/fps/live":
                    fps = int(outer.values["video0.fps"])
                    fps = min(fps, outer.sensor_fps) if outer.sensor_fps else fps
                    body = json.dumps({"ok": True, "data": {"fps": fps}}).encode()
                else:
                    code = 404
                self.send_response(code)
                self.end_headers()
                self.wfile.write(body)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()


TABLE = "lim=512 6144 10 60 150 1\n" + "".join(
    f"{k}=1280x720 {30 if kbps < 4096 else 60} {kbps}\n"
    for k, kbps in zip("234567890", (512, 768, 1024, 1536, 2048, 2560, 3072, 4096, 6144))
)


def presets_agent(tmp_path, binary, waybeam, floor=None, extra=""):
    """floor: the image's Waybeam floor (/usr/share/uhyliant/venc-min-kbps, image v0.2.11+); None = an older image."""
    if floor is not None:
        (tmp_path / "venc-min-kbps").write_text(f"{floor}\n")
    return start(
        tmp_path,
        binary,
        control=False,
        extra=f"encoder=127.0.0.1:{waybeam.port}\npresets={tmp_path / 'uhpresets.conf'}\n"
        f"encfloor={tmp_path / 'venc-min-kbps'}\nencfloor_seen={tmp_path / 'uhvenc-floor'}\n"
        f"auto_good={tmp_path / 'uhauto.good'}\nusbfps={tmp_path / 'uhusbfps'}\n" + extra,
    )


def mi_files(root, venc_fps, sensor_fps):
    """SigmaStar's /proc/mi_modules as the agent reads them (real SSC30KQ 2026-12-10: a line of names, the values on
    the next line; «fps» of the sensor pad, «MaxFps» of its mode further down)."""
    (root / "mi_venc").mkdir(parents=True, exist_ok=True)
    (root / "mi_sensor").mkdir(parents=True, exist_ok=True)
    (root / "mi_venc" / "mi_venc0").write_text(
        "  ChnId  Width Height  CODEC  Profile\n      0   1280    720   H265        0\n"
        f"  ChnId  State  Fps_1s  kbps  Fps10s  kbps\n      0      1    {venc_fps:.2f}  1065    {venc_fps:.2f}  1070\n"
    )
    (root / "mi_sensor" / "mi_sensor0").write_text(
        f"  PadId  bEnable  fps  ResCnt\n      0        1    {sensor_fps}       5\n"
        "  strResDesc  MaxFps  MinFps\n  2560x1920@30fps  30  3\n"
    )


def test_the_frames_really_delivered_and_why(tmp_path, agent_binary):
    """Real SSC30KQ 2026-12-10: 5 fps for minutes after a watchdog reboot while Waybeam's fps/live and isp_fps said 30.
    The agent reads the real frames on the camera and says why they are fewer: the sensor slowed down (our Waybeam's
    watcher puts it back, image v0.2.15+; an older image cannot) or the encoder gives fewer (the agent re-binds the
    rate with a live video0.fps away and back, never a Waybeam restart)."""
    import zlib

    waybeam = FakeWaybeam()
    proc_dir, uhfps = tmp_path / "mi", tmp_path / "uhfps"
    mi_files(proc_dir, 30.0, 30)
    # No sensor driver and no ISP bin known here: the agent cannot kick the sensor itself (see the next test).
    extra = f"mi_proc={proc_dir}\nuhfps={uhfps}\nmodules={tmp_path / 'none'}\nsensors={tmp_path / 'none'}\n"
    proc, sock, addr, _ = presets_agent(tmp_path, agent_binary, waybeam, extra=extra)
    table_id = zlib.crc32(TABLE.encode())
    seq = [0]

    def ask():
        seq[0] += 1
        sock.sendto(ca.build_status_request(seq[0], 0, KEY, video={"number": 6, "report": {}}), addr)
        return ca.parse_status(sock.recv(2048), KEY)["fps"]

    def until(check, timeout=8.0):
        end = time.monotonic() + timeout
        fps = {}
        while time.monotonic() < end:
            fps = ask()
            if check(fps):
                return fps
            time.sleep(0.25)
        return fps

    try:
        seq[0] += 1
        sock.sendto(ca.build_presets_table(seq[0], f"id={table_id:08x}\n{TABLE}", KEY), addr)
        ok = until(lambda f: f.get("wantFps") == 30 and f.get("realFps") == 30.0)
        assert ok == {"realFps": 30.0, "sensorFps": 30, "wantFps": 30, "fpsReason": "", "fpsFixes": 0}, ok
        mi_files(proc_dir, 4.99, 5)  # the sensor slowed down, an image without the watcher
        stuck = until(lambda f: f.get("fpsReason"))
        assert stuck["fpsReason"] == "sensor-stuck" and stuck["realFps"] == 5.0 and stuck["sensorFps"] == 5, stuck
        assert not [v for k, v in waybeam.log if k == "video0.fps" and v != 30], "the encoder is not touched for it"
        uhfps.write_text("sensor 5 30 kicks 1\n")  # our Waybeam's watcher (image v0.2.15+) put it back once
        fixing = until(lambda f: f.get("fpsReason") == "sensor-fixing")
        assert fixing["fpsReason"] == "sensor-fixing" and fixing["fpsFixes"] == 1, fixing
        mi_files(proc_dir, 4.99, 30)  # the sensor at its rate, the encoder gives fewer: re-bound live
        encoder = until(lambda f: f.get("fpsReason") == "encoder")
        assert encoder["fpsReason"] == "encoder", encoder
        until(lambda f: f.get("fpsFixes", 0) >= 2, timeout=3.0)
        fps_writes = [v for k, v in waybeam.log if k == "video0.fps"]
        assert fps_writes[-2:] == [29, 30], fps_writes
        mi_files(proc_dir, 30.0, 30)
        back = until(lambda f: not f.get("fpsReason"))
        assert back["fpsReason"] == "" and back["realFps"] == 30.0, back
    finally:
        proc.kill()
        waybeam.close()


def test_the_agent_tells_boot_time_latency_parts_and_keeps_a_tape(tmp_path, agent_binary):
    """Audit 2026-12-15: time from power-on to the first frame (the camera's uhwbwatch notes it), the latency parts the
    camera knows (frame interval, intra-refresh wave, frame size) in the metrics lines, and the camera's numbers every
    10 s in a small ring file that uhlastlog copies to the flash."""
    proc_dir, uhfps, boot, tape = tmp_path / "mi", tmp_path / "uhfps", tmp_path / "uhboot", tmp_path / "uhtape"
    mi_files(proc_dir, 30.0, 30)
    uhfps.write_text(
        "sensor 30 30 kicks 0 venc 300 ir 2 30\n"
    )  # 720 p = 23 rows: 12 frames of 2 rows at 30 fps = 400 ms
    boot.write_text("firstframe=17\n")
    extra = f"mi_proc={proc_dir}\nuhfps={uhfps}\nboot={boot}\ntape={tape}\n"
    proc, sock, addr, _ = start(tmp_path, agent_binary, control=False, extra=extra)
    try:
        status = {}
        end = time.monotonic() + 8
        while time.monotonic() < end and not (status.get("boot") and status.get("latency")):
            sock.sendto(ca.build_status_request(1, 0, KEY), addr)
            status = ca.parse_status(sock.recv(2048), KEY) or {}
            time.sleep(0.25)
        assert status["boot"]["firstFrameS"] == 17, status
        assert status["latency"]["frameMs"] == 33.3 and status["latency"]["healMs"] == 400, status["latency"]
        end = time.monotonic() + 14  # the tape: first line at ~5 s, then every 10 s
        while time.monotonic() < end and not tape.exists():
            time.sleep(0.25)
        lines = tape.read_text().splitlines()
        assert lines and re.fullmatch(
            r"up=\d+ temp=-?\d+ load=-?\d+ cpu=-?\d+ fps=300 sens=30 kbps=-?\d+ quiet=-?\d+", lines[-1]
        ), lines
    finally:
        proc.kill()


def test_a_sensor_stuck_low_is_kicked_through_the_isp_bin(tmp_path, agent_binary):
    """Real SSC30KQ 2026-12-10: the sensor stayed at its start-up 5 fps through a preset change and «Авто» (a live
    video0.fps only re-binds VPE→VENC). The one live way into MI_SNR_SetFps in that Waybeam is an ISP bin reload: the
    agent hands it the same bin under another name (a link), then the old value back — no Waybeam restart."""
    import zlib

    waybeam = FakeWaybeam()
    proc_dir, sensors, link = tmp_path / "mi", tmp_path / "sensors", tmp_path / "kick.bin"
    sensors.mkdir()
    (sensors / "imx335.bin").write_bytes(b"bin")
    (sensors / "imx415.bin").write_bytes(b"other")
    (tmp_path / "modules").write_text("mi_sensor 98304 4 - Live 0x0\nsensor_imx335_mipi 24576 0 - Live 0x0\n")
    mi_files(proc_dir, 30.0, 30)
    extra = (
        f"mi_proc={proc_dir}\nuhfps={tmp_path / 'uhfps'}\nmodules={tmp_path / 'modules'}\nsensors={sensors}\n"
        f"snrkick={link}\n"
    )
    proc, sock, addr, _ = presets_agent(tmp_path, agent_binary, waybeam, extra=extra)
    seq = [0]

    def ask():
        seq[0] += 1
        sock.sendto(ca.build_status_request(seq[0], 0, KEY, video={"number": 6, "report": {}}), addr)
        return ca.parse_status(sock.recv(2048), KEY)["fps"]

    def until(check, timeout=8.0):
        end = time.monotonic() + timeout
        fps = {}
        while time.monotonic() < end:
            fps = ask()
            if check(fps):
                return fps
            time.sleep(0.25)
        return fps

    def bins():
        return [v for k, v in waybeam.log if k == "isp.sensorBin"]

    try:
        seq[0] += 1
        table_id = zlib.crc32(TABLE.encode())
        sock.sendto(ca.build_presets_table(seq[0], f"id={table_id:08x}\n{TABLE}", KEY), addr)
        assert until(lambda f: f.get("wantFps") == 30 and f.get("realFps") == 30.0).get("fpsReason") == ""
        assert bins() == [], "nothing done while the frames are right"
        mi_files(proc_dir, 4.99, 5)  # stuck at the start-up 5, an image without our watcher
        fixing = until(lambda f: f.get("fpsFixes", 0) >= 1)
        assert fixing["fpsReason"] == "sensor-fixing" and fixing["fpsFixes"] == 1, fixing
        assert bins() == [str(link), ""], "the same bin under another name, then the old value back"
        assert not link.exists() and not link.is_symlink(), "the link is gone once the value is back"
        assert not [v for k, v in waybeam.log if k == "video0.fps" and v != 30], "the encoder is not touched for it"
        mi_files(proc_dir, 30.0, 30)  # the kick worked
        back = until(lambda f: not f.get("fpsReason"))
        assert back["fpsReason"] == "" and back["fpsFixes"] == 1 and bins() == [str(link), ""], back
    finally:
        proc.kill()
        waybeam.close()


def test_the_camera_keeps_the_presets_and_applies_one_by_its_number(tmp_path, agent_binary):
    import zlib

    waybeam = FakeWaybeam()
    proc, sock, addr, _ = presets_agent(tmp_path, agent_binary, waybeam)
    table_id = zlib.crc32(TABLE.encode())
    text = f"id={table_id:08x}\n{TABLE}"
    seq = [0]

    def ask(number, report=None, own=None):
        seq[0] += 1
        video = {"number": number, "report": report or {}, "own": own}
        sock.sendto(ca.build_status_request(seq[0], 0, KEY, video=video), addr)
        return ca.parse_status(sock.recv(2048), KEY)["video"]

    def until(check, timeout=3.0, **kw):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            video = ask(**kw)
            if check(video):
                return video
            time.sleep(0.1)
        return video

    try:
        assert ask(0)["presets"] and ask(0)["tableId"] == 0
        seq[0] += 1
        sock.sendto(ca.build_presets_table(seq[0], text, KEY), addr)
        assert ask(0)["tableId"] == table_id
        kept = tmp_path / "uhpresets.conf"
        for _ in range(20):  # written by the agent's presets thread, within 0.1 s
            if kept.exists():
                break
            time.sleep(0.05)
        assert kept.read_text() == text, "kept on the camera"
        video = until(lambda v: v["known"] and v["bitrateKbps"] == 2048, number=6)
        assert (video["number"], video["size"], video["fps"]) == (6, "1280x720", 30), video
        assert ("video0.fps", 30) in waybeam.log and ("video0.bitrate", 2048) in waybeam.log
        assert ("video0.size", "1280x720") not in waybeam.log, "the size it already had is not set again"
        own = until(lambda v: v["bitrateKbps"] == 1536, number=11, own=(1536, 30, 1280, 720))
        assert own["number"] == 11 and waybeam.values["video0.bitrate"] == 1536
        # No request for 2.2 s (VP_LINK_OUT_MS) (owner «2 Б»): a preset chosen by hand comes down to «Авто»'s lowest, back when heard.
        ask(6)
        # «Авто»'s lowest is 512, but an image up to v0.2.10 never runs under 1000: the encoder is asked for 1000.
        assert wait_until(lambda: waybeam.values["video0.bitrate"] == 1000, 8.0), waybeam.values["video0.bitrate"]
        assert waybeam.values["video0.bitrate"] == 1000
        back = until(lambda v: v["bitrateKbps"] == 2048 and not v["noStation"], number=6)
        assert waybeam.values["video0.bitrate"] == 2048, back
    finally:
        proc.kill()
    proc, sock, addr, _ = presets_agent(tmp_path, agent_binary, waybeam)
    try:
        assert ask(0)["tableId"] == table_id, "the table survives the agent's restart (a reboot)"
    finally:
        proc.kill()
        waybeam.close()


def test_a_hot_chip_eases_the_video_and_never_stops_it(tmp_path, agent_binary):
    """Audit 2026-12-15 №9: from 87 °C (owner 2026-12-16, was 90) the bitrate −25 % and ≤30 frames, from 100 °C −50 %;
    back only 5 °C under the threshold (no flapping); the camera keeps sending all the time. The status says the level."""
    import zlib

    temp = tmp_path / "temp"
    temp.write_text("87.5\n")
    waybeam = FakeWaybeam()
    proc, sock, addr, _ = presets_agent(tmp_path, agent_binary, waybeam, floor=64, extra=f"temp_cmd=cat {temp}\n")
    table_id = zlib.crc32(TABLE.encode())
    seq = [0]

    def ask():
        seq[0] += 1
        sock.sendto(ca.build_status_request(seq[0], 0, KEY, video={"number": 9, "report": {}, "own": None}), addr)
        return ca.parse_status(sock.recv(2048), KEY)

    def until(check, timeout=8.0):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            status = ask()
            if check(status):
                return status
            time.sleep(0.2)
        return status

    try:
        seq[0] += 1
        sock.sendto(ca.build_presets_table(seq[0], f"id={table_id:08x}\n{TABLE}", KEY), addr)
        warm = until(lambda s: s["heat"].get("level") == 1 and waybeam.values["video0.bitrate"] == 3072)
        assert warm["heat"]["level"] == 1 and waybeam.values["video0.fps"] == 30, (warm["heat"], waybeam.values)
        temp.write_text("84.0\n")  # under 87 °C but not 5 °C under: no flapping, stays a lighter preset
        end = time.monotonic() + 6
        while time.monotonic() < end:
            assert ask()["heat"]["level"] == 1
            time.sleep(0.2)
        temp.write_text("101.0\n")
        hot = until(lambda s: s["heat"].get("level") == 2 and waybeam.values["video0.bitrate"] == 2048)
        assert hot["heat"] == {"level": 2, "warmC": 87.0, "hotC": 100.0, "rises": 2}, hot["heat"]
        temp.write_text("97.0\n")  # under 100 °C but not 5 °C under: stays eased
        end = time.monotonic() + 6  # asked all the time: the station is there (no «no station» drop meanwhile)
        while time.monotonic() < end:
            assert ask()["heat"]["level"] == 2
            time.sleep(0.2)
        assert waybeam.values["video0.bitrate"] == 2048
        temp.write_text("60.0\n")
        cool = until(lambda s: s["heat"].get("level") == 0 and waybeam.values["video0.bitrate"] == 4096)
        assert cool["heat"]["level"] == 0 and waybeam.values["video0.fps"] == 60, waybeam.values
        assert proc.poll() is None and ("video0.bitrate", 0) not in waybeam.log, "never stopped"
    finally:
        proc.kill()
        waybeam.close()


def test_the_picture_size_is_never_written_blind_or_twice(tmp_path, agent_binary):
    """video0.size makes Waybeam start itself again, and a restart can wedge the camera (2026-12-09, SSC30KQ: MI
    pipeline in D state, watchdog resets). The agent writes it only when it knows the size Waybeam runs with and it
    differs: never while Waybeam is still starting (it used to write it «unknown»), and once only even when the next
    writes fail while Waybeam restarts (that used to loop: 3 restarts in 45 s)."""
    import zlib

    waybeam = FakeWaybeam()
    waybeam.down_until = time.monotonic() + 3.0  # the camera just booted: Waybeam's API answers in 3 s
    proc, sock, addr, _ = presets_agent(tmp_path, agent_binary, waybeam)
    table_id = zlib.crc32(TABLE.encode())
    seq = [0]

    def ask(number, own=None):
        seq[0] += 1
        video = {"number": number, "report": {}, "own": own}
        sock.sendto(ca.build_status_request(seq[0], 0, KEY, video=video), addr)
        return ca.parse_status(sock.recv(2048), KEY)["video"]

    def for_seconds(n, **kw):
        video = None
        end = time.monotonic() + n
        while time.monotonic() < end:
            video = ask(**kw)
            time.sleep(0.25)
        return video

    def sizes():
        return [v for k, v in waybeam.log if k == "video0.size"]

    try:
        seq[0] += 1
        sock.sendto(ca.build_presets_table(seq[0], f"id={table_id:08x}\n{TABLE}", KEY), addr)
        video = for_seconds(9, number=6)  # the agent reads the encoder every 5 s until it answers
        assert any(k == "down" for k, _ in waybeam.log), "the agent did meet Waybeam still starting"
        assert sizes() == [], "the same size is never written, not even while it was unknown"
        assert waybeam.values["video0.bitrate"] == 2048 and video["known"], video
        waybeam.restart_s = 2.0  # from here a size written = Waybeam down for 2 s
        for_seconds(7, number=11, own=(1536, 30, 960, 540))
        assert sizes() == ["960x540"], "a new size once, even though the writes after it failed during the restart"
        assert waybeam.values["video0.bitrate"] == 1536, "the rest followed once Waybeam was back"
    finally:
        proc.kill()
        waybeam.close()


def test_auto_runs_on_the_camera_and_goes_lowest_without_the_station(tmp_path, agent_binary):
    import zlib

    waybeam = FakeWaybeam()
    waybeam.values.update({"video0.fps": 30, "video0.bitrate": 4096})
    proc, sock, addr, _ = presets_agent(tmp_path, agent_binary, waybeam)
    table_id = zlib.crc32(TABLE.encode())
    seq = [0]

    def ask(report):
        seq[0] += 1
        sock.sendto(ca.build_status_request(seq[0], 0, KEY, video={"number": 1, "report": report}), addr)
        return ca.parse_status(sock.recv(2048), KEY)["video"]

    def seconds(n, report):
        video = None
        for _ in range(n * 2):  # the station asks twice a second
            video = ask(report)
            time.sleep(0.5)
        return video

    try:
        seq[0] += 1
        sock.sendto(ca.build_presets_table(seq[0], f"id={table_id:08x}\n{TABLE}", KEY), addr)
        start_state = seconds(1, {"lossPct": 0, "jitterMs": 2, "latencyMs": 40})
        assert start_state["number"] == 1 and start_state["bitrateKbps"] == 4096, "starts from what the encoder holds"
        bad = seconds(3, {"lossPct": 0, "jitterMs": 2, "latencyMs": 400})
        assert bad["bitrateKbps"] == 3072 and bad["trend"] == "down" and bad["why"] == 1, bad
        assert waybeam.values["video0.bitrate"] == 3072 and waybeam.values["video0.size"] == "1280x720"
        # The station is gone (owner «1 А»): the lowest bitrate at once.
        assert wait_until(
            lambda: waybeam.values["video0.bitrate"] == 1000, 8.0
        ), "the lowest, 512, as far as an older Waybeam goes"
        heard = ask({"lossPct": 0, "jitterMs": 2, "latencyMs": 40})
        assert heard["bitrateKbps"] == 512 and heard["reason"] in (0, 7)
        up = seconds(12, {"lossPct": 0, "jitterMs": 2, "latencyMs": 40})
        assert up["bitrateKbps"] > 512 and up["trend"] in ("up", ""), "climbs back"
    finally:
        proc.kill()
        waybeam.close()


def test_auto_starts_at_the_last_good_rate_and_climbs_back_in_seconds(tmp_path, agent_binary):
    """2.1.5 on the owner's drone: «Авто» began every flight at 0.1 Mbit/s · 10 fps and took ~4 minutes to reach 3
    Mbit/s. It started from what the encoder held (the lowest, left by the drop without the station) and climbed ×1.1
    every 10 clean seconds. Now: never from a lowered leftover (the middle of its limits when no rate was proven yet),
    the last rate the link was proven good at once one is known (kept across the agent's restarts in this boot), and
    back to it ×2 each clean second after the drop. The drop to the lowest without the station stays."""
    import zlib

    table = "lim=100 6144 10 60 150 1\n" + "".join(
        f"{k}=1280x720 {30 if kbps < 4096 else 60} {kbps}\n"
        for k, kbps in zip("234567890", (100, 512, 1024, 1536, 2048, 2560, 3072, 4096, 6144))
    )
    table_id = zlib.crc32(table.encode())
    clean = {"lossPct": 0, "jitterMs": 2, "latencyMs": 40}
    good_file = tmp_path / "uhauto.good"

    def proven():
        kbps, fps = (int(x) for x in good_file.read_text().split())
        return kbps, fps

    def run_agent():
        waybeam = FakeWaybeam()
        waybeam.values.update({"video0.fps": 10, "video0.bitrate": 100})  # the lowest, left by a no-station drop
        proc, sock, addr, _ = presets_agent(tmp_path, agent_binary, waybeam, floor=64)
        seq = [0]

        def ask(report):
            seq[0] += 1
            sock.sendto(ca.build_status_request(seq[0], 0, KEY, video={"number": 1, "report": report}), addr)
            return ca.parse_status(sock.recv(2048), KEY)["video"]

        seq[0] += 1
        sock.sendto(ca.build_presets_table(seq[0], f"id={table_id:08x}\n{table}", KEY), addr)
        return waybeam, proc, ask

    waybeam, proc, ask = run_agent()
    try:
        ask(clean)
        time.sleep(0.5)
        first = ask(clean)
        assert first["bitrateKbps"] >= 3000 and first["fps"] == 30, f"never from the encoder's leftover 100: {first}"
        assert waybeam.values["video0.bitrate"] >= 3000
        video = first
        for _ in range(8):  # 4 clean seconds: the rate is proven and the climb goes on
            time.sleep(0.5)
            video = ask(clean)
        assert video["bitrateKbps"] > first["bitrateKbps"] and good_file.exists(), video
        assert proven()[0] >= first["bitrateKbps"]
        bad = video
        for _ in range(8):  # the link goes bad: down the usual way, the quick climb ends
            time.sleep(0.5)
            bad = ask({"lossPct": 0, "jitterMs": 2, "latencyMs": 400})
        assert bad["bitrateKbps"] < video["bitrateKbps"] and bad["trend"] == "down", bad
        good_kbps, _ = proven()
        # the station is gone: the lowest at once (kept)
        assert wait_until(lambda: waybeam.values["video0.bitrate"] == 100 and waybeam.values["video0.fps"] == 10, 8.0)
        started = time.monotonic()
        back = ask(clean)
        while time.monotonic() - started < 15 and back["bitrateKbps"] < good_kbps:
            time.sleep(0.5)
            back = ask(clean)
        took = time.monotonic() - started
        print(f"«Авто»: 100 → {back['bitrateKbps']} кбіт/с за {took:.1f} с (останній добрий {good_kbps})")
        assert back["bitrateKbps"] >= good_kbps and took <= 9, f"seconds, not minutes: {took:.1f} s, {back}"
    finally:
        proc.kill()
        waybeam.close()
    # The agent started again (the next «Почати політ», the encoder still at its lowest): the proven rate at once.
    good_kbps, good_fps = proven()
    waybeam, proc, ask = run_agent()
    try:
        ask(clean)
        time.sleep(0.5)
        again = ask(clean)
        assert again["bitrateKbps"] == good_kbps and again["fps"] == good_fps, (again, good_kbps, good_fps)
        assert waybeam.values["video0.bitrate"] == good_kbps
    finally:
        proc.kill()
        waybeam.close()


@pytest.mark.parametrize("stored", [None, "6144 5"])
def test_auto_never_starts_at_a_pair_outside_the_bitrate_frames_table(tmp_path, agent_binary, stored):
    """Owner's drone 2026-12-10, after a power-on: «Авто · 6 Мбіт/с · 5 к/с». Waybeam had kept video0.fps 5 from the
    old sensor-stuck-at-5 episode and 6144 kbit/s, and «Авто» started from that pair (or a stored one with its fps).
    The frames always follow the bitrate (fps_for_kbps_tab), capped by what the sensor really gives (30 here)."""
    import zlib

    table = "lim=100 6144 10 60 150 1\n" + "".join(
        f"{k}=1280x720 {30 if kbps < 4096 else 60} {kbps}\n"
        for k, kbps in zip("234567890", (100, 512, 1024, 1536, 2048, 2560, 3072, 4096, 6144))
    )
    table_id = zlib.crc32(table.encode())
    if stored:
        (tmp_path / "uhauto.good").write_text(stored + "\n")
    waybeam = FakeWaybeam(sensor_fps=30)
    waybeam.values.update({"video0.fps": 5, "video0.bitrate": 6144})
    proc, sock, addr, _ = presets_agent(tmp_path, agent_binary, waybeam, floor=64)
    seq = [0]

    def ask():
        seq[0] += 1
        report = {"lossPct": 0, "jitterMs": 2, "latencyMs": 40}
        sock.sendto(ca.build_status_request(seq[0], 0, KEY, video={"number": 1, "report": report}), addr)
        return ca.parse_status(sock.recv(2048), KEY)["video"]

    try:
        seq[0] += 1
        sock.sendto(ca.build_presets_table(seq[0], f"id={table_id:08x}\n{table}", KEY), addr)
        ask()
        video = ask()
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and (video["fps"] != 30 or int(waybeam.values["video0.fps"]) != 30):
            time.sleep(0.3)
            video = ask()
        assert video["bitrateKbps"] >= 4096 and video["fps"] == 30, f"6 Mbit/s goes with the sensor's 30: {video}"
        assert int(waybeam.values["video0.fps"]) == 30, waybeam.values
    finally:
        proc.kill()
        waybeam.close()


def test_an_image_with_a_lowered_floor_really_goes_to_512_and_says_when_the_encoder_refused(tmp_path, agent_binary):
    """Owner, 2026-12-09: «0,5 Мбіт/с» must really be 0.5 (SIM, Starlink). Image v0.2.11 lowers Waybeam's floor to
    64 and names it; the agent then asks 512 and reports 512. Should the encoder still refuse, our Waybeam runs at
    1000 and says so in /tmp/uhvenc-floor: the agent reports 1000 (the station shows «камера шле 1 Мбіт/с»)."""
    import zlib

    waybeam = FakeWaybeam()
    waybeam.values.update({"video0.fps": 30, "video0.bitrate": 2048})
    proc, sock, addr, _ = presets_agent(tmp_path, agent_binary, waybeam, floor=64)
    table_id = zlib.crc32(TABLE.encode())
    seq = [0]

    def ask(number):
        seq[0] += 1
        sock.sendto(ca.build_status_request(seq[0], 0, KEY, video={"number": number, "report": {}}), addr)
        return ca.parse_status(sock.recv(2048), KEY)["video"]

    def until(check, number, timeout=3.0):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            video = ask(number)
            if check(video):
                return video
            time.sleep(0.1)
        return video

    try:
        seq[0] += 1
        sock.sendto(ca.build_presets_table(seq[0], f"id={table_id:08x}\n{TABLE}", KEY), addr)
        low = until(lambda v: v["known"] and v["bitrateKbps"] == 512, number=2)
        assert waybeam.values["video0.bitrate"] == 512, "preset 2 «0,5 Мбіт/с» really asked"
        assert low["encoderKbps"] == 512, low
    finally:
        proc.kill()
        waybeam.close()
    (tmp_path / "uhpresets.conf").unlink()
    waybeam = FakeWaybeam(refuse_below=1000, seen_file=tmp_path / "uhvenc-floor")
    waybeam.values.update({"video0.fps": 30, "video0.bitrate": 2048})
    proc, sock, addr, _ = presets_agent(tmp_path, agent_binary, waybeam, floor=64)
    try:
        seq[0] += 1
        sock.sendto(ca.build_presets_table(seq[0], f"id={table_id:08x}\n{TABLE}", KEY), addr)
        refused = until(lambda v: v["known"] and v["bitrateKbps"] == 512 and v["encoderKbps"] == 1000, number=2)
        assert refused["encoderKbps"] == 1000, refused
        assert waybeam.log.count(("video0.bitrate", 512)) == 1, "asked once; the agent then knows the encoder's floor"
    finally:
        proc.kill()
        waybeam.close()


def test_the_camera_never_asks_for_more_frames_than_its_sensor_gives(tmp_path, agent_binary):
    """The owner's SSC30KQ (2026-12-09): «Авто» said 60 frames and Waybeam kept 60 in its file while the sensor mode
    gives 30 (Waybeam clamps it). The agent reads what is really delivered, puts the saved number back to it, reports
    30, and neither «Авто» nor a preset of 60 frames asks for more again."""
    import zlib

    waybeam = FakeWaybeam(sensor_fps=30)
    waybeam.values.update({"video0.fps": 60, "video0.bitrate": 4096})  # 60 saved earlier, the sensor gives 30
    proc, sock, addr, _ = presets_agent(tmp_path, agent_binary, waybeam)
    table_id = zlib.crc32(TABLE.encode())
    seq = [0]

    def ask(number, report):
        seq[0] += 1
        sock.sendto(ca.build_status_request(seq[0], 0, KEY, video={"number": number, "report": report}), addr)
        return ca.parse_status(sock.recv(2048), KEY)["video"]

    good = {"lossPct": 0, "jitterMs": 2, "latencyMs": 40}
    try:
        seq[0] += 1
        sock.sendto(ca.build_presets_table(seq[0], f"id={table_id:08x}\n{TABLE}", KEY), addr)
        video = None
        for _ in range(24):  # 12 s of a good link: «Авто» climbs as far as it may
            video = ask(1, good)
            time.sleep(0.5)
        assert video["known"] and video["fps"] == 30, video
        assert waybeam.values["video0.fps"] == 30, "the saved number is put back to what the sensor gives"
        assert video["bitrateKbps"] >= 4096, video
        asked = [v for k, v in waybeam.log if k == "video0.fps"]
        assert asked and max(asked) <= 30, asked
        for _ in range(6):  # preset 9: 4 Mbit/s · 60 frames in the table
            video = ask(9, good)
            time.sleep(0.5)
        assert video["number"] == 9 and video["fps"] == 30 and video["bitrateKbps"] == 4096, video
        asked = [v for k, v in waybeam.log if k == "video0.fps"]
        assert max(asked) <= 30 and waybeam.values["video0.fps"] == 30, asked
    finally:
        proc.kill()
        waybeam.close()


def test_a_young_camera_gets_the_agent_without_the_fc_port_and_the_port_later(tmp_path):
    """Real camera 2026-12-09 17:18: the agent's start on a camera 46 s after power-on (CPU 100 %) and the camera hung.
    When the port's speed has to wait, the camera starts the agent without the port (NO_FC) and says how long; the
    station puts the port in only after that, never restarting the agent meanwhile."""
    agent, shell, *_ = make(tmp_path)
    answers = iter([(0, "UHFC-WAIT young 46"), (0, "")])

    def run(command):
        shell.ran.append(command)
        return next(answers) if "start-stop-daemon" in command else _said(command)

    shell.run = run
    before = time.monotonic()
    agent._ensure()
    after = time.monotonic()
    start = next(c for c in shell.ran if "start-stop-daemon" in c)
    assert ca.NO_FC in start and start.index(ca.NO_FC) < start.index("start-stop-daemon")
    assert agent._fc_conf is None, "the agent runs without the port"
    # Bounded by the clock read around the call, not a later read: on Windows time.monotonic steps 15.6 ms, so
    # (t + 79) - t may come out as 79.00000000000006 in floats (verify 49739439750); a tiny epsilon absorbs it.
    wait = fl.SETTLE_S - 46 + 5
    assert before + wait - 1e-6 <= agent._fc_wait_until <= after + wait + 1e-6
    agent._status_at = time.monotonic()  # it answers
    count = len(shell.ran)
    agent._ensure()
    assert len(shell.ran) == count, "no restart with the port while the camera is young"
    agent._fc_wait_until = time.monotonic() - 1
    agent._ensure()
    assert sum("start-stop-daemon" in c for c in shell.ran) == 2 and agent._fc_conf is not None, "port in once settled"


def test_the_fc_port_goes_in_when_the_agents_report_says_calm_and_once_only_after_a_restart(tmp_path):
    """«Тести 2.1.3» third hang (2026-12-10 01:03:11): no blind retries. Busy: the port goes in (one login) as soon as
    the agent's own report says the camera is calm, not on a timer. «once» (a speed already changed in this boot):
    never again until the camera restarted (its uptime went back)."""
    agent, shell, *_ = make(tmp_path)
    answers = iter([(0, "UHFC-WAIT busy 900"), (0, "UHFC-WAIT once 1000"), (0, "")])

    def run(command):
        shell.ran.append(command)
        return next(answers) if "start-stop-daemon" in command else _said(command)

    def starts():
        return sum("start-stop-daemon" in c for c in shell.ran)

    shell.run = run
    agent._status = {"uptimeS": 900, "cpuBusy": 95}
    agent._status_at = time.monotonic()
    agent._ensure()
    assert starts() == 1 and agent._fc_conf is None and agent._fc_wait_why == "busy"
    agent._status, agent._status_at = {"uptimeS": 950, "cpuBusy": 90}, time.monotonic()
    agent._ensure()
    assert starts() == 1, "still busy: no login"
    agent._status, agent._status_at = {"uptimeS": 960, "cpuBusy": 15}, time.monotonic()
    agent._ensure()
    assert starts() == 2 and agent._fc_wait_why == "once", "calm: at once (no 60-s timer)"
    agent._fc_wait_until = time.monotonic() - 1  # even long after
    for uptime in (2000, 5000):
        agent._status, agent._status_at = {"uptimeS": uptime, "cpuBusy": 5}, time.monotonic()
        agent._ensure()
    assert starts() == 2, "«once»: never again in the same boot"
    assert "вдруге станція її не змінює" in agent.blockReason  # the facts; no restart told: armed not known here
    agent._status, agent._status_at = {"uptimeS": 300, "cpuBusy": 5}, time.monotonic()  # it restarted
    agent._ensure()
    assert starts() == 3 and agent._fc_conf is not None and agent._fc_wait_why == ""


def test_no_fc_strips_the_port_and_the_controls_from_the_config(tmp_path):
    sh = shutil.which("sh")
    if not sh:
        pytest.skip("no POSIX shell")
    conf = tmp_path / "uhagent.conf"
    conf.write_text("udp=5770\ncontrol=2\nport=/dev/ttyS3\nbaud=115200\nprotocol=msp\nfailsafe=stop\n")
    subprocess.run([sh, "-c", ca.NO_FC.replace(ca.CONF, conf.as_posix())], check=True, timeout=10)
    assert conf.read_text() == "udp=5770\ncontrol=0\nfailsafe=stop\n"


def test_auto_never_lowers_the_bitrate_without_lowering_the_frames(tmp_path, agent_binary):
    """Owner 2026-12-09 («А»): «Авто» down to 100 kbit/s at 720p, the frames following the station's table
    (video_presets.FPS_FOR_KBPS: <200 → 10, <400 → 15, <4096 → 30); under 512 kbit/s the encoder may use its highest QP
    the driver takes (48 on the SSC30KQ: 51 was refused, «Тести 2.1.2»)."""
    import zlib

    import video_presets as vp

    table = "lim=100 6144 10 60 150 2\n" + "".join(
        f"{k}=1280x720 {p['fps']} {p['bitrateKbps']}\n" for k, p in vp.DEFAULTS.items()
    )
    waybeam = FakeWaybeam()
    waybeam.values.update({"video0.fps": 30, "video0.bitrate": 2048})
    proc, sock, addr, _ = presets_agent(tmp_path, agent_binary, waybeam, floor=64)
    table_id = zlib.crc32(table.encode())
    seq = [0]

    def ask(report):
        seq[0] += 1
        sock.sendto(ca.build_status_request(seq[0], 0, KEY, video={"number": 1, "report": report}), addr)
        return ca.parse_status(sock.recv(2048), KEY)["video"]

    try:
        seq[0] += 1
        sock.sendto(ca.build_presets_table(seq[0], f"id={table_id:08x}\n{table}", KEY), addr)
        end = time.monotonic() + 20
        video = ask({"lossPct": 0, "jitterMs": 2, "latencyMs": 40})
        while time.monotonic() < end and not (video["bitrateKbps"] == 100 and video["fps"] == 10):
            video = ask({"lossPct": 0, "jitterMs": 2, "latencyMs": 400})  # ping over the limit: down each second
            time.sleep(0.5)
        assert (video["bitrateKbps"], video["fps"]) == (100, 10), video
        assert waybeam.values["video0.bitrate"] == 100 and waybeam.values["video0.fps"] == 10
        fps = 30
        for key, value in waybeam.log:  # the frames were always down before the bitrate went under their limit
            if key == "video0.fps":
                fps = value
            elif key == "video0.bitrate":
                assert vp.fps_fits(value, fps), (value, fps, waybeam.log)
        assert (
            waybeam.values["video0.max_qp"] == 48
        ), "under 512 kbit/s the encoder may use the highest QP its driver takes"
        first_low = next(i for i, (k, v) in enumerate(waybeam.log) if k == "video0.bitrate" and v < 512)
        assert ("video0.max_qp", 48) in waybeam.log[:first_low], "set before the bitrate goes down"
        # A preset over 512 kbit/s gives the driver its own ceiling back.
        seq[0] += 1
        sock.sendto(ca.build_status_request(seq[0], 0, KEY, video={"number": 8, "report": {}}), addr)
        sock.recv(2048)
        mid = vp.DEFAULTS["8"]["bitrateKbps"]
        for _ in range(30):
            if waybeam.values.get("video0.max_qp") == 0 and waybeam.values["video0.bitrate"] == mid:
                break
            time.sleep(0.1)
        assert waybeam.values["video0.max_qp"] == 0 and waybeam.values["video0.bitrate"] == mid
    finally:
        proc.kill()
        waybeam.close()


# --- «Почати політ» → the first full frame («Тести 2.1.3», 2026-12-10: the picture came ≈14 s late) -----------------
def test_the_agent_is_not_put_again_when_its_md5_matches(tmp_path):
    import hashlib

    agent, shell, *_ = make(tmp_path)
    same = hashlib.md5((tmp_path / "uhagent-armv7").read_bytes()).hexdigest()

    def run(command):
        shell.ran.append(command)
        return (0, same + "\n-\n-\n") if command == ca.AGENT_LOOK else _said(command)

    shell.run = run
    agent._ensure()
    assert ca.AGENT not in shell.files, "the same program is not sent again"
    assert not any(c.endswith(f"; {ca.KILL_AGENTS}; true") for c in shell.ran), "nor the running one killed for it"
    assert ca.CONF in shell.files and any("start-stop-daemon" in c for c in shell.ran)


def test_agent_step_prefers_the_images_own_agent():
    """Drone check 2.1.24: an older station's copy on the flash overlay hid the image's agent. When the image (/rom)
    carries the station's build byte for byte, the overlay copy goes and nothing is written to flash."""
    want = "a" * 32
    assert ca.agent_step(f"{want}\n{want}\n-\n", want) == "keep"
    assert ca.agent_step(f"{want}\n{want}\noverlay\n", want) == "drop", "same bytes on the overlay: removed too"
    assert ca.agent_step(f"{'b' * 32}\n{want}\noverlay\n", want) == "drop"
    assert ca.agent_step(f"{'b' * 32}\n{'c' * 32}\noverlay\n", want) == "put", "an older image: the station's build"
    assert ca.agent_step(f"{want}\n{'c' * 32}\noverlay\n", want) == "keep"
    assert ca.agent_step("-\n-\n-\n", want) == "put"
    assert ca.agent_step("", want) == "put"


def test_the_overlay_copy_is_removed_when_the_image_has_the_same_agent(tmp_path):
    import hashlib

    agent, shell, *_ = make(tmp_path)
    same = hashlib.md5((tmp_path / "uhagent-armv7").read_bytes()).hexdigest()

    def run(command):
        shell.ran.append(command)
        if command == ca.AGENT_LOOK:
            return 0, f"{'b' * 32}\n{same}\noverlay\n"
        if command == ca.DROP_OVERLAY_AGENT:
            return 0, same + "\n"
        return _said(command)

    shell.run = run
    agent._ensure()
    assert ca.DROP_OVERLAY_AGENT in shell.ran and ca.AGENT not in shell.files, "the image's own agent, nothing written"
    assert ca.CONF in shell.files and any("start-stop-daemon" in c for c in shell.ran)


def test_the_images_agent_runs_from_rom_while_the_removed_copy_is_still_seen(tmp_path):
    """The drone, 2.1.25 right after the update from 2.1.24: the image's FC scanner runs the OLD overlay copy and keeps
    it, so /usr/bin/uhagent still reads as the old program after the drop. A put onto it failed every minute (160 KB on
    flash each time) and no agent started: now the image's own copy runs from /rom and nothing is written."""
    import hashlib

    agent, shell, *_ = make(tmp_path)
    same = hashlib.md5((tmp_path / "uhagent-armv7").read_bytes()).hexdigest()

    def run(command):
        shell.ran.append(command)
        if command == ca.AGENT_LOOK:
            return 0, f"{'b' * 32}\n{same}\noverlay\n"
        if command == ca.DROP_OVERLAY_AGENT:
            return 0, "b" * 32 + "\n"  # the old program, still mapped by the scanner
        return _said(command)

    shell.run = run
    agent._ensure()
    assert ca.DROP_OVERLAY_AGENT in shell.ran and ca.AGENT not in shell.files, "nothing written to flash"
    assert any(f"-x {ca.ROM_AGENT} " in c for c in shell.ran), "started from the image's /rom"
    assert f"{ca.AGENT}.new" in ca.DROP_OVERLAY_AGENT, "a temp file left by a failed put goes too"


def test_a_full_frame_goes_over_ssh_while_the_agent_does_not_answer(tmp_path):
    import threading

    agent, shell, *_ = make(tmp_path)
    agent._devices.items = [{"id": "cam", "host": "10.1.1.2", "openipcIdentity": {"prepared": {"ours": True}}}]
    out = {}
    worker = threading.Thread(target=lambda: out.update(first=agent.encoder_call("10.1.1.2", "/request/idr")))
    worker.start()
    worker.join()
    assert out["first"] == {"state": "applied"} and shell.ran == [ca.SSH_IDR] and agent.idr_over_ssh == 1
    worker = threading.Thread(target=lambda: out.update(again=agent.encoder_call("10.1.1.2", "/request/idr")))
    worker.start()
    worker.join()
    assert out["again"]["state"] == "failed" and len(shell.ran) == 1, f"not again within {ca.SSH_IDR_GAP_S} s"
    assert (
        agent.encoder_call("10.1.1.2", "/request/idr")["state"] == "failed" and len(shell.ran) == 1
    ), "never an SSH login from the station's own thread"
    night = {}
    worker = threading.Thread(target=lambda: night.update(r=agent.encoder_call("10.1.1.2", "/night/on")))
    worker.start()
    worker.join()
    assert len(shell.ran) == 1, "only the full frame goes over SSH"


def test_the_first_full_frame_is_asked_within_2_s_of_starting_the_flight(tmp_path):
    """Run in a process of its own: it is the file's only test that runs Qt's event loop, and in the shared process
    that loop first delivered events earlier tests had left for objects already gone (an access violation on the
    Windows release runner, 2.1.10)."""
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "import pathlib, sys, test_camera_agent as t; t.flight_start_timing(pathlib.Path(sys.argv[1]))",
            str(tmp_path),
        ],
        cwd=Path(__file__).resolve().parent,
        env=dict(os.environ, PYTHONIOENCODING="utf-8"),
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def flight_start_timing(tmp_path):
    """Measured with a real camera's timings (SSH login 0.4 s, the FC port's stty 2.2 s, the agent's START 2 s): the
    active camera's agent is started at once (not at the next 5-s look) and the full frame the waiting video asks for
    goes over SSH before the agent answers. Before: ≈5 + 0.4 + 2.2 + 2 + 0.5 s ≈ 10 s and more (14 s on the drone)."""
    import hashlib
    import threading

    import key_frame as kf

    exe = tmp_path / "uhagent-armv7"
    exe.write_bytes(b"\x7fELF fake")
    md5 = hashlib.md5(exe.read_bytes()).hexdigest()
    t0 = [time.monotonic()]
    seen = {}
    lock = threading.Lock()

    def mark(what):
        with lock:
            seen.setdefault(what, time.monotonic() - t0[0])

    released = threading.Event()  # the slow fake SSH calls end the moment the test is done (no thread left behind)
    threads_before = set(threading.enumerate())

    class Camera:
        """One SSH login with the real SSC30KQ's timings."""

        def __enter__(self):
            released.wait(0.4)
            return self

        def __exit__(self, *a):
            return False

        def run(self, command):
            if "request/idr" in command:
                mark("full frame asked")
                return 0, ""
            if "start-stop-daemon" in command:
                mark("agent starting")
                released.wait(2.2 + 2.0)
                return _said(command)
            if command == ca.AGENT_LOOK:
                return 0, md5 + "\n-\n-\n"
            return _said(command)

        def put(self, path, data, mode):
            time.sleep(0.05)

    devices = FlightStartDevices()
    agent = ca.CameraAgent(
        devices,
        Obj(control_host=lambda d: "10.1.1.2" if d == "cam" else ""),
        lambda h: Camera(),
        Fc(""),
        Obj(via="", channels=[], age=None, feeding=None, setFeeding=lambda on: None, channelsAge=lambda: None),
        Obj(telemetry={"armed": False}),
        settings_path=tmp_path / "agent.json",
        binary=exe,
        socket_factory=lambda h: Sock(),
        random=lambda n: b"k" * n,
    )
    key = kf.KeyFrameRequester(agent.encoder_call, lambda: "10.1.1.2" if devices.activeId else "")
    agent.start()
    t0[0] = time.monotonic()
    devices.activeId = "cam"  # «Почати політ»
    devices.changed.emit()
    end = time.monotonic() + 6
    while time.monotonic() < end and not {"full frame asked", "agent starting"} <= set(seen):
        app.processEvents()
        key.observe(0, waiting=True)  # the video comes, no picture yet: the relay/player waits for a full frame
        time.sleep(0.05)
    try:
        print(f"«Почати політ» → повний кадр запитано за {seen.get('full frame asked', -1):.2f} с; агент: {seen}")
        assert seen.get("full frame asked", 99) <= 2.0, seen
        assert seen.get("agent starting", 99) <= 1.5, "the agent's start begins at once, not at the next 5-s look"
    finally:
        agent._ensure_timer.stop()
        devices.changed.disconnect()
        released.set()
        for thread in threading.enumerate():
            if thread not in threads_before:
                thread.join(2.0)
        app.processEvents()


# --- «Тримати останні команди» in seconds, «Керування» says why it cannot switch on («Тести 2.1.3») -----------------
def test_the_hold_time_is_typed_in_seconds_kept_and_sent(tmp_path):
    agent, shell, sock, *_ = make(tmp_path)
    assert agent.holdSeconds == ca.HOLD_DEFAULT_S == 3.0, "3 s recommended by default"
    agent._ensure()
    assert "hold_ms=3000" in shell.files[ca.CONF][0].decode()
    agent._status = {"holdLive": True}
    assert agent.setHoldSeconds("4,5") is True and agent.holdSeconds == 4.5
    data, _ = sock.sent[-1]
    values = struct.unpack_from(f"<{data[8]}H", data, 9)
    assert values[11] == 4500, "the running agent gets it at once with a status request, no restart"
    assert agent.setHoldSeconds(601) is False and agent.holdSeconds == ca.HOLD_MAX_S == 600, "kept to 600 s"
    assert agent.setHoldSeconds("abc") is False and agent.holdSeconds == ca.HOLD_MAX_S and "секунд" in agent.message
    again, *_ = make(tmp_path)
    assert again.holdSeconds == ca.HOLD_MAX_S, "kept across a restart of the station"
    again.resetHold()
    assert again.holdSeconds == 3.0
    agent._status = {}  # an older agent: takes it only at its next start
    agent.setHoldSeconds(2)
    assert "після перезапуску" in agent.message


def test_the_control_switch_says_why_it_cannot_turn_on(tmp_path):
    agent, shell, sock, telemetry, actions = make(tmp_path)
    telemetry.telemetry = {}  # the flight controller's data never came (2.1.3: the port stayed at 9600)
    assert agent.blockReason == "чекаю даних польотника: вмикаю, лише коли дрон точно на землі"
    agent._fc_wait_until, agent._fc_wait_why = time.monotonic() + 60, "busy"
    assert agent.blockReason.startswith("порт польотника ще не налаштовано: процесор камери зайнятий")
    agent._fc_wait_until, agent._fc_wait_why = 0, ""
    telemetry.telemetry = {"armed": True}
    assert agent.blockReason == "чекаю, поки дрон на землі (роззброєний)"
    telemetry.telemetry = {"armed": False}
    assert agent.blockReason == "запускаю прошивку камери…"
    agent._session, agent._device = True, "cam"  # the flown camera's agent
    assert agent.blockReason == ""
    actions.via = "joystick"
    assert "лише через наш скрипт" in agent.blockReason
    actions.via = "script"
    agent._fc_link.protocol = ""
    assert "польотник не знайдено" in agent.blockReason


class PerCameraFc(Fc):
    """fc_link's finds are kept per camera; with no camera flown «the current one» has none."""

    def __init__(self, devices, found=("cam",), protocol="CRSF"):
        super().__init__(protocol)
        self.devices, self.found = devices, set(found)

    def _link(self, device=None):
        device = device or self.devices.activeId
        return super()._link() if device in self.found else {}


def home_screen(tmp_path, ids, found=("cam",), protocol="CRSF", binary=True):
    """The agent on the home screen: no camera flown."""
    agent, shell, sock, telemetry, actions = make(tmp_path, binary=binary)
    devices = Obj(activeId="", items=[{"id": i} for i in ids])
    agent._devices = devices
    agent._fc_link = PerCameraFc(devices, found, protocol)
    telemetry.telemetry = {}
    return agent, actions


@pytest.mark.parametrize("protocol", ["MSP", "CRSF", "MAVLink"])  # MAVLink: ArduPilot
def test_after_vyity_the_flight_controller_is_looked_up_on_the_camera_last_flown(tmp_path, protocol):
    agent, _ = home_screen(tmp_path, ["cam", "other"], protocol=protocol)
    agent._home = "cam"  # flown, then «Вийти»: no camera is picked any more
    assert "польотник не знайдено" not in agent.blockReason
    assert agent.blockReason != "камеру не вибрано: відкрийте її польотний екран"


def test_the_only_camera_is_the_one_asked_about_when_none_was_flown(tmp_path):
    agent, _ = home_screen(tmp_path, ["cam"])
    assert "польотник не знайдено" not in agent.blockReason


@pytest.mark.parametrize(
    "ids, why",
    [
        (["cam", "other"], "камеру не вибрано: відкрийте її польотний екран"),
        ([], "камеру ще не додано"),
    ],
)
def test_with_no_camera_to_ask_about_the_station_does_not_blame_the_flight_controller(tmp_path, ids, why):
    agent, _ = home_screen(tmp_path, ids)
    assert agent.blockReason == why


def test_a_camera_without_a_flight_controller_still_says_so_on_the_home_screen(tmp_path):
    agent, _ = home_screen(tmp_path, ["cam"], found=())
    agent._home = "cam"
    assert agent.blockReason == "польотник не знайдено на порту камери"


def test_a_port_that_must_wait_says_why_when_control_is_asked(tmp_path):
    agent, shell, *_ = make(tmp_path)
    shell.run = lambda c: (shell.ran.append(c) or ((0, "UHFC-WAIT busy 400") if "start-stop-daemon" in c else _said(c)))
    agent.setEnabled(True)
    assert not agent.enabled
    assert (
        agent.message
        == "Керування не ввімкнулось: процесор камери зайнятий: порт польотника налаштую, щойно він звільниться."
    )
    assert agent.blockReason.startswith("порт польотника ще не налаштовано: процесор камери зайнятий")


# --- CRSF: the channels on the flight controller's receiver input (owner 2026-12-10: «на польотнику режим crsf, тож
# камера має автоматично це виявити і посилати сигнал crsf. на камері задіяно 2 порта») ---------------------------
RC_CRSF = {"port": "/dev/ttyS2", "baud": 420000, "protocol": "CRSF"}


def crsf_crc8(data: bytes) -> int:
    c = 0
    for a in data:
        c ^= a
        for _ in range(8):
            c = ((c << 1) ^ 0xD5) & 0xFF if c & 0x80 else (c << 1) & 0xFF
    return c


def crsf_channels(data: bytes) -> list[list[int]]:
    """Every RC_CHANNELS_PACKED frame in the bytes, as 16 raw 11-bit values; anything else fails the test."""
    frames, i = [], 0
    while i < len(data):
        assert data[i] == 0xC8 and data[i + 1] == 24 and data[i + 2] == 0x16, data[i : i + 26].hex()
        frame = data[i : i + 26]
        assert crsf_crc8(frame[2:25]) == frame[25], "CRC-8 DVB-S2 over type + payload"
        acc = int.from_bytes(frame[3:25], "little")
        frames.append([(acc >> (11 * k)) & 0x7FF for k in range(16)])
        i += 26
    return frames


def betaflight_us(value: int) -> float:
    """What Betaflight makes of a CRSF value (rx/crsf.c: 0.62477120195241 · value + 881)."""
    return 0.62477120195241 * value + 881


def start_crsf(tmp_path, binary, failsafe="stop", control=True, switchable=False):
    telemetry, receiver = tmp_path / "uart-msp", tmp_path / "uart-crsf"
    telemetry.write_bytes(b"")
    receiver.write_bytes(b"")
    port = free_port()
    link = {
        "port": str(telemetry),
        "baud": 115200,
        "protocol": "MSP",
        "rc": {"port": str(receiver), "baud": 420000, "protocol": "CRSF"},
    }
    conf = ca.config_text(link, KEY, failsafe, [], control=control, switchable=switchable, hold_ms=1000)
    (tmp_path / "conf").write_text(conf.replace(f"udp={ca.UDP_PORT}", f"udp={port}"))
    proc = subprocess.Popen([str(binary), str(tmp_path / "conf")])
    wait_listening(port, proc)
    time.sleep(0.2)
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.settimeout(ANSWER_S)
    return proc, sock, ("127.0.0.1", port), telemetry, receiver


def test_the_crsf_frame_matches_known_vectors(tmp_path, agent_binary):
    """All 16 channels in the middle = the CRSF spec's well-known frame; the ends and the clamping."""
    proc, sock, addr, telemetry, receiver = start_crsf(tmp_path, agent_binary)
    try:
        sock.sendto(ca.build_frame(1, [1500] * 16, KEY), addr)
        assert wait_until(lambda: len(receiver.read_bytes()) >= 26)
        first = receiver.read_bytes()[:26]
        assert first.hex() == "c81816e0031ff8c0073ef0810f7ce0031ff8c0073ef0810f7cad"
        sock.sendto(ca.build_frame(2, [1000, 2000, 1500, 1234, 988, 2012, 900, 2100], KEY), addr)
        assert wait_until(lambda: receiver.read_bytes()[-26:] != first)
    finally:
        proc.kill()
    last = receiver.read_bytes()[-26:]
    assert last.hex() == "c81816c00038f86cd48a89b362e2e0031ff8c0073ef0810f7c8c"
    values = crsf_channels(last)[0]
    assert values[:8] == [192, 1792, 992, 566, 173, 1811, 172, 1811], "the ends kept to CRSF's 172…1811"
    assert values[8:] == [992] * 8, "channels the station did not send stay in the middle"
    # The flight controller reads the same µs as over MSP (to its own rounding).
    for us, value in zip([1000, 2000, 1500, 1234], values):
        assert abs(betaflight_us(value) - us) <= 1.5, (us, value)
    assert telemetry.read_bytes() == b"", "nothing goes to the telemetry port (no MSP_SET_RAW_RC beside CRSF)"


def test_crsf_channels_go_to_the_receiver_port_then_stop_at_failsafe(tmp_path, agent_binary):
    proc, sock, addr, telemetry, receiver = start_crsf(tmp_path, agent_binary)
    try:
        st = status(sock, addr, 1)
        assert st["fc"]["rcCrsf"] and not st["rcBad"]
        assert receiver.read_bytes() == b"", "nothing on the wire before the station sends"
        channels = [1500, 1600, 1000, 1400, 1000, 1500, 1500, 1500]
        seq, rate = Numbers(2), 0
        # Counted against the time that really passed; a machine that stood still meanwhile gets another look, an agent
        # that is slow is slow in every one.
        for _ in range(8):
            before, began = len(crsf_channels(receiver.read_bytes())), time.monotonic()
            for _ in range(20):
                sock.sendto(ca.build_frame(seq(), channels, KEY), addr)
                time.sleep(0.02)
            assert status(sock, addr, seq())["state"] == "active"
            frames = crsf_channels(receiver.read_bytes())
            rate = max(rate, (len(frames) - before) / (time.monotonic() - began))
            if rate >= 35:
                break
        assert rate >= 35, f"≈50 a second, not {rate:.0f}"
        assert all(abs(betaflight_us(v) - us) <= 1.5 for v, us in zip(frames[-1], channels)), frames[-1]
        time.sleep(0.8)
        assert status(sock, addr, seq())["state"] == "failsafe"
        size = len(receiver.read_bytes())
        time.sleep(0.3)
        assert len(receiver.read_bytes()) == size, "«Без сигналу»: nothing is sent, the receiver's failsafe on the FC"
        assert telemetry.read_bytes() == b""
    finally:
        proc.kill()


def test_crsf_hold_keeps_the_last_frame_then_stops(tmp_path, agent_binary):
    proc, sock, addr, _telemetry, receiver = start_crsf(tmp_path, agent_binary, failsafe="hold")
    try:
        seq, sent, held = Numbers(2), time.monotonic(), None
        sock.sendto(ca.build_frame(1, [1600] * 4, KEY), addr)
        status(sock, addr, seq())
        got = time.monotonic()  # the agent has the sticks since some moment between these two
        while time.monotonic() < got + 10:
            asked = time.monotonic()
            state = status(sock, addr, seq())["state"]
            if state == "failsafe":
                break
            held = asked if state == "hold" else held
            time.sleep(0.03)
        ended = time.monotonic()
        # 0.5 s of its own + hold_ms: an answer asked for later than that never says «hold», one before it never «failsafe».
        assert state == "failsafe" and ended - sent >= 1.4, f"held only {ended - sent:.2f} s"
        assert held and held - got <= 1.6, "held longer than hold_ms, or never"
        assert wait_until(lambda: (crsf_channels(receiver.read_bytes()) or [[]])[-1][:4] == [1152] * 4)
        size = len(receiver.read_bytes())
        time.sleep(0.2)
        assert len(receiver.read_bytes()) == size
    finally:
        proc.kill()


def test_crsf_control_is_switched_by_the_status_request(tmp_path, agent_binary):
    proc, sock, addr, _telemetry, receiver = start_crsf(tmp_path, agent_binary, control=False, switchable=True)

    def ask(seq, on):
        sock.sendto(ca.build_status_request(seq, 0, KEY, control=on), addr)
        return ca.parse_status(sock.recv(2048), KEY)

    try:
        assert ask(1, False)["switchable"]
        sock.sendto(ca.build_frame(2, [1700] * 4, KEY), addr)
        time.sleep(0.1)
        assert receiver.read_bytes() == b"", "off: nothing to the receiver input"
        assert ask(3, True)["control"]
        for seq in range(4, 9):
            sock.sendto(ca.build_frame(seq, [1600] * 4, KEY), addr)
            time.sleep(0.02)
        assert wait_until(lambda: (crsf_channels(receiver.read_bytes()) or [[]])[-1][:4] == [1152] * 4)
    finally:
        proc.kill()


def test_a_receiver_port_at_another_speed_gets_nothing(tmp_path, agent_binary):
    """The scan set 420000 and holds it; the agent never sets a speed: a port at another one gets no garbage."""
    master, slave, path = open_pty()  # a pseudo-terminal at its default speed, not 420000
    port = free_port()
    link = {"port": str(tmp_path / "msp"), "baud": 115200, "protocol": "MSP", "rc": {**RC_CRSF, "port": path}}
    (tmp_path / "msp").write_bytes(b"")
    conf = ca.config_text(link, KEY, "stop", [], control=True)
    (tmp_path / "conf").write_text(conf.replace(f"udp={ca.UDP_PORT}", f"udp={port}"))
    proc = subprocess.Popen([str(agent_binary), str(tmp_path / "conf")])
    wait_listening(port, proc)
    time.sleep(0.2)
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.settimeout(1)
    addr = ("127.0.0.1", port)
    try:
        for seq in range(1, 6):
            sock.sendto(ca.build_frame(seq, [1600] * 4, KEY), addr)
            time.sleep(0.02)
        st = status(sock, addr, 6)
        assert st["rcBad"], "the station is told"
        assert read_all(master) == b""
    finally:
        proc.kill()
        os.close(master)
        os.close(slave)


def test_the_config_names_the_receiver_input_and_control_is_possible_with_crsf():
    link = {"port": "/dev/ttyS3", "baud": 115200, "protocol": "MSP", "rc": RC_CRSF}
    conf = ca.config_text(link, KEY, "stop", [], control=False, switchable=True)
    assert "port=/dev/ttyS3\nbaud=115200\nprotocol=msp\n" in conf
    assert "rc_port=/dev/ttyS2\nrc_baud=420000\nrc_protocol=crsf\n" in conf and "control=2" in conf
    only = ca.config_text({"port": "/dev/ttyS2", "baud": 420000, "protocol": "CRSF"}, KEY, "stop", [], switchable=True)
    assert "protocol=crsf" in only and "control=1" in only and "rc_port" not in only, "a CRSF-only FC: the same port"
    assert ca.rc_route(link) == "CRSF"
    assert ca.rc_route({"port": "/dev/ttyS3", "baud": 115200, "protocol": "MSP"}) == "MSP"
    assert ca.fc_conf({**link, "rc": {**RC_CRSF, "port": "/dev/ttyS2 key=0"}}) == {
        "port": "/dev/ttyS3",
        "baud": 115200,
        "protocol": "MSP",
    }, "one path on one line only"
    start = ca.start_command(link)
    assert "ttyS3" in start and "ttyS2" not in start, "the receiver port's speed is never set by the station"


RC_OTHER = {"port": "/dev/ttyS3", "baud": 420000, "protocol": "CRSF"}  # beside the stub's MSP on ttyS2


def test_the_control_line_says_crsf_and_the_msp_hint_only_for_msp(tmp_path):
    agent, _shell, _sock, telemetry, _actions = make(tmp_path)
    agent._fc_link.rc = RC_OTHER
    agent._fc_link.protocol = "MSP"
    agent._enabled = True
    agent._status = {"state": "active"}
    agent._status_at = time.monotonic()
    assert "керування йде · через CRSF" in agent.text
    telemetry.telemetry = {"armed": False, "rcChannels": [1000] * 4}
    agent._sent = [1500, 1600, 1800, 1400]
    for t in (0.0, 2.0, 4.5):
        agent._judge.note_sent(t, agent._sent)
        agent._judge_read(t)
    assert agent.takes is False
    assert "MSP RX" not in agent.fixHint and "CRSF" in agent.fixHint and "ttyS3" in agent.fixHint
    agent._fc_link.rc = None
    assert "MSP RX input" in agent.fixHint
    agent._status = {"state": "active", "rcBad": True}
    agent._fc_link.rc = RC_OTHER
    assert "порт ttyS3 не на швидкості 420000" in agent.text


def test_a_refusal_before_a_break_of_the_link_stays_red_until_the_controller_is_judged_again(tmp_path):
    """NEW 6: the camera restarted after «польотник не бере команди», the verdict began anew, and the red line ended
    with «знову доходять» though nobody had read that the controller takes them."""
    from link_panel import TICK_S, LinkPanel
    from test_link_panel import good

    agent, _shell, _sock, telemetry, _actions = make(tmp_path)
    agent.setEnabled(True)
    panel, now, refused = LinkPanel(), 100.0, [1000, 1000, 1000, 1000]

    def look(seconds):
        nonlocal now
        said = []
        for _ in range(round(seconds / TICK_S)):
            now += TICK_S
            agent._status = {"state": "active"}
            agent._status_at = time.monotonic()
            state = panel.update(now, good(**agent.command_watch()))
            said.append(state["controlsRed"])
        return said, state["message"].get("text", "")

    def judged(read, times):
        telemetry.telemetry = {"armed": False, "rcChannels": read}
        for t in times:
            agent._judge.note_sent(t, [1500, 1600, 1800, 1400])
            agent._status_at = time.monotonic()
            agent._judge_read(t)

    look(3)
    judged(refused, (0.0, 2.0, 4.5))
    assert agent.takes is False and all(look(3)[0])
    agent._control_on()  # a new agent after the break: its verdict is earned again
    assert agent.takes is None
    red, text = look(5)
    assert all(red) and "польотник не бере команди" in text and "знову" not in text
    judged([1500, 1600, 1800, 1400], (20.0, 21.0, 22.5))
    assert agent.takes is True
    assert not look(3)[0][-1], "read to follow: the red goes as always"
    agent._control_on()
    assert agent.takes is None and not any(look(2)[0]), "and a later break brings no old refusal back"


def test_control_switches_on_with_a_crsf_receiver_port(tmp_path):
    agent, shell, *_ = make(tmp_path)
    agent._fc_link.rc = RC_OTHER
    agent.setEnabled(True)
    conf = shell.files[ca.CONF][0].decode()
    assert agent.enabled and "rc_port=/dev/ttyS3" in conf and "rc_protocol=crsf" in conf
    agent, *_ = make(tmp_path, protocol="CRSF")  # a CRSF-only flight controller: the channels on the same port
    agent.setEnabled(True)
    assert agent.enabled


def test_a_receiver_input_learnt_after_the_controls_went_on_restarts_the_agent_with_it_on_the_ground(tmp_path):
    """2.1.9 on the owner's drone: the controls went on while the station knew only the MSP port (the camera's scan was
    never read), so they went as MSP_SET_RAW_RC and Betaflight with a CRSF receiver took none. Once fc_link reads the
    camera's scan with the CRSF receiver input, the agent is started again with it, the controls on, only on the known
    ground; meanwhile the line says where the channels really go."""
    agent, shell, _sock, telemetry, _actions = make(tmp_path)
    agent._ensure()
    agent._status, agent._status_at = {"switchable": True, "uptimeS": 900}, time.monotonic()
    agent.setEnabled(True)
    assert agent.enabled and "rc_port" not in shell.files[ca.CONF][0].decode()
    agent._fc_link.rc = RC_OTHER  # the camera's scan was read now
    agent._status = {"state": "active", "switchable": True, "uptimeS": 901}
    assert "через MSP" in agent.text, "the running agent's route, not the one it does not have yet"
    assert agent.fc_ready({"port": "/dev/ttyS2", "baud": 115200, "protocol": "MSP", "rc": RC_OTHER}) == agent.fc_ready(
        {"port": "/dev/ttyS2", "baud": 115200, "protocol": "MSP"}
    ), "the flight controller's data go on from the same port meanwhile"
    telemetry.telemetry = {"armed": True}
    shell.ran.clear()
    agent._ensure()
    assert shell.ran == [], "in the air the channels stay where they go"
    telemetry.telemetry = {"armed": None}
    agent._ensure()
    assert shell.ran == [], "arm state not known: nothing restarted"
    telemetry.telemetry = {"armed": False}
    agent._ensure()
    conf = shell.files[ca.CONF][0].decode()
    assert any("start-stop-daemon" in c for c in shell.ran)
    assert "control=1" in conf and "rc_port=/dev/ttyS3" in conf and "rc_protocol=crsf" in conf
    assert agent.enabled and agent._fc_conf["rc"] == RC_OTHER
    agent._status, agent._status_at = {"state": "active", "switchable": True}, time.monotonic()
    assert "через CRSF" in agent.text
    shell.ran.clear()
    agent._ensure()
    assert shell.ran == [], "once: the agent has it now"


def test_a_camera_that_rebooted_in_flight_gets_its_agent_back_with_the_controls_never_a_steering_one_replaced(
    tmp_path,
):
    """2.1.5: the station looked for its agent only at «Почати політ», and never while the controls were on: a camera
    that rebooted in flight stayed black (no agent: no full frame asked, no controls) until the pilot left and started
    again. The 5-s look runs in flight too; with the controls on an absent agent is started again with them, a running
    one (maybe steering, only the link was down) is never touched."""
    agent, shell, _sock, telemetry, _actions = make(tmp_path)
    agent._ensure()
    agent._status, agent._status_at = {"switchable": True, "uptimeS": 900}, time.monotonic()
    agent.setEnabled(True)
    assert agent.enabled
    telemetry.telemetry = {"armed": True}  # flying
    long_ago = time.monotonic() - ca.SILENT_S - 1
    agent._status_at = agent._started_at = long_ago  # the camera rebooted: no answer
    shell.ran.clear()
    shell.run = lambda command: (
        shell.ran.append(command),
        (0, "812\n") if command == ca.STEERING_PIDS else _said(command),
    )[1]
    files = dict(shell.files)
    agent._ensure()
    assert shell.ran == [ca.STEERING_PIDS, ca.READ_SESSION], "only looked at: whose agent it is"
    assert shell.files == files, "an agent still running there is left alone"
    assert agent.enabled
    agent._next_try = 0.0
    agent._status_at = agent._started_at = long_ago
    shell.ran.clear()
    shell.run = lambda command: (shell.ran.append(command), _said(command))[1]  # nothing runs on the rebooted camera
    agent._ensure()
    assert any("start-stop-daemon" in c for c in shell.ran) and not any(ca.KILL_AGENTS == c for c in shell.ran)
    assert "control=1" in shell.files[ca.CONF][0].decode(), "started again with the controls the pilot turned on"
    assert agent.enabled and agent._session


def test_zone_target_packet():
    """«Зона»'s target (type 6): x, y, speed and a flags word, tagged; values kept in range."""
    raw = ca.build_zone_target(7, 5120, 4300, -200, 35, KEY)
    assert raw[:4] == b"UH" + bytes([ca.VERSION, 6])
    body = raw[: -ca.MAC_LEN]
    assert raw[-ca.MAC_LEN :] == ca.mac(KEY, body)
    assert struct.unpack("<IB2H2hH", body[4:]) == (7, 5, 5120, 4300, -200, 35, 0)
    clamped = struct.unpack("<IB2H2hH", ca.build_zone_target(8, 20000, -5, 90000, -90000, KEY)[4 : -ca.MAC_LEN])
    assert clamped == (8, 5, 10000, 0, 32767, -32767, 0)
    assert struct.unpack("<IB2H2hH", ca.build_zone_target(9, 0, 0, 0, 0, KEY, off=True)[4 : -ca.MAC_LEN])[-1] == 1
    st = ca.parse_status(status_bytes(3, metrics=b"uh_zone_fast 12 0\n", metrics_ok=False), KEY)
    assert st["zoneFast"] is True and st["sent"] == {}, "the zone line is no bitrate"
    assert ca.parse_status(status_bytes(4), KEY)["zoneFast"] is False, "an older agent: the bridge's way"


def test_zone_target_goes_only_to_an_agent_that_takes_it():
    agent = ca.CameraAgent.__new__(ca.CameraAgent)
    sent = []

    class Sock:
        def sendto(self, data, addr):
            sent.append((data, addr))

    agent._session, agent._host, agent._device, agent._key, agent._sock = True, "10.0.0.2", "cam", KEY, Sock()
    agent._zone_seq = 0
    agent._runs_ours = lambda device: True
    agent._status = {"encoderBridge": True}
    assert not agent.zone_fast_at("10.0.0.2") and not agent.zone_target("10.0.0.2", 1, 2)
    agent._status["zoneFast"] = True
    assert agent.zone_target("10.0.0.2", 1, 2, 3, 4) and agent.zone_target("10.0.0.2", 5, 6)
    assert not agent.zone_target("10.0.0.9", 1, 2), "another camera's address"
    seqs = [struct.unpack_from("<I", data, 4)[0] for data, _ in sent]
    assert seqs == [1, 2] and all(addr == ("10.0.0.2", ca.UDP_PORT) for _, addr in sent)


def test_agent_forwards_the_zone_target_to_uh_zone(tmp_path, agent_binary):
    """Type 6 goes at once to uh_zone's UDP port as its query text; its own sequence: an older one is dropped and a
    newer target never makes a control/status frame «old»."""
    zone = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    zone.bind(("127.0.0.1", 0))
    zone.settimeout(ANSWER_S)
    proc, sock, addr, _ = start(tmp_path, agent_binary, extra=f"zone=127.0.0.1:{zone.getsockname()[1]}\n")
    try:
        sock.sendto(ca.build_zone_target(1000, 5120, 4300, -200, 35, KEY), addr)
        assert zone.recv(200) == b"x=5120&y=4300&vx=-200&vy=35"
        sock.sendto(ca.build_zone_target(999, 1, 1, 0, 0, KEY), addr)  # older: dropped
        sock.sendto(ca.build_zone_target(1000, 1, 1, 0, 0, KEY), addr)  # repeated: dropped
        sock.sendto(ca.build_zone_target(1001, 0, 0, 0, 0, KEY, off=True), addr)
        assert zone.recv(200) == b"off=1"
        bad = bytearray(ca.build_zone_target(1002, 7, 7, 0, 0, KEY))
        bad[-1] ^= 1
        sock.sendto(bytes(bad), addr)  # untagged: nothing
        st = status(sock, addr, 1)
        assert st is not None and st["seq"] == 1, "the controls' sequence is its own"
        time.sleep(1.3)  # the agent's own lines come with its 1-s health read
        st = status(sock, addr, 2)
        assert st["zoneFast"] is True, "the status says the agent takes type 6"
        assert st["rejected"] == 1, "only the untagged one"
        assert_silent(zone, 0.3)
    finally:
        proc.kill()
        proc.wait()


def test_camera_tracker_packets():
    """The camera's own tracker: lock / arm as type 6 with a 6th value (age), its lines back as type 0x86."""
    raw = ca.build_zone_target(3, 4000, 6000, 0, 0, KEY, flags=ca.ZONE_LOCK, age_ms=5000)
    assert struct.unpack("<IB2H2h2H", raw[4 : -ca.MAC_LEN]) == (3, 6, 4000, 6000, 0, 0, 2, ca.ZONE_AGE_MAX)
    line = b"trk s=1 x=4100 y=6000 q=87 n=12"
    body = b"UH" + bytes([ca.VERSION, 0x86]) + struct.pack("<IH", 1, len(line)) + line
    got = ca.parse_camera_target(body + ca.mac(KEY, body), KEY)
    assert got == {"state": 1, "x": 0.41, "y": 0.6, "score": 0.87, "n": 12}
    assert ca.parse_camera_target(body + ca.mac(b"other" * 7, body), KEY) is None, "untagged"
    st = ca.parse_status(status_bytes(3, metrics=b"uh_zone_fast 12 0 5\n", metrics_ok=False), KEY)
    assert st["zoneFast"] is True and st["cameraTracker"] is True
    st = ca.parse_status(status_bytes(3, metrics=b"uh_zone_fast 12 0\n", metrics_ok=False), KEY)
    assert st["zoneFast"] is True and st["cameraTracker"] is False, "an older agent: no camera tracker"


def test_agent_passes_the_camera_tracker_both_ways(tmp_path, agent_binary):
    """Lock / arm reach uh_zone as its query text; uh_zone's «trk» lines come back to the station tagged (0x86)."""
    zone = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    zone.bind(("127.0.0.1", 0))
    zone.settimeout(ANSWER_S)
    proc, sock, addr, _ = start(tmp_path, agent_binary, extra=f"zone=127.0.0.1:{zone.getsockname()[1]}\n")
    try:
        sock.sendto(ca.build_zone_target(10, 4000, 6000, 0, 0, KEY, flags=ca.ZONE_LOCK, age_ms=160), addr)
        query, agent_addr = zone.recvfrom(200)
        assert query == b"lock=1&x=4000&y=6000&age=160"
        sock.sendto(ca.build_zone_target(11, 0, 0, 0, 0, KEY, flags=ca.ZONE_ARM), addr)
        assert zone.recv(200) == b"arm=1"
        zone.sendto(b"trk s=1 x=4100 y=6000 q=87 n=1", agent_addr)
        got = None
        for _ in range(5):
            data = sock.recv(400)
            got = ca.parse_camera_target(data, KEY)
            if got:
                break
        assert got is not None and got["state"] == 1 and got["x"] == 0.41
    finally:
        proc.kill()
        proc.wait()


# --- No switch (owner 2026-12-10: «прибери тумблер повністю скрізь, пульт підключений завжди») -------------------
class _CredApi:
    """Credential Manager's calls, in memory."""

    def __init__(self, data):
        self.data = data

    def put(self, target, secret):
        self.data[target.removeprefix("FPV-Uhyliant/")] = bytes(secret)

    def get(self, target):
        return self.data.get(target.removeprefix("FPV-Uhyliant/"))

    def delete(self, target):
        self.data.pop(target.removeprefix("FPV-Uhyliant/"), None)


class Vault:
    """The REAL WindowsCredentialSecretStore (its own rules for what a key may be called) over an in-memory store:
    2.1.15's «camera-agent/session» was refused there, and an older fake here took any name, so no test saw it."""

    def __init__(self):
        from windows_secret_store import WindowsCredentialSecretStore

        self.data = {}
        self._store = WindowsCredentialSecretStore(api=_CredApi(self.data), platform="win32")

    def put(self, key, value):
        self._store.put(key, value)

    def get(self, key):
        return self._store.get(key)

    def delete(self, key):
        self._store.delete(key)


def test_controls_come_on_by_themselves_only_on_the_known_ground(tmp_path):
    """Rule 1: the first switch-on of an agent session only with the drone KNOWN disarmed; unknown = wait."""
    agent, shell, sock, telemetry, actions = make(tmp_path, armed=None, auto=True)
    agent._ensure()
    assert agent._session and not agent.enabled
    agent._status = {"switchable": True}
    agent._ask_status()
    assert not agent.enabled and agent.blockReason.startswith("чекаю даних польотника")
    telemetry.telemetry = {"armed": True}
    agent._ask_status()
    assert (
        not agent.enabled and agent.blockReason == "чекаю, поки дрон на землі (роззброєний)"
    ), "never first on in flight"
    telemetry.telemetry = {"armed": False}
    shell.ran.clear()
    agent._ask_status()
    assert agent.enabled and shell.ran == [], "on by itself through the status request's bit"
    assert agent.message == "", "no «без пропелерів» line (owner)"
    telemetry.telemetry = {"armed": True}
    agent._ask_status()
    assert agent.enabled, "armed afterwards: it stays on"


def test_controls_stay_off_while_the_flight_controller_has_its_own_receiver(tmp_path):
    """Rule 4: the flight controller hears its own radio receiver: that one steers, the station does not switch on."""
    agent, shell, sock, telemetry, actions = make(tmp_path, auto=True)
    agent._ensure()
    agent._status = {"switchable": True}
    telemetry.telemetry = {"armed": False, "rssi": 87}
    agent._ask_status()
    assert not agent.enabled and "свій приймач на зв’язку (RSSI 87)" in agent.blockReason
    telemetry.telemetry = {"armed": False, "linkQuality": 100}
    agent._ask_status()
    assert not agent.enabled and "LQ 100" in agent.blockReason
    telemetry.telemetry = {"armed": False, "rssi": 200, "rssiSource": "RADIO_STATUS"}  # a telemetry radio, not RC
    agent._ask_status()
    assert agent.enabled


def test_not_used_is_grey_never_amber(tmp_path):
    """Owner 2026-12-11: no radio on this PC is no problem (the drone flies from its own receiver), so «Керування
    пультом» is grey («off»), not amber; the FC's own receiver in charge too. Waiting for the ground stays amber."""
    agent, shell, sock, telemetry, actions = make(tmp_path, via="", auto=True)
    agent._ensure()
    agent._status = {"switchable": True}
    assert agent.state == {"text": "пульт не підключено", "level": "off"}
    actions.via = "joystick"
    assert agent.state["level"] == "warn", "a radio as a joystick cannot steer: worth the pilot's look"
    actions.via = "script"
    telemetry.telemetry = {"armed": False, "rssi": 87}
    assert agent.state["level"] == "off" and "свій приймач" in agent.state["text"]
    telemetry.telemetry = {"armed": True}
    assert agent.state["level"] == "warn"


def test_closing_in_flight_keeps_the_key_and_a_restart_takes_the_controls_back(tmp_path):
    """The station closes (or crashes) in flight: nothing on the camera, the key stays; at its next start it takes the
    controls back at once, armed — going on, not a new switch-on."""
    vault, clock = Vault(), [1000.0]
    agent, shell, sock, telemetry, actions = make(tmp_path, auto=True, vault=vault, wall=lambda: clock[0])
    agent._ensure()
    agent._status = {"switchable": True}
    agent._ask_status()
    assert agent.enabled and ca.VAULT_KEY in vault.data
    for _ in range(5):
        agent._send()
    last_seq = agent._seq
    telemetry.telemetry = {"armed": True}
    shell.ran.clear()
    agent.close()
    assert shell.ran == [] and ca.VAULT_KEY in vault.data, "agent left in its failsafe, key kept"
    clock[0] += 30  # the station starts again 30 s later, still in the air
    again, shell2, sock2, telemetry2, actions2 = make(
        tmp_path, armed=True, auto=True, vault=vault, wall=lambda: clock[0]
    )
    again._ensure()
    assert again.enabled and again._key == b"k" * 16, "the stored key, at once, while armed"
    assert not any("start-stop-daemon" in c or "kill" in c for c in shell2.ran), "the running agent is never touched"
    assert again._seq > last_seq, "numbers above the old session's: the agent takes them"
    request = [d for d, _ in sock2.sent if d[3] == 2][-1]
    assert struct.unpack_from("<H", request, 11)[0] & 2, "the controls' bit on"
    again._send()
    assert sock2.sent[-1][0][3] == 1, "channels go"


def _reopened_on_the_home_screen(tmp_path, armed):
    """Closed in flight with the controls on, opened again: the real station starts on the home screen (no camera)."""
    vault, clock = Vault(), [1000.0]
    agent, shell, sock, telemetry, actions = make(tmp_path, auto=True, vault=vault, wall=lambda: clock[0])
    agent._ensure()
    agent._status = {"switchable": True}
    agent._ask_status()
    telemetry.telemetry = {"armed": True}
    agent.close()
    clock[0] += 20
    again, shell2, sock2, telemetry2, actions2 = make(
        tmp_path, armed=armed, auto=True, vault=vault, wall=lambda: clock[0]
    )
    again._devices = Obj(activeId="")
    telemetry2.telemetry = {}  # nothing known yet about the arm state
    peeks = []
    again._fc_link.peek = peeks.append
    again.start()
    again._ensure_timer.stop()
    again._state_timer.stop()
    again._ensure()
    return again, sock2, telemetry2, actions2, peeks


def test_reopened_on_the_home_screen_the_failsafe_goes_on_until_the_flight_screen(tmp_path):
    """Owner 2026-12-11: «головне, щоб failsafe продовжився, поки я не зайду в польотний екран» — the agent is taken
    back with the controls' bit on but no frame; the drone known armed → resumeFlight; the frames only once that camera's
    flight screen is shown."""
    again, sock2, telemetry2, actions2, peeks = _reopened_on_the_home_screen(tmp_path, armed=True)
    assert again.enabled and again.holding() and peeks == ["cam"], "taken back, frames held, arm state read"
    request = [d for d, _ in sock2.sent if d[3] == 2][-1]
    assert struct.unpack_from("<H", request, 11)[0] & 2, "the controls' bit stays on: the agent keeps its failsafe"
    again._send()
    assert not [d for d, _ in sock2.sent if d[3] == 1] and actions2.feeding is not True, "no control frame at home"
    assert not again._send_timer.isActive()
    told = []
    again.resumeFlight.connect(told.append)
    again._resume_look()
    assert told == [], "arm state unknown: stays on the home screen"
    again._status = {"switchable": True, "fc": {}}
    telemetry2.telemetry = {"armed": True}
    again._resume_look()
    again._resume_look()
    assert told == ["cam"], "armed: that camera's flight screen, once"
    again._send()
    assert not [d for d, _ in sock2.sent if d[3] == 1], "still no frame until the flight screen is shown"
    again._devices.activeId = "cam"
    again._active_changed()
    assert not again.holding() and actions2.feeding is True and peeks[-1] == "" and again._send_timer.isActive()
    again._send_timer.stop()
    again._send()
    assert [d for d, _ in sock2.sent if d[3] == 1], "the frames go once the flight screen is shown"


def test_reopened_with_the_drone_on_the_ground_stays_home_and_switches_the_controls_off(tmp_path):
    again, sock2, telemetry2, actions2, peeks = _reopened_on_the_home_screen(tmp_path, armed=False)
    told = []
    again.resumeFlight.connect(told.append)
    again._status = {"switchable": True, "fc": {}}
    telemetry2.telemetry = {"armed": False}
    again._resume_look()
    assert told == [] and not again.holding() and not again.enabled, "known disarmed: as «Вийти» on the ground"
    assert peeks[-1] == "" and not again._send_timer.isActive(), "no frames start"


def test_a_resume_nobody_answers_leaves_the_agent_alone(tmp_path):
    vault, clock = Vault(), [1000.0]
    agent, shell, sock, telemetry, actions = make(tmp_path, auto=True, vault=vault, wall=lambda: clock[0])
    agent._ensure()
    agent._status = {"switchable": True}
    agent._ask_status()
    telemetry.telemetry = {"armed": True}
    agent.close()
    again, shell2, sock2, telemetry2, actions2 = make(
        tmp_path, armed=True, auto=True, vault=vault, wall=lambda: clock[0]
    )
    again._ensure()
    assert again.enabled
    again._adopting_until = time.monotonic() - 1  # ADOPT_S passed without an answer
    for _ in range(ca.ADOPT_LATE_ASKS + 1):  # … and a few more asks
        again._ask_status()
    assert not again.enabled and not again._session
    plain = shell2.run
    shell2.run = lambda c: (shell2.ran.append(c) or (0, "123")) if c == ca.STEERING_PIDS else plain(c)
    again._ensure()
    assert not any("kill" in c for c in shell2.ran), "maybe still steering: never killed"


def _parked_on_the_ground(tmp_path):
    vault, clock = Vault(), [1000.0]
    agent, shell, sock, telemetry, actions = make(tmp_path, auto=True, vault=vault, wall=lambda: clock[0])
    agent._ensure()
    agent._status = {"switchable": True}
    agent._ask_status()
    assert agent.enabled
    shell.ran.clear()
    sock.sent.clear()
    agent.close()
    return vault, clock, shell, sock


def test_closing_on_the_ground_parks_the_agent_with_the_controls_off(tmp_path):
    """Owner 2026-12-16 («Автоперевірка 2.1.31», picture ~4 s after the station's start): the agent stays (status only),
    its controls' bit goes off, the camera's session says «no controls» (any station may replace it), the key is kept."""
    vault, clock, shell, sock = _parked_on_the_ground(tmp_path)
    assert _ran(shell) == [ca.PARK], shell.ran
    request = [d for d, _ in sock.sent if d[3] == 2][-1]
    assert not struct.unpack_from("<H", request, 11)[0] & 2, "the controls' bit off"
    record = json.loads(bytes(vault.get(ca.VAULT_KEY)).decode())
    assert record["parked"] is True and record["control"] == "0" and record["device"] == "cam"
    assert not json.loads((tmp_path / "agent.json").read_text())["steering"], "nothing steers"


def test_a_parked_agent_is_taken_back_at_once_without_the_controls(tmp_path):
    """The next start: the stored key at once (no SSH, no new agent), status only, nothing held, the controls as at any
    flight start (they come on by themselves on the known ground)."""
    vault, clock, shell, sock = _parked_on_the_ground(tmp_path)
    clock[0] += 60
    again, shell2, sock2, telemetry2, actions2 = make(tmp_path, auto=True, vault=vault, wall=lambda: clock[0])
    again._held_off = True  # the controls' own rule left aside here: only what the adoption does
    again._ensure()
    assert again._session and again._key == b"k" * 16 and not again.enabled and not again.holding()
    assert shell2.ran == [], "no SSH at all: no session read, no new agent"
    request = [d for d, _ in sock2.sent if d[3] == 2][-1]
    assert not struct.unpack_from("<H", request, 11)[0] & 2
    assert again._seq > 60 * 1000 // 2, "numbers above the old session's"


def test_a_parked_agent_gone_meanwhile_gives_the_usual_start_quickly(tmp_path):
    vault, clock, shell, sock = _parked_on_the_ground(tmp_path)
    again, shell2, sock2, telemetry2, actions2 = make(tmp_path, auto=True, vault=vault, wall=lambda: clock[0])
    again._held_off = True
    again._ensure()
    assert again._adopting_until - time.monotonic() <= ca.PARK_ADOPT_S + 0.01
    again._adopting_until = time.monotonic() - 1  # PARK_ADOPT_S passed without an answer
    again._ask_status()  # one late ask is enough for a parked one
    assert not again._session and ca.VAULT_KEY not in vault.data and not again._steering
    again._ensure()
    assert ca.READ_SESSION in shell2.ran, "the usual start: the camera's session read first"


def test_closing_on_the_ground_stops_an_agent_whose_controls_cannot_go_off_live(tmp_path):
    vault = Vault()
    agent, shell, sock, telemetry, actions = make(tmp_path, auto=True, vault=vault)
    agent._ensure()
    agent._status = {"switchable": True}
    agent._ask_status()
    assert agent.enabled
    agent._status = {}  # an agent started without the switch
    shell.ran.clear()
    agent.close()
    assert _ran(shell) == [ca.STOP] and ca.VAULT_KEY not in vault.data


# --- the camera finds the station by itself (owner 2026-12-11, «завжди відновлюватись», item 2) ---------------------
def test_the_agent_calls_the_station_on_every_path_when_it_hears_nothing(tmp_path, agent_binary):
    """Silent 2 s: the agent calls the station (signed hello) on every path a signed request came from, every second;
    an unsigned request never becomes a path."""
    proc, sock, addr, _ = start(tmp_path, agent_binary, control=False)
    sock.hellos = True
    other = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    stranger = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    other.settimeout(ANSWER_S)
    try:
        assert status(sock, addr, 1) is not None
        other.sendto(ca.build_frame(2, [], KEY, kind=2), addr)
        assert ca.parse_status(other.recv(2048), KEY) is not None
        stranger.sendto(ca.build_frame(3, [], bytes(16), kind=2), addr)  # not our key: no answer, no path
        hello = ca.parse_hello(sock.recv(2048), KEY)
        assert hello is not None and hello["quietMs"] >= 1900 and hello["uptimeS"] >= 0
        assert ca.parse_hello(other.recv(2048), KEY) is not None, "the other path too"
        assert ca.parse_hello(sock.recv(2048), KEY)["seq"] > hello["seq"], "again a second later"
        assert_silent(stranger, 0.2)
        st = status(sock, addr, 10)
        assert st["roam"]["level"] >= 1 and st["roam"]["hellos"] >= 2  # the line is refreshed once a second
    finally:
        proc.kill()
        other.close()
        stranger.close()


def test_the_video_follows_the_station_only_on_a_signed_request_that_asks_for_it(tmp_path, agent_binary):
    """Value 12 of a signed status request: Waybeam's destination moves to the address it came from (and a full frame
    is asked), once per new address; a request without it, with another key or replayed moves nothing."""
    import http.server
    import threading

    seen = []

    class Encoder(http.server.BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802 - the http.server name
            if self.path not in ("/metrics", "/api/v1/pip", "/api/v1/get?outgoing.server"):  # the agent's own polls
                seen.append(self.path)
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'{"ok":true}')

        def log_message(self, *a):
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), Encoder)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    extra = f"encoder=127.0.0.1:{server.server_address[1]}\nmetrics=127.0.0.1:{server.server_address[1]}\n"
    proc, sock, addr, _ = start(tmp_path, agent_binary, control=False, extra=extra)
    moved = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    moved.bind(("127.0.0.2", 0))  # the station from another address (its new LAN address, its tunnel address)
    moved.settimeout(1)

    def ask(s, seq, follow, key=KEY):
        s.sendto(ca.build_status_request(seq, 0, key, hold_ms=1000, follow_port=follow), addr)
        try:
            return ca.parse_status(s.recv(2048), KEY)
        except socket.timeout:
            return None

    def wait_for(n):
        deadline = time.monotonic() + 3
        while len(seen) < n and time.monotonic() < deadline:
            time.sleep(0.02)
        time.sleep(0.2)
        return list(seen)

    try:
        assert ask(sock, 1, 0) is not None
        assert wait_for(1) == [], "no port asked: the video stays"
        ask(sock, 2, 5600)
        assert wait_for(2) == [
            "/api/v1/set?outgoing.server=udp%3A%2F%2F127.0.0.1%3A5600&outgoing.enabled=true",
            "/request/idr",
        ]
        ask(sock, 3, 5600)
        assert wait_for(3) == seen[:2], "the same address again: nothing"
        assert ask(moved, 3, 5600) is None or True  # replayed number: refused, nothing moved
        assert wait_for(3) == seen[:2]
        assert ask(moved, 9, 5600, key=bytes(16)) is None, "another key: refused"
        assert wait_for(3) == seen[:2]
        ask(moved, 10, 5600)
        assert wait_for(4)[2] == "/api/v1/set?outgoing.server=udp%3A%2F%2F127.0.0.2%3A5600&outgoing.enabled=true"
        seq, deadline = 11, time.monotonic() + 3  # the line is refreshed once a second
        while True:
            st = ask(moved, seq, 0)
            if st["roam"]["follows"] == 2 or time.monotonic() > deadline:
                break
            seq += 1
            time.sleep(0.2)
        assert st["roam"]["follows"] == 2 and st["roam"]["refused"] == 0
    finally:
        proc.kill()
        moved.close()
        server.shutdown()


def test_the_agent_puts_the_pilots_video_back_when_another_station_moved_it(tmp_path, agent_binary):
    """Owner 2026-12-31: nobody breaks the video of the station that flies. An older station still writes its own address
    into Waybeam over SSH at its start: read once a second, put back while the pilot asks for the video."""
    import http.server
    import json
    import threading
    import urllib.parse

    now = {"server": "", "sets": 0}

    class Waybeam(http.server.BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802 - the http.server name
            path, _, query = self.path.partition("?")
            body = {"ok": True}
            if path == "/api/v1/set" and "outgoing.server" in query:
                now["server"] = dict(urllib.parse.parse_qsl(query))["outgoing.server"]
                now["sets"] += 1
            elif path == "/api/v1/get":
                body = {"ok": True, "data": {"field": query, "value": now["server"]}}
            self.send_response(200)
            self.end_headers()
            self.wfile.write(json.dumps(body, separators=(",", ":")).encode())

        def log_message(self, *a):
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), Waybeam)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    extra = f"encoder=127.0.0.1:{server.server_address[1]}\nmetrics=127.0.0.1:{server.server_address[1]}\n"
    proc, sock, addr, _ = start(tmp_path, agent_binary, control=False, extra=extra)
    mine, other = "udp://127.0.0.1:5600", "udp://192.0.2.9:5600"
    seq = iter(range(1, 10000))

    def ask(seconds, port=5600, pause=False, until=lambda: False):
        end = time.monotonic() + seconds
        while time.monotonic() < end and not until():
            sock.sendto(
                ca.build_status_request(next(seq), 0, KEY, hold_ms=1000, follow_port=port, pause_video=pause), addr
            )
            time.sleep(0.2)
        return until()

    try:
        assert ask(4, until=lambda: now["server"] == mine)
        now["server"] = other
        assert ask(5, until=lambda: now["server"] == mine), "back at the pilot's within a couple of seconds"
        sets = now["sets"]
        ask(2.5)
        assert now["sets"] == sets, "in place: nothing is written"
        for kw in ({"port": 0}, {"pause": True}):  # it pushes by itself, or its home screen: nobody flies
            ask(0.6, **kw)
            now["server"] = other
            ask(2.5, **kw)
            assert now["server"] == other, kw
            now["server"] = mine
    finally:
        proc.kill()
        server.shutdown()


class PathSock:
    """The station's socket with two paths to the camera: who answers is up to the test."""

    def __init__(self, answering, rtt_ms=None):
        self.sent, self.answers = [], []
        self.answering = set(answering)
        self.rtt_ms = dict(rtt_ms or {})

    def sendto(self, data, addr):
        self.sent.append((data, addr))
        if data[3] == 2 and addr[0] in self.answering:
            seq = struct.unpack_from("<I", data, 4)[0]
            self.answers.append((status_bytes(seq, 0, 0, 0, key=b"k" * 16), addr[0]))

    def recvfrom(self, n):
        if not self.answers:
            raise BlockingIOError
        data, host = self.answers.pop(0)
        if host in self.rtt_ms:
            time.sleep(self.rtt_ms[host] / 1000)
        return data, (host, ca.UDP_PORT)

    def close(self):
        pass


def path_agent(tmp_path, sock, selected="local"):
    agent, shell, _, telemetry, actions = make(tmp_path)
    noted, chosen = [], {"host": "10.1.1.2"}

    def follow(device, host):
        tunnel = host.startswith("10.47.")
        return 5600 if (selected == "cloud") == tunnel else 0

    agent._connections = Obj(
        control_host=lambda d: chosen["host"],
        agent_paths=lambda d: ["10.1.1.2", "10.47.0.5"],
        agent_path_allowed=lambda d, h: h.startswith(("10.", "192.168.")),
        note_agent_path=lambda d, h: (noted.append(h), chosen.update(host=h)),
        video_follow_port=follow,
        oursFor=lambda d: True,
    )
    agent._socket_factory = lambda h: sock
    agent._ensure()
    return agent, noted


def test_the_station_moves_to_the_path_that_answers_when_the_one_in_use_goes_silent(tmp_path):
    sock = PathSock(answering={"10.1.1.2", "10.47.0.5"})
    agent, noted = path_agent(tmp_path, sock)
    assert agent._host == "10.1.1.2"
    agent._ask_status()
    agent._read_answers()
    sent_to = [a[0] for d, a in sock.sent if d[3] == 2]
    assert sent_to == ["10.47.0.5", "10.1.1.2"], "the other path is asked first (its delay), then the one in use"
    sock.answering = {"10.47.0.5"}  # the LAN is gone (cable, new DHCP address)
    agent._status_at -= ca.PATH_SWITCH_S + 0.1
    agent._started_at -= ca.PATH_SWITCH_S + 0.1
    agent._paths["10.47.0.5"]["at"] = time.monotonic()
    agent._ask_status()
    assert agent._host == "10.47.0.5" and noted[-1] == "10.47.0.5", "moved to the path that answers"
    agent._read_answers()
    assert time.monotonic() - agent._status_at < 0.5, "the status comes on the new path"
    # The pilot chose the LAN: the camera's video is never asked to follow over WireGuard (the type stays his).
    last = [d for d, a in sock.sent if d[3] == 2 and a[0] == "10.47.0.5"][-1]
    assert last[8] < 13 or struct.unpack_from("<H", last, 9 + 24)[0] == 0


def test_a_hello_moves_the_station_at_once_and_only_with_our_key(tmp_path):
    sock = PathSock(answering=set())
    agent, noted = path_agent(tmp_path, sock)
    agent._status_at = agent._started_at = time.monotonic() - 2
    sock.answers.append((ca.build_hello(1, 30, 2500, 0, False, bytes(16)), "10.9.9.9"))
    agent._read_answers()
    assert agent._host == "10.1.1.2", "another key: not believed"
    sock.answers.append((ca.build_hello(2, 30, 2500, 0, False, b"k" * 16), "192.168.7.20"))
    agent._read_answers()
    assert agent._host == "192.168.7.20" and noted[-1] == "192.168.7.20", "the camera's new address, found by itself"
    agent._status_at = time.monotonic() - 2
    sock.answers.append((ca.build_hello(2, 30, 2500, 0, False, b"k" * 16), "192.168.66.6"))
    agent._read_answers()
    assert agent._host == "192.168.7.20", "a call played back from elsewhere (same number) moves nothing"


def test_the_quicker_path_wins_and_the_video_follows_on_the_pilots_type_only(tmp_path):
    sock = PathSock(answering={"10.1.1.2", "10.47.0.5"}, rtt_ms={"10.1.1.2": 60})
    agent, noted = path_agent(tmp_path, sock, selected="cloud")
    for _ in range(ca.PATH_SAMPLES):
        agent._probe_at = 0.0
        agent._ask_status()
        agent._read_answers()
    agent._moved_at = 0.0
    agent._ask_status()
    assert agent._host == "10.47.0.5", agent.pathsFor("cam")
    agent._read_answers()
    agent._ask_status()
    last = [d for d, a in sock.sent if d[3] == 2 and a[0] == "10.47.0.5"][-1]
    assert struct.unpack_from("<H", last, 9 + 24)[0] == 5600, "WireGuard is the pilot's type: the video follows"
    agent._ask_status()
    assert agent._host == "10.47.0.5", "no flapping back"


def test_the_status_request_carries_the_video_port_last():
    request = ca.build_status_request(5, 0, KEY, hold_ms=2000, follow_port=5600)
    count = request[8]
    assert count == 13 and struct.unpack_from("<13H", request, 9)[11:] == (2000, 5600)
    assert ca.build_status_request(5, 0, KEY, hold_ms=2000)[8] == 12, "no port: an old agent's request, unchanged"


# --- The station opened again within the camera guard's 180 s, its old agent still running (owner's drone 2026-12-11) ---
def test_the_session_key_is_one_credential_manager_takes():
    """2.1.15 kept the key as «camera-agent/session»: Credential Manager refused the name, nothing was ever kept."""
    vault = Vault()
    vault.put(ca.VAULT_KEY, b"{}")
    assert vault.get(ca.VAULT_KEY) == b"{}"


def _steering_left(tmp_path):
    """The previous station process had the controls on and closed in flight: steering noted, nothing on the camera."""
    (tmp_path / "agent.json").write_text(json.dumps({"failsafe": "hold", "holdS": 3.0, "steering": True}))


SECRET = b"r" * 32  # this station's own secret (Credential Manager), the session's key wrapped with it


def _vault(secret=SECRET):
    vault = Vault()
    vault.put(ca.RESUME_SECRET, secret)
    return vault


def _session_file(key=b"s" * 16, started=500, now=573, control=2, secret=SECRET, name="ПК пілота"):
    conf = ca.config_text(
        {
            "port": "/dev/ttyS3",
            "baud": 115200,
            "protocol": "MSP",
            "rc": {"port": "/dev/ttyS2", "baud": 420000, "protocol": "CRSF"},
        },
        key,
        "hold",
        [],
        control=False,
        switchable=control == 2,
    )
    return ca.session_text(conf, key, secret, name) + f"started={started}\nnow={now}\n"


def test_the_session_file_holds_the_key_only_for_its_own_station():
    assert f"rm -f {ca.CONF}" in ca.START and ca.SESSION.startswith("/tmp/"), "never left in /etc (flash)"
    assert ca.SESSION in ca.STOP and ca.SESSION not in ca.FORGET, "gone with the agent; kept while it may still steer"
    text = _session_file()
    assert (b"s" * 16).hex() not in text and "key=" not in text.replace("wkey=", ""), "no plain key on the camera"
    record = ca.session_record(text, wall=10_000.0, secret=SECRET)
    assert record["mine"] and record["key"] == (b"s" * 16).hex() and record["epoch"] == 10_000.0 - 73
    assert record["failsafe"] == "hold" and record["ownerName"] == "ПК пілота"
    assert record["fc"] == {
        "port": "/dev/ttyS3",
        "baud": 115200,
        "protocol": "MSP",
        "rc": {"port": "/dev/ttyS2", "baud": 420000, "protocol": "CRSF"},
    }
    other = ca.session_record(text, wall=10_000.0, secret=b"o" * 32)
    assert not other["mine"] and "key" not in other, "another station of the group cannot resume it"
    assert other["ownerName"] == "ПК пілота" and other["control"] == "2"
    assert ca.session_record("now=12\n", 1.0, SECRET) is None, "no running agent of ours: nothing"


def test_a_restart_without_a_stored_key_resumes_the_agent_with_the_key_on_the_camera(tmp_path):
    """The bug: the restarted station had no key, the old agent (controls on) ran on, no status, no FC data, for good.
    Now the key is read from the camera and the SAME agent goes on: status, data and the controls; nothing restarted."""
    _steering_left(tmp_path)
    vault = _vault()
    agent, shell, sock, telemetry, actions = make(tmp_path, armed=None, auto=True, vault=vault, wall=lambda: 10_000.0)
    plain = shell.run
    shell.run = lambda c: (shell.ran.append(c) or (0, _session_file())) if c == ca.READ_SESSION else plain(c)
    agent._ensure()
    assert shell.ran == [ca.READ_SESSION], "read only: no kill, no start, no FC port touched"
    assert agent._session and agent.enabled and agent._key == b"s" * 16, "armed unknown: going on, not a new switch-on"
    assert agent._seq >= 73_000, "numbers past anything the old session sent (≤ 1000 a second)"
    request = [d for d, _ in sock.sent if d[3] == 2][-1]
    assert struct.unpack_from("<H", request, 11)[0] & 2, "the controls' bit on"
    sock.recv = (
        lambda n, raw=[status_bytes(agent._seq, key=b"s" * 16)]: raw.pop()
        if raw
        else (_ for _ in ()).throw(BlockingIOError)
    )
    agent._read_answers()
    assert not agent._adopting_until and agent.report, "the agent answers: status (and FC data) again"
    assert json.loads(vault.get(ca.VAULT_KEY))["key"] == (b"s" * 16).hex(), "kept for the next start"


def test_another_station_of_the_group_never_stops_or_takes_a_running_agent(tmp_path):
    """Owner 2026-12-11: «а що як підключиться інший ПК з групи?» Every group station is root on the camera. Before, a
    station that never steered replaced ANY agent there (maybe flying the drone). Now it reads whose agent it is: another
    station's is left alone, its key cannot be read, and the pilot sees who steers."""
    agent, shell, sock, telemetry, actions = make(tmp_path, armed=None, auto=True, vault=_vault(b"o" * 32))
    plain = shell.run
    shell.run = lambda c: (shell.ran.append(c) or (0, _session_file())) if c == ca.READ_SESSION else plain(c)
    agent._ensure()
    assert shell.ran[0] == ca.READ_SESSION and not shell.files, "nothing killed, no agent or config written"
    assert len(shell.ran) == 2 and shell.ran[1].startswith(f"[ -d {ca.KEYS_DIR} ]"), "only a key of its own, to read"
    assert agent._session and agent.controlRole == "reader" and not agent.enabled
    assert agent.foreign_for("cam") == "станція «ПК пілота»" and agent.stuckText == ""
    assert "керує станція «ПК пілота»" in agent.state["text"], "no answer yet: the session file's name"
    # The other station's agent went silent (stopped, or the camera restarted): reading ends, the camera is read again.
    agent._started_at = agent._status_at = time.monotonic() - ca.SILENT_S - 1
    agent._ensure()
    assert not agent._session and agent.controlRole == ""
    shell.run = lambda c: (shell.ran.append(c) or (0, "now=600\n")) if c == ca.READ_SESSION else plain(c)
    agent._next_try = 0.0
    agent._ensure()
    assert not agent._session and not shell.files, "A5: the drone may fly, the pilot station's own start comes first"
    agent._reader_left = ("cam", time.monotonic() - ca.READER_YIELD_S - 1)  # the pilot station never came back
    agent._next_try = 0.0
    agent._ensure()
    assert agent._session and agent.foreign_for("cam") == "" and agent.stuckText == ""
    assert "owner_name=" in shell.files[ca.SESSION_NEXT][0].decode() and shell.files[ca.SESSION_NEXT][1] == 0o600


def test_a_status_only_agent_of_another_station_may_be_replaced(tmp_path):
    """Parked (control=0) and nobody has asked it anything for minutes: no reason to leave the camera without status."""
    agent, shell, *_ = make(tmp_path, armed=None, auto=True, vault=_vault(b"o" * 32))
    plain = shell.run
    left = _session_file(control=0) + "heard=400\n"
    shell.run = lambda c: (shell.ran.append(c) or (0, left)) if c == ca.READ_SESSION else plain(c)
    agent._ensure()
    assert agent._session and any("start-stop-daemon" in c for c in shell.ran)


def test_a_resume_survives_a_gui_stall_at_the_stations_start(tmp_path):
    vault = Vault()
    agent, shell, sock, telemetry, actions = make(tmp_path, auto=True, vault=vault)
    agent._ensure()
    agent._status = {"switchable": True}
    agent._ask_status()
    telemetry.telemetry = {"armed": True}
    agent.close()
    again, shell2, sock2, *_ = make(tmp_path, armed=True, auto=True, vault=vault)
    again._ensure()
    assert again._adopting_until
    again._adopting_until = time.monotonic() - 5  # the screen froze 5 s right after the start; the answer is waiting
    answer = [status_bytes(again._seq, key=again._key)]
    sock2.recv = lambda n: answer.pop() if answer else (_ for _ in ()).throw(BlockingIOError)
    again._ask_status()
    assert again.enabled and again._session and not again._adopting_until, "the waiting answer counts"


def test_an_agent_nobody_can_talk_to_is_never_killed_and_the_pilot_is_told(tmp_path):
    """No key anywhere (an agent started by 2.1.15): it may still steer, so it is left alone, and «Обладнання», «Пульт»
    and the presets say plainly what to do instead of «польотник не видно» for good."""
    _steering_left(tmp_path)
    agent, shell, sock, telemetry, actions = make(tmp_path, armed=None, auto=True, vault=Vault())
    plain = shell.run
    pids = ["123"]

    def run(c):
        if c == ca.READ_SESSION:
            shell.ran.append(c)
            return 0, "now=573\n"  # an older start deleted its config: no key on the camera
        if c == ca.STEERING_PIDS:
            shell.ran.append(c)
            return 0, pids[0]
        return plain(c)

    shell.run = run
    agent._ensure()  # the key on the camera: none
    agent._ensure()  # the usual rules: maybe steering, left alone
    assert not any("kill" in c or "start-stop-daemon" in c for c in shell.ran), "never killed while it may fly"
    assert agent.stuck_for("cam") and agent.stuckText == ca.ORPHAN_TEXT
    assert agent.blockReason == ca.ORPHAN_TEXT and agent.state["level"] == "bad"
    assert agent.agentText.startswith("не відповідає станції") and "перезапустіть" not in agent.agentText
    agent.close()
    assert json.loads((tmp_path / "agent.json").read_text())["steering"] is True, "the next start is just as careful"
    # The pilot restarted the camera: no agent there any more, a fresh one starts and everything comes back.
    again, shell2, *_ = make(tmp_path, armed=None, auto=True, vault=Vault())
    plain2 = shell2.run
    shell2.run = lambda c: (shell2.ran.append(c) or (0, "now=20\n")) if c == ca.READ_SESSION else plain2(c)
    again._ensure()
    again._ensure()
    assert again._session and not again.stuck_for("cam") and again.stuckText == ""
    assert json.loads((tmp_path / "agent.json").read_text())["steering"] is False


def test_presets_say_why_they_cannot_go_while_the_agent_is_stuck(tmp_path):
    from video_presets import MESSAGES, VideoPresetsRuntime

    class Stuck:
        def video_state(self):
            return None

        def stuck_for(self, device_id):
            return True

    runtime = VideoPresetsRuntime.__new__(VideoPresetsRuntime)
    said = []
    runtime._agent = Stuck()
    runtime._device_id = lambda: "cam"
    runtime._say = lambda text, ok: said.append((text, ok))
    runtime._pending = "old"
    assert runtime._chosen(2, "Мінімум") and said == [(MESSAGES["stuck"], False)] and runtime._pending is None


def test_a_flight_controller_found_after_the_status_agent_started_gets_its_port_while_the_arm_state_is_unknown(
    tmp_path,
):
    """CI chaos 2026-12-11: the camera's scan was read after the status-only agent had started; its port went into a
    fresh config only «on the known ground», and the arm state comes only through the agent with that port: no
    telemetry ever. A status-only agent this station never gave the controls steers nothing: it is restarted."""
    agent, shell, sock, telemetry, actions = make(tmp_path, protocol="")
    agent._ensure()
    assert agent._fc_conf is None and "start-stop-daemon" in " ".join(shell.ran)
    telemetry.telemetry = {}  # no flight controller data: the arm state is unknown
    agent._status = {"switchable": True, "fc": {}}
    agent._status_at = time.monotonic()
    agent._fc_link.protocol = "MAVLink"  # the scan now names the port
    shell.ran.clear()
    agent._ensure()
    assert any("start-stop-daemon" in c for c in shell.ran) and agent._fc_conf, "restarted with the port"
    # Known armed: never (the port's open may hang the camera in flight); one that steered: never while it may fly.
    agent, shell, sock, telemetry, actions = make(tmp_path, protocol="")
    agent._ensure()
    telemetry.telemetry = {"armed": True}
    agent._status = {"switchable": True, "fc": {}}
    agent._status_at = time.monotonic()
    agent._fc_link.protocol = "MAVLink"
    shell.ran.clear()
    agent._ensure()
    assert not any("start-stop-daemon" in c for c in shell.ran)
    agent, shell, sock, telemetry, actions = make(tmp_path, protocol="")
    agent._ensure()
    agent._note_steering(True)
    telemetry.telemetry = {}
    agent._status = {"switchable": True, "fc": {}}
    agent._status_at = time.monotonic()
    agent._fc_link.protocol = "MAVLink"
    shell.ran.clear()
    agent._ensure()
    assert not any("start-stop-daemon" in c for c in shell.ran)


class RealAnswerSock(AnswerSock):
    """A real UDP socket underneath: the agent's answer really arrives in it, as on the camera's LAN."""

    def __init__(self):
        super().__init__()
        self.rx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.rx.bind(("127.0.0.1", 0))
        self.rx.setblocking(False)
        self.tx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)

    def fileno(self):
        return self.rx.fileno()

    def sendto(self, data, addr):
        super().sendto(data, addr)
        while self.answers:
            self.tx.sendto(self.answers.pop(0), self.rx.getsockname())

    def recvfrom(self, n):
        data, _ = self.rx.recvfrom(n)
        return data, "10.1.1.2"

    def close(self):
        self.rx.close()
        self.tx.close()


def test_the_ping_is_the_network_s_not_the_read_timer_s(tmp_path, monkeypatch):
    """«Тести 2.1.18» on the owner's drone: the bar said 12 / 15 / 21 ms for minutes while the camera answered a ping in
    1 ms. The answers were read only on the 20-ms timer (≈16–31 ms on Windows), so its phase was added to the ping. The
    answer is read the moment it arrives.

    Not a stopwatch: a shared CI runner (Windows, 1 of 3 shards, 2.1.38's release run) took more than the old «≤ 5 ms»
    between the send and the event loop's pass, which says nothing about the code. The agent's ping clock stands still
    here, so the ping is exactly 0 whenever the answer is read, and the claim left to check is the one that matters:
    with the read timer stopped, the socket's own «data here» alone reads it (without that, nothing is ever read)."""
    agent, *_ = make(tmp_path)
    sock = RealAnswerSock()
    agent._socket_factory = lambda h: sock
    agent.setEnabled(True)
    agent._read_timer.stop()  # only the socket's own «data here» may read it
    monkeypatch.setattr(time, "perf_counter", lambda: 1000.0)  # the agent's ping clock (the loop below uses monotonic)
    agent._ask_status()
    end = time.monotonic() + 5
    while agent._rtt_ms is None and time.monotonic() < end:
        app.processEvents()
    assert agent._rtt_ms is not None, "the answer is read without the timer"
    assert agent._rtt_ms == 0, "the ping is measured at the moment the answer is read, no timer phase added"
    agent._stop_sending()


ARM5 = [{"channel": 4, "name": "ARM", "kind": "arm", "block": True, "armUs": [[1700, 2100]]}]


def test_the_controls_never_switch_on_with_the_arm_switch_up(tmp_path):
    """Audit 2.1.26 A6: switching the controls on sends the radio's ARM as it is; Betaflight usually refuses to arm
    then, other firmwares may not. The station waits: «вимкніть ARM»."""
    agent, shell, sock, telemetry, actions = make(tmp_path, auto=True)
    agent._ensure()
    agent._status = {"switchable": True}
    telemetry.telemetry = {"armed": False, "fcSwitches": ARM5}
    actions.channels = [1500, 1500, 1000, 1500, 2000]
    assert "вимкніть ARM тумблером" in agent.auto_reason()
    agent._auto()
    assert not agent.enabled
    agent._held_off = True
    agent.setEnabled(True)
    assert not agent.enabled and "Вимкніть ARM тумблером" in agent.message
    actions.channels = [1500, 1500, 1000, 1500, 1000]
    assert agent.auto_reason() == ""
    agent.setEnabled(True)
    assert agent.enabled
    telemetry.telemetry = {"armed": False}  # a poll without them: the ones it named before stand (bench 2.1.45, bug 2)
    actions.channels = [1500, 1500, 1000, 1500, 2000]
    assert "вимкніть ARM тумблером" in agent.auto_reason()
    agent._arm_map = ("", None)  # the controller's switches never known: nothing to compare, as before
    actions.channels = [1500, 1500, 1000, 1500, 2000]
    assert "ARM" not in agent.auto_reason()


def test_a_resume_after_the_wall_clock_went_back_still_gives_new_numbers(tmp_path):
    """Audit 2.1.26 A9: the station crashed in flight and Windows set its clock back (time sync) before it started
    again: numbers from the wall clock alone fall below the agent's last and every frame is refused (failsafe until
    landing). The monotonic clock (from the PC's boot) counts too: the larger elapsed time is taken."""
    vault, clock, mono = Vault(), [1000.0], [500.0]
    agent, shell, sock, telemetry, actions = make(tmp_path, auto=True, vault=vault, wall=lambda: clock[0])
    agent._mono = lambda: mono[0]
    agent._ensure()
    agent._status = {"switchable": True}
    agent._ask_status()
    assert agent.enabled and json.loads(vault.data[ca.VAULT_KEY])["mono"] == 500.0
    clock[0] += 600
    mono[0] += 600
    with agent._ctl_lock:
        agent._seq = 550_000  # ten minutes of flight
    telemetry.telemetry = {"armed": True}
    agent.close()
    clock[0] -= 3600  # the wall clock set back an hour
    mono[0] += 20
    again, shell2, sock2, telemetry2, actions2 = make(
        tmp_path, armed=True, auto=True, vault=vault, wall=lambda: clock[0]
    )
    again._mono = lambda: mono[0]
    again._ensure()
    assert again.enabled and again._seq > 550_000, "above the old session's numbers: the agent takes them"
    record = dict(json.loads(vault.data[ca.VAULT_KEY]), mono=10_000.0)  # another boot: its monotonic clock restarted
    vault.data[ca.VAULT_KEY] = json.dumps(record).encode()
    third, *_ = make(tmp_path, armed=True, auto=True, vault=vault, wall=lambda: clock[0] + 7200)
    third._mono = lambda: 50.0
    third._ensure()
    assert third.enabled and third._seq >= 4_201_000, "a later boot: the wall clock alone (5200 - 1000 s), as before"


def test_the_usb_picture_no_longer_caps_the_main_video(tmp_path, agent_binary):
    """Owner 2026-12-16 («видали з прошивки камери накладення відео юсб камери одним потоком»): the camera composes no
    USB picture any more, so the agent never holds the main video at 30 frames — even an older firmware that still says
    «active» keeps its 60."""
    waybeam = FakeWaybeam()
    note = tmp_path / "uhusbfps"
    proc, sock, addr, _ = presets_agent(tmp_path, agent_binary, waybeam, floor=64)
    try:
        waybeam.pip = True
        time.sleep(3.0)  # the agent reads /api/v1/pip every 2 s: "never capped" needs a full read to pass, not a poll
        sock.sendto(ca.build_status_request(1, 0, KEY), addr)
        status = ca.parse_status(sock.recv(2048), KEY)
        assert waybeam.values["video0.fps"] == 60 and not note.exists() and "usbPic" not in status
    finally:
        proc.kill()
        waybeam.close()


def table_of(top):
    return TABLE.replace("lim=512 6144", f"lim=100 {top}")


class TwoCameras:
    """The real agent with camera 2 on, asked twice a second as the pilot's station does."""

    CLEAN = {"lossPct": 0, "jitterMs": 2, "latencyMs": 20}

    def __init__(self, tmp_path, binary, two, top, number=1):
        self.waybeam, self.number, self.big, self.seq = FakeWaybeam(), number, False, 0
        self.waybeam.pip = self.two = two
        (tmp_path / "uhauto.good").write_text("12000 30\n")  # the link carried more than any limit here
        self.proc, self.sock, self.addr, _ = presets_agent(tmp_path, binary, self.waybeam, floor=64)
        self.table(top)

    def table(self, top):
        import zlib

        text = table_of(top)
        self.seq += 1
        packet = ca.build_presets_table(self.seq, f"id={zlib.crc32(text.encode()):08x}\n{text}", KEY)
        self.sock.sendto(packet, self.addr)

    def run(self, seconds, report=None, watch=None):
        video, end = None, time.monotonic() + seconds
        while time.monotonic() < end:
            self.seq += 1
            want = {"number": self.number, "report": report or self.CLEAN, "cameraTwoBig": self.big}
            self.sock.sendto(ca.build_status_request(self.seq, 0, KEY, video=want), self.addr)
            video = ca.parse_status(self.sock.recv(2048), KEY)["video"]
            until = time.monotonic() + 0.4
            while time.monotonic() < until:
                if watch:
                    watch(self.main, self.two.kbps)
                time.sleep(0.02)
        return video

    @property
    def main(self):
        return self.waybeam.values["video0.bitrate"]

    def close(self):
        self.proc.kill()
        self.waybeam.close()


@pytest.mark.parametrize("top, top2", [(300, 200), (300, 300), (2000, 450)])
def test_each_camera_keeps_its_own_limits(tmp_path, agent_binary, top, top2):
    """Owner 2026-12-25: «не має бути Авто 1 спільне для двох камер». A good link: each at the highest of the «Авто» it is
    on, whichever is big; the swap moves nothing then."""
    cams = TwoCameras(tmp_path, agent_binary, CameraTwo(full=top2), top)
    try:
        video = cams.run(8)
        assert (cams.main, cams.two.kbps) == (top, top2)
        assert video["bitrateKbps"] == top, "the station is told what the main video really gets"
        seen = set()
        cams.big = True
        cams.run(3, watch=lambda one, two: seen.add((one, two)))
        cams.big = False
        cams.run(3, watch=lambda one, two: seen.add((one, two)))
        assert seen == {(top, top2)}
    finally:
        cams.close()


def test_a_weak_link_the_small_one_gives_first_and_a_swap_turns_it(tmp_path, agent_binary):
    """Owner 2026-12-24, still so: the camera on the full screen first. A link short of both: camera 2 small gives, the main
    video stays; after the swap camera 2 gets the rate, the one that gives lowering first; no picture size moves."""
    room = 1100
    cams = TwoCameras(tmp_path, agent_binary, CameraTwo(full=600), 1000)
    lossy = {"lossPct": 5, "jitterMs": 2, "latencyMs": 20}
    pairs = []

    def weak(seconds, watch=None):
        for _ in range(int(seconds * 2)):
            cams.run(0.4, lossy if cams.main + cams.two.kbps > room else None, watch)

    try:
        weak(12)
        assert cams.main == 1000 and cams.two.kbps <= 300, "the main video whole"
        before = [entry for entry in cams.waybeam.log if entry[0] == "video0.size"]
        had = cams.main + cams.two.kbps
        cams.big = True
        weak(10, watch=lambda one, two: pairs.append((one, two)))
        swapped = next(i for i, (_one, two) in enumerate(pairs) if two == 600)
        assert pairs[swapped][0] <= had * 1.1 - 600, "what both had goes to the big one first"
        assert max(one + two for one, two in pairs[: swapped + 1]) <= had * 1.1, "the camera that gives lowers first"
        assert {two for _one, two in pairs[swapped:]} == {600}, "the big one keeps it while the other looks for its own"
        assert cams.main < 1000, "a weak link: the main video does not go back to its highest"
        assert [entry for entry in cams.waybeam.log if entry[0] == "video0.size"] == before
    finally:
        cams.close()


def test_the_station_silent_or_gone_lowers_both_and_both_come_back(tmp_path, agent_binary):
    cams = TwoCameras(tmp_path, agent_binary, CameraTwo(full=450), 2000)
    try:
        cams.big = True
        cams.run(8)
        assert (cams.main, cams.two.kbps) == (2000, 450)
        assert wait_until(lambda: (cams.main, cams.two.kbps) == (100, 64), 8.0), "no station: both at their least"
        cams.big = False  # the next pilot's station with camera 1 big
        cams.run(12)
        assert (cams.main, cams.two.kbps) == (2000, 450)
    finally:
        cams.close()


def test_an_older_firmware_gives_way_by_levels(tmp_path, agent_binary):
    """No «cap» in its answer: it is never sent one (it would refuse the level too); its own levels give way."""
    cams = TwoCameras(tmp_path, agent_binary, CameraTwo(cap=False, amax=1229), 4000)
    try:
        cams.run(5)
        assert cams.two.level == 3 and cams.two.kbps == 1229 and cams.main == 4000, "each its own limits"
        seen = []
        cams.run(
            8, {"lossPct": 5, "jitterMs": 2, "latencyMs": 20}, lambda one, _two: seen.append((one, cams.two.level))
        )
        first = next(i for i, pair in enumerate(seen) if pair[0] < 4000)
        assert {level for _one, level in seen[first - 5 : first]} <= {1, 2}, "camera 2 small gives first"
    finally:
        cams.close()


def test_a_step_by_hand_stays_as_chosen(tmp_path, agent_binary):
    """Main by hand: whole, camera 2 on «Авто» climbs beside it and halves at the first bad second. Camera 2 by hand:
    whole, the main video keeps its own limits; both by hand: both as chosen."""
    cams = TwoCameras(tmp_path, agent_binary, CameraTwo(), 12000, number=7)  # the table's step 7: 2560
    step = int([line for line in TABLE.splitlines() if line.startswith("7=")][0].split()[-1])
    try:
        cams.run(3)
        assert cams.main == step and 64 < cams.two.kbps < 700, "it starts low"
        early = cams.two.kbps
        cams.run(8)
        climbed = cams.two.kbps
        assert cams.main == step and climbed > early
        cams.run(1.6, {"lossPct": 5, "jitterMs": 2, "latencyMs": 20})
        assert cams.main == step and cams.two.kbps <= climbed / 2, "camera 2 gives way first"
        cams.two.preset = "k2560"
        cams.run(4)
        assert (cams.main, cams.two.kbps) == (step, 2560)
        cams.number = 1
        cams.run(4)
        assert cams.two.kbps == 2560 and cams.main == 12000
    finally:
        cams.close()


def test_a_camera_without_the_second_one_gives_the_main_video_everything(tmp_path, agent_binary):
    two = CameraTwo()
    two.on = False
    cams = TwoCameras(tmp_path, agent_binary, two, 2000)
    try:
        cams.run(4)
        assert cams.main == 2000, "camera 2 not sent now"
        assert two.cap == 300, "…its rate is told beforehand: no burst when its window opens"
        cams.waybeam.pip = None
        cams.run(3)
        assert cams.main == 2000, "no second device's module at all"
    finally:
        cams.close()


def test_frames_lowered_before_a_reboot_come_back_without_the_grabber(tmp_path, agent_binary):
    """An older agent capped the frames for a composed USB picture and noted the old value: the new agent gives the noted
    60 back once, the USB device plugged in or not."""
    waybeam = FakeWaybeam()
    waybeam.values["video0.fps"] = 30
    waybeam.pip = True
    (tmp_path / "uhusbfps").write_text("60\n")
    proc, sock, addr, _ = presets_agent(tmp_path, agent_binary, waybeam, floor=64)
    try:
        end = time.monotonic() + 8
        while time.monotonic() < end and waybeam.values["video0.fps"] != 60:
            time.sleep(0.2)
        assert waybeam.values["video0.fps"] == 60 and not (tmp_path / "uhusbfps").exists()
    finally:
        proc.kill()
        waybeam.close()


def test_the_config_gives_every_agent_the_87_degree_threshold():
    """Owner 2026-12-16: the camera eases from 87 °C; the config says it, so older agents (default 90 °C) follow."""
    text = ca.config_text(None, KEY, "stop", None)
    assert "heat=870,1000\n" in text, text


def test_the_agent_socket_is_marked_first():
    """Owner 2026-12-16: the controls and the status EF (DSCP 46), as the camera's agent marks its answers."""
    set_ = []

    class Sock:
        def setsockopt(self, level, name, value):
            set_.append((level, name, value))

    assert ca.mark_first(Sock(), socket.AF_INET)
    assert (socket.IPPROTO_IP, socket.IP_TOS, 0xB8) in set_
    set_.clear()
    assert ca.mark_first(Sock(), socket.AF_INET6) and set_[0][2] == 0xB8

    class Refused:
        def setsockopt(self, *a):
            raise OSError("not allowed")

    assert not ca.mark_first(Refused(), socket.AF_INET), "refused: nothing else changes"


# --- the camera's video paused on the home screen (owner 2026-12-16, bench 2.1.32) --------------------------------------
def test_the_status_request_asks_for_the_pause_with_bit_2():
    raw = ca.build_status_request(1, 0, KEY, pause_video=True)
    assert struct.unpack_from("<2H", raw, 9)[1] == 4
    raw = ca.build_status_request(1, 0, KEY, fc_data=True, control=True)
    assert struct.unpack_from("<2H", raw, 9)[1] == 3, "no pause unless asked"


def test_the_status_request_says_which_camera_is_big():
    """Bit 3 of the video flags (owner 2026-12-24), beside the second's number; only while camera 2 is on the full screen."""
    report = {"lossPct": 0, "jitterMs": 1, "latencyMs": 20, "second": 7}

    def flags(**more):
        raw = ca.build_status_request(1, 0, KEY, video={"number": 1, "report": report, **more})
        return struct.unpack_from("<11H", raw, 9)[6]

    assert flags(cameraTwoBig=True) == flags() | 8 and flags(cameraTwoBig=False) == flags() == 1 | 4 | 7 << 8


def test_the_agents_pause_report_is_read():
    raw = status_bytes(3, metrics=b"uh_pause 1 1 4\n")
    assert ca.parse_status(raw, KEY)["videoPause"] == {"asked": True, "paused": True, "count": 4}
    assert ca.parse_status(status_bytes(3, metrics=b"uh_heat 0 0 0 0\n"), KEY)["videoPause"] is None, "older agent"


def test_the_video_pauses_only_on_the_home_screen_with_nothing_that_needs_it(tmp_path):
    agent, *_ = make(tmp_path)
    agent._session, agent._device, agent._home = True, "cam", "cam"
    agent._devices.activeId = ""  # «Вийти»: the home screen
    agent._devices.items = [{"id": "cam"}]
    agent._telemetry.telemetry = {"armed": False}
    assert agent.pause_video(), "home screen, nothing open: paused"
    agent._devices.activeId = "cam"
    assert not agent.pause_video(), "the flight screen open: never"
    agent._devices.activeId = ""
    agent._watch = "cam"
    assert not agent.pause_video(), "camera ⚙ open (its previews need the picture)"
    agent._watch = ""
    agent._telemetry.telemetry = {"armed": True}
    assert not agent.pause_video(), "armed: never"
    agent._telemetry.telemetry = {}
    assert agent.pause_video(), "arm state not known on the home screen: the pilot is not flying from here"
    agent._enabled = True
    assert not agent.pause_video(), "the controls on: never"
    agent._enabled = False
    agent._hold_frames = True
    assert not agent.pause_video(), "reopened, maybe in flight: never"
    agent._hold_frames = False
    agent._reader = True
    assert not agent.pause_video(), "another station flies it"
    agent._reader = False
    agent._devices.items = []
    assert not agent.pause_video(), "a camera no longer known"


def test_a_paused_video_keeps_the_home_chips_green_only_while_the_agent_says_so(tmp_path):
    agent, *_ = make(tmp_path)
    agent._session, agent._device = True, "cam"
    agent._status = {"videoPause": {"asked": True, "paused": True, "count": 1}}
    agent._status_at = time.monotonic()
    assert agent.video_paused("cam") and not agent.video_paused("other")
    agent._status_at -= ca.ANSWER_MAX_AGE * 2 + 1
    assert not agent.video_paused("cam"), "an agent silent for a while proves nothing"


def test_a_resting_camera_has_no_frame_rate(tmp_path, monkeypatch):
    """Bench 2.1.44: at home the camera sends no video, its ⚙ said 5, 15 and 30 к/с in turn."""
    agent, *_ = make(tmp_path)
    agent._session, agent._device = True, "cam"
    agent._status = {"videoPause": {"asked": True, "paused": True, "count": 1}, "fps": {"realFps": 5.0}}
    agent._status_at = time.monotonic()
    monkeypatch.setattr(agent, "_report", lambda *a: {"tempC": 60, "cpuBusy": 12, "uptimeS": 600, "sent": {"0": 900}})
    setting = {"fps": 30, "bitrateKbps": 4000}
    assert agent.numbersFor("cam", setting)["fps"] == 0 and agent.numbersFor("cam", setting)["tempC"] == 60
    line = agent.healthFor("cam", True, setting)
    assert line.endswith("відео на паузі") and "к/с" not in line and "Мбіт/с" not in line, line
    agent._status = {"videoPause": {"asked": False, "paused": False, "count": 1}, "fps": {"realFps": 28.0}}
    assert agent.numbersFor("cam", setting)["fps"] == 28 and "28 к/с" in agent.healthFor("cam", True, setting)


def test_the_agent_pauses_the_video_only_while_the_station_asks(tmp_path, agent_binary):
    """Bit 2 of the pilot's status request: Waybeam's outgoing off; the bit cleared: back with a full frame at once; the
    station gone silent (dead, closed, restarted): back by itself after VP_ST_LEASE_MS (4 s)."""
    import http.server
    import threading

    seen = []

    class Encoder(http.server.BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802 - the http.server name
            if "outgoing.enabled" in self.path or self.path == "/request/idr" or "/api/v1/rest" in self.path:
                seen.append((time.monotonic(), self.path))
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'{"ok":true}')

        def log_message(self, *a):
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), Encoder)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    extra = f"encoder=127.0.0.1:{server.server_address[1]}\nmetrics=127.0.0.1:{server.server_address[1]}\n"
    proc, sock, addr, _ = start(tmp_path, agent_binary, control=False, extra=extra)
    sock.settimeout(1)
    seq = [0]

    def ask(pause, seconds):
        end = time.monotonic() + seconds
        st = None
        while time.monotonic() < end:
            seq[0] += 1
            sock.sendto(ca.build_status_request(seq[0], 0, KEY, pause_video=pause), addr)
            try:
                st = ca.parse_status(sock.recv(4096), KEY) or st
            except socket.timeout:
                pass
            time.sleep(0.1)
        return st

    paths = lambda: [p for _, p in seen]  # noqa: E731
    rest = "/api/v1/rest?on=1&fps=10"
    try:
        st = ask(True, 1.5)
        # Bench 2.1.36: paused, the sensor still ran 30 fps at 84–85 °C: the camera rests while paused.
        assert paths() == ["/api/v1/set?outgoing.enabled=false", rest], seen
        assert st["videoPause"]["asked"] and st["videoPause"]["paused"] and st["videoPause"]["count"] == 1
        ask(False, 0.5)
        assert paths()[2:] == [
            "/api/v1/rest?on=0",
            "/api/v1/set?outgoing.enabled=true",
            "/request/idr",
        ], "the sensor at the full rate first, then back at once with a full frame"
        ask(True, 5.6)
        assert paths()[-1] == rest and paths().count(rest) >= 3, "asked again with every re-told pause (its lease)"
        silent_from = time.monotonic()
        time.sleep(5.0)  # the station dies: nothing more comes
        back = [t for t, p in seen if p == "/api/v1/set?outgoing.enabled=true" and t > silent_from]
        assert back and 3.5 <= back[0] - silent_from <= 4.8, "back by itself after the lease"
    finally:
        proc.kill()
        server.shutdown()


def test_the_home_screens_agent_gets_its_cameras_flight_controller_port(tmp_path):
    """Bench 2.1.32: the agent kept on the home screen had no FC port (fc_link names it only for the flown camera), so
    «▶ Політ» started it again and the flight controller's data came at 9.8 s. The home camera's own find is used."""
    agent, *_ = make(tmp_path)
    found = {"port": "/dev/ttyS3", "baud": 115200, "protocol": "MSP"}
    agent._fc_link = Obj(_link=lambda device=None: dict(found) if device == "cam" else {})
    agent._devices.activeId = ""
    agent._devices.items = [{"id": "cam"}]
    agent._home = "cam"
    assert agent._fc_link_now() == ca.fc_conf(found)


def test_a_camera_that_is_restarting_is_tried_again_in_seconds_not_a_minute(tmp_path):
    """Bench 2.1.33: the camera restarted (⚙, an update); the start during its boot could not log in and the next try
    waited RETRY_FAILED_S, so a flight begun right after had no agent (first picture at 4–5 s). A login that failed
    is tried again in RETRY_UNREACHABLE_S; a camera that let the station in and still failed keeps the minute."""
    agent, shell, *_ = make(tmp_path)

    class Down:
        def __enter__(self):
            raise OSError("no route")

        def __exit__(self, *a):
            return False

    agent._shell_for = lambda h: Down()
    before = time.monotonic()
    agent._ensure()
    assert not agent._session
    assert before + ca.RETRY_UNREACHABLE_S - 1 <= agent._next_try <= time.monotonic() + ca.RETRY_UNREACHABLE_S
    assert ca.RETRY_UNREACHABLE_S < ca.RETRY_FAILED_S

    def broken_put(path, data, mode):
        raise OSError("disk full")

    shell.put = broken_put
    agent._shell_for = lambda h: shell
    agent._next_try = 0.0
    agent._ensure()
    assert not agent._session and agent._next_try >= time.monotonic() + ca.RETRY_FAILED_S - 1
    agent._shell_for = lambda h: Shell()
    agent._next_try = 0.0
    agent._ensure()
    assert agent._session, "the camera is back: the agent starts"


# --- the home screen never steers the drone (owner 2026-12-17: «дрон армиться, коли користувач в головному меню») -----
def _home_screen_agent(tmp_path, armed=False):
    """The flight screen left with «Вийти»: since 2.1.33 the agent stays on the home screen for that camera."""
    agent, shell, sock, telemetry, actions = make(tmp_path, armed=armed, auto=True)
    agent._devices.items = [{"id": "cam"}]
    agent._home = "cam"
    agent._devices.activeId = ""
    agent._ensure()
    agent._status = {"switchable": True}
    return agent, shell, sock, telemetry, actions


def test_the_controls_never_come_on_by_themselves_on_the_home_screen(tmp_path):
    agent, shell, sock, telemetry, actions = _home_screen_agent(tmp_path)
    assert agent._session and agent._device == "cam", "the home screen's agent runs (status only)"
    for _ in range(3):
        agent._ask_status()
    assert not agent.enabled and actions.feeding is not True
    assert agent.auto_reason() == "вмикається лише в польотному екрані"
    assert agent.state_line()["level"] == "off", "grey: nothing wrong"
    agent._send()
    assert not [d for d, _ in sock.sent if d[3] == 1], "not one control frame from the home screen"
    assert agent.pause_video(), "the video still pauses there"
    agent._devices.activeId = "cam"  # «▶ Політ»
    agent._ask_status()
    assert agent.enabled and actions.feeding is True, "the flight screen: on by itself, as before"


def test_on_the_home_screen_the_radio_asks_for_no_attention(tmp_path):
    """Bench 2.1.46, row 6: «Пульт: потрібна увага» after a fresh start and after «Вийти» with everything fine: the arm
    state is not known there. Any drone, several cameras, none yet; what is wrong with the radio itself is still said."""
    from controller_actions import status_line

    agent, _, _, telemetry, actions = _home_screen_agent(tmp_path)
    for data in ({"armed": None}, {"armed": False}, {"armed": True}, {}):
        telemetry.telemetry = data
        assert agent.state_line() == {"text": ca.HOME_OFF, "level": "off"}, data
        assert status_line("script", 16, True, {"present": True, "state": agent.state_line()})["level"] == "ok"
    for ids, found in ((["cam", "other"], ("cam",)), ([], ()), (["cam"], ())):
        fresh, _ = home_screen(tmp_path, ids, found=found)
        assert fresh.state_line()["level"] == "off", ids
    actions.via = "joystick"
    assert agent.state_line()["level"] == "warn", "the radio as a joystick cannot steer: said at home too"
    actions.via = "script"
    agent._devices.activeId = "cam"  # «▶ Політ»: what the controls wait for is said
    telemetry.telemetry = {"armed": None}
    assert agent.state_line()["level"] == "warn"


def test_vyity_on_the_ground_switches_the_controls_off_with_the_agent_kept(tmp_path):
    """«Вийти» with the controls on: the camera is still the wanted one (the home screen's agent), so before the fix
    nothing switched them off and the radio steered — and armed — the drone from the home screen."""
    agent, shell, sock, telemetry, actions = make(tmp_path, auto=True)
    agent._devices.items = [{"id": "cam"}]
    agent._ensure()
    agent._status = {"switchable": True}
    agent._active_changed()  # «Почати політ»: the camera becomes the home screen's too
    agent._ask_status()
    assert agent.enabled and agent._home == "cam"
    shell.ran.clear()
    agent._devices.activeId = ""  # «Вийти»
    agent._ask_status()
    assert not agent.enabled and agent._session and shell.ran == [] and actions.feeding is False
    data, _ = sock.sent[-1]
    assert data[3] == 2 and not struct.unpack_from("<H", data, 11)[0] & 2, "the control bit went off"
    before = len([d for d, _ in sock.sent if d[3] == 1])
    agent._send()
    assert len([d for d, _ in sock.sent if d[3] == 1]) == before
    agent._ask_status()
    assert not agent.enabled, "and it does not come back on by itself"


def _flying(tmp_path, armed=True):
    """The controls on in the flight screen of «cam», then the arm state as given."""
    agent, shell, sock, telemetry, actions = make(tmp_path, auto=True)
    agent._devices.items = [{"id": "cam"}, {"id": "other"}]
    agent._ensure()
    agent._status = {"switchable": True, "control": True}
    agent._status_at = time.monotonic()
    agent._active_changed()
    agent._ask_status()
    assert agent.enabled
    if armed is None:
        agent._note_word(True)  # it was flying when its data went
    telemetry.telemetry = {"armed": armed}
    agent._arm_look = 0.0  # the switch was seen down
    shell.ran.clear()
    return agent, shell, sock, telemetry, actions


def _kinds(sock, kind):
    return [d for d, _ in sock.sent if d[3] == kind]


def _answer(agent, seq, control):
    return status_bytes(seq, control=int(control), key=agent._key, fec=(0, 16, 0, 0, 0, 0))


def _nothing():
    raise BlockingIOError


def _bit(data):
    return bool(struct.unpack_from("<H", data, 11)[0] & 2)


@pytest.mark.parametrize("armed", [True, False, None])
@pytest.mark.parametrize("failsafe", ["stop", "hold"])
@pytest.mark.parametrize("to", ["", "other"])
def test_leaving_the_flight_screen_ends_the_controls_at_once(tmp_path, armed, failsafe, to):
    """Owner 2026-12-24: «керування тільки в польотному екрані»; after «Вийти» the commands stop at once, also with
    «Тримати»: no frame, and the control bit off in the very next request, whatever the drone does."""
    agent, shell, sock, telemetry, actions = _flying(tmp_path, armed)
    agent._running_fs = failsafe
    agent._send()
    frames = len(_kinds(sock, 1))
    assert frames
    sock.sent.clear()
    agent._devices.activeId = to
    agent._active_changed()
    assert not agent.enabled and actions.feeding is False
    assert _kinds(sock, 2) and not _bit(_kinds(sock, 2)[0]), "told at once, not at the next half second"
    for _ in range(3):
        agent._send()
        agent._ask_status()
    assert _kinds(sock, 1) == [] and not any(_bit(d) for d in _kinds(sock, 2))
    assert ca.STOP not in _ran(shell), "the agent is told first; nothing is killed before it answered"


def test_the_control_thread_sends_nothing_off_the_flight_screen(tmp_path):
    """Before the screen's thread has even noticed the change: the frame itself is refused."""
    for armed in (True, False, None):
        agent, _, sock, telemetry, _ = _flying(tmp_path, armed)
        agent._devices.activeId = ""
        before = len(_kinds(sock, 1))
        agent._send_frame()
        assert len(_kinds(sock, 1)) == before, armed


def test_the_controls_off_are_asked_until_the_agent_confirms(tmp_path):
    agent, shell, sock, telemetry, _ = _flying(tmp_path)
    agent._devices.activeId = ""
    agent._active_changed()
    asked = len(_kinds(sock, 2))
    for _ in range(4):  # every answer lost
        agent._off_again()
    assert len(_kinds(sock, 2)) == asked + 4 and agent._off_timer.isActive()
    old = _answer(agent, seq=agent._off_seq - 1, control=False)
    late = _answer(agent, seq=agent._off_seq, control=True)
    answers = [old, late]
    sock.recv = lambda n: answers.pop(0) if answers else _nothing()
    agent._read_answers()
    assert agent._off_seq, "an older answer, or one that still says «on», confirms nothing"
    answers.append(_answer(agent, seq=agent._off_seq + 1, control=False))
    agent._read_answers()
    assert not agent._off_seq and not agent._off_timer.isActive()
    agent._ask_status()
    assert not _bit(_kinds(sock, 2)[-1]), "and every usual request after it says the same"


def test_coming_back_to_a_drone_left_in_the_air_switches_the_controls_on_with_the_sticks_as_they_are(tmp_path):
    for armed in (True, None):
        agent, _, sock, telemetry, actions = _flying(tmp_path, armed)
        agent._devices.activeId = ""
        agent._active_changed()
        assert not agent.pause_video(), "the picture stays ready for the way back"
        actions.channels = [1200, 1700, 1300, 1450, 1000]
        sock.sent.clear()
        agent._devices.activeId = "cam"
        agent._active_changed()
        assert agent.enabled and _bit(_kinds(sock, 2)[-1]) and actions.feeding is True, armed
        agent._arm_look = 0.0
        agent._send()
        first = _kinds(sock, 1)[0]
        assert struct.unpack_from("<5H", first, 9) == (1200, 1700, 1300, 1450, 1000), "never the old ones"


def test_coming_back_to_a_drone_on_the_ground_follows_the_usual_rules(tmp_path):
    agent, _, sock, telemetry, actions = _flying(tmp_path)
    agent._devices.activeId = ""
    agent._active_changed()
    telemetry.telemetry = {"armed": False}  # landed meanwhile
    agent._arm_switch_on = lambda: True
    agent._devices.activeId = "cam"
    agent._active_changed()
    agent._ask_status()
    assert not agent.enabled, "the ARM switch is up over a drone on the ground: not switched on"


def test_an_agent_that_cannot_switch_gets_no_frames_and_is_replaced_on_the_ground_only(tmp_path):
    agent, shell, sock, telemetry, _ = _flying(tmp_path)
    agent._status = {"switchable": False}
    agent._live = False
    before = len(_kinds(sock, 1))
    agent._devices.activeId = ""
    agent._active_changed()
    agent._ask_status()
    agent._send()
    assert len(_kinds(sock, 1)) == before and shell.ran == [], "in the air: nothing is done on the camera"
    telemetry.telemetry = {"armed": False}
    agent._ask_status()
    assert not agent.enabled and shell.ran


def test_another_camera_flown_while_the_first_drone_may_be_in_the_air(tmp_path):
    """The second drone gets its agent; nothing is stopped on the first one's camera; coming back switches it on again."""
    agent, shell, sock, telemetry, _ = _flying(tmp_path)
    agent._devices.activeId = "other"
    agent._active_changed()
    agent._ensure()
    assert agent._device == "cam" and agent._session, "the first camera hears «off» before anything else"
    agent._off_done()
    agent._ask_status()
    agent._ensure()
    assert agent._device == "other" and ca.STOP not in _ran(shell) and not agent.enabled
    assert agent._left == "cam"
    agent._devices.activeId = "cam"
    agent._device, agent._session = "cam", True  # its agent taken back by the camera's session file
    agent._status, agent._status_at = {"switchable": True}, time.monotonic()
    agent._ask_status()
    assert agent.enabled


def test_a_drone_taken_by_another_pilot_is_never_switched_on_again(tmp_path):
    agent, _, sock, _, _ = _flying(tmp_path)
    agent._devices.activeId = ""
    agent._active_changed()
    agent._reader, agent._left = True, ""  # as _become_reader leaves it
    agent._devices.activeId = "cam"
    agent._active_changed()
    assert not agent.enabled


def test_reopened_in_flight_and_a_reader_are_left_as_they_are(tmp_path):
    for name in ("_hold_frames", "_reader"):
        agent, _, sock, _, _ = _flying(tmp_path)
        agent._devices.activeId = ""
        setattr(agent, name, True)
        agent._leave_control()
        assert agent.enabled, name


@pytest.mark.parametrize("failsafe", ["stop", "hold", "values"])
def test_the_real_agent_writes_nothing_after_the_control_bit_goes_off(tmp_path, agent_binary, failsafe):
    """«Вийти»: not the last sticks, not neutral or zero ones, not the failsafe's own; a late frame changes nothing; the
    controls on again wait for the first new sticks."""
    values = [1500, 1500, 1000, 1500] if failsafe == "values" else None
    proc, sock, addr, out = start(
        tmp_path, agent_binary, failsafe=failsafe, values=values, control=False, switchable=True, hold_ms=10000
    )
    try:
        sock.sendto(ca.build_status_request(1, 0, KEY, control=True, hold_ms=10000), addr)
        assert ca.parse_status(sock.recv(4096), KEY)["control"]
        for seq in range(2, 12):
            sock.sendto(ca.build_frame(seq, [1600, 1700, 1300, 1450, 2000], KEY), addr)
            time.sleep(0.02)
        assert wait_until(lambda: out.stat().st_size > 0)
        sock.sendto(ca.build_status_request(20, 0, KEY, control=False, hold_ms=10000), addr)
        answer = ca.parse_status(sock.recv(4096), KEY)
        assert answer["seq"] == 20 and not answer["control"] and answer["state"] == "idle"
        time.sleep(0.05)
        size = out.stat().st_size
        sock.sendto(ca.build_frame(21, [1600, 1700, 1300, 1450, 2000], KEY), addr)
        time.sleep(1.5)
        assert out.stat().st_size == size, "not one byte to the flight controller"
        sock.sendto(ca.build_status_request(30, 0, KEY, control=True, hold_ms=10000), addr)
        assert ca.parse_status(sock.recv(4096), KEY)["control"]
        time.sleep(0.3)
        assert out.stat().st_size == size, "on again: nothing until new sticks come"
        sock.sendto(ca.build_frame(31, [1200, 1200, 1200, 1200, 1000], KEY), addr)
        # The agent repeats them for its 0.5 s: ten in a row are looked at, not the first alone.
        wait_until(lambda: len(msp_frames(out.read_bytes()[size:])) >= 10)
        frames = msp_frames(out.read_bytes()[size:])
        assert frames and all(list(f)[:1] == [1200] for f in frames), frames[:1]
    finally:
        proc.kill()


def test_a_confirmed_quit_in_flight_switches_the_controls_off_and_stays_resumable(tmp_path):
    agent, shell, sock, _, _ = _flying(tmp_path)
    sock.sent.clear()
    agent.close()
    assert _kinds(sock, 2) and not any(_bit(d) for d in _kinds(sock, 2)) and shell.ran == []
    assert agent._steering, "opened again in flight: the agent is taken back as before"


# --- a camera never flown with this station streams on the home screen (bench 2.1.34, E3822A, 2026-12-17) -------------
def test_a_never_flown_camera_whose_video_arrives_gets_the_home_agent_and_pauses(tmp_path):
    """The camera came up after its update with no boot config and the station had never flown it: no home agent, so
    4 Mbit/s on the home screen. The station takes any of its cameras whose video arrives as the home camera."""
    agent, shell, *_ = make(tmp_path)
    arriving = {"cam"}
    agent._connections.video_arrives = lambda d: d in arriving
    agent._devices.activeId = ""
    agent._devices.items = [{"id": "cam"}]
    agent._telemetry.telemetry = {"armed": False}
    assert agent._home == ""
    agent._ensure()
    assert agent._home == "cam" and agent._session and agent._device == "cam", "the home agent starts (status only)"
    assert "control=2" in shell.files[ca.CONF][0].decode() and not agent.enabled, "never the controls"
    assert agent.pause_video(), "its video pauses"


def test_the_home_camera_follows_only_a_video_that_arrives(tmp_path):
    agent, *_ = make(tmp_path)
    arriving = set()
    agent._connections.video_arrives = lambda d: d in arriving
    agent._devices.activeId = ""
    agent._devices.items = [{"id": "a"}, {"id": "b"}]
    agent._home_follow()
    assert agent._home == "", "nothing streams: no agent put anywhere"
    arriving.add("b")
    agent._home_follow()
    assert agent._home == "b"
    arriving.add("a")
    agent._home_follow()
    assert agent._home == "b", "the home camera stays while its video arrives (no ping-pong between two cameras)"
    arriving.discard("b")
    agent._home_follow()
    assert agent._home == "a", "the home camera is off, another streams: that one is paused"


def test_the_home_camera_never_follows_off_the_home_screen(tmp_path):
    agent, *_ = make(tmp_path)
    agent._connections.video_arrives = lambda d: True
    agent._devices.items = [{"id": "cam"}]
    agent._devices.activeId = "cam"
    agent._home_follow()
    assert agent._home == "", "a flight open: the flown camera is the one"
    agent._devices.activeId = ""
    for name, value in (("_watch", "cam"), ("_resume", "cam"), ("_hold_frames", True), ("_reader", True)):
        setattr(agent, name, value)
        agent._home_follow()
        assert agent._home == "", name
        setattr(agent, name, type(value)())
    agent._binary.unlink()
    agent._home_follow()
    assert agent._home == "", "no agent to put there (not our firmware, no build)"
    agent._devices.items = [{"id": "cam", "openipcIdentity": {"prepared": {"ours": True}}}]
    agent._home_follow()
    assert agent._home == "cam"


# --- trial 2.1.54-rc1, faults 7 and 8 -------------------------------------------------------------------------------
def in_worker(call):
    import threading

    out = {}
    worker = threading.Thread(target=lambda: out.update(r=call()))
    worker.start()
    worker.join(5)
    return out.get("r")


def two_way_agent(tmp_path):
    """Our camera reached at 10.1.1.2 (LAN) and at 10.47.0.5 (tunnel); another camera of the station at 10.1.1.9."""
    sock = PathSock(answering={"10.1.1.2", "10.47.0.5"})
    agent, _noted = path_agent(tmp_path, sock)
    ours = {"prepared": {"ours": True}}
    agent._devices.items = [
        {"id": "cam", "host": "10.1.1.2", "openipcIdentity": ours},
        {"id": "other", "host": "10.1.1.9", "openipcIdentity": ours},
    ]
    control = agent._connections.control_host
    agent._connections.control_host = lambda d: control(d) if d == "cam" else "10.1.1.9"
    agent._status_at = time.monotonic()
    return agent, sock


def test_a_full_frame_reaches_the_agent_after_the_session_moved_to_another_path(tmp_path):
    """The path went LAN -> tunnel after a cut while the asker still named the LAN address: the agent of the same
    camera was asked nothing and the picture came 4 s after the controls."""
    for asked, session in (("10.1.1.2", "10.47.0.5"), ("10.47.0.5", "10.1.1.2")):
        agent, sock = two_way_agent(tmp_path)
        agent._host = session
        shell = agent._shell_for(asked)
        shell.ran.clear()
        sock.sent.clear()
        assert in_worker(lambda: agent.encoder_call(asked, "/request/idr")) == {"state": "applied"}
        assert [(a[0], d[3]) for d, a in sock.sent] == [(session, 3)], "to the path the agent answers on"
        assert agent.idr_direct == 1 and shell.ran == [], "no slow SSH login instead"


def test_a_full_frame_for_another_camera_never_goes_to_this_session(tmp_path):
    agent, sock = two_way_agent(tmp_path)
    agent._host = "10.47.0.5"
    sock.sent.clear()
    in_worker(lambda: agent.encoder_call("10.1.1.9", "/request/idr"))
    assert agent.idr_direct == 0 and not [d for d, _a in sock.sent if d[3] == 3]


def test_a_reader_asks_nothing_at_any_address_of_the_camera(tmp_path):
    agent, sock = two_way_agent(tmp_path)
    agent._host = "10.47.0.5"
    agent._reader = {"name": "ПК А"}
    shell = agent._shell_for("10.1.1.2")
    shell.ran.clear()
    sock.sent.clear()
    assert in_worker(lambda: agent.encoder_call("10.1.1.2", "/request/idr"))["state"] == "failed"
    assert not sock.sent and shell.ran == [], "neither the agent nor an SSH login"


def test_the_controllers_old_channels_are_no_fault_of_the_drone(tmp_path):
    """The controller's answers stopped (a cut); its last channels stay in the telemetry for 8 s while ARM moved."""
    agent, _shell, _sock, telemetry, _actions = make(tmp_path)
    agent._enabled = True
    telemetry.telemetry = {"rcChannels": [1500, 1500, 1000, 1500, 1000], "rcChannelsAt": 99.9}
    agent._judge.note_sent(99.5, [1500, 1500, 1000, 1500, 1000])
    agent._judge_read(100.0)
    for k in range(1, 16):
        now = 100.0 + k * 0.5
        agent._judge.note_sent(now, [1500, 1500, 1000, 1500, 2000])
        agent._judge_read(now)
    assert agent.takes is None and agent.fixHint == ""


def test_a_cut_is_told_to_the_judge_during_it_and_once_after_it(tmp_path):
    agent, _shell, _sock, _telemetry, _actions = make(tmp_path)
    agent._enabled = True
    cuts = []
    agent._judge.cut = lambda: cuts.append(1)
    agent._status_at = agent._judge_heard = time.monotonic()
    agent._judge_read()
    assert cuts == []
    agent._status_at -= 1.0  # one status answer lost
    agent._judge_heard = agent._status_at
    agent._judge_read()
    assert cuts == [], "one lost answer is no cut"
    agent._status_at -= 1.0
    agent._judge_read()
    assert len(cuts) == 1, "silent now"
    agent._status_at = time.monotonic()
    agent._judge_read()
    agent._judge_read()
    assert len(cuts) == 2, "just back: once"
