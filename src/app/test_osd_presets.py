import json

from PySide6.QtCore import QCoreApplication, QSettings

from backend import Station
from osd_presets import OsdPresetsRuntime

APP = QCoreApplication.instance() or QCoreApplication([])


class Settings(dict):
    def __bool__(self):
        return True

    def value(self, key, default=None):
        return self.get(key, default)

    def setValue(self, key, value):
        self[key] = value

    def remove(self, key):
        self.pop(key, None)

    def sync(self):
        pass

    def status(self):
        return QSettings.NoError


def make(tmp_path, settings=None):
    station = Station(settings if settings is not None else Settings())
    return station, OsdPresetsRuntime(station, tmp_path / "osd-presets.json")


def test_first_start_keeps_the_current_osd_as_the_first_preset(tmp_path):
    station, rt = make(tmp_path)
    assert [p["name"] for p in rt.presets] == ["Основний"] and rt.presets[0]["active"]
    assert rt.activeName == "Основний"


def test_presets_are_chosen_and_the_last_choice_stays_after_restart(tmp_path):
    settings = Settings()
    station, rt = make(tmp_path, settings)
    station.setOSDFontColor("yellow")
    assert rt.create("Нічний")
    station.setOSDFontColor("green")
    station.setOSDStyle(0.3, 1.6)
    assert rt.select(rt.presets[0]["id"])
    assert station.osdFontColor == "yellow" and station.osdScale != 1.6, "the first preset kept its own look"
    assert rt.select(rt.presets[1]["id"])
    assert station.osdFontColor == "green" and station.osdScale == 1.6, "changes went into the active preset"
    _, again = make(tmp_path, settings)
    assert again.activeName == "Нічний"


def test_rename_duplicate_and_remove_keep_one_active(tmp_path):
    station, rt = make(tmp_path)
    first = rt.presets[0]["id"]
    assert rt.rename(first, "  Денний  ") and rt.presets[0]["name"] == "Денний"
    assert rt.duplicate(first) and len(rt.presets) == 2
    assert not rt.remove("nope")
    assert rt.remove(first) and len(rt.presets) == 1 and rt.presets[0]["active"]
    assert not rt.remove(rt.presets[0]["id"]), "the last preset stays"


def test_a_damaged_file_is_ignored(tmp_path):
    (tmp_path / "osd-presets.json").write_text(
        json.dumps({"active": "x", "presets": [{"id": "x", "name": "Bad", "osd": {"scale": 99}}]}), encoding="utf-8"
    )
    station, rt = make(tmp_path)
    assert [p["name"] for p in rt.presets] == ["Основний"]


def test_a_file_of_a_wrong_shape_never_stops_the_start(tmp_path):
    from osd_presets import valid_file

    for content in (
        {"presets": None},
        {"presets": {"a": 1}},
        {"presets": ["x", 5]},
        {"presets": [], "byDevice": [], "active": 3},
    ):
        (tmp_path / "osd-presets.json").write_text(json.dumps(content), encoding="utf-8")
        station, rt = make(tmp_path)
        assert [p["name"] for p in rt.presets] == ["Основний"]
        assert not valid_file(content)
    assert valid_file({"presets": [], "byDevice": {}, "active": ""})


def test_station_osd_look_is_validated():
    station = Station(Settings())
    assert station.osdSourceMode == "auto" and station.osdFontColor == "auto" and station.osdOutline
    assert not station.setOSDSourceMode("satellite") and station.setOSDSourceMode("both")
    assert not station.setOSDFontColor("pink") and station.setOSDFontColor("white")
    assert station.setOSDStyle(0.5, 2.0) and not station.setOSDStyle(0.5, 2.1)
    station.setOSDOutline(False)
    assert station.exportSettings()["osd"]["outline"] is False


def test_the_chosen_preset_stays_with_its_device(tmp_path):
    from PySide6.QtCore import QObject, Signal

    class Devices(QObject):
        changed = Signal()
        activeId = "cam1"

    devices = Devices()
    station = Station(Settings())
    rt = OsdPresetsRuntime(station, tmp_path / "osd-presets.json", devices)
    first = rt.presets[0]["id"]
    assert rt.create("Нічний")  # chosen on cam1
    night = rt.activeId
    devices.activeId = "cam2"
    devices.changed.emit()
    assert rt.activeId == night, "a device with no choice keeps what is on"
    assert rt.select(first)  # chosen on cam2
    devices.activeId = "cam1"
    devices.changed.emit()
    assert rt.activeName == "Нічний", "cam1 gets its own preset back"
    devices.activeId = "cam2"
    devices.changed.emit()
    assert rt.activeId == first
    again = OsdPresetsRuntime(station, tmp_path / "osd-presets.json", Devices())
    assert again.activeName == "Нічний", "remembered for cam1 after a restart"


def test_the_reticle_and_horizon_look_is_kept_in_the_preset_and_they_never_move(tmp_path):
    settings = Settings()
    station, rt = make(tmp_path, settings)
    assert station.osdMarks["reticle"]["shape"] == "cross" and station.osdMarks["horizon"]["type"] == "wings"
    assert station.setOSDMark("reticle", "shape", "fpm") and station.setOSDMark("horizon", "type", "ladder")
    assert station.setOSDMark("reticle", "opacity", 0.5) and station.setOSDMark("horizon", "color", "green")
    assert not station.setOSDMark("reticle", "shape", "star") and not station.setOSDMark("horizon", "opacity", 3)
    assert not station.setOSDMark("reticle", "type", "wings"), "a reticle has a shape, not a horizon type"
    assert rt.create("Мій")
    station.setOSDMark("reticle", "shape", "dot")
    assert rt.select(rt.presets[0]["id"]) and station.osdMarks["reticle"]["shape"] == "fpm"
    assert rt.select(rt.presets[1]["id"]) and station.osdMarks["reticle"]["shape"] == "dot"
    assert Station(settings).osdMarks["horizon"] == {
        "type": "ladder",
        "color": "green",
        "size": "medium",
        "thickness": "normal",
        "opacity": 0.8,
        "tilt": 0,
    }, "kept after a restart"
    assert not station.setOSDElementPosition("reticle", 10, 10), "always in the centre"


def test_each_preset_keeps_its_own_warnings(tmp_path):
    station, rt = make(tmp_path)
    assert station.setAlertThreshold("cellCount", 4)
    first = rt.activeId
    assert rt.create("Крило")
    assert station.setAlertThreshold("cellCount", 6)
    assert rt.select(first) and station.alertThresholds["cellCount"] == 4, "the warnings come back with the preset"
    second = [p["id"] for p in rt.presets if p["id"] != first][0]
    assert rt.select(second) and station.alertThresholds["cellCount"] == 6


def test_an_old_preset_takes_the_warnings_the_station_holds(tmp_path):
    station, _rt = make(tmp_path)
    assert station.setAlertThreshold("cellCount", 3)
    data = json.loads((tmp_path / "osd-presets.json").read_text(encoding="utf-8"))
    for preset in data["presets"]:
        preset.pop("alerts", None)
    (tmp_path / "osd-presets.json").write_text(json.dumps(data), encoding="utf-8")
    rt = OsdPresetsRuntime(station, tmp_path / "osd-presets.json")
    assert rt._find(rt.activeId)["alerts"]["cellCount"] == 3, "nothing changes for the pilot"


def test_video_sharpening_is_on_by_default_and_the_choice_stays():
    # «Чіткість відео» (owner, 2026-12-06): on by default, a switch in the OSD settings.
    settings = Settings()
    station = Station(settings)
    assert station.videoSharpen
    station.setVideoSharpen(False)
    assert not station.videoSharpen and settings[Station.VIDEO_SHARPEN_KEY] is False
    assert not Station(settings).videoSharpen, "kept after a restart"
    settings[Station.VIDEO_SHARPEN_KEY] = "false"  # how QSettings gives it back from the registry
    assert not Station(settings).videoSharpen
