"""Which flights stay in the black box folder (flight_keep): by size, runs without ARM go first."""

import json
import os
import sys
import time

import pytest

import flight_keep as fk
import flight_recorder as fr
from test_flight_log import APP as fl_app
from test_flight_log import _settled, fly, make, wait_for  # noqa: F401 - the fixture ends the flights' threads

OLD = time.time() - 7 * 86400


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
    (long / "seconds.jsonl").write_bytes(b" " * ((1 << 20) - 12) + text)  # across two pieces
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
    assert days(tmp_path) == [1] and len(list(held.iterdir())) == 3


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


def test_no_chart_is_drawn_while_the_recorder_still_writes(tmp_path, monkeypatch):
    import flight_chart

    drawn = []
    monkeypatch.setattr(flight_chart, "write", lambda folder: drawn.append(folder))
    rt, *_ = make(tmp_path, [{}])
    rt._run_async = False
    folder = flight(tmp_path / "box", 1)
    rt._after(folder, {}, {"late": True, "error": "x"})
    assert drawn == []
    rt._after(folder, {}, {"lines": 5})
    assert drawn == [folder]


def test_an_infinite_value_does_not_end_the_record(tmp_path):
    recorder = fr.Recorder(tmp_path, {})
    recorder.sample({"fps": 30.0, "alt": float("inf")})
    recorder.event("x", "text", value=float("-inf"))
    recorder.sample({"fps": 31.0, "alt": 5.0})
    assert "error" not in recorder.close()
    _, rows, events = fr.load(tmp_path / fr.FILE)
    assert [row.get("alt") for row in rows] == [None, 5.0] and rows[-1]["fps"] == 31.0 and len(events) == 1
