"""«Втрачено» (owner, 2026-12-05): archive with who/when/where, controls stopped, the camera's access closed."""

import gc
import os
import subprocess
import sys

import pytest

import devices as devices_module
from camera_lost import CameraLost, access_text, position_of
from devices_routeaware import Devices
from test_group_server import wg_group
import test_wireguard_hub as twh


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
    """A station outside a group: nothing of the group is asked."""

    def _main_network(self):
        return ""


class Hub:
    def __init__(self, address="10.47.1.0", ok=True):
        self.address, self.ok, self.removed = address, ok, []

    def address_of(self, device_id):
        return self.address

    def remove(self, device_id):
        self.removed.append(device_id)
        return self.ok


class Track:
    hasPosition = True
    latitude = 50.4501
    longitude = 30.5234
    lostSeconds = 4


def lost(devices, hub=None, connections=None, agent=None, track=None, telemetry=None):
    return CameraLost(
        devices,
        connections or Connections(),
        Group(),
        agent or Agent(),
        track,
        telemetry,
        run_async=False,
        wireguard=hub or Hub(),
    )


def item(devices, did):
    return next(x for x in devices.items if x["id"] == did)


def test_lost_camera_goes_to_the_archive_with_who_where_and_access_closed(devices):
    did = devices.addDevice("Квадрик", "OpenIPC", "192.168.1.10", 80, "Network", "")
    devices.setActive(did)
    agent, hub, connections = Agent(did), Hub(), Connections(5602)
    runtime = lost(devices, hub, connections, agent, Track())

    assert runtime.markLost(did)

    assert agent.lost_calls == 1, "the controls over IP stop first"
    assert hub.removed == [did] and connections.forgot == [did], "the station stops listening for its video"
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
    hub = Hub(ok=False)
    runtime = lost(devices, hub)

    assert runtime.markLost(did)
    info = item(devices, did)["archiveInfo"]
    assert info["access"] == "failed" and "не вдалося" in runtime.accessText(did)
    assert "position" not in info, "no GPS: no point is made up"

    hub.ok = True
    runtime.closeAccess(did)
    assert item(devices, did)["archiveInfo"]["access"] == "closed" and hub.removed == [did, did]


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


class PasswordsSpy:
    def __init__(self):
        self.rotated = []

    def rotate_camera(self, device_id):
        self.rotated.append(device_id)
        return True


def test_lost_gives_only_that_camera_a_new_password_and_leaves_the_others_alone(devices):
    # Owner, 2026-12-21: one hidden password per camera — only the lost camera knew its own (camera_passwords makes
    # the group's in a group).
    did = devices.addDevice("Квадрик", "OpenIPC", "192.168.1.10", 80, "Network", "")
    passwords, rechecks = PasswordsSpy(), []
    runtime = CameraLost(
        devices,
        Connections(),
        Group(),
        Agent(),
        None,
        None,
        run_async=False,
        passwords=passwords,
        recheck=lambda: rechecks.append(1),
    )
    assert runtime.markLost(did)
    assert passwords.rotated == [did]
    assert rechecks == [], "the other cameras keep their own passwords: nothing to change on them"


@pytest.mark.parametrize(("hub_ok", "access"), [(True, "closed"), (False, "failed")])
def test_lost_camera_with_our_firmware_leaves_the_wireguard_hub(devices, hub_ok, access):
    did = devices.addDevice("Квадрик", "OpenIPC", "192.168.1.10", 80, "Network", "")
    hub = Hub(ok=hub_ok)
    runtime = CameraLost(devices, Connections(), Group(), Agent(), None, None, run_async=False, wireguard=hub)
    assert runtime.markLost(did)
    assert hub.removed == [did]
    assert item(devices, did)["archiveInfo"]["access"] == access


def test_group_server_takes_a_members_lost_camera_off_its_wireguard_hub(tmp_path, monkeypatch):
    import group_server

    removed = []
    monkeypatch.setattr(group_server, "WIREGUARD_REMOVE", removed.append)
    state, _hub, _backend = wg_group(tmp_path, monkeypatch, clock=lambda: 100)
    NODE = state.node_id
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
            return {"address": "10.47.0.2", "hubKey": "K"} if key != BAD else None

        def camera_join(self, camera_id, key, has=None):
            self.calls.append(("camera", camera_id, key))
            return {"address": "10.47.1.0", "hubKey": "K"}

    hub = Hub()
    state, _hub, _backend = wg_group(tmp_path, monkeypatch, clock=lambda: 100)
    GOOD, BAD = twh.key(1), twh.key(2)
    NODE, REFUSED = group_server.wg_node(GOOD), group_server.wg_node(BAD)
    for node in (NODE, REFUSED):
        state.data["members"][node] = {"nodeId": node, "callsign": "Орел", "role": "pilot"}
    monkeypatch.setattr(group_server, "WIREGUARD_HUB", None)
    assert state.wireguard_station(NODE, GOOD)[0] == 503, "no hub on this PC yet"
    monkeypatch.setattr(group_server, "WIREGUARD_HUB", hub)
    assert state.wireguard_station(NODE, GOOD) == (200, {"address": "10.47.0.2", "hubKey": "K"})
    assert state.wireguard_station(REFUSED, BAD)[0] == 503
    assert state.wireguard_station(NODE, BAD)[0] == 403, "a station's place belongs to its key"
    assert state.wireguard_station("9999999999", GOOD)[0] == 403
    assert state.wireguard_camera(NODE, "cam-1", "ck")[1]["address"] == "10.47.1.0"
    assert state.wireguard_camera(NODE, "", "ck")[0] == 400
    assert hub.calls == [("station", NODE, GOOD), ("station", REFUSED, BAD), ("camera", "cam-1", "ck")]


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


class Session:
    """The camera during a wipe: what its answers' file holds at each look, an exception = the link is gone from there."""

    def __init__(self, *said):
        self.said, self.commands, self.time = list(said) or ["key=gone\ndone=0"], [], 0.0

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def run(self, command):
        self.commands.append(command)
        if not command.startswith("cat "):
            if self.said[0] == "start lost":
                self.said.pop(0)
                raise TimeoutError()
            return 0, ""
        said = self.said.pop(0) if len(self.said) > 1 else self.said[0]
        if said == "gone":
            self.said.insert(0, said)
            raise OSError("no route")
        return 0, said

    def sleep(self, seconds):
        self.time += seconds


def test_lost_camera_with_our_firmware_has_its_wireguard_key_wiped_while_it_answers(devices):
    """Audit 2026-12-15, №4: whoever finds the camera cannot pass for it before the hub. The wipe comes before the hub
    forgets the camera (the login may go through that very tunnel); a camera out of reach is said so, the hub still
    forgets it."""
    import camera_lost

    did = devices.addDevice("Квадрик", "OpenIPC", "192.168.1.10", 80, "Network", "")
    devices.mark_prepared(did, {"ours": True})
    order, session = [], Session()

    class OrderedHub(Hub):
        def remove(self, device_id):
            order.append("hub")
            return super().remove(device_id)

    def shell(host):
        order.append(("wipe", host))
        return session

    runtime = CameraLost(
        devices,
        Connections(),
        Group(),
        Agent(),
        None,
        None,
        run_async=False,
        wireguard=OrderedHub(),
        shell=shell,
        host_for=lambda d: "10.47.1.5",
        sleep=session.sleep,
        clock=lambda: session.time,
    )
    assert runtime.markLost(did)
    assert order == [("wipe", "10.47.1.5"), "hub"]
    assert "/usr/bin/uhwg clear" in session.commands[0] and "wg.key" in session.commands[0]
    assert all(c.startswith(f"cat {camera_lost.WIPE_LOG}.") for c in session.commands[1:])
    info = item(devices, did)["archiveInfo"]
    assert info["access"] == "closed" and info["wipe"] == "wiped"
    assert "ключ WireGuard на камері стерто" in access_text(info)

    gone = devices.addDevice("Квадрик 2", "OpenIPC", "192.168.1.11", 80, "Network", "")
    devices.mark_prepared(gone, {"ours": True})

    def unreachable(host):
        raise OSError("timed out")

    runtime = CameraLost(
        devices,
        Connections(),
        Group(),
        Agent(),
        None,
        None,
        run_async=False,
        wireguard=Hub(),
        shell=unreachable,
        host_for=lambda d: "10.47.1.6",
    )
    assert runtime.markLost(gone)
    info = item(devices, gone)["archiveInfo"]
    assert info["access"] == "closed" and info["wipe"] == "unreachable"
    assert "не стерто" in access_text(info)


def test_a_camera_not_ours_is_never_logged_into_at_lost(devices):
    did = devices.addDevice("Чужа", "OpenIPC", "192.168.1.12", 80, "Network", "")
    called = []
    runtime = CameraLost(
        devices,
        Connections(),
        Group(),
        Agent(),
        None,
        None,
        run_async=False,
        wireguard=Hub(),
        shell=lambda host: called.append(host),
        host_for=lambda d: "192.168.1.12",
    )
    assert runtime.markLost(did)
    assert called == [] and "wipe" not in item(devices, did)["archiveInfo"]


def test_a_lost_camera_that_is_only_this_stations_own_peer_leaves_the_tunnel_too(devices):
    """Direct tunnels: a camera with no place on a hub is still this station's peer; «Втрачено» takes it off."""
    did = devices.addDevice("Квадрик", "OpenIPC", "192.168.1.10", 80, "Network", "")
    hub = Hub(address="", ok=False)  # not a camera of the hub: remove() says so, the direct peer goes all the same
    hub.direct_of = lambda device_id: "10.72.0.9"
    runtime = CameraLost(devices, Connections(), Group(), Agent(), None, None, run_async=False, wireguard=hub)
    assert runtime.markLost(did)
    assert hub.removed == [did]
    assert item(devices, did)["archiveInfo"]["access"].startswith("closed")


@pytest.mark.parametrize(
    "said, wipe, again",
    (
        (["", "key=gone", "key=gone\ndone=0"], "wiped", False),
        (["key=gone\ndone=4"], "stays", True),
        (["key=stays", "gone"], "stays", True),
        (["done=5"], "busy", True),
        (["key=gone\ndone=6"], "stays", True),
        (["key=gone", "gone"], "unsure", False),
        (["key=gone"], "stays", True),
        (["gone"], "unknown", True),
        ([""], "unknown", True),  # it answers, the wipe never ends
        (["start lost", "key=gone\ndone=0"], "wiped", False),  # only the answer to its start was lost
    ),
)
def test_the_station_says_what_the_camera_answered_to_the_wipe(devices, said, wipe, again):
    import camera_lost

    did = devices.addDevice("Квадрик", "OpenIPC", "192.168.1.10", 80, "Network", "")
    devices.mark_prepared(did, {"ours": True})
    session = Session(*said)
    hub = Hub()
    runtime = CameraLost(
        devices,
        Connections(),
        Group(),
        Agent(),
        None,
        None,
        run_async=False,
        wireguard=hub,
        shell=lambda host: session,
        host_for=lambda d: "10.47.1.5",
        sleep=session.sleep,
        clock=lambda: session.time,
    )
    assert runtime.markLost(did)
    info = item(devices, did)["archiveInfo"]
    assert info["access"] == "closed" and info["wipe"] == wipe and session.time <= camera_lost.WIPE_S + 1
    assert camera_lost.WIPE_TEXT[wipe] in access_text(info)
    assert ("не вдалося" in access_text(info)) == again, "the archive card offers «Закрити доступ» by these words"
    assert sum("uhwg clear" in c for c in session.commands) == 1, "started once"
    if again:
        hub.address, session.said = "", ["key=gone\ndone=0"]
        runtime.closeAccess(did)
        info = item(devices, did)["archiveInfo"]
        assert info["access"] == "closed" and info["wipe"] == "wiped", "the hub forgot it already"


@pytest.mark.skipif(sys.platform == "win32", reason="needs a shell")
@pytest.mark.parametrize(
    "owner, clear, tool, says, kept",
    (
        (False, 0, None, "key=gone done=0", False),
        (False, 1, None, "key=gone done=4", False),
        (False, 77, 0, "key=gone done=4", False),
        (False, "kill -9 $$", 0, "key=gone done=4", False),
        (False, None, 0, "key=gone done=4", False),
        (False, "not Uhiles", None, "key=gone done=0", False),
        (True, 0, 0, "done=5", True),
        (False, 0, 5, "done=5", True),
        (False, 0, 0, "key=gone done=0", False),
        (False, 4, 0, "key=gone done=4", False),
        (False, 5, 0, "key=gone done=5", False),
        (False, 6, 0, "key=gone done=4", False),
        (False, 0, 1, "key=stays done=4", False),
    ),
)
def test_the_wipe_on_the_camera_writes_down_every_answer(tmp_path, owner, clear, tool, says, kept):
    import time

    import camera_lost

    key, lock, answers = (
        tmp_path / "etc/uhyliant/wg.key",
        tmp_path / "tmp/uhupgrade.lock/pid",
        tmp_path / "tmp/uh-wipe.1",
    )
    for path in (key, lock):
        path.parent.mkdir(parents=True)
    key.write_text("secret")
    (tmp_path / "etc/os-release").write_text("ID=x\n" if clear == "not Uhiles" else "ID=x\nUHYLIANT_VERSION=2.1.54\n")
    if owner:
        lock.write_text(f"{os.getpid()}\n")
    (tmp_path / "usr/bin").mkdir(parents=True)
    for name, code in (("uhwg", clear), ("uhupgrade", tool)):
        if code not in (None, "not Uhiles"):
            code = code if isinstance(code, str) else f"exit {code}"
            (tmp_path / "usr/bin" / name).write_text(f"#!/bin/sh\n{code}\n")
            (tmp_path / "usr/bin" / name).chmod(0o755)
    command = camera_lost.wipe_command("/tmp/uh-wipe.1").replace("sleep 5", "sleep 0")
    for folder in ("/etc/uhyliant", "/etc/os-release", "/tmp/uh", "/usr/bin/uh"):
        command = command.replace(folder, f"{tmp_path}{folder}")
    subprocess.run(["sh", "-c", command], check=True, timeout=10)
    until = time.monotonic() + 10
    while time.monotonic() < until and not (answers.exists() and "done=" in answers.read_text()):
        time.sleep(0.05)
    assert " ".join(answers.read_text().split()) == says and key.exists() == kept
