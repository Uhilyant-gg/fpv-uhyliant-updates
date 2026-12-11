"""Delays in ms are timed with time.perf_counter, never time.monotonic (owner 2026-12-11, «затримка велика стала»).

On Windows under Python 3.11 (the station's build) time.monotonic steps by 15.6 ms: a LAN ping read 1 or 16 ms at
random, the agent's answer 0 or 16 ms (the agent moved LAN ↔ WireGuard «0 мс замість 16» on that noise) and this
PC's decode share was stored as 63 ms where it is 47. Each test makes monotonic coarse and perf_counter fine.
"""

from __future__ import annotations

import socket
import time

import connections_runtime
import decode_probe
import group_runtime


class Coarse:
    """time.monotonic as on Windows/Python 3.11: whole 15.6 ms steps."""

    def __init__(self, fine):
        self._fine = fine

    def __call__(self):
        return int(self._fine() / 0.015625) * 0.015625


class Fine:
    def __init__(self, *values):
        self._values = list(values)

    def __call__(self):
        return self._values.pop(0) if len(self._values) > 1 else self._values[0]


class Answers:
    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False


def test_the_ping_to_the_camera_uses_the_fine_clock(monkeypatch):
    fine = Fine(100.0, 100.0034)
    monkeypatch.setattr(time, "perf_counter", fine)
    monkeypatch.setattr(time, "monotonic", Coarse(lambda: 100.0))
    monkeypatch.setattr(socket, "create_connection", lambda *a, **k: Answers())
    assert connections_runtime.tcp_probe("192.168.0.5", 22) == 3, "3.4 ms, not a 0/16 ms step"


def test_the_group_server_ping_uses_the_fine_clock(monkeypatch):
    monkeypatch.setattr(time, "perf_counter", Fine(5.0, 5.0072))
    monkeypatch.setattr(time, "monotonic", Coarse(lambda: 5.0))
    monkeypatch.setattr(socket, "create_connection", lambda *a, **k: Answers())
    assert group_runtime.round_trip_ms("10.47.0.1", 47600) == 7


def test_the_decode_share_uses_the_fine_clock(tmp_path, monkeypatch):
    probe = decode_probe.DecodeProbe(tmp_path / "decode-probe.json", "2.1.17", clip=tmp_path / "none.h265")
    probe._running, probe._waiting, probe._sent_at, probe._expected = True, [15], {15: 10.0}, 99
    monkeypatch.setattr(decode_probe.time, "perf_counter", lambda: 10.0473)
    monkeypatch.setattr(decode_probe.time, "monotonic", Coarse(lambda: 10.0473))
    probe._frame(250.0, number=15)
    assert round(probe._pairs[0], 1) == 47.3


def test_the_agent_answer_time_uses_the_fine_clock(tmp_path, monkeypatch):
    """A 4 ms answer reads 4 ms (the coarse clock would say 0: the path choice compared that noise)."""
    from test_camera_agent import AnswerSock, make

    agent, *_ = make(tmp_path)
    sock = AnswerSock()
    agent._socket_factory = lambda h: sock
    agent.setEnabled(True)
    fine = [50.0]
    monkeypatch.setattr(time, "perf_counter", lambda: fine[0])
    frozen = time.monotonic()
    monkeypatch.setattr(time, "monotonic", lambda: frozen)  # one coarse step: the whole answer inside it
    agent._ask_status()
    fine[0] += 0.004
    agent._read_answers()
    assert agent.link["rttMs"] == 4
