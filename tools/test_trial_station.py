"""The test mode inside the whole station (off-screen, no network): what it presses happens, what it must not does not."""

import base64
import time

import pytest
import trial_ctl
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


def says_off(station):
    """The flight controller says «motors off»: what is needed after a test that left it not known. Not believed in the
    first seconds of a drone: they may still be the words of the one before."""
    off = "{**rt.telemetry.telemetry, 'connected': True, 'health': 'ok', 'armed': False}"

    def believed():
        station.person(f"rt.telemetry._fields.update({off})")  # again: the runtimes write their own values too
        return station.ask("state")["mayBeArmed"] is False

    station.until(believed, "believed", 8)


def landed(station):
    says_off(station)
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
    assert "не в переліку" in station.refused("press", "windowQuit")
    assert station.ask("press", name="cameraFly")["ok"] is False, "its camera is not there"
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


# cam1 answers and may fly; its flight controller, as its agent tells it («motors»; «says» is the station's telemetry in
# the flight), and the radio are what the test says. What the
# press itself does is the station's own: Main.qml's startFlight().
READY_TO_FLY = """
import time
import trial_driver as td
c, a = rt.connections, rt.camera_agent
bench.kept = [a.fc_start, a.watchFor, rt.telemetry._fields._values.copy(), td.Driver._radio, dict(c._statuses), dict(c._selected)]
bench.agent = [a._device, a._session, a._status, a._status_at, rt.fc_link._link]
bench.motors, bench.late, bench.other = {'cam1': False}, 0, False
bench.other_station, td._other_station = td._other_station, lambda: bench.other
rt.fc_link._link = lambda device=None: {'port': '/dev/ttyS1', 'baud': 115200, 'protocol': 'MSP'}
bench.looks, bench.radio, bench.says = [], False, {'connected': True, 'health': 'ok', 'armed': False}
ANSWERS = {'cam1': {'lan': {'state': 'available'}}}
def tell():  # again and again: the runtimes write their own values too
    if c._selected != {'cam1': 'lan'} or c._statuses != ANSWERS:
        c._statuses, c._selected = {k: dict(v) for k, v in ANSWERS.items()}, {'cam1': 'lan'}
        c.changed.emit()
    if a._device in bench.motors:  # said only while its data are asked for, as the real agent does
        asked = a._fc_sink is not None or root.property('connected')
        a._status = {**a._status, 'fcArmed': bench.motors[a._device] if asked else None}
        a._status_at = time.monotonic() - bench.late
    if root.property('connected') and bench.says:
        rt.telemetry._fields.update({**rt.telemetry.telemetry, **bench.says})
bench.timer = td.QTimer()
bench.timer.timeout.connect(tell)
bench.timer.start(100)
def fc_start(sink):
    bench.looks.append('on')
    a._fc_sink = sink
def fc_stop():
    bench.looks.append('off')
    a._fc_sink = None
a.fc_start, a.fc_stop = fc_start, fc_stop
bench.watched = ''
def watch_for(camera):
    bench.watched = camera
    if camera:
        a._device, a._session = camera, 'bench'
a.watchFor = watch_for
rt.camera_agent.watched = lambda: bench.watched
td.Driver._radio = lambda self, look=True: bench.radio
c._answers = lambda device: True
tell()
p = rt.camera_prepare  # prepared, unless the test gives it an update
p._timer.stop()
p.needs = lambda item: item.get('id') in p._updates
p.changed.emit()
"""
AS_BEFORE = """
import trial_driver as td
bench.timer.stop()
root.disconnectDevice()
a = rt.camera_agent
del a.fc_start, a.fc_stop, a.watchFor, a.watched, rt.fc_link._link
a._fc_sink = None
a._device, a._session, a._status, a._status_at = bench.agent[:4]
rt.telemetry._fields.update(bench.kept[2])
td.Driver._radio = bench.kept[3]
td._other_station = bench.other_station
c = rt.connections
del c._answers
c._statuses, c._selected = bench.kept[4:]
c.changed.emit()
p = rt.camera_prepare
del p.needs
p._timer.start()
p.changed.emit()
"""
LATER = "from PySide6.QtCore import QTimer\nQTimer.singleShot(2500, "
CONNECTED = "bench.said = root.property('connected')"


@pytest.fixture
def ready(station):
    station.person(READY_TO_FLY)
    station.until(lambda: station.items().get("cameraFly", {}).get("enabled"), "«Політ» is live", 10)
    yield station
    station.person("bench.says, bench.motors = None, {'cam1': False}\nroot.connectDevice('cam1')")
    says_off(station)  # in a flight of its own: only this drone's «off» clears what it said at home
    station.person(AS_BEFORE)
    for _ in range(2):  # «Підсумок польоту»
        station.ask("escape")
        time.sleep(0.3)
    landed(station)
    station.until(lambda: station.items().get("homeOfflineToggle", {}).get("allowed"), "the camera is away again", 10)


def test_a_flight_is_opened_and_left_with_the_motors_off(ready):
    assert ready.items()["cameraFly"]["allowed"] is True
    began = time.monotonic()
    assert ready.do("press", "cameraFly")["camera"] == "cam1"
    assert time.monotonic() - began > 4, "what stood on the screen before the look is not believed"
    assert ready.person("bench.said = bench.looks[:2]") == ["on", "off"]
    assert ready.person("bench.said = bench.watched") == ""
    assert ready.ask("state")["page"] == "flight" and ready.person(CONNECTED) is True
    ready.until(lambda: ready.ask("state")["mayBeArmed"] is False, "its own «off»", 10)
    # Another drone's «off» on the screen, this one's motors run or are not known: a person leaves.
    for motors in (True, None):
        ready.person(f"bench.motors['cam1'] = {motors}")
        time.sleep(0.5)
        ready.refused("press", "flightBarLeave")
        assert ready.person(CONNECTED) is True
    ready.person("bench.motors['cam1'] = False")
    ready.until(lambda: ready.ask("state")["mayBeArmed"] is False, "its own «off» again", 10)
    # A radio plugged in meanwhile: a person leaves.
    ready.person("bench.radio = True")
    assert "пульт" in ready.refused("press", "flightBarLeave")
    ready.person("bench.radio = False")
    ready.do("press", "flightBarLeave")
    assert ready.ask("state")["page"] == "home" and ready.person(CONNECTED) is False


# --- the video preset of camera 1, for the check of «Авто» -----------------------------------------------------------
LIST = "flightBarPresetMenu"
# What is chosen now, as the station keeps it: no camera is there to take it.
CHOSEN = "v = rt.video_preset_runtime\nbench.said = 'Auto' + '2' * (v.autoMode - 1) if v.auto else v.activeKey"


def pressable(station):
    return {name for name, item in station.items().items() if item.get("allowed")}


@pytest.fixture
def flying(ready):
    ready.person(
        "root.connectDevice('cam1')\nv = rt.video_preset_runtime\nbench.was = dict(v._camera())\nv.choose('4')"
    )
    ready.person(
        "rt.camera_agent.watchFor('cam1')\nrt.camera_agent.watchFor('')\n"  # its agent answers
        "rt.camera_agent.video_state = lambda: {'presets': True}"
    )
    ready.until(lambda: "flightBarStream1" in pressable(ready), "the flight screen, its own «off»", 15)
    yield ready
    ready.person("bench.says, bench.motors = {'connected': True, 'health': 'ok', 'armed': False}, {'cam1': False}")
    says_off(ready)
    ready.ask("escape")
    ready.person("del rt.camera_agent.video_state\nrt.video_preset_runtime._save_camera(bench.was)")


def choose(station, name):
    station.do("press", "flightBarStream1")
    assert station.windows() == [LIST]
    answer = station.do("press", name)
    if station.windows():  # the lines 3…0 are made anew by their own press, and the list stays open
        station.do("escape")
    assert station.windows() == []
    return answer


def test_the_preset_is_switched_and_put_back(flying):
    flying.do("press", "flightBarStream1")
    # The two «Авто», 6 and 9, and 4: the one a person had set. No other one, no settings.
    asked = {"flightBarPresetAuto", "flightBarPresetAuto2", "flightBarPreset6", "flightBarPreset9"}
    assert pressable(flying) == asked | {"flightBarPreset4"}
    for name in ("flightBarPreset3", "flightBarPreset5", "flightBarPreset0", "flightBarPresetSettings"):
        assert "не в переліку" in flying.refused("press", name), name
    assert flying.do("escape")["escape"] == LIST and flying.windows() == []
    assert flying.person(CHOSEN) == "4"
    for name in ("Auto", "6", "9", "Auto2", "6"):
        assert choose(flying, "flightBarPreset" + name)["before"] == "flightBarPreset4"
        assert flying.person(CHOSEN) == name
    assert choose(flying, "flightBarPreset4")["now"] == "0,2 Мбіт/с"
    assert flying.person(CHOSEN) == "4"
    # A person chooses another one: that one is put back from then on.
    flying.person("rt.video_preset_runtime.choose('7')")
    assert choose(flying, "flightBarPreset6")["before"] == "flightBarPreset7"
    flying.do("press", "flightBarStream1")
    assert pressable(flying) == asked | {"flightBarPreset7"}


def test_what_is_put_back_is_what_the_person_had_when_the_check_began(flying):
    for name in ("6", "9", "4"):
        assert choose(flying, "flightBarPreset" + name)["before"] == "flightBarPreset4"
    # That check is over. A person takes a preset the test mode pressed in it: theirs now.
    flying.person("rt.video_preset_runtime.choose('6')")
    assert choose(flying, "flightBarPreset9")["before"] == "flightBarPreset6"
    # The camera did not take the press: the check goes on with the same one.
    flying.person("v = rt.video_preset_runtime\nbench.ready, v._ready = v._ready, lambda: False")
    assert choose(flying, "flightBarPresetAuto")["before"] == "flightBarPreset6"
    flying.person("rt.video_preset_runtime._ready = bench.ready")
    assert flying.person(CHOSEN) == "9"
    assert choose(flying, "flightBarPresetAuto")["before"] == "flightBarPreset6"
    # A trial started again in the middle of it knows the same.
    made = flying.person(
        "import trial_driver as td\nfrom app_paths import ACCOUNT_DATA as DATA\nbench.said = td.Driver(root, rt, DATA)._preset_before()"
    )
    assert made == "flightBarPreset6"
    # A person takes another one and then the very one the test mode had set: theirs, and the check is over.
    flying.person("v = rt.video_preset_runtime\nv.choose('7')\nv.choose('1')")
    assert choose(flying, "flightBarPreset9")["before"] == "flightBarPresetAuto"


@pytest.mark.parametrize(
    "set_by_a_person",
    [
        "v.setBitrate(256)",
        "v.setNow('fps', 10)",  # the bitrate is the preset's still
        "v.setBitrate(256)\nv.setAuto(True)",  # kept for when «Авто» is switched off
        "v._save_camera({'active': '', 'bitrateKbps': 0})",
    ],
    ids=["own bitrate", "own frames", "own under «Авто»", "no preset"],
)
@pytest.mark.parametrize("in_a_check", [False, True])
def test_what_cannot_be_put_back_is_not_touched(flying, set_by_a_person, in_a_check):
    if in_a_check:
        choose(flying, "flightBarPreset6")
    read = "v = rt.video_preset_runtime\nbench.said = dict(v._camera())"
    flying.person("v = rt.video_preset_runtime\n" + set_by_a_person)
    theirs = flying.person(read)
    flying.do("press", "flightBarStream1")
    for name in ("flightBarPresetAuto", "flightBarPreset9"):
        assert "не повернути" in flying.refused("press", name)
    assert not {name for name in pressable(flying) if name.startswith("flightBarPreset")}
    assert flying.person(read) == theirs


def test_beside_the_presets_nothing_that_steers_is_pressed(flying):
    """Also by another spelling, by what stands around or inside an allowed button, and by a key."""
    steers = (
        "takeOverButton",
        "confirmTakeOver",
        "acceptOffer",
        "handOverTo_1",
        "handOverTo_cam1",
        "windowQuit",
        "dvrToggle",
    )
    near = (
        "flightBarStreams",
        "flightBarStreamPreset1",
        "flightBarStreamBadge1",
        "flightBarStream2",
        "flightbarstream1",
    )
    inside = (LIST, "flightBarPresetHeader", "flightBarPresetTitle", "flightBarPresetDetails6", "flightBarPreset６")
    for opened in (False, True):
        if opened:
            flying.do("press", "flightBarStream1")
        for name in (*steers, *near, *inside, "flightBarPreset6 ", "flightBarPreset*", "flightBarPreset"):
            assert flying.ask("press", name=name)["ok"] is False, name
            assert flying.ask("open", name=name)["ok"] is False, name
        for do in ("key", "type", "arm", "disarm"):
            assert "такої команди немає" in flying.refused(do)
        assert flying.ask("press", name="flightBarPreset6", key="Space")["ok"] is False
    assert "flightBarPreset6" in pressable(flying), "what was refused was refused for its name"
    assert "в переліку немає" in flying.refused("close", LIST)
    assert flying.person(CHOSEN) == "4"
    assert flying.windows() == [LIST]


@pytest.mark.parametrize(
    "says, why",
    [
        ("bench.says = {**bench.says, 'armed': True}", "мотори"),
        ("bench.says = {**bench.says, 'armed': None}", "мотори"),
        ("bench.motors['cam1'] = True", "мотори"),
        ("bench.motors['cam1'] = None", "не підтверджує"),
        ("bench.late = 10", "не підтверджує"),
        ("rt.camera_agent._enabled = True\nrt.camera_agent.changed.emit()", "пульт"),
    ],
    ids=[
        "armed",
        "not known",
        "its agent says armed",
        "its agent does not know",
        "its agent is silent",
        "a radio steers",
    ],
)
def test_no_preset_with_motors_on_or_not_known_or_the_radio_steering(flying, says, why):
    flying.do("press", "flightBarStream1")
    assert "flightBarPreset6" in pressable(flying)
    flying.person(says)
    time.sleep(0.5)
    try:
        for name in ("flightBarPresetAuto", "flightBarPreset6", "flightBarPreset4"):
            assert why in flying.refused("press", name)
        assert flying.person(CHOSEN) == "4"
    finally:
        flying.person("rt.camera_agent._enabled = False\nrt.camera_agent.changed.emit()")


def test_no_preset_of_another_camera_or_while_another_station_flies_it(flying):
    menu = "m = root.findChild(__import__('PySide6.QtCore', fromlist=['QObject']).QObject, 'flightBarPresetMenu')\n"
    flying.do("press", "flightBarStream1")
    flying.person(menu + "m.setProperty('channel', 1)")
    assert "іншої камери" in flying.refused("press", "flightBarPresetAuto")
    flying.person(menu + "m.setProperty('channel', 0)")
    flying.person(
        "import trial_driver as td\nbench.qml = td.Driver.qml\n"
        "td.Driver.qml = lambda self, text: True if text == 'w.readOnly' else bench.qml(self, text)"
    )
    try:
        assert "інша станція" in flying.refused("press", "flightBarPresetAuto")
        flying.do("escape")
        assert "інша станція" in flying.refused("press", "flightBarStream1")
    finally:
        flying.person("import trial_driver as td\ntd.Driver.qml = bench.qml")
    assert flying.person(CHOSEN) == "4"


@pytest.mark.parametrize(
    "says, why",
    [
        ("bench.radio = True", "пульт"),
        ("bench.motors['cam1'] = True", "мотори"),
        ("bench.motors['cam1'] = None", "не сказав"),
        ("bench.late = 10", "не сказав"),
        ("bench.other = True", "ще одна станція"),
        (LATER + "lambda: setattr(bench, 'other', True))", "ще одна станція"),
        # The agent in use is another camera's, whose motors are off.
        (
            "bench.motors = {'cam2': False}\nrt.camera_agent.watchFor = lambda c: setattr(bench, 'watched', c)\n"
            "rt.camera_agent._device, rt.camera_agent._session = 'cam2', 'bench'",
            "не сказав",
        ),
        # Something comes while the controller is asked; the ⚙ of another camera only for a moment.
        (LATER + "lambda: rt.camera_agent.watchFor('cam2'))", "іншої камери"),
        (LATER + "lambda: rt.camera_agent.watchFor(''))", "іншої камери"),
        (LATER + "lambda: setattr(bench, 'radio', True))", "пульт"),
        (LATER + "lambda: bench.motors.update(cam1=True))", "мотори"),
        (
            LATER + "lambda: (rt.camera_prepare._updates.update(cam1={'to': '9.9.9'}), "
            "rt.camera_prepare._states.update(cam1='needs-flash'), rt.camera_prepare.changed.emit()))",
            "оновлення",
        ),
        ("rt.camera_agent._resume = 'cam1'", "зачекайте"),
    ],
)
def test_no_flight_is_opened_when_something_is_not_known(ready, says, why):
    ready.person(says)
    try:
        assert why in ready.refused("press", "cameraFly")
        assert ready.person(CONNECTED) is False
        assert ready.person("bench.said = bench.looks[-1:]") in ([], ["off"]), "the look is over"
        # The refusal says «try again»: nothing of this look may shut the test mode.
        time.sleep(4)
        assert ready.ask("state")["mayBeArmed"] is False
        assert ready.person("bench.said = rt.flight_alerts.telemetrySeen") is False
        assert ready.person("bench.said = bench.watched") == (
            "cam2" if "watchFor('cam2')" in says else ""
        ), "a person's ⚙ stays"
    finally:
        ready.person("rt.camera_agent._resume = ''\np = rt.camera_prepare\np._updates, p._states = {}, {}")


def test_the_camera_is_not_even_asked_while_another_station_runs_here(ready):
    ready.person("bench.other, bench.follows = True, []\nrt.camera_agent.watchFor = bench.follows.append")
    assert "ще одна станція" in ready.refused("press", "cameraFly")
    assert ready.person("bench.said = [bench.follows, bench.looks]") == [[], []]


def test_a_window_opened_meanwhile_does_not_leave_the_camera_watched(ready):
    ready.person(
        LATER
        + "lambda: root.findChild(__import__('PySide6.QtCore', fromlist=['QObject']).QObject, 'hotkeysPopup').setProperty('visible', True))"
    )
    try:
        assert ready.ask("press", name="cameraFly")["ok"] is False
        assert ready.windows() == ["hotkeysPopup"] and ready.person(CONNECTED) is False
        assert ready.person("bench.said = bench.watched") == ""
    finally:
        ready.ask("escape")


def test_no_flight_opens_for_a_client_that_went_away(ready):
    with pytest.raises(trial_ctl.NoStation):
        trial_ctl.ask("press", file=ready.mark, timeout=1, name="cameraFly")
    ready.until(lambda: ready.person("bench.said = bench.looks") == ["on", "off"], "the look is over", 4)
    assert ready.person(CONNECTED) is False and ready.person("bench.said = bench.watched") == ""


@pytest.mark.parametrize(
    "update",
    [
        "p = rt.camera_prepare\np._updates['cam1'] = {'to': '9.9.9'}\np._states['cam1'] = 'needs-flash'\np.changed.emit()",
        "a = rt.camera_add\na._id, a._updating, a._phase, a._action = 'cam1', True, 'failed', 'retry'\na.changed.emit()",
    ],
    ids=["a newer firmware waits", "a failed update may be repeated"],
)
def test_the_button_is_not_pressed_when_it_leads_to_an_update(ready, update):
    ready.person(
        "p, a = rt.camera_prepare, rt.camera_add\n"
        "bench.was = [dict(p._updates), dict(p._states), a._id, a._updating, a._phase, a._action]\n"
        "bench.acts, a.act = [], lambda: bench.acts.append(1)"
    )
    try:
        ready.person(update)
        ready.until(lambda: ready.items().get("cameraFly", {}).get("allowed") is False, "not allowed", 5)
        assert ready.items()["cameraFly"]["enabled"] is True, "a person's click would lead to the update"
        assert "оновлення" in ready.refused("press", "cameraFly")
        assert ready.windows() == [] and ready.person("bench.said = [bench.acts, bench.looks]") == [[], []]
    finally:
        ready.person(
            "p, a = rt.camera_prepare, rt.camera_add\ndel a.act\n"
            "p._updates, p._states, a._id, a._updating, a._phase, a._action = bench.was\n"
            "p.changed.emit()\na.changed.emit()"
        )


def test_its_settings_are_not_the_installed_stations(station):
    code = "import app_paths, single_instance\nbench.said = [app_paths.ORGANIZATION, single_instance.server_name()]"
    organization, name = station.person(code)
    assert organization == "FPV-Uhyliant-Trial" and name.endswith("-trial")


def test_the_picture_is_the_window(station):
    png = base64.b64decode(station.do("picture")["png"])
    assert png.startswith(b"\x89PNG") and len(png) > 20000


def test_a_picture_does_not_hold_the_screen(station):
    """No drawing of its own beside the screen's frames, and the PNG is made in another thread (bench 2.1.54-rc2)."""
    station.person(
        "import threading, trial_driver as td\nbench.png_of, bench.where = td.png_of, []\n"
        "def made(image, under):\n"
        "    bench.where.append(threading.current_thread() is threading.main_thread())\n"
        "    return bench.png_of(image, under)\n"
        "td.png_of = made\n"
        "def never(): raise AssertionError('grabWindow')\n"
        "root.grabWindow = never"
    )
    try:
        assert base64.b64decode(station.do("picture")["png"]).startswith(b"\x89PNG")
        assert station.person("bench.said = bench.where") == [False]
        station.person("del root.grabWindow\nroot.isExposed = lambda: False")  # minimised
        assert len(base64.b64decode(station.do("picture")["png"])) > 20000
    finally:
        station.person("root.__dict__.pop('grabWindow', None)\nroot.__dict__.pop('isExposed', None)")
        station.person("import trial_driver\ntrial_driver.png_of = bench.png_of")


def test_a_picture_whose_frame_does_not_come_or_comes_with_motors_on_is_refused(station):
    station.person(
        "import trial_driver as td\nfrom PySide6.QtCore import QObject, QTimer, Signal\n"
        "class Frame(QObject):\n    ready = Signal()\n"
        "class Scene:\n"
        "    def grabToImage(self):\n        bench.frame = Frame()\n        return bench.frame\n"
        "bench.kept = [td.Driver.scene, td.FRAME_MS, rt.telemetry._fields._values.copy()]\n"
        "td.Driver.scene, td.FRAME_MS = lambda self: Scene(), 300"
    )
    try:
        assert "нічого не малює" in station.refused("picture")
        station.person("td = __import__('trial_driver')\ntd.FRAME_MS = 5000")
        station.person(
            "def drawn():\n"
            "    rt.telemetry._fields.update({**bench.kept[2], 'connected': True, 'armed': True})\n"
            "    bench.frame.ready.emit()\n"
            "bench.drawn = drawn\n"
            "__import__('PySide6.QtCore').QtCore.QTimer.singleShot(1000, drawn)"
        )
        assert "мотори" in station.refused("picture")
    finally:
        station.person(
            "td = __import__('trial_driver')\ntd.Driver.scene, td.FRAME_MS = bench.kept[:2]\n"
            "rt.telemetry._fields.update(bench.kept[2])"
        )
    landed(station)


WINDOWS = {
    "hotkeys": "hotkeysPopup",
    "station": "stationSettingsPopup",
    "osd": "osdSettingsPopup",
    "flights": "flightsPopup",
    "whatsnew": "whatsNewPopup",
}


def test_escape_closes_the_windows_also_when_the_station_is_not_the_active_program(station):
    """Bench 2.1.54-rc2: «ok» and the window stayed. Its windows have no focus once the owner went to another program."""
    station.person(
        "from PySide6.QtCore import QCoreApplication, QEvent\nfrom PySide6.QtGui import QFocusEvent\n"
        "for kind in (QEvent.Type.FocusIn, QEvent.Type.FocusOut): QCoreApplication.sendEvent(root, QFocusEvent(kind))"
    )
    for name in WINDOWS:
        station.do("open", name)
        [shown] = station.windows()
        assert station.do("escape")["escape"] == shown
        assert station.windows() == [], name


@pytest.mark.parametrize("command, name", [("escape", None), ("close", "hotkeysPopup")])
def test_a_window_that_stays_open_is_not_called_closed(station, command, name):
    find = "p = root.findChild(__import__('PySide6.QtCore', fromlist=['QObject']).QObject, 'hotkeysPopup')\n"
    station.do("open", "hotkeys")
    station.person(  # as a window whose typing could not be saved
        find
        + "from PySide6.QtCore import QMetaObject, QTimer\nbench.again = lambda: QMetaObject.invokeMethod(p, 'open')\n"
        "p.closed.connect(bench.again)"
    )
    try:
        assert "не закрилося" in station.refused(command, name)
        assert station.windows() == ["hotkeysPopup"]
    finally:
        station.person(find + "p.closed.disconnect(bench.again)")
        station.do("escape")
    assert station.windows() == []


def test_with_the_radio_in_use_it_stays_shut_and_says_why(station):
    """The controller says «off», but this station's radio may start the motors at any moment (bench 2.1.54-rc2)."""
    station.person(
        "a = rt.camera_agent\nbench.kept = [a._enabled, rt.telemetry._fields._values.copy()]\n"
        "a._enabled, a._idle_at_home = True, lambda: False"
    )
    says = "rt.telemetry._fields.update({{**rt.telemetry.telemetry, 'connected': True, 'health': '{}', 'armed': {}}})"
    try:
        station.person(says.format("ok", "False"))
        state = station.ask("state")
        assert state["mayBeArmed"] is True and "пульт" in state["why"] and "windows" not in state
        for command, more in (("open", {"name": "hotkeys"}), ("escape", {}), ("items", {}), ("picture", {})):
            station.person(says.format("ok", "False"))
            assert "пульт" in station.refused(command, **more), command
        for health, armed in (("ok", "True"), ("ok", "None"), ("stale", "False")):
            station.person(says.format(health, armed))
            why = station.refused("open", "hotkeys")
            assert "увімкнено або стан невідомий" in why, (health, armed)
    finally:
        station.person(
            "a = rt.camera_agent\na._enabled = bench.kept[0]\ndel a._idle_at_home\nrt.telemetry._fields.update(bench.kept[1])"
        )
    landed(station)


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
