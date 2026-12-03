import pytest
from PySide6.QtCore import QObject, Signal

import video_presets as vp


class Devices(QObject):
    changed = Signal()

    def __init__(self, active="c1"):
        super().__init__()
        self.activeId = active


class Connections:
    def __init__(self, host="10.147.17.5"):
        self.host = host

    def control_host(self, device_id):
        return self.host


def make(tmp_path, host="10.147.17.5", result=None):
    sent = []

    def apply(h, lines):
        sent.append((h, list(lines)))
        return result or {"state": "applied"}

    store = vp.VideoPresetStore(tmp_path / "video-presets.json")
    rt = vp.VideoPresetsRuntime(store, Devices(), Connections(host), apply, run_async=False)
    return rt, sent, store


def test_nine_slots_on_keys_2_to_0_with_defaults_from_the_weakest_link(tmp_path):
    rt, _, _ = make(tmp_path)
    keys = [s["key"] for s in rt.slots]
    assert keys == ["2", "3", "4", "5", "6", "7", "8", "9", "0"]
    assert rt.slots[0]["name"] == "Мінімум" and rt.slots[0]["bitrateKbps"] == 512
    assert rt.slots[8]["name"] == "Максимум" and rt.slots[8]["bitrateKbps"] == 6144
    assert not any(s["empty"] for s in rt.slots), "the station fills every slot by itself"
    assert rt.label == "Як у камері", "no preset yet: the camera keeps its own settings"


def test_applying_a_preset_writes_it_into_the_camera(tmp_path):
    rt, sent, store = make(tmp_path)
    assert rt.apply("6")
    assert sent == [
        (
            "10.147.17.5",
            [
                "cli -s .video0.rcMode cbr",
                "cli -s .video0.size 1280x720",
                "cli -s .video0.fps 30",
                "cli -s .video0.bitrate 2048",
                "cli -s .video0.gopSize 0.5",
                "killall -1 majestic",
                # then read back, to see what the camera really holds (owner, 2026-12-02)
                "cli -g .video0.codec",
                "cli -g .video0.size",
                "cli -g .video0.fps",
                "cli -g .video0.bitrate",
                "cli -g .video0.gopSize",
            ],
        )
    ]
    assert rt.activeKey == "6" and rt.label == "6 · Середній · 2 Мбіт/с"
    assert rt.message == "Пресет 6 «Середній» застосовано в камері" and rt.messageOk
    assert store.load()["c1"]["active"] == "6", "remembered for this camera"


def test_quick_bitrate_steps_mark_the_preset_as_changed(tmp_path):
    rt, sent, _ = make(tmp_path)
    rt.apply("6")
    assert rt.stepBitrate(-1)
    assert sent[-1][1] == ["cli -s .video0.bitrate 1536", "killall -1 majestic"]
    assert rt.label == "6 · Середній* · 1,5 Мбіт/с"
    rt.stepBitrate(+1)
    rt.stepBitrate(+1)
    assert rt.bitrateKbps == 2560
    assert not rt.setBitrate(50000), "out of range never reaches the camera"


def test_unreachable_camera_and_empty_slot_are_explained(tmp_path):
    rt, sent, _ = make(tmp_path, host="")
    assert not rt.apply("2")
    assert rt.message.startswith("Камера недоступна для керування")
    rt2, sent2, _ = make(tmp_path / "b")
    rt2.clearSlot("7")
    assert not rt2.apply("7") and rt2.message.startswith("Цей слот порожній")
    assert sent == [] and sent2 == []


def test_a_failed_apply_keeps_the_old_preset(tmp_path):
    rt, _, _ = make(tmp_path, result={"state": "no-access", "message": "Немає доступу"})
    rt.apply("3")
    assert rt.activeKey == "" and rt.message == "Немає доступу" and not rt.messageOk


def test_saving_and_clearing_slots_validates_values(tmp_path):
    rt, _, store = make(tmp_path)
    good = {"name": "Ніч", "size": "1280x720", "fps": 60, "bitrateKbps": 3000, "gopS": 0.5}
    assert rt.saveSlot("9", good)
    assert rt.slots[7]["name"] == "Ніч" and store.load()["c1"]["slots"]["9"]["fps"] == 60
    assert "auto" not in store.load()["c1"]["slots"]["9"], "edited by the pilot"
    for bad in (
        {**good, "size": "1x1; reboot"},
        {**good, "fps": 25},
        {**good, "bitrateKbps": 10},
        {**good, "name": " "},
    ):
        assert not rt.saveSlot("8", bad), bad
    assert rt.slots[6]["name"] == "Високий", "a refused value changes nothing"
    rt.apply("9")
    assert rt.clearSlot("9") and rt.activeKey == ""


def test_presets_belong_to_each_camera(tmp_path):
    rt, _, _ = make(tmp_path)
    rt.saveSlot("5", {"name": "Моє", "size": "1280x720", "fps": 30, "bitrateKbps": 3000, "gopS": 1})
    rt.apply("5")
    rt._devices.activeId = "c2"
    assert rt.activeKey == "" and rt.slots[3]["name"] == "Нижче середнього"


@pytest.mark.parametrize("kbps", [100, 30000])
def test_bitrate_commands_refuse_out_of_range(kbps):
    with pytest.raises(ValueError):
        vp.bitrate_commands(kbps)


def test_run_on_camera_uses_one_login_and_ignores_the_reload_code():
    ran = []

    class Session:
        def run(self, line):
            ran.append(line)
            return (1, "") if line.startswith("killall") else (0, "")

    class Shell:
        def __init__(self, *a):
            pass

        def __enter__(self):
            return Session()

        def __exit__(self, *a):
            return False

    result = vp.run_on_camera("10.0.0.2", [("root", "12345")], Shell, vp.bitrate_commands(2048))
    assert result == {"state": "applied"} and ran == ["cli -s .video0.bitrate 2048", "killall -1 majestic"]


def test_auto_decider_steps_down_on_a_bad_link_and_up_after_a_long_good_one():
    d = vp.AutoDecider(target_ms=150)
    bad = {"lossPct": 5, "jitterMs": 3, "latencyMs": 60}
    good = {"lossPct": 0, "jitterMs": 3, "latencyMs": 60}
    assert [d.update(bad, t) for t in range(3)] == [0, 0, -1]
    assert [d.update(bad, t) for t in range(3, 12)] == [0] * 9, "at least 10 s between changes"
    assert d.update(bad, 13) == -1
    assert [d.update(good, t) for t in range(14, 43)] == [0] * 29
    assert d.update(good, 43) == 1, "30 good seconds"
    assert d.update({"lost": True}, 44) == 0, "nothing changes while the video is lost"
    assert vp.AutoDecider(150).bad({"latencyMs": 200}), "100 + 60 ms to the screen is over 150"
    assert not vp.AutoDecider(150).bad({"latencyMs": 120}), "60 + 60 ms is within 150"


def test_auto_moves_between_this_cameras_own_presets(tmp_path):
    clock = [0.0]
    sent = []
    store = vp.VideoPresetStore(tmp_path / "v.json")
    rt = vp.VideoPresetsRuntime(
        store,
        Devices(),
        Connections(),
        lambda h, lines: sent.append(lines) or {"state": "applied"},
        run_async=False,
        clock=lambda: clock[0],
    )
    rt.apply("6")
    assert rt.choose("1"), "key 1 is Auto"
    assert rt.auto and rt.label == "Авто · 6 · Середній · 2 Мбіт/с"
    for _ in range(3):
        clock[0] += 1
        rt.observe({"lossPct": 6, "jitterMs": 2})
    assert rt.activeKey == "5", "one step down"
    assert rt.choose("5") and not rt.auto, "the pilot's key wins over Auto"


def test_key_1_starts_auto_from_the_middle_preset_when_none_was_chosen(tmp_path):
    rt, sent, _ = make(tmp_path)
    assert rt.choose("1") and rt.auto and rt.activeKey == "6"


def test_the_ladder_keeps_720p_so_switching_never_pauses_the_picture():
    assert {p["size"] for p in vp.DEFAULTS.values()} == {"1280x720"}, "one size in flight (owner, 2026-12-02)"
    assert vp.DEFAULTS["2"]["fps"] == 30 and vp.DEFAULTS["8"]["fps"] == 60
    assert max(vp.LADDER_KBPS) <= 6144, "Starlink on the drone carries at most ~6 Mbit/s"
    assert sum(k <= 2560 for k in vp.LADDER_KBPS) >= 6, "most steps where Starlink works reliably"


def test_rebuild_brings_back_the_stations_presets(tmp_path):
    rt, _, _ = make(tmp_path)
    rt.saveSlot("4", {"name": "Моє", "size": "1920x1080", "fps": 30, "bitrateKbps": 3000, "gopS": 2})
    assert rt.rebuildLadder() and rt.slots[2]["name"] == "Слабкий канал"


def test_an_older_camera_without_cbr_still_gets_the_preset():
    ran = []

    class Session:
        def run(self, line):
            ran.append(line)
            return (1, "unknown key") if "rcMode" in line else (0, "")

    class Shell:
        def __init__(self, *a):
            pass

        def __enter__(self):
            return Session()

        def __exit__(self, *a):
            return False

    preset = vp.build_ladder()["6"]
    assert vp.run_on_camera("10.0.0.2", [("root", "12345")], Shell, vp.commands(preset)) == {"state": "applied"}
    assert len(ran) == 6


def test_the_second_stream_has_its_own_presets_on_video1(tmp_path):
    rt, sent, store = make(tmp_path)
    rt.apply("6")
    rt.editStream(1, "Другий потік")
    assert rt.channel == 1 and rt.streamName == "Другий потік" and rt.activeKey == ""
    rt.apply("3")
    assert sent[-1][1][1] == "cli -s .video1.size 1280x720" and sent[-1][1][3] == "cli -s .video1.bitrate 768"
    assert rt.streamLabel.startswith("3 · ") and rt.label.startswith("6 · "), "the flight bar shows the main stream"
    assert store.load()["c1#video1"]["active"] == "3" and store.load()["c1"]["active"] == "6"
    rt.chooseMain("4")
    assert sent[-1][1][0] == "cli -s .video0.rcMode cbr", "keys act on the main stream"
    assert rt.channel == 1, "the presets window stays on its stream"
    rt.stepBitrateMain(1)
    assert sent[-1][1][0].startswith("cli -s .video0.bitrate")
    rt.editStream(0, "")
    assert rt.channel == 0 and rt.streamName == "Основний потік"


def test_auto_keeps_to_the_limits_shared_by_all_streams(tmp_path):
    rt, sent, store = make(tmp_path)
    assert rt.autoLimits == {"maxKbps": 6144, "minFps": 30, "maxDelayMs": 150, "priority": "smooth"}
    assert rt.setAutoLimit("maxKbps", 2048) and rt.setAutoLimit("minFps", 60) and rt.setAutoLimit("maxDelayMs", 200)
    assert not rt.setAutoLimit("maxKbps", 777) and not rt.setAutoLimit("priority", "fast")
    rt.editStream(1, "Другий")
    assert rt.autoLimits["maxKbps"] == 2048, "one set of limits for all the camera's streams"
    rt.editStream(0, "")
    assert rt.choose("1") and rt.auto
    fps = int(sent[-1][1][2].split()[-1])
    assert fps >= 60, "never under the pilot's fewest frames"
    assert int(sent[-1][1][3].split()[-1]) <= 2048, "never over the highest bitrate"
    # Bad link: one step down, still within the limits.
    for second in range(4):
        rt._clock = lambda second=second: 100.0 + second
        rt.observe({"lossPct": 5, "jitterMs": 0, "latencyMs": 40})
    assert int(sent[-1][1][3].split()[-1]) < 2048
    assert rt.autoReason.startswith("основний потік: нижче") and "втрати 5%" in rt.autoReason, rt.autoReason
    assert rt.shortLabelFor(0) == "Авто" and rt.autoFor(0) and not rt.autoFor(1)
    assert rt.shortLabelFor(1) == "Як у камері"
    assert rt.chooseFor(1, "4") and sent[-1][1][0] == "cli -s .video1.rcMode cbr", "the row acts on its own stream"
    assert rt.stepBitrateFor(1, 1) and sent[-1][1][0].startswith("cli -s .video1.bitrate")
    assert [p["key"] for p in rt.presetsFor(1) if p["active"]] == ["4"]
    assert (
        vp.auto_fps({"fps": 30}, "1280x720", 30, "smooth") == 30
        and vp.auto_fps({"fps": 60}, "1280x720", 30, "detail") == 30
    )
    assert vp.auto_fps({"fps": 30}, "1920x1080", 120, "smooth") == 60, "1080p: the sensor gives at most 60"


def test_the_thermal_camera_on_usb_takes_presets_on_the_same_camera():
    from video_presets import DEFAULTS, USB_CHANNEL, channel_of, commands

    preset = DEFAULTS["6"]
    lines = commands(preset, USB_CHANNEL, ("bitrate", "fps"))
    assert lines == [
        f"cli -s .usbcam.fps {preset['fps']}",
        f"cli -s .usbcam.bitrate {preset['bitrateKbps']}",
        "killall -1 majestic",
    ], "only what the firmware answers"
    assert commands(preset, 0)[1].startswith("cli -s .video0.size")
    assert channel_of(2) == 2 and channel_of(5) == 0


def test_the_presets_only_look_real_in_the_simulation(tmp_path):
    from video_presets import VideoPresetStore, VideoPresetsRuntime

    class Dev:
        activeId = ""

    rt = VideoPresetsRuntime(
        VideoPresetStore(tmp_path / "p.json"), Dev(), None, lambda h, l: {"state": "applied"}, run_async=False
    )
    rt.simulate(lambda: {"autoKey": "4"})
    assert (
        rt.autoFor(0) and rt.shortLabelFor(0) == "Авто" and rt.sim_choice(0)["key"] == "4"
    ), "«Авто» follows the simulated link"
    assert rt.chooseFor(2, "7") and rt.shortLabelFor(2) == "Добрий канал" and not rt.autoFor(2)
    assert [r["key"] for r in rt.presetsFor(2) if r["active"]] == ["7"], "one ✓"
    assert rt.sim_choice(0)["auto"], "each stream on its own"
    rt.simulate(None)
    assert rt._sim_keys == {}, "leaving the simulation forgets them"


def test_the_thermal_camera_takes_the_shared_presets_in_the_cards_own_mode(tmp_path):
    from camera_features import usb_modes

    text = """
        [0]: 'MJPG' (Motion-JPEG, compressed)
                Size: Discrete 720x576
                        Interval: Discrete 0.040s (25.000 fps)
                Size: Discrete 640x480
                        Interval: Discrete 0.033s (30.000 fps)
                Size: Discrete 1280x720
                        Interval: Discrete 0.033s (30.000 fps)
    """
    modes = usb_modes(text)
    assert modes == [{"size": "640x480", "fps": 30}, {"size": "720x576", "fps": 25}], "no upscaled analog modes"
    assert vp.usb_mode(modes) == {"size": "720x576", "fps": 25}, "the card's largest mode"
    assert vp.usb_mode(modes, "640x480", 60) == {"size": "640x480", "fps": 30}, "the preset's own size when given"
    assert vp.usb_mode(modes, "1920x1080", 30) == {"size": "720x576", "fps": 25}, "bigger: the largest allowed"
    assert vp.usb_mode(modes, "320x240", 30) == {"size": "640x480", "fps": 30}, "smaller than all: the smallest"
    assert vp.usb_mode([{"size": "720x576", "fps": 25}, {"size": "720x576", "fps": 50}], "1280x720", 30)["fps"] == 25
    assert vp.for_usb(vp.DEFAULTS["4"], modes) == {**vp.DEFAULTS["4"], "size": "720x576", "fps": 25}
    assert vp.for_usb(vp.DEFAULTS["9"], modes) is None, "over 3 Mbit/s: not for an analog picture"

    rt, sent, store = make(tmp_path)
    rt._usb_info = lambda: {"controls": ["bitrate", "size", "fps"], "modes": modes}
    rows = {r["key"]: r for r in rt.presetsFor(vp.USB_CHANNEL)}
    assert len(rows) == 9, "every shared preset is in the thermal camera's menu"
    assert rows["4"]["size"] == "720x576" and rows["4"]["bitrateKbps"] == 1024 and not rows["4"]["unavailable"]
    assert rows["9"]["unavailable"] == vp.USB_UNAVAILABLE and rows["0"]["unavailable"], "greyed, with why"
    assert not rt.chooseFor(vp.USB_CHANNEL, "9") and rt.message == vp.USB_UNAVAILABLE
    assert rt.chooseFor(vp.USB_CHANNEL, "4")
    assert "cli -s .usbcam.size 720x576" in sent[-1][1] and "cli -s .usbcam.bitrate 1024" in sent[-1][1]
    assert [r["key"] for r in rt.presetsFor(vp.USB_CHANNEL) if r["active"]] == ["4"]
    assert "slots" not in store.load().get("c1#video2", {}), "the presets are kept once, for the camera"


def test_one_preset_list_for_all_the_camera_streams(tmp_path):
    rt, sent, store = make(tmp_path)
    assert rt.saveSlot("5", {"name": "Мій", "size": "1280x720", "fps": 60, "bitrateKbps": 1536, "gopS": 1})
    for channel in (0, 1, vp.USB_CHANNEL):
        assert {r["key"]: r for r in rt.presetsFor(channel)}["5"]["name"] == "Мій"
    store.save({**store.load(), "c1#video1": {"slots": {"5": {"name": "Старий"}}, "active": "5"}})
    rt._data = store.load()
    assert rt.chooseFor(1, "5") and "cli -s .video1.bitrate 1536" in sent[-1][1], "old per-stream presets are dropped"


def test_without_the_cards_modes_only_the_bitrate_goes_to_the_thermal_camera(tmp_path):
    from video_presets import USB_CHANNEL, VideoPresetStore, VideoPresetsRuntime

    class Dev:
        activeId = "cam"

    sent = []
    rt = VideoPresetsRuntime(
        VideoPresetStore(tmp_path / "p.json"),
        Dev(),
        None,
        lambda h, lines: sent.append(lines) or {"state": "applied"},
        run_async=False,
        usb_info=lambda: {"controls": ["bitrate", "size", "fps"], "modes": []},
    )
    assert rt._on(USB_CHANNEL, rt._usb_controls) == ("bitrate",), "size and frames only as one of the card's modes"


def test_a_stream_setting_by_hand_goes_into_the_camera_and_is_read_back(tmp_path):
    rt, sent, _ = make(tmp_path)
    rt.setAuto(True)
    assert rt.setNow("fps", 60)
    lines = sent[-1][1]
    assert "cli -s .video0.fps 60" in lines and lines[-1] == "cli -g .video0.gopSize"
    assert not rt.auto, "a choice by hand turns «Авто» off"
    assert rt.activeKey == "" and rt.message == "Застосовано в камері й перевірено ✓"
    assert not rt.setNow("fps", 7), "only allowed values reach the camera"


def test_what_the_camera_holds_otherwise_is_said():
    from video_presets import VideoPresetsRuntime

    assert (
        VideoPresetsRuntime._differs(
            {"size": "1280x720", "fps": 60, "bitrateKbps": 2048}, {"size": "1280x720", "fps": 30, "bitrateKbps": 2048}
        )
        == "30 к/с"
    )
    assert VideoPresetsRuntime._differs({"size": "1280x720"}, {}) == ""


def test_reading_back_parses_the_camera_answers():
    from video_presets import run_on_camera

    answers = {
        "cli -g .video0.size": "1280x720",
        "cli -g .video0.fps": "60",
        "cli -g .video0.bitrate": "3072",
        "cli -g .video0.codec": "h265",
        "cli -g .video0.gopSize": "1",
    }

    class Session:
        def run(self, line):
            return (0, answers.get(line, ""))

    import camera_setup as cs

    original = cs.with_camera
    cs.with_camera = lambda host, credentials, shell, action: action(Session())
    try:
        from video_presets import read_commands

        result = run_on_camera("h", None, None, read_commands(0))
    finally:
        cs.with_camera = original
    assert result["read"] == {"codec": "h265", "size": "1280x720", "fps": 60, "bitrateKbps": 3072, "gopS": 1}


def test_the_flight_bar_gets_what_the_camera_holds_and_reads_it_by_itself(tmp_path):
    read = {"codec": "h265", "size": "1280x720", "fps": 30, "bitrateKbps": 2048, "gopS": 1}
    rt, sent, _ = make(tmp_path, result={"state": "applied", "read": read})
    clock = [100.0]
    rt._clock = lambda: clock[0]
    assert rt.presetsFor(0)[4] == {
        "key": "6",
        "name": rt.slots[4]["name"],
        "size": rt.slots[4]["size"],
        "fps": rt.slots[4]["fps"],
        "bitrateKbps": rt.slots[4]["bitrateKbps"],
        "active": False,
        "heavy": False,
        "unavailable": "",
    }, "the menu shows each preset in short"
    assert rt.readFor(0) and sent[-1][1][0] == "cli -g .video0.codec"
    now = rt.nowFor(0)
    assert now["size"] == "1280x720" and now["codec"] == "h265" and now["known"]
    assert not rt.readFor(0), "known: not read again"
    assert rt.wantFor(0) == {}, "no preset chosen yet"
    rt.apply("2")
    assert rt.wantFor(0)["size"] == rt.slots[0]["size"]
    assert rt.autoLimitsFor(0)["maxKbps"] == vp.AUTO_LIMIT_DEFAULTS["maxKbps"]


def test_reading_by_itself_is_not_repeated_more_than_once_a_minute(tmp_path):
    rt, sent, _ = make(tmp_path, result={"state": "failed", "message": "немає"})
    clock = [100.0]
    rt._clock = lambda: clock[0]
    assert rt.readFor(0) and not rt.readFor(0)
    clock[0] += 61
    assert rt.readFor(0) and len(sent) == 2


def test_a_preset_goes_through_the_cameras_api_without_a_pause(tmp_path):
    read = {"codec": "h265", "size": "1280x720", "fps": 30, "bitrateKbps": 2048, "gopS": 0.5}
    calls = []
    rt, sent, _ = make(tmp_path, result={"state": "applied", "read": read})
    rt._api = lambda host, changes: calls.append((host, changes)) or {"state": "applied"}
    assert rt.apply("6")
    assert calls[-1] == (
        "10.147.17.5",
        {"video0": {"rcMode": "cbr", "size": "1280x720", "fps": 30, "bitrate": 2048, "gopSize": 0.5}},
    )
    assert sent[-1][1] == vp.read_commands(0), "over SSH only the read-back"
    assert rt.nowFor(0)["size"] == "1280x720"
    rt.apply("8")
    assert calls[-1][1] == {"video0": {"fps": 60, "bitrate": 3072, "gopSize": 1}}, "only what differs: the size stays"
    rt.setBitrate(1024)
    assert calls[-1][1] == {"video0": {"bitrate": 1024}}


def test_the_old_way_when_the_firmware_has_no_api(tmp_path):
    rt, sent, _ = make(tmp_path)
    rt._api = lambda host, changes: {"state": "unsupported"}
    assert rt.apply("6") and sent[-1][1][0] == "cli -s .video0.rcMode cbr" and "killall -1 majestic" in sent[-1][1]


def test_a_preset_of_another_size_is_marked_and_auto_keeps_the_size(tmp_path):
    read = {"codec": "h265", "size": "1280x720", "fps": 30, "bitrateKbps": 2048, "gopS": 0.5}
    rt, sent, _ = make(tmp_path, result={"state": "applied", "read": read})
    calls = []
    rt._api = lambda host, changes: calls.append(changes) or {"state": "applied"}
    rt.apply("6")
    assert rt.saveSlot("9", {"name": "Деталі", "size": "1920x1080", "fps": 60, "bitrateKbps": 6144, "gopS": 1})
    assert [p["key"] for p in rt.presetsFor(0) if p["heavy"]] == ["9"]
    assert not rt.saveSlot("9", {"name": "Х", "size": "1920x1080", "fps": 120, "bitrateKbps": 6144, "gopS": 1})
    assert "60 к/с" in rt.message
    rt.choose("1")
    rt.apply("9")
    assert "size" not in calls[-1]["video0"], "«Авто» never changes the size in flight"


def test_the_stations_old_presets_move_to_720p_and_the_pilots_stay(tmp_path):
    rt, _, store = make(tmp_path)
    assert rt.saveSlot("3", {"name": "Моє", "size": "640x360", "fps": 30, "bitrateKbps": 768, "gopS": 1})
    data = store.load()
    data["c1"]["slots"]["2"] = {
        "name": "Мінімум",
        "size": "640x360",
        "fps": 30,
        "bitrateKbps": 512,
        "gopS": 0.5,
        "auto": True,
    }
    store.save(data)
    rt2 = vp.VideoPresetsRuntime(
        store, Devices(), Connections("10.147.17.5"), lambda h, lines: {"state": "applied"}, run_async=False
    )
    assert rt2.slots[0]["size"] == "1280x720" and rt2.slots[1]["size"] == "640x360"


def test_the_camera_api_sends_one_request_and_keeps_the_login():
    requests = []

    class Response:
        def __init__(self, status):
            self.status = status

        def read(self):
            return b""

    class Conn:
        def request(self, method, path, body, headers):
            requests.append((method, path, body, headers["Authorization"]))
            self.status = (
                401 if "cm9vdDp3cm9uZw" in headers["Authorization"] else (404 if path == "/request/idr" else 200)
            )

        def getresponse(self):
            return Response(self.status)

        def close(self):
            pass

    api = vp.CameraApi(connect=lambda host: Conn())
    logins = [("root", "wrong"), ("root", "12345")]
    assert api.apply("10.0.0.2", logins, {"video0": {"bitrate": 2048}}) == {"state": "applied"}
    assert [r[:2] for r in requests] == [
        ("POST", "/api/v1/config"),
        ("POST", "/api/v1/config"),
        ("GET", "/request/idr"),
    ]
    assert requests[1][2] == b'{"video0": {"bitrate": 2048}}'
    requests.clear()
    api.apply("10.0.0.2", logins, {"video0": {"bitrate": 1024}})
    assert len([r for r in requests if r[1] == "/api/v1/config"]) == 1, "the login that worked is kept"


def test_the_camera_api_says_when_it_is_not_there():
    class Conn:
        def request(self, *a):
            raise ConnectionRefusedError

        def close(self):
            pass

    api = vp.CameraApi(connect=lambda host: Conn())
    assert api.apply("10.0.0.2", [("root", "12345")], {"video0": {"bitrate": 2048}}) == {"state": "unsupported"}
