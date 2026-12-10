from PySide6.QtCore import QObject, Signal

from pathlib import Path
import video_presets as vp


class Devices(QObject):
    changed = Signal()

    def __init__(self, active="c1"):
        super().__init__()
        self.activeId = active


class Connections:
    def control_host(self, device_id):
        return "10.147.17.5"


class FakeAgent(QObject):
    """The camera's agent as the presets see it: takes the table and the chosen number; ``answer()`` plays the camera
    putting the chosen preset into its encoder and saying so in its status (uhagent.c vp_loop)."""

    changed = Signal()

    def __init__(self, presets=True):
        super().__init__()
        self.presets = presets
        self.table = None
        self.device, self.want, self.report = "", None, None
        self.state = None  # None: the agent does not answer

    def set_presets_table(self, text, table_id):
        self.table = (text, table_id)

    def set_video(self, device, want):
        self.device, self.want = device, want

    def set_video_report(self, report):
        self.report = report

    def video_state(self):
        return dict(self.state) if self.state is not None else None

    def answer(self, slots=None, **over):
        """The camera applied what was chosen (a preset by its number, its own values, or «Авто»)."""
        if not self.presets:
            self.state = {"presets": False}
        else:
            number = (self.want or {}).get("number", 0)
            video = {"presets": True, "tableId": self.table[1], "number": number, "known": True, "failed": False}
            if number == vp.NUMBER_OWN:
                kbps, fps, w, h = self.want["own"]
                video.update(size=f"{w}x{h}", fps=fps, bitrateKbps=kbps)
            elif 2 <= number <= 10:
                key = "0" if number == 10 else str(number)
                line = next(x for x in self.table[0].splitlines() if x.startswith(f"{key}="))
                size, fps, kbps = line[2:].split()
                video.update(size=size, fps=int(fps), bitrateKbps=int(kbps))
            video.update(over)
            self.state = video
        self.changed.emit()


def make(tmp_path, presets=True):
    store = vp.VideoPresetStore(tmp_path / "video-presets.json")
    agent = FakeAgent(presets)
    rt = vp.VideoPresetsRuntime(store, Devices(), Connections(), agent)
    agent.answer()
    return rt, agent, store


def test_nine_slots_on_keys_2_to_0_with_defaults_from_the_weakest_link(tmp_path):
    rt, _, _ = make(tmp_path)
    keys = [s["key"] for s in rt.slots]
    assert keys == ["2", "3", "4", "5", "6", "7", "8", "9", "0"]
    assert rt.slots[0]["name"] == "Мінімум" and rt.slots[0]["bitrateKbps"] == 100
    assert rt.slots[8]["name"] == "Максимум" and rt.slots[8]["bitrateKbps"] == 6144
    assert not any(s["empty"] for s in rt.slots), "the station fills every slot by itself"
    assert rt.label == "Як у камері", "no preset yet: the camera keeps its own settings"


def test_the_whole_table_goes_to_the_camera_and_its_id_changes_with_any_edit(tmp_path):
    rt, agent, _ = make(tmp_path)
    text, first = agent.table
    lines = text.splitlines()
    assert lines[0] == f"id={first:08x}" and lines[1] == "lim=100 6144 10 60 150 1"
    assert lines[2:] == [f"{k}=1280x720 {p['fps']} {p['bitrateKbps']}" for k, p in vp.DEFAULTS.items()]
    assert len(text) <= 510, "one packet"
    rt.setAutoLimit("maxDelayMs", 200)
    assert agent.table[1] != first and "lim=100 6144 10 60 200 1" in agent.table[0]
    second = agent.table[1]
    rt.saveSlot("9", {"name": "Ніч", "size": "1920x1080", "fps": 60, "bitrateKbps": 5000})
    assert agent.table[1] != second and "9=1920x1080 60 5000" in agent.table[0]
    rt.clearSlot("9")
    assert "\n9=" not in agent.table[0]
    assert vp.table_text({}, rt.autoLimits)[1] == vp.table_text({}, rt.autoLimits)[1], "same table, same id"


def test_a_preset_goes_by_its_number_and_the_camera_confirms_it(tmp_path):
    rt, agent, store = make(tmp_path)
    assert rt.apply("6")
    assert agent.device == "c1" and agent.want == {"number": 6}, "only the number goes"
    assert rt.message == "Застосовую в камері…" and rt.activeKey == "6"
    agent.answer()
    assert rt.message == "Пресет 6 «Середній» застосовано в камері" and rt.messageOk
    assert rt.label == "6 · Середній · 2 Мбіт/с"
    assert store.load()["c1"]["active"] == "6", "remembered for this camera"
    now = rt.nowFor(0)
    assert now["known"] and now["bitrateKbps"] == 2048 and now["size"] == "1280x720", "what the camera says it holds"
    assert rt.choose("0") and agent.want == {"number": 10}, "key 0 is number 10"


def test_a_choice_the_camera_never_shows_is_said(tmp_path):
    rt, agent, _ = make(tmp_path)
    clock = [0.0]
    rt._clock = lambda: clock[0]
    rt.apply("3")
    agent.answer(failed=True)
    assert rt.message == vp.MESSAGES["failed"] and not rt.messageOk
    rt.apply("4")
    clock[0] += vp.APPLY_WAIT_S + 1
    agent.answer(number=0)
    assert rt.message == vp.MESSAGES["failed"]


def test_a_choice_waits_for_the_agent_and_an_old_agent_takes_none(tmp_path):
    rt, agent, _ = make(tmp_path)
    agent.state = None
    assert rt.apply("5") and agent.want == {"number": 5}
    assert rt.message == vp.MESSAGES["waiting"], "sent as soon as the agent answers"
    old, old_agent, _ = make(tmp_path / "old", presets=False)
    assert not old.apply("5") and old.message == vp.MESSAGES["old-agent"], "owner «3 А»: no way around it"
    assert old.activeKey == "" and old_agent.want is None


def test_quick_bitrate_steps_are_the_pilots_own_values_and_mark_the_preset(tmp_path):
    rt, agent, store = make(tmp_path)
    rt.apply("6")
    agent.answer()
    assert rt.stepBitrate(-1)
    assert agent.want == {"number": vp.NUMBER_OWN, "own": (1536, 30, 1280, 720)}
    agent.answer()
    assert rt.label == "6 · Середній* · 1,5 Мбіт/с"
    rt.stepBitrate(+1)
    rt.stepBitrate(+1)
    assert rt.bitrateKbps == 2560 and agent.want["own"][0] == 2560
    assert not rt.setBitrate(50000) and not rt.setBitrate(99), "out of range never reaches the camera"
    assert store.load()["c1"]["own"]["bitrateKbps"] == 2560
    rt.apply("6")
    assert agent.want == {"number": 6} and "own" not in store.load()["c1"], "a preset again: its own values go"


def test_empty_slot_and_no_camera_are_explained(tmp_path):
    rt, agent, _ = make(tmp_path)
    rt.clearSlot("7")
    assert not rt.apply("7") and rt.message.startswith("Цей слот порожній")
    rt._devices.activeId = ""
    assert not rt.apply("2") and rt.message == vp.MESSAGES["no-camera"]


def test_saving_and_clearing_slots_validates_values(tmp_path):
    rt, agent, store = make(tmp_path)
    good = {"name": "Ніч", "size": "1280x720", "fps": 60, "bitrateKbps": 4500}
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
    assert not rt.saveSlot("8", {**good, "bitrateKbps": 3000})
    assert rt.message == "60 к/с потребують щонайменше 4 Мбіт/с — підніміть бітрейт або зменшіть кадри"
    assert rt.slots[6]["name"] == "Високий", "a refused value changes nothing"
    rt.apply("9")
    assert rt.clearSlot("9") and rt.activeKey == "" and agent.want is None, "nothing chosen: the camera keeps its own"


def test_presets_are_the_stations_and_each_camera_keeps_only_its_last_choice(tmp_path):
    rt, agent, store = make(tmp_path)
    rt.saveSlot("5", {"name": "Моє", "size": "1280x720", "fps": 30, "bitrateKbps": 3000})
    rt.apply("5")
    rt._devices.activeId = "c2"
    rt._devices.changed.emit()
    assert agent.want is None, "the other camera chose nothing yet"
    assert rt.activeKey == "" and rt.slots[3]["name"] == "Моє", "one list for every camera (owner, option «А»)"
    rt.apply("3")
    rt._devices.activeId = "c1"
    rt._devices.changed.emit()
    assert agent.device == "c1" and agent.want == {"number": 5}, "a camera gets its own last choice"
    data = store.load()
    assert data["c1"]["active"] == "5" and data["c2"]["active"] == "3"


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
    assert rt.saveSlot("4", {"name": "Без камери", "size": "1280x720", "fps": 30, "bitrateKbps": 1536})
    assert store.load()[vp.STATION_SLOTS]["4"]["name"] == "Без камери"
    assert rt.rebuildLadder() and rt.slots[2]["name"] == "Ощадливий"


def test_the_last_choice_goes_to_the_camera_from_the_start(tmp_path):
    store = vp.VideoPresetStore(tmp_path / "video-presets.json")
    store.save({"c1": {"active": "4", "bitrateKbps": 1024}, "c2": {"auto": True}})
    agent = FakeAgent()
    devices = Devices("c1")
    rt = vp.VideoPresetsRuntime(store, devices, Connections(), agent)
    assert agent.want == {"number": 4} and rt.activeKey == "4" and agent.table is not None
    devices.activeId = "c2"
    devices.changed.emit()
    assert agent.device == "c2" and agent.want == {"number": vp.NUMBER_AUTO}


def test_key_1_turns_auto_on_on_the_camera(tmp_path):
    rt, agent, _ = make(tmp_path)
    rt.apply("6")
    agent.answer()
    assert rt.choose("1") and rt.auto and agent.want == {"number": vp.NUMBER_AUTO}
    rt.observe({"lossPct": 0, "jitterMs": 2, "latencyMs": 250, "lost": False})
    assert agent.report["latencyMs"] == 250, "the link's figures go to the camera, it decides"
    agent.answer(bitrateKbps=1536, fps=30, size="1280x720", reason=2, why=1, trend="down")
    assert rt.label == "Авто · 1,5 Мбіт/с · 30 к/с"
    assert rt.autoReason == "нижче, 1,5 Мбіт/с · 30 к/с — пінг 250 мс", rt.autoReason
    state = rt.autoStateFor(0)
    assert state == {"auto": True, "kbps": 1536, "fps": 30, "reason": "пінг 250 мс", "trend": "down"}
    agent.answer(bitrateKbps=512, fps=30, reason=7, trend="down", noStation=True)
    assert rt.autoStateFor(0)["reason"] == "немає зв’язку зі станцією — найнижчий бітрейт"
    assert rt.autoStateFor(1) == {}, "Uhiles has one stream"
    assert rt.choose("5") and not rt.auto and agent.want == {"number": 5}, "the pilot's key wins over Auto"


def test_the_ladder_keeps_720p_so_switching_never_pauses_the_picture():
    assert {p["size"] for p in vp.DEFAULTS.values()} == {"1280x720"}, "one size in flight (owner, 2026-12-02)"
    assert vp.DEFAULTS["2"]["fps"] == 10 and vp.DEFAULTS["2"]["bitrateKbps"] == 100, "«Мінімум» (owner «А»)"
    assert vp.DEFAULTS["3"]["fps"] == 30 and vp.DEFAULTS["8"]["fps"] == 30
    assert vp.DEFAULTS["9"]["fps"] == 60 and vp.DEFAULTS["0"]["fps"] == 60, "60 frames only from 4 Mbit/s"
    assert max(vp.LADDER_KBPS) <= 6144, "Starlink on the drone carries at most ~6 Mbit/s"
    assert sum(k <= 2560 for k in vp.LADDER_KBPS) >= 6, "most steps where Starlink works reliably"


def test_rebuild_brings_back_the_stations_presets(tmp_path):
    rt, _, _ = make(tmp_path)
    rt.saveSlot("4", {"name": "Моє", "size": "1920x1080", "fps": 30, "bitrateKbps": 3000})
    assert rt.rebuildLadder() and rt.slots[2]["name"] == "Ощадливий"


def test_auto_keeps_to_the_limits_shared_by_all_cameras(tmp_path):
    rt, _, _ = make(tmp_path)
    assert rt.autoLimits == vp.with_fps(dict(vp.AUTO_LIMIT_DEFAULTS))
    assert rt.setAutoLimit("maxKbps", 2048) and rt.setAutoLimit("maxDelayMs", 200)
    assert not rt.setAutoLimit(
        "minFps", 20
    ), "frames follow the bitrate: no frame limits of their own (owner 2026-12-10)"
    assert not rt.setAutoLimit("maxKbps", 99999) and not rt.setAutoLimit("reaction", "now")
    assert not rt.setAutoLimit("priority", "smooth")
    rt._devices.activeId = "c2"
    assert rt.autoLimits["maxKbps"] == 2048, "one set of limits for all the cameras"
    assert rt.setAutoLimit("maxKbps", 100) and rt.autoLimits["minKbps"] == 100, "the upper limit takes the lower along"
    assert rt.autoLimits["maxFps"] == 10
    assert rt.setAutoLimit("minKbps", 100) and not rt.setAutoLimit("minKbps", 99), "from 100 kbit/s (owner)"
    assert not rt.chooseFor(2, "1") and not rt.autoFor(2), "another stream than the camera's own: no presets"


def test_auto_limits_are_kept_with_no_camera_picked(tmp_path):
    rt, _, store = make(tmp_path)
    rt._devices.activeId = ""
    assert rt.setAutoLimit("maxKbps", 3072), "no camera: the limits are still kept"
    assert store.load()[vp.STATION_LIMITS]["maxKbps"] == 3072
    assert rt.autoLimits["maxKbps"] == 3072


def test_a_setting_by_hand_goes_into_the_camera(tmp_path):
    rt, agent, _ = make(tmp_path)
    rt.setAuto(True)
    assert rt.setNow("fps", 60)
    assert agent.want == {"number": vp.NUMBER_OWN, "own": (4096, 60, 1280, 720)}, "60 frames lift the bitrate"
    assert not rt.auto, "a choice by hand turns «Авто» off"
    agent.answer()
    assert rt.activeKey == "" and rt.message == "Застосовано в камері ✓"
    assert rt.nowFor(0)["fps"] == 60
    assert not rt.setNow("fps", 7), "only allowed values reach the camera"
    assert rt.setNow("bitrate", 150) and agent.want["own"] == (150, 10, 1280, 720), "less bitrate, fewer frames"
    assert rt.setNow("fps", 15) and agent.want["own"] == (200, 15, 1280, 720), "more frames, the least bitrate for them"


def test_bitrate_and_frames_go_together_as_on_the_camera():
    """Owner 2026-12-09 («А»): 720p holds 100 kbit/s only at ≤10 frames (the bench); the agent keeps the same table."""
    assert [vp.fps_for_kbps(k) for k in (100, 199, 200, 399, 400, 4095, 4096)] == [10, 10, 15, 15, 30, 30, 0]
    assert [vp.kbps_for_fps(f) for f in (10, 15, 30, 60)] == [100, 200, 400, 4096]
    for kbps in range(100, 8000, 50):
        top = vp.fps_for_kbps(kbps)
        assert not top or vp.kbps_for_fps(top) <= kbps, "both ways agree"
    agent = (Path(__file__).resolve().parents[1] / "agent" / "uhagent.c").read_text(encoding="utf-8")
    pairs = ", ".join(f"{{{k}, {f}}}" for k, f in vp.FPS_FOR_KBPS[:-1])
    assert f"fps_for_kbps_tab[][2] = {{{pairs}, {{VP_FPS_HIGH_FROM, 30}}}}" in agent
    assert vp.FPS_FOR_KBPS[-1] == (vp.FPS_HIGH_FROM_KBPS, 30) and "#define VP_FPS_HIGH_FROM 4096" in agent
    assert "#define VP_LOW_QP_BELOW 512" in agent and "#define VP_LOW_MAX_QP 48" in agent


def test_auto_limits_move_bitrate_and_frames_together(tmp_path):
    rt, agent, _ = make(tmp_path)
    assert rt.autoLimits["minKbps"] == 100 and rt.autoLimits["minFps"] == 10
    rt.setAutoLimit("minKbps", 1000)
    assert rt.autoLimits["minFps"] == 30, "a higher lowest bitrate carries more frames"
    rt.setAutoLimit("minKbps", 100)
    assert rt.autoLimits["minFps"] == 10, "down to 100: the lowest frames to 10 by themselves"
    rt.setAutoLimit("minKbps", 200)
    assert rt.autoLimits["minFps"] == 15
    rt.setAutoLimit("maxKbps", 3000)
    assert rt.autoLimits["maxFps"] == 30
    rt.setAutoLimit("maxKbps", 4096)
    assert rt.autoLimits["maxFps"] == 60, "from 4 Mbit/s: 60 frames"
    assert "lim=200 4096 15 60 150 1" in agent.table[0]


def test_old_frame_limits_and_presets_are_read_as_today(tmp_path):
    """Owner 2026-12-10: no frame sliders in «Авто», no 90/120 frames, no «кадр кожні … с»: old values read, ignored."""
    rt, _, store = make(tmp_path)
    data = store.load()
    data[vp.STATION_LIMITS] = {"minKbps": 1000, "maxKbps": 6144, "minFps": 5, "maxFps": 120}
    data[vp.STATION_SLOTS] = {"5": {"name": "Швидко", "size": "1280x720", "fps": 120, "bitrateKbps": 8000}}
    store.save(data)
    rt2 = vp.VideoPresetsRuntime(store, Devices(), Connections(), FakeAgent())
    assert (rt2.autoLimits["minFps"], rt2.autoLimits["maxFps"]) == (30, 60)
    slot = next(s for s in rt2.slots if s["key"] == "5")
    assert slot["fps"] == 60 and "gopS" not in slot
    assert vp.validate({"name": "x", "size": "1280x720", "fps": 90, "bitrateKbps": 6144})["fps"] == 60


def test_the_flight_bar_gets_what_the_camera_holds(tmp_path):
    rt, agent, _ = make(tmp_path)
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
    agent.state = None
    assert rt.nowFor(0) == {"known": False, "at": ""}, "the agent does not answer: not known"
    assert rt.wantFor(0) == {}, "no preset chosen yet"
    rt.apply("2")
    agent.answer()
    assert rt.wantFor(0)["size"] == rt.slots[0]["size"]
    assert rt.nowFor(0)["known"]
    assert rt.autoLimitsFor(0)["maxKbps"] == vp.AUTO_LIMIT_DEFAULTS["maxKbps"]
    assert rt.presetsFor(1) == [] and rt.nowFor(1) == {} and rt.shortLabelFor(1) == ""


def test_a_preset_of_another_size_is_marked(tmp_path):
    rt, agent, _ = make(tmp_path)
    rt.apply("6")
    agent.answer()
    assert rt.saveSlot("9", {"name": "Деталі", "size": "1920x1080", "fps": 60, "bitrateKbps": 6144})
    assert [p["key"] for p in rt.presetsFor(0) if p["heavy"]] == ["9"]
    assert vp.FPS == (10, 15, 30, 60), "no 90/120 (owner 2026-12-10)"


def test_the_stations_old_presets_move_to_720p_and_the_pilots_stay(tmp_path):
    rt, _, store = make(tmp_path)
    assert rt.saveSlot("3", {"name": "Моє", "size": "640x360", "fps": 30, "bitrateKbps": 768})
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
    rt2 = vp.VideoPresetsRuntime(store, Devices(), Connections(), FakeAgent())
    assert rt2.slots[0]["size"] == "1280x720" and rt2.slots[1]["size"] == "640x360"


def test_station_presets_have_no_full_frame_interval():
    # The camera heals with its intra refresh; the table never sent a full-frame interval (owner 2026-12-10).
    assert all("gopS" not in p for p in vp.DEFAULTS.values())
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


def test_the_pilot_sees_his_own_bitrate_whatever_the_spares_take(tmp_path):
    # The camera's agent takes the spares' share out of the encoder's bitrate itself; the station shows the pilot's.
    rt, agent, _ = make(tmp_path)
    rt.apply("6")
    agent.answer(encoderKbps=1536, sharePct=25)
    assert rt.nowFor(0)["bitrateKbps"] == 2048 and rt.label == "6 · Середній · 2 Мбіт/с", "no «changed» mark"


def test_helpers():
    assert vp.number_of("2") == 2 and vp.number_of("9") == 9 and vp.number_of("0") == 10 and vp.number_of("1") == 0
    assert vp.channel_of(0) == 0 and vp.channel_of(1) == -1 and vp.channel_of("x") == -1
    assert vp.why_text(3, {"latencyMs": 300, "lossPct": 2.5}) == "пінг 300 мс, втрати 2.5%"


def test_a_camera_deleted_from_the_archive_leaves_no_last_choice(tmp_path):
    rt, _, store = make(tmp_path)
    rt.apply("5")
    store.save({**store.load(), "c1#video1": {"active": "4"}})  # a second stream of the official firmware
    rt._data = store.load()
    rt.forget("c1")
    data = store.load()
    assert not [k for k in data if k.startswith("c1")] and vp.STATION_SLOTS in data, "the presets stay the station's"


def test_the_camera_s_real_bitrate_is_shown_when_it_cannot_go_that_low(tmp_path):
    """Drone test 2026-12-09: preset 2 «0,5 Мбіт/с», the camera sent 1.0–1.2 — Waybeam up to image v0.2.10 never runs
    under 1000 kbit/s (its VENC_BITRATE_MIN_KBPS); the agent reports the encoder's real rate and the station shows it."""
    rt, agent, _ = make(tmp_path)
    assert rt.apply("2")
    agent.answer(encoderKbps=1000)
    assert rt.message == "Пресет 2 «Мінімум» застосовано в камері", "the camera did take the preset"
    assert rt.label == "2 · Мінімум · 0,1 Мбіт/с (камера шле 1 Мбіт/с)"
    assert rt.nowFor(0)["bitrateKbps"] == 1000
    agent.answer(encoderKbps=1700)  # FEC spares come out of the bitrate: the encoder below the pilot's is no news
    rt.apply("5")
    agent.answer(encoderKbps=1300)
    assert rt.label == "5 · Нижче середнього · 1,5 Мбіт/с"
    assert vp.real_kbps({"bitrateKbps": 1536, "encoderKbps": 1300}) == 1536


def test_the_agent_never_asks_the_encoder_below_the_image_s_floor():
    """1000 on an image up to v0.2.10; v0.2.11 names its lowered floor (256) for the agent (test_camera_agent runs it)."""
    source = (Path(__file__).resolve().parents[1] / "agent" / "uhagent.c").read_text(encoding="utf-8")
    assert "#define VP_ENC_FLOOR_OLD 1000" in source
    assert '"/usr/share/uhyliant/venc-min-kbps"' in source and '"/tmp/uhvenc-floor"' in source
    assert "if (enc < vp_floor) enc = vp_floor;" in source


def test_fewer_frames_than_set_are_said_with_the_reason(tmp_path):
    """Real SSC30KQ 2026-12-10 on «Максимум»: 5 fps for minutes after a watchdog reboot, only the bar's figures showed
    it. The camera's agent reads the frames really delivered; the bar and «Обладнання» say the truth and why."""
    rt, agent, _ = make(tmp_path)
    assert rt.apply("6")
    agent.answer(realFps=30.0, sensorFps=30, wantFps=30, fpsReason="", fpsFixes=0)
    assert rt.fpsNote == "" and rt.fpsBrief == "" and rt.label == "6 · Середній · 2 Мбіт/с"
    agent.answer(realFps=4.99, sensorFps=5, wantFps=30, fpsReason="sensor-fixing", fpsFixes=1)
    assert rt.fpsNote == "камера дає 5 к/с замість 30: сенсор сповільнився — камера сама повертає його частоту"
    assert rt.fpsBrief == "камера: 5 к/с замість 30" and len(rt.fpsBrief) <= 26
    assert rt.label == "6 · Середній · 2 Мбіт/с · 5 к/с"
    agent.answer(realFps=4.99, sensorFps=5, wantFps=30, fpsReason="sensor-stuck", fpsFixes=0)
    assert "оновлення прошивки камери" in rt.fpsNote
    agent.answer(realFps=12.0, sensorFps=30, wantFps=30, fpsReason="encoder", fpsFixes=1)
    assert rt.fpsNote.startswith("камера дає 12 к/с замість 30: кодер")
    rt.choose("1")
    agent.answer(bitrateKbps=1536, fps=30, realFps=5.0, wantFps=30, fpsReason="sensor-fixing")
    assert rt.label == "Авто · 1,5 Мбіт/с · 5 к/с", "«Авто» shows the frames really given"
    agent.answer(realFps=5.0, wantFps=30)  # an agent's figures without a reason: nothing said
    assert rt.fpsNote == ""
