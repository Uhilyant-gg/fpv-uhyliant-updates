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
# Our own firmware (fpv-uhyliant-firmware, docs/OWN_FIRMWARE_PLAN_UA.md) per chip, from that repository's Releases;
# accepted next to the official pin (owner, 2026-12-06: the choice «Наша / Офіційна» is only for comparing them).
OWN = {
    # v0.2.7 (2026-12-08): v0.2.6 + the camera's cable moved to another router without a power cycle: uhwg watch sees
    # the cable come back, asks DHCP again, publishes the new address in uh-meet at once (firmware #16).
    # v0.2.6 (2026-12-08): v0.2.5 + uhwg finds the PC again within 10 s after it changed network (heartbeat, firmware
    # #14) + IPv6 on the camera (kernel module, Waybeam's video to udp://[v6]:port, firmware #15).
    # v0.2.5 «Uhiles» (2026-12-08): v0.2.4 under our firmware's name (owner: «Uhiles»: os-release NAME/PRETTY_NAME,
    # login banner, package uhiles.<chip>-nor-split.tgz; BUILD_OPTION uhyliant and UHYLIANT_VERSION kept). v0.2.4 =
    # v0.2.0 (IR-cut through the agent, picture-in-picture with a USB camera, WireGuard) + a log kept over a restart
    # (pstore/ramoops), a watchdog (v0.2.1) + AE anti-flicker at 50 Hz (GET /api/v1/flicker?hz=off|50|60 on the
    # camera, v0.2.2) + intra refresh in place of a full frame every second (resilience «uhyliant», v0.2.3) + the
    # uh-meet rendezvous in uhwg and the agent of 952ce42 (protocol v5: the flight controller's data through the
    # agent); a test image, NOT verified on a real camera yet (test day).
    "ssc30kq": {
        "platform": "ssc30kq",
        "sensor": "imx335",
        "variant": "uhyliant",
        "channel": "pinned",
        "build": "v0.2.7",
        "version": "0.2.7-96c7973",
        "url": "https://github.com/Uhilyant-gg/fpv-uhyliant-firmware/releases/download/v0.2.7/"
        "uhiles.ssc30kq-nor-split.tgz",
        "sha256": "7cfa00dbc3b29275b2d4d8ae71a413ae444de4423e8deeafc809e116d76f3691",
        "size": 6979060,
    },
}
OWN_RELEASES = "/Uhilyant-gg/fpv-uhyliant-firmware/releases/download/"
# What the operator sees for our image (owner, 2026-12-08: «Uhiles»); the camera still marks it BUILD_OPTION=uhyliant.
OWN_NAME = "Uhiles"
VARIANTS = ("lite", "ultimate", "neo", "fpv")
# The virtual camera's own test firmware (tools/virtual_camera): accepted only from a camera that answers as virtual.
# Like the owner's camera, a Lite build (2026-12-07).
VIRTUAL = {"version": "2.6.virtual", "variant": "lite", "build": "virtual-ssc30kq-lite"}
# The virtual camera's image of ours (tools/virtual_camera, «our firmware» mode): only from a virtual camera too.
VIRTUAL_OWN = {"version": "0.1-virtual"}
# Saved in «Підготовка» (prepared["fw"]): a station with another pin checks every camera again.
TAG = ",".join(sorted(f"{chip}:{pin['version']}-{pin['variant']}" for chip, pin in [*PINNED.items(), *OWN.items()]))
RELEASE_COMMAND = "cat /etc/os-release 2>/dev/null"


def pinned(platform) -> dict | None:
    """The pinned build of this chip (a copy), or None when the station has none for it."""
    pin = PINNED.get(str(platform or "").strip().lower())
    return dict(pin) if pin else None


def own(platform) -> dict | None:
    """Our pinned image of this chip (a copy), or None."""
    pin = OWN.get(str(platform or "").strip().lower())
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


def parse_release(text) -> dict:
    """/etc/os-release as {KEY: value} (quotes removed)."""
    out = {}
    for line in str(text or "").splitlines():
        key, sep, value = line.strip().partition("=")
        if sep and key:
            out[key.strip().upper()] = value.strip().strip('"').strip("'")
    return out


def release_ok(text, virtual=False) -> bool:
    """Whether the camera's /etc/os-release is a build the station accepts (owner, 2026-12-06: «завжди ставиться наша
    перевірена версія, інші не приймаються»): a pinned build, or the virtual camera's own build when it is one."""
    values = parse_release(text)
    if not values:
        return False
    if values.get("BUILD_OPTION", "").lower() == "uhyliant":
        # Ours: the exact version of a pinned image of ours (its os-release names it, UHYLIANT_VERSION).
        own = list(OWN.values()) + ([VIRTUAL_OWN] if virtual else [])
        return any(values.get("UHYLIANT_VERSION") == pin["version"] for pin in own)
    option = values.get("BUILD_OPTION", "").lower()
    every = " ".join(values.get(k, "") for k in ("OPENIPC_VERSION", "BUILD_ID", "GITHUB_VERSION")).lower()
    builds = list(PINNED.values()) + ([VIRTUAL] if virtual else [])
    for pin in builds:
        if option and option != pin["variant"]:
            continue
        if matches(every, pin):
            return True
    return False


def _numbers(version) -> tuple | None:
    """The leading «1.2.3» of a version text as numbers (``0.2.0-a1261e7`` → (0, 2, 0)), or None."""
    found = re.match(r"\s*v?(\d+(?:\.\d+)*)", str(version or ""))
    return tuple(int(x) for x in found.group(1).split(".")) if found else None


def update_for(text, virtual=False) -> dict | None:
    """A camera on an OLDER build of a family the station pins (owner, 2026-12-07 «Б»: it stays on the home screen with
    «Є нова прошивка · Оновити»): {family: "uhyliant" (ours) / "official", from, to, label}; None for the pinned build
    itself, a foreign or unknown build, or a NEWER one (those keep «Пристрої» → «Додати»)."""
    values = parse_release(text)
    if not values or release_ok(text, virtual=virtual):
        return None
    option = values.get("BUILD_OPTION", "").lower()
    if option == "uhyliant":
        family, version = "uhyliant", values.get("UHYLIANT_VERSION", "")
        pins = ([VIRTUAL_OWN] if virtual else []) + list(OWN.values())
    else:
        family, version = "official", values.get("OPENIPC_VERSION", "")
        pins = [p for p in ([VIRTUAL] if virtual else []) + list(PINNED.values()) if option == p["variant"]]
    have = _numbers(version)
    for pin in pins:
        want = _numbers(pin["version"])
        if have is None or want is None:
            continue
        if have < want:
            name = OWN_NAME + " v" + ".".join(map(str, want)) if family == "uhyliant" else label(pin)
            return {"family": family, "from": version, "to": pin["version"], "label": name}
        return None  # the first pin of the family decides: the same or a newer build is not an update
    return None
