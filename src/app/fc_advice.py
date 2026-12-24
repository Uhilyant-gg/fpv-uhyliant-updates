"""What to do when a flight controller is set up in a way the camera does not handle yet (audit 2.1.48, U14, U15).

The station cannot change these settings itself, so it says plainly which one and to what: one message, with the step.
Each fact about the camera's program here is checked against its source by test_fc_advice.py; when the camera learns
the case (scans more speeds, sends to the controller's own system number), the test fails and the advice goes.
"""

from __future__ import annotations

from typing import Any, Mapping

# The speeds the camera's own search tries on every port (src/agent/uhagent.c, sc_speeds).
AGENT_SCAN_SPEEDS = (115200, 57600, 420000, 230400, 416666, 38400, 19200, 9600)
CRSF_SPEEDS = (420000, 416666)  # a receiver's, not a telemetry port's
# The MAVLink system number the camera sends the controls to (uhagent.c, write_mavlink: «target system 1»).
AGENT_MAV_SYSTEM = 1
# Heartbeats for this long and nothing else: the controller is not asked to send its data and sends none by itself.
QUIET_AFTER_S = 8.0


QUIET_ADVICE = (
    "ArduPilot: для порту, де камера, поставте SRn_EXT_STAT, SRn_POSITION, SRn_EXTRA1, SRn_EXTRA2 і SRn_RC_CHAN = 2 "
    "(n — номер порту телеметрії) у польотнику (подіє після його наступного ввімкнення); тоді з’являться батарея, висота, GPS."
)


def unknown_stream(ports) -> str:
    """Bytes come on these camera ports and no flight controller was recognised in them: most often the port of
    the controller runs at a speed the camera does not try (460800, 921600), or carries another protocol."""
    names = ", ".join(str(p).replace("/dev/", "") for p in ports or ())
    tried = max(s for s in AGENT_SCAN_SPEEDS if s not in CRSF_SPEEDS)
    return (
        f"на {names} невідомий потік, а камера його не розпізнала. Вона перевіряє швидкості до {tried}: якщо порт "
        "польотника швидший (460800 чи 921600), поставте на ньому 115200 (Betaflight, INAV: «Порти» → MSP) або 57600 "
        "(ArduPilot: SERIALn_BAUD = 57), збережіть; зміна подіє після наступного ввімкнення камери"
    )


def system_id(telemetry: Mapping[str, Any] | None) -> int:
    link = (telemetry or {}).get("link")
    value = link.get("systemId") if isinstance(link, Mapping) else None
    return int(value) if isinstance(value, int) and not isinstance(value, bool) and value > 0 else 0


def mavlink_control_hint(telemetry: Mapping[str, Any] | None) -> str:
    """Why a MAVLink controller (ArduPilot, PX4) does not take the station's controls, and what to set."""
    seen = system_id(telemetry)
    if seen and seen != AGENT_MAV_SYSTEM:
        return (
            f"Польотник має номер системи {seen}, а камера надсилає керування лише номеру {AGENT_MAV_SYSTEM}. "
            f"Поставте в польотнику SYSID_THISMAV = {AGENT_MAV_SYSTEM} (PX4: MAV_SYS_ID); подіє після наступного ввімкнення польотника."
        )
    return "ArduPilot: перевірте SYSID_MYGCS = 255 і що RC_OVERRIDE_TIME не 0."


def quiet_controller(telemetry: Mapping[str, Any] | None) -> str:
    """A MAVLink controller that is there (heartbeats) and sends no data: what to switch on in it. "" otherwise."""
    link = (telemetry or {}).get("link")
    if not isinstance(link, Mapping) or (telemetry or {}).get("connected") is not True:
        return ""
    if link.get("onlyHeartbeat") is not True:
        return ""
    return QUIET_ADVICE
