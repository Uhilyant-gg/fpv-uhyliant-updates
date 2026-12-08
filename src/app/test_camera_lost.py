"""«Втрачено» (owner, 2026-12-05): archive with who/when/where, controls stopped, the camera's access closed."""

import gc

import pytest

import devices as devices_module
from camera_lost import CameraLost, access_text, position_of
from devices_routeaware import Devices
from group_server import GroupServerState
from test_group_server import NODE, FakeController, FakeVault


@pytest.fixture
def devices(tmp_path, monkeypatch):
    monkeypatch.setattr(devices_module, "DATA", tmp_path)
    monkeypatch.setattr(devices_module, "DB", tmp_path / "station.db")
    model = Devices()
    model.archive_author = lambda: {"by": "Сокіл", "pc": "PILOT-PC"}
    yield model
    del model
    gc.collect()


class Agent:
    def __init__(self, device=""):
        self._device = device
        self.lost_calls = 0

    def lost(self):
        self.lost_calls += 1


class Connections:
    def __init__(self, port=0):
        self.port = port
        self.forgot = []

    def forget_push_port(self, device_id):
        self.forgot.append(device_id)
        port, self.port = self.port, 0
        return port


class Group:
    def __init__(self, answer="closed"):
        self.answer = answer
        self.removed = []

    def remove_camera(self, device_id):
        self.removed.append(device_id)
        if self.answer == "raise":
            raise OSError("no server")
        return self.answer


class Track:
    hasPosition = True
    latitude = 50.4501
    longitude = 30.5234
    lostSeconds = 4


def lost(devices, group=None, connections=None, agent=None, track=None, telemetry=None):
    return CameraLost(
        devices, connections or Connections(), group or Group(), agent or Agent(), track, telemetry, run_async=False
    )


def item(devices, did):
    return next(x for x in devices.items if x["id"] == did)


def test_lost_camera_goes_to_the_archive_with_who_where_and_access_closed(devices):
    did = devices.addDevice("Квадрик", "OpenIPC", "192.168.1.10", 80, "Network", "")
    devices.setActive(did)
    agent, group, connections = Agent(did), Group(), Connections(5602)
    runtime = lost(devices, group, connections, agent, Track())

    assert runtime.markLost(did)

    assert agent.lost_calls == 1, "the controls over IP stop first"
    assert group.removed == [did] and connections.forgot == [did], "the station stops listening for its video"
    entry = item(devices, did)
    assert entry["archived"] and entry["lost"]
    info = entry["archiveInfo"]
    assert info["reason"] == "lost" and info["by"] == "Сокіл" and info["pc"] == "PILOT-PC" and info["at"] > 0
    assert info["position"]["mgrs"].startswith("36U") and info["position"]["ageS"] == 4
    assert info["access"] == "closed" and "routerPort" not in info, "the router is not touched"
    assert runtime.accessText(did) == "доступ закрито"
    assert devices.activeId == "", "the lost camera is no longer the active one"
    assert not runtime.markLost(did), "an archived camera is not lost twice"


def test_failed_access_is_said_and_tried_again_from_the_archive(devices):
    did = devices.addDevice("Крило", "OpenIPC", "192.168.1.11", 80, "Network", "")
    group = Group("raise")
    runtime = lost(devices, group)

    assert runtime.markLost(did)
    info = item(devices, did)["archiveInfo"]
    assert info["access"] == "failed" and "не вдалося" in runtime.accessText(did)
    assert "position" not in info, "no GPS: no point is made up"

    group.answer = "closed"
    runtime.closeAccess(did)
    assert item(devices, did)["archiveInfo"]["access"] == "closed" and group.removed == [did, did]


def test_restore_keeps_the_history_and_ordinary_archive_has_no_lost_mark(devices):
    did = devices.addDevice("Квадрик", "OpenIPC", "192.168.1.10", 80, "Network", "")
    other = devices.addDevice("Крило", "OpenIPC", "192.168.1.11", 80, "Network", "")
    lost(devices).markLost(did)
    assert devices.archiveDevice(other)
    assert not item(devices, other)["lost"] and item(devices, other)["archiveInfo"]["by"] == "Сокіл"

    assert devices.restoreDevice(did)
    entry = item(devices, did)
    assert not entry["archived"] and not entry["lost"]
    assert not item(devices, did).get("archiveInfo")


def test_position_from_the_flight_controller_when_there_is_no_track():
    class Telemetry:
        telemetry = {"latitude": 50.45, "longitude": 30.52}

    assert position_of(None, Telemetry())["mgrs"].startswith("36U")
    Telemetry.telemetry = {"latitude": 0, "longitude": 0}
    assert position_of(None, Telemetry()) == {}


def test_access_text():
    assert access_text({}) == ""
    assert access_text({"access": "no-group"}) == "камера не була в мережі групи"


def test_group_server_takes_a_lost_camera_out_of_the_network(tmp_path):
    ctl = FakeController()
    state = GroupServerState(tmp_path / "g.json", ctl, clock=lambda: 100, vault=FakeVault())
    assert state.create("Група", {"callsign": "Сокіл", "email": "s@x.com"}) == ""
    main = state.data["mainNetwork"]
    assert state.authorize_camera(NODE, "abcdef0123")[0] == 200
    assert ctl.networks[main]["members"]["abcdef0123"]["authorized"]

    assert state.remove_camera(NODE, "abcdef0123")[0] == 200
    assert not ctl.networks[main]["members"]["abcdef0123"]["authorized"]
    assert state.remove_camera("9999999999", "abcdef0123")[0] == 403, "only a member of the group"
    assert state.remove_camera(NODE, "not-a-node")[0] == 400


class PasswordsSpy:
    def __init__(self):
        self.new = 0

    def new_station_password(self):
        self.new += 1
        return True


@pytest.mark.parametrize("in_group", [False, True])
def test_lost_gives_the_cameras_a_new_password_and_looks_at_every_other_camera_again(devices, in_group):
    # Owner, 2026-12-06 («Б»): the lost camera knows the one password — a new one at once (the group's in a group).
    did = devices.addDevice("Квадрик", "OpenIPC", "192.168.1.10", 80, "Network", "")
    group, passwords, rechecks = Group(), PasswordsSpy(), []
    group._main_network = lambda: "net1" if in_group else ""
    group.rotated = 0

    def rotate():
        group.rotated += 1
        return True

    group.rotate_camera_password = rotate
    runtime = CameraLost(
        devices,
        Connections(),
        group,
        Agent(),
        None,
        None,
        run_async=False,
        passwords=passwords,
        recheck=lambda: rechecks.append(1),
    )
    assert runtime.markLost(did)
    assert (group.rotated, passwords.new) == ((1, 0) if in_group else (0, 1))
    assert rechecks == [1], "the other cameras get it at their next check, on the ground"


class Hub:
    def __init__(self, address="10.47.1.0", ok=True):
        self.address, self.ok, self.removed = address, ok, []

    def address_of(self, device_id):
        return self.address

    def remove(self, device_id):
        self.removed.append(device_id)
        return self.ok


@pytest.mark.parametrize(("hub_ok", "zt", "access"), [(True, "no-group", "closed"), (False, "closed", "failed")])
def test_lost_camera_with_our_firmware_leaves_the_wireguard_hub(devices, hub_ok, zt, access):
    did = devices.addDevice("Квадрик", "OpenIPC", "192.168.1.10", 80, "Network", "")
    hub = Hub(ok=hub_ok)
    runtime = CameraLost(devices, Connections(), Group(zt), Agent(), None, None, run_async=False, wireguard=hub)
    assert runtime.markLost(did)
    assert hub.removed == [did]
    assert item(devices, did)["archiveInfo"]["access"] == access


def test_group_server_takes_a_members_lost_camera_off_its_wireguard_hub(tmp_path, monkeypatch):
    import group_server

    removed = []
    monkeypatch.setattr(group_server, "WIREGUARD_REMOVE", removed.append)
    state = GroupServerState(tmp_path / "g.json", FakeController(), clock=lambda: 100, vault=FakeVault())
    assert state.create("Група", {"callsign": "Сокіл", "email": "s@x.com"}) == ""
    assert state.remove_camera_wireguard(NODE, "cam-1")[0] == 200 and removed == ["cam-1"]
    assert state.remove_camera_wireguard("9999999999", "cam-1")[0] == 403
    assert state.remove_camera_wireguard(NODE, "")[0] == 400


def test_group_server_puts_a_members_station_and_cameras_on_its_wireguard_hub(tmp_path, monkeypatch):
    import group_server

    class Hub:
        def __init__(self):
            self.calls = []

        def station_join(self, node, key):
            self.calls.append(("station", node, key))
            return {"address": "10.47.0.2", "hubKey": "K"} if key == "good" else None

        def camera_join(self, camera_id, key):
            self.calls.append(("camera", camera_id, key))
            return {"address": "10.47.1.0", "hubKey": "K"}

    hub = Hub()
    state = GroupServerState(tmp_path / "g.json", FakeController(), clock=lambda: 100, vault=FakeVault())
    assert state.create("Група", {"callsign": "Сокіл", "email": "s@x.com"}) == ""
    assert state.wireguard_station(NODE, "good")[0] == 503, "no hub on this PC yet"
    monkeypatch.setattr(group_server, "WIREGUARD_HUB", hub)
    assert state.wireguard_station(NODE, "good") == (200, {"address": "10.47.0.2", "hubKey": "K"})
    assert state.wireguard_station(NODE, "bad")[0] == 503
    assert state.wireguard_station("9999999999", "good")[0] == 403
    assert state.wireguard_camera(NODE, "cam-1", "ck")[1]["address"] == "10.47.1.0"
    assert state.wireguard_camera(NODE, "", "ck")[0] == 400
    assert hub.calls == [("station", NODE, "good"), ("station", NODE, "bad"), ("camera", "cam-1", "ck")]


def test_lost_after_the_flight_keeps_the_last_position_of_that_flight(devices):
    # Owner (2026-12-08): «Втрачено» is pressed in «Підсумок польоту», when the flight screen has cleared the track.
    from PySide6.QtCore import QObject, Signal

    class LiveTrack(QObject):
        changed = Signal()
        hasPosition = True
        latitude, longitude, lostSeconds = 50.4501, 30.5234, 0

    did = devices.addDevice("Квадрик", "OpenIPC", "192.168.1.10", 80, "Network", "")
    devices.setActive(did)
    track = LiveTrack()
    runtime = lost(devices, track=track)
    track.changed.emit()
    track.hasPosition = False  # the flight ended: the track is clear and the camera disconnected
    devices.setActive("")
    assert runtime.markLost(did)
    assert item(devices, did)["archiveInfo"]["position"]["mgrs"].startswith("36U")
