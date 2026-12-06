"""«Підготовка камери» after flashing: own password, agent, guard, then the camera is on the home screen."""

import gc
import hashlib

import pytest
from PySide6.QtCore import QCoreApplication, QObject, Signal

import camera_agent
import camera_guard
import camera_identity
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

    def note_camera_identity(self, did, mac="", macs=(), prepared=None):
        self.macs = getattr(self, "macs", {})
        self.macs[did] = (mac, list(macs), prepared)

    def take_host(self, did, host, other_id):
        self.took = (did, host, other_id)

    def adopt_id(self, did, new_id):
        self.adopted = (did, new_id)

    def unprepare(self, did):
        self.prepared.pop(did, None)
        for item in self.items:
            if item["id"] == did:
                item["openipcIdentity"] = {}


class Passwords:
    def __init__(self, ok=True, own="ok"):
        self.ok, self.own = ok, own
        self.calls = []

    def has_own(self, did):
        return True

    def own_state(self, did, host):
        return self.own

    def ensure_now(self, did, host):
        self.calls.append((did, host))
        return self.ok

    def logins(self, host):
        return [("root", "own")]


class Camera:
    def __init__(self, agent_running=False, refuse=False, camera_id="", macs=("00:11:22:33:44:55",)):
        self.files = {}
        self.camera_id = camera_id
        self.macs = list(macs)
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
                if command == camera_identity.READ_COMMAND:
                    lines = [f"id {camera.camera_id}"] + [f"mac eth{i} {m}" for i, m in enumerate(camera.macs)]
                    return 0, "\n".join(lines)
                if command.startswith("printf '%s\\n' "):
                    camera.camera_id = command.split()[2]
                    return 0, ""
                if command.startswith("echo free="):
                    return 0, "free=50000"
                if command.startswith("zerotier-cli info"):
                    return (
                        (0, "200 info 89e92ceee5 1.14.2 ONLINE")
                        if "/usr/sbin/zerotier-one" in camera.files
                        else (1, "")
                    )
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
    kw.setdefault("video_check", lambda host: True)
    kw.setdefault("zerotier_binary", None)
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
    assert info["v"] == VERSION and info["password"] == "own" and info["agent"] and info["guard"] and info["video"]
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


def test_in_a_group_the_groups_password_is_set_and_an_unknown_password_is_said(binary):
    # Owner, 2026-12-06 («Б»): the group's one password goes onto group cameras too (camera_passwords picks it).
    passwords = Passwords()
    prep, devices = make(binary, Camera(), passwords=passwords, group_active=lambda: True)
    prep.check()
    assert passwords.calls == [("c1", "192.168.1.10")] and devices.prepared["c1"]["password"] == "own"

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


def test_no_video_no_home_screen_and_a_reset_camera_is_prepared_again(binary):
    prep, devices = make(binary, Camera(), video_check=lambda host: False)
    prep.check()
    assert devices.prepared == {} and "не віддає відео" in prep.stateText("c1")

    passwords = Passwords(own="refused")
    item = camera_item(openipcIdentity={"prepared": {"v": VERSION}})
    prep, devices = make(binary, Camera(), items=[item], passwords=passwords)
    prep.check()  # the 5-minute check: the camera no longer takes its own password
    assert item["openipcIdentity"] == {}, "prepared again"
    prep.check()
    assert devices.prepared["c1"]["v"] == VERSION


def test_prepare_again_by_hand(binary):
    item = camera_item(openipcIdentity={"prepared": {"v": VERSION, "agent": True}})
    prep, devices = make(binary, Camera(), items=[item])
    assert prep.preparedFor("c1")["agent"]
    prep.again("c1")
    prep.check()
    assert devices.prepared["c1"]["v"] == VERSION


def test_rtsp_answers_reads_the_video_description():
    import socket
    import threading

    server = socket.socket()
    server.bind(("127.0.0.1", 0))
    server.listen(1)
    port = server.getsockname()[1]

    def answer(reply):
        conn, _ = server.accept()
        conn.recv(1024)
        conn.sendall(reply)
        conn.close()

    from camera_prepare import rtsp_answers

    for reply, ok in (
        (b"RTSP/1.0 200 OK\r\nCSeq: 1\r\n\r\nv=0\r\nm=video 0 RTP/AVP 96\r\n", True),
        (b"RTSP/1.0 401 Unauthorized\r\nCSeq: 1\r\n\r\n", True),
        (b"RTSP/1.0 404 Not Found\r\nCSeq: 1\r\n\r\n", False),
    ):
        t = threading.Thread(target=answer, args=(reply,))
        t.start()
        assert rtsp_answers("127.0.0.1", port) is ok
        t.join()
    server.close()
    assert not rtsp_answers("127.0.0.1", port, timeout=0.5), "nothing there"


def test_unprepare_keeps_the_camera_on_the_home_screen(real_devices):
    d = real_devices
    did = d.addDevice("Квадрик", "OpenIPC", "192.168.1.10", 80, "Network", "")
    d.mark_prepared(did, {"v": VERSION})
    assert d.unprepare(did) and not d.unprepare(did)
    item = next(x for x in d.items if x["id"] == did)
    assert "prepared" not in item["openipcIdentity"] and [x["id"] for x in d.homeItems] == [did]


def test_start_flight_waits_only_for_a_camera_the_station_prepares(binary, tmp_path):
    """«Менше кнопок» (owner, 2026-12-05): «Почати політ» waits for «Підготовка камери»; never for a flight
    controller, never for a camera the station does not prepare."""
    items = [
        camera_item(),
        camera_item(id="ready", openipcIdentity={"prepared": {"v": VERSION}}),
        camera_item(id="far", host="8.8.8.8"),
    ]
    prep, devices = make(binary, Camera(refuse=True), items=items)
    assert prep.blockFor("c1") == {"state": "working", "text": "Готую камеру…", "problem": False}
    assert prep.blockFor("ready") == {} and prep.blockFor("far") == {} and prep.blockFor("nope") == {}
    prep.check()
    block = prep.blockFor("c1")
    assert block["problem"] and "пароль не заводський" in block["text"]

    prep, _ = make(tmp_path / "no-agent-in-this-build", Camera())
    assert prep.blockFor("c1") == {}, "a build without the agent never prepares: nothing to wait for"


def test_preparation_writes_the_id_on_the_camera_and_notes_its_mac(binary):
    camera = Camera()
    prep, devices = make(binary, camera)
    prep.check()
    assert camera.camera_id == "c1", "read back after writing"
    assert devices.prepared["c1"]["id"] is True
    assert devices.macs["c1"] == ("00:11:22:33:44:55", ["00:11:22:33:44:55"], None)


def test_a_camera_prepared_before_gets_only_its_id(binary):
    """2.0.48 cameras are not prepared again: only the id goes on them (and their MAC is noted)."""
    camera = Camera()
    item = camera_item(openipcIdentity={"prepared": {"v": VERSION}})
    prep, devices = make(binary, camera, items=[item], passwords=Passwords())
    prep._checked["c1"] = prep._clock()  # the password check was just done
    prep.check()
    assert camera.camera_id == "c1" and camera_agent.AGENT not in camera.files
    assert devices.macs["c1"][2] == {"id": True}


def test_a_camera_that_says_it_is_another_saved_one_swaps_the_addresses(binary):
    camera = Camera(camera_id="c2")
    items = [camera_item(), camera_item(id="c2", host="192.168.1.11", openipcIdentity={"prepared": {"v": VERSION}})]
    prep, devices = make(binary, camera, items=items)
    prep.check()
    assert devices.took == ("c2", "192.168.1.10", "c1")
    assert camera.camera_id == "c2" and camera_agent.AGENT not in camera.files, "nothing written on it"
    assert devices.prepared == {}


def test_a_camera_named_by_another_station_keeps_its_id(binary):
    camera = Camera(camera_id="0123456789abcdef0123456789abcdef")
    passwords = Passwords()
    passwords.has_own = lambda did: False
    prep, devices = make(binary, camera, passwords=passwords)
    prep.check()
    assert devices.adopted == ("c1", "0123456789abcdef0123456789abcdef")
    assert camera.camera_id == "0123456789abcdef0123456789abcdef" and devices.prepared == {}


def test_an_unknown_password_points_to_flashing():
    import camera_prepare

    assert "Прошити через адаптер" in camera_prepare.TEXT["no-access"]


def test_zerotier_is_installed_when_the_camera_has_none(binary, tmp_path):
    # Owner, 2026-12-06 «А»: the station puts our ZeroTier 1.14.2 on the camera, like the agent.
    import camera_zerotier

    zt = tmp_path / "zerotier-one-armv7"
    zt.write_bytes(b"ELF zerotier")
    camera = Camera()
    prep, devices = make(binary, camera, zerotier_binary=zt)
    prep.check()
    assert camera.files[camera_zerotier.PROGRAM] == zt.read_bytes()
    assert camera.files[camera_zerotier.INIT] == camera_zerotier.INIT_SCRIPT.encode()
    assert devices.prepared["c1"]["zerotier"] == "ours" and devices.prepared["c1"]["v"] == VERSION


def test_no_zerotier_build_never_keeps_a_camera_off_the_home_screen(binary):
    camera = Camera()
    prep, devices = make(binary, camera)
    prep.check()
    assert devices.prepared["c1"]["zerotier"] == "no-build" and "c1" in devices.prepared
