"""«Заборона арму» never takes the ARM of a drone that may have armed since its last «disarmed» (audit 2.1.48, F3): the
station's own frames, the real telemetry readers, a clock moved by hand."""

import struct

import pytest

import arm_block
import camera_agent as ca
import msp_runtime
from msp_runtime import MspRuntime
from telemetry_provider import MspProvider
from test_camera_agent import make

ARM5 = [{"channel": 4, "name": "ARM", "kind": "arm", "block": True, "armUs": [[1700, 2100]]}]
UP, DOWN = [1500, 1500, 1000, 1500, 1900], [1500, 1500, 1000, 1500, 1000]


class Flight:
    """20 ms steps: the frames that went out; «disarmed» / «armed» answers as asked."""

    def __init__(self, tmp_path, monkeypatch, **telemetry):
        self.now = 1000.0
        monkeypatch.setattr(ca.time, "monotonic", lambda: self.now)
        self.agent, _shell, self.sock, self.telemetry, self.actions = make(tmp_path)
        self.agent._ensure()
        self.agent._status = {"switchable": True}
        self.agent.setEnabled(True)
        self.reason = ""
        self.agent.arm_hold = arm_block.ArmHold(lambda: self.reason)
        self.telemetry.telemetry = {"fcSwitches": ARM5, "fcSwitchesKnown": True, "armingRudder": 0, **telemetry}
        self.actions.channels = DOWN
        self.says(False)

    def says(self, armed):
        self.telemetry.telemetry = {**self.telemetry.telemetry, "armed": armed, "armedAt": self.now}

    def go(self, seconds, answers=None):
        """The ARM channel's values that went out."""
        out, end, asked = set(), self.now + seconds, self.now
        while self.now < end:
            self.now += 0.02
            self.agent._status_at = self.now
            if answers is not None and self.now - asked >= 0.5:
                asked = self.now
                self.says(answers)
            before = len(self.sock.sent)
            self.agent._send_frame()
            frames = [d for d, _ in self.sock.sent[before:] if d[3] == 1]
            out |= {struct.unpack_from("<H", d, 9 + 8)[0] for d in frames}
        return out


def test_the_link_down_drops_right_after_arming(tmp_path, monkeypatch):
    f = Flight(tmp_path, monkeypatch)
    f.go(3, answers=False)
    f.actions.channels = UP  # the drone arms and lifts; not one answer comes back any more
    assert f.go(1.5) == {1900}
    f.reason = "відео втрачено"
    assert f.go(1.5) == {1900}, "«disarmed» is still shown, but it is older than the ARM"
    f.telemetry.telemetry = {**f.telemetry.telemetry, "armed": None}
    assert f.go(3) == {1900}


def test_a_ban_known_before_the_switch_goes_up_holds_it(tmp_path, monkeypatch):
    f = Flight(tmp_path, monkeypatch)
    f.go(1, answers=False)
    f.reason = "відео втрачено"
    f.go(0.1)
    f.actions.channels = UP
    assert f.go(6) == {1000}


def test_a_controller_that_refuses_to_arm_is_held_once_that_is_sure(tmp_path, monkeypatch):
    f = Flight(tmp_path, monkeypatch)
    f.go(1, answers=False)
    f.actions.channels = UP
    f.go(5, answers=False)  # up for 5 s and still «disarmed»
    f.reason = "відео втрачено"
    assert f.go(1, answers=False) == {1000}


def test_a_landed_drone_is_held_again(tmp_path, monkeypatch):
    f = Flight(tmp_path, monkeypatch)
    f.actions.channels = UP
    f.go(5, answers=True)
    f.actions.channels = DOWN
    f.go(4, answers=False)
    f.reason = "відео втрачено"
    f.go(0.1, answers=False)
    f.actions.channels = UP
    assert f.go(3, answers=False) == {1000}


def test_a_rudder_that_may_have_armed_starts_no_hold(tmp_path, monkeypatch):
    """ArduPilot: armed by the yaw stick with the switch down; then the switch goes up in the air (a second arm)."""
    f = Flight(tmp_path, monkeypatch, armingRudder=2, rudderArm={"channel": 3, "reversed": False})
    f.go(3, answers=False)
    f.actions.channels = [1500, 1500, 1000, 2000, 1000]
    f.go(2.2)
    f.reason = "відео втрачено"
    f.actions.channels = [1500, 1500, 1400, 2000, 1000]
    f.go(0.02)
    frame = [d for d, _ in f.sock.sent if d[3] == 1][-1]
    assert struct.unpack_from("<H", frame, 9 + 6)[0] == 2000, "the pilot's yaw in the air is his own"


def test_without_the_time_of_the_answer_the_oldest_possible_one_counts(tmp_path, monkeypatch):
    f = Flight(tmp_path, monkeypatch)
    del f.telemetry.telemetry["armedAt"]
    f.go(5)
    f.actions.channels = UP
    f.go(1.5)
    f.reason = "відео втрачено"
    assert f.go(1) == {1900}


def test_msp_says_when_the_controller_answered():
    now = [50.0]
    msp = MspRuntime(clock=lambda: now[0])
    msp._last_frame = now[0]
    msp._decode(msp_runtime.MSP_STATUS, struct.pack("<HHHI", 0, 0, 0, 0))
    now[0] = 52.0
    msp._last_frame = now[0]
    assert MspProvider(msp).telemetry["armed"] is False and MspProvider(msp).telemetry["armedAt"] == 50.0


@pytest.mark.parametrize("wait", [0.0, 0.01])
def test_mavlink_says_when_the_controller_answered(wait):
    import time

    import mavlink_runtime

    from pymavlink.dialects.v20 import ardupilotmega as mav

    worker = next(c for c in vars(mavlink_runtime).values() if isinstance(c, type) and hasattr(c, "_snapshot"))(
        "udp:127.0.0.1:0", 115200
    )
    before = time.monotonic()
    beat = mav.MAVLink_heartbeat_message(mav.MAV_TYPE_QUADROTOR, mav.MAV_AUTOPILOT_ARDUPILOTMEGA, 0, 0, 4, 3)
    beat._header = mav.MAVLink_header(0, 0, 0, 1, 1)
    worker._handle(beat)
    after = time.monotonic()
    time.sleep(wait)
    shot = worker._snapshot()
    assert shot["armed"] is False and before <= shot["armedAt"] <= after


PREARM_ONLY = [{**ARM5[0], "name": "PREARM"}]


def test_a_controller_that_names_only_prearm_is_held_by_it(tmp_path, monkeypatch):
    """Betaflight, ARM linked to another mode: without PREARM it does not arm, so the ban keeps that switch off."""
    f = Flight(tmp_path, monkeypatch, fcSwitches=PREARM_ONLY)
    f.go(3, answers=False)
    f.reason = "відео втрачено"
    assert f.go(0.2) == {1000}
    f.actions.channels = UP
    assert f.go(6) == {1000}
    f.reason = ""
    assert f.go(3) == {1000}, "the ban is over, the switch still up: nothing arms by itself"
    assert f.agent.arm_hold.stuck and f.agent.arm_hold.only_prearm
    f.actions.channels = DOWN
    f.go(0.1)
    f.actions.channels = UP
    assert f.go(0.5) == {1900}


def test_a_drone_that_may_have_armed_under_prearm_is_not_touched(tmp_path, monkeypatch):
    """The switch may carry a mode of the flying drone too: PREARM up for however long = ARM may have come just now."""
    f = Flight(tmp_path, monkeypatch, fcSwitches=PREARM_ONLY)
    f.go(3, answers=False)
    f.actions.channels = UP
    f.go(10, answers=False)
    f.go(0.4)  # armed only now, no answer says so yet
    f.reason = "відео втрачено"
    assert f.go(5) == {1900}
    f.actions.channels = DOWN  # let go in the air, and the last word is still the old «disarmed»
    f.go(3)
    assert not f.agent.arm_hold.holding
    f.go(3, answers=True)
    f.actions.channels = UP
    assert f.go(1, answers=True) == {1900}


@pytest.mark.parametrize("armed", (True, None))
@pytest.mark.parametrize("switches", (PREARM_ONLY, ARM5 + [{**PREARM_ONLY[0], "channel": 5}]))
def test_a_drone_armed_or_not_known_is_never_held(tmp_path, monkeypatch, armed, switches):
    f = Flight(tmp_path, monkeypatch, fcSwitches=switches)
    f.telemetry.telemetry = {**f.telemetry.telemetry, "armed": armed}
    f.actions.channels = UP
    f.go(3, answers=armed)
    f.reason = "відео втрачено"
    assert f.go(5, answers=armed) == {1900} and not f.agent.arm_hold.holding


def test_the_words_stay_true_when_the_controllers_data_go_with_the_link(tmp_path, monkeypatch):
    """Review of #1061: the ban and stale data come together, and «станція тримає ARM» came back over a switch not held."""
    f = Flight(tmp_path, monkeypatch, fcSwitches=PREARM_ONLY, connected=True)
    block = arm_block.ArmBlock(
        video_lost=lambda: bool(f.reason), telemetry=lambda: f.telemetry.telemetry, switches=f.agent.named_switches
    )
    block.setActive(True)
    f.actions.channels = UP
    f.go(3, answers=False)
    block.update()
    assert "PREARM" in block.holdNote
    f.reason = "відео втрачено"
    for gone in ({"connected": True, "health": "stale", "armed": None}, {}):
        f.telemetry.telemetry = gone
        block.update()
        assert block.reason and "Не вмикайте ARM" in block.holdNote and "PREARM" in block.holdNote
        assert f.go(1) == {1900}, "nothing is held indeed"
    block.setActive(False)
    assert block.holdNote == ""


def test_a_hold_by_prearm_goes_on_in_the_unknown_and_ends_with_armed(tmp_path, monkeypatch):
    f = Flight(tmp_path, monkeypatch, fcSwitches=PREARM_ONLY)
    f.go(3, answers=False)
    f.reason = "відео втрачено"
    f.go(0.2)
    f.actions.channels = UP
    f.telemetry.telemetry = {**f.telemetry.telemetry, "armed": None}
    assert f.go(3) == {1000}, "never known armed: the raised switch is not let out"
    f.says(True)  # armed by something else
    assert f.go(3, answers=True) == {1900} and not f.agent.arm_hold.holding
    assert f.go(5, answers=False) == {1900}, "PREARM up: no new hold until it was down"
