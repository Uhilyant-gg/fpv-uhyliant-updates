"""The zoom window held still (zoom_steady.py, owner 2026-12-17 «тремтіння картинки в вікні зуму, потрібна
стабілізація») on made-up ground: its motion measured exactly, the window standing on the ground while the picture
shakes and rolls, drawn to a moving target, frozen when the target leaves the picture."""

import math

import numpy as np
import pytest

import zoom_steady as zs

W, H = 640, 360


def _ground(seed=3, size=1600):
    rng = np.random.default_rng(seed)
    img = np.zeros((size, size))
    for scale, weight in ((64, 60.0), (16, 40.0), (4, 25.0)):
        small = rng.random((size // scale + 2, size // scale + 2))
        big = np.kron(small, np.ones((scale, scale)))[:size, :size]
        for _ in range(2):
            big = (big + np.roll(big, 1, 0) + np.roll(big, -1, 0) + np.roll(big, 1, 1) + np.roll(big, -1, 1)) / 5
        img += weight * big
    return img / img.max() * 220 + 15


GROUND = _ground()


def _view(cx, cy, angle=0.0, scale=1.0, noise=0.0, rng=None, ground=GROUND):
    """The camera's picture (luma, uint8): W×H of the ground around (cx, cy), turned and zoomed."""
    ys, xs = np.mgrid[0:H, 0:W].astype(float)
    xs, ys = (xs - W / 2) / scale, (ys - H / 2) / scale
    c, s = math.cos(angle), math.sin(angle)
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
    return np.clip(out, 0, 255).astype(np.uint8)


def _to_ground(view, x, y):
    """A point of the view (px) on the ground."""
    cx, cy, angle, scale = view
    dx, dy = (x - W / 2) / scale, (y - H / 2) / scale
    c, s = math.cos(angle), math.sin(angle)
    return cx + c * dx - s * dy, cy + s * dx + c * dy


def _in_view(view, gx, gy):
    cx, cy, angle, scale = view
    dx, dy = gx - cx, gy - cy
    c, s = math.cos(-angle), math.sin(-angle)
    return (c * dx - s * dy) * scale + W / 2, (s * dx + c * dy) * scale + H / 2


@pytest.mark.parametrize(
    "angle, scale, shift, half",
    [
        (0.0, 1.0, (3.3, -2.7), 40),
        (0.03, 1.0, (1.2, 0.4), 40),
        (-0.05, 0.97, (8.5, 5.2), 60),
        (0.02, 1.03, (6, -4), 150),
    ],
)
def test_the_motion_around_the_cut_is_measured_to_a_twentieth_of_a_pixel(angle, scale, shift, half):
    # the last case: a big cut, measured on every 2nd pixel of a 4× smaller copy
    a = _view(800, 800)
    view_b = (800 - shift[0], 800 - shift[1], -angle, scale)
    b = _view(*view_b)
    centre = (W / 2, H / 2)
    m = zs.motion_full(a, b, *centre, half, (0, 0))
    assert m is not None
    ma, mb, tx, ty = m
    # the ground under the cut's middle in a, where it really is in b, and where the motion says
    g = _to_ground((800, 800, 0.0, 1.0), *centre)
    want = _in_view(view_b, *g)
    got = (ma * centre[0] - mb * centre[1] + tx, mb * centre[0] + ma * centre[1] + ty)
    assert math.hypot(got[0] - want[0], got[1] - want[1]) < 0.05
    assert math.atan2(mb, ma) == pytest.approx(angle, abs=0.0015)
    assert math.hypot(ma, mb) == pytest.approx(scale, abs=0.002)


def test_plain_ground_has_no_motion_to_measure():
    flat = np.full((H, W), 120, np.uint8)
    assert zs.motion_full(flat, flat, W / 2, H / 2, 40) is None


def _fly(views, targets, cut=(0.09, 0.09), lost=None):
    """Runs the steadying over the views; returns the poses and the cut's four corners on the ground in each."""
    steady = zs.ZoomSteady()
    out = []
    for k, (view, target) in enumerate(zip(views, targets)):
        is_lost = bool(lost and lost[k])
        pose = steady.update(
            _view(*view[:4], noise=view[4] if len(view) > 4 else 0, rng=np.random.default_rng(k)),
            target,
            is_lost,
            is_lost and target is None,
            cut,
            1 / 60,
        )
        corners = None
        if pose is not None:
            x, y, a, s = pose["x"] * W, pose["y"] * H, pose["angle"], pose["scale"]
            c, sn = math.cos(a), math.sin(a)
            corners = []
            for ox, oy in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
                dx, dy = ox * cut[0] * W * s / 2, oy * cut[1] * H * s / 2
                corners.append(_to_ground(view[:4], x + c * dx - sn * dy, y + sn * dx + c * dy))
        out.append((pose, corners))
    return out


def _shake(out):
    """The window's picture against the ground a frame, px of the cut (RMS of its corners' motion)."""
    moves = []
    for (_, a), (_, b) in zip(out, out[1:]):
        if a and b:
            moves.append(np.mean([math.hypot(p[0] - q[0], p[1] - q[1]) for p, q in zip(a, b)]))
    return float(np.sqrt(np.mean(np.square(moves))))


def test_the_window_stands_on_the_ground_while_the_picture_shakes_and_rolls():
    # a hovering drone: every frame a new jolt of ≈3 px, a quick roll wobble of ±1.5°, the picture grainy; the
    # tracker's place trembles by a pixel around the target (its own error)
    rng = np.random.default_rng(1)
    g = (800.0, 800.0)
    views, targets = [], []
    for k in range(90):
        jx, jy = rng.normal(0, 3, 2)
        roll = 0.026 * math.sin(2 * math.pi * 9 * k / 60)
        view = (g[0] + jx, g[1] + jy, roll, 1.0, 2.0)
        views.append(view)
        tx, ty = _in_view(view[:4], *g)
        ex, ey = rng.normal(0, 1.0, 2)
        targets.append(((tx + ex) / W, (ty + ey) / H))
    out = _fly(views, targets)
    # as before 2.1.36: the cut stood on the tracker's place, unturned
    before = []
    for view, (fx, fy) in zip(views, targets):
        x, y = fx * W, fy * H
        half = 0.09 * W / 2, 0.09 * H / 2
        before.append(
            (
                None,
                [
                    _to_ground(view[:4], x + ox * half[0], y + oy * half[1])
                    for ox, oy in ((-1, -1), (1, -1), (1, 1), (-1, 1))
                ],
            )
        )
    assert _shake(before) > 1.5
    assert _shake(out[5:]) < 0.15, _shake(out[5:])
    # the target stays near the window's middle
    assert all(abs(p["spotX"] - 0.5) < 0.15 and abs(p["spotY"] - 0.5) < 0.15 for p, _ in out)


def test_the_window_follows_a_moving_target_and_a_fast_turn_without_lag():
    # the drone turns fast (6 px a frame) after the target driving along the ground (5 px a frame)
    views, targets = [], []
    for k in range(120):
        view = (700 + 6.0 * k, 800.0, 0.0, 1.0)
        views.append(view)
        tx, ty = _in_view(view, 700 + 5.0 * k, 800 + 0.5 * k)
        targets.append((tx / W, ty / H))
    out = _fly(views, targets)
    for (pose, _), (fx, fy) in zip(out[30:], targets[30:]):
        # never far behind (5 window widths a second!): within a fifth of the window
        assert math.hypot(pose["x"] - fx, (pose["y"] - fy) * H / W) < 0.2 * 0.09


def test_a_lasting_bank_comes_into_the_window_smoothly():
    views = [(800.0, 800.0, 0.2 * min(1.0, max(0.0, (k - 10) / 10)), 1.0) for k in range(300)]
    targets = []
    for view in views:
        tx, ty = _in_view(view, 800, 800)
        targets.append((tx / W, ty / H))
    out = _fly(views, targets)
    turns = [p["angle"] for p, _ in out]
    assert abs(turns[20]) > 0.15, "the quick bank is held off at first"
    assert abs(turns[-1]) < 0.01, "a lasting bank: the window turns with the video in the end"
    steps = np.abs(np.diff(turns[20:]))
    assert steps.max() < 0.005, "smoothly"


def test_the_window_freezes_when_the_target_leaves_the_picture_and_comes_back_with_it():
    views, targets, lost = [], [], []
    for k in range(80):
        view = (800 + 8.0 * k, 800.0, 0.0, 1.0)  # the drone turns away: the target goes out of the left edge
        views.append(view)
        tx, ty = _in_view(view, 1000, 800)  # the target starts right of the middle
        inside = tx > 0
        targets.append((tx / W, ty / H) if inside else None)
        lost.append(not inside)
    out = _fly(views, targets, lost=lost)
    frozen = [p["frozen"] for p, _ in out]
    first = frozen.index(True)
    tx_then = targets[first]
    assert tx_then is None or tx_then[0] < 0.1, "only when the target is at the picture's edge or out"
    assert all(frozen[first:]), "and stays so while it is out"
    steady = zs.ZoomSteady()
    for k in range(3):
        steady.update(_view(800, 800), (0.5, 0.5), False, False, (0.09, 0.09))
    steady.update(_view(900, 800), None, True, True, (0.09, 0.09))
    assert steady.frozen
    pose = steady.update(_view(900, 800), (0.6, 0.5), False, False, (0.09, 0.09))
    assert not pose["frozen"] and pose["x"] == pytest.approx(0.6), "back: the window starts on it again"


def test_the_cut_stays_inside_the_picture():
    steady = zs.ZoomSteady()
    pose = None
    for _ in range(5):
        pose = steady.update(_view(800, 800), (0.995, 0.01), False, False, (0.3, 0.3))
    assert 0.15 - 1e-6 <= pose["x"] <= 0.85 + 1e-6
    assert 0.15 - 1e-6 <= pose["y"] <= 0.85 + 1e-6


def test_the_pose_is_plain_numbers_that_cross_into_qml():
    # numpy numbers arrive in QML as nothing: the window would show the frame's corner
    steady = zs.ZoomSteady()
    for k in range(3):
        pose = steady.update(_view(800 + k, 800), (0.5, 0.5), False, False, (0.09, 0.09))
    assert {type(v) for v in pose.values()} <= {float, bool}
