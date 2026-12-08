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
    """The camera's agent (camera_agent.encoder_apply): every request it got, (host, changes)."""
    sent = []

    def api(h, changes):
        sent.append((h, changes))
        return result or {"state": "applied"}

    store = vp.VideoPresetStore(tmp_path / "video-presets.json")
    rt = vp.VideoPresetsRuntime(store, Devices(), Connections(host), api, run_async=False)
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
    assert sent == [("10.147.17.5", {"video0": {"size": "1280x720", "fps": 30, "bitrate": 2048, "gopSize": 1}})]
    assert rt.activeKey == "6" and rt.label == "6 · Середній · 2 Мбіт/с"
    assert rt.message == "Пресет 6 «Середній» застосовано в камері" and rt.messageOk
    assert store.load()["c1"]["active"] == "6", "remembered for this camera"
    now = rt.nowFor(0)
    assert now["known"] and now["bitrateKbps"] == 2048 and now["size"] == "1280x720", "as the camera confirmed it"


def test_quick_bitrate_steps_mark_the_preset_as_changed(tmp_path):
    rt, sent, _ = make(tmp_path)
    rt.apply("6")
    assert rt.stepBitrate(-1)
    assert sent[-1][1] == {"video0": {"bitrate": 1536}}
    assert rt.label == "6 · Середній* · 1,5 Мбіт/с"
    rt.stepBitrate(+1)
    rt.stepBitrate(+1)
    assert rt.bitrateKbps == 2560
    assert not rt.setBitrate(50000) and not rt.setBitrate(100), "out of range never reaches the camera"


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


def test_a_connected_camera_gets_its_last_preset_again_once(tmp_path):
    store = vp.VideoPresetStore(tmp_path / "video-presets.json")
    store.save({"c1": {"active": "4", "bitrateKbps": 1024}, "c2": {"auto": True}})
    api = []
    connections = Connections("")
    devices = Devices("c1")
    rt = vp.VideoPresetsRuntime(
        store, devices, connections, lambda h, changes: api.append(changes) or {"state": "applied"}, run_async=False
    )
    rt._say("моє повідомлення", True)
    devices.changed.emit()
    assert api == [], "not reachable yet: nothing sent"
    connections.host = "10.147.17.5"
    devices.changed.emit()
    assert len(api) == 1 and api[0]["video0"]["bitrate"] == vp.DEFAULTS["4"]["bitrateKbps"]
    assert rt.message == "моє повідомлення", "sent quietly"
    devices.changed.emit()
    assert len(api) == 1, "once per station run"
    devices.activeId = "c2"
    devices.changed.emit()
    assert len(api) == 1, "a camera in «Авто» starts by itself with the first second"


LIMITS = dict(vp.AUTO_LIMIT_DEFAULTS, maxKbps=4096, minKbps=512, maxFps=60, minFps=15, maxDelayMs=100)


def test_auto_lowers_the_bitrate_first_then_the_frames_and_comes_back_up():
    r = vp.AutoRegulator()
    r.start(LIMITS, 2048, 60, 120, 12288)
    assert (r.kbps, r.fps) == (2048, 30), "below 4 Mbit/s 30 frames look better than 60 (owner, 2026-12-06)"
    r.start(LIMITS, 4096, 60, 120, 12288)
    assert (r.kbps, r.fps) == (4096, 60)
    bad = {"lossPct": 0, "jitterMs": 3, "latencyMs": 180}
    good = {"lossPct": 0, "jitterMs": 3, "latencyMs": 40}
    assert [r.update(bad, t, LIMITS, 120, 12288) for t in range(2)] == [0, -1], "2 bad seconds (normal)"
    assert r.kbps == 3072 and r.fps == 30, "under 4 Mbit/s: 60 → 30 frames in the same step"
    assert r.reason == "пінг 180 мс" and r.trend == "down"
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
    assert (r.kbps, r.fps) == (4096, 60), "back up to the pilot's highest, 60 frames only from 4 Mbit/s"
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
    rt, calls, _ = make(tmp_path)
    rt.apply("6")
    assert rt.setAutoLimit("maxFps", 60) and rt.setAutoLimit("maxDelayMs", 100)
    assert rt.choose("1") and rt.auto
    assert calls[-1][1] == {"video0": {"bitrate": 2048}}, "starts from what the camera holds, never the size"
    assert rt.label == "Авто · 2 Мбіт/с · 30 к/с" and rt.message == ""
    clock = [0.0]
    rt._clock = lambda: clock[0]
    for _ in range(2):
        clock[0] += 1
        rt.observe({"lossPct": 0, "jitterMs": 2, "latencyMs": 250})
    assert calls[-1][1]["video0"]["bitrate"] == 1536 and "size" not in calls[-1][1]["video0"]
    assert rt.autoReason == "нижче, 1,5 Мбіт/с · 30 к/с — пінг 250 мс", rt.autoReason
    assert rt.nowFor(0)["bitrateKbps"] == 1536, "what the camera holds follows the steps it confirmed"
    state = rt.autoStateFor(0)
    assert state["auto"] and state["kbps"] == 1536 and state["trend"] == "down"
    assert rt.autoStateFor(1) == {}, "Uhiles has one stream"
    assert rt.choose("5") and not rt.auto, "the pilot's key wins over Auto"


def test_the_ladder_keeps_720p_so_switching_never_pauses_the_picture():
    assert {p["size"] for p in vp.DEFAULTS.values()} == {"1280x720"}, "one size in flight (owner, 2026-12-02)"
    assert vp.DEFAULTS["2"]["fps"] == 30 and vp.DEFAULTS["8"]["fps"] == 30
    assert vp.DEFAULTS["9"]["fps"] == 60 and vp.DEFAULTS["0"]["fps"] == 60, "60 frames only from 4 Mbit/s"
    assert max(vp.LADDER_KBPS) <= 6144, "Starlink on the drone carries at most ~6 Mbit/s"
    assert sum(k <= 2560 for k in vp.LADDER_KBPS) >= 6, "most steps where Starlink works reliably"


def test_rebuild_brings_back_the_stations_presets(tmp_path):
    rt, _, _ = make(tmp_path)
    rt.saveSlot("4", {"name": "Моє", "size": "1920x1080", "fps": 30, "bitrateKbps": 3000, "gopS": 2})
    assert rt.rebuildLadder() and rt.slots[2]["name"] == "Ощадливий"


def test_auto_keeps_to_the_limits_shared_by_all_cameras(tmp_path):
    rt, sent, store = make(tmp_path)
    assert rt.autoLimits == vp.AUTO_LIMIT_DEFAULTS
    assert rt.setAutoLimit("maxKbps", 2048) and rt.setAutoLimit("minFps", 20) and rt.setAutoLimit("maxDelayMs", 200)
    assert not rt.setAutoLimit("maxKbps", 99999) and not rt.setAutoLimit("reaction", "now")
    assert not rt.setAutoLimit("priority", "smooth")
    rt._devices.activeId = "c2"
    assert rt.autoLimits["maxKbps"] == 2048, "one set of limits for all the cameras"
    assert rt.setAutoLimit("maxFps", 10) and rt.autoLimits["minFps"] == 10, "the upper limit takes the lower along"
    assert rt.setAutoLimit("minKbps", 100) and not rt.setAutoLimit("minKbps", 99), "from 100 kbit/s (owner)"
    assert not rt.chooseFor(2, "1") and not rt.autoFor(2), "another stream than the camera's own: no presets"


def test_auto_limits_are_kept_with_no_camera_picked(tmp_path):
    rt, _sent, store = make(tmp_path)
    rt._devices.activeId = ""
    assert rt.setAutoLimit("maxKbps", 3072), "no camera: the limits are still kept"
    assert store.load()[vp.STATION_LIMITS]["maxKbps"] == 3072
    assert rt.autoLimits["maxKbps"] == 3072


def test_a_setting_by_hand_goes_into_the_camera(tmp_path):
    rt, sent, _ = make(tmp_path)
    rt.setAuto(True)
    assert rt.setNow("fps", 60)
    assert sent[-1][1]["video0"]["fps"] == 60
    assert not rt.auto, "a choice by hand turns «Авто» off"
    assert rt.activeKey == "" and rt.message == "Застосовано в камері ✓"
    assert rt.nowFor(0)["fps"] == 60
    assert not rt.setNow("fps", 7), "only allowed values reach the camera"


def test_the_flight_bar_gets_what_the_camera_holds(tmp_path):
    rt, sent, _ = make(tmp_path)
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
    assert rt.nowFor(0) == {"known": False, "at": ""}, "nothing sent yet: not known"
    assert rt.wantFor(0) == {}, "no preset chosen yet"
    rt.apply("2")
    assert rt.wantFor(0)["size"] == rt.slots[0]["size"]
    assert rt.nowFor(0)["known"]
    assert rt.autoLimitsFor(0)["maxKbps"] == vp.AUTO_LIMIT_DEFAULTS["maxKbps"]
    assert rt.presetsFor(1) == [] and rt.nowFor(1) == {} and rt.shortLabelFor(1) == ""


def test_a_preset_goes_through_the_cameras_agent_without_a_pause(tmp_path):
    rt, calls, _ = make(tmp_path)
    assert rt.apply("6")
    assert calls[-1] == ("10.147.17.5", {"video0": {"size": "1280x720", "fps": 30, "bitrate": 2048, "gopSize": 1}})
    rt.apply("9")
    assert calls[-1][1] == {"video0": {"fps": 60, "bitrate": 4096}}, "only what differs: the size stays"
    rt.setBitrate(1024)
    assert calls[-1][1] == {"video0": {"bitrate": 1024}}


def test_a_preset_of_another_size_is_marked_and_auto_keeps_the_size(tmp_path):
    rt, calls, _ = make(tmp_path)
    rt.apply("6")
    assert rt.saveSlot("9", {"name": "Деталі", "size": "1920x1080", "fps": 60, "bitrateKbps": 6144, "gopS": 1})
    assert [p["key"] for p in rt.presetsFor(0) if p["heavy"]] == ["9"]
    assert not rt.saveSlot("9", {"name": "Х", "size": "1920x1080", "fps": 120, "bitrateKbps": 6144, "gopS": 1})
    assert "60 к/с" in rt.message
    rt.choose("1")
    assert "size" not in calls[-1][1]["video0"], "«Авто» never changes the size in flight"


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
        store, Devices(), Connections("10.147.17.5"), lambda h, changes: {"state": "applied"}, run_async=False
    )
    assert rt2.slots[0]["size"] == "1280x720" and rt2.slots[1]["size"] == "640x360"


def test_a_camera_without_uhiles_takes_nothing(tmp_path):
    rt, sent, _ = make(tmp_path, result={"state": "unsupported", "message": "Камера ще не на прошивці Uhiles"})
    rt.choose("1")
    assert rt.autoStateFor(0)["kbps"] == 0, "the camera never got it: nothing shown as held"
    assert not rt.apply("6") or rt.message == "Камера ще не на прошивці Uhiles"
    assert rt.activeKey == ""


def test_a_step_the_camera_did_not_get_is_undone(tmp_path):
    rt, _, _ = make(tmp_path)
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
    rt, _, _ = make(tmp_path)
    clock = [0.0]
    rt._clock = lambda: clock[0]
    rt._devices.activeId = "c2"
    rt.apply("6")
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


def test_every_station_preset_has_a_full_frame_every_second():
    # Owner chose «А» (2026-12-06, the quality bench): 0.5 s loses detail in motion, 2 s gains nothing.
    assert {p["gopS"] for p in vp.DEFAULTS.values()} == {1}
    saver = next(p for p in vp.DEFAULTS.values() if p["name"] == "Ощадливий")
    assert (saver["size"], saver["fps"], saver["bitrateKbps"]) == ("1280x720", 30, 1024)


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
    rt, calls, _ = make(tmp_path)
    rt.setReserve(0.17)  # no preset yet: nothing known to scale
    assert calls == []
    rt.apply("6")  # 2048 kbit/s
    assert calls[-1][1]["video0"]["bitrate"] == 1700, "2048 minus the spares' 17 %"
    assert rt.nowFor(0)["bitrateKbps"] == 2048, "shown as the pilot's bitrate"
    assert rt.label == "6 · Середній · 2 Мбіт/с", "no «changed» mark"
    rt.setReserve(0.18)
    assert len(calls) == 1, "a small change is not sent"
    rt.setReserve(0.25)
    assert calls[-1][1] == {"video0": {"bitrate": 1536}} and rt.message == "Пресет 6 «Середній» застосовано в камері"
    assert rt.nowFor(0)["bitrateKbps"] == 2048
    rt.setReserve(0.0)
    assert calls[-1][1] == {"video0": {"bitrate": 2048}}, "no spares: the whole bitrate back to the picture"
    rt.setReserve(0.0)
    assert len(calls) == 3


def test_scaling_helpers():
    assert vp.scaled_kbps(2048, 0.25) == 1536 and vp.scaled_kbps(300, 0.35) == vp.MIN_KBPS
    changes, found = vp.scaled_changes({"video0": {"fps": 30}}, 0.2)
    assert not found and changes == {"video0": {"fps": 30}}
    assert vp.channel_of(0) == 0 and vp.channel_of(1) == -1 and vp.channel_of("x") == -1


def test_a_camera_deleted_from_the_archive_leaves_no_last_choice(tmp_path):
    rt, _, store = make(tmp_path)
    rt.apply("5")
    store.save({**store.load(), "c1#video1": {"active": "4"}})  # a second stream of the official firmware
    rt._data = store.load()
    rt.forget("c1")
    data = store.load()
    assert not [k for k in data if k.startswith("c1")] and vp.STATION_SLOTS in data, "the presets stay the station's"
