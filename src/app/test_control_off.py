"""The ARM switch is up when the flight screen opens (bench 2.1.45, bug 2): the controls rightly stay off, and the pilot is
told so at once: what is wrong and what to do. Nothing here weakens the protection: no frame goes until the switch is
down. Any drone: the controller's ARM switch may be on any channel (or unknown), the radio may be a joystick or absent."""

import time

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
    telemetry.telemetry = {"armed": armed} | ({} if switches is None else {"fcSwitches": switches})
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
    assert "опустіть тумблер ARM" in off["text"] and off["todo"]
    actions.channels[4] = 1000
    assert agent.controlOff == {}
    agent._ask_status()
    assert agent.enabled and agent.controlOff == {}
    actions.channels[4] = UP
    telemetry.telemetry = {"armed": True, "fcSwitches": AUX1}
    assert agent.enabled and agent.controlOff == {}, "a normal arming in the flight screen is no problem"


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
    assert agent.controlOff["level"] == "warn" and "не бере канали" in agent.controlOff["text"]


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


def reentered(tmp_path, armed):
    """The controls stayed «on» at home (the controller's data were gone at «Вийти»), the flight screen opens again."""
    agent, sock, telemetry, actions = flight(tmp_path)
    actions.channels[4] = 1000
    agent._ask_status()
    assert agent.enabled
    telemetry.telemetry = {"armed": None}
    agent._devices.activeId = ""
    agent._active_changed()
    agent._ask_status()
    assert agent.enabled
    sock.sent.clear()
    agent._send_frame()
    assert frames(sock) == [], "the home screen sends nothing"
    actions.channels[4] = UP
    telemetry.telemetry = {"armed": armed}
    agent._devices.activeId = "cam"
    agent._active_changed()
    return agent, sock, telemetry, actions


def test_the_flight_screen_opened_again_with_the_arm_switch_up_sends_nothing(tmp_path):
    agent, sock, _, actions = reentered(tmp_path, False)
    agent._arm_look = time.monotonic() - 1  # however long
    agent._send_frame()
    assert frames(sock) == [] and agent.controlOff["key"] == "arm" and agent.control_health()[0] == "off"
    actions.channels[4] = 1000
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
    assert agent.controlOff == {}, "«опустіть ARM» is never said to a drone that may fly"
    agent._arm_look = time.monotonic() - 0.01
    agent._send_frame()
    assert len(frames(sock)) == 1, "not known: as before"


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
    assert "втрачено" in notice.message["text"], "a real loss is never covered"
    agent.health = ("off", "")
    for _ in range(3):
        notice.tick()
        now[0] += 60
    assert notice.message["text"] == "Керування вимкнено"
