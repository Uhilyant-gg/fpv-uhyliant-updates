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
    assert rt.slots[7]["name"] == "Ніч" and store.load()[vp.STATION_SLOTS]["9"]["fps"] == 60
    assert "auto" not in store.load()[vp.STATION_SLOTS]["9"], "edited by the pilot"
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


def test_presets_are_the_stations_and_each_camera_keeps_only_its_last_choice(tmp_path):
    rt, _, store = make(tmp_path)
    rt.saveSlot("5", {"name": "Моє", "size": "1280x720", "fps": 30, "bitrateKbps": 3000, "gopS": 1})
    rt.apply("5")
    rt._devices.activeId = "c2"
    assert rt.activeKey == "" and rt.slots[3]["name"] == "Моє", "one list for every camera (owner, option «А»)"
    rt.apply("3")
    rt._devices.activeId = "c1"
    assert rt.activeKey == "5" and rt._devices.activeId == "c1"
    data = store.load()
    assert data["c1"]["active"] == "5" and data["c2"]["active"] == "3"
    assert "slots" not in data["c1"] and "slots" not in data["c2"]


def test_the_cleared_preset_is_no_longer_chosen_by_any_camera(tmp_path):
    rt, _, store = make(tmp_path)
    rt.apply("5")
    rt._devices.activeId = "c2"
    rt.apply("5")
    assert rt.clearSlot("5")
    assert store.load()["c1"]["active"] == "" and store.load()["c2"]["active"] == ""


def test_presets_are_edited_with_no_camera_picked(tmp_path):
    rt, _, store = make(tmp_path)
    rt._devices.activeId = ""
    assert rt.saveSlot("4", {"name": "Без камери", "size": "1280x720", "fps": 30, "bitrateKbps": 1536, "gopS": 1})
    assert store.load()[vp.STATION_SLOTS]["4"]["name"] == "Без камери"
    assert rt.rebuildLadder() and rt.slots[2]["name"] == "Ощадливий"


class SeenDevices(Devices):
    def __init__(self, active, items):
        super().__init__(active)
        self.items = items


def _old_file(store):
    mine = {**vp.DEFAULTS["5"], "name": "Старий c2"}
    store.save(
        {
            "c1": {"slots": {k: dict(v) for k, v in vp.DEFAULTS.items()}, "active": "3", "bitrateKbps": 1024},
            "c2": {"slots": {"5": mine}, "active": "5", "autoLimits": {"maxKbps": 2048}},
            "c2#video1": {"active": "5", "slots": {}},
        }
    )


def test_the_old_presets_of_the_camera_seen_last_become_the_stations(tmp_path):
    store = vp.VideoPresetStore(tmp_path / "video-presets.json")
    _old_file(store)
    devices = SeenDevices("c1", [{"id": "c1", "lastObservedAt": 100}, {"id": "c2", "lastObservedAt": 200}])
    rt = vp.VideoPresetsRuntime(store, devices, Connections(""), lambda h, lines: {"state": "applied"}, run_async=False)
    data = store.load()
    assert list(data[vp.STATION_SLOTS]) == ["5"] and data[vp.STATION_SLOTS]["5"]["name"] == "Старий c2"
    assert data[vp.STATION_LIMITS] == {"maxKbps": 2048}, "the 2.0.39 limits of that camera move along"
    assert all("slots" not in v and "autoLimits" not in v for k, v in data.items() if not k.startswith("_"))
    assert data["c1"]["active"] == "3" and data["c2#video1"]["active"] == "5", "the last choices stay"
    assert rt.activeKey == "3" and [s["empty"] for s in rt.slots].count(False) == 1


def test_without_a_seen_camera_the_active_ones_presets_are_taken_else_the_ladder(tmp_path):
    store = vp.VideoPresetStore(tmp_path / "video-presets.json")
    _old_file(store)
    vp.VideoPresetsRuntime(store, Devices("c2"), Connections(""), lambda h, lines: {}, run_async=False)
    assert store.load()[vp.STATION_SLOTS]["5"]["name"] == "Старий c2"
    store.save({"c9": {"active": "4"}})
    rt = vp.VideoPresetsRuntime(store, Devices(""), Connections(""), lambda h, lines: {}, run_async=False)
    assert store.load()[vp.STATION_SLOTS] == vp.DEFAULTS and not any(s["empty"] for s in rt.slots)


def test_a_connected_camera_gets_its_last_preset_again_once(tmp_path):
    store = vp.VideoPresetStore(tmp_path / "video-presets.json")
    store.save({"c1": {"active": "4", "bitrateKbps": 1024}, "c1#video1": {"active": "3"}, "c2": {"auto": True}})
    sent, api = [], []
    connections = Connections("")
    devices = Devices("c1")
    rt = vp.VideoPresetsRuntime(
        store,
        devices,
        connections,
        lambda h, lines: sent.append(list(lines)) or {"state": "applied"},
        run_async=False,
        api=lambda h, changes: api.append(changes) or {"state": "applied"},
    )
    rt._say("моє повідомлення", True)
    devices.changed.emit()
    assert api == [], "not reachable yet: nothing sent"
    connections.host = "10.147.17.5"
    devices.changed.emit()
    assert [list(c) for c in api] == [["video0"], ["video1"]], "the main stream, then the second one"
    assert api[0]["video0"]["bitrate"] == vp.DEFAULTS["4"]["bitrateKbps"]
    assert rt.message == "моє повідомлення", "sent quietly"
    devices.changed.emit()
    assert len(api) == 2, "once per station run"
    devices.activeId = "c2"
    devices.changed.emit()
    assert len(api) == 2, "a camera in «Авто» starts by itself with the first second"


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


LIMITS = dict(vp.AUTO_LIMIT_DEFAULTS, maxKbps=4096, minKbps=512, maxFps=60, minFps=15, maxDelayMs=100)


def test_auto_lowers_the_bitrate_first_then_the_frames_and_comes_back_up():
    r = vp.AutoRegulator()
    r.start(LIMITS, 2048, 60, 120, 12288)
    assert (r.kbps, r.fps) == (2048, 60)
    bad = {"lossPct": 0, "jitterMs": 3, "latencyMs": 180}
    good = {"lossPct": 0, "jitterMs": 3, "latencyMs": 40}
    assert [r.update(bad, t, LIMITS, 120, 12288) for t in range(2)] == [0, -1], "2 bad seconds (normal)"
    assert r.kbps == 1536 and r.fps == 60 and r.reason == "пінг 180 мс" and r.trend == "down"
    for t in range(2, 40):
        r.update(bad, t, LIMITS, 120, 12288)
    assert r.kbps == 512, "never under the pilot's lowest bitrate"
    assert r.fps == 15, "then the frames, down to the pilot's fewest"
    assert "уже на найнижчих межах" in r.reason
    assert r.update({"lost": True}, 41, LIMITS, 120, 12288) == 0, "nothing changes while the video is lost"
    steps = [r.update(good, t, LIMITS, 120, 12288) for t in range(42, 52)]
    assert steps == [0] * 9 + [1] and r.fps == 20 and r.kbps == 512, "10 good seconds: the frames first"
    for t in range(52, 400):
        r.update(good, t, LIMITS, 120, 12288)
    assert (r.kbps, r.fps) == (4096, 60), "back up to the pilot's highest"
    r.update({"lossPct": 5, "latencyMs": 40}, 401, LIMITS, 120, 12288)
    r.update({"lossPct": 5, "latencyMs": 40}, 402, LIMITS, 120, 12288)
    assert r.gop == 0.5 and "втрати 5%" in r.reason, "full frames more often while packets are lost"


def test_auto_reacts_as_fast_as_the_pilot_chose():
    fast = dict(LIMITS, reaction="fast")
    r = vp.AutoRegulator()
    r.start(fast, 2048, 30, 120, 12288)
    assert r.update({"latencyMs": 300}, 0, fast, 120, 12288) == -1 and r.kbps == 1344, "1 s, a bigger step"
    r.start(LIMITS, 9000, 90, 60, 12288)
    assert (r.kbps, r.fps) == (4096, 60), "starts inside the limits and what the size allows"
    r.start(LIMITS, 2048, 25, None, 3072)
    assert r.fps is None, "the USB device keeps its own frames"


def test_key_1_turns_auto_on_and_it_keeps_the_size(tmp_path):
    read = {"codec": "h265", "size": "1280x720", "fps": 30, "bitrateKbps": 2048, "gopS": 1}
    rt, sent, _ = make(tmp_path, result={"state": "applied", "read": read})
    calls = []
    rt._api = lambda host, changes: calls.append(changes) or {"state": "applied"}
    rt.apply("6")
    assert rt.setAutoLimit("maxFps", 60) and rt.setAutoLimit("maxDelayMs", 100)
    assert rt.choose("1") and rt.auto
    assert calls[-1] == {"video0": {"bitrate": 2048}}, "starts from what the camera holds, never the size"
    assert rt.label == "Авто · 2 Мбіт/с · 30 к/с" and rt.message == ""
    clock = [0.0]
    rt._clock = lambda: clock[0]
    for _ in range(2):
        clock[0] += 1
        rt.observe({"lossPct": 0, "jitterMs": 2, "latencyMs": 250})
    assert calls[-1]["video0"]["bitrate"] == 1536 and "size" not in calls[-1]["video0"]
    assert rt.autoReason == "основний потік: нижче, 1,5 Мбіт/с · 30 к/с — пінг 250 мс", rt.autoReason
    state = rt.autoStateFor(0)
    assert state["auto"] and state["kbps"] == 1536 and state["trend"] == "down"
    assert not rt.autoStateFor(1)["auto"]
    assert rt.choose("5") and not rt.auto, "the pilot's key wins over Auto"


def test_the_ladder_keeps_720p_so_switching_never_pauses_the_picture():
    assert {p["size"] for p in vp.DEFAULTS.values()} == {"1280x720"}, "one size in flight (owner, 2026-12-02)"
    assert vp.DEFAULTS["2"]["fps"] == 30 and vp.DEFAULTS["8"]["fps"] == 60
    assert max(vp.LADDER_KBPS) <= 6144, "Starlink on the drone carries at most ~6 Mbit/s"
    assert sum(k <= 2560 for k in vp.LADDER_KBPS) >= 6, "most steps where Starlink works reliably"


def test_rebuild_brings_back_the_stations_presets(tmp_path):
    rt, _, _ = make(tmp_path)
    rt.saveSlot("4", {"name": "Моє", "size": "1920x1080", "fps": 30, "bitrateKbps": 3000, "gopS": 2})
    assert rt.rebuildLadder() and rt.slots[2]["name"] == "Ощадливий"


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
    assert rt.autoLimits == vp.AUTO_LIMIT_DEFAULTS
    assert rt.setAutoLimit("maxKbps", 2048) and rt.setAutoLimit("minFps", 20) and rt.setAutoLimit("maxDelayMs", 200)
    assert not rt.setAutoLimit("maxKbps", 99999) and not rt.setAutoLimit("reaction", "now")
    assert not rt.setAutoLimit("priority", "smooth"), "gone with 2.0.39"
    rt.editStream(1, "Другий")
    assert rt.autoLimits["maxKbps"] == 2048, "one set of limits for all the camera's streams"
    rt.editStream(0, "")
    assert rt.setAutoLimit("maxFps", 10) and rt.autoLimits["minFps"] == 10, "the upper limit takes the lower along"
    assert rt.chooseFor(vp.USB_CHANNEL, "1") and rt.autoFor(vp.USB_CHANNEL) and not rt.autoFor(0)
    lines = sent[-1][1]
    assert lines[0].startswith("cli -s .usbcam.bitrate") and not any(
        "cli -s .usbcam.fps" in x for x in lines
    ), "USB: bitrate only"
    assert int(lines[0].split()[-1]) <= vp.USB_MAX_KBPS
    assert rt.setAutoLimit("minKbps", 100) and not rt.setAutoLimit("minKbps", 99), "from 100 kbit/s (owner)"
    data = store.load()
    data.pop(vp.STATION_LIMITS)
    data.pop(vp.STATION_SLOTS, None)
    data.setdefault("c1", {})["autoLimits"] = {"maxKbps": 2048, "priority": "detail", "minFps": 30}
    data["c1"]["slots"] = {}
    store.save(data)
    rt = vp.VideoPresetsRuntime(store, Devices(), Connections(), lambda h, lines: {}, run_async=False)
    assert rt.autoLimits["minFps"] == 30 and "priority" not in rt.autoLimits, "old saved limits still load"


def test_auto_limits_are_kept_with_no_camera_picked(tmp_path):
    rt, _sent, store = make(tmp_path)
    rt._devices.activeId = ""
    assert rt.setAutoLimit("maxKbps", 3072), "the simulation has no camera: the limits are still kept"
    assert store.load()[vp.STATION_LIMITS]["maxKbps"] == 3072
    assert rt.autoLimits["maxKbps"] == 3072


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
    rt.simulate(lambda: {})
    assert rt.autoFor(0) and rt.shortLabelFor(0) == "Авто" and rt.sim_choice(0)["kbps"] == 3072
    clock = [0.0]
    rt._clock = lambda: clock[0]
    for _ in range(2):
        clock[0] += 1
        rt.observe({"lossPct": 0, "jitterMs": 4, "latencyMs": 160})
    assert rt.sim_choice(0)["kbps"] == 2304, "«Авто» regulates on the simulated link"
    assert rt.autoStateFor(0)["reason"] == "пінг 160 мс" and rt.autoStateFor(0)["trend"] == "down"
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
    assert "size" not in calls[-1]["video0"], "«Авто» never changes the size in flight"


def test_the_stations_old_presets_move_to_720p_and_the_pilots_stay(tmp_path):
    rt, _, store = make(tmp_path)
    assert rt.saveSlot("3", {"name": "Моє", "size": "640x360", "fps": 30, "bitrateKbps": 768, "gopS": 1})
    data = store.load()
    data[vp.STATION_SLOTS]["2"] = {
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


def test_the_camera_api_switches_night_mode():
    paths = []

    class Response:
        def __init__(self, status):
            self.status = status

        def read(self):
            return b""

    class Conn:
        def request(self, method, path, body, headers):
            paths.append((method, path))
            self.status = 404 if path == "/night/missing" else 200

        def getresponse(self):
            return Response(self.status)

        def close(self):
            pass

    api = vp.CameraApi(connect=lambda host: Conn())
    assert api.call("10.0.0.2", [("root", "12345")], "/night/on") == {"state": "applied"}
    assert paths == [("GET", "/night/on")]
    assert api.call("10.0.0.2", [("root", "12345")], "/night/missing") == {"state": "unsupported"}


def test_auto_reads_back_over_ssh_only_every_30_seconds(tmp_path):
    read = {"codec": "h265", "size": "1280x720", "fps": 30, "bitrateKbps": 2048, "gopS": 1}
    rt, sent, _ = make(tmp_path, result={"state": "applied", "read": read})
    rt._api = lambda host, changes: {"state": "applied"}
    clock = [0.0]
    rt._clock = lambda: clock[0]
    rt.apply("6")
    assert rt.choose("1")
    ssh = len(sent)
    for _ in range(6):
        clock[0] += 1
        rt.observe({"lossPct": 0, "jitterMs": 2, "latencyMs": 400})
    assert len(sent) == ssh, "the camera's answer confirms each step: no SSH over a weak link"
    assert rt.nowFor(0)["bitrateKbps"] == rt.autoStateFor(0)["kbps"] < 2048, "what it holds follows the steps"
    clock[0] += 30
    rt.observe({"lossPct": 0, "jitterMs": 2, "latencyMs": 400})
    rt.observe({"lossPct": 0, "jitterMs": 2, "latencyMs": 400})
    assert len(sent) == ssh + 1 and sent[-1][1] == vp.read_commands(0), "a full read-back every 30 s"


def _api_with(status=None, error=None):
    class Response:
        def __init__(self, code):
            self.status = code

        def read(self):
            return b""

    class Conn:
        def request(self, method, path, body, headers):
            if error is not None and path == "/api/v1/config":
                raise error
            self.code = status if path == "/api/v1/config" else 200

        def getresponse(self):
            return Response(self.code)

        def close(self):
            pass

    return vp.CameraApi(connect=lambda host: Conn())


def test_a_camera_that_does_not_answer_in_time_is_a_failure_not_a_missing_api():
    api = _api_with(error=TimeoutError("timed out"))
    assert api.apply("10.0.0.2", [("root", "12345")], {"video0": {"bitrate": 2048}})["state"] == "failed"
    assert _api_with(status=404).apply("10.0.0.2", [("root", "1")], {"video0": {}}) == {"state": "unsupported"}
    assert _api_with(status=405).apply("10.0.0.2", [("root", "1")], {"video0": {}}) == {"state": "unsupported"}
    assert _api_with(status=500).apply("10.0.0.2", [("root", "1")], {"video0": {}})["state"] == "failed"


def test_an_api_that_worked_is_never_called_missing_later():
    answers = [200, 404]

    class Response:
        def __init__(self, code):
            self.status = code

        def read(self):
            return b""

    class Conn:
        def request(self, method, path, body, headers):
            self.code = answers.pop(0) if path == "/api/v1/config" else 200

        def getresponse(self):
            return Response(self.code)

        def close(self):
            pass

    api = vp.CameraApi(connect=lambda host: Conn())
    assert api.apply("10.0.0.2", [("root", "1")], {"video0": {"bitrate": 1}}) == {"state": "applied"}
    assert api.apply("10.0.0.2", [("root", "1")], {"video0": {"bitrate": 2}})["state"] == "failed"


def test_a_failed_api_call_never_falls_back_to_the_ssh_reload(tmp_path):
    rt, sent, _ = make(tmp_path)
    rt._api = lambda host, changes: {"state": "failed", "message": "Камера не відповіла"}
    assert rt.apply("6")
    assert not any("killall -1 majestic" in line for _, lines in sent for line in lines)


def test_auto_never_uses_the_ssh_reload_even_without_the_api(tmp_path):
    rt, sent, _ = make(tmp_path)
    rt._api = lambda host, changes: {"state": "unsupported"}
    rt.choose("1")
    assert not any("killall -1 majestic" in line for _, lines in sent for line in lines)
    assert rt.autoStateFor(0)["kbps"] == 0, "the camera never got it: nothing shown as held"


def test_a_step_the_camera_did_not_get_is_undone(tmp_path):
    read = {"codec": "h265", "size": "1280x720", "fps": 30, "bitrateKbps": 2048, "gopS": 1}
    rt, _, _ = make(tmp_path, result={"state": "applied", "read": read})
    answers = []
    rt._api = lambda host, changes: answers.pop(0) if answers else {"state": "applied"}
    clock = [0.0]
    rt._clock = lambda: clock[0]
    rt.apply("6")
    assert rt.choose("1")
    held = rt.autoStateFor(0)["kbps"]
    answers.append({"state": "failed", "message": "Камера не відповіла"})
    for _ in range(2):
        clock[0] += 1
        rt.observe({"lossPct": 0, "jitterMs": 2, "latencyMs": 400})
    assert rt.autoStateFor(0)["kbps"] == held, "a failed step is rolled back"
    rt._connections.host = ""  # no address to reach the camera: the step is not even sent
    for _ in range(2):
        clock[0] += 1
        rt.observe({"lossPct": 0, "jitterMs": 2, "latencyMs": 400})
    assert rt.autoStateFor(0)["kbps"] == held


def test_auto_of_another_camera_starts_from_its_own_state(tmp_path):
    read = {"codec": "h265", "size": "1280x720", "fps": 30, "bitrateKbps": 2048, "gopS": 1}
    rt, _, _ = make(tmp_path, result={"state": "applied", "read": read})
    rt._api = lambda host, changes: {"state": "applied"}
    clock = [0.0]
    rt._clock = lambda: clock[0]
    rt._devices.activeId = "c2"
    rt.setAuto(True)  # camera B was left in «Авто» on an earlier flight
    rt._devices.activeId = "c1"
    rt.apply("6")
    rt.choose("1")
    for _ in range(12):
        clock[0] += 1
        rt.observe({"lossPct": 5, "jitterMs": 2, "latencyMs": 400})
    low = rt.autoStateFor(0)["kbps"]
    assert low < 2048
    rt._devices.activeId = "c2"
    clock[0] += 1
    rt.observe({"lossPct": 0, "jitterMs": 2, "latencyMs": 20})
    assert rt.autoStateFor(0)["kbps"] > low, "camera B starts from what it holds, not from camera A's drop"


def test_auto_near_the_lowest_limit_does_not_get_stuck():
    limits = dict(vp.AUTO_LIMIT_DEFAULTS, minKbps=100, minFps=15)
    r = vp.AutoRegulator()
    r.start(limits, 512, 60, 120, 12288)
    for t in range(40):
        r.update({"lossPct": 5, "jitterMs": 0, "latencyMs": 50}, t, limits, 120, 12288)
    assert r.kbps == 100 and r.fps == 15
    for t in range(40, 400):
        r.update({"lossPct": 0, "jitterMs": 0, "latencyMs": 10}, t, dict(limits, reaction="slow"), 120, 12288)
    assert r.kbps > 128, "the way up does not stick on the rounding either"


def test_the_saver_preset_keeps_more_bits_for_the_picture():
    # Owner, 2026-12-05: «Ощадливий» = 720p, 30 fps, 1 Mbit/s, a full frame every 2 s.
    saver = next(p for p in vp.DEFAULTS.values() if p["name"] == "Ощадливий")
    assert (saver["size"], saver["fps"], saver["bitrateKbps"], saver["gopS"]) == ("1280x720", 30, 1024, 2)


def _ceiling_api(max_qp, requests):
    import json

    class Response:
        def __init__(self, status, data=b""):
            self.status, self.data = status, data

        def read(self):
            return self.data

    class Conn:
        def request(self, method, path, body, headers):
            requests.append((method, path, body))
            self.path = path

        def getresponse(self):
            if self.path == "/api/v1/config.json":
                return Response(200, json.dumps({"video0": {"maxQp": max_qp} if max_qp is not None else {}}).encode())
            return Response(200)

        def close(self):
            pass

    return vp.CameraApi(connect=lambda host: Conn())


def test_a_low_compression_ceiling_is_raised_with_the_first_preset():
    import json

    requests = []
    api = _ceiling_api(30, requests)
    assert (
        api.apply("10.0.0.2", [("root", "12345")], {"video0": {"rcMode": "cbr", "bitrate": 1024}})["state"] == "applied"
    )
    sent = json.loads(next(r[2] for r in requests if r[1] == "/api/v1/config"))
    assert sent == {"video0": {"rcMode": "cbr", "bitrate": 1024, "maxQp": 42}}
    requests.clear()
    api.apply("10.0.0.2", [("root", "12345")], {"video0": {"bitrate": 768}})
    assert [r[1] for r in requests] == ["/api/v1/config", "/request/idr"], "later changes read nothing more"


def test_a_ceiling_that_is_high_enough_or_unknown_is_left_alone():
    import json

    for held in (42, 51, None):
        requests = []
        _ceiling_api(held, requests).apply(
            "10.0.0.2", [("root", "12345")], {"video0": {"rcMode": "cbr", "bitrate": 1024}}
        )
        sent = json.loads(next(r[2] for r in requests if r[1] == "/api/v1/config"))
        assert "maxQp" not in sent["video0"], held


def test_every_preset_has_its_loss_protection_and_auto_is_the_default(tmp_path):
    rt, _, _ = make(tmp_path)
    assert all(s["fec"] == "auto" for s in rt.slots)
    assert rt.fecMode == "auto" and [c["value"] for c in rt.fecChoices] == ["auto", "on", "off"]
    assert rt.saveSlot(
        "5", {"name": "Без запасу", "size": "1280x720", "fps": 30, "bitrateKbps": 1536, "gopS": 1, "fec": "off"}
    )
    assert next(s for s in rt.slots if s["key"] == "5")["fec"] == "off"
    rt.apply("5")
    assert rt.fecMode == "off", "the active preset's choice"
    rt.setAuto(True)
    assert rt.fecMode == "auto", "«Авто» mode: its own choice, «Авто» by default"
    assert rt.setAutoLimit("fec", "on") and rt.fecMode == "on", "«Авто» mode: kept with its limits"
    assert not rt.setAutoLimit("fec", "??") and rt.autoLimits["fec"] == "on"
    assert make(tmp_path)[0].autoLimits["fec"] == "on", "saved in the presets file"
    rt.setAuto(False)
    assert rt.fecMode == "off", "a preset again: the preset's own choice"
    assert (
        vp.validate({"name": "x", "size": "1280x720", "fps": 30, "bitrateKbps": 1024, "gopS": 1, "fec": "??"})["fec"]
        == "auto"
    )


def test_the_spares_take_part_of_the_bitrate_never_more_and_the_pilot_still_sees_his_own(tmp_path):
    read = {"codec": "h265", "size": "1280x720", "fps": 30, "bitrateKbps": 1700, "gopS": 0.5}
    calls = []
    rt, sent, _ = make(tmp_path, result={"state": "applied", "read": read})
    rt._api = lambda host, changes: calls.append(changes) or {"state": "applied"}
    rt.setReserve(0.17)  # no preset yet: nothing known to scale
    assert calls == []
    rt.apply("6")  # 2048 kbit/s
    assert calls[-1]["video0"]["bitrate"] == 1700, "2048 minus the spares' 17 %"
    assert rt.nowFor(0)["bitrateKbps"] == 2048, "shown as the pilot's bitrate"
    assert rt.label == "6 · Середній · 2 Мбіт/с", "no «changed» mark"
    rt.setReserve(0.18)
    assert len(calls) == 1, "a small change is not sent"
    rt.setReserve(0.25)
    assert calls[-1] == {"video0": {"bitrate": 1536}} and rt.message == "Пресет 6 «Середній» застосовано в камері"
    rt.setReserve(0.0)
    assert calls[-1] == {"video0": {"bitrate": 2048}}, "no spares: the whole bitrate back to the picture"
    rt.setReserve(0.0)
    assert len(calls) == 3


def test_scaling_helpers():
    assert vp.scaled_kbps(2048, 0.25) == 1536 and vp.scaled_kbps(300, 0.35) == vp.MIN_KBPS
    lines, found = vp.scaled_lines(["cli -s .video0.bitrate 2000", "cli -s .video1.bitrate 900"], 0.1)
    assert found and lines == ["cli -s .video0.bitrate 1800", "cli -s .video1.bitrate 900"]
    changes, found = vp.scaled_changes({"video0": {"fps": 30}}, 0.2)
    assert not found and changes == {"video0": {"fps": 30}}


def test_a_camera_deleted_from_the_archive_leaves_no_last_choice(tmp_path):
    rt, _, store = make(tmp_path)
    rt.apply("5")
    rt.chooseFor(1, "4")
    rt.forget("c1")
    data = store.load()
    assert not [k for k in data if k.startswith("c1")] and vp.STATION_SLOTS in data, "the presets stay the station's"
