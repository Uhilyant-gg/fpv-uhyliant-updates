"""Which flights stay in the black box folder (flight_keep): by size, runs without ARM go first."""

import json
import os
import stat
import subprocess
import sys
import time
from datetime import date

import pytest

import flight_keep as fk
import flight_recorder as fr
import link_recorder
from test_flight_log import APP as fl_app
from test_flight_log import _settled, fly, make, recounted, settle, wait_for  # noqa: F401 - the fixture ends the flights' threads

OLD = time.time() - 7 * 86400
TODAY = date(2026, 11, 28)


def flight(root, day, armed=False, size=1000, ended=True, touched=OLD, hour=10):
    folder = root / f"2026-01-{day:02d}_{hour:02d}-00-00 Квадрик"
    folder.mkdir(parents=True)
    (folder / fk.HEADER).write_text("{}")
    line = json.dumps({"t": 1.0, "fps": 30, "armed": armed}) + "\n"
    (folder / "seconds.jsonl").write_text(line + " " * (size - len(line) - 2))
    if ended:
        (folder / "summary.json").write_text("{}")
    for file in folder.iterdir():
        os.utime(file, (touched, touched))
    return folder


def days(root):
    return [int(p.name[8:10]) for p in fk.flights(root)]


def test_runs_without_arm_go_first_and_only_as_many_as_needed(tmp_path):
    for day in range(1, 9):
        flight(tmp_path, day, armed=day in (1, 2, 5))
    (tmp_path / "my notes").mkdir()
    (tmp_path / "my notes" / "big").write_bytes(bytes(50_000))
    fk.tidy(tmp_path, cap=8100)
    assert days(tmp_path) == list(range(1, 9)), "it fits: nothing goes"
    fk.tidy(tmp_path, cap=6100)
    assert days(tmp_path) == [1, 2, 5, 6, 7, 8]
    fk.tidy(tmp_path, cap=2100)
    assert days(tmp_path) == [2, 5], "then the oldest with ARM"
    assert (tmp_path / "my notes" / "big").exists()


def test_the_flight_that_just_ended_and_the_one_that_runs_always_stay(tmp_path):
    flight(tmp_path, 1, armed=True)
    ended, runs = flight(tmp_path, 2, size=5000), flight(tmp_path, 3, size=5000)
    fk.tidy(tmp_path, newest=ended, running=lambda: runs, cap=100)
    assert days(tmp_path) == [2, 3]


def test_a_flight_another_station_writes_stays_and_one_cut_by_a_power_loss_does_not(tmp_path):
    flight(tmp_path, 1, ended=False)
    flight(tmp_path, 2, ended=False, touched=time.time())
    fk.tidy(tmp_path, cap=100)
    assert days(tmp_path) == [2]


def test_a_clock_that_went_back_does_not_make_the_newest_flight_the_oldest(tmp_path):
    """Audit 2026-12-31: the age came from the folder's name only."""
    for day in (10, 11, 12):
        fk.tidy(tmp_path, newest=flight(tmp_path, day), cap=10_000)
    for day in (1, 2):  # the PC's battery died: its clock is nine days back
        fk.tidy(tmp_path, newest=flight(tmp_path, day), cap=10_000)
    last = flight(tmp_path, 13)
    stay = fk.tidy(tmp_path, newest=last, cap=3100)
    assert [int(p.name[8:10]) for p in stay] == [1, 2, 13] and days(tmp_path) == [1, 2, 13]


@pytest.mark.parametrize("bad", ("rubbish", "[]", '{"flights": 7}', '{"flights": [7, ["x"], ["no", 1], [[], null]]}'))
def test_a_damaged_order_file_leaves_the_names(tmp_path, bad):
    for day in (1, 2, 3):
        flight(tmp_path, day)
    (tmp_path / fk.ORDER_FILE).write_text(bad)
    fk.tidy(tmp_path, cap=2100)
    assert days(tmp_path) == [2, 3]


def test_arm_is_found_in_the_events_and_a_flight_that_cannot_be_read_counts_as_armed(tmp_path, monkeypatch):
    short, long, none = flight(tmp_path, 1), flight(tmp_path, 2), flight(tmp_path, 3)
    (short / "events.jsonl").write_text('{"t": 3, "text": "x", "kind": "armed"}\n')
    text = (json.dumps({"t": 1.0, "armed": True}) + "\n").encode()
    off = (json.dumps({"t": 1.0, "armed": False}) + "\n").encode()
    (long / "seconds.jsonl").write_bytes(off * 30_000 + text)
    assert fk.was_armed(short) and fk.was_armed(long) and not fk.was_armed(none)

    def refuse(*_a, **_k):
        raise PermissionError

    monkeypatch.setattr("builtins.open", refuse)
    assert fk.was_armed(none)


@pytest.mark.skipif(sys.platform != "win32", reason="elsewhere an open file does not hold its folder")
def test_a_folder_somebody_holds_open_stays_whole(tmp_path):
    held = flight(tmp_path, 1)
    flight(tmp_path, 2)
    with open(held / "seconds.jsonl", "rb"):
        fk.tidy(tmp_path, cap=1100)
    assert days(tmp_path) == [1, 2] and len(list(held.iterdir())) == 3


@pytest.mark.skipif(sys.platform != "win32", reason="elsewhere an open file does not hold its folder")
def test_no_flight_with_arm_pays_for_a_run_held_open(tmp_path):
    flight(tmp_path, 1, armed=True)
    held = flight(tmp_path, 2)
    with open(held / "seconds.jsonl", "rb"):
        fk.tidy(tmp_path, cap=1100)
    assert days(tmp_path) == [1, 2]


def test_a_deletion_cut_in_the_middle_is_ended_next_time(tmp_path):
    folder = flight(tmp_path, 1)
    folder.rename(tmp_path / (fk.GOING + folder.name))
    (tmp_path / (fk.GOING + "my own")).mkdir()
    fk.tidy(tmp_path)
    assert [p.name for p in tmp_path.iterdir()] == [fk.GOING + "my own"]


@pytest.mark.skipif(sys.platform != "win32", reason="Windows does not rename a folder with an open file")
def test_a_flight_the_list_reads_at_that_moment_goes_too(tmp_path):
    import threading

    for day in (1, 2):
        flight(tmp_path, day, size=20_000)
    held = next(p for p in fk.flights(tmp_path)[0].iterdir() if p.is_file()).open("rb")
    threading.Timer(0.1, held.close).start()
    fk.tidy(tmp_path, cap=30_000)
    assert days(tmp_path) == [2]


def test_a_flight_locked_while_its_file_was_open_stays(tmp_path, monkeypatch):
    for day in (1, 2):
        flight(tmp_path, day, size=20_000)
    remove, tries = fk._remove, []

    def held(folder):
        tries.append(folder)
        if len(tries) > 1:
            return remove(folder)
        next(p for p in folder.iterdir() if p.is_file()).chmod(stat.S_IREAD)  # the person keeps it
        return False

    monkeypatch.setattr(fk, "_remove", held)
    fk.tidy(tmp_path, cap=30_000)
    try:
        assert 1 in days(tmp_path) and len([f for f in tries if f.name[8:10] == "01"]) == 1
    finally:
        for path in tmp_path.glob("*/*"):
            path.chmod(stat.S_IWRITE | stat.S_IREAD)


def test_the_station_trims_after_a_flight_off_the_screens_thread(tmp_path, monkeypatch):
    import threading

    root, threads, real = tmp_path / "box", [], fk.tidy
    for day in (1, 2, 3):
        flight(root, day, armed=day == 1, size=20_000)
    monkeypatch.setattr(fk, "KEEP_BYTES", 30_000)
    monkeypatch.setattr(fk, "tidy", lambda *a, **k: (threads.append(threading.current_thread()), real(*a, **k))[1])
    rt, clock, _ = make(tmp_path, [{"fps": 30, "armed": False}])
    fly(rt, clock, 30)
    assert wait_for(lambda: days(root) == [1, 28])

    def listed():
        fl_app.processEvents()
        return len(rt.flights) == 2

    assert wait_for(listed), "the journal's list does not show the removed ones"
    assert threads and threads[0] is not threading.main_thread()
    assert (root / fk.ORDER_FILE).exists() or wait_for((root / fk.ORDER_FILE).exists)


def test_a_chart_drawn_before_the_recorder_ended_is_drawn_again(tmp_path):
    """A slow disk: the recorder wrote its last lines after the chart, and «Графік» opened the short one for good."""
    rt, _, opened = make(tmp_path, [{}])
    folder = tmp_path / "box" / "2026-01-01_10-00-00"
    recorder = fr.Recorder(folder, {"flight": {"started": "x"}})
    for i in range(5):
        recorder.sample({"fps": 30 + i})
    recorder.close()
    chart = folder / fr.CHART
    chart.write_text("short")
    os.utime(chart, (OLD, OLD))
    rt._summary = {"folder": str(folder)}
    assert rt.openLastChart() and "fps" in chart.read_text(encoding="utf-8") and opened == [str(chart)]
    chart.write_text("whole")
    assert rt.openLastChart() and chart.read_text() == "whole", "not drawn twice"


def test_the_chart_of_a_late_recorder_is_drawn_when_it_ended_and_opens_if_asked(tmp_path, monkeypatch):
    import threading

    import flight_chart

    drawn, disk = [], threading.Event()
    writer = threading.Thread(target=disk.wait, daemon=True)
    writer.start()
    monkeypatch.setattr(fr, "_late", writer)
    monkeypatch.setattr(
        flight_chart, "write", lambda folder: (drawn.append(folder), (folder / fr.CHART).write_text("x"))
    )
    rt, _, opened = make(tmp_path, [{}])
    folder = flight(tmp_path / "box", 1)
    rt._summary = {"folder": str(folder)}
    rt._after(folder, {}, {"late": True, "error": "x"})
    assert rt.openLastChart() and drawn == [] and opened == []
    disk.set()

    def shown():
        fl_app.processEvents()
        return opened == [str(folder / fr.CHART)]

    assert wait_for(shown) and drawn == [folder]
    assert rt.openLastChart() and len(opened) == 2


def test_a_late_chart_never_opens_the_browser_over_the_next_flight(tmp_path):
    rt, clock, opened = make(tmp_path, [{"fps": 30}])
    folder = flight(tmp_path / "box", 1)
    (folder / fr.CHART).write_text("x")
    rt._summary, rt._chart_late = {"folder": str(folder)}, folder
    assert rt.openLastChart()
    rt.setActive(True)
    rt._chart_drawn(folder)
    rt.setActive(False)
    rt._chart_drawn(folder)
    assert opened == []


def test_the_limit_does_not_wait_for_a_camera_that_does_not_answer(tmp_path, monkeypatch):
    import threading

    camera = threading.Event()
    monkeypatch.setattr(fk, "KEEP_BYTES", 1500)
    rt, *_ = make(tmp_path, [{}])
    rt._after_flight = lambda *_: camera.wait(20)
    flight(tmp_path / "box", 1)
    rt._after(flight(tmp_path / "box", 2), {}, {"lines": 1})
    try:
        assert wait_for(lambda: days(tmp_path / "box") == [2])
    finally:
        camera.set()


def test_telemetry_that_died_on_the_ground_is_no_proof_that_the_motors_stayed_off(tmp_path):
    folder = flight(tmp_path, 1)
    off, silent = json.dumps({"armed": False}) + "\n", json.dumps({"fps": 30}) + "\n"
    for text, armed in ((off * 5 + silent * 600, True), (silent * 5 + off * 60 + silent * 10, False)):
        (folder / "seconds.jsonl").write_text(text)
        assert fk.was_armed(folder) is armed


def test_a_chart_that_cannot_be_drawn_anew_opens_as_it_is(tmp_path, monkeypatch):
    import flight_chart

    def full(_folder):
        raise OSError("disk full")

    monkeypatch.setattr(flight_chart, "write", full)
    rt, _, opened = make(tmp_path, [{}])
    folder = flight(tmp_path / "box", 1)
    rt._summary = {"folder": str(folder)}
    assert not rt.openLastChart()
    (folder / fr.CHART).write_text("short")
    os.utime(folder / fr.CHART, (OLD, OLD))
    (folder / fr.FILE).write_bytes(b"x")
    assert rt.openLastChart() and opened == [str(folder / fr.CHART)]


def test_a_flight_whose_arm_nobody_knows_stays_like_an_armed_one(tmp_path):
    """CRSF telemetry does not tell ARM, some drones have no telemetry: their flights are not bench runs."""
    for day, line in ((1, {"fps": 30}), (2, {"armed": None}), (3, {"armed": False}), (4, {"armed": True})):
        (flight(tmp_path, day) / "seconds.jsonl").write_text(json.dumps(line) + "\n" + " " * 900)
        os.utime(tmp_path / f"2026-01-{day:02d}_10-00-00 Квадрик" / "seconds.jsonl", (OLD, OLD))
    empty = flight(tmp_path, 5)
    (empty / "seconds.jsonl").unlink()
    assert fk.was_armed(empty)
    fk.tidy(tmp_path, cap=3000)
    assert days(tmp_path) == [1, 2, 4, 5]


def test_a_slow_reading_does_not_bring_a_deleted_flight_back_into_the_list(tmp_path, monkeypatch):
    """Red on GitHub 2027-01-01: two threads read the list after a flight; the one from before the deletion ended last."""
    import threading

    import flight_log

    root, real, go = tmp_path / "box", flight_log.list_flights, threading.Event()
    for day in (1, 2):
        flight(root, day)
    rt, _, _ = make(tmp_path, [{"fps": 30}])

    def slow(folder, today):
        found = real(folder, today)
        if threading.current_thread().name == "slow":
            go.set()
            assert gone.wait(10)
        return found

    gone = threading.Event()
    monkeypatch.setattr(flight_log, "list_flights", slow)
    before = threading.Thread(target=rt._read_flights, args=(root, TODAY), name="slow")
    before.start()
    assert go.wait(10) and fk._remove(root / "2026-01-01_10-00-00 Квадрик")
    rt._read_flights(root, TODAY)
    gone.set()
    before.join()
    fl_app.processEvents()
    assert len(rt.flights) == 1


@pytest.mark.parametrize("name", ("film.mp4", link_recorder.FILE))  # the second: a test day's recording of the link
def test_a_film_put_into_a_flights_folder_neither_goes_nor_costs_other_flights(tmp_path, name):
    for day in range(1, 5):
        flight(tmp_path, day, armed=True)
    film = tmp_path / "2026-01-01_10-00-00 Квадрик" / name
    film.write_bytes(bytes(90_000))
    os.utime(film, (OLD, OLD))
    fk.tidy(tmp_path, cap=5000)
    assert days(tmp_path) == [1, 2, 3, 4]
    fk.tidy(tmp_path, cap=2100)
    assert days(tmp_path) == [1, 3, 4] and film.exists()


def test_a_flight_that_ended_lately_stays_whoever_flew_it(tmp_path):
    flight(tmp_path, 1, armed=True, size=3000)
    second = flight(tmp_path, 2, touched=time.time())
    fk.tidy(tmp_path, newest=tmp_path / "2026-01-01_10-00-00 Квадрик", cap=100)
    assert second.exists()


def test_a_flight_still_being_written_gets_its_place_after_its_end(tmp_path):
    flight(tmp_path, 1), flight(tmp_path, 2)
    flight(tmp_path, 3, ended=False, touched=time.time())
    fk.tidy(tmp_path)
    assert [name[8:10] for name, _ in json.loads((tmp_path / fk.ORDER_FILE).read_text("utf-8"))["flights"]] == [
        "01",
        "02",
    ]


def test_every_file_of_a_real_flight_is_known_as_the_stations_own(tmp_path):
    rt, clock, _ = make(tmp_path, [{"fps": 30, "armed": False}])
    fly(rt, clock, 30)
    folder = fk.flights(tmp_path / "box")[0]
    fl_errors = __import__("flight_log").flight_log_error
    fl_errors(folder, "x")
    assert len(list(folder.iterdir())) >= 5 and all(fk._own(p) for p in folder.iterdir())


def test_an_infinite_height_does_not_lose_the_summary(tmp_path):
    rt, clock, _ = make(tmp_path, [{"fps": 30, "altitude": float("inf")}, {"fps": 30, "altitude": 12.0}])
    fly(rt, clock, 30)
    assert rt.lastSummary["maxAltM"] == 12
    assert "Infinity" not in next((tmp_path / "box").glob("*/seconds.jsonl")).read_text()


def test_an_infinite_value_does_not_end_the_record(tmp_path):
    recorder = fr.Recorder(tmp_path, {})
    recorder.sample({"fps": 30.0, "alt": float("inf")})
    recorder.event("x", "text", value=float("-inf"))
    recorder.sample({"fps": 31.0, "alt": 5.0})
    assert "error" not in recorder.close()
    _, rows, events = fr.load(tmp_path / fr.FILE)
    assert [row.get("alt") for row in rows] == [None, 5.0] and rows[-1]["fps"] == 31.0 and len(events) == 1


# --- third review of PR 1074 ------------------------------------------------------------------------------------------
def entries(folder):
    return sorted(path.relative_to(folder).as_posix() for path in folder.rglob("*"))


def link(at, to, kind="junction"):
    """A folder that is only a pointer to another one."""
    if kind == "junction":
        if sys.platform != "win32":
            pytest.skip("junctions are of Windows")
        subprocess.run(["cmd", "/c", "mklink", "/J", str(at), str(to)], check=True, stdout=subprocess.DEVNULL)
        return
    try:
        os.symlink(to, at, target_is_directory=to.is_dir())
    except OSError:
        pytest.skip("this account may not make symbolic links")


LINKS = pytest.mark.parametrize("kind", ("junction", "symlink"))


@pytest.mark.parametrize("when", ("at the looks at ARM", "between two removals"))
def test_two_stations_that_trim_together_delete_no_flight_with_arm(tmp_path, monkeypatch, when):
    for day in range(1, 17):
        flight(tmp_path, day, armed=day <= 10)
    real_look, real_remove, other = fk.was_armed, fk._remove, []

    def other_station():
        if not other:
            other.append(1)
            for day in range(11, 17):
                assert real_remove(tmp_path / f"2026-01-{day:02d}_10-00-00 Квадрик")

    def look(folder):
        if when == "at the looks at ARM":
            other_station()
        return real_look(folder)

    monkeypatch.setattr(fk, "was_armed", look)
    if when == "between two removals":
        monkeypatch.setattr(fk, "_remove", lambda folder: other_station() or real_remove(folder))
    stay = fk.tidy(tmp_path, cap=10_100)
    assert days(tmp_path) == list(range(1, 11)) and len(stay) == 10
    order = json.loads((tmp_path / fk.ORDER_FILE).read_text("utf-8"))["flights"]
    assert len(order) == 10, "those that are gone are not in the order"


def test_a_flight_that_is_gone_is_not_one_with_arm(tmp_path):
    folder = flight(tmp_path, 1)
    folder.rename(tmp_path / "away")
    assert not fk.was_armed(folder)


@LINKS
def test_a_flight_that_is_a_link_is_left_alone_with_all_behind_it(tmp_path, kind):
    root, outside = tmp_path / "box", tmp_path / "other disk"
    far = flight(outside, 1)
    (far / fr.FILE).write_bytes(b"x")
    os.utime(far / fr.FILE, (OLD, OLD))
    for day in (2, 3, 4):
        (flight(root, day, armed=True) / fr.FILE).write_bytes(b"x")
        os.utime(root / f"2026-01-{day:02d}_10-00-00 Квадрик" / fr.FILE, (OLD, OLD))
    link(root / far.name, far, kind)
    (outside / "left").mkdir()
    (outside / "left" / "film.mp4").write_bytes(b"x")
    link(root / (fk.GOING + far.name), outside / "left", kind)
    before = entries(outside)
    for _ in range(2):
        fr.prune_detail(fk.tidy(root, cap=2100), keep=1)
    fr.prune_detail([root / far.name], keep=0)
    assert entries(outside) == before and (root / far.name / fk.HEADER).exists()
    assert days(root) == [1, 3, 4], "it is in the journal, and not in the 2 GB"


@LINKS
def test_nothing_is_followed_inside_a_flights_folder(tmp_path, kind):
    root, films = tmp_path / "box", tmp_path / "films"
    films.mkdir()
    (films / "logread.txt").write_bytes(bytes(90_000))
    linked = flight(root, 1)
    link(linked / fr.CAMERA_LOGS, films, kind)
    flight(root, 2)
    assert fk.size(linked) < 2000, "what lies behind it is not of this folder"
    fr.prune_detail([linked], keep=0)
    fk.tidy(root, cap=1100)
    assert linked.exists() and (linked / fr.CAMERA_LOGS).exists() and entries(films) == ["logread.txt"]


@pytest.mark.parametrize(
    "name", ("preflight.json", "my summary.json.mp4", "Графік.html.mp4", "summary.json.copy", "camera-logs/my film.mp4")
)
def test_a_file_named_like_the_stations_own_is_still_somebodys(tmp_path, name):
    folder = flight(tmp_path, 1)
    (folder / name).parent.mkdir(exist_ok=True)
    (folder / name).write_bytes(b"film")
    for path in folder.rglob("*"):
        os.utime(path, (OLD, OLD))
    flight(tmp_path, 2)
    fr.prune_detail([folder], keep=0)
    fk.tidy(tmp_path, cap=1100)
    assert (folder / name).exists()


def test_the_cameras_logs_and_a_file_being_put_in_place_are_the_stations_own(tmp_path):
    import camera_logs

    folder = flight(tmp_path, 1)
    (folder / "summary.json.tmp").write_text("{")
    (folder / fr.CAMERA_LOGS).mkdir()
    for name in ("README.txt", *(name for name, _ in camera_logs.COMMANDS)):
        (folder / fr.CAMERA_LOGS / name).write_text("x")
    for path in folder.rglob("*"):
        os.utime(path, (OLD, OLD))
    fk.tidy(tmp_path, cap=1)
    assert not folder.exists()


@pytest.mark.parametrize("hours", (-3, 3))
def test_a_clock_that_jumps_after_the_flight_does_not_make_it_old(tmp_path, monkeypatch, hours):
    """The PC set its clock by the internet just after the flight: its files looked hours old (or not written yet)."""
    rt, clock, _ = make(tmp_path, [{"fps": 30, "armed": False}])
    fly(rt, clock, 30)
    settle()
    mine, other = fk.flights(tmp_path / "box")[0], flight(tmp_path / "box", 1)
    for path in mine.iterdir():
        os.utime(path, (time.time() + hours * 3600,) * 2)
    fk.tidy(tmp_path / "box", cap=1)
    assert mine.exists() and not other.exists()
    now = time.monotonic
    monkeypatch.setattr(fk.time, "monotonic", lambda: now() + fk.WRITTEN_S + 1)

    def gone():
        fk.tidy(tmp_path / "box", cap=1)  # Windows renames no folder whose writer has not let go of a file yet
        return not mine.exists()

    assert wait_for(gone), "an hour later it is like any other"


def test_a_trimming_that_hangs_gathers_no_threads(tmp_path, monkeypatch):
    import threading

    disk, real, inside = threading.Event(), fk._in_order, []

    def hangs(*args):
        inside.append(1)
        assert disk.wait(30)
        return real(*args)

    monkeypatch.setattr(fk, "_in_order", hangs)
    rt, clock, _ = make(tmp_path, [{"fps": 30, "armed": False}])
    try:
        for _ in range(4):
            fly(rt, clock, 30)
        assert wait_for(lambda: inside)

        def waiting():
            return sum(thread.name == "flight-after" for thread in threading.enumerate())

        assert wait_for(lambda: waiting() == 1), f"{waiting()} threads wait for the disk"
        assert fk.tidy(tmp_path / "box") == [] and len(inside) == 1, "one at a time, the next is skipped"
    finally:
        disk.set()


def test_a_journal_that_cannot_be_read_gathers_no_threads(tmp_path, monkeypatch):
    import threading

    import flight_log

    disk, real = threading.Event(), flight_log.list_flights
    monkeypatch.setattr(flight_log, "list_flights", lambda *a: disk.wait(30) and real(*a))
    rt, _, _ = make(tmp_path, [{}])
    flight(tmp_path / "box", 1)
    try:
        for _ in range(5):
            rt.reload()
        assert sum(thread.name == "flights-list" for thread in threading.enumerate()) == 1
        other = tmp_path / "other"
        flight(other, 2), flight(other, 3)
        rt._folder = str(other)
        rt.reload()
        assert sum(thread.name == "flights-list" for thread in threading.enumerate()) == 2, "another folder is read"
    finally:
        disk.set()
    settle()
    fl_app.processEvents()
    assert len(rt.flights) == 2, "the folder chosen last is the one shown"


def test_the_late_chart_does_not_wait_for_a_trimming_that_hangs(tmp_path, monkeypatch):
    import threading

    import flight_chart

    disk, real = threading.Event(), fk._in_order
    monkeypatch.setattr(fk, "_in_order", lambda *a: disk.wait(30) and real(*a))
    monkeypatch.setattr(flight_chart, "write", lambda folder: (folder / fr.CHART).write_text("x"))
    writer = threading.Thread(target=lambda: None)
    writer.start()
    monkeypatch.setattr(fr, "_late", writer)
    rt, _, opened = make(tmp_path, [{}])
    folder = flight(tmp_path / "box", 1)
    rt._summary = {"folder": str(folder)}
    rt._after(folder, {}, {"late": True, "error": "x"})
    rt.openLastChart()

    def shown():
        fl_app.processEvents()
        return opened == [str(folder / fr.CHART)]

    try:
        assert wait_for(shown, 5)
    finally:
        disk.set()


def delete(rt, folder):
    began = time.monotonic()
    taken = rt.deleteFlight(str(folder))
    return taken, time.monotonic() - began


def events_until(ready):
    def look():
        fl_app.processEvents()
        return ready()

    return wait_for(look)


def test_deleting_a_flight_asks_no_disk_on_the_screens_thread(tmp_path, monkeypatch):
    import threading

    root, disk, real = tmp_path / "box", threading.Event(), fk.shutil.rmtree
    for day in range(1, 5):
        flight(root, day)
    rt, _, _ = make(tmp_path, [{}])
    rt.refresh()
    screen, asked, resolve = threading.current_thread(), [], type(root).resolve

    def resolved(path, *args, **kwargs):
        if threading.current_thread() is screen:
            asked.append(path)
        return resolve(path, *args, **kwargs)

    monkeypatch.setattr(type(root), "resolve", resolved)
    monkeypatch.setattr(fk.shutil, "rmtree", lambda *a, **k: disk.wait(30) and real(*a, **k))
    gone = root / "2026-01-02_10-00-00 Квадрик"
    try:
        taken, took = delete(rt, gone)
        assert taken and took < 1 and asked == []
        rt.refresh()  # read before the deletion ended
        assert len(rt.flights) == 3, "it does not come back into the list meanwhile"
    finally:
        disk.set()
    assert events_until(lambda: not gone.exists()) and len(rt.flights) == 3 and rt.error == ""


def test_a_flight_that_could_not_be_deleted_is_in_the_list_again(tmp_path, monkeypatch):
    root = tmp_path / "box"
    folder = flight(root, 1)
    rt, _, _ = make(tmp_path, [{}])
    rt.refresh()
    monkeypatch.setattr(fk, "_remove", lambda folder: False)
    assert rt.deleteFlight(str(folder))
    assert events_until(lambda: rt.error) and "не видалено" in rt.error and len(rt.flights) == 1


def test_a_deletion_the_disk_did_not_answer_is_not_carried_out_later(tmp_path, monkeypatch):
    import threading

    import folder_asks

    root, disk = tmp_path / "box", threading.Event()
    folder = flight(root, 1)
    rt, _, _ = make(tmp_path, [{}])
    rt.refresh()
    monkeypatch.setattr(folder_asks, "ASK_S", 0.2)
    rt._asks.ask(rt.folder, lambda: disk.wait(30), lambda _: None, slow=True)
    try:
        assert rt.deleteFlight(str(folder))
        assert events_until(lambda: rt.error) and "не відповідає" in rt.error and len(rt.flights) == 1
    finally:
        disk.set()
    assert events_until(lambda: not rt._asks._lanes[(folder_asks.folder_key(rt.folder), True)].running)
    assert folder.exists()


def idle(rt):
    """Nothing is being deleted or read any more."""
    return events_until(lambda: not any(lane.running for lane in rt._asks._lanes.values()) and not rt._lists)


@pytest.mark.skipif(sys.platform != "win32", reason="elsewhere an open file does not hold its folder")
def test_deleting_a_flight_with_an_open_file_takes_nothing_of_it(tmp_path):
    """Second check of PR 1074: all but the open file was gone, and the station said «не видалено»."""
    folder = flight(tmp_path / "box", 1)
    rt, _, _ = make(tmp_path, [{}])
    rt.refresh()
    before = entries(folder)
    with open(folder / "seconds.jsonl", "rb"):
        assert rt.deleteFlight(str(folder)) and idle(rt)
    assert "не видалено" in rt.error and entries(folder) == before
    assert [flight["path"] for flight in rt.flights] == [str(folder)]


@pytest.mark.skipif(sys.platform != "win32", reason="elsewhere an open file does not hold its folder")
def test_a_flight_another_station_flies_is_not_destroyed_by_the_button(tmp_path):
    here, _, _ = make(tmp_path, [{}])
    other, clock, _ = make(tmp_path, [{"fps": 30, "armed": True}])
    other.setActive(True)
    folder = other._running
    clock.t += 1
    other.tick()
    assert wait_for(lambda: (folder / "seconds.jsonl").exists() and (folder / fk.HEADER).exists())
    here.refresh()
    before = {path.name for path in folder.iterdir()}
    assert here.deleteFlight(str(folder)) and idle(here)
    assert "не видалено" in here.error and before <= {path.name for path in folder.iterdir()}
    assert [flight["path"] for flight in here.flights] == [str(folder)]
    other.setActive(False)


def test_the_button_deletes_a_flight_with_a_read_only_file_whole(tmp_path):
    folder = flight(tmp_path / "box", 1)
    rt, _, _ = make(tmp_path, [{}])
    rt.refresh()
    (folder / "seconds.jsonl").chmod(stat.S_IREAD)
    assert rt.deleteFlight(str(folder)) and idle(rt)
    try:
        assert rt.error == "" and rt.flights == [] and list((tmp_path / "box").iterdir()) == []
    finally:
        for left in (tmp_path / "box").rglob("seconds.jsonl"):
            left.chmod(stat.S_IWRITE | stat.S_IREAD)


def test_a_flight_that_is_gone_already_is_deleted_without_an_error(tmp_path):
    first, second = flight(tmp_path / "box", 1), flight(tmp_path / "box", 2)
    rt, _, _ = make(tmp_path, [{}])
    rt.refresh()
    assert rt.deleteFlight(str(first)) and rt.deleteFlight(str(first)) and idle(rt)
    assert rt.error == "" and len(rt.flights) == 1, "pressed twice"
    fk.shutil.rmtree(second)
    assert rt.deleteFlight(str(second)) and idle(rt)
    assert rt.error == "" and rt.flights == [], "the other station deleted it"


def test_a_flight_on_a_disk_that_is_gone_is_not_called_deleted(tmp_path):
    folder = flight(tmp_path / "box", 1)
    rt, _, _ = make(tmp_path, [{}])
    rt.refresh()
    recounted(rt)
    (tmp_path / "box").rename(tmp_path / "pulled out")
    assert rt.deleteFlight(str(folder)) and idle(rt)
    assert "не видалено" in rt.error


def test_the_words_of_a_silent_disk_go_when_it_answers_again(tmp_path, monkeypatch):
    import threading

    import folder_asks

    disk = threading.Event()
    folder = flight(tmp_path / "box", 1)
    rt, _, _ = make(tmp_path, [{}])
    rt.refresh()
    monkeypatch.setattr(folder_asks, "ASK_S", 0.2)
    rt._asks.ask(rt.folder, lambda: disk.wait(30), lambda _: None, slow=True)
    try:
        assert rt.deleteFlight(str(folder)) and events_until(lambda: "не відповідає" in rt.error)
    finally:
        monkeypatch.setattr(folder_asks, "ASK_S", 10)
        disk.set()
    assert idle(rt) and rt.error == "" and folder.exists() and len(rt.flights) == 1


def test_a_deleted_flight_put_back_by_hand_is_in_the_list(tmp_path):
    folder = flight(tmp_path / "box", 1)
    rt, _, _ = make(tmp_path, [{}])
    rt.refresh()
    assert rt.deleteFlight(str(folder)) and idle(rt) and rt.flights == []
    flight(tmp_path / "box", 1)
    rt.refresh()
    assert len(rt.flights) == 1


@LINKS
def test_a_linked_flight_is_not_deleted_by_the_button_either(tmp_path, kind):
    root, far = tmp_path / "box", flight(tmp_path / "other disk", 1)
    root.mkdir()
    link(root / far.name, far, kind)
    rt, _, _ = make(tmp_path, [{}])
    rt.refresh()
    before = entries(far)
    rt.deleteFlight(str(root / far.name))
    assert events_until(lambda: rt.error) and entries(far) == before and (root / far.name).exists()


def test_the_flight_that_runs_is_not_deleted_and_neither_is_anything_else(tmp_path):
    rt, _, _ = make(tmp_path, [{}])
    rt.setActive(True)
    assert not rt.deleteFlight(str(rt._running)) and rt._running.exists()
    assert not rt.deleteFlight(str(flight(tmp_path, 1))), "not of this black box"
    rt.setActive(False)


@pytest.mark.parametrize(
    "end, armed",
    (
        ({"fps": 0, "lost": True}, True),
        ({"fps": 30, "lost": False, "fcOk": False}, True),
        ({"fps": 30, "lost": False, "fcOk": True}, False),
    ),
)
def test_a_record_that_ends_in_silence_of_a_lost_link_does_not_say_the_motors_stayed_off(tmp_path, end, armed):
    folder = flight(tmp_path, 1)
    off, silent = json.dumps({"armed": False, "lost": False}) + "\n", json.dumps(end) + "\n"
    (folder / "seconds.jsonl").write_text(off * 60 + silent * 3)
    assert fk.was_armed(folder) is armed
    (folder / "seconds.jsonl").write_text(off * 60 + silent * 3 + off)
    assert fk.was_armed(folder) is False, "it came back and said «off»"


def test_what_is_left_of_a_deletion_is_tried_again_and_costs_no_flight(tmp_path, monkeypatch):
    left = flight(tmp_path, 9, size=5000)
    left = left.rename(tmp_path / (fk.GOING + left.name))
    for day in (1, 2, 3):
        flight(tmp_path, day, armed=True)
    real = fk.shutil.rmtree
    monkeypatch.setattr(fk.shutil, "rmtree", lambda path, **k: None if path == left else real(path, **k))
    fk.tidy(tmp_path, cap=4200)
    assert days(tmp_path) == [1, 2, 3] and left.exists(), "nobody can free that space: no flight pays for it"
    monkeypatch.setattr(fk.shutil, "rmtree", real)
    fk.tidy(tmp_path, cap=4200)
    assert days(tmp_path) == [1, 2, 3] and not left.exists()


@pytest.mark.parametrize("where", ("seconds.jsonl", "a camera's log"))
def test_trimming_keeps_a_flight_with_a_read_only_file_whole(tmp_path, where):
    """Second check of PR 1074: it ended as «~removing …» with one file in it, for ever."""
    kept = flight(tmp_path, 1)
    file = kept / where
    if where != "seconds.jsonl":
        file = kept / fr.CAMERA_LOGS / sorted(fk.camera_logs.NAMES)[0]
        file.parent.mkdir()
        file.write_bytes(b"log")
        os.utime(file, (OLD, OLD))
        os.utime(file.parent, (OLD, OLD))
    for day in (2, 3):
        flight(tmp_path, day)
    before = entries(kept)
    file.chmod(stat.S_IREAD)
    try:
        fk.tidy(tmp_path, cap=1100)
        assert days(tmp_path)[0] == 1 and entries(kept) == before
        assert not list(tmp_path.glob("~*"))
    finally:
        for left in tmp_path.rglob(file.name):
            left.chmod(stat.S_IWRITE | stat.S_IREAD)


@pytest.mark.parametrize("bad", ("nested", "bytes", "folder", "numbers"))
def test_no_damage_of_the_order_file_stops_the_trimming(tmp_path, bad):
    for day in (1, 2, 3):
        flight(tmp_path, day)
    order = tmp_path / fk.ORDER_FILE
    if bad == "folder":
        order.mkdir()
    else:
        broken = {"nested": b"[" * 200_000, "bytes": b"\xff\xfe\x00", "numbers": b'{"flights": [[[], 1], [{}, null]]}'}
        order.write_bytes(broken[bad])
    fk.tidy(tmp_path, cap=2100)
    assert days(tmp_path) == [2, 3]


def test_a_deleted_flight_hides_no_copy_of_it_in_another_folder(tmp_path):
    folder, copy = flight(tmp_path / "box", 1), flight(tmp_path / "other", 1)
    rt, _, _ = make(tmp_path, [{}])
    rt.refresh()
    assert rt.deleteFlight(str(folder)) and events_until(lambda: not folder.exists())
    settle()
    rt._folder = str(tmp_path / "other")
    rt.refresh()
    assert [flight["path"] for flight in rt.flights] == [str(copy)]
