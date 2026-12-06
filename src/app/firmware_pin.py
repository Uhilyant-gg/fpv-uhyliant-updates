"""The one camera firmware build the station installs (owner, 2026-12-06: «оберемо версію, яка нам підходе і будемо
її ставити, якщо буде потрібна новіша версія, тоді проженемо її в тестах і оновимо програму»).

Per chip: the exact OpenIPC release, its file and the SHA-256 GitHub gave for it when it was pinned. The station
never takes the newest build from OpenIPC's catalog for a pinned chip: a newer one is only noted. The file still comes
from OpenIPC's own release (never from our installer or servers) and is refused when its SHA-256 differs.

Moving to a newer build = a code change here after the virtual camera e2e and a test day on the real camera,
released with the station.
"""

from __future__ import annotations

import re

PINNED = {
    # The owner's SSC30KQ came back from «Прошивка з нуля» with it (2026-12-06): OpenIPC 2.6.12.05-lite, Majestic Lite.
    "ssc30kq": {
        "platform": "ssc30kq",
        "sensor": "*",
        "variant": "lite",
        "channel": "pinned",
        "build": "nightly-20261205-2ec49d0",
        "version": "2.6.12.05",
        "url": "https://github.com/OpenIPC/firmware/releases/download/nightly-20261205-2ec49d0/"
        "openipc.ssc30kq-nor-lite-split.tgz",
        "sha256": "c8a047adf3a686f311c4ade1b5d4fee36978867e6d364eb5a274914809cc25df",
        "size": 8055478,
    },
}
VARIANTS = ("lite", "ultimate", "neo", "fpv")


def pinned(platform) -> dict | None:
    """The pinned build of this chip (a copy), or None when the station has none for it."""
    pin = PINNED.get(str(platform or "").strip().lower())
    return dict(pin) if pin else None


def label(pin: dict) -> str:
    return f"{pin['version']}-{pin['variant']}"


def apply(catalog) -> tuple[list, dict]:
    """The catalog the station may install from: a pinned chip's entries are replaced by its pinned build.
    Also returns {chip: build} for chips whose catalog had another build (only noted, never installed)."""
    newer = {}
    out = []
    for item in catalog or []:
        chip = str(item.get("platform") or "").lower()
        if chip in PINNED:
            if item.get("build") and item.get("build") != PINNED[chip]["build"]:
                newer[chip] = item.get("build")
            continue
        out.append(item)
    out.extend(dict(pin) for pin in PINNED.values())
    return out, newer


def matches(firmware, pin: dict) -> bool | None:
    """Whether a camera's firmware text is the pinned build: True / False, or None when there is nothing to read."""
    text = str(firmware or "").strip().lower()
    if not text:
        return None
    version = re.escape(pin["version"])
    if not (re.search(rf"(?<![\d.]){version}(?![\d])", text) or pin["build"].lower() in text):
        return False
    other = [v for v in VARIANTS if v != pin["variant"] and re.search(rf"\b{v}\b", text)]
    return not other
