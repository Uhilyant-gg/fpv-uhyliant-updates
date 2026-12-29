"""«Авто» of the camera on a real Starlink flight (tools/auto_replay.py, profiles in tools/virtual_camera/profiles):
the agent's own loop gets the outages, losses and delays of a recorded flight second by second.

What is held here: a Starlink outage alone (a few seconds of nothing, then a clean link) never leaves the video low.
What is NOT held yet: with the losses of that flight «Авто» goes to its lowest and stays (docs/notes/video.md,
«Авто на записаному Starlink»); the new «Авто» has to change that, and then this file gets its numbers."""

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
def test_outages_alone_do_not_keep_the_video_low(run, name):
    """The outages of the real flight (up to 9 s, 6-12 % of the time) on a link that is clean between them."""
    rows = [[lost, 10000 if lost else 0, 30, 0] for lost, *_ in starlink.load(name)]
    seconds = auto_replay.replay(run, rows, 100, 6144)
    about = auto_replay.judge(rows, seconds, 100, 6144)
    assert about["top"] >= 90, about
    assert about["under_quarter"] <= 2 and about["pauses"] == 0, about
    assert about["back_worst"] is not None and about["back_worst"] <= 5, about
