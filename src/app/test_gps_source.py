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
    assert "немає модуля GPS" in src.text and "GPS-модуль" in src.text
    assert src.level == "off", "no module = steady grey, never a warning (owner 2026-12-10)"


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


def test_a_dish_that_refused_to_allow_its_location_tells_how(tmp_path):
    tel = dict(LIVE, gpsPresent=False)
    src = GpsSource(
        telemetry=lambda: tel,
        devices=Devices(),
        starlink_position=dict,
        starlink_seen=lambda: True,
        starlink_help=lambda: "антена Starlink не дає координат: у додатку …",
        path=tmp_path / "gps-ignore.json",
        timer=False,
    )
    src.tick()
    assert src.text == "немає модуля GPS; антена Starlink не дає координат: у додатку …"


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
    assert "line(src.level, src.brief)" in check  # the one verdict (gps_source.verdict)


# --- owner's drone 2026-12-10: «gps стан інколи то появляється жовтим то зеленим» (indoors, Betaflight MSP, no fix);
# then «не жовтим, а сірим» and «gps зараз немає»: no module / no fix on the ground = steady grey.
GREY_NO_FIX = ("off", "", "немає фіксу · супутників 0")


def test_no_fix_on_the_ground_is_steady_grey_even_with_samples_missing(tmp_path):
    full = dict(LIVE, gpsPresent=True, gpsFix=0, satellites=0, armed=False)
    tel = dict(full)
    src, now = make(tmp_path, tel)
    seen = []
    for second in range(30):
        tel.clear()
        tel.update(full if second % 2 == 0 else LIVE)  # every other sample has no GPS values at all
        now[0] += 1
        src.tick()
        seen.append((src.level, src.brief, src.value))
    assert set(seen) == {GREY_NO_FIX}, set(seen)


def test_no_module_on_betaflight_is_steady_grey_when_msp_status_comes_and_goes(tmp_path):
    """Betaflight without a module: MSP_STATUS says «no GPS sensor», RAW_GPS answers zeros. The «no GPS sensor» part
    went stale between polls → «немає модуля» (grey, «Дрон» green) ↔ «немає фіксу» (amber): the flip."""
    raw = dict(LIVE, gpsFix=0, satellites=0)
    status = dict(LIVE, gpsPresent=False, armed=False)
    tel = {}
    src, now = make(tmp_path, tel)
    seen = set()
    for second in range(40):
        tel.clear()
        tel.update(dict(raw, **status) if second % 4 == 0 else (raw if second % 2 else status))
        now[0] += 1
        src.tick()
        seen.add((src.level, src.noGps))
    assert seen == {("off", True)}, seen
    assert src.text.startswith("немає модуля GPS")


def test_the_hold_ends_when_the_controller_really_stops_sending_gps(tmp_path):
    tel = dict(LIVE, gpsPresent=True, gpsFix=0, satellites=0)
    src, now = make(tmp_path, tel)
    src.tick()
    assert src.value == "немає фіксу · супутників 0"
    for key in ("gpsPresent", "gpsFix", "satellites"):
        tel.pop(key)
    now[0] += 11
    src.tick()
    assert src.level == "off" and src.value == "польотник не надсилає дані GPS"


def test_amber_only_when_the_fix_is_lost_or_it_flies_without_one(tmp_path):
    tel = dict(LIVE, gpsPresent=True, gpsFix=0, satellites=0, armed=False)
    src, now = make(tmp_path, tel)
    src.tick()
    assert src.level == "off"
    tel["armed"] = True  # flying without a fix
    src.tick()
    assert (src.level, src.brief) == ("warn", "GPS: політ без фіксу")
    tel.update(armed=False, gpsFix=3, satellites=9, latitude=50.0, longitude=30.0)
    src.tick()
    assert src.level == "ok"
    tel.update(gpsFix=0, satellites=2, latitude=None, longitude=None)  # the fix it had is lost
    now[0] += 1
    src.tick()
    assert (src.level, src.brief) == ("warn", "GPS: фікс втрачено")
    src.setIgnored(True)
    assert src.level == "off", "«Не вважати за проблему» silences it"


def test_msp_polling_with_lost_answers_keeps_no_module_grey_end_to_end(tmp_path):
    """The real chain: MspRuntime fed like fc_link's round (10 questions, 250 ms apart, answers lost)."""
    from msp_runtime import MSP_ATTITUDE, MSP_RAW_GPS, MSP_STATUS, MspRuntime
    from test_msp_runtime import response_v1

    for sensors in (0x01, 0x09):  # Betaflight without a GPS module / with one and no fix
        now = [100.0]
        runtime = MspRuntime(clock=lambda: now[0])
        src = GpsSource(
            telemetry=lambda: dict(runtime.telemetry, provider="MSP"),
            devices=Devices(),
            starlink_position=lambda: {},
            path=tmp_path / "gps-ignore.json",
            clock=lambda: now[0],
            timer=False,
        )
        levels = set()
        for step in range(160):
            now[0] += 0.25
            if step % 10 == 0 and step not in (40, 50):  # two GPS answers in a row lost
                runtime.feed(response_v1(MSP_RAW_GPS, struct.pack("<BBiihHH", 0, 0, 0, 0, 0, 0, 0)))
            elif step % 10 == 1 and step not in (61, 71):
                runtime.feed(response_v1(MSP_STATUS, struct.pack("<HHHIB", 125, 0, sensors, 0x0, 0)))
            else:
                runtime.feed(response_v1(MSP_ATTITUDE, struct.pack("<hhh", 0, 0, 0)))
            if step % 4 == 0 and step >= 8:
                src.tick()
                levels.add((src.level, src.noGps))
        assert levels == {("off", sensors == 0x01)}, (sensors, levels)


def test_preflight_and_arm_take_the_same_verdict(tmp_path):
    tel = dict(LIVE, gpsPresent=True, gpsFix=0, satellites=0, armed=False)
    src, now = make(tmp_path, tel)
    src.tick()
    assert not any(p["label"] == "GPS" for p in preflight_check.problems({}, tel, {}, gps=src.state))
    gps = next(i for i in arm_block.checklist([], telemetry=tel, gps=src.state) if i["key"] == "gps")
    assert gps["level"] == "unknown" and gps["text"] == "немає фіксу · супутників 0"
    tel.update(gpsFix=3, satellites=9, latitude=50.0, longitude=30.0)
    src.tick()
    tel.update(gpsFix=0, latitude=None, longitude=None)
    del tel["satellites"]  # a late answer too
    now[0] += 1
    src.tick()
    found = [p for p in preflight_check.problems({}, tel, {}, gps=src.state) if p["label"] == "GPS"]
    assert [p["short"] for p in found] == ["GPS: фікс втрачено"]
    gps = next(i for i in arm_block.checklist(found, telemetry=tel, gps=src.state) if i["key"] == "gps")
    assert gps["level"] == "warn"


def test_starlink_one_failed_location_ask_keeps_the_position():
    import starlink_runtime
    from test_starlink_runtime import make as make_starlink

    rt = make_starlink()
    t = [1000.0]
    rt._clock = lambda: t[0]
    rt._apply_location({"lat": 50.45, "lon": 30.52})
    rt._apply_location(starlink_runtime.KEEP)  # the dish did not answer this once
    assert rt.position.get("lat") == 50.45
    t[0] += starlink_runtime.POSITION_HOLD_S + 1
    rt._apply_location(starlink_runtime.KEEP)
    assert rt.position == {}, "no answer for long: the position is not kept for ever"
    rt._apply_location({"lat": 50.45, "lon": 30.52})
    rt._apply_location(None)  # the dish says it gives none: cleared at once
    assert rt.position == {}
