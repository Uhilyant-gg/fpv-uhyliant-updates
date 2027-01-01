"""The trial station's test mode with a camera behind it: the whole station (off-screen) against a running virtual
camera (VCAM_HOST), its flight opened and left, the drone's motors on. What the test mode refuses must leave the camera
as it was.

The motors here are the virtual flight controller's own scenario «flight»; nothing sends ARM or sticks.
"""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

import pytest

TOOLS = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(TOOLS), str(TOOLS.parent / "src" / "app")]

from test_day import probe, scenario  # noqa: E402
from virtual_camera import e2e  # noqa: E402

pytestmark = pytest.mark.skipif(not os.environ.get("VCAM_HOST"), reason="no virtual camera (VCAM_HOST)")
CONNECTED = "bench.said = root.property('connected')"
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
        fc = (
            "(lambda f, a: [f._state, f.route, f.stream_device, f._link(), a._status.get('fc'), a.fc_ready(f._link())])"
        )
        print(
            "the flight controller's data:",
            station.ask("state"),
            station.person(f"bench.said = str({fc}(rt.fc_link, rt.camera_agent))"),
        )
        print(station.tail())
        raise
    finally:
        t.admin.cmd("сценарій flight вимк")
        t.admin.cmd("betaflight увімк")
        station.stop()


def in_flight(t, station):
    station.until(lambda: station.windows() == ["firstRunWizard"], "the first windows", 30)
    station.do("press", "wizardLater")
    # The screen without a display is 800 points: the flight's bar with real data does not fit there, «Вийти» is cut off.
    station.person("root.setProperty('width', 1366)\nroot.setProperty('height', 768)")
    station.until(lambda: station.ask("state")["geometry"][2:] == [1366, 768], "a window of a usual size", 10)
    station.until(lambda: station.items().get("cameraFly", {}).get("enabled"), "the camera is ready to fly", 90)

    # Its window shows what the camera says; none of its own buttons may be pressed.
    station.do("press", "cameraSettings")
    acting = [name for name, item in station.items().items() if item.get("allowed") is False]
    assert acting
    for name in acting:
        station.refused("press", name)
    station.do("press", "cameraSettingsClose")

    # «Політ» waits for a newer firmware, the virtual camera's is always «0.1-virtual»: the test mode never goes there.
    assert "оновлення" in station.refused("press", "cameraFly")
    assert station.ask("state")["page"] == "home" and station.windows() == []
    # Whether this computer has a radio is not the test's business (test_trial_server.py asks that).
    station.person("import trial_driver\ntrial_driver.Driver._radio = lambda self, look=True: False")
    station.person(f"root.connectDevice('{e2e.DEVICE_ID}')")
    station.until(lambda: station.person(CONNECTED), "the flight is open", 30)
    armed = "bench.said = rt.telemetry.telemetry.get('armed')"
    station.until(lambda: station.person(armed) is False, "the flight controller answers", 90)
    state = station.ask("state")
    assert state["page"] == "flight" and state["mayBeArmed"] is False

    # Motors off: its windows open and close.
    station.do("open", "hardware")
    assert "hardwarePopup" in station.windows()
    station.do("press", "closeHardware")
    assert station.do("picture")["png"]

    measured(station)

    # Motors on (the virtual drone takes off by itself): only the state is told.
    t.admin.cmd("сценарій flight")
    station.until(lambda: station.person(armed) is True, "the drone is armed", 30)
    time.sleep(0.5)
    assert station.ask("state")["mayBeArmed"] is True
    acting = (("open", "hardware"), ("press", "flightBarHide"), ("press", "flightBarLeave"), ("escape", None))
    for command, name in (*acting, ("items", None)):
        assert "мотори" in station.refused(command, name), command
    assert "мотори" in station.refused("picture")
    assert station.person(CONNECTED) is True

    # Landed: the test mode is back, leaves the flight and opens it again.
    t.admin.cmd("сценарій flight вимк")
    station.until(lambda: station.person(armed) is False, "the drone is disarmed", 30)
    station.until(lambda: station.ask("state")["mayBeArmed"] is False, "the test mode is back", 30)
    station.do("press", "flightBarLeave")
    assert station.ask("state")["page"] == "home" and station.person(CONNECTED) is False
    station.until(lambda: station.ask("state")["mayBeArmed"] is False, "the data of the flight are gone", 30)
    opened_again(station)
    print("  ✓ the test mode with a camera: windows and the flight itself, nothing with motors on")


def opened_again(station):
    """«Політ» as with a camera that waits for no update: the flight controller is asked through the camera's agent on
    the home screen, says «off», and only then the button is pressed."""
    station.do("escape")  # «Підсумок польоту»
    station.person(
        "p = rt.camera_prepare\np._timer.stop()\np._updates.clear()\np.needs = lambda item: False\np.changed.emit()"
    )
    station.until(lambda: station.items().get("cameraFly", {}).get("allowed"), "«Політ» without an update", 30)
    answers = []

    def pressed():
        answers.append(station.ask("press", name="cameraFly"))
        return answers[-1]["ok"]

    station.until(pressed, "opened by the test mode", 60)
    print("  the answers to «Політ»:", answers)
    assert station.person(CONNECTED) is True
    station.until(lambda: station.ask("state")["mayBeArmed"] is False, "its own «off»", 30)
    station.do("press", "flightBarLeave")
    assert station.ask("state")["page"] == "home" and station.person(CONNECTED) is False


def measured(station):
    """The scenario tool (test_day/scenario.py) on this flight, as on a real one: read from what the station writes."""
    job = {"do": "watch", "data": [str(station.folder)], "only": True, "pids": [station.process.pid]}
    job |= {"seconds": int(os.environ.get("UH_SCENARIO_SECONDS") or 20), "waitFlight": 30, "windows": True}
    result = probe.run(job)
    if out := os.environ.get("UH_SCENARIO_OUT"):
        Path(out).write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
    rows = scenario.judge_pc(result)
    print(scenario.report("virtual", 0, [("віртуальна камера", rows)]))
    good = {row["name"] for row in rows if row["ok"]}
    # How fast it all is depends on this computer; that it was measured and works does not.
    assert {"Шлях зв’язку", "Телеметрія польотника", "Станція не закривалась сама"} <= good, rows
    assert "Звіти станції про помилки" in good and result["flight"]["values"]["fps"], result
    tried = [w for w in result["windows"]["rows"] if "refused" not in w]
    assert len(tried) > 8 and all(w["openMs"] is not None and w["closeMs"] is not None for w in tried), tried
