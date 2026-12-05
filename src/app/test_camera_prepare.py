"""«Підготовка камери» after flashing: own password, agent, guard, then the camera is on the home screen."""

import gc
import hashlib

import pytest
from PySide6.QtCore import QCoreApplication, QObject, Signal

import camera_agent
import camera_guard
import camera_setup
import devices as devices_module
from camera_prepare import VERSION, CameraPreparation
from devices_routeaware import Devices as RealDevices

APP = QCoreApplication.instance() or QCoreApplication([])
BINARY = b"\x7fELF uhagent"


class Devices(QObject):
    changed = Signal()

    def __init__(self, items):
        super().__init__()
        self.items = items
        self.prepared = {}

    def mark_prepared(self, did, info):
        self.prepared[did] = info


class Passwords:
    def __init__(self, ok=True):
        self.ok = ok
        self.calls = []

    def ensure_now(self, did, host):
        self.calls.append((did, host))
        return self.ok

    def logins(self, host):
        return [("root", "own")]


class Camera:
    def __init__(self, agent_running=False, refuse=False):
        self.files = {}
        self.ran = []
        self.agent_running = agent_running
        self.refuse = refuse

    def shell(self, host, user, password):
        camera = self

        class Session:
            def __enter__(self):
                if camera.refuse:
                    raise camera_setup.SetupError("no-access")
                return self

            def __exit__(self, *a):
                return False

            def put(self, path, data, mode):
                camera.files[path] = bytes(data)

            def run(self, command):
                camera.ran.append(command)
                if command.startswith("pidof uhagent"):
                    return (0, "77") if camera.agent_running else (1, "")
                if command.startswith(f"cat > {camera_guard.GUARD}"):
                    camera.files[camera_guard.GUARD] = camera_guard.SCRIPT.encode()
                if command.startswith(f"cat > {camera_guard.FORGET}"):
                    camera.files[camera_guard.FORGET] = camera_guard.FORGET_SCRIPT.encode()
                if command.startswith("md5sum"):
                    paths = command.split("2>")[0].split()[1:]
                    sums = [hashlib.md5(camera.files[p]).hexdigest() for p in paths if p in camera.files]
                    return 0, "\n".join(sums)
                return 0, ""

        return Session()


@pytest.fixture
def binary(tmp_path):
    path = tmp_path / "uhagent-armv7"
    path.write_bytes(BINARY)
    return path


def camera_item(**kw):
    return dict({"id": "c1", "host": "192.168.1.10", "deviceGroup": "01", "openipcIdentity": {}}, **kw)


def make(binary, camera, items=None, passwords=None, **kw):
    devices = Devices(items or [camera_item()])
    prep = CameraPreparation(
        devices, passwords or Passwords(), camera.shell, binary=binary, run_async=False, timer=False, **kw
    )
    return prep, devices


def test_a_flashed_camera_gets_everything_and_goes_to_the_home_screen(binary):
    camera = Camera()
    passwords = Passwords()
    prep, devices = make(binary, camera, passwords=passwords)
    prep.check()
    assert passwords.calls == [("c1", "192.168.1.10")]
    assert camera.files[camera_agent.AGENT] == BINARY
    assert camera_guard.FORGET in camera.files and camera_guard.GUARD in camera.files
    info = devices.prepared["c1"]
    assert info["v"] == VERSION and info["password"] == "own" and info["agent"] and info["guard"]
    assert prep.stateText("c1") == ""


def test_a_running_agent_is_left_alone_and_nothing_while_armed(binary):
    camera = Camera(agent_running=True)
    camera.files[camera_agent.AGENT] = b"old agent"
    prep, devices = make(binary, camera, armed=lambda: True)
    prep.check()
    assert camera.ran == [] and devices.prepared == {}, "not while the drone is known armed"

    prep, devices = make(binary, camera)
    prep.check()
    assert camera.files[camera_agent.AGENT] == b"old agent", "it may be flying the drone"
    assert devices.prepared["c1"]["agent"], "it is there; camera_agent updates it when it restarts it"


def test_in_a_group_the_password_is_kept_and_an_unknown_password_is_said(binary):
    passwords = Passwords()
    prep, devices = make(binary, Camera(), passwords=passwords, group_active=lambda: True)
    prep.check()
    assert passwords.calls == [] and devices.prepared["c1"]["password"] == "group"

    prep, devices = make(binary, Camera(refuse=True))
    prep.check()
    assert devices.prepared == {} and "пароль не заводський" in prep.stateText("c1")


def test_prepared_archived_and_other_devices_are_skipped(binary):
    camera = Camera()
    items = [
        camera_item(openipcIdentity={"prepared": {"v": VERSION}}),
        camera_item(id="c2", archived=True),
        camera_item(id="c3", deviceGroup="02"),
        camera_item(id="c4", host="8.8.8.8"),
    ]
    prep, devices = make(binary, camera, items=items)
    prep.check()
    assert camera.ran == [] and devices.prepared == {}


@pytest.fixture
def real_devices(tmp_path, monkeypatch):
    monkeypatch.setattr(devices_module, "DATA", tmp_path)
    monkeypatch.setattr(devices_module, "DB", tmp_path / "station.db")
    model = RealDevices()
    yield model
    del model
    gc.collect()


def test_prepared_goes_to_the_home_screen_and_a_search_keeps_the_station_s_notes(real_devices):
    d = real_devices
    identity = {"verified": True, "firmware": "OpenIPC", "version": "2.6.1", "platform": "ssc30kq", "sensor": "imx335"}
    did = d.saveDiscoveredCamera("", "192.168.1.10", identity, [], "pending-video")
    assert d.homeItems == []
    d.mark_prepared(did, {"v": VERSION, "agent": True})
    assert [x["id"] for x in d.homeItems] == [did]
    assert [(s["port"], s["path"]) for s in d.streams if s["device_id"] == did] == [(554, "/stream=0")]

    d.saveDiscoveredCamera("", "192.168.1.10", identity, [], "pending-video", did)
    assert [x["id"] for x in d.homeItems] == [did], "found again: still prepared, still on the home screen"
    d.saveDiscoveredCamera("", "192.168.1.10", dict(identity, version="2.6.2"), [], "pending-video", did)
    item = next(x for x in d.items if x["id"] == did)
    assert "prepared" not in item["openipcIdentity"], "reflashed: prepared again"

    d.mark_prepared(did, {"v": VERSION})
    assert d.archive(did, "lost")
    d.saveDiscoveredCamera("", "192.168.1.10", identity, [], "ready", did)
    item = next(x for x in d.items if x["id"] == did)
    assert item["lost"] and item["archiveInfo"]["reason"] == "lost", "the archive note survives a search"
