"""The virtual camera (tools/virtual_camera, a developer tool for the CI check «virtual-camera-e2e») as the station
knows it: only whether a camera is the virtual one and its own test firmware (owner, 2026-12-07: the station's
«Камера-симулятор» and «Сценарії» are gone; the virtual camera stays as an automatic check).

The virtual camera answers on its own address, port 8099 (GET /vcam/state). The station asks only on a private
address, with a short timeout: a real camera never answers there and nothing changes for it.
"""

from __future__ import annotations

import hashlib
import ipaddress
import json
import os
import urllib.request
from pathlib import Path

ADMIN_PORT = 8099
TIMEOUT_S = 1.5


def enabled() -> bool:
    """The virtual-camera test hook is for development and CI only (UH_VIRTUAL_CAMERA=1): in a shipped station nothing
    on the network can make a camera «virtual» and so relax the firmware pin or offer its own firmware."""
    return os.environ.get("UH_VIRTUAL_CAMERA") == "1"


def admin_url(host: str, path: str) -> str:
    """The admin address for a camera on a private IPv4 address, else ''."""
    try:
        ip = ipaddress.ip_address(str(host or "").strip())
    except ValueError:
        return ""
    if ip.version != 4 or not ip.is_private or ip.is_loopback:
        return ""
    return f"http://{ip}:{ADMIN_PORT}{path}"


def fetch_state(host: str, opener=urllib.request.urlopen) -> dict | None:
    """The virtual camera's state, or None when this is not one (or it does not answer)."""
    url = admin_url(host, "/vcam/state")
    if not url:
        return None
    try:
        with opener(url, timeout=TIMEOUT_S) as answer:
            state = json.loads(answer.read(400000).decode("utf-8"))
    except Exception:  # noqa: BLE001 - not a virtual camera
        return None
    return state if isinstance(state, dict) and state.get("virtual") is True else None


TEST_FIRMWARE_MAX = 1024 * 1024


# The virtual camera's offers: its stand-in of the official build, and of our own image (tools/virtual_camera).
TEST_OFFERS = {False: ("testFirmware", "/vcam/firmware.tgz"), True: ("testFirmwareOwn", "/vcam/firmware-uhyliant.tgz")}


def test_package(host: str, cache_dir, opener=urllib.request.urlopen, ours=False) -> str:
    """The virtual camera's own test firmware for «прошити з нуля» (owner, 2026-12-05), or '' for any other camera.
    ours: its image of our own firmware (own_firmware) in place of the official one.

    Taken only from the camera that answers as virtual on its own private address, checked by the size and SHA-256
    it gave, and sent by the station only back to that same camera (camera_reflash): never in the official
    catalog, never offered for real hardware (a real camera has no port 8099)."""
    state = fetch_state(host, opener)
    key, path = TEST_OFFERS[bool(ours)]
    offer = (state or {}).get(key)
    if not isinstance(offer, dict) or str(offer.get("path") or "") != path:
        return ""
    expected = str(offer.get("sha256") or "").lower()
    size = offer.get("size")
    if len(expected) != 64 or not isinstance(size, int) or not 0 < size <= TEST_FIRMWARE_MAX:
        return ""
    try:
        with opener(admin_url(host, offer["path"]), timeout=TIMEOUT_S * 4) as answer:
            data = answer.read(TEST_FIRMWARE_MAX + 1)
    except Exception:  # noqa: BLE001 - then the official catalog is used
        return ""
    if len(data) != size or hashlib.sha256(data).hexdigest() != expected:
        return ""
    folder = Path(cache_dir)
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"virtual-camera-{expected[:16]}.tgz"
    target.write_bytes(data)
    return str(target)
