"""The video's port held by another program: another one is taken for a new camera, and the journal says it in flight
(virtual camera, 2026-12-28: the station went on without a word, no loss counters, broken pictures not hidden)."""

import os
import socket

import pytest

import flight_recorder
import push_video as pv
import rtp_relay
from test_connections import FakeRelay, push_runtime  # noqa: F401

REAL_PORTS = True


def _hold(where, port):
    """Another program's socket, opened as programs do: nothing exclusive about it."""
    family = socket.AF_INET6 if ":" in where else socket.AF_INET
    sock = socket.socket(family, socket.SOCK_DGRAM)
    if where == "::":
        sock.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 0)
    sock.bind((where, port))
    return sock


def _quiet_base(monkeypatch):
    """Ports nobody uses here, whatever stands on 5600 of this PC; another run of this file at the same time has its own."""
    first = 23600 + os.getpid() % 200 * 20
    base = next(p for p in range(first, first + 1000, 10) if all(pv.video_port_free(p + n) for n in (0, 2, 4)))
    monkeypatch.setattr(pv, "BASE_PORT", base)
    return base


@pytest.mark.parametrize("where", ["0.0.0.0", "127.0.0.1", "::"])
@pytest.mark.parametrize("step", [0, 1])
def test_a_port_another_program_holds_is_not_taken(monkeypatch, where, step):
    base = _quiet_base(monkeypatch)
    assert pv.free_port(set()) == base
    with _hold(where, base + step):  # the second one is camera 2's
        assert pv.free_port(set()) == base + 2
        assert pv.free_port({base + 2}) == base + 4
    assert pv.free_port(set()) == base, "free again"


def test_no_free_port_at_all_still_gives_one(monkeypatch):
    monkeypatch.setattr(pv, "video_port_free", lambda port: False)
    assert pv.free_port({pv.BASE_PORT}) == pv.BASE_PORT + 2


@pytest.fixture
def quiet_base(monkeypatch):
    """Asked for before push_runtime: its camera gets its port already there."""
    return _quiet_base(monkeypatch)


@pytest.fixture
def journal(monkeypatch):
    told = []
    monkeypatch.setattr(
        flight_recorder, "event", lambda kind, text="", ago=0.0, **data: told.append((kind, text, data))
    )
    return told


def _static(rt, relay=FakeRelay):
    rt._relay_factory = relay
    rt.setAddress("c1", "static", "93.170.12.5")
    rt.select("c1", "static")
    return rt.pushPortFor("c1")


def test_a_held_port_is_told_once_a_flight(quiet_base, push_runtime, monkeypatch, journal):  # noqa: F811
    rt = push_runtime
    port = _static(rt)
    rt.push_url_for({"id": "c1"})
    assert journal == [], "a free port is not news"
    rt.resumeListening()
    with _hold("0.0.0.0", port):  # taken after the camera got it: the port stays, the camera and the router know it
        for _ in range(3):  # every reopening of the picture
            assert rt.push_url_for({"id": "c1"})
        assert rt.pushPortFor("c1") == port
        assert [j[0] for j in journal] == ["video-port"]
        assert str(port) in journal[0][1] and journal[0][2]["port"] == port
        rt.resumeListening()  # the flight is over
        rt.push_url_for({"id": "c1"})
        assert len(journal) == 2, "the next flight has its own journal"
    rt.push_url_for({"id": "c1"})
    with _hold("0.0.0.0", port):
        rt.push_url_for({"id": "c1"})
    assert len(journal) == 3, "held again after it was free"


def test_only_camera_2s_port_held_does_not_blame_the_video(quiet_base, push_runtime, monkeypatch, journal):  # noqa: F811
    port = _static(push_runtime)
    with _hold("0.0.0.0", port + 1):
        push_runtime.push_url_for({"id": "c1"})
    assert len(journal) == 1 and "камери 2" in journal[0][1] and str(port + 1) in journal[0][1]


def test_the_stations_own_receivers_are_not_another_program(quiet_base, push_runtime, monkeypatch, journal):  # noqa: F811
    """Opened again: the relay of before and the pre-flight listener hold the port until a moment before."""
    rt = push_runtime
    rt._listen = True
    _static(rt, rtp_relay.RtpRelay)
    rt._sync_listeners()
    assert rt._sockets, "the pre-flight listener stands on the port"
    try:
        for _ in range(3):
            rt.push_url_for({"id": "c1"})
            assert rt.relay_for("c1").alive()
        assert journal == []
    finally:
        rt._stop_relays()


def test_a_relay_that_does_not_start_is_told(quiet_base, push_runtime, monkeypatch, journal):  # noqa: F811
    _static(push_runtime, lambda listen, forward, codec: FakeRelay(listen, forward, codec, starts=False))
    push_runtime.push_url_for({"id": "c1"})
    push_runtime.push_url_for({"id": "c1"})
    assert [j[0] for j in journal] == ["video-port"]


def test_no_port_for_the_player_is_told(quiet_base, push_runtime, monkeypatch, journal):  # noqa: F811
    _static(push_runtime)
    monkeypatch.setattr(pv, "free_loopback_port", lambda: 0)
    assert push_runtime.push_url_for({"id": "c1"})
    assert [j[0] for j in journal] == ["video-port"]


@pytest.mark.skipif(os.name != "nt", reason="Windows' own rules for two sockets on one port")
@pytest.mark.parametrize("where", ["0.0.0.0", "127.0.0.1", "::"])
@pytest.mark.parametrize("mode", ["plain", "SO_REUSEADDR", "SO_EXCLUSIVEADDRUSE"])
def test_nobody_takes_the_port_of_a_running_video(monkeypatch, where, mode):
    """O10: a program started in flight sat down on 0.0.0.0 or 127.0.0.1 beside the relay's «::» and got the packets."""
    base = _quiet_base(monkeypatch)
    relay = rtp_relay.RtpRelay(base, pv.free_loopback_port())
    assert relay.start()
    try:
        for port in (base, base + 1):  # the second one is camera 2's
            family = socket.AF_INET6 if ":" in where else socket.AF_INET
            with socket.socket(family, socket.SOCK_DGRAM) as other:
                if family == socket.AF_INET6:
                    other.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 0)
                if mode != "plain":
                    other.setsockopt(socket.SOL_SOCKET, getattr(socket, mode), 1)
                with pytest.raises(OSError):
                    other.bind((where, port))
    finally:
        relay.stop()


@pytest.mark.parametrize("where", ["0.0.0.0", "127.0.0.1"])
def test_a_port_held_before_the_flight_is_opened_as_before(monkeypatch, where):
    """Somebody already on the port: the video is opened beside him as it always was (the journal tells it)."""
    base = _quiet_base(monkeypatch)
    with _hold(where, base):
        relay = rtp_relay.RtpRelay(base, pv.free_loopback_port())
        opened = relay.start()
        relay.stop()
    assert opened is (os.name == "nt")
