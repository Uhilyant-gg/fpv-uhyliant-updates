"""The station's modules against a running virtual camera (VCAM_HOST=its address). CI starts the camera with sudo
in the job «virtual-camera-e2e»; elsewhere this is skipped. By hand: python tools/virtual_camera/e2e.py --host …"""

from __future__ import annotations

import os

import pytest

from virtual_camera import e2e

pytestmark = pytest.mark.skipif(not os.environ.get("VCAM_HOST"), reason="no virtual camera (VCAM_HOST)")


def test_station_against_the_virtual_camera():
    lines = []
    ok = e2e.run(os.environ["VCAM_HOST"], log=lines.append)
    print("\n".join(lines))
    assert ok, "\n".join(line for line in lines if "✗" in line)
