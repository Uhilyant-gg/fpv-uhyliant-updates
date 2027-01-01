"""Which radio channels the flight controller itself uses for ARM and its flight modes (owner 2026-12-10, «Пульт» item 2).

The station never puts one of its own actions (streams, recording, zoom…) on such a switch: flipping it in flight
would also arm/disarm the drone or change its mode. Read only, from what the controller tells anyway:

* Betaflight / INAV (MSP): MSP_MODE_RANGES (34) — up to 20/40 ranges of 4 bytes: the mode's permanent id, the AUX
  channel (0 = AUX1 = channel 5), start and end step (900 + 25·step µs). A range with start ≥ end is unused; a range
  over the whole travel is always on (no switch). The permanent ids differ between the two firmwares: names come from
  the firmware's own table, an unknown firmware's ranges all count as «режим польотника» (never assigned).
* ArduPilot (MAVLink): FLTMODE_CH (the mode switch's channel, 0 = none) and RCn_OPTION (any function on a switch,
  41/153/154 = ARM) from their PARAM_VALUE. The station READS them (audit 2.1.37 Є: they only «went by» before, so on a
  plain ArduPilot drone nothing was ever known): MAV_PARAM_NAMES through the camera's agent, PARAM_REQUEST_READ by
  name, never a write. ARMING_RUDDER, RCMAP_YAW and RCn_REVERSED say whether the rudder stick arms and which channel
  that is (``ardupilot_rudder``).

The result, ``fcSwitches`` in the telemetry: a list of {channel (0-based), name, kind "arm"|"mode"|"other", block}
(one entry per channel, names joined), or None while nothing is known. ``modeToo``: a flight mode shares the ARM switch.
An "arm" entry also has ``armUs``: the
[from, to) µs ranges in which that switch arms (or pre-arms) the drone — «Заборона арму» (arm_block) holds it outside
them, and a handover compares it (audit 2.1.26 A1, A3). ArduPilot's ARM option arms at the top: anything not at the
bottom (< 1200 µs, its «low») counts as «may arm».
"""

from __future__ import annotations

import struct

import fc_failsafe

MSP_MODE_RANGES = 34
STEP_US = 25
MIN_US = 900
AUX_BASE = 4  # AUX1 is the fifth channel

# Betaflight's permanent box ids (src/main/msp/msp_box.c).
BTFL_BOXES = {
    0: "ARM",
    1: "ANGLE",
    2: "HORIZON",
    3: "ALTHOLD",
    4: "ANTI GRAVITY",
    5: "MAG",
    6: "HEADFREE",
    7: "HEADADJ",
    8: "CAMSTAB",
    11: "POS HOLD",
    12: "PASSTHRU",
    13: "BEEPER",
    15: "LEDLOW",
    17: "CALIB",
    19: "OSD DISABLE",
    20: "TELEMETRY",
    26: "BLACKBOX",
    27: "FAILSAFE",
    28: "AIR MODE",
    29: "3D",
    30: "FPV ANGLE MIX",
    31: "BLACKBOX ERASE",
    32: "CAMERA CONTROL 1",
    33: "CAMERA CONTROL 2",
    34: "CAMERA CONTROL 3",
    35: "FLIP OVER AFTER CRASH",
    36: "PREARM",
    37: "BEEP GPS COUNT",
    39: "VTX PIT MODE",
    40: "USER1",
    41: "USER2",
    42: "USER3",
    43: "USER4",
    44: "PID AUDIO",
    45: "PARALYZE",
    46: "GPS RESCUE",
    47: "ACRO TRAINER",
    48: "VTX CONTROL DISABLE",
    49: "LAUNCH CONTROL",
    50: "MSP OVERRIDE",
    51: "STICK COMMANDS DISABLE",
    52: "BEEPER MUTE",
    53: "READY",
    54: "LAP TIMER RESET",
}
# What the station never shares a switch with on Betaflight: arming, the flight modes, anything that stops or flips.
BTFL_ARM = {0, 36}
# USER1-4 switch the board's outputs (a payload, a relay): a handover must not flip them.
BTFL_MODES = {
    1,
    2,
    3,
    5,
    6,
    11,
    12,
    27,
    28,
    29,
    30,
    35,
    40,
    41,
    42,
    43,
    45,
    46,
    47,
    49,
    50,
}

# INAV's permanent box ids (src/main/fc/fc_msp_box.c).
INAV_BOXES = {
    0: "ARM",
    1: "ANGLE",
    2: "HORIZON",
    3: "NAV ALTHOLD",
    5: "HEADING HOLD",
    6: "HEADFREE",
    7: "HEADADJ",
    8: "CAMSTAB",
    10: "NAV RTH",
    11: "NAV POSHOLD",
    12: "MANUAL",
    13: "BEEPER",
    15: "LEDS OFF",
    16: "LIGHTS",
    19: "OSD OFF",
    20: "TELEMETRY",
    21: "AUTO TUNE",
    26: "BLACKBOX",
    27: "FAILSAFE",
    28: "NAV WP",
    29: "AIR MODE",
    30: "HOME RESET",
    31: "GCS NAV",
    33: "SURFACE",
    34: "FLAPERON",
    35: "TURN ASSIST",
    36: "NAV LAUNCH",
    37: "SERVO AUTOTRIM",
    38: "KILLSWITCH",
    39: "CAMERA CONTROL 1",
    40: "CAMERA CONTROL 2",
    41: "CAMERA CONTROL 3",
    45: "NAV COURSE HOLD",
    46: "MC BRAKING",
    47: "USER1",
    48: "USER2",
    49: "LOITER CHANGE",
    50: "MSP RC OVERRIDE",
    51: "PREARM",
    52: "TURTLE",
    53: "NAV CRUISE",
    54: "AUTO LEVEL",
    55: "WP PLANNER",
    56: "SOARING",
    57: "USER3",
    58: "USER4",
    59: "MISSION CHANGE",
    60: "BEEPER MUTE",
    61: "MULTI FUNCTION",
    62: "MIXER PROFILE 2",
    63: "MIXER TRANSITION",
    64: "ANGLE HOLD",
}
INAV_ARM = {0, 51}
INAV_MODES = {
    1,
    2,
    3,
    5,
    6,
    10,
    11,
    12,
    21,
    27,
    28,
    29,
    30,
    31,
    33,
    34,
    35,
    36,
    37,
    38,
    45,
    46,
    47,
    48,
    49,
    50,
    52,
    53,
    54,
    55,
    56,
    57,
    58,
    59,
    61,
    62,
    63,
    64,
}

# ArduPilot RCn_OPTION: arming and what stops the motors; every other function on a switch is shown and kept off too.
ARDU_ARM = {41, 153, 154, 165}
ARDU_STOP = 165  # its low place is the motors' emergency stop
ARDU_NAMES = {41: "ARM", 153: "ARM", 154: "ARM", 165: "ARM / стоп моторів", 31: "стоп моторів", 4: "RTL", 18: "LAND"}
ARDU_NAMES |= {19: "захват вантажу", 32: "робота моторів", 44: "лебідка", 45: "рух лебідки", 46: "керування зі станції"}
ARDU_NAMES |= {85: "генератор", 172: "живлення від сонця", 179: "запуск двигуна"}
ARDU_NAMES |= {code: f"реле {n}" for n, code in enumerate((28, 34, 35, 36, 66, 67), 1)}
ARDU_NAMES |= {code: f"скрипт {code - 299}" for code in range(300, 308)}

# A switch ArduPilot never had a value on acts at once by the first one, whatever it is: RC_Channel's switch_state starts at
# -1 and read_aux takes the first place for a change (only Copter / Plane 4.6 record it silently, and only for ARM and the
# parachute: init_position_on_first_radio_read). So which place is harmless as the FIRST one on a drone in the air; read in
# Copter 4.0.7, Rover 4.5.7, Copter and Plane 4.6.3. (place, the function in the source and why, the RCn_OPTION codes.)
# Every code not here («ask»): no place is, or nobody knows: the person decides (arm_block.Ask).
FIRST_IN_FLIGHT = (
    (
        "high",
        "RC_Channel::do_aux_function_armdisarm: low = disarm; AP_Arming::arm on an armed drone = nothing",
        (41, 153, 154),
    ),
    ("high", "RC_Channel::do_aux_function (ARM_EMERGENCY_STOP): low = SRV_Channels::set_emergency_stop(true)", (165,)),
    ("high", "RC_Channel_Copter::do_aux_function (MOTOR_INTERLOCK): low = the motors off", (32,)),
    ("high", "RC_Channel::do_aux_function_rc_override_enable: low = no controls over IP", (46,)),
    ("high", "RC_Channel::do_aux_function_gripper: low = release; WINCH_ENABLE: low = the winch runs free", (19, 44)),
    ("high", "RC_Channel::do_aux_function (BATTERY_MPPT_ENABLE): low = the power off", (172,)),
    ("middle", "RC_Channel::do_aux_function (WINCH_CONTROL): low and high turn it", (45,)),
    ("middle", "AP_ICEngine::update: low = stop, high = start", (179,)),
    (
        "low",
        "RC_Channel::do_aux_function_change_mode: low acts only in that very mode",
        (4, 16, 17, 18, 33, 37, 42, *range(51, 58), 59, 60, *range(68, 74), 77, 92, 98, 99, 108, 150, 151, 170),
    ),
    (
        "low",
        "RC_Channel(_Copter, _Plane, _Rover)::do_aux_function: low = off, the default of init_aux_function, or nothing",
        # fmt: off
        (
            2,
            3,
            5,
            7,
            *range(9, 16),
            *range(21, 28),
            29,
            30,
            31,
            38,
            39,
            40,
            43,
            50,
            58,
            62,
            64,
            65,
            74,
            75,
            76,
            78,
            79,
            80,
            81,
            82,
            83,
            84,
            *range(86, 92),
            93,
            94,
            95,
            100,
            101,
            102,
            105,
            106,
            107,
            109,
            110,
            111,
            112,
            113,
            152,
            *range(155, 165),
            166,
            167,
            168,
            169,
            171,
            173,
            174,
            175,
            176,
            177,
            178,
            180,
            181,
            184,
            208,
            209,
            210,
            *range(212, 218),
        ),
        # fmt: on
    ),
)


def first_in_flight(option: int) -> str:
    """The harmless first place of this RCn_OPTION on a drone in the air: "low", "middle", "high" or "ask"."""
    return next((place for place, _why, codes in FIRST_IN_FLIGHT if option in codes), "ask")


def _variant_table(variant: str):
    v = (variant or "").upper()
    if v == "BTFL":
        return BTFL_BOXES, BTFL_ARM, BTFL_MODES
    if v == "INAV":
        return INAV_BOXES, INAV_ARM, INAV_MODES
    return None


def parse_mode_ranges(payload: bytes) -> list[tuple[int, int, int, int]]:
    """MSP_MODE_RANGES → [(permanent id, aux index, start step, end step)] of the ranges in use."""
    out = []
    for i in range(len(payload) // 4):
        box, aux, start, end = struct.unpack_from("<BBBB", payload, i * 4)
        if start >= end:
            continue  # an unused slot
        if start * STEP_US + MIN_US <= 1000 and end * STEP_US + MIN_US >= 2000:
            continue  # always on: the switch does not change it
        out.append((box, aux, start, end))
    return out


def msp_arm_named(payload: bytes, variant: str) -> bool:
    """Is every condition that arms this drone among the ranges of its MSP_MODE_RANGES answer? Betaflight can link ARM
    to another mode: that slot comes as «ARM» with an empty range and no word of the link, just like an unused slot. The
    unused ones stand after the used ones (the configurator packs them), so an empty ARM slot before a used one is taken for a
    link. A link in the very last slot of a drone that has an ARM range too is not seen. INAV has no links."""
    slots = [struct.unpack_from("<BBBB", payload, i) for i in range(0, len(payload) - 3, 4)]
    if not any(box == 0 for box, *_ in parse_mode_ranges(payload)):
        return False
    if (variant or "").upper() == "INAV":
        return True
    used = [i for i, (_box, _aux, start, end) in enumerate(slots) if start < end]
    return not any(box == 0 and start >= end for box, _aux, start, end in slots[: used[-1]])


MODE_CHANNELS = ("FLTMODE_CH", "MODE_CH")  # Copter, Plane; Rover (Parameters.cpp: mode_channel)
ARDU_ARM_US = (1200, 2201)  # ArduPilot's switch is «low» below 1200 µs: the rest may arm


def _merge(found: dict[int, dict], channel: int, name: str, kind: str, arm_us=None) -> None:
    entry = found.setdefault(channel, {"channel": channel, "names": [], "kind": "other", "arm_us": []})
    if name not in entry["names"]:
        entry["names"].append(name)
    if arm_us is not None and list(arm_us) not in entry["arm_us"]:
        entry["arm_us"].append(list(arm_us))
    entry["mode"] = entry.get("mode", False) or kind == "mode"
    rank = {"other": 0, "mode": 1, "arm": 2}
    if rank[kind] > rank[entry["kind"]]:
        entry["kind"] = kind


def _finish(found: dict[int, dict]) -> list[dict]:
    out = []
    for channel in sorted(found):
        entry = found[channel]
        item = {
            "channel": channel,
            "name": ", ".join(entry["names"]),
            "kind": entry["kind"],
            "block": entry["kind"] in ("arm", "mode"),
        }
        if entry["kind"] == "arm":
            item["armUs"] = sorted(entry["arm_us"])
            if entry["mode"]:
                item["modeToo"] = True  # its places differ in the air: «on» alone is not «as the drone's»
        for key in ("ground", "first", "stop"):
            if key in entry:
                item[key] = entry[key]
        out.append(item)
    return out


def msp_switches(ranges, variant: str) -> list[dict]:
    """The channels a Betaflight / INAV uses for its modes (from parse_mode_ranges)."""
    table = _variant_table(variant)
    found: dict[int, dict] = {}
    for box, aux, start, end in ranges:
        channel = AUX_BASE + aux
        us = (MIN_US + start * STEP_US, MIN_US + end * STEP_US)
        if table is None:
            # A firmware whose ids the station does not know: id 0 is ARM everywhere, the rest is «a mode».
            arm = box == 0
            _merge(found, channel, "ARM" if arm else f"режим {box}", "arm" if arm else "mode", us if arm else None)
            continue
        names, arm, modes = table
        # An id the table does not have (a newer firmware) may be a mode: as in a firmware that is not known at all.
        kind = "arm" if box in arm else ("mode" if box in modes or box not in names else "other")
        _merge(found, channel, names.get(box, f"функція {box}"), kind, us if kind == "arm" else None)
    return _finish(found)


def ardupilot_switches(params: dict) -> list[dict] | None:
    """ArduPilot: the mode channel (MODE_CHANNELS) and RCn_OPTION as seen. None while neither was seen."""
    found: dict[int, dict] = {}
    seen = False  # "ground": a function that may act with the motors off too (arm_block._ground_switch)
    mode_ch = next((params[name] for name in MODE_CHANNELS if name in params), None)
    if mode_ch is not None:
        seen = True
        ch = int(mode_ch)
        if 1 <= ch <= 16:
            _merge(found, ch - 1, "режими польоту", "mode")
            found[ch - 1]["first"] = "mode"  # its first value always sets a mode (arm_block._first_time)
    for n in range(1, 17):
        option = params.get(f"RC{n}_OPTION")
        if option is None:
            continue
        seen = True
        option = int(option)
        if option <= 0:
            continue
        name = ARDU_NAMES.get(option, f"функція {option}")
        arm = option in ARDU_ARM
        _merge(found, n - 1, name, "arm" if arm else "mode", ARDU_ARM_US if arm else None)
        if not arm:
            found[n - 1]["ground"] = True
            found[n - 1].setdefault("first", first_in_flight(option))
        elif option == ARDU_STOP:
            found[n - 1]["stop"] = True
    return _finish(found) if seen else None


def ardupilot_arm_known(params: dict) -> bool:
    """Every RCn_OPTION was read: an ARM switch not among them does not exist."""
    return all(f"RC{n}_OPTION" in params for n in range(1, 17))


def ardupilot_switches_known(params: dict) -> bool:
    """The list is whole: every RCn_OPTION and the mode channel too. Each comes in an answer of its own that may get lost."""
    return ardupilot_arm_known(params) and any(name in params for name in MODE_CHANNELS)


def is_switch_param(name: str) -> bool:
    """A PARAM_VALUE the switches are read from (ARMING_RUDDER too: the stick arms without any switch)."""
    return name in (*MODE_CHANNELS, "ARMING_RUDDER", "RCMAP_YAW") or (
        name.startswith("RC") and name.endswith(("_OPTION", "_REVERSED"))
    )


# The ArduPilot parameters the station reads (PARAM_REQUEST_READ through the agent, by index into this list: the
# agent's MAV_PARAMS in uhagent.c is the same list, in the same order). Only reads; nothing is ever set.
MAV_PARAM_NAMES = (
    ("FLTMODE_CH", "ARMING_RUDDER", "RCMAP_YAW", "BATT_LOW_VOLT", "BATT_LOW_MAH", "BATT_CAPACITY")
    + tuple(f"RC{n}_OPTION" for n in range(1, 17))
    + tuple(f"RC{n}_REVERSED" for n in range(1, 17))
    + fc_failsafe.PARAMS
    + fc_failsafe.ACTION_PARAMS
    + MODE_CHANNELS[1:]  # new ones only at the end: an older agent refuses an index it does not have
)


def ardupilot_rudder(params: dict) -> dict | None:
    """ArduPilot arms by the rudder stick (ARMING_RUDDER 1 arm / 2 arm+disarm; ArduCopter/Plane: yaw full right —
    over 4000 of 4500 — with the throttle down, for 2 s): {channel (0-based yaw), reversed}. None: not known yet or
    off (0). RCMAP_YAW not seen = its default 4, RCn_REVERSED not seen = not reversed."""
    try:
        rudder = int(params.get("ARMING_RUDDER"))
    except (TypeError, ValueError):
        return None
    if rudder < 1:
        return None
    try:
        yaw = int(params.get("RCMAP_YAW") or 4)
    except (TypeError, ValueError):
        yaw = 4
    if not 1 <= yaw <= 16:
        yaw = 4
    reversed_ = bool(int(params.get(f"RC{yaw}_REVERSED") or 0))
    return {"channel": yaw - 1, "reversed": reversed_}
