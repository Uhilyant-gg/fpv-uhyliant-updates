"""«Супровід об'єкта» (object_tracker.py), the second file of its tests: OTHER things that move — a passer over the
clicked thing, a thing that overtakes or crosses it, the wide look that knows a stranger (Strangers). The rest and
the made-up frames are in test_object_tracker.py; two files, so that neither takes long."""

import numpy as np
import pytest

import object_tracker as ot
from test_object_tracker import HISTORY, H, W, _drive, _full, _ground, _small


def _passed_over(size, passer, tone, speed, steps=200, start=70, leaves=None, pan=0.0, history=HISTORY):
    """A clicked thing STANDS and another one (`passer` px, brightness `tone`, `speed` px a frame) passes right over
    it, over it at frame `start`; from frame `leaves` on the clicked one drives off; the camera pans `pan` px a
    frame. The tracker and the mark's error against the clicked thing, working px, every frame. `history`: the frames
    the station saw before the click (the same scene, earlier); 0: a click in the video's first moment."""
    ground = _ground(seed=3)
    rng, earlier = np.random.default_rng(4), np.random.default_rng(5)
    still = _full(ground, 600.0, 600.0)

    def frame(i, noise):
        x = 606.0 + (0.6 * (i - leaves) if leaves is not None and i > leaves else 0.0)
        cx = 600.0 + pan * i
        empty = _full(ground, cx, 600.0) if pan else still
        full = _full(ground, cx, 600.0, (x, 596.0, size, 235.0))
        over = _full(ground, cx, 600.0, (606.0 + speed * (i - start), 596.0, passer, tone))
        full = np.where(over != empty, over, full) + noise.normal(0, 1.5, empty.shape)
        return x, cx, np.clip(full, 0, 255).astype(np.float32)

    tracker = ot.TargetTracker()
    tracker.aim((W / 2 + 6) / W, (H / 2 - 4) / H)
    before = [_small(frame(i, earlier)[2]) for i in range(-history, 0)]
    errors = []
    for i in range(steps):
        x, cx, full = frame(i, rng)
        pos = tracker.update(_small(full), full, before if i == 0 else None)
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


@pytest.mark.parametrize("case", CROSSINGS[::4] + (OVER_THE_CLICK,))
def test_a_click_with_no_frames_before_it_gives_no_mark_away_either(case, monkeypatch):
    # the video's first moment, or right after a pause: nobody saw who came to the click's place. The judge of motion
    # is silent then until the wide look has seen enough frames (ot.WATCHED) — the mark goes by the look alone
    # meanwhile, so a passer takes nothing the look alone keeps
    size, passer, tone, speed, start, pan = case
    tracker, errors = _passed_over(size, passer, tone, speed, steps=start + 70, start=start, pan=pan, history=0)
    monkeypatch.setattr(ot, "MOVES", 0.0)
    alone, without = _passed_over(size, passer, tone, speed, steps=start + 70, start=start, pan=pan, history=0)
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
    # That proof is still fooled: «it left», says the judge. A passer seen COMING is kept off the mark by the wide
    # look alone now (Strangers: a way begun away from the object, its body is never the object's own motion) …
    tracker, errors = _passed_over(*PASSERS[3])
    assert tracker.obj.left, "the old proof takes the covered place for a left one"
    assert tracker.obj.strangers.bodies(), "the wide look knows the passer for a stranger"
    assert not tracker.moving and max(errors) <= HELD, (tracker.moving, max(errors))
    # … and with neither of the two the mark goes away with the passer: both tests above test something
    monkeypatch.setattr(ot.Strangers, "bodies", lambda self: [])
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


# THE WIDE LOOK (Strangers): what moves far from the object is seen long before it comes near, each on a way of its own.


def _two(steps, other, size=3.0, speed=(0.3, 0.12), shake=0.0, person=False, history=HISTORY):
    """The clicked thing drives, `other(i)` → another thing (x, y from the clicked one's start, size, tone) or None;
    the camera shakes by `shake` working px a frame. → (tracker, errors, the frames a stranger was known in, how
    far the other was from the clicked one when it first was). `history`: the frames the station saw before the click
    (the same scene, earlier); 0: a click in the video's first moment."""
    ground = _ground(seed=3)
    noise, earlier = np.random.default_rng(4), np.random.default_rng(5)
    tracker = ot.TargetTracker()
    tx, ty = 606.0, 596.0
    tracker.aim((tx - 600.0 + W / 2) / W, (ty - 600.0 + H / 2) / H)
    errors, known, first, before = [], [], None, []
    for i in range(-history, steps + 1):
        rng = earlier if i < 0 else noise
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
        if i < 0:
            before.append(_small(full))
            continue
        pos = tracker.update(_small(full), full, before if i == 0 else None)
        errors.append(float(np.hypot(pos[0] * W - (x - cx + W / 2), pos[1] * H - (y - cy + H / 2))))
        # (while the frames from before the click are shown to the wide look nobody is the object yet: the click's
        # own frame, the last of them, tells who is — and only then the judge listens to the wide look)
        if tracker.obj.judges and any(way.stranger for way in tracker.obj.strangers.ways):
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
