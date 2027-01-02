"""«Підготовка камери» after flashing: only Uhiles (owner, 2026-12-08): its id, its own parts checked, then the camera
is on the home screen; any other firmware is «needs-flash»."""

import gc
import re

import pytest
from PySide6.QtCore import QCoreApplication, QObject, Signal

import camera_identity
import camera_pace
import camera_prepare
import camera_setup
import devices as devices_module
import firmware_pin
from camera_prepare import VERSION, CameraPreparation
from devices_routeaware import Devices as RealDevices

APP = QCoreApplication.instance() or QCoreApplication([])
OURS_RELEASE = 'NAME=Uhiles\nBUILD_OPTION=uhyliant\nUHYLIANT_VERSION="{}"\n'.format(
    firmware_pin.OWN["ssc30kq"]["version"]
)
OFFICIAL_RELEASE = 'NAME=OpenIPC\nBUILD_OPTION=lite\nOPENIPC_VERSION="2.6.12.05"\n'


class Devices(QObject):
    changed = Signal()

    def __init__(self, items):
        super().__init__()
        self.items = items
        self.prepared = {}

    def mark_prepared(self, did, info):
        self.prepared[did] = info

    def note_camera_identity(self, did, mac="", macs=(), prepared=None, chip=""):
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
    def __init__(self, refuse=False, camera_id="", macs=("00:11:22:33:44:55",), release=OURS_RELEASE, encoder=True):
        self.release = release
        self.encoder = encoder
        self.camera_id = camera_id
        self.macs = list(macs)
        self.ran = []
        self.refuse = refuse

    def shell(self, host, user, password):
        camera = self

        class Session:
            def __enter__(self):
                if camera.refuse:
                    raise camera_setup.SetupError(camera.refuse if isinstance(camera.refuse, str) else "no-access")
                return self

            def __exit__(self, *a):
                return False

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
                if command == firmware_pin.RELEASE_COMMAND:
                    return 0, camera.release
                if command.startswith("pidof waybeam"):
                    return (0, "55") if camera.encoder else (1, "")
                return 0, ""

        return Session()


def camera_item(**kw):
    return dict({"id": "c1", "host": "192.168.1.10", "deviceGroup": "01", "openipcIdentity": {}}, **kw)


def make(camera, items=None, passwords=None, **kw):
    devices = Devices(items or [camera_item()])
    kw.setdefault("sleep", lambda s: None)
    prep = CameraPreparation(devices, passwords or Passwords(), camera.shell, run_async=False, timer=False, **kw)
    return prep, devices


def test_uhiles_is_checked_and_goes_to_the_home_screen():
    camera = Camera()
    prep, devices = make(camera)
    prep.check()
    assert camera_prepare.OURS_CHECK in camera.ran, "the image's agent, guard and «forget» are only checked"
    info = devices.prepared["c1"]
    assert info["v"] == VERSION and info["ours"] and info["password"] == "key" and info["agent"] and info["video"]
    assert prep.stateText("c1") == ""


def test_nothing_while_armed_and_an_unknown_login_is_said():
    camera = Camera()
    prep, devices = make(camera, armed=lambda: True)
    prep.check()
    assert camera.ran == [] and devices.prepared == {}, "not while the drone is known armed"

    prep, devices = make(Camera(refuse=True))
    prep.check()
    assert devices.prepared == {} and "пароль не заводський" in prep.stateText("c1")


def test_a_prepared_camera_is_checked_after_the_group_has_said_who_flies_and_the_flight_does_not_wait():
    """Bench 2.1.54-rc14: a station that has just started never logs in to a camera another one may be flying."""
    asked, alone, flying = [], [True], [False]

    class Own(Passwords):
        def has_own(self, device_id):
            return True

        def own_state(self, device_id, host):
            asked.append(device_id)
            return "ok"

    item = camera_item(openipcIdentity={"prepared": {"v": VERSION, "id": "x"}})
    prep, _devices = make(
        Camera(), items=[item], passwords=Own(), presence=lambda d: "online", flying=lambda d: flying[0]
    )
    prep.leave_alone = lambda device_id: alone[0]
    prep.look()
    prep.check()
    assert asked == [] and prep.blockFor("c1") == {}, "«▶» is free: its pilot may be coming back after a crash"
    alone[0], flying[0] = False, True
    prep.check()
    assert asked == [], "opened meanwhile: after the flight"
    flying[0] = False
    prep.check()
    assert asked == ["c1"] and prep.blockFor("c1") == {}
    prep.check()
    assert asked == ["c1"]


@pytest.mark.parametrize("word", ("free", "flown"))
def test_a_camera_back_after_a_new_battery_is_checked_before_the_flight_while_it_is_asked_who_flies(word):
    """Review of PR 1089: «being asked» was taken for «flown»: «▶» opened at once and the check came up to 300 s later,
    so an outdated camera could fly."""
    asked, clock, online, state = [], [1000.0], ["online"], [""]

    class Own(Passwords):
        def has_own(self, device_id):
            return True

        def own_state(self, device_id, host):
            asked.append(clock[0])
            return "ok"

    item = camera_item(openipcIdentity={"prepared": {"v": VERSION, "id": "x"}})
    prep, _devices = make(
        Camera(),
        items=[item],
        passwords=Own(),
        presence=lambda d: online[0],
        flying=lambda d: False,
        clock=lambda: clock[0],
    )
    prep.look()
    prep.check()
    assert len(asked) == 1
    clock[0] += 60
    online[0] = "off"
    prep.look()
    clock[0] += 30
    online[0], state[0] = "online", "asked"
    prep.leave_alone = lambda d: state[0] != "free"
    prep.flown_by_other = lambda d: state[0] == "flown"
    prep.being_asked = lambda d: state[0] == "asked"
    prep.look()
    assert prep.blockFor("c1")["state"] == "waiting"
    prep.check()
    assert prep.blockFor("c1")["state"] == "waiting" and len(asked) == 1
    clock[0] += camera_prepare.PREPARED_WAIT_S - 1
    assert prep.blockFor("c1")["state"] == "waiting"
    state[0] = word
    if word == "flown":
        prep.check()
        assert prep.blockFor("c1") == {} and len(asked) == 1, "it may only be watched"
        clock[0] += 100
        state[0] = "free"
    else:
        clock[0] += 2  # a second later than «▶» waits
    soon = []
    prep._soon = lambda: soon.append(1)
    prep._look_if_free()
    assert soon == [1]
    prep.check()
    assert len(asked) == 2 and prep.blockFor("c1") == {}, "checked at once, not 5 minutes later"


OLD_RELEASE = re.sub(r"(?m)^(UHYLIANT_VERSION=).*$", r"\g<1>2.1.1", OURS_RELEASE)


def flown_outdated(v=VERSION):
    """An outdated camera that a station outside the group flies: → (prep, its camera, what camera_agent says)"""
    said = {"word": "fresh", "asked": 0, "answers": True, "flown": []}
    camera = Camera(release=OLD_RELEASE)
    item = camera_item(openipcIdentity={"prepared": {"v": v, "id": "x"}})
    prep, _devices = make(camera, items=[item], presence=lambda d: "online", flying=lambda d: False)
    prep.leave_alone = prep.flown_by_other = lambda d: bool(said["word"])
    prep.flown_word = lambda d: said["word"]

    def ask(_device):
        said["asked"] += 1
        return said["answers"]

    prep.ask_who_flies = ask
    prep.flyNow.connect(said["flown"].append)
    prep.look()
    prep.check()
    prep.release_told("c1", OLD_RELEASE)
    prep.flyer_told("c1")
    return prep, camera, said


@pytest.mark.parametrize("v", (VERSION, VERSION - 1))
def test_an_outdated_camera_another_station_flies_may_be_watched(v):
    """Fourth review of PR 1089, 2: «▶» was shut for a station outside the group: no watching, no takeover after 20 s."""
    prep, camera, said = flown_outdated(v)
    block = prep.blockFor("c1")
    assert not block.get("state") and not block.get("ask") and block["update"]["from"] == "2.1.1"
    assert prep.askFirst("c1") is False and said["asked"] == 0, "opened at once"
    prep.release_told("c1", "")
    assert prep.updateFor("c1"), "not read: not changed"
    prep.release_told("c1", OURS_RELEASE)
    assert prep.updateFor("c1") == {} and prep.blockFor("c1").get("state") != "update", "updated by its pilot meanwhile"
    prep.release_told("c1", OLD_RELEASE)
    assert camera.ran == [], "not one login"
    said["word"] = ""
    prep.flyer_told("c1")
    assert prep.blockFor("c1")["state"] == "update", "landed: the update first, as ever"
    prep.check()
    assert camera.ran, "the full check, as soon as it is free"


@pytest.mark.parametrize("word", ("old", ""))  # "": it has just run out and nobody has asked again yet
@pytest.mark.parametrize("answer", ("fresh", "", "none"))
def test_an_old_word_is_asked_again_by_the_press(word, answer):
    prep, _camera, said = flown_outdated()
    said["word"] = word
    block = prep.blockFor("c1")
    assert block["ask"] and not block.get("state"), "«▶» can be pressed"
    assert prep.askFirst("c1") is True and prep.askFirst("c1") is True and said["asked"] == 1, "a double click"
    assert prep.blockFor("c1")["state"] == "waiting" and prep.armBlockFor("c1") == {} and said["flown"] == []
    if answer == "none":  # the camera did not answer in time: what was known last decides
        prep._end_press("c1")
        answer = word
    else:
        said["word"] = answer
        prep.flyer_told("c1")
    assert said["flown"] == (["c1"] if answer else [])
    assert prep.blockFor("c1").get("state") == (None if answer else "update")
    prep._end_press("c1")
    assert len(said["flown"]) <= 1, "opened once"


def test_the_start_that_follows_the_answer_does_not_ask_again():
    prep, _camera, said = flown_outdated()
    said["word"], again = "old", []
    prep.flyNow.connect(lambda d: again.append(prep.askFirst(d)))
    prep.askFirst("c1")
    prep.flyer_told("c1")  # the login failed: the word is the old one, and the person waits for the picture
    assert again == [False] and said["asked"] == 1


def test_a_press_whose_first_login_failed_waits_for_the_next_one():
    prep, _camera, said = flown_outdated()
    said["word"] = ""
    prep.being_asked = lambda d: True
    prep.askFirst("c1")
    prep.flyer_told("c1")
    assert said["flown"] == [] and prep.blockFor("c1")["state"] == "waiting"
    said["word"] = "fresh"
    prep.flyer_told("c1")
    assert said["flown"] == ["c1"]


def test_a_press_the_station_can_answer_itself_does_not_wait():
    prep, _camera, said = flown_outdated()
    said.update(word="", answers=False)
    assert prep.askFirst("c1") is True
    assert said["flown"] == [] and prep.blockFor("c1")["state"] == "update"


def test_the_version_told_never_hides_that_the_camera_says_it_is_flown():
    """Its notes say «armed» (a station with an older agent): main's «flown» stays."""
    prep, _camera, said = flown_outdated()
    said["word"] = ""
    prep._told_flown.clear()
    prep._updates.clear()
    prep._flown("c1")
    prep.release_told("c1", OLD_RELEASE)
    assert prep.updateFor("c1") and prep.states["c1"] == "flown" and prep.blockFor("c1") == {}


@pytest.mark.parametrize("cut", ("NAME=Uhiles\nBUILD_OPTION=uhyliant\n", 'UHYLIANT_VERSION="9.9.9"\n', "NAME=Uhi"))
def test_half_a_version_does_not_clear_a_known_update(cut):
    """Fourth review, 3."""
    prep, _camera, _said = flown_outdated()
    prep.release_told("c1", cut)
    assert prep.updateFor("c1")


def test_looking_whether_a_camera_is_free_never_asks_the_camera():
    asks = []
    prep, _devices = make(Camera())
    prep.leave_alone = lambda d: bool(asks.append(d)) or True
    prep.flown_by_other, prep.being_asked = lambda d: True, lambda d: False
    prep.check()
    assert asks == ["c1"]
    for _ in range(60):
        prep._look_if_free()
        prep.blockFor("c1")
    assert asks == ["c1"]


def test_a_camera_not_prepared_waits_too_but_not_the_one_being_added():
    camera = Camera()
    prep, devices = make(camera)
    alone, soon = [True], []
    prep.leave_alone = lambda device_id: alone[0]
    prep.check()
    assert camera.ran == []
    prep._soon = lambda: soon.append(1)
    prep._look_if_free()
    assert not soon
    alone[0] = False
    prep._look_if_free()
    assert soon == [1], "checked within a second once it is free, not at the next round"
    del prep._soon
    alone[0] = True
    prep.drive("c1")
    prep.check()
    assert camera.ran and "c1" in devices.prepared


def test_any_other_firmware_is_flashed_never_prepared():
    """Owner, 2026-12-08: only Uhiles; the official OpenIPC firmware is only something to flash Uhiles from."""
    camera = Camera(release=OFFICIAL_RELEASE)
    prep, devices = make(camera, items=[camera_item(onboardingState="adding")])
    prep.check()
    assert devices.prepared == {} and prep.stateText("c1") == camera_prepare.TEXT["needs-flash"]
    assert camera_prepare.OURS_CHECK not in camera.ran and not any("chpasswd" in c for c in camera.ran)


def test_prepared_archived_and_other_devices_are_skipped():
    camera = Camera()
    items = [
        camera_item(openipcIdentity={"prepared": {"v": VERSION}}),
        camera_item(id="c2", archived=True),
        camera_item(id="c3", deviceGroup="02"),
        camera_item(id="c4", host="8.8.8.8"),
    ]
    prep, devices = make(camera, items=items)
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


def test_no_video_no_home_screen_and_a_reset_camera_is_prepared_again():
    prep, devices = make(Camera(encoder=False))
    prep.check()
    assert devices.prepared == {} and "не віддає відео" in prep.stateText("c1")

    passwords = Passwords(own="refused")
    item = camera_item(openipcIdentity={"prepared": {"v": VERSION}})
    prep, devices = make(Camera(), items=[item], passwords=passwords)
    prep.check()  # the 5-minute check: the camera no longer takes its own password
    assert item["openipcIdentity"] == {}, "prepared again"
    prep.check()
    assert devices.prepared["c1"]["v"] == VERSION


class Booting(Camera):
    """Up for ``up`` s (None = it does not say); pids(up) = Waybeam's process then, "" = none."""

    def __init__(self, up, pids, **kw):
        super().__init__(**kw)
        self.start, self.tells, self.pids, self.now, self.asked = up or 0.0, up is not None, pids, 0.0, 0

    def sleep(self, seconds):
        self.now += seconds

    def shell(self, host, user, password):
        session = super().shell(host, user, password)
        run = session.run

        def answer(command):
            up = self.start + self.now
            if command == camera_pace.UPTIME_COMMAND:
                return (0, str(int(up))) if self.tells else (1, "")
            if command == camera_prepare.VIDEO_COMMAND:
                self.asked += 1
                pid = self.pids(up)
                return (0, pid) if pid else (1, "")
            return run(command)

        session.run = answer
        return session


def booting(up, pids, **kw):
    camera = Booting(up, pids, **kw)
    prep, devices = make(camera, clock=lambda: camera.now, sleep=camera.sleep)
    prep.check()
    return camera, prep, devices


@pytest.mark.parametrize("up", [4.0, None])
@pytest.mark.parametrize("starts", [14.6, 40.0])
def test_waybeam_that_starts_late_is_waited_for(up, starts):
    """Trial 2.1.54-rc2: after its update the camera answered before Waybeam ran, and the station said «не віддає відео»."""
    camera, prep, devices = booting(up, lambda t: "812" if t >= starts else "")
    assert devices.prepared["c1"]["video"] and prep.stateText("c1") == ""
    assert camera.start + camera.now <= starts + 2 * camera_prepare.VIDEO_ASK_S, "no longer than it needs"


def test_a_camera_already_ready_is_asked_once_and_never_waits():
    camera, prep, devices = booting(4.0, lambda t: "812")
    assert devices.prepared["c1"]["video"] and camera.now == 0 and camera.asked == 1


@pytest.mark.parametrize("up, longest", [(4.0, 60), (None, 64), (5000.0, 16)])
def test_waybeam_that_never_starts_is_still_a_fault(up, longest):
    camera, prep, devices = booting(up, lambda t: "")
    assert devices.prepared == {} and prep.states["c1"] == "no-video"
    assert camera_prepare.VIDEO_AGAIN_S <= camera.now <= longest, "a camera long up is not waited for a whole boot"


def test_waybeam_that_dies_again_and_again_is_a_fault():
    camera, prep, devices = booting(6.0, lambda t: str(int(t)) if int(t) % 4 == 0 else "")
    assert devices.prepared == {} and prep.states["c1"] == "no-video"


def test_a_link_lost_while_waiting_is_tried_again_and_keeps_who_got_access(monkeypatch):
    def pids(up):
        if up > 10:
            raise OSError("the link broke")
        return ""

    links = {"peers": {"state": "ok", "added": ["Ноутбук"]}}
    monkeypatch.setattr(CameraPreparation, "_link_steps", lambda self, session, device_id: links)
    camera, prep, devices = booting(4.0, pids)
    assert devices.prepared == {} and prep.states["c1"] == "failed", "not «no video»: nobody saw that"
    assert len(prep.access_notes()) == 1 and "Ноутбук" in prep.access_notes()[0]


def test_a_camera_without_our_parts_does_not_wait_for_video(monkeypatch):
    monkeypatch.setattr(camera_prepare, "OURS_CHECK", "pidof waybeam-parts")  # the fake camera answers 1 to it
    camera, prep, devices = booting(4.0, lambda t: "", encoder=False)
    assert prep.states["c1"] == "failed" and camera.now == 0


def test_a_switched_off_camera_says_nothing_about_preparing():
    """Owner, 2026-12-09 (after 2.1.0, the camera off): the card said «Не вдалося підготувати камеру» under «Не в
    мережі». A camera that does not answer is «offline»: no text, no problem, looked at again in 15 s, and prepared
    as soon as it answers."""
    camera = Camera(refuse="unreachable")
    prep, devices = make(camera)
    prep.check()
    assert prep.states["c1"] == "offline" and prep.blockFor("c1") == {} and prep.stateText("c1") == ""
    assert prep._next["c1"] <= prep._clock() + camera_prepare.OFFLINE_RETRY_S
    prep._next.pop("c1")
    camera.refuse = False
    prep.check()
    assert "c1" in devices.prepared and "c1" not in prep.states


def test_preparation_is_said_only_after_the_camera_answers():
    """Owner, 2.1.31: «нащо готую камеру, якщо вона офлайн» — nothing about preparing until the camera is reached."""
    seen = []
    camera = Camera()
    prep, devices = make(camera)
    shell = camera.shell

    def slow_shell(*login):  # what the card says while the station is still connecting
        seen.append(prep.blockFor("c1").get("text", ""))
        return shell(*login)

    prep._shell = slow_shell
    prep.check()
    assert seen[0] == "", "connecting: not «Готую камеру…» yet"
    assert seen[-1] == "Готую камеру…", "it answered: the preparation really runs"
    assert "c1" in devices.prepared


def test_a_camera_that_does_not_answer_never_says_it_is_prepared():
    texts = []
    prep, devices = make(Camera(refuse="unreachable"))
    prep.changed.connect(lambda: texts.append(prep.blockFor("c1").get("text", "")))
    prep.check()
    prep._next.pop("c1")
    prep.check()
    assert not any(texts), texts


def test_prepare_again_by_hand():
    item = camera_item(openipcIdentity={"prepared": {"v": VERSION, "agent": True}})
    prep, devices = make(Camera(), items=[item])
    assert prep.preparedFor("c1")["agent"]
    prep.again("c1")
    prep.check()
    assert devices.prepared["c1"]["v"] == VERSION


def test_unprepare_keeps_the_camera_on_the_home_screen(real_devices):
    d = real_devices
    did = d.addDevice("Квадрик", "OpenIPC", "192.168.1.10", 80, "Network", "")
    d.mark_prepared(did, {"v": VERSION})
    assert d.unprepare(did) and not d.unprepare(did)
    item = next(x for x in d.items if x["id"] == did)
    assert "prepared" not in item["openipcIdentity"] and [x["id"] for x in d.homeItems] == [did]


def test_start_flight_waits_only_for_a_camera_the_station_prepares():
    """«Менше кнопок» (owner, 2026-12-05): «Почати політ» waits for «Підготовка камери»; never for a flight
    controller, never for a camera the station does not prepare."""
    items = [
        camera_item(),
        camera_item(id="ready", openipcIdentity={"prepared": {"v": VERSION}}),
        camera_item(id="far", host="8.8.8.8"),
    ]
    prep, devices = make(Camera(refuse=True), items=items)
    assert prep.blockFor("c1") == {"state": "waiting", "text": "", "problem": False}, "flight waits, nothing said"
    assert prep.blockFor("ready") == {} and prep.blockFor("far") == {} and prep.blockFor("nope") == {}
    prep.check()
    block = prep.blockFor("c1")
    assert block["problem"] and "пароль не заводський" in block["text"]


def test_preparation_writes_the_id_on_the_camera_and_notes_its_mac():
    camera = Camera()
    prep, devices = make(camera)
    prep.check()
    assert camera.camera_id == "c1", "read back after writing"
    assert devices.prepared["c1"]["id"] is True
    assert devices.macs["c1"] == ("00:11:22:33:44:55", ["00:11:22:33:44:55"], None)


def test_a_camera_prepared_before_gets_only_its_id():
    """2.0.48 cameras are not prepared again: only the id goes on them (and their MAC is noted)."""
    camera = Camera()
    item = camera_item(openipcIdentity={"prepared": {"v": VERSION}})
    prep, devices = make(camera, items=[item], passwords=Passwords())
    prep._checked["c1"] = prep._clock()  # the password check was just done
    prep.check()
    assert camera.camera_id == "c1" and camera_prepare.OURS_CHECK not in camera.ran
    assert devices.macs["c1"][2] == {"id": True}


def test_a_camera_that_says_it_is_another_saved_one_swaps_the_addresses():
    camera = Camera(camera_id="c2")
    items = [camera_item(), camera_item(id="c2", host="192.168.1.11", openipcIdentity={"prepared": {"v": VERSION}})]
    prep, devices = make(camera, items=items)
    prep.check()
    assert devices.took == ("c2", "192.168.1.10", "c1")
    assert camera.camera_id == "c2" and camera_prepare.OURS_CHECK not in camera.ran, "nothing done on it"
    assert devices.prepared == {}


def test_a_camera_named_by_another_station_keeps_its_id():
    camera = Camera(camera_id="0123456789abcdef0123456789abcdef")
    passwords = Passwords()
    passwords.has_own = lambda did: False
    prep, devices = make(camera, passwords=passwords)
    prep.check()
    assert devices.adopted == ("c1", "0123456789abcdef0123456789abcdef")
    assert camera.camera_id == "0123456789abcdef0123456789abcdef" and devices.prepared == {}


def test_an_unknown_password_points_to_flashing():
    import camera_prepare

    assert "Прошити через адаптер" in camera_prepare.TEXT["no-access"]


def test_the_5_minute_check_waits_while_the_agent_answers_and_the_camera_runs_on(monkeypatch):
    """Owner's camera, 2026-12-09: SSH logins while the agent answered. A camera whose agent answers and has run since
    the last check was not reset, reflashed or updated by hand (each restarts it): no login for the check."""
    import camera_journal

    camera_journal.clear()
    now = {"t": 1000.0}
    item = camera_item(openipcIdentity={"prepared": {"v": VERSION}})
    prep, _ = make(Camera(), items=[item], clock=lambda: now["t"])
    rechecks = []
    real = prep._recheck
    prep._recheck = lambda did, host: rechecks.append(did) or real(did, host)
    prep.check()
    assert rechecks == ["c1"], "checked once at the start"
    camera_journal.heard("192.168.1.10", agent=True, state={"uptimeS": 5000}, device="c1")
    now["t"] += camera_prepare.RECHECK_S + 1
    prep.check()
    assert rechecks == ["c1"], "agent answers, camera up since: no login"
    camera_journal.heard("192.168.1.10", agent=True, state={"uptimeS": 20}, device="c1")
    prep.check()
    assert rechecks == ["c1", "c1"], "the camera restarted since: checked again"
    camera_journal.clear()


def test_a_uhiles_camera_is_logged_into_with_the_station_key_only_even_while_its_prepared_note_is_gone():
    """Owner's camera after «Оновити» 2026-12-10: the search dropped «prepared» (a new build); the station then tried
    passwords (its own, the factory one, other cameras') on a key-only camera: refused logins, the window never ended."""

    class KeyPasswords(Passwords):
        def __init__(self, ours):
            super().__init__()
            self.ours = ours

        def key_only(self, did):
            return self.ours

        def key_logins(self, device_id=""):
            return [("root", "KEY")]

        def logins(self, host):
            return [("root", "own"), ("root", "12345"), ("root", "KEY")]

        def with_factory(self, host):
            return [("root", "12345")]

        def own(self, did):
            return [("root", "other-camera")]

    tried = []
    camera = Camera()
    shell = camera.shell

    def logging_shell(host, user, password):
        tried.append(password)
        return shell(host, user, password)

    items = [camera_item(), camera_item(id="c2", host="192.168.1.11")]
    prep, devices = make(camera, items=items, passwords=KeyPasswords(True))
    prep._shell = logging_shell
    assert prep._identity_logins("c1", "192.168.1.10", factory=True) == [("root", "KEY")]
    prep.check()
    assert devices.prepared["c1"]["ours"] and tried and set(tried) == {"KEY"}, tried
    # Being updated from Uhiles to Uhiles counts too, whatever the record says.
    prep2, _ = make(Camera(), passwords=KeyPasswords(False))
    assert ("root", "12345") in prep2._identity_logins("c1", "192.168.1.10", factory=True)
    prep2._updates["c1"] = {"family": "uhyliant", "label": "Uhiles 0.2.16"}
    assert prep2._identity_logins("c1", "192.168.1.10", factory=True) == [("root", "KEY")]


def test_a_group_camera_gets_exactly_the_groups_station_keys():
    """Audit 2026-12-15, №5: who may log in to a group camera with our firmware is the group's member list (the group's
    server), this station's own key always kept; outside a group, or before the list came, nothing is touched."""
    import station_ssh_key

    own = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOwn uhyliant-station"
    other = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOther uhyliant-station"

    class Key:
        def public_line(self):
            return own

    passwords = Passwords()
    passwords.ssh_key = Key()
    camera = Camera()
    prep, _ = make(camera, passwords=passwords, group_active=lambda d="": True, station_keys=lambda: [other])
    prep.check()
    assert station_ssh_key.READ_CAMERA_KEYS in camera.ran
    assert station_ssh_key.camera_keys_command([own, other]) in camera.ran

    for active, keys in ((False, [other]), (True, None)):
        camera = Camera()
        prep, _ = make(
            camera, passwords=passwords, group_active=lambda d="", a=active: a, station_keys=lambda k=keys: k
        )
        prep.check()
        assert not any("station_keys" in c for c in camera.ran), (active, keys)


def test_a_group_list_the_camera_has_not_finished_with_is_asked_again():
    """Kept with the camera's record, also over a restart of the station, until the camera says that it is done."""
    from types import SimpleNamespace

    prepared = {"ours": True, "wireguard": {"state": "ok"}, "keysLater": True}
    kept = []
    devices = SimpleNamespace(
        items=[{"id": "c1", "openipcIdentity": {"prepared": prepared}}],
        mark_prepared=lambda device_id, value: kept.append(dict(value)),
    )
    step = camera_prepare.CameraPreparation
    prep = SimpleNamespace(
        _devices=devices,
        _refusals={},
        _wg_next={"c1": 1},
        _clock=lambda: 0,
        _pass_due=lambda *_: False,
        _peers_due=lambda *_: False,
        changed=SimpleNamespace(emit=lambda: None),
        _soon=lambda: None,
        _busy="c1",
    )
    answer = {"state": "done", "wireguard": {"state": "ok"}, "keys": "later"}
    step._wg_done(prep, "c1", answer)
    assert prep._wg_next == {"c1": 1} and kept[-1]["keysLater"], "asked again in 5 minutes"
    step._wg_done(prep, "c1", dict(answer, keys="same"))
    assert "keysLater" not in kept[-1] and prep._wg_next == {}


def test_the_camera_gets_its_cloud_pass_on_the_ground_once_and_never_someone_elses(monkeypatch):
    """Plan «акаунти і групи», step 4: the camera's own pass to the cloud (camera_pass): put on it when it has none
    (or this account's earlier one), pinned in the cloud; another person's pass and an older firmware are left alone;
    never while armed."""
    import camera_pass
    import wireguard_hub

    current, older = camera_pass.new_pass(), camera_pass.new_pass()
    pinned = []
    monkeypatch.setattr(
        camera_pass, "register", lambda key, value, old="", **_: pinned.append((key, value, old)) or True
    )

    class WithPass(Passwords):
        def cloud_pass(self, did, create=True):
            return {"current": current, "previous": [older]}

    class PassCamera(Camera):
        def __init__(self, held, **kw):
            super().__init__(**kw)
            self.held = held  # what `uhwg token hash` says (None: an older firmware without it)

        def shell(self, host, user, password):
            session = super().shell(host, user, password)
            camera, run = self, session.run

            def answer(command):
                if command == camera_pass.HASH_COMMAND:
                    camera.ran.append(command)
                    return (0, camera.held) if camera.held is not None else (1, "usage: uhwg pubkey|set")
                if command == camera_pass.set_command(current):
                    camera.ran.append("token set")
                    camera.held = camera_pass.pass_hash(current)
                    return 0, ""
                if command == wireguard_hub.PUBKEY_COMMAND:
                    return 0, "K" * 43 + "=\n"
                return run(command)

            session.run = answer
            return session

    cases = (
        ("none", True, "ok"),
        (camera_pass.pass_hash(older), True, "ok"),  # rotated
        (camera_pass.pass_hash(current), False, "ok"),  # already there: only pinned
        (camera_pass.pass_hash("z" * 40), False, "other"),
        (None, False, "old"),
    )
    for held, sets, state in cases:
        pinned.clear()
        camera = PassCamera(held)
        prep, devices = make(camera, passwords=WithPass())
        prep.check()
        noted = devices.prepared["c1"]["cloudPass"]
        assert noted["state"] == state, held
        assert ("token set" in camera.ran) == sets, held
        if state == "ok":
            assert noted["cloud"] and noted["hash"] == camera_pass.pass_hash(current)[:16]
            assert pinned[0] == ("K" * 43 + "=", current, "")
        else:
            assert pinned == []
    # armed: the preparation does not even start
    camera = PassCamera("none")
    prep, devices = make(camera, passwords=WithPass(), armed=lambda: True)
    prep.check()
    assert "token set" not in camera.ran


@pytest.mark.parametrize(
    "answers, state, word",
    [
        ([(127, "")] * 2, "failed", "не відповіла"),  # no uhwg (CI 2026-12-24: taken for an older firmware, for ever)
        ([(0, "")] * 2, "failed", "не відповіла"),
        ([(0, ""), (0, "none")], "ok", ""),  # one empty answer: asked again at once
        ([(1, "")], "old", ""),
        ([(0, "none"), (0, "none")], "failed", "не записала"),  # it said yes and kept nothing
    ],
)
def test_a_pass_that_did_not_get_onto_the_camera_is_said_and_tried_again(monkeypatch, answers, state, word):
    from types import SimpleNamespace

    import camera_journal
    import camera_pass
    import camera_prepare
    import wireguard_hub

    current = camera_pass.new_pass()
    said = []
    monkeypatch.setattr(camera_pass, "register", lambda *a, **k: True)
    monkeypatch.setattr(camera_journal, "note", lambda host, action, result="", **_: said.append(f"{host} {action}"))
    left = list(answers)

    def run(command):
        if command == camera_pass.HASH_COMMAND:
            return left.pop(0) if left else (0, camera_pass.pass_hash(current))
        return 0, "K" * 43 + "=" if command == wireguard_hub.PUBKEY_COMMAND else ""

    station = SimpleNamespace(
        _armed=lambda: False, _passwords=SimpleNamespace(cloud_pass=lambda device: {"current": current})
    )
    session = SimpleNamespace(run=run, host="10.0.0.5")
    out = camera_prepare.CameraPreparation._pass_step(station, session, "c1")
    assert out["state"] == state and not left
    assert (len(said) == 1 and word in said[0] and "10.0.0.5" in said[0]) if word else said == []


def test_a_prepared_camera_without_its_pass_in_the_cloud_is_looked_at_again():
    import camera_pass

    current = camera_pass.new_pass()

    class WithPass(Passwords):
        def cloud_pass(self, did, create=True):
            return {"current": current, "previous": []}

    prep, _ = make(Camera(), passwords=WithPass())
    ok = {"state": "ok", "cloud": True, "hash": camera_pass.pass_hash(current)[:16]}
    assert not prep._pass_due("c1", {"cloudPass": ok})
    assert prep._pass_due("c1", {"cloudPass": dict(ok, cloud=False)}), "offline then: the cloud later"
    assert prep._pass_due("c1", {"cloudPass": dict(ok, hash="0" * 16)}), "a new pass (rotation)"
    assert prep._pass_due("c1", {})
    assert not prep._pass_due("c1", {"cloudPass": {"state": "old", "sure": True}})
    assert prep._pass_due("c1", {"cloudPass": {"state": "old"}}), "noted by an older station: perhaps only no answer"
    assert prep._pass_due("c1", {"cloudPass": {"state": "failed"}})
    assert prep._pass_due("c1", {"cloudPass": {"state": "no-store"}}), "the store did not answer once"
    plain, _ = make(Camera())
    assert not plain._pass_due("c1", {}), "a store without passes: nothing"


def test_what_the_screen_asks_reads_no_password_when_the_camera_is_looked_at_by_its_flash_mark():
    """«Почати політ» asks this 31 times in a row; each answer read a password from Windows' store (up to 403 ms, O11)."""
    passwords, read = Passwords(), []
    passwords.has_own = lambda did: read.append(did) or True
    done = {"v": VERSION, "flash": "x", "fw": firmware_pin.TAG}
    item = camera_item(onboardingState="ready", openipcIdentity={"prepared": done})
    prep, _ = make(Camera(), items=[item], passwords=passwords, marks=object())
    assert prep._rechecks(item) and not read
    prep, _ = make(Camera(), items=[item], passwords=passwords)
    assert prep._rechecks(item) and read == ["c1"], "no marks in this station: its own password decides, as before"


def _ours_item(by="", trust="own"):
    prepared = {
        "v": VERSION,
        "ours": True,
        "password": "key",
        "fw": "an older one",
        "flash": {"trust": trust, "by": by},
    }
    return camera_item(openipcIdentity={"prepared": prepared})


def _vaulted(tmp_path, vault, item):
    """A station with its real key parts over this (never the real) key store; the camera refuses every login."""
    from camera_passwords import CameraPasswords
    from flash_mark import FlashRegistry
    from station_ssh_key import StationSshKey

    devices = Devices([item])
    passwords = CameraPasswords(vault, devices, None, None)
    passwords.ssh_key = StationSshKey(vault)
    marks = FlashRegistry(vault, tmp_path / "marks.json")
    camera = Camera(refuse=True)
    prep = CameraPreparation(devices, passwords, camera.shell, run_async=False, timer=False, marks=marks)
    return prep, marks


class _FakeVault:
    available = True
    broken = False

    def __init__(self):
        self.items = {}

    def get(self, key):
        if self.broken:
            raise OSError("no store")
        return self.items.get(key)

    def put(self, key, value):
        if self.broken:
            raise OSError("no store")
        self.items[key] = bytes(value)


def test_a_key_store_windows_does_not_open_is_named_and_no_flashing_is_advised(tmp_path):
    vault = _FakeVault()
    vault.broken = True
    prep, _marks = _vaulted(tmp_path, vault, _ours_item("aabbccddeeff"))
    prep.check()
    text = prep.blockFor("c1")["text"]
    assert "сховище паролів" in text and "Прошивати камеру не треба" in text, text
    assert prep.flashFor("c1") == {} and prep.preparedFor("c1")["note"] == text


@pytest.mark.parametrize("read_first", ["pc_key", "ssh_key"])
def test_a_store_that_fails_after_one_key_was_read_is_named_too(tmp_path, read_first):
    import station_ssh_key

    vault = _FakeVault()
    prep, _marks = _vaulted(tmp_path, vault, _ours_item("aabbccddeeff"))
    passwords = prep._passwords
    passwords.pc_key = station_ssh_key.StationSshKey(vault, station_ssh_key.PC_KEY_NAME)
    passwords.ssh_key = station_ssh_key.StationSshKey(vault)
    assert getattr(passwords, read_first).login()
    vault.broken = True
    prep.check()
    text = prep.blockFor("c1")["text"]
    assert "сховище паролів" in text and "Прошивати камеру не треба" in text, text


def test_an_emptied_key_store_sends_to_the_account_and_a_refusal_alone_does_not(tmp_path):
    from flash_mark import station_id

    vault = _FakeVault()
    prep, marks = _vaulted(tmp_path, vault, _ours_item("aabbccddeeff"))  # signed by a key that is not there any more
    prep.again = lambda _id: None
    prep.check()
    assert "зник зі сховища паролів" in prep.blockFor("c1")["text"] and "«Акаунт»" in prep.blockFor("c1")["text"]
    assert "Якщо акаунта не було, інакше цей ключ не повернути" in prep.blockFor("c1")["text"], "said plainly"
    # the same refusal with the station's own key in place: another device at that address, as before
    prep, marks = _vaulted(tmp_path, vault, _ours_item(station_id(marks.public())))
    prep.check()
    assert prep.states["c1"] == "elsewhere" and "note" not in prep.preparedFor("c1")
    # a camera of the group carries somebody else's mark: nothing is missing here
    prep, _marks = _vaulted(tmp_path, vault, _ours_item("aabbccddeeff", trust="group"))
    prep.check()
    assert prep.states["c1"] == "elsewhere"


def test_a_prepared_camera_says_why_the_station_cannot_log_in(tmp_path):
    vault = _FakeVault()
    item = _ours_item("aabbccddeeff")
    item["openipcIdentity"]["prepared"]["fw"] = firmware_pin.TAG
    prep, _marks = _vaulted(tmp_path, vault, item)
    prep.check()
    assert "зник зі сховища паролів" in prep.preparedFor("c1")["note"]
    assert prep.blockFor("c1") == {}, "the flight itself does not wait for it"


def test_a_camera_of_another_account_is_named():
    assert "інший акаунт" in camera_prepare.refusal_text({"state": "ok"}, {"state": "other"})
