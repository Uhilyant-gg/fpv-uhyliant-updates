"""Would the flight controller notice that the control frames stopped? (owner: the controller's OWN failsafe must act, the
camera has none.) When the link dies the camera's agent stops sending; on some set-ups the controller then goes on with
the last sticks for ever. The station reads the set-up and WARNS before ARM (camera_agent._failsafe_line: controls on, drone
known disarmed). Owner's decision 2026-12-24, «лише попередження»: the controls are never refused, delayed or switched
off for it. It changes nothing in the controller. Read in the firmwares' sources (2026-12-24; not tried on a drone or in a
simulator):

* Betaflight 4.3.0 … 2025.12.5, channels by MSP, mode MSP OVERRIDE (permanent id 50): rx/msp_override.c takes the last
  MSP values with no look at their age while the mode is on, and rx.c rxFrameCheck counts only the drone's own receiver
  as «signal». From 2026.6 (rc1 on, 2026.6.1 the first release) rxMspIsRcChannelFresh drops them after 300 ms. A mode
  that is always on or linked to another one counts too; the switch may be flipped in the air.
* INAV (2.3 … 10.0), MSP RC OVERRIDE (also 50): not that fault. rx.c applies the MSP channels only while
  !mspOverrideIsInFailsafe(), and msp_override.c sets that when the frames stop.
* ArduCopter, FS_THR_ENABLE = 0: radio.cpp read_radio() returns before set_failsafe_radio(true); no new frame, so the
  last sticks stay. Rover, the same name: radio_failsafe_check() returns at once; with 1 or 2 mode.cpp get_pilot_input()
  gives zero throttle whatever FS_ACTION is.
* ArduPlane, THR_FAILSAFE = 0 or 2: radio.cpp control_failsafe() centres the sticks and cuts the throttle after
  RC_FS_TIMEOUT, but rc_failsafe stays false: no FS_SHORT_ACTN / FS_LONG_ACTN, the plane does not come back.
* What does not change the answer on ArduPilot: RC_OPTIONS (its bits are about a receiver), RC_FS_TIMEOUT (only how soon).
  FS_GCS_ENABLE: an override counts as a word from the ground station (GCS_Common.cpp), so it would act, but seconds
  later and only if no other program with that system number speaks: not relied on.
* PX4 (from 1.12): manual control older than COM_RC_LOSS_T is invalid and every NAV_RCL_ACT it allows acts;
  COM_RCL_EXCEPT is for modes flown without sticks. NAV_RCL_ACT = 0 on 1.11 and older is not looked at.
"""

from __future__ import annotations

OK = "ok"
UNKNOWN = "unknown"  # it will not be known: the controller has no answer, or the station does not know this firmware
MSP_OVERRIDE = "msp-override"
FS_THR = "fs-thr"
THR_FAILSAFE = "thr-failsafe"
# None = not read yet.

OVERRIDE_BOX = 50
BTFL_FIXED = (26, 6, 1)  # MSP_FC_VERSION counts the year from 2000
PARAMS = ("FS_THR_ENABLE", "THR_FAILSAFE")
# Read only: what ArduPlane / Rover does without a signal; Q_ENABLE = a plane that also hovers (it lands there instead).
ACTION_PARAMS = ("FS_LONG_ACTN", "FS_ACTION", "Q_ENABLE")

KEEPS_LAST = "Польотник не помітить втрату зв’язку: дрон виконуватиме останні команди"
WHY = {  # what happens, what to change in ≤ 26 characters (HardwareCheck.shortMax), the same as a sentence
    MSP_OVERRIDE: (
        KEEPS_LAST,
        "вимкніть MSP OVERRIDE",
        "Приберіть у Betaflight режим MSP OVERRIDE або оновіть Betaflight до 2026.6.1.",
    ),
    FS_THR: (
        KEEPS_LAST,
        "увімкніть FS_THR_ENABLE",
        "Поставте в польотнику параметр FS_THR_ENABLE = 1.",
    ),
    THR_FAILSAFE: (
        "Після втрати зв’язку літак не повернеться сам: стіки стануть у центр, газ — у нуль",
        "потрібно THR_FAILSAFE = 1",
        "Поставте в польотнику параметр THR_FAILSAFE = 1.",
    ),
}
UNKNOWN_LINE = {
    "key": "failsafe-unknown",
    "level": "warn",
    "text": "Невідомо, чи помітить польотник втрату зв’язку",
    "brief": "failsafe не перевірено",
    "todo": "Перевірте failsafe в налаштуваннях польотника.",
    "mayFly": True,
}


def line(verdict, asking: bool = False) -> dict:
    """The line of «Обладнання» and the flight bar (camera_agent.control_off): red with what happens and what to change,
    amber = not known, «unknown» while the controller is still being asked. ``mayFly``: the controls are on, a warning."""
    if verdict in WHY:
        text, brief, todo = WHY[verdict]
        return {
            "key": f"failsafe-{verdict}",
            "level": "bad",
            "text": text,
            "brief": brief,
            "todo": todo,
            "mayFly": True,
        }
    if verdict == OK:
        return {}
    return dict(UNKNOWN_LINE, level="unknown") if asking else dict(UNKNOWN_LINE)


def _version(text) -> tuple:
    try:
        return tuple(int(part) for part in str(text or "").split("."))
    except ValueError:
        return ()


def override_slots(payload: bytes) -> tuple[bool, bool]:
    """MSP_MODE_RANGES: (mode 50 has a range, also an always-on one; it is there without a range). The second is how a
    mode linked to another one looks (msp.c sends no link), or a slot left over: not known which."""
    ranged = bare = False
    for i in range(0, len(payload) - 3, 4):
        if payload[i] == OVERRIDE_BOX:
            if payload[i + 2] < payload[i + 3]:
                ranged = True
            else:
                bare = True
    return ranged, bare


def msp_failsafe(variant: str, version: str, ranges: bytes | None) -> str | None:
    """A controller read over MSP, for channels sent over MSP. ``ranges``: its MSP_MODE_RANGES answer."""
    if ranges is None:
        return None
    ranged, bare = override_slots(ranges)
    if not ranged and not bare:
        return OK
    if not variant:
        return None
    if variant == "INAV":
        return OK
    if variant != "BTFL":
        return UNKNOWN  # a firmware whose mode numbers and receiver code the station does not know
    if _version(version) >= BTFL_FIXED:
        return OK
    return MSP_OVERRIDE if ranged else UNKNOWN


def mavlink_failsafe(autopilot: str | None, params: dict) -> str | None:
    """A controller read over MAVLink. Which vehicle it is tells itself: a plane has no FS_THR_ENABLE, the others no
    THR_FAILSAFE. ArduSub has neither: it stays not known."""
    if not autopilot:
        return None
    if autopilot == "PX4":
        return OK
    if autopilot != "ARDUPILOTMEGA":
        return UNKNOWN
    if "THR_FAILSAFE" in params:
        return OK if params["THR_FAILSAFE"] == 1 else THR_FAILSAFE
    if "FS_THR_ENABLE" in params:
        return OK if params["FS_THR_ENABLE"] else FS_THR
    return None


# --- what it does then (owner 2026-12-24: said under «Без сигналу», plain words; not known = the general sentence) --------
# Read in the sources (2026-12-24): Betaflight 3.5.7 … 2025.12.2 and master, INAV 2.3 … 8.0.1 and master (MSP 75, the 8th
# byte, the same numbers all along); ArduCopter 4.0 … 4.5 and master, ArduPlane 4.3, 4.5, master, Rover 4.0, 4.5, master.
# Not said, for it depends on the moment: motors off when the throttle was at zero before (Betaflight, INAV), a mission that
# goes on (FS_OPTIONS and the like).
RETURN, LAND, MOTORS_OFF, STOP = "повернення додому", "посадка", "вимкнення моторів", "зупинка"
NOTHING = "у ньому вибрано нічого не робити"
GENERAL = "Спрацює захист польотника: те, що в ньому налаштовано."
NEEDS_GPS = "Для повернення додому потрібен GPS, його не видно."

MSP_ACTIONS = {0: LAND, 1: MOTORS_OFF, 2: RETURN}
COPTER_TYPES = ("QUADROTOR", "HEXAROTOR", "OCTOROTOR", "TRICOPTER", "HELICOPTER", "COAXIAL", "DODECAROTOR", "DECAROTOR")
ROVER_TYPES = ("GROUND_ROVER", "SURFACE_BOAT")
# FS_THR_ENABLE. 6 (a landing by the mission, or home) was not there in 4.0, which lands on it: not said. 7 in 4.0: lands too.
COPTER_ACTIONS = {1: RETURN, 2: RETURN, 3: LAND, 4: RETURN, 5: f"{RETURN} або {LAND}", 7: LAND}
PLANE_ACTIONS = {
    0: RETURN,  # «continue» is for the modes that fly by themselves; from the stick modes it goes home
    1: RETURN,
    2: "планування без газу",
    3: "парашут",
    4: "політ за місією",
    5: f"{LAND} або {RETURN}",
}
ROVER_ACTIONS = {0: NOTHING, 1: RETURN, 2: STOP, 3: RETURN, 4: f"{RETURN} або {STOP}", 5: MOTORS_OFF, 6: STOP}


def msp_action(variant: str, config: bytes | None) -> str:
    """MSP_FAILSAFE_CONFIG's answer in words; "" = not known."""
    if config is None or len(config) < 8 or variant not in ("BTFL", "INAV"):
        return ""
    if variant == "BTFL":
        return MSP_ACTIONS.get(config[7], "")
    names = {**MSP_ACTIONS, 3: NOTHING}
    said = names.get(config[7], "")
    if said and len(config) >= 20:  # INAV: nearer to home than this (cm) it may do something else
        near = int.from_bytes(config[17:19], "little")
        other = names.get(config[19], "")
        if near and not other:
            return ""
        if near and other != said:
            return f"{said}, а ближче {near / 100:g} м від дому — {other}".replace(".", ",")
    return said


def mavlink_action(autopilot: str | None, vehicle: str | None, params: dict) -> str:
    """ArduPilot's parameters in words; "" = not known. PX4's are not read. Only where the controller notices the loss."""
    if autopilot != "ARDUPILOTMEGA" or mavlink_failsafe(autopilot, params) != OK:
        return ""
    if vehicle in COPTER_TYPES:
        return COPTER_ACTIONS.get(params.get("FS_THR_ENABLE"), "")
    if vehicle in ROVER_TYPES:
        return ROVER_ACTIONS.get(params.get("FS_ACTION"), "")
    if vehicle == "FIXED_WING" and params.get("Q_ENABLE") == 0:
        # One that also hovers says FIXED_WING too, and in its hover modes it lands: what it does depends on the mode.
        return PLANE_ACTIONS.get(params.get("FS_LONG_ACTN"), "")
    return ""


def sentence(action: str, gps_present=None) -> str:
    """Under «Без сигналу»: what this controller does. gps_present False = the controller itself says it has no GPS."""
    if not action:
        return GENERAL
    said = f"Спрацює захист польотника: {action}."
    return f"{said} {NEEDS_GPS}" if RETURN in action and gps_present is False else said
