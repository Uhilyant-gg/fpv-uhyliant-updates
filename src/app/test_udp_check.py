"""★8 (owner, 2026-12-05): a real test whether the camera's UDP gets in to this PC, on the ground."""

import socket

import pytest
from PySide6.QtCore import QObject, Signal

import udp_check as uc


def test_probe_command_is_one_packet_to_an_address_only():
    assert uc.probe_command("192.168.1.20", 50123, "ab12") == (
        "printf 'UHUDPab12' | nc -u -w1 192.168.1.20 50123 >/dev/null 2>&1; echo $?"
    )
    with pytest.raises(ValueError):
        uc.probe_command("1.2.3.4; reboot", 1, "x")


def real_send(host, address, port, nonce):
    # What the camera does: one UDP packet with the nonce.
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.sendto(b"UHUDP" + nonce.encode(), (address, port))
    return True


def test_arrived_is_ok():
    assert uc.run_check("127.0.0.1", real_send, source=lambda h: "127.0.0.1") == "ok"


def test_sent_but_not_arrived_is_blocked():
    assert uc.run_check("127.0.0.1", lambda *a: True, source=lambda h: "127.0.0.1", wait_s=0.3) == "blocked"


def test_a_stranger_packet_is_not_the_answer():
    def send(host, address, port, nonce):
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.sendto(b"UHUDPwrong", (address, port))
        return True

    assert uc.run_check("127.0.0.1", send, source=lambda h: "127.0.0.1", wait_s=0.3) == "blocked"


def test_camera_could_not_send_is_unknown():
    assert uc.run_check("127.0.0.1", lambda *a: False, source=lambda h: "127.0.0.1") == "unknown"
    assert uc.run_check("127.0.0.1", real_send, source=lambda h: "") == "unknown"


class Clock:
    now = 1000.0

    def __call__(self):
        return self.now


class Devices:
    activeId = "c1"
    items = [{"id": "c1", "host": "192.168.1.10"}]


class Connections:
    def __init__(self):
        self.statuses = {"c1": {"local": {"state": "available"}}}


class Firewall(QObject):
    changed = Signal()

    def __init__(self):
        super().__init__()
        self.state = "missing"
        self.told = []

    def tested(self, result):
        self.told.append(result)


def runtime(results):
    clock, firewall = Clock(), Firewall()
    asked = []

    def check(host, send):
        asked.append(host)
        return results.pop(0)

    rt = uc.UdpCheck(Devices(), Connections(), send=None, firewall=firewall, check=check, clock=clock, run_async=False)
    return rt, firewall, clock, asked


def test_tested_on_the_ground_and_told_to_the_firewall():
    rt, firewall, clock, asked = runtime(["blocked", "blocked", "ok"])
    rt.tick()
    assert asked == ["192.168.1.10"] and rt.state == "blocked" and firewall.told == ["blocked"]
    clock.now += 30
    rt.tick()
    assert len(asked) == 1, "blocked: again in a minute"
    clock.now += 31
    rt.tick()
    assert len(asked) == 2
    # «Дозволити UDP»: Windows said yes → tested again at once.
    firewall.state = "ok"
    firewall.changed.emit()
    assert len(asked) == 3 and rt.state == "ok" and firewall.told[-1] == "ok"
    clock.now += 300
    rt.tick()
    assert len(asked) == 3, "fine: again in 10 minutes"


def test_never_in_flight_and_only_on_the_local_network():
    rt, firewall, clock, asked = runtime(["ok"])
    rt.setFlying(True)
    rt.tick()
    rt.setFlying(False)
    rt._connections.statuses["c1"]["local"]["state"] = "unavailable"
    rt.tick()
    assert asked == []
