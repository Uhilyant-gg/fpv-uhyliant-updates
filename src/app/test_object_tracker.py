"""«Супровід об'єкта» (object_tracker.py): the mark follows a thing that MOVES over the ground, and still ground is
followed exactly as before (zone_tracker.ZoneTracker)."""

import os

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import object_tracker as ot  # noqa: E402
import zone_tracker as zt  # noqa: E402
from test_zone_tracker import _ground  # noqa: E402

W, H = zt.WORK_WIDTH, 180
K = 2  # the frame's own pixels a working pixel (a 640-px frame: quick to make)


def _full(ground, cx, cy, thing=None, noise=0.0, rng=None):
    """The camera's frame at its own size (K·W × K·H) over the ground around (cx, cy) (ground px = working px), a
    thing painted in: (x, y on the ground, its size in ground px, its brightness), or several of them (the last one
    on top)."""
    ys, xs = np.mgrid[0 : H * K, 0 : W * K].astype(np.float32)
    gx = np.clip(cx + (xs + 0.5) / K - W / 2, 0, ground.shape[1] - 2)
    gy = np.clip(cy + (ys + 0.5) / K - H / 2, 0, ground.shape[0] - 2)
    x0, y0 = gx.astype(int), gy.astype(int)
    fx, fy = gx - x0, gy - y0
    out = (
        ground[y0, x0] * (1 - fx) * (1 - fy)
        + ground[y0, x0 + 1] * fx * (1 - fy)
        + ground[y0 + 1, x0] * (1 - fx) * fy
        + ground[y0 + 1, x0 + 1] * fx * fy
    )
    for tx, ty, size, tone in (thing,) if thing is not None and np.ndim(thing[0]) == 0 else thing or ():
        inside = (np.abs(gx - tx) <= size / 2) & (np.abs(gy - ty) <= size / 2)
        roof = (np.abs(gx - tx) <= size / 5) & (np.abs(gy - ty) <= size / 5)
        out = np.where(inside, tone, out)
        out = np.where(roof, tone - 70 if tone > 128 else tone + 70, out)
    if noise and rng is not None:
        out = out + rng.normal(0, noise, out.shape)
    return np.clip(out, 0, 255).astype(np.float32)


def _small(full):
    h, w = full.shape
    return full.reshape(h // K, K, w // K, K).mean((1, 3))


def _drive(steps, size=3.0, speed=(0.6, 0.25), pan=(0.0, 0.0), hidden=(), tracker=None, noise=1.5, ground=None):
    """A thing drives over the ground while the camera pans: the tracker's error against the thing, working px."""
    ground = _ground(seed=3) if ground is None else ground
    rng = np.random.default_rng(4)
    tracker = tracker or ot.TargetTracker()
    cx, cy = 600.0, 600.0
    tx, ty = cx + 6.0, cy - 4.0
    tracker.aim((tx - cx + W / 2) / W, (ty - cy + H / 2) / H)
    errors, lost = [], []
    for i in range(steps + 1):
        cx, cy = 600.0 + pan[0] * i, 600.0 + pan[1] * i
        x, y = tx + speed[0] * i, ty + speed[1] * i
        seen = not any(a <= i < b for a, b in hidden)
        full = _full(ground, cx, cy, (x, y, size, 235.0) if seen else None, noise, rng)
        pos = tracker.update(_small(full), full)
        errors.append(float(np.hypot(pos[0] * W - (x - cx + W / 2), pos[1] * H - (y - cy + H / 2))))
        lost.append(bool(tracker.lost))
    return tracker, errors, lost


def test_follows_a_small_thing_driving_over_the_ground():
    # 3 working px (12 px of a 1280-px frame): the ground tracker's 40-px patch stays on the ground under it
    tracker, errors, lost = _drive(240)
    assert tracker.moving, "the station saw by itself that the thing moves against its ground"
    assert max(errors[60:]) < 2.0, max(errors[60:])
    assert not any(lost)
    old, old_errors, _ = _drive(240, tracker=_GroundOnly())
    assert old_errors[-1] > 100, "the ground tracker alone stays behind on the ground"


def test_follows_it_while_the_camera_pans_with_it():
    tracker, errors, _ = _drive(240, speed=(1.2, 0.4), pan=(1.1, 0.5))
    assert tracker.moving and max(errors[60:]) < 2.0, max(errors[60:])


def test_follows_a_big_thing():
    # the ground tracker's own patch is mostly the thing: it goes with it until the object's look takes over
    tracker, errors, lost = _drive(240, size=24.0, speed=(0.5, 0.2))
    assert max(errors) < 4.0, max(errors)
    assert not any(lost)


def test_still_ground_is_followed_exactly_as_before():
    # nothing moves against the ground: the object's look never takes over, every place is the ground tracker's own
    ground = _ground()
    both, alone = ot.TargetTracker(), zt.ZoneTracker()
    both.aim(0.45, 0.55)
    alone.aim(0.45, 0.55)
    for i in range(150):
        cx, cy = 600 + 2.0 * i + 5 * np.sin(i / 7), 600 - 0.7 * i
        full = _full(ground, cx, cy)
        small = _small(full)
        assert both.update(small, full) == alone.update(small)
    assert not both.moving
    assert both.lost == alone.lost and both.size == alone.size


def test_a_standing_thing_stays_with_the_ground_tracker():
    tracker, errors, _ = _drive(150, speed=(0.0, 0.0), pan=(0.5, -0.2))
    assert not tracker.moving
    assert max(errors) < 1.5


def test_hidden_for_a_moment_it_goes_on_and_is_taken_up_again():
    tracker, errors, lost = _drive(230, hidden=((120, 145),))  # (it stays in the frame: 320 px wide)
    assert tracker.moving
    assert not any(lost), "behind a tree for a moment is not lost"
    assert max(errors[125:145]) < 6.0, "it goes on as it moved"
    assert max(errors[160:]) < 2.0, max(errors[160:])


def test_gone_for_long_it_is_lost_and_found_again_along_its_way():
    tracker, errors, lost = _drive(330, speed=(0.3, 0.12), hidden=((110, 190),))
    assert any(lost[150:190]), "not seen for more than a second: «шукаю…»"
    assert not lost[-1] and errors[-1] < 2.0, (lost[-1], errors[-1])


def test_left_the_frame_is_outside():
    tracker, _, lost = _drive(260, speed=(1.6, 0.0))
    assert lost[-1] and tracker.outside


def test_without_the_frames_own_luma_the_working_picture_is_used():
    ground = _ground(seed=3)
    tracker = ot.TargetTracker()
    tracker.aim(0.5, 0.5)
    for i in range(160):
        full = _full(ground, 600.0, 600.0, (600.0 + 0.5 * i, 600.0 + 0.2 * i, 9.0, 235.0))
        pos = tracker.update(_small(full))
    assert tracker.moving
    assert abs(pos[0] * W - (W / 2 + 0.5 * 159)) < 2.5 and abs(pos[1] * H - (H / 2 + 0.2 * 159)) < 2.5


def test_sample_keeps_a_fraction_of_a_pixel_and_averages_big_steps():
    ys, xs = np.mgrid[0:200, 0:300].astype(np.float32)
    ramp = 2.0 * xs + 0.5 * ys
    for step in (1.0, 1.7, 4.0, 6.3):
        got = ot.sample(ramp, 150.3, 90.6, step, 9)
        assert got.shape == (9, 9)
        assert abs(float(got[4, 4]) - (2.0 * 150.3 + 0.5 * 90.6 - 1.25)) < 0.1 * step + 0.05, step
    edge = ot.sample(ramp, 2.0, 2.0, 2.0, 8)  # partly outside: the edge repeated, never an error
    assert edge.shape == (8, 8) and np.isfinite(edge).all()


def test_the_look_matches_itself_and_tells_another_place():
    rng = np.random.default_rng(1)
    picture = rng.random((60, 60)) * 200
    look = ot.Look(picture[20:40, 25:45])
    score = look.scores(picture)
    iy, ix = np.unravel_index(int(np.argmax(score)), score.shape)
    assert (iy, ix) == (20, 25) and score[iy, ix] > 0.999
    assert look.score(picture[20:40, 25:45]) > 0.999
    assert look.score(picture[0:20, 0:20]) < 0.5
    flat = ot.Look(np.full((20, 20), 90.0))
    assert flat.contrast < ot.FLAT


def _look_alikes(size, gap, side, count=14):
    """The ground with still things that look like the one driving, in a row beside its way (the stripes of a
    crossing, parked cars, stones): every `gap` px, `side` px off its way."""
    ground = _ground(seed=3).copy()
    ys, xs = np.mgrid[0 : ground.shape[0], 0 : ground.shape[1]]
    for j in range(count):
        x, y = 609.0 + gap * j, 596.0 + side + 0.4 * gap * j
        ground[(np.abs(xs + 0.5 - x) <= size / 2) & (np.abs(ys + 0.5 - y) <= size / 2)] = 235.0
        ground[(np.abs(xs + 0.5 - x) <= size / 5) & (np.abs(ys + 0.5 - y) <= size / 5)] = 165.0
    return ground


def test_among_still_things_that_look_alike_the_one_that_moves_is_followed(monkeypatch):
    # its look alone cannot tell it from its neighbours; that it MOVES over the ground can (a walker passing stones,
    # a small car along the stripes of a crossing)
    for size, speed, gap, side, steps in ((3.0, (0.3, 0.12), 6.0, 3.5, 200), (2.0, (0.85, 0.34), 5.0, 3.0, 90)):
        tracker, errors, lost = _drive(steps, size=size, speed=speed, ground=_look_alikes(size, gap, side))
        assert tracker.moving, (size, speed)
        assert max(errors[60:]) < 1.5, (size, speed, max(errors[60:]))
        assert not any(lost)
    monkeypatch.setattr(ot, "MOVES", 0.0)
    tracker, errors, _ = _drive(200, size=3.0, speed=(0.3, 0.12), ground=_look_alikes(3.0, 6.0, 3.5))
    assert errors[-1] > 30, "without what moves the mark stays behind among the look-alikes"
    assert not tracker.obj.moves.past, "switched off, nothing of it is even counted"


def _pictures(steps, thing=False, pan=(1, 0), side=40):
    """What ObjectTracker hands to Moves: the picture around the object every frame while the camera pans over the
    ground, a 5-px thing driving through it or not. (picture, its corner in the frame, the thing's middle in it)."""
    ground = _ground(seed=5)
    for i in range(steps):
        x0, y0 = 500 + pan[0] * i, 500 + pan[1] * i
        picture = ground[y0 : y0 + side, x0 : x0 + side].copy()
        at = None
        if thing:
            at = (10 + i // 2, 20)  # half as fast as the ground: it moves in the picture and over the ground
            picture[at[1] - 2 : at[1] + 3, at[0] - 2 : at[0] + 3] = 240.0
        yield picture, at


def test_still_ground_shows_no_motion_and_a_thing_driving_over_it_does():
    still, moving = ot.Moves(), ot.Moves()
    for picture, _ in _pictures(30):
        # the picture's corner stays where it is in the frame; the ground under it went (-1, 0) a frame
        changed = still.see(picture, 100.0, 100.0, 1.0, (-1.0, 0.0), (16, 8))
    assert changed is not None and float(changed.max()) < 3.0, "the ground laid onto itself changes nothing"
    for picture, at in _pictures(30, thing=True):
        changed = moving.see(picture, 100.0, 100.0, 1.0, (-1.0, 0.0), (16, 8))
    there = changed[at[1] - 2 : at[1] + 3, at[0] - 2 : at[0] + 3]
    assert float(there.mean()) > 30.0, "where the thing is now is not what the ground there was"
    assert float(np.median(changed)) < 1.0, "… and the ground all around is"


class _GroundOnly(zt.ZoneTracker):
    """The ground tracker with TargetTracker's face (update takes the luma too)."""

    def update(self, frame, luma=None):
        return super().update(frame)


def _twin_frames(steps, hidden, twin=14.0):
    """A standing thing with the very same thing `twin` working px beside it; the clicked one is hidden for a while."""
    ground = _ground(seed=3)
    for i in range(steps):
        full = _full(ground, 600.0, 600.0, (606.0 + twin, 596.0, 3.0, 235.0))
        if not hidden[0] <= i < hidden[1]:
            again = _full(ground, 600.0, 600.0, (606.0, 596.0, 3.0, 235.0))
            full = np.where(again != _full(ground, 600.0, 600.0), again, full)
        yield full


def test_a_look_alike_beside_a_standing_thing_never_takes_the_mark():
    # the review of 2026-12-25: parked cars — the clicked one hidden for a moment, the mark went to its neighbour and
    # stayed there. The ground's place holds: the object leads only when it WENT away, sure in every frame.
    for hidden, twin in (((60, 120), 14.0), ((60, 210), 14.0), ((60, 210), 25.0)):
        tracker = ot.TargetTracker()
        tracker.aim((W / 2 + 6) / W, (H / 2 - 4) / H)
        for full in _twin_frames(260, hidden, twin):
            pos = tracker.update(_small(full), full)
        assert not tracker.moving, (hidden, twin)
        assert abs(pos[0] * W - (W / 2 + 6)) < 1.5 and abs(pos[1] * H - (H / 2 - 4)) < 1.5, (hidden, twin, pos)


# KNOWN WEAKNESS (xfail, strict): the thing here is 2 working px. After the size changed the judge's pictures begin
# anew and it follows the thing's motion again (before, it was dead for the rest of the click, and the look alone held
# this mark). Where so small a thing's motion is strongest hops a px or two from frame to frame; on the frame the first
# picture is renewed a false strongest place 3 px ahead takes the mark, the hop is taken for speed, the mark goes on as
# it moved and its look is found «where it cannot have got to»: 16 px off at frame 199 (frames 85, 139, 145 hold).
# Two cures tried, none clean (see docs/notes/video-target.md).
@pytest.mark.xfail(strict=True, reason="a 2-px thing carried by its motion: a false strongest place takes the mark")
def test_the_frames_own_size_changing_keeps_the_object():
    # another preset in flight (or a frame without its luma): the object's place and motion are in the frame's pixels
    ground = _ground(seed=3)
    tracker = ot.TargetTracker()
    tracker.aim((W / 2 + 6) / W, (H / 2 - 4) / H)
    for i in range(200):
        x, y = 606.0 + 0.5 * i, 596.0 + 0.2 * i
        full = _full(ground, 600.0, 600.0, (x, y, 5.0, 235.0))
        luma = full if i < 80 else full.reshape(H, 2, W, 2).mean((1, 3)) if i < 140 else None
        pos = tracker.update(_small(full), luma)
        if i in (79, 85, 139, 145, 199):
            assert tracker.moving and not tracker.lost, i
            assert abs(pos[0] * W - (x - 600 + W / 2)) < 2.5 and abs(pos[1] * H - (y - 600 + H / 2)) < 2.5, (i, pos)


def test_the_size_changing_with_no_object_look_leaves_the_ground_tracker_alone():
    # the second review of 2026-12-25: a click on a plain spot (no look of the object) and then another frame size
    # raised in every frame and stopped the ground tracker too
    ground = _ground()
    tracker, alone = ot.TargetTracker(), zt.ZoneTracker()
    tracker.aim(0.45, 0.55)
    alone.aim(0.45, 0.55)
    for i in range(40):
        full = _full(ground, 600 + 1.5 * i, 600 - 0.5 * i)
        small = _small(full)
        if i == 1:
            tracker.obj.reset()  # as when nothing stood out under the click
        luma = full if i < 15 else full.reshape(H, 2, W, 2).mean((1, 3)) if i < 30 else None
        assert tracker.update(small, luma) == alone.update(small), i
    assert not tracker.moving and not tracker.lost


def _turned(ground, angle, things):
    """The 640-px frame over the ground around (600, 600), the camera yawed by `angle` (rad), things painted in."""
    ys, xs = np.mgrid[0 : H * K, 0 : W * K].astype(np.float32)
    u, v = (xs + 0.5) / K - W / 2, (ys + 0.5) / K - H / 2
    c, s = np.cos(angle), np.sin(angle)
    gx = np.clip(600 + c * u - s * v, 0, ground.shape[1] - 2)
    gy = np.clip(600 + s * u + c * v, 0, ground.shape[0] - 2)
    x0, y0 = gx.astype(int), gy.astype(int)
    fx, fy = gx - x0, gy - y0
    out = (
        ground[y0, x0] * (1 - fx) * (1 - fy)
        + ground[y0, x0 + 1] * fx * (1 - fy)
        + ground[y0 + 1, x0] * (1 - fx) * fy
        + ground[y0 + 1, x0 + 1] * fx * fy
    )
    for tx, ty in things:
        out = np.where((np.abs(gx - tx) <= 1.5) & (np.abs(gy - ty) <= 1.5), 235.0, out)
        out = np.where((np.abs(gx - tx) <= 0.6) & (np.abs(gy - ty) <= 0.6), 165.0, out)
    return out.astype(np.float32)


def test_a_look_alike_never_takes_the_mark_while_the_drone_yaws():
    # the third review of 2026-12-25: the offset between two standing things turns by itself when the drone yaws —
    # that is not the object driving. Its way is summed against the ground right around it.
    ground = _ground(seed=3)
    tracker = ot.TargetTracker()
    tracker.aim((W / 2 + 6) / W, (H / 2 - 4) / H)
    target, twin = (606.0, 596.0), (631.0, 596.0)
    for i in range(240):
        angle = np.radians(0.3 * i)
        full = _turned(ground, angle, [twin] if 60 <= i < 210 else [twin, target])
        pos = tracker.update(_small(full), full)
    c, s = np.cos(angle), np.sin(angle)
    x, y = c * 6 + s * -4 + W / 2, -s * 6 + c * -4 + H / 2
    assert not tracker.moving
    assert abs(pos[0] * W - x) < 3.5 and abs(pos[1] * H - y) < 3.5, (pos[0] * W, pos[1] * H, x, y)


def _passed_over(size, passer, tone, speed, steps=200, start=70, leaves=None, pan=0.0):
    """A clicked thing STANDS and another one (`passer` px, brightness `tone`, `speed` px a frame) passes right over
    it, over it at frame `start`; from frame `leaves` on the clicked one drives off; the camera pans `pan` px a
    frame. The tracker and the mark's error against the clicked thing, working px, every frame."""
    ground = _ground(seed=3)
    rng = np.random.default_rng(4)
    empty = _full(ground, 600.0, 600.0)
    tracker = ot.TargetTracker()
    tracker.aim((W / 2 + 6) / W, (H / 2 - 4) / H)
    errors = []
    for i in range(steps):
        x = 606.0 + (0.6 * (i - leaves) if leaves is not None and i > leaves else 0.0)
        cx = 600.0 + pan * i
        if pan:
            empty = _full(ground, cx, 600.0)
        full = _full(ground, cx, 600.0, (x, 596.0, size, 235.0))
        over = _full(ground, cx, 600.0, (606.0 + speed * (i - start), 596.0, passer, tone))
        full = np.where(over != empty, over, full) + rng.normal(0, 1.5, empty.shape)
        full = np.clip(full, 0, 255).astype(np.float32)
        pos = tracker.update(_small(full), full)
        errors.append(float(np.hypot(pos[0] * W - (x - cx + W / 2), pos[1] * H - (H / 2 - 4))))
    return tracker, errors


HELD = 5.0  # working px from the clicked thing at the end: the mark is still its own
PASSERS = ((2, 3, 235.0, 0.4), (2, 3, 235.0, 0.8), (3, 5, 235.0, 0.4), (3, 4, 60.0, 0.4), (5, 5, 200.0, 0.4))


@pytest.mark.parametrize("case", PASSERS)
def test_a_thing_passing_over_a_standing_clicked_one_never_takes_the_mark(case):
    # the review of 2026-12-26 (five cases): the click's place changes the same way when the object leaves it and when
    # a passer covers it; the passer was taken for the object «that went»
    tracker, errors = _passed_over(*case)
    assert not tracker.moving, case
    assert not tracker.obj.left, "a passer over it is no proof that the object left its place"
    assert max(errors) <= max(2.0, case[0]), (case, max(errors))


# (the object's size, the passer's, its brightness, its speed, the frame it is right over the object, the camera's pan)
CROSSINGS = tuple(
    (size, passer, tone, speed, start, pan)
    for (size, passer), tone, speed, start, pan in (
        # right after the click: the passer is in the click's own picture, never seen coming (the second review)
        ((2, 3), 235.0, 0.4, 5, 0.0),
        ((2, 3), 60.0, 1.2, 5, 0.0),
        ((3, 5), 235.0, 4.0, 5, 0.0),
        ((5, 5), 200.0, 0.4, 5, 0.5),
        ((2, 2), 235.0, 1.2, 5, 0.0),
        ((2, 3), 235.0, 1.2, 12, 0.0),
        ((3, 4), 60.0, 4.0, 12, 0.0),
        ((3, 5), 235.0, 0.4, 12, 0.5),
        ((5, 5), 60.0, 1.2, 12, 0.0),
        ((4, 5), 235.0, 0.4, 12, 0.0),
        ((2, 3), 60.0, 0.4, 20, 0.0),
        ((3, 4), 60.0, 0.4, 20, 0.0),
        ((3, 5), 235.0, 1.2, 20, 0.0),
        ((5, 5), 200.0, 4.0, 20, 0.0),
        ((2, 2), 60.0, 0.4, 20, 0.5),
        # quick ones, never seen coming either (a frame or two beside the object)
        ((2, 3), 235.0, 4.0, 70, 0.0),
        ((3, 4), 60.0, 1.2, 70, 0.5),
        ((3, 5), 60.0, 4.0, 70, 0.0),
        ((5, 5), 200.0, 1.2, 70, 0.0),
        ((4, 5), 235.0, 4.0, 70, 0.5),
    )
)


# The click comes while a passer of the OTHER brightness is already half over the object (2 px from its middle). With
# the old judge its own motion "spread" onto the passer and the mark went with it (29 px off); now only what goes on
# unbroken from the click's place is its own, and the passer's motion beyond the object's reach is a stranger's.
OVER_THE_CLICK = (3, 4, 60.0, 0.4, 5, 0.0)


@pytest.mark.parametrize("case", CROSSINGS + (OVER_THE_CLICK,))
def test_a_passer_never_takes_a_mark_that_holds_without_the_judge_of_motion(case, monkeypatch):
    # whenever it comes, however quick, bright or dark, the camera still or panning: «the object left» is proven only
    # by a motion BORN at its place, and a passer's motion comes from somewhere else. The judge of motion may help
    # the look, it never gives away a mark the look alone keeps (held = as tools/target_bench/passers.py counts it)
    size, passer, tone, speed, start, pan = case
    tracker, errors = _passed_over(size, passer, tone, speed, steps=start + 70, start=start, pan=pan)
    monkeypatch.setattr(ot, "MOVES", 0.0)
    alone, without = _passed_over(size, passer, tone, speed, steps=start + 70, start=start, pan=pan)
    if without[-1] <= HELD and not alone.lost:
        assert errors[-1] <= HELD and not tracker.lost, (case, errors[-1], without[-1])
    assert errors[-1] <= without[-1] + 1.0, (case, errors[-1], without[-1])


def test_a_changed_place_alone_would_take_the_passer_for_the_object(monkeypatch):
    # the proof as it was before the reviews: «the place of the click changed, so the object left it»
    def changed(self, *args):
        self._born = None
        ghost = self.moves.ghost
        if ghost is not None and (ghost[0] - self._changed[1]) / self._changed[2] >= ot.MOVES_SURE:
            self.moves.left = True

    monkeypatch.setattr(ot.ObjectTracker, "_see_it_leave", changed)
    tracker, errors = _passed_over(*PASSERS[3])
    assert tracker.obj.left and tracker.moving and errors[-1] > 30, (tracker.obj.left, tracker.moving, errors[-1])


def test_it_left_its_place_only_when_its_own_motion_went_away_from_it():
    # the proof itself: a walker's motion is born at the place of the click and goes away from it
    tracker, errors, _ = _drive(40, speed=(0.3, 0.12))
    assert tracker.obj.left
    # a thing that stands is never «left», whatever the camera does
    tracker, errors, _ = _drive(120, speed=(0.0, 0.0), pan=(0.7, -0.3))
    assert not tracker.obj.left and not tracker.moving and max(errors) < 1.5


def test_a_thing_that_drives_off_after_another_passed_over_it_is_followed():
    # (the passer comes from the other side and is still beside it when it starts)
    tracker, errors = _passed_over(3, 5, 235.0, -0.4, steps=260, leaves=100)
    assert tracker.moving
    assert max(errors[:100]) <= 3.0 and max(errors[160:]) < 2.0, (max(errors[:100]), max(errors[160:]))


class _BlindOnce(ot.TargetTracker):
    """One frame comes without the ground's motion known (`ground`), or without the frame's own luma."""

    def __init__(self, at, ground):
        super().__init__()
        self.at, self.blind_ground, self.count = at, ground, 0

    def update(self, frame, luma=None):
        self.count += 1
        if self.count != self.at:
            return super().update(frame, luma)
        if not self.blind_ground:
            return super().update(frame, None)
        real = self.obj.update
        self.obj.update = lambda img, moved=None, ground=None, work=None: real(img, None, ground, work)
        try:
            return super().update(frame, luma)
        finally:
            self.obj.update = real


# KNOWN WEAKNESS (xfail, strict): a 2-px thing going 0.9 px a frame, when a frame comes without the ground's motion.
# For the frames the judge sees nothing (the blind frame, the first frames of the pictures begun anew) the end of its
# way stays where its motion was last seen; it goes on meanwhile, and its own motion comes back beyond its reach of
# that end: a stranger, not followed (the mark stays behind, 15 px). A frame without the frame's own luma no longer
# does that. Taking the end of the way along with the mark cost the bench (m-walker 97 → 82 %), so it was taken out.
SMALL_QUICK = pytest.mark.xfail(strict=True, reason="a 2-px quick thing: its motion comes back beyond its reach")


@pytest.mark.parametrize(
    "at,ground,size",
    (
        (5, True, 3.0),
        pytest.param(5, True, 2.0, marks=SMALL_QUICK),
        (20, False, 3.0),
        (5, False, 2.0),
    ),
)
def test_what_moves_is_told_again_after_a_frame_without_it(at, ground, size):
    # the review of 2026-12-26: one frame without the ground's motion (or the luma) and for the rest of the click the
    # one that moves was no more told from its still look-alikes
    speed, gap, side, steps = ((0.3, 0.12), 6.0, 3.5, 200) if size == 3.0 else ((0.85, 0.34), 5.0, 3.0, 90)
    tracker, errors, _ = _drive(
        steps, size=size, speed=speed, ground=_look_alikes(size, gap, side), tracker=_BlindOnce(at, ground)
    )
    assert tracker.moving
    # (the mark is carried where its motion is strongest: within its body, not to the pixel of its middle)
    assert max(errors[60:]) < 0.5 * size + 0.5, max(errors[60:])
    assert tracker.obj.left, "it was seen to leave its place after that frame too"


def test_what_moves_is_told_again_after_it_was_lost_and_found():
    # (the same review: after «шукаю…» the judge of motion started no more)
    tracker, errors, lost = _drive(330, speed=(0.3, 0.12), hidden=((110, 190),))
    assert any(lost[150:190]) and not lost[-1]
    assert tracker.obj.moves.first is not None and tracker.obj.moves.ghost is not None, "the judge looks again"
    assert tracker.obj.left, "and saw it leave the place it was found at"
    assert errors[-1] < 2.0, errors[-1]


def test_an_error_in_the_objects_part_is_reported_once_and_the_ground_goes_on(monkeypatch):
    seen = []
    monkeypatch.setattr(ot.sys, "excepthook", lambda kind, exc, trace: seen.append((kind, str(exc))))

    def broken(self, img, moved=None, ground=None, work=None):
        raise ValueError("no look")

    ground = _ground(seed=3)
    tracker, alone = ot.TargetTracker(), zt.ZoneTracker()
    tracker.aim(0.45, 0.55)
    alone.aim(0.45, 0.55)
    for i in range(12):
        full = _full(ground, 600 + 1.5 * i, 600 - 0.5 * i, (596.0 + 1.5 * i, 606.0 - 0.5 * i, 4.0, 235.0))
        if i in (3, 4, 8):
            tracker.aim(0.45, 0.55)  # (the look starts anew after every error)
            alone.aim(0.45, 0.55)
        if i == 2:
            monkeypatch.setattr(ot.ObjectTracker, "update", broken)
        small = _small(full)
        assert tracker.update(small, full) == alone.update(small), i
    assert seen == [(ValueError, "no look")], "written to the crash reports once per kind of error"
    assert not tracker.moving and not tracker.lost


def test_the_frame_changing_its_size_and_proportions_takes_the_objects_way_along():
    obj = ot.ObjectTracker()
    obj.reset()
    obj.pos, obj.rel, obj.vel = (100.0, 60.0), (2.0, 1.0), (4.0, 2.0)
    obj.step = obj.step0 = 1.0
    obj._over, obj._way = (10.0, 6.0), [(90.0, 54.0, 0.7), (92.0, 55.0, None)]
    obj.rescale(2.0, 4.0)
    assert (obj.pos, obj.rel, obj.vel) == ((200.0, 120.0), (4.0, 2.0), (8.0, 4.0))
    assert (obj.step, obj.step0, obj.k) == (2.0, 2.0, 4.0)
    assert obj._over == (20.0, 12.0), "the ground's way since the click is in the frame's pixels too"
    assert obj._way == [(180.0, 108.0, 0.7), (184.0, 110.0, None)]
    # another shape of the frame (16:9 → 4:3): across and down change differently
    obj.rescale(0.5, 2.0, 0.75)
    assert obj.pos == (100.0, 90.0) and obj._over == (10.0, 9.0) and obj._way[0] == (90.0, 81.0, 0.7)
    assert obj.rel == (2.0, 1.5) and obj.vel == (4.0, 3.0) and obj.step == 1.0


def test_put_back_onto_the_grounds_place_the_object_stands_there_anew():
    obj = ot.ObjectTracker()
    obj.reset()
    obj.pos, obj.rel, obj.vel = (100.0, 60.0), (2.0, 1.0), (4.0, 2.0)
    obj.lost = obj.outside = True
    obj.weak, obj.sure, obj._lost_for = 5, 7, 9
    obj._way = [(90.0, 54.0, 0.7)] * 4
    obj.put((40, 30))
    assert obj.pos == (40.0, 30.0) and obj.rel == obj.vel == (0.0, 0.0)
    assert not obj.lost and not obj.outside
    assert (obj.weak, obj.sure, obj._lost_for) == (0, 0, 0)
    assert obj._way == [], "where it stood before says nothing about the new place"


def _seen(ground, cx, cy, angle=0.0, zoom=1.0, thing=None, noise=1.5, rng=None):
    """The 640-px frame over the ground around (cx, cy): the camera rolled by `angle` (rad) and `zoom` times nearer,
    a thing painted in (x, y on the ground, its size in ground px, its brightness)."""
    ys, xs = np.mgrid[0 : H * K, 0 : W * K].astype(np.float32)
    u, v = ((xs + 0.5) / K - W / 2) / zoom, ((ys + 0.5) / K - H / 2) / zoom
    c, s = np.cos(angle), np.sin(angle)
    gx = np.clip(cx + c * u - s * v, 0, ground.shape[1] - 2)
    gy = np.clip(cy + s * u + c * v, 0, ground.shape[0] - 2)
    x0, y0 = gx.astype(int), gy.astype(int)
    fx, fy = gx - x0, gy - y0
    out = (
        ground[y0, x0] * (1 - fx) * (1 - fy)
        + ground[y0, x0 + 1] * fx * (1 - fy)
        + ground[y0 + 1, x0] * (1 - fx) * fy
        + ground[y0 + 1, x0 + 1] * fx * fy
    )
    if thing is not None:
        tx, ty, size, tone = thing
        out = np.where((np.abs(gx - tx) <= size / 2) & (np.abs(gy - ty) <= size / 2), tone, out)
        out = np.where((np.abs(gx - tx) <= size / 5) & (np.abs(gy - ty) <= size / 5), tone - 70, out)
    if noise and rng is not None:
        out = out + rng.normal(0, noise, out.shape)
    return np.clip(out, 0, 255).astype(np.float32)


def _flown(steps, where, camera, size, ground=None):
    """A thing goes `where(i)` (x, y on the ground) while the camera does `camera(i)` (the roll, rad; how many times
    nearer): the tracker, the mark's error against the thing in working px, and «lost», every frame."""
    ground = _ground(seed=3) if ground is None else ground
    rng = np.random.default_rng(4)
    tracker = ot.TargetTracker()
    errors, lost = [], []
    for i in range(steps):
        (x, y), (angle, zoom) = where(i), camera(i)
        c, s = np.cos(angle), np.sin(angle)
        dx, dy = (x - 600.0) * zoom, (y - 600.0) * zoom
        at = (W / 2 + c * dx + s * dy, H / 2 - s * dx + c * dy)  # the thing in the frame, working px
        if i == 0:
            tracker.aim(at[0] / W, at[1] / H)
        full = _seen(ground, 600.0, 600.0, angle, zoom, (x, y, size, 235.0), rng=rng)
        pos = tracker.update(_small(full), full)
        errors.append(float(np.hypot(pos[0] * W - at[0], pos[1] * H - at[1])))
        lost.append(bool(tracker.lost))
    return tracker, errors, lost


def test_a_walker_among_look_alikes_is_followed_while_the_drone_rolls():
    # a city from above: still things that look like the walker all along its way, and the picture turning under the
    # drone's roll — the ground is laid onto itself turned, and what still moves over it is the walker
    tracker, errors, lost = _flown(
        200,
        where=lambda i: (606.0 + 0.3 * i, 596.0 + 0.12 * i),
        camera=lambda i: (np.radians(6.0) * np.sin(i / 12.0), 1.0),
        size=3.0,
        ground=_look_alikes(3.0, 6.0, 3.5),
    )
    assert tracker.moving and not any(lost)
    assert max(errors[60:]) < 2.5, max(errors[60:])


def test_a_thing_that_turns_off_its_way_is_followed():
    # (m-turn of the bench: it drives a quarter of a circle)
    def where(i):
        turn = min(i, 150) / 150 * np.pi / 2
        return 606.0 + 40.0 * np.sin(turn), 596.0 + 40.0 * (1 - np.cos(turn)) + 0.4 * max(0, i - 150)

    tracker, errors, lost = _flown(210, where, camera=lambda i: (0.0, 1.0), size=4.0)
    assert tracker.moving and not any(lost)
    assert max(errors[60:]) < 2.5, max(errors[60:])


def test_a_thing_that_grows_as_the_drone_comes_nearer_is_followed():
    # (m-grow of the bench: the whole picture grows as the drone comes nearer while the thing drives) the mark stays
    # ON the thing while it has grown by a third. KNOWN WEAKNESS beyond that (here from 1.37 times on): its size and
    # its look are measured once, at the click, and no more fit — the mark stays behind
    def grown(i):
        return 1.0 + 0.5 * i / 180

    tracker, errors, lost = _flown(
        125, where=lambda i: (606.0 + 0.4 * i, 596.0 + 0.15 * i), camera=lambda i: (0.0, grown(i)), size=5.0
    )
    assert tracker.moving and not any(lost)
    on_it = [e <= 0.5 * 5.0 * grown(i) + 1.0 for i, e in enumerate(errors)]
    assert all(on_it[30:]), [i for i, on in enumerate(on_it) if not on]


# THE WIDE LOOK (Strangers): what moves far from the object is seen long before it comes near, each on a way of its own.


def _two(steps, other, size=3.0, speed=(0.3, 0.12), shake=0.0, person=False):
    """The clicked thing drives, `other(i)` → another thing (x, y from the clicked one's start, size, tone) or None;
    the camera shakes by `shake` working px a frame. → (tracker, errors, the frames a stranger was known in, how
    far the other was from the clicked one when it first was)."""
    ground = _ground(seed=3)
    rng = np.random.default_rng(4)
    tracker = ot.TargetTracker()
    tx, ty = 606.0, 596.0
    tracker.aim((tx - 600.0 + W / 2) / W, (ty - 600.0 + H / 2) / H)
    errors, known, first = [], [], None
    for i in range(steps + 1):
        cx, cy = 600.0 + shake * rng.uniform(-1, 1), 600.0 + shake * rng.uniform(-1, 1)
        x, y = tx + speed[0] * i, ty + speed[1] * i
        things = [(x, y, size, 235.0)]
        if person:  # (two legs that swing: its picture changes with every step)
            swing = 0.8 * np.sin(i / 3.0)
            things = [(x, y - 1.0, 2.0, 235.0), (x - swing, y + 1.0, 1.0, 235.0), (x + swing, y + 1.0, 1.0, 235.0)]
        there = other(i) if other else None
        if there is not None:
            things.insert(0, (tx + there[0], ty + there[1], there[2], there[3]))
        full = _full(ground, cx, cy, things, 1.5, rng)
        pos = tracker.update(_small(full), full)
        errors.append(float(np.hypot(pos[0] * W - (x - cx + W / 2), pos[1] * H - (y - cy + H / 2))))
        if any(way.stranger for way in tracker.obj.strangers.ways):
            known.append(i)
            if first is None and there is not None:
                first = float(np.hypot(tx + there[0] - x, ty + there[1] - y))
    return tracker, errors, known, first


# (how the other one goes, from the clicked thing's start: x0, y0, its speed x, y, its size, its brightness)
BESIDE = (
    ("overtakes it along its own way", (-60.0, -24.0, 1.0, 0.4, 5.0, 60.0)),
    ("overtakes it, as bright as itself", (-60.0, -24.0, 1.0, 0.4, 4.0, 235.0)),
    ("comes towards it and passes beside", (95.0, 42.0, -0.7, -0.28, 5.0, 60.0)),
    ("rides the same way beside it", (-50.0, -15.0, 0.8, 0.32, 5.0, 60.0)),
    ("crosses its way", (30.0, -48.0, 0.0, 0.6, 5.0, 60.0)),
)


@pytest.mark.parametrize("name,way", BESIDE, ids=[b[0] for b in BESIDE])
def test_another_thing_that_moves_is_known_for_a_stranger_long_before_it_comes_near(name, way):
    x0, y0, vx, vy, size, tone = way
    tracker, errors, known, first = _two(200, lambda i: (x0 + vx * i, y0 + vy * i, size, tone))
    assert first is not None and first > 12.0, (name, first)  # (the object's own reach is under 4 px)
    assert not tracker.lost and errors[-1] < 2.0, (name, errors[-1])


def test_a_shaking_camera_alone_makes_no_stranger():
    # (a shake moves everything at once: nothing in it begins somewhere and goes on from there)
    tracker, errors, known, _ = _two(200, None, shake=1.5)
    assert not known, known
    assert tracker.moving and errors[-1] < 2.0, errors[-1]


def test_a_small_thing_and_a_walking_person_are_followed_with_no_stranger_made_of_them():
    for kw in ({"size": 2.0}, {"person": True, "speed": (0.15, 0.06)}):
        tracker, errors, known, _ = _two(200, None, **kw)
        assert not known, (kw, known)
        assert tracker.moving and max(errors[60:]) < 2.5, (kw, max(errors[60:]))
