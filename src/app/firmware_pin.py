"""The one camera firmware build the station installs: Uhiles, our own (owner, 2026-12-06: «оберемо версію, яка нам
підходе і будемо її ставити»; 2026-12-08: only Uhiles, the official OpenIPC firmware is no longer a working firmware,
only something a camera may run before the station flashes Uhiles onto it).

Per chip: the exact release of fpv-uhyliant-firmware, its file and its SHA-256; the file is refused when its SHA-256
differs. Moving to a newer build = a code change here after the virtual camera e2e and a test day on the real camera,
released with the station.
"""

from __future__ import annotations

import re

# Our own firmware (fpv-uhyliant-firmware, docs/OWN_FIRMWARE_PLAN_UA.md) per chip, from that repository's Releases.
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
# The virtual camera's image of ours (tools/virtual_camera, «our firmware» mode): only from a virtual camera too.
VIRTUAL_OWN = {"version": "0.1-virtual"}
# Saved in «Підготовка» (prepared["fw"]): a station with another pin checks every camera again.
TAG = ",".join(sorted(f"{chip}:{pin['version']}-{pin['variant']}" for chip, pin in OWN.items()))
RELEASE_COMMAND = "cat /etc/os-release 2>/dev/null"


def own(platform) -> dict | None:
    """Our pinned image of this chip (a copy), or None."""
    pin = OWN.get(str(platform or "").strip().lower())
    return dict(pin) if pin else None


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
    перевірена версія, інші не приймаються»): the exact version of a pinned image of ours (UHYLIANT_VERSION), or the
    virtual camera's own one when it is one. Anything else (the official OpenIPC firmware too) is flashed with Uhiles."""
    values = parse_release(text)
    if values.get("BUILD_OPTION", "").lower() != "uhyliant":
        return False
    own = list(OWN.values()) + ([VIRTUAL_OWN] if virtual else [])
    return any(values.get("UHYLIANT_VERSION") == pin["version"] for pin in own)


def _numbers(version) -> tuple | None:
    """The leading «1.2.3» of a version text as numbers (``0.2.0-a1261e7`` → (0, 2, 0)), or None."""
    found = re.match(r"\s*v?(\d+(?:\.\d+)*)", str(version or ""))
    return tuple(int(x) for x in found.group(1).split(".")) if found else None


def update_for(text, virtual=False) -> dict | None:
    """A camera on an OLDER Uhiles than the pinned one (owner, 2026-12-07 «Б»: it stays on the home screen with «Є нова
    прошивка · Оновити»): {family: "uhyliant", from, to, label}; None for the pinned build itself, another firmware or
    a NEWER Uhiles (those keep «Пристрої» → «Додати»)."""
    values = parse_release(text)
    if values.get("BUILD_OPTION", "").lower() != "uhyliant" or release_ok(text, virtual=virtual):
        return None
    version = values.get("UHYLIANT_VERSION", "")
    have = _numbers(version)
    for pin in ([VIRTUAL_OWN] if virtual else []) + list(OWN.values()):
        want = _numbers(pin["version"])
        if have is None or want is None:
            continue
        if have < want:
            name = OWN_NAME + " v" + ".".join(map(str, want))
            return {"family": "uhyliant", "from": version, "to": pin["version"], "label": name}
        return None  # the first pin decides: the same or a newer build is not an update
    return None
