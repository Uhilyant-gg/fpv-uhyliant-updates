"""Camera 2's own presets (owner 2026-12-16): the same ladder, its own frames and picture, its own «Авто», the shared
link with camera 2 giving way first, the overload warning."""

from PySide6.QtCore import QObject, Signal

import camera_pip as cp
import second_presets as sp
import video_presets as vp


def test_the_same_ladder_as_the_main_camera():
    assert list(sp.STEPS.values()) == list(vp.LADDER_KBPS) == [100, 300, 600, 1200, 2560, 4096, 6144]
    assert [vp.mbps(k) for k in sp.STEPS.values()] == ["0,1", "0,3", "0,6", "1,2", "2,5", "4", "6"]
    assert list(sp.STEPS) == ["2", "3", "4", "5", "6", "7", "8"] and sp.AUTO_KEY == "1"
    assert [sp.preset_of(k) for k in sp.STEPS] == list(cp.LADDER), "the names the camera takes (fw#65)"
    assert all(sp.key_of(sp.preset_of(k)) == k for k in sp.STEPS) and sp.key_of("auto") == "1"


def test_each_step_shows_the_frames_and_picture_of_that_camera():
    # a 720×576 grabber at 25: the low steps halve the picture, 0,1 at most 15 frames — as the camera does (uh_usbdev.c)
    grab = {k: sp.stream_params(k, 720, 576, 25) for k in sp.STEPS}
    assert (grab["2"]["w"], grab["2"]["h"], grab["2"]["fps"]) == (352, 288, 15)
    assert (grab["3"]["w"], grab["3"]["fps"]) == (352, 25)
    assert (grab["4"]["w"], grab["4"]["h"], grab["4"]["fps"]) == (720, 576, 25)
    assert grab["8"]["kbps"] == 6144 and grab["8"]["fps"] == 25
    # a 256×192 thermal core at 9 frames: its own size and frames on every step
    core = {k: sp.stream_params(k, 256, 192, 9) for k in sp.STEPS}
    assert {(p["w"], p["h"], p["fps"]) for p in core.values()} == {(256, 192, 9)}
    # «Авто»: the device's frames (smooth first: often a thermal camera)
    assert sp.stream_params("1", 720, 576, 25) == {"w": 720, "h": 576, "fps": 25, "kbps": 400}


def test_both_on_auto_share_the_link_and_camera_two_gives_way_first():
    big = sp.split_auto(6000, 400)
    assert big == {"main": 5600, "second": 400, "paused": False}, "a good link: camera 2 its full «Авто»"
    mid = sp.split_auto(2000, 400)
    assert mid["second"] == 400 and mid["main"] == 1600
    tight = sp.split_auto(1500, 400)
    assert tight["second"] == 300 and tight["main"] == 1200, "camera 2 shrinks before the main falls under 1,2"
    weak = sp.split_auto(1250, 400)
    assert weak == {"main": 1250, "second": 0, "paused": True}, "too little: camera 2 pauses, the main keeps it all"
    fixed = sp.split_auto(3000, 1000, main_auto=False, main_kbps=2560)
    assert fixed["second"] == 440 and fixed["main"] == 2560, "the main on a fixed preset: camera 2 gets what is left"


def test_fixed_presets_over_the_link_are_warned():
    assert sp.overload(4096, 4096, 6144) == "Разом 8 Мбіт/с — канал не витримає (тягне ~6 Мбіт/с)"
    assert sp.overload(4096, 2560, 0) == "Разом 6,5 Мбіт/с — канал не витримає (тягне ~6 Мбіт/с)", "not measured: ~6"
    assert sp.overload(2560, 1200, 6144) == ""
    assert sp.overload(None, 6144, 0) == "" and sp.overload(None, None, 0) == ""
    assert sp.overload(2560, 2560, 3000).startswith("Разом 5 Мбіт/с")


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
    linkCeilingKbps = 0


def test_each_camera_its_own_preset_from_its_own_row():
    pip, main = Pip(), Main()
    rt = sp.SecondPresets(pip, main)
    assert rt.auto and rt.shortLabel == "Авто"
    assert rt.choose("5") and pip.sent == ["k1200"], "camera 2's own choice"
    assert main.auto and main.bitrateKbps == 0, "the main camera's choice untouched"
    assert rt.shortLabel == "Середній" and not rt.auto
    rows = rt.presets
    assert [r["key"] for r in rows] == list(sp.STEPS) and [r["key"] for r in rows if r["active"]] == ["5"]
    assert rows[0]["size"] == "352x288" and rows[0]["fps"] == 15 and rows[3]["size"] == "720x576"
    assert not rt.choose("9") and not rt.choose("x"), "only the ladder and «Авто»"
    assert rt.choose("1") and pip.sent[-1] == "auto"


def test_the_row_menu_says_the_share_and_the_overload():
    pip, main = Pip(), Main()
    rt = sp.SecondPresets(pip, main)
    assert "поступається першою" in rt.autoShare["text"]
    main.linkCeilingKbps = 1250
    assert rt.autoShare["paused"] and "пауза" in rt.autoShare["text"]
    main.auto, main.bitrateKbps, main.linkCeilingKbps = False, 4096, 0
    rt.choose("7")
    assert rt.overloadText == "Разом 8 Мбіт/с — канал не витримає (тягне ~6 Мбіт/с)"
    rt.choose("1")
    assert rt.overloadText == "", "camera 2 on «Авто» fits itself into what is left"


def test_an_older_firmware_gets_its_nearest_preset():
    assert [cp.older_preset(p) for p in cp.LADDER] == ["min", "min", "bal", "max", "max", "max", "max"]
    assert cp.older_preset("auto") == "auto"
    pip = Pip(ladder=False)
    rt = sp.SecondPresets(pip, Main())
    assert rt.presets[0]["nearest"] != "" and not rt.ladder
