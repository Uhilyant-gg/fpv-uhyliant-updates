"""Opening and leaving a flight: the screen stood for 0.15-0.25 s, a good part of it because everything heard the same news two
or three times (virtual camera, 2026-12-28). Each is told once, and a real change is still told."""

import json
import re
from pathlib import Path

import pytest

import connection_profiles as cp
import devices as devices_module
from connections_runtime import ConnectionsRuntime
from devices_routeaware import Devices
from extra_windows import ExtraWindowsRuntime
from group_sync import GroupSync
from stream_workspace import StreamWorkspace
from test_extra_windows import Runtime
from video import VideoRuntime


@pytest.fixture
def station(tmp_path, monkeypatch):
    monkeypatch.setattr(devices_module, "DATA", tmp_path)
    monkeypatch.setattr(devices_module, "DB", tmp_path / "station.db")
    devices = Devices()
    dids = []
    for n in (1, 2):
        did = devices.addDevice(f"Camera {n}", "Camera", f"192.168.1.4{n}", 80, "Network", "")
        for kind in ("main", "sub"):
            devices.addStream(did, kind, kind, 554, f"/{kind}", "rtsp")
        dids.append(did)
    devices.clearActive()
    return devices, dids


def _count(signal):
    told = []
    signal.connect(lambda *_: told.append(1))
    return told


def test_the_connections_are_built_once_a_change(station, tmp_path, monkeypatch):
    devices, (one, _) = station
    rt = ConnectionsRuntime(
        devices, cp.ConnectionStore(tmp_path / "c.json"), run_async=False, listen=False, sdp_folder=tmp_path / "sdp"
    )
    built = []
    real = rt._rebuild
    monkeypatch.setattr(rt, "_rebuild", lambda **how: (built.append(1), real(**how)))
    for change in (lambda: devices.setActive(one), devices.clearActive):
        built.clear()
        change()
        assert len(built) == 1
    built.clear()
    devices.addStream(one, "third", "sub", 554, "/third", "rtsp")  # comes as streamsChanged alone
    assert len(built) == 1


def test_the_screen_hears_only_what_differs(station):
    """Every «Почати політ» and «Вийти» built all cards of the home screen anew: the list was told though only the camera
    that flies had changed (17-29 ms of the screen's thread each time)."""
    devices, (one, two) = station
    signals = {n: _count(getattr(devices, n)) for n in ("itemsChanged", "activeChanged", "listedStreamsChanged")}

    def told(change):
        for heard in signals.values():
            heard.clear()
        change()
        return {name: len(heard) for name, heard in signals.items() if heard}

    assert told(lambda: devices.setActive(one)) == {"activeChanged": 1}
    assert told(lambda: devices.setActive(two)) == {"activeChanged": 1}
    assert told(devices.clearActive) == {"activeChanged": 1}
    assert told(devices.clearActive) == {}
    devices.noteSeen(one, "192.168.1.41", now=1_900_000_000)
    devices.flushSeen()
    assert told(lambda: devices.setActive(one)) == {"activeChanged": 1}, "it answers all the time: that is no news"
    assert next(x for x in devices.items if x["id"] == one)["lastObservedAt"] == 1_900_000_000 == devices.seenAt(one)
    devices.clearActive()
    assert told(lambda: devices.addStream(one, "third", "sub", 554, "/third", "rtsp")) == {"listedStreamsChanged": 1}
    assert told(lambda: devices.mark_prepared(one, {"v": 3})) == {"itemsChanged": 1}
    devices.setActive(one)
    with devices._connect() as d:
        d.execute("UPDATE devices SET name='Сокіл' WHERE id=?", (one,))
    devices._load()
    assert told(devices._tell) == {"itemsChanged": 1, "activeChanged": 1}, "the name over the video too"


@pytest.mark.parametrize("name", ["items", "homeItems", "archivedItems", "pendingCount", "count"])
def test_a_list_says_so_by_the_signal_of_the_list(station, name):
    meta = station[0].metaObject()
    notify = meta.property(meta.indexOfProperty(name)).notifySignal()
    assert bytes(notify.name()).decode() == "itemsChanged"


def test_the_connections_stay_silent_when_only_the_flight_changed(station, tmp_path):
    devices, (one, _) = station
    rt = ConnectionsRuntime(
        devices, cp.ConnectionStore(tmp_path / "c.json"), run_async=False, listen=False, sdp_folder=tmp_path / "sdp"
    )
    devices.changed.emit()
    told = _count(rt.changed)
    devices.setActive(one)
    devices.clearActive()
    assert told == []
    assert devices.mark_prepared(one, {"v": 3})
    assert len(told) == 1, "a camera's record changed: its lines may say another thing"


WATCHERS = ["starlinkDish", "windRuntime", "mapTiles", "pcNetwork"]


def test_a_flight_is_watched_a_turn_after_it_opened_and_written_down_before_its_end():
    """The dish, the wind and the rest began inside «Почати політ», before the video was asked for. The journal and what it
    reads begin at once: what happens while the video opens (its port is another program's) is written down."""
    from PySide6.QtCore import QCoreApplication, QUrl
    from PySide6.QtQml import QQmlComponent, QQmlEngine

    app = QCoreApplication.instance() or QCoreApplication([])
    main = Path(__file__).with_name("Main.qml").read_text(encoding="utf-8")
    watch = re.search(r"^    function watchFlight\(\) \{.*?^    \}", main, re.S | re.M).group(0)
    handler = re.search(r"^    onLinkWatchActiveChanged: \{.*?^    \}", main, re.S | re.M).group(0)
    parts = [
        "linkMonitor",
        "armBlock",
        "linkDoctor",
        "controllerActions",
        "blackBox",
        "fcLink",
        "udpCheck",
        "stationReach",
        *WATCHERS,
    ]
    fakes = "\n".join(
        f"""property QtObject {p}: QtObject {{
            property bool on: false
            function setActive(x) {{ if (x !== on) w.calls = w.calls.concat((x ? "+" : "-") + "{p}"); on = x; }}
            function setFlying(x) {{ setActive(x); }}
        }}"""
        for p in parts
    )
    scene = f"""
import QtQml
QtObject {{
    id: w
    property bool linkWatchActive: false
    property var calls: []
    property QtObject flightAlerts: QtObject {{ function resetSession() {{}} function endSession() {{}} }}
    property QtObject flightSummaryPopup: QtObject {{ function close() {{}} }}
    property QtObject preflightCheck: QtObject {{ function stop() {{}} }}
    {fakes}
{watch}
{handler}
    function go(on) {{ linkWatchActive = on; }}
    function take() {{ var x = calls.join(" "); calls = []; return x; }}
}}
"""
    engine = QQmlEngine()
    component = QQmlComponent(engine)
    component.setData(scene.encode("utf-8"), QUrl())
    w = component.create()
    assert w is not None, component.errorString()
    w.go(True)
    now = w.take().split()
    assert now[:2] == ["+linkMonitor", "+armBlock"] and "+controllerActions" in now and "+fcLink" in now
    assert now.index("+linkDoctor") < now.index("+blackBox"), "the journal begins before the video opens"
    assert not [p for p in WATCHERS if "+" + p in now]
    app.processEvents()
    assert w.take().split() == ["+" + p for p in WATCHERS]
    w.go(False)
    ended = w.take().split()
    assert sorted(ended) == sorted("-" + p for p in parts), "all at once: the next flight may begin now"
    assert ended.index("-controllerActions") < ended.index("-blackBox") < ended.index("-fcLink")
    w.go(True)
    w.go(False)
    w.take()
    app.processEvents()
    assert w.take() == "", "left before it was watched: nothing begins on the home screen"


def _windows(devices, tmp_path):
    return ExtraWindowsRuntime(
        devices, StreamWorkspace(devices), tmp_path / "windows.json", runtime_factory=lambda: Runtime(True)
    )


def test_the_windows_are_told_once_and_never_missed(station, tmp_path):
    devices, (one, two) = station
    windows = _windows(devices, tmp_path)
    told = _count(windows.changed)
    for change in (lambda: devices.setActive(one), lambda: devices.setActive(two), devices.clearActive):
        told.clear()
        change()
        assert len(told) == 1, "another camera is told, also with no window open, and once"
    devices.setActive(one)
    told.clear()
    devices.addStream(one, "third", "sub", 554, "/third", "rtsp")  # comes as streamsChanged alone
    assert len(told) == 1


def test_windows_already_away_are_not_told_again(station, tmp_path):
    devices, (one, _) = station
    windows = _windows(devices, tmp_path)
    devices.setActive(one)
    windows.restoreSession()  # the flight screen shows them
    told = _count(windows.changed)
    windows.suspend()
    windows.suspend()
    assert len(told) == 1


def test_a_stopped_video_does_not_say_so_again(station):
    devices, (one, _) = station
    devices.setActive(one)
    video = VideoRuntime(devices)
    told = _count(video.changed)
    video.stop()
    assert told == [], "nothing was selected"
    assert video.prepare(next(s["id"] for s in devices.activeStreams if s["kind"] == "main"))
    told.clear()
    video.stop()
    video.stop()
    assert len(told) == 1 and video.state == "stopped" and video.url == ""


def test_the_other_page_is_laid_out_after_the_call():
    main = Path(__file__).with_name("Main.qml").read_text(encoding="utf-8")
    stack = re.search(r"StackLayout \{\s+id: pageStack(.*?)HomePanel \{", main, re.S).group(1)
    assert not re.search(
        r"^\s+currentIndex:", stack, re.M
    ), "no binding: it would be laid out inside devicesModel.setActive"
    assert "onTriggered: pageStack.currentIndex = pages.currentIndex" in main


def test_a_double_click_on_fly_opens_the_flight_once():
    """The home page is drawn a moment longer than the call lasts: the second click still falls on «▶ Політ»."""
    from PySide6.QtCore import QCoreApplication, QUrl
    from PySide6.QtQml import QQmlComponent, QQmlEngine

    app = QCoreApplication.instance() or QCoreApplication([])  # noqa: F841
    main = Path(__file__).with_name("Main.qml").read_text(encoding="utf-8")
    start = re.search(r"^    function startFlight\(deviceId\) \{.*?^    \}", main, re.S | re.M).group(0)
    scene = (
        """
import QtQml
QtObject {
    id: w
    property bool connected: false
    property int opened: 0
    property QtObject groupServer: QtObject { property var flights: ({}) }
    property QtObject updater: QtObject { property bool updateRequired: false }
    property QtObject homePanel: QtObject { function canFly(id) { return true; } }
    property QtObject setupScreen: QtObject { function stop() {} }
    property QtObject preflightCheck: QtObject { property int started: 0; function start() { started++; } }
    function sayLowSpaceOnce() {}
    function connectDevice(id) { opened++; connected = true; }
    function leave() { connected = false; }
%s
    function click() { startFlight("one"); }
}
"""
        % start
    )
    engine = QQmlEngine()
    component = QQmlComponent(engine)
    component.setData(scene.encode("utf-8"), QUrl())
    window = component.create()
    assert window is not None, component.errorString()
    window.click()
    window.click()
    assert window.property("opened") == 1
    window.leave()
    window.click()
    assert window.property("opened") == 2, "the next flight opens as before"


def test_fly_on_an_outdated_camera_waits_for_its_word_and_then_opens():
    """Fourth review of PR 1089, 2: the same function starts the flight when the answer has come (flyNow)."""
    from PySide6.QtCore import QCoreApplication, QUrl
    from PySide6.QtQml import QQmlComponent, QQmlEngine

    app = QCoreApplication.instance() or QCoreApplication([])  # noqa: F841
    main = Path(__file__).with_name("Main.qml").read_text(encoding="utf-8")
    start = re.search(r"^    function startFlight\(deviceId\) \{.*?^    \}", main, re.S | re.M).group(0)
    answer = re.search(r"^    Connections \{\s+target: [^\n]*cameraPrepare[^\n]*\n.*?^    \}", main, re.S | re.M).group(
        0
    )
    scene = """
import QtQuick
Item {
    id: w
    property bool connected: false
    property bool setupMode: false
    property int opened: 0
    property QtObject cameraPrepare: QtObject {
        property bool old: true
        signal flyNow(string id)
        function askFirst(id) { return old; }
    }
    property QtObject groupServer: QtObject { property var flights: ({}) }
    property QtObject updater: QtObject { property bool updateRequired: false }
    property QtObject homePanel: QtObject { function canFly(id) { return true; } }
    property QtObject setupScreen: QtObject { function stop() {} }
    property QtObject preflightCheck: QtObject { function start() {} }
    function sayLowSpaceOnce() {}
    function connectDevice(id) { opened++; connected = true; }
    function click() { startFlight("one"); }
    function answered() { cameraPrepare.old = false; cameraPrepare.flyNow("one"); }
%s
%s
}
""" % (start, answer)
    engine = QQmlEngine()
    component = QQmlComponent(engine)
    component.setData(scene.encode("utf-8"), QUrl())
    window = component.create()
    assert window is not None, component.errorString()
    window.click()
    assert window.property("opened") == 0
    window.answered()
    window.answered()
    assert window.property("opened") == 1


def test_the_same_record_of_a_camera_is_not_told_again(station):
    """The look at a camera every 5 minutes found the same and told it twice: the picture of an open flight stood for
    0.07-0.2 s each time (the owner's drone, 2026-12-30)."""
    devices, (one, _) = station
    record = {"v": 3, "ours": True, "cloudPass": {"state": "ok", "cloud": False}}
    told, streams = _count(devices.changed), _count(devices.streamsChanged)
    assert devices.mark_prepared(one, record)
    assert (len(told), len(streams)) == (1, 1)
    assert devices.mark_prepared(one, dict(record))
    assert (len(told), len(streams)) == (1, 1), "nothing new: nobody is told"
    assert devices.mark_prepared(one, dict(record, cloudPass={"state": "ok", "cloud": True}))
    assert (len(told), len(streams)) == (2, 2), "a real change is told"
    kept = next(x for x in devices.items if x["id"] == one)["openipcIdentity"]["prepared"]
    assert kept["cloudPass"]["cloud"] is True


def test_the_same_record_still_brings_a_missing_stream_and_a_camera_being_added_home(station):
    devices, (one, _) = station
    devices.mark_prepared(one, {"v": 3})
    devices.set_onboarding(one, "adding")
    devices.mark_prepared(one, {"v": 3})
    assert next(x for x in devices.items if x["id"] == one)["onboardingState"] == "ready"
    bare = devices.addDevice("Camera 3", "Camera", "192.168.1.43", 80, "Network", "")
    for _ in range(2):
        devices.mark_prepared(bare, {"v": 3})
        assert len([s for s in devices.streams if s["device_id"] == bare]) == 1


def _from_the_group(devices, did, **more):
    record = next(x for x in devices.group_records() if x["id"] == did)
    return dict(json.loads(json.dumps(record)), addedBy="Орел", links={}, **more)


def test_another_pc_s_look_at_a_camera_does_not_rebuild_the_screen(station):
    """In a group each look of one PC (every 30 minutes, every 5 while the cloud is not ready) came to the others as a
    changed camera, and their whole screen was rebuilt for the time of the look alone."""
    devices, (one, _) = station
    devices.mark_prepared(one, {"v": 3, "peers": {"state": "same", "sig": "s", "at": 1000}})
    sync = GroupSync(devices, lambda _did: {}, lambda *_: False)
    devices.apply_group_record(_from_the_group(devices, one))  # who added it: news, told once
    sync.apply([_from_the_group(devices, one)])
    told, streams = _count(devices.changed), _count(devices.streamsChanged)

    def kept():
        return next(x for x in devices.items if x["id"] == one)["openipcIdentity"]["prepared"]["peers"]

    for at in (1300, 1600):
        record = _from_the_group(devices, one)
        record["identity"]["prepared"]["peers"]["at"] = at
        sync.apply([record])
        assert kept()["at"] == at, "this PC knows the camera was looked at"
        assert one not in [c["id"] for c in sync.changes()], "and does not send it back"
    assert (len(told), len(streams)) == (0, 0)
    devices._load()
    assert kept()["at"] == 1600, "written down"


@pytest.mark.parametrize("what", ["name", "host", "archived", "streams", "stations", "adder", "found"])
def test_a_real_change_from_the_group_is_still_told(station, what):
    devices, (one, _) = station
    devices.mark_prepared(one, {"v": 3, "peers": {"state": "same", "sig": "s", "at": 1000}})
    devices.apply_group_record(_from_the_group(devices, one))
    told = _count(devices.changed)
    record = _from_the_group(devices, one)
    peers = record["identity"]["prepared"]["peers"]
    peers["at"] = 1300
    if what == "name":
        record["name"] = "Сокіл"
    elif what == "host":
        record["host"] = "192.168.1.77"
    elif what == "archived":
        record["archived"] = True
    elif what == "streams":
        record["streams"][0]["path"] = "/stream=1"
    elif what == "stations":
        peers["sig"] = "s2"
    elif what == "adder":
        record["addedBy"] = "Беркут"
    else:
        record["identity"]["onboardingState"] = "found"
    assert devices.apply_group_record(record)
    assert len(told) == 1
    if what == "name":
        assert next(x for x in devices.items if x["id"] == one)["name"] == "Сокіл"
