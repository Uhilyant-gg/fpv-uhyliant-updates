"""O9: two stations of one PC. The one at rest gives the video port to the one that opens a flight; the one in flight
never does. Two real processes and real sockets on ports of their own."""

import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest

import push_video as pv
import video_port_desk

REAL_PORTS = True

STATION = r"""
import sys, tempfile
from pathlib import Path
from PySide6.QtCore import QCoreApplication, QObject, QTimer, Signal
import connection_profiles as cp
import rtp_relay
from connections_runtime import ConnectionsRuntime
from video_port_desk import VideoPortDesk

class Devices(QObject):
    changed = Signal()
    streamsChanged = Signal()
    items = [{"id": "c1", "host": "192.168.1.10", "onboardingState": "ready"}]
    items += [{"id": "c2", "host": "192.168.1.11", "onboardingState": "ready"}]
    streams = []
    @property
    def homeItems(self):
        return self.items

port, role = int(sys.argv[1]), sys.argv[2]
desks = tuple(int(d) for d in sys.argv[3].split(","))
app = QCoreApplication(sys.argv)
tmp = Path(tempfile.mkdtemp())
store = cp.ConnectionStore(tmp / "c.json")
store.save({"c1": {"static": "93.170.12.5", "pushPort": port}, "c2": {"static": "93.170.12.5", "pushPort": port + 4}})
rt = ConnectionsRuntime(Devices(), store, run_async=False, sdp_folder=tmp, relay=rtp_relay.RtpRelay)
rt._selected["c1"] = "static"
desk = VideoPortDesk(rt, lambda: role == "flies", desks, flown=lambda: ["c1"])
assert desk.open()
if role == "flies":
    desk.url_for({"id": "c1"})
    assert "c1" in rt._relays
if role == "opens":
    desk.url_for({"id": "c1"})
    print("picture" if "c1" in rt._relays else "no picture", flush=True)
    rt.stop()
    sys.exit(0)
print("ready", flush=True)
QTimer.singleShot(30000, app.quit)
app.exec()
"""


def _station(port, role, desks):
    return subprocess.Popen(
        [sys.executable, "-c", STATION, str(port), role, desks],
        cwd=Path(__file__).parent,
        stdout=subprocess.PIPE,
        text=True,
        encoding="utf-8",
    )


@pytest.mark.parametrize("first, second_gets", [("rests", "picture"), ("flies", "no picture")])
def test_the_station_at_rest_gives_the_port_and_the_one_in_flight_keeps_it(first, second_gets):
    base = _ports()
    desks = f"{base + 2},{base + 3}"
    one = _station(base, first, desks)
    try:
        assert one.stdout.readline().strip() == "ready"
        two = _station(base, "opens", desks)
        assert two.communicate(timeout=60)[0].strip() == second_gets
        assert one.poll() is None and not (first == "flies" and pv.port_free(base)), "the first keeps its own"
    finally:
        one.kill()
        one.communicate()


def test_the_one_in_flight_gives_the_port_of_another_camera():
    """It does not need it: the other station may fly its own drone meanwhile."""
    base = _ports()
    one = _station(base, "flies", f"{base + 2},{base + 3}")
    try:
        assert one.stdout.readline().strip() == "ready"
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as other:
            other.bind(("127.0.0.1", base + 3))
            other.settimeout(15)
            for port, answer in ((base + 4, video_port_desk.GIVEN), (base, video_port_desk.KEPT)):
                other.sendto(video_port_desk.ASK + str(port).encode(), ("127.0.0.1", base + 2))
                assert other.recvfrom(64)[0] == answer + str(port).encode()
        assert pv.port_free(base + 4) and not pv.port_free(base)
    finally:
        one.kill()
        one.communicate()


def test_the_journal_names_the_station_that_keeps_the_picture(tmp_path, monkeypatch):
    """Fourth review, N5: «інша програма» sent the person to look for a program; it is another station of this PC."""
    import threading
    from types import SimpleNamespace

    import flight_recorder
    from connections_runtime import ConnectionsRuntime

    base, told = _ports(), []
    monkeypatch.setattr(flight_recorder, "event", lambda kind, text, **data: told.append(text))
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as other:
        other.bind(("127.0.0.1", base + 2))

        def answers():
            for answer in (video_port_desk.KEPT, None, video_port_desk.KEPT):
                data, sender = other.recvfrom(64)
                if answer:
                    other.sendto(answer + str(base).encode(), sender)

        threading.Thread(target=answers, daemon=True).start()
        connections = SimpleNamespace(
            pushPortFor=lambda device: base, push_port_held=lambda device: False, _port_told={}
        )
        connections.push_url_for = lambda device: ConnectionsRuntime._tell_video_port(
            connections, device["id"], base, [base], True
        )
        monkeypatch.setattr(pv, "port_free", lambda port: port != base)
        desk = video_port_desk.VideoPortDesk(connections, lambda: False, (base + 2, base + 3))
        for _ in range(3):
            connections._port_told, desk._silent = {}, {}
            desk.url_for({"id": "c1"})
    kept, silent, again = told
    assert kept == again and "інша станція FPV Uhyliant" in kept and "закрийте" in kept and str(base) in kept
    assert "інша програма" in silent, "nobody said it keeps it"


def _ports():
    start = 24600 + os.getpid() % 200 * 20
    return next(p for p in range(start, start + 1000, 10) if all(pv.port_free(p + n) for n in range(6)))


def _until(true, seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if true():
            return True
        time.sleep(0.05)
    return False


def test_only_the_asked_port_is_given_and_it_is_listened_on_again_when_nobody_flies():
    base = _ports()
    one = _station(base, "rests", f"{base + 2},{base + 3},{base + 5}")  # nobody at the last one
    other = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)  # the desk of the station that flies
    other.bind(("127.0.0.1", base + 3))
    other.settimeout(15)
    try:
        assert one.stdout.readline().strip() == "ready"
        assert not pv.port_free(base) and not pv.port_free(base + 4)
        other.sendto(video_port_desk.ASK + str(base).encode(), ("127.0.0.1", base + 2))
        assert other.recvfrom(64)[0] == video_port_desk.GIVEN + str(base).encode()
        assert pv.port_free(base), "the asked one is free"
        assert not pv.port_free(base + 4), "the other camera is listened to as before"
        # The port is free for a moment in flight too (its video is opened anew): never taken then.
        data, sender = other.recvfrom(64)
        assert data == video_port_desk.FLIES
        other.sendto(video_port_desk.YES, sender)
        assert not _until(lambda: not pv.port_free(base), 2)
        # The flight is over.
        assert other.recvfrom(64)[0] == video_port_desk.FLIES
        assert _until(lambda: not pv.port_free(base), 5), "listens again by itself"
    finally:
        other.close()
        one.kill()
        one.communicate()


def test_the_screen_waits_for_nobody_and_for_a_silent_station_once():
    base = _ports()
    desk = video_port_desk.VideoPortDesk(None, lambda: False, (base + 2, base + 3))

    def took():
        begun = time.monotonic()
        assert desk.ask(base) is False
        return time.monotonic() - begun

    assert took() < 0.1, "no other station is open"
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as hung:
        hung.bind(("127.0.0.1", base + 2))
        assert took() < 1
        assert took() < 0.1, "a station that hangs is not waited for at every opening"
        assert hung.recv(64) == hung.recv(64) == video_port_desk.ASK + str(base).encode(), "but it is asked"


@pytest.mark.parametrize(
    "in_flight, armed, active, left, keeps",
    (
        (True, False, "c1", "", True),
        (False, True, "", "c1", True),  # left with «Вийти», armed
        (False, True, "", "", True),  # armed, whose camera is not known: nothing is given
        (False, False, "", "", False),
        (True, False, "c2", "", False),  # another camera's port
        (True, True, "c2", "c1", True),
        (True, False, "lan", "", False),  # the flown one needs no port at all
    ),
)
def test_startup_asks_the_desk_and_an_armed_drone_keeps_the_port(in_flight, armed, active, left, keeps):
    """«Вийти» with the motors on: the pilot opens the flight again, so the picture stays his (as restart_allowed)."""
    import ast
    from types import SimpleNamespace

    from source_text import startup_text

    source = startup_text()
    assert "v.push_resolver = video_port_desk.url_for" in source
    made = next(
        n
        for n in ast.walk(ast.parse(source))
        if isinstance(n, ast.Call) and getattr(n.func, "id", "") == "VideoPortDesk"
    )
    rt = SimpleNamespace(account=SimpleNamespace(inFlight=in_flight, droneArmed=lambda: armed))
    names = {
        "rt": rt,
        "d": SimpleNamespace(activeId=active),
        "armed_drone": SimpleNamespace(device=lambda: left),
        "drone_armed": lambda: armed,
    }
    flies = eval(compile(ast.Expression(made.args[1]), "startup", "eval"), names)
    flown = eval(compile(ast.Expression(made.keywords[0].value), "startup", "eval"), names)
    asked, said, closed = [video_port_desk.ASK + b"5600", video_port_desk.FLIES], [], []
    listener = SimpleNamespace(close=lambda: closed.append(1))
    connections = SimpleNamespace(
        _sockets={5600: listener}, _relays={}, pushPortFor={"c1": 5600, "c2": 5601, "lan": 0, "": 0}.get
    )
    desk = video_port_desk.VideoPortDesk(connections, flies, flown=flown)
    desk._look = SimpleNamespace(start=lambda: None)
    desk._sock = SimpleNamespace(
        hasPendingDatagrams=lambda: bool(asked),
        receiveDatagram=lambda size: SimpleNamespace(
            data=lambda data=asked.pop(0): data, senderAddress=lambda: "", senderPort=lambda: 0
        ),
        writeDatagram=lambda data, address, port: said.append(data),
    )
    desk._answer()
    if keeps:
        assert said == [video_port_desk.KEPT + b"5600", video_port_desk.YES] and not closed
    else:
        yes = [video_port_desk.YES] if in_flight or armed else []
        assert said == [video_port_desk.GIVEN + b"5600"] + yes and closed
