"""«Авто» of the camera on a real Starlink flight (tools/auto_replay.py, profiles in tools/virtual_camera/profiles):
the agent's own loop gets the outages, losses and delays of a recorded flight second by second.

What is held here: the outages of a real Starlink flight alone (a few seconds of nothing, then a clean link) do not
leave the video low, WHEN the way up lives through them and the second the video returns in comes to «Авто» clean.
An older station counts the outages' packets as loss in the return second: held too, less strictly.
What is NOT held, because «Авто» does not do it yet (docs/notes/video.md, «Авто on a recorded Starlink flight»): the
losses of the real flight. The new «Авто» has to change these, and then this file gets their numbers."""

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

import auto_replay  # noqa: E402
from virtual_camera import starlink  # noqa: E402


@pytest.fixture(scope="module")
def run(tmp_path_factory, agent_cc):
    return auto_replay.build(tmp_path_factory.mktemp("auto_replay"))


@pytest.mark.parametrize("name", ["starlink-a", "starlink-b"])
def test_auto_answers_every_second_of_the_flight_within_its_limits(run, name):
    rows = starlink.load(name)
    for _, low, high in auto_replay.LIMITS:
        seconds = auto_replay.replay(run, rows, low, high)
        assert len(seconds) == len(rows)
        assert all(low <= s["kbps"] <= high and 10 <= s["fps"] <= 60 for s in seconds)


@pytest.mark.parametrize("name", ["starlink-a", "starlink-b"])
def test_outages_alone_do_not_keep_the_video_low_when_the_return_is_clean(run, name):
    """The outages of the real flight (up to 9 s, 6-12 % of the time) on a link that is clean between them, the
    station heard all through them."""
    rows = [[lost, 10000 if lost else 0, 30, 0] for lost, *_ in starlink.load(name)]
    seconds = auto_replay.replay(run, rows, 100, 6144, gap_as_loss=False)
    about = auto_replay.judge(rows, seconds, 100, 6144)
    assert about["top"] >= 90, about
    assert about["under_quarter"] <= 2 and about["pauses"] == 0, about
    assert about["back_counted"] >= 10 and about["back_never"] == 0 and about["back_median"] <= 3, about


@pytest.mark.parametrize("name", ["starlink-a", "starlink-b"])
def test_an_older_station_does_not_end_the_quick_way_back(run, name):
    """A station up to 2.1.54-rc10 sends the outage's packets as 60-90 % loss in the return second. Before the agent knew
    that (au_gap) it was near the top 67 % / 9 % of these flights, and 16 % / 9 % with the way up dead too."""
    rows = [[lost, 10000 if lost else 0, 30, 0] for lost, *_ in starlink.load(name)]
    top = lambda both: auto_replay.judge(  # noqa: E731
        rows, auto_replay.replay(run, rows, 100, 6144, gap_as_loss=True, both_ways=both), 100, 6144
    )["top"]
    assert top(False) >= 60 and top(True) >= 25


def test_the_station_and_the_loop_stand_between_the_link_and_auto(run):
    """auto_replay.c: no ping for 6 s after an outage, the outage's packets as loss on the return (asked for), and no
    figures for 4 s after «Авто» asked for a video pause."""
    calm = [0, 0, 30, 0]
    late = [0, 0, 400, 0]  # a ping far over the limit of 150
    # A late ping right after an outage is the outage's, not the link's: «Авто» does not step down for it.
    rows = [calm] * 40 + [[1, 10000, 30, 0]] + [late] * 4 + [calm] * 10
    seconds = auto_replay.replay(run, rows, 100, 6144, gap_as_loss=False)
    assert seconds[45]["kbps"] >= seconds[39]["kbps"]
    assert auto_replay.replay(run, [calm] * 40 + [late] * 5, 100, 6144)[-1]["kbps"] < seconds[39]["kbps"]
    # The packets of a second outage as loss in its return second, right after the first one's were forgiven: the
    # bitrate is lower than with a clean return.
    rows = [calm] * 40 + ([[1, 10000, 30, 0]] * 4 + [calm]) * 2 + [calm] * 6
    clean = auto_replay.replay(run, rows, 100, 6144, gap_as_loss=False)
    lossy = auto_replay.replay(run, rows, 100, 6144, gap_as_loss=True)
    assert lossy[-1]["kbps"] < clean[-1]["kbps"]
    # ...unless the camera sent 3000 packets and more meanwhile: the station takes that for a new stream, not loss.
    rows = [calm] * 400 + [[1, 10000, 30, 0]] * 9 + [calm] * 6
    clean = auto_replay.replay(run, rows, 100, 6144, gap_as_loss=False)
    assert clean[399]["kbps"] * 125 // 1200 * 9 >= 3000
    assert auto_replay.replay(run, rows, 100, 6144, gap_as_loss=True) == clean
    # The way up dead too: after 2.2 s the camera hears no station and is at its lowest at once.
    rows = [calm] * 40 + [[1, 10000, 30, 0]] * 4 + [calm] * 6
    alive = auto_replay.replay(run, rows, 100, 6144, gap_as_loss=False)
    dead = auto_replay.replay(run, rows, 100, 6144, gap_as_loss=False, both_ways=True)
    assert dead[41] == alive[41] and dead[42]["kbps"] == 100 and alive[42]["kbps"] > 100
    assert auto_replay.REASONS[dead[42]["reason"]] == "не чути станції"
    assert dead[-1]["kbps"] > 100  # heard again: it climbs
    # After a pause «Авто» is not asked for 4 s: its answer stands still, whatever the link says.
    rows = [[0, 3000, 30, 0]] * 400
    seconds = auto_replay.replay(run, rows, 100, 6144)
    at = next(i for i, s in enumerate(seconds) if s["pause"])
    assert [s["pause"] for s in seconds[at + 1 : at + 5]] == [0, 0, 0, 0]
    assert len({(s["kbps"], s["fps"], s["reason"]) for s in seconds[at : at + 5]}) == 1


def test_back_after_an_outage_is_not_counted_at_the_lowest():
    """«Назад за 0 с» while the video sat at the lowest all along said nothing: such outages are not counted, and
    one the bitrate never came back from is said so."""
    rows = [[0, 0, 30, 0]] * 3 + [[1, 10000, 30, 0]] + [[0, 0, 30, 0]] * 4
    at = lambda *kbps: [{"kbps": k, "fps": 30, "reason": 0, "why": 0, "pause": 0} for k in kbps]  # noqa: E731
    about = auto_replay.judge(rows, at(100, 100, 100, 100, 100, 100, 100, 100), 100, 6144)
    assert about["back_counted"] == 0 and about["back_median"] is None
    about = auto_replay.judge(rows, at(800, 800, 800, 800, 400, 400, 800, 800), 100, 6144)
    assert (about["back_counted"], about["back_never"], about["back_median"]) == (1, 0, 2)
    about = auto_replay.judge(rows, at(800, 800, 800, 800, 400, 400, 400, 400), 100, 6144)
    assert (about["back_counted"], about["back_never"], about["back_median"]) == (1, 1, None)
