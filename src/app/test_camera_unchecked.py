"""An outdated or not yet checked camera does not fly (owner, 2.1.44: «▶» was green for a while although the camera
needed an update). A camera that is online but not checked since it came back waits; never for ever, never a running
flight."""

import pytest

import camera_journal
import camera_prepare
import firmware_pin
from test_camera_prepare import Camera, Passwords, camera_item, make

OLD = {"family": "uhyliant", "label": "Uhiles v0.0.1"}


class World:
    def __init__(self, camera=None, prepared=False, **kw):
        self.now, self.online, self.flying, self.armed = 1000.0, False, False, None
        self.camera = camera or Camera(refuse="unreachable")
        item = camera_item(onboardingState="ready")
        if prepared:
            item["openipcIdentity"] = {"prepared": {"v": camera_prepare.VERSION, "fw": firmware_pin.TAG, "id": True}}
        self.item = item
        self.prep, self.devices = make(
            self.camera,
            items=[item],
            passwords=Passwords(),
            clock=lambda: self.now,
            presence=lambda device_id: "online" if self.online else "offline",
            flying=lambda device_id: self.flying,
            armed=lambda: self.armed,
            **kw,
        )

        def prepared_now(device_id, info):
            self.devices.prepared[device_id] = info
            item["openipcIdentity"] = {"prepared": info}

        self.devices.mark_prepared = prepared_now

    def power(self, on):
        self.camera.refuse = False if on else "unreachable"
        self.seen(on)

    def seen(self, online):
        self.online = online
        self.prep.look()

    @property
    def block(self):
        return self.prep.blockFor("c1")

    @property
    def waits(self):
        return bool(self.block.get("state"))


@pytest.fixture(autouse=True)
def no_agent(monkeypatch):
    monkeypatch.setattr(camera_journal, "device_up_for", lambda device_id, seconds: False)


def test_a_camera_switched_on_after_the_station_waits_until_it_is_checked():
    """The owner's case: the last look found it switched off, then it came online by the other check."""
    w = World()
    w.prep.check()
    assert w.prep.states["c1"] == "offline" and w.block == {}, "switched off: nothing said"
    w.power(True)
    assert w.block["state"] == "waiting" and w.block["text"] == camera_prepare.TEXT["checking"]
    w.prep.check()  # at once, not after OFFLINE_RETRY_S
    assert "c1" in w.devices.prepared and w.block == {}


def test_it_waits_even_before_the_station_noticed_that_it_came_back():
    """QML may ask before ``look`` ran: no green flash in between."""
    w = World()
    w.prep.check()
    w.online = True
    assert w.waits


def test_a_known_update_still_blocks_after_the_camera_was_off_and_on_again():
    w = World()
    w.prep._note_update("c1", OLD)
    w.now += camera_prepare.RECHECK_S + 1
    w.prep.check()
    assert w.prep.states["c1"] == "offline" and w.block == {}
    w.seen(True)
    assert w.block["state"] == "update"
    w.now += 10 * camera_prepare.UNCHECKED_WAIT_S
    assert w.block["state"] == "update", "known to be outdated: no time limit"


def test_a_check_that_cannot_finish_does_not_block_the_flight_for_ever():
    """Any link: the camera is online (its video or agent answers), but its SSH never does."""
    w = World()
    w.seen(True)
    for _ in range(3):
        w.prep.check()
        assert w.waits
        w.now += 10
    w.now += camera_prepare.UNCHECKED_WAIT_S
    assert not w.waits and w.block["unchecked"] is True
    assert w.block["text"] == camera_prepare.TEXT["unchecked"], "and it says so"
    w.prep.check()
    assert not w.waits, "a later look that does not answer changes nothing"


def test_a_camera_that_refused_does_not_become_free_while_it_is_tried_again():
    w = World(Camera(refuse="no-access"))
    w.seen(True)
    w.prep.check()
    assert w.block["problem"]
    w.now += 10 * camera_prepare.UNCHECKED_WAIT_S
    seen = []
    w.prep.changed.connect(lambda: seen.append(w.waits))
    w.prep.check()
    assert seen and all(seen)
    w.camera.refuse = "unreachable"  # one unanswered login right after a refusal is no reason to fly either
    w.now += 10 * camera_prepare.UNCHECKED_WAIT_S
    w.prep.check()
    assert w.waits


def test_a_prepared_camera_is_checked_again_when_it_comes_back():
    """Its record says «prepared», but it may have been flashed elsewhere while it was off."""
    w = World(prepared=True)
    w.seen(True)
    assert w.waits
    w.prep.check()
    assert not w.waits
    w.now += 5
    w.power(False)
    w.now += 60
    w.power(True)
    assert w.waits, "off and on: not checked yet"
    w.prep.check()
    assert not w.waits, "at once, not after the 5 minutes"


def test_a_prepared_camera_whose_check_cannot_finish_waits_only_seconds():
    w = World(prepared=True)
    w.prep._passwords.own = "unreachable"
    w.seen(True)
    w.prep.check()
    w.now += 1
    assert w.waits
    w.now += camera_prepare.PREPARED_WAIT_S
    assert w.block == {}, "checked on this very build before: its record stands"


def test_a_check_that_was_quicker_than_the_presence_counts():
    w = World(prepared=True)
    w.seen(True)
    w.camera.refuse = False
    w.prep.check()
    w.now += 10
    w.seen(False)
    w.now += 300  # the 5-minute check reached it before the station's own knock said «online»
    w.prep.check()
    w.seen(True)
    assert not w.waits


def test_an_update_found_on_return_never_shows_a_free_flight():
    class Marks:
        pass

    release = 'NAME=Uhiles\nBUILD_OPTION=uhyliant\nUHYLIANT_VERSION="0.0.1"\n'
    w = World(Camera(release=release), prepared=True, marks=Marks())
    w.item["openipcIdentity"]["prepared"]["flash"] = {"trust": "own"}
    w.seen(True)
    seen = []
    w.prep.changed.connect(lambda: seen.append(w.waits))
    w.prep.check()
    assert w.block["state"] == "update" and seen and all(seen)


def test_a_short_break_of_the_link_is_not_a_new_check(monkeypatch):
    w = World(prepared=True)
    w.seen(True)
    w.prep.check()
    asked = []
    monkeypatch.setattr(camera_journal, "device_up_for", lambda device_id, s: asked.append(s) or True)
    w.now += 100
    w.seen(False)
    w.now += 5
    w.seen(True)
    assert not w.waits and asked[-1] == pytest.approx(105), "the camera has not restarted since its check"


def test_a_running_flight_is_never_touched():
    w = World(prepared=True)
    w.seen(True)
    w.prep.check()
    w.flying = True
    w.power(False)
    w.now += 30
    ran = len(w.camera.ran)
    w.power(True)
    assert w.prep.armBlockFor("c1") == {}, "the camera restarted in flight: no «ARM заборонено» from this"
    w.prep.check()
    assert len(w.camera.ran) == ran, "no login into a camera in flight because of it"
    w.flying = False
    w.prep.look()
    assert w.waits, "back on the home screen: checked before the next flight"
    w.prep._note_update("c1", OLD)
    assert w.block["state"] == "update" and w.prep.armBlockFor("c1") == {}


def test_a_camera_not_prepared_yet_is_left_alone_in_flight():
    w = World(Camera())
    w.flying = True
    w.seen(True)
    w.prep.check()
    assert w.camera.ran == [] and w.prep.armBlockFor("c1") == {}


def test_an_armed_drone_is_not_kept_from_the_pilot():
    """The check never runs while armed: waiting for it would lock the pilot out of a flying drone."""
    w = World()
    w.armed = True
    w.seen(True)
    assert not w.waits


def test_the_arm_ban_keeps_the_real_problems():
    w = World(Camera(refuse="no-access"))
    w.seen(True)
    w.prep.check()
    assert w.prep.armBlockFor("c1")["problem"]


def test_a_check_that_did_not_read_the_version_is_no_check():
    """The 5-minute check: the password was taken, then the camera went silent before its version was read."""

    class Marks:
        pass

    w = World(prepared=True, marks=Marks())
    w.item["openipcIdentity"]["prepared"]["flash"] = {"trust": "own"}
    w.seen(True)
    w.camera.refuse = "unreachable"
    w.prep.check()
    assert w.waits
