"""«Зв’язок» fixes by itself (owner 2026-12-10, point 2): what triggers each fix, what it never does."""

from types import SimpleNamespace

from PySide6.QtCore import QCoreApplication, QObject, Signal

import link_autofix as la

app = QCoreApplication.instance() or QCoreApplication([])


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


class Firewall:
    def __init__(self, state="ok"):
        self.state = state
        self.asked = 0

    def allow(self):
        self.asked += 1
        self.state = "busy"


class Hub(QObject):
    networkChanged = Signal()

    def __init__(self):
        super().__init__()
        self.calls = []

    def checkReach(self):
        self.calls.append("checkReach")

    def meetTick(self):
        self.calls.append("meetTick")


class Connections:
    def __init__(self, kind):
        self.selected = {"c1": kind}
        self.statuses = {}

    def select(self, *a):  # the pilot's choice: the station must never call it
        raise AssertionError("the connection type was switched")


def make(kind="local", flying=False, **parts):
    clock = Clock()
    events = []
    monitor = SimpleNamespace(lost=False, fps=30)
    flags = {"flying": flying}
    fix = la.LinkAutoFix(
        SimpleNamespace(activeId="c1"),
        Connections(kind),
        monitor,
        flying=lambda: flags["flying"],
        clock=clock,
        wall_clock=lambda: "21:11:05",
        record=lambda kind, text, **data: events.append((kind, text)),
        timer=False,
        **parts,
    )
    return fix, monitor, clock, events, flags


def test_firewall_asked_once_on_the_ground_and_said():
    fw = Firewall("blocked")
    fix, monitor, clock, events, _ = make(firewall=fw)
    fix.tick()
    assert fw.asked == 1 and "адміністратора" in fix.notice
    assert events[-1][0] == "autofix-firewall-try"
    fw.state = "blocked"  # Windows said no / not yet: never asked again this run
    fix.tick()
    fix.tick()
    assert fw.asked == 1
    fw.state = "busy"
    fix.tick()
    fw.state = "ok"
    fix.tick()
    assert fix.fixes[-1]["text"] == "брандмауер Windows тепер пропускає відео по UDP" and fix.notice == ""
    assert events[-1][0] == "autofix-firewall"


def test_firewall_never_asked_in_flight_said_once():
    fw = Firewall("blocked")
    fix, *_, flags = make(flying=True, firewall=fw)
    fix.tick()
    assert fw.asked == 0 and "після польоту" in fix.notice
    flags["flying"] = False
    fw.state = "missing"  # only a missing rule, no real block: no Windows prompt
    fix._notice = ""
    fix.tick()
    assert fw.asked == 0


def test_router_asked_again_while_video_lost_and_port_opened_said():
    reach = SimpleNamespace(network={"state": "no-upnp", "short": "UPnP вимкнено"}, rechecks=0)
    reach.recheck = lambda: setattr(reach, "rechecks", reach.rechecks + 1)
    fix, monitor, clock, events, _ = make(kind="static", reach=reach)
    fix.tick()
    assert reach.rechecks == 0, "video plays: nothing to fix"
    monitor.lost, monitor.fps = True, 0
    fix.tick()
    clock.t += 10
    fix.tick()
    assert reach.rechecks == 1, "≤ once a minute"
    clock.t += la.ROUTER_EVERY_S
    fix.tick()
    assert reach.rechecks == 2
    reach.network = {"state": "open", "short": "порт відкрито (UPnP)"}
    fix.tick()
    assert fix.fixes[-1]["text"] == "роутер відкрив порт для відео (порт відкрито (UPnP))"


def test_router_untouched_for_other_types():
    reach = SimpleNamespace(network={"state": "no-upnp"}, rechecks=0)
    reach.recheck = lambda: setattr(reach, "rechecks", reach.rechecks + 1)
    fix, monitor, *_ = make(kind="local", reach=reach)
    monitor.lost = True
    fix.tick()
    assert reach.rechecks == 0


def test_wireguard_reconnects_and_says_it():
    hub = Hub()
    fix, monitor, clock, events, _ = make(kind="cloud", hub=hub)
    monitor.lost, monitor.fps = True, 0
    fix.tick()
    assert hub.calls == ["checkReach", "meetTick"]
    clock.t += 5
    fix.tick()
    assert len(hub.calls) == 2, "≤ every 30 s"
    monitor.lost, monitor.fps = False, 30
    fix.tick()
    assert fix.fixes[-1]["text"] == "WireGuard перепідключено, відео повернулось"
    assert ("autofix-wireguard", "✓ виправлено: WireGuard перепідключено, відео повернулось") in events


def test_pc_moved_said_when_video_back():
    hub = Hub()
    fix, monitor, clock, events, _ = make(kind="local", hub=hub)
    hub.networkChanged.emit()
    monitor.lost, monitor.fps = True, 0
    fix.tick()
    assert fix.fixes == []
    monitor.lost, monitor.fps = False, 30
    fix.tick()
    assert fix.fixes[-1]["text"].startswith("мережа ПК змінилась")
    # Too late (over a minute): not claimed.
    hub.networkChanged.emit()
    clock.t += la.NETWORK_WAIT_S + 1
    fix.tick()
    assert len(fix.fixes) == 1


def test_camera_found_at_a_new_address_said_once():
    follow = SimpleNamespace(notes={"c1": {"state": "done", "text": "камеру знайдено за новою адресою"}})
    fix, *_ = make(follow=follow)
    fix.tick()
    fix.tick()
    assert [f["text"] for f in fix.fixes] == ["камеру знайдено за новою адресою"]
