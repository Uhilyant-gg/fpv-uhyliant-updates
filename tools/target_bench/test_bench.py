"""The target-lock replay bench's arithmetic on a small made-up flight (no clips, no learned tracker)."""

from __future__ import annotations

import numpy as np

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
