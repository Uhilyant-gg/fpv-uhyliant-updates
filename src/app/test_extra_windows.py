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
        "map",
    ], "not the main one; the map too (the zone's tile is the camera's switch, not a source)"
    assert all(s["slot"] == -1 for s in rt.sources)
    assert [s["number"] for s in rt.sources] == [2, 3, 4, 5, 0], "told apart by number; the map has none"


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
    assert [s["slot"] for s in rt.sources] == [-1, 0, 2, -1, -1]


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
    t = 1e-5  # touching (flush, places rounded to 6 decimals) is not overlapping
    return (
        a["x"] < b["x"] + b["w"] - t
        and b["x"] < a["x"] + a["w"] - t
        and a["y"] < b["y"] + bh - t
        and b["y"] < a["y"] + ah - t
    )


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


def test_camera_2_pc_levels_only_when_set(tmp_path):
    """Owner 2026-12-17: brightness/contrast/saturation of camera 2 on this PC only when its USB device cannot; −100…100,
    0 = as sent (then not in the display at all)."""
    rt, pip, _, _ = thermal_rt(tmp_path)
    rt.setDisplay("uh-thermal", "pcBrightness", 30)
    rt.setDisplay("uh-thermal", "pcContrast", -500)
    rt.setDisplay("uh-thermal", "pcSaturation", "x")
    assert rt.display("uh-thermal") == {
        "fill": False,
        "osd": False,
        "antifog": False,
        "pcBrightness": 30,
        "pcContrast": -100,
    }
    rt.setDisplay("uh-thermal", "antifog", True)
    # another device in its place: the levels were the first one's, «Антитуман» is the window's
    pip.deviceId = "32c9:2004"
    assert rt.display("uh-thermal") == {"fill": False, "osd": False, "antifog": True}
    rt.setDisplay("uh-thermal", "pcBrightness", -20)
    pip.deviceId = ""
    rt.setDisplay("uh-thermal", "pcBrightness", 70)
    assert "pcBrightness" not in rt.display("uh-thermal"), "no device: nobody's levels"
    pip.deviceId = "534d:0021"
    assert rt.display("uh-thermal")["pcBrightness"] == 30
    rt.setDisplay("uh-thermal", "pcBrightness", 0)
    assert "pcBrightness" not in rt.display("uh-thermal")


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
    # camera 2 (the USB device's own stream, owner 2026-12-16): its own presets on channel 1
    assert channel_for({"id": "uh-thermal", "kind": "thermal"}) == 1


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
                {"streamId": "sub", "x": 0.12, "y": 0.15, "w": 0.3},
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
    assert abs(wa["x"] + wa["w"] - 1.0) < 1e-6 and abs(wa["y"]) < 1e-6, "first: flush in the top-right corner"
    assert abs(wb["x"] - wa["x"]) < 1e-6 and abs(wb["y"] - (wa["y"] + h)) < 1e-5, "next: right under it, no gap"
    assert abs(wc["x"] - wa["x"]) < 1e-6 and abs(wc["y"] - (wb["y"] + h)) < 1e-5


def test_the_zone_never_opens_a_window_of_the_station(tmp_path):
    """Owner 2026-12-10: one zoom window, the camera's: the «Зона» tile stays, a window of the station's never opens."""
    rt, _ = make(tmp_path)
    assert rt.open("zone") == -1 and rt.openCount == 0


def test_a_dragged_window_sticks_to_its_neighbour(tmp_path):
    rt, _ = make(tmp_path)
    a, b = rt.open("thermal"), rt.open("sub")
    wa = rt.windows[a]
    p = rt.snapped(b, wa["x"] + 0.004, wa["y"] + rt._height(wa["w"]) + 0.01, 0.3)
    assert abs(p["x"] - wa["x"]) < 1e-9 and abs(p["y"] - (wa["y"] + rt._height(wa["w"]))) < 1e-9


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
    sub, thermal, map_ = rt.open("sub"), rt.open("thermal"), rt.open("map")
    rt.place(thermal, 0.05, 0.05, 0.25)
    rt.setDetached(map_, True)
    rt.setFullscreen(sub, True)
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
    rt.open("sub")
    rt.close(rt.open("map"))
    again = restart(tmp_path)
    again.restoreSession()
    assert [w["streamId"] for w in again.windows if w["open"]] == ["sub"]
    rt.close(next(i for i, w in enumerate(rt.windows) if w["open"]))  # every window closed: only the main video
    third = restart(tmp_path)
    assert third.restoreSession() == 0 and third.openCount == 0


def test_a_closed_window_opens_again_where_it_was_closed_also_after_a_restart(tmp_path):
    """«Тести 2.1.13» item 18 (owner «ні»): the map closed and opened again came back in the default corner."""
    rt, _ = make(tmp_path)
    map_ = rt.open("map")
    rt.place(map_, 0.05, 0.40, 0.30)
    where = [w for w in shown(rt) if w[0] == "map"]
    rt.close(map_)
    assert rt.openCount == 0
    rt.open("map")
    assert [w for w in shown(rt) if w[0] == "map"] == where
    rt.close(next(i for i, w in enumerate(rt.windows) if w["open"]))
    again = restart(tmp_path)
    assert again.restoreSession() == 0, "closed stays closed"
    again.open("map")
    assert [w for w in shown(again) if w[0] == "map"] == where
    # A window never placed by the pilot still opens at the first free place.
    assert restart(tmp_path / "other").open("map") >= 0


def test_a_disconnect_keeps_the_session(tmp_path):
    rt, devices = make(tmp_path)
    rt.open("sub")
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
                {"streamId": "sub", "x": 0.69, "y": 0.3, "w": 0.32},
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
    rt.setWindowZoom(rt.open("map"), 4.0, 0.0, 0.0)  # the map has no wheel zoom of the window
    again = restart(tmp_path)
    assert again.mainZoom == {"f": 3.0, "rx": 0.2, "ry": 0.5}
    again.restoreSession()
    zooms = {w["streamId"]: w["zoom"] for w in again.windows if w["open"]}
    assert zooms == {"thermal": {"f": 2.5, "rx": 0.1, "ry": 0.3}, "map": None}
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


class Pip(QObject):
    """camera_pip as extra_windows sees it: a USB device plugged in («Камера 2 · USB»), sent while its window is open."""

    changed = Signal()

    def __init__(self):
        super().__init__()
        self.available = True
        self.label = "Камера 2 · USB"
        self.deviceId = "534d:0021"
        self.shown = []
        self.notSendingWhy = ""

    @property
    def sending(self):
        return bool(self.shown and self.shown[-1])

    def set_shown(self, on):
        if not self.shown or self.shown[-1] != bool(on):
            self.shown.append(bool(on))


class Thermal(QObject):
    changed = Signal()

    def __init__(self, pip):
        super().__init__()
        self.pip = pip
        self.url = "file:///C:/x/push-c1-thermal.sdp"
        self.live = True
        self.kbps = 410
        self.windows = None


def thermal_rt(tmp_path, on=True):
    from extra_windows import THERMAL_ID

    rt, devices = make(tmp_path)
    pip = Pip()
    pip.available = on
    thermal = Thermal(pip)
    rt.attach_thermal(thermal)
    rt.restoreSession()
    return rt, pip, thermal, THERMAL_ID


def test_camera_2_usb_opens_by_itself_top_right_and_is_sent_while_open(tmp_path):
    """Owner 2026-12-16: the USB device is one more camera of the drone, «Камера 2 · USB»; the camera sends it only
    while its window is open (the tile green)."""
    rt, pip, thermal, tid = thermal_rt(tmp_path)
    assert thermal.windows is rt
    win = next(w for w in rt.windows if w["open"])
    assert win["streamId"] == tid and win["url"] == thermal.url and win["state"] == "playing"
    assert win["streamKind"] == "thermal" and win["kind"] == "video" and win["number"] >= 2
    assert win["w"] == 0.25 and abs(win["x"] + win["w"] - 1.0) < 0.05 and win["y"] < 0.05  # top right, 25 %
    source = next(s for s in rt.sources if s["id"] == tid)
    assert source["name"] == "Камера 2 · USB" and source["sending"] is True and pip.shown == [True]
    thermal.live = False
    assert rt.windows[rt._thermal_index()]["state"] == "connecting"


def test_camera_2_player_opens_again_after_its_error(tmp_path):
    """Bench 2.1.33: after a camera restart camera 2 began sending a few seconds after its window opened; the player
    gave up at 2 s and the window's retry never opened it again («немає сигналу · відновлюю» all flight). The retry
    now re-opens the window's player (its loopback, the newest port in its SDP); a closed window is left alone."""
    rt, pip, thermal, tid = thermal_rt(tmp_path)
    index = rt._thermal_index()
    assert rt.reconnect(index) is True
    rt.close(index)
    assert rt.reconnect(index) is False


def test_camera_2_retry_is_the_same_for_a_uvc_camera_and_absent_without_one(tmp_path):
    """Universality (owner 2026-12-17): camera 2 may be a grabber, a UVC camera or none at all."""
    rt, pip, thermal, tid = thermal_rt(tmp_path)
    pip.label = "USB Camera · USB"  # a UVC camera: the same own stream, the same window
    pip.changed.emit()
    index = rt._thermal_index()
    assert index >= 0 and rt.reconnect(index) is True
    rt2, pip2, _thermal2, _ = thermal_rt(tmp_path / "none", on=False)  # no USB device: no camera 2 window at all
    assert rt2._thermal_index() == -1


def test_closing_camera_2_stops_the_stream_and_it_stays_listed(tmp_path):
    rt, pip, thermal, tid = thermal_rt(tmp_path)
    rt.close(rt._thermal_index())
    assert pip.shown[-1] is False and rt._thermal_index() == -1
    source = next(s for s in rt.sources if s["id"] == tid)
    assert source["slot"] == -1 and source["sending"] is False, "listed, not green"
    pip.changed.emit()  # the next poll: the pilot closed it, it does not open by itself
    assert rt._thermal_index() == -1
    rt2, _ = make(tmp_path)  # a restart: still closed by the pilot
    pip2 = Pip()
    rt2.attach_thermal(Thermal(pip2))
    rt2.restoreSession()
    assert rt2._thermal_index() == -1 and pip2.shown in ([], [False])
    assert rt.open(tid) >= 0 and pip.shown[-1] is True, "opened by the pilot: sent again"
    rt.suspend()  # «Вийти»: the window goes, the camera holds it
    assert pip.shown[-1] is False


def test_unplugged_camera_2_goes_from_the_list(tmp_path):
    rt, pip, thermal, tid = thermal_rt(tmp_path)
    pip.available = False
    pip.changed.emit()
    assert rt._thermal_index() == -1 and not any(s["id"] == tid for s in rt.sources)


def test_no_usb_device_no_camera_2(tmp_path):
    rt, pip, thermal, tid = thermal_rt(tmp_path, on=False)
    assert rt._thermal_index() == -1 and rt.open(tid) == -1
    assert not any(s["id"] == tid for s in rt.sources)


def test_the_thermal_window_tells_the_flight_bar_its_bitrate(tmp_path):
    """Bench 2.1.31: row 2 of the flight bar said «— Мбіт/с» while ~0,4 Мбіт/с of the thermal stream came."""
    rt, pip, thermal, tid = thermal_rt(tmp_path)
    win = rt.windows[rt._thermal_index()]
    assert win["kbps"] == 410
    assert all(w["kbps"] == 0 for w in rt.windows if not w["open"])


def test_camera_2s_window_carries_why_nothing_comes(tmp_path):
    """Bench 2.1.47: «Обладнання» said «підключення…» though the camera had told why (HardwareCheck reads these)."""
    rt, pip, thermal, tid = thermal_rt(tmp_path)
    index = rt._thermal_index()
    assert rt.windows[index]["why"] == rt.windows[index]["rest"] == ""
    pip.cannotWhy, pip.pauseWhy = "не надсилає: формат", ""
    assert rt.windows[index]["why"] == "не надсилає: формат" and rt.windows[index]["rest"] == ""
    pip.cannotWhy, pip.pauseWhy = "", "пауза — камера гаряча"
    assert rt.windows[index]["why"] == "" and rt.windows[index]["rest"] == "пауза — камера гаряча"
    assert all(not w["why"] and not w["rest"] for w in rt.windows if not w["open"])


def _geometry(rt, tid):
    win = next(w for w in rt.windows if w["open"] and w["streamId"] == tid)
    return {k: win[k] for k in ("x", "y", "w", "h", "free", "locked", "detached", "fullscreen", "zoom")}


def _resized_thermal(tmp_path, closed_before=True):
    """The pilot closes and reopens camera 2 once (an old «closed» record stays), then unlocks and resizes it."""
    rt, pip, thermal, tid = thermal_rt(tmp_path)
    if closed_before:
        rt.close(rt._thermal_index())
        rt.open(tid)
    rt.open("map")
    index = rt._thermal_index()
    rt.setLocked(index, False)
    rt.finishResize(index, 0.05, 0.45, 0.42, 0.40, 0.0, "rb", True)
    rt.setWindowZoom(index, 2.0, 0.25, 0.25)
    rt.setLocked(index, True)
    return rt, pip, thermal, tid


def _leave_and_enter(rt, pip):
    """«Вийти», then «▶»: the camera tells about its USB device only a moment after the flight screen is there."""
    rt.suspend()
    pip.available = False
    pip.changed.emit()
    rt.restoreSession()
    rt.place(0, 0.7, 0.0, 0.25)  # something is written before the camera answers (another window moved or fitted)
    pip.available = True
    pip.changed.emit()


def test_camera_2_keeps_its_size_when_the_flight_screen_is_entered_again(tmp_path):
    """Owner, station 2.1.32: «після перезаходу в польотний екран розмір вікна камери 2 не зберігається»."""
    rt, pip, thermal, tid = _resized_thermal(tmp_path)
    before = _geometry(rt, tid)
    assert (before["w"], before["h"]) == (0.42, 0.40)
    _leave_and_enter(rt, pip)
    assert _geometry(rt, tid) == before
    _leave_and_enter(rt, pip)
    assert _geometry(rt, tid) == before


def test_camera_2_keeps_its_size_after_a_station_restart_and_a_reconnect(tmp_path):
    rt, pip, thermal, tid = _resized_thermal(tmp_path, closed_before=False)
    before = _geometry(rt, tid)
    rt.suspend()
    rt2, _ = make(tmp_path)
    pip2 = Pip()
    pip2.available = False
    rt2.attach_thermal(Thermal(pip2))
    rt2.restoreSession()
    pip2.available = True
    pip2.changed.emit()
    assert _geometry(rt2, tid) == before
    pip2.available = False  # unplugged, or the camera stopped answering for a while
    pip2.changed.emit()
    pip2.available = True
    pip2.changed.emit()
    assert _geometry(rt2, tid) == before


def test_showing_the_windows_does_not_read_the_disk_every_time(tmp_path, monkeypatch):
    # Bench 2.1.44, bug 5: the screen stood 397 ms at the flight's start inside display() → the store's file.
    import extra_windows

    reads = []
    real = extra_windows.read_json_dict
    monkeypatch.setattr(extra_windows, "read_json_dict", lambda path: reads.append(path) or real(path))
    rt, _ = make(tmp_path)
    rt.setDisplay("main", "fill", True)
    reads.clear()
    for _ in range(50):
        assert rt.mainDisplay["fill"] is True and rt.mainZoom["f"] == 1.0
        assert rt.windows and rt.display("sub")["fill"] is False
    assert reads == [], "what was just written is known"
    rt.display("main")["fill"] = False
    rt._camera_data(sure=True)["display"]["main"]["fill"] = False
    assert rt.mainDisplay["fill"] is True, "a caller's copy never changes what is kept"


def test_reading_one_cameras_windows_never_copies_the_settings_of_all_cameras(tmp_path, monkeypatch):
    # Audit 2.1.48, P1: every read deep-copied the whole file; one answer of camera 2 made 38-76 reads, 170-345 ms on
    # the screen's thread with 40 saved cameras. Counted in copies, not milliseconds, so the test cannot flake.
    import json

    import extra_windows

    rt, _ = make(tmp_path)
    rt.setDisplay("main", "fill", True)
    entry = {"display": {"main": {"fill": True}}, "session": [{"streamId": "sub", "x": 0.1, "y": 0.1, "w": 0.3}]}
    data = json.loads(rt._path.read_text(encoding="utf-8"))
    data.update({"camera-%d" % i: entry for i in range(40)})
    rt._path.write_text(json.dumps(data), encoding="utf-8")
    assert rt._camera_data(sure=True)["display"]["main"]["fill"] is True  # the file as it is now
    copies = []
    real = extra_windows.copy.deepcopy
    monkeypatch.setattr(extra_windows.copy, "deepcopy", lambda value, *a: copies.append(1) or real(value, *a))
    for _ in range(50):
        assert rt.mainDisplay["fill"] is True and rt.mainZoom["f"] == 1.0
        assert rt.windows is not None and rt.display("sub")["fill"] is False and rt.sources is not None
    assert copies == []
    rt.setDisplay("main", "fill", False)  # a write still works on a copy of its own
    assert copies and rt.mainDisplay["fill"] is False


def test_camera_2_answers_that_change_nothing_do_not_make_the_screen_read_everything_again(tmp_path):
    # Audit 2.1.48, P2: each answer came twice (thermal.changed is passed on as pip.changed) and each was announced.
    rt, _ = make(tmp_path)
    pip = Pip()
    pip.available = True
    rt.attach_thermal(Thermal(pip))
    told = []
    rt.changed.connect(lambda: told.append(1))
    pip.changed.emit()
    first = len(told)
    for _ in range(20):
        pip.changed.emit()
        rt._thermal.changed.emit()
    assert len(told) == first, "the same answer again: nothing to redraw"
    pip.available = False
    pip.changed.emit()
    assert len(told) > first, "a real change is told at once"
    # Told something else in between (another window moved): the next answer of camera 2 is told again, or the
    # screen would keep what the other change showed.
    pip.available = True
    pip.changed.emit()
    seen = len(told)
    rt.changed.emit()
    pip.changed.emit()
    assert len(told) == seen + 2


def test_a_file_changed_by_the_accounts_sync_or_a_restore_is_read_again(tmp_path):
    import json

    rt, _ = make(tmp_path)
    rt.setDisplay("main", "fill", True)
    assert rt.mainDisplay["fill"] is True
    other = {"c1": {"display": {"main": {"fill": False, "osd": True}}}, "c9": {}}
    (tmp_path / "windows.json").write_text(json.dumps(other), encoding="utf-8")
    rt._in_background = lambda work: work()  # the look every FILE_LOOK_S, here at once
    rt._looked_at = -1e9
    assert rt.mainDisplay["fill"] is False
    (tmp_path / "windows.json").unlink()
    rt._looked_at = -1e9
    assert rt.mainDisplay == rt.display("nothing"), "no file: the defaults"


def test_the_screens_thread_never_looks_at_the_disk_for_the_window_places(tmp_path):
    """Bench 2.1.45: a look at the file many times a second on the GUI thread stood the picture for 56–150 ms."""
    import json
    import threading

    rt, _ = make(tmp_path)
    rt.setMainZoom(2, 0.1, 0.1)  # the file is there
    looks = []
    inner = rt._file_mark
    rt._file_mark = lambda: (looks.append(threading.current_thread() is threading.main_thread()), inner())[1]
    now = [1000.0]
    rt._clock, rt._looked_at = lambda: now[0], 1000.0
    for _ in range(50):
        rt._camera_data()
        now[0] += 0.05
    for thread in [t for t in threading.enumerate() if t.name == "windows-file"]:
        thread.join(5)
    assert looks and not any(looks), "looked at in a thread of its own, about once in two seconds"
    assert len(looks) <= 2, looks

    # The account's sync wrote the file: seen soon, and never written over by a save made before it was seen.
    path = tmp_path / "windows.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    path.write_text(json.dumps({**data, "another-camera": {"usbOff": True}}), encoding="utf-8")
    rt.setMainZoom(3, 0.1, 0.1)
    assert json.loads(path.read_text(encoding="utf-8"))["another-camera"] == {"usbOff": True}
    path.write_text(json.dumps({"another-camera": {"usbOff": False}, "padding": {}}), encoding="utf-8")
    rt._in_background = lambda work: work()
    now[0] += 5
    rt._load()
    assert rt._load()["another-camera"] == {"usbOff": False}


def test_camera_2s_window_follows_a_swapped_device(tmp_path):
    """Card out, a USB camera in: the same window at the same place, with the new one's name and reason."""
    rt, pip, _, tid = thermal_rt(tmp_path)
    rt.place(rt._thermal_index(), 0.1, 0.5, 0.3)
    was = rt.windows[rt._thermal_index()]
    pip.available = False
    pip.changed.emit()
    assert rt._thermal_index() < 0
    pip.available, pip.label, pip.deviceId = True, "Тепловізор · USB", "32c9:2004"
    pip.cannotWhy = "не надсилає: дає лише MJPG"
    pip.changed.emit()
    win = rt.windows[rt._thermal_index()]
    assert (win["x"], win["y"], win["w"]) == (was["x"], was["y"], was["w"])
    assert win["name"] == "Тепловізор · USB" and "MJPG" in win["why"]
    pip.label, pip.deviceId, pip.cannotWhy = "Камера 2 · USB", "534d:0021", ""  # swapped between two looks
    pip.changed.emit()
    win = rt.windows[rt._thermal_index()]
    assert win["name"] == "Камера 2 · USB" and win["why"] == ""


def test_a_camera_2_the_drone_had_keeps_its_button_and_window_when_it_is_gone(tmp_path):
    """Bench 2.1.50, fault B: the thermal camera went deaf and its button and window vanished without a word."""
    rt, pip, thermal, tid = thermal_rt(tmp_path)
    pip.listed = True  # camera_pip: the flown drone had a camera 2
    pip.cannotWhy = pip.notSendingWhy = "не надсилає: USB-камера не відповідає, камера дрона пробує повернути її"
    pip.available = False
    thermal.live = False
    pip.changed.emit()
    index = rt._thermal_index()
    assert index >= 0, "the window stays where it was"
    assert rt.windows[index]["why"] == pip.cannotWhy and rt.windows[index]["state"] == "connecting"
    source = next(s for s in rt.sources if s["id"] == tid)
    assert source["lost"] is True and source["sending"] is False and source["why"] == pip.cannotWhy
    rt.close(index)  # the pilot puts the dead window away: the button stays, dimmed
    source = next(s for s in rt.sources if s["id"] == tid)
    assert rt._thermal_index() == -1 and source["lost"] is True and source["slot"] == -1
    pip.changed.emit()
    assert rt._thermal_index() == -1, "nothing opens by itself while camera 2 is not there"
    pip.available, thermal.live = True, True  # it is back: its window too, by itself
    pip.cannotWhy = pip.notSendingWhy = ""
    pip.changed.emit()
    source = next(s for s in rt.sources if s["id"] == tid)
    assert rt._thermal_index() >= 0 and source["lost"] is False


def test_a_flight_that_starts_without_its_camera_2_lists_it_and_opens_no_window(tmp_path):
    from extra_windows import THERMAL_ID

    rt, _devices = make(tmp_path)
    pip = Pip()
    pip.available, pip.listed = False, True
    rt.attach_thermal(Thermal(pip))
    rt.restoreSession()
    pip.changed.emit()
    source = next(s for s in rt.sources if s["id"] == THERMAL_ID)
    assert source["lost"] is True and rt._thermal_index() == -1
    assert rt.open(THERMAL_ID) >= 0, "the pilot may open it to read why"
