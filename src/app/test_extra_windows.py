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


def test_open_as_last_time_only_on_the_pilots_press(tmp_path):
    rt, devices = make(tmp_path)
    rt.open("thermal")
    rt.place(0, 0.05, 0.6, 0.25)
    rt.open("sub")
    rt.closeAll()
    assert rt.openCount == 0 and rt.canRestore
    again = ExtraWindowsRuntime(devices, Workspace(), tmp_path / "windows.json", runtime_factory=Runtime)
    assert again.openCount == 0, "nothing opens by itself"
    assert again.restoreLast() == 2
    w = again.windows[0]
    assert w["streamId"] == "thermal" and (w["x"], w["y"], w["w"]) == (0.05, 0.6, 0.25)
    assert not again.canRestore, "already open"


def test_a_stream_that_cannot_start_opens_no_window(tmp_path):
    rt, _ = make(tmp_path, ok=False)
    assert rt.open("sub") == -1 and rt.openCount == 0


def test_another_camera_closes_the_windows(tmp_path):
    rt, devices = make(tmp_path)
    rt.open("sub")
    devices.activeId = "c2"
    devices.changed.emit()
    assert rt.openCount == 0


def test_layout_presets_are_saved_and_applied_by_the_pilot(tmp_path):
    rt, _ = make(tmp_path)
    assert rt.saveLayout() == -1, "nothing open: nothing to save"
    rt.open("thermal")
    rt.place(0, 0.0, 0.0, 0.4)
    assert rt.saveLayout() == 0
    rt.open("sub")
    assert rt.saveLayout() == 1
    assert [x["name"] for x in rt.layouts] == ["Розташування 1", "Розташування 2"]
    assert [x["count"] for x in rt.layouts] == [1, 2]
    assert rt.layouts[0]["windows"] == [{"x": 0.0, "y": 0.0, "w": 0.4}], "a little picture of the arrangement"
    assert rt.applyLayout(0) == 1
    assert rt.openCount == 1 and rt.windows[0]["streamId"] == "thermal" and rt.windows[0]["w"] == 0.4
    rt.deleteLayout(0)
    assert [x["name"] for x in rt.layouts] == ["Розташування 2"]


def test_an_older_file_with_only_the_last_arrangement_still_restores(tmp_path):
    import json

    (tmp_path / "windows.json").write_text(json.dumps({"c1": [{"streamId": "sub", "x": 0.1, "y": 0.1, "w": 0.3}]}))
    rt, _ = make(tmp_path)
    assert rt.canRestore and rt.restoreLast() == 1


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
    assert rt.display("thermal") == dict(DISPLAY_DEFAULT, adjusted=False)
    assert "rotate" not in DISPLAY_DEFAULT and "mirror" not in DISPLAY_DEFAULT, "owner: not needed"
    rt.setDisplay("thermal", "fill", True)
    rt.setDisplay("thermal", "unknown", 1)
    rt.setDisplay("thermal", "osd", True)
    assert rt.display("thermal")["osd"] is True and rt.display("thermal")["fill"] is True
    assert rt.display("thermal")["adjusted"] is False, "fit/fill and the OSD do not change the picture"
    rt.setDisplay("thermal", "brightness", 250)
    rt.setDisplay("thermal", "contrast", -30.4)
    rt.setDisplay("thermal", "sharpness", -20)
    rt.setDisplay("thermal", "gamma", "nonsense")
    rt.setDisplay("thermal", "antifog", True)
    d = rt.display("thermal")
    assert (d["brightness"], d["contrast"], d["sharpness"], d["gamma"]) == (100, -30, 0, 0)
    assert d["antifog"] is True and d["adjusted"] is True
    rt.open("thermal")
    assert rt.windows[0]["display"]["brightness"] == 100
    assert rt.display("sub")["brightness"] == 0, "other streams are untouched"
    rt.resetPicture("thermal")
    d = rt.display("thermal")
    assert d["adjusted"] is False and d["fill"] is True and d["osd"] is True, "reset: only the picture"


def test_which_camera_encoder_sends_a_stream():
    from extra_windows import channel_for

    assert channel_for({"kind": "sub", "path": "/stream=1"}) == 1
    assert channel_for({"kind": "thermal", "path": "/thermal"}) == -1
    assert channel_for({"kind": "main", "path": "/stream=1"}) == 1


def test_ready_layouts_come_from_what_the_device_has(tmp_path):
    rt, devices = make(tmp_path)
    assert [x["key"] for x in rt.standardLayouts] == ["pip", "map", "row", "column"]
    assert rt.applyStandard("pip") == 1
    assert rt.windows[0]["streamId"] == "thermal", "a thermal camera first"
    assert rt.applyStandard("map") == 1 and rt.windows[0]["streamId"] == "map", "the others are closed"
    assert rt.applyStandard("row") == 3
    shown = [w for w in rt.windows if w["open"]] if "open" in rt.windows[0] else rt.windows
    assert {w["streamId"] for w in shown} == {"thermal", "sub", "map"}
    assert rt.applyStandard("nothing") == 0
    devices.activeStreams = devices.activeStreams[:1]
    assert [x["key"] for x in rt.standardLayouts] == ["map"], "with only the main video: the map alone"


def test_free_placement_keeps_the_drop_but_never_over_another_window(tmp_path):
    rt, _ = make(tmp_path)
    a, b = rt.open("thermal"), rt.open("sub")
    assert not rt.freePlacement
    rt.setFreePlacement(True)
    again, _ = make(tmp_path)
    assert again.freePlacement, "remembered"
    rt.place(b, 0.123, 0.4567, 0.21)
    wb = rt.windows[b]
    assert (round(wb["x"], 4), round(wb["y"], 4), wb["w"]) == (0.123, 0.4567, 0.21), "exactly there, no snapping"
    assert rt.snapped(b, 0.0031, 0.0042, 0.21) == {"x": 0.0031, "y": 0.0042}, "follows the mouse while dragged"
    wa = dict(rt.windows[a])
    rt.place(b, wa["x"] - 0.05, wa["y"] + 0.02, 0.21)
    assert no_overlaps(rt), "never over another window"
    assert (rt.windows[a]["x"], rt.windows[a]["y"], rt.windows[a]["w"]) == (
        wa["x"],
        wa["y"],
        wa["w"],
    ), "the other stays"
    wb = rt.windows[b]
    assert wb["w"] == 0.21 and abs(wb["x"] + wb["w"] + 0.006 - wa["x"]) < 1e-6, "stopped right next to it, own size"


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
            "last": [
                {"streamId": "thermal", "x": 0.1, "y": 0.1, "w": 0.3},
                {"streamId": "zone", "x": 0.12, "y": 0.15, "w": 0.3},
            ]
        }
    )
    assert rt.restoreLast() == 2 and no_overlaps(rt)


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
        rt.sources[0]["name"] == "Кам 2" and rt.sources[0]["channel"] == 2
    ), "the thermal camera's presets: USB on the camera"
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


def test_the_ready_column_puts_everything_top_right_one_under_another(tmp_path):
    rt, _ = make(tmp_path)
    assert rt.applyStandard("column") == 3
    wins = sorted((w for w in rt.windows if w["open"]), key=lambda w: w["y"])
    assert [w["streamId"] for w in wins][-1] == "map", "the map at the bottom of the column"
    assert len({round(w["x"], 3) for w in wins}) == 1 and abs(wins[0]["x"] + wins[0]["w"] - 0.99) < 0.002
    h = wins[0]["w"] * 9 / 16 * rt._aspect
    for upper, lower in zip(wins, wins[1:]):
        assert lower["y"] >= upper["y"] + h - 1e-6, "no window over another"
    assert wins[-1]["y"] + h <= 1.0 + 1e-6, "all on screen"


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
    assert again.restoreSession() == 3
    assert shown(again) == before
    assert again.restoreSession() == 0, "already open: nothing twice"


def test_a_window_the_pilot_closed_stays_closed(tmp_path):
    rt, _ = make(tmp_path)
    rt.open("zone")
    rt.close(rt.open("map"))
    again = restart(tmp_path)
    again.restoreSession()
    assert [w["streamId"] for w in again.windows if w["open"]] == ["zone"]
    rt.closeAll()  # «Тільки основне відео»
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
