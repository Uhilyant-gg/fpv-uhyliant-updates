"""One station per Windows user (owner's PC, 2026-12-07: two ran at once)."""

import subprocess
import sys
import uuid
from pathlib import Path

import pytest
from PySide6.QtCore import QCoreApplication

import single_instance
from single_instance import SingleInstance


@pytest.fixture(scope="module", autouse=True)
def app():
    return QCoreApplication.instance() or QCoreApplication([])


def test_a_second_station_does_not_start_and_asks_the_first_to_show(tmp_path):
    name = "fpv-uhyliant-test-" + uuid.uuid4().hex[:8]
    first, second = SingleInstance(tmp_path, name), SingleInstance(tmp_path, name)
    shown = []
    first.show.connect(lambda: shown.append(True))
    assert first.acquire()
    assert not second.acquire()
    for _ in range(50):
        QCoreApplication.processEvents()
        if shown:
            break
    assert shown, "the running station was asked to come to the front"
    first.release()
    assert second.acquire(), "after a restart (release) a new station starts"
    second.release()


# --- a lock left by a power cut ---------------------------------------------------------------------------------------
windows = pytest.mark.skipif(sys.platform != "win32", reason="only Windows refuses to delete a file that is open")


def station(folder):
    return SingleInstance(folder, "fpv-uhyliant-test-" + uuid.uuid4().hex[:8])


@windows
@pytest.mark.parametrize("left", [b"", b"\0" * 67, b"12", b"1234\nFPV-Uhy"], ids=["empty", "zeros", "cut", "half"])
def test_a_lock_damaged_by_a_power_cut_does_not_stop_the_start(tmp_path, left):
    (tmp_path / "station.lock").write_bytes(left)
    first, second = station(tmp_path), station(tmp_path)
    assert first.acquire(), "the station never started again"
    assert not second.acquire(), "and it holds the lock as any other"
    first.release()


@windows
def test_a_pid_that_now_belongs_to_another_process_of_the_same_name(tmp_path):
    first, lock = station(tmp_path), tmp_path / "station.lock"
    assert first.acquire()
    left = lock.read_bytes()  # this process lives, as the one that got the pid of a station that is gone
    first.release()
    lock.write_bytes(left)
    assert first.acquire()
    first.release()


@windows
def test_a_lock_that_another_start_is_just_writing_is_never_taken(tmp_path):
    lock = tmp_path / "station.lock"
    with lock.open("wb") as other:  # made, and not a byte in it yet
        assert not station(tmp_path).acquire()
        other.write(b"1")
        other.flush()
        assert not station(tmp_path).acquire()
    assert lock.read_bytes() == b"1"


def test_where_an_open_file_can_be_deleted_nothing_is_taken(tmp_path, monkeypatch):
    monkeypatch.setattr(single_instance.sys, "platform", "linux")
    (tmp_path / "station.lock").write_bytes(b"")
    assert not station(tmp_path).acquire()
    assert (tmp_path / "station.lock").exists()


START = """
import sys
from pathlib import Path
from PySide6.QtCore import QCoreApplication
from single_instance import SingleInstance
app = QCoreApplication([])
guard = SingleInstance(Path(sys.argv[1]), sys.argv[2])
print("ready", flush=True)
sys.stdin.readline()
print(guard.acquire(), flush=True)
sys.stdin.readline()
"""


@windows
def test_of_several_starts_at_once_on_a_damaged_lock_one_runs(tmp_path):
    name = "fpv-uhyliant-test-" + uuid.uuid4().hex[:8]
    here = Path(single_instance.__file__).parent
    starts = [
        subprocess.Popen(
            [sys.executable, "-c", START, str(tmp_path), name],
            cwd=here,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
        )
        for _ in range(4)
    ]

    def all_say():
        return [p.stdout.readline().strip() for p in starts]

    def go_on():
        for p in starts:
            p.stdin.write("\n")
            p.stdin.flush()

    try:
        assert all_say() == ["ready"] * 4
        (tmp_path / "station.lock").write_bytes(b"\0" * 67)
        go_on()
        assert sorted(all_say()) == ["False"] * 3 + ["True"]
        go_on()
    finally:
        for p in starts:
            p.kill()
            p.communicate()
