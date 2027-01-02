import struct

import pytest

from fc_switches import ardupilot_switches, msp_switches, parse_mode_ranges


def ranges(*items):
    return b"".join(struct.pack("<BBBB", *item) for item in items)


def test_betaflight_arm_and_modes_from_mode_ranges():
    payload = ranges(
        (0, 0, 32, 48),  # ARM on AUX1 (channel 5), upper third
        (1, 1, 0, 16),  # ANGLE on AUX2 (channel 6)
        (2, 1, 16, 32),  # HORIZON on AUX2 too
        (13, 2, 32, 48),  # BEEPER on AUX3: not blocked
        (28, 3, 0, 48),  # AIR MODE always on: no switch
        (0, 0, 0, 0),  # an unused slot
    )
    found = msp_switches(parse_mode_ranges(payload), "BTFL")
    assert found == [
        {"channel": 4, "name": "ARM", "kind": "arm", "block": True, "armUs": [[1700, 2100]], "onUs": [[0, 1700, 2100]]},
        {
            "channel": 5,
            "name": "ANGLE, HORIZON",
            "kind": "mode",
            "block": True,
            "onUs": [[1, 900, 1300], [2, 1300, 1700]],
        },
        {"channel": 6, "name": "BEEPER", "kind": "other", "block": False, "onUs": [[13, 1700, 2100]]},
    ]


def test_inav_ids_differ():
    found = msp_switches(parse_mode_ranges(ranges((10, 2, 32, 48), (51, 0, 32, 48))), "INAV")
    assert found[0] == {
        "channel": 4,
        "name": "PREARM",
        "kind": "arm",
        "block": True,
        "armUs": [[1700, 2100]],
        "onUs": [[51, 1700, 2100]],
    }
    assert found[1]["name"] == "NAV RTH" and found[1]["block"]


def test_unknown_firmware_blocks_every_range():
    found = msp_switches(parse_mode_ranges(ranges((0, 0, 32, 48), (13, 2, 32, 48))), "XXXX")
    assert [f["block"] for f in found] == [True, True] and found[0]["name"] == "ARM"


@pytest.mark.parametrize(
    "variant, boxes",
    (
        ("INAV", (30, 34, 35, 37, 47, 48, 49, 55, 57, 58, 59, 61)),
        ("BTFL", (30, 40, 41, 42, 43)),
        ("INAV", (90,)),
        ("BTFL", (90,)),
        ("XXXX", (90,)),
    ),
)
def test_a_switch_that_changes_the_flight_is_a_mode(variant, boxes):
    """Audit 2026-12-31, K4: flaperons, coordinated turns, servo trim, the camera-angle mix; and what a newer firmware
    has and the table does not. A handover compares them: the drone must not change how it flies in that moment."""
    import arm_block

    for box in boxes:
        found = msp_switches(parse_mode_ranges(ranges((0, 0, 32, 48), (box, 1, 32, 48))), variant)
        assert (found[1]["channel"], found[1]["kind"], found[1]["block"]) == (5, "mode", True)
        drone = [1500, 1500, 1500, 1500, 2000, 2000]
        radio = [1500, 1500, 1500, 1500, 2000, 1000]
        assert "канал 6" in arm_block.handover_why(radio, drone, found, True)
        assert arm_block.handover_why(list(drone), drone, found, True) == ""


def test_lights_and_beepers_do_not_hold_a_handover_up():
    import arm_block

    for variant, boxes in (("BTFL", (13, 15, 26, 32)), ("INAV", (13, 15, 26, 39))):
        for box in boxes:
            found = msp_switches(parse_mode_ranges(ranges((0, 0, 32, 48), (box, 1, 32, 48))), variant)
            drone = [1500, 1500, 1500, 1500, 2000, 2000]
            assert found[1]["kind"] == "other"
            assert arm_block.handover_why([1500, 1500, 1500, 1500, 2000, 1000], drone, found, True) == ""


def test_ardupilot_params():
    assert ardupilot_switches({}) is None
    found = ardupilot_switches({"FLTMODE_CH": 5, "RC7_OPTION": 153, "RC8_OPTION": 0, "RC9_OPTION": 9})
    assert found == [
        {"channel": 4, "name": "режими польоту", "kind": "mode", "block": True, "six": True},
        {"channel": 6, "name": "ARM", "kind": "arm", "block": True, "armUs": [[1200, 2201]]},
        {"channel": 8, "name": "функція 9", "kind": "mode", "block": True, "ground": True, "slide": True},
    ]
    assert ardupilot_switches({"FLTMODE_CH": 0}) == []


def test_msp_runtime_tells_the_switches():
    from msp_runtime import MSP_MODE_RANGES, MspRuntime

    msp = MspRuntime()
    assert "fcSwitches" not in msp.telemetry
    msp._decode(2, b"BTFL")
    msp._decode(MSP_MODE_RANGES, ranges((0, 1, 32, 48)))
    assert msp.telemetry["fcSwitches"] == [
        {"channel": 5, "name": "ARM", "kind": "arm", "block": True, "armUs": [[1700, 2100]], "onUs": [[0, 1700, 2100]]}
    ]


def test_mode_ranges_are_a_read_the_agent_passes():
    from pathlib import Path

    from camera_agent import MSP_READS

    assert 34 in MSP_READS
    c = (Path(__file__).resolve().parents[1] / "agent" / "uhagent.c").read_text(encoding="utf-8")
    assert "{1, 2, 3, 4, 5, 10, 32, 34, 101," in c


def test_mavlink_param_values_tell_the_switches():
    from pymavlink.dialects.v20 import ardupilotmega as mavlink

    from mavlink_runtime import MavlinkWorker

    worker = MavlinkWorker("udp:0", 0)
    out = []
    worker.telemetry.connect(out.append)
    mav = mavlink.MAVLink(None, srcSystem=1, srcComponent=1)
    for name, value in (("FLTMODE_CH", 6.0), ("RC7_OPTION", 153.0), ("ARMING_RUDDER", 2.0)):
        msg = mavlink.MAVLink_param_value_message(name.encode(), value, 9, 900, 0)
        msg.pack(mav)  # gives it a header (system, component, sequence) as if it came over the wire
        worker._handle(msg)
    assert out[-1]["fcSwitches"] == [
        {"channel": 5, "name": "режими польоту", "kind": "mode", "block": True, "six": True},
        {"channel": 6, "name": "ARM", "kind": "arm", "block": True, "armUs": [[1200, 2201]]},
    ]
    assert out[-1]["armingRudder"] == 2, "the rudder-stick arming is read as it goes by (audit 2.1.37)"


def test_ardupilot_rudder_arming_and_its_stick():
    from fc_switches import MAV_PARAM_NAMES, ardupilot_rudder, is_switch_param

    assert ardupilot_rudder({}) is None and ardupilot_rudder({"ARMING_RUDDER": 0}) is None
    assert ardupilot_rudder({"ARMING_RUDDER": 2}) == {"channel": 3, "reversed": False}, "RCMAP_YAW default 4"
    params = {"ARMING_RUDDER": 1, "RCMAP_YAW": 1, "RC1_REVERSED": 1}
    assert ardupilot_rudder(params) == {"channel": 0, "reversed": True}
    assert all(is_switch_param(n) for n in ("RCMAP_YAW", "RC4_REVERSED", "ARMING_RUDDER"))
    assert len(MAV_PARAM_NAMES) == len(set(MAV_PARAM_NAMES)) and all(len(n) <= 16 for n in MAV_PARAM_NAMES)


OPTIONS = {f"RC{n}_OPTION": 0 for n in range(1, 17)}


@pytest.mark.parametrize(
    "params, channel, name, ground",
    [
        ({"TUNE": 4}, 5, "крутилка налаштування", False),  # Copter up to 4.5, tuning.cpp: always channel 6
        ({"TUNE": 0}, None, "", False),
        ({"TUNE": 4, "RC6_OPTION": 9}, 5, "функція 9", True),  # the channel has a function: tuning() returns
        ({"TUNE_CHAN": 9}, 8, "крутилка налаштування", False),  # Plane, AP_Tuning
        ({"TUNE_CHAN": 0, "ICE_START_CHAN": 0}, None, "", False),
        ({"ICE_START_CHAN": 7}, 6, "запуск двигуна", True),  # Plane up to 4.5: with the motors off too
        ({"TUNE_CHAN": 17}, None, "", False),
        ({"TUNE_CHAN": -1}, None, "", False),
    ],
)
def test_a_knob_without_an_option_is_named(params, channel, name, ground):
    found = ardupilot_switches({"FLTMODE_CH": 8, **OPTIONS, **params})
    found = [item for item in found if item["channel"] != 7]
    assert [item["channel"] for item in found] == ([] if channel is None else [channel])
    for item in found:
        assert item["name"] == name and item["slide"] is True and item["block"] is True and item["kind"] == "mode"
        assert item.get("ground", False) is ground


def test_a_knob_shares_its_channel_with_a_function():
    (item,) = ardupilot_switches({"FLTMODE_CH": 0, **OPTIONS, "RC7_OPTION": 153, "ICE_START_CHAN": 7})
    assert item["name"] == "ARM, запуск двигуна" and item["kind"] == "arm" and item["knob"] == "too"
    assert "modeToo" not in item and "slide" not in item, "its ARM is compared as without the knob"


def test_a_channel_is_unnamed_only_while_its_parameter_was_not_read():
    from fc_switches import ardupilot_unnamed

    copter, plane = ({"FLTMODE_CH": 8, **OPTIONS, name: 1} for name in ("FS_THR_ENABLE", "THR_FAILSAFE"))
    assert ardupilot_unnamed(copter) == [5]
    assert ardupilot_unnamed({**copter, "TUNE": 0}) == ardupilot_unnamed({**copter, "TUNE": 4}) == []
    some = [ch for ch in range(4, 16) if ch != 7]
    assert ardupilot_unnamed(plane) == some
    for one in ({"TUNE_CHAN": 0}, {"ICE_START_CHAN": 0}):
        assert ardupilot_unnamed({**plane, **one}) == some, "the other one may still be on any channel"
    assert ardupilot_unnamed({**plane, "TUNE_CHAN": 0, "ICE_START_CHAN": 0}) == []


def test_what_the_controller_does_not_answer_changes_nothing():
    """An older agent, another vehicle, a lost answer: no word about the knobs never makes the list less whole."""
    from fc_switches import KNOB_PARAMS, ardupilot_switches_known, is_switch_param

    assert all(is_switch_param(name) for name in KNOB_PARAMS)
    assert not any(is_switch_param(name) for name in ("TUNE_PARAM", "TUNE_MIN", "TUNE_MAX", "ICE_ENABLE", "TUN"))
    whole = {"FLTMODE_CH": 8, **OPTIONS}
    assert ardupilot_switches_known(whole) and len(ardupilot_switches(whole)) == 1
    assert not ardupilot_switches_known({"TUNE": 0, "TUNE_CHAN": 0, "ICE_START_CHAN": 0})
    # Before RC6_OPTION came nobody knows whether the knob acts; the knobs alone are no list.
    assert ardupilot_switches({"TUNE": 4}) is None and ardupilot_switches({"TUNE_CHAN": 9}) is None
    assert ardupilot_switches({"TUNE": 4, "RC5_OPTION": 0}) == []


def test_the_agents_parameter_list_is_the_stations():
    """uhagent.c MAV_PARAMS = fc_switches.MAV_PARAM_NAMES, same order (the ids are indexes)."""
    import re
    from pathlib import Path

    from fc_switches import MAV_PARAM_NAMES

    source = (Path(__file__).resolve().parents[1] / "agent" / "uhagent.c").read_text(encoding="utf-8")
    block = source[source.index("MAV_PARAMS[] = {") : source.index("};", source.index("MAV_PARAMS[] = {"))]
    assert tuple(re.findall(r'"([A-Z0-9_]+)"', block)) == MAV_PARAM_NAMES


def test_mavlink_param_values_tell_the_rudder_stick():
    from pymavlink.dialects.v20 import ardupilotmega as mavlink

    from mavlink_runtime import MavlinkWorker

    worker = MavlinkWorker("udp:0", 0)
    out = []
    worker.telemetry.connect(out.append)
    mav = mavlink.MAVLink(None, srcSystem=1, srcComponent=1)
    for name, value in (("ARMING_RUDDER", 2.0), ("RCMAP_YAW", 2.0), ("RC2_REVERSED", 1.0)):
        msg = mavlink.MAVLink_param_value_message(name.encode(), value, 9, 900, 0)
        msg.pack(mav)
        worker._handle(msg)
    assert out[-1]["rudderArm"] == {"channel": 1, "reversed": True}
    msg = mavlink.MAVLink_param_value_message(b"ARMING_RUDDER", 0.0, 9, 900, 0)
    msg.pack(mav)
    worker._handle(msg)
    assert out[-1]["rudderArm"] is None


def test_a_part_of_ardupilots_switches_says_so():
    """The answers come one by one: until every RCn_OPTION was read an ARM switch may still come (bench 2.1.46, bug 1)."""
    import types

    import mavlink_runtime as mr

    def value(name, number):
        return types.SimpleNamespace(
            param_id=name,
            param_value=float(number),
            get_type=lambda: "PARAM_VALUE",
            get_srcSystem=lambda: 1,
            get_srcComponent=lambda: 1,
            get_seq=lambda: 0,
        )

    worker = mr.MavlinkWorker("udpin:127.0.0.1:0", 57600)
    worker._handle(value("FLTMODE_CH", 5))
    assert worker._data["fcSwitches"] and worker._data["fcSwitchesKnown"] is False
    for n in range(1, 17):
        worker._handle(value(f"RC{n}_OPTION", 153 if n == 7 else 0))
    assert worker._data["fcSwitchesKnown"] is True
    assert [s["channel"] for s in worker._data["fcSwitches"] if s["kind"] == "arm"] == [6]
    worker.forget_controller()
    assert "fcSwitches" not in worker._data and worker._switch_params == {}
