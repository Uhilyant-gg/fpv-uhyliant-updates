"""A made-up link, recorded by the station's recorder and read back: what was put in must come out (link_trace), and the
«Авто» bench must give the same figures on the trace read back as on the link itself."""

from __future__ import annotations

import gzip
import json
import os
import random
import shutil
from pathlib import Path

import link_synth
import link_trace
import pytest

HERE = Path(__file__).resolve().parent


def link(seconds, steps, up=30.0, down=25.0, up_loss=0.0, down_loss=0.0):
    """Rows of «uhlink 1» by the bench's step of 20 ms: ``steps`` = [(from second, kbit/s)]."""
    rows = []
    for t in range(0, seconds * 1000 + 1, 20):
        rate = [k for at, k in steps if at * 1000 <= t][-1]
        rows.append(dict(zip(link_synth.COLUMNS, (t, rate, up, up_loss, down, down_loss))))
    return rows


def write(path, head, rows):
    text = "# uhlink 1\n" + "".join(f"# {k}={v}\n" for k, v in head.items())
    text += "\n".join(",".join(f"{v:g}" for v in row.values()) + ",0,0,0,0,0" for row in rows)
    path.write_text(text + "\n", encoding="utf-8")
    return path


def read(folder, head, rows, **how):
    folder.mkdir(exist_ok=True)
    return link_trace.Link(link_trace.load(link_synth.record(folder, head, rows, **how)))


SLOW = [(0, 6000), (12, 1000), (32, 6000)]


def test_one_queue_for_commands_and_video_is_told_from_two(tmp_path):
    """The LTE case: 1500 kbit/s into 1000. The commands of a shared queue are over a second old, of a separate one fresh."""
    rows = link(44, SLOW)
    one = read(tmp_path / "one", {"half": 1, "buffer_kb": 150}, rows)
    two = read(tmp_path / "two", {"buffer_kb": 150}, rows)
    assert one.half and one.figures()["share"] > 0.9 and one.figures()["control95"] > 1000
    assert not two.half and two.figures()["share"] < 0.1 and two.figures()["control95"] < 60
    assert "ТАК" in link_trace.text(one) and "своєю дорогою" in link_trace.text(two)
    for got in (one, two):
        assert got.figures()["lostPct"] > 2 and got.figures()["lostOfQueuePct"] > 90, "the full queue's, not the link's"
        assert abs(got.buffer_kb - 150) < 15
        for second, kbps in ((6, 6000), (20, 1000), (28, 1000), (40, 6000)):
            assert abs(got.rate[second * 50] / kbps - 1) < 0.15, second
            assert abs(got.up[second * 50] / 1000 - 30) < 6, "the standing queue is not taken for a longer route"


def test_a_longer_route_is_not_taken_for_a_queue(tmp_path):
    rows = link(30, [(0, 9000)])
    for row in rows[500:1000]:
        row["up_ms"] = 75.0
    got = read(tmp_path / "x", {}, rows, kbps=2000)
    assert abs(got.up[750] / 1000 - got.up[250] / 1000 - 45) < 5
    assert got.up_loss[750] == 0 and got.share is None, "no queue stood: nothing is said of the commands' one"


def test_chance_losses_and_breaks(tmp_path):
    rows = link(40, [(0, 9000)], up_loss=3.0, down_loss=2.0)
    for row in rows[1000:1030]:
        row["up_loss"] = row["down_loss"] = 100.0  # 0.6 s of nothing
    got = read(tmp_path / "x", {}, rows, kbps=4000, fps=60)
    assert 2 < got.up_loss[500] < 4.5 and got.up_loss[1015] == 100 and got.down_loss[1015] == 100
    assert 0.3 < got.down_loss[500] < 4.5 and got.figures()["lostOfQueuePct"] == 0


def test_a_camera_that_tells_no_frame_times(tmp_path, capsys):
    """Another firmware, no dish: the packets, losses and speed stay; delays are not made up, the bench gets nothing."""
    path = link_synth.record(tmp_path, {}, link(12, [(0, 4000)]), sidecar=False, camera2=400)
    figures = link_trace.Link(link_trace.load(path)).figures()
    assert figures["control95"] is None and figures["video50"] is None and not figures["frameTimes"]
    assert 1200 < figures["kbps"] < 1800 and figures["camera2Kbps"] > 300 and figures["rate50"] > 3000
    assert link_trace.main([str(path), "--out", str(tmp_path / "road")]) == 1
    assert "Камера не сказала часу кадрів" in capsys.readouterr().out and not list(tmp_path.glob("road*"))


def test_a_camera_that_began_anew_is_counted_in_parts(tmp_path, capsys):
    """Its clock, frame times and packet numbers begin again: one line through both made delays of many minutes."""
    path = link_synth.record(tmp_path, {}, link(45, [(0, 9000)]), restart=(15, 24))
    rec = link_trace.load(path)
    (_, one), (begins, two) = link_trace.parts(rec)
    assert 23.9e6 < begins < 24.2e6
    for part, seconds in ((one, 15), (two, 21)):
        figures = link_trace.Link(part).figures()
        assert abs(figures["seconds"] - seconds) < 0.5
        assert figures["control95"] < 100 and 20 < figures["video50"] < 80 and figures["lostPct"] < 1
    assert link_trace.main([str(path), "--out", str(tmp_path / "road")]) == 0
    assert "починали наново, разів: 1" in capsys.readouterr().out
    assert sorted(p.name for p in tmp_path.glob("road*")) == ["road-000.csv", f"road-{begins // 10**6:03d}.csv"]


def test_a_queue_or_a_break_is_not_taken_for_a_new_clock(tmp_path):
    rows = link(44, SLOW)
    for row in rows[1800:1900]:
        row["up_loss"] = row["down_loss"] = 100.0
    rec = link_trace.load(link_synth.record(tmp_path, {"half": 1, "buffer_kb": 300}, rows))
    assert link_trace.parts(rec) == [(0, rec)]


def test_why_the_recording_ended_is_said():
    said = [link_trace.about({"end": end}, [0]) for end in ({"why": "closed"}, {"why": "size"}, {"why": "OSError"}, {})]
    assert said[0] == "" and "доріс до межі" in said[1] and "збій диска" in said[2] and "обірваний" in said[3]


def test_a_file_cut_short_is_read_as_far_as_it_goes(tmp_path):
    path = link_synth.record(tmp_path, {}, link(20, [(0, 9000)]))
    whole = path.read_bytes()
    path.write_bytes(whole[: len(whole) // 2])
    assert 5 < link_trace.Link(link_trace.load(path)).figures()["seconds"] < 15
    with gzip.open(path, "wt") as file:
        file.write('{"format":"other"}\n')
    with pytest.raises(ValueError):
        link_trace.load(path)


def test_a_long_recording_is_cut_for_the_bench(tmp_path, capsys):
    path = link_synth.record(tmp_path, {}, link(30, [(0, 9000)]))
    assert link_trace.main([str(path), "--out", str(tmp_path / "road"), "--cut", "15"]) == 0
    made = sorted(p.name for p in tmp_path.glob("road*"))
    assert made == ["road-000.csv", "road-015.csv"]
    head, rows = link_synth.read_trace(tmp_path / made[1])
    assert head["buffer_kb"] == 128 and rows[0]["t"] == 0 and len(rows) > 700


@pytest.fixture(scope="module")
def bench(tmp_path_factory):
    if not (HERE / "auto_bench" / "bench.py").exists():
        pytest.skip("стенд «Авто» ще не в main")
    if os.name == "nt" or not shutil.which("gcc"):
        pytest.skip("симулятор «Авто» збирається лише в Linux (WSL) з gcc")
    from auto_bench import bench

    sim = bench.build(tmp_path_factory.mktemp("sim") / "sim")

    def figures(trace, who, **options):
        runs = [bench.run(sim, trace, who, seed, options) for seed in range(5)]
        return {key: sorted(r[key] for r in runs)[2] for key in runs[0]}

    return figures


@pytest.mark.parametrize("oldest", [False, True])
def test_the_bench_gives_the_same_figures_on_the_recording(bench, tmp_path, oldest):
    """The case the new «Авто» is still worse in: one queue for both ways, its newest or its oldest packets dropped."""
    head, rows = {"half": 1, "buffer_kb": 200}, link(110, [(0, 6000), (20, 1500), (45, 3500), (65, 1000), (90, 5000)])
    given = write(tmp_path / "given.csv", head, rows)
    got = read(tmp_path / "x", head, rows, head_drop=oldest)
    back = got.save(tmp_path / "back.csv", oldest=oldest)
    options = {"head": int(oldest)}
    # Not at 1000: right at the link's speed one part in a hundred decides whether a queue stands.
    for who in ("fixed:800", "fixed:1500", "new"):
        one, two = bench(given, who, **options), bench(back, who, **options)
        assert abs(two["kbps"] / one["kbps"] - 1) < 0.1, (who, one, two)
        assert abs(two["control95"] / one["control95"] - 1) < 0.2, (who, one, two)
        assert abs(two["delay50"] - one["delay50"]) < 8 and abs(two["lostPct"] - one["lostPct"]) < 3, (who, one, two)
    measured, replayed = got.figures()["control95"], bench(back, "fixed:1500", **options)["control95"]
    assert abs(replayed / measured - 1) < 0.2, "the age measured in the recording and the one the bench says of it"


@pytest.mark.parametrize("by", [1000, 20_000, -20_000])
def test_an_encoder_that_began_anew_loses_nothing(tmp_path, by):
    """Its packets' numbers go on from a random place, the camera's clock goes on: that was counted as a huge loss."""
    path = link_synth.record(tmp_path, {}, link(30, [(0, 9000)]), encoder=(15, by))
    assert len([line for line in link_trace._lines(path) if "new" in line]) == 1
    spells = link_trace.parts(link_trace.load(path))
    assert len(spells) == 2 and 14.9e6 < spells[1][0] < 15.3e6
    for _, part in spells:
        figures = link_trace.Link(part).figures()
        assert figures["lostPct"] < 1 and abs(figures["seconds"] - 15) < 0.5 and figures["control95"] < 100


@pytest.mark.parametrize("stood, kbps, up_loss", [(3, 12000, 0), (8, 6000, 0), (12, 3000, 0), (5, 12000, 100)])
def test_a_link_that_stood_is_no_new_stream(tmp_path, stood, kbps, up_loss):
    """Its queue drops the newest: thousands of numbers further within a millisecond, and all of them really lost."""
    rows = link(40, [(0, 20000)])
    for row in rows[600 : 600 + stood * 50]:
        row["up_loss" if up_loss else "up_kbps"] = up_loss
    rec = link_trace.load(link_synth.record(tmp_path, {}, rows, kbps=kbps))
    ((_, whole),) = link_trace.parts(rec)
    assert abs(link_trace.Link(whole).figures()["lostPct"] - 100 * stood / 40) < 3


def test_a_pause_of_the_pc_does_not_end_the_reading(tmp_path):
    def file(*seconds, end='{"k":"end","why":"closed","dropped":0}'):
        path = tmp_path / "link.jsonl.gz"
        texts = [json.dumps({"k": "c", "t": s * 10**6, "n": s, "dt": [0], "dn": [0]}) for s in seconds]
        with gzip.open(path, "wt") as out:
            out.write("\n".join(['{"format":"uh-link","version":1}', *texts, end]) + "\n")
        return [n for _, n in link_trace.load(path)["c"]]

    assert file(1, 2, 102, 103) == [1, 2, 102, 103] and file(1, 2, 102) == [1, 2, 102]
    assert file(1, 2, 102, 3) == [1, 2], "one line far ahead of the rest is rubbish"
    assert file(1, 2, 102, end="") == [1, 2]
    # What stood in the queue and what came after are one batch: its video's line ends after the hole, the next kind's
    # begins before it.
    path = tmp_path / "link.jsonl.gz"
    video = {"k": "v", "t": 3 * 10**6, "n": 1, "dt": [0, 10**8], "b": [9, 9], "dn": [0, 1], "ts": 0, "dts": [0, 9]}
    commands = {"k": "c", "t": 3 * 10**6, "n": 1, "dt": [0, 10**8, 9], "dn": [0, 1, 1]}
    later = {"k": "c", "t": 104 * 10**6, "n": 4, "dt": [0], "dn": [0]}
    with gzip.open(path, "wt") as out:
        out.write("\n".join(['{"format":"uh-link","version":1}', *map(json.dumps, (video, commands, later))]) + "\n")
    got = link_trace.load(path)
    assert len(got["v"]) == 2 and [n for _, n in got["c"]] == [1, 2, 3, 4]


def test_a_file_whose_end_is_rubbish_is_read_up_to_it(tmp_path):
    """The PC lost its power: zeros or somebody else's bytes stand where the end was to be."""
    path = link_synth.record(tmp_path, {}, link(20, [(0, 9000)]))
    whole = path.read_bytes()
    good = [json.dumps(line) for line in link_trace._lines(path)]
    rng = random.Random(3)
    for i in range(120):
        cut = rng.randrange(len(whole) // 4, len(whole) - 100)
        path.write_bytes(whole[:cut] + (bytes(4096) if i % 2 else rng.randbytes(4096)))
        read_back = [json.dumps(line) for line in link_trace._lines(path)]
        wrong = [a for a, b in zip(read_back, good) if a != b]
        assert len(wrong) <= 1, (i, cut)
        assert len(read_back) > len(good) * cut / len(whole) * 0.6
        assert link_trace.Link(link_trace.load(path)).figures()["seconds"] < 21, (i, cut)


@pytest.mark.parametrize(
    "bad",
    [
        '{"k":"v","t":1,"n":2}',
        '{"k":"p","rows":[[1,2]]}',
        '{"k":"q","row":[1]}',
        '{"k":"z"}',
        "[1]",
        "7",
        "{",
        "\x00\x00",
    ],
)
def test_a_line_that_is_not_whole_ends_the_reading(tmp_path, bad):
    path = tmp_path / "link.jsonl.gz"
    with gzip.open(path, "wt") as file:
        file.write('{"format":"uh-link","version":1}\n{"k":"c","t":5,"n":1,"dt":[0,9],"dn":[0,1]}\n' + bad)
        file.write('\n{"k":"c","t":50,"n":9,"dt":[0],"dn":[0]}\n')
    assert link_trace.load(path)["c"] == [(5, 1), (14, 2)]


def test_whole_pictures_and_parameter_sets_are_read_and_a_damaged_line_ends_the_file(tmp_path):
    path = tmp_path / "link.jsonl.gz"
    good = [[1000, 0, 1, [33], ["4201ff"]], [2000, 1, 65535, [19], []]]
    for last, expected in (([[3000, 0, 2, [33], ["zz"]]], good), ([[3000, 0, 2, [34], ["44"]]], None)):
        with gzip.open(path, "wt", encoding="ascii") as file:
            for line in ({"format": "uh-link", "version": 1}, {"k": "h", "rows": good}, {"k": "h", "rows": last}):
                file.write(json.dumps(line) + "\n")
        assert link_trace.load(path)["h"] == (expected or good + last)
