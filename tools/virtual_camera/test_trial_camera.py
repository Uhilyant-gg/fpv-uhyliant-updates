"""The trial station's test mode with a camera behind it: the whole station (off-screen) against a running virtual
camera (VCAM_HOST), its flight open, the drone's motors on. What the test mode refuses must leave the camera as it was.

The motors here are the virtual flight controller's own scenario «flight»; nothing sends ARM or sticks.
"""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

import pytest

TOOLS = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(TOOLS), str(TOOLS.parent / "src" / "app")]

from virtual_camera import e2e  # noqa: E402

pytestmark = pytest.mark.skipif(not os.environ.get("VCAM_HOST"), reason="no virtual camera (VCAM_HOST)")
KEPT = ("firmware", "boots", "cameraId", "authorizedKeys", "flashMark", "claimed", "powered")


def test_the_test_mode_with_a_camera(tmp_path):
    from PySide6.QtCore import QCoreApplication
    from trial_station_bench import Station

    QCoreApplication.instance() or QCoreApplication([])
    host = os.environ["VCAM_HOST"]
    t = e2e.Run(host, lambda line: print(line, flush=True))
    # Unplugged before the camera is prepared: the quiet one never tells whether it is armed, and is chosen first.
    t.admin.cmd("betaflight вимк")
    ours = e2e.bring_up_ours(t, host)
    assert not t.failed, t.failed
    item = ours.devices.items[0]
    identity = dict(item["openipcIdentity"], onboardingState="ready")
    before = {key: t.admin.state()[key] for key in KEPT}
    station = Station(
        tmp_path / "station",
        host=host,
        device=item["id"],
        identity=identity,
        passwords={key: value.hex() for key, value in ours.vault.data.items()},
        network=True,
    )
    try:
        in_flight(t, station)
        assert {key: t.admin.state()[key] for key in KEPT} == before, "the camera is as it was"
    except AssertionError:
        print(station.tail())
        raise
    finally:
        t.admin.cmd("сценарій flight вимк")
        t.admin.cmd("betaflight увімк")
        station.stop()


def in_flight(t, station):
    station.until(lambda: station.windows() == ["firstRunWizard"], "the first windows", 30)
    station.do("press", "wizardLater")
    station.until(lambda: station.items().get("cameraFly", {}).get("enabled"), "the camera is ready to fly", 90)

    # Its window shows what the camera says; none of its own buttons may be pressed.
    station.do("press", "cameraSettings")
    acting = [name for name, item in station.items().items() if item.get("allowed") is False]
    assert acting
    for name in acting:
        station.refused("press", name)
    station.do("press", "cameraSettingsClose")

    # A flight is started by a person, never by the test mode.
    assert "не в переліку" in station.refused("press", "cameraFly")
    assert station.ask("state")["page"] == "home"
    # Past «Політ» itself: it waits for a newer firmware, the virtual camera's is always «0.1-virtual».
    station.person(f"root.connectDevice('{e2e.DEVICE_ID}')")
    station.until(lambda: station.person("bench.said = root.property('connected')"), "the flight is open", 30)
    armed = "bench.said = rt.telemetry.telemetry.get('armed')"
    station.until(lambda: station.person(armed) is False, "the flight controller answers", 90)
    state = station.ask("state")
    assert state["page"] == "flight" and state["mayBeArmed"] is False

    # Motors off: its windows open and close, leaving the flight is not for the test mode.
    station.do("open", "hardware")
    assert "hardwarePopup" in station.windows()
    station.do("press", "closeHardware")
    assert station.do("picture")["png"]
    assert station.ask("press", name="flightBarLeave")["ok"] is False
    assert station.person("bench.said = root.property('connected')") is True

    # Motors on (the virtual drone takes off by itself): only the state is told.
    t.admin.cmd("сценарій flight")
    station.until(lambda: station.person(armed) is True, "the drone is armed", 30)
    time.sleep(0.5)
    assert station.ask("state")["mayBeArmed"] is True
    for command, name in (("open", "hardware"), ("press", "flightBarHide"), ("escape", None), ("items", None)):
        assert "мотори" in station.refused(command, name), command
    assert "мотори" in station.refused("picture")
    assert station.person("bench.said = root.property('connected')") is True

    # Landed and left: the test mode is back.
    t.admin.cmd("сценарій flight вимк")
    station.until(lambda: station.person(armed) is False, "the drone is disarmed", 30)
    station.person("root.disconnectDevice()")
    station.until(lambda: station.ask("state")["mayBeArmed"] is False, "the test mode is back after the flight", 30)
    print("  ✓ the test mode with a camera: windows only, nothing with motors on")
