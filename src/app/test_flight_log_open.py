"""Flights nobody ended, two stations in one folder, and the «Польоти» page off the screen's thread (repairs for 2.1.54)."""

import json
import os
import threading
import time

import pytest

import flight_keep
import flight_log as fl
from test_flight_log import APP, fly, make, recounted, settle

OLD = time.time() - 7200


@pytest.fixture(autouse=True)
def _settled():
    yield
    settle()


def left_open(root, seconds=125, name="2026-12-16_10-45-34 CDA2F2", written=OLD, **more):
    """What a station closed in flight leaves: the header and the seconds, no summary."""
    folder = root / name
    folder.mkdir(parents=True)
    (folder / fl.HEADER).write_text(json.dumps({"camera": "CDA2F2", "started": "2026-12-16 10:45:34"}))
    rows = [{"t": float(t), "lost": False, "fps": 30, "latencyMs": 12, **more} for t in range(seconds + 1)]
    path = folder / "seconds.jsonl"
    if seconds:
        path.write_text("".join(json.dumps(row) + "\n" for row in rows) + '{"t": 9', encoding="utf-8")
        os.utime(path, (written, written))
    return folder


def video(folder, clock, ended):
    """A recording named by its start, last written at ``ended``."""
    folder.mkdir(exist_ok=True)
    path = folder / f"FPV_CDA2F2_2026-12-16_{clock}.mp4"
    path.write_bytes(b"x")
    at = time.mktime(time.strptime(f"2026-12-16 {ended}", "%Y-%m-%d %H:%M:%S"))
    os.utime(path, (at, at))
    return path


def ask(rt, path, videos=""):
    """(details, videos) as the page gets them."""
    got = {"details": [], "videos": []}
    rt.detailsRead.connect(lambda _, details: got["details"].append(details))
    rt.videosRead.connect(lambda _, found: got["videos"].append(found))
    rt.askFlight(str(path), str(videos))
    until = time.monotonic() + 10
    while time.monotonic() < until:
        APP.processEvents()
        if got["details"] and not any(lane.running for lane in rt._asks._lanes.values()):
            break
        time.sleep(0.005)
    return got["details"][-1], [item["name"] for item in (got["videos"] or [[]])[-1]]


def test_a_flight_closed_by_a_crash_gets_its_summary_and_says_its_end_is_unknown(tmp_path):
    rt, _, _ = make(tmp_path, [{}])
    folder = left_open(tmp_path / "box")
    rt.refresh()
    recounted(rt)
    (flight,) = rt.flights
    assert (flight["duration"], flight["finished"], flight["running"]) == ("2 хв 05 с", False, False)
    summary = json.loads((folder / "summary.json").read_text(encoding="utf-8"))
    assert summary["endUnknown"] and summary["ended"] == "2026-12-16 10:47:39" and summary["durationS"] == 125
    assert fl.END_UNKNOWN in (folder / "Підсумок.txt").read_text(encoding="utf-8")
    details = rt.flightDetails(str(folder))
    assert details["card"]["title"] == "Станцію закрито під час польоту"
    assert details["tiles"][0]["unit"] == "кінець невідомий"
    # A later version counts it anew: the end stays unknown.
    (folder / "summary.json").write_text(json.dumps({**summary, "v": 1}), encoding="utf-8")
    assert fl.recount(folder)["verdict"]["title"] == fl.END_UNKNOWN


def test_without_gps_battery_or_arm_state_and_with_strange_rows_it_is_counted_too(tmp_path):
    folder = left_open(tmp_path / "box", seconds=3)
    (folder / fl.HEADER).write_text("{")
    (folder / "events.jsonl").write_text('{"text": "x"}\n', encoding="utf-8")
    summary = fl.read_summary(folder)
    assert summary["durationS"] == 3 and summary["ended"] == "" and summary["maxAltM"] is None


def test_a_video_made_an_hour_after_the_crash_is_not_this_flights(tmp_path):
    rt, _, _ = make(tmp_path, [{}])
    folder = left_open(tmp_path / "box")
    empty = left_open(tmp_path / "box", seconds=0, name="2026-12-16_10-45-34 EMPTY")
    own = video(tmp_path / "videos", "10-46-00", "10:47:30")
    video(tmp_path / "videos", "11-50-00", "11:55:00")
    assert ask(rt, folder, tmp_path / "videos")[1] == [own.name]
    assert ask(rt, empty, tmp_path / "videos")[1] == [], "its end is not known at all: none is better than a wrong one"


def test_a_video_that_went_to_a_spare_folder_is_found(tmp_path):
    import dvr_runtime

    assert fl.MOVED_VIDEOS == dvr_runtime.MOVED_KEY
    rt, _, _ = make(tmp_path, [{}])
    folder = left_open(tmp_path / "box")
    moved = video(tmp_path / "spare", "10-46-00", "10:47:30")
    video(tmp_path / "spare", "10-46-30", "10:47:30")  # somebody else's there
    chosen = video(tmp_path / "videos", "10-45-50", "10:46:00")
    rt._settings.setValue(fl.MOVED_VIDEOS, [str(moved), str(tmp_path / "gone" / moved.name)])
    assert ask(rt, folder, tmp_path / "videos")[1] == [chosen.name, moved.name]


@pytest.mark.parametrize("how", ["just written", "held open"])
def test_a_flight_another_station_writes_is_left_to_it(tmp_path, how):
    if how == "held open" and os.name != "nt":
        pytest.skip("elsewhere an open file can be renamed")
    rt, _, _ = make(tmp_path, [{}])
    folder = left_open(tmp_path / "box", written=time.time() if how == "just written" else OLD)
    with open(folder / "seconds.jsonl", "ab" if how == "held open" else "rb"):
        rt.refresh()
        assert rt.flights[0]["running"] and not (folder / "summary.json").exists()
        assert rt.flightDetails(str(folder))["card"]["title"] == "Політ триває"


def test_two_stations_that_begin_in_one_second_have_a_folder_each(tmp_path):
    a, clock_a, _ = make(tmp_path, [{"fps": 30, "armed": True}])
    b, clock_b, _ = make(tmp_path, [{"fps": 10, "armed": True}])
    a.setActive(True)
    b.setActive(True)
    for rt, clock in ((a, clock_a), (b, clock_b)):
        for _ in range(30):
            clock.t += 1
            rt.tick()
    a.setActive(False)
    b.setActive(False)
    folders = flight_keep.flights(tmp_path / "box")
    assert len(folders) == 2
    assert sorted({row["fps"] for row in fl.read_jsonl(f / "seconds.jsonl")} == {30} for f in folders) == [False, True]
    a.refresh()
    assert len(a.flights) == 2 and all(f["camera"] == 'Квадрик 7"' for f in a.flights)


def test_choosing_a_flight_reads_nothing_on_the_screens_thread(tmp_path, monkeypatch):
    rt, clock, _ = make(tmp_path, [{"fps": 30, "armed": True}])
    fly(rt, clock, 30)
    folder = flight_keep.flights(tmp_path / "box")[0]
    readers, real = [], fl.read_jsonl
    monkeypatch.setattr(fl, "read_jsonl", lambda *a: readers.append(threading.current_thread()) or real(*a))
    details, _ = ask(rt, folder)
    assert details["tiles"][0]["value"] == "30 с"
    assert readers and threading.main_thread() not in readers


def test_a_disk_that_does_not_answer_is_told_and_its_flight_shown_when_it_does(tmp_path, monkeypatch):
    import folder_asks

    monkeypatch.setattr(folder_asks, "ASK_S", 0.05)
    rt, _, _ = make(tmp_path, [{}])
    folder, gate, real = left_open(tmp_path / "box"), threading.Event(), fl.read_flight
    monkeypatch.setattr(fl, "read_flight", lambda *a: (a[2].asks(), gate.wait(10), real(*a))[2])
    got = []
    rt.detailsRead.connect(lambda _, details: got.append(details))
    rt.askFlight(str(folder), "")

    def until(n):
        end = time.monotonic() + 10
        while len(got) < n and time.monotonic() < end:
            APP.processEvents()
            time.sleep(0.005)
        return len(got) >= n

    assert until(1) and got[0]["card"]["title"] == fl.SILENT_BOX
    gate.set()
    assert until(2) and got[1]["tiles"][0]["value"] == "2 хв 5 с"


# --- review of PR 1094 ------------------------------------------------------------------------------------------------
def old_flights(root, count):
    """Flights an older station ended, the newest last."""
    folders = [left_open(root, 30, name=f"2026-12-{day:02d}_10-45-34 CDA2F2") for day in range(1, count + 1)]
    for folder in folders:
        old = {"v": 4, "started": "2026-12-16 10:45:34", "durationS": 99, "breaks": 7}
        (folder / "summary.json").write_text(json.dumps(old), encoding="utf-8")
    return folders


def version(folder):
    return json.loads((folder / "summary.json").read_text(encoding="utf-8"))["v"]


def wait(ready, seconds=10):
    until = time.monotonic() + seconds
    while not ready() and time.monotonic() < until:
        APP.processEvents()
        time.sleep(0.005)
    return ready()


def test_the_list_is_there_before_anything_is_counted_again(tmp_path, monkeypatch):
    """200 flights: «Польотів ще немає…» for 86 s."""
    folders, gate, real = old_flights(tmp_path / "box", 4), threading.Event(), fl.recount
    monkeypatch.setattr(fl, "recount", lambda *a: (gate.wait(10), real(*a))[1])
    rt, _, _ = make(tmp_path, [{}])
    assert rt.flights == [] and rt.flightsNote == fl.READING_BOX
    rt.reload()
    assert wait(lambda: rt.flights)
    assert [f["path"] for f in rt.flights] == [str(f) for f in reversed(folders)] and rt.flights[0]["breaks"] == 7
    gate.set()
    recounted(rt)
    assert [f["breaks"] for f in rt.flights] == [0] * 4 and {version(f) for f in folders} == {fl.SUMMARY_VERSION}


def test_an_empty_list_says_why_it_is_empty(tmp_path, monkeypatch):
    rt, _, _ = make(tmp_path, [{}])
    rt.refresh()
    assert rt.flightsNote == fl.NO_FLIGHTS, "the folder is not made yet"
    (tmp_path / "box").mkdir()
    rt.refresh()
    assert rt.flightsNote == fl.NO_FLIGHTS

    def refuses(path):
        raise PermissionError(13, "denied")

    monkeypatch.setattr(fl.os, "scandir", refuses)
    rt.refresh()
    assert rt.flightsNote == fl.CLOSED_BOX


def test_a_flight_stops_the_recount_which_goes_on_after_it(tmp_path, monkeypatch):
    folders, counted, real = old_flights(tmp_path / "box", 4), [], fl.recount
    second, gate = threading.Event(), threading.Event()

    def recount(folder, reading):
        counted.append(folder.name)
        if len(counted) == 2:
            second.set()
            gate.wait(10)
        return real(folder, reading)

    monkeypatch.setattr(fl, "recount", recount)
    rt, clock, _ = make(tmp_path, [{"fps": 30, "armed": True}])
    rt.reload()
    assert wait(second.is_set)
    rt.setActive(True)
    gate.set()
    recounted(rt)
    rt.reload()  # the list may be opened in flight too: nothing is counted
    settle_list()
    assert len(counted) == 2 and [version(f) for f in folders] == [4, 4, 4, fl.SUMMARY_VERSION]
    clock.t += 30
    rt.setActive(False)
    assert wait(lambda: {str(f) for f in folders} <= set(rt._counted))  # never read a file while it is replaced
    recounted(rt)
    assert {version(f) for f in folders} == {fl.SUMMARY_VERSION}
    assert counted.count(folders[-1].name) == 1, "what is done is not repeated"


def settle_list():
    for thread in threading.enumerate():
        if thread.name == "flights-list":
            thread.join(10)
    APP.processEvents()


def exclusive(path):
    """Opened as some antiviruses do: nobody else may open it meanwhile."""
    import ctypes

    create = ctypes.WinDLL("kernel32").CreateFileW
    create.restype = ctypes.c_void_p
    return create(str(path), 0x80000000, 0, None, 3, 0, None)


@pytest.mark.parametrize("how", ["read", "read alone"])
def test_a_reader_of_a_closed_flight_is_no_station(tmp_path, how):
    """An antivirus or a cloud's sync had its file open: «політ триває» for ever."""
    if how == "read alone" and os.name != "nt":
        pytest.skip("only Windows opens a file for one alone")
    folder = left_open(tmp_path / "box")
    if how == "read":
        with open(folder / "seconds.jsonl", "rb"):
            assert not flight_keep.being_written(folder)
            assert fl.read_summary(folder)["ended"] == "2026-12-16 10:47:39"
        return
    import ctypes

    handle = exclusive(folder / "seconds.jsonl")
    try:
        assert not flight_keep.being_written(folder)
    finally:
        ctypes.WinDLL("kernel32").CloseHandle(ctypes.c_void_p(handle))


def test_a_disk_that_is_gone_is_waited_for_once_at_the_start_of_a_flight(tmp_path, monkeypatch):
    """The screen's thread waited twice (1 to 2 s, 2.1 to 4.1 s)."""
    from pathlib import Path

    asked, real, me = [], Path.mkdir, threading.main_thread()

    def mkdir(path, *a, **k):
        if (tmp_path / "box") in (path, *path.parents) and threading.current_thread() is me:
            asked.append(path)
            raise OSError(21, "not ready")
        return real(path, *a, **k)

    monkeypatch.setattr(Path, "mkdir", mkdir)
    rt, _, _ = make(tmp_path, [{}])
    rt.setActive(True)
    assert len(asked) == 1, asked
    monkeypatch.undo()
    rt.setActive(False)


def test_our_own_flight_that_went_to_the_spare_folder_still_runs(tmp_path):
    rt, clock, _ = make(tmp_path, [{"fps": 30, "armed": True}])
    rt.spare_root = tmp_path / "spare"
    rt.setActive(True)
    for _ in range(5):
        clock.t += 1
        rt.tick()
    files, home = rt._log.files, rt._running
    assert wait(lambda: fl.read_jsonl(home / "seconds.jsonl"))
    files._move(files._home)
    assert wait(lambda: files.moved and fl.read_jsonl(tmp_path / "spare" / home.name / "seconds.jsonl"))
    files._home._close()
    os.utime(home / "seconds.jsonl", (OLD, OLD))
    rt.refresh()
    recounted(rt)
    assert rt.flights[0]["running"] and rt.flightDetails(str(home))["card"]["title"] == "Політ триває"
    assert fl.read_summary(home) == {} and not (home / "summary.json").exists()
    clock.t += 30
    rt.setActive(False)
    assert flight_keep.folder_key(home) not in flight_keep._flying and version(home) == fl.SUMMARY_VERSION


@pytest.mark.parametrize("kind", ["older", "left open"])
def test_nothing_is_written_into_a_flight_that_is_gone(tmp_path, monkeypatch, kind):
    import shutil

    folder = old_flights(tmp_path / "box", 1)[0] if kind == "older" else left_open(tmp_path / "box")
    real = fl.summarize
    monkeypatch.setattr(fl, "summarize", lambda *a: (shutil.rmtree(folder), real(*a))[1])
    fl.recount(folder)
    assert not folder.exists()


def test_a_flight_is_deleted_while_it_is_counted_again(tmp_path, monkeypatch):
    folder, reads, real = old_flights(tmp_path / "box", 1)[0], threading.Event(), fl.read_jsonl

    def slowly(path, reading=None):
        with open(path, "rb"):
            reads.set()
            until = time.monotonic() + 30  # longer than the deletion tries: only a reader that is stopped lets it go
            while time.monotonic() < until:
                time.sleep(0.01)
                reading.asks()
        return real(path, reading)

    monkeypatch.setattr(fl, "read_jsonl", slowly)
    monkeypatch.setattr(fl, "DELETE_TRIES", 50)  # a busy PC may not give the reader its turn within half a second
    rt, _, _ = make(tmp_path, [{}])
    rt.reload()
    assert wait(reads.is_set)
    assert rt.deleteFlight(str(folder)) and rt.flights == []
    assert wait(lambda: not folder.exists())
    recounted(rt)
    settle()
    assert rt.error == "" and rt.flights == [] and not folder.exists()


def test_a_read_only_flight_is_counted_once_and_leaves_nothing_behind(tmp_path, monkeypatch):
    folder, counted, real = old_flights(tmp_path / "box", 1)[0], [], fl.recount
    monkeypatch.setattr(fl, "recount", lambda *a: counted.append(a) or real(*a))
    (folder / "summary.json").chmod(0o444)
    if os.name != "nt":
        folder.chmod(0o555)
    try:
        rt, _, _ = make(tmp_path, [{}])
        for _ in range(3):
            rt.refresh()
            recounted(rt)
            assert rt.flights[0]["breaks"] == 0
        assert len(counted) == 1 and version(folder) == 4 and not (folder / "summary.json.tmp").exists()
    finally:
        folder.chmod(0o755)
        (folder / "summary.json").chmod(0o644)


def test_a_long_flight_on_a_disk_that_works_is_no_silent_disk(tmp_path, monkeypatch):
    """The clock goes only with the disk's answers, and the screen looks after each: how fast this PC is says nothing."""
    from types import SimpleNamespace

    import folder_asks

    now, looked = [0.0], [0.0]
    clock = SimpleNamespace(**{**vars(time), "monotonic": lambda: now[0]})
    monkeypatch.setattr(folder_asks, "time", clock)
    monkeypatch.setattr(fl, "time", clock)
    look, asks = folder_asks.FolderAsks._look, fl.Reading.asks

    def looks(self):
        at = now[0]
        look(self)
        looked[0] = at

    def answers_slowly(self):
        now[0] += folder_asks.ASK_S / 4
        until = time.monotonic() + 10
        while looked[0] < now[0] and time.monotonic() < until:
            time.sleep(0.001)
        asks(self)

    monkeypatch.setattr(folder_asks.FolderAsks, "_look", looks)
    monkeypatch.setattr(fl.Reading, "asks", answers_slowly)
    folder = left_open(tmp_path / "box", seconds=20)
    rt, _, _ = make(tmp_path, [{}])
    got = []
    rt.detailsRead.connect(lambda _, details: got.append(details))
    rt.askFlight(str(folder), "")
    assert wait(lambda: got) and got[0]["card"]["title"] == "Станцію закрито під час польоту"
    assert looked[0] > 5 * folder_asks.ASK_S, "the whole reading took much longer than a silence may"


def test_a_flight_begun_in_the_middle_of_a_slow_summary_ends_the_count(tmp_path, monkeypatch):
    """Second review of PR 1094: a recount went on for 13.9 s into the flight."""
    import flight_verdict

    (folder,) = old_flights(tmp_path / "box", 1)
    inside, gate, parts = threading.Event(), threading.Event(), []
    stalls, recovery = flight_verdict.gui_stalls, flight_verdict.recovery
    monkeypatch.setattr(flight_verdict, "gui_stalls", lambda *a: (inside.set(), gate.wait(10), stalls(*a))[2])
    monkeypatch.setattr(flight_verdict, "recovery", lambda *a: parts.append(a) or recovery(*a))
    rt, clock, _ = make(tmp_path, [{"fps": 30, "armed": True}])
    rt.reload()
    assert wait(inside.is_set)
    rt.setActive(True)
    gate.set()
    recounted(rt)
    assert parts == [] and version(folder) == 4
    clock.t += 30
    rt.setActive(False)
    assert wait(lambda: str(folder) in rt._counted), "it goes on after the flight"
    recounted(rt)
    assert version(folder) == fl.SUMMARY_VERSION
