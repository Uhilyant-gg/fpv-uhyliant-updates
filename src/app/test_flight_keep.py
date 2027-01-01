"""Which flights stay in the black box folder (flight_keep): by size, runs without ARM go first."""

import json
import os
import sys
import time
from datetime import date

import pytest

import flight_keep as fk
import flight_recorder as fr
import link_recorder
from test_flight_log import APP as fl_app
from test_flight_log import _settled, fly, make, wait_for  # noqa: F401 - the fixture ends the flights' threads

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
