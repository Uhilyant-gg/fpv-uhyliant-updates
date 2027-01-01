"""A station that only looks (another one of the group flies the camera and gets its video) has no video by design. Seen
on two PCs on 2026-12-31: a red bar «Відео немає 120 с», red «Обладнання», a photo from the pilot's camera every 10 s in
place of «Лише перегляд», and «Відео зникло» in the black box."""

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import arm_block
import pytest
import camera_agent as ca
import test_connection_headline_qml as headline
import test_flight_bar_panels_qml as base
import test_flight_bar_top_line_qml as top
from camera_agent import STATUS_MS
from link_monitor import LOST_AFTER_S, PHOTO_EVERY_S, STARTUP_GRACE_S
from link_panel import READER_SILENT_S
from test_control_handover import pilot_and_reader, station
from test_link_monitor import make
from test_link_panel import Run

HERE = Path(__file__).resolve().parent
ELSEWHERE = {"frameAge": None, "seenFrame": False, "fps": 0, "videoMs": None, "videoMine": False}
READER = {**ELSEWHERE, "controls": False, "reader": True, "silentS": 0.0}


def looking(mine):
    """The monitor of a station whose pilot is said by ``mine["is"]``; what it asked of the camera is counted."""
    monitor, sink, clock = make()
    monitor.expected = lambda: mine["is"]
    asked = {"photo": 0, "retry": 0}
    monitor.photo = lambda *_a: asked.__setitem__("photo", asked["photo"] + 1)
    monitor.retryNeeded.connect(lambda: asked.__setitem__("retry", asked["retry"] + 1))

    def run(seconds, frames=False):
        for _ in range(round(seconds / 0.5)):
            clock.now += 0.5
            if frames:
                sink.videoFrameChanged.emit(object())
            monitor.evaluate()

    return monitor, asked, run


def test_a_reader_loses_nothing_and_asks_the_pilots_camera_for_nothing():
    monitor, asked, run = looking({"is": False})
    monitor.setActive(True)
    run(STARTUP_GRACE_S + 4 * PHOTO_EVERY_S)
    assert not monitor.lost and monitor.lostSeconds == 0 and monitor.text == ""
    assert monitor.videoElsewhere and not monitor.lastFrameShown
    assert asked == {"photo": 0, "retry": 0}


def test_the_pilot_is_judged_as_before():
    monitor, asked, run = looking({"is": True})
    monitor.setActive(True)
    run(5, frames=True)
    run(LOST_AFTER_S + 2 * PHOTO_EVERY_S + 1)
    assert monitor.lost and not monitor.videoElsewhere and asked["photo"] >= 1 and asked["retry"] >= 1


def test_a_question_about_the_pilot_that_fails_never_hides_a_loss():
    monitor, _asked, run = looking({"is": True})

    def broken():
        raise RuntimeError

    monitor.expected = broken
    monitor.setActive(True)
    run(STARTUP_GRACE_S + 2)
    assert monitor.lost


def test_a_pilot_that_becomes_a_reader_is_calm_at_once_even_in_a_loss():
    mine = {"is": True}
    monitor, asked, run = looking(mine)
    monitor.setActive(True)
    run(5, frames=True)
    run(20)
    assert monitor.lost
    before = dict(asked)
    mine["is"] = False
    monitor.pilotChanged()
    assert (
        not monitor.lost
        and monitor.videoElsewhere
        and not monitor.lastFrameShown
        and monitor.frame_age() == (None, False)
    )
    run(3 * PHOTO_EVERY_S)
    assert not monitor.lost and asked == before


def test_a_reader_that_becomes_the_pilot_opens_the_video_at_once_and_then_alarms():
    mine = {"is": False}
    monitor, asked, run = looking(mine)
    monitor.setActive(True)
    run(60)
    mine["is"] = True
    monitor.pilotChanged()
    assert asked["retry"] == 1 and not monitor.videoElsewhere and not monitor.lost
    run(STARTUP_GRACE_S - 1)
    assert not monitor.lost, "the first picture is waited for as after «▶»"
    run(2)
    assert monitor.lost, "it never came: the new pilot is told"


def test_frames_that_do_come_are_shown_whoever_flies():
    monitor, _asked, run = looking({"is": False})
    monitor.setActive(True)
    run(3)
    assert monitor.videoElsewhere
    run(1, frames=True)
    assert not monitor.videoElsewhere
    run(LOST_AFTER_S + 1)
    assert monitor.videoElsewhere and not monitor.lost


def test_the_reader_and_the_pilot_of_one_camera(tmp_path):
    """The real roles of camera_agent, wired as in startup_flight."""
    _world, (a, *_), (b, *_) = pilot_and_reader(tmp_path)
    for agent, elsewhere in ((a, False), (b, True)):
        monitor, _sink, _clock = make()
        monitor.expected = lambda agent=agent: not agent.video_elsewhere("cam")
        monitor.setActive(True)
        assert monitor.videoElsewhere is elsewhere
    assert a.reader_watch() == {} and "reader" not in a.command_watch()
    watch = b.command_watch()
    assert watch["controls"] is False and watch["reader"] is True and watch["silentS"] < 1
    b._status_at -= 5 + STATUS_MS / 1000
    b._started_at = 0
    assert 4.5 < b.reader_watch()["silentS"] < 6


def dead(b, shell):
    """The camera of the reader ``b`` is switched off: no status answers, SSH refused; 21 s of it have passed."""

    def refused(command):
        shell.ran.append(command)
        raise OSError("no route")

    shell.run = refused
    b._status_at = b._started_at = time.monotonic() - ca.SILENT_S - 1


def look(b):
    b._next_try = 0.0
    b._ensure()


def red(b, seconds=20.0):
    watch = b.command_watch()
    assert b.video_elsewhere("cam") and watch.get("reader") is True and watch["silentS"] >= seconds, watch


def test_a_dead_camera_stays_red_after_the_flight_is_opened_anew(tmp_path):
    """Review of the repair: the reading ends after 20 s of silence, «Вийти», «▶», and nothing was red any more."""
    _world, _a, (b, shell, _link) = pilot_and_reader(tmp_path)
    dead(b, shell)
    for _ in range(3):
        look(b)
        assert not b._session
        red(b)
    b._devices.activeId = ""
    b._active_changed()
    b._devices.activeId = "cam"
    b._active_changed()
    for _ in range(3):
        look(b)
        red(b)


def test_a_dead_camera_stays_red_through_every_try_with_the_boot_key(tmp_path):
    """The station's own boot key for that camera is tried again and again: a session for a moment, never a pilot."""
    _world, _a, (b, shell, _link) = pilot_and_reader(tmp_path)
    b._boot_record = lambda device: {"key": "33" * 32, "made": 0.0, "fc": None}
    dead(b, shell)
    tried = 0
    for _ in range(6):
        look(b)
        tried += bool(b._session)
        red(b)
        if b._session:
            b._adopt_failed()
            red(b)
    assert tried, "the boot key was tried"


def test_a_camera_that_was_never_joined_and_dies_is_red(tmp_path):
    _world, _a, (b, shell, _link) = pilot_and_reader(tmp_path)
    b._end_reader()
    b._foreign["cam"] = "ПК А"
    b._quiet = None
    assert b.reader_watch()["silentS"] == 0, "it answers over SSH: calm"
    alive = shell.run
    dead(b, shell)
    look(b)
    since = b._quiet[1]
    look(b)
    assert b._quiet[1] == since, "a second failed try does not begin the silence anew"
    b._quiet = ("cam", since - 5, False)
    red(b, 4.0)
    shell.run = alive
    look(b)
    b._read_answers()
    assert b.controlRole == "reader" and b.reader_watch()["silentS"] < 1, "answers again: calm"


def test_the_pilots_restart_of_the_camera_is_no_lost_video_of_a_reader(tmp_path):
    """The camera is back, the pilot's agent not yet: no session file there, and still not this station's video."""
    world, _a, (b, _shell, _link) = pilot_and_reader(tmp_path)
    b._telemetry.telemetry = {"armed": None}
    world.agent, world.session_file = None, ""
    b._status_at = b._started_at = time.monotonic() - ca.SILENT_S - 1
    look(b)
    look(b)
    assert not b._session and "cam" not in b._foreign
    red(b)
    b._reader_left = ("cam", time.monotonic() - ca.READER_YIELD_S - 1)
    red(b)  # the pilot never came: one outage, the red does not stop for a while
    look(b)
    b._ask_status()
    b._read_answers()
    assert b._session and not b._reader and not b.video_elsewhere("cam") and b.reader_watch() == {}, "its own agent now"


def boot_answers(b):
    """The camera is back after a restart, its own boot agent took this station's boot key and answered."""
    b._telemetry.telemetry = {"armed": None}
    b._status_at = b._started_at = time.monotonic() - ca.SILENT_S - 1
    b._boot_record = lambda device: {"key": "33" * 32, "made": 0.0, "fc": None}
    look(b)
    if not b._session:
        look(b)
    assert b._session and b._adopt_boot is not None
    b._adopt_boot, b._adopting_until, b._adopt_parked, b._boot_agent = None, 0.0, False, True
    b._status_at, b._quiet = time.monotonic(), None
    assert b.video_elsewhere("cam") and b.reader_watch()["silentS"] == 0


def test_a_camera_that_dies_after_its_boot_agent_answered_is_red(tmp_path):
    """Second review: the wait for the pilot kept the screen calm for 90 s over a dead camera."""
    _world, _a, (b, shell, _link) = pilot_and_reader(tmp_path)
    boot_answers(b)
    dead(b, shell)
    red(b)
    started = []
    b._install = lambda *a, **k: started.append((a, k))
    for _ in range(4):
        look(b)
        red(b)
    assert started == [], "nothing is put there while the pilot is awaited"


def test_a_reader_joins_the_pilots_agent_that_replaced_the_boot_agent(tmp_path):
    """Second review: the silent boot key was kept for good, then «Відео немає» and a photo every 10 s."""
    _world, _a, (b, _shell, _link) = pilot_and_reader(tmp_path)
    boot_answers(b)
    b._status_at = b._started_at = time.monotonic() - ca.READER_LOOK_S - 1
    look(b)
    b._read_answers()
    assert b.controlRole == "reader" and b.video_elsewhere("cam") and b.reader_watch()["silentS"] < 1


def test_a_short_break_does_not_lose_the_boot_agent(tmp_path):
    """Third review: its key was tried once only, so a camera that answers looked dead until the wait was over."""
    _world, _a, (b, _shell, _link) = pilot_and_reader(tmp_path)
    boot_answers(b)
    b._status_at = b._started_at = time.monotonic() - ca.READER_LOOK_S - 1
    b._read_session = lambda device, host: setattr(b, "_adopt_read", device)  # no session file on the camera
    look(b)
    look(b)
    look(b)
    assert b._session and b._adopt_boot is not None, "the boot key is tried again"


def test_the_pilot_waits_for_no_other_station(tmp_path):
    _world, _a, (b, _shell, _link) = pilot_and_reader(tmp_path)
    b._reader_left = ("cam", time.monotonic())
    b._control_on()
    b._control_off_live()
    b._enabled, b._reader, b._session, b._boot_agent = False, False, True, True
    b._status_at = b._started_at = time.monotonic() - 60
    assert not b._former_reader_silent("cam", ca.READER_LOOK_S)


def test_a_late_answer_about_the_camera_left_behind_is_not_kept(tmp_path):
    _world, _a, (b, _shell, _link) = pilot_and_reader(tmp_path)
    b._devices.activeId = b._home = "other"
    b._finish("session", ("cam", "10.0.0.2", None))
    assert b._quiet is None


def test_another_camera_opened_forgets_the_silence_of_the_first(tmp_path):
    _world, _a, (b, _shell, _link) = pilot_and_reader(tmp_path)
    b._quiet = ("cam", time.monotonic() - 600, True)
    b._devices.activeId = "other"
    b._active_changed()
    assert b._quiet is None


def test_whoever_steers_is_never_told_the_video_is_elsewhere(tmp_path):
    _world, (a, *_), _b = pilot_and_reader(tmp_path)
    a._foreign["cam"] = "ПК Б"
    a._reader_left = ("cam", time.monotonic())
    assert a.enabled and not a.video_elsewhere("cam") and a.reader_watch() == {}


@pytest.mark.parametrize(
    "read, ages",
    [
        ([1500, 1500, 1500, 885, 1000, 988], None),  # the mode switch of the new pilot stands as the drone's
        ([1500, 1500, 1500, 885, 1675, 1500], None),  # it cannot: a Betaflight's own values with no radio, two PCs
        ([1500, 1500, 1500, 885, 1675, 1500], (0.3, 0.1)),
    ],
)
def test_the_chain_of_a_handover_on_the_ground(tmp_path, read, ages):
    """The pilot has no radio, the other station accepts: its ARM switch goes out off until the first picture came and the
    switch was lowered; then the motors may start."""
    _world, (a, *_), (b, _shell, _link) = pilot_and_reader(tmp_path)
    a._actions.via = ""
    b._still_disarmed = lambda: True
    b._telemetry.telemetry = {
        "armed": False,
        "provider": "MSP",
        "rcChannels": read,
        "fcSwitches": ARM5 + [{"kind": "mode", "channel": 5, "name": "ANGLE"}],
        "fcSwitchesKnown": True,
    }
    if ages:
        now = time.monotonic()
        b._telemetry.telemetry.update(armedAt=now - ages[0], rcChannelsAt=now - ages[1])
    monitor, sink, clock = make()
    monitor.expected = lambda: not b.video_elsewhere("cam")
    b.changed.connect(monitor.pilotChanged)
    monitor.setActive(True)
    block = arm_block.ArmBlock(video_lost=lambda: monitor.watching and monitor.lost, video_wait=monitor.video_wait)
    block.setActive(True)
    b.arm_hold = arm_block.ArmHold(block.hold_reason)

    def arm(value):
        b._actions.channels = [1500, 1500, 988, 1500, value, 988]
        b._send()
        return b._sent[4]

    b._actions.channels = [1500, 1500, 988, 1500, 1000, 988]
    a.offerTo(ca.owner_of(b"b" * 32))
    b._ask_status()
    b._read_answers()
    b.acceptOffer()
    b._read_answers()
    assert b.controlRole == "pilot" and b.enabled and not monitor.videoElsewhere, b.message
    assert arm(2000) == arm_block.ARM_LOW, "before the ban itself was looked at again"
    block.update()
    assert block.zone == "arriving" and arm(2000) == arm_block.ARM_LOW
    clock.now += 1
    sink.videoFrameChanged.emit(object())
    block.update()
    assert block.reason == "" and arm(2000) == arm_block.ARM_LOW, "never armed by the picture itself"
    assert arm(1000) == 1000 and arm(2000) == 2000


ARM5 = [{"kind": "arm", "channel": 4, "armUs": [[1700, 2100]]}]
UP = [1500, 1500, 1000, 1500, 2000]


def test_a_new_pilot_cannot_arm_before_the_first_picture():
    mine = {"is": False}
    monitor, sink, clock = make()
    monitor.expected = lambda: mine["is"]
    monitor.setActive(True)
    block = arm_block.ArmBlock(video_lost=lambda: monitor.watching and monitor.lost, video_wait=monitor.video_wait)
    block.setActive(True)
    hold = arm_block.ArmHold(block.hold_reason)

    def video():
        item = next(i for i in block.checklist if i["key"] == "video")
        return item["level"], item["text"]

    assert (block.reason, video()) == ("", ("unknown", arm_block.ELSEWHERE)), "a reader: no ban and no false tick"
    mine["is"] = True
    monitor.pilotChanged()
    assert hold.apply(UP, False, ARM5)[4] == arm_block.ARM_LOW, "held from the very first frame"
    block.update()
    assert (block.reason, block.zone, video()[0]) == (arm_block.ARRIVING, "arriving", "unknown")
    assert hold.apply(UP, False, ARM5)[4] == arm_block.ARM_LOW
    assert arm_block.ArmHold(block.hold_reason).apply(UP, True, ARM5)[4] == 2000, "running motors are never touched"
    clock.now += STARTUP_GRACE_S + 1
    monitor.evaluate()
    block.update()
    assert (block.reason, block.zone) == ("відео втрачено", "other")
    sink.videoFrameChanged.emit(object())
    block.update()
    assert (block.reason, video()) == ("", ("ok", "є"))
    assert hold.apply(UP[:4] + [1000], False, ARM5)[4] == 1000 and hold.apply(UP, False, ARM5)[4] == 2000


def test_an_ordinary_flight_start_is_not_held():
    monitor, _sink, _clock = make()
    monitor.setActive(True)
    assert monitor.video_wait() == ""


def test_the_side_readers_know_who_flies_before_the_agent_has_told(tmp_path):
    """The dish, «Обладнання» and the logs cost the pilot's camera a login each: none from a station that looks."""
    _world, (a, *_), (b, *_) = pilot_and_reader(tmp_path)
    for agent in (a, b):
        agent.group_flown = lambda device: "Пілот А"  # the group's list, as the other station would see it
    assert b.flown_elsewhere("cam") and not a.flown_elsewhere("cam"), "who steers knows better than the list"
    assert b.flown_elsewhere("another"), "a camera whose agent was not read yet: the list tells"
    b.group_flown = lambda device: ""
    assert not b.flown_elsewhere("another") and not b.flown_elsewhere("")

    def broken(_device):
        raise RuntimeError

    b.group_flown = broken
    assert not b.flown_elsewhere("another"), "not known: read as ever"


def test_startup_wires_the_side_readers():
    text = (HERE / "startup_cameras.py").read_text(encoding="utf-8")
    assert "camera_agent.group_flown = group.flying_now" in text
    assert "camera_agent.group_unsure = group.flyer_unknown" in text
    assert "connections.listed_elsewhere = camera_agent.listed_elsewhere" in text
    home = "connections.leave_alone = fc_link.leave_alone = camera_prepare.leave_alone = camera_agent.leave_alone"
    assert home in text
    assert "camera_guard.pilot_notes = camera_agent.pilot_notes" in text
    assert "starlink_dish.flown_elsewhere = camera_features.flown_elsewhere = camera_agent.flown_elsewhere" in text
    assert "starlink_dish.flyer_unknown = camera_features.flyer_unknown = camera_agent.flyer_unknown" in text
    flight = (HERE / "startup_flight.py").read_text(encoding="utf-8")
    assert "elsewhere=lambda: seat.leave_alone(device_id)" in flight
    assert "seat = camera_logs.Seat(camera_agent.flown_elsewhere)" in flight and "seat.note(device_id" in flight


def test_the_home_screen_leaves_a_flown_camera_alone_and_waits_to_hear_who_flies(tmp_path):
    """Bench 2.1.54-rc14: the start of a viewer's station alone took the pilot's second video down to 1-9 fps."""
    _world, (a, *_), (b, *_) = pilot_and_reader(tmp_path)
    assert not a.leave_alone("another") and not a.leave_alone(""), "in no group: as ever"
    for agent in (a, b):
        agent.group_unsure = lambda: True
    assert a.leave_alone("another") and b.leave_alone("another") and b.pilot_notes("another")
    assert not a.leave_alone("cam") and not b.leave_alone("cam"), "open in the flight screen: its own rules"
    for agent in (a, b):
        agent.group_unsure, agent.group_flown = lambda: False, lambda device: "Пілот А"
        agent._devices.activeId = ""
    assert a.leave_alone("another") and b.leave_alone("cam")
    a._enabled = False
    assert not a.leave_alone("cam"), "its agent answers to this station, whatever the list says"


def test_the_last_used_camera_is_not_read_at_the_start_while_another_station_flies_it(tmp_path):
    a, c = opened_fresh(tmp_path)
    c._devices.activeId, c._home, flown, read = "", "cam", ["Пілот А"], []
    c.group_flown = lambda device: flown[0]
    c._read_session = lambda device, host: read.append(device)
    c._ensure()
    assert read == [] and not c._session
    c._steering = True
    c._ensure()
    assert read == ["cam"], "left steering (a crash in flight): its own drone is looked for at once"
    c._steering, flown[0] = False, ""
    c._ensure()
    assert read == ["cam", "cam"]


def opened_fresh(tmp_path, ours=True):
    world, (a, *_), _b = pilot_and_reader(tmp_path)
    c, *_ = station(tmp_path, world, "ПК В", b"c" * 32, 0x33)
    c._connections.oursFor = lambda device: ours
    c._ensure_timer.start(10**6)
    return a, c


def test_a_station_outside_the_group_waits_for_the_first_word_about_who_flies(tmp_path):
    """Opened first thing after the start, with no group's list: «not known yet» is not «nobody»."""
    a, c = opened_fresh(tmp_path)
    assert c.flyer_unknown("cam") and not c.flown_elsewhere("cam")
    assert not a.flyer_unknown("cam") and not c.flyer_unknown("another") and not c.flyer_unknown("")
    c._ensure()
    assert not c.flyer_unknown("cam") and c.flown_elsewhere("cam")


FLOWN = {"asked": False, "paused": False}


def at_home(tmp_path):
    """A station outside the group, just started: its home screen has the camera another one flies."""
    a, c = opened_fresh(tmp_path)
    c._devices.activeId, c._home, c._who_read = "", "cam", ""
    return a, c


def test_outside_the_group_one_login_asks_who_flies_and_the_others_wait(tmp_path):
    """Bench 2.1.54-rc15: nine logins in the first 5 s took the pilot's second video down to 1-6 fps."""
    _a, c = at_home(tmp_path)
    assert c.leave_alone("cam") and not c.leave_alone("another"), "only the camera that is being asked"
    c._ensure()
    assert c._who_read == "cam" and c._reader, "the agent's own login does not wait for itself"
    assert c.leave_alone("cam"), "joined, and the agent has not answered yet"
    c._status, c._status_at = {"videoPause": FLOWN, "slots": {"pilot": {"silentMs": 100}}}, time.monotonic()
    assert c.leave_alone("cam"), "its video goes on and its pilot is heard"
    c._started_at -= 10**4
    c._home_asked["cam"] -= 10**4
    c._foreign_at = ("cam", -(10.0**4))
    assert c.leave_alone("cam"), "for the whole flight, not only at the start"
    c._status["videoPause"] = {"asked": False, "paused": True}
    assert c.leave_alone("cam"), "a weak link's own pause, in flight"
    c._status["videoPause"] = {"asked": True, "paused": True}
    assert not c.leave_alone("cam"), "everybody is on the home screen: the camera is prepared as ever"
    c._status = {"videoPause": FLOWN, "slots": {"pilot": {"silentMs": ca.TAKEOVER_S * 1000 + 1}}}
    assert not c.leave_alone("cam"), "the pilot's station is gone"
    c._status = {"slots": {"pilot": {"silentMs": 100}}}
    assert not c.leave_alone("cam"), "an agent that does not say: as before"


def test_the_first_word_is_not_waited_for_for_ever(tmp_path, monkeypatch):
    _a, c = at_home(tmp_path)
    now = [time.monotonic()]
    monkeypatch.setattr(ca.time, "monotonic", lambda: now[0])
    c._shell_for = None  # the camera does not answer
    assert c.leave_alone("cam")
    c._ensure()
    assert c._who_read == "" and c.leave_alone("cam")
    now[0] += ca.WHO_WAIT_S + 0.1
    assert not c.leave_alone("cam")
    c._foreign_at = ("cam", now[0])
    assert c.leave_alone("cam"), "another station's agent runs there"
    now[0] += ca.WHO_WAIT_S + 0.1
    assert not c.leave_alone("cam"), "and lets nobody join it"


class empty_shell:
    """A camera just restarted: no agent and no session file there."""

    def __enter__(self):
        return self

    def __exit__(self, *_a):
        return False

    def run(self, _command, *_a, **_k):
        return 0, "now=100\n"


def test_a_camera_nobody_flies_or_without_our_firmware_is_not_held(tmp_path):
    _a, c = at_home(tmp_path)
    c._connections.oursFor = lambda device: False
    assert not c.leave_alone("cam")
    c._connections.oursFor = lambda device: True
    c._shell_for = lambda host: empty_shell()
    c._install = lambda *a, **k: None
    assert c.leave_alone("cam")
    c._ensure()
    assert not c.leave_alone("cam"), "no agent of another station there"


@pytest.mark.parametrize("kept", ["boot", "parked"])
def test_a_key_that_is_only_tried_does_not_make_this_station_the_pilot(tmp_path, kept):
    """The one who looks prepared or flew this camera before: its old key is tried first, nothing answers it."""
    _a, c = opened_fresh(tmp_path)
    if kept == "boot":
        c._boot_record = lambda device: {"key": "33" * 16, "made": 1.0, "fc": None}
    else:
        record = {"device": "cam", "key": "33" * 16, "parked": True, "control": "0", "epoch": 1.0}
        c._vault.put(ca.VAULT_KEY, json.dumps(record).encode())
    c._ensure()
    assert c._session and not c._reader and c._adopting_until, "the key is being tried"
    assert c.flyer_unknown("cam") and c.pilot_notes("cam")
    c.group_flown = lambda device: "Пілот А"
    assert c.flown_elsewhere("cam")
    c._adopt_failed()
    c._ensure()
    assert c._reader and c.flown_elsewhere("cam") and c.pilot_notes("cam")


def test_only_a_pilot_who_is_heard_leaves_the_notes_for_all(tmp_path, monkeypatch):
    """Nobody's notes = a camera last known disarmed restarts itself: the one who looks writes them when in doubt."""
    _world, (a, *_), (b, *_) = pilot_and_reader(tmp_path)
    assert b.pilot_notes("cam") and not a.pilot_notes("cam")
    status = b._status
    monkeypatch.setattr(b, "_pilot_silence", lambda: ca.TAKEOVER_S + 1)
    assert not b.pilot_notes("cam"), "the pilot's station is gone, maybe with the drone in the air"
    monkeypatch.undo()
    assert b.pilot_notes("cam")
    b._status_at -= 10
    assert b._status is status and b.pilot_notes("cam"), "a gap in this station's own link brings no login"
    b.group_flown = lambda device: "Пілот А"
    b._status_at -= ca.TAKEOVER_S
    assert not b.pilot_notes("cam"), "the agent is silent for long; the list alone is not enough in flight"
    b._devices.activeId = ""
    assert not b.pilot_notes("cam"), "nor on the home screen, for the camera still read"
    assert b.pilot_notes("another") and not b.pilot_notes(""), "the home screen: nothing is flown from here"


def test_after_a_gap_that_ended_the_reading_this_station_notes_again(tmp_path):
    _world, _a, (b, *_) = pilot_and_reader(tmp_path)
    b._who_asked = ("cam", time.monotonic() - ca.WHO_WAIT_S)  # opened long ago
    b._status_at = b._started_at = time.monotonic() - ca.SILENT_S - 0.1
    b._shell_for = None  # the camera does not answer now
    b._ensure()
    assert not b._reader and not b.pilot_notes("cam"), "nobody was heard for 20 s: the camera must not go without notes"


def test_the_wait_for_who_flies_ends(tmp_path, monkeypatch):
    _a, c = opened_fresh(tmp_path)
    now = [1000.0]
    monkeypatch.setattr(ca.time, "monotonic", lambda: now[0])
    assert c.flyer_unknown("cam")
    now[0] += ca.WHO_WAIT_S + 0.1
    assert not c.flyer_unknown("cam"), "a camera that tells nothing is read as ever"
    c._devices.activeId = ""
    c._active_changed()
    c._devices.activeId = "cam"
    c._active_changed()
    assert c.flyer_unknown("cam"), "opened again: somebody may have taken it since"


def test_a_camera_without_our_firmware_is_not_waited_for(tmp_path):
    _a, c = opened_fresh(tmp_path, ours=False)
    assert not c.flyer_unknown("cam")


def test_the_pilot_who_leaves_while_another_looks_reads_the_logs_of_its_flight(tmp_path):
    import camera_logs

    world, (a, *_), (b, *_) = pilot_and_reader(tmp_path)
    now = [0.0]
    seats = {x: camera_logs.Seat(x.flown_elsewhere, clock=lambda: now[0]) for x in (a, b)}
    for agent, seat in seats.items():
        seat.note("cam", False)
    assert seats[b].leave_alone("cam") and not seats[a].leave_alone("cam")
    a._home, a._devices.activeId = "cam", ""
    a._active_changed()
    for _ in range(6):
        world.now += 1
        for agent in (a, b):
            if agent is b and agent._reader:
                agent._open_at = -1e9
            agent._ask_status()
            agent._read_answers()
    assert a.flown_elsewhere("cam"), "the drone went to the one who looks"
    assert not seats[a].leave_alone("cam"), "its own flight, on the ground"
    now[0] = camera_logs.OWN_FLIGHT_S + 1
    assert seats[a].leave_alone("cam"), "the other one may have taken off"
    for armed in (True, None):
        now[0] = 0.0
        flown = camera_logs.Seat(lambda device: now[0] > 0, clock=lambda: now[0])
        flown.note("cam", armed)
        now[0] = 1.0
        assert flown.leave_alone("cam"), "maybe in the air: the video of who flies comes first"


def test_startup_wires_the_monitor_to_the_pilot():
    text = (HERE / "startup_flight.py").read_text(encoding="utf-8")
    assert "link_monitor.expected = lambda: not camera_agent.video_elsewhere(d.activeId)" in text
    assert "video_wait=link_monitor.video_wait," in text and "ArmHold(arm_block.hold_reason)" in text
    assert "camera_agent.changed.connect(link_monitor.pilotChanged)" in text


def test_the_bar_of_a_reader_is_calm_and_says_where_the_video_is():
    run = Run()
    state = run.feed(120, **READER)
    assert state["line"] == "ok" and not state["videoRed"] and not state["cameraRed"] and run.sounds == []
    assert state["places"] == {"link": "ok", "hardware": "off"}
    assert state["message"]["level"] == "info"
    assert state["message"]["text"] == "Лише перегляд · відео йде станції, що керує"


def test_a_readers_lost_camera_stays_red():
    run = Run()
    run.feed(20, **READER)
    assert not run.feed(1, **{**READER, "silentS": READER_SILENT_S - 1})["cameraRed"], "one short break is no alarm"
    state = run.feed(1, **{**READER, "silentS": READER_SILENT_S + 1})
    assert state["cameraRed"] and state["line"] == "bad" and state["places"]["link"] == "bad"
    assert state["message"]["text"].startswith("Камера не відповідає") and run.sounds == ["red"]
    state = run.feed(10, **READER)
    assert not state["cameraRed"] and state["line"] == "ok"


def test_the_handover_either_way_flashes_nothing_red():
    run = Run()
    run.feed(20)
    state = run.feed(0.2, **{**READER, "frameAge": 0.6, "seenFrame": True})
    assert not state["videoRed"] and state["message"]["level"] == "info"
    run.feed(60, **READER)
    state = run.feed(3, **{**ELSEWHERE, "videoMine": True})
    assert not state["videoRed"] and run.sounds == [], "the new pilot's first picture is waited for"
    assert run.feed(5)["line"] == "ok"
    assert run.feed(2, frameAge=2.0)["videoRed"], "and then a standing picture is red again"


def test_a_pilot_given_the_drone_in_a_loss_is_red_no_more():
    run = Run()
    run.feed(20)
    assert run.feed(3, frameAge=3.0)["videoRed"]
    assert not run.feed(0.2, **READER)["videoRed"]


def run_scene(script, **env):
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software", PYTHONIOENCODING="utf-8", **env)
    done = subprocess.run(
        [sys.executable, "-c", script], cwd=HERE, env=env, capture_output=True, text=True, encoding="utf-8", timeout=120
    )
    assert done.returncode == 0 and "ok" in done.stdout, done.stdout + done.stderr


BAR = r"""
RED = QColor(bar.property('red')).name()
def walk(item):
    yield item
    for c in item.childItems():
        yield from walk(c)
def part(name):
    found = next((o for o in walk(bar) if o.objectName() == name), None)
    assert found is not None, name
    keep.append(found)
    return found
def told(): return part('messageLineText').property('text')
def red_texts():
    return [str(o.property('text')) for o in walk(bar) if o.property('text') and o.property('visible')
            and hasattr(o.property('color'), 'name') and o.property('color').name() == RED]
def js(v): return v.toVariant() if hasattr(v, 'toVariant') else v
READER = dict(frameAge=None, seenFrame=False, fps=0, videoMs=None, videoMine=False, controls=False, reader=True, silentS=0.0)
emit(props['cameraAgent'], enabled=False, readOnly=True)
emit(monitor, fps=0, videoElsewhere=True)
emit(words, details={'hasStream': False, 'kbps': 0, 'lossPct': 0.0})
bar.setProperty('linkFps', 0); bar.setProperty('video', dict(video, state='playing'))
check = load('HardwareCheck.qml', video={'streamId': 's1', 'state': 'playing'}, telemetry=tele)
run_model(60, **READER); settle()
assert told() == 'Лише перегляд · відео йде станції, що керує', told()
assert red_texts() == [] and bar.property('hasBad') is False, red_texts()
assert part('flightBarHardware').property('level') != 'problem', part('flightBarHardware').property('value')
assert part('flightBarLinkOpen').property('level') == 'ready', part('flightBarLinkOpen').property('level')
assert js(check.property('camera'))['level'] == 'ok', js(check.property('camera'))
# A real trouble of a reader stays: the battery's alarm, and the camera itself not answering.
critical = {'code': 'cell-voltage-low', 'level': 'critical', 'text': 'Батарея розряджена'}
emit(alerts, active=True, level='critical', text=critical['text'], alerts=[critical]); settle()
assert 'Батарея розряджена' in told(), told()
emit(alerts, active=False, level='warning', text='', alerts=[])
run_model(2, **dict(READER, silentS=5.0)); settle()
assert told().startswith('Камера не відповідає') and bar.property('hasBad') is True, told()
assert part('flightBarLinkOpen').property('level') == 'problem'
print('ok')
"""


def test_the_flight_bar_and_hardware_of_a_reader():
    scene = top.SCENE.replace("'lastFrameShown': bool,", "'lastFrameShown': bool, 'videoElsewhere': bool,")
    scene = scene.replace("lastFrameShown=False,", "lastFrameShown=False, videoElsewhere=False,")
    scene = scene.replace("controlOff={}", "controlOff={}, readOnly=False")
    scene = scene.replace("'controlOff': 'QVariantMap'}", "'controlOff': 'QVariantMap', 'readOnly': bool}")
    assert scene.count("videoElsewhere") == 2 and "'readOnly'" in scene
    run_scene(
        base.SCRIPT[: base.SCRIPT.index("bar = load(")] + "import os\nfrom PySide6.QtGui import QColor\n" + scene + BAR
    )


def test_the_connection_window_of_a_reader():
    start = headline.SCRIPT.index("# Loss: what is wrong")
    script = headline.SCRIPT[:start]
    script = script.replace("Monitor = make('Monitor', {", "Monitor = make('Monitor', {'videoElsewhere': bool, ", 1)
    script = script.replace("linkMonitor=Monitor(", "linkMonitor=Monitor(videoElsewhere=False, ", 1)
    script += r"""
put('linkMonitor', videoElsewhere=True, fps=0)
assert head() == ('ok', 'Лише перегляд · відео йде станції, що керує'), head()
assert check.property('level') == 'ready', (check.property('level'), check.property('reason'))
print('ok')
"""
    assert (
        script.count("videoElsewhere") == 3
    ), "the stand-in monitor of test_connection_chain_qml is written otherwise now"
    run_scene(script)


def test_the_words_and_the_cover_go_by_the_frames_not_by_the_player():
    """LowLatencyPlayer says «playing» over UDP while it only waits for packets: the notice never came."""
    text = (HERE / "Main.qml").read_text(encoding="utf-8")
    strip = (HERE / "ControlHandover.qml").read_text(encoding="utf-8")
    assert "linkMonitor.videoElsewhere === true" in strip
    assert "ReadOnlyNotice" not in text, "nothing in the middle of the screen (owner 2026-12-31)"
    cover = text.split('objectName: "videoElsewhereCover"', 1)[1][:200]
    assert "visible: linkMonitor.videoElsewhere" in cover and 'color: "black"' in cover


def test_the_strip_names_all_that_goes_to_the_pilot():
    """The owner asked why a reader has no thermal picture and no sound either (two PCs, 2026-12-31)."""
    text = (HERE / "ControlHandover.qml").read_text(encoding="utf-8")
    assert "відео, тепловізор і звук ідуть лише їй" in text
