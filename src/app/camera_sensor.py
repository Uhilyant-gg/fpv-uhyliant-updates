"""Which camera sensor Uhiles is built for, and which one a camera has: one rule for every path (the search, adding, the
network, the adapter, the programmer).

The running driver is the proof. U-Boot's own setting may be left from another sensor: it counts only when no driver
names one, or to choose between several drivers that are loaded together."""

from __future__ import annotations

import re

SENSOR = "imx335"
# A sensor's name is letters with at least two digits, anywhere: imx415, gc4653, os04a10, jxf37. «auto» is none.
NAME = re.compile(r"(?=(?:[a-z]*\d){2})[a-z][a-z0-9]*")
# Asked on a running camera: U-Boot's setting and the driver that runs («sensor_imx335_mipi»). Never
# `ipcinfo --short-sensor`: it probes the sensor itself and hung the real camera (2026-12-08, 2026-12-09).
COMMAND = (
    'echo "env $(fw_printenv -n sensor 2>/dev/null)"; '
    "sed -n 's/^sensor_\\([a-z0-9]*\\)_.*/driver \\1/p' /proc/modules 2>/dev/null; true"
)


def plain(text) -> str:
    """The sensor's bare name: «IMX335_mipi» → «imx335»; "" for nothing, «auto» and other words that name none."""
    found = NAME.match(str(text or "").strip().lower())
    if not found:
        return ""
    return SENSOR if found[0].startswith(SENSOR) else found[0]


def other(text) -> str:
    """The sensor named here when it is not ours, else "": nothing or «auto» proves nothing."""
    name = plain(text)
    return name if name != SENSOR else ""


def of(text) -> str:
    """COMMAND's answer → the sensor the camera works with, "" when nothing names one."""
    named = re.findall(r"(?m)^(env|driver) (\S+)", str(text or ""))
    setting = next((plain(name) for kind, name in named if kind == "env"), "")
    drivers = list(filter(None, (plain(name) for kind, name in named if kind == "driver")))
    if not drivers:
        return setting
    if len(set(drivers)) > 1 and (setting in drivers or (SENSOR in drivers and setting)):
        return setting
    return SENSOR if SENSOR in drivers else drivers[0]
