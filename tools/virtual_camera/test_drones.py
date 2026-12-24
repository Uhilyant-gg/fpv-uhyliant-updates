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


def _mavlink_bytes():
    """A resting ArduCopter as the virtual one sends it (fakefc.FakeFc.packets), without its pty."""
    from virtual_camera import fakefc

    cells = [4100] * 4 + [65535] * 6
    frames = [
        (0, (0, 2, 3, 1, 3, 3)),  # HEARTBEAT: quadrotor, ArduPilot, disarmed
        (242, (int(50.0 * 1e7), int(30.0 * 1e7), 150000, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0)),
        (147, (120, -1, 2500, *cells, 210, 0, 0, 1, 95)),  # BATTERY_STATUS with the cells
        (1, (0, 0, 0, 200, 16400, 210, 0, 0, 0, 0, 0, 0, 95)),  # SYS_STATUS
        (33, (1000, int(50.0 * 1e7), int(30.0 * 1e7), 150000, 0, 0, 0, 0, 0)),  # GLOBAL_POSITION_INT
    ]
    return b"".join(fakefc.frame(msgid, values, seq) for seq, (msgid, values) in enumerate(frames))


def _msp_bytes(bf):
    from virtual_camera import fakefc

    return (
        fakefc.msp_frame(2, bf["variant"].encode())
        + fakefc.msp_frame(3, bytes(bf["version"]))
        + fakefc.msp_frame(1, bytes((0, *bf["api"])))
    )


@pytest.mark.parametrize("name", drones.OTHER)
def test_what_the_station_shows_and_warns_about_for_each_other_drone(name):
    """Audit 2.1.48: the other drones were checked for detection and data only. The same judgement drone_e2e.run_shows
    makes in CI against the virtual camera, here over the bytes such a controller sends (runs anywhere)."""
    pytest.importorskip("PySide6")
    pytest.importorskip("pymavlink")
    from virtual_camera import drone_e2e, e2e

    sys.path.insert(0, str(e2e.APP))
    from PySide6.QtCore import QCoreApplication

    QCoreApplication.instance() or QCoreApplication([])
    profile = drones.PROFILES[name]
    scan = {"status": "none", "found": []}
    if profile["mavlink"]:
        telemetry = drone_e2e.mavlink_telemetry(_mavlink_bytes())
    elif profile["betaflight"]:
        telemetry = drone_e2e.msp_telemetry(_msp_bytes(profile["betaflight"]))
    else:
        telemetry = {"connected": None}
    checks = []
    run = SimpleNamespace(
        log=lambda *_: None, check=lambda text, ok, detail=None: checks.append((text, bool(ok), detail))
    )
    drone_e2e.run_shows(run, profile, scan, telemetry)
    assert len(checks) == 5 and all(ok for _text, ok, _detail in checks), [c for c in checks if not c[1]]
    view = drone_e2e.station_view(telemetry, scan)
    want = profile["shows"]
    assert (view["fc"], view["cells"], view["cannot"]) == (want["fc"], want["cells"], sorted(want["cannot"]))
    # an alert is never both offered as working and unable to fire: the battery one fires exactly when it is not marked
    assert view["batteryWarns"] is (bool(want["fc"]) and "showCellVoltage" not in want["cannot"])


def test_every_other_drone_says_what_the_station_must_show_and_leaves_control_to_its_hook():
    from virtual_camera import drone_e2e

    for name in drones.OTHER:
        shows = drones.PROFILES[name]["shows"]
        assert set(shows) == {"fc", "cells", "cannot"}, name
        assert "control" in drones.PROFILES[name], "the hook of the control checks (drone_e2e.run_control)"
    assert drone_e2e.run_control(None, None, None, None, drones.PROFILES["no-fc"]) is None


@pytest.mark.parametrize("name", [n for n in drones.OTHER if drones.PROFILES[n]["control"]])
def test_whether_each_other_drone_would_notice_the_loss_of_the_frames(name):
    """The judgement drone_e2e.run_control makes in CI through the real agent, here over the same answers."""
    pytest.importorskip("PySide6")
    pytest.importorskip("pymavlink")
    from virtual_camera import drone_e2e, e2e, fakefc

    sys.path.insert(0, str(e2e.APP))
    profile = drones.PROFILES[name]
    if profile["mavlink"]:
        ask = b"\xff\xff\x00\x00" + b"FS_THR_ENABLE\0\0\0"
        controller = SimpleNamespace(params=profile["params"])
        answer = fakefc.FakeFc.param_answer(controller, ask.rstrip(b"\0"))
        assert fakefc.FakeFc.param_answer(controller, b"\xff\xff\x00\x00THR_FAILSAFE") == b"", "a copter has none"
        telemetry = drone_e2e.mavlink_telemetry(_mavlink_bytes() + answer)
    else:
        bf = profile["betaflight"]
        telemetry = drone_e2e.msp_telemetry(_msp_bytes(bf) + fakefc.msp_frame(34, bf["ranges"]))
    assert telemetry["fcFailsafe"] == profile["control"]["failsafe"]
