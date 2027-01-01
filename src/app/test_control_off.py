"""The ARM switch is up when the flight screen opens (bench 2.1.45, bug 2): the controls rightly stay off, and the pilot is
told so at once: what is wrong and what to do. Nothing here weakens the protection: no frame goes until the switch is
down. Any drone: the controller's ARM switch may be on any channel (or unknown), the radio may be a joystick or absent."""

import time
from pathlib import Path

from arm_block import ArmHold
import camera_agent as ca
from control_notice import ControlNotice
from test_camera_agent import make

UP = 1900
# Betaflight with ARM on AUX1 (channel 5), and ArduPilot-like / INAV setups with it elsewhere and reversed
AUX1 = [{"channel": 4, "name": "ARM", "kind": "arm", "block": True, "armUs": [(1700, 2100)]}]
AUX8_LOW = [{"channel": 11, "name": "ARM", "kind": "arm", "block": True, "armUs": [(900, 1300)]}]


def flight(tmp_path, armed=False, switches=AUX1, channels=(1500, 1500, 1000, 1500, UP), **kw):
    agent, shell, sock, telemetry, actions = make(tmp_path, armed=armed, auto=True, **kw)
    actions.channels = list(channels)
    telemetry.telemetry = {"armed": armed, "fcFailsafe": "ok"} | ({} if switches is None else {"fcSwitches": switches})
    agent._ensure()
    agent._status = {"switchable": True, "state": "idle"}
    agent._status_at = time.monotonic()
    return agent, sock, telemetry, actions


def frames(sock):
    return [d for d, _ in sock.sent if d[3] == 1]


def test_the_arm_switch_up_is_told_at_once_and_goes_by_itself_when_it_is_lowered(tmp_path):
    agent, sock, telemetry, actions = flight(tmp_path)
    agent._ask_status()
    assert not agent.enabled, "the protection stays"
    off = agent.controlOff
    assert off["level"] == "bad" and off["key"] == "arm"
    assert "вимкніть ARM тумблером" in off["text"] and off["todo"]
    actions.channels[4] = 1000
    assert agent.controlOff == {}
    agent._ask_status()
    assert agent.enabled and agent.controlOff == {}
    actions.channels[4] = UP
    telemetry.telemetry = {"armed": True, "fcSwitches": AUX1}
    assert agent.enabled and agent.controlOff == {}, "a normal arming in the flight screen is no problem"


def test_no_text_about_arm_names_a_direction():
    """EdgeTX: a switch up is −100 %, down +100 %, and ARM may sit at either end or be a button. «Опустіть ARM» would tell
    some pilots to arm. Everything the pilot reads goes from these modules: the message line, the journal, «Готово»."""
    import ast
    import re

    direction = re.compile(r"опуст|опущ|підніміть|піднят|вгор|угор|вниз|унизу|внизу|догори|донизу", re.IGNORECASE)
    arm = re.compile(r"ARM|арм", re.IGNORECASE)
    here, bad, seen = Path(__file__).resolve().parent, [], 0
    for path in sorted(here.glob("*.py")):
        if path.name.startswith("test_") or path.name == "changelog.py":
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and re.search("[а-яіїє]", node.value):
                seen += 1
                if arm.search(node.value) and direction.search(node.value):
                    bad.append((path.name, node.lineno, node.value))
    for path in sorted(here.glob("*.qml")):
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            for said in re.findall(r'"([^"]*)"', line.split(" //")[0]):
                if arm.search(said) and direction.search(said):
                    bad.append((path.name, number, said))
    assert seen > 500 and bad == []


def test_an_arm_switch_on_another_channel_and_reversed_is_told_the_same(tmp_path):
    channels = [1500, 1500, 1000, 1500, 1000, 1500, 1500, 1500, 1500, 1500, 1500, 1000]
    agent, *_ = flight(tmp_path, switches=AUX8_LOW, channels=channels, protocol="MAVLink")
    agent._ask_status()
    assert not agent.enabled and agent.controlOff["key"] == "arm"


def test_nothing_is_told_when_the_radio_here_is_not_the_one_that_steers(tmp_path):
    """No radio, a radio as a joystick, the drone's own receiver in charge, the home screen: no alarm."""
    for via in ("", "joystick"):
        agent, *_ = flight(tmp_path, via=via)
        assert agent.controlOff == {}, via
    agent, _, telemetry, _ = flight(tmp_path)
    telemetry.telemetry["rssi"] = 87
    assert agent.controlOff == {}
    telemetry.telemetry.pop("rssi")
    assert agent.controlOff
    agent._devices.activeId = ""
    assert agent.controlOff == {}


def test_a_controller_that_does_not_take_the_channels_is_told_as_well(tmp_path):
    agent, _, _, actions = flight(tmp_path)
    actions.channels[4] = 1000
    agent._ask_status()
    assert agent.enabled
    agent._judge.verdict = False
    assert agent.controlOff["level"] == "bad" and agent.controlOff["text"] == "Дрон не слухає пульт"


def test_the_controls_wait_a_moment_for_the_controllers_switches(tmp_path):
    """The controller says «disarmed» before it says which switch arms it: the controls do not slip on with ARM up."""
    agent, _, telemetry, _ = flight(tmp_path, switches=None)
    agent._map_wait_s = ca.ARM_MAP_WAIT_S
    agent._ask_status()
    assert not agent.enabled and "тумблери" in agent.blockReason
    telemetry.telemetry["fcSwitches"] = AUX1
    agent._ask_status()
    assert not agent.enabled and agent.controlOff["key"] == "arm"
    telemetry.telemetry.pop("fcSwitches")  # a later reading without them: the known ones stand
    agent._ask_status()
    assert not agent.enabled and agent.controlOff["key"] == "arm"


def test_a_controller_that_never_names_its_switches_gets_the_controls_after_the_wait(tmp_path):
    agent, *_ = flight(tmp_path, switches=None)
    agent._map_wait_s = ca.ARM_MAP_WAIT_S
    agent._ask_status()
    assert not agent.enabled
    # The wait is over: its start moved back, no sleep (60 ms read as 46.9 on the 15.6-ms clock of Python 3.11 on Windows).
    camera, since = agent._ground_at
    agent._ground_at = (camera, since - ca.ARM_MAP_WAIT_S - 1)
    agent._ask_status()
    assert agent.enabled, "as before: not known = not held for ever"


def test_a_part_of_the_switches_is_not_the_whole_list(tmp_path):
    """ArduPilot tells its switches one by one (bench 2.1.46, bug 1): the mode channel first is no «there is no ARM switch»."""
    modes = [{"channel": 5, "name": "режими польоту", "kind": "mode", "block": True}]
    agent, _, telemetry, actions = flight(tmp_path, switches=modes, protocol="MAVLink")
    agent._map_wait_s = ca.ARM_MAP_WAIT_S
    telemetry.telemetry["fcSwitchesKnown"] = False
    agent._ask_status()
    assert not agent.enabled and "тумблери" in agent.blockReason
    assert (
        agent.controlOff["level"] == "unknown"
    ), "«Обладнання» is still checking: no «усе працює» over controls that are off"
    telemetry.telemetry["fcSwitches"] = modes + AUX1  # its ARM switch comes: up, so it is said at once
    agent._ask_status()
    assert not agent.enabled and agent.controlOff["key"] == "arm"
    actions.channels[4] = 1000
    agent._ask_status()
    assert not agent.enabled, "the list still goes on: another ARM switch may come"
    telemetry.telemetry["fcSwitchesKnown"] = True
    agent._ask_status()
    assert agent.enabled and agent.controlOff == {}


def test_a_rover_whose_mode_channel_is_never_told_still_has_its_arm_switch(tmp_path):
    """Third review of PR 1085: an older agent does not ask for MODE_CH, so the list never becomes whole. Every ARM switch is
    in it all the same: the controls do not wait, and the first names after a restart do not replace it."""
    modes = [{"channel": 5, "name": "режими польоту", "kind": "mode", "block": True}]
    agent, _, telemetry, actions = flight(tmp_path, switches=AUX1, protocol="MAVLink")
    agent._map_wait_s = ca.ARM_MAP_WAIT_S
    actions.channels[4] = 1000
    telemetry.telemetry |= {"fcSwitchesKnown": False, "fcArmNamed": True}
    agent._ask_status()
    assert agent.enabled
    telemetry.telemetry |= {"fcSwitches": modes, "fcArmNamed": False}  # named one by one again
    agent._ask_status()
    agent._armed_for_hold()
    assert agent.named_switches() == AUX1 and agent._switches_or_last(modes) == AUX1
    telemetry.telemetry |= {"fcSwitches": AUX8_LOW, "fcArmNamed": True}  # all of them: these are the ones now
    agent._ask_status()
    agent._armed_for_hold()
    assert agent.named_switches() == AUX8_LOW and agent._switches_or_last(AUX8_LOW) == AUX8_LOW


def test_a_controller_that_says_it_has_no_such_list_gets_the_controls_at_once(tmp_path):
    agent, _, telemetry, _ = flight(tmp_path, switches=None)
    agent._map_wait_s = ca.ARM_MAP_WAIT_S
    telemetry.telemetry["fcSwitchesKnown"] = True
    agent._ask_status()
    assert agent.enabled


def test_the_switches_of_the_last_camera_are_not_taken_for_this_ones(tmp_path):
    """Another drone flown after the first one in the same station run: its ARM switch may be on another channel."""
    agent, _, telemetry, _ = flight(tmp_path, switches=AUX8_LOW, channels=[1500] * 4 + [UP] + [1500] * 7)
    agent._map_wait_s = ca.ARM_MAP_WAIT_S
    agent._arm_map = ("", None)
    agent._fc_link.stream_device = "the last one"
    agent._ask_status()
    assert not agent.enabled and "тумблери" in agent.blockReason
    agent._fc_link.stream_device = "cam"
    telemetry.telemetry["fcSwitches"] = AUX1
    agent._ask_status()
    assert not agent.enabled and agent.controlOff["key"] == "arm"


def test_the_first_flight_after_a_station_start_asks_for_the_arm_switch_first(tmp_path):
    """Bench 2.1.46, bug 1, with the real questions: Betaflight answers one every 250 ms; the ARM switch is up all along.
    The controls never come on and the red line is there within a second and a half."""
    import struct

    import msp_runtime as mr
    from test_msp_runtime import response_v1

    now = [50.0]
    msp = mr.MspRuntime(clock=lambda: now[0])
    msp.start_polling()
    agent, _, telemetry, actions = flight(tmp_path, switches=None)
    agent._map_wait_s = ca.ARM_MAP_WAIT_S
    answers = {
        mr.MSP_STATUS: struct.pack("<HHHIB", 125, 0, 0x09, 0, 0),
        mr.MSP_MODE_RANGES: struct.pack("<BBBB", 0, 0, 32, 48),  # ARM on AUX1, 1700…2100
        mr.MSP_FC_VARIANT: b"BTFL",
    }
    told = None
    for tick in range(1, 40):
        now[0] += 0.25
        command = msp.next_question()
        if command in answers:
            msp.feed(response_v1(command, answers[command]))
        telemetry.telemetry = msp.telemetry
        agent._ask_status()
        assert not agent.enabled, f"{tick * 0.25} s"
        if agent.controlOff.get("key") == "arm" and told is None:
            told = tick * 0.25
    assert told is not None and told <= 1.5
    actions.channels[4] = 1000
    agent._ask_status()
    assert agent.enabled


def reentered(tmp_path, armed):
    """«Вийти» with the controller's data gone (the controls went off, the drone may fly), the flight screen opens again."""
    agent, sock, telemetry, actions = flight(tmp_path)
    actions.channels[4] = 1000
    agent._ask_status()
    assert agent.enabled
    telemetry.telemetry = {"armed": None}
    if armed is None:
        for _ in range(ca.ARM_WORD_ASKS + 1):  # the camera answers, its controller has long said nothing: not known
            agent._arm_low_at = 0.0
            agent._status_at = time.monotonic()
            agent._ask_status()
    elif armed:
        agent._note_word(True)
    agent._devices.activeId = ""
    agent._active_changed()
    agent._ask_status()
    assert not agent.enabled
    sock.sent.clear()
    agent._send_frame()
    assert frames(sock) == [], "the home screen sends nothing"
    actions.channels[4] = UP
    telemetry.telemetry = {"armed": armed, "fcFailsafe": "ok"}
    agent._devices.activeId = "cam"
    agent._active_changed()
    agent._ask_status()
    return agent, sock, telemetry, actions


def test_the_flight_screen_opened_again_with_the_arm_switch_up_sends_nothing(tmp_path):
    agent, sock, _, actions = reentered(tmp_path, False)
    agent._arm_look = time.monotonic() - 1  # however long
    agent._send_frame()
    assert frames(sock) == [] and agent.controlOff["key"] == "arm" and agent.control_health()[0] == "off"
    actions.channels[4] = 1000
    agent._auto_next = 0.0
    agent._ask_status()
    agent._send_frame()
    assert len(frames(sock)) == 1 and agent.controlOff == {}
    actions.channels[4] = UP
    agent._send_frame()
    assert len(frames(sock)) == 2, "seen down once: the switch works as always"


def test_a_drone_in_the_air_is_never_left_without_the_controls(tmp_path):
    agent, sock, telemetry, _ = reentered(tmp_path, True)
    agent._send_frame()
    assert len(frames(sock)) == 1, "known armed: at once"
    agent, sock, telemetry, _ = reentered(tmp_path, None)
    agent._send_frame()
    assert frames(sock) == [], "a moment to learn it"
    assert agent.controlOff == {}, "«вимкніть ARM» is never said to a drone that may fly"
    agent._arm_look = time.monotonic() - 0.01
    agent._send_frame()
    assert len(frames(sock)) == 1, "not known: as before"


def test_leaving_says_what_happens_to_a_drone_this_radio_steers(tmp_path):
    """Bench 2.1.46: closing with the drone armed said «на сам дрон це не впливає», and the drone went to its failsafe."""
    agent, _, telemetry, actions = flight(tmp_path)
    assert agent.leaveWarning == "", "the controls are off: another radio steers, or nobody"
    actions.channels[4] = 1000
    agent._ask_status()
    telemetry.telemetry = {"armed": True, "fcSwitches": AUX1}
    assert agent.enabled and "спрацює фейлсейв дрона" in agent.leaveWarning
    agent._running_fs = "hold"
    agent.setHoldSeconds(2.5)
    agent._status_at = time.monotonic() - ca.ANSWER_MAX_AGE - 1
    assert "дрон ще 2,5 с триматиме останні команди" in agent.leaveWarning, "the camera does not answer: nobody to tell"
    agent._status_at = time.monotonic()
    agent._status = {"switchable": True}
    assert "одразу" in agent.leaveWarning and "триматиме" not in agent.leaveWarning, "told at once, also with «Тримати»"
    telemetry.telemetry = {"armed": None}
    assert agent.leaveWarning, "not known: it may fly"
    agent._devices.activeId = ""
    assert agent.leaveWarning == "", "at home nothing goes to the drone any more"
    for name in ("Main.qml", "QuitConfirm.qml"):
        text = (Path(__file__).parent / name).read_text(encoding="utf-8")
        assert "cameraAgent.leaveWarning" in text and "на сам дрон це не впливає" not in text.lower(), name


def test_the_message_line_says_it_with_an_event_and_a_black_box_note(tmp_path):
    class Agent:
        health, off = ("off", ""), {}

        def control_health(self):
            return self.health

        def control_off(self):
            return self.off

    agent, now, events, black = Agent(), [100.0], [], []
    notice = ControlNotice(
        agent,
        lambda: "COM19",
        record=lambda level, text: events.append((level, text)),
        black_box=lambda text, level: black.append(text),
        clock=lambda: now[0],
        timer=False,
    )
    agent.off = {"key": "arm", "level": "bad", "text": "Керування вимкнено", "brief": "b", "todo": "Опустіть його"}
    for _ in range(3):
        notice.tick()
        now[0] += 60
    assert notice.message == {"level": "bad", "text": "Керування вимкнено", "detail": "Опустіть його"}
    assert events == [("error", "Керування вимкнено")] and black == ["Керування вимкнено"], "told once"
    off, agent.off = agent.off, {}
    notice.tick()
    assert notice.message == {}, "gone with the switch"
    agent.health = ("ok", "")
    notice.tick()
    assert "ввімкнено" in notice.message["text"]
    # lost in flight, then off with the switch up: the loss was told, now the line keeps the switch for as long as it is
    agent.health = ("lost", "камера не відповідає")
    notice.tick()
    agent.off = off
    notice.tick()
    assert "Немає відповіді від камери" in notice.message["text"], "a real loss is never covered"
    agent.health = ("off", "")
    for _ in range(3):
        notice.tick()
        now[0] += 60
    assert notice.message["text"] == "Керування вимкнено"


def test_an_arm_switch_still_held_after_the_ban_is_over_is_told(tmp_path):
    """Row 28: the picture is back, the ban is gone, the switch still goes out off until the pilot lowers his own."""
    agent, *_ = flight(tmp_path)
    actions = agent._actions
    actions.channels[4] = 1000
    agent._ask_status()
    assert agent.enabled and agent.controlOff == {}
    reason = [""]
    hold = agent.arm_hold = ArmHold(lambda: reason[0])
    hold.holding, reason[0] = True, "відео втрачено"
    assert agent.controlOff == {}, "while the ban stands, its own message tells it"
    reason[0] = ""
    assert agent.controlOff == {}, "no frame since the ban is gone: whether the switch is up is not known (2.1.53, F3)"
    hold.apply([1500, 1500, 1000, 1500, 2000], False, AUX1)
    off = agent.controlOff
    assert (off["key"], off["level"]) == ("held", "warn") and "ARM" in off["text"], off
