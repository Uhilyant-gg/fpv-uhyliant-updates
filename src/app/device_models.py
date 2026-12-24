"""The kinds of devices the station can meet: a camera (camera_models) and, known but not supported yet, a Raspberry Pi.

A kind says how our software gets onto the device and where its parts are, so nothing written for a camera (flashing,
preparing, recovery: a flash image, U-Boot, sysupgrade, Waybeam) can run on another device. A Raspberry Pi is
recognised and named, and nothing is written to it (docs/ADD_CAMERA_UA.md, part 2).

The Pi models and their video encoders are from Raspberry Pi's own documentation (the links in that file), not from a
board; a model whose encoder it does not state is not listed, it is still recognised as a Raspberry Pi.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

CAMERA, RASPBERRY_PI = "camera", "raspberry-pi"
IMAGE, PACKAGE = "flash-image", "package"


@dataclass(frozen=True)
class Kind:
    id: str
    name: str
    delivery: str  # IMAGE: our whole firmware into its flash; PACKAGE: a package on the system it already has
    archs: tuple[str, ...]  # the agent's builds (tools/build_agent.py)
    supported: bool
    agent: str = ""  # "" = not decided or not built yet
    video: str = ""  # its video program…
    video_settings: str = ""  # …and that program's settings
    serial: tuple[str, ...] = ()  # where the flight controller's ports are looked for


KINDS = {
    k.id: k
    for k in (
        Kind(
            CAMERA,
            "Камера",
            IMAGE,
            ("arm",),
            True,
            agent="/usr/bin/uhagent",
            video="waybeam",
            video_settings="/etc/waybeam.json",
            serial=("/dev/ttyS*",),
        ),
        Kind(
            RASPBERRY_PI,
            "Raspberry Pi",
            PACKAGE,
            ("arm64",),
            False,
            serial=("/dev/ttyAMA*", "/dev/ttyS*", "/dev/ttyUSB*", "/dev/ttyACM*"),
        ),
    )
}


@dataclass(frozen=True)
class Pi:
    model: str  # as /proc/device-tree/model begins
    soc: str
    h264: str  # "1920x1080@30" = what its hardware encoder is stated for; "" = none, the processor encodes


# None of them encodes H.265 in hardware (Pi 4 and 5 only decode it).
PI_MODELS = (
    Pi("Raspberry Pi Zero 2 W", "BCM2710A1", "1920x1080@30"),
    Pi("Raspberry Pi 4 Model B", "BCM2711", "1920x1080@30"),
    Pi("Raspberry Pi Compute Module 4", "BCM2711", "1920x1080@30"),
    Pi("Raspberry Pi 5 Model B", "BCM2712", ""),
    Pi("Raspberry Pi Compute Module 5", "BCM2712", ""),
)

# The network cards registered to Raspberry Pi (IEEE's list; the 24-bit ones).
PI_MACS = ("28:cd:c1", "2c:cf:67", "88:a2:9e", "b8:27:eb", "d8:3a:dd", "dc:a6:32", "e4:5f:01")

# What board this is, from its kernel (read-only). A camera answers its own board's name or nothing.
MODEL_COMMAND = "tr -d '\\000' </proc/device-tree/model 2>/dev/null; true"


def kind_of_model(text) -> str:
    """The kind of device by MODEL_COMMAND's answer; "" = it is no device we know by it (a camera too)."""
    return RASPBERRY_PI if str(text or "").strip().lower().startswith("raspberry pi") else ""


def pi_name(text) -> str:
    """«Raspberry Pi 5 Model B» out of «Raspberry Pi 5 Model B Rev 1.0»; "" = not a Raspberry Pi."""
    lines = str(text or "").replace("\0", "").strip().splitlines()
    if not lines or not kind_of_model(lines[0]):
        return ""
    name = re.sub(r"[^A-Za-z0-9 .+-]", "", lines[0])[:60]
    return re.sub(r"\s+Rev\b.*$", "", name).strip()


def find_pi(text) -> Pi | None:
    name = pi_name(text)
    return next((p for p in PI_MODELS if p.model == name), None)


def kind_of_found(item) -> str:
    """The kind of a device the search found, before any login: by its network card. A camera that named itself
    (OpenIPC, Uhiles) stays a camera: behind a Raspberry Pi used as a router it can show the Pi's network card."""
    item = item or {}
    if item.get("openipc"):
        return CAMERA
    if str(item.get("mac") or "").strip().lower().replace("-", ":")[:8] in PI_MACS:
        return RASPBERRY_PI
    return CAMERA if item.get("camera") else ""


def is_camera(item) -> bool:
    """A saved device («Пристрої») that is a camera: only such a one is ever flashed, prepared or recovered."""
    group = (item or {}).get("deviceGroup")
    return group in (None, "01")


NOT_SUPPORTED = "Станція ще не працює з Raspberry Pi. Нічого не записано."


def found_text(hosts) -> str:
    """The one sentence about the Raspberry Pis a search met; "" = none."""
    hosts = [str(h) for h in hosts if h]
    return f"Знайдено Raspberry Pi: {', '.join(hosts)}. {NOT_SUPPORTED}" if hosts else ""


def capabilities(model="", video="", audio="", serial="") -> dict:
    """What a Raspberry Pi can do, from what it reports (camera_report's sections «video», «audio», «serial»): never
    guessed from the model when the running system says otherwise. A camera's come from its own API (camera_pip,
    camera_zone, camera_picture: 404 = it has none)."""
    pi = find_pi(model)
    names = re.findall(r"(?m)^(video|v4l-subdev)\d+ +(.+)$", str(video or ""))
    encoder = any("codec-encode" in name for _, name in names)
    csi = sorted({n.split()[0] for kind, n in names if kind == "v4l-subdev" and re.match(r"(imx|ov|ar)\d", n)})
    usb = sorted(set(re.findall(r"(?m)^usb +(.+)$", str(video or ""))))
    return {
        "codecs": {"h264": "hardware" if encoder else "software"},
        "h264Limit": pi.h264 if pi and encoder else "",
        "cameras": [{"name": n, "bus": "CSI"} for n in csi] + [{"name": n, "bus": "USB"} for n in usb],
        "sound": bool(re.search(r"(?m)^capture ", str(audio or ""))),
        "serial": sorted(set(re.findall(r"(?m)^/dev/\S+", str(serial or "")))),
        "waybeam": False,
    }
