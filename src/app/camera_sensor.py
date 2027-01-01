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


def _named(text):
    """COMMAND's answer → (U-Boot's setting as it is written, the sensors of the loaded drivers)."""
    named = re.findall(r"(?m)^(env|driver) (\S+)", str(text or ""))
    drivers = dict.fromkeys(filter(None, (plain(name) for kind, name in named if kind == "driver")))
    return next((name for kind, name in named if kind == "env"), ""), list(drivers)


def of(text) -> str:
    """COMMAND's answer → the sensor the camera works with, "" when nothing names one."""
    setting, drivers = _named(text)
    setting = plain(setting)
    if not drivers:
        return setting
    if len(drivers) > 1 and setting:
        if setting in drivers:
            return setting
        return next(name for name in drivers if name != SENSOR)  # a third name chooses none: ours is not proven
    return SENSOR if SENSOR in drivers else drivers[0]


def found(text) -> str:
    """COMMAND's answer for a person: one name, or everything when the setting names none of several drivers."""
    setting, drivers = _named(text)
    setting = plain(setting)
    if len(drivers) > 1 and setting and setting not in drivers:
        return f"{setting.upper()} у налаштуваннях, драйвери {', '.join(drivers).upper()}"
    return of(text).upper()


def to_correct(text) -> str | None:
    """U-Boot's setting when it is not the bare name of our sensor, which the camera works with; None = nothing to do.
    Uhiles starts the driver this setting names, and knows only the bare name: with «imx307», «imx335_mipi» or «auto»
    an IMX335 is left without video. Where nothing names the sensor, its word is left as it is, never cleared: with an
    empty one the loader runs `ipcinfo -s`, which hung the real camera (see COMMAND). Without a picture a camera is
    still reached over the network, a hung one only with the programmer."""
    setting, _ = _named(text)
    return setting if of(text) == SENSOR and setting != SENSOR else None
