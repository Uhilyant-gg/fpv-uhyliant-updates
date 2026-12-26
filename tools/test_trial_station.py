"""The test mode inside the whole station (off-screen, no network): what it presses happens, what it must not does not."""

import base64
import time

import pytest
from trial_station_bench import Station

READY = {"onboardingState": "ready"}


@pytest.fixture(scope="module")
def station(tmp_path_factory):
    made = Station(tmp_path_factory.mktemp("trial"), identity=READY)
    try:
        made.until(lambda: made.windows() == ["firstRunWizard"], "the first windows", 30)
        made.do("press", "wizardLater")
        # The camera answers nobody: its card goes to «Не в мережі», unfolded here.
        made.until(lambda: made.items().get("homeOfflineToggle", {}).get("allowed"), "«Не в мережі»", 30)
        made.do("press", "homeOfflineToggle")
        yield made
    finally:
        made.stop()


@pytest.fixture(autouse=True)
def home(station):
    """Every test begins and ends on the home screen with nothing open."""
    assert station.ask("state")["page"] == "home" and station.windows() == []
    yield
    for _ in range(4):
        if not station.ask("escape")["ok"]:
            break
    if station.ask("state")["page"] == "setup":
        station.do("press", "flightBarLeave")


def landed(station):
    """The flight controller says «motors off»: what is needed after a test that left it not known. Not believed in the
    first seconds of a drone: they may still be the words of the one before."""
    off = "{**rt.telemetry.telemetry, 'connected': True, 'health': 'ok', 'armed': False}"

    def believed():
        station.person(f"rt.telemetry._fields.update({off})")  # again: the runtimes write their own values too
        return station.ask("state")["mayBeArmed"] is False

    station.until(believed, "believed", 8)
    station.person("rt.telemetry._fields.update(rt.telemetry.telemetry)")
    assert station.ask("state")["mayBeArmed"] is False


def test_a_press_does_what_the_mouse_would(station):
    dark = station.ask("state")["dark"]
    station.do("press", "homeThemeToggle")
    assert station.ask("state")["dark"] is not dark
    station.do("press", "homeThemeToggle")
    assert station.ask("state")["dark"] is dark


def test_the_windows_open_scroll_and_close(station):
    station.do("press", "mainMenuToggle")
    assert station.ask("state")["menuOpen"]
    station.do("press", "menu-station")
    assert station.windows() == ["stationSettingsPopup"]
    station.do("press", "hubTab-osd")
    station.do("wheel", "stationSettingsPopup", notches=3)
    assert station.ask("scrolled", name="stationSettingsPopup")["at"] > 0
    station.do("press", "hubClose")
    assert station.windows() == []
    station.do("open", "whatsnew")
    station.do("escape")
    assert station.windows() == []
    station.do("open", "hotkeys")
    station.do("close", "hotkeysPopup")
    assert station.windows() == []


def test_what_is_not_on_the_list_is_refused_and_does_not_happen(station):
    shown = station.items()
    assert shown["homeThemeToggle"]["allowed"] is True
    assert shown["windowQuit"]["allowed"] is False
    for name in ("windowQuit", "cameraFly"):
        assert "не в переліку" in station.refused("press", name)
    assert station.windows() == [] and station.ask("state")["page"] == "home"
    assert "не показано" in station.refused("press", "takeOverButton")
    for name in ("flash", "cameraAdd", "updatePopup.open()", "w.close()", ""):
        assert "в переліку немає" in station.refused("open", name)


def test_the_camera_window_only_shows(station):
    station.do("press", "cameraSettings")
    shown = station.items()
    pressable = {name for name, item in shown.items() if item.get("allowed")}
    assert pressable == {"cameraSettingsClose"}
    acting = [name for name, item in shown.items() if item.get("allowed") is False]
    assert acting, "the window's own buttons are listed, as not allowed"
    for name in acting:
        assert station.ask("press", name=name)["ok"] is False, name
    station.do("press", "cameraSettingsClose")
    assert station.windows() == []


def test_under_an_open_question_nothing_is_pressed(station):
    station.do("press", "homeArchive")
    assert station.windows() == ["archiveDialog"]
    assert "відкрите поверх" in station.refused("press", "homeThemeToggle")
    station.do("press", "archiveClose")


def test_the_flight_screen_without_a_drone(station):
    station.do("open", "setup")
    assert station.ask("state")["page"] == "setup"
    station.do("open", "hardware")
    assert station.windows() == ["hardwarePopup"]
    station.do("press", "closeHardware")
    for name in ("connection", "charts", "starlink", "presets"):
        station.do("open", name)
        assert len(station.windows()) == 1, name
        station.do("escape")
    assert "лише з головного екрана" in station.refused("open", "devices")
    station.do("press", "flightBarLeave")
    assert station.ask("state")["page"] == "home"


@pytest.mark.parametrize("armed", ["True", "None"])
def test_with_motors_on_or_unknown_nothing_works_but_the_state(station, armed):
    station.person("bench.kept = rt.telemetry._fields._values.copy()")
    station.person(f"rt.telemetry._fields.update({{**bench.kept, 'connected': True, 'armed': {armed}}})")
    try:
        state = station.ask("state")
        assert state["mayBeArmed"] is True and "windows" not in state
        for command, more in (
            ("press", {"name": "homeThemeToggle"}),
            ("open", {"name": "station"}),
            ("close", {"name": "devices"}),
            ("wheel", {"name": "x", "notches": 1}),
            ("scrolled", {"name": "x"}),
            ("escape", {}),
            ("items", {}),
            ("picture", {}),
        ):
            assert "мотори" in station.refused(command, **more), command
    finally:
        station.person("rt.telemetry._fields.update(bench.kept)")
    landed(station)


def test_a_flight_without_a_flight_controller_is_not_known(station):
    station.person("root.connectDevice('cam1')")
    try:
        assert (
            station.person("bench.said = [root.property('connected'), rt.telemetry.telemetry.get('connected')]")[0]
            is True
        )
        state = station.ask("state")
        assert state["page"] == "flight" and state["mayBeArmed"] is True and "windows" not in state
        assert "мотори" in station.refused("open", "hardware")
        assert "мотори" in station.refused("picture")
    finally:
        station.person("root.disconnectDevice()")
    assert station.ask("state")["mayBeArmed"] is True, "left without knowing"
    landed(station)
    assert station.ask("state")["mayBeArmed"] is False


@pytest.mark.parametrize("armed", [True, False])
def test_what_was_heard_last_is_remembered_after_the_flight(station, armed):
    """Real answers of a flight controller, the flight is left, the answers stop: the station itself forgets «armed»."""
    feed = (
        "import struct, msp_runtime as m\n"
        "body = bytes((11, m.MSP_STATUS)) + struct.pack('<HHHIB', 125, 0, 1, {}, 0)\n"
        "crc = 0\nfor b in body: crc ^= b\nrt.msp.feed(b'$M>' + body + bytes((crc,)))"
    ).format(int(armed))
    station.person("rt.telemetry.select('MSP')\nroot.connectDevice('cam1')")
    try:
        station.person(feed)
        station.until(lambda: station.person("bench.said = rt.telemetry.telemetry.get('armed')") is armed, "armed", 3)

        def seen():
            station.person(feed)
            return station.ask("state")["mayBeArmed"] is armed

        station.until(seen, "the answer is seen", 8)
        station.person(feed)
        time.sleep(0.4)
    finally:
        station.person("root.disconnectDevice()")
    told = "bench.said = [rt.telemetry.telemetry.get(k) for k in ('connected', 'armed')]"
    station.until(lambda: station.person(told) == [False, None], "the data are old", 15)
    assert station.ask("state")["mayBeArmed"] is armed
    if armed:
        assert "мотори" in station.refused("open", "hotkeys")
        assert "мотори" in station.refused("escape")
        landed(station)
    station.person("rt.telemetry.select('MAVLink')")


def test_another_drones_motors_off_do_not_clear_the_first(station):
    """The first one was left not known; then a flight on another one says «off»."""
    station.person(
        "with rt.d._connect() as d:\n"
        "    names = 'name,type,host,port,connection,notes,active,identity_json,last_observed_at'\n"
        "    d.execute(f\"INSERT INTO devices(id,{names}) SELECT 'cam2',{names} FROM devices WHERE id='cam1'\")\n"
        "rt.d._load()\nrt.d.changed.emit()"
    )
    off = "{**rt.telemetry.telemetry, 'connected': True, 'health': 'ok', 'armed': False}"
    flight = "bench.said = rt.d.activeId"
    station.person("root.connectDevice('cam1')")
    assert station.person(flight) == "cam1" and station.ask("state")["mayBeArmed"] is True
    station.person("root.connectDevice('cam2')")
    try:
        for _ in range(12):  # longer than OTHERS_DATA_S: its own words by then
            station.person(f"rt.telemetry._fields.update({off})")
            assert station.ask("state")["mayBeArmed"] is True
            time.sleep(0.4)
        assert station.person(flight) == "cam2"
        # Back to the first: what the second one said still stands on the screen and is not believed.
        station.person(f"root.connectDevice('cam1')\nrt.telemetry._fields.update({off})")
        assert station.person(flight) == "cam1" and station.ask("state")["mayBeArmed"] is True
    finally:
        station.person("root.disconnectDevice()")
        landed(station)
        station.person(
            "with rt.d._connect() as d: d.execute(\"DELETE FROM devices WHERE id='cam2'\")\n"
            "rt.d._load()\nrt.d.changed.emit()"
        )
    assert station.ask("state")["mayBeArmed"] is False


@pytest.mark.parametrize(
    "last", ["'connected': True, 'armed': True", "'connected': True, 'armed': False", "'armed': True"]
)
def test_old_data_at_home_are_not_known(station, last):
    station.person("bench.kept = rt.telemetry._fields._values.copy()")
    station.person(f"rt.telemetry._fields.update({{**bench.kept, 'health': 'stale', {last}}})")
    try:
        assert station.ask("state")["mayBeArmed"] is True
        assert "мотори" in station.refused("open", "hotkeys")
    finally:
        station.person("rt.telemetry._fields.update(bench.kept)")
    assert station.ask("state")["mayBeArmed"] is False


@pytest.mark.parametrize("name", ["offerPopup", "flashPopup", "updatePopup"])
def test_escape_leaves_the_windows_of_a_person_alone(station, name):
    find = f"p = root.findChild(__import__('PySide6.QtCore', fromlist=['QObject']).QObject, '{name}')\n"
    station.person(find + "from PySide6.QtCore import QMetaObject\nQMetaObject.invokeMethod(p, 'open')")
    station.until(lambda: name in station.windows(), name, 10)
    try:
        assert "не в переліку" in station.refused("escape")
        assert "в переліку немає" in station.refused("close", name)
        assert name in station.windows()
    finally:
        station.person(find + "QMetaObject.invokeMethod(p, 'close')")
        station.until(lambda: station.windows() == [], "closed", 10)


def test_its_settings_are_not_the_installed_stations(station):
    code = "import app_paths, single_instance\nbench.said = [app_paths.ORGANIZATION, single_instance.server_name()]"
    organization, name = station.person(code)
    assert organization == "FPV-Uhyliant-Trial" and name.endswith("-trial")


def test_the_picture_is_the_window(station):
    png = base64.b64decode(station.do("picture")["png"])
    assert png.startswith(b"\x89PNG") and len(png) > 20000


def test_strange_arguments_are_refused_and_the_station_goes_on(station):
    for do, more in (
        ("press", {"name": 5}),
        ("press", {"name": "homeThemeToggle", "number": True}),
        ("press", {"name": "homeThemeToggle", "number": 9}),
        ("press", {}),
        ("open", {"name": ["station"]}),
        ("wheel", {"name": "stationSettingsPopup", "notches": 1000}),
        ("wheel", {"name": "stationSettingsPopup", "notches": "3"}),
    ):
        assert station.ask(do, **more)["ok"] is False, (do, more)
    assert station.ask("state")["ok"]
