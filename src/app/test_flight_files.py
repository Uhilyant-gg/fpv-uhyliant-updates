"""The journal of a flight on a disk that fails (audit of the recording 2026-12-31, findings 2-4 and 14)."""

import json
import threading
import time

import pytest

import control_notice
import flight_files as ff
import flight_log as fl
from test_flight_log import KEPT, make, settle, wait_for

SECONDS, EVENTS = ff.NAMES


@pytest.fixture(autouse=True)
def _settled(monkeypatch):
    monkeypatch.setattr(ff.FlightFiles.__init__, "__defaults__", (None, 0.02))
    yield
    settle()


def rows(folder, name=SECONDS):
    return [json.loads(line)["t"] for line in (folder / name).read_text(encoding="utf-8").splitlines()]


def line(n):
    return json.dumps({"t": n}) + "\n"


class Disk:
    """Refuses the writes into the folders named in ``bad``, after half a line, as a full disk does."""

    def __init__(self, monkeypatch):
        self.bad, self.tries, self.hold = set(), 0, None
        real = ff._Place._append

        def append(place, name, lines):
            if self.hold is not None:
                self.hold.wait(20)
            if place.folder in self.bad:
                self.tries += 1
                file = place._files.get(name)
                if file is not None and len(lines) > place._written[name]:
                    file.write(b'{"t":')
                raise OSError(28, "No space left on device")
            real(place, name, lines)

        monkeypatch.setattr(ff._Place, "_append", append)


def test_a_disk_that_fails_for_a_moment_loses_nothing(tmp_path, monkeypatch):
    disk, home = Disk(monkeypatch), tmp_path / "home"
    files = ff.FlightFiles(home, {"camera": "K"})
    files.add(SECONDS, line(1))
    assert wait_for(lambda: rows(home) == [1])
    disk.bad.add(home)
    files.add(SECONDS, line(2))
    files.add(EVENTS, line(2))
    assert wait_for(lambda: files.stuck)
    disk.bad.clear()
    assert wait_for(lambda: not files.error)
    files.add(SECONDS, line(3))
    assert files.finish(lambda folder: {"summary.json": "{}"}) == home
    assert rows(home) == [1, 2, 3] and rows(home, EVENTS) == [2], "each line once, no half of one"
    assert (home / "summary.json").read_text() == "{}"


def test_a_lost_disk_sends_the_whole_flight_to_the_spare_folder(tmp_path, monkeypatch):
    disk, home, spare = Disk(monkeypatch), tmp_path / "home", tmp_path / "spare" / "f"
    files = ff.FlightFiles(home, {"camera": "K"}, spare)
    files.add(SECONDS, line(1))
    assert wait_for(lambda: rows(home) == [1])
    disk.bad.add(home)
    files.add(SECONDS, line(2))
    assert wait_for(lambda: files.moved and not files.error)
    assert rows(spare) == [1, 2] and json.loads((spare / ff.HEADER).read_text()) == {"camera": "K"}
    assert files.finish(lambda folder: {"summary.json": "{}"}) == spare


def test_a_disk_that_came_back_has_the_whole_flight_at_its_end(tmp_path, monkeypatch):
    disk, home, spare = Disk(monkeypatch), tmp_path / "home", tmp_path / "spare"
    disk.bad.add(home)
    files = ff.FlightFiles(home, {}, spare)
    files.add(SECONDS, line(1))
    assert wait_for(lambda: files.moved)
    disk.bad.clear()
    files.add(SECONDS, line(2))
    assert files.finish(lambda folder: {}) == home and rows(home) == [1, 2]
    assert not spare.exists() and not files.moved


def test_a_disk_that_stands_still_holds_neither_the_screen_nor_the_end(tmp_path, monkeypatch):
    disk = Disk(monkeypatch)
    files = ff.FlightFiles(tmp_path / "home", {})
    disk.hold = threading.Event()
    try:
        began = time.monotonic()
        for n in range(100):
            files.add(SECONDS, line(n))
        assert time.monotonic() - began < 1
        assert files.finish(lambda folder: {}, timeout=0.2) is None
        assert time.monotonic() - began < 3
    finally:
        disk.hold.set()
        files._done.wait(10)


def test_without_a_thread_the_lines_are_still_written(tmp_path, monkeypatch):
    def refused(self):
        raise RuntimeError("can't start new thread")

    monkeypatch.setattr(threading.Thread, "start", refused)
    files = ff.FlightFiles(tmp_path / "home", {})
    files.add(SECONDS, line(1))
    assert rows(tmp_path / "home") == [1]
    assert files.finish(lambda folder: {"summary.json": "{}"}) == tmp_path / "home"


def flight(tmp_path, monkeypatch, spare):
    disk = Disk(monkeypatch)
    rt, clock, _ = make(tmp_path, [{"fps": 30, "lost": False, "armed": True}])
    rt.spare_root = tmp_path / "spare" if spare else None
    rt.setActive(True)
    disk.bad.add(rt._log.folder)
    return disk, rt, clock


def test_the_flight_goes_on_in_the_spare_folder_and_both_the_screen_and_the_summary_say_so(tmp_path, monkeypatch):
    _, rt, clock = flight(tmp_path, monkeypatch, spare=True)
    clock.t += 1
    rt.tick()
    assert wait_for(lambda: rt._log.files.moved and not rt._log.files.error)
    clock.t += 1
    rt.tick()
    assert rt.notice == fl.JOURNAL_SPARE
    clock.t += fl.NOTICE_S
    rt.tick()
    assert rt.notice == "" and rt.error == fl.JOURNAL_SPARE, "said for a moment: the flight is being kept"
    rt.setActive(False)
    folder = next((tmp_path / "spare").iterdir())
    assert rt.lastSummary["folder"] == str(folder) and (folder / "summary.json").exists()
    assert len(rows(folder)) == 4
    assert fl.journal_moved_text(folder) in [c["text"] for c in rt.lastVerdict["causes"]]


def test_a_moment_without_the_disk_leaves_no_warning_behind(tmp_path, monkeypatch):
    disk, rt, clock = flight(tmp_path, monkeypatch, spare=False)
    rt.tick()
    assert wait_for(lambda: rt._log.files.stuck)
    rt.tick()
    assert rt.notice == fl.JOURNAL_WAITS
    disk.bad.clear()
    assert wait_for(lambda: not rt._log.files.error)
    rt.tick()
    assert rt.notice == "" and rt.error == ""


class Agent:
    health = ("ok", "")

    def control_health(self):
        return self.health


def test_lost_controls_reach_the_screen_with_the_journals_disk_gone(tmp_path, monkeypatch):
    disk, rt, _ = flight(tmp_path, monkeypatch, spare=False)
    agent = Agent()
    notice = control_notice.ControlNotice(agent, lambda: "COM1", black_box=rt.noteControl, timer=False)
    KEPT.append(notice)
    told = []
    notice.changed.connect(lambda: told.append(notice.message["text"]))
    notice.tick()
    agent.health = ("lost", "зв’язок зник")
    notice.tick()
    assert told[-1] == "Керування з пульта втрачено: зв’язок зник"


def test_the_screen_is_told_before_any_record(tmp_path):
    agent = Agent()

    def broken(*_):
        raise OSError(28, "No space left on device")

    notice = control_notice.ControlNotice(agent, lambda: "COM1", black_box=broken, timer=False)
    KEPT.append(notice)
    told = []
    notice.changed.connect(lambda: told.append(notice.message["text"]))
    with pytest.raises(OSError):
        notice.tick()
    assert told == ["Керування з пульта ввімкнено · COM1"]
