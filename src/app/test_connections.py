import json

import pytest
from PySide6.QtCore import Qt, QObject, Signal

import connection_profiles as cp
import connections_runtime as cr
from connections_runtime import ConnectionsRuntime, PRESENCE_WINDOW_S


@pytest.mark.parametrize(
    "kind,value,expected",
    [
        ("static", " 93.170.12.5 ", "93.170.12.5"),
        ("static", "Drone.DDNS.net", "drone.ddns.net"),
        ("starlink", "2001:db8::10", "2001:db8::10"),
        ("starlink", "[2001:0db8:0000::0010]", "2001:db8::10"),
    ],
)
def test_valid_addresses(kind, value, expected):
    assert cp.validate_address(kind, value) == expected


@pytest.mark.parametrize(
    "kind,value",
    [
        ("static", ""),
        ("static", "0.0.0.0"),
        ("static", "127.0.0.1"),
        ("static", "999.1.1.1"),
        ("static", "bad host!"),
        ("starlink", "93.170.12.5"),
        ("starlink", "::1"),
        ("starlink", "not-an-address"),
        ("local", "192.168.1.10"),
    ],
)
def test_invalid_addresses(kind, value):
    with pytest.raises(ValueError):
        cp.validate_address(kind, value)


def test_status_labels_and_fly_rule():
    assert cp.status_entry("available", 12)["label"] == "12 мс"
    assert cp.status_entry("unconfigured")["label"] == "вказати адресу"
    assert cp.status_entry("unsupported")["label"] == "немає сервера"
    statuses = {"local": cp.status_entry("available", 5), "static": cp.status_entry("unavailable")}
    assert cp.can_fly("local", statuses)
    assert not cp.can_fly("static", statuses)
    assert not cp.can_fly("", statuses)
    assert not cp.can_fly("cloud", statuses)


def test_url_host_brackets_ipv6():
    assert cp.url_host("2001:db8::10") == "[2001:db8::10]"
    assert cp.url_host("192.168.1.10") == "192.168.1.10"
    assert cp.url_host("drone.ddns.net") == "drone.ddns.net"


def test_store_ignores_invalid_entries(tmp_path):
    path = tmp_path / "connections.json"
    path.write_text(json.dumps({"c1": {"static": "1.2.3.4", "starlink": "bad"}, "c2": "x", "c3": {"static": "::"}}))
    assert cp.ConnectionStore(path).load() == {"c1": {"static": "1.2.3.4"}}
    assert cp.ConnectionStore(tmp_path / "missing.json").load() == {}


class FakeDevices(QObject):
    changed = Signal()
    streamsChanged = Signal()

    def __init__(self):
        super().__init__()
        self.items = [{"id": "c1", "host": "192.168.1.10", "onboardingState": "ready"}]
        self.streams = [{"device_id": "c1", "enabled": True, "port": 8554}]

    @property
    def homeItems(self):
        return [d for d in self.items if d.get("onboardingState") == "ready"]


class Prober:
    def __init__(self):
        self.reachable = {"192.168.1.10": 4}
        self.calls = []

    def __call__(self, host, port):
        self.calls.append((host, port))
        return self.reachable.get(host)


@pytest.fixture
def runtime(tmp_path):
    prober = Prober()
    rt = ConnectionsRuntime(
        FakeDevices(),
        cp.ConnectionStore(tmp_path / "c.json"),
        prober=prober,
        run_async=False,
        pc_ipv6=lambda: "2001:db8:a::5",
    )
    rt.prober = prober
    return rt


def test_initial_statuses(runtime):
    statuses = runtime.statuses["c1"]
    assert statuses["local"]["state"] == "checking"
    assert statuses["static"]["state"] == "unconfigured"
    assert statuses["starlink"]["state"] == "unconfigured"
    assert statuses["cloud"] == cp.status_entry("unsupported", None, "WireGuard не запущено")
    assert not runtime.canFly("c1"), "nothing is selected yet"


def test_at_start_a_camera_is_neither_online_nor_offline_until_it_is_heard(push_runtime):
    """Owner, 2.1.31: «при запуску всі камери відразу показуються онлайн, хоча не всі насправді онлайн»."""
    rt = push_runtime
    assert rt.presence == {"c1": "checking"}
    rt._prober.reachable = {}
    rt.start()
    assert rt.presence == {"c1": "checking"}, "no answer yet, the window is still open"
    rt.clock.now += PRESENCE_WINDOW_S + 0.1
    assert rt.presence == {"c1": "offline"}
    rt._prober.reachable = {"192.168.1.10": 4}
    rt._knocks._keep_s = 0
    rt.refresh()
    assert rt.presence == {"c1": "online"}
    rt.stop()


def test_the_window_never_ends_before_its_time(push_runtime):
    """An ordinary timer may come 5 % early (Linux): the camera was still «checking» then and stayed so on the screen."""
    timer = push_runtime._window_timer
    assert timer.interval() > PRESENCE_WINDOW_S * 1000 and timer.timerType() == Qt.TimerType.PreciseTimer


def test_a_camera_long_unseen_never_stands_among_the_live_ones_at_the_start(push_runtime):
    """Bench 2.1.46: for the first seconds after a start the retired camera stood before the live one."""
    rt = push_runtime
    rt._devices.items = [
        {"id": "old", "host": "192.168.1.9", "onboardingState": "ready", "lastObservedAt": 1_000_000},
        {"id": "never", "host": "192.168.1.8", "onboardingState": "ready"},
        {"id": "c1", "host": "192.168.1.10", "onboardingState": "ready", "lastObservedAt": 1_900_000},
        {"id": "c2", "host": "192.168.1.11", "onboardingState": "ready", "lastObservedAt": 1_890_000},
    ]
    rt._rebuild()
    assert rt.presence == {"old": "offline", "never": "offline", "c1": "checking", "c2": "checking"}
    rt._prober.reachable["192.168.1.9"] = 5
    rt._knocks._keep_s = 0
    rt.refresh()
    assert rt.presence["old"] == "online", "it answers: at once among the live ones"
    rt._devices.items = [{"id": "c9", "host": "192.168.1.9", "onboardingState": "ready"}]
    rt._rebuild()
    assert rt.presence == {"c9": "checking"}, "the only camera, never seen yet: being checked"


def test_a_real_answer_makes_a_camera_online_at_once_and_its_silence_offline(push_runtime):
    rt = push_runtime
    rt._knocks._keep_s = 0
    rt.start()
    assert rt.presence == {"c1": "online"}
    rt._prober.reachable = {}
    rt.refresh()
    assert rt.presence == {"c1": "offline"}, "it was heard: no second «checking»"
    rt.stop()


def test_video_from_the_camera_is_an_answer_a_port_checked_from_outside_is_not(push_runtime):
    class Reach:
        def verdict(self, device_id):
            return {"outside": "ok"}

        def external_port(self, port):
            return port

    rt = push_runtime
    rt._prober.reachable = {}
    rt.setAddress("c1", "static", "93.170.12.5")
    rt._reach = Reach()
    rt.select("c1", "static")
    rt.clock.now += PRESENCE_WINDOW_S + 0.1
    rt.refresh()
    assert rt.statuses["c1"]["static"]["state"] == "available", "the port is open"
    assert rt.presence == {"c1": "offline"}, "which says nothing about the camera being switched on"
    rt._note_packet(rt.pushPortFor("c1"))
    assert rt.presence == {"c1": "online"}


def test_refresh_knocks_on_ssh_and_chooses_the_answering_connection(runtime):
    assert not runtime.canFly("c1")
    runtime.refresh()
    assert runtime.prober.calls == [("192.168.1.10", 22)], "Uhiles has no RTSP: reachable = its SSH answers"
    assert runtime.statuses["c1"]["local"] == cp.status_entry("available", 4)
    assert runtime.selected == {"c1": "local"}, "the first connection that answers is chosen by itself"
    assert runtime.canFly("c1")


def test_a_connection_chosen_by_the_pilot_is_kept(runtime):
    runtime.select("c1", "starlink")
    runtime.refresh()
    assert runtime.selected == {"c1": "starlink"}


def test_unreachable_selection_cannot_fly(runtime):
    runtime.prober.reachable = {}
    runtime.select("c1", "local")
    assert runtime.statuses["c1"]["local"]["state"] == "unavailable"
    assert not runtime.canFly("c1")


def test_address_types_need_an_address(runtime, tmp_path):
    runtime.select("c1", "starlink")
    assert not runtime.canFly("c1")
    assert not runtime.setAddress("c1", "starlink", "1.2.3.4")
    runtime.prober.reachable["2001:db8::10"] = 61
    assert runtime.setAddress("c1", "starlink", "2001:db8::10")
    assert runtime.statuses["c1"]["starlink"] == cp.status_entry("available", 61)
    assert runtime.canFly("c1")
    assert runtime.addressFor("c1", "starlink") == "2001:db8::10"
    assert json.loads((tmp_path / "c.json").read_text()) == {
        "c1": {"chosen": "starlink", "starlink": "2001:db8::10", "starlinkSource": "manual", "pushPort": 5600}
    }


def test_cloud_cannot_be_used_yet(runtime):
    assert runtime.select("c1", "cloud")
    assert not runtime.canFly("c1")
    assert not runtime.setAddress("c1", "cloud", "1.2.3.4")


def test_video_uses_the_selected_address(runtime):
    device = {"id": "c1", "host": "192.168.1.10"}
    assert runtime.host_for(device) == "192.168.1.10"
    runtime.setAddress("c1", "starlink", "2001:db8::10")
    runtime.select("c1", "starlink")
    assert runtime.host_for(device) == "2001:db8::10"


def test_stale_probe_result_is_ignored(runtime):
    runtime.setAddress("c1", "static", "93.170.12.5")
    runtime._in_flight.add(("c1", "static"))
    runtime._apply_probe("c1", "static", "10.0.0.1", 7)
    assert runtime.statuses["c1"]["static"]["state"] != "available"


def test_only_a_persons_choice_of_a_network_is_counted(runtime):
    runtime.setAuto("c1", False)
    before = runtime.picksFor("c1")
    runtime._selected.clear()
    runtime._probe("c1", "local", force=True)
    assert runtime.selected.get("c1") == "local", "the station took the first network that answers"
    runtime._switch_to("c1", "starlink", "auto", "better")
    assert runtime.picksFor("c1") == before
    runtime.select("c1", "local")
    runtime.select("c1", "local")
    runtime.setAuto("c1", True)
    assert runtime.picksFor("c1") == before + 3
    assert not runtime.select("c1", "radio") and runtime.picksFor("c1") == before + 3


def test_unknown_camera_or_type_is_rejected(runtime):
    assert not runtime.select("nope", "local")
    assert not runtime.select("c1", "radio")


def test_types_for_qml(runtime):
    assert [t["key"] for t in runtime.types] == ["local", "starlink", "static", "cloud"]
    assert [t["label"] for t in runtime.types] == [
        "Локальна мережа",
        "Адреса камери",
        "Адреса станції",
        "Через WireGuard",
    ]
    assert all(t["hint"] for t in runtime.types)
    assert [t["needsAddress"] for t in runtime.types] == [False, True, True, True]


def test_video_runtime_builds_url_from_the_selected_ipv6_address(monkeypatch):
    from video import VideoRuntime

    class Devices:
        activeStreams = [
            {"id": "s1", "device_id": "c1", "enabled": True, "protocol": "rtsp", "port": 554, "path": "stream=0"}
        ]
        items = [{"id": "c1", "host": "192.168.1.10"}]
        videoProfiles = []

    video = VideoRuntime(Devices())
    video.host_resolver = lambda device: "2001:db8::10"
    monkeypatch.setattr(video, "_check_endpoint", lambda: True)
    assert video.prepare("s1")
    assert video.url == "rtsp://[2001:db8::10]:554/stream=0"


def test_clear_address_unselects_and_forgets(runtime, tmp_path):
    runtime.prober.reachable["2001:db8::10"] = 20
    runtime.setAddress("c1", "starlink", "2001:db8::10")
    runtime.select("c1", "starlink")
    assert runtime.canFly("c1")
    runtime.clearAddress("c1", "starlink")
    assert runtime.selected == {}
    assert runtime.statuses["c1"]["starlink"]["state"] == "unconfigured"
    assert json.loads((tmp_path / "c.json").read_text()) == {"c1": {"pushPort": 5600}}, "the video port stays"
    runtime.clearAddress("c1", "static")  # nothing saved: no error


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


@pytest.fixture
def push_runtime(tmp_path):
    clock = Clock()
    results = []

    def binder(port):
        results.append(port)
        return push_runtime.bind_result

    rt = ConnectionsRuntime(
        FakeDevices(),
        cp.ConnectionStore(tmp_path / "c.json"),
        prober=Prober(),
        run_async=False,
        listen=False,
        sdp_folder=tmp_path / "sdp",
        binder=binder,
        clock=clock,
    )
    rt.clock, rt.bind_ports = clock, results
    push_runtime.bind_result = {"state": "ready", "publicIp": "93.170.12.5", "message": "Готово"}
    return rt


def test_static_ip_waits_for_the_camera_to_send_video(push_runtime, tmp_path):
    rt = push_runtime
    assert rt.setAddress("c1", "static", "93.170.12.5")
    assert rt.pushPortFor("c1") == 5600
    assert rt.statuses["c1"]["static"]["label"] == "чекає камеру"
    rt.select("c1", "static")
    assert not rt.canFly("c1")

    rt._note_packet(5600)
    assert rt.statuses["c1"]["static"] == cp.status_entry("available", None, "камера надсилає")
    assert rt.canFly("c1")

    url = rt.push_url_for({"id": "c1"})
    assert url.startswith("file://") and url.endswith("push-c1.sdp")
    assert "m=video 5600 RTP/AVP 97" in (tmp_path / "sdp" / "push-c1.sdp").read_text()
    assert rt.host_for({"id": "c1", "host": "192.168.1.10"}) == "192.168.1.10"

    rt.clock.now += 5
    rt.refresh()
    assert rt.statuses["c1"]["static"]["label"] == "чекає камеру", "no packets for a while"
    assert not rt.canFly("c1")


class _Verdict:
    def __init__(self, verdict):
        self.value = verdict

    def verdict(self, device_id):
        return self.value

    def external_port(self, port):
        return port

    def bind(self, *args, **kwargs):
        return {}


def test_static_is_not_green_from_video_of_another_type(push_runtime):
    """Owner 2026-12-15: video arriving over IPv6 must not light «Адреса станції» on a blocked address."""
    rt = push_runtime
    assert rt.setAddress("c1", "static", "93.170.12.5")
    reach = _Verdict({"level": "bad", "blocked": True, "short": "CGNAT"})
    rt.set_reach(reach)
    rt.select("c1", "starlink")
    rt._note_packet(5600)
    rt._update_push_statuses()
    assert rt.statuses["c1"]["static"]["state"] != "available"

    # The chosen type's own packets count.
    reach.value = {"level": "ok", "blocked": False}
    rt.select("c1", "static")
    rt._note_packet(5600)
    rt._update_push_statuses()
    assert rt.statuses["c1"]["static"]["state"] == "available"

    # Not chosen, no packets, but the outside check proved the port: green.
    rt.select("c1", "local")
    rt.clock.now += 5
    reach.value = {"level": "ok", "blocked": False, "outside": "ok"}
    rt._update_push_statuses()
    assert rt.statuses["c1"]["static"]["state"] == "available"


def test_a_packet_that_changes_nothing_does_not_redraw_the_screen(push_runtime):
    """Stall 1169 ms (bench 2.1.40): the first packet after a flight re-emitted ``changed`` with nothing new."""
    rt = push_runtime
    assert rt.setAddress("c1", "static", "93.170.12.5")
    rt.select("c1", "static")
    emitted = []
    rt.changed.connect(lambda: emitted.append(1))
    rt._note_packet(5600)
    assert rt.statuses["c1"]["static"]["state"] == "available"
    assert emitted, "the chip turned green: the screen is told"

    del emitted[:]
    rt.clock.now += 10  # the flight's relay held the port meanwhile: the next packet counts as the first again
    rt._note_packet(5600)
    assert not emitted


def test_push_url_for_every_choice(push_runtime):
    """Uhiles only pushes its video: the player opens the pushed stream whatever way was chosen."""
    rt = push_runtime
    assert rt.push_url_for({"id": "c1"}).endswith("push-c1.sdp"), "nothing chosen yet"
    rt.setAddress("c1", "static", "93.170.12.5")
    rt.select("c1", "local")
    assert rt.push_url_for({"id": "c1"}).endswith("push-c1.sdp")


def test_push_ports_are_unique_and_saved(tmp_path):
    cp.ConnectionStore(tmp_path / "c.json").save({"other": {"pushPort": 5600}})
    rt = ConnectionsRuntime(
        FakeDevices(), cp.ConnectionStore(tmp_path / "c.json"), prober=Prober(), run_async=False, listen=False
    )
    assert rt.pushPortFor("c1") == 5602, "given at once: every camera pushes"
    assert cp.ConnectionStore(tmp_path / "c.json").load()["c1"]["pushPort"] == 5602


def test_a_lost_camera_gives_up_its_push_port(push_runtime, tmp_path):
    rt = push_runtime
    rt.setAddress("c1", "static", "93.170.12.5")
    assert rt.pushPortFor("c1") == 5600
    assert rt.forget_push_port("c1") == 5600
    assert "pushPort" not in cp.ConnectionStore(tmp_path / "c.json").load()["c1"]
    assert rt.forget_push_port("c1") == 0


def test_bind_this_network_fills_the_static_address(push_runtime):
    rt = push_runtime
    rt.bindThisNetwork("c1")
    assert rt.bind_ports == [5600]
    assert rt.bindStatus["state"] == "ready" and not rt.bindStatus["busy"]
    assert rt.addressFor("c1", "static") == "93.170.12.5"


def test_bind_on_a_grey_network_keeps_the_address_empty(push_runtime):
    rt = push_runtime
    push_runtime_result = {"state": "grey", "publicIp": "93.170.12.5", "message": "сіру"}
    rt._binder = lambda port: push_runtime_result
    rt.bindThisNetwork("c1")
    assert rt.bindStatus["state"] == "grey"
    assert rt.addressFor("c1", "static") == ""


@pytest.fixture
def setup_runtime(tmp_path):
    clock = Clock()
    calls = []
    prober = Prober()

    def camera_setup(host, address, port):
        calls.append((host, address, port))
        return rt.result

    rt = ConnectionsRuntime(
        FakeDevices(),
        cp.ConnectionStore(tmp_path / "c.json"),
        prober=prober,
        run_async=False,
        listen=False,
        sdp_folder=tmp_path / "sdp",
        clock=clock,
        camera_setup=camera_setup,
        lan_for=lambda host: "192.168.1.5",
    )
    rt.clock, rt.calls, rt.store_path, rt.prober = clock, calls, tmp_path / "c.json", prober
    rt.result = {"state": "configured", "message": "ok", "codec": "h264"}
    return rt


def test_camera_is_configured_automatically_when_on_the_local_network(setup_runtime):
    rt = setup_runtime
    rt.refresh()  # the camera answers on the local network: it sends to this PC's address toward it
    assert rt.calls == [("192.168.1.10", "192.168.1.5", 5600)]
    assert rt.cameraSetup["c1"]["state"] == "configured"
    saved = cp.ConnectionStore(rt.store_path).load()["c1"]
    assert saved["pushConfigured"] == "udp://192.168.1.5:5600" and saved["pushCodec"] == "h264"
    rt.clock.now += 61
    rt._note_packet(5600)
    rt.refresh()
    assert len(rt.calls) == 1, "a configured camera whose video arrives is not configured again"


def test_camera_setup_waits_for_the_local_network_and_not_while_flying(setup_runtime):
    rt = setup_runtime
    rt.prober.reachable = {}
    rt.refresh()
    assert rt.calls == [], "camera not on the local network"
    rt.prober.reachable = {"192.168.1.10": 4}
    rt.pauseListening()
    rt._note_packet(5600)  # its video plays (written before)
    rt.refresh()
    assert rt.calls == [], "never while flying with the video arriving"
    rt.resumeListening()
    rt.refresh()
    assert len(rt.calls) == 1


def test_failed_setup_is_retried_later_and_shown_on_the_card(setup_runtime):
    rt = setup_runtime
    rt.result = {"state": "no-access", "message": "пароль"}
    rt.setAddress("c1", "static", "93.170.12.5")
    rt.select("c1", "static")
    rt.refresh()  # the camera answers on the local network: told to send to «Адреса станції»
    assert rt.calls == [("192.168.1.10", "93.170.12.5", 5600)]
    assert rt.statuses["c1"]["static"]["label"] == "станція не може увійти на камеру"
    rt.refresh()
    assert len(rt.calls) == 1, "no immediate retry"
    rt.clock.now += 61
    rt.result = {"state": "configured", "message": "ok", "codec": "h265"}
    rt.refresh()
    assert len(rt.calls) == 2 and rt.cameraSetup["c1"]["state"] == "configured"
    assert rt.statuses["c1"]["static"]["label"] == "чекає камеру"


def test_a_write_that_missed_the_restarting_camera_is_tried_again_within_seconds(setup_runtime):
    # Owner's drone, 2026-12-10: the write fell into the camera's power-off (13:18:14, «unreachable»), the camera
    # answered at 13:18:33, the target was written only at 13:19:15 (the minute's wait of a written target).
    rt = setup_runtime
    rt.result = {"state": "unreachable", "message": "недоступна"}
    rt.refresh()
    assert len(rt.calls) == 1
    rt.result = {"state": "configured", "message": "ok", "codec": "h265"}
    rt.clock.now += 1
    rt.refresh()
    assert len(rt.calls) == 1, "not at every look"
    rt.clock.now += cr.SETUP_UNREACHABLE_RETRY_S
    rt.refresh()
    assert len(rt.calls) == 2 and rt.cameraSetup["c1"]["state"] == "configured"


def test_waybeam_still_starting_is_tried_every_two_seconds_then_the_usual_minute(setup_runtime):
    # Bench 2026-12-11: the first write after the camera's reboot found Waybeam not up yet («код 3»), the next try came
    # ≈60 s later and the picture 73 s after the camera was back. Now: every 2 s for the first 40 s.
    rt = setup_runtime
    rt.result = {"state": "starting", "message": "запускає"}
    rt.refresh()
    assert len(rt.calls) == 1
    rt.clock.now += 1
    rt.refresh()
    assert len(rt.calls) == 1, "not at every look"
    rt.clock.now += cr.SETUP_STARTING_RETRY_S
    rt.refresh()
    assert len(rt.calls) == 2
    for _ in range(int(cr.SETUP_STARTING_FAST_S / cr.SETUP_STARTING_RETRY_S)):
        rt.clock.now += cr.SETUP_STARTING_RETRY_S
        rt.refresh()
    tries = len(rt.calls)
    assert tries >= 15
    rt.clock.now += cr.SETUP_STARTING_RETRY_S * 3
    rt.refresh()
    assert len(rt.calls) == tries, "Waybeam never came up: back to the usual minute"
    rt.clock.now += cr.SETUP_RETRY_S
    rt.result = {"state": "configured", "message": "ok", "codec": "h265"}
    rt.refresh()
    assert len(rt.calls) == tries + 1 and rt.cameraSetup["c1"]["state"] == "configured"


def test_a_camera_another_station_has_is_asked_again_within_seconds_then_every_minute(setup_runtime):
    """After a power-on the agent names the former pilot for its first 20 s; the minute's wait was a minute without video."""
    rt = setup_runtime
    rt._devices.activeId = "c1"  # open in the flight screen
    rt.result = {"state": "foreign", "message": "інша станція"}
    rt.refresh()
    rt.clock.now += 2
    rt.refresh()
    assert len(rt.calls) == 1, "not at every look"
    for _ in range(int(cr.SETUP_STARTING_FAST_S / cr.SETUP_FOREIGN_RETRY_S) + 1):
        rt.clock.now += cr.SETUP_FOREIGN_RETRY_S
        rt.refresh()
    tries = len(rt.calls)
    assert tries >= 7
    rt.clock.now += cr.SETUP_FOREIGN_RETRY_S * 3
    rt.refresh()
    assert len(rt.calls) == tries, "the camera of a flying station is not logged into every 5 s for ever"
    rt.takeVideo("c1")  # this station became the pilot; the camera's note still names the former one
    assert len(rt.calls) == tries + 1
    rt.result = {"state": "configured", "message": "ok", "codec": "h265"}
    rt.clock.now += cr.SETUP_FOREIGN_RETRY_S + 0.1
    rt.refresh()
    assert len(rt.calls) == tries + 2 and rt.cameraSetup["c1"]["state"] == "configured"


def test_on_the_home_screen_a_refused_camera_is_not_logged_into_every_5_s(setup_runtime, monkeypatch):
    """Bench 2.1.54-rc14: another station flies it, each look of this one is a login the pilot's video pays for."""
    import camera_journal

    rt = setup_runtime
    rt.result = {"state": "foreign", "message": "інша станція"}
    rt.refresh()
    for _ in range(10):
        rt.clock.now += cr.SETUP_FOREIGN_RETRY_S
        rt.refresh()
    assert len(rt.calls) == 1
    rt._devices.activeId = "c1"  # opened here: it cannot wait for the minute to pass
    rt.auto_tick()
    assert len(rt.calls) == 2
    rt.auto_tick()
    assert len(rt.calls) == 2
    rt.clock.now += cr.SETUP_FOREIGN_RETRY_S
    rt.refresh()
    assert len(rt.calls) == 3
    rt._devices.activeId = ""
    monkeypatch.setattr(camera_journal, "device_agent_alive", lambda d: True)
    monkeypatch.setattr(camera_journal, "device_up_for", lambda d, s: s < 15)
    rt.clock.now += cr.SETUP_FOREIGN_RETRY_S
    rt.refresh()
    assert len(rt.calls) == 4, "just powered on: its agent names the former pilot for some seconds"


def test_a_camera_left_alone_gets_its_address_as_soon_as_it_is_free(setup_runtime):
    rt = setup_runtime
    looks, alone = [], [True]
    rt._camera_inspect = lambda host: looks.append(host) or {"state": "failed"}
    rt.leave_alone = lambda device_id: alone[0]
    for _ in range(4):
        rt.refresh()
        rt.auto_tick()
        rt.clock.now += 5
    assert rt.calls == [] and looks == []
    alone[0] = False
    rt.auto_tick()
    assert len(rt.calls) == 1, "at the next look (0.5 s), not at the 5 s round"
    rt.refresh()
    assert len(looks) == 1


def test_who_flies_is_asked_only_when_the_station_has_something_to_log_in_for(setup_runtime):
    """The question may cost the camera a login of its own: at home it must not become one every 30 s (PR 1089)."""
    rt = setup_runtime
    looks, asked = [], []
    rt._camera_inspect = lambda host: looks.append(host) or {"state": "failed"}
    rt.leave_alone = lambda device_id: bool(asked.append(device_id))
    rt.refresh()
    done = (len(rt.calls), len(looks))
    assert done == (1, 1) and len(asked) == 2
    for _ in range(4):
        rt.clock.now += 1
        rt._note_packet(5600)
        rt.auto_tick()
    assert (len(rt.calls), len(looks)) == done and len(asked) == 2, "nothing is due: nobody is asked"


def test_an_address_that_waits_is_looked_at_without_asking_the_camera(setup_runtime):
    """Review of PR 1089: looked at every 0.5 s, it renewed the question for the whole flight of another station."""
    rt = setup_runtime
    asked, known = [], ["flown"]
    rt.leave_alone = lambda device_id: bool(asked.append(device_id)) or known[0] != "free"
    rt.flown_by_other = lambda device_id: known[0] == "flown"
    rt.being_asked = lambda device_id: known[0] == "asked"
    rt.refresh()
    before = len(asked)
    assert before and rt.calls == [] and rt._left_alone == {"c1"}
    for known[0] in ("flown", "asked"):
        for _ in range(50):
            rt._look_again()
    assert len(asked) == before
    known[0] = "free"
    rt._look_again()
    assert len(asked) == before + 1 and len(rt.calls) == 1


def test_a_viewer_who_opens_a_flown_camera_does_not_log_in_for_its_video(setup_runtime):
    rt = setup_runtime
    flown = [True]
    rt.listed_elsewhere = lambda device_id: flown[0]
    rt.leave_alone = lambda device_id: rt._devices.activeId != device_id
    rt._devices.activeId = ""
    rt.refresh()
    rt._devices.activeId = "c1"
    rt.auto_tick()
    rt.refresh()
    assert rt.calls == []
    rt.takeVideo("c1")
    assert len(rt.calls) == 1, "this station became the pilot: the group's list is late"
    rt._setup.clear()
    flown[0] = False
    rt.auto_tick()
    assert len(rt.calls) == 2


def test_starting_is_shown_as_waiting_not_as_a_failure(setup_runtime):
    rt = setup_runtime
    rt.result = {"state": "starting", "message": "запускає"}
    rt.setAddress("c1", "static", "93.170.12.5")
    rt.select("c1", "static")
    rt.refresh()
    assert rt.statuses["c1"]["static"]["label"] == "камера запускає відео"


def test_a_camera_that_restarted_since_the_write_gets_its_target_at_once(setup_runtime):
    import camera_journal

    rt = setup_runtime
    rt.refresh()
    assert len(rt.calls) == 1
    rt.clock.now += 10  # the camera's power went off and on: no video, its agent answers with uptime 4 s
    camera_journal.clear()
    try:
        camera_journal.heard("192.168.1.10", agent=True, state={"uptimeS": 4}, device="c1")
        rt.refresh()
        assert len(rt.calls) == 2, "the camera forgot the target at power-off: written again now, not in a minute"
        camera_journal.heard("192.168.1.10", agent=True, state={"uptimeS": 3600}, device="c1")
        rt.clock.now += 10
        rt.refresh()
        assert len(rt.calls) == 2, "a camera up since the write: the usual minute"
    finally:
        camera_journal.clear()


def test_retry_runs_at_once_after_a_new_password(setup_runtime):
    rt = setup_runtime
    rt.refresh()
    rt.result = {"state": "no-access", "message": "пароль"}
    rt.setAddress("c1", "static", "93.170.12.5")
    rt.result = {"state": "configured", "message": "ok", "codec": "h265"}
    rt.retryCameraSetup("c1")
    assert len(rt.calls) == 2 and rt.cameraSetup["c1"]["state"] == "configured"


def test_payload_type_is_learnt_from_packets(setup_runtime, tmp_path):
    rt = setup_runtime
    rt.setAddress("c1", "static", "93.170.12.5")
    rt.select("c1", "static")
    rt._note_packet(5600, payload=96)
    assert cp.ConnectionStore(rt.store_path).load()["c1"]["pushPayload"] == 96
    rt.push_url_for({"id": "c1"})
    assert "m=video 5600 RTP/AVP 96" in (tmp_path / "sdp" / "push-c1.sdp").read_text()


def test_grey_address_is_shown_on_the_card(setup_runtime):
    rt = setup_runtime
    rt._binder = lambda port: {"state": "grey", "message": "сіра"}
    rt.setAddress("c1", "static", "93.170.12.5")
    rt.bindThisNetwork("c1")
    assert rt.statuses["c1"]["static"]["label"] == "сіра адреса"


FACTS = {
    "state": "read",
    "ipv6": ["2a0d:3344:1:2::10"],
    "flashMb": 16,
    "freeKb": 7120,
    "firmware": "Uhiles",
    "variant": "uhyliant",
    "version": "0.2.6",
}


@pytest.fixture
def inspect_runtime(tmp_path):
    clock = Clock()
    calls = []
    prober = Prober()

    def inspect(host):
        calls.append(host)
        return rt.facts

    rt = ConnectionsRuntime(
        FakeDevices(),
        cp.ConnectionStore(tmp_path / "c.json"),
        prober=prober,
        run_async=False,
        listen=False,
        clock=clock,
        camera_inspect=inspect,
    )
    rt.clock, rt.calls, rt.prober, rt.facts, rt.store_path = clock, calls, prober, dict(FACTS), tmp_path / "c.json"
    return rt


def test_facts_are_read_from_the_camera_on_the_local_network(inspect_runtime):
    rt = inspect_runtime
    rt.refresh()
    assert rt.calls == ["192.168.1.10"]
    assert rt.cameraFacts["c1"]["summary"].startswith("Uhiles 0.2.6 · флеш 16 МБ")
    assert rt.addressFor("c1", "starlink") == "2a0d:3344:1:2::10", "the camera's own IPv6, read wherever it answers"
    rt.refresh()
    assert len(rt.calls) == 1, "not twice within the same periodic check"
    rt.clock.now += 5
    rt.refresh()
    assert len(rt.calls) == 2, "read again on the next 5-second check"


def test_the_firmware_read_on_the_camera_goes_into_its_record(inspect_runtime):
    # Bench 2.1.45: the reports named the firmware of the last search (2.1.28), not the one that runs.
    rt, noted = inspect_runtime, []
    rt._devices.note_firmware = lambda did, name: noted.append((did, name))
    rt.refresh()
    assert noted == [("c1", "Uhiles 0.2.6")]


def test_not_read_while_flying_or_when_unreachable(inspect_runtime):
    rt = inspect_runtime
    rt.prober.reachable = {}
    rt.refresh()
    assert rt.calls == []
    rt.prober.reachable = {"192.168.1.10": 4}
    rt._addresses["c1"]["facts"] = {"firmware": "Uhiles", "variant": "uhyliant", "version": "0.2.6"}
    rt.pauseListening()
    rt.refresh()
    assert rt.calls == [], "known already: nothing is read while flying"


def test_failed_read_is_retried_after_a_minute(inspect_runtime):
    rt = inspect_runtime
    rt.facts = {"state": "no-access"}
    rt.refresh()
    rt.refresh()
    assert len(rt.calls) == 1
    rt.clock.now += 61
    rt.facts = dict(FACTS)
    rt.refresh()
    assert len(rt.calls) == 2 and rt.cameraFacts["c1"]["summary"].startswith("Uhiles")


def test_camera_is_read_as_soon_as_it_answers(inspect_runtime):
    rt = inspect_runtime
    rt.select("c1", "local")  # the probe answers right away (synchronous in tests)
    assert rt.calls == ["192.168.1.10"], "no need to wait for the next periodic check"


def test_flight_closes_camera_sessions_and_stops_reading(inspect_runtime):
    rt = inspect_runtime
    closed = []
    rt._camera_inspect_close = lambda: closed.append(True)
    rt.refresh()
    assert len(rt.calls) == 1
    rt.pauseListening()
    assert closed == [True], "sessions are closed before the flight"
    for _ in range(5):
        rt.clock.now += 5
        rt.refresh()
    assert len(rt.calls) == 1, "nothing is read from the camera in flight"
    rt.resumeListening()
    rt.clock.now += 5
    rt.refresh()
    assert len(rt.calls) == 2


def test_our_firmware_is_read_once_while_its_video_plays(inspect_runtime):
    """Our firmware's video is always pushed (paused from the start): its version is still read, once."""
    rt = inspect_runtime
    closed = []
    rt._camera_inspect_close = lambda: closed.append(True)
    rt._devices.items[0]["openipcIdentity"] = {"prepared": {"ours": True}}
    rt.prober.reachable = {"192.168.1.10": 4}
    rt.facts = dict(FACTS, variant="OpenIPC-old")  # kept from the official firmware: not ours, read again
    rt._apply_inspect("c1", "local", {"state": "read", **rt.facts})
    rt._rebuild()
    rt.pauseListening()
    closed.clear()
    rt.clock.now += 5
    rt.facts = dict(FACTS, firmware="Uhiles", variant="uhyliant", version="0.2.0-a1261e7")
    rt.refresh()
    assert len(rt.calls) == 1 and closed == [True], "read once, the session closed after it"
    assert rt.cameraFacts["c1"]["summary"].startswith("Uhiles 0.2.0-a1261e7")
    rt.clock.now += 5
    rt.refresh()
    assert len(rt.calls) == 1, "known now: left alone while the video plays"


class FakeRelay:
    made = []

    def __init__(self, listen, forward, codec="h265", starts=True):
        self.listen, self.forward, self.starts, self.codec = listen, forward, starts, codec
        self.stopped = False
        FakeRelay.made.append(self)

    def start(self):
        return self.starts

    def stop(self):
        self.stopped = True

    def window(self):
        return {"packets": 30, "lossPct": 0.0}

    age = None

    def last_packet_age(self):
        return self.age


def test_pushed_video_goes_through_the_station_relay(push_runtime, tmp_path):
    rt = push_runtime
    FakeRelay.made = []
    rt._relay_factory = FakeRelay
    rt.setAddress("c1", "static", "93.170.12.5")
    rt.select("c1", "static")
    rt.push_url_for({"id": "c1"})
    relay = FakeRelay.made[0]
    assert relay.listen == 5600 and relay.forward != 5600 and relay.forward % 2 == 0
    assert relay.codec == "h265", "the relay knows the codec to find full frames"
    assert f"m=video {relay.forward} RTP/AVP" in (tmp_path / "sdp" / "push-c1.sdp").read_text()
    assert rt.relay_window("c1") == {"packets": 30, "lossPct": 0.0}
    rt.push_url_for({"id": "c1"})
    assert relay.stopped and len(FakeRelay.made) == 2, "a new flight replaces the old relay"
    rt.resumeListening()
    assert FakeRelay.made[1].stopped and rt.relay_window("c1") is None, "leaving the flight frees the port"


def test_without_the_relay_the_player_gets_the_push_port(push_runtime, tmp_path):
    rt = push_runtime
    rt._relay_factory = lambda listen, forward, codec: FakeRelay(listen, forward, codec, starts=False)
    rt.setAddress("c1", "static", "93.170.12.5")
    rt.select("c1", "static")
    rt.push_url_for({"id": "c1"})
    assert "m=video 5600 RTP/AVP" in (tmp_path / "sdp" / "push-c1.sdp").read_text()
    assert rt.relay_window("c1") is None


def test_a_flight_is_over_the_tunnel_by_its_video_or_its_control(runtime, monkeypatch):
    assert runtime.over_tunnel("c1") is None, "nothing checked yet"
    runtime.refresh()
    assert runtime.over_tunnel("c1") is False
    monkeypatch.setitem(runtime._selected, "c1", "cloud")  # the agent went over to the quicker LAN, the video did not
    assert runtime.control_host("c1") == "192.168.1.10" and runtime.over_tunnel("c1") is True
    monkeypatch.setitem(runtime._selected, "c1", "local")
    monkeypatch.setattr(runtime, "control_host", lambda device_id: "10.64.3.4")
    assert runtime.over_tunnel("c1") is True
    outside = {}
    for kind in ("local", "cloud", "static", "starlink"):
        monkeypatch.setitem(runtime._selected, "c1", kind)
        outside[kind] = runtime.video_outside("c1")
    assert outside == {"local": False, "cloud": False, "static": True, "starlink": True}


def test_only_a_fresh_answer_says_that_a_camera_is_heard_outside_the_tunnel(runtime, monkeypatch):
    runtime.refresh()
    monkeypatch.setitem(runtime._selected, "c1", "local")
    assert runtime.over_tunnel("c1") is False and not runtime.heard_outside("c1"), "a check is no answer"
    runtime.note_agent_path("c1", "192.168.1.10")
    assert not runtime.heard_outside("c1"), "the camera's call alone may come over a way that carries no commands"
    runtime.note_agent_path("c1", "192.168.1.10")
    assert runtime.heard_outside("c1")
    monkeypatch.setitem(runtime._selected, "c1", "cloud")
    assert not runtime.heard_outside("c1"), "its video is in the tunnel"
    monkeypatch.setitem(runtime._selected, "c1", "local")
    for _ in range(2):
        runtime.note_agent_path("c1", "10.64.3.4")
    assert not runtime.heard_outside("c1")
    monkeypatch.setitem(runtime._agent_answered, "c1", ("192.168.1.10", -1e9))
    assert not runtime.heard_outside("c1")


def test_control_host_reaches_the_camera_by_any_working_way(runtime):
    assert runtime.control_host("c1") == "", "nothing checked yet"
    runtime.refresh()
    assert runtime.control_host("c1") == "192.168.1.10"
    runtime.setAddress("c1", "static", "93.170.12.5")
    runtime.select("c1", "static")
    assert runtime.control_host("c1") == "192.168.1.10", "never over the station's public address"


def test_pushed_video_is_not_copied_for_a_broadcast(push_runtime, tmp_path):
    """The broadcast encodes the player's frames; the relay never copies packets for it."""
    rt = push_runtime
    FakeRelay.made = []
    rt._relay_factory = FakeRelay
    rt.setAddress("c1", "static", "93.170.12.5")
    rt.select("c1", "static")
    rt.push_url_for({"id": "c1"})
    relay = FakeRelay.made[0]
    assert getattr(relay, "on_packet", None) is None
    assert not hasattr(rt, "pushPacket")
    rt._addresses["c1"]["pushCodec"] = "h264"
    assert rt.pushCodecFor("c1") == "h264"
    assert rt.pushCodecFor("c2") == ""


def test_store_keeps_the_cameras_facts_and_group_sources(tmp_path):
    from connection_profiles import ConnectionStore

    store = ConnectionStore(tmp_path / "c.json")
    store.save(
        {
            "c1": {
                "starlink": "2001:db8::10",
                "starlinkSource": "group",
                "facts": {"variant": "uhyliant", "version": "0.2.6", "junk": 1},
            }
        }
    )
    loaded = store.load()["c1"]
    assert loaded["facts"] == {"variant": "uhyliant", "version": "0.2.6"}
    assert loaded["starlinkSource"] == "group" and "ztSource" not in loaded


def test_a_camera_that_forgot_the_station_is_set_up_again(tmp_path):
    """camera_guard makes the camera forget the station's address at power-on; the station writes it again."""
    clock, prober, setups = Clock(), Prober(), []
    rt = ConnectionsRuntime(
        FakeDevices(),
        cp.ConnectionStore(tmp_path / "c.json"),
        prober=prober,
        run_async=False,
        listen=False,
        sdp_folder=tmp_path / "sdp",
        clock=clock,
        camera_inspect=lambda host: rt.facts,
        camera_setup=lambda host, address, port: setups.append(host) or {"state": "configured", "codec": "h265"},
        lan_for=lambda host: "192.168.1.5",
    )
    rt.facts = dict(FACTS, push="udp://192.168.1.5:5600")
    prober.reachable = {"192.168.1.10": 4}
    rt.refresh()
    assert setups == ["192.168.1.10"]
    clock.now += 61
    rt._note_packet(5600)
    rt.refresh()
    assert setups == ["192.168.1.10"], "the camera holds it and its video arrives: nothing to do"

    rt.facts = dict(FACTS, push="")  # the camera was switched off and on
    clock.now += 5
    rt._note_packet(5600)
    rt.refresh()
    assert setups == ["192.168.1.10"] * 2, "written again at once"


def test_ipv6_line_uses_the_cameras_addresses_read_by_inspect(tmp_path):
    seen = []
    rt = ConnectionsRuntime(
        FakeDevices(),
        cp.ConnectionStore(tmp_path / "c.json"),
        prober=Prober(),
        run_async=False,
        ipv6_check=lambda camera: seen.append(camera) or {"state": "ready", "text": "ok"},
    )
    rt.checkIpv6("c1")
    assert seen == [None], "not read yet"
    rt._addresses.setdefault("c1", {})["facts"] = {"ipv6": ["2a0d::5"]}
    rt.checkIpv6("c1")
    assert seen[-1] == ["2a0d::5"] and rt.ipv6["c1"]["text"] == "ok"


# --- ★2 (owner, 2026-12-05): «Адреса станції» follows the PC's own address -------------------------------------
@pytest.fixture
def watch_runtime(tmp_path):
    clock = Clock()
    calls, binds = [], []
    net = {"lan": "192.168.1.20", "public": "93.170.12.5"}

    def camera_setup(host, address, port):
        calls.append((host, address, port))
        return {"state": "configured", "message": "ok", "codec": "h265"}

    def binder(port):
        binds.append(port)
        state = "ready" if net["public"] else "no-internet"
        return {"state": state, "publicIp": net["public"], "lanIp": net["lan"], "message": "Не вдалося"}

    prober = Prober()
    rt = ConnectionsRuntime(
        FakeDevices(),
        cp.ConnectionStore(tmp_path / "c.json"),
        prober=prober,
        run_async=False,
        listen=False,
        sdp_folder=tmp_path / "sdp",
        clock=clock,
        binder=binder,
        camera_setup=camera_setup,
        address_watch=(lambda: net["lan"], lambda: net["public"]),
        wall_clock=lambda: "20:41",
        lan_for=lambda host: "192.168.1.5",
    )
    rt.clock, rt.calls, rt.binds, rt.net, rt.store_path, rt.prober = (
        clock,
        calls,
        binds,
        net,
        tmp_path / "c.json",
        prober,
    )
    rt.refresh()  # the camera answers on the local network
    rt.bindThisNetwork("c1")  # the station's own «визначити»
    rt.select("c1", "static")
    return rt


def test_bound_address_is_the_stations_own(watch_runtime):
    rt = watch_runtime
    saved = cp.ConnectionStore(rt.store_path).load()["c1"]
    assert saved["static"] == "93.170.12.5" and saved["staticSource"] == "station" and saved["lanIp"] == "192.168.1.20"
    assert rt.calls == [
        ("192.168.1.10", "192.168.1.5", 5600),
        ("192.168.1.10", "93.170.12.5", 5600),
    ], "LAN, then chosen"
    assert rt.addressNotes == {}


def test_new_public_address_rebinds_and_rewrites_the_camera_even_in_flight(watch_runtime):
    rt = watch_runtime
    rt.pauseListening()  # flying
    rt.net["public"] = "93.170.99.1"
    rt.clock.now += 61
    rt._note_packet(5600)  # its video still arrives: only the address change may touch the camera
    rt.refresh()
    assert len(rt.binds) == 2, "the router is set up again for the new address"
    assert rt.addressFor("c1", "static") == "93.170.99.1"
    assert rt.calls[-1] == ("192.168.1.10", "93.170.99.1", 5600), "the camera is told the new address in flight too"
    assert rt.addressNotes["c1"] == {
        "state": "done",
        "text": "о 20:41 камеру переналаштовано на нову адресу ПК",
        "at": rt.clock.now,
    }
    rt.clock.now += 5
    rt._note_packet(5600)
    rt.refresh()
    assert len(rt.binds) == 2 and len(rt.calls) == 3, "once"
    rt.clock.now += 601
    rt.refresh()
    assert rt.addressNotes == {}, "a done note goes after 10 minutes"


def test_public_address_is_asked_once_a_minute(watch_runtime):
    rt = watch_runtime
    asked = []
    lan, _ = rt._address_watch
    rt._address_watch = (lan, lambda: asked.append(1) or rt.net["public"])
    for _ in range(5):
        rt.clock.now += 5
        rt.refresh()
    assert asked == [], "asked when «Адреса станції» was chosen (the fixture), not again within the minute"
    rt.clock.now += 60
    rt.refresh()
    assert asked == [1]
    rt.clock.now += 5
    rt.refresh()
    assert asked == [1]


def test_new_lan_address_only_moves_the_router_forward(watch_runtime):
    rt = watch_runtime
    calls = len(rt.calls)
    rt.net["lan"] = "192.168.1.33"
    rt.refresh()
    assert len(rt.binds) == 2 and len(rt.calls) == calls, "same public address: the camera is not touched"
    assert cp.ConnectionStore(rt.store_path).load()["c1"]["lanIp"] == "192.168.1.33"
    note = rt.addressNotes["c1"]
    assert note["state"] == "done" and "роутер знову пересилає відео" in note["text"]


def test_typed_address_is_only_warned_about(watch_runtime):
    rt = watch_runtime
    rt.setAddress("c1", "static", "93.170.12.5")  # typed by the pilot
    rt.net["public"] = "93.170.99.1"
    rt.clock.now += 61
    rt.refresh()
    assert len(rt.binds) == 1 and rt.addressFor("c1", "static") == "93.170.12.5"
    assert rt.addressNotes["c1"]["state"] == "failed" and "вписано вручну" in rt.addressNotes["c1"]["text"]


def test_no_internet_is_not_an_address_change(watch_runtime):
    rt = watch_runtime
    rt.net["public"] = ""
    rt.clock.now += 61
    rt.refresh()
    assert len(rt.binds) == 1 and rt.addressNotes == {}


def test_unreachable_camera_is_said(watch_runtime):
    rt = watch_runtime
    rt.prober.reachable = {}
    rt.clock.now += 61
    rt.refresh()  # the camera is gone from the local network
    rt.net["public"] = "93.170.99.1"
    rt.clock.now += 61
    rt.refresh()
    assert rt.addressNotes["c1"]["state"] == "failed" and "немає шляху" in rt.addressNotes["c1"]["text"]


def test_nothing_is_watched_without_the_watch(setup_runtime):
    rt = setup_runtime
    rt.refresh()
    rt.setAddress("c1", "static", "93.170.12.5")
    rt.refresh()
    assert rt.addressNotes == {}


def test_known_ircut_pins_survive_a_read_without_them(runtime):
    """Read on the official firmware, kept after the camera got ours (no majestic to read them from)."""
    runtime._statuses["c1"] = runtime._statuses.get("c1", {})
    runtime._apply_inspect("c1", "local", {"state": "read", "ircutPins": [78, 79]})
    runtime._apply_inspect("c1", "local", {"state": "read", "ircutPins": []})
    assert runtime.factsFor("c1")["ircutPins"] == [78, 79]


def test_our_firmware_on_the_lan_pushes_its_video_to_this_pc(tmp_path):
    """Our own firmware has no RTSP: on the LAN the station points the camera at its own address toward it."""
    calls, prober = [], Prober()
    devices = FakeDevices()
    devices.items[0]["openipcIdentity"] = {"prepared": {"ours": True}}
    rt = ConnectionsRuntime(
        devices,
        cp.ConnectionStore(tmp_path / "c.json"),
        prober=prober,
        run_async=False,
        listen=False,
        sdp_folder=tmp_path / "sdp",
        clock=Clock(),
        camera_setup=lambda host, address, port: calls.append((host, address, port))
        or {"state": "configured", "target": f"udp://{address}:{port}", "codec": ""},
        lan_for=lambda host: "192.168.1.5" if host == "192.168.1.10" else "",
    )
    statuses = rt.statuses["c1"]
    assert statuses["cloud"]["state"] == "unsupported"
    assert statuses["starlink"]["state"] == "unconfigured", "«IPv6»: shown, not chosen while the camera has none"
    rt.refresh()
    assert prober.calls == [("192.168.1.10", 22)], "reachable = its SSH answers (no RTSP)"
    port = rt.pushPortFor("c1")
    assert port and calls == [("192.168.1.10", "192.168.1.5", port)]
    assert rt.push_url_for(devices.items[0]).endswith(".sdp"), "the player opens the pushed video"
    rt.refresh()
    assert len(calls) == 1, "configured once"


def test_lan_toward_names_this_pc_or_nothing():
    from connections_runtime import lan_toward

    assert lan_toward("127.0.0.1") == "127.0.0.1"
    assert lan_toward("not a host") == ""


class FakeHub:
    def __init__(self, addresses, own="10.47.0.1"):
        self.addresses = addresses
        self.state = "ready"
        self.own = own

    def address_of(self, device_id):
        return self.addresses.get(device_id, "")

    def own_address(self):
        return self.own


def test_our_firmware_over_wireguard_reaches_the_camera_in_the_tunnel(tmp_path):
    """«Через WireGuard» = the camera's tunnel address; its video goes to the hub's."""
    calls, prober = [], Prober()
    prober.reachable = {"10.47.1.0": 40}
    devices = FakeDevices()
    devices.items[0]["openipcIdentity"] = {"prepared": {"ours": True}}
    hub = FakeHub({})
    rt = ConnectionsRuntime(
        devices,
        cp.ConnectionStore(tmp_path / "c.json"),
        prober=prober,
        run_async=False,
        listen=False,
        sdp_folder=tmp_path / "sdp",
        clock=Clock(),
        camera_setup=lambda host, address, port: calls.append((host, address, port))
        or {"state": "configured", "target": f"udp://{address}:{port}", "codec": ""},
        lan_for=lambda host: "",
        wireguard=hub,
    )
    assert rt.statuses["c1"]["cloud"]["state"] == "unconfigured"
    assert rt.statuses["c1"]["cloud"]["label"] == "WireGuard: камеру ще не підготовлено"
    assert rt.labelFor("c1", "cloud") == "Через WireGuard" and rt.wireguardFor("c1")
    hub.addresses["c1"] = "10.47.1.0"
    rt._rebuild()
    assert rt.select("c1", "cloud")
    assert ("10.47.1.0", 22) in prober.calls and rt.statuses["c1"]["cloud"]["state"] == "available"
    assert rt.control_host("c1") == "10.47.1.0"
    port = rt.pushPortFor("c1")
    assert calls == [("10.47.1.0", "10.47.0.1", port)], "the camera sends to the hub's tunnel address"
    assert rt.push_url_for(devices.items[0]).endswith(".sdp")


def test_member_station_gets_its_cameras_video_at_its_own_tunnel_address(tmp_path):
    """A group member's station: the camera (on the group server's hub) sends to the member's own tunnel address."""
    calls, prober = [], Prober()
    prober.reachable = {"10.47.1.4": 40}
    devices = FakeDevices()
    devices.items[0]["openipcIdentity"] = {"prepared": {"ours": True}}
    hub = FakeHub({"c1": "10.47.1.4"}, own="10.47.0.2")
    rt = ConnectionsRuntime(
        devices,
        cp.ConnectionStore(tmp_path / "c.json"),
        prober=prober,
        run_async=False,
        listen=False,
        sdp_folder=tmp_path / "sdp",
        clock=Clock(),
        camera_setup=lambda host, address, port: calls.append((host, address, port))
        or {"state": "configured", "target": f"udp://{address}:{port}", "codec": ""},
        lan_for=lambda host: "",
        wireguard=hub,
    )
    assert rt.select("c1", "cloud")
    assert calls == [("10.47.1.4", "10.47.0.2", rt.pushPortFor("c1"))]
    # Direct tunnels: the same connection goes through the camera's direct address while it answers there
    # (wireguard_hub.way_of), and its video to this station's address on that network.
    hub.camera_host = lambda device_id: "10.72.0.9"
    hub.own_address_for = lambda device_id: "10.64.0.5"
    prober.reachable["10.72.0.9"] = 20
    rt.wgWayChanged("c1")
    assert rt.control_host("c1") == "10.72.0.9" and rt.statuses["c1"]["cloud"]["state"] == "available"
    assert calls[-1] == ("10.72.0.9", "10.64.0.5", rt.pushPortFor("c1"))
    del hub.camera_host, hub.own_address_for
    rt.wgWayChanged("c1")
    assert rt.control_host("c1") == "10.47.1.4"
    hub.state, hub.addresses = "joining", {}
    rt._rebuild()
    assert rt.statuses["c1"]["cloud"]["label"] == "WireGuard: підключаюся до хаба групи"


def test_static_chip_stays_lit_while_the_relay_gets_the_video(push_runtime):
    """In flight the relay holds the push port: its packets keep «Статична IP» green (owner, 2026-12-07)."""
    rt = push_runtime
    FakeRelay.made = []
    rt._relay_factory = FakeRelay
    rt.setAddress("c1", "static", "93.170.12.5")
    rt.select("c1", "static")
    rt._note_packet(5600)
    assert rt.statuses["c1"]["static"]["state"] == "available"
    rt.push_url_for({"id": "c1"})
    relay = FakeRelay.made[0]
    relay.age = 0.2
    rt.clock.now += 10
    rt.refresh()
    assert rt.statuses["c1"]["static"]["state"] == "available", "the relay still gets packets"
    relay.age = 4.0
    rt.refresh()
    assert rt.statuses["c1"]["static"]["state"] == "unavailable", "the camera stopped sending"


def _moved_pc_runtime(tmp_path, prober, calls, hub, clock=None):
    """Our camera last set up on the LAN (192.168.1.10), with an old «Адреса станції» kept from earlier tests."""
    devices = FakeDevices()
    devices.items[0]["openipcIdentity"] = {"prepared": {"ours": True}}
    store = cp.ConnectionStore(tmp_path / "c.json")
    store.save({"c1": {"static": "203.0.113.7", "staticSource": "station", "pushPort": 5600}})
    rt = ConnectionsRuntime(
        devices,
        store,
        prober=prober,
        run_async=False,
        listen=False,
        sdp_folder=tmp_path / "sdp",
        clock=clock or Clock(),
        camera_setup=lambda host, address, port: calls.append((host, address, port))
        or {"state": "configured", "target": f"udp://{address}:{port}", "codec": ""},
        lan_for=lambda host: "192.168.1.5" if host == "192.168.1.10" else "",
        wireguard=hub,
    )
    rt._public_busy = False
    return rt, devices


def test_pc_on_another_network_sends_our_cameras_video_through_the_tunnel(tmp_path):
    """Real camera, 2026-12-08: the PC moved to another network, the camera found it through uh-meet and answered
    only over WireGuard — but its video went to the PC's new public address, which the router never passes."""
    calls, prober = [], Prober()
    prober.reachable = {"10.47.1.0": 40}
    rt, devices = _moved_pc_runtime(tmp_path, prober, calls, FakeHub({"c1": "10.47.1.0"}))
    rt.select("c1", "cloud")
    rt._apply_public("198.51.100.9")
    assert rt.addressFor("c1", "static") == "203.0.113.7", "our camera does not use «Адреса станції»: not rebound"
    rt.pcNetworkChanged()
    assert rt.control_host("c1") == "10.47.1.0", "the agent and the camera's settings go through the tunnel"
    assert calls and all(c == ("10.47.1.0", "10.47.0.1", 5600) for c in calls), calls


def test_the_station_never_changes_the_chosen_type_by_itself(tmp_path):
    """Owner, 2026-12-08: the pilot chooses the way; the LAN silent and the tunnel answering changes nothing."""
    calls, prober = [], Prober()
    prober.reachable = {"192.168.1.10": 4}
    rt, _devices = _moved_pc_runtime(tmp_path, prober, calls, FakeHub({"c1": "10.47.1.0"}))
    rt.select("c1", "local")
    prober.reachable = {"10.47.1.0": 40}
    rt.refresh()
    assert rt.selected["c1"] == "local"
    assert {address for _h, address, _p in calls} == {"192.168.1.5"}


def test_each_type_the_pilot_picks_points_the_camera_there_at_once_even_in_flight(tmp_path):
    calls, prober = [], Prober()
    prober.reachable = {"192.168.1.10": 4, "10.47.1.0": 40}
    rt, _devices = _moved_pc_runtime(tmp_path, prober, calls, FakeHub({"c1": "10.47.1.0"}))
    rt.select("c1", "local")
    rt.pauseListening()  # the flight screen; the video plays
    rt._note_packet(5600)
    for kind, address in (("cloud", "10.47.0.1"), ("static", "203.0.113.7"), ("local", "192.168.1.5")):
        rt.select("c1", kind)
        assert calls[-1][1:] == (address, 5600), (kind, calls)
    assert len(calls) == 4, "once per choice, nothing more"


def test_a_new_lan_address_of_this_pc_is_written_at_once_in_flight(tmp_path):
    calls, prober = [], Prober()
    prober.reachable = {"192.168.1.10": 4}
    lan = {"pc": "192.168.1.5"}
    rt, _devices = _moved_pc_runtime(tmp_path, prober, calls, FakeHub({"c1": "10.47.1.0"}))
    rt._lan_for = lambda host: lan["pc"]
    rt.select("c1", "local")
    rt.pauseListening()
    rt._note_packet(5600)
    lan["pc"] = "192.168.1.77"  # DHCP gave this PC another address
    rt.pcNetworkChanged()
    assert calls[-1] == ("192.168.1.10", "192.168.1.77", 5600)


def test_a_camera_being_prepared_again_keeps_the_chosen_way(tmp_path):
    """While «Підготовка камери» prepares it again (after «Оновити») its note is gone: the camera still sends where
    the pilot chose, never to «Адреса станції» (real camera, 2026-12-08). Every camera is Uhiles."""
    calls, prober = [], Prober()
    prober.reachable = {"10.47.1.0": 40}
    rt, devices = _moved_pc_runtime(tmp_path, prober, calls, FakeHub({"c1": "10.47.1.0"}))
    rt.select("c1", "cloud")
    devices.items[0]["openipcIdentity"] = {}
    rt._addresses["c1"].pop("pushConfigured", None)
    rt._setup.clear()
    rt.refresh()
    assert rt.oursFor("c1") and calls and calls[-1] == ("10.47.1.0", "10.47.0.1", 5600)
    assert {address for _h, address, _p in calls} == {"10.47.0.1"}


def test_our_camera_is_pointed_at_the_tunnel_in_flight_when_its_video_is_gone(tmp_path):
    calls, prober = [], Prober()
    prober.reachable = {"10.47.1.0": 40}
    rt, _devices = _moved_pc_runtime(tmp_path, prober, calls, FakeHub({"c1": "10.47.1.0"}))
    rt.select("c1", "cloud")
    rt._urgent.clear()
    rt.pauseListening()  # the flight screen
    rt._addresses["c1"].pop("pushConfigured")  # the camera restarted and forgot it
    rt._setup.clear()
    rt.refresh()
    assert calls[-1] == ("10.47.1.0", "10.47.0.1", 5600)


def test_our_camera_left_alone_in_flight_while_its_video_arrives(tmp_path):
    calls, prober, clock = [], Prober(), Clock()
    prober.reachable = {"192.168.1.10": 4}
    rt, _devices = _moved_pc_runtime(tmp_path, prober, calls, FakeHub({"c1": "10.47.1.0"}), clock)
    rt.select("c1", "local")
    rt.pauseListening()
    rt._addresses["c1"].pop("pushConfigured")
    rt._setup.clear()
    rt._note_packet(5600)
    rt.refresh()
    assert len(calls) == 1, "the video plays: the camera is not logged in to in flight"


def test_our_camera_uses_the_public_address_only_when_the_pilot_chose_it(tmp_path):
    calls, prober = [], Prober()
    prober.reachable = {"192.168.1.10": 4}
    rt, _devices = _moved_pc_runtime(tmp_path, prober, calls, FakeHub({"c1": "10.47.1.0"}))
    rt.select("c1", "static")
    rt.refresh()
    assert calls[-1] == ("192.168.1.10", "203.0.113.7", 5600)


def test_the_connection_the_pilot_chose_comes_back_after_a_restart(runtime, tmp_path):
    """Owner, 2026-12-08: the station remembers everything; the choice is only noted at start (nothing joined)."""
    runtime.select("c1", "starlink")
    prober = Prober()
    again = ConnectionsRuntime(FakeDevices(), cp.ConnectionStore(tmp_path / "c.json"), prober=prober, run_async=False)
    assert again.selected == {"c1": "starlink"}
    assert prober.calls == [], "nothing is checked or set up just because it was remembered"
    again.refresh()
    assert again.selected == {"c1": "starlink"}, "a remembered choice is not replaced by the first that answers"


def test_a_choice_whose_address_is_cleared_is_forgotten(runtime, tmp_path):
    runtime.setAddress("c1", "static", "93.170.12.5")
    runtime.select("c1", "static")
    runtime.clearAddress("c1", "static")
    again = ConnectionsRuntime(FakeDevices(), cp.ConnectionStore(tmp_path / "c.json"), prober=Prober(), run_async=False)
    assert again.selected == {}


def _ipv6_runtime(tmp_path, prober, calls, pc):
    """Our camera with a public IPv6 (documentation addresses: 2001:db8::/32 stands for a public one here)."""
    rt, devices = _moved_pc_runtime(tmp_path, prober, calls, None)
    rt._pc_ipv6_read = lambda: pc["v6"]
    rt._addresses["c1"].update(starlink="2001:db8:c::10", starlinkSource="camera")
    rt._rebuild()
    return rt, devices


def test_ipv6_type_of_our_camera_pushes_to_the_pcs_ipv6_and_is_reached_at_the_cameras(tmp_path):
    """Owner, 2026-12-08 «Увімкни ipv6»: the pilot picks «IPv6»; video to udp://[PC]:port, settings to the camera's."""
    calls, prober = [], Prober()
    prober.reachable = {"192.168.1.10": 4, "2001:db8:c::10": 60}
    pc = {"v6": "2001:db8:a::5"}
    rt, _devices = _ipv6_runtime(tmp_path, prober, calls, pc)
    assert rt.labelFor("c1", "starlink") == "IPv6"
    rt.select("c1", "starlink")
    assert rt.control_host("c1") == "2001:db8:c::10", "the agent and the settings go to the camera's IPv6"
    assert calls[-1] == ("2001:db8:c::10", "2001:db8:a::5", 5600)


def test_ipv6_type_waits_with_a_reason_while_a_side_has_none(tmp_path):
    calls, prober = [], Prober()
    pc = {"v6": ""}
    rt, _devices = _ipv6_runtime(tmp_path, prober, calls, pc)
    entry = rt.statuses["c1"]["starlink"]
    assert entry["state"] == "unconfigured" and "ПК" in entry["label"]
    pc["v6"] = "2001:db8:a::5"
    rt._pc_v6 = ("", -1e9)
    rt.refresh()
    assert rt.statuses["c1"]["starlink"]["state"] not in ("unconfigured", "unsupported")


def test_a_new_ipv6_address_of_this_pc_is_written_at_once_in_flight(tmp_path):
    calls, prober = [], Prober()
    prober.reachable = {"2001:db8:c::10": 60}
    pc = {"v6": "2001:db8:a::5"}
    rt, _devices = _ipv6_runtime(tmp_path, prober, calls, pc)
    rt.select("c1", "starlink")
    rt.pauseListening()
    rt._note_packet(5600)
    pc["v6"] = "2001:db8:b::7"  # the PC moved to another network
    rt._pc_v6 = ("", -1e9)
    rt.refresh()
    assert calls[-1] == ("2001:db8:c::10", "2001:db8:b::7", 5600)


def test_ipv6_target_is_written_in_brackets():
    import camera_outgoing
    import camera_setup

    assert camera_setup.push_target("2001:db8:a::5", 5600) == "udp://[2001:db8:a::5]:5600"
    # Percent-encoded for Waybeam's API (it decodes the query): the brackets arrive whole.
    assert "outgoing.server=udp%3A%2F%2F%5B2001%3Adb8%3Aa%3A%3A5%5D%3A5600&" in camera_outgoing.set_command(
        "udp://[2001:db8:a::5]:5600"
    )
    with pytest.raises(ValueError):
        camera_outgoing.set_command("udp://[2001:db8::5;reboot]:5600")


def test_our_camera_is_not_knocked_while_its_agent_answers(tmp_path):
    """Owner's camera, 2026-12-08: ~90 TCP connections a minute to its SSH port («Exit before auth»), from the LAN and
    from the tunnel. Our camera's agent answers 2×/s: an address where it answers is never knocked; another address
    that answered a knock is knocked again only every 30 s; when the agent goes quiet the station knocks at once."""
    import camera_journal

    camera_journal.clear()
    clock, prober = Clock(), Prober()
    prober.reachable = {"192.168.1.10": 4, "10.47.1.0": 40}
    devices = FakeDevices()
    devices.items[0]["openipcIdentity"] = {"prepared": {"ours": True}}
    rt = ConnectionsRuntime(
        devices,
        cp.ConnectionStore(tmp_path / "c.json"),
        prober=prober,
        run_async=False,
        listen=False,
        sdp_folder=tmp_path / "sdp",
        clock=clock,
        wireguard=FakeHub({"c1": "10.47.1.0"}),
    )

    def minute(agent_on=""):
        prober.calls.clear()
        for _ in range(12):  # the station's 5-second look, one minute long
            if agent_on:
                camera_journal.heard(agent_on, agent=True, state={"rttMs": 7})
            rt.refresh()
            clock.now += 5
        return len(prober.calls)

    # Before (2.0.65): every 5 s both ways = 24 knocks a minute. Now, with no agent: each way twice (0 s and 30 s).
    assert minute() == 4
    assert minute(agent_on="192.168.1.10") == 2, "the LAN is never knocked while the agent answers there"
    assert rt.statuses["c1"]["local"] == cp.status_entry("available", 7), "the agent's answer time is shown"
    camera_journal.clear()  # the agent went quiet (the camera may be gone)
    camera_journal.heard("192.168.1.10", agent=True, clock=lambda: __import__("time").monotonic() - 5)
    prober.calls.clear()
    rt.refresh()
    assert ("192.168.1.10", 22) in prober.calls, "knocked at once"
    camera_journal.clear()


def test_another_address_of_a_camera_whose_agent_answers_is_knocked_every_5_minutes(tmp_path):
    """Owner's camera, 2026-12-09 (2.1.1): ~2 «Exit before auth» a minute from the station while the agent answered over
    the LAN: its WireGuard address was knocked every 30 s (and by the hub's rendezvous look once a minute). The agent
    proves the whole camera is there: its other addresses are knocked only every OTHER_KNOCK_S."""
    import camera_journal

    camera_journal.clear()
    clock, prober = Clock(), Prober()
    prober.reachable = {"192.168.1.10": 4, "10.47.1.0": 40}
    devices = FakeDevices()
    devices.items[0]["openipcIdentity"] = {"prepared": {"ours": True}}
    rt = ConnectionsRuntime(
        devices,
        cp.ConnectionStore(tmp_path / "c.json"),
        prober=prober,
        run_async=False,
        listen=False,
        sdp_folder=tmp_path / "sdp",
        clock=clock,
        wireguard=FakeHub({"c1": "10.47.1.0"}),
    )
    knocks = []
    for _ in range(12 * 10):  # ten minutes of the station's 5-second look
        camera_journal.heard("192.168.1.10", agent=True, state={"rttMs": 7}, device="c1")
        prober.calls.clear()
        rt.refresh()
        knocks += prober.calls
        clock.now += 5
    assert ("192.168.1.10", 22) not in knocks, "the LAN, where the agent answers, is never knocked"
    assert len(knocks) <= 2, knocks  # the tunnel address: at 0 and at 5 minutes
    assert rt.statuses["c1"]["cloud"]["state"] == "available", "its status stays from the rare knock"
    camera_journal.clear()


def test_the_tunnel_address_that_did_not_answer_is_asked_again_soon(tmp_path):
    """Bench 2.1.45, bug 9: the camera restarted at home; its LAN agent answered first, the tunnel a few seconds later.
    The one failed knock meanwhile kept the WireGuard icon grey for 5 minutes with the tunnel working."""
    import camera_journal

    camera_journal.clear()
    clock, prober = Clock(), Prober()
    prober.reachable = {"192.168.1.10": 4}
    devices = FakeDevices()
    devices.items[0]["openipcIdentity"] = {"prepared": {"ours": True}}
    rt = ConnectionsRuntime(
        devices,
        cp.ConnectionStore(tmp_path / "c.json"),
        prober=prober,
        run_async=False,
        listen=False,
        sdp_folder=tmp_path / "sdp",
        clock=clock,
        wireguard=FakeHub({"c1": "10.47.1.0"}),
    )
    knocks, green_at = [], None
    for tick in range(12 * 5):  # five minutes of the station's 5-second look; the tunnel is up after 10 s
        if tick == 2:
            prober.reachable["10.47.1.0"] = 40
        camera_journal.heard("192.168.1.10", agent=True, state={"rttMs": 7}, device="c1")
        prober.calls.clear()
        rt.refresh()
        knocks += prober.calls
        if green_at is None and rt.statuses["c1"]["cloud"]["state"] == "available":
            green_at = tick * 5
        clock.now += 5
    assert green_at is not None and green_at <= 30, green_at
    assert len(knocks) <= 5, "answered: left alone again (OTHER_KNOCK_S)"
    # A flight with a tunnel that is down: the camera's link is left alone (CI e2e «жодного «стуку» в порт 22»).
    rt.pauseListening()
    rt._knocks.done("10.47.1.0", False)
    before = rt._knocks.sent
    for _ in range(24):
        camera_journal.heard("192.168.1.10", agent=True, state={"rttMs": 7}, device="c1")
        rt.refresh()
        clock.now += 5
    assert rt._knocks.sent == before, "two minutes of flight without a knock"
    rt.resumeListening()
    # a tunnel that never comes up is asked a few times a minute at most, not at every look
    prober.reachable.pop("10.47.1.0")
    rt._knocks._ok.clear()
    clock.now += 600
    before = rt._knocks.sent
    for _ in range(12):
        camera_journal.heard("192.168.1.10", agent=True, state={"rttMs": 7}, device="c1")
        rt.refresh()
        clock.now += 5
    assert rt._knocks.sent - before <= 5
    camera_journal.clear()


def test_a_camera_the_station_restarts_is_not_offline_until_its_time_runs_out(push_runtime):
    # Bench 2.1.44, bug 3: at home «Не в мережі» with remove buttons for the restart the owner asked for.
    import camera_journal

    rt = push_runtime
    rt._knocks._keep_s = 0
    camera_journal.clear()
    rt.start()
    assert rt.presence == {"c1": "online"}
    camera_journal.restart_begins("c1", ("192.168.1.10",))
    camera_journal.restart_ends("c1")
    assert rt.presence == {"c1": "online"}, "it still answers"
    rt._prober.reachable = {}
    rt.refresh()
    assert rt.presence == {"c1": "restarting"}
    told = []
    rt.changed.connect(lambda: told.append(rt.presence["c1"]))
    camera_journal._restarts["c1"]["ended"] -= camera_journal.RESTART_CALM_S + 1
    rt._restart_timer.timeout.emit()
    assert told[-1] == "offline", "it did not come back: said at once, not at the next look"
    rt.stop()
    camera_journal.clear()


def test_a_read_that_ends_after_the_station_closed_is_no_error(tmp_path, monkeypatch):
    """Bench 2.1.47, bug 10: «Internal C++ object (ConnectionsRuntime) already deleted» in crash-reports at every closing
    that met a camera being read: the thread told its result to an object that was gone."""
    import threading

    import shiboken6

    errors = []
    monkeypatch.setattr(threading, "excepthook", lambda args: errors.append(str(args.exc_value)))
    go, asked = threading.Event(), []

    def slow(kind, result):
        def read(*_args):
            asked.append(kind)
            go.wait(10)
            return result

        return read

    rt = ConnectionsRuntime(
        FakeDevices(),
        cp.ConnectionStore(tmp_path / "c.json"),
        prober=slow("prober", None),
        run_async=True,
        listen=False,
        sdp_folder=tmp_path / "sdp",
        camera_inspect=slow("inspect", {"state": "failed"}),
        ipv6_check=slow("ipv6", {}),
    )
    before = set(threading.enumerate())
    rt.refresh()  # knocks on the camera
    rt._statuses["c1"] = {"local": {"state": "available"}}
    rt._auto_inspect("c1")
    workers = [t for t in threading.enumerate() if t not in before and "work" in t.name]
    assert len(workers) >= 2, asked
    shiboken6.delete(rt)  # the station closes while the camera is still being read
    go.set()
    for t in workers:
        t.join(10)
    assert {"prober", "inspect"} <= set(asked) and errors == [], errors


def test_in_flight_the_delay_is_fresh_or_not_shown(tmp_path):
    """Bench 2.1.48, bug 4: the agent answered another way, the chosen one was knocked once in 5 minutes: 34 ms stood on
    the bar while the truth was 1-3 ms."""
    import camera_journal

    camera_journal.clear()
    clock, prober = Clock(), Prober()
    prober.reachable = {"192.168.1.10": 4, "10.47.1.0": 34}
    devices = FakeDevices()
    devices.items[0]["openipcIdentity"] = {"prepared": {"ours": True}}
    rt = ConnectionsRuntime(
        devices,
        cp.ConnectionStore(tmp_path / "c.json"),
        prober=prober,
        run_async=False,
        listen=False,
        sdp_folder=tmp_path / "sdp",
        clock=clock,
        wireguard=FakeHub({"c1": "10.47.1.0"}),
    )

    def look(times):
        for _ in range(times):
            camera_journal.heard("192.168.1.10", agent=True, state={"rttMs": 7}, device="c1")
            rt.refresh()
            clock.now += 5
        return rt.statuses["c1"]["cloud"]

    look(1)
    rt._selected["c1"] = "cloud"
    rt.pauseListening()
    assert look(2)["latencyMs"] == 34
    old = look(8)
    assert old["state"] == "available" and old["latencyMs"] is None, "an old number is no number"
    rt.agent_path_ms = lambda device, host: 2 if (device, host) == ("c1", "10.47.1.0") else None
    sent = rt._knocks.sent
    assert look(1)["latencyMs"] == 2 and look(20)["latencyMs"] == 2
    assert rt._knocks.sent == sent, "the agent's own measure, no knock"
    camera_journal.clear()


def test_an_answers_age_is_from_when_the_camera_answered(tmp_path):
    """Bench 2.1.52: the agent's last answer, seconds old, was looked at after the power was cut and counted as new."""
    import camera_journal

    clock, prober = Clock(), Prober()
    prober.reachable = {"192.168.1.10": 4, "10.47.1.0": 34}
    rt = ConnectionsRuntime(
        FakeDevices(),
        cp.ConnectionStore(tmp_path / "c.json"),
        prober=prober,
        run_async=False,
        listen=False,
        sdp_folder=tmp_path / "sdp",
        clock=clock,
        wireguard=FakeHub({"c1": "10.47.1.0"}),
    )
    camera_journal.clear()
    try:
        rt._probe("c1", "local", force=True)
        assert rt.answerAge("c1", "local") == 0, "a knock that was just answered"
        rt.agent_path_ms = lambda device, host: 2
        rt.agent_path_age = lambda device, host: 11.0
        rt._probe("c1", "local", force=True)
        assert rt.statuses["c1"]["local"]["state"] == "available" and rt.answerAge("c1", "local") == 11.0
        camera_journal.heard("192.168.1.10", agent=True, state={"rttMs": 7}, device="c1")
        camera_journal._agent["192.168.1.10"] -= 2.0
        rt._probe("c1", "local", force=True)
        assert 1.9 < rt.answerAge("c1", "local") < 2.9
        camera_journal.clear()
        rt.agent_path_ms = lambda device, host: None

        def slow(host, port):  # sent before the loss, its result comes after it
            clock.now += 3
            return 5

        rt._prober = slow
        rt._probe("c1", "local", force=True)
        assert rt.answerAge("c1", "local") == 3

        def answered_meanwhile(host, port):  # the agent's answer comes while the knock is on its way
            clock.now += 1
            rt._apply_probe("c1", "local", host, 2, clock.now)
            clock.now += 2
            return 5

        rt._prober = answered_meanwhile
        rt._probe("c1", "local", force=True)
        assert rt.answerAge("c1", "local") == 3, "the late knock keeps its own time"
    finally:
        camera_journal.clear()


def test_last_seen_of_all_cameras_is_read_in_one_pass():
    # Audit 2.1.48, P3: `presence` asked the time of each camera one by one, at every question of the screen.
    import devices as devices_module

    class Many:
        seenAll = devices_module.Devices.seenAll
        _items = [{'id': 'c%d' % i, 'lastObservedAt': i} for i in range(30)]
        _seen = {'c3': (500, '10.0.0.3')}

    seen = Many().seenAll()
    assert len(seen) == 30 and seen['c3'] == 500 and seen['c7'] == 7
