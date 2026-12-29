"""The zone follows the ground the pilot clicked (zone_tracker.py) on made-up moving ground."""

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


def _hover(shake, steps=150, seed=3, ground=None, noise=3.0):
    """The drone hangs on one spot: the picture sways by up to `shake` working px every frame, the camera adds grain.
    Returns, frame by frame (working px): where the zone stands and how far the clicked ground is from it."""
    ground = _ground() if ground is None else ground
    rng = np.random.default_rng(seed)
    tracker = zt.ZoneTracker()
    tracker.aim(0.5, 0.5)
    tracker.update(_view(ground, 600, 600))
    places, misses = [], []
    for _ in range(steps):
        cx, cy = 600 + rng.uniform(-shake, shake), 600 + rng.uniform(-shake, shake)
        pos = tracker.update(_view(ground, cx, cy, noise=noise, rng=rng))
        truth = _where(600, 600, cx, cy)
        places.append((pos[0] * W, pos[1] * H))
        misses.append(((pos[0] - truth[0]) * W, (pos[1] - truth[1]) * H))
    return tracker, np.array(places), np.array(misses)


def test_hovering_zone_picture_stands_while_the_drone_sways():
    # owner, 2026-12-08: «при зависанні потрібно прибрати тряску зображення в вікні призумлювання». His recording:
    # the hanging drone sways, the zone must follow the ground exactly so its picture stands
    tracker, _, misses = _hover(2.0)
    assert not tracker.lost
    settled = misses[10:]
    jerk = np.abs(np.diff(settled, axis=0))
    assert jerk.max() < 0.3, jerk.max()  # what moves inside the zone from frame to frame
    assert np.abs(settled).max() < 0.3, np.abs(settled).max()


def test_zone_stands_on_a_still_grainy_picture():
    # a still drone, a lot of grain: the match's own error never moves the zone
    tracker, places, _ = _hover(0.0, noise=12.0)
    steps = np.abs(np.diff(places[10:], axis=0))
    assert steps.max() < 0.3, steps.max()
    assert np.ptp(places[10:], axis=0).max() < 0.3


def test_zone_does_not_slide_along_an_edge_while_hovering():
    # the owner's recording: a long bright edge in the zone, the zone slid along it by tens of pixels
    ys, xs = np.mgrid[0:1200, 0:1200].astype(float)
    rng = np.random.default_rng(5)
    edge = np.where(ys + 0.15 * xs > 690, 200.0, 70.0) + rng.normal(0, 6, (1200, 1200))  # a slanted edge, grainy
    for _ in range(2):
        edge = (edge + np.roll(edge, 1, 0) + np.roll(edge, -1, 0) + np.roll(edge, 1, 1) + np.roll(edge, -1, 1)) / 5
    tracker, places, misses = _hover(1.0, steps=200, ground=edge, noise=4.0)
    across = np.array([0.15, 1.0]) / np.hypot(0.15, 1.0)
    along = np.array([1.0, -0.15]) / np.hypot(1.0, 0.15)
    settled = misses[10:]
    # across the edge the zone follows the sway as exactly as a grainy soft edge can be matched (≈0.1 px)
    assert (settled @ across).std() < 0.25 and np.abs(settled @ across).max() < 1.0
    assert np.ptp(places[10:] @ along) < 1.0  # along it, where nothing tells, it stands (was: slid by tens of px)


def test_zone_keeps_up_with_fast_motion():
    # 20 working px a frame (a quick sideways move): the zone is never more than one frame behind
    ground = _ground()
    tracker = zt.ZoneTracker()
    tracker.aim(0.85, 0.5)
    tracker.update(_view(ground, 600, 600))
    gx = 600 + 0.35 * W
    for i in range(1, 12):
        cx = 600 + 20.0 * i
        pos = tracker.update(_view(ground, cx, 600))
        truth = _where(gx, 600, cx, 600)
        assert not tracker.lost, i
        assert abs(pos[0] - truth[0]) * W <= 20.0, (i, (pos[0] - truth[0]) * W)
        if i >= 3:
            assert abs(pos[0] - truth[0]) * W < 2.0, (i, (pos[0] - truth[0]) * W)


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
    """The process's own time, the best of three passes: the clock on the wall measures the PC (the other tests running
    beside this one), not the tracker."""
    ground = _ground()
    frames = [_view(ground, 600 + 3 * i, 600) for i in range(60)]
    passes = []
    for _ in range(3):
        tracker = zt.ZoneTracker()
        tracker.aim(0.5, 0.5)
        tracker.update(frames[0])
        t0 = time.process_time()
        for f in frames[1:]:
            tracker.update(f)
        passes.append((time.process_time() - t0) / (len(frames) - 1))
    assert min(passes) < 0.004, passes  # a few milliseconds even on a slow CI machine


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


def test_zone_moves_with_the_very_frame_it_shows(qapp):
    # the zone's picture is frame N of the main video: its place must be the one found in frame N, not in the frame
    # decoded after it (a sway of 10 px a frame at the zone's zoom = a jerk of the whole picture)
    runtime = zt.ZoneTrackerRuntime()
    ground = _ground()
    try:
        runtime.set_active(True, 0.5, 0.5)
        runtime.offer_gray(_view(ground, 600, 600), 0)
        _wait(qapp, lambda: runtime.following)
        runtime.showFrame(0)
        start = runtime.x
        # two frames decoded (the ground slides 10 px a frame), the screen still shows the first
        runtime.offer_gray(_view(ground, 590, 600), 33_000)
        _wait(qapp, lambda: False, 0.1)
        runtime.offer_gray(_view(ground, 580, 600), 66_000)
        _wait(qapp, lambda: False, 0.1)
        assert runtime.x == pytest.approx(start), "the zone waits for its frame"
        runtime.showFrame(33_000)
        assert (runtime.x - start) * W == pytest.approx(10, abs=0.5)
        runtime.showFrame(66_000)
        assert (runtime.x - start) * W == pytest.approx(20, abs=0.5)
        # a frame shown before its place is found: the zone moves the moment it is found
        runtime.showFrame(99_000)
        runtime.offer_gray(_view(ground, 570, 600), 99_000)
        _wait(qapp, lambda: (runtime.x - start) * W > 29)
        assert (runtime.x - start) * W == pytest.approx(30, abs=0.5)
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


def test_closing_the_zone_mid_frame_never_kills_the_tracker(qapp, monkeypatch):
    # 2.1.1 drone tests (17:25): the zone window closed while the tracker thread was learning the patch's new look;
    # the GUI thread reset the tracker under it (float * None) and the zone never followed again that session
    import threading

    errors = []
    monkeypatch.setattr(threading, "excepthook", lambda args: errors.append(args.exc_value))
    inside, go_on = threading.Event(), threading.Event()
    real = zt._patch_sub

    def slow_patch(*args):
        if threading.current_thread().name == "zone-tracker" and not go_on.is_set():
            inside.set()
            go_on.wait(2.0)
        return real(*args)

    monkeypatch.setattr(zt, "_patch_sub", slow_patch)
    runtime = zt.ZoneTrackerRuntime()
    ground = _ground()
    try:
        runtime.set_active(True, 0.5, 0.5)
        runtime.offer_gray(_view(ground, 600, 600))
        _wait(qapp, lambda: runtime.following)
        runtime.offer_gray(_view(ground, 602, 600))
        assert inside.wait(2.0), "the tracker learns the new look of a sure frame"
        runtime.set_active(False)  # the pilot closes the zone right then
        go_on.set()
        _wait(qapp, lambda: False, 0.2)
        assert not errors
        assert runtime._thread.is_alive()
        assert not runtime.following, "a frame begun before the close does not bring the zone back"
        runtime.set_active(True, 0.5, 0.5)
        runtime.offer_gray(_view(ground, 600, 600))
        _wait(qapp, lambda: runtime.following)
        assert runtime.following
    finally:
        go_on.set()
        runtime.shutdown()


def test_one_bad_frame_never_stops_the_tracker(qapp, monkeypatch):
    import sys

    reported = []
    monkeypatch.setattr(sys, "excepthook", lambda *exc: reported.append(exc[1]))
    runtime = zt.ZoneTrackerRuntime()
    ground = _ground()
    real = runtime._tracker.update
    bad = {"left": 3}

    def update(frame, luma=None, before=None):
        if bad["left"]:
            bad["left"] -= 1
            raise ValueError("a bad frame")
        return real(frame, luma, before)

    runtime._tracker.update = update
    try:
        runtime.set_active(True, 0.5, 0.5)
        for i in range(4):
            runtime.offer_gray(_view(ground, 600 + i, 600))
            _wait(qapp, lambda: False, 0.05)
        _wait(qapp, lambda: runtime.following)
        assert runtime.following
        assert runtime._thread.is_alive()
        assert len(reported) == 1, "written once, not at every frame"
    finally:
        runtime.shutdown()


def test_never_found_inside_the_cameras_own_zone_window():
    """The camera lays its zone window into the frame (camera_zone, owner 2026-12-10): the same ground enlarged.
    The patch is never taken from inside it, even when the ground itself is there."""
    ground = _ground()
    tracker = zt.ZoneTracker()
    tracker.aim(0.5, 0.5)
    tracker.update(_view(ground, 600, 600))
    for _ in range(6):
        tracker.update(_view(ground, 300, 300))
    assert tracker.lost
    tracker.mask = (0.35, 0.35, 0.65, 0.65)  # the window lies where the ground comes back
    for _ in range(zt.FIND_EVERY * 3):
        tracker.update(_view(ground, 610, 600))
    assert tracker.lost
    tracker.mask = None
    for _ in range(zt.FIND_EVERY + 1):
        tracker.update(_view(ground, 610, 600))
    assert not tracker.lost


def test_target_passing_under_the_cameras_window_goes_on_and_comes_out():
    """The camera's zone window stays where the pilot put it (owner 2026-12-10): the target may pass under it. There
    it is hidden, so the zone's middle goes on as it moved and is matched again once out (never lost meanwhile)."""
    ground = _ground()
    tracker = zt.ZoneTracker()
    tracker.mask = (0.45, 0.0, 0.6, 1.0)  # a strip across the target's way
    start = (600, 600)
    gx, gy = start[0] + (0.25 - 0.5) * W, start[1]
    tracker.aim(0.25, 0.5)
    tracker.update(_view(ground, *start))
    hidden = 0
    for i in range(1, 60):
        cx = start[0] - 3.0 * i  # the drone goes left: the ground (and the target) moves right in the frame
        pos = tracker.update(_view(ground, cx, start[1]))
        truth = _where(gx, gy, cx, start[1])
        if 0.45 <= truth[0] <= 0.6:
            hidden += 1
        assert not tracker.lost, i
        if truth[0] > 0.66:
            assert abs(pos[0] - truth[0]) * W < 6, (i, pos, truth)
    assert hidden > 10


def test_a_target_hidden_under_the_window_too_long_is_lost():
    ground = _ground()
    tracker = zt.ZoneTracker()
    tracker.aim(0.5, 0.5)
    tracker.update(_view(ground, 600, 600))
    tracker.update(_view(ground, 600, 600))
    tracker.mask = (0.3, 0.3, 0.7, 0.7)
    for _ in range(zt.COAST_MAX + 2):
        tracker.update(_view(ground, 600, 600))
    assert tracker.lost


def _with_window(frame, window, ground, cx, cy):
    """The camera lays its zone window into the frame (a corner): there the ground is covered by the enlarged zone."""
    x0, y0, x1, y1 = int(window[0] * W), int(window[1] * H), int(window[2] * W), int(window[3] * H)
    inside = _view(ground, cx, cy, scale=4.0)  # the zone: the same ground ×4 (worst case: the target itself)
    out = frame.copy()
    out[y0:y1, x0:x1] = inside[(H - (y1 - y0)) // 2 : (H + (y1 - y0)) // 2, (W - (x1 - x0)) // 2 : (W + (x1 - x0)) // 2]
    return out


def test_target_crossing_the_corner_window_coasts_and_is_found_on_the_other_side():
    """Owner 2.1.13: «ціль не тримається за вікном зони». The window in the bottom-right corner really covers the
    ground (the zone's own picture is there): the target runs diagonally under its inner corner and out above it.
    It must coast under the window (never lost, never matched inside it) and be followed again once out."""
    ground = _ground()
    window = (0.6, 0.55, 1.0, 1.0)
    tracker = zt.ZoneTracker()
    tracker.mask = window
    start = (600.0, 600.0)
    click = (0.5, 0.82)
    gx, gy = start[0] + (click[0] - 0.5) * W, start[1] + (click[1] - 0.5) * H
    step = (-1.2, 0.8)  # the drone moves: the target crosses the frame up and to the right
    frame = _with_window(_view(ground, *start), window, ground, *start)
    tracker.aim(*click)
    tracker.update(frame)
    hidden = out_errors = 0
    for i in range(1, 101):
        cx, cy = start[0] + step[0] * i, start[1] + step[1] * i
        pos = tracker.update(_with_window(_view(ground, cx, cy), window, ground, cx, cy))
        truth = _where(gx, gy, cx, cy)
        under = window[0] <= truth[0] <= window[2] and window[1] <= truth[1] <= window[3]
        hidden += under
        assert not tracker.lost, (i, truth)
        if not under and truth[1] < window[1] - 0.08:  # well out above the window: followed again
            out_errors += 1
            assert np.hypot((pos[0] - truth[0]) * W, (pos[1] - truth[1]) * H) < 6, (i, pos, truth)
    assert hidden > 10 and out_errors > 5


def _dark_room(size=1200):
    """The owner's recording of 2026-12-10: a dim wall of boxes in a dark room, lit by one lamp (a bright slope over
    the whole wall, far stronger than the boxes' own texture), a small printed logo on one box at (600, 600)."""
    wall = _ground(seed=4, size=size) / 255 * 30 + 10  # dim, low-contrast boxes
    ys, xs = np.mgrid[0:size, 0:size].astype(float)
    lamp = 1.0 + 4.0 * np.exp(-((xs - 760) ** 2 + (ys - 520) ** 2) / (2 * 140.0**2))
    wall = wall * lamp
    logo = np.zeros((size, size))
    logo[590:610, 588:612] = 35.0
    logo[596:604, 594:606] = -20.0  # a ring: something small to recognise
    return np.clip(wall + logo, 0, 255)


def _jolted(ground, cx, cy, step, exposure, rng):
    """A frame taken while the drone jerked by `step` (working px): smeared along it, its exposure changed."""
    n = max(1, int(round(np.hypot(*step))))
    frame = np.zeros((H, W))
    for k in range(n):  # the shutter stays open while the picture moves
        t = (k + 0.5) / n - 0.5
        frame += _view(ground, cx + step[0] * t, cy + step[1] * t)
    frame = frame / n * exposure + rng.normal(0, 2.0, (H, W))
    return np.clip(frame, 0, 255).astype(np.float32)


def test_holds_a_small_target_on_a_lamp_lit_wall_through_jolts():
    """Owner 2026-12-10 «ремонтуй захват правою кнопкою»: on a dark wall lit by a lamp the hand-held drone jerked, each
    smeared frame with another exposure. The zone stood where the target had been through every jerk (15–28 px off
    here; on his recording it then slid onto the plain lit wall: 14 % of the frames on the target). Now the target's
    surroundings carry the zone through the smeared frame and the patch finds it exactly again in the next one."""
    ground = _dark_room()
    rng = np.random.default_rng(11)
    tracker = zt.ZoneTracker()
    cx, cy = 600.0, 600.0
    tracker.aim(0.5, 0.5)
    tracker.update(_view(ground, cx, cy))
    calm, jolts = [], []
    for i in range(1, 121):
        if i % 12 == 0:  # a jerk: 12–30 px at once, smeared, brighter or darker
            angle = rng.uniform(0, 2 * np.pi)
            step = rng.uniform(12, 30) * np.array([np.cos(angle), np.sin(angle)])
            exposure = rng.choice([0.6, 1.6])
        else:  # the slow drift of a hand-held drone
            step = rng.uniform(-1.5, 1.5, 2)
            exposure = 1.0
        cx, cy = float(np.clip(cx + step[0], 560, 640)), float(np.clip(cy + step[1], 570, 630))
        pos = tracker.update(_jolted(ground, cx, cy, step, exposure, rng))
        truth = _where(600, 600, cx, cy)
        (jolts if i % 12 == 0 else calm).append(np.hypot((pos[0] - truth[0]) * W, (pos[1] - truth[1]) * H))
    assert not tracker.lost
    assert np.percentile(calm, 95) < 0.5, np.percentile(calm, 95)  # back on it exactly right after every jerk
    assert np.median(jolts) < 5.0 and max(jolts) < 10.0, jolts  # in the smeared frame itself: close (was 15–28 px)


def test_target_carried_out_of_the_frame_under_the_window_is_lost_not_held_at_the_edge():
    """2026-12-10 recording, 23–26 s: the target went under the camera's window and on out of the frame; the zone
    stood at the frame's edge above the window, marking nothing. Out of the frame = lost (searched for again)."""
    ground = _ground()
    window = (0.6, 0.55, 1.0, 1.0)
    tracker = zt.ZoneTracker()
    tracker.mask = window
    cx, cy = 600.0, 600.0
    tracker.aim(0.55, 0.6)
    tracker.update(_view(ground, cx, cy))
    gx, gy = cx + 0.05 * W, cy + 0.1 * H
    for i in range(1, 80):
        cx, cy = 600.0 - 2.0 * i, 600.0 - 1.0 * i  # the target goes right and down: under the window, then out
        pos = tracker.update(_with_window(_view(ground, cx, cy), window, ground, cx, cy))
        truth = _where(gx, gy, cx, cy)
        if truth[0] > 1.05:
            break
    assert truth[0] > 1.0
    assert tracker.lost, pos


# --- the zoom window takes the place of the frame on the screen (owner 2026-12-17 «картинка в області зуму ривчата») --
def test_places_by_the_frames_time():
    book = zt.Places()
    assert book.at(0.0) is None
    book.add(0.000, (0.50, 0.50))
    book.add(0.033, (0.52, 0.50))
    book.add(0.100, (0.56, 0.50))  # the tracker skipped the frame of 0.066
    assert book.at(0.033) == ((0.52, 0.50), False), "the frame's own place"
    x, _ = book.at(0.0665)[0]
    assert x == pytest.approx(0.54, abs=1e-3), "a skipped frame: between its neighbours"
    x, _ = book.at(0.120)[0]
    assert x == pytest.approx(0.56 + 0.04 * 0.020 / 0.067, abs=1e-3), "not found yet: goes on as it moved"
    x, _ = book.at(0.500)[0]
    assert x == pytest.approx(0.56 + 0.04 * zt.Places.AHEAD_S / 0.067, abs=1e-3), "never further than AHEAD_S"
    book.add(0.133, (0.57, 0.50), lost=True)
    assert book.at(0.150) == ((0.57, 0.50), True), "a lost target is not carried on"


def test_the_players_frame_on_screen_moves_the_zone_to_its_own_place(qapp):
    # the player says which frame goes on the screen (its pacing thread): the zoom window takes that frame's place,
    # never the newest found (a frame decoded later), and goes on as it moved while the tracker is still at it
    import threading

    runtime = zt.ZoneTrackerRuntime()
    ground = _ground()
    try:
        runtime.set_active(True, 0.5, 0.5)
        runtime.offer_gray(_view(ground, 600, 600), 0)
        _wait(qapp, lambda: runtime.following)
        start = runtime.x
        for k in (1, 2):
            runtime.offer_gray(_view(ground, 600 - 10 * k, 600), k * 16_667)
            _wait(qapp, lambda: False, 0.1)
        threading.Thread(target=runtime.displayed, args=(16_667,)).start()
        _wait(qapp, lambda: abs((runtime.x - start) * W - 10) < 0.5)
        assert (runtime.x - start) * W == pytest.approx(10, abs=0.5), "the frame on the screen, not the newest"
        threading.Thread(target=runtime.displayed, args=(50_000,)).start()  # not looked at yet
        _wait(qapp, lambda: (runtime.x - start) * W > 29)
        assert (runtime.x - start) * W == pytest.approx(30, abs=1.0), "foreseen from the frames before it"
        assert runtime.can_track()
    finally:
        runtime.shutdown()


@pytest.mark.parametrize("spin, zoom", [(0.0, 0.008), (0.005, 0.0)], ids=["closer", "roll"])
def test_a_target_that_grows_or_turns_is_held(spin, zoom):
    # the replay bench (tools/target_bench, 2026-12-17): coming closer (×2.2) or a roll of the drone made the patch
    # stop matching; its surroundings carried the zone on the target, yet after CARRIED_MAX frames it was «lost»
    # (55–70 % of the frames). Carried by sure surroundings that long, the patch takes the target's look anew.
    tracker, errors = _fly(150, velocity=(0.0, 0.0), spin=spin, zoom=zoom, noise=2.0, click=(0.52, 0.48))
    assert not tracker.lost, "held all the way"
    assert tracker.retakes >= 1, "the patch took the target's new look"
    assert max(errors) < 8, max(errors)


def test_the_zoom_window_gets_each_frame_on_the_screen_with_that_frames_own_cut(qapp):
    # owner 2026-12-17 «тремтіння картинки в вікні зуму»: the held-still zoom window shows the very frame on the screen
    # together with the cut worked out for it (zoom_steady) — never a newer frame's cut, never before it is known
    from PySide6.QtCore import QSize
    from PySide6.QtMultimedia import QVideoFrame, QVideoFrameFormat, QVideoSink

    runtime = zt.ZoneTrackerRuntime()
    ground = _ground()
    sink = QVideoSink()
    got = []
    sink.videoFrameChanged.connect(lambda frame: got.append(frame.startTime()))

    def frame(when):
        f = QVideoFrame(QVideoFrameFormat(QSize(W, H), QVideoFrameFormat.PixelFormat.Format_YUV420P))
        f.setStartTime(when)
        return f

    def offer(cx, when):
        view = _view(ground, cx, 600)
        runtime.offer_gray(view, when, view.astype(np.uint8))

    try:
        runtime.addZoomOutput(sink)
        runtime.setZoomCut(0.1, 0.1)
        runtime.set_active(True, 0.5, 0.5)
        offer(600, 0)
        _wait(qapp, lambda: runtime.following)
        runtime.displayed(0, frame(0))
        _wait(qapp, lambda: runtime.zoomSteady)
        assert runtime.zoomSteady and got == [0]
        first = runtime.zoomPose
        assert first["valid"] and first["x"] == pytest.approx(0.5, abs=0.01) and first["frameW"] == W
        # the next frame goes on the screen before its cut is worked out: the window waits for it, then shows both
        runtime.displayed(33_000, frame(33_000))
        _wait(qapp, lambda: False, 0.05)
        assert got == [0], "not before its cut is known"
        offer(590, 33_000)  # the ground slid 10 px: the window's cut goes with it, its picture stands
        _wait(qapp, lambda: len(got) > 1)
        assert got == [0, 33_000]
        assert (runtime.zoomPose["x"] - first["x"]) * W == pytest.approx(10, abs=0.2)
        # closed: nothing held still any more, the window cuts the main video itself
        runtime.setZoomCut(0, 0)
        assert not runtime.zoomSteady and not runtime.zoomPose["valid"]
    finally:
        runtime.shutdown()


def test_lost_target_is_found_again_bigger_and_turned():
    """Owner's audit 2026-12-25: a lost target was looked for only at the size and turn it was lost at. Now each search
    also tries it bigger, smaller or turned (FIND_TRIES), and follows it from there as it looks now."""
    ground = _ground()
    for scale, angle in ((0.8, 0.0), (1.0, 0.22)):  # the drone came down / rolled while the target was out of sight
        tracker = zt.ZoneTracker()
        tracker.aim(0.5, 0.5)
        tracker.update(_view(ground, 600, 600))
        for _ in range(6):
            tracker.update(_view(ground, 300, 300))
        assert tracker.lost
        back = zt._warped(_view(ground, 606, 598).astype(np.float32), scale, angle)
        for _ in range(zt.FIND_EVERY * (len(zt.FIND_TRIES) + 1)):
            pos = tracker.update(back)
        assert not tracker.lost, (scale, angle)
        assert abs(pos[0] * W - (W / 2 - 6 / scale)) < 4 and abs(pos[1] * 180 - (90 + 2 / scale)) < 4, (
            scale,
            angle,
            pos,
        )


def test_frames_before_a_click_are_one_pictures_history_only():
    # what the station saw before the click is read at the click (who moved around it). It must be THIS picture's
    # last moments: after a pause, time going back or jumping, or a working picture of another shape, the older
    # frames are not
    b = zt.Before(keep=5)
    frames = [np.full((4, 6), i, dtype=np.float32) for i in range(12)]
    for i, f in enumerate(frames[:8]):
        b.add(f, i * 0.033, i * 33_000)
    assert [int(f[0, 0]) for f in b.until(frames[7])] == [3, 4, 5, 6], "the last ones, the oldest first, not itself"
    assert b.until(frames[0]) == [] and b.until(np.zeros((4, 6), dtype=np.float32)) == []
    b.add(frames[8], 7 * 0.033 + zt.BEFORE_GAP_S + 0.1, 8 * 33_000)  # the video stood for a while
    assert len(b) == 1 and b.until(frames[8]) == []
    b.add(frames[9], 1.0, 9 * 33_000)
    assert len(b) == 2
    b.add(frames[10], 1.03, 5 * 33_000)  # the frames' own time went back (another stream)
    assert len(b) == 1
    b.add(frames[11], 1.06, 5 * 33_000 + int(1e6))  # … or jumped ahead
    assert len(b) == 1
    b.add(np.zeros((8, 6), dtype=np.float32), 1.09, 5 * 33_000 + int(1e6) + 33_000)
    assert len(b) == 1, "a working picture of another shape (another aspect)"
    b.add(np.zeros((8, 6), dtype=np.float32), 1.0, 5 * 33_000 + int(1e6) + 66_000)
    assert len(b) == 1, "the clock went back"
    b.clear()
    assert len(b) == 0


def test_every_source_has_its_own_history_and_a_silent_one_is_forgotten():
    # two cameras on the screen: each one's last moments are kept apart, whichever is followed; the one that stopped
    # giving frames is dropped (its history would not be the picture's last moments any more)
    h = zt.Histories(keep=5)

    class Player:
        pass

    one, other = Player(), Player()
    a = [np.full((4, 6), i, dtype=np.float32) for i in range(6)]
    b = [np.full((4, 6), 100 + i, dtype=np.float32) for i in range(6)]
    for i in range(4):
        h.add(one, a[i], i * 0.033, i * 33_000)
        h.add(other, b[i], i * 0.033 + 0.01, 9_000_000 + i * 40_000)
    assert [int(f[0, 0]) for f in h.until(a[3])] == [0, 1, 2]
    assert [int(f[0, 0]) for f in h.until(b[3])] == [100, 101, 102], "the other camera's own, untouched by the first"
    assert [int(f[0, 0]) for f in h.of(other)] == [100, 101, 102, 103] and h.of(object()) == []
    h.add(one, a[4], 0.2 + zt.BEFORE_GAP_S, 4 * 33_000)  # the first one stood, the other gave nothing meanwhile
    assert len(h) == 1 and h.until(b[3]) == [] and h.until(a[4]) == []
    del one  # a player that is gone is not held by its history
    import gc

    gc.collect()
    assert h._rings and all(ref() is None for ref, _ in h._rings.values())
    h.add("a name", a[5], 5.0, None)  # (what cannot be held weakly is held as it is)
    assert h.of("a name") and len(h) == 1


def test_the_first_frame_after_a_click_gets_the_frames_before_it(qapp, monkeypatch):
    runtime = zt.ZoneTrackerRuntime()
    ground = _ground()
    got = []
    real = runtime._tracker.update

    def update(frame, luma=None, before=None):
        got.append((frame, before))
        return real(frame, luma, before)

    monkeypatch.setattr(runtime._tracker, "update", update)
    try:
        views = [_view(ground, 600 + i, 600) for i in range(8)]
        for i, view in enumerate(views[:5]):  # the zone is closed: nothing is followed, the frames are kept
            runtime.offer_gray(view, i * 33_000)
        assert not got
        runtime.set_active(True, 0.5, 0.5)
        runtime.offer_gray(views[5], 5 * 33_000)
        _wait(qapp, lambda: runtime.following)
        runtime.offer_gray(views[6], 6 * 33_000)
        _wait(qapp, lambda: len(got) == 2)
        assert len(got[0][1]) == 5 and all((a == b).all() for a, b in zip(got[0][1], views[:5]))
        assert got[1][1] is None, "only the click reads them"
        runtime.aim(0.4, 0.5)  # a new click while it follows: the frames it followed through are its history
        runtime.offer_gray(views[7], 7 * 33_000)
        _wait(qapp, lambda: len(got) == 3)
        assert len(got[2][1]) == 7
    finally:
        runtime.shutdown()


def test_another_sources_frames_are_not_this_pictures_history(qapp, monkeypatch):
    # two cameras can give frames of the same size: after the big view changed to the other one, what the first one
    # showed before the click is not what stood around the click's place — and the first one's own last moments are
    # still there when the pilot goes back to it (each camera on the screen keeps its own, followed or not)
    runtime = zt.ZoneTrackerRuntime()
    ground = _ground()
    got = []
    real = runtime._tracker.update

    def update(frame, luma=None, before=None):
        got.append(before)
        return real(frame, luma, before)

    monkeypatch.setattr(runtime._tracker, "update", update)
    one, other = object(), object()
    try:
        views = [_view(ground, 600 + i, 600) for i in range(12)]
        far = [_view(ground, 300 + i, 900) for i in range(12)]
        for i, view in enumerate(views[:5]):
            runtime.offer_gray(view, i * 33_000, source=one)
            runtime.offer_gray(far[i], 7_000_000 + i * 33_000, source=other, tracked=False)
        runtime.set_active(True, 0.5, 0.5)
        runtime.offer_gray(far[5], 7_000_000 + 5 * 33_000, source=other, tracked=False)
        time.sleep(0.05)
        qapp.processEvents()
        assert not got, "a camera that is not the followed one is never followed"
        runtime.offer_gray(views[5], 5 * 33_000, source=one, tracked=False)  # the big view is the other camera now
        runtime.offer_gray(far[6], 7_000_000 + 6 * 33_000, source=other)
        _wait(qapp, lambda: len(got) == 1)
        assert len(got[0]) == 6 and all((a == b).all() for a, b in zip(got[0], far[:6])), "only its own frames"
        runtime.set_active(False)
        runtime.offer_gray(far[7], 7_000_000 + 7 * 33_000, source=other, tracked=False)  # … and back to the first
        runtime.set_active(True, 0.5, 0.5)
        runtime.offer_gray(views[6], 6 * 33_000, source=one)
        _wait(qapp, lambda: len(got) == 2)
        assert len(got[1]) == 6 and all((a == b).all() for a, b in zip(got[1], views[:6])), "its own were kept"
    finally:
        runtime.shutdown()


def test_another_frame_size_keeps_the_history(qapp, monkeypatch):
    # another preset («Авто» changes it in flight): the frame's own size changes, the working picture is the same
    # WORK_WIDTH wide — what the station saw before the change is still this picture's last moments
    runtime = zt.ZoneTrackerRuntime()
    ground = _ground()
    got = []
    real = runtime._tracker.update

    def update(frame, luma=None, before=None):
        got.append(before)
        return real(frame, luma, before)

    monkeypatch.setattr(runtime._tracker, "update", update)
    big, small = np.zeros((4 * H, 4 * W), dtype=np.uint8), np.zeros((2 * H, 2 * W), dtype=np.uint8)
    try:
        views = [_view(ground, 600 + i, 600) for i in range(8)]
        for i, view in enumerate(views[:5]):
            runtime.offer_gray(view, i * 33_000, luma=big)
        runtime.offer_gray(views[5], 5 * 33_000, luma=small)
        runtime.offer_gray(views[6], 6 * 33_000, luma=small)
        runtime.set_active(True, 0.5, 0.5)
        runtime.offer_gray(views[7], 7 * 33_000, luma=small)
        _wait(qapp, lambda: len(got) == 1)
        assert len(got[0]) == 7 and all((a == b).all() for a, b in zip(got[0], views[:7]))
    finally:
        runtime.shutdown()
