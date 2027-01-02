"""The station's important settings files survive a power cut (audit 2.1.48, S12): every save has a second copy, flushed
to the disk; a damaged file is set aside and its copy takes its place, said once; nothing the station deleted returns."""

import json
import os

import pytest

import job_faults
import json_store

SETTINGS_COPIES = True  # conftest


@pytest.fixture(autouse=True)
def clean(tmp_path, monkeypatch):
    monkeypatch.setattr(job_faults, "LOG", tmp_path / "log" / "job-faults.log")
    json_store.forget_session()
    yield
    json_store.settle()
    json_store.forget_session()


def new_start():
    """The station is started again: what this process remembered of the files is gone."""
    assert json_store.settle()
    json_store.forget_session()


DAMAGE = [b"", b"\0" * 40, b'{"accounts": [{"id": "a', b"\xff\xfe\x00"]


@pytest.mark.parametrize("name", ["accounts.json", "group-server.json", "wireguard-peers.json", "connections.json"])
@pytest.mark.parametrize("damage", DAMAGE)
def test_a_damaged_file_gives_its_last_saved_content_and_is_kept_aside(tmp_path, name, damage):
    path = tmp_path / name
    json_store.write_json_atomic(path, {"n": 1})
    json_store.write_json_atomic(path, {"n": 2, "назва": "Сокіл"}, ensure_ascii=False)
    new_start()
    path.write_bytes(damage)
    assert json_store.read_json(path, {}) == {"n": 2, "назва": "Сокіл"}, "the last save, not the one before"
    assert json.loads(path.read_text(encoding="utf-8"))["n"] == 2, "put back on the disk too"
    aside = list(tmp_path.glob(name + ".damaged-*"))
    assert len(aside) == 1 and aside[0].read_bytes() == damage
    assert "пошкоджено" in json_store.notice() and "копію" in json_store.notice()
    assert any(name in r["error"] for r in job_faults.recent)


def test_a_damaged_file_without_a_copy_is_kept_aside_and_said(tmp_path):
    path = tmp_path / "accounts.json"
    path.write_bytes(b"{half")
    assert json_store.read_json(path, {}) == {}
    json_store.write_json_atomic(path, {"n": 1})
    assert [p.read_bytes() for p in tmp_path.glob("accounts.json.damaged-*")] == [b"{half"], "never silently lost"
    assert "пошкоджено" in json_store.notice()


def test_what_was_deleted_on_purpose_never_comes_back_from_the_copy(tmp_path):
    path = tmp_path / "accounts.json"
    json_store.write_json_atomic(path, {"accounts": [{"id": "a", "key": "old"}, {"id": "b"}]})
    assert json_store.settle()
    json_store.write_json_atomic(path, {"accounts": [{"id": "b"}]})
    new_start()
    path.write_bytes(b"")
    assert json_store.read_json(path) == {"accounts": [{"id": "b"}]}
    assert not [p for p in tmp_path.iterdir() if b"old" in p.read_bytes()], "the deleted key is in no file"


def test_a_deleted_file_stays_deleted_and_its_copy_goes_too(tmp_path):
    path = tmp_path / "group-server.json"
    json_store.write_json_atomic(path, {"secret": 1})
    new_start()
    path.unlink()
    assert json_store.read_json(path, {}) == {}
    assert list(tmp_path.glob("group-server*")) == [] and json_store.notice() == ""


def test_a_station_that_ended_before_the_copy_was_made_makes_it_at_the_next_start(tmp_path):
    path = tmp_path / "accounts.json"
    json_store.write_json_atomic(path, {"n": 1, "gone": True})
    new_start()
    path.write_text('{"n": 2}', encoding="utf-8")  # the last save of a process killed right after it
    assert json_store.read_json(path) == {"n": 2}
    new_start()
    assert json.loads(json_store.copy_path(path).read_text(encoding="utf-8")) == {"n": 2}


def test_the_copy_is_flushed_to_the_disk_and_never_on_the_calling_thread(tmp_path, monkeypatch):
    import threading

    flushed, real = [], os.fsync
    monkeypatch.setattr(
        json_store.os, "fsync", lambda fd: (flushed.append(threading.current_thread().name), real(fd))[1]
    )
    json_store.write_json_atomic(tmp_path / "accounts.json", {"n": 1})
    assert json_store.settle()
    assert flushed and "MainThread" not in flushed


def test_a_file_that_is_only_busy_is_not_called_damaged(tmp_path, monkeypatch):
    path = tmp_path / "accounts.json"
    json_store.write_json_atomic(path, {"n": 1})
    assert json_store.settle()

    def busy(*a, **k):
        raise PermissionError(13, "in use")

    monkeypatch.setattr(json_store.Path, "read_bytes", busy)
    monkeypatch.setattr(json_store.Path, "read_text", busy)
    assert json_store.read_json(path, "default") == "default"
    monkeypatch.undo()
    assert json_store.read_json(path) == {"n": 1} and list(tmp_path.glob("*.damaged-*")) == []


def test_small_files_nobody_would_miss_get_no_copy(tmp_path):
    json_store.write_json_atomic(tmp_path / "tile-index.json", {"n": 1})
    assert json_store.settle()
    assert [p.name for p in tmp_path.iterdir()] == ["tile-index.json"]


def test_the_controllers_profiles_come_back_from_the_copy(tmp_path):
    from controller_profile_store import JsonControllerProfileStore

    path = tmp_path / "controller-profiles.json"
    store = JsonControllerProfileStore(path)
    store._write({})
    new_start()
    path.write_bytes(b"\0\0\0")
    assert store.load() == {}, "not «invalid» while a good copy lies beside it"


def test_the_account_is_still_there_after_a_power_cut(tmp_path):
    from account import AccountRuntime

    path = tmp_path / "accounts.json"
    AccountRuntime(path).createLocal("Сокіл", "s@x.com", "")
    new_start()
    path.write_bytes(b"\0" * 300)
    again = AccountRuntime(path)
    assert [a["callsign"] for a in again.accounts] == ["Сокіл"]


def test_a_kept_file_is_not_read_back_for_its_copy(tmp_path, monkeypatch):
    # 2.1.54-rc10: the screen stood 3.2 s after a start while the file just written was read for its copy.
    path = tmp_path / "ui-preferences.json"
    asked, real = [], json_store.Path.read_bytes
    monkeypatch.setattr(json_store.Path, "read_bytes", lambda self: asked.append(self) or real(self))
    json_store.write_json_atomic(path, {"назва": "один\nдва", "n": [1, 2]}, ensure_ascii=False, indent=1)
    assert asked == []
    assert json_store.settle()
    assert json_store.copy_path(path).read_bytes() == path.read_bytes(), "the copy holds the file byte for byte"
    json_store.forget_session()
    assert json_store.read_json(path) == {"назва": "один\nдва", "n": [1, 2]}
