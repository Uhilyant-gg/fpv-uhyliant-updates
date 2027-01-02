"""The target-lock replay bench's arithmetic on a small made-up flight (no clips, no learned tracker)."""

from __future__ import annotations

import numpy as np
import pytest

from target_bench import bench, scenes


def _still():
    rng = np.random.default_rng(5)
    small = rng.random((40, 72, 3)) * 255
    return np.ascontiguousarray(np.kron(small, np.ones((10, 10, 1)))[:360, :640], dtype=np.float32)


def test_the_truth_follows_the_made_up_camera():
    # the picture at the target's true place in the view is the still's picture at the target, however it moved
    still = _still()
    rng = np.random.default_rng(1)
    for kind in ("yaw", "roll", "approach"):
        motion = scenes.Motion(kind, still.shape[1], still.shape[0], seed=2)
        for target in ((305.0, 175.0), (333.0, 191.0)):
            frame, view = scenes.render(still, target, motion, 0.7, rng)
            x, y = scenes.project(target, view)
            got = frame[int(round(y)), int(round(x))].astype(float)
            assert np.abs(got - still[int(target[1]), int(target[0])]).max() < 20, (kind, got)


def test_the_zoom_window_synchronised_with_the_screen_shakes_less_than_the_newest_place():
    still = _still()
    name, kind, frames, truth, _ = bench._render_scene(("noise", still, "shake", 1.0, 1))
    aim = (truth[0][0] / scenes.W, truth[0][1] / scenes.H)
    places, ready, lost, _ = bench.run_tracker("tmpl", frames, aim, None)
    synced = bench.metrics(bench.display("tmpl", places, ready, lost, len(frames)), truth)
    newest = bench.metrics(bench.display("old", places, ready, lost, len(frames)), truth)
    camera = bench.metrics(bench.camera_display(truth, len(frames)), truth)
    assert synced["lost"] == 0 and synced["on"] > 90
    assert synced["jit"] < newest["jit"] and synced["jit"] < camera["jit"], (synced, newest, camera)


def test_the_held_still_window_shakes_far_less_than_the_one_on_the_newest_place():
    still = _still()
    name, kind, frames, truth, views = bench._render_scene(("noise", still, "vibe", 1.0, 1))
    aim = (truth[0][0] / scenes.W, truth[0][1] / scenes.H)
    out = {}
    for way in ("tmpl", "steady"):
        places, ready, lost, _ = bench.run_tracker(way, frames, aim, None)
        shown = bench.display(way, places, ready, lost, len(frames))
        out[way] = bench.shake(shown, views)
    assert out["steady"]["shake"] < out["tmpl"]["shake"] / 2, out
    assert out["steady"]["roll"] < out["tmpl"]["roll"] / 2, out


def test_a_moving_scene_paints_the_object_where_the_truth_says():
    # «Супровід об'єкта» (owner 2026-12-25): the truth of a MOVING scene is the object's middle, and it moves over
    # the ground while the ground's own point stays behind
    still = _still()
    target = (320.0, 180.0)
    motion, mover, centre = scenes.moving_scene(still, "m-mid", target, seed=3)
    x0, y0, _ = mover.at(0.0)
    x1, y1, _ = mover.at(3.0)
    assert np.hypot(x1 - x0, y1 - y0) > 20, "it drives"
    with_it, view = scenes.render(still, centre(3.0), motion, 3.0, np.random.default_rng(1), mover=mover)
    bare, _ = scenes.render(still, centre(3.0), motion, 3.0, np.random.default_rng(1))
    changed = np.abs(with_it.astype(float) - bare.astype(float)).max(2) > 25
    assert changed.any(), "the object is in the picture"
    ys, xs = np.nonzero(changed)
    px, py = scenes.project((x1, y1), view)
    assert abs(xs.mean() - px) < 6 and abs(ys.mean() - py) < 6, (xs.mean(), ys.mean(), px, py)


def test_every_moving_kind_makes_a_scene_and_hidden_ones_hide():
    still = _still()
    for kind in bench.MOVING_KINDS:
        motion, mover, centre = scenes.moving_scene(still, kind, (320.0, 180.0), seed=1)
        assert len(centre(1.0)) == 2 and len(mover.at(1.0)) == 3, kind
    _, mover, _ = scenes.moving_scene(still, "m-hide", (320.0, 180.0), seed=1)
    seen = [mover.seen(t / 10) for t in range(60)]
    assert any(seen) and not all(seen)


def test_the_view_at_the_cameras_own_width_shows_the_same_scene_with_more_pixels():
    # --width 1280: a pedestrian and a small object are measured as the camera shows them (owner 2026-12-25)
    still = np.ascontiguousarray(np.kron(_still(), np.ones((2, 2, 1))), dtype=np.float32)
    target = (640.0, 360.0)
    try:
        pictures = {}
        for width in (640, 1280):
            scenes.set_view(width)
            assert (scenes.W, scenes.H) == (width, width * 9 // 16)
            motion, mover, centre = scenes.moving_scene(still, "m-mid", target, seed=3)
            frame, view = scenes.render(still, centre(2.0), motion, 2.0, np.random.default_rng(1), mover=mover)
            assert frame.shape[:2] == (scenes.H, scenes.W)
            x, y = scenes.project(mover.at(2.0)[:2], view)
            pictures[width] = (frame.astype(float).mean(2), x / width, y / scenes.H)
        (small, sx, sy), (big, bx, by) = pictures[640], pictures[1280]
        assert abs(sx - bx) < 0.01 and abs(sy - by) < 0.01, "the object is at the same place of the picture"
        halved = big.reshape(360, 2, 640, 2).mean((1, 3))
        assert np.abs(halved - small).mean() < 6, "the same picture, twice the pixels"
    finally:
        scenes.set_view(640)


def test_a_person_is_an_upright_figure_whose_picture_changes_with_every_step():
    still = _still()
    motion, mover, centre = scenes.moving_scene(still, "m-person-near", (320.0, 180.0), seed=1)
    assert mover.person
    x0, y0, _ = mover.at(0.0)
    x1, y1, _ = mover.at(4.0)
    assert 0.5 < np.hypot(x1 - x0, y1 - y0) / mover.length / 4 < 1.5, "it walks about its own height a second"
    one, two = mover._person(0.5, 1.0), mover._person(0.5 + np.pi / 2, 1.0)
    assert any(
        np.abs(np.asarray(a, float) - np.asarray(b, float)).max() > 0 for a, b in zip(one, two)
    ), "its legs swing"


def test_hit_counts_the_mark_on_the_object_itself():
    # a big object: the mark 4 % of the width off its middle is still on it (size 10 %), on a small one it is not
    truth = [(scenes.W / 2, scenes.H / 2)] * 20
    shown = [(k, (0.54, 0.5), False) for k in range(20)]
    assert bench.metrics(shown, truth, 0.10)["hit"] == 100.0
    assert bench.metrics(shown, truth, 0.01)["hit"] == 0.0


def test_the_real_clips_list_is_whole():
    # every clip names its author, licence and page (CC BY needs them), every segment starts with the click
    import json

    spec = json.loads((bench.HERE / "real_clips.json").read_text(encoding="utf-8"))
    assert spec["clips"]
    for clip in spec["clips"]:
        for key in ("file", "title", "author", "licence", "page", "url"):
            assert clip.get(key), (clip.get("file"), key)
        for seg in clip["segments"]:
            times = [p[0] for p in seg["points"]]
            assert times[0] == 0.0 and times == sorted(times) and len(times) >= 4, seg["name"]
            assert 0 < seg["size"] < 0.5 and all(0 <= p[1] <= 100 and 0 <= p[2] <= 100 for p in seg["points"])


# The clicked thing GOES and another thing moves beside it (movers.py; the review of PR #987, 2026-12-28): a vehicle
# overtaking the followed one took the mark away, only with the judge of motion on, and nothing said «lost» (the first
# four ended 46–146 px off). The judge may help, never give away a mark that holds without it.
@pytest.mark.parametrize(
    "case",
    [
        (2, 3.0, 235.0, 5.0, 60.0, 0.6, 0),  # overtaken right along its own way (a 640-px frame)
        (2, 3.0, 235.0, 4.0, 235.0, 0.6, 3),  # … by a thing as bright as itself, the camera panning
        (2, 3.0, 235.0, 5.0, 60.0, 0.6, 5),  # another comes towards it and passes beside
        (4, 2.25, 235.0, 4.5, 60.0, 0.3, 0),  # a 9-px thing of a 1280-px frame, overtaken
        (2, 2.0, 235.0, 4.0, 60.0, 0.3, 6),  # its way crossed (without the judge of motion this one is lost)
        (2, 3.0, 235.0, 5.0, 60.0, 0.6, 7),  # another rides beside it for a while
    ],
)
def test_a_thing_moving_beside_the_followed_one_never_takes_the_mark(case):
    from target_bench import movers

    row = movers.track(case)
    assert row["judge"]["before"] < 2.0, row  # (it was followed before the other one came)
    assert row["judge"]["held"], row


# The scene the judge of motion once made worse (the review of PR #987). The thing STANDS, the click comes 5 frames
# before a dark passer (4 px, 0.4 px a frame) is right over it: at the click the passer is 2 px from its middle, half
# over it already, and its motion looked like the clicked thing's own beginning to move — the mark went away with it
# (66 px off, nothing said «lost»). Now the mark ends 4.8 px off, with the judge (the frames before the click given
# or not) exactly as with the look alone. That is «held» by 0.2 px only (the limit is 5), so the test does not lean
# on that limit: the judge must end no farther off than the look alone does.
PASSER_AT_THE_CLICK = (3, 3, 4, 60.0, 0.4, 0.0, 5, 0, 0)

# A short guard of the reviewer's grid (early.py has all 394 scenes; the whole grid is the bench's, not the tests'):
# (pixels of the frame a working pixel, the thing's brightness, the scene as passers.cases() gives it)
EARLY = (
    (2, 235.0, PASSER_AT_THE_CLICK),
    (2, 235.0, (3, 4, 5, 60.0, 0.4, 0.0, 5, 0, 0)),  # a bigger passer
    (
        2,
        235.0,
        (7, 5, 5, 60.0, 0.4, 0.8, 5, 0, 0),
    ),  # another ground (67 px off when the judge had seen nothing before the click)
    (4, 235.0, (3, 3, 4, 60.0, 0.4, 0.0, 5, 0, 0)),  # a 1280-px frame (66 px off then)
    (2, 235.0, (5, 5, 5, 60.0, 0.8, 0.0, 25, 0, 0)),  # the passer arrives 25 frames after a click with no history
)


@pytest.mark.parametrize("k,thing,case", EARLY)
def test_a_passer_at_a_standing_thing_right_after_the_click_never_takes_the_mark(k, thing, case):
    # with the frames before the click (the station) and without them (the video's first moment, after a pause or a
    # change of camera): the judge of motion never ends farther from the thing than the look alone, unless it says
    # «lost» — and where the look alone holds the mark, so does it
    from target_bench import passers

    row = passers.track(case, k, thing, ("judge", "blind", "no judge"))
    alone = row["no judge"]
    for way in ("judge", "blind"):
        got = row[way]
        assert got["lost"] or got["end"] <= alone["end"] + 1.0, (way, row)
        if alone["held"]:
            assert got["held"], (way, row)


def test_the_same_passer_a_little_quicker_is_held():
    from target_bench import passers

    row = passers.track((3, 3, 4, 60.0, 1.2, 0.0, 5, 0, 0))
    assert row["judge"]["held"], row


# «It stood at the click and then drove off» (stood.py; the review of PR #987). The class itself shows on real
# grounds only (stood.py --stills …: the bench's, not the tests'); the made-up grounds guard what they can.
def test_the_stood_grid_keeps_the_54_scenes_the_class_was_found_on():
    from target_bench import stood

    grid = list(stood.cases(("fox", "forest", "city")))
    found = [case for case in grid if stood.first(case)]
    assert len(grid) == 162 and len(set(grid)) == 162 and len(found) == 54
    assert {case[3] for case in found} == {0.08, 0.2, 0.5} and {case[2] for case in found} == {2, 4, 6}
    for scene in ((1280, "city", 4, 0.5, 0.5, "hover"), (640, "forest", 6, 0.5, 0.5, "hover")):
        assert scene in found  # (two of the three the mark stayed behind in)
    assert (1280, "forest", 4, 0.5, 0.5, "hover") in found  # (the one worse than with no judge of motion)


def test_a_vehicle_that_stood_at_the_click_and_drove_off_is_followed():
    from target_bench import stood

    row = stood.track((640, "field", 4, 0.5, 0.5, "hover"), ("judge", "no judge"))
    assert row["judge"]["held"] and row["judge"]["hit"] >= 95.0, row
    assert not stood.worse(row), row


# One scene a cell is a lot there: a small thing, the camera trembling — a pixel of the click decides (stood.py
# --near --clicks N). The meter itself: its cells, the mean over the clicks, what it names.
def test_the_near_grid_is_the_cells_one_scene_says_little_about():
    from target_bench import stood

    grid = list(stood.near(("fox", "forest")))
    assert len(grid) == 96 and len(set(grid)) == 96
    assert {case[5] for case in grid} == {"vibe"} and {case[2] for case in grid} == {3, 4, 5, 6}
    assert sum(case[0] == 640 for case in grid) == 48
    assert len(set(stood.CLICKS)) == 9 and stood.CLICKS[0] == (0, 0)
    assert max(max(abs(dx), abs(dy)) for dx, dy in stood.CLICKS) == 1  # (a frame pixel aside, not more)


def test_a_scene_clicked_a_pixel_aside_gives_the_mean_and_every_click():
    from target_bench import stood

    case = (640, "field", 4, 0.5, 0.5, "vibe")
    one = stood.track(case, ("no judge",))["no judge"]
    three = stood.track(case, ("no judge",), clicks=3)["no judge"]
    assert "each" not in one and len(three["each"]) == 3
    assert three["each"][0] == one["hit"]  # (the first click is the scene's own)
    assert abs(three["hit"] - sum(three["each"]) / 3) < 1e-9


def test_the_near_table_names_a_cell_only_beyond_what_chance_does():
    from target_bench import stood

    def row(px, judge, blind, bare):
        ways = {"judge": judge, "blind": blind, "no judge": bare}
        return {
            "case": [640, "fox", px, 0.2, 0.5, "vibe"],
            **{way: {"hit": hit, "each": [hit]} for way, hit in ways.items()},
        }

    text = stood.near_table([row(4, 80.0, 95.0, 90.0), row(5, 79.0, 60.0, 90.0)]).splitlines()
    assert "BELOW" not in text[0]  # (ten points below: what five clicks wander by themselves)
    assert text[1].count("BELOW") == 2
    assert "mean of 2 cells: judge 79.5, blind 77.5, no judge 90.0" in text[2]
    assert text[3].endswith("judge 1, blind 1")
