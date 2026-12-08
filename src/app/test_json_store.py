"""json_store: the one place that reads the station's small files with a fallback and writes them whole."""

import json

import pytest

import json_store


def test_a_written_file_reads_back_and_leaves_no_waiting_file(tmp_path):
    path = tmp_path / "deep" / "folder" / "settings.json"
    json_store.write_json_atomic(path, {"a": "б", "n": 1}, ensure_ascii=False, indent=1)
    assert json_store.read_json(path) == {"a": "б", "n": 1}
    assert path.read_text(encoding="utf-8") == json.dumps({"a": "б", "n": 1}, ensure_ascii=False, indent=1)
    assert not json_store.temp_path(path).exists()
    assert json_store.temp_path(path).name == "settings.json.tmp"


def test_a_cut_write_keeps_the_old_file_whole(tmp_path, monkeypatch):
    path = tmp_path / "settings.json"
    json_store.write_json_atomic(path, {"old": True})

    def fail(*_):
        raise OSError("power lost")

    monkeypatch.setattr(json_store.os, "replace", fail)
    with pytest.raises(OSError):
        json_store.write_json_atomic(path, {"new": True})
    assert json_store.read_json(path) == {"old": True}


@pytest.mark.parametrize("content", [None, "", "{half", b"\xff\xfe\x00"])
def test_a_missing_or_broken_file_gives_the_default(tmp_path, content):
    path = tmp_path / "settings.json"
    if isinstance(content, bytes):
        path.write_bytes(content)
    elif content is not None:
        path.write_text(content, encoding="utf-8")
    assert json_store.read_json(path) is None
    assert json_store.read_json(path, []) == []
    assert json_store.read_json_dict(path) == {}


def test_no_path_gives_the_default():
    assert json_store.read_json(None, {"x": 1}) == {"x": 1}
    assert json_store.read_json_dict(None) == {}


def test_only_an_object_counts_as_a_dict(tmp_path):
    path = tmp_path / "list.json"
    json_store.write_json_atomic(path, [1, 2])
    assert json_store.read_json(path) == [1, 2]
    assert json_store.read_json_dict(path) == {}


def test_bytes_and_text_with_own_waiting_file(tmp_path):
    path = tmp_path / "tile.png"
    tmp = tmp_path / "tile.123.tmp"
    json_store.write_bytes_atomic(path, b"\x89PNG", tmp=tmp)
    assert path.read_bytes() == b"\x89PNG" and not tmp.exists()
    text = tmp_path / "peers.txt"
    json_store.write_text_atomic(text, "peer a\n", encoding="ascii")
    assert text.read_text(encoding="ascii") == "peer a\n"
