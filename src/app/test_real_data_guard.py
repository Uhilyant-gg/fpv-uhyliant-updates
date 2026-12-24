"""The tests never write into the station's real data (real_data_guard.py)."""

import os
import sqlite3
import subprocess
import sys

import pytest

import app_paths
import job_faults
import real_data_guard as guard


def test_the_station_modules_and_child_processes_use_the_temporary_folder():
    for path in (app_paths.BASE, app_paths.ACCOUNT_DATA, job_faults.LOG):
        assert not guard.inside(path), path
    child = subprocess.run(
        [sys.executable, "-c", "import app_paths; print(app_paths.BASE)"],
        cwd=os.path.dirname(app_paths.__file__),
        capture_output=True,
        text=True,
    )
    assert child.stdout.strip() == str(app_paths.BASE)


@pytest.mark.parametrize(
    "write",
    [
        lambda p: open(p / "x.json", "w"),
        lambda p: (p / "x.json").write_bytes(b"1"),
        lambda p: (p / "folder").mkdir(),
        lambda p: os.replace(__file__, p / "x.json"),
        lambda p: os.remove(p / "x.json"),
        lambda p: sqlite3.connect(str(p / "x.sqlite3")),
    ],
)
def test_a_write_into_the_real_folder_is_refused_and_fails_the_test(tmp_path, monkeypatch, write):
    # A stand-in for the real folder: this test must not write there even when the guard is broken.
    monkeypatch.setattr(guard, "_real", os.path.normcase(str(tmp_path / "real")))
    with pytest.raises(PermissionError):
        write(tmp_path / "real")
    with pytest.raises(AssertionError, match="real data"):
        guard.check()
    assert not (tmp_path / "real").exists()


def test_reading_and_the_temporary_folder_are_free(tmp_path):
    (tmp_path / "a").write_text("1")
    assert (tmp_path / "a").read_text() == "1" and guard.touched == []


def test_another_account_of_a_registry_elsewhere_keeps_its_files_there(tmp_path):
    """The cause of the stray folders: only the active account's file followed the registry's folder."""
    from account import AccountRuntime
    from group_runtime import GroupRuntime

    account = AccountRuntime(tmp_path / "accounts.json")
    group = GroupRuntime(account, tmp_path / "group-server.json", serve=False, run_async=False)
    assert group._path_for("abc123") == tmp_path / "accounts" / "abc123" / "group-server.json"
    assert group._path_for("main") == tmp_path / "group-server.json"
