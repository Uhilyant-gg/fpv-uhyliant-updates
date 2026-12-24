"""Other drones the virtual camera plays (owner plan 2026-12-17, the universality rule in DEVELOPMENT_GUIDE.md: «все має
працювати на будь якому дроні з будь якою конфігурацією»). The bench drone is the full e2e (e2e.py); each profile here
is another drone the station must detect and adapt to on its own: what hangs on the camera's UARTs and USB.

A profile changes only the hardware around the camera; it takes effect at the camera's next power-on (its own flight
controller scan, S00uhfc, runs then), so `drone_e2e.py` sets it before the factory reset.
"""

from __future__ import annotations

# mavlink: ArduCopter on ttyS2 (115200); betaflight: an MSP flight controller on ttyS3 (57600), its identity, or None;
# crsf: its receiver input on ttyS4; usb: what is plugged into the camera's USB ("" = no camera 2).
BENCH_BETAFLIGHT = {"variant": "BTFL", "version": (4, 5, 1), "api": (1, 46), "board": "S7X2"}
# "shows": what the station must SHOW and WARN ABOUT for this drone (drone_e2e.station_view; audit 2.1.48, U6 and U7:
# a warning this controller gives no data for is said so, never offered in silence): "fc" — the controller's line
# ("" = «не знайдено», with the reason), "cells" — where the battery's cell count comes from ("fc" / "" = no voltage),
# "cannot" — the warning switches the station must mark «не спрацює» (the virtual MSP controllers answer only who
# they are: no voltage, no flight mode, no position).
# "control": what the controls and ARM must do on this drone (drone_e2e.run_control); None = nothing asserted. So far
# "failsafe": fc_failsafe's answer to «would it notice that the control frames stopped».
MODES = bytes((0, 0, 32, 48, 50, 3, 32, 48))  # MSP_MODE_RANGES: ARM on AUX1, MSP (RC) OVERRIDE on AUX4
NO_DATA = ["showCellVoltage", "showFailsafe", "showFarFromHome"]
PROFILES: dict[str, dict] = {
    "bench": {
        "text": "стенд власника: ArduPilot (MAVLink) + тихий Betaflight 4.5.1, без камери 2",
        "mavlink": True,
        "betaflight": BENCH_BETAFLIGHT,
        "crsf": False,
        "usb": "",
    },
    "no-fc": {
        "text": "без польотника й без камери 2 (лише відео)",
        "mavlink": False,
        "betaflight": None,
        "crsf": False,
        "usb": "",
        "shows": {"fc": "", "cells": "", "cannot": []},
        "control": None,
    },
    "ardupilot": {
        "text": "лише ArduPilot (MAVLink на ttyS2), без камери 2",
        "mavlink": True,
        "betaflight": None,
        "crsf": False,
        "usb": "",
        "params": {"FS_THR_ENABLE": 0.0},
        "shows": {"fc": "ArduPilot", "cells": "fc", "cannot": []},
        "control": {"failsafe": "fs-thr"},
    },
    "betaflight-old-uvc": {
        "text": "старіший Betaflight 4.3.2 (MSP API 1.44) з приймачем CRSF, USB-камера 2",
        "mavlink": False,
        "betaflight": {"variant": "BTFL", "version": (4, 3, 2), "api": (1, 44), "board": "MTKS", "ranges": MODES},
        "crsf": True,
        "usb": "yuyv",
        "shows": {"fc": "Betaflight 4.3.2", "cells": "", "cannot": NO_DATA},
        "control": {"failsafe": "msp-override"},
    },
    "inav": {
        "text": "INAV 7.1 (MSP) без приймача на камері, камера 2 лише з MJPG (тепловізор)",
        "mavlink": False,
        "betaflight": {"variant": "INAV", "version": (7, 1, 0), "api": (2, 5), "board": "SPRF", "ranges": MODES},
        "crsf": False,
        "usb": "mjpg",
        "shows": {"fc": "INAV 7.1.0", "cells": "", "cannot": NO_DATA},
        "control": {"failsafe": "ok"},
    },
}
# What CI runs besides the bench drone's full e2e: every push to main all of them, a pull request one (drone_e2e.py).
OTHER = [name for name in PROFILES if name != "bench"]


def apply(camera, name: str) -> str:
    """Put the virtual camera's hardware into this profile (from the next power-on); the answer as text."""
    profile = PROFILES.get(name)
    if profile is None:
        return "Профілі: " + ", ".join(PROFILES)
    camera.fc.plugged = profile["mavlink"]
    camera.fc.params = dict(profile.get("params") or {"FS_THR_ENABLE": 1.0})
    camera.fc.line.set_baud(115200)
    bf = profile["betaflight"]
    camera.betaflight.plugged = bf is not None
    camera.betaflight.identify(**(bf or BENCH_BETAFLIGHT))
    camera.betaflight.line.set_baud(57600)
    camera.crsf.on = profile["crsf"]
    camera.usb_camera = profile["usb"]
    camera.drone = name
    return f"Дрон «{name}»: {profile['text']} (діє з наступного ввімкнення)."


def pick_for_pr(number: int | str) -> str:
    """The one profile a pull request runs: in turn by its number, so every change passes at least one other drone and
    over a few PRs all of them run (a push to main runs all)."""
    try:
        n = int(number)
    except (TypeError, ValueError):
        n = 0
    return OTHER[n % len(OTHER)]
