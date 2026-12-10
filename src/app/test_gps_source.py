"""A drone without GPS is told by the station itself; «Не вважати за проблему» per drone; the position from Starlink
(owner 2026-12-10, «А + Б + Starlink»)."""

import struct

import arm_block
import preflight_check
from flight_track import FlightTrackRuntime
from gps_source import GpsSource, says_no_gps


class Devices:
    activeId = "c1"


def make(tmp_path, tel, dish=None, dish_seen=False):
    now = [100.0]
    src = GpsSource(
        telemetry=lambda: tel,
        devices=Devices(),
        starlink_position=lambda: dish or {},
        starlink_seen=lambda: dish_seen,
        path=tmp_path / "gps-ignore.json",
        clock=lambda: now[0],
        timer=False,
    )
    return src, now


LIVE = {"connected": True, "health": "live", "provider": "MSP"}


def test_the_controllers_own_sensor_list_says_no_gps_at_once(tmp_path):
    tel = dict(LIVE, gpsPresent=False, gpsFix=0, satellites=0)
    src, _ = make(tmp_path, tel)
    src.tick()
    assert src.noGps and src.quiet and src.source == ""
    assert "дрон без GPS" in src.text and "GPS-модуль" in src.text


def test_no_gps_data_at_all_is_said_only_after_a_few_seconds(tmp_path):
    tel = dict(LIVE, provider="CRSF")  # CRSF without a GPS frame: no gpsFix at all
    src, now = make(tmp_path, tel)
    src.tick()
    assert not src.noGps, "its sensor list may come late"
    now[0] += 6
    src.tick()
    assert src.noGps and src.quiet


def test_a_gps_waiting_for_a_fix_still_warns_and_a_gps_seen_is_watched_again(tmp_path):
    tel = dict(LIVE, gpsPresent=True, gpsFix=0, satellites=0)
    src, now = make(tmp_path, tel)
    now[0] += 10
    src.tick()
    assert not src.noGps and not src.quiet, "a GPS without a fix is a warning"
    tel.update(gpsPresent=None, gpsFix=None)  # the GPS part disappears later: still watched (it was seen)
    now[0] += 10
    src.tick()
    assert not src.noGps


def test_mavlink_no_gps_fix_type():
    assert says_no_gps({"provider": "MAVLink", "gpsFix": 0})
    assert not says_no_gps({"provider": "MAVLink", "gpsFix": 1}), "1 = a GPS without a fix"


def test_ignore_is_per_drone_and_kept(tmp_path):
    tel = dict(LIVE, gpsPresent=True, gpsFix=1, satellites=3)
    src, _ = make(tmp_path, tel)
    src.tick()
    assert not src.quiet
    src.setIgnored(True)
    assert src.ignored and src.quiet and src.ignoredFor("c1") and not src.ignoredFor("c2")
    again, _ = make(tmp_path, tel)
    again.tick()
    assert again.ignored, "kept for good"
    again.setIgnoredFor("c1", False)
    assert not again.quiet


def test_starlink_gives_the_position_without_gps(tmp_path):
    tel = dict(LIVE, gpsPresent=False, gpsFix=0)
    src, _ = make(tmp_path, tel, dish={"lat": 50.45, "lon": 30.52})
    src.tick()
    assert src.source == "starlink" and src.quiet and "Starlink" in src.text
    assert src.fallback() == (50.45, 30.52)
    # A real fix wins.
    tel.update(gpsPresent=True, gpsFix=3, latitude=50.0, longitude=30.0)
    src.tick()
    assert src.source == "gps" and src.fallback() is None


def test_a_dish_without_coordinates_says_maybe(tmp_path):
    tel = dict(LIVE, gpsPresent=False)
    src, _ = make(tmp_path, tel, dish_seen=True)
    src.tick()
    assert "можливо" in src.text and "перестав" not in src.text


def test_preflight_and_the_checklist_stay_quiet():
    t = dict(LIVE, gpsFix=0)
    assert any(p["label"] == "GPS" for p in preflight_check.problems({}, t, {}))
    assert not any(p["label"] == "GPS" for p in preflight_check.problems({}, t, {}, gps_quiet=True))
    items = arm_block.checklist(
        [], telemetry=t, gps=(True, "дрон без GPS · координати — від антени Starlink", "starlink")
    )
    gps = next(i for i in items if i["key"] == "gps")
    assert gps["level"] == "ok" and "Starlink" in gps["text"]


def test_the_track_takes_starlink_and_its_first_point_is_home():
    class Router:
        telemetry = {"connected": True}

    track = FlightTrackRuntime(Router(), interval_ms=10**6)
    track.fallback = lambda: (50.45, 30.52)
    track.sample()
    assert track.hasPosition and track.count == 1
    assert (track.homeLatitude, track.homeLongitude) == (50.45, 30.52)


def test_msp_status_reads_the_gps_sensor():
    from msp_runtime import MSP_STATUS, MspRuntime
    from test_msp_runtime import response_v1

    runtime = MspRuntime(clock=lambda: 10.0)
    runtime.feed(response_v1(MSP_STATUS, struct.pack("<HHHIB", 125, 0, 0x01, 0x0, 0)))
    assert runtime.telemetry["gpsPresent"] is False
    runtime.feed(response_v1(MSP_STATUS, struct.pack("<HHHIB", 125, 0, 0x09, 0x0, 0)))
    assert runtime.telemetry["gpsPresent"] is True


def test_the_screens_use_it():
    from pathlib import Path

    here = Path(__file__).resolve().parent
    hw = (here / "HardwarePanel.qml").read_text(encoding="utf-8")
    assert 'objectName: "hardwareGpsIgnore"' in hw and "gpsSource.setIgnored(true)" in hw
    assert 'text: "Не вважати за проблему"' in hw
    cam = (here / "CameraSettingsDialog.qml").read_text(encoding="utf-8")
    assert "gpsSource.setIgnoredFor(root.deviceId, false)" in cam
    fmap = (here / "FlightMap.qml").read_text(encoding="utf-8")
    assert "readonly property bool fromStarlink: !fcHasDrone && starlinkPosition.lat !== undefined" in fmap
    assert '" · джерело: Starlink"' in fmap and "gpsSource.noGps ? gpsSource.text" in fmap
    check = (here / "HardwareCheck.qml").read_text(encoding="utf-8")
    assert "src.quiet" in check
