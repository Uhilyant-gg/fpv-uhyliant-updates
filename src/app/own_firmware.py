"""Our own camera firmware (docs/OWN_FIRMWARE_PLAN_UA.md) next to the official OpenIPC one.

Owner, 2026-12-06: «вибір додаємо тимчасово, лише для порівняння»; 2026-12-07: the choice is asked in «Додавання
камери» every time a camera is flashed from scratch (camera_add), nothing remembered, no station-wide setting and no
«Перепрошити» on the camera's ⚙ (another firmware = delete the camera and add it again). Both pinned builds are
accepted on the home screen.

Our image takes no password at all: before flashing it the station writes into the camera's U-Boot environment its
own public SSH key (``uh_keys``) and the camera's id (``uh_id``); the camera's first start moves them into place and
deletes them from the environment (S02uhfirstboot in fpv-uhyliant-firmware).
"""

from __future__ import annotations

import re

import firmware_pin
import station_ssh_key

OFFICIAL, OURS = "official", "uhyliant"
CHOICES = (OFFICIAL, OURS)
LABELS = {OFFICIAL: "Офіційна OpenIPC", OURS: "Uhiles (тестова)"}
_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")


def pinned(platform) -> dict | None:
    """Our pinned image for this chip (firmware_pin.OWN; from fpv-uhyliant-firmware's Releases, by SHA-256)."""
    return firmware_pin.own(platform)


def is_ours(release: dict) -> bool:
    """/etc/os-release (firmware_pin.parse_release) of our image: BUILD_OPTION=uhyliant and our version line."""
    return str(release.get("BUILD_OPTION", "")).lower() == OURS and bool(release.get("UHYLIANT_VERSION"))


def env_command(public_keys, device_id: str) -> str:
    """Camera command (run on the old firmware just before sysupgrade): the boot environment our image reads at its
    first start. Raises ValueError for a key or id that could break the command."""
    keys = station_ssh_key.env_keys(public_keys)
    if not _ID.fullmatch(str(device_id or "")):
        raise ValueError("bad device id")
    return (
        f"fw_setenv uh_keys '{keys}' && fw_setenv uh_id '{device_id}'"
        f" && [ \"$(fw_printenv -n uh_keys)\" = '{keys}' ]"
    )
