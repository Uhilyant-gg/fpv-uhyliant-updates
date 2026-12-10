from PySide6.QtCore import QObject, Signal

from extra_windows import MAX_WINDOWS, ExtraWindowsRuntime


class Devices(QObject):
    changed = Signal()
    streamsChanged = Signal()

    def __init__(self):
        super().__init__()
        self.activeId = "c1"
        self.activeStreams = [
            {"id": "main", "name": "Основний", "kind": "main", "enabled": True},
            {"id": "sub", "name": "Другий", "kind": "sub", "enabled": True},
            {"id": "thermal", "name": "Тепловізор", "kind": "thermal", "enabled": True},
            {"id": "cam2", "name": "Задня камера", "kind": "sub", "enabled": True},
            {"id": "cam3", "name": "Нижня камера", "kind": "sub", "enabled": True},
        ]


class Workspace(QObject):
    changed = Signal()
    state = {"primaryId": "main"}


class Runtime(QObject):
    changed = Signal()

    def __init__(self, ok=True):
        super().__init__()
        self.ok = ok
        self.url = ""
        self.state = "stopped"
        self.stopped = 0
        self.host_resolver = None

    def prepare(self, stream_id):
        if self.ok:
            self.url, self.state = f"rtsp://cam/{stream_id}", "ready"
        return self.ok

    def stop(self):
        self.stopped += 1
        self.url, self.state = "", "stopped"


def make(tmp_path, ok=True):
    devices = Devices()
    rt = ExtraWindowsRuntime(devices, Workspace(), tmp_path / "windows.json", runtime_factory=lambda: Runtime(ok))
    return rt, devices


def test_sources_are_the_cameras_other_streams(tmp_path):
    rt, _ = make(tmp_path)
    assert [s["id"] for s in rt.sources] == [
        "sub",
        "thermal",
        "cam2",
        "cam3",
        "zone",
        "map",
    ], "not the main one; the zone and the map too"
    assert all(s["slot"] == -1 for s in rt.sources)
    assert [s["number"] for s in rt.sources] == [2, 3, 4, 5, 0, 0], "told apart by number; the zone and map have none"


def test_windows_carry_the_stream_number_and_kind(tmp_path):
    rt, _ = make(tmp_path)
    rt.open("thermal")
    assert (rt.windows[0]["number"], rt.windows[0]["streamKind"]) == (3, "thermal")


def test_plus_opens_up_to_three_windows_and_minus_stops_the_stream(tmp_path):
    rt, _ = make(tmp_path)
    assert rt.open("thermal") == 0
    assert rt.open("thermal") == 0, "already open: the same window"
    assert rt.open("sub") == 1 and rt.open("cam2") == 2
    assert rt.open("cam3") == -1, "at most three windows"
    assert rt.openCount == MAX_WINDOWS
    assert rt.windows[0]["url"] == "rtsp://cam/thermal" and rt.windows[0]["name"] == "Кам " + str(
        rt.windows[0]["number"]
    ), "named by number, not «Тепловізор»"
    assert rt.open("main") == -1, "the main stream is on the big screen already"
    rt.close(1)
    assert rt.openCount == 2 and rt._runtimes[1].stopped == 1, "a closed stream is stopped: no bitrate"
    assert [s["slot"] for s in rt.sources] == [-1, 0, 2, -1, -1, -1]


def test_new_windows_do_not_cover_each_other(tmp_path):
    rt, _ = make(tmp_path)
    rt.open("sub")
    rt.open("thermal")
    a, b = rt.windows[0], rt.windows[1]
    assert (a["x"], a["y"]) != (b["x"], b["y"])


def test_the_pilot_places_windows_within_the_area(tmp_path):
    rt, _ = make(tmp_path)
    rt.open("sub")
    rt.place(0, 0.95, -0.2, 0.9)
    w = rt.windows[0]
    assert w["w"] == 0.7 and abs(w["x"] - 0.3) < 1e-9 and w["y"] == 0.0, "kept on screen, not too big"
    rt.place(0, 0.1, 0.5, 0.01)
    assert rt.windows[0]["w"] == 0.12, "not too small to see"


def test_fullscreen_detach_and_last_used_for_tab(tmp_path):
    rt, _ = make(tmp_path)
    rt.open("sub")
    rt.open("thermal")
    assert rt.lastUsed == 1
    rt.touch(0)
    assert rt.lastUsed == 0
    rt.setFullscreen(0, True)
    assert rt.windows[0]["fullscreen"]
    rt.setDetached(0, True)
    assert rt.windows[0]["detached"] and not rt.windows[0]["fullscreen"]
    rt.close(0)
    assert rt.lastUsed == 1


def test_a_stream_that_cannot_start_opens_no_window(tmp_path):
    rt, _ = make(tmp_path, ok=False)
    assert rt.open("sub") == -1 and rt.openCount == 0


def test_another_camera_closes_the_windows(tmp_path):
    rt, devices = make(tmp_path)
    rt.open("sub")
    devices.activeId = "c2"
    devices.changed.emit()
    assert rt.openCount == 0


def overlap(a, b, aspect):
    ah, bh = a["w"] * 9 / 16 * aspect, b["w"] * 9 / 16 * aspect
    return a["x"] < b["x"] + b["w"] and b["x"] < a["x"] + a["w"] and a["y"] < b["y"] + bh and b["y"] < a["y"] + ah


def no_overlaps(rt):
    shown = [w for w in rt.windows if w["open"]]
    return all(not overlap(a, b, rt._aspect) for i, a in enumerate(shown) for b in shown[i + 1 :])


def test_windows_never_lie_over_each_other(tmp_path):
    rt, _ = make(tmp_path)
    rt.open("sub")
    rt.open("thermal")
    rt.open("cam2")
    assert rt.openCount == 3 and no_overlaps(rt), "opened next to each other"
    first = dict(rt.windows[0])
    rt.place(1, first["x"] + 0.02, first["y"] + 0.02, 0.3)
    assert no_overlaps(rt), "dropped onto another: it stops next to it"
    rt.place(2, 0.0, 0.0, 0.7)
    assert no_overlaps(rt), "made too big: it gets smaller instead of covering"
    rt.setAspect(1.3)
    assert no_overlaps(rt), "a taller screen: still apart"
    assert all(w["y"] + w["w"] * 9 / 16 * 1.3 <= 1.0 + 1e-9 for w in rt.windows if w["open"]), "and on screen"


def test_a_window_with_room_stays_where_the_pilot_put_it(tmp_path):
    rt, _ = make(tmp_path)
    rt.open("sub")
    rt.open("thermal")
    rt.place(1, 0.05, 0.5, 0.25)
    w = rt.windows[1]
    assert (round(w["x"], 3), round(w["y"], 3), w["w"]) == (0.05, 0.5, 0.25)


def test_the_map_is_a_window_that_spends_no_bitrate(tmp_path):
    rt, _ = make(tmp_path)
    assert rt.open("map") == 0
    w = rt.windows[0]
    assert w["kind"] == "map" and w["name"] == "Мапа" and w["url"] == ""
    assert rt._runtimes[0].url == "", "no video stream was started for the map"
    rt.close(0)
    assert rt._runtimes[0].stopped == 0


def test_each_stream_has_its_own_way_of_showing(tmp_path):
    from extra_windows import DISPLAY_DEFAULT

    rt, _ = make(tmp_path)
    assert rt.display("thermal") == DISPLAY_DEFAULT == {"fill": False, "osd": False, "antifog": False}
    rt.setDisplay("thermal", "fill", True)
    rt.setDisplay("thermal", "unknown", 1)
    rt.setDisplay("thermal", "osd", True)
    rt.setDisplay("thermal", "antifog", 1)
    assert rt.display("thermal") == {"fill": True, "osd": True, "antifog": True}
    rt.open("thermal")
    assert rt.windows[0]["display"] == {"fill": True, "osd": True, "antifog": True}
    assert rt.display("sub") == DISPLAY_DEFAULT, "other streams are untouched"


def test_this_pcs_own_picture_settings_are_gone(tmp_path):
    """Owner (2026-12-10, his recording of 2.1.5): «приберай, але потрібно щоб був антитуман» — the camera's own picture
    is the one; a brightness of −95 kept from before darkened his video. Old values are ignored and dropped, «Антитуман»
    stays."""
    from extra_windows import RETIRED_PICTURE_KEYS

    rt, _ = make(tmp_path)
    rt.setDisplay("thermal", "fill", True)
    entry = rt._camera_data()
    entry["display"]["thermal"].update({"brightness": -95, "sharpness": 40, "antifog": True})
    entry["display"]["main"] = {"contrast": 30, "gamma": 10}
    rt._write_camera(entry)
    assert rt.display("thermal") == {"fill": True, "osd": False, "antifog": True}, "as the camera sends it + anti-fog"
    assert rt.mainDisplay == {"fill": False, "osd": False, "antifog": False} and "adjusted" not in rt.mainDisplay
    rt.setDisplay("thermal", "brightness", 50)  # no such setting any more
    assert "brightness" not in rt.display("thermal")
    rt.setDisplay("thermal", "osd", True)
    stored = rt._camera_data()["display"]
    assert not any(k in RETIRED_PICTURE_KEYS for saved in stored.values() for k in saved), stored
    assert not hasattr(rt, "resetPicture")


def test_which_camera_encoder_sends_a_stream():
    from extra_windows import channel_for

    assert channel_for({"kind": "sub", "path": "/stream=1"}) == -1, "Uhiles has one stream"
    assert channel_for({"kind": "thermal", "path": "/thermal"}) == -1


def test_a_window_dropped_onto_another_stays_and_the_other_moves_aside(tmp_path):
    rt, _ = make(tmp_path)
    a, b = rt.open("thermal"), rt.open("sub")
    wa = dict(rt.windows[a])
    rt.place(b, wa["x"], wa["y"], wa["w"])
    wb = rt.windows[b]
    assert (round(wb["x"], 3), round(wb["y"], 3)) == (round(wa["x"], 3), round(wa["y"], 3)), "where the pilot put it"
    assert no_overlaps(rt) and rt.lastUsed == b


def test_a_window_back_from_its_own_windows_window_finds_a_free_place(tmp_path):
    rt, _ = make(tmp_path)
    a, b = rt.open("thermal"), rt.open("sub")
    rt.setDetached(a, True)
    rt.place(b, 0.69, 0.01, 0.3)  # the pilot moves another window where the first one stood
    rt.setDetached(a, False)
    assert no_overlaps(rt)


def test_resizing_stops_at_the_neighbour(tmp_path):
    rt, _ = make(tmp_path)
    a, b = rt.open("thermal"), rt.open("sub")
    wa, wb = rt.windows[a], rt.windows[b]
    limit = rt.maxWidth(a, wa["x"] + wa["w"], wa["y"])
    assert (
        limit < 0.7 and wa["y"] + rt._height(limit) <= wb["y"] - 0.006 + 1e-6
    ), "grows only down to the window under it"


def test_a_fourth_window_on_a_small_screen_makes_them_smaller_never_over_each_other(tmp_path):
    rt, _ = make(tmp_path)
    rt.setAspect(1.0)  # a narrow, tall area: three 0.3-wide windows do not fit in one column
    for stream in ("thermal", "sub", "map"):
        rt.open(stream)
    assert rt.openCount == 3 and no_overlaps(rt)
    rt.setAspect(4.0)  # a very low area
    assert no_overlaps(rt)


def test_saved_places_that_overlap_are_moved_apart_when_opened(tmp_path):
    rt, _ = make(tmp_path)
    rt._write_camera(
        {
            "session": [
                {"streamId": "thermal", "x": 0.1, "y": 0.1, "w": 0.3},
                {"streamId": "zone", "x": 0.12, "y": 0.15, "w": 0.3},
            ]
        }
    )
    assert rt.restoreSession() == 2 and no_overlaps(rt)


def test_setting_up_the_screen_offers_the_sample_streams_with_no_files(tmp_path):
    devices = Devices()
    devices.activeId = ""
    rt = ExtraWindowsRuntime(devices, Workspace(), tmp_path / "windows.json", runtime_factory=lambda: Runtime(False))
    rt.setDemo(True)
    assert [s["id"] for s in rt.sources] == [
        "demo-thermal",
        "zone",
        "map",
    ], "two streams, as on the camera; the main one is big"
    assert (
        rt.sources[0]["name"] == "Кам 2" and rt.sources[0]["channel"] == -1
    ), "a window's quality is not set by the station (Uhiles has one stream)"
    index = rt.open("demo-thermal")
    assert index >= 0, "a sample stream opens without a camera"
    win = rt.windows[index]
    assert (
        win["url"] == "" and win["state"] == "playing" and win["streamKind"] == "thermal"
    ), "a still picture, nothing plays"
    rt.setDemo(False)
    assert rt.openCount == 0 and "demo-thermal" not in [s["id"] for s in rt.sources], "leaving the set-up closes them"


def test_new_windows_go_top_right_then_each_right_under_the_one_before(tmp_path):
    rt, _ = make(tmp_path)
    a, b, c = rt.open("sub"), rt.open("thermal"), rt.open("cam2")
    wa, wb, wc = rt.windows[a], rt.windows[b], rt.windows[c]
    h = wa["w"] * 9 / 16 * rt._aspect
    assert abs(wa["x"] + wa["w"] - 0.99) < 1e-6 and abs(wa["y"] - 0.01) < 1e-6, "first: the top-right corner"
    assert abs(wb["x"] - wa["x"]) < 1e-6 and abs(wb["y"] - (wa["y"] + h + 0.006)) < 1e-6, "next: right under it"
    assert abs(wc["x"] - wa["x"]) < 1e-6 and abs(wc["y"] - (wb["y"] + h + 0.006)) < 1e-6


def test_the_zone_is_cut_from_the_main_video_and_spends_no_bitrate(tmp_path):
    rt, _ = make(tmp_path)
    assert rt.zone == {"x": 0.5, "y": 0.5, "f": 3.0}, "the middle of the video, 3× until the pilot chooses"
    index = rt.setZone(0.2, 0.7)
    assert index == 0, "a right click on the video opens the zone window"
    win = rt.windows[index]
    assert (win["kind"], win["streamKind"], win["name"], win["url"]) == ("zone", "zone", "Зона", "")
    assert rt._runtimes[index].url == "", "nothing is received for it: the station cuts it from the main video"
    assert rt.setZone(0.9, 0.1) == index, "a second right click moves the zone, the same window"
    assert (rt.zone["x"], rt.zone["y"]) == (0.9, 0.1)
    rt.setZoneFactor(20)
    assert rt.zone["f"] == 8.0, "at most 8×"
    rt.setZoneFactor(1)
    assert rt.zone["f"] == 2.0, "at least 2×"
    rt.close(index)
    assert rt._runtimes[index].stopped == 0, "no stream to stop"
    again = ExtraWindowsRuntime(Devices(), Workspace(), tmp_path / "windows.json", runtime_factory=Runtime)
    assert again.zone == {"x": 0.9, "y": 0.1, "f": 2.0}, "kept for the camera"


def test_a_right_click_aims_the_zone_tracker_and_it_runs_only_while_the_zone_is_open(tmp_path):
    """Owner (2026-12-07): the zone follows the ground the pilot right-clicked (zone_tracker.py)."""
    rt, _ = make(tmp_path)
    aimed = []
    rt.zoneAimed.connect(lambda x, y: aimed.append((round(x, 3), round(y, 3))))
    assert rt.zoneOpen is False
    index = rt.setZone(0.25, 0.75)
    assert aimed == [(0.25, 0.75)] and rt.zoneOpen is True
    rt.setZone(0.6, 0.4)
    assert aimed[-1] == (0.6, 0.4), "a new right click aims anew"
    rt.close(index)
    assert rt.zoneOpen is False


def test_the_zone_window_keeps_the_top_right_corner_free(tmp_path):
    rt, _ = make(tmp_path)
    index = rt.open("zone")
    win = rt.windows[index]
    height = win["w"] * 9 / 16 * rt._aspect
    assert win["x"] + win["w"] > 0.9 and win["y"] + height > 0.95, "bottom right: the top right is for the USB camera"
    assert rt.open("thermal") >= 0 and rt.windows[1]["y"] < 0.05, "other windows still start top right"


def test_a_dragged_window_sticks_to_its_neighbour(tmp_path):
    rt, _ = make(tmp_path)
    a, b = rt.open("thermal"), rt.open("sub")
    wa = rt.windows[a]
    p = rt.snapped(b, wa["x"] + 0.004, wa["y"] + rt._height(wa["w"]) + 0.006 + 0.01, 0.3)
    assert abs(p["x"] - wa["x"]) < 1e-9 and abs(p["y"] - (wa["y"] + rt._height(wa["w"]) + 0.006)) < 1e-9


def restart(tmp_path, devices=None):
    """The station started again: a new runtime on the same file."""
    devices = devices or Devices()
    return ExtraWindowsRuntime(devices, Workspace(), tmp_path / "windows.json", runtime_factory=lambda: Runtime(True))


def shown(rt):
    return sorted(
        (w["streamId"], round(w["x"], 4), round(w["y"], 4), round(w["w"], 4), w["fullscreen"], w["detached"])
        for w in rt.windows
        if w["open"]
    )


def test_the_last_session_comes_back_after_a_restart(tmp_path):
    """Owner, 2026-12-08: «станція має пам'ятати, як вікна були розташовані в останній сесії»."""
    rt, _ = make(tmp_path)
    zone, thermal, map_ = rt.open("zone"), rt.open("thermal"), rt.open("map")
    rt.place(thermal, 0.05, 0.05, 0.25)
    rt.setDetached(map_, True)
    rt.setFullscreen(zone, True)
    before = shown(rt)
    again = restart(tmp_path)
    assert again.openCount == 0, "nothing opens before the flight screen"
    told = []
    again.changed.connect(lambda: told.append(1))
    assert again.restoreSession() == 3
    assert len(told) == 1, "QML told once for the whole session, not once a window (2.1.2: ~420 ms at a start)"
    assert shown(again) == before
    assert again.restoreSession() == 0, "already open: nothing twice"


def test_a_window_the_pilot_closed_stays_closed(tmp_path):
    rt, _ = make(tmp_path)
    rt.open("zone")
    rt.close(rt.open("map"))
    again = restart(tmp_path)
    again.restoreSession()
    assert [w["streamId"] for w in again.windows if w["open"]] == ["zone"]
    rt.close(next(i for i, w in enumerate(rt.windows) if w["open"]))  # every window closed: only the main video
    third = restart(tmp_path)
    assert third.restoreSession() == 0 and third.openCount == 0


def test_a_disconnect_keeps_the_session(tmp_path):
    rt, devices = make(tmp_path)
    rt.open("zone")
    rt.open("thermal")
    before = shown(rt)
    rt.suspend()  # the drone disconnected
    assert rt.openCount == 0
    assert rt.restoreSession() == 2 and shown(rt) == before
    devices.activeId = "c2"  # another camera: its own windows (none), then back
    devices.changed.emit()
    assert rt.openCount == 0
    devices.activeId = "c1"
    devices.changed.emit()
    assert shown(rt) == before, "back to the camera: its windows again"


def test_a_session_from_a_bigger_screen_fits_without_overlaps(tmp_path):
    rt, _ = make(tmp_path)
    rt._write_camera(
        {
            "session": [
                {"streamId": "thermal", "x": 0.7, "y": 0.0, "w": 0.3},
                {"streamId": "cam2", "x": 0.7, "y": 0.6, "w": 0.3},
                {"streamId": "zone", "x": 0.69, "y": 0.3, "w": 0.32},
            ]
        }
    )
    rt.setAspect(0.8)  # a narrow, tall screen now: the saved places no longer fit
    assert rt.restoreSession() == 3 and no_overlaps(rt)
    for w in rt.windows:
        if w["open"]:
            assert 0 <= w["x"] and w["x"] + w["w"] <= 1.0001 and w["y"] >= 0


def test_zooms_come_back_with_the_camera(tmp_path):
    """The main video's wheel zoom per camera and a stream window's zoom in the session (owner, 2026-12-08)."""
    rt, _ = make(tmp_path)
    assert rt.mainZoom == {"f": 1.0, "rx": 0.0, "ry": 0.0}
    rt.setMainZoom(3.0, 0.2, 0.5)
    thermal = rt.open("thermal")
    rt.setWindowZoom(thermal, 2.5, 0.1, 0.3)
    rt.setWindowZoom(rt.open("zone"), 4.0, 0.0, 0.0)  # the zone keeps its own zoom
    again = restart(tmp_path)
    assert again.mainZoom == {"f": 3.0, "rx": 0.2, "ry": 0.5}
    again.restoreSession()
    zooms = {w["streamId"]: w["zoom"] for w in again.windows if w["open"]}
    assert zooms == {"thermal": {"f": 2.5, "rx": 0.1, "ry": 0.3}, "zone": None}
    rt.setWindowZoom(thermal, 1.0, 0.0, 0.0)  # back to 1×: nothing kept
    assert "zoom" not in restart(tmp_path)._camera_data()["session"][0]


def test_the_main_streams_gear_asks_the_camera_not_the_stream(tmp_path):
    """«Тести 2.1.3» (2026-12-10): the main stream's ⚙ gave the «Камера» block the stream's own id (a uuid); no camera
    has it, so the block never showed. It gets the camera's id now."""
    from pathlib import Path

    devices = Devices()
    for stream in devices.activeStreams:
        stream["device_id"] = "c1"
    rt = ExtraWindowsRuntime(devices, Workspace(), tmp_path / "windows.json", runtime_factory=lambda: Runtime(True))
    assert rt.mainId == "main" and rt.mainDeviceId == "c1"
    assert {s["deviceId"] for s in rt.sources if s["kind"] not in ("zone", "map")} == {"c1"}
    here = Path(__file__).parent
    sidebar = (here / "StreamsSidebar.qml").read_text(encoding="utf-8")
    panel = (here / "StreamSettingsPanel.qml").read_text(encoding="utf-8")
    assert "deviceId: extraWindows.mainDeviceId" in sidebar
    assert 'deviceId: root.ours ? (root.stream.deviceId || "") : ""' in panel
