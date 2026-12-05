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
