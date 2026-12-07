"""The zone follows the ground the pilot right-clicked (zone_tracker.py) on made-up moving ground."""

import os
import time

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import zone_tracker as zt  # noqa: E402

W, H = zt.WORK_WIDTH, 180


def _ground(seed=1, size=1200):
    """A big made-up field: blobs of every size, like fields, roads and bushes from above."""
    rng = np.random.default_rng(seed)
    img = np.zeros((size, size))
    for scale, weight in ((64, 60.0), (16, 40.0), (4, 25.0)):
        small = rng.random((size // scale + 2, size // scale + 2))
        big = np.kron(small, np.ones((scale, scale)))[:size, :size]
        # soften the blocks so the ground has no hard grid
        for _ in range(2):
            big = (big + np.roll(big, 1, 0) + np.roll(big, -1, 0) + np.roll(big, 1, 1) + np.roll(big, -1, 1)) / 5
        img += weight * big
    return img / img.max() * 220 + 15


def _view(ground, cx, cy, angle=0.0, scale=1.0, noise=0.0, rng=None):
    """What the camera sees: a W×H window of the ground around (cx, cy), turned and zoomed."""
    ys, xs = np.mgrid[0:H, 0:W].astype(float)
    xs, ys = (xs - W / 2) / scale, (ys - H / 2) / scale
    c, s = np.cos(angle), np.sin(angle)
    gx = np.clip(cx + c * xs - s * ys, 0, ground.shape[1] - 2)
    gy = np.clip(cy + s * xs + c * ys, 0, ground.shape[0] - 2)
    x0, y0 = gx.astype(int), gy.astype(int)
    fx, fy = gx - x0, gy - y0
    out = (
        ground[y0, x0] * (1 - fx) * (1 - fy)
        + ground[y0, x0 + 1] * fx * (1 - fy)
        + ground[y0 + 1, x0] * (1 - fx) * fy
        + ground[y0 + 1, x0 + 1] * fx * fy
    )
    if noise and rng is not None:
        out = out + rng.normal(0, noise, out.shape)
    return np.clip(out, 0, 255).astype(np.float32)


def _where(gx, gy, cx, cy, angle=0.0, scale=1.0):
    """Where a ground point lies in the view (fractions)."""
    dx, dy = gx - cx, gy - cy
    c, s = np.cos(-angle), np.sin(-angle)
    vx, vy = (c * dx - s * dy) * scale, (s * dx + c * dy) * scale
    return (vx + W / 2) / W, (vy + H / 2) / H


def _fly(steps, start=(600, 600), velocity=(3.0, 1.5), spin=0.0, zoom=0.0, noise=0.0, click=(0.5, 0.5)):
    """Flies over the ground; returns the error (working pixels) between the zone and the clicked ground."""
    ground = _ground()
    rng = np.random.default_rng(7)
    tracker = zt.ZoneTracker()
    cx, cy = start
    frame = _view(ground, cx, cy)
    # the ground point under the click
    gx, gy = cx + (click[0] - 0.5) * W, cy + (click[1] - 0.5) * H
    tracker.aim(*click)
    tracker.update(frame)
    errors = []
    for i in range(1, steps + 1):
        cx, cy = start[0] + velocity[0] * i, start[1] + velocity[1] * i
        angle, scale = spin * i, 1.0 + zoom * i
        pos = tracker.update(_view(ground, cx, cy, angle, scale, noise, rng))
        truth = _where(gx, gy, cx, cy, angle, scale)
        errors.append(np.hypot((pos[0] - truth[0]) * W, (pos[1] - truth[1]) * H))
    return tracker, errors


def test_follows_ground_moving_under_the_drone():
    tracker, errors = _fly(80, velocity=(-2.0, -0.5), click=(0.3, 0.6))
    assert not tracker.lost
    # the zone ends on the clicked ground (smoothed, yet moved along with it: no lag)
    assert errors[-1] < 3, errors[-5:]
    # a still zone would be 165 px away by now
    assert max(errors) < 5


def test_follows_through_a_slow_turn_and_a_descent():
    tracker, errors = _fly(45, velocity=(2.0, -1.0), spin=0.004, zoom=0.003, noise=4.0, click=(0.55, 0.45))
    assert not tracker.lost
    assert errors[-1] < 8, errors[-5:]


def test_point_out_of_the_frame_is_lost_and_the_zone_stands_still():
    # flies away quickly to the right: the clicked ground leaves the frame on the left
    tracker, errors = _fly(60, velocity=(5.0, 0.0), click=(0.25, 0.5))
    assert tracker.lost
    still = tracker.position
    assert still[0] < 0.2  # the last good spot, near the left edge
    tracker.update(_view(_ground(), 900, 600))
    assert tracker.position == still


def test_lost_target_is_found_again_when_it_comes_back():
    ground = _ground()
    tracker = zt.ZoneTracker()
    tracker.aim(0.5, 0.5)
    tracker.update(_view(ground, 600, 600))
    for _ in range(6):  # another place altogether (the camera looked away)
        tracker.update(_view(ground, 300, 300))
    assert tracker.lost
    for _ in range(zt.FIND_EVERY + 1):
        tracker.update(_view(ground, 610, 600))
    assert not tracker.lost
    x, _ = tracker.position
    assert abs(x * W - (W / 2 - 10)) < 3


def test_nothing_to_follow_on_plain_ground():
    tracker = zt.ZoneTracker()
    tracker.aim(0.5, 0.5)
    tracker.update(np.full((H, W), 120, np.float32))
    assert tracker.lost and not tracker.following
    assert tracker.position == (0.5, 0.5)


def test_a_new_click_aims_anew():
    ground = _ground()
    tracker = zt.ZoneTracker()
    tracker.aim(0.5, 0.5)
    tracker.update(_view(ground, 600, 600))
    tracker.aim(0.2, 0.3)
    assert tracker.update(_view(ground, 600, 600)) == (0.2, 0.3)
    assert tracker.following and not tracker.lost


def test_fast_enough_for_every_frame():
    ground = _ground()
    tracker = zt.ZoneTracker()
    tracker.aim(0.5, 0.5)
    frames = [_view(ground, 600 + 3 * i, 600) for i in range(60)]
    tracker.update(frames[0])
    t0 = time.perf_counter()
    for f in frames[1:]:
        tracker.update(f)
    per_frame = (time.perf_counter() - t0) / (len(frames) - 1)
    assert per_frame < 0.004, per_frame  # a few milliseconds even on a slow CI machine


def test_gray_of_a_decoded_frame():
    av = pytest.importorskip("av")
    frame = av.VideoFrame.from_ndarray(np.tile((np.arange(1280) // 5).astype(np.uint8), (720, 1)), format="gray")
    frame = frame.reformat(format="yuv420p")
    gray = zt.gray_of(frame)
    assert gray.shape == (180, zt.WORK_WIDTH)
    assert gray[90, 0] < 10 and gray[90, -1] > 240


def test_runtime_follows_off_the_gui_thread(qapp):
    runtime = zt.ZoneTrackerRuntime()
    ground = _ground()
    try:
        runtime.set_active(True, 0.5, 0.5)
        runtime.offer_gray(_view(ground, 600, 600))
        _wait(qapp, lambda: runtime.following)
        for i in range(1, 30):
            runtime.offer_gray(_view(ground, 600 + 2 * i, 600))
            _wait(qapp, lambda: False, 0.02)
        _wait(qapp, lambda: runtime.x < 0.45)
        assert runtime.following and not runtime.lost
        runtime.set_active(False)
        assert not runtime.following
    finally:
        runtime.shutdown()


def _wait(app, done, timeout=2.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        app.processEvents()
        if done():
            return
        time.sleep(0.005)


@pytest.fixture
def qapp():
    from PySide6.QtCore import QCoreApplication

    return QCoreApplication.instance() or QCoreApplication([])
