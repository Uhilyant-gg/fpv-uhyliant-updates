"""The camera's encoder through the agent, one request at a time («Тести 2.1.5», 2026-12-10).

The agent's bridge (uhagent.c, enc_pending) makes ONE HTTP request at a time and answers 503 «busy» to any other.
The old «Зона» tile sent its target and «enabled=1» at the same moment: the second came back 503, was never sent again
and the camera's zone stayed off. The station now queues (camera_agent._send_encoder), sends a «busy» one again and lets a
newer request of the same kind replace a queued older one.
"""

import json
import struct
import threading
import time
import urllib.parse

import pytest
from PySide6.QtCore import QCoreApplication

import camera_agent as ca
import camera_zone
from test_camera_agent import EncoderSock, ours_agent
from test_camera_zone import Tracker, state

HOST = "10.1.1.2"


@pytest.fixture
def qapp():
    return QCoreApplication.instance() or QCoreApplication([])


@pytest.fixture(autouse=True)
def patient(monkeypatch):
    """A worker gives its request up after 5.5 s without an answer (camera_agent._enc_wait). A CI runner that stood still
    longer than that dropped the first of two requests and the order looked wrong (windows 3/3, run 51015956503)."""
    monkeypatch.setattr(ca, "ENCODER_QUEUE_S", 60.0)


class BridgeSock(EncoderSock):
    """The agent's bridge as uhagent.c makes it: one request held until it is done (`finish`), 503 «busy» to any
    other meanwhile; `busy_first` = the bridge is still busy with a request the station gave up on. The zone's API
    behind it keeps its state like uh_zone.c."""

    def __init__(self, busy_first=0):
        super().__init__()
        self.busy_left = busy_first
        self.pending = None  # (seq, path) the bridge works on
        self.applied = []
        self.overlaps = 0
        self.zone = state(enabled=False, active=False, target=False)

    def answer(self, seq, status, body):
        body = body.encode()
        head = b"UH" + bytes([ca.VERSION, 0x83]) + struct.pack("<IHH", seq, status, len(body))
        self.answers.append(head + body + ca.mac(b"k" * 16, head + body))

    def sendto(self, data, addr):
        if data[3] != 3:
            return super().sendto(data, addr)
        self.sent.append((data, addr))
        seq, count = struct.unpack_from("<IB", data, 4)
        path = data[9 : 9 + 2 * count].rstrip(b"\0").decode()
        self.paths.append(path)
        if self.pending is not None or self.busy_left:
            if self.pending is not None:
                self.overlaps += 1
            self.busy_left = max(0, self.busy_left - 1)
            self.answer(seq, 503, "busy")
            return
        self.pending = (seq, path)

    def finish(self):
        """The bridge's HTTP request is done: applied, answered."""
        if self.pending is None:
            return
        seq, path = self.pending
        self.pending = None
        self.applied.append(path)
        query = dict(urllib.parse.parse_qsl(path.partition("?")[2]))
        if "enabled" in query:
            self.zone["enabled"] = self.zone["active"] = query["enabled"] == "1"
        if "x" in query:
            self.zone["target"] = True
        self.answer(seq, 200, json.dumps({k: v for k, v in self.zone.items() if k != "httpStatus"}))


def pump(agent, sock, until, seconds=30.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end and not until():
        QCoreApplication.processEvents()
        agent._read_answers()
        sock.finish()
        time.sleep(0.005)
    return until()


def in_thread(fn):
    out = {}
    thread = threading.Thread(target=lambda: out.update(r=fn()), daemon=True)
    thread.start()
    return thread, out


def test_two_requests_at_once_and_a_busy_answer_both_end_applied_in_order(qapp, tmp_path):
    sock = BridgeSock(busy_first=1)  # the bridge still works on an older request: the first send gets «busy»
    agent = ours_agent(tmp_path, sock)
    target = "/api/v1/zone?x=3000&y=4000&vx=0&vy=0"
    first, a = in_thread(lambda: agent.encoder_json(HOST, target))
    assert pump(agent, sock, lambda: sock.paths), "the first went out"
    second, b = in_thread(lambda: agent.encoder_json(HOST, "/api/v1/zone?enabled=1"))
    assert pump(agent, sock, lambda: not first.is_alive() and not second.is_alive())
    first.join(1)
    second.join(1)
    assert sock.overlaps == 0, "never two requests at once in the bridge"
    assert sock.paths[:2] == [target, target], "the «busy» one was sent again"
    assert sock.applied == [target, "/api/v1/zone?enabled=1"], "both applied, in the order asked"
    assert a["r"]["httpStatus"] == 200 and b["r"]["httpStatus"] == 200 and b["r"]["enabled"] is True


def test_a_newer_request_of_the_same_kind_replaces_the_queued_one_but_settings_are_never_dropped(qapp, tmp_path):
    sock = BridgeSock()
    agent = ours_agent(tmp_path, sock)
    waits = [{"event": threading.Event(), "status": 0, "body": "", "host": HOST} for _ in range(5)]
    agent._send_encoder("/api/v1/zone", waits[0])  # a poll, in the bridge now
    agent._send_encoder("/api/v1/zone?x=1&y=1&vx=0&vy=0", waits[1])
    agent._send_encoder("/api/v1/zone?enabled=1", waits[2])
    agent._send_encoder("/api/v1/zone?x=2&y=2&vx=0&vy=0", waits[3])  # replaces the older target, goes after enabled
    agent._send_encoder("/api/v1/zone?size=25", waits[4])
    assert pump(agent, sock, lambda: all(w["event"].is_set() for w in waits))
    assert sock.applied == [
        "/api/v1/zone",
        "/api/v1/zone?enabled=1",
        "/api/v1/zone?x=2&y=2&vx=0&vy=0",
        "/api/v1/zone?size=25",
    ]
    assert all(w["status"] == 200 for w in waits), "the replaced one's waiter gets the newer one's answer"
    assert sock.overlaps == 0


def asked(agent, *paths):
    waits = [{"event": threading.Event(), "status": 0, "body": "", "host": HOST} for _ in paths]
    for path, wait in zip(paths, waits):
        agent._send_encoder(path, wait)
        agent._read_answers()  # the «busy» is heard before the next one is asked
    return waits


def test_a_busy_one_replaced_by_a_newer_keeps_the_order_asked(qapp, tmp_path):
    """Target 1 got «busy», then «off» and target 2 were asked before it was sent again: target 2 went ahead of «off»
    and the camera ended without the target (found 2026-12-22)."""
    sock = BridgeSock(busy_first=1)
    agent = ours_agent(tmp_path, sock)
    waits = asked(agent, "/api/v1/zone?x=1&y=1", "/api/v1/zone?off=1", "/api/v1/zone?x=2&y=2")
    assert pump(agent, sock, lambda: all(w["event"].is_set() for w in waits))
    assert sock.applied == ["/api/v1/zone?off=1", "/api/v1/zone?x=2&y=2"], "as asked, the newest target last"
    assert all(w["status"] == 200 for w in waits), "the replaced one's waiter gets the newer one's answer"
    assert sock.overlaps == 0


def test_a_single_busy_one_with_nothing_newer_is_sent_again_before_the_rest(qapp, tmp_path):
    sock = BridgeSock(busy_first=1)
    agent = ours_agent(tmp_path, sock)
    waits = asked(agent, "/api/v1/zone?x=1&y=1", "/api/v1/zone?off=1")
    assert pump(agent, sock, lambda: all(w["event"].is_set() for w in waits))
    assert sock.paths == ["/api/v1/zone?x=1&y=1", "/api/v1/zone?x=1&y=1", "/api/v1/zone?off=1"]
    assert sock.applied == ["/api/v1/zone?x=1&y=1", "/api/v1/zone?off=1"]
    assert all(w["status"] == 200 for w in waits)


def test_busy_is_tried_five_times_then_its_waiter_hears_it_and_the_next_goes(qapp, tmp_path):
    sock = BridgeSock(busy_first=99)
    agent = ours_agent(tmp_path, sock)
    one = {"event": threading.Event(), "status": 0, "body": "", "host": HOST}
    two = {"event": threading.Event(), "status": 0, "body": "", "host": HOST}
    agent._send_encoder("/api/v1/zone?enabled=1", one)
    agent._send_encoder("/api/v1/pip?enabled=1", two)
    assert pump(agent, sock, lambda: one["event"].is_set())
    assert one["status"] == 503 and sock.paths.count("/api/v1/zone?enabled=1") == ca.ENCODER_TRIES
    sock.busy_left = 0
    assert pump(agent, sock, lambda: two["event"].is_set()) and two["status"] == 200


def test_no_answer_frees_the_bridge_for_the_next_and_a_late_answer_is_ignored(qapp, tmp_path):
    sock = BridgeSock()
    agent = ours_agent(tmp_path, sock)
    one = {"event": threading.Event(), "status": 0, "body": "", "host": HOST, "wait_s": 0.05}
    two = {"event": threading.Event(), "status": 0, "body": "", "host": HOST}
    agent._send_encoder("/api/v1/zone?enabled=1", one)
    agent._send_encoder("/api/v1/zone?size=25", two)
    lost = sock.pending
    sock.pending = None  # the answer was lost on the way
    end = time.monotonic() + 2
    while not one["event"].is_set() and time.monotonic() < end:
        QCoreApplication.processEvents()
        time.sleep(0.005)
    assert one["event"].is_set() and one["status"] == 0, "no answer"
    assert sock.pending and sock.pending[1] == "/api/v1/zone?size=25", "the next one went"
    sock.answer(lost[0], 200, "{}")  # the late answer of the first
    assert pump(agent, sock, lambda: two["event"].is_set()) and two["status"] == 200


def test_a_point_capture_and_its_release_go_through_the_real_queue_in_order(qapp, tmp_path):
    """«Точка на екрані» (owner 2026-12-16): the capture sends the camera nothing (no ROI place: the ROI made the frame
    grainy, E3822A 2026-12-16); the release goes through the agent's one-at-a-time bridge (worker threads)."""
    sock = BridgeSock()
    agent = ours_agent(tmp_path, sock)

    class Devices:
        activeId = "cam"

    class Connections:
        def control_host(self, camera):
            return HOST

    tracker = Tracker()
    zone = camera_zone.CameraZone(Devices(), Connections(), agent, tracker=tracker, run_async=True, poll_ms=0)
    zone.refresh()
    assert pump(agent, sock, lambda: zone.available)
    zone.setMode("point")
    zone.click(0.5, 0.5)
    assert zone.hasTarget and not zone._sending
    zone.click(0.5, 0.5)  # released at once
    assert pump(agent, sock, lambda: not zone._sending)
    assert sock.overlaps == 0
    assert sock.applied[-1] == "/api/v1/zone?off=1" and not any("pt=" in a for a in sock.applied), sock.applied
