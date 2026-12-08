import json

import pytest
from PySide6.QtCore import QObject, Signal

import connection_profiles as cp
from connections_runtime import ConnectionsRuntime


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
    rt = ConnectionsRuntime(FakeDevices(), cp.ConnectionStore(tmp_path / "c.json"), prober=prober, run_async=False)
    rt.prober = prober
    return rt


def test_initial_statuses(runtime):
    statuses = runtime.statuses["c1"]
    assert statuses["local"]["state"] == "checking"
    assert statuses["static"]["state"] == "unconfigured"
    assert statuses["starlink"]["state"] == "unconfigured"
    assert statuses["cloud"]["state"] == "unsupported"
    assert not runtime.canFly("c1"), "nothing is selected yet"


def test_refresh_probes_the_video_port_and_chooses_the_answering_connection(runtime):
    assert not runtime.canFly("c1")
    runtime.refresh()
    assert runtime.prober.calls == [("192.168.1.10", 8554)]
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
        "c1": {"chosen": "starlink", "starlink": "2001:db8::10", "starlinkSource": "manual"}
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


def test_unknown_camera_or_type_is_rejected(runtime):
    assert not runtime.select("nope", "local")
    assert not runtime.select("c1", "radio")


def test_types_for_qml(runtime):
    assert [t["key"] for t in runtime.types] == ["local", "starlink", "static", "cloud"]
    assert [t["label"] for t in runtime.types] == [
        "Локальна мережа",
        "Адреса камери",
        "Адреса станції",
        "Через ZeroTier",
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
    assert json.loads((tmp_path / "c.json").read_text()) == {}
    runtime.clearAddress("c1", "static")  # nothing saved: no error


class FakeZeroTier:
    def __init__(self):
        self.state = {
            "service": "ok",
            "nodeId": "a1b2c3d4e5",
            "networks": {"8056c2e21c000001": {"status": "OK", "name": ""}},
            "peers": {"89e92ceee5": {"latency": 40, "direct": True}},
        }
        self.joined = []

    def snapshot(self):
        return self.state

    def join(self, network):
        self.joined.append(network)
        self.state["networks"][network] = {"status": "REQUESTING_CONFIGURATION", "name": ""}
        return True


@pytest.fixture
def zt_runtime(tmp_path):
    prober = Prober()
    zerotier = FakeZeroTier()
    rt = ConnectionsRuntime(
        FakeDevices(), cp.ConnectionStore(tmp_path / "c.json"), prober=prober, run_async=False, zerotier=zerotier
    )
    rt.prober, rt.zerotier = prober, zerotier
    return rt


CAMERA_ZT = "fd80:56c2:e21c:0:199:9389:e92c:eee5"


def test_zerotier_needs_network_and_node(zt_runtime):
    assert zt_runtime.statuses["c1"]["cloud"]["label"] == "вказати мережу"
    assert not zt_runtime.setZeroTier("c1", "bad", "89e92ceee5")
    assert not zt_runtime.setZeroTier("c1", "8056c2e21c000001", "")
    assert zt_runtime.zerotierNetworkFor("c1") == ""


def test_zerotier_camera_reachable_directly(zt_runtime, tmp_path):
    zt_runtime.prober.reachable[CAMERA_ZT] = 44
    assert zt_runtime.setZeroTier("c1", "8056C2E21C000001", "89E92CEEE5")
    assert zt_runtime.statuses["c1"]["cloud"] == cp.status_entry("available", 44, "44 мс · напряму")
    assert zt_runtime.zerotierState == "ok"
    assert zt_runtime.zerotierNodeId == "a1b2c3d4e5"
    zt_runtime.select("c1", "cloud")
    assert zt_runtime.canFly("c1")
    assert zt_runtime.host_for({"id": "c1", "host": "192.168.1.10"}) == CAMERA_ZT
    saved = json.loads((tmp_path / "c.json").read_text())
    assert saved == {
        "c1": {"chosen": "cloud", "ztNetwork": "8056c2e21c000001", "ztNode": "89e92ceee5", "ztSource": "manual"}
    }
    assert cp.ConnectionStore(tmp_path / "c.json").load() == saved


def test_zerotier_relayed_path_is_labelled(zt_runtime):
    zt_runtime.zerotier.state["peers"]["89e92ceee5"]["direct"] = False
    zt_runtime.prober.reachable[CAMERA_ZT] = 120
    zt_runtime.setZeroTier("c1", "8056c2e21c000001", "89e92ceee5")
    assert zt_runtime.statuses["c1"]["cloud"]["label"] == "120 мс · через сервер"


def test_selecting_zerotier_joins_the_camera_network_and_waits_for_permission(zt_runtime):
    zt_runtime.zerotier.state["networks"] = {}
    zt_runtime.setZeroTier("c1", "8056c2e21c000001", "89e92ceee5")
    assert zt_runtime.statuses["c1"]["cloud"]["label"] == "не в мережі"
    zt_runtime.select("c1", "cloud")
    assert zt_runtime.zerotier.joined == ["8056c2e21c000001"]
    assert zt_runtime.statuses["c1"]["cloud"]["label"] == "чекає дозволу"
    assert not zt_runtime.canFly("c1")


@pytest.mark.parametrize(
    "service,label",
    [("missing", "встановіть ZeroTier"), ("stopped", "ZeroTier вимкнено"), ("no-access", "немає доступу")],
)
def test_zerotier_service_problems_are_shown_on_the_card(zt_runtime, service, label):
    zt_runtime.zerotier.state = {"service": service, "nodeId": "", "networks": {}, "peers": {}}
    zt_runtime.setZeroTier("c1", "8056c2e21c000001", "89e92ceee5")
    assert zt_runtime.statuses["c1"]["cloud"]["label"] == label
    assert zt_runtime.zerotierText


def test_clearing_zerotier_unselects(zt_runtime):
    zt_runtime.prober.reachable[CAMERA_ZT] = 44
    zt_runtime.setZeroTier("c1", "8056c2e21c000001", "89e92ceee5")
    zt_runtime.select("c1", "cloud")
    assert zt_runtime.setZeroTier("c1", "", "")
    assert zt_runtime.selected.get("c1") != "cloud"
    assert zt_runtime.statuses["c1"]["cloud"]["label"] == "вказати мережу"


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


def test_push_url_only_for_the_static_choice(push_runtime):
    rt = push_runtime
    rt.setAddress("c1", "static", "93.170.12.5")
    assert rt.push_url_for({"id": "c1"}) == ""
    rt.select("c1", "local")
    assert rt.push_url_for({"id": "c1"}) == ""


def test_push_ports_are_unique_and_saved(push_runtime, tmp_path):
    rt = push_runtime
    rt._addresses["other"] = {"pushPort": 5600}
    rt.setAddress("c1", "static", "93.170.12.5")
    assert rt.pushPortFor("c1") == 5602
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
    )
    rt.clock, rt.calls, rt.store_path, rt.prober = clock, calls, tmp_path / "c.json", prober
    rt.result = {"state": "configured", "message": "ok", "codec": "h264"}
    return rt


def test_camera_is_configured_automatically_when_on_the_local_network(setup_runtime):
    rt = setup_runtime
    rt.refresh()  # the camera answers on the local network
    rt.setAddress("c1", "static", "93.170.12.5")
    assert rt.calls == [("192.168.1.10", "93.170.12.5", 5600)]
    assert rt.cameraSetup["c1"]["state"] == "configured"
    saved = cp.ConnectionStore(rt.store_path).load()["c1"]
    assert saved["pushConfigured"] == "udp://93.170.12.5:5600" and saved["pushCodec"] == "h264"
    rt.refresh()
    assert len(rt.calls) == 1, "a configured camera is not configured again"


def test_camera_setup_waits_for_the_local_network_and_not_while_flying(setup_runtime):
    rt = setup_runtime
    rt.prober.reachable = {}
    rt.setAddress("c1", "static", "93.170.12.5")
    rt.refresh()
    assert rt.calls == [], "camera not on the local network"
    rt.prober.reachable = {"192.168.1.10": 4}
    rt.pauseListening()
    rt.refresh()
    assert rt.calls == [], "never while flying"
    rt.resumeListening()
    rt.refresh()
    assert len(rt.calls) == 1


def test_failed_setup_is_retried_later_and_shown_on_the_card(setup_runtime):
    rt = setup_runtime
    rt.refresh()
    rt.result = {"state": "no-access", "message": "пароль"}
    rt.setAddress("c1", "static", "93.170.12.5")
    assert rt.statuses["c1"]["static"]["label"] == "потрібен пароль камери"
    rt.refresh()
    assert len(rt.calls) == 1, "no immediate retry"
    rt.clock.now += 61
    rt.result = {"state": "configured", "message": "ok", "codec": "h265"}
    rt.refresh()
    assert len(rt.calls) == 2 and rt.cameraSetup["c1"]["state"] == "configured"
    assert rt.statuses["c1"]["static"]["label"] == "чекає камеру"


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
    "ztInstalled": True,
    "ztNode": "89e92ceee5",
    "ztNetwork": "8056c2e21c000001",
    "ipv6": ["2a0d:3344:1:2::10"],
    "flashMb": 16,
    "freeKb": 7120,
    "firmware": "OpenIPC",
    "variant": "fpv",
    "version": "2.5",
}


@pytest.fixture
def inspect_runtime(tmp_path):
    clock = Clock()
    calls = []
    prober = Prober()
    zerotier = FakeZeroTier()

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
        zerotier=zerotier,
        camera_inspect=inspect,
    )
    rt.clock, rt.calls, rt.prober, rt.facts, rt.store_path = clock, calls, prober, dict(FACTS), tmp_path / "c.json"
    return rt


def test_ids_are_read_from_the_camera_on_the_local_network(inspect_runtime):
    rt = inspect_runtime
    rt.prober.reachable[CAMERA_ZT] = 40
    rt.refresh()
    assert rt.calls == ["192.168.1.10"]
    assert rt.zerotierNetworkFor("c1") == "8056c2e21c000001" and rt.zerotierNodeFor("c1") == "89e92ceee5"
    assert rt.cameraFacts["c1"]["ztFromCamera"]
    assert rt.cameraFacts["c1"]["summary"].startswith("OpenIPC fpv 2.5 · флеш 16 МБ")
    assert rt.addressFor("c1", "starlink") == "", "on the local network the IPv6 is not Starlink's"
    assert rt.statuses["c1"]["cloud"]["label"] == "40 мс · напряму", "ZeroTier works without typing anything"
    rt.refresh()
    assert len(rt.calls) == 1, "not twice within the same periodic check"
    rt.clock.now += 5
    rt.refresh()
    assert len(rt.calls) == 2, "read again on the next 5-second check"


def test_manual_zerotier_ids_are_not_overwritten(inspect_runtime):
    rt = inspect_runtime
    rt.setZeroTier("c1", "2222222222222222", "1234567890")
    rt.refresh()
    assert rt.zerotierNetworkFor("c1") == "2222222222222222"
    assert not rt.cameraFacts["c1"]["ztFromCamera"]


def test_starlink_ipv6_is_taken_when_the_camera_is_seen_through_zerotier(inspect_runtime):
    rt = inspect_runtime
    rt.prober.reachable = {CAMERA_ZT: 45}  # not on the local network: in the field
    rt.setZeroTier("c1", "8056c2e21c000001", "89e92ceee5")
    rt.refresh()
    assert rt.calls == [CAMERA_ZT]
    assert rt.addressFor("c1", "starlink") == "2a0d:3344:1:2::10"
    assert rt.cameraFacts["c1"]["starlinkFromCamera"]


def test_not_read_while_flying_or_when_unreachable(inspect_runtime):
    rt = inspect_runtime
    rt.prober.reachable = {}
    rt.refresh()
    assert rt.calls == []
    rt.prober.reachable = {"192.168.1.10": 4}
    rt.pauseListening()
    rt.refresh()
    assert rt.calls == []


def test_failed_read_is_retried_after_a_minute(inspect_runtime):
    rt = inspect_runtime
    rt.facts = {"state": "no-access"}
    rt.refresh()
    rt.refresh()
    assert len(rt.calls) == 1
    rt.clock.now += 61
    rt.facts = dict(FACTS)
    rt.refresh()
    assert len(rt.calls) == 2 and rt.zerotierNodeFor("c1") == "89e92ceee5"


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


def test_control_host_reaches_the_camera_by_any_working_way(runtime):
    assert runtime.control_host("c1") == "", "nothing checked yet"
    runtime.refresh()
    assert runtime.control_host("c1") == "192.168.1.10"
    runtime.prober.reachable["2001:db8::10"] = 61
    runtime.setAddress("c1", "starlink", "2001:db8::10")
    runtime.select("c1", "starlink")
    assert runtime.control_host("c1") == "192.168.1.10", "never over Starlink's public address"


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


def test_store_keeps_the_cameras_video_facts_and_group_sources(tmp_path):
    from connection_profiles import ConnectionStore

    store = ConnectionStore(tmp_path / "c.json")
    video = {"codec": "h265", "size": "1280x720", "fps": 30, "bitrateKbps": 2048, "gopS": 0.5}
    store.save(
        {
            "c1": {
                "starlink": "2001:db8::10",
                "starlinkSource": "group",
                "ztSource": "group",
                "facts": {"video": video, "version": "2.5", "junk": 1},
            }
        }
    )
    loaded = store.load()["c1"]
    assert loaded["facts"] == {"video": video, "version": "2.5"}
    assert loaded["starlinkSource"] == "group" and loaded["ztSource"] == "group"


def test_a_camera_that_forgot_the_station_is_set_up_again_through_zerotier(tmp_path):
    """camera_guard makes the camera forget the station's address at power-on; the station writes it again,
    in the field through ZeroTier."""
    clock, prober, setups = Clock(), Prober(), []
    rt = ConnectionsRuntime(
        FakeDevices(),
        cp.ConnectionStore(tmp_path / "c.json"),
        prober=prober,
        run_async=False,
        listen=False,
        sdp_folder=tmp_path / "sdp",
        clock=clock,
        zerotier=FakeZeroTier(),
        camera_inspect=lambda host: rt.facts,
        camera_setup=lambda host, address, port: setups.append(host) or {"state": "configured", "codec": "h265"},
    )
    rt.facts = dict(FACTS, push="")
    prober.reachable = {CAMERA_ZT: 45}  # only through ZeroTier: in the field
    rt.setZeroTier("c1", "8056c2e21c000001", "89e92ceee5")
    rt.setAddress("c1", "static", "93.170.12.5")
    rt.refresh()
    assert setups == [CAMERA_ZT], "set up through ZeroTier, no local network needed"
    rt.facts = dict(FACTS, push="udp://93.170.12.5:5600")
    clock.now += 5
    rt.refresh()
    assert setups == [CAMERA_ZT], "the camera holds it: nothing to do"

    rt.facts = dict(FACTS, push="")  # the camera was switched off and on
    clock.now += 5
    rt.refresh()
    assert setups == [CAMERA_ZT, CAMERA_ZT], "written again at once"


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
    assert rt.calls == [("192.168.1.10", "93.170.12.5", 5600)]
    assert rt.addressNotes == {}


def test_new_public_address_rebinds_and_rewrites_the_camera_even_in_flight(watch_runtime):
    rt = watch_runtime
    rt.pauseListening()  # flying
    rt.net["public"] = "93.170.99.1"
    rt.clock.now += 61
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
    rt.refresh()
    assert len(rt.binds) == 2 and len(rt.calls) == 2, "once"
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
    assert asked == [1]
    rt.clock.now += 60
    rt.refresh()
    assert asked == [1, 1]


def test_new_lan_address_only_moves_the_router_forward(watch_runtime):
    rt = watch_runtime
    rt.net["lan"] = "192.168.1.33"
    rt.refresh()
    assert len(rt.binds) == 2 and len(rt.calls) == 1, "same public address: the camera is not touched"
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


def test_a_lost_zerotier_network_is_joined_again_by_itself(zt_runtime):
    # ★4 (owner, 2026-12-05): the PC left the camera's network (ZeroTier reset): it joins again, at most every 30 s.
    zt_runtime.prober.reachable[CAMERA_ZT] = 44
    zt_runtime.setZeroTier("c1", "8056c2e21c000001", "89e92ceee5")
    zt_runtime.select("c1", "cloud")
    zt_runtime.zerotier.joined.clear()
    clock = Clock()
    zt_runtime._clock = clock
    zt_runtime.zerotier.join = lambda network: zt_runtime.zerotier.joined.append(network) or True  # still gone
    zt_runtime.zerotier.state["networks"] = {}
    zt_runtime.refresh()
    assert zt_runtime.zerotier.joined == ["8056c2e21c000001"]
    assert zt_runtime.statuses["c1"]["cloud"]["label"] == "ПК не в мережі камери: входжу знову"
    clock.now += 10
    zt_runtime.refresh()
    assert zt_runtime.zerotier.joined == ["8056c2e21c000001"], "not more often than every 30 s"
    clock.now += 21
    zt_runtime.refresh()
    assert zt_runtime.zerotier.joined == ["8056c2e21c000001"] * 2


def test_removed_from_the_group_network_is_said(zt_runtime):
    zt_runtime.setZeroTier("c1", "8056c2e21c000001", "89e92ceee5")
    zt_runtime.zerotier.state["networks"]["8056c2e21c000001"]["status"] = "ACCESS_DENIED"
    zt_runtime.refresh()
    assert zt_runtime.statuses["c1"]["cloud"]["label"] == "станцію не пускають у мережу групи"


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
    """No ZeroTier on our image: «Через WireGuard» = the camera's tunnel address; its video goes to the hub's."""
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
    hub.state, hub.addresses = "joining", {}
    rt._rebuild()
    assert rt.statuses["c1"]["cloud"]["label"] == "WireGuard: підключаюся до хаба групи"


def test_official_firmware_keeps_zerotier_with_a_hub(tmp_path):
    rt = ConnectionsRuntime(
        FakeDevices(),
        cp.ConnectionStore(tmp_path / "c.json"),
        prober=Prober(),
        run_async=False,
        wireguard=FakeHub({"c1": "10.47.1.0"}),
    )
    assert not rt.wireguardFor("c1") and rt.labelFor("c1", "cloud") == "Через ZeroTier"
    assert rt._host("c1", "cloud") == ""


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


def test_our_camera_prepared_again_is_still_ours(tmp_path):
    """While «Підготовка камери» prepares it again (after «Оновити») its note is gone: never taken for an official
    camera, whose video target is «Адреса станції»."""
    calls, prober = [], Prober()
    prober.reachable = {"10.47.1.0": 40}
    rt, devices = _moved_pc_runtime(tmp_path, prober, calls, FakeHub({"c1": "10.47.1.0"}))
    rt.refresh()
    devices.items[0]["openipcIdentity"] = {}
    rt._addresses["c1"].pop("pushConfigured", None)
    rt._setup.clear()
    rt.refresh()
    assert rt.oursFor("c1") and calls and calls[-1] == ("10.47.1.0", "10.47.0.1", 5600)
    assert cp.ConnectionStore(tmp_path / "c.json").load()["c1"]["ours"] is True, "remembered across a restart"
    devices.items[0]["openipcIdentity"] = {"prepared": {"v": 3}}  # reflashed with the official firmware
    assert not rt.oursFor("c1") and "ours" not in cp.ConnectionStore(tmp_path / "c.json").load()["c1"]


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
    assert "udp://[2001:db8:a::5]:5600" in camera_outgoing.set_command("udp://[2001:db8:a::5]:5600")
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
