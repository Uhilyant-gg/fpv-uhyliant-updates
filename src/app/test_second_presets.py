"""Camera 2's own presets (owner 2026-12-16): the same ladder, its own frames and picture, its own «Авто», the shared
link with camera 2 giving way first."""

from PySide6.QtCore import QObject, Signal

import camera_pip as cp
import second_presets as sp
import video_presets as vp


def test_the_same_ladder_as_the_main_camera():
    assert list(sp.STEPS.values()) == list(vp.LADDER_KBPS) == [100, 200, 300, 600, 1024, 1946, 3482, 6144]
    assert [vp.mbps(k) for k in sp.STEPS.values()] == ["0,1", "0,2", "0,3", "0,6", "1", "1,9", "3,4", "6"]
    assert list(sp.STEPS) == ["3", "4", "5", "6", "7", "8", "9", "0"] and sp.AUTO_KEYS == ("1", "2")
    assert [sp.preset_of(k) for k in sp.STEPS] == list(cp.LADDER), "the names the camera takes"
    assert all(sp.key_of(sp.preset_of(k)) == k for k in sp.STEPS) and sp.key_of("auto") == "1"
    assert sp.preset_of("2") == "auto2" and sp.key_of("auto2") == "2"
    assert [sp.key_of(p) for p in cp.OLD_LADDER] == ["3", "5", "6", "7", "8", "9", "0"], "an older step: its nearest"


def test_each_step_shows_the_frames_and_picture_of_that_camera():
    # a 720×576 grabber at 25: the low steps halve the picture, 0,1 at most 15 frames — as the camera does (uh_usbdev.c)
    grab = {k: sp.stream_params(k, 720, 576, 25) for k in sp.STEPS}
    assert (grab["3"]["w"], grab["3"]["h"], grab["3"]["fps"]) == (352, 288, 15)
    assert (grab["4"]["w"], grab["4"]["fps"]) == (352, 25)
    assert (grab["5"]["w"], grab["5"]["fps"]) == (352, 25)
    assert (grab["6"]["w"], grab["6"]["h"], grab["6"]["fps"]) == (720, 576, 25)
    assert grab["0"]["kbps"] == 6144 and grab["0"]["fps"] == 25
    # a 256×192 thermal core at 9 frames: its own size and frames on every step
    core = {k: sp.stream_params(k, 256, 192, 9) for k in sp.STEPS}
    assert {(p["w"], p["h"], p["fps"]) for p in core.values()} == {(256, 192, 9)}
    # «Авто»: the device's frames (smooth first: often a thermal camera)
    assert sp.stream_params("1", 720, 576, 25) == {"w": 720, "h": 576, "fps": 25, "kbps": 400}


class Pip(QObject):
    changed = Signal()

    def __init__(self, ladder=True, preset="auto"):
        super().__init__()
        self._state = {"preset": preset, "usb": {"width": 720, "height": 576, "fps": 25}, "stream": {"on": True}}
        if ladder:
            self._state["ladder"] = True
        self.sent = []

    hasPreset = True
    rawOnly = False

    @property
    def ladder(self):
        return self._state.get("ladder") is True

    @property
    def preset(self):
        return self._state["preset"]

    wantedPreset = property(lambda self: self._state["preset"])

    def setPreset(self, preset):
        self.sent.append(preset)
        self._state["preset"] = preset


class Main(QObject):
    changed = Signal()
    auto = True
    bitrateKbps = 0


def test_each_camera_its_own_preset_from_its_own_row():
    pip, main = Pip(), Main()
    rt = sp.SecondPresets(pip, main)
    assert rt.auto and rt.shortLabel == "Авто 1"
    assert rt.choose("7") and pip.sent == ["k1024"], "camera 2's own choice"
    assert main.auto and main.bitrateKbps == 0, "the main camera's choice untouched"
    assert rt.shortLabel == "1 Мбіт/с" and not rt.auto
    rows = rt.presets
    assert [r["key"] for r in rows] == list(sp.STEPS) and [r["key"] for r in rows if r["active"]] == ["7"]
    assert rows[0]["size"] == "352x288" and rows[0]["fps"] == 15 and rows[3]["size"] == "720x576"
    assert not rt.choose("x") and not rt.choose("11"), "only the ladder and the two «Авто»"
    assert rt.choose("1") and pip.sent[-1] == "auto"
    assert rt.choose("2") and pip.sent[-1] == "auto2" and rt.auto and rt.shortLabel == "Авто 2"
    assert [(r["key"], r["chosen"]) for r in rt.autoRows] == [("1", False), ("2", True)]


def test_an_mjpg_camera_too_big_for_the_cameras_processor_is_shown_at_half_its_size():
    pip = Pip()
    pip._state.update(usb={"width": 1280, "height": 720, "fps": 30}, mjpg={"half": True, "fps": 25})
    rows = sp.SecondPresets(pip, Main()).presets
    assert {r["size"] for r in rows} == {"640x360"}, "as the camera sends it: never halved again"
    pip._state.update(usb={"width": 640, "height": 512, "fps": 50}, mjpg={"half": False, "fps": 25})
    rows = sp.SecondPresets(pip, Main()).presets
    assert (rows[0]["size"], rows[-1]["size"], rows[-1]["fps"]) == ("320x256", "640x512", 25)


def test_the_row_menu_says_the_cameras_own_figures():
    """The station computes no share: what the camera reports is what the menu shows (bench 2.1.51: it said a quarter
    while camera 2 had the whole channel)."""
    pip, main = Pip(), Main()
    rt = sp.SecondPresets(pip, main)
    assert rt.autoShare["text"].startswith("до 0,4 Мбіт/с") and "поступається першою" in rt.autoShare["text"]
    pip._state.update(slow="", cap=500, full=3037, stream={"on": True, "kbps": 500})
    assert rt.autoShare == {"kbps": 500, "paused": False, "text": "зараз 0,5 Мбіт/с · поступається першою"}
    assert rt.autoRows[0]["details"].endswith(rt.autoShare["text"])
    pip._state["stream"]["kbps"] = 64
    assert "5 к/с" in rt.autoShare["text"] and "пауза" not in rt.autoShare["text"]
    del pip._state["slow"]
    pip._state["stream"]["paused"] = True
    assert rt.autoShare["paused"] and "пауза" in rt.autoShare["text"], "a firmware up to 2.1.50"


def test_the_camera_on_the_full_screen_comes_first():
    """Owner 2026-12-24: the one in the small window gives way; a step by hand of the main camera stays whole."""
    pip, main, told = Pip(), Main(), []
    rt = sp.SecondPresets(pip, main)
    rt.on_big = told.append
    pip._state["stream"] = {"on": True, "kbps": 1400}
    rt.setBig(True)
    rt.setBig(True)
    assert told == [True] and "першою поступається Кам 1" in rt.autoShare["text"]
    main.auto = False
    assert rt.autoShare["text"].endswith("поступається першою")
    main.auto = True
    rt.setBig(False)
    assert told == [True, False] and rt.autoShare["text"].endswith("· поступається першою")


def test_an_older_firmware_gets_its_nearest_preset():
    assert [cp.older_preset(p) for p in cp.LADDER] == ["min", "min", "min", "bal", "max", "max", "max", "max"]
    assert cp.older_preset("auto") == "auto" and cp.older_preset("auto2") == "auto"
    assert [cp.nearest_step(p, cp.OLD_LADDER) for p in cp.LADDER] == [
        "k100",
        "k300",
        "k300",
        "k600",
        "k1200",
        "k2560",
        "k4096",
        "k6144",
    ], "fw#65's seven steps: the nearest by ratio"
    pip = Pip(ladder=False)
    rt = sp.SecondPresets(pip, Main())
    assert rt.presets[0]["nearest"] != "" and not rt.ladder


def test_camera_two_takes_the_stations_one_set(tmp_path):
    """Owner 2026-12-17: one set of presets for every camera — «Авто 1» / «Авто 2»'s limits and the steps' bitrates
    edited in «Відеопотоки» reach camera 2 at once when it is on that «Авто» or step."""
    store = vp.VideoPresetStore(tmp_path / "p.json")

    class Agent(QObject):
        changed = Signal()

    main = vp.VideoPresetsRuntime(store, Main(), None, Agent())
    pip = Pip(preset="auto2")
    pip.auto_limits = None
    pip.autoLimits = True
    rt = sp.SecondPresets(pip, main)
    main.changed.emit()  # the first look: what camera 2 has, nothing sent
    assert pip.sent == [] and pip.auto_limits(2) == {"minKbps": 100, "maxKbps": 1229}
    assert rt.autoRows[1]["details"].startswith("0,1…1,2 Мбіт/с · ")
    assert main.setAutoKbps(2, "maxKbps", 600) and pip.sent == ["auto2"], "camera 2 on «Авто 2»: sent again at once"
    assert pip.auto_limits(2)["maxKbps"] == 600 and rt.autoShare["kbps"] == 600
    assert main.setAutoKbps(1, "maxKbps", 3482) and pip.sent == ["auto2"], "the other «Авто»: nothing sent"
    assert rt.choose("8") and pip.sent[-1] == "k1946"
    main.changed.emit()
    assert main.setStepKbps("8", 2560) and pip.sent[-1] == "k2560", "the step's new bitrate goes to camera 2"
    assert rt.shortLabel == "2,5 Мбіт/с" and rt.presets[5]["bitrateKbps"] == 2560
    pip.autoLimits = False
    assert rt.autoRows[0]["details"] == sp.OLD_FIRMWARE_LIMITS, "an older firmware keeps its own tuning"
    assert "2.1.34" in rt.oldFirmwareNote, "«Відеопотоки» says it, with what to do"
