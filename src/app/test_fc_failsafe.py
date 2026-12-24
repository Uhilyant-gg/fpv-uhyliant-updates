"""Would the flight controller notice that the control frames stopped? Its own failsafe is the only one there is (no IP
failsafe on the camera). What each firmware does is in fc_failsafe.py, with the source it was read in. A warning before ARM
only (owner 2026-12-24): the controls come on as fast as without it and never go off for it."""

import pytest

import camera_agent as ca
import fc_failsafe as ff
from fc_switches import MAV_PARAM_NAMES
from msp_runtime import MSP_FAILSAFE_CONFIG, MSP_FC_VARIANT, MSP_FC_VERSION, MSP_MODE_RANGES, MSP_STATUS, MspRuntime
from test_control_off import flight, frames
from test_msp_runtime import response_v1

ARM = bytes((0, 0, 32, 48))
OVERRIDE = bytes((50, 3, 32, 48))
OVERRIDE_ALWAYS = bytes((50, 0, 0, 48))  # 900–2100 µs: on whatever the switch says
OVERRIDE_LINKED = bytes((50, 0, 0, 0))  # no range of its own: a mode linked to another one looks like this
EMPTY = bytes(4)


# --- what each controller does ---------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    "variant, version, ranges, verdict",
    [
        ("BTFL", "4.5.5", ARM + OVERRIDE, ff.MSP_OVERRIDE),
        ("BTFL", "25.12.5", ARM + OVERRIDE + EMPTY, ff.MSP_OVERRIDE),
        ("BTFL", "25.12.5", ARM + OVERRIDE_ALWAYS, ff.MSP_OVERRIDE),
        ("BTFL", "", ARM + OVERRIDE, ff.MSP_OVERRIDE),
        ("BTFL", "26.6.1", ARM + OVERRIDE, ff.OK),
        ("BTFL", "26.12.2", ARM + OVERRIDE, ff.OK),
        ("BTFL", "26.6.0", ARM + OVERRIDE, ff.MSP_OVERRIDE),
        ("BTFL", "4.5.5", ARM + EMPTY, ff.OK),
        ("BTFL", "4.5.5", ARM + OVERRIDE_LINKED, ff.UNKNOWN),
        ("BTFL", "26.6.1", ARM + OVERRIDE_LINKED, ff.OK),
        ("INAV", "8.0.1", ARM + OVERRIDE, ff.OK),
        ("EMUF", "0.4.3", ARM + OVERRIDE, ff.UNKNOWN),
        ("EMUF", "0.4.3", ARM, ff.OK),
        ("", "", ARM + OVERRIDE, None),
        ("BTFL", "4.5.5", None, None),
    ],
)
def test_msp_controllers(variant, version, ranges, verdict):
    assert ff.msp_failsafe(variant, version, ranges) == verdict


@pytest.mark.parametrize(
    "autopilot, params, verdict",
    [
        ("ARDUPILOTMEGA", {"FS_THR_ENABLE": 0}, ff.FS_THR),
        ("ARDUPILOTMEGA", {"FS_THR_ENABLE": 1}, ff.OK),
        ("ARDUPILOTMEGA", {"FS_THR_ENABLE": 7}, ff.OK),
        ("ARDUPILOTMEGA", {"THR_FAILSAFE": 0}, ff.THR_FAILSAFE),
        ("ARDUPILOTMEGA", {"THR_FAILSAFE": 1}, ff.OK),
        ("ARDUPILOTMEGA", {"THR_FAILSAFE": 2}, ff.THR_FAILSAFE),
        ("ARDUPILOTMEGA", {"RC7_OPTION": 153}, None),
        ("PX4", {}, ff.OK),
        ("GENERIC", {}, ff.UNKNOWN),
        (None, {}, None),
    ],
)
def test_mavlink_controllers(autopilot, params, verdict):
    assert ff.mavlink_failsafe(autopilot, params) == verdict


def test_the_msp_reader_tells_it_and_asks_the_version_only_when_it_matters():
    runtime = MspRuntime()
    runtime.start_polling()
    assert runtime.telemetry["fcFailsafe"] is None, "nothing read yet"
    runtime.feed(response_v1(MSP_MODE_RANGES, ARM + OVERRIDE))
    runtime.feed(response_v1(MSP_FC_VARIANT, b"BTFL"))
    assert runtime.telemetry["fcFailsafe"] == ff.MSP_OVERRIDE
    assert [runtime.next_question() for _ in range(2)] == [MSP_STATUS, MSP_FC_VERSION], "asked first, not after 14 s"
    runtime.feed(response_v1(MSP_FC_VERSION, bytes((26, 6, 1))))
    assert runtime.telemetry["fcFailsafe"] == ff.OK
    runtime.start_polling(same_controller=False)
    assert runtime.telemetry["fcFailsafe"] is None, "another drone: nothing of the last one"


def test_an_msp_controller_without_the_question_is_not_known():
    runtime = MspRuntime()
    refused = bytearray(response_v1(MSP_MODE_RANGES, b""))
    refused[2] = ord("!")
    runtime.feed(bytes(refused))
    assert runtime.telemetry["fcFailsafe"] == ff.UNKNOWN


def test_the_mavlink_reader_tells_it_and_forgets_it_with_the_drone():
    from pymavlink.dialects.v20 import ardupilotmega as mavlink

    from mavlink_runtime import MavlinkWorker

    worker, out = MavlinkWorker("udp:0", 0), []
    worker.telemetry.connect(out.append)
    mav = mavlink.MAVLink(None, srcSystem=1, srcComponent=1)

    def say(message):
        message.pack(mav)
        worker._handle(message)
        return out[-1]["fcFailsafe"]

    assert say(mavlink.MAVLink_heartbeat_message(2, 3, 81, 0, 3, 3)) is None
    assert say(mavlink.MAVLink_param_value_message(b"FS_THR_ENABLE", 0.0, 2, 900, 0)) == ff.FS_THR
    assert say(mavlink.MAVLink_param_value_message(b"FS_THR_ENABLE", 1.0, 2, 900, 0)) == ff.OK, "set in the controller"
    assert "fcFailsafeDoes" in out[-1] and out[-1]["fcFailsafeDoes"] == ff.RETURN
    worker.forget_controller()
    assert worker._snapshot()["fcFailsafe"] is None


def test_the_new_parameters_are_the_last_of_the_list():
    """An index is what the station and the agent agree on: the ones of an older agent never move."""
    assert MAV_PARAM_NAMES[38:] == ("FS_THR_ENABLE", "THR_FAILSAFE", "FS_LONG_ACTN", "FS_ACTION", "Q_ENABLE")
    assert MAV_PARAM_NAMES.index("RC16_REVERSED") == 37


# --- what it does without a signal, in words (owner 2026-12-24) ---------------------------------------------------------
def config(procedure, near_cm=0, near_procedure=0, inav=False):
    """MSP_FAILSAFE_CONFIG as msp.c / fc_msp.c write it."""
    body = bytes((15, 10)) + (1000).to_bytes(2, "little") + bytes((0, 100, 0, procedure))
    if inav:
        body += bytes(9) + near_cm.to_bytes(2, "little") + bytes((near_procedure,))
    return body


@pytest.mark.parametrize(
    "variant, body, said",
    [
        ("BTFL", config(0), "посадка"),
        ("BTFL", config(1), "вимкнення моторів"),
        ("BTFL", config(2), "повернення додому"),
        ("BTFL", config(3), ""),
        ("INAV", config(0, inav=True), "посадка"),
        ("INAV", config(1, inav=True), "вимкнення моторів"),
        ("INAV", config(2, inav=True), "повернення додому"),
        ("INAV", config(3, inav=True), "у ньому вибрано нічого не робити"),
        ("INAV", config(2, 2050, 0, inav=True), "повернення додому, а ближче 20,5 м від дому — посадка"),
        ("INAV", config(2, 2000, 2, inav=True), "повернення додому"),
        ("INAV", config(2, 2000, 9, inav=True), ""),
        ("EMUF", config(2), ""),
        ("", config(2), ""),
        ("BTFL", config(2)[:7], ""),
        ("BTFL", b"", ""),
        ("BTFL", None, ""),
    ],
)
def test_what_an_msp_controller_does(variant, body, said):
    assert ff.msp_action(variant, body) == said


@pytest.mark.parametrize(
    "autopilot, vehicle, params, said",
    [
        ("ARDUPILOTMEGA", "QUADROTOR", {"FS_THR_ENABLE": 1}, "повернення додому"),
        ("ARDUPILOTMEGA", "HEXAROTOR", {"FS_THR_ENABLE": 3}, "посадка"),
        ("ARDUPILOTMEGA", "QUADROTOR", {"FS_THR_ENABLE": 5}, "повернення додому або посадка"),
        ("ARDUPILOTMEGA", "QUADROTOR", {"FS_THR_ENABLE": 6}, ""),
        ("ARDUPILOTMEGA", "QUADROTOR", {"FS_THR_ENABLE": 0}, ""),
        ("ARDUPILOTMEGA", "QUADROTOR", {}, ""),
        ("ARDUPILOTMEGA", None, {"FS_THR_ENABLE": 1}, ""),
        ("ARDUPILOTMEGA", "GROUND_ROVER", {"FS_THR_ENABLE": 1}, ""),
        ("ARDUPILOTMEGA", "GROUND_ROVER", {"FS_THR_ENABLE": 1, "FS_ACTION": 2}, "зупинка"),
        ("ARDUPILOTMEGA", "GROUND_ROVER", {"FS_THR_ENABLE": 0, "FS_ACTION": 1}, ""),
        ("ARDUPILOTMEGA", "FIXED_WING", {"THR_FAILSAFE": 1, "FS_LONG_ACTN": 0, "Q_ENABLE": 0}, "повернення додому"),
        ("ARDUPILOTMEGA", "FIXED_WING", {"THR_FAILSAFE": 1, "FS_LONG_ACTN": 2, "Q_ENABLE": 0}, "планування без газу"),
        ("ARDUPILOTMEGA", "FIXED_WING", {"THR_FAILSAFE": 1, "FS_LONG_ACTN": 0, "Q_ENABLE": 1}, ""),
        ("ARDUPILOTMEGA", "FIXED_WING", {"THR_FAILSAFE": 1, "FS_LONG_ACTN": 0}, ""),
        ("ARDUPILOTMEGA", "FIXED_WING", {"THR_FAILSAFE": 2, "FS_LONG_ACTN": 1, "Q_ENABLE": 0}, ""),
        ("PX4", "QUADROTOR", {"FS_THR_ENABLE": 1}, ""),
        (None, None, {}, ""),
    ],
)
def test_what_a_mavlink_controller_does(autopilot, vehicle, params, said):
    assert ff.mavlink_action(autopilot, vehicle, params) == said


def test_the_sentence_and_the_gps():
    assert ff.sentence("") == ff.sentence("", False) == "Спрацює захист польотника: те, що в ньому налаштовано."
    home = "Спрацює захист польотника: повернення додому."
    assert (
        ff.sentence(ff.RETURN, True) == ff.sentence(ff.RETURN, None) == home
    ), "only when the controller says «no GPS»"
    assert ff.sentence(ff.RETURN, False) == home + " Для повернення додому потрібен GPS, його не видно."
    assert "GPS" not in ff.sentence(ff.LAND, False)


def _status(armed, gps=True):
    return response_v1(MSP_STATUS, bytes(4) + bytes((8 if gps else 0, 0, int(armed), 0, 0, 0)))


def test_msp_asks_it_only_while_disarmed_and_keeps_the_answer():
    now = [0.0]
    runtime = MspRuntime(clock=lambda: now[0])
    runtime.start_polling()
    runtime.feed(response_v1(MSP_MODE_RANGES, ARM) + response_v1(MSP_FC_VARIANT, b"BTFL"))

    def run(seconds, armed):
        asked = []
        for _ in range(int(seconds * 4)):
            now[0] += 0.25
            command = runtime.next_question()
            asked.append(command)
            if command == MSP_STATUS and armed is not None:
                runtime.feed(_status(armed))
        return asked.count(MSP_FAILSAFE_CONFIG)

    assert run(60, None) == 0 and run(120, True) == 0, "not known, or armed: never"
    assert runtime.telemetry["fcFailsafeDoes"] == ""
    assert run(16, False) == 3, "three tries"
    assert 1 <= run(130, False) <= 3, "then rarely"
    runtime.feed(response_v1(MSP_FAILSAFE_CONFIG, config(2)))
    assert runtime.telemetry["fcFailsafeDoes"] == "повернення додому"
    assert run(120, True) == 0 and runtime.telemetry["fcFailsafeDoes"] == "повернення додому"
    runtime.start_polling(same_controller=False)
    assert runtime.telemetry["fcFailsafeDoes"] == "", "another drone: nothing of the last one"


def test_the_panel_says_it_only_for_this_cameras_controller_that_notices_the_loss(tmp_path):
    from test_camera_agent import make

    agent, *_ = make(tmp_path)
    telemetry = {"armed": False, "fcFailsafe": ff.OK, "fcFailsafeDoes": ff.RETURN, "gpsPresent": False}
    agent._telemetry.telemetry = telemetry
    agent._session = None
    assert agent.failsafeDoes == ff.GENERAL, "no camera: the general sentence"
    agent._session = True
    assert agent.failsafeDoes == ff.sentence(ff.RETURN, False)
    agent._telemetry.telemetry = dict(telemetry, fcFailsafe=ff.MSP_OVERRIDE)
    assert agent.failsafeDoes == ff.GENERAL, "it would not notice: nothing is promised"
    agent._telemetry.telemetry = {}
    assert agent.failsafeDoes == ff.GENERAL


# --- the controls ----------------------------------------------------------------------------------------------------
def ground(tmp_path, verdict, protocol="MSP", rc=None, armed=False):
    """The flight screen open, the ARM switch down; ``verdict`` as the readers tell it."""
    agent, sock, telemetry, actions = flight(tmp_path, armed=armed, protocol=protocol)
    actions.channels[4] = 1000
    telemetry.telemetry.update({"fcFailsafe": verdict, "fcSwitchesKnown": True})
    if rc:
        link = dict(agent._fc_link._link(), rc=rc)
        agent._fc_link._link = lambda *_: link
    return agent, sock, telemetry


@pytest.mark.parametrize(
    "verdict, protocol, name",
    [
        (ff.MSP_OVERRIDE, "MSP", "MSP OVERRIDE"),
        (ff.FS_THR, "MAVLink", "FS_THR_ENABLE"),
        (ff.THR_FAILSAFE, "MAVLink", "THR_FAILSAFE"),
    ],
)
def test_the_controls_come_on_at_once_with_the_red_line(tmp_path, verdict, protocol, name):
    agent, _, telemetry = ground(tmp_path, verdict, protocol)
    agent._map_wait_s = ca.ARM_MAP_WAIT_S
    assert agent.auto_reason() == "", "nothing of it in the reasons"
    agent._ask_status()
    assert agent.enabled, "the first look"
    off = agent.controlOff
    assert off["level"] == "bad" and off["mayFly"] is True and name in off["todo"] and len(off["brief"]) <= 26
    assert "Керування вимкнено" not in off["text"] and agent.state["level"] != "bad"
    telemetry.telemetry["fcFailsafe"] = ff.OK
    assert agent.enabled and agent.controlOff == {}, "changed in the controller: the line goes by itself"


def test_each_line_has_its_own_key_and_a_plane_its_own_words():
    lines = [ff.line(v) for v in (ff.MSP_OVERRIDE, ff.FS_THR, ff.THR_FAILSAFE, ff.UNKNOWN)]
    assert len({x["key"] for x in lines}) == 4 and ff.line(ff.OK) == {}
    assert "останні команди" in lines[1]["text"] and "останні команди" not in lines[2]["text"]


def test_by_hand_they_come_on_too(tmp_path):
    agent, *_ = ground(tmp_path, ff.FS_THR, protocol="MAVLink")
    agent.setEnabled(True)
    assert agent.enabled and agent.controlOff["level"] == "bad"


def test_the_channels_to_a_crsf_input_are_a_receiver_betaflight_misses(tmp_path):
    rc = {"port": "/dev/ttyS4", "baud": 420000, "protocol": "CRSF"}
    agent, *_ = ground(tmp_path, ff.MSP_OVERRIDE, rc=rc)
    agent._ask_status()
    assert agent.enabled and agent.controlOff == {}


def test_ardupilot_without_a_failsafe_keeps_the_sticks_of_a_crsf_input_too(tmp_path):
    rc = {"port": "/dev/ttyS4", "baud": 420000, "protocol": "CRSF"}
    agent, *_ = ground(tmp_path, ff.FS_THR, protocol="MAVLink", rc=rc)
    agent._ask_status()
    assert agent.enabled and agent.controlOff["level"] == "bad"


def test_not_read_yet_neither_delays_nor_stops_them_and_is_said_in_amber(tmp_path):
    """An older agent in the camera refuses the new parameters, a controller may never answer: the controls come on at the
    first look, and nobody is told that all is well."""
    agent, _, telemetry = ground(tmp_path, None, protocol="MAVLink")
    agent._map_wait_s = ca.ARM_MAP_WAIT_S
    agent._ask_status()
    assert agent.enabled and agent.controlOff["level"] == "unknown", "being asked: no amber that goes out by itself"
    camera, since = agent._unread_at
    agent._unread_at = (camera, since - ca.ARM_MAP_WAIT_S - 1)
    assert agent.controlOff["level"] == "warn" and len(agent.controlOff["brief"]) <= 26
    telemetry.telemetry["armed"] = True
    assert agent.controlOff == {}, "nothing of it over a flight"


def test_a_controller_known_to_be_unknown_gets_the_controls_at_once_and_the_amber_line(tmp_path):
    agent, *_ = ground(tmp_path, ff.UNKNOWN)
    agent._map_wait_s = ca.ARM_MAP_WAIT_S
    agent._ask_status()
    assert agent.enabled and agent.controlOff["level"] == "warn"


@pytest.mark.parametrize("armed", [True, None])
def test_controls_that_are_on_never_go_off_for_it(tmp_path, armed):
    agent, sock, telemetry = ground(tmp_path, ff.OK, protocol="MAVLink")
    agent._ask_status()
    assert agent.enabled
    telemetry.telemetry.update({"fcFailsafe": ff.FS_THR, "armed": armed})
    before = len(frames(sock))
    for _ in range(3):
        agent._auto_next = 0.0
        agent._ask_status()
        agent._send()
    assert agent.enabled and len(frames(sock)) > before and agent.controlOff == {}
    telemetry.telemetry["armed"] = False
    agent._ask_status()
    assert agent.enabled and agent.controlOff["level"] == "bad", "landed: said, not switched off"


def test_the_message_line_follows_what_is_learned(tmp_path):
    """Not known (amber) and then read as off (red): the line over the video changes, once per change in the journal."""
    from control_notice import ControlNotice

    agent, _, telemetry = ground(tmp_path, ff.UNKNOWN, protocol="MAVLink")
    told = []
    notice = ControlNotice(agent, lambda: "", record=lambda level, text: told.append(level), timer=False)
    agent._ask_status()
    notice.tick()
    assert notice.message["level"] == "warn"
    telemetry.telemetry["fcFailsafe"] = ff.FS_THR
    for _ in range(3):
        notice.tick()
    assert notice.message["level"] == "bad" and "FS_THR_ENABLE" in notice.message["detail"]
    assert [level for level in told if level != "info"] == ["warning", "error"]
    agent.control_health = lambda: ("ok", "")
    notice.tick()
    assert notice.message["level"] == "bad", "«Керування з пульта ввімкнено» does not cover it"
    agent.control_health = lambda: ("lost", "камера не відповідає")
    notice.tick()
    assert "втрачено" in notice.message["text"], "a real loss is never hidden by this warning"


@pytest.mark.parametrize("armed", [True, None])
def test_in_flight_or_not_known_the_reason_is_never_this_one(tmp_path, armed):
    agent, *_ = ground(tmp_path, ff.FS_THR, protocol="MAVLink", armed=armed)
    assert "FS_THR_ENABLE" not in agent.auto_reason() and agent.controlOff == {}


def test_another_cameras_controller_is_not_taken_for_this_one(tmp_path):
    agent, *_ = ground(tmp_path, ff.FS_THR, protocol="MAVLink")
    agent._fc_link.stream_device = "the last one"
    agent._ask_status()
    assert agent.enabled and agent.controlOff["level"] == "warn", "not read for this drone"


@pytest.mark.parametrize("armed", [True, None])
def test_the_new_pilot_of_a_flying_drone_gets_the_controls_whatever_the_controller_has(tmp_path, armed):
    from test_control_handover import World, station

    a, *_ = station(tmp_path, World(), "ПК А", b"a" * 32, 0x11)
    a._telemetry.telemetry = {"armed": armed, "fcFailsafe": ff.FS_THR, "rcChannels": list(a._actions.channels)}
    assert "FS_THR" not in a._ready_to_steer()
    a._reader = True
    a._become_pilot()
    assert a.enabled


def test_a_held_arm_switch_is_said_before_the_failsafe(tmp_path):
    """The station still sends ARM off after a ban: that is what the pilot meets first; then the failsafe line."""
    from types import SimpleNamespace

    agent, _, telemetry = ground(tmp_path, ff.UNKNOWN)
    agent._ask_status()
    assert agent.enabled
    agent.arm_hold = SimpleNamespace(stuck=True)
    for verdict in (ff.UNKNOWN, ff.MSP_OVERRIDE):
        telemetry.telemetry["fcFailsafe"] = verdict
        assert agent.controlOff["key"] == "held"
    agent.arm_hold.stuck = False
    assert agent.controlOff["key"] == "failsafe-msp-override"
