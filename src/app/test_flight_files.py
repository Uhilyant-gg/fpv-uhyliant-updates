"""The journal of a flight on a disk that fails (audit of the recording 2026-12-31, findings 2-4 and 14)."""

import json
import ntpath
import threading
import time

import pytest
from PySide6.QtCore import QCoreApplication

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


def has(folder, count):
    return (folder / SECONDS).exists() and len(rows(folder)) >= count


def line(n):
    return json.dumps({"t": n}) + "\n"


class Disk:
    """Refuses the writes into the folders named in ``bad``, after half a line, as a full disk does; one in ``still`` does
    not answer until ``hold`` is set."""

    def __init__(self, monkeypatch):
        self.bad, self.still, self.hold, self.error = set(), set(), threading.Event(), OSError(28, "No space left")
        append, put = ff._Place._append, ff._Place._put

        def answer(place):
            if place.folder in self.still:
                self.hold.wait(20)

        def slow_append(place, name, lines):
            answer(place)
            if place.folder in self.bad:
                file = place._files.get(name)
                if file is not None and len(lines) > place._written[name]:
                    file.write(b'{"t":')
                raise self.error
            append(place, name, lines)

        def slow_put(place, name, text):
            answer(place)
            if place.folder in self.bad:
                raise self.error
            put(place, name, text)

        monkeypatch.setattr(ff._Place, "_append", slow_append)
        monkeypatch.setattr(ff._Place, "_put", slow_put)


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
    assert wait_for(lambda: files.moved and has(spare, 2))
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
    ff.settle(5)  # the copies go in a thread: the screen does not wait for it
    assert not spare.exists() and not files.moved


@pytest.fixture
def quick(monkeypatch):
    monkeypatch.setattr(ff, "STALL_S", 0.15)
    monkeypatch.setattr(ff, "END_STALL_S", 0.1)


def test_a_disk_that_stands_still_holds_neither_the_screen_nor_the_end(tmp_path, monkeypatch, quick):
    disk, home = Disk(monkeypatch), tmp_path / "home"
    files = ff.FlightFiles(home, {})
    disk.still.add(home)
    began = time.monotonic()
    for n in range(100):
        files.add(SECONDS, line(n))
    assert time.monotonic() - began < 1
    assert wait_for(lambda: files.stuck), "no error came, and the pilot is told all the same"
    assert files.finish(lambda folder: {"summary.json": "{}"}, timeout=0.2) is None
    assert time.monotonic() - began < 3
    disk.hold.set()
    assert wait_for(lambda: (home / "summary.json").exists()) and rows(home) == list(range(100)), "it answers later"


def test_a_disk_that_stands_still_in_flight_sends_the_flight_to_the_spare_folder(tmp_path, monkeypatch, quick):
    disk, home, spare = Disk(monkeypatch), tmp_path / "home", tmp_path / "spare"
    files = ff.FlightFiles(home, {}, spare)
    disk.still.add(home)
    files.add(SECONDS, line(1))
    time.sleep(0.3)
    files.add(SECONDS, line(2))
    assert files.moved and wait_for(lambda: (spare / SECONDS).exists() and rows(spare) == [1, 2])
    began = time.monotonic()
    assert files.finish(lambda folder: {"summary.json": "{}"}) == spare, "its own disk still does not answer"
    assert time.monotonic() - began < 2 and (spare / "summary.json").exists() and files.moved
    disk.hold.set()


def test_a_disk_that_stands_still_only_at_the_end_leaves_the_flight_in_the_spare_folder(tmp_path, monkeypatch, quick):
    disk, home, spare = Disk(monkeypatch), tmp_path / "home", tmp_path / "spare"
    files = ff.FlightFiles(home, {}, spare)
    disk.still.add(home)
    files.add(SECONDS, line(1))
    assert files.finish(lambda folder: {"summary.json": "{}"}) == spare
    assert rows(spare) == [1] and (spare / "summary.json").exists()
    disk.hold.set()


def test_a_flight_that_moves_at_the_very_moment_it_ends_is_whole_in_the_spare_folder(tmp_path, monkeypatch):
    disk, home, spare = Disk(monkeypatch), tmp_path / "home", tmp_path / "spare"
    files = ff.FlightFiles(home, {}, spare)

    def after_the_end_began():
        if files._home.failures >= ff.SPARE_AFTER:
            files._home._hurry.wait(10)
            time.sleep(0.1)
            files._look()

    look = type(files)._look
    files._look = lambda: look(files) if threading.current_thread() is files._home._thread else None
    files._home._failed = after_the_end_began
    disk.bad.add(home)
    files.add(SECONDS, line(1))
    assert wait_for(lambda: files._home.failures >= ff.SPARE_AFTER)
    began = time.monotonic()
    assert files.finish(lambda folder: {"summary.json": "{}"}) == spare
    assert time.monotonic() - began < 2 and rows(spare) == [1] and (spare / "summary.json").exists()


def test_a_reader_that_holds_a_file_for_a_moment_does_not_send_the_flight_away(tmp_path, monkeypatch):
    home, spare = tmp_path / "home", tmp_path / "spare"
    files, replace, refused = ff.FlightFiles(home, {}, spare), ff.os.replace, []

    def once(source, target):
        if not refused:
            refused.append(target)
            raise PermissionError(13, "used by another process")
        replace(source, target)

    monkeypatch.setattr(ff.os, "replace", once)
    assert files.finish(lambda folder: {"summary.json": "{}"}) == home and refused
    assert (home / "summary.json").exists() and not spare.exists()


def test_a_disk_that_came_back_without_its_last_lines_gets_the_whole_flight(tmp_path, monkeypatch):
    disk, home, spare = Disk(monkeypatch), tmp_path / "home", tmp_path / "spare"
    files = ff.FlightFiles(home, {}, spare)
    for n in range(5):
        files.add(SECONDS, line(n))
    assert wait_for(lambda: rows(home) == [0, 1, 2, 3, 4])
    disk.bad.add(home)
    files.add(SECONDS, line(5))
    assert wait_for(lambda: files.moved)
    (home / SECONDS).write_bytes((home / SECONDS).read_bytes()[:12])
    disk.bad.clear()
    assert files.finish(lambda folder: {}) == home and rows(home) == [0, 1, 2, 3, 4, 5]


def test_a_file_that_lost_its_end_is_written_again_in_flight_too(tmp_path, monkeypatch):
    monkeypatch.setattr(ff, "SPARE_AFTER", 1000)
    disk, home = Disk(monkeypatch), tmp_path / "home"
    files = ff.FlightFiles(home, {})
    files.add(SECONDS, line(1))
    files.add(SECONDS, line(2))
    assert wait_for(lambda: rows(home) == [1, 2])
    disk.bad.add(home)
    files.add(SECONDS, line(3))
    assert wait_for(lambda: files.stuck)
    (home / SECONDS).write_bytes(b'{"t"')
    disk.bad.clear()
    assert wait_for(lambda: not files.error)
    assert rows(home) == [1, 2, 3]


def test_no_memory_for_a_moment_does_not_end_the_journal(tmp_path, monkeypatch):
    disk, home = Disk(monkeypatch), tmp_path / "home"
    disk.error = MemoryError()
    files = ff.FlightFiles(home, {})
    disk.bad.add(home)
    files.add(SECONDS, line(1))
    assert wait_for(lambda: files.stuck)
    disk.bad.clear()
    files.add(SECONDS, line(2))
    assert files.finish(lambda folder: {}) == home and rows(home) == [1, 2]


def test_a_spare_file_held_by_another_program_does_not_lose_a_saved_flight(tmp_path, monkeypatch):
    disk, home, spare = Disk(monkeypatch), tmp_path / "home", tmp_path / "spare"
    disk.bad.add(home)
    files = ff.FlightFiles(home, {}, spare)
    files.add(SECONDS, line(1))
    assert wait_for(lambda: files.moved and has(spare, 1))
    disk.bad.clear()
    unlink = ff.Path.unlink

    def held(path, missing_ok=False):
        if path.parent == spare:
            raise PermissionError(13, "used by another process")
        unlink(path, missing_ok=missing_ok)

    monkeypatch.setattr(ff.Path, "unlink", held)
    assert files.finish(lambda folder: {}) == home and rows(home) == [1]


def test_leaving_a_short_visit_waits_for_no_disk_and_the_quit_does(tmp_path, monkeypatch):
    """Deleting its folder held the screen's thread for up to 0.2 s at every short look at the flight screen."""
    home, waits, held = tmp_path / "home", [], threading.Event()
    files = ff.FlightFiles(home, {})
    files.add(SECONDS, line(1))
    assert files.finish(lambda folder: {}) == home
    wait, rmtree = threading.Event.wait, ff.shutil.rmtree

    def noted(event, timeout=None):
        if threading.current_thread() is threading.main_thread():
            waits.append(timeout)
        return wait(event, timeout)

    def slow(*args, **more):
        wait(held, 5)
        return rmtree(*args, **more)

    monkeypatch.setattr(ff.shutil, "rmtree", slow)
    monkeypatch.setattr(threading.Event, "wait", noted)
    files.remove()
    assert not [s for s in waits if s is not None], "only Thread.start's own"
    held.set()
    ff.settle(5)
    assert not home.exists()


def test_a_short_visit_goes_also_while_somebody_reads_it(tmp_path, monkeypatch):
    home, tries, rmtree = tmp_path / "home", [], ff.shutil.rmtree
    files = ff.FlightFiles(home, {})
    files.add(SECONDS, line(1))
    assert files.finish(lambda folder: {}) == home

    def held(folder, **more):
        tries.append(folder)
        if len(tries) > 2:  # the list of flights has read its file
            rmtree(folder, **more)

    monkeypatch.setattr(ff.shutil, "rmtree", held)
    files.remove()
    ff.settle(5)
    assert not home.exists() and len(tries) == 3


def test_a_short_visit_does_not_come_back_when_the_disk_answers(tmp_path, monkeypatch, quick):
    disk, home = Disk(monkeypatch), tmp_path / "home"
    files = ff.FlightFiles(home, {})
    disk.still.add(home)
    files.add(SECONDS, line(1))
    assert files.finish(lambda folder: {"summary.json": "{}"}, timeout=0.1) is None
    began = time.monotonic()
    files.remove()
    assert time.monotonic() - began < 1
    disk.hold.set()
    assert wait_for(lambda: not home.exists())
    time.sleep(0.2)
    assert not home.exists()


def test_without_a_thread_the_lines_are_still_written(tmp_path, monkeypatch):
    def refused(self):
        raise RuntimeError("can't start new thread")

    monkeypatch.setattr(threading.Thread, "start", refused)
    files = ff.FlightFiles(tmp_path / "home", {})
    files.add(SECONDS, line(1))
    assert rows(tmp_path / "home") == [1]
    assert files.finish(lambda folder: {"summary.json": "{}"}) == tmp_path / "home"


def test_the_lines_are_forced_to_the_disk_in_flight_and_after_it(tmp_path, monkeypatch):
    """Fault O23: Windows kept them in memory and a power cut took the last half a minute of the flight."""
    forced, screen = [], threading.get_ident()
    monkeypatch.setattr(ff, "SYNC_S", 0.0)
    monkeypatch.setattr(ff.os, "fsync", lambda fd: forced.append((ff.os.fstat(fd).st_size, threading.get_ident())))
    home = tmp_path / "home"
    files = ff.FlightFiles(home, {})
    files.add(SECONDS, line(1))
    size = len(line(1))
    assert wait_for(lambda: size in [n for n, _ in forced])
    forced.clear()
    assert files.finish(lambda folder: {"summary.json": "{}"}) == home
    assert wait_for(lambda: len(forced) >= 4), "the header, the lines and the summary"
    assert screen not in [thread for _, thread in forced]


def test_a_disk_slow_to_force_the_lines_keeps_its_flight_and_one_that_hangs_does_not(tmp_path, monkeypatch, quick):
    hold, asked = threading.Event(), threading.Event()
    monkeypatch.setattr(ff, "SYNC_S", 0.0)
    monkeypatch.setattr(ff, "SYNC_STALL_S", 1.0)
    monkeypatch.setattr(ff.os, "fsync", lambda fd: (asked.set(), hold.wait(20)))
    home, spare = tmp_path / "home", tmp_path / "spare"
    files = ff.FlightFiles(home, {}, spare)
    files.add(SECONDS, line(1))
    assert asked.wait(5)
    time.sleep(ff.STALL_S + 0.1)
    files.add(SECONDS, line(2))
    assert not files.moved and not files.stuck, "only slow"
    time.sleep(1.0)
    began = time.monotonic()
    files.add(SECONDS, line(3))
    assert time.monotonic() - began < 0.5 and files.moved
    assert wait_for(lambda: has(spare, 3))
    hold.set()
    files.finish(lambda folder: {})


def test_a_spare_copy_that_is_being_forced_to_the_disk_still_goes(tmp_path, monkeypatch):
    """Windows does not delete an open file: both folders got the flight, and the spare one's thread still has it open."""
    disk, home, spare = Disk(monkeypatch), tmp_path / "home", tmp_path / "spare"
    hold, asked, finish = threading.Event(), threading.Event(), ff._Place._finish

    def slow_finish(place):
        if place.folder == home:
            assert asked.wait(10)
        finish(place)

    def fsync(fd):
        if threading.current_thread() is files._used[0]._thread and files._used[0].ended.is_set():
            asked.set()
            hold.wait(20)

    monkeypatch.setattr(ff._Place, "_finish", slow_finish)
    monkeypatch.setattr(ff, "END_STALL_S", 10.0)
    disk.bad.add(home)
    files = ff.FlightFiles(home, {}, spare)
    monkeypatch.setattr(ff.os, "fsync", fsync)
    files.add(SECONDS, line(1))
    assert wait_for(lambda: files.moved and has(spare, 1))
    disk.bad.clear()
    assert files.finish(lambda folder: {}) == home
    hold.set()
    assert wait_for(lambda: not spare.exists())


class Forcing:
    """os.fsync of a home folder's file that takes ``seconds``, or stands still until ``hold`` is set."""

    def __init__(self, monkeypatch, seconds=None):
        self.asked, self.hold, self.seconds = threading.Event(), threading.Event(), seconds
        self.thread = None
        monkeypatch.setattr(ff, "SYNC_S", 0.0)
        monkeypatch.setattr(ff.os, "fsync", self)

    def __call__(self, fd):
        if threading.current_thread() is self.thread and not self.asked.is_set():
            self.asked.set()
            self.hold.wait(self.seconds or 20)


@pytest.mark.parametrize("seconds", [2.0, 3.0])
def test_a_slow_disk_finishes_its_flight_in_its_own_folder(tmp_path, monkeypatch, seconds):
    """Landing while the lines are being forced to a busy disk (review of fault O23)."""
    disk, home, spare = Forcing(monkeypatch, seconds), tmp_path / "home", tmp_path / "spare"
    files = ff.FlightFiles(home, {}, spare)
    disk.thread = files._home._thread
    files.add(SECONDS, line(1))
    assert disk.asked.wait(5)
    files.add(SECONDS, line(2))
    began = time.monotonic()
    assert files.finish(lambda folder: {"summary.json": "{}"}) == home and not files.moved
    assert time.monotonic() - began <= ff.CLOSE_S + 0.3
    assert rows(home) == [1, 2] and (home / "summary.json").exists()
    assert wait_for(lambda: not spare.exists()), "one flight, one folder"


@pytest.mark.parametrize("comes_back", [True, False])
def test_the_cut_copy_of_a_flight_in_the_spare_folder_is_no_second_flight(tmp_path, monkeypatch, comes_back):
    monkeypatch.setattr(ff, "CLOSE_S", 1.5)
    forcing, disk = Forcing(monkeypatch), Disk(monkeypatch)
    rt, clock, _ = make(tmp_path, [{"fps": 30, "lost": False, "armed": True}])
    rt.spare_root = tmp_path / "spare"
    rt.setActive(True)
    home, root = rt._log.files.home, rt._log.files.home.parent
    forcing.thread = rt._log.files._home._thread
    clock.t += 1
    rt.tick()
    assert forcing.asked.wait(5)
    rt.setActive(False)
    folder = tmp_path / "spare" / home.name
    assert rt.lastSummary["folder"] == str(folder) and (folder / "summary.json").exists()
    assert (home / ff.HEADER).exists() and fl.list_flights(root, rt._now().date()) == []
    if not comes_back:
        disk.bad.add(home)
    forcing.hold.set()
    if comes_back:  # only slow: the whole flight is in its own folder after all
        assert wait_for(lambda: (home / "summary.json").exists())
        assert wait_for(lambda: [x["finished"] for x in fl.list_flights(root, rt._now().date())] == [True])
    else:
        assert wait_for(lambda: not (home / ff.HEADER).exists() and not (home / SECONDS).exists())
        assert fl.list_flights(root, rt._now().date()) == []


@pytest.mark.parametrize("how", ["bad", "still"])
@pytest.mark.parametrize("when", ["flight", "end"])
def test_a_spare_folder_that_fails_later_hands_the_flight_over_to_the_next(tmp_path, monkeypatch, quick, how, when):
    disk, home = Disk(monkeypatch), tmp_path / "home"
    first, second = tmp_path / "first" / "f", tmp_path / "second" / "f"
    files = ff.FlightFiles(home, {}, [first, second])
    disk.bad.add(home)
    files.add(SECONDS, line(1))
    assert wait_for(lambda: has(first, 1))
    getattr(disk, how).add(first)
    files.add(SECONDS, line(2))
    if when == "flight":
        time.sleep(0.3)
        files.add(SECONDS, line(3))
        assert wait_for(lambda: has(second, 3))
    assert files.finish(lambda folder: {"summary.json": "{}"}) == second
    assert rows(second) == ([1, 2, 3] if when == "flight" else [1, 2])
    disk.bad.clear()
    disk.hold.set()
    assert wait_for(lambda: not first.exists())


def test_no_spare_folder_is_touched_by_the_screens_thread(tmp_path, monkeypatch):
    """Another disk may sleep; without memory for a thread of its own the spare folder waits for it."""
    asked, attempt, start = [], ff._Place.attempt, threading.Thread.start
    refused = [True]

    def watched(place):
        asked.append((place.folder, threading.current_thread() is threading.main_thread()))
        attempt(place)

    def no_thread(thread):
        if refused[0] and thread.name == "flight-files":
            raise RuntimeError("can't start new thread")
        start(thread)

    monkeypatch.setattr(ff._Place, "attempt", watched)
    monkeypatch.setattr(threading.Thread, "start", no_thread)
    disk, home, spare = Disk(monkeypatch), tmp_path / "home", tmp_path / "spare"
    disk.bad.add(home)
    files = ff.FlightFiles(home, {}, spare)
    for n in range(6):
        files.add(SECONDS, line(n))
    assert files.moved and not any(folder == spare for folder, _ in asked)
    refused[0] = False
    files.add(SECONDS, line(6))
    assert wait_for(lambda: has(spare, 7)) and rows(spare) == list(range(7))
    assert not any(screen for folder, screen in asked if folder == spare)
    assert files.finish(lambda folder: {}) == spare


def test_the_next_spare_folder_is_taken_when_the_first_cannot_be(tmp_path, monkeypatch):
    disk, home = Disk(monkeypatch), tmp_path / "home"
    (tmp_path / "gone").write_text("no folder can be made here")
    files = ff.FlightFiles(home, {}, [tmp_path / "gone" / "f", tmp_path / "other" / "f"])
    disk.bad.add(home)
    files.add(SECONDS, line(1))
    assert wait_for(lambda: files.moved and has(tmp_path / "other" / "f", 1))
    assert files.finish(lambda folder: {"summary.json": "{}"}) == tmp_path / "other" / "f"


def test_the_spare_folder_on_another_disk_comes_first(tmp_path):
    rt, _, _ = make(tmp_path, [{}])
    asked = []
    rt.spare_root = "C:/station/black-box-spare"
    rt._other_disks = lambda root: asked.append(root) or ["E:/FPV Uhyliant/black-box-spare"]
    rt._look_disks()
    assert wait_for(lambda: QCoreApplication.processEvents() or rt._other_roots) and asked == [
        "C:/station/black-box-spare"
    ]
    for folder, first in (("C:/Users/x/logs", "E:"), ("D:/logs", "C:"), ("e:/logs", "C:")):
        rt._folder = folder
        places = rt._spares("f")
        assert len(places) == 2 and ntpath.splitdrive(str(places[0]))[0] == first, (folder, places)
        assert all(place.name == "f" for place in places)


def test_only_a_disk_with_room_is_a_spare_one(monkeypatch):
    free = {"D:": fl.dvr.MIN_FREE_BYTES, "E:": 1000, "F:": None}
    monkeypatch.setattr(fl.dvr, "other_disks", lambda known: [f"{letter}/FPV Uhyliant" for letter in free])
    monkeypatch.setattr(fl.dvr, "free_bytes", lambda folder: free[ntpath.splitdrive(str(folder))[0]])
    assert [root[:2] for root in fl.other_spares("C:/x")] == ["D:"]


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
    assert wait_for(lambda: rt._log.files.moved and has(rt._log.folder, 1))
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


def test_a_flight_back_in_its_own_folder_leaves_no_warning_behind(tmp_path, monkeypatch):
    disk, rt, clock = flight(tmp_path, monkeypatch, spare=True)
    clock.t += 30
    rt.tick()
    assert wait_for(lambda: rt._log.files.moved and has(rt._log.folder, 1))
    rt.tick()
    assert rt.error == fl.JOURNAL_SPARE
    disk.bad.clear()
    rt.setActive(False)
    assert rt.error == "" and rt.lastSummary["folder"].startswith(rt.folder)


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
