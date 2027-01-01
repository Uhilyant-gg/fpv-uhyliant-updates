"""The ARM switch raised while the camera restarts (bench 2.1.47, bug 2): the controls come back and the first frame would
carry it. A drone known disarmed before gets nothing until the switch is seen down, and the pilot is told; one that was
armed, or whose state was not known, gets its controls at once, whichever way they come back. Any flight controller: the
ARM switch on any channel, reversed too, MSP or MAVLink, the channels over CRSF."""

import json
import time

import pytest

import arm_block
import camera_agent as ca
from test_camera_agent import Fc, Vault, make, status_bytes
from test_camera_agent_boot import NONCE, TAKE, _answers, _asked, _counting_random, _image, _signed_by

CRSF = {"port": "/dev/ttyS1", "baud": 420000, "protocol": "CRSF"}


def _switch(channel, low, high):
    return [{"channel": channel, "name": "ARM", "kind": "arm", "block": True, "armUs": [(low, high)]}]


# name: (protocol, the channels' own port, the ARM switch, its position up and down)
CONTROLLERS = {
    "Betaflight, MSP": ("MSP", None, _switch(4, 1700, 2100), 1900, 1000),
    "Betaflight, channels over CRSF": ("MSP", CRSF, _switch(4, 1700, 2100), 1900, 1000),
    "INAV, ARM on channel 9": ("MSP", None, _switch(8, 1300, 2100), 1500, 1000),
    "ArduPilot, reversed on channel 12": ("MAVLink", None, _switch(11, 900, 1300), 1000, 2000),
}
WAYS = ("signed request", "own new agent", "SSH repair")
every_controller = pytest.mark.parametrize("name", CONTROLLERS)
every_way = pytest.mark.parametrize("way", WAYS)


class Flight:
    """The station flies: the controls are on, the controller says ``armed``, then the camera goes and comes back."""

    def __init__(self, tmp_path, name="Betaflight, MSP", armed=False):
        protocol, rc, self.switches, self.up, self.down = CONTROLLERS[name]
        self.wall = [10_000.0]
        agent, self.shell, self.sock, self.telemetry, self.actions = make(
            tmp_path, vault=Vault(), wall=lambda: self.wall[0], protocol=protocol
        )
        self.agent = agent
        agent._random = _counting_random()
        agent._fc_link = Fc(protocol, rc=rc)
        self.actions.channels = [1500, 1500, 1000, 1500] + [1500] * 12
        self.switch(False)
        _image(self.shell, ["0" * 32])
        _answers(self.sock)
        self.says(False)
        agent._ensure()
        self.boot = bytes.fromhex(json.loads(bytes(agent._vault.get(ca.BOOT_VAULT)).decode())["cam"]["key"])
        self.hears()
        agent.setEnabled(True)
        assert agent.enabled
        self.frame()
        if armed is not False:
            self.switch(True)
            self.frame()
            self.says(armed)
            for _ in range(30):  # 15 s of flight: known armed, or the controller's data long gone
                self.hears()
                agent._ask_status()
        self.frame()

    def switch(self, up):
        self.actions.channels[self.switches[0]["channel"]] = self.up if up else self.down

    def says(self, armed):
        """The controller's data at the station (None: gone, its switches with them)."""
        self.telemetry.telemetry = {"armed": armed} | (
            {} if armed is None else {"fcSwitches": self.switches, "fcFailsafe": "ok"}
        )

    def hears(self):
        self.agent._status = {"switchable": True, "state": "active"}
        self.agent._status_at = time.monotonic()

    def frame(self):
        """What the drone's camera got from one look of the control thread: the ARM switch in it (None: no frame)."""
        self.sock.sent.clear()
        self.agent._send_frame()
        got = [d for d, _ in self.sock.sent if d[3] == 1]
        if not got:
            return None
        channel = self.switches[0]["channel"]
        value = int.from_bytes(got[0][9 + 2 * channel : 11 + 2 * channel], "little")
        return arm_block.arm_on([0] * channel + [value], self.switches)

    def camera_goes(self, quiet=2.0):
        self.says(None)
        agent = self.agent
        agent._status_at = agent._started_at = agent._fc_heard_at = time.monotonic() - quiet
        self.wall[0] += 30

    def camera_comes(self, way):
        agent, sock = self.agent, self.sock
        self.shell.ran.clear()
        if way == "SSH repair":  # nothing of ours starts at boot there: the station looks after SILENT_S and logs in
            agent._status_at = agent._started_at = time.monotonic() - ca.SILENT_S - 1
            agent._ensure()
        else:
            sock.sent.clear()
            agent._ask_status()
            asked = [d for d, _ in sock.sent if d[3] == 2 and _signed_by(d, self.boot)][-1]
            seq = int.from_bytes(asked[4:8], "little")
            metrics = TAKE if way == "signed request" else b""
            sock.answers.append(status_bytes(seq, control=0, key=self.boot, fc=(1, 0, 0, 0, 0), metrics=metrics))
            agent._read_answers()
            agent._controls_back()
            if way == "signed request":
                seq, asked = _asked(sock, self.boot)
                key = ca.take_key(self.boot, NONCE, bytes.fromhex(asked["salt"]))
                sock.answers.append(status_bytes(seq, control=0, key=key, fec=(0, 16, 0, 0, 0, 0), fc=(1, 0, 0, 0, 0)))
                agent._read_answers()
        assert agent.enabled and not agent._boot_agent
        assert bool(self.shell.ran) is (way != "signed request")
        self.hears()

    def long(self):
        """However long the pilot takes."""
        if self.agent._arm_look:
            self.agent._arm_look = time.monotonic() - 1


@every_way
@every_controller
def test_disarmed_before_and_the_switch_raised_meanwhile_nothing_goes_until_it_is_lowered(tmp_path, name, way):
    fly = Flight(tmp_path, name)
    assert fly.frame() is False
    fly.camera_goes()
    fly.switch(True)
    fly.frame()
    fly.camera_comes(way)
    for _ in range(3):
        assert fly.frame() is None, "the ARM switch must not reach the flight controller"
        fly.long()
    off = fly.agent.controlOff
    assert off.get("key") == "arm" and off["level"] == "bad", "and the pilot is told at once, before any data are back"
    assert fly.agent.state["level"] == "bad" and "ARM" in fly.agent.state["text"]
    assert fly.agent.control_health()[0] == "off"
    fly.says(False)
    assert fly.frame() is None and fly.agent.controlOff.get("key") == "arm", "the controller says the same"
    fly.says(None)
    fly.long()
    assert fly.frame() is None, "its data gone again: nothing has gone to it since"
    fly.switch(False)
    assert fly.frame() is False and fly.agent.controlOff == {}, "lowered: the controls go on by themselves"
    fly.switch(True)
    assert fly.frame() is True, "and the switch works as always"


@every_way
@every_controller
def test_armed_before_the_controls_come_back_at_once_with_arm(tmp_path, name, way):
    fly = Flight(tmp_path, name, armed=True)
    fly.camera_goes()
    fly.frame()
    fly.camera_comes(way)
    assert fly.frame() is True, "it may be flying: the very first frame, with ARM"
    assert fly.agent.controlOff == {}, "«вимкніть ARM» is never said to a drone that may fly"


@every_way
@every_controller
def test_not_known_before_the_controls_come_back_at_once_with_arm(tmp_path, name, way):
    """The controller's data were gone long before the restart: it may be flying, so nothing is held and nothing is said."""
    fly = Flight(tmp_path, name, armed=None)
    fly.camera_goes()
    fly.camera_comes(way)
    assert fly.frame() is True
    assert fly.agent.controlOff == {}


@every_way
def test_armed_just_before_the_restart_is_a_drone_that_may_fly(tmp_path, way):
    """The controller's last word is «disarmed», but the ARM switch went up right after it and the camera still answered:
    the frame was taken, the word is older than the arming."""
    fly = Flight(tmp_path)
    fly.switch(True)
    assert fly.frame() is True
    fly.camera_goes()
    fly.frame()
    fly.camera_comes(way)
    assert fly.frame() is True
    assert fly.agent.controlOff == {}


@every_way
def test_a_switch_up_all_along_that_the_controller_refuses_is_held_too(tmp_path, way):
    """ARM up for long and still «disarmed»: the controller refuses it. After the restart it would be new to it."""
    fly = Flight(tmp_path)
    fly.switch(True)
    assert fly.frame() is True, "as always: its own refusal"
    fly.agent._arm_out_at -= 60
    fly.frame()
    fly.camera_goes()
    fly.camera_comes(way)
    assert fly.frame() is None and fly.agent.controlOff.get("key") == "arm"
    fly.switch(False)
    assert fly.frame() is False


def test_raised_while_the_camera_is_away_no_frame_goes_even_without_a_restart(tmp_path):
    """The link was gone for a moment only: the same agent takes the next frame, no «controls are back» step at all."""
    fly = Flight(tmp_path)
    fly.camera_goes()
    fly.switch(True)
    assert fly.frame() is None
    fly.hears()
    fly.says(False)
    fly.long()
    assert fly.frame() is None and fly.agent.controlOff.get("key") == "arm"
    fly.switch(False)
    assert fly.frame() is False


def test_a_late_answer_is_not_a_camera_that_is_away(tmp_path):
    fly = Flight(tmp_path)
    fly.agent._status_at = fly.agent._started_at = time.monotonic() - 0.6
    fly.switch(True)
    assert fly.frame() is True, "the usual arming"


def test_an_armed_drone_keeps_its_controls_through_a_silence(tmp_path):
    fly = Flight(tmp_path, armed=True)
    fly.camera_goes()
    assert fly.frame() is True
    fly.switch(False)
    fly.frame()
    fly.switch(True)
    assert fly.frame() is True, "the pilot's own hand: nothing of it is held"


def test_the_camera_hangs_again_while_the_switch_is_still_up(tmp_path):
    """Bench 2.1.47, 21:43: back for 1.4 s, then a hang. The hold and the warning outlive the second restart."""
    fly = Flight(tmp_path)
    fly.camera_goes()
    fly.switch(True)
    fly.camera_comes("signed request")
    fly.says(False)
    assert fly.frame() is None
    fly.camera_goes()
    fly.long()
    assert fly.frame() is None
    fly.agent._take_asked = ""  # another start names another number
    fly.camera_comes("own new agent")
    fly.long()
    assert fly.frame() is None and fly.agent.controlOff.get("key") == "arm"
    fly.switch(False)
    assert fly.frame() is False


def test_a_radio_that_goes_away_meanwhile_does_not_end_the_hold(tmp_path):
    fly = Flight(tmp_path)
    fly.camera_goes()
    fly.switch(True)
    fly.camera_comes("own new agent")
    fly.actions.age = 5.0
    fly.long()
    assert fly.frame() is None
    fly.actions.age = 0.02
    assert fly.frame() is None, "plugged in again with the switch still up"
    fly.switch(False)
    assert fly.frame() is False


def test_the_controller_says_armed_the_hold_ends_at_once(tmp_path):
    """Whatever the station thought: the controller's own word is the truth."""
    fly = Flight(tmp_path)
    fly.camera_goes()
    fly.switch(True)
    fly.camera_comes("own new agent")
    assert fly.frame() is None
    fly.says(True)
    assert fly.frame() is True and fly.agent.controlOff == {}


def test_a_controller_whose_arm_switch_is_not_known_gets_its_controls(tmp_path):
    fly = Flight(tmp_path)
    fly.agent._arm_map = ("", None)
    fly.camera_goes()
    fly.switch(True)
    fly.camera_comes("own new agent")
    assert fly.frame() is True, "nothing to look at: as before («Готовність до зльоту» says so)"


@pytest.mark.parametrize("armed", (False, True))
def test_with_the_arm_ban_of_a_lost_picture_the_same(tmp_path, armed):
    """The station's «Заборона арму» holds ARM low while the picture is gone. It is over once the picture is back, which may
    be long before the controls are (43 s on the bench): then only this guard is left."""
    fly = Flight(tmp_path, armed=armed)
    reason = [""]
    fly.agent.arm_hold = arm_block.ArmHold(lambda: reason[0])
    fly.frame()
    reason[0] = "камера перезапускається"
    fly.frame()
    fly.camera_goes()
    fly.frame()
    reason[0] = ""  # the picture is back
    fly.frame()
    fly.switch(True)
    fly.camera_comes("own new agent")
    assert fly.frame() is (True if armed else None)
    assert (fly.agent.controlOff.get("key") == "arm") is not armed


# --- the radio goes away and comes back (audit of the controls, S1) --------------------------------------------------
class Radio(Flight):
    """A clock moved by hand; the controller's «armed» with the time of its answer, as the real readers give it."""

    def __init__(self, tmp_path, monkeypatch, name="Betaflight, MSP", armed=False):
        self.now = 1000.0
        self.word, self.answers = False, True
        monkeypatch.setattr(ca.time, "monotonic", lambda: self.now)
        super().__init__(tmp_path, name)
        self.telemetry.telemetry["armingRudder"] = 0
        self.go(10)
        if armed is not False:
            self.switch(True)
            self.frame()
            self.word = True
            self.go(15)
            if armed is None:
                self.data_gone()
                self.go(20)

    def says(self, armed):
        super().says(armed)
        self.telemetry.telemetry |= {"armedAt": self.now} if armed is not None else {}

    def data_gone(self):
        self.answers = False
        self.says(None)

    def go(self, seconds):
        """The camera answers twice a second and so does the controller; what went out."""
        out = set()
        for _ in range(int(seconds * 2)):
            self.now += 0.5
            self.hears()
            if self.answers:
                self.says(self.word)
            self.agent._word_look()
            out.add(self.frame())
        return out

    def gap(self, seconds=5.0, before=lambda: None):
        """The cable is out for that long; ``before``: what happens meanwhile."""
        self.actions.age = 5.0
        assert self.frame() is None
        before()
        self.go(seconds)
        self.actions.age = 0.02


@every_controller
def test_arm_raised_while_the_radio_was_away_waits_for_the_switch(tmp_path, monkeypatch, name):
    fly = Radio(tmp_path, monkeypatch, name)
    fly.gap(before=lambda: fly.switch(True))
    assert fly.frame() is None, "ARM must not come with the radio's return"
    assert fly.go(30) == {None}, "however long"
    off = fly.agent.controlOff
    assert off.get("key") == "arm" and "вимкніть ARM" in off["text"], "and the pilot is told what to do"
    fly.switch(False)
    assert fly.frame() is False and fly.agent.controlOff == {}
    fly.switch(True)
    assert fly.frame() is True, "the switch works as always"


@every_controller
def test_landed_and_disarmed_while_the_radio_was_away_is_the_ground(tmp_path, monkeypatch, name):
    fly = Radio(tmp_path, monkeypatch, name, armed=True)
    fly.gap(before=lambda: setattr(fly, "word", False))
    assert fly.frame() is None and fly.go(10) == {None}
    assert fly.agent.controlOff.get("key") == "arm"
    fly.switch(False)
    assert fly.frame() is False


@pytest.mark.parametrize("seconds", (0.5, 1.0, 5.0, 60.0))
@every_controller
def test_a_cable_that_falls_out_in_flight_gives_the_drone_back_at_once(tmp_path, monkeypatch, name, seconds):
    for case, armed, meanwhile in (
        ("known armed", True, lambda: None),
        ("its data long gone", None, lambda: None),
        ("its data gone in the gap", True, lambda: fly.data_gone()),
    ):
        (tmp_path / case).mkdir()
        fly = Radio(tmp_path / case, monkeypatch, name, armed=armed)
        fly.gap(seconds, meanwhile)
        assert fly.frame() is True, case
        assert fly.agent.controlOff == {}, "«вимкніть ARM» is never said to a drone that may fly"


@every_controller
def test_armed_just_before_the_radio_went_is_not_the_ground(tmp_path, monkeypatch, name):
    """The last «disarmed» is older than the ARM that went out: the drone may have taken off."""
    fly = Radio(tmp_path, monkeypatch, name)
    fly.switch(True)
    assert fly.frame() is True
    fly.answers = False  # no newer word; the old one is still shown for a while
    fly.gap(1.5)
    assert fly.telemetry.telemetry["armed"] is False and fly.frame() is True
    fly.data_gone()
    fly.gap(5)
    assert fly.frame() is True


@every_controller
def test_the_radio_back_with_arm_down_steers_at_once(tmp_path, monkeypatch, name):
    fly = Radio(tmp_path, monkeypatch, name)
    fly.gap()
    assert fly.frame() is False
    fly.switch(True)
    assert fly.frame() is True, "the gap is over: the usual arming"


@every_controller
def test_the_ground_whose_data_went_in_the_gap_is_held_until_armed_is_said(tmp_path, monkeypatch, name):
    fly = Radio(tmp_path, monkeypatch, name)
    fly.agent._rudder_known = True  # no stick arms it
    fly.go(1)
    fly.gap(before=lambda: (fly.data_gone(), fly.switch(True)))
    assert fly.frame() is None and fly.go(10) == {None}
    fly.says(True)
    assert fly.frame() is True and fly.agent.controlOff == {}, "the controller's own word ends it"


def test_a_radio_away_for_less_than_a_second_is_no_gap(tmp_path, monkeypatch):
    fly = Radio(tmp_path, monkeypatch)
    fly.gap(0.5, lambda: fly.switch(True))
    assert fly.frame() is True


def test_prearm_left_up_is_not_arm_after_a_gap(tmp_path, monkeypatch):
    fly = Radio(tmp_path, monkeypatch)
    fly.switches = fly.switches + [PREARM]
    fly.actions.channels[5] = 1900
    fly.go(1)
    fly.gap()
    assert fly.frame() is not None and fly.agent.controlOff == {}
    fly.gap(before=lambda: fly.switch(True))
    assert fly.frame() is None, "ARM itself is still looked at"
    fly.switch(False)
    assert fly.frame() is not None and fly.agent.controlOff == {}, "ARM is down: PREARM left up holds nothing"


PREARM = {"channel": 5, "name": "PREARM", "kind": "arm", "block": True, "armUs": [(1700, 2100)]}


@pytest.mark.parametrize("prearm", (False, True))
def test_arm_raised_while_nothing_is_heard_is_held_with_prearm_left_up_too(tmp_path, monkeypatch, prearm):
    fly = Radio(tmp_path, monkeypatch)
    if prearm:
        fly.switches = fly.switches + [PREARM]
        fly.actions.channels[5] = 1900
    fly.go(10)
    fly.answers = False
    for _ in range(4):  # the link is gone for 2 s
        fly.now += 0.5
        fly.frame()
    fly.switch(True)
    assert fly.frame() is None


def test_armed_with_prearm_long_up_just_before_the_radio_went_is_not_the_ground(tmp_path, monkeypatch):
    """PREARM up for long says nothing about when ARM went up: the drone may have taken off since its last word."""
    fly = Radio(tmp_path, monkeypatch)
    fly.switches = fly.switches + [PREARM]
    fly.actions.channels[5] = 1900
    fly.go(10)
    fly.switch(True)
    assert fly.frame() is True
    fly.answers = False
    fly.gap(1.5)
    assert fly.frame() is True


def test_a_gap_does_not_outlive_the_controls_it_was_in(tmp_path, monkeypatch):
    fly = Radio(tmp_path, monkeypatch)
    fly.gap()
    fly.agent._stop_claim()
    assert not fly.agent._radio_gap_at


def test_an_ardupilot_armed_by_the_stick_before_the_radio_went_may_fly(tmp_path, monkeypatch):
    """ARM down, armed by the yaw stick, its data lost right after: its last word is «disarmed», yet it may fly."""
    fly = Radio(tmp_path, monkeypatch, "ArduPilot, reversed on channel 12")
    fly.telemetry.telemetry |= {"rudderArm": {"channel": 3, "reversed": False}}
    fly.actions.channels[3] = 2000
    assert fly.frame() is False
    fly.answers = False
    fly.now += 2.0  # the gesture
    assert fly.frame() is False
    fly.actions.channels[3] = 1500
    fly.frame()
    fly.gap(1.5, lambda: fly.switch(True))
    assert fly.frame() is True
    fly.data_gone()
    fly.gap(5)
    assert fly.frame() is True


# --- «Заборона арму» and the controls' end (audit of the controls, M1) -----------------------------------------------
@every_controller
def test_an_old_ban_does_not_take_the_arm_of_a_drone_taken_back_in_the_air(tmp_path, name):
    fly = Flight(tmp_path, name)
    agent, reason = fly.agent, ["відео втрачено"]
    hold = agent.arm_hold = arm_block.ArmHold(lambda: reason[0])
    fly.switch(True)
    assert fly.frame() is False and hold.holding, "held on the ground"
    agent._stop_claim()  # handed over
    assert not hold.holding
    fly.says(True)
    agent._ask_status()
    fly.says(None)  # its arm state is not known at the first frame
    hold.holding = True  # a control tick that ended after the switch-off
    agent._control_on(live=True)
    assert fly.frame() is True, "ARM as it is: low here stops the motors in the air"


@every_controller
def test_a_ban_on_the_known_ground_goes_on_when_the_controls_are_back(tmp_path, name):
    fly = Flight(tmp_path, name)
    agent, reason = fly.agent, ["відео втрачено"]
    hold = agent.arm_hold = arm_block.ArmHold(lambda: reason[0])
    fly.switch(True)
    assert fly.frame() is False and hold.holding
    for armed in (False, None):
        fly.says(armed)
        agent._stop_claim()
        agent._control_on(live=True)
        fly.long()
        assert fly.frame() is not True, "no ARM to a drone on the ground"
        reason[0] = ""
        assert fly.frame() is not True, "nor when the ban is over: the switch goes down first"
        reason[0] = "відео втрачено"


# --- a handover, then the restart -----------------------------------------------------------------------------------
def _taken_over(tmp_path, armed, up):
    """This station read the camera as a second one and took the drone over from its pilot."""
    fly = Flight(tmp_path)
    agent = fly.agent
    fly.says(armed)
    agent._stop_claim()
    agent._reader = True
    fly.telemetry.telemetry["rcChannels"] = [1500, 1500, 1000, 1500, fly.up if up else fly.down]
    fly.switch(up)
    for _ in range(3):
        agent._ask_status()
    assert agent._claim_now(ca.ACCEPT_KIND), agent.message
    agent._claim, agent._reader = None, False
    fly.hears()
    return fly


@every_way
def test_the_new_pilots_station_holds_a_drone_it_knew_disarmed(tmp_path, way):
    fly = _taken_over(tmp_path, armed=False, up=False)
    assert fly.frame() is False
    fly.camera_goes()
    fly.switch(True)
    fly.camera_comes(way)
    fly.long()
    assert fly.frame() is None and fly.agent.controlOff.get("key") == "arm"
    fly.switch(False)
    assert fly.frame() is False


@every_way
def test_the_new_pilots_station_gives_a_flying_drone_its_controls_at_once(tmp_path, way):
    fly = _taken_over(tmp_path, armed=True, up=True)
    assert fly.frame() is True
    fly.camera_goes()
    fly.camera_comes(way)
    assert fly.frame() is True and fly.agent.controlOff == {}


def test_a_hold_does_not_outlive_the_controls_it_was_for(tmp_path):
    """Held, then another station flew the drone; taken back in the air with its data gone: nothing old may hold it."""
    fly = Flight(tmp_path)
    fly.camera_goes()
    fly.switch(True)
    fly.camera_comes("own new agent")
    assert fly.frame() is None
    fly.agent._stop_claim()
    fly.says(True)
    fly.agent._ask_status()
    fly.says(None)
    fly.agent._control_on(live=True)
    assert fly.frame() is True


def test_a_station_opened_again_in_flight_goes_on_at_once(tmp_path):
    """It does not know what was before: the drone may fly (its agent was left steering)."""
    fly = Flight(tmp_path, armed=True)
    agent = fly.agent
    agent._arm_word = ("", None, 0.0)
    agent._hold_frames, agent._resume = True, "cam"
    fly.says(None)
    agent._control_on(live=True)
    assert fly.frame() is None, "the failsafe goes on until the flight screen is shown"
    agent._release_frames()
    assert fly.frame() is True


def test_a_station_opened_again_with_the_drone_on_the_ground_looks_at_the_switch(tmp_path):
    fly = Flight(tmp_path)
    agent = fly.agent
    agent._hold_frames, agent._resume = True, "cam"
    fly.switch(True)
    fly.says(False)
    agent._release_frames()
    fly.long()
    assert fly.frame() is None and agent.controlOff.get("key") == "arm"


# --- what the pilot is told -------------------------------------------------------------------------------------------
def test_the_message_line_says_it_during_an_ordered_restart_and_the_restart_is_not_forgotten(tmp_path):
    from control_notice import ControlNotice

    fly = Flight(tmp_path)
    now, restarting, events = [100.0], [False], []
    notice = ControlNotice(
        fly.agent,
        lambda: "",
        record=lambda level, text: events.append((level, text)),
        clock=lambda: now[0],
        timer=False,
        restarting=lambda: restarting[0],
    )

    def tick():
        now[0] += 0.5
        fly.frame()
        notice.tick()
        return notice.message.get("text", "")

    fly.agent._status = {"switchable": True, "state": "active"}
    assert "ввімкнено" in tick()
    restarting[0] = True
    fly.camera_goes()
    assert "перезапускається" in tick()
    fly.switch(True)
    assert "вимкніть ARM тумблером" in tick() and notice.message["level"] == "bad"
    fly.switch(False)
    assert "перезапускається" in tick(), "lowered while it is still away: the restart goes on"
    fly.switch(True)
    tick()
    fly.camera_comes("signed request")
    restarting[0] = False
    assert "вимкніть ARM тумблером" in tick()
    fly.switch(False)
    assert "Керування з пульта" in tick() and notice.message["level"] == "info"
    assert [e for e in events if "ARM" in e[1]] and not [e for e in events if "втрачено" in e[1]]


def test_a_part_of_the_switches_after_a_restart_does_not_end_the_hold(tmp_path):
    """ArduPilot names its switches one by one again: the mode switch first says nothing about ARM."""
    fly = Flight(tmp_path, "ArduPilot, reversed on channel 12")
    fly.camera_goes()
    fly.switch(True)
    fly.camera_comes("own new agent")
    modes = [{"channel": 5, "name": "режими польоту", "kind": "mode", "block": True}]
    fly.telemetry.telemetry = {"armed": False, "fcSwitches": modes, "fcSwitchesKnown": False}
    fly.agent._ask_status()
    fly.long()
    assert fly.frame() is None and fly.agent.controlOff.get("key") == "arm"


@every_way
def test_the_radio_silent_at_the_very_moment_the_controls_return(tmp_path, way):
    fly = Flight(tmp_path)
    fly.camera_goes()
    fly.actions.age = 5.0
    fly.camera_comes(way)
    fly.actions.age = 0.02
    fly.switch(True)
    assert fly.frame() is None
    fly.switch(False)
    assert fly.frame() is False


@every_way
def test_no_frame_slips_out_between_the_new_key_and_the_look_at_the_switch(tmp_path, way):
    """The control thread runs on while the screen's thread puts the new key in: its frames would be taken at once."""
    fly = Flight(tmp_path)
    agent = fly.agent
    fly.switch(True)
    fly.frame()
    agent._arm_out_at -= 60  # refused by the controller for a minute: its frames went on until the restart
    fly.frame()
    fly.camera_goes()
    slipped, store, control_on = [], agent._store_session, agent._control_on

    def meanwhile(plain):
        def call(*args, **kw):
            if not agent._boot_agent:
                slipped.append(fly.frame())
            return plain(*args, **kw)

        return call

    agent._store_session, agent._control_on = meanwhile(store), meanwhile(control_on)
    fly.camera_comes(way)
    assert slipped and set(slipped) == {None}


# --- found by the review of #885 -----------------------------------------------------------------------------------


def _leaves_and_opens_again(fly, meanwhile=lambda: None):
    """The picture died: the pilot presses «Вийти» and, a moment later, «▶» of the same camera."""
    devices = fly.agent._devices
    devices.activeId = ""
    fly.agent._home = "cam"
    fly.agent._active_changed()
    fly.agent._ask_status()
    meanwhile()
    devices.activeId = "cam"
    fly.agent._active_changed()


def test_leaving_the_flight_screen_in_the_restart_does_not_hold_a_drone_known_armed(tmp_path):
    fly = Flight(tmp_path, armed=True)
    fly.camera_goes()
    _leaves_and_opens_again(fly)
    fly.camera_comes("signed request")
    assert fly.frame() is True, "armed before: at once, with ARM"


def test_leaving_the_flight_screen_in_the_restart_does_not_let_arm_through_on_the_ground(tmp_path):
    fly = Flight(tmp_path)
    fly.camera_goes()
    # Back at home the controls are off (owner 2026-12-24); the switch raised before «▶»; the controller says nothing yet.
    _leaves_and_opens_again(fly, lambda: (fly.hears(), fly.switch(True)))
    for armed in (None, False):  # its data come: disarmed, as before the restart
        fly.says(armed)
        for _ in range(3):
            fly.agent._ask_status()
            assert fly.frame() is None and not fly.agent.enabled
            fly.long()
            fly.hears()
    assert fly.agent.controlOff.get("key") == "arm"
    fly.switch(False)
    fly.agent._auto_next = 0.0
    fly.agent._ask_status()
    assert fly.frame() is False


def test_a_hold_begun_by_the_control_thread_is_not_lost_to_the_screens_look(tmp_path):
    """The screen's thread has read the switch down; it goes up and the control thread holds; then the first one ends."""
    fly = Flight(tmp_path)
    fly.camera_goes()
    real, raised = fly.agent._switch_map, []

    def between():
        out = real()
        if not raised:
            raised.append(1)
            fly.actions.channels = list(fly.actions.channels)  # the radio's next frame, not the one read above
            fly.switch(True)
            assert fly.frame() is None
        return out

    fly.agent._switch_map = between
    fly.agent._arm_guard()
    fly.long()
    assert raised and fly.frame() is None, "still held"


def test_the_pilot_is_told_of_the_hold_although_the_controller_names_a_receiver(tmp_path):
    """A controller fed by the station itself shows an RSSI / LQ too: a hold must never be silent."""
    fly = Flight(tmp_path)
    fly.camera_goes()
    fly.switch(True)
    fly.camera_comes("signed request")
    fly.telemetry.telemetry = {"armed": False, "fcSwitches": fly.switches, "rssi": 80, "linkQuality": 100}
    assert fly.frame() is None
    assert fly.agent.controlOff.get("key") == "arm" and fly.agent.control_health()[0] == "off"


# --- the camera goes away again before the controls are fully back ---------------------------------------------------
# A real case (2.1.47: the camera hung a few seconds after its video came back): each point where it may break off.
BROKEN_OFF = ("its agent answered", "asked to take them", "taken, no frame yet", "a frame gone", "own start on its way")
CASES = {"disarmed": False, "armed": True, "not known": None}


def _boot_agent_heard(fly):
    """The camera is back and its own agent answers the station's question."""
    agent, sock = fly.agent, fly.sock
    sock.sent.clear()
    agent._ask_status()
    asked = [d for d, _ in sock.sent if d[3] == 2 and _signed_by(d, fly.boot)][-1]
    seq = int.from_bytes(asked[4:8], "little")
    sock.answers.append(status_bytes(seq, control=0, key=fly.boot, fc=(1, 0, 0, 0, 0), metrics=TAKE))
    agent._read_answers()
    assert agent._boot_agent


def _comes_only_so_far(fly, point):
    agent, works = fly.agent, []
    if point == "own start on its way":  # the camera's agent is an old one: the station's login is under way
        run, agent._run = agent._run, lambda work, _refused: works.append(work)
        agent._status_at = agent._started_at = time.monotonic() - ca.SILENT_S - 1
        agent._next_try = 0.0
        agent._ensure()
        assert agent._busy and works
        agent._run = run
        return works[0]
    _boot_agent_heard(fly)
    if point == "its agent answered":
        return None
    agent._controls_back()
    seq, asked = _asked(fly.sock, fly.boot)
    if point == "asked to take them":
        return None
    key = ca.take_key(fly.boot, NONCE, bytes.fromhex(asked["salt"]))
    fly.sock.answers.append(status_bytes(seq, control=0, key=key, fec=(0, 16, 0, 0, 0, 0), fc=(1, 0, 0, 0, 0)))
    agent._read_answers()
    fly.hears()
    if point == "a frame gone":
        fly.frame()
    return None


@pytest.mark.parametrize("raised", ("in the first restart", "in the second one"))
@pytest.mark.parametrize("point", BROKEN_OFF)
@pytest.mark.parametrize("case", CASES)
@pytest.mark.parametrize("name", ("Betaflight, channels over CRSF", "ArduPilot, reversed on channel 12"))
def test_the_camera_goes_away_again_before_the_controls_are_back(tmp_path, name, case, point, raised):
    fly = Flight(tmp_path, name, armed=CASES[case])
    agent = fly.agent
    fly.camera_goes()
    if case == "disarmed" and raised == "in the first restart":
        fly.switch(True)
    fly.frame()
    login = _comes_only_so_far(fly, point)
    fly.frame()
    fly.camera_goes()
    fly.switch(True)
    fly.frame()
    if login is not None:  # the camera went under the login: it fails
        shell_for = agent._shell_for

        def gone(_host):
            raise OSError("no route")

        agent._shell_for = gone
        login()
        agent._shell_for = shell_for
    if agent._take:  # the request that nobody answers any more; the station's own start waits for the camera
        run, works = agent._run, []
        agent._take["until"] = 0.0
        agent._run = lambda work, _refused: works.append(work)
        agent._take_tick()
        agent._run = run
    # Back again: another start of the camera's agent, so another number.
    other = NONCE[::-1]
    fly.sock.sent.clear()
    agent._ask_status()
    asked = [d for d, _ in fly.sock.sent if d[3] == 2 and _signed_by(d, fly.boot)][-1]
    seq = int.from_bytes(asked[4:8], "little")
    line = TAKE.replace(NONCE.encode(), other.encode())
    fly.sock.answers.append(status_bytes(seq, control=0, key=fly.boot, fc=(1, 0, 0, 0, 0), metrics=line))
    agent._read_answers()
    agent._controls_back()
    seq, asked = _asked(fly.sock, fly.boot)
    key = ca.take_key(fly.boot, other, bytes.fromhex(asked["salt"]))
    fly.sock.answers.append(status_bytes(seq, control=0, key=key, fec=(0, 16, 0, 0, 0, 0), fc=(1, 0, 0, 0, 0)))
    agent._read_answers()
    fly.hears()
    assert agent.enabled and agent._key == key and not agent._boot_agent and not agent._busy
    if case != "disarmed":
        assert fly.frame() is True and agent.controlOff == {}, "it may be flying: at once, with ARM"
        return
    for _ in range(3):
        assert fly.frame() is None, "the ARM switch must not reach the flight controller"
        fly.long()
    assert agent.controlOff.get("key") == "arm"
    fly.switch(False)
    assert fly.frame() is False and agent.controlOff == {}


@every_controller
def test_back_without_the_controllers_data_then_away_again(tmp_path, name):
    """The controls are back, the controller's data not yet, for longer than its last word is kept; the camera takes the
    frames with the switch down all that time, so the drone cannot have been armed by them. Then the camera hangs."""
    fly = Flight(tmp_path, name)
    fly.telemetry.telemetry |= {"armingRudder": 0, "rudderArm": None}  # ArduPilot's rudder arming is off
    fly.frame()
    fly.camera_goes()
    fly.camera_comes("signed request")
    for _ in range(3 * ca.ARM_WORD_ASKS):
        fly.hears()
        assert fly.frame() is False
        fly.agent._ask_status()
    fly.camera_goes()
    fly.switch(True)
    assert fly.frame() is None, "raised while the camera is away"
    fly.agent._take_asked = ""
    fly.camera_comes("own new agent")
    fly.long()
    assert fly.frame() is None and fly.agent.controlOff.get("key") == "arm"
    fly.switch(False)
    assert fly.frame() is False


def test_the_word_is_old_when_no_frame_with_the_switch_down_goes(tmp_path):
    """Nothing keeps the drone disarmed then (no radio, the home screen): somebody else may have armed it."""
    fly = Flight(tmp_path)
    fly.says(None)
    fly.actions.age = 5.0  # the radio is gone
    fly.agent._arm_low_at = time.monotonic() - 5  # … for a while
    for _ in range(3 * ca.ARM_WORD_ASKS):
        fly.hears()
        fly.frame()
        fly.agent._ask_status()
    fly.actions.age = 0.02
    fly.camera_goes()
    fly.switch(True)
    fly.camera_comes("own new agent")
    assert fly.frame() is True and fly.agent.controlOff == {}


@pytest.mark.parametrize("rudder", ({"armingRudder": 2, "rudderArm": {"channel": 3, "reversed": False}}, {}))
def test_a_drone_that_the_yaw_stick_may_have_armed_is_not_known_to_be_on_the_ground(tmp_path, rudder):
    """ArduPilot arms by the yaw stick too, with the ARM switch down all the time ({}: its setting not read yet)."""
    fly = Flight(tmp_path, "ArduPilot, reversed on channel 12")
    fly.telemetry.telemetry |= rudder
    fly.frame()
    fly.says(None)
    fly.actions.channels[3] = 2000 if rudder else 1500
    fly.hears()
    fly.frame()
    fly.actions.channels[3] = 1500
    for _ in range(3 * ca.ARM_WORD_ASKS):
        fly.hears()
        assert fly.frame() is False
        fly.agent._ask_status()
    fly.camera_goes()
    fly.switch(True)
    fly.camera_comes("own new agent")
    assert fly.frame() is True and fly.agent.controlOff == {}, "it may be flying"


@every_controller
@pytest.mark.parametrize("when", ("at once", "after a while", "lowered and raised again"))
def test_raised_while_the_agent_runs_without_the_controllers_port(tmp_path, name, when):
    """The port had to wait (a young camera): the agent answers, but no channel reaches the controller. The agent with the
    port comes later, and its first frame must not carry an ARM raised meanwhile."""
    fly = Flight(tmp_path, name)
    agent = fly.agent
    fly.camera_goes()
    run, young = fly.shell.run, [True]

    def waits(command):
        if "start-stop-daemon" in command and young[0]:
            fly.shell.ran.append(command)
            return 0, "UHFC-WAIT young 46"
        return run(command)

    fly.shell.run = waits
    if when == "lowered and raised again":
        fly.switch(True)
        assert fly.frame() is None
    agent._status_at = agent._started_at = time.monotonic() - ca.SILENT_S - 1
    agent._ensure()
    assert agent.enabled and agent._fc_conf is None
    if when == "at once":  # before its first answer
        fly.switch(True)
        assert fly.frame() is None

    def answers(uptime):
        agent._status = {"uptimeS": uptime, "cpuBusy": 5, "fc": {"configured": False}}
        agent._status_at = time.monotonic()

    answers(50)
    if when == "after a while":
        for _ in range(ca.ARM_WORD_ASKS + 2):
            answers(50)
            agent._ask_status()
    if when == "lowered and raised again":
        assert fly.frame() is None
        fly.switch(False)
        fly.frame()
    fly.switch(True)
    assert fly.frame() is None
    young[0] = False
    agent._fc_wait_until = 0.0
    agent._started_at -= ca.PORT_RETRY_S
    answers(400)
    agent._ensure()
    assert ca.rc_of(agent._fc_conf), "started again with the port"
    fly.hears()
    fly.long()
    assert fly.frame() is None and agent.controlOff.get("key") == "arm"
    fly.switch(False)
    assert fly.frame() is False and agent.controlOff == {}
