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


def test_station_osd_look_is_validated():
    station = Station(Settings())
    assert station.osdSourceMode == "fc" and station.osdFontColor == "white" and station.osdOutline
    assert not station.setOSDSourceMode("satellite") and station.setOSDSourceMode("both")
    assert not station.setOSDFontColor("pink") and station.setOSDFontColor("auto")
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
