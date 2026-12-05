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
        self.states, self.driven, self.agains, self.way = {}, [], [], "network"

    def drive(self, did):
        self.driven.append(did)

    def release(self, did):
        pass

    def busy_with(self, did):
        return False

    def again(self, did):
        self.agains.append(did)

    def flashFor(self, did):
        return {"way": self.way} if self.states.get(did) == "needs-flash" else {}

    def say(self, did, state):
        self.states = {did: state}
        self.changed.emit()


class Reflash(QObject):
    changed = Signal()

    def __init__(self):
        super().__init__()
        self.job, self.started = {}, []

    def start(self, did):
        self.started.append(did)
        self.job = {"state": "working", "text": "Передаю прошивку на камеру…"}
        self.changed.emit()

    def stateFor(self, did):
        return dict(self.job)

    def busy(self, did):
        return self.job.get("state") == "working"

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
    assert add.asking and add.question.startswith("Камеру буде прошито з нуля")
    assert states(add) == {"check": "ok", "flash": "ask", "prepare": "wait", "video": "wait", "home": "wait"}
    assert reflash.started == [], "nothing is wiped before the answer"
    add.confirm()
    assert add.phase == "flash" and reflash.started == ["c1"] and "Передаю" in add.text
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
    assert add.phase == "done" and set(states(add).values()) == {"ok"} and add.text.startswith("✓")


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


def test_no_network_flash_switches_the_window_to_the_adapter():
    add, devices, prepare, reflash, now = make()
    add.start("c1")
    prepare.say("c1", "no-access")
    assert add.asking
    add.confirm()
    assert add.phase == "adapter" and reflash.started == []
    add.adapterFlashed("c1")
    assert add.phase == "prepare" and devices.items[0]["onboardingState"] == "adding"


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
    assert "відмовилась" in add.text and states(add)["flash"] == "fail"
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
