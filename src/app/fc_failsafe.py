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
# What a vehicle does without a signal. Not asked any more (owner 2026-12-25: it is not named), kept in the list of
# parameters for its order is what the station and the camera's agent agree on.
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
    "brief": "перевірте фейлсейв дрона",
    "todo": "Перевірте фейлсейв дрона в налаштуваннях польотника.",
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


# Under «Без сигналу», the same for every controller (owner 2026-12-25). What it is set to do is not named: «Land» of
# Betaflight is no landing, it levels and holds a set throttle, and the owner's drone climbs on it.
DOES = "Спрацює фейлсейв дрона."
