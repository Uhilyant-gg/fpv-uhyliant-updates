"""Opening and leaving a flight: the screen stood for 0.15-0.25 s, a good part of it because everything heard the same news two
or three times (virtual camera, 2026-12-28). Each is told once, and a real change is still told."""

import re
from pathlib import Path

import pytest

import connection_profiles as cp
import devices as devices_module
from connections_runtime import ConnectionsRuntime
from devices_routeaware import Devices
from extra_windows import ExtraWindowsRuntime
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
    monkeypatch.setattr(rt, "_rebuild", lambda: (built.append(1), real()))
    for change in (lambda: devices.setActive(one), devices.clearActive):
        built.clear()
        change()
        assert len(built) == 1
    built.clear()
    devices.addStream(one, "third", "sub", 554, "/third", "rtsp")  # comes as streamsChanged alone
    assert len(built) == 1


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
