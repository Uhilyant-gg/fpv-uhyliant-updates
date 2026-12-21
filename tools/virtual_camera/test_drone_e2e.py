"""The station against a running virtual camera playing another drone (VCAM_HOST, VCAM_DRONE). CI's job
«virtual-camera-drones» starts the camera with sudo; elsewhere this is skipped. By hand:
python tools/virtual_camera/drone_e2e.py --host … --drone …"""

from __future__ import annotations

import os

import pytest

from virtual_camera import drone_e2e, drones

pytestmark = pytest.mark.skipif(not os.environ.get("VCAM_HOST"), reason="no virtual camera (VCAM_HOST)")


def test_station_against_another_drone():
    lines = []
    ok = drone_e2e.run(os.environ["VCAM_HOST"], os.environ.get("VCAM_DRONE") or drones.OTHER[0], log=lines.append)
    print("\n".join(lines))
    assert ok, "\n".join(line for line in lines if "✗" in line)
