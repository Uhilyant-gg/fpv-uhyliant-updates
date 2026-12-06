"""Our own camera firmware (docs/OWN_FIRMWARE_PLAN_UA.md) next to the official OpenIPC one.

Owner, 2026-12-06: «вибір додаємо тимчасово, лише для порівняння» — one station-wide setting, «Офіційна» by default,
never switched by the station itself. Both pinned builds are accepted on the home screen; the setting only decides
what «Додати» / «Перепрошити» installs.

Our image takes no password at all: before flashing it the station writes into the camera's U-Boot environment its
own public SSH key (``uh_keys``) and the camera's id (``uh_id``); the camera's first start moves them into place and
deletes them from the environment (S02uhfirstboot in fpv-uhyliant-firmware).
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from PySide6.QtCore import Property, QObject, Signal, Slot

import firmware_pin
import station_ssh_key

OFFICIAL, OURS = "official", "uhyliant"
CHOICES = (OFFICIAL, OURS)
DEFAULT = OFFICIAL
LABELS = {OFFICIAL: "Офіційна OpenIPC", OURS: "Наша прошивка"}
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


def load(path: Path) -> str:
    try:
        value = json.loads(Path(path).read_text(encoding="utf-8")).get("firmware")
    except (OSError, ValueError, AttributeError):
        return DEFAULT
    return value if value in CHOICES else DEFAULT


def save(path: Path, choice: str) -> None:
    if choice not in CHOICES:
        raise ValueError("firmware-choice-invalid")
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps({"firmware": choice}), encoding="utf-8")
    tmp.replace(path)


class FirmwareChoice(QObject):
    """The station-wide setting (QML: firmwareChoice.choice / setChoice / label / oursReady)."""

    changed = Signal()

    def __init__(self, path: Path):
        super().__init__()
        self._path = Path(path)
        self._choice = load(self._path)

    @Property(str, notify=changed)
    def choice(self) -> str:
        return self._choice

    @Property(str, notify=changed)
    def label(self) -> str:
        return LABELS[self._choice]

    @Property(bool, constant=True)
    def oursReady(self) -> bool:
        """Whether a pinned image of ours exists (else «Наша» cannot be installed yet)."""
        return bool(firmware_pin.OWN)

    @Slot(str, result=bool)
    def setChoice(self, choice: str) -> bool:
        if choice not in CHOICES:
            return False
        if choice != self._choice:
            self._choice = choice
            try:
                save(self._path, choice)
            except OSError:
                pass  # this run still uses it
            self.changed.emit()
        return True

    def installs_ours(self, platform) -> bool:
        """What «Додати» / «Перепрошити» puts on a camera of this chip: ours only when chosen and pinned for it."""
        return self._choice == OURS and pinned(platform) is not None
