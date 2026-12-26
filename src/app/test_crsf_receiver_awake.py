"""The flight controller's CRSF receiver never sleeps for so long that it stops hearing (trial 2.1.54-rc1, 2026-12-26:
22 minutes without commands, healed by itself). Betaflight up to 4.5.x / 2025.12.5 measures the time since the last
frame's first byte in signed 32-bit microseconds: noise at power-on, then a line silent for more than 35.8 min, and
every command is dropped until 71.6 min after that noise. The camera's holding process (`uhagent --scan-fc --hold`)
writes one zero byte to that input every few minutes, whether a station is there or not."""

from __future__ import annotations

import os
import re
import signal
import time

import pytest

from test_fc_scan import SOURCE, binary, crsf_frame, fcs, scan  # noqa: F401 (fixtures; the real agent: agent_cc)

MINUTE = 60_000_000
HALF, FULL = 2**31, 2**32  # µs: 35.8 min, 71.6 min
CHANNELS = crsf_frame(0x16, bytes(range(22)))


class BetaflightCrsf:
    """rx/crsf.c crsfDataReceive() of Betaflight 4.5.4: only what decides whether a frame is heard. An unfinished
    frame counts as an error, a valid one clears the count; at 3 the receiver's UART is set up again."""

    UART_RESET_US = 30  # assumed: a byte or two are lost

    def __init__(self):
        self.buf, self.start, self.heard = bytearray(), 0, 0
        self.errors, self.deaf_until, self.resets = 0, 0, 0

    def take(self, at: int, data: bytes):
        for i, byte in enumerate(data):
            now = at + i * 24  # 420000 baud
            if now < self.deaf_until:
                continue
            since = (now - self.start + HALF) % FULL - HALF  # cmpTimeUs: signed 32 bit
            if since > 1750:
                self.errors += bool(self.buf)
                self.buf.clear()
            if not self.buf:
                self.start = now
            full = 5 if len(self.buf) < 3 else min(self.buf[1] + 2, 64)
            if len(self.buf) >= full:
                continue  # a length of 0 or 1: neither stored nor finished
            self.buf.append(byte)
            if len(self.buf) >= full:
                frame = bytes(self.buf)
                self.buf.clear()
                self.heard += frame == CHANNELS
                self.errors = 0 if frame == CHANNELS else self.errors + 1
            if self.errors >= 3:
                self.errors, self.deaf_until, self.resets = 0, now + self.UART_RESET_US, self.resets + 1


def first_heard(noise: bytes, controls_at: int, wake: int = 0) -> int:
    fc, t0 = BetaflightCrsf(), 10_000_000
    fc.take(t0, noise)
    for at in range(wake, controls_at, wake) if wake else ():
        fc.take(t0 + at, b"\0")
    at = controls_at
    while not fc.heard:
        fc.take(t0 + at, CHANNELS)
        at += 20_000
        assert at < controls_at + FULL
    return at - 20_000


def wake_us() -> int:
    return int(re.search(r"#define SC_WAKE_MS (\d+)", SOURCE.read_text(encoding="utf-8"))[1]) * 1000


def test_the_fault_a_silent_line_makes_betaflight_deaf():
    """The model repeats the day's numbers: controls 48 min after power-on wait until 71.6 min."""
    healed = first_heard(b"\0\0\0", 48 * MINUTE)
    assert FULL <= healed < FULL + 40_000
    assert first_heard(b"\0\0\0", 30 * MINUTE) == 30 * MINUTE, "in the first half nothing is wrong"


@pytest.mark.parametrize("noise", [b"\0\0\0", b"\xc8\x01\x55", b"\0\x02\0", b"\xff\xff\xff", b"\0"])
@pytest.mark.parametrize("minutes", [1, 20, 36, 48, 65, 80])
def test_with_the_wake_byte_the_controls_are_heard_at_once(noise, minutes):
    """The second frame at the latest: the first one may be the third «error» in a row, which sets the UART up again."""
    assert first_heard(noise, minutes * MINUTE, wake_us()) - minutes * MINUTE <= 20_000


def test_a_wake_byte_among_the_control_frames_costs_two_of_them_at_most():
    for gap in range(len(CHANNELS) * 24, 20_000, 7):  # µs after a frame's first byte
        fc = BetaflightCrsf()
        for n in range(6):
            stream = [(n * 20_000 + i * 24, CHANNELS[i : i + 1]) for i in range(len(CHANNELS))]
            if n == 1:
                stream.append((n * 20_000 + gap, b"\0"))
            for at, byte in stream:
                fc.take(1_000_000 + at, byte)
        assert fc.heard >= 4, gap


def test_the_wake_byte_comes_several_times_in_the_safe_half():
    assert wake_us() * 5 < HALF, "a few bytes may be lost"


def _hold(binary, tmp_path, ports, wake=100):  # noqa: F811
    # The fake controllers import this in their own threads: a slow first import keeps them silent through the scan's
    # 150 ms, and it then asks the CRSF port its MSP questions. Waiting for it here, they talk before the scan starts.
    import pymavlink.dialects.v20.ardupilotmega  # noqa: F401

    time.sleep(0.1)
    state, _ = scan(binary, tmp_path, ports, ("--hold", "--wake", str(wake), "--pid", str(tmp_path / "pid")))
    end = time.monotonic() + 5
    while not (tmp_path / "pid").exists() or not (tmp_path / "pid").read_text().strip():
        assert time.monotonic() < end
        time.sleep(0.02)
    return state, int((tmp_path / "pid").read_text())


def test_the_holding_process_wakes_only_the_receiver_input(binary, tmp_path, fcs):  # noqa: F811
    bf, crsf, radio, empty = fcs("msp", 115200), fcs("crsf", 420000), fcs("crsfrx", 420000), fcs("none", 0)
    state, pid = _hold(binary, tmp_path, [bf.path, crsf.path, radio.path, empty.path])
    try:
        assert state["rc"] == f"{crsf.path} 420000 CRSF"
        before = [len(x.written) for x in (bf, radio, empty)]
        end = time.monotonic() + 10
        while len(crsf.written) < 4 and time.monotonic() < end:
            time.sleep(0.05)
        assert len(crsf.written) >= 4 and set(crsf.written) == {0}, "zero bytes only, nothing that could be a command"
        assert [len(x.written) for x in (bf, radio, empty)] == before, "no other port gets a byte"
    finally:
        os.kill(pid, signal.SIGTERM)


def test_the_first_byte_comes_at_once_and_the_next_only_after_the_pause(binary, tmp_path, fcs):  # noqa: F811
    crsf = fcs("crsf", 420000)
    _, pid = _hold(binary, tmp_path, [crsf.path], wake=60_000)
    try:
        time.sleep(1)
        assert crsf.written == b"\0"
    finally:
        os.kill(pid, signal.SIGTERM)


def test_a_port_moved_to_another_speed_gets_nothing(binary, tmp_path, fcs):  # noqa: F811
    import termios

    crsf = fcs("crsf", 420000)
    _, pid = _hold(binary, tmp_path, [crsf.path])
    try:
        end = time.monotonic() + 10
        while len(crsf.written) < 3 and time.monotonic() < end:
            time.sleep(0.05)
        assert len(crsf.written) >= 3, "at its own speed the bytes come"
        attrs = termios.tcgetattr(crsf.slave)
        attrs[4] = attrs[5] = termios.B115200
        termios.tcsetattr(crsf.slave, termios.TCSANOW, attrs)
        time.sleep(0.3)
        count = len(crsf.written)
        time.sleep(0.5)
        assert len(crsf.written) == count and crsf.thread.is_alive()
    finally:
        os.kill(pid, signal.SIGTERM)
