"""The video bench's arithmetic without FFmpeg: the camera-like encoder settings, the motion figures, the tables."""

from __future__ import annotations

from video_bench import bench, stutter


def test_the_encoder_is_set_like_the_camera_cbr_small_buffer_no_b_frames():
    params = bench.x265_params(1000, 30, {**bench.BASE, "gop": 0.5, "vbv": 0.2})
    assert "vbv-maxrate=1000" in params and "vbv-bufsize=200" in params and "bframes=0" in params
    assert "keyint=15" in params and "intra-refresh" not in params
    assert "intra-refresh=1" in bench.x265_params(1000, 60, {**bench.BASE, "refresh": True})


def test_the_motion_figures_take_the_fastest_quarter_and_the_worst_second():
    frames = [(90.0, 1.0)] * 90 + [(40.0, 20.0)] * 30  # the fast part is the bad part
    out = bench.summarize(frames, 30)
    assert out["motionVmaf"] == 40.0 and out["motionP5"] == 40.0
    assert out["worstSecond"] == 40.0 and out["vmaf"] == 77.5


def test_best_choices_rank_by_the_picture_in_motion_per_footage_frame_rate():
    rows = []
    for size, fps, motion in (("640x360", 30, 50), ("1280x720", 30, 60), ("1280x720", 60, 70)):
        rows.append({**bench.BASE, "scene": "a", "refFps": 60, "kbps": 1000, "size": size, "fps": fps,
                     "vmaf": motion, "motionVmaf": motion, "motionP5": motion - 5, "worstSecond": motion})  # fmt: skip
    rows.append({**rows[0], "scene": "b", "refFps": 30, "motionVmaf": 99, "motionP5": 99})
    assert bench.best_choices(rows, bench.BASE, 60)[1000][0] == ("1280x720", 60)
    assert bench.best_choices(rows, bench.BASE, 30)[1000] == [("640x360", 30)]
    assert bench.test_id("a", 1000, "640x360", 30, {**bench.BASE, "gop": 2.0}) == "a_1000k_640x360_30_gop2.0"


def test_stutter_counts_a_frame_held_one_refresh_too_long_as_a_jerk():
    even = [i / 30 for i in range(300)]
    assert stutter.figures(even, even)["jerksPct"] == 0
    shaky = [t + (0.012 if i % 10 == 0 else 0) for i, t in enumerate(even)]
    out = stutter.figures(shaky, even)
    assert out["screenJerksPct"] > 5 and out["maxOffMs"] >= 11.9
