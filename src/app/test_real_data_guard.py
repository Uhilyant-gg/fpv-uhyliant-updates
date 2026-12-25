"""The tests never write into the station's real data (real_data_guard.py)."""

import os
import shutil
import sqlite3
import subprocess
import sys

import pytest

import app_paths
import job_faults
import real_data_guard as guard

HERE = os.path.dirname(app_paths.__file__)


def test_the_station_modules_and_child_processes_use_the_temporary_folder():
    for path in (app_paths.BASE, app_paths.ACCOUNT_DATA, job_faults.LOG):
        assert not guard.inside(path), path
    child = subprocess.run(
        [sys.executable, "-c", "import app_paths; print(app_paths.BASE)"],
        cwd=HERE,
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


@pytest.mark.parametrize(
    "read",
    [
        lambda p: open(p / "accounts.json"),
        lambda p: (p / "accounts.json").read_bytes(),
        lambda p: os.close(os.open(p / "accounts.json", os.O_RDONLY)),
        os.listdir,
        lambda p: list(os.scandir(p)),
        lambda p: list(p.iterdir()),
        lambda p: shutil.copyfile(p / "accounts.json", p.parent / "copy.json"),
    ],
)
def test_a_read_of_the_real_folder_is_refused_too(tmp_path, monkeypatch, read):
    """2026-12-24: every test importing app_paths read the owner's accounts.json, and its copy was then made there."""
    real = tmp_path / "real"
    real.mkdir()
    (real / "accounts.json").write_text("{}")
    monkeypatch.setattr(guard, "_real", os.path.normcase(str(real)))
    with pytest.raises(PermissionError):
        read(real)
    with pytest.raises(AssertionError, match="real data"):
        guard.check()


def test_everything_outside_the_real_folder_is_free(tmp_path):
    (tmp_path / "a").write_text("1")
    assert (tmp_path / "a").read_text() == "1" and os.listdir(tmp_path) == ["a"] and guard.touched == []


def test_a_pytest_started_by_a_test_is_watched_too(tmp_path):
    """Its LOCALAPPDATA is already the temporary folder, or the test's own: the real folder is still the first one."""
    real = tmp_path / "real" / guard.NAME
    real.mkdir(parents=True)
    (real / "accounts.json").write_text("{}")
    code = f"""
import os, real_data_guard as guard
guard.start()
assert os.environ['LOCALAPPDATA'] != {str(real.parent)!r}
try:
    open({str(real / "accounts.json")!r})
except PermissionError:
    print('refused')
"""
    for local in (os.environ["LOCALAPPDATA"], str(tmp_path / "own")):
        env = dict(os.environ, UH_REAL_DATA=str(real), LOCALAPPDATA=local)
        child = subprocess.run([sys.executable, "-c", code], cwd=HERE, env=env, capture_output=True, text=True)
        assert child.stdout.strip() == "refused", child.stderr


def test_the_whole_station_started_by_a_test_keeps_the_settings_of_its_windows_elsewhere():
    """Qt takes the folder from Windows, not from LOCALAPPDATA: window.ini and flight-map.ini were the owner's own."""
    code = "import main; app = main.make_application(); import map_tiles; print(map_tiles.default_look_path())"
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen")
    child = subprocess.run([sys.executable, "-c", code], cwd=HERE, env=env, capture_output=True, text=True, timeout=60)
    path = child.stdout.strip()
    assert path.endswith("flight-map.ini") and "qttest" in path, child.stdout + child.stderr


def test_the_folders_and_settings_of_the_pilot_are_elsewhere_in_a_test(tmp_path):
    """2026-12-25: three empty flights in the owner's «Документи → Чорна скринька», written by tests that start the whole
    station: Qt says where Documents and Videos are, and the pilot's settings are in Windows' registry."""
    code = """if True:
        import app_paths, data_transfer, dvr, dvr_runtime, flight_log
        print(flight_log.system_default_folder())
        print(dvr_runtime.system_default_folder())
        print(dvr.default_recordings_folder())
        print(data_transfer.documents_folder())
        settings = app_paths.settings()
        settings.setValue("x", 1)
        settings.sync()
        print(settings.fileName())
    """
    env = dict(os.environ, UH_TEST_DATA=str(tmp_path), PYTHONUTF8="1")
    child = subprocess.run([sys.executable, "-c", code], cwd=HERE, env=env, capture_output=True, encoding="utf-8")
    paths = child.stdout.split("\n")[:5]
    assert len(paths) == 5 and child.returncode == 0, child.stderr
    for path in paths:
        assert os.path.normcase(os.path.abspath(path)).startswith(os.path.normcase(str(tmp_path))), path


def test_the_pilots_own_folders_are_guarded_too(tmp_path, monkeypatch):
    names = [os.path.basename(path) for path in guard._pilots]
    assert len(names) == 2 and all(name == os.path.normcase(guard.PILOT_NAME) for name in names)
    assert all(os.path.isabs(path) and "%" not in path for path in guard._pilots)
    pilots = tmp_path / "Documents" / guard.PILOT_NAME
    monkeypatch.setattr(guard, "_pilots", (os.path.normcase(str(pilots)),))
    for touch in (lambda: (pilots / "a").mkdir(parents=True), lambda: open(pilots / "a"), lambda: os.listdir(pilots)):
        with pytest.raises(PermissionError):
            touch()
        with pytest.raises(AssertionError, match="real data"):
            guard.check()
    assert not (tmp_path / "Documents").exists()


def test_another_account_of_a_registry_elsewhere_keeps_its_files_there(tmp_path):
    """The cause of the stray folders: only the active account's file followed the registry's folder."""
    from account import AccountRuntime
    from group_runtime import GroupRuntime

    account = AccountRuntime(tmp_path / "accounts.json")
    group = GroupRuntime(account, tmp_path / "group-server.json", serve=False, run_async=False)
    assert group._path_for("abc123") == tmp_path / "accounts" / "abc123" / "group-server.json"
    assert group._path_for("main") == tmp_path / "group-server.json"
