"""Uhiles, our own camera firmware (docs/OWN_FIRMWARE_PLAN_UA.md): the only firmware the station puts on a camera and
works with (owner, 2026-12-08: «залиш тільки нашу»). A camera with any other firmware is flashed with it in
«Додавання камери» (camera_add).

Our image takes no password at all: before flashing it the station writes into the camera's U-Boot environment its
own public SSH key (``uh_keys``) and the camera's id (``uh_id``); the camera's first start moves them into place and
deletes them from the environment (S02uhfirstboot in fpv-uhyliant-firmware).
"""

from __future__ import annotations

import re

import firmware_pin
import station_ssh_key

OURS = "uhyliant"
_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")


def pinned(platform) -> dict | None:
    """Our pinned image for this chip (firmware_pin.OWN; from fpv-uhyliant-firmware's Releases, by SHA-256)."""
    return firmware_pin.own(platform)


def is_ours(release: dict) -> bool:
    """/etc/os-release (firmware_pin.parse_release) of our image: BUILD_OPTION=uhyliant and our version line."""
    return str(release.get("BUILD_OPTION", "")).lower() == OURS and bool(release.get("UHYLIANT_VERSION"))


def env_command(public_keys, device_id: str, sensor: str | None = None) -> str:
    """Camera command (run on the old firmware just before sysupgrade): the boot environment our image reads at its
    first start. sensor: also the driver it starts (camera_sensor.to_correct), "" clears it. Raises ValueError
    for a key, id or sensor that could break the command."""
    keys = station_ssh_key.env_keys(public_keys)
    if not _ID.fullmatch(str(device_id or "")):
        raise ValueError("bad device id")
    if sensor and not sensor.isalnum():
        raise ValueError("bad sensor")
    also = ""
    if sensor:
        also = f' && fw_setenv sensor {sensor} && [ "$(fw_printenv -n sensor)" = {sensor} ]'
    elif sensor is not None:
        also = ' && fw_setenv sensor && [ -z "$(fw_printenv -n sensor 2>/dev/null)" ]'
    return (
        f"fw_setenv uh_keys '{keys}' && fw_setenv uh_id '{device_id}'"
        f" && [ \"$(fw_printenv -n uh_keys)\" = '{keys}' ]"
        + also
    )
