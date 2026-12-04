"""Settings files are written whole or not at all: a power cut never leaves half a JSON file
(a damaged file used to block backups, restore and updates)."""

import inspect
import json

import pytest
from PySide6.QtCore import QCoreApplication

import camera_audio
import controller_actions
import extra_windows
import fc_link
import map_marks

APP = QCoreApplication.instance() or QCoreApplication([])
MODULES = (fc_link, camera_audio, controller_actions, map_marks, extra_windows)


def cut_power(module, monkeypatch):
    """The new file is written, but the power goes before it takes the old one's place."""

    def fail(*_):
        raise OSError("power lost")

    monkeypatch.setattr(module.os, "replace", fail)


@pytest.mark.parametrize("module", MODULES, ids=lambda m: m.__name__)
def test_the_old_file_stays_whole_when_a_write_is_cut(module, tmp_path, monkeypatch):
    path = tmp_path / "settings.json"
    path.write_text('{"old": true}', encoding="utf-8")
    cut_power(module, monkeypatch)
    with pytest.raises(OSError):
        module._write_atomic(path, '{"new": ' + "1" * 1000)
    assert json.loads(path.read_text(encoding="utf-8")) == {"old": True}


@pytest.mark.parametrize("module", MODULES, ids=lambda m: m.__name__)
def test_every_settings_write_goes_through_the_whole_file_writer(module):
    source = inspect.getsource(module).replace(inspect.getsource(module._write_atomic), "")
    assert ".write_text(" not in source, "a settings file written in place"


def test_map_marks_survive_a_cut_write(tmp_path, monkeypatch):
    path = tmp_path / "map-marks.json"
    marks = map_marks.MapMarksRuntime(path)
    assert marks.addAt(50.45, 30.52)
    before = path.read_text(encoding="utf-8")
    cut_power(map_marks, monkeypatch)
    marks.addAt(50.46, 30.53)
    assert path.read_text(encoding="utf-8") == before
    assert len(map_marks.MapMarksRuntime(path).marks) == 1
