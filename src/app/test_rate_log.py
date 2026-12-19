"""Control failures are logged, but never more than one line per key every few seconds (code audit 2.1.37)."""

from __future__ import annotations

import logging

import camera_agent as ca
from rate_log import RateLog


class Clock:
    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now


def test_first_line_at_once_then_rate_limited_with_count(caplog):
    clock = Clock()
    log = RateLog(logging.getLogger("t.rate"), every_s=10, clock=clock)
    with caplog.at_level(logging.WARNING, logger="t.rate"):
        assert log.warn("k", "boom", ValueError("x")) is True
        for _ in range(500):  # 50 a second for 10 s
            clock.now += 0.02
            assert log.warn("k", "boom", ValueError("x")) is False
        assert log.warn("other", "another kind") is True  # keys are separate
        clock.now += 1
        assert log.warn("k", "boom") is True
    texts = [r.getMessage() for r in caplog.records]
    assert len(texts) == 3
    assert "ValueError: x" in texts[0]
    assert "+500 more" in texts[2]


def test_control_loop_logs_a_failing_tick_and_keeps_going(caplog):
    ca.control_log._state.clear()
    calls = []

    def tick():
        calls.append(1)
        raise RuntimeError("bad tick")

    loop = ca.ControlLoop(tick, lambda: None, threaded=False, every_s=0.001, copy_s=0.0)
    stop = __import__("threading").Event()
    # run a few iterations in this thread, then stop
    n = {"n": 0}
    real = loop._tick

    def counted():
        n["n"] += 1
        if n["n"] >= 5:
            stop.set()
        return real()

    loop._tick = counted
    with caplog.at_level(logging.WARNING, logger=ca.__name__):
        loop._run(stop)
    assert len(calls) >= 3, "the loop kept going after the first failure"
    lines = [r for r in caplog.records if "control loop" in r.getMessage()]
    assert len(lines) == 1, "one line, not one per failed tick"
    assert "bad tick" in lines[0].getMessage()
