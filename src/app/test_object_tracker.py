"""«Супровід об'єкта» (object_tracker.py): the mark follows a thing that MOVES over the ground, and still ground is
followed exactly as before (zone_tracker.ZoneTracker)."""

import os

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import object_tracker as ot  # noqa: E402
import zone_tracker as zt  # noqa: E402
from test_zone_tracker import _ground as _made_ground  # noqa: E402

W, H = zt.WORK_WIDTH, 180
K = 2  # the frame's own pixels a working pixel (a 640-px frame: quick to make)


def _ground(seed=1):
    """The made-up field of test_zone_tracker, made once a seed: nothing here writes into it."""
    if seed not in _GROUNDS:
        _GROUNDS[seed] = _made_ground(seed=seed)
        _GROUNDS[seed].setflags(write=False)
    return _GROUNDS[seed]


_GROUNDS: dict = {}
_BARE: dict = {}  # the last bare frames of _full: a camera that stands shows the same ground in every frame


def _grid():
    """Where the middles of the frame's own pixels are, in working px from the frame's corner: (x of a row, y of a
    column). Made once: making it anew for every frame was most of what these tests cost."""
    if not _GRID:
        _GRID.append((np.arange(W * K, dtype=np.float32) + 0.5) / K)
        _GRID.append((np.arange(H * K, dtype=np.float32) + 0.5) / K)
    return _GRID


_GRID: list = []


def _between(ground, gx, gy):
    """The ground between its pixels at (gx, gy), both of the frame's shape."""
    x0, y0 = gx.astype(np.intp), gy.astype(np.intp)
    fx, fy = gx - x0, gy - y0
    flat, at = ground.reshape(-1), y0 * ground.shape[1] + x0
    return (
        flat[at] * (1 - fx) * (1 - fy)
        + flat[at + 1] * fx * (1 - fy)
        + flat[at + ground.shape[1]] * (1 - fx) * fy
        + flat[at + ground.shape[1] + 1] * fx * fy
    )


def _full(ground, cx, cy, thing=None, noise=0.0, rng=None):
    """The camera's frame at its own size (K·W × K·H) over the ground around (cx, cy) (ground px = working px), a
    thing painted in: (x, y on the ground, its size in ground px, its brightness), or several of them (the last one
    on top). The camera is not turned here, so a row and a column are counted once and laid over each other."""
    xs, ys = _grid()
    gx = np.clip(cx + xs - W / 2, 0, ground.shape[1] - 2)
    gy = np.clip(cy + ys - H / 2, 0, ground.shape[0] - 2)
    key = (id(ground), float(cx), float(cy))
    if key not in _BARE:
        if len(_BARE) >= 4:
            _BARE.clear()
        x0, y0 = gx.astype(np.intp), gy.astype(np.intp)
        fx, fy = (gx - x0)[None, :], (gy - y0)[:, None]
        rows, cols = y0[:, None], x0[None, :]
        _BARE[key] = (
            ground,  # (kept, so that its id stays its own)
            ground[rows, cols] * (1 - fx) * (1 - fy)
            + ground[rows, cols + 1] * fx * (1 - fy)
            + ground[rows + 1, cols] * (1 - fx) * fy
            + ground[rows + 1, cols + 1] * fx * fy,
        )
    out = _BARE[key][1].copy()
    for tx, ty, size, tone in (thing,) if thing is not None and np.ndim(thing[0]) == 0 else thing or ():
        for part, paint in ((size / 2, tone), (size / 5, tone - 70 if tone > 128 else tone + 70)):
            down, along = np.flatnonzero(np.abs(gy - ty) <= part), np.flatnonzero(np.abs(gx - tx) <= part)
            if len(down) and len(along):
                out[down[0] : down[-1] + 1, along[0] : along[-1] + 1] = paint
    if noise and rng is not None:
        out = out + rng.normal(0, noise, out.shape)
    return np.clip(out, 0, 255).astype(np.float32)


def _small(full):
    h, w = full.shape
    return full.reshape(h // K, K, w // K, K).mean((1, 3))


HISTORY = 30  # frames the station has seen before a click: the video runs for a while before anybody clicks on it


def _drive(
    steps,
    size=3.0,
    speed=(0.6, 0.25),
    pan=(0.0, 0.0),
    hidden=(),
    tracker=None,
    noise=1.5,
    ground=None,
    history=HISTORY,
):
    """A thing drives over the ground while the camera pans: the tracker's error against the thing, working px.
    `history`: the frames the station saw before the click (the thing drove and the camera panned then too); 0: a click
    in the video's first moment, or right after a pause."""
    ground = _ground(seed=3) if ground is None else ground
    rng, earlier = np.random.default_rng(4), np.random.default_rng(5)
    tracker = tracker or ot.TargetTracker()
    cx, cy = 600.0, 600.0
    tx, ty = cx + 6.0, cy - 4.0
    tracker.aim((tx - cx + W / 2) / W, (ty - cy + H / 2) / H)
    before = [
        _small(
            _full(
                ground,
                600.0 + pan[0] * i,
                600.0 + pan[1] * i,
                (tx + speed[0] * i, ty + speed[1] * i, size, 235.0),
                noise,
                earlier,
            )
        )
        for i in range(-history, 0)
    ]
    errors, lost = [], []
    for i in range(steps + 1):
        cx, cy = 600.0 + pan[0] * i, 600.0 + pan[1] * i
        x, y = tx + speed[0] * i, ty + speed[1] * i
        seen = not any(a <= i < b for a, b in hidden)
        full = _full(ground, cx, cy, (x, y, size, 235.0) if seen else None, noise, rng)
        pos = tracker.update(_small(full), full, before if i == 0 else None)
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

    def update(self, frame, luma=None, before=None):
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


def test_the_frames_own_size_changing_keeps_the_object():
    # another preset in flight (or a frame without its luma): the object's place and motion are in the frame's pixels
    ground = _ground(seed=3)
    tracker = ot.TargetTracker()
    tracker.aim((W / 2 + 6) / W, (H / 2 - 4) / H)
    before = [
        _small(_full(ground, 600.0, 600.0, (606.0 + 0.5 * i, 596.0 + 0.2 * i, 5.0, 235.0))) for i in range(-HISTORY, 0)
    ]
    for i in range(200):
        x, y = 606.0 + 0.5 * i, 596.0 + 0.2 * i
        full = _full(ground, 600.0, 600.0, (x, y, 5.0, 235.0))
        luma = full if i < 80 else full.reshape(H, 2, W, 2).mean((1, 3)) if i < 140 else None
        pos = tracker.update(_small(full), luma, before if i == 0 else None)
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
    xs, ys = _grid()
    u, v = xs[None, :] - W / 2, ys[:, None] - H / 2
    c, s = np.cos(angle), np.sin(angle)
    gx = np.clip(600 + c * u - s * v, 0, ground.shape[1] - 2)
    gy = np.clip(600 + s * u + c * v, 0, ground.shape[0] - 2)
    out = _between(ground, gx, gy)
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


class _BlindOnce(ot.TargetTracker):
    """One frame comes without the ground's motion known (`ground`), or without the frame's own luma."""

    def __init__(self, at, ground):
        super().__init__()
        self.at, self.blind_ground, self.count = at, ground, 0

    def update(self, frame, luma=None, before=None):
        self.count += 1
        if self.count != self.at:
            return super().update(frame, luma, before)
        if not self.blind_ground:
            return super().update(frame, None, before)
        real = self.obj.update
        self.obj.update = lambda img, moved=None, ground=None, work=None: real(img, None, ground, work)
        try:
            return super().update(frame, luma, before)
        finally:
            self.obj.update = real


@pytest.mark.parametrize(
    "at,ground,size",
    (
        (5, True, 3.0),
        (5, True, 2.0),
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


class _Judged(ot.TargetTracker):
    """Notes in which frames (0: the click's own) the judge of motion worked."""

    def __init__(self):
        super().__init__()
        self.judged = []

    def update(self, frame, luma=None, before=None):
        pos = super().update(frame, luma, before)
        self.judged.append(self.obj.judges)
        return pos


def test_with_the_frames_before_the_click_the_judge_of_motion_works_at_once():
    tracker, errors, _ = _drive(120, tracker=_Judged())
    assert all(tracker.judged[3:]), tracker.judged.index(False, 3)
    assert tracker.moving and tracker.obj.left and max(errors[60:]) < 2.0, max(errors[60:])


def test_a_click_with_no_frames_before_it_has_no_judge_of_motion_until_enough_were_seen():
    # the video's first moment, or right after a pause (zone_tracker.Before forgets what came before one): a judge
    # that has not seen who came to the click's place would take a passer's motion for the clicked thing's own. It
    # is silent for ot.WATCHED frames (0.8 s) — the look alone holds the mark meanwhile — and works after them
    tracker, errors, _ = _drive(120, tracker=_Judged(), history=0)
    assert not any(tracker.judged[: ot.WATCHED - 1]), tracker.judged.index(True)
    assert all(tracker.judged[ot.WATCHED + 4 :]), tracker.judged
    assert tracker.moving and tracker.obj.left and max(errors[60:]) < 2.0, max(errors[60:])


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
    xs, ys = _grid()
    u, v = (xs[None, :] - W / 2) / zoom, (ys[:, None] - H / 2) / zoom
    c, s = np.cos(angle), np.sin(angle)
    gx = np.clip(cx + c * u - s * v, 0, ground.shape[1] - 2)
    gy = np.clip(cy + s * u + c * v, 0, ground.shape[0] - 2)
    out = _between(ground, gx, gy)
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


# «It stood at the click and then drove off» (the review of PR #987): the pilot clicks a PART of a vehicle (its roof),
# the object's size is that part's. In the wide look the rest of the vehicle makes a change BEHIND the mark, where the
# pictures compared (10 and 20 frames back) both had the vehicle. That change was taken for a stranger at the object,
# the judge stopped carrying the mark and it stayed where the vehicle had stood (1280 px, a 4-px vehicle at 0.5 px a
# frame: the last second 0 % on it, 100 % now — target_bench/stood.py --stills … --first).
def _trailed(aside, trail=True, frames=60):
    """The wide look's ways when, once the object drives, a change follows it 6 px behind (`aside`: 6 px beside it)."""
    look = ot.Strangers()
    own = 2.0
    marks = [(20.0 + 0.5 * i, 40.0) for i in range(frames)]
    for i, (x, y) in enumerate(marks):
        other = (x, y + 6.0) if aside else (x - 6.0, y)
        back = [marks[max(0, i - 10)], marks[max(0, i - 20)]] if trail else []
        found = [(x, y, 3.0)] + ([(other[0], other[1], 3.0)] if i >= 20 else [])
        look._follow(found, (x, y), own, (0.0, 0.0, 96), back)
    return look.ways


def test_a_change_trailing_the_object_where_it_just_was_is_its_own_doing():
    ways = _trailed(aside=False)
    assert len(ways) == 2 and all(way.own and not way.stranger for way in ways), [(w.own, w.stranger) for w in ways]


def test_a_thing_going_beside_the_object_is_still_a_stranger():
    # (the same 6 px from the mark, but not where the object was: it came from somewhere else)
    ways = _trailed(aside=True)
    assert sorted(way.stranger for way in ways) == [False, True], [(w.own, w.stranger) for w in ways]


def test_without_the_objects_trail_the_change_behind_it_is_a_stranger():
    # (what the rule is for: this is how the look read it before)
    ways = _trailed(aside=False, trail=False)
    assert any(way.stranger for way in ways)


def test_the_far_end_of_the_object_going_ahead_of_the_mark_is_a_part_of_it():
    # A car clicked on its roof: its nose moves ahead of the mark, beyond the reach of the part clicked and not on its
    # trail, so it is not the object's own motion. It keeps its place on the object's line while the object goes: a
    # part of it, never a stranger (640, forest, a 6-px car that stood 5 s: the last half second 37 % held, 80 % now).
    look = ot.Strangers()
    for i in range(60):
        x, y = 20.0 + 0.5 * i, 40.0
        look._follow([(x, y, 3.0), (x + 4.0, y, 3.0)], (x, y), 2.0, (0.0, 0.0, 96))
    assert len(look.ways) == 2 and not any(way.stranger for way in look.ways), [(w.own, w.stranger) for w in look.ways]
    assert sorted(way.own for way in look.ways) == [False, True]  # (the rule itself, not «born the object's own»)


def test_a_thing_ahead_of_the_object_that_goes_its_own_way_is_a_stranger():
    # (the same place ahead of the mark, but it does not keep it: it goes twice as fast)
    look = ot.Strangers()
    for i in range(60):
        x, y = 20.0 + 0.5 * i, 40.0
        look._follow([(x, y, 3.0), (x + 4.0 + 0.5 * i, y, 3.0)], (x, y), 2.0, (0.0, 0.0, 96))
    assert sorted(way.stranger for way in look.ways) == [False, True], [(w.own, w.stranger) for w in look.ways]


def _turned_unseen(aside, frames=40):
    """The wide look's ways when the object's motion is not seen for 6 frames, the object turns meanwhile (the mark
    follows it by its look), and its motion shows again `aside` px beside the mark."""
    look = ot.Strangers()
    x, y = 20.0, 20.0
    for i in range(frames):
        x, y = (x + 2.0, y) if i < 12 else (x, y + 2.0)
        found = [] if 10 <= i < 16 else [(x + (aside if i >= 16 else 0.0), y, 3.0)]
        look._follow(found, (x, y), 2.0, (0.0, 0.0, 96))
    return look.ways


def test_the_objects_motion_unseen_for_a_while_is_taken_up_again_where_the_object_is_by_now():
    # Beside the mark and beyond its reach a motion born anew is not the object's own; the way of its motion, gone
    # straight on meanwhile, is 12 px off. It is taken up again by that way all the same: found near the MARK — and
    # that way, only THOUGHT to be 12 px off the object, is still its own: it was not SEEN there. (Either rule taken
    # out, the object's motion is a stranger sitting on the object.)
    ways = _turned_unseen(aside=2.5)
    assert len(ways) == 1 and ways[0].own and not ways[0].stranger, [(w.own, w.stranger, w.hits) for w in ways]


def test_the_objects_way_seen_going_off_while_the_object_stays_is_not_its_own():
    look = ot.Strangers()
    for i in range(40):
        look._follow([(20.0 + 0.5 * i, 20.0, 3.0)], (20.0, 20.0), 2.0, (0.0, 0.0, 96))
    assert [(way.own, way.stranger) for way in look.ways] == [(False, True)]


def _leaving(blocks, pos=None, vel=(0.0, 0.0), tail=(20.0, 20.0)):
    """The object's part of the judge of motion (`_see_it_leave`) shown, frame after frame, a 4×4 block that moves at
    each of `blocks` (its middle; samples = working px = pixels here). The object is 4 px, has left its place, and its
    motion was last seen at `tail`."""
    t = ot.ObjectTracker()
    t.size, t.k, t.step, t.step0, t.pos, t.vel = 4.0, 1.0, 1.0, 1.0, pos, vel
    t._corner = (0.0, 0.0)
    mv = t.moves
    mv.step, mv.ax, mv.ay, mv.forgot, mv.left = 1.0, 0.0, 0.0, False, True
    t._anew, t._tail, t._origin, t._blob = False, tail, tail, tail
    for bx, by in blocks:
        changed = np.zeros((64, 64))
        changed[int(by) - 2 : int(by) + 2, int(bx) - 2 : int(bx) + 2] = 100.0
        t._changed = (changed, 0.0, 100.0)
        t._see_it_leave()
    return t


def test_the_objects_motion_is_never_followed_back_onto_where_it_was():
    # It went 12 px from the tail of its way; then what moves steps back a pixel a frame (the place it left differs
    # from the click's picture for good). A pixel back from where it was found LAST each frame, the motion walked all
    # the way back and stayed (1280, forest, a 4-px car from standing: 11 % held).
    t = _leaving([(20.0 + d, 20.0) for d in (4, 8, 12, 11, 10, 9, 8, 7, 6, 5, 4)])
    assert t._blob[0] - 20.0 >= 10.0, t._blob
    assert t._born is None  # (nothing of its own moves this frame: the mark is not carried)


def test_having_left_its_motion_is_also_what_moves_where_the_object_is_by_now():
    # Its motion was last seen 22 px back (a quick object, and the judge's pictures began anew meanwhile); the mark
    # went on by its look and its speed. What moves THERE is its motion (640, fox, a 4-px car at 2 px a frame: 27 %
    # held, 67 % with no judge of motion at all).
    t = _leaving([(42.0, 20.0)], pos=(40.0, 20.0), vel=(2.0, 0.0))
    assert t._born is not None and abs(t._born[0] - 42.0) <= 1.5 and abs(t._born[1] - 20.0) <= 1.5, t._born
    # (… and not whatever moves that far from where its motion was: the same block with the object not there)
    assert _leaving([(42.0, 20.0)], pos=(40.0, 40.0), vel=(0.0, 2.0))._born is None


def _carried(frames, size=6.0):
    """The mark carried by its motion (`ObjectTracker._carry`) frame after frame. Each of `frames`: where the motion
    is strongest, where the look at the click is found in the picture (None: nowhere, a smeared frame), which way the
    motion goes (None: not known), and the object's size against its size at the click. The places the mark is put
    at (samples = working px = pixels here) and whether anything saw it there. At the first frame the mark's own look
    has it where the click's look is; it is held to go on from where it was put last."""
    t = ot.ObjectTracker()
    t.size, t.k, t.step0 = size, 1.0, 1.0
    out, at = [], None
    for i, (born, seen, heading, scale) in enumerate(frames):
        scores = np.full((81, 81), 0.3)
        if seen is not None:
            scores[int(round(seen[1])), int(round(seen[0]))] = 0.9
        t.step = scale
        t._first_at = (scores, 40.0, 40.0, 1.0, 40)
        t._born, t._heading = born, heading
        x, y, best = (seen[0], seen[1], 0.9) if i == 0 else (born[0], born[1], 0.3)
        gx, gy = (x, y) if at is None else at
        out.append(t._carry(x, y, best, (0.0, 0.0, 0.3, 0.0), False, gx, gy))
        at = out[-1][:2]
    return t, out


def test_carried_by_its_motion_the_mark_stays_on_the_place_clicked_not_where_the_motion_is_strongest():
    # A 6-px car clicked in its middle drives a pixel a frame. Where its motion is strongest is its nose, 6 px ahead
    # of the place clicked, or its middle, hopping between the two. The mark put onto that point stood on the nose
    # half the time, its look was renewed there, and once the motion was not seen it stayed on that edge and slipped
    # to the ground beside (640, fox, 6 px at 0.5 px a frame, shaking: 43 % held from the worst click, 94 % with no
    # judge of motion at all). The look at the click, found within the object's body of where the motion and the way
    # remembered put it, says where the place clicked is — sure or not among the look-alikes farther off.
    nose = [6.0, 6.0, 0.0, 6.0, 0.0, 0.0, 6.0, 5.0, 1.0, 6.0]
    frames = [((20.0 + i + ahead, 40.0), (20.0 + i, 40.0), (1.0, 0.0), 1.0) for i, ahead in enumerate(nose)]
    _, put = _carried(frames)
    for i, (x, y, seen) in enumerate(put):
        assert seen and abs(x - (20.0 + i)) <= 1.0 and abs(y - 40.0) <= 1.0, (i, x, y)


def test_a_place_that_looks_the_same_a_jump_away_from_the_marks_way_is_not_the_place_clicked():
    # The fifth cure, its first half. A 2-px car (1280, the owner's recording): for 145 frames the mark is on it to
    # the pixel. Then the look at the click — never better on it than on the ground around — is found, GOOD, on a
    # patch of ground 4 px aside: within a whole object of where the motion is strongest, so it was taken for the
    # place clicked in that ONE frame, and the mark stood beside the car from then on (52 % held where 97 % were;
    # the same with a passer beside a standing thing, who then took the mark). The place clicked cannot jump: found
    # farther from where the mark should have got to than a frame's jump (JUMP), it is another place.
    frames = [((20.0 + i, 40.0), (20.0 + i, 40.0), (1.0, 0.0), 1.0) for i in range(4)]
    frames += [((24.0, 40.0), (24.0, 43.0), (1.0, 0.0), 1.0)]  # (the patch: 3 px aside, the car's body ends at 2.5)
    _, put = _carried(frames, size=2.0)
    assert put[-1] == (24.0, 40.0, False), put
    # (… and a way not yet measured for PROVEN frames in a row puts nothing: the mark goes where the motion is)
    _, put = _carried(frames[2:], size=2.0)
    assert put[-1] == (24.0, 40.0, True), put
    # … while a step of the kind the mark makes every frame is followed as before
    frames[-1] = ((24.0, 40.0), (24.0, 41.0), (1.0, 0.0), 1.0)
    _, put = _carried(frames, size=2.0)
    assert put[-1] == (24.0, 41.0, True), put


def test_the_way_remembered_puts_the_mark_alone_for_a_few_frames_only_and_no_look_is_renewed_there():
    # The fifth cure, its second half. The motion's point stays on the nose; the look at the click is found in the
    # first frames and then in none (a smear): the mark goes on 6 px behind the point, where the place clicked is —
    # for PAUSE frames, each of them said NOT seen (the look is not renewed where nothing saw the object). A way
    # trusted without end put the mark wrong for 26 frames, its look renewed on the ground all the while, and the
    # mark 57 px off without a word (1280, city, a small car in a shaking picture). Then the way is forgotten and
    # the mark goes where the motion is, as before.
    frames = [((26.0 + i, 40.0), (20.0 + i, 40.0) if i < 3 else None, (1.0, 0.0), 1.0) for i in range(8)]
    t, put = _carried(frames)
    for i, (x, y, seen) in enumerate(put[: 3 + ot.PAUSE]):
        assert abs(x - (20.0 + i)) <= 1.0 and abs(y - 40.0) <= 1.0, (i, x, y)
        assert seen == (i < 3), (i, seen)
    assert put[3 + ot.PAUSE] == (26.0 + 3 + ot.PAUSE, 40.0, True) and t._offset is None, put
    # (a way measured in fewer frames than PROVEN is not trusted at all)
    frames = [((26.0 + i, 40.0), (20.0 + i, 40.0) if i < 2 else None, (1.0, 0.0), 1.0) for i in range(4)]
    _, put = _carried(frames)
    assert put[2] == (28.0, 40.0, True), put


def test_nothing_is_measured_in_a_frame_the_pictures_motion_is_not_known():
    # (a jolt: where the mark should have got to is not known, so nothing says the place found is the place clicked)
    t = ot.ObjectTracker()
    t.size, t.k, t.step0, t.step = 6.0, 1.0, 1.0, 1.0
    scores = np.full((81, 81), 0.3)
    scores[40, 41] = 0.9
    t._first_at = (scores, 40.0, 40.0, 1.0, 40)
    t._offset, t._proven, t._born, t._heading = (-4.0, 0.0, None), ot.PROVEN, (45.0, 40.0), None
    assert t._carry(41.0, 40.0, 0.9, (0.0, 0.0, 0.3, 0.0), False, 41.0, 40.0, False) == (45.0, 40.0, True)
    assert t._proven == 0


def test_the_look_now_says_the_place_in_a_frame_the_look_at_the_click_is_not_found_and_the_way_stays():
    # The motion's point hops from the object's middle to its nose (5 px ahead) in frames the look at the click is
    # not found: the way remembered — from the MIDDLE — would put the mark 5 px ahead of the place clicked, and the
    # look be renewed there (640, fox, 6 px, shaking, the click a pixel aside: 39 % held). The look now, sure within
    # the object's body of that place, has it; the way remembered is not measured by it.
    t = ot.ObjectTracker()
    t.size, t.k, t.step0, t.step = 6.0, 1.0, 1.0, 1.0
    t._first_at = (np.full((81, 81), 0.3), 40.0, 40.0, 1.0, 40)
    t._offset, t._proven, t._born, t._heading = (0.0, 0.0, None), ot.PROVEN, (45.0, 40.0), None
    assert t._carry(41.0, 40.0, 0.9, (0.0, 0.0, 0.3, 0.0), False, 41.0, 40.0) == (41.0, 40.0, True)
    assert t._offset == (0.0, 0.0, None)
    # (not sure, or farther than its body from where the way puts it: a look-alike — the mark goes by the way)
    assert t._carry(41.0, 40.0, 0.6, (0.0, 0.0, 0.3, 0.0), False, 41.0, 40.0) == (45.0, 40.0, False)
    assert t._carry(38.0, 40.0, 0.9, (0.0, 0.0, 0.3, 0.0), False, 41.0, 40.0) == (45.0, 40.0, False)


def test_the_way_remembered_turns_and_grows_with_the_object():
    # It is remembered along the object's heading and in the object's own size: the car turns a quarter (its nose is
    # now BELOW its middle) and the drone comes nearer (it is half as big again), the look not found meanwhile.
    t, put = _carried(
        [((46.0, 40.0), (40.0, 40.0), (1.0, 0.0), 1.0)] * ot.PROVEN
        + [((40.0, 46.0), None, (0.0, 1.0), 1.0), ((40.0, 49.0), None, (0.0, 1.0), 1.5)]
    )
    for x, y, _ in put:
        assert abs(x - 40.0) <= 1.0 and abs(y - 40.0) <= 1.0, put


def test_a_mark_too_far_from_the_motion_to_be_on_the_same_thing_is_put_onto_the_motion():
    # (its look stayed behind on ground that looks the same while the object walked off: farther from where the
    # motion is than the object's own body reaches — nothing is remembered, the mark goes where the motion is)
    t, put = _carried([((40.0, 40.0), (28.0, 40.0), (1.0, 0.0), 1.0), ((41.0, 40.0), None, (1.0, 0.0), 1.0)])
    assert put == [(40.0, 40.0, True), (41.0, 40.0, True)], put


def test_a_jump_to_another_place_is_not_taken_for_the_objects_speed(monkeypatch):
    # A thing crosses right over the followed one: for a frame its look is found, sure, 12 px aside (a place that
    # looks the same), and the next frames nowhere. The jump was held to be no travel (step_own) and yet counted into
    # its speed: the mark then went on «as it moved» 3 px a frame along the jump, 80 px off by the time the object
    # showed again, and lost (tools/target_bench, movers, «its way crossed»: held only while its look happened to be
    # a hair's breadth surer there).
    monkeypatch.setattr(ot, "MOVES", 0.0)  # (no judge of motion: the mark goes by its look alone, as in that frame)
    rels = []
    for near in (True, False):
        ground, rng = _ground(seed=3), np.random.default_rng(4)
        tracker = ot.TargetTracker()
        tracker.aim(0.5, 0.5)
        for i in range(41):
            aside = (6.0, 5.0) if i == 40 else (0.0, 0.0)
            full = _full(ground, 600.0, 600.0, (600.0 + 0.6 * i + aside[0], 600.0 + aside[1], 3.0, 235.0), 1.5, rng)
            tracker.update(_small(full), full)
            if i == 39:
                obj = next(v for v in vars(tracker).values() if isinstance(v, ot.ObjectTracker))
                rel = obj.rel
                assert np.hypot(rel[0] - 0.6 * K, rel[1]) < 0.3 * K and obj.sure > 0, (rel, obj.sure)
                obj._strangers = ot.BORN_ALONE if near else 0  # (another thing that moves has just been at it)
        assert np.hypot(obj.pos[0] - K * (W / 2 + 24.0 + 6.0), obj.pos[1] - K * (H / 2 + 5.0)) < 1.5 * K, obj.pos
        assert obj.step_own is None
        rels.append((rel, obj.rel))
    assert rels[0][1] == rels[0][0], rels
    # (with nobody near, a jump is how a mark left behind on the ground gets to know its speed: as before)
    assert rels[1][1] != rels[1][0], rels


# The drone flies up to a STANDING thing (the review of PR #987, the last find). With the frames before the click the
# judge of motion works from the click on, and its first picture is the click's own: as the picture grew or rolled
# beyond what one picture is laid onto another by, the old one was compared all the same — the click's place
# «changed», the look of a thing that left it, and the mark was carried off a thing that stood (640, real ground: 22 %
# held, then «lost»; 100 % with no judge). A picture that does not lie on the new one is taken anew.
def _place_changes(camera, leave=0.0, frames=60, side=40, size=6.0, jolt=0.0):
    """What Moves reads at the click's place, every frame (None: nothing to read): a thing of `size` px stands in the
    middle of the picture (or drives off, `leave` px a frame) while the camera does `camera(i)`: (its roll, rad; how
    many times nearer than at the click). `jolt`: from the tenth frame on the picture lies this many samples aside,
    and nobody tells."""
    ground, moves, read = _ground(seed=5), ot.Moves(), []
    u = np.arange(side, dtype=np.float32) - (side - 1) / 2
    for i in range(frames):
        angle, zoom = camera(i)
        c, s = np.cos(angle), np.sin(angle)
        ux, vy = u[None, :] / zoom, u[:, None] / zoom
        gx, gy = 520 + c * ux - s * vy + (jolt if i >= 10 else 0.0), 520 + s * ux + c * vy
        x = 520 + leave * i
        picture = _between(ground, gx, gy)
        picture = np.where((np.abs(gx - x) <= size / 2) & (np.abs(gy - 520) <= size / 2), 240.0, picture)
        picture = np.where((np.abs(gx - x - 1) <= size / 5) & (np.abs(gy - 519.5) <= size / 5), 150.0, picture)
        moves.see(picture.astype(np.float32), 100.0, 100.0, 1.0, (0.0, 0.0), (16, 8), core=6)
        read.append(None if moves.ghost is None else moves.ghost[0])
    return read


@pytest.mark.parametrize(
    "camera",
    [
        lambda i: (0.0, 1.0 + 0.01 * i),  # the drone comes nearer: 1.6 times in two seconds
        lambda i: (0.0, 1.0 / (1.0 + 0.01 * i)),  # … flies away
        lambda i: (0.012 * i, 1.0),  # … rolls (41° in two seconds)
    ],
    ids=["nearer", "away", "roll"],
)
def test_the_camera_coming_nearer_going_away_or_rolling_is_not_the_thing_leaving_its_place(camera):
    left = _place_changes(lambda i: (0.0, 1.0), leave=0.3)[-1]  # (what a thing that really drove off reads there)
    assert left > 20.0, left
    stood = [value for value in _place_changes(camera) if value is not None]
    assert len(stood) > 40, "the place is still read most of the time"
    assert max(stood) < 0.25 * left, (max(stood), left)


def test_a_jolt_nobody_told_of_is_neither_the_thing_leaving_nor_the_camera_turning():
    # The picture jumps 6 samples between two frames and the ground's motion says nothing of it (farther than the old
    # picture is looked for). Laid on by the known shift alone, the click's place «changed» as much as a thing's
    # leaving; taken for the camera's turn, the first picture was begun anew again and again and the place was read no
    # more (movers.py, «overtakes, the camera pans»: the mark went away with the other thing, 73 px; held with no
    # judge). Nothing is read while the way is not known, and the picture is kept: read again a few frames later.
    left = _place_changes(lambda i: (0.0, 1.0), leave=0.3)[-1]
    read = _place_changes(lambda i: (0.0, 1.0), jolt=6.0, frames=20)
    assert read[10] is None, read[10]
    assert max(value for value in read if value is not None) < 0.25 * left, read
    assert read[13] is not None and read[15] is not None, read

