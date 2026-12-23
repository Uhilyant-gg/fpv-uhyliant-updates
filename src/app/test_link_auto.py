"""«Авто» in «Зв’язок»: the choice (hysteresis, fail-over), the switch watch, pathEvents and availableKinds."""

import json

import pytest

import connection_profiles as cp
import link_auto as la
from connections_runtime import ConnectionsRuntime
from test_connections import FakeDevices


def av(ms):
    return cp.status_entry("available", ms)


def down():
    return cp.status_entry("unavailable")


# --- the pure choice ------------------------------------------------------------------------------------------


def test_nothing_chosen_takes_the_fastest_at_once():
    state = la.AutoState()
    assert state.decide(0, "", {"local": av(40), "cloud": av(20), "static": down()}) == ("cloud", "first")
    assert state.decide(0, "", {"local": down()}) is None


def test_equal_or_unmeasured_delay_prefers_the_shorter_way():
    assert la.best({"cloud": av(None), "local": av(None)}) == "local"
    assert la.best({"static": av(None), "starlink": av(30)}) == "starlink"


def test_a_lost_kind_fails_over_after_a_few_seconds_only():
    state = la.AutoState()
    statuses = {"local": down(), "cloud": av(50)}
    assert state.decide(0, "local", statuses) is None
    assert state.decide(la.LOST_S - 0.5, "local", statuses) is None
    assert state.decide(la.LOST_S, "local", statuses) == ("cloud", "lost")


def test_a_lost_kind_that_comes_back_resets_the_wait():
    state = la.AutoState()
    assert state.decide(0, "local", {"local": down(), "cloud": av(50)}) is None
    assert state.decide(3, "local", {"local": av(5), "cloud": av(50)}) is None
    assert state.decide(5, "local", {"local": down(), "cloud": av(50)}) is None, "the wait starts again"


def test_lost_video_on_an_answering_kind_fails_over_at_once():
    state = la.AutoState()
    assert state.decide(0, "local", {"local": av(5), "cloud": av(50)}, video_lost=True) == ("cloud", "lost")


def test_nothing_else_available_stays():
    state = la.AutoState()
    assert state.decide(0, "local", {"local": down(), "cloud": down()}) is None
    assert state.decide(100, "local", {"local": down(), "cloud": down()}) is None


def test_clearly_better_only_after_it_stays_better():
    state = la.AutoState()
    statuses = {"cloud": av(80), "local": av(10)}
    assert state.decide(0, "cloud", statuses) is None
    assert state.decide(la.BETTER_STEADY_S - 1, "cloud", statuses) is None
    assert state.decide(la.BETTER_STEADY_S, "cloud", statuses) == ("local", "better")


# The pilot put WireGuard first: only a clearly faster LAN takes over.
CLOUD_FIRST = ("cloud", "local", "starlink", "static")


def test_a_better_spell_broken_once_starts_again():
    state = la.AutoState()
    o = CLOUD_FIRST
    assert state.decide(0, "cloud", {"cloud": av(80), "local": av(10)}, order=o) is None
    assert state.decide(10, "cloud", {"cloud": av(80), "local": av(75)}, order=o) is None, "not better for a moment"
    assert state.decide(20, "cloud", {"cloud": av(80), "local": av(10)}, order=o) is None
    assert state.decide(39, "cloud", {"cloud": av(80), "local": av(10)}, order=o) is None
    assert state.decide(40, "cloud", {"cloud": av(80), "local": av(10)}, order=o) == ("local", "better")


@pytest.mark.parametrize("current,other", [(80, 60), (40, 26)])  # only 25 % lower; 35 % lower but only 14 ms
def test_small_gains_never_switch(current, other):
    state = la.AutoState()
    for t in range(0, 100, 5):
        assert state.decide(t, "cloud", {"cloud": av(current), "local": av(other)}, order=CLOUD_FIRST) is None


def test_a_resting_kind_is_not_taken():
    state = la.AutoState()
    state.rest("cloud", 0)
    assert state.decide(10, "local", {"local": down(), "cloud": av(5)}) is None
    assert state.decide(14, "local", {"local": down(), "cloud": av(5)}) is None
    assert state.decide(la.COOLDOWN_S + 1, "local", {"local": down(), "cloud": av(5)}) == ("cloud", "lost")


# --- the pilot's order and «Дозволено» (the camera ⚙, owner 2026-12-16) -----------------------------------------


def test_the_pilots_order_decides_unless_another_is_clearly_faster():
    assert la.best({"local": av(30), "cloud": av(25)}, ("cloud", "local")) == "cloud"
    assert la.best({"local": av(30), "cloud": av(25)}) == "local", "LAN first by default; 25 vs 30 is no clear gain"
    assert la.best({"local": av(60), "cloud": av(20)}) == "cloud", "clearly faster wins over the order"
    assert la.best({"static": av(None), "starlink": av(None)}, ("static", "starlink", "local", "cloud")) == "static"
    state = la.AutoState()
    assert state.decide(0, "", {"local": av(30), "cloud": av(25)}, order=("cloud", "local")) == ("cloud", "first")


def test_auto_goes_back_to_the_first_kind_when_it_works_again():
    state = la.AutoState()
    statuses = {"cloud": av(30), "local": av(28)}
    assert state.decide(0, "cloud", statuses) is None
    assert state.decide(la.BETTER_STEADY_S, "cloud", statuses) == ("local", "better")
    # And never back the other way: the first kind is not left for a merely equal one.
    state = la.AutoState()
    for t in range(0, 100, 5):
        assert state.decide(t, "local", statuses) is None


def test_a_kind_not_allowed_is_never_taken():
    state = la.AutoState()
    statuses = {"local": av(40), "cloud": av(5), "static": av(10)}
    assert state.decide(0, "", statuses, allowed={"local", "static"}) == ("static", "first")
    assert state.decide(0, "", {"cloud": av(5)}, allowed={"local"}) is None, "nothing allowed works: nothing taken"
    state = la.AutoState()
    for t in range(0, 200, 5):
        assert state.decide(t, "local", statuses, allowed={"local"}) is None, "the faster one is not allowed"


def test_the_current_kind_switched_off_moves_only_when_another_carries():
    state = la.AutoState()
    statuses = {"local": av(5), "cloud": av(50)}
    assert state.decide(0, "local", statuses, allowed={"cloud"}) is None, "the video is not cut at once"
    assert state.decide(la.LOST_S, "local", statuses, allowed={"cloud"}) == ("cloud", "lost")
    state = la.AutoState()
    for t in range(0, 30, 5):
        assert (
            state.decide(t, "local", {"local": av(5), "cloud": down()}, allowed={"cloud"}) is None
        ), "none other: stays"


def test_link_prefs_are_kept_per_camera(tmp_path):
    path = tmp_path / "c-prefs.json"
    prefs = la.LinkPrefs(path)
    assert prefs.order("c1") == list(la.ORDER) and prefs.allowed_set("c1") == set(la.ORDER)
    assert prefs.move("c1", "static", -1) and prefs.order("c1") == ["local", "starlink", "static", "cloud"]
    assert not prefs.move("c1", "local", -1), "the first one has no ↑"
    assert prefs.set_allowed("c1", "local", False) and not prefs.set_allowed("c1", "local", False)
    again = la.LinkPrefs(path)
    assert again.order("c1") == ["local", "starlink", "static", "cloud"] and not again.allowed("c1", "local")
    assert again.order("c2") == list(la.ORDER) and again.allowed("c2", "local"), "another camera keeps the default"
    again.forget("c1")
    assert json.loads(path.read_text()) == {}
    path.write_text('{"c3": {"order": ["cloud", "bogus"], "off": ["x", "static"]}}')
    odd = la.LinkPrefs(path)
    assert odd.order("c3") == ["cloud", "local", "starlink", "static"] and odd.allowed_set("c3") == {
        "local",
        "starlink",
        "cloud",
    }


def test_switch_texts():
    sw = la.Switch("local", "cloud", "auto", "better", 0, "udp://10.47.0.1:5600", "", 0.02)
    sw.sample(0.3)
    assert sw.done_text(2) == "Авто: Локальна → WireGuard без зупинки"
    sw.sample(2.6)
    assert sw.done_text(3) == "Авто: Локальна → WireGuard відео зупинялось 3 с"
    lost = la.Switch("local", "starlink", "manual", "manual", 0, "t", "", 6.0)
    assert lost.done_text(1) == "Вручну: Локальна → IPv6 відео зупинялось 6 с"
    assert sw.failed_text(True) == "Авто: Локальна → WireGuard: відео не пішло, повертаю локальну"


def test_store_remembers_only_auto_off(tmp_path):
    store = la.AutoStore(tmp_path / "c-auto.json")
    assert store.on("c1"), "«Авто» is the default"
    store.set("c1", False)
    assert json.loads((tmp_path / "c-auto.json").read_text()) == {"c1": False}
    assert not la.AutoStore(tmp_path / "c-auto.json").on("c1")
    store.set("c1", True)
    assert la.AutoStore(tmp_path / "c-auto.json").on("c1")


# --- the runtime --------------------------------------------------------------------------------------------------


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


class Hub:
    state = "ready"

    def address_of(self, device_id):
        return "10.47.0.9"

    def own_address(self):
        return "10.47.0.1"


class Relay:
    """The flight's relay: only the age of the newest packet matters here."""

    def __init__(self, clock):
        self.clock = clock
        self.last = None

    def packet(self):
        self.last = self.clock()

    def last_packet_age(self):
        return None if self.last is None else self.clock() - self.last

    def stop(self):
        pass


@pytest.fixture
def rt(tmp_path):
    clock = Clock()
    writes = []

    def setup(host, address, port):
        writes.append((host, address, port))
        return {"state": "configured", "message": ""}

    runtime = ConnectionsRuntime(
        FakeDevices(),
        cp.ConnectionStore(tmp_path / "c.json"),
        prober=lambda host, port: {"192.168.1.10": 5, "10.47.0.9": 60}.get(host),
        run_async=False,
        listen=False,
        clock=clock,
        camera_setup=setup,
        wireguard=Hub(),
        lan_for=lambda host: "192.168.1.2",
        pc_ipv6=lambda: "",
        wall_clock=lambda: "12:05",
    )
    runtime.clock, runtime.writes = clock, writes
    runtime.relay = Relay(clock)
    runtime._relays["c1"] = runtime.relay
    runtime.refresh()
    return runtime


def run_until_switch(rt, limit=60):
    """Seconds pass with the video flowing until «Авто» moves it (the old way's packets stop right then)."""
    before = rt.selected.get("c1")
    for _ in range(limit):
        rt.clock.t += 1
        rt.relay.packet()
        rt.auto_tick()
        if rt.selected.get("c1") != before:
            return
    raise AssertionError("«Авто» never switched")


def test_auto_is_on_by_default_and_a_chip_click_turns_it_off(rt, tmp_path):
    assert rt.autoFor("c1")
    assert rt.select("c1", "cloud")
    assert not rt.autoFor("c1")
    assert json.loads((tmp_path / "c-auto.json").read_text()) == {"c1": False}
    rt.setAuto("c1", True)
    assert rt.autoFor("c1")


def test_manual_choice_is_never_changed_by_auto(rt):
    rt.select("c1", "cloud")
    rt.relay.packet()
    for _ in range(100):
        rt.clock.t += 1
        rt.relay.packet()
        rt.auto_tick()
    assert rt.selected["c1"] == "cloud", "LAN is much faster, but the pilot chose WireGuard"


def test_auto_moves_to_a_clearly_faster_way_and_says_it_went_without_a_stop(rt):
    rt.select("c1", "cloud")
    rt.setAuto("c1", True)
    run_until_switch(rt)
    assert rt.selected["c1"] == "local"
    assert rt.switchingFor("c1") == "local"
    assert rt.writes[-1][1:] == ("192.168.1.2", 5600), "the camera now sends to this PC's LAN address"
    rt.clock.t += 0.5
    rt.relay.packet()
    rt.auto_tick()
    assert rt.switchingFor("c1") == ""
    assert rt.pathEvents[-1] == {"time": "12:05", "text": "Авто: WireGuard → Локальна без зупинки"}
    assert rt.pathEvents[0]["text"].startswith("Вручну: Локальна → WireGuard"), "the pilot's own click is there too"


def test_auto_fails_over_when_the_way_is_lost_and_counts_the_stop(rt):
    rt.select("c1", "local")
    rt.setAuto("c1", True)
    rt.relay.packet()
    rt.auto_tick()
    rt._statuses["c1"]["local"] = down()  # the LAN dropped; the video stops with it
    for _ in range(int(la.LOST_S) + 1):
        rt.clock.t += 1
        rt.auto_tick()
    assert rt.selected["c1"] == "cloud"
    assert rt.writes[-1][1] == "10.47.0.1", "the camera now sends to this station's WireGuard address"
    rt.clock.t += 1
    rt.relay.packet()
    rt.auto_tick()
    assert rt.pathEvents[-1]["text"] == "Авто: Локальна (зник) → WireGuard відео зупинялось 5 с"


def test_a_better_switch_without_video_goes_back_and_rests(rt):
    rt.select("c1", "cloud")
    rt.setAuto("c1", True)
    run_until_switch(rt)
    assert rt.selected["c1"] == "local"
    for _ in range(int(la.SWITCH_TIMEOUT_S) + 2):  # no packet comes the new way
        rt.clock.t += 1
        rt.auto_tick()
    assert rt.selected["c1"] == "cloud"
    assert rt.pathEvents[-1]["text"] == "Авто: WireGuard → Локальна: відео не пішло, повертаю WireGuard"
    kinds = rt.availableKinds("c1")
    assert kinds["local"]["available"] and "Авто спробує знову" in kinds["local"]["reason"]
    rt.relay.packet()
    for _ in range(30):
        rt.clock.t += 1
        rt.relay.packet()
        rt.auto_tick()
    assert rt.selected["c1"] == "cloud", "LAN rests: no flapping"


def test_auto_never_moves_another_stations_camera(rt):
    rt.select("c1", "cloud")
    rt.setAuto("c1", True)
    rt.video_owner = lambda device_id: False
    for _ in range(40):
        rt.clock.t += 1
        rt.relay.packet()
        rt.auto_tick()
    assert rt.selected["c1"] == "cloud"


def test_auto_never_takes_a_kind_the_pilot_did_not_allow(rt, tmp_path):
    assert rt.selected.get("c1") == "local"  # LAN answers (5 ms), WireGuard too (60 ms)
    rt.setAllowed("c1", "local", False)
    assert rt.linkPrefsFor("c1")["allowed"]["local"] is False
    assert rt.availableKinds("c1")["local"]["allowed"] is False
    rt.relay.packet()
    rt.auto_tick()
    assert rt.selected.get("c1") == "local", "the video is never cut at once"
    run_until_switch(rt)
    assert rt.selected.get("c1") == "cloud", "LAN is faster but not allowed"
    for _ in range(60):
        rt.clock.t += 1
        rt.relay.packet()
        rt.auto_tick()
    assert rt.selected.get("c1") == "cloud", "never back to LAN by itself"
    assert json.loads((tmp_path / "c-prefs.json").read_text()) == {"c1": {"order": list(la.ORDER), "off": ["local"]}}


def test_the_order_set_in_the_camera_window_is_what_auto_takes_first(rt):
    rt._statuses["c1"]["local"] = av(30)
    rt._statuses["c1"]["cloud"] = av(25)
    rt.moveKind("c1", "cloud", -1)
    rt.moveKind("c1", "cloud", -1)
    assert rt.linkPrefsFor("c1")["order"][0] == "cloud"
    run_until_switch(rt)
    assert rt.selected.get("c1") == "cloud", "the pilot's first kind, as fast as LAN"


def test_path_events_are_this_flights(rt):
    rt._path_event("Авто: Локальна → WireGuard без зупинки")
    rt.pauseListening()
    assert rt.pathEvents == []


def test_available_kinds_say_why_not(rt):
    rt._statuses["c1"]["local"] = down()
    kinds = rt.availableKinds("c1")
    assert set(kinds) == {"local", "cloud", "static", "starlink"}
    assert kinds["cloud"] == {"available": True, "reason": "", "allowed": True}
    assert kinds["local"] == {"available": False, "reason": "Камера не в цій мережі", "allowed": True}
    assert kinds["starlink"] == {"available": False, "reason": "У камери немає IPv6", "allowed": True}
    assert kinds["static"]["available"] is False and kinds["static"]["reason"]


def test_available_kinds_without_wireguard(tmp_path):
    runtime = ConnectionsRuntime(
        FakeDevices(),
        cp.ConnectionStore(tmp_path / "c.json"),
        prober=lambda host, port: None,
        run_async=False,
        listen=False,
        pc_ipv6=lambda: "2001:db8::5",
    )
    kinds = runtime.availableKinds("c1")
    assert kinds["cloud"]["reason"] == "WireGuard групи не налаштовано"
    assert kinds["starlink"]["reason"] == "У камери немає IPv6"
