"""Points on the map: one removed or all cleared, saved at once, and «Скасувати» brings them back."""

import json

from map_marks import MapMarksRuntime


def _three(tmp_path):
    path = tmp_path / "map-marks.json"
    marks = MapMarksRuntime(path)
    for lat in (50.1, 50.2, 50.3):
        assert marks.addAt(lat, 30.5)
    return path, marks


def test_remove_one_and_undo_puts_it_back_in_place(tmp_path):
    path, marks = _three(tmp_path)
    marks.remove(1)
    assert [m["name"] for m in marks.marks] == ["1", "3"]
    assert marks.undoText == "Точку 2 видалено"
    assert [m["name"] for m in json.loads(path.read_text(encoding="utf-8"))] == ["1", "3"]
    marks.undoRemove()
    assert [m["name"] for m in marks.marks] == ["1", "2", "3"] and marks.undoText == ""
    assert [m["name"] for m in MapMarksRuntime(path).marks] == ["1", "2", "3"], "the undo is saved too"


def test_clear_writes_an_empty_list_and_undo_restores_all(tmp_path):
    path, marks = _three(tmp_path)
    marks.clear()
    assert marks.marks == [] and marks.undoText == "Прибрано точок: 3"
    # An empty list, not a missing file: settings sync and the station copy carry the clearing too.
    assert json.loads(path.read_text(encoding="utf-8")) == []
    marks.undoRemove()
    assert [m["name"] for m in MapMarksRuntime(path).marks] == ["1", "2", "3"]


def test_undo_ends_with_time_or_a_new_point(tmp_path):
    _, marks = _three(tmp_path)
    marks.remove(0)
    marks.dropUndo()
    assert marks.undoText == ""
    marks.undoRemove()
    assert len(marks.marks) == 2
    marks.remove(0)
    marks.addAt(51.0, 30.0)  # takes the name «1» again
    assert marks.undoText == ""
    marks.undoRemove()
    assert sorted(m["name"] for m in marks.marks) == ["1", "3"]


def test_clear_on_an_empty_map_does_nothing(tmp_path):
    marks = MapMarksRuntime(tmp_path / "map-marks.json")
    marks.clear()
    assert marks.undoText == "" and not (tmp_path / "map-marks.json").exists()
