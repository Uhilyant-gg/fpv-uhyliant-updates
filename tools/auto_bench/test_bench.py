"""The «Авто» bench: the traces are the same for every controller, a run repeats itself, and what REPORT_UA.md says of the
new «Авто» still holds roughly (short: 2 seeds; the whole table is bench.py's). The simulator needs Linux and gcc."""

from __future__ import annotations

import hashlib
import os
import random
import re
import shutil
import subprocess

import pytest

from auto_bench import bench, traces


@pytest.fixture(scope="module")
def sim(tmp_path_factory):
    if os.name == "nt" or not shutil.which("gcc"):
        if os.environ.get("GITHUB_ACTIONS") and os.name != "nt":
            pytest.fail("Linux CI without gcc: the «Авто» bench must run here")
        pytest.skip("симулятор «Авто» збирається лише в Linux (WSL) з gcc")
    return bench.build(tmp_path_factory.mktemp("sim") / "sim", sanitize=True)


def test_a_trace_is_the_same_for_the_same_seed_and_another_for_another(tmp_path):
    for name, (maker, _title, _options) in traces.TRACES.items():
        one = maker(5).save(tmp_path / "a.csv").read_text(encoding="utf-8")
        assert one == maker(5).save(tmp_path / "b.csv").read_text(encoding="utf-8"), name
        lines = one.splitlines()
        assert lines[0] == "# uhlink 1" and lines[-1].count(",") == len(traces.COLUMNS) - 1, name
    assert traces.steps(1).rows != traces.steps(2).rows


def test_the_table_shows_the_middle_and_the_spread():
    runs = [dict.fromkeys((k for k, _ in bench.FIGURES), v) for v in (1, 2, 9)]
    assert bench.cell(runs, "kbps") == "2 (1–9)"
    assert bench.cell([{"give": -1.0}], "give") == "—"
    assert "| відео, кбіт/с | 2 (1–9) |" in bench.table({"x": {"new": runs}}, {})


def test_the_short_table_is_a_line_for_each_controller():
    runs = [dict.fromkeys((k for k, _ in bench.FIGURES), v) for v in (1, 2, 9)]
    lines = bench.short_table({"x": {"today": runs, "new": runs}}, {"x": "канал"}).splitlines()
    assert len(lines) == 4 and lines[2].startswith("| канал (`x`) | today | 2") and lines[3].startswith("|  | new | 2")
    assert {line.count("|") for line in lines} == {len(bench.SHORT) + 3}


FLIGHT_HEADER = "4d36cff4fbfde082"  # the comment above a recording, without its step


def test_a_flight_file_holds_only_losses_and_delays():
    """This repository is public: no place, time of day, address or name may come in with a recording."""
    for name in "ab":
        text = (bench.ROOT / "tools" / "auto_bench" / f"starlink-{name}.slots").read_text(encoding="utf-8")
        rows = [line for line in text.splitlines() if not line.startswith("#")]
        assert all(ch == "." or 48 <= ord(ch) < 127 for line in rows for ch in line)
        header = [line for line in text.splitlines() if line.startswith("#")]
        assert re.fullmatch(r"# step_ms=\d+\.\d", header.pop())
        assert (
            hashlib.sha256("\n".join(header).encode()).hexdigest()[:16] == FLIGHT_HEADER
        ), "new words in it: read them"


def middle(result, name, who, key):
    values = sorted(r[key] for r in result[name][who])
    return values[len(values) // 2]


def test_the_new_one_against_todays_on_the_same_links(sim, tmp_path):
    names = ["lan", "steps", "starlink_weak", "very_low", "two_cameras"]
    got = bench.compare(sim, tmp_path, names, 2, {}, ("old", "new"))
    assert middle(got, "lan", "new", "kbps") > 0.95 * middle(got, "lan", "old", "kbps")
    for name in names[1:]:
        assert middle(got, name, "new", "kbps") > middle(got, name, "old", "kbps"), name
        assert middle(got, name, "new", "lostPct") < middle(got, name, "old", "lostPct"), name
    assert min(r["two"] for r in got["two_cameras"]["new"]) > 200  # never a pause of camera 2


def test_recorded_flights_breaks_and_a_shared_medium(sim, tmp_path):
    """What the second part was made for; the commands may not be older than with today's «Авто»."""
    names = ["flight_b_outages", "outages", "lte"]
    got = bench.compare(sim, tmp_path, names, 2, {}, ("today", "small", "new"))
    for name in names:
        assert middle(got, name, "new", "kbps") > middle(got, name, "today", "kbps"), name
        assert middle(got, name, "new", "control95") <= middle(got, name, "today", "control95"), name
    assert middle(got, "flight_b_outages", "new", "lowPct") < 20 < middle(got, "flight_b_outages", "today", "lowPct")
    assert middle(got, "outages", "new", "writes") < 8


def test_a_run_repeats_itself_and_a_recording_is_played(sim, tmp_path):
    record = tmp_path / "rec.csv"
    rows = "\n".join(f"{t},4000,30,0,28,0,0,0,0,0,0" for t in range(0, 10000, 500))
    record.write_text(f"# uhlink 1\n# buffer_kb=64\n{rows}\n", encoding="utf-8")
    first = bench.run(sim, record, "new", 3, {"idr": 0})
    assert first == bench.run(sim, record, "new", 3, {"idr": 0})
    assert 1000 < first["kbps"] < 4000 and first["lostPct"] < 5
    with pytest.raises(RuntimeError):
        bench.run(sim, record, "new", 3, {"nonsense": 1})


def test_the_station_model_tells_an_outage_as_the_station_does(sim, monkeypatch):
    """The rule itself lives in rtp_relay.Outages; the bench has a copy in C and must not fall behind it."""
    monkeypatch.syspath_prepend(str(bench.ROOT / "src" / "app"))
    from rtp_relay import Outages

    rng, said = random.Random(7), set()
    for _ in range(60):
        at, arrivals = rng.randrange(1, 10**6), []
        while len(arrivals) < 1500:
            for _ in range(rng.choice((1, 2, 8, 60, 400))):  # a stray, the edge of a return, a steady stretch
                arrivals.append(at)
                at += rng.choice((1_000, 9_000, 30_000)) + rng.randrange(1, 700)  # no ties: the station has floats
            at += rng.choice((100_000, 450_000, 520_000, 1_500_000, 4_000_000, 11_000_000))
        rule = Outages()
        want = "".join(str(int(rule.back_from(t / 1e6))) for t in arrivals)
        text = "\n".join(map(str, arrivals))
        assert subprocess.run([str(sim), "outages"], input=text, capture_output=True, text=True).stdout == want
        said |= set(want)
    assert said == {"0", "1"}
