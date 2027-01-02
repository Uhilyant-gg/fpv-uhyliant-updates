"""«Додавання камери» (camera_add): one window from «found» to «on the home screen»."""

import pytest
from PySide6.QtCore import QCoreApplication, QObject, Signal

import camera_add


@pytest.fixture(scope="module", autouse=True)
def app():
    return QCoreApplication.instance() or QCoreApplication([])


class Devices(QObject):
    changed = Signal()

    def __init__(self):
        super().__init__()
        self.items = [{"id": "c1", "host": "192.168.1.10", "displayName": "Камера 1", "onboardingState": "found"}]

    def set_onboarding(self, did, state):
        self.items[0]["onboardingState"] = state
        self.changed.emit()

    def prepared(self):
        self.items[0].update(onboardingState="ready", openipcIdentity={"prepared": {"v": 1}})
        self.changed.emit()


class Prepare(QObject):
    changed = Signal()
    progress = Signal(str, str)

    def __init__(self):
        super().__init__()
        self.states, self.driven, self.agains, self.way, self.code = {}, [], [], "network", "none"

    def drive(self, did):
        self.driven.append(did)
        self.states.pop(did, None)  # as camera_prepare: an old answer is not this one

    def release(self, did):
        pass

    def busy_with(self, did):
        return False

    def again(self, did):
        self.agains.append(did)

    def stateText(self, did):
        return (
            "Оновіть станцію: на камері новіша прошивка Uhiles v9.9.9" if self.states.get(did) == "station-old" else ""
        )

    def flashFor(self, did):
        return {"way": self.way, "code": self.code} if self.states.get(did) == "needs-flash" else {}

    def say(self, did, state):
        self.states = {did: state}
        self.changed.emit()


class Reflash(QObject):
    changed = Signal()

    def __init__(self):
        super().__init__()
        self.job, self.started, self.keep, self.no_backup = {}, [], False, False

    def start(self, did, keep=False, no_backup=False, *, ground):
        if self.busy(did):
            return
        self.started.append(did)
        self.keep, self.no_backup = keep, no_backup
        self.job = {"state": "working", "text": "Передаю прошивку на камеру…"}
        self.changed.emit()

    def stateFor(self, did):
        return dict(self.job)

    def busy(self, did):
        return self.job.get("state") == "working"

    def waiting(self, did):
        return self.job.get("text") == camera_add.camera_reflash.TEXT["who-flies"]

    def give_up(self, did):
        self.given_up = did
        return True

    def ending(self, did):
        return self.busy(did) and getattr(self, "given_up", "") == did

    def finish(self, **job):
        self.job = job
        self.changed.emit()


def make():
    now = [0.0]
    devices, prepare, reflash = Devices(), Prepare(), Reflash()
    add = camera_add.CameraAdd(devices, prepare, reflash, clock=lambda: now[0], timer=False)
    return add, devices, prepare, reflash, now


def states(add):
    return {x["key"]: x["state"] for x in add.steps}


def test_untrusted_camera_one_question_then_flash_prepare_video_home():
    add, devices, prepare, reflash, now = make()
    add.start("c1")
    assert add.shown and add.phase == "check" and prepare.driven == ["c1"]
    assert devices.items[0]["onboardingState"] == "found", "not on the home screen while only looked at"
    prepare.say("c1", "needs-flash")
    assert add.asking and add.question == camera_add.QUESTION and "Uhiles" in add.question
    assert states(add) == {
        "check": "ok",
        "flash": "ask",
        "prepare": "wait",
        "video": "wait",
        "home": "wait",
    }
    assert reflash.started == [], "nothing is wiped before the answer"
    add.confirm()
    assert add.phase == "flash" and reflash.started == ["c1"] and not reflash.keep
    assert add.text == "" and states(add)["send"] == "work", "the step itself says it, with its bar"
    assert [x["key"] for x in add.steps] == ["check", "send", "write", "reboot", "prepare", "video", "home"]
    reflash.finish(state="done", text="Камеру прошито")
    assert add.phase == "reboot" and devices.items[0]["onboardingState"] == "adding"
    # The camera is away while it writes the firmware: tried again until it answers.
    prepare.say("c1", "failed")
    add.tick()
    assert prepare.agains == ["c1"] and add.phase == "reboot"
    prepare.progress.emit("c1", "checked")
    assert add.phase == "prepare"
    prepare.progress.emit("c1", "video")
    assert add.phase == "video"
    devices.prepared()
    assert add.phase == "done" and add.text.startswith("✓")
    assert set(states(add).values()) == {"ok"} and "claim" not in states(add), "an old firmware: no setup step"


def test_trusted_camera_is_never_flashed_or_asked():
    add, devices, prepare, reflash, now = make()
    add.start("c1")
    prepare.progress.emit("c1", "checked")
    assert add.phase == "prepare" and devices.items[0]["onboardingState"] == "adding"
    assert states(add)["flash"] == "skip"
    devices.prepared()
    assert add.phase == "done" and reflash.started == []
    assert states(add)["flash"] == "skip"


def test_cancel_at_the_question_leaves_the_camera_in_devices():
    add, devices, prepare, reflash, now = make()
    add.start("c1")
    prepare.say("c1", "needs-flash")
    add.close()
    assert not add.shown and reflash.started == [] and devices.items[0]["onboardingState"] == "found"


def test_a_camera_with_an_unknown_password_asks_for_a_reset_or_the_adapter():
    add, devices, prepare, reflash, now = make()
    add.start("c1")
    prepare.say("c1", "no-access")
    assert add.phase == "reset" and add.asksLogin and "Введіть пароль" in add.text and not add.asking
    add.knowsNot()
    assert add.phase == "reset" and not add.asksLogin and "Скиньте" in add.text
    assert states(add)["check"] == "ok" and states(add)["claim"] == "ask" and states(add)["flash"] == "wait"
    add.adapter()
    assert add.phase == "adapter" and reflash.started == []
    add.adapterFlashed("c1")
    assert add.phase == "prepare" and devices.items[0]["onboardingState"] == "adding"


def test_an_added_camera_that_no_longer_lets_the_station_in_has_a_place_for_its_password():
    """Audit 2.1.48, A1: «Введіть пароль камери в налаштуваннях» and no such field anywhere: the only way was the
    adapter. An added camera the station cannot log in to gets the same «Введіть пароль камери» step."""
    add, devices, prepare, reflash, now = make()
    devices.prepared()
    prepare.say("c1", "no-access")
    add.start("c1")
    assert add.shown and add.phase == "reset" and add.asksLogin and "Введіть пароль" in add.text
    assert reflash.started == [], "nothing is flashed for asking"
    add._checked.emit("login", {"device": "c1", "state": "ok"})  # «Увійти» with the right password
    assert add.phase == "check" and prepare.driven == ["c1"], "the preparation runs again with that password"
    prepare.say("c1", "no-access")
    assert add.phase == "reset", "refused again: asked again, never «готово»"
    add._checked.emit("login", {"device": "c1", "state": "ok"})
    prepare.say("c1", "done")
    assert add.phase == "done"
    # an added camera that is fine is still «вже додано»
    add2, devices2, prepare2, _reflash, _now = make()
    devices2.prepared()
    add2.start("c1")
    assert add2.phase == "done" and prepare2.driven == []


def test_only_uhiles_is_offered_and_try_again_flashes_it_again():
    """Owner, 2026-12-08: «залиш тільки нашу» — one question, no choice of firmware."""
    add, devices, prepare, reflash, now = make()
    add.start("c1")
    prepare.say("c1", "needs-flash")
    assert not hasattr(add, "choosesFirmware")
    add.confirm()
    assert reflash.started == ["c1"]
    reflash.finish(state="failed", text="Камера відмовилась записати прошивку, нічого не змінено: …")
    assert add.phase == "failed" and add.action == "retry" and "нічого не змінено" in add.text
    add.act()
    assert reflash.started == ["c1", "c1"]


def test_a_camera_set_up_with_a_password_the_station_does_not_know_asks_for_a_reset():
    """The owner's SSC30KQ (2026-12-07): preparation says «needs-flash» by the adapter (no-access); the window asks
    for a reset on its page, never only the adapter."""
    add, devices, prepare, reflash, now = make()
    prepare.way, prepare.code = "adapter", "no-access"
    add.start("c1")
    prepare.say("c1", "needs-flash")
    assert add.phase == "reset" and add.asksLogin and not add.asking and reflash.started == []
    add.knowsNot()
    assert "Скиньте" in add.text


def test_reset_on_its_page_goes_on_by_itself():
    add, devices, prepare, reflash, now = make()
    add.start("c1")
    prepare.say("c1", "no-access")
    now[0] = camera_add.RESET_EVERY_S + 1
    add.tick()
    assert prepare.driven == ["c1", "c1"], "looked at again while waiting for the reset"
    prepare.say("c1", "needs-flash")  # reset to an old build's factory login: as a first look
    assert add.asking


def test_a_network_flash_that_needs_the_adapter_switches_by_itself():
    add, devices, prepare, reflash, now = make()
    add.start("c1")
    prepare.say("c1", "needs-flash")
    add.confirm()
    reflash.finish(state="failed", text="Станція не може увійти на камеру.", adapter=True)
    assert add.phase == "adapter"


def test_a_failure_says_why_and_offers_one_action():
    add, devices, prepare, reflash, now = make()
    add.start("c1")
    prepare.say("c1", "needs-flash")
    add.confirm()
    reflash.finish(state="failed", text="Камера відмовилась записати прошивку")
    assert add.phase == "failed" and add.action == "retry" and add.actionText == "Спробувати ще раз"
    assert "відмовилась" in add.text and states(add)["send"] == "fail"
    add.act()
    assert reflash.started == ["c1", "c1"]


def test_a_camera_that_never_came_back_wiped_goes_back_to_devices_with_the_adapter():
    add, devices, prepare, reflash, now = make()
    add.start("c1")
    prepare.say("c1", "needs-flash")
    add.confirm()
    reflash.finish(state="done")
    prepare.say("c1", "needs-flash")  # still the old firmware: the camera is writing, or the flash did not wipe
    add.tick()
    assert add.phase == "reboot"
    now[0] = camera_add.WAIT_S + 1
    add.tick()
    assert add.phase == "failed" and add.action == "adapter"
    assert devices.items[0]["onboardingState"] == "found", "nothing half-added stays on the home screen"


def test_no_video_is_a_failure_with_try_again():
    add, devices, prepare, reflash, now = make()
    add.start("c1")
    prepare.progress.emit("c1", "checked")
    prepare.say("c1", "no-video")
    assert add.phase == "failed" and add.action == "retry" and add.text == camera_add.FAIL["no-video"]
    assert devices.items[0]["onboardingState"] == "found"


def test_a_camera_never_looked_at_fails_after_a_while():
    add, devices, prepare, reflash, now = make()
    add.start("c1")
    now[0] = camera_add.CHECK_S + 1
    add.tick()
    assert add.phase == "failed" and add.action == "retry"


def test_the_adapter_panel_alone_also_finishes_the_add():
    add, devices, prepare, reflash, now = make()
    add.adapterFlashed("c1")
    assert prepare.driven == ["c1"] and devices.items[0]["onboardingState"] == "adding"
    devices.prepared()
    assert add.phase == "done"


# --- the official OpenIPC firmware (2026-12+): no factory password, a person sets it on the camera's page -------
class Passwords:
    def __init__(self):
        self.pending = {}

    def claim_password(self, did):
        return self.pending.setdefault(did, "Abcdefghij2345678901")

    def own(self, did):
        return [("root", self.pending[did])] if did in self.pending else []


class Marks:
    def __init__(self, token=""):
        self.token = token

    def pending_for(self, did, macs=()):
        return {"device": did, "token": self.token} if self.token else {}


class DevicesWithHosts(Devices):
    def __init__(self):
        super().__init__()
        self.forgotten = []

    def take_host(self, did, host, other):
        self.items[0]["host"] = host
        self.changed.emit()
        return True

    def forgetDevice(self, did):
        self.forgotten.append(did)
        self.items = [x for x in self.items if x["id"] != did]
        return True


def make_new(token="", setup=None, read=None, refind=None):
    now = [0.0]
    devices, prepare, reflash = DevicesWithHosts(), Prepare(), Reflash()
    setup = setup if setup is not None else {"192.168.1.10": True}
    read = read if read is not None else {}
    opened, copied = [], []
    add = camera_add.CameraAdd(
        devices,
        prepare,
        reflash,
        clock=lambda: now[0],
        timer=False,
        passwords=Passwords(),
        shell=object(),
        marks=Marks(token),
        setup_check=lambda host: setup.get(host),
        refind=refind,
        open_url=lambda url: opened.append(url.toString()),
        copy_text=copied.append,
        run_async=False,
    )
    camera_add.camera_refind.read = lambda host, creds, shell: dict(read.get(host) or {"state": "unreachable"})
    return add, devices, prepare, reflash, now, setup, read, opened, copied


@pytest.fixture(autouse=True)
def keep_refind_read():
    original = camera_add.camera_refind.read
    yield
    camera_add.camera_refind.read = original


def test_new_camera_first_setup_by_a_person_then_the_station_goes_on():
    add, devices, prepare, reflash, now, setup, read, opened, copied = make_new()
    add.start("c1")
    prepare.say("c1", "needs-claim")
    assert add.phase == "claim" and "ліцензію" in add.text and states(add)["claim"] == "ask"
    assert states(add)["check"] == "ok" and states(add)["flash"] == "wait", "its first setup comes before any flash"
    assert add.claimPassword == "Abcdefghij2345678901" and add.pageHost == "192.168.1.10"
    add.copyPassword()
    add.openPage()
    assert copied == ["Abcdefghij2345678901"] and add.copied and opened == ["http://192.168.1.10/"]
    add.tick()
    assert add.phase == "claim", "still on its page"
    setup["192.168.1.10"] = False
    read["192.168.1.10"] = {"state": "ok", "token": ""}
    add.tick()
    assert add.phase == "check" and prepare.driven[-1] == "c1", "logged in: on as a first look (flash or not)"
    assert devices.items[0]["onboardingState"] == "found"
    prepare.say("c1", "needs-flash")
    assert add.asking


def test_another_password_typed_on_the_page_asks_for_a_reset_and_the_same_password_again():
    add, devices, prepare, reflash, now, setup, read, opened, copied = make_new()
    add.start("c1")
    prepare.say("c1", "needs-claim")
    setup["192.168.1.10"] = False
    read["192.168.1.10"] = {"state": "no-access"}
    add.tick()
    assert add.phase == "reset" and add.asksLogin
    add.knowsNot()
    assert "інший" in add.text
    prepare.say("c1", "needs-claim")  # reset there: waits for its first setup again
    assert add.phase == "claim" and add.claimPassword == "Abcdefghij2345678901"


def test_after_the_flash_the_camera_waits_for_setup_and_its_token_proves_it():
    add, devices, prepare, reflash, now, setup, read, opened, copied = make_new(token="00112233aabbccdd")
    add.start("c1")
    prepare.say("c1", "needs-flash")
    add.confirm()
    reflash.finish(state="done")
    prepare.say("c1", "needs-claim")
    assert add.phase == "claim" and states(add)["reboot"] == "ok" and states(add)["claim"] == "ask"
    setup["192.168.1.10"] = False
    read["192.168.1.10"] = {"state": "ok", "token": "00112233aabbccdd"}
    add.tick()
    assert add.phase == "prepare" and devices.items[0]["onboardingState"] == "adding"
    devices.prepared()
    assert add.phase == "done" and states(add)["claim"] == "ok"


def test_a_camera_with_another_token_is_not_taken_for_the_flashed_one():
    add, devices, prepare, reflash, now, setup, read, opened, copied = make_new(token="00112233aabbccdd")
    add.start("c1")
    prepare.say("c1", "needs-flash")
    add.confirm()
    reflash.finish(state="done")
    prepare.say("c1", "needs-claim")
    setup["192.168.1.10"] = False
    read["192.168.1.10"] = {"state": "ok", "token": "ffffffffffffffff"}
    add.tick()
    assert add.phase == "failed" and add.text == camera_add.FAIL["other-camera"]


def test_the_flashed_camera_is_found_at_another_address():
    asked = []

    def refind(did, token, cancel):
        asked.append(token)
        return {"host": "192.168.0.2", "setup": True}

    add, devices, prepare, reflash, now, setup, read, opened, copied = make_new(
        token="00112233aabbccdd", setup={"192.168.1.10": None, "192.168.0.2": True}, refind=refind
    )
    devices.items.append({"id": "dup", "host": "192.168.0.2", "onboardingState": "found"})
    add.start("c1")
    prepare.say("c1", "needs-flash")
    add.confirm()
    reflash.finish(state="done")
    prepare.say("c1", "failed")  # nothing at the old address
    add.tick()
    assert asked == [], "not before the camera had time to boot"
    now[0] = camera_add.REFIND_AFTER_S + 1
    add.tick()
    assert asked == ["00112233aabbccdd"] and add.phase == "claim" and add.pageHost == "192.168.0.2"
    setup["192.168.0.2"] = False
    read["192.168.0.2"] = {"state": "ok", "token": "00112233aabbccdd"}
    add.tick()
    assert add.phase == "prepare" and devices.items[0]["host"] == "192.168.0.2"
    assert devices.forgotten == ["dup"], "the «found» record a search made there is forgotten"


class LoginPasswords(Passwords):
    def __init__(self, works):
        super().__init__()
        self.works, self.tried = works, []

    def try_login(self, did, host, password):
        self.tried.append((did, host, password))
        return "ok" if password == self.works else "refused"


def test_a_password_the_person_knows_lets_the_add_go_on():
    """Owner, 2026-12-07: the station tries what it knows; a camera that refuses asks for its password, «Не знаю
    пароль» gives the reset / adapter advice."""
    add, devices, prepare, reflash, now = make()
    add._passwords, add._run_async = LoginPasswords("Знаю123"), False
    add.start("c1")
    prepare.say("c1", "no-access")
    assert add.asksLogin
    add.login("")
    assert add.loginError == "Введіть пароль." and add._passwords.tried == []
    add.login("невірний")
    assert add.phase == "reset" and add.loginError == "Пароль не підійшов." and not add.loggingIn
    add.login("Знаю123")
    assert add._passwords.tried[-1] == ("c1", "192.168.1.10", "Знаю123")
    assert add.phase == "check" and add.loginError == "" and prepare.driven[-1] == "c1"
    prepare.say("c1", "needs-flash")
    assert add.asking, "on as a first look: flash or not"
    add.close()
    add.start("c1")
    prepare.say("c1", "no-access")
    add.knowsNot()
    assert not add.asksLogin
    add.backToLogin()
    assert add.asksLogin


# --- «Оновити» (owner, 2026-12-07 «Б»): an older build of the pinned family, from the home screen -------------------
class UpdatePrepare(Prepare):
    def __init__(self, update, armed=False):
        super().__init__()
        self.update, self.armed = dict(update), armed

    def updateFor(self, did):
        return dict(self.update)

    def armed_now(self):
        return self.armed


def make_update(update=None, armed=False):
    now = [0.0]
    devices, reflash = Devices(), Reflash()
    prepare = UpdatePrepare(update or {"family": "uhyliant", "label": "Uhiles v0.2.1", "to": "0.2.1-x"}, armed)
    devices.items[0].update(onboardingState="ready", openipcIdentity={"prepared": {"v": 3}})
    add = camera_add.CameraAdd(devices, prepare, reflash, clock=lambda: now[0], timer=False)
    return add, devices, prepare, reflash, now


def test_update_asks_once_then_flashes_the_same_family_and_keeps_the_camera_on_the_home_screen():
    add, devices, prepare, reflash, now = make_update()
    add.update("c1")
    assert add.shown and add.updating and add.phase == "confirm"
    assert add.question == "Оновити прошивку камери до Uhiles v0.2.1?" and "пропелери" in add.text
    assert reflash.started == []  # never by itself
    assert "check" not in states(add) and add.steps[0]["title"] == "Оновлення прошивки"
    add.confirm()
    assert reflash.started == ["c1"] and reflash.keep and add.phase == "flash"
    reflash.finish(state="done", text="Камеру прошито")
    assert add.phase == "reboot" and prepare.driven == ["c1"]
    assert devices.items[0]["onboardingState"] == "ready"  # never «adding»: it stays on the home screen
    prepare.update = {}
    devices.prepared()
    assert add.phase == "done" and "Прошивку оновлено до Uhiles v0.2.1" in add.text
    add.close()
    assert not add.updating  # a newer build later: «Оновити» is offered in the ⚙ again


@pytest.mark.parametrize("armed", [False, True])  # the question's «Скасувати»/×, and «Закрити» after a refusal
def test_a_closed_update_window_does_not_leave_the_camera_looking_as_if_it_updates(armed):
    add, devices, prepare, reflash, now = make_update(armed=armed)
    add.update("c1")
    add.close()
    assert not add.updating, "the camera's ⚙ hides «Оновити» while this is true"
    assert reflash.started == []


def test_an_update_writes_its_timeline_with_the_seconds_of_each_step(tmp_path):
    # The owner's update (2026-12-10) took ~4 min after the flash: which step took how long is measured from now on.
    log = tmp_path / "camera-updates.log"
    now = [0.0]
    devices, reflash = Devices(), Reflash()
    prepare = UpdatePrepare({"family": "uhyliant", "label": "Uhiles v0.2.1", "to": "0.2.1-x"}, False)
    devices.items[0].update(onboardingState="ready", openipcIdentity={"prepared": {"v": 3}})
    add = camera_add.CameraAdd(devices, prepare, reflash, clock=lambda: now[0], timer=False, log_path=log)
    add.update("c1")
    now[0] = 5.0
    add.confirm()
    now[0] = 80.0
    reflash.finish(state="done", text="Камеру прошито")
    now[0] = 90.0
    prepare.say("c1", "offline")
    add.tick()
    now[0] = 200.0
    prepare.progress.emit("c1", "checked")
    now[0] = 205.0
    prepare.progress.emit("c1", "video")
    now[0] = 210.0
    prepare.update = {}
    devices.prepared()
    assert add.phase == "done"
    line = log.read_text(encoding="utf-8").strip()
    assert "оновлення до Uhiles v0.2.1" in line and "c1" in line
    for part in (
        "0 с запис почато",
        "75 с камера пішла на перезапуск",
        "85 с не відповідає",
        "195 с відповіла",
        "200 с перевірка відео",
        "205 с готово",
    ):
        assert part in line, part
    assert len(line.splitlines()) == 1


def test_an_update_follows_the_camera_to_its_new_address_and_finishes_without_a_search():
    """Owner's camera 2026-12-10: after «Оновити» it took a new DHCP address, the search recognised it by its id and moved
    the record, but the window kept «Шукаю камеру…» for minutes. Now it takes the record's new address at once."""
    looks = []
    add, devices, prepare, reflash, now = make_update()
    add._refind = lambda did, token, cancel: looks.append(did) or {}
    add.update("c1")
    add.confirm()
    reflash.finish(state="done", text="Камеру прошито")
    prepare.say("c1", "offline")
    now[0] = camera_add.REFIND_AFTER_S + 60
    devices.items[0]["host"] = "192.168.1.77"  # the search moved the record (its id read with the station's key)
    add.tick()
    assert add.phase == "reboot" and add.host == "192.168.1.77" and looks == []
    assert "192.168.1.77" in add.text and prepare.driven[-1] == "c1"
    prepare.progress.emit("c1", "checked")
    assert add.phase == "prepare"
    prepare.update = {}
    devices.prepared()
    assert add.phase == "done"


def test_update_never_starts_while_the_drone_may_fly():
    add, devices, prepare, reflash, now = make_update(armed=True)
    add.update("c1")
    assert add.phase == "failed" and "на землі" in add.text and reflash.started == []
    prepare.armed = False
    add.update("c1")
    prepare.armed = True  # armed between the question and the press
    add.confirm()
    assert add.phase == "failed" and reflash.started == []


def test_a_failed_update_says_why_offers_try_again_and_the_camera_stays_on_the_home_screen():
    add, devices, prepare, reflash, now = make_update()
    add.update("c1")
    add.confirm()
    reflash.finish(state="failed", text="Камера не відповідає по мережі.")
    assert add.phase == "failed" and add.actionText == "Спробувати ще раз"
    assert devices.items[0]["onboardingState"] == "ready"
    add.act()
    assert add.phase == "flash" and len(reflash.started) == 2


def test_cancel_at_the_update_question_changes_nothing():
    add, devices, prepare, reflash, now = make_update()
    add.update("c1")
    add.close()
    assert not add.shown and reflash.started == [] and devices.items[0]["onboardingState"] == "ready"


def test_an_update_not_back_in_4_minutes_says_why_with_one_action_and_looks_again():
    add, devices, prepare, reflash, now = make_update()
    add.update("c1")
    add.confirm()
    reflash.finish(state="done", text="Камеру прошито")
    prepare.say("c1", "failed")
    now[0] = 100.0
    add.tick()
    assert add.phase == "reboot" and prepare.agains == ["c1"], "still waiting: looked at again"
    now[0] = camera_add.UPDATE_WAIT_S + 1
    prepare.say("c1", "failed")
    add.tick()
    assert add.phase == "failed" and add.text == camera_add.NOT_BACK and add.actionText == "Спробувати ще раз"
    assert devices.items[0]["onboardingState"] == "ready"
    add.act()
    assert add.phase == "reboot" and len(reflash.started) == 1, "looked for again, never flashed twice"


# --- the camera's real steps (owner, 2026-12-08: «потрібно відображати реальні дії камери») --------------------------
def test_update_steps_have_no_first_setup_and_the_write_shows_the_cameras_step():
    add, devices, prepare, reflash, now = make_update()
    add.update("c1")
    assert "claim" not in states(add), "an update keeps the settings: no first setup step"
    add.confirm()
    reflash.finish(
        state="working",
        step="write",
        text="Записую прошивку у флеш-пам’ять",
        percent=40,
        detail="Written: 40% (3 of 8 MB)",
    )
    step = next(x for x in add.steps if x["state"] == "work")
    assert step["key"] == "write" and step["title"] == "Записую прошивку…" and step["sub"] == ""
    assert add.text == "" and add.detail == "", "never the camera's own (English) lines"
    reflash.finish(state="working", step="write", text="Камера записує прошивку з пам’яті", detail="SSH, the WebUI…")
    step = next(x for x in add.steps if x["state"] == "work")
    assert step["sub"] == "Камера записує прошивку з пам’яті" and add.detail == ""
    assert add.powerWarning and add.powerText == "⚠ Не вимикайте живлення камери"
    assert add.closeNote.startswith("Вікно можна закрити: оновлення продовжиться")


def test_after_the_flash_the_seconds_go_on_then_found_then_checked():
    add, devices, prepare, reflash, now = make_update()
    add.update("c1")
    add.confirm()
    now[0] = 10.0
    reflash.finish(state="done", text="Камеру прошито")
    now[0] = 35.0
    assert add.phase == "reboot" and add.text == "" and add.detail == "", "the reboot's own step says it"
    step = next(x for x in add.steps if x["state"] == "work")
    assert step["key"] == "reboot" and 0 < step["bar"] < 1 and step["left"].startswith("~")
    now[0] = 10.0 + camera_add.REFIND_AFTER_S + 5
    assert add.text == "", "still within the usual time: no alarm"
    now[0] = 10.0 + camera_add.REBOOT_EXPECT_S + 5
    assert add.text.startswith(
        f"Камера ще не відповідає за адресою 192.168.1.10 · {int(camera_add.REBOOT_EXPECT_S) + 5} с"
    )
    prepare.progress.emit("c1", "checked")
    assert add.phase == "prepare" and add.text == ""
    assert add.detail == "Камеру знайдено за адресою 192.168.1.10"


def test_the_camera_looked_for_elsewhere_says_so_and_where_it_was_found():
    found = {}

    def refind(did, token, cancel):
        return dict(found)

    add, devices, prepare, reflash, now, setup, read, opened, copied = make_new(
        token="00112233aabbccdd", setup={"192.168.1.10": None}, refind=refind
    )
    add.start("c1")
    prepare.say("c1", "needs-flash")
    add.confirm()
    reflash.finish(state="done")
    prepare.say("c1", "failed")
    add._looking = True
    now[0] = camera_add.REFIND_AFTER_S + 1
    # Looked for quietly while the camera usually still writes and boots (owner's camera, 2026-12-10: ~4 min).
    assert add.text == "" and "Шукаю" not in add.detail
    now[0] = camera_add.REBOOT_EXPECT_S + 1
    assert add.text.startswith("Камера ще не відповідає за адресою 192.168.1.10")
    assert "Шукаю її в мережах цього ПК" in add.detail and "ssc30kq-imx335.local" in add.detail
    add._looking = False
    found.update(host="192.168.0.2", setup=False)
    read["192.168.0.2"] = {"state": "ok", "token": "00112233aabbccdd"}
    add.tick()
    assert add.phase == "prepare" and add.detail == "Камеру знайдено за адресою 192.168.0.2"


def test_the_old_flash_is_saved_first_and_its_folder_is_shown():
    """Owner, 2026-12-16: before «Прошивка з нуля» the whole old flash goes to the PC; the window says where."""
    add, devices, prepare, reflash, now = make()
    opened = []
    add._open_url = opened.append
    add.start("c1")
    prepare.say("c1", "needs-flash")
    assert "копію" in add.text, "the question says the copy is made first"
    add.confirm()
    assert reflash.started == ["c1"] and not reflash.no_backup
    reflash.finish(state="done", text="Камеру прошито", backupFolder=r"C:\Docs\FPV Uhyliant\Копії камер\c1 x")
    assert add.phase == "reboot" and add.backupFolder.endswith("c1 x")
    assert "Копії камер" in add.backupText
    add.openBackup()
    assert opened and opened[0].toLocalFile().endswith("c1 x")


def test_a_failed_copy_writes_nothing_and_asks():
    """The copy could not be read: never flashed silently; «Спробувати ще раз» or «Прошити без копії»."""
    add, devices, prepare, reflash, now = make()
    add.start("c1")
    prepare.say("c1", "needs-flash")
    add.confirm()
    reflash.finish(state="failed", text="Копію флешки камери не збережено (…)", backup=True)
    assert add.phase == "failed" and add.backupFailed and add.actionText == "Спробувати ще раз"
    assert "Копію" in add.text
    add.flashWithoutBackup()
    assert add.phase == "flash" and reflash.started == ["c1", "c1"] and reflash.no_backup
    assert not add.backupFailed


def test_an_other_failure_offers_no_flash_without_a_copy():
    add, devices, prepare, reflash, now = make()
    add.start("c1")
    prepare.say("c1", "needs-flash")
    add.confirm()
    reflash.finish(state="failed", text="Камера відмовилась записати прошивку")
    assert add.phase == "failed" and not add.backupFailed
    add.flashWithoutBackup()
    assert reflash.started == ["c1"], "only after a failed copy"


def test_a_camera_on_a_newer_uhiles_is_not_asked_to_be_flashed():
    # Audit 2.1.37: our firmware, newer than this station knows — «оновіть станцію», only «Закрити».
    add, devices, prepare, reflash, now = make()
    add.start("c1")
    prepare.say("c1", "station-old")
    assert add.phase == "failed" and not add.asking and reflash.started == []
    assert "новіша прошивка" in add.text and add.action == "close"


def test_camera_silent_at_the_first_look_is_looked_at_again_by_itself():
    """Audit 2.1.48, A6: a camera still starting (or its cable just plugged in) answered nothing at the first, read-only
    look and the window stopped at «Камера не відповідає» until a click. Now the station looks again by itself while
    the window is open; nothing is flashed for it and a closed window does nothing."""
    add, devices, prepare, reflash, now = make()
    add.start("c1")
    prepare.say("c1", "failed")
    assert add.phase == "failed" and add.action == "retry" and add._reason == camera_add.FAIL["unreachable"]
    add.tick()
    assert add.phase == "failed" and prepare.driven == ["c1"], "not at once"
    now[0] += camera_add.LOOK_AGAIN_S
    add.tick()
    assert add.phase == "check" and prepare.driven == ["c1", "c1"] and reflash.started == []
    prepare.say("c1", "needs-flash")
    assert add.asking, "it answered: the window goes on as usual"
    # a closed window looks at nothing
    add2, _d, prepare2, _r, now2 = make()
    add2.start("c1")
    prepare2.say("c1", "failed")
    add2.close()
    now2[0] += 10 * camera_add.LOOK_AGAIN_S
    add2.tick()
    assert prepare2.driven == ["c1"]


@pytest.mark.parametrize(
    "state,code", [("needs-flash", "foreign"), ("needs-flash", "forged"), ("needs-flash", "unsafe")]
)
def test_a_camera_of_the_group_is_never_offered_a_reflash(state, code):
    """2026-12-28: the second PC, with no access to the group's camera yet, offered to flash it."""
    add, devices, prepare, reflash, now = make()
    add.belongs = lambda item: {"why": "Ця камера вже у вашій групі «Альфа».", "access": "…"}
    prepare.code = code
    add.start("c1")
    prepare.say("c1", state)
    assert add.phase == "failed" and "«Альфа»" in add.text and reflash.started == []


@pytest.mark.parametrize("state,code", [("no-access", ""), ("needs-flash", "no-access")])
def test_a_group_camera_that_refuses_the_password_says_whose_it_is_and_still_takes_one(state, code):
    """It may be the group's (access comes by itself) or have been reset by hand: never a dead end."""
    add, devices, prepare, reflash, now = make()
    add.belongs = lambda item: {"why": "…", "access": "Ця камера вже у вашій групі «Альфа»."}
    prepare.code = code
    add.start("c1")
    prepare.say("c1", state)
    assert add.phase == "reset" and add.asksLogin and "«Альфа»" in add.text and reflash.started == []
    add.belongs = lambda item: {}
    add.start("c1")
    prepare.say("c1", state)
    assert add.text == camera_add.TEXT["login"], "nobody's camera: as before"


@pytest.mark.parametrize("code,where", [("none", {"why": "Ця камера вже у вашій групі."}), ("foreign", {})])
def test_a_wiped_camera_or_one_of_nobody_can_still_be_flashed(code, where):
    add, devices, prepare, reflash, now = make()
    add.belongs = lambda item: where
    prepare.code = code
    add.start("c1")
    prepare.say("c1", "needs-flash")
    assert add.phase == "confirm" and add.text == f"{camera_add.TEXT['confirm']} {camera_add.NO_SENSOR}"


@pytest.mark.parametrize("code", ["foreign", "unsafe"])
def test_an_own_camera_taken_out_of_the_group_can_be_flashed_over_the_network(code):
    add, devices, prepare, reflash, now = make()
    add.belongs = lambda item: {"why": "", "where": "Ця камера вже була у вашому акаунті."}
    prepare.code = code
    add.start("c1")
    prepare.say("c1", "needs-flash")
    assert add.phase == "confirm" and add.text.startswith("Ця камера вже була у вашому акаунті.")


@pytest.mark.parametrize("when", ("update", "confirm", "retry"))
def test_a_camera_another_station_flies_is_not_updated(when):
    """Fourth review of PR 1089, 2: also when nobody can say whether its drone is armed."""
    add, devices, prepare, reflash, now = make_update(armed=False)
    flown, asked = [when == "update"], []
    prepare.flown_by_other = lambda d: d == "c1" and flown[0]
    prepare.ask_who_flies = asked.append
    add.update("c1")
    if when != "update":
        assert add.phase == "confirm"
        if when == "retry":
            add.confirm()
            reflash.finish(state="failed", text="Немає зв’язку")
            reflash.started.clear()
            assert add.action == "retry"
        flown[0] = True
        add.confirm() if when == "confirm" else add.act()
    assert reflash.started == [] and add.phase == "failed" and add.text == camera_add.FLOWN
    assert add.action == "close" and "летять" in add.text and asked == ["c1"]
    add.close()
    flown[0] = False
    add.update("c1")
    add.confirm()
    assert reflash.started == ["c1"], "after the landing as ever"


def test_a_camera_that_has_just_started_is_not_refused_and_the_wait_is_told():
    """CI of PR 1089: nobody is named yet; the flash itself waits for the word, and this window says so."""
    add, _devices, prepare, reflash, _now = make_update(armed=False)
    prepare.flown_by_other = prepare.flown_unsure = lambda d: d == "c1"
    add.update("c1")
    add.confirm()
    assert reflash.started == ["c1"] and add.phase == "flash"
    asking = camera_add.camera_reflash.TEXT["who-flies"]
    assert asking not in [x["sub"] for x in add.steps]
    reflash.finish(state="working", step="send", text=asking)
    assert asking in [x["sub"] for x in add.steps]
    assert add.closeNote == camera_add.CLOSE_WAIT
    add.close()
    assert reflash.given_up == "c1" and add.phase == "" and not add.shown and not add.updating
    add.update("c1")  # ... and it can be pressed again
    assert add.phase == "confirm"


def test_update_pressed_while_the_closed_one_still_ends_says_to_press_again():
    """Review of c9a8b11a, 3, and of 7fd42c19: it starts nothing, by itself neither, and the old end is not its failure."""
    add, _devices, _prepare, reflash, _now = make_update()
    add.update("c1")
    add.confirm()
    reflash.finish(state="working", step="send", text=camera_add.camera_reflash.TEXT["who-flies"])
    add.close()
    add.update("c1")
    assert add.text.startswith(camera_add.UPDATE_TEXT)
    add.confirm()
    assert reflash.started == ["c1"] and add.phase == "confirm" and add.closeNote == ""
    assert add.text.startswith(camera_add.STILL_ENDS) and "натисніть ще раз" in add.text
    assert camera_add.UPDATE_TEXT in add.text, "what must be done before it is still said"
    reflash.finish(state="failed", text=camera_add.camera_reflash.TEXT["closed"])
    assert reflash.started == ["c1"] and add.phase == "confirm", "no flash without a press"
    add.confirm()
    assert reflash.started == ["c1", "c1"] and add.phase == "flash"
    assert add.closeNote == camera_add.CLOSE_NOTE[True]


@pytest.mark.parametrize("job", ("the standard firmware", "an update with its window hidden"))
def test_update_pressed_while_a_flash_really_runs_follows_it(job):
    """Review of 7fd42c19: it said «Ще нічого не прошивається», and a second flash began by itself after the first."""
    add, devices, prepare, reflash, _now = make_update()
    mine = ["c1"] if job.startswith("an update") else []
    if mine:
        add.update("c1")
        add.confirm()
        add.close()
        devices.items.append({**devices.items[0], "id": "c2", "host": "192.168.1.11"})
        add.update("c2")
        assert add.phase == "confirm"
        add.close()
    else:
        reflash.finish(state="working", step="send", text="Завантажую стандартну прошивку OpenIPC…", stock=True)
    add.update("c1")
    add.confirm()
    assert reflash.started == mine and add.phase == "flash" and add.closeNote == camera_add.CLOSE_NOTE[True]
    add.close()
    assert not hasattr(reflash, "given_up") and add.phase == "flash" and add.updating, "the job is not forgotten"
    reflash.finish(state="done", text="")
    assert reflash.started == mine and add.phase == "reboot" and prepare.driven == ["c1"]


def test_closing_the_window_of_a_flash_that_runs_stops_nothing():
    add, _devices, _prepare, reflash, _now = make_update()
    add.update("c1")
    add.confirm()
    assert add.closeNote == camera_add.CLOSE_NOTE[True]
    add.close()
    assert not hasattr(reflash, "given_up") and add.phase == "flash" and add.updating


@pytest.mark.parametrize("sensor, known", [("", False), ("auto", False), ("imx335", True), ("IMX335_mipi", True)])
def test_an_unknown_sensor_is_said_before_the_flash(sensor, known):
    """No picture after it is possible, and with an empty word in the loader's settings even a camera that hangs."""
    add, devices, prepare, reflash, now = make()
    devices.items[0]["openipcIdentity"] = {"sensor": sensor}
    add.start("c1")
    prepare.say("c1", "needs-flash")
    assert add.phase == "confirm" and (camera_add.NO_SENSOR not in add.text) == known
    assert add.text.startswith(camera_add.TEXT["confirm"])
    add, devices, prepare, reflash, now = make_update()
    devices.items[0]["openipcIdentity"]["sensor"] = sensor
    add.update("c1")
    assert add.phase == "confirm" and (camera_add.NO_SENSOR not in add.text) == known
    assert add.text.startswith(camera_add.UPDATE_TEXT)
    for word in ("невідомий", "IMX335", "картинки", "не вийде на зв’язок", "програматор"):
        assert word in camera_add.NO_SENSOR


def test_the_adapter_way_asks_about_the_sensor_itself():
    add, devices, prepare, reflash, now = make()
    prepare.way = "adapter"
    add.start("c1")
    prepare.say("c1", "needs-flash")
    assert add.text == camera_add.TEXT["confirm-adapter"]


@pytest.mark.parametrize("state", ["no-key", "key-lost"])
def test_a_missing_key_of_the_station_is_said_and_no_reset_or_flash_is_offered(state):
    add, devices, prepare, reflash, now = make()
    add.start("c1")
    prepare.stateText = lambda did: "Windows не відкриває сховище паролів"
    prepare.say("c1", state)
    assert add.phase == "failed" and add.text == "Windows не відкриває сховище паролів"
