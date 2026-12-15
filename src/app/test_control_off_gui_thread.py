"""The drone's controls never wait for the screen's thread (bench 2026-12-10, 2.1.15: the screen stood ~1 s in
controller_actions.poll + wireguard_hub.netLook, and the drone got no control frame for 983 ms).

Each test makes the screen's thread stand (a plain ``time.sleep`` with no Qt events) or gives a slow source, and
fails when a control frame or a screen slot waits for it."""

from __future__ import annotations

import threading
import time

import camera_agent as ca
import gui_offload
from controller_actions import ControllerActions
from controller_discovery import ThreadedSource
from test_camera_agent import make
from wireguard_hub import WireGuardHub

SLOT_MAX_S = 0.05  # a screen slot in these paths returns within this, whatever its source does


class SlowRadio:
    """Our radio script's channels, but each look at the port takes ``delay`` (a slow USB/COM port list)."""

    def __init__(self, delay=0.0):
        self.delay = delay
        self.channels = [1500.0, 1600.0, 1000.0, 1400.0, 1000.0]
        self.looks = 0

    def poll(self):
        self.looks += 1
        time.sleep(self.delay)
        return [
            {
                "vendorId": 0x0483,
                "productId": 0x5740,
                "name": "radio",
                "channels": list(self.channels),
                "unit": "us",
                "via": "script",
                "frameAt": time.monotonic(),
            }
        ]


def wait_until(check, timeout=2.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if check():
            return True
        time.sleep(0.01)
    return False


def test_control_frames_keep_going_while_the_screen_stands(tmp_path):
    agent, _shell, sock, _telemetry, actions = make(tmp_path)
    radio = ThreadedSource(SlowRadio())
    real = ControllerActions(radio, tmp_path / "actions.json")
    actions.liveChannels = real.liveChannels  # the agent reads the radio thread, not the screen's poll
    agent._send_timer = ca.ControlLoop(agent._send_frame, agent._send_copy, threaded=True)
    agent._ensure()
    agent._status = {"switchable": True}
    try:
        agent.setEnabled(True)
        assert agent.enabled and agent._send_timer.isActive()
        assert wait_until(lambda: any(d[3] == 1 for d, _ in sock.sent)), "frames start without the screen's thread"
        before = sum(1 for d, _ in sock.sent if d[3] == 1)
        time.sleep(0.5)  # the screen's thread stands half a second (no Qt events, no poll)
        frames = sum(1 for d, _ in sock.sent if d[3] == 1) - before
        assert frames >= 30, f"{frames} frames (with copies) while the screen stood 0.5 s: about 50 expected"
    finally:
        agent._stop_sending()
        radio.stop()
    stopped = len(sock.sent)
    time.sleep(0.1)
    assert len(sock.sent) == stopped, "nothing more after the controls stopped"


def test_old_channels_never_reach_the_drone(tmp_path):
    """The radio's frames stopped: the control thread sends nothing (the agent's failsafe takes over)."""
    agent, _shell, sock, _telemetry, actions = make(tmp_path)
    actions.liveChannels = lambda: ([1500.0] * 5, ca.CHANNELS_MAX_AGE + 0.1)
    agent._ensure()
    agent._status = {"switchable": True}
    agent.setEnabled(True)
    sent = len(sock.sent)
    agent._send_frame()
    assert len(sock.sent) == sent
    actions.liveChannels = lambda: ([1500.0] * 5, 0.01)
    agent._send_frame()
    assert len(sock.sent) == sent + 1 and sock.sent[-1][0][3] == 1


def test_arm_hold_also_in_the_control_thread(tmp_path):
    import arm_block as ab

    agent, _shell, sock, telemetry, actions = make(tmp_path)
    actions.liveChannels = lambda: ([1500.0, 1500.0, 1000.0, 1500.0, 1000.0], 0.01)
    agent.arm_hold = ab.ArmHold(lambda: "батарея")
    agent._ensure()
    agent._status = {"switchable": True}
    agent.setEnabled(True)
    telemetry.telemetry = {"armed": False, "fcSwitches": [{"channel": 4, "kind": "arm", "armUs": [[1700, 2100]]}]}
    actions.liveChannels = lambda: ([1500.0, 1500.0, 1000.0, 1500.0, 2000.0], 0.01)
    agent._send_frame()
    assert agent._sent[4] == ab.ARM_LOW, "known disarmed + a critical problem: the arm switch held low"


def test_controller_poll_never_waits_for_a_slow_radio(tmp_path):
    radio = ThreadedSource(SlowRadio(delay=0.5))
    actions = ControllerActions(radio, tmp_path / "actions.json")
    try:
        actions.setWatching(True)
        worst = 0.0
        for _ in range(5):
            started = time.perf_counter()
            actions.poll()
            worst = max(worst, time.perf_counter() - started)
            time.sleep(0.02)
        assert worst < SLOT_MAX_S, f"poll took {worst * 1000:.0f} ms on the screen's thread"
        assert wait_until(lambda: actions.liveChannels() is not None, 3.0), "the radio thread brings the channels"
    finally:
        radio.stop()


def test_network_look_never_starts_or_waits_for_a_thread(tmp_path, monkeypatch):
    starts = []
    real_start = threading.Thread.start

    def counted(self):
        starts.append(self.name)
        real_start(self)

    looked = threading.Event()

    def slow_look():
        time.sleep(0.5)
        looked.set()
        return ("192.168.0.20", "", "192.168.0.1", "")

    hub = WireGuardHub(
        peers_path=tmp_path / "peers.json", platform="linux", net_look=slow_look, run_async=True, timer=False
    )
    monkeypatch.setattr(threading.Thread, "start", counted)
    started = time.perf_counter()
    hub.netLook()
    took = time.perf_counter() - started
    assert took < SLOT_MAX_S, f"netLook took {took * 1000:.0f} ms on the screen's thread"
    assert looked.wait(2.0)
    hub._net_busy = False
    hub.netLook()
    assert starts.count("wireguard-net") == 1, "one long-lived thread, not a new one every 2 s"


def test_worker_runs_jobs_in_order_and_survives_a_failing_one():
    worker = gui_offload.Worker("test-worker")
    seen = []
    done = threading.Event()
    worker.submit(lambda: seen.append(1))
    worker.submit(lambda: 1 / 0)
    worker.submit(lambda: (seen.append(2), done.set()))
    assert done.wait(2.0) and seen == [1, 2]
