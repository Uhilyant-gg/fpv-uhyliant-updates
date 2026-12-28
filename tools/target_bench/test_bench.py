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


# KNOWN WEAKNESS (xfail, strict), the one scene of passers.py the judge of motion makes worse. The thing STANDS, the
# click comes 5 frames before a dark passer (4 px, 0.4 px a frame) is right over it: at the click the passer is 2 px
# from its middle, half over it already. The wide look (object_tracker.Strangers) needs some 24 frames to know a thing
# that comes for a stranger; till then the motion at the place of the click looks like the object's own beginning to
# move, and the mark goes away with the passer (66 px off at the end, nothing says «lost»; 4.8 px with the judge off).
# Four cures were tried; each broke a small moving object in a shake (m-small-shake 73 → 15 %), see
# docs/notes/video-target.md. The same passer 1.2 px a frame is held.
PASSER_AT_THE_CLICK = (3, 3, 4, 60.0, 0.4, 0.0, 5, 0, 0)


@pytest.mark.xfail(strict=True, reason="a passer half over the standing thing at the click: taken for its own motion")
def test_a_passer_half_over_the_thing_at_the_click_never_takes_the_mark():
    from target_bench import passers

    row = passers.track(PASSER_AT_THE_CLICK)
    assert row["no judge"]["held"], row  # (the look alone keeps this mark)
    assert row["judge"]["held"], row


def test_the_same_passer_a_little_quicker_is_held():
    from target_bench import passers

    row = passers.track((3, 3, 4, 60.0, 1.2, 0.0, 5, 0, 0))
    assert row["judge"]["held"], row


# «Супровід об'єкта» on a second camera (second_camera.py; owner 2026-12-28): the pictures of a thermal camera — gray,
# little texture, hot spots — 640x512 and smaller, down to 5 frames a second (speeds are given a SECOND).
def test_the_second_cameras_pictures_are_what_the_grid_says():
    from target_bench import second_camera

    frames, truth = second_camera.scene((384, 288, 5, 25.0, 0, 0))
    assert len(frames) == 30 and frames[0].shape == (288, 384) and frames[0].dtype == np.uint8
    assert float(np.std(frames[0])) < 40, "gray, little texture"
    x, y = truth[0][0] * 384, truth[0][1] * 288
    assert frames[0][int(y), int(x)] > float(np.median(frames[0])) + 60, "the clicked thing is hot"
    # 25 px of a 640-px frame a second: 5 px a frame at 5 frames a second (the camera's own sway aside)
    way = (truth[-1][0] - truth[0][0]) * 640
    assert abs(way - 25.0 * 29 / 5) < 12, way
    assert len(list(second_camera.cases())) == 3 * 3 * 3 * 3 * 6


@pytest.mark.parametrize(
    "case",
    [
        (640, 512, 5, 25.0, 0, 0),  # a hot thing going slowly, 5 frames a second
        (256, 192, 5, 70.0, 2, 0),  # a faint one going fast on the smallest camera: 7 working px a frame
        (384, 288, 10, 70.0, 1, 0),
        (256, 192, 5, 0.0, 2, 3),  # a standing faint one, hidden for a second: taken back
    ],
)
def test_a_thing_on_the_second_camera_is_held_at_few_frames_a_second(case):
    from target_bench import second_camera

    row = second_camera.track(case)
    assert row["held"], row


# KNOWN WEAKNESS (xfail, strict): a thing that GOES and is hidden for a second (under a roof). The mark stays where it
# vanished and the station never says «шукаю»: 19 of the 54 such scenes of the grid, at 25 frames a second as often as
# at 5 (not the few frames: the same tracker as on the main camera).
@pytest.mark.xfail(strict=True, reason="a going thing hidden for a second: the mark stays behind, nothing says «lost»")
def test_a_going_thing_hidden_for_a_second_is_taken_back():
    from target_bench import second_camera

    row = second_camera.track((640, 512, 5, 70.0, 1, 3))
    assert row["held"] or row["lost"], row
