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


def test_low_frame_rates_are_scored_both_ways_and_kept_out_of_the_usual_tables():
    jobs = [(kbps, fps, opts) for kbps in (500,) for fps in (10, 30) for opts in ({}, {"score": "frames"})]
    rows = [{**bench.BASE, **o, "scene": "a", "refFps": 60, "kbps": k, "size": "1280x720", "fps": f,
             "vmaf": 80, "motionVmaf": 70 - (10 if f == 10 and not o else 0), "motionP5": 60, "worstSecond": 60}
            for k, f, o in jobs]  # fmt: skip
    assert set(bench.table(rows, bench.BASE, 60)) == {(500, "1280x720", 30)}, "10 fps stays in its own table"
    assert bench.table(rows, {**bench.BASE, "score": "frames"}, 60, bench.LOW_FRAME_RATES)[(500, "1280x720", 10)]
    text = "\n".join(bench.low_fps_section(rows, 60))
    assert "| 0.5 | 10 | 100 | 70.0 (60.0) |" in text and "15% ширини" in text


def test_the_blur_once_a_second_and_the_full_frames_size():
    """Owner, 2026-12-07: the 1 Hz stutter is a dip at one place in every second; the full frame's size."""
    steady = [90.0] * 120
    blurred = [60.0 if i % 60 in (0, 1) else 90.0 for i in range(120)]
    assert bench.periodic_dip(steady, 60) == 0.0
    assert bench.periodic_dip(blurred, 60) == 29.0
    assert bench.key_to_mean([30, 10, 10, 10, 2, 10, 10, 10], 4) == 0.2, "a starved full frame (the first is skipped)"
    assert "ipratio=0.25" in bench.x265_params(4096, 60, {**bench.BASE, **bench.KEYFRAME_RUNS["starved"]})
    refresh = bench.x265_params(4096, 60, {**bench.BASE, **bench.KEYFRAME_RUNS["refresh"]})
    assert "intra-refresh=1" in refresh and "keyint=24" in refresh
