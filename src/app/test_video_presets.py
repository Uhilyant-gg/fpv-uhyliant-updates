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


def test_eight_slots_on_keys_3_to_0_with_defaults_from_the_weakest_link(tmp_path):
    rt, _, _ = make(tmp_path)
    keys = [s["key"] for s in rt.slots]
    assert keys == ["3", "4", "5", "6", "7", "8", "9", "0"], "keys 1 and 2 are «Авто 1» and «Авто 2»"
    assert rt.slots[0]["name"] == "0,1 Мбіт/с" and rt.slots[0]["bitrateKbps"] == 100
    assert rt.slots[7]["name"] == "6 Мбіт/с" and rt.slots[7]["bitrateKbps"] == 6144
    assert not any(s["empty"] for s in rt.slots), "the ladder's 8 steps"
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
    assert "\n2=" not in agent.table[0] and "\n1=" not in agent.table[0], "1 and 2 are the two «Авто», no rows"
    assert vp.table_text({}, rt.autoLimits)[1] == vp.table_text({}, rt.autoLimits)[1], "same table, same id"


def test_a_preset_goes_by_its_number_and_the_camera_confirms_it(tmp_path):
    rt, agent, store = make(tmp_path)
    assert rt.apply("7")
    assert agent.device == "c1" and agent.want == {"number": 7}, "only the number goes"
    assert rt.message == "Застосовую в камері…" and rt.activeKey == "7"
    agent.answer()
    assert rt.message == "Пресет 7 · 1 Мбіт/с застосовано в камері" and rt.messageOk
    assert rt.label == "7 · 1 Мбіт/с"
    assert store.load()["c1"]["active"] == "7", "remembered for this camera"
    now = rt.nowFor(0)
    assert now["known"] and now["bitrateKbps"] == 1024 and now["size"] == "1280x720", "what the camera says it holds"
    assert rt.saveSlot("0", {"name": "Своє", "size": "1280x720", "fps": 30, "bitrateKbps": 2048})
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
    rt.apply("7")
    agent.answer()
    assert rt.stepBitrate(-1)
    assert agent.want == {"number": vp.NUMBER_OWN, "own": (768, 30, 1280, 720)}
    agent.answer()
    assert rt.label == "7 · 0,8 Мбіт/с*"
    rt.stepBitrate(+1)
    rt.stepBitrate(+1)
    assert rt.bitrateKbps == 1536 and agent.want["own"][0] == 1536
    assert not rt.setBitrate(50000) and not rt.setBitrate(99), "out of range never reaches the camera"
    assert store.load()["c1"]["own"]["bitrateKbps"] == 1536
    rt.apply("7")
    assert agent.want == {"number": 7} and "own" not in store.load()["c1"], "a preset again: its own values go"


def test_empty_slot_and_no_camera_are_explained(tmp_path):
    rt, agent, _ = make(tmp_path)
    rt.clearSlot("7")
    assert not rt.apply("7") and rt.message.startswith("Цей слот порожній")
    rt._devices.activeId = ""
    assert not rt.apply("3") and rt.message == vp.MESSAGES["no-camera"]


def test_saving_and_clearing_slots_validates_values(tmp_path):
    rt, agent, store = make(tmp_path)
    good = {"name": "Ніч", "size": "1280x720", "fps": 60, "bitrateKbps": 4500}
    assert rt.saveSlot("9", good)
    assert rt.slots[6]["name"] == "Ніч" and store.load()[vp.STATION_SLOTS]["9"]["fps"] == 60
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
    assert rt.slots[5]["name"] == "1,9 Мбіт/с", "a refused value changes nothing"
    rt.apply("9")
    assert rt.clearSlot("9") and rt.activeKey == "" and agent.want is None, "nothing chosen: the camera keeps its own"


def test_presets_are_the_stations_and_each_camera_keeps_only_its_last_choice(tmp_path):
    rt, agent, store = make(tmp_path)
    rt.saveSlot("5", {"name": "Моє", "size": "1280x720", "fps": 30, "bitrateKbps": 3000})
    rt.apply("5")
    rt._devices.activeId = "c2"
    rt._devices.changed.emit()
    assert agent.want is None, "the other camera chose nothing yet"
    assert rt.activeKey == "" and rt.slots[2]["name"] == "Моє", "one list for every camera (owner, option «А»)"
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
    assert rt.rebuildLadder() and rt.slots[1]["name"] == "0,2 Мбіт/с"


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
    assert rt.label == "Авто 1 · 1,5 Мбіт/с · 30 к/с"
    assert rt.autoReason == "нижче, 1,5 Мбіт/с · 30 к/с — пінг 250 мс", rt.autoReason
    state = rt.autoStateFor(0)
    assert state == {"auto": True, "kbps": 1536, "fps": 30, "reason": "пінг 250 мс", "trend": "down"}
    agent.answer(bitrateKbps=512, fps=30, reason=7, trend="down", noStation=True)
    assert rt.autoStateFor(0)["reason"] == "немає зв’язку зі станцією — найнижчий бітрейт"
    assert rt.autoStateFor(1) == {}, "Uhiles has one stream"
    assert rt.choose("5") and not rt.auto and agent.want == {"number": 5}, "the pilot's key wins over Auto"


def test_both_cameras_losses_tell_the_link(tmp_path):
    """Third review of PR 965: with camera 2 on the full screen camera 1 sends about 15 packets a second, and an overload
    was seen late. Each camera's loss weighs by its packets."""
    assert vp.link_loss(0, 15, 10, 285) == 9.5, "seen at once, though none of camera 1's few packets was lost"
    assert vp.link_loss(6.2, 15, 0, 285) == 0.3, "one of camera 1's few is not an overload"
    assert vp.link_loss(5, 400, 5, 10) == 5
    assert vp.link_loss(5, 400, 0, 0) == 5 and vp.link_loss(None, 0, None, 0) == 0, "one camera: its own"
    rt, agent, _ = make(tmp_path)
    rt.choose("1")
    rt.observe({"lossPct": 0, "linkLossPct": 9.5, "jitterMs": 2, "latencyMs": 20, "lost": False, "kbps": 120})
    assert agent.report["lossPct"] == 9.5, "the camera is told the link's loss"
    agent.answer(bitrateKbps=100, fps=15, reason=2, why=2, trend="down")
    assert rt.autoStateFor(0)["reason"] == "втрати 9.5%"
    rt.observe({"lossPct": 3, "jitterMs": 2, "latencyMs": 20, "lost": False})
    assert agent.report["lossPct"] == 3


def test_auto_on_the_camera_says_why_with_no_video_no_figures_and_heat(tmp_path):
    """«Авто» on the camera (owner 2026-12-15): the station only shows what the camera chose and why: video lost or
    figures gone = the camera steps down by itself (uhagent.c AU_QUIET_WAIT), the heat easing named too."""
    rt, agent, _ = make(tmp_path)
    rt.choose("1")
    agent.answer(bitrateKbps=2048, fps=30, reason=8, trend="down")
    assert rt.autoStateFor(0)["reason"] == "відео не доходить до станції — камера знижує крок за кроком"
    assert rt.autoReason == "нижче, 2 Мбіт/с · 30 к/с — відео не доходить до станції — камера знижує крок за кроком"
    agent.answer(bitrateKbps=1536, fps=30, reason=9, trend="down")
    assert rt.autoStateFor(0)["reason"] == "станція не надсилає дані про канал — камера знижує крок за кроком"
    agent.answer(bitrateKbps=1536, fps=30, reason=4, trend="", heatLevel=1)
    assert rt.autoStateFor(0)["reason"] == "канал добрий, камера гаряча — бітрейт −25 %, до 30 к/с"
    assert "камера гаряча — бітрейт −25 %, до 30 к/с" in rt.autoCard["why"]
    agent.answer(bitrateKbps=1024, fps=30, reason=1, heatLevel=2)
    assert rt.autoStateFor(0)["reason"] == "увімкнено, камера дуже гаряча — бітрейт −50 %, до 30 к/с"
    assert vp.heat_text({"heatLevel": None}) == "" and vp.heat_text({"heatLevel": "x"}) == ""
    # The composed USB picture's 30-frame cap is gone (owner 2026-12-16): only the heat is a reason.
    assert vp.heat_text({"usbPicFps": 30}) == "" and "тепловізор" not in vp.heat_text({"heatLevel": 1, "usbPicFps": 30})


def test_a_fixed_preset_held_lower_says_why_on_the_bar(tmp_path):
    """Owner's drone E3822A (2.1.30 tests): «Максимум» 60 к/с, the camera gives 30 for its heat; the bar's hint names
    the reason (it was said only under «Авто»)."""
    rt, agent, _ = make(tmp_path)
    rt.choose("0")
    agent.answer(fps=30, heatLevel=1)
    want = rt.wantFor(0)
    assert want["fps"] == 60 and want["heldWhy"] == "камера гаряча — бітрейт −25 %, до 30 к/с"
    agent.answer()
    assert rt.wantFor(0)["heldWhy"] == "", "nothing holds it: no reason"


def test_the_ladder_keeps_720p_so_switching_never_pauses_the_picture():
    assert {p["size"] for p in vp.DEFAULTS.values()} == {"1280x720"}, "one size in flight (owner, 2026-12-02)"
    assert vp.DEFAULTS["3"]["fps"] == 10 and vp.DEFAULTS["3"]["bitrateKbps"] == 100, "«Мінімум» (owner «А»)"
    assert max(vp.LADDER_KBPS) <= 6144, "Starlink on the drone carries at most ~6 Mbit/s"
    assert sum(k <= 2560 for k in vp.LADDER_KBPS) > len(vp.LADDER_KBPS) / 2, "most steps where Starlink is reliable"


def test_the_owners_ladder_for_both_cameras_with_the_frames_their_bitrate_carries():
    """Owner 2026-12-17: the same layout for both cameras, «Авто 1 · Авто 2 · 0,1 · 0,2 · 0,3 · 0,6 · 1 · 1,9 · 3,4 · 6
    Мбіт/с», steps «у рази»."""
    ladder = [(p["bitrateKbps"], p["fps"]) for p in vp.DEFAULTS.values()]
    assert ladder == [(100, 10), (200, 15), (300, 15), (600, 30), (1024, 30), (1946, 30), (3482, 30), (6144, 60)]
    assert [vp.mbps(k) for k, _ in ladder] == ["0,1", "0,2", "0,3", "0,6", "1", "1,9", "3,4", "6"]
    assert list(vp.DEFAULTS) == ["3", "4", "5", "6", "7", "8", "9", "0"], "keys 1 and 2: the two «Авто»"
    assert vp.AUTO_KEYS == ("1", "2") and vp.number_of("3") == 3 and vp.number_of("0") == 10
    assert all(fps == (vp.fps_for_kbps(kbps) or vp.FLIGHT_TOP_FPS) for kbps, fps in ladder), "FPS_FOR_KBPS"
    assert [k for k, fps in ladder if fps == 60] == [6144], "60 frames only from 4 Mbit/s"
    assert [p["name"] for p in vp.DEFAULTS.values()] == [vp.step_name(k) for k, _ in ladder], "named by the bitrate"


def test_quality_and_smoothness_bars_come_from_the_bench():
    rows = [(vp.quality_of(p["bitrateKbps"], p["fps"]), vp.smoothness_of(p["fps"])) for p in vp.DEFAULTS.values()]
    quality = [q for q, _ in rows]
    assert quality[0] == 35 and quality[4] == 56 and quality[-1] == 87, quality  # 100 · 10, 1 · 30, 6 · 60 (VMAF)
    assert all(b >= a - 1 for a, b in zip(quality, quality[1:])), "never clearly worse a step up"
    assert [s for _, s in rows] == [28, 44, 44, 72, 72, 72, 72, 100]
    assert vp.quality_of(2048, 60) < vp.quality_of(2048, 30), "60 frames on the same bitrate: each frame softer"
    hint = vp.compare_hint(vp.DEFAULTS["8"], vp.DEFAULTS["7"], "7")
    assert hint.startswith("Чіткіше за 7") and "сиплеться швидше" in hint, hint
    assert "плавніше (15 → 30 к/с)" in vp.compare_hint(vp.DEFAULTS["6"], vp.DEFAULTS["5"], "5")
    assert vp.compare_hint(vp.DEFAULTS["3"], None, "").startswith("Найменше навантаження")
    rt_rows = make_rows()
    assert all({"quality", "smooth", "hint", "fit", "real"} <= set(r) for r in rt_rows if not r["empty"])


def test_each_auto_has_its_own_loss_protection(tmp_path):
    """Bench 2.1.51 M2: «Захист від втрат» of «Авто 2» did nothing, «Авто 1»'s was used."""
    rt, _, _ = make(tmp_path)
    assert rt.setAutoSetting(1, "fec", "on") and rt.setAutoSetting(2, "fec", "off")
    rt.choose("2")
    assert rt.fecMode == "off"
    rt.choose("1")
    assert rt.fecMode == "on"


def make_rows():
    import tempfile

    return make(Path(tempfile.mkdtemp()))[0].slots


def test_old_ladders_are_reset_to_the_new_defaults(tmp_path):
    """Dev only, no migration (owner): a presets file of the old ladder gets the nine new steps, edited ones too."""
    store = vp.VideoPresetStore(tmp_path / "video-presets.json")
    store.save({vp.STATION_SLOTS: {"4": {"name": "Моє", "size": "1280x720", "fps": 30, "bitrateKbps": 1536}}})
    rt = vp.VideoPresetsRuntime(store, Devices(), Connections(), FakeAgent())
    assert [s["bitrateKbps"] for s in rt.slots if not s["empty"]] == list(vp.LADDER_KBPS)
    assert rt.saveSlot("4", {"name": "Моє", "size": "1280x720", "fps": 30, "bitrateKbps": 1536})
    rt2 = vp.VideoPresetsRuntime(store, Devices(), Connections(), FakeAgent())
    assert rt2.slots[1]["name"] == "Моє", "the pilot's own edit on the new ladder stays"


def test_the_station_marks_what_the_link_carries_and_never_switches(tmp_path):
    rt, agent, _ = make(tmp_path)
    clock = [100.0]
    rt._clock = rt._link._clock = lambda: clock[0]
    assert all(s.get("fit", "") == "" for s in rt.slots) and not rt.linkNow["fresh"], "nothing measured yet: no marks"
    rt.apply("8")
    agent.answer()
    for loss in (5, 4, 6):  # 1.9 Mbit/s set, only ~1.5 come through with losses: the link is full
        clock[0] += 1
        rt.observe({"kbps": 1500, "lossPct": loss, "lost": False, "fps": 30})
    fit = {s["key"]: s.get("fit", "") for s in rt.slots}
    assert [k for k, f in fit.items() if f == "over"] == ["8", "9", "0"], fit
    assert [k for k, f in fit.items() if f == "best"] == ["7"], "the best one with a fifth spare (≤1,2 Мбіт/с)"
    assert rt.activeKey == "8" and agent.want == {"number": 8}, "a hand-picked preset is never switched"
    assert rt.linkNow["text"] == "канал тягне ~1,5 Мбіт/с, втрат 6 %"
    assert next(s for s in rt.slots if s["key"] == "8")["real"] == "надходить 1,5 Мбіт/с · 30 к/с"
    clock[0] += 1
    rt.observe({"kbps": 2300, "lossPct": 0, "lost": False})  # it carried more without losses: random ones
    assert not any(s.get("fit") == "over" for s in rt.slots)
    assert [s["key"] for s in rt.slots if s.get("fit") == "best"] == ["8"], "proven: what came in cleanly"
    clock[0] += vp.LINK_FRESH_S + 1
    assert all(s.get("fit", "") == "" for s in rt.slots), "old figures: no marks"


def test_the_auto_card_says_what_auto_chose_and_why(tmp_path):
    rt, agent, _ = make(tmp_path)
    clock = [10.0]
    rt._clock = rt._link._clock = lambda: clock[0]
    card = rt.autoCard
    assert (
        not card["on"] and card["head"] == "Авто вимкнено" and "100 кбіт/с … 6 Мбіт/с · пінг ≤ 150 мс" in card["limits"]
    )
    rt.choose("1")
    assert rt.autoCard["head"] == "Авто 1 → чекаю відповіді камери"
    for loss in (3, 3):
        clock[0] += 1
        rt.observe({"kbps": 3072, "lossPct": loss, "lost": False, "latencyMs": 40})
    clock[0] += 1
    rt.observe({"kbps": 3000, "lossPct": 0, "lost": False, "latencyMs": 40})
    agent.answer(bitrateKbps=2048, fps=30, reason=4, why=0, trend="")
    card = rt.autoCard
    assert card["on"] and card["head"] == "Авто 1 → 2 Мбіт/с · 30 к/с", card
    assert card["why"] == "канал добрий, канал тягне ~3 Мбіт/с, втрат 0 %", card


def test_good_news_fades_after_3_s_and_errors_stay(tmp_path):
    from PySide6.QtCore import QCoreApplication

    app = QCoreApplication.instance() or QCoreApplication([])  # timers need one
    rt, _, _ = make(tmp_path)
    assert rt.rebuildLadder() and rt.message == "Стандартні пресети відновлено"
    assert rt._fade.isActive() and rt._fade.interval() == vp.MESSAGE_FADE_MS == 3000
    rt._fade.timeout.emit()
    assert rt.message == ""
    assert not rt.saveSlot("4", {"name": " ", "size": "1280x720", "fps": 30, "bitrateKbps": 1000})
    assert not rt._fade.isActive() and rt.message == vp.MESSAGES["invalid"], "an error stays"
    assert app is not None


def test_rebuild_brings_back_the_stations_presets(tmp_path):
    rt, _, _ = make(tmp_path)
    rt.saveSlot("5", {"name": "Моє", "size": "1920x1080", "fps": 30, "bitrateKbps": 3000})
    assert rt.rebuildLadder() and rt.slots[2]["name"] == "0,3 Мбіт/с"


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
    data[vp.STATION_LADDER] = vp.LADDER_VERSION
    store.save(data)
    rt2 = vp.VideoPresetsRuntime(store, Devices(), Connections(), FakeAgent())
    assert (rt2.autoLimits["minFps"], rt2.autoLimits["maxFps"]) == (30, 60)
    slot = next(s for s in rt2.slots if s["key"] == "5")
    assert slot["fps"] == 60 and "gopS" not in slot
    assert vp.validate({"name": "x", "size": "1280x720", "fps": 90, "bitrateKbps": 6144})["fps"] == 60


def test_the_flight_bar_gets_what_the_camera_holds(tmp_path):
    rt, agent, _ = make(tmp_path)
    assert rt.presetsFor(0)[4] == {
        "key": "7",
        "name": rt.slots[4]["name"],
        "size": rt.slots[4]["size"],
        "fps": rt.slots[4]["fps"],
        "bitrateKbps": rt.slots[4]["bitrateKbps"],
        "active": False,
        "givenFps": 0,
        "heavy": False,
        "unavailable": "",
    }, "the menu shows each preset in short"
    agent.state = None
    assert rt.nowFor(0) == {"known": False, "at": ""}, "the agent does not answer: not known"
    assert rt.wantFor(0) == {}, "no preset chosen yet"
    rt.apply("3")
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
    assert rt.saveSlot("4", {"name": "Моє", "size": "640x360", "fps": 30, "bitrateKbps": 768})
    data = store.load()
    data[vp.STATION_SLOTS]["3"] = {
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
    middle = next(p for p in vp.DEFAULTS.values() if p["name"] == "1 Мбіт/с")
    assert (middle["size"], middle["fps"], middle["bitrateKbps"]) == ("1280x720", 30, 1024)


def test_every_preset_has_its_loss_protection_and_auto_is_the_default(tmp_path):
    rt, _, _ = make(tmp_path)
    assert all(s["fec"] == "auto" for s in rt.slots if not s["empty"])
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
    rt.apply("7")
    agent.answer(encoderKbps=800, sharePct=25)
    assert rt.nowFor(0)["bitrateKbps"] == 1024 and rt.label == "7 · 1 Мбіт/с", "no «changed» mark"


def test_helpers():
    assert vp.number_of("3") == 3 and vp.number_of("9") == 9 and vp.number_of("0") == 10
    assert vp.number_of("1") == 0 and vp.number_of("2") == 0, "1 and 2 are the two «Авто» (number 1 on the camera)"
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
    assert rt.apply("3")
    agent.answer(encoderKbps=1000)
    assert rt.message == "Пресет 3 · 0,1 Мбіт/с застосовано в камері", "the camera did take the preset"
    assert rt.label == "3 · 0,1 Мбіт/с (камера шле 1 Мбіт/с)"
    assert rt.nowFor(0)["bitrateKbps"] == 1000
    agent.answer(encoderKbps=1700)  # FEC spares come out of the bitrate: the encoder below the pilot's is no news
    rt.apply("8")
    agent.answer(encoderKbps=1300)
    assert rt.label == "8 · 1,9 Мбіт/с"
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
    assert rt.apply("7")
    agent.answer(realFps=30.0, sensorFps=30, wantFps=30, fpsReason="", fpsFixes=0)
    assert rt.fpsNote == "" and rt.fpsBrief == "" and rt.label == "7 · 1 Мбіт/с"
    agent.answer(realFps=4.99, sensorFps=5, wantFps=30, fpsReason="sensor-fixing", fpsFixes=1)
    assert rt.fpsNote == "камера дає 5 к/с замість 30: сенсор сповільнився — камера сама повертає його частоту"
    assert rt.fpsBrief == "камера: 5 к/с замість 30" and len(rt.fpsBrief) <= 26
    assert rt.label == "7 · 1 Мбіт/с · 5 к/с"
    agent.answer(realFps=4.99, sensorFps=5, wantFps=30, fpsReason="sensor-stuck", fpsFixes=0)
    assert "оновлення прошивки камери" in rt.fpsNote
    agent.answer(realFps=12.0, sensorFps=30, wantFps=30, fpsReason="encoder", fpsFixes=1)
    assert rt.fpsNote.startswith("камера дає 12 к/с замість 30: кодер")
    rt.choose("1")
    agent.answer(bitrateKbps=1536, fps=30, realFps=5.0, wantFps=30, fpsReason="sensor-fixing")
    assert rt.label == "Авто 1 · 1,5 Мбіт/с · 5 к/с", "«Авто» shows the frames really given"
    agent.answer(realFps=5.0, wantFps=30)  # an agent's figures without a reason: nothing said
    assert rt.fpsNote == ""


def test_the_bar_says_when_the_camera_does_not_hold_the_chosen_preset(tmp_path):
    """Owner's drone 2026-12-11: «Мінімум» on the bar while the camera sent 6,3 Мбіт/с · 30 к/с (its agent was silent)."""
    rt, agent, _ = make(tmp_path)
    assert rt.notAppliedFor(0) == "", "nothing chosen: «Як у камері»"
    assert rt.apply("3")
    agent.answer()
    assert rt.notAppliedFor(0) == ""
    agent.state = None  # the agent stops answering
    assert rt.notAppliedFor(0) == "камера не відповідає — пресет не застосовано"
    assert rt.notAppliedFor(1) == "", "another stream has no presets"
    agent.answer()
    agent.state["number"] = 10  # the camera holds another preset, nothing is being applied
    assert rt.notAppliedFor(0) == "камера тримає інший пресет"
    agent.state["number"] = vp.NUMBER_OWN
    assert rt.notAppliedFor(0) == "", "the pilot's own values (− / +) are the chosen preset changed by hand"


def test_labels_say_the_frames_the_camera_really_gives(tmp_path):
    """Bench 2026-12-11: «Авто · 2,5 Мбіт/с · 5 к/с» for an hour after a power-on (the agent held the boot's 5) while 30
    came; «0 · Максимум — 60 к/с» while the sensor's mode gives 30. The labels follow the frames really given."""
    rt, agent, _ = make(tmp_path)
    rt.choose("1")
    agent.answer(bitrateKbps=2560, fps=5, realFps=5.0, wantFps=5, fpsReason="")
    assert rt.label == "Авто 1 · 2,5 Мбіт/с · 5 к/с", "just after the boot the camera does give 5"
    agent.answer(bitrateKbps=2560, fps=5, realFps=29.9, wantFps=5, fpsReason="")
    assert rt.label == "Авто 1 · 2,5 Мбіт/с · 30 к/с", "the camera settled: its real 30, not the held 5"
    assert rt.apply("0")
    agent.answer(realFps=30.0, sensorFps=30, wantFps=60, fpsReason="")
    assert rt.label.endswith(" · 30 к/с"), rt.label
    top = next(p for p in rt.presetsFor(0) if p["key"] == "0")
    assert top["fps"] == 60 and top["givenFps"] == 30
    assert all(p["givenFps"] == 0 for p in rt.presetsFor(0) if p["key"] != "0")
    agent.answer(realFps=59.0, sensorFps=60, wantFps=60, fpsReason="")
    assert not rt.label.endswith("к/с") and next(p for p in rt.presetsFor(0) if p["key"] == "0")["givenFps"] == 0


def test_a_station_that_only_looks_changes_no_preset(tmp_path):
    """Owner 2026-12-11: another station of the group flies the camera; this one's presets are refused with the reason
    (its agent takes no preset from here), nothing is stored or sent."""
    rt, agent, store = make(tmp_path)
    why = "Керує станція «ПК А» (Іван): змінювати камеру й дрон може лише вона."
    agent.reads_only = lambda device: device == "c1"
    agent.readOnlyWhy = why
    for choose in (
        lambda: rt.apply("7"),
        lambda: rt.choose("1"),
        lambda: rt.chooseFor(0, "5"),
        lambda: rt.setBitrate(2048),
    ):
        assert not choose()
    assert rt.message == why and not rt.messageOk
    assert agent.want is None and "c1" not in store.load(), "nothing chosen, nothing kept"
    agent.reads_only = lambda device: False
    assert rt.apply("7") and agent.want == {"number": 7}, "the pilot station again: as before"


def test_a_ping_measured_across_a_short_outage_does_not_reach_auto(tmp_path):
    """Owner's drone 2026-12-11: after a 1-s gap the ping read 1007 ms for 5 s and «Авто» on the camera stepped down
    for it. For PING_AFTER_PAUSE_S after the picture paused (held) or was lost the camera gets the ping as unknown;
    the losses still go, and the station's own figures (the reason's words) keep the real value."""
    rt, agent, _ = make(tmp_path)
    clock = [100.0]
    rt._clock = lambda: clock[0]
    rt.observe({"lost": False, "held": False, "lossPct": 0, "jitterMs": 1, "latencyMs": 30})
    assert agent.report["latencyMs"] == 30
    rt.observe({"lost": False, "held": True, "lossPct": 12, "jitterMs": 2, "latencyMs": 1007})
    assert agent.report["latencyMs"] is None and agent.report["lossPct"] == 12
    for _ in range(5):
        clock[0] += 1
        rt.observe({"lost": False, "held": False, "lossPct": 0, "jitterMs": 1, "latencyMs": 1007})
        assert agent.report["latencyMs"] is None
    assert rt._report["latencyMs"] == 1007
    clock[0] += 1
    rt.observe({"lost": False, "held": False, "lossPct": 0, "jitterMs": 1, "latencyMs": 400})
    assert agent.report["latencyMs"] == 400, "a high ping well after the outage still counts"


def test_no_link_figures_reach_auto_until_the_first_picture_after_the_camera_restarted(tmp_path):
    """Bench 2.1.36 row 16: after an in-flight camera reboot the station waited ~6 s for the first full frame and said
    «lost»; «Авто» on the camera went 0,6 → 0,3 Мбіт/с («відео не доходить до станції») on a good link."""
    rt, agent, _ = make(tmp_path)
    clock = [1000.0]
    rt._clock = lambda: clock[0]
    uptime = {"c1": 900.0}
    agent.report_for = lambda device: {"uptimeS": uptime[device]} if device in uptime else {}
    lost = {"lost": True, "held": False, "lossPct": 0, "jitterMs": 0, "latencyMs": 40, "fps": 0}
    shown = {"lost": False, "held": False, "lossPct": 0, "jitterMs": 1, "latencyMs": 40, "fps": 30}
    rt.observe(lost)
    assert agent.report["lost"] is True, "a camera up long: a lost video is the link's (congestion)"
    uptime["c1"] = 10.0  # rebooted: its agent answers again
    for _ in range(6):
        clock[0] += 1
        uptime["c1"] += 1
        rt.observe(lost)
        assert agent.report == {}, "waiting for its first full frame: no figures"
    clock[0] += 1
    uptime["c1"] += 1
    rt.observe(shown)
    assert agent.report["fps"] == 30
    clock[0] += 1
    uptime["c1"] += 1
    rt.observe(lost)
    assert agent.report["lost"] is True, "after the first picture a loss is the link's again"


def test_auto_figures_from_a_camera_without_uptime_are_never_held_back(tmp_path):
    rt, agent, _ = make(tmp_path)  # another firmware: the agent tells no uptime
    rt.observe({"lost": True, "held": False, "lossPct": 5, "jitterMs": 0, "latencyMs": 40, "fps": 0})
    assert agent.report["lost"] is True and agent.report["lossPct"] == 5


def test_two_autos_each_with_its_own_bitrates_on_keys_1_and_2(tmp_path):
    """Owner 2026-12-17: «Авто 1» (0,1…6 by default) and «Авто 2» (0,1…1,2) on the keys 1 and 2; the camera's agent
    has one «Авто» (number 1), so the table carries the limits of the one chosen (any agent takes it)."""
    rt, agent, store = make(tmp_path)
    assert "lim=100 6144 10 60 150 1" in agent.table[0]
    rows = rt.autoRowsFor(0)
    assert [(r["key"], r["title"], r["chosen"]) for r in rows] == [("1", "Авто 1", False), ("2", "Авто 2", False)]
    assert rows[0]["details"] == "0,1…6 Мбіт/с · пінг до 150 мс" and rows[1]["details"].startswith("0,1…1,2 Мбіт/с")
    assert rt.choose("2") and rt.auto and rt.autoMode == 2 and agent.want == {"number": vp.NUMBER_AUTO}
    assert "lim=100 1229 10 30 150 1" in agent.table[0], "«Авто 2»'s own settings"
    assert rt.message == "Застосовую в камері…" and store.load()["c1"]["autoMode"] == 2
    agent.answer(bitrateKbps=1024, fps=30, reason=4)
    assert rt.label == "Авто 2 · 1 Мбіт/с · 30 к/с" and rt.shortLabelFor(0) == "Авто 2"
    assert rt.message.startswith("Авто 2: камера сама регулює бітрейт у межах 0,1…1,2 Мбіт/с")
    assert [r["chosen"] for r in rt.autoRowsFor(0)] == [False, True]
    assert rt.setAutoKbps(2, "maxKbps", 600) and "lim=100 600 10 30 150 1" in agent.table[0], "sent at once"
    assert rt.setAutoKbps(2, "minKbps", 1024) and rt.autoKbpsAll["2"] == {"minKbps": 1024, "maxKbps": 1024}
    assert not rt.setAutoKbps(2, "maxKbps", 50) and not rt.setAutoKbps(3, "maxKbps", 600)
    # each «Авто» its own ping, reaction and loss protection (owner: «налаштування не мають бути спільні»)
    assert rt.setAutoSetting(2, "maxDelayMs", 300) and "lim=1024 1024 30 30 300 1" in agent.table[0]
    assert rt.setAutoSetting(2, "reaction", "fast") and rt.setAutoSetting(2, "fec", "off")
    assert rt.autoLimitsAll["2"]["fec"] == "off" and rt.autoLimitsAll["1"]["maxDelayMs"] == 150
    assert rt.autoLimitsAll["1"]["reaction"] == "normal" and rt.autoLimitsAll["1"]["fec"] == "auto"
    assert not rt.setAutoSetting(2, "maxDelayMs", 5) and not rt.setAutoSetting(3, "fec", "off")
    assert rt.choose("1") and rt.autoMode == 1 and "lim=100 6144 10 60 150 1" in agent.table[0]
    assert rt.setAutoKbps(1, "maxKbps", 3482) and rt.autoLimits["maxKbps"] == 3482, "«Авто 1» = the same limits"
    assert rt.auto_kbps(1) == {"minKbps": 100, "maxKbps": 3482} and rt.autoKbpsAll["1"]["maxKbps"] == 3482
    rt._devices.activeId = "c2"
    assert rt.autoKbpsAll["2"]["maxKbps"] == 1024, "one set for every drone and camera (owner 2026-12-17)"
    assert set(vp.LADDER_KBPS) | {1229, 12288} <= set(vp.AUTO_LIMIT_CHOICES) == set(sorted(vp.AUTO_LIMIT_CHOICES))


def test_a_step_s_bitrate_is_changed_by_a_click(tmp_path):
    """Owner 2026-12-17: «Відеопотоки» only sets the station's one set up — a click changes a step's bitrate; the step
    is named by it, the frames follow it; «Скинути» brings the ladder back."""
    rt, agent, store = make(tmp_path)
    rt.apply("8")
    assert rt.setStepKbps("8", 2560) and rt.slots[5]["name"] == "2,5 Мбіт/с" and rt.slots[5]["fps"] == 30
    assert "8=1280x720 30 2560" in agent.table[0] and rt.stepsKbps[5] == 2560
    assert rt.setStepKbps("8", 4096) and rt.slots[5]["fps"] == 60, "the frames follow the bitrate"
    assert not rt.setStepKbps("8", 50) and not rt.setStepKbps("2", 600), "only 0,1…12 Мбіт/с, only the keys 3…0"
    assert vp.VideoPresetsRuntime(store, Devices(), Connections(), FakeAgent()).slots[5]["bitrateKbps"] == 4096, "kept"
    assert rt.rebuildLadder() and rt.stepsKbps == list(vp.LADDER_KBPS)


def test_fps_of_a_paused_camera_is_ignored_until_two_seconds_after_it_resumes(tmp_path):
    """2.1.36 bench: every flight journal began with «Авто 1 · 5 к/с» (the camera's count of the paused home screen)
    while the real stream was 30 fps."""
    rt, agent, _ = make(tmp_path)
    now = [100.0]
    rt._clock = lambda: now[0]
    paused = [True]
    agent.video_paused = lambda device_id: paused[0]
    rt.choose("1")
    agent.answer(bitrateKbps=1536, fps=30, realFps=5.0, wantFps=30, fpsReason="sensor-fixing")
    assert "5 к/с" not in rt.label and rt.fpsNote == "", rt.label  # paused: the 5 fps means nothing
    paused[0] = False  # ▶: the video goes again, the count still covers the paused seconds
    agent.answer(bitrateKbps=1536, fps=30, realFps=5.0, wantFps=30, fpsReason="sensor-fixing")
    assert "5 к/с" not in rt.label and rt.fpsNote == ""
    now[0] += 1.9
    assert "5 к/с" not in rt.label
    now[0] += 0.2  # past 2 s: the camera's figure counts again
    assert rt.label == "Авто 1 · 1,5 Мбіт/с · 5 к/с"
