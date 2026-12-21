"""The other drones the virtual camera plays (drones.py) and how CI picks them."""

from __future__ import annotations

import sys
from types import SimpleNamespace

import pytest

from virtual_camera import drones


def test_every_pr_runs_one_other_drone_and_a_few_prs_run_them_all():
    assert "bench" not in drones.OTHER and len(drones.OTHER) >= 4
    picked = {drones.pick_for_pr(n) for n in range(840, 840 + len(drones.OTHER))}
    assert picked == set(drones.OTHER)
    assert drones.pick_for_pr("") in drones.OTHER and drones.pick_for_pr(None) in drones.OTHER


def test_the_owner_list_is_covered():
    """Owner plan 2026-12-17: no camera 2, a UVC camera 2, no flight controller, an older firmware, ArduPilot."""
    others = [drones.PROFILES[name] for name in drones.OTHER]
    assert any(not p["usb"] for p in others) and any(p["usb"] == "yuyv" for p in others)
    assert any(not p["mavlink"] and not p["betaflight"] for p in others)
    assert any(p["mavlink"] and not p["betaflight"] for p in others)
    older = [p["betaflight"] for p in others if p["betaflight"] and p["betaflight"]["variant"] == "BTFL"]
    assert older and all(tuple(b["version"]) < tuple(drones.BENCH_BETAFLIGHT["version"]) for b in older)
    assert any(p["betaflight"] and p["betaflight"]["variant"] == "INAV" for p in others)


class _Line:
    def __init__(self):
        self.baud = 0

    def set_baud(self, baud):
        self.baud = baud


class _Betaflight(_Line):
    def __init__(self):
        super().__init__()
        self.line, self.plugged, self.who = self, True, None

    def identify(self, **who):
        self.who = who


def test_a_profile_sets_the_hardware_around_the_camera():
    fc = SimpleNamespace(plugged=True, line=_Line())
    camera = SimpleNamespace(fc=fc, betaflight=_Betaflight(), crsf=SimpleNamespace(on=False), usb_camera="", drone="")
    assert "no-fc" in drones.apply(camera, "no-fc")
    assert (
        not camera.fc.plugged and not camera.betaflight.plugged and camera.usb_camera == "" and camera.drone == "no-fc"
    )
    drones.apply(camera, "betaflight-old-uvc")
    assert camera.betaflight.plugged and camera.betaflight.who["version"] == (4, 3, 2)
    assert camera.crsf.on and camera.usb_camera == "yuyv" and not camera.fc.plugged
    drones.apply(camera, "bench")
    assert camera.fc.plugged and camera.betaflight.who == drones.BENCH_BETAFLIGHT and not camera.crsf.on
    assert drones.apply(camera, "nonsense").startswith("Профілі")


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="the fake flight controllers sit on a Linux pty")
def test_an_older_betaflight_and_inav_answer_who_they_are():
    from virtual_camera import fakefc

    bf = fakefc.FakeBetaflight()
    bf.identify(variant="INAV", version=(7, 1, 0), api=(2, 5), board="SPRF")
    asked = fakefc.msp_frame(2, b"")[:3].replace(b">", b"<") + bytes((0, 2, 2))
    assert bf.answer(asked) == fakefc.msp_frame(2, b"INAV")
    assert bf.state()["version"] == "7.1.0"
