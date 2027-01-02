"""«Супровід об'єкта»: the mark follows the OBJECT the pilot clicked, also when it moves (owner, 2026-12-25).

zone_tracker.ZoneTracker holds a PLACE ON THE GROUND: a 40-px patch of the 320-px frame, found where its 96-px
surroundings went. A car, a person or a boat that drives off leaves that patch behind: the mark stayed on the ground
(small objects) or said «шукаю…» (big ones). The owner: the function must follow what moves.

Two ways, the station picks by itself (no setting, no button):

- the ground tracker, as before, while what was clicked stands where the ground around it stands;
- ObjectTracker for a thing that moves against its surroundings: a look as big as the object itself (its size is
  measured at the click), taken from the frame's own pixels around it (a 9-px person in a 1280-px frame is 2 px of the
  320-px working picture: nothing to match there), its middle weighted more than its corners (the ground passes under
  them). Every frame it is looked for where the picture around it went (the camera's own motion) plus its own motion
  so far; its look is renewed while it is sure (it turns, comes closer); hidden for a moment, it goes on as it moved and
  is looked for along that way, at several sizes. (Its size is NOT re-measured
  while it is followed: tried, the measure crept by itself on a plain object; the renewed look takes a slow change of
  size in, and a lost object is looked for at other sizes.)

TargetTracker runs both from the click and shows the ground tracker's place until the object's own look is surely
somewhere else than the ground it was clicked on (or the ground tracker has lost it while the object's look held all
along): from then on the object leads. Still ground stays with the ground tracker, exactly as before.

A small object's look is mostly the ground around it, and ground looks like other ground (stones, the stripes of a
crossing): the look alone stays behind or jumps to a neighbour. Moves says what MOVES over the ground near the object
(the picture now against the same ground some frames ago). It is a judge only, never added to the scores: among
places that look alike the one that moves is the object; a look in doubt is put onto the moving place where the object
should be; a look standing on ground that no more looks like the click goes to the moving place that does. A sure,
distinct look that itself travels is never overruled (the edge of a big object moves too).

The object's OWN motion is only what began at the click's place and goes on from it unbroken. What else moves — a car
that overtakes it, one that comes towards it, rides beside it or crosses its way, a passer — is known long before it
reaches the object: Strangers looks at a wide picture around the mark and follows every moving thing there as a way
of its own (place, speed, age). A way that began away from the object is a stranger, and what moves where a stranger
is never counts as the object's motion, nor as the ground when the old pictures are laid onto the new one. A shake of
the camera is told from an overtaking by its cause, not by a threshold: the ground's motion is fitted and taken out,
and what a jolt leaves «moving» begins nowhere and goes nowhere — no way, no stranger. A stranger that can no more be
told from the object (it merged with it in the wide picture, or went out of sight right at it) silences the judge
around the object until it shows apart again: the mark then goes as it would with no judge at all.
The wide look must have SEEN a thing come to know it for a stranger, some 24 frames (WATCHED). So the station keeps
the last second and a half of working pictures of every frame source — also while nothing is followed, whatever the
frame's own size (zone_tracker.Histories: another preset or «Авто» changes the frame, the working picture is the same)
— and the click's own frame brings them along: the wide look is shown them first (TargetTracker._warm_up) and knows
who moves around the click before the object is ever judged. The clicked thing may itself be one of those (a car
clicked while it drives): the moving thing the click fell ON is the object — its place was not so in the pictures
before —, one whose edge only reaches the click is a passer walking onto a thing that stands. And «the object left its
place» is proven only by a motion the wide look follows too as a thing going from the object over the ground: a passer
too slow to be known for a stranger changes the object's place exactly as its leaving would, and what cannot be told
from a stranger is no proof. THE JUDGE OF MOTION WORKS ONLY WHILE THE WIDE LOOK KNOWS (ObjectTracker.judges): a judge
that has not seen who came would take a passer's motion for the object's own and give the mark away, silently.
The pilot often clicks a PART of the object (a car's roof): its measured size is that part's, the object is longer.
Two things follow, and neither may count against the object. In the wide look the rest of it makes a change BEHIND
the mark, where the pictures compared both had the object: what is born on the object's own trail (where the mark was
in those pictures) is the object's doing, not a stranger (Strangers._follow). And where the object stood, its part
outside the click's place leaves a change against the first picture that never goes away: the motion that left the
click's place is followed only forward from where it has been (ObjectTracker._front), never back onto that remnant.
Its FRONT end moves ahead of the mark, beyond the reach of the part clicked and not on its trail: what keeps its place
ahead of the mark, on the line the mark goes along, while the mark goes, is a part of the object, never a stranger
(what goes beside that line is another thing, however well it keeps up).
The object's own motion is not seen in every frame (ground of its tone, the judge's pictures begun anew), and a quick
object is far from where it was seen last by the time it shows again. Three things keep it the object's own: the way
of its motion, unseen for some frames, takes up what moves near the MARK (the mark has followed the object by its
look meanwhile), not only where its old speed would have brought it; that way becomes a stranger's only when it is
SEEN away from the object, never because it is thought to have gone straight on while the object turned; and once the
object has left its place, what moves where the mark is by now is its motion too (ObjectTracker._see_it_leave).
KNOWN WEAKNESSES (numbers: docs/notes/video-target.md). With too few pictures before the click (the video's first
second, right after a pause or a time jump: the history is then dropped, never guessed) there is NO judge for the
first 24 frames — the mark goes by the object's look alone, exactly as with the judge off, and a small quick thing
clicked while it drives may be 10 px away by then and not be found again. (A judge that works at once and brings the
mark back when the clicked thing is seen standing was tried on 2026-12-29: no measure tells «a thing stands there»
from textured ground — see the note.) A passer that covers ALL of the click's place at the click is, to the station,
what was clicked. And while a stranger is hidden right at the object (up to FAR_KEEP frames), an object that drives
off just then is not told from it: the judge keeps silent, the mark goes as with no judge at all.

No Qt, no threads: zone_tracker.ZoneTrackerRuntime's own thread drives it, as it drove ZoneTracker.
"""

from __future__ import annotations

import math
import sys

import zone_tracker as zt
from zone_tracker import np

LOOK = 20  # the object's look: about this many samples across (its own pixels, or their averages for a big one)
LOOK_MIN = 8  # … at least this many (a tiny object: its own pixels and a little around)
ROOM = 1.35  # the look is this many object sizes wide (the object and its outline against the ground)
SIZE_DEFAULT = 8.0  # working px: the object's size when the click shows no blob
SIZE_MIN, SIZE_MAX = 2.0, 48.0  # working px
WINDOW = 0.3  # σ of the look's weights, part of its width: the middle counts, the corners (the ground) hardly
RADIUS = 8.0  # working px: how far from where it should be the object is looked for each frame
RADIUS_WIDE = 16.0  # … when the surroundings' motion is not known or the last frame did not find it
SPAN_MAX = 160  # samples: a search picture is never wider than this (the time of one frame)
ANCHOR = 0.3  # the look at the click, found this close (part of the look's width) to the look now, says where it is
BLOB_K = 1.6  # the thing's size at the click: the outer Gaussian, times the inner
BLOB_MIN = 5.0  # gray levels a thing differs from what is around it, at least
BLOB_PART = 0.4  # … and this part of the strongest blob there, of any size
GOOD = 0.72  # a match this sure renews the look
WEAK = 0.5  # below: this frame did not find it
DROP = 0.75  # … or below this part of how well it has matched lately (bare ground half matches a small look anywhere)
DISTINCT = 0.06  # … and it must match this much better than anywhere else near
LEARN = 0.25  # how much of the new look is taken in a sure frame
FLAT = 3.0  # a look whose brightness varies less than this (0..255) is no object
COAST = 40  # frames it goes on as it moved while not seen (behind a tree), then lost
FIND_EVERY = 2  # while lost it is looked for every N-th frame
FIND_GOOD = 0.78  # a match this sure brings a lost object back …
FIND_DISTINCT = 0.1  # … when it is this much better than anywhere else in the searched part
FIND_SCALES = (1.0, 0.84, 1.19, 1.0, 0.7, 1.42)  # sizes tried in turn: it came closer or went away meanwhile
FIND_LEADS = (1.0, 0.5, 1.5)  # … and how far along its last motion the search is centred (1 = as it moved)
FIND_GROW = 0.5  # working px a frame the searched part grows by while it is lost
REL_KEEP = 0.985  # its own motion fades by this a frame unseen (it may have stopped behind the tree)
# The object leads (TargetTracker) when its look has been sure this many frames in a row …
SURE_RUN = 8
MOVED_MIN = 2.5  # … and stands at least this far (working px) from the ground it was clicked on …
MOVED_SIZE = 0.4  # … or this many of its own sizes, whichever is more …
MOVED_FRAMES = 4  # … for this many frames in a row …
GONE = 0.15  # … while its look matches the place on the ground this much worse than where it is now
JUMP = 2.0  # working px a frame beyond its own speed: a step so unlike how it has been going is a jump
TRAVEL = 3.0  # working px over the ground since it was first seen away from its place: it drives
STOOD = 24  # frames a look that stands away from the ground's place is left there before it is put back
PROVEN = 3  # frames in a row the way from its motion to the place clicked is measured before it is trusted alone
PAUSE = 3  # frames in a row its look may be unsure without the way starting anew, once it was SEEN to leave its place
# What moves against the ground (Moves) is a judge only: it is never added to the scores the object is followed by.
MOVES = 0.5  # the look at the click is looked for among the places that move: this is what moving adds there (0: off) …
MOVES_LOOK = 0.25  # … when it looks at least this much like the object at the click
MOVES_SURE = 0.5  # a place that moves at least this much (0..1) moves
# The moving place overrules the look now only when that look is in doubt (unsure, or just jumped) and the moving
# place is where the object should be, or when the look STANDS on the ground:
STANDS_FRAMES = 4  # … its last places, this many frames in a row, show no motion …
STANDS_WAY = 1.0  # … and lie within this (working px) on the ground, on a place that no more looks like the click
# The place of the click, as the judge keeps it: the object's own samples in the picture right after the click …
EMPTY_REACH = 1.0  # … its own sizes around them: as far as its parts may reach (a walker is tall and thin) …
EMPTY_RING = 2  # … and the ground this many samples wide around all that (at least; a quarter of its size)
# «It LEFT its place» is proven by a motion that was BORN at that place and went away from it, never by what moves
# near it or over it (a passer changes the place the same way). The motion is followed over the ground as a way: from
# its tail to where it is strongest now.
# What ELSE moves is known from farther off and earlier (Strangers): motion where a stranger is, is never its own.
BORN_REACH = 1.5  # working px beyond half the object's size: what moves this near its way is its own motion …
BORN_ZONE = 3.0  # … up to this many times as far a stranger counts (farther off: nothing to do with it)
BORN_ALONE = 12  # frames after the last stranger near it the motion is not followed (then judged anew, as at the click)
BORN_GONE = 1.0  # the click's place has changed this much (of MOVES_FULL) and the motion is clear of it …
BORN_FRAMES = 2  # … this many frames in a row: the object left its place …
BORN_STAYS = 0.65  # … unless this part of what it was against the ground around is still there (Moves.still_there)
RODE = (
    12  # frames after the motion last carried the mark it is held to go on as it moved (and its motion kept as its own)
)
# working px its look may creep over the ground in RODE sure frames and still STAND (the ground's own way is known to a
# tenth of a pixel a frame; the slowest walker goes twice as far): a standing object is judged anew, as at the click
HELD_WAY = 2.0
MOVES_CLICK = 90  # frames after the click its picture is compared with too (where the object WAS is known)
MOVES_GROW = 0.5  # working px a frame the nearness grows by while it is not seen
MOVES_NEAR = (
    2.0  # … counted this many of its sizes around where it should be (σ): what moves farther off is another thing
)
MOVES_FULL = 0.25  # … in full when the change there is this part of the object's own contrast
MOVES_FLOOR = 3.0  # … above this many times what changes all around (the ground not laid exactly onto itself)
MOVES_AROUND = 85  # … («all around»: this percentile of the picture; the median let a roll over a city pass for motion)
MOVES_NOISE = 1.0  # … and above this (0..255): the picture's own noise
MOVES_LAG_MIN, MOVES_LAG_MAX = 2, 45  # frames back the ground is compared with (and twice that)
MOVES_SAME = 0.7  # … as far back as this part of the picture is still the same ground
MOVES_FIT = 2  # samples each way the old picture is tried onto the new one (the ground's motion is known roughly)
TURN_FITS = 3  # … then its turn and growth between the two are worked out, in this many steps
TURN_MOST = 0.15  # … (rad, and the same part of its size: more than that between two pictures is no fit) …
TURN_SHIFT = 2.0  # … with a shift of the picture's middle of at most this many samples more
TURN_DONE = 0.1  # … (a step that moves no sample by this much is the last)
MOVES_FIT_EVERY = 2  # … both fits on every this many-th sample each way (the ground is big: a part of it says the same)
_SHIFT_COST = [
    [1.0 + 0.01 * (abs(x) + abs(y)) for x in range(-MOVES_FIT, MOVES_FIT + 1)] for y in range(-MOVES_FIT, MOVES_FIT + 1)
]  # (of two shifts that fit alike, the smaller. A plain list: the station starts without numpy too, zone_tracker.np)
# Strangers: what else moves over the ground, looked for far around the object, each followed as a way of its own
FAR = 96  # working px: the side of the picture around the mark they are looked for in (a sample a working pixel)
FAR_LAG = 10  # frames back that picture is compared with (and twice that)
FAR_MANY = 6  # moving things told apart in one picture, at most
FAR_BOX = 5  # working px each way: one thing's samples are gathered this far around its strongest one
FAR_GATE = 3.0  # working px from where a way should go on: what moves there is that way's next step
FAR_MISS = 8  # frames a way goes on unseen (behind a tree), then it is forgotten — or, a stranger's: held to have
# stopped where it was last seen, and remembered there (what begins to move at that place is the stranger again)
FAR_LONG = 20  # frames seen and
FAR_FAR = 8.0  # working px gone: a stranger followed this long is a thing for sure, it does not just vanish
FAR_KEEP = 150  # … for this many frames
FAR_HITS = 4  # a stranger is a way seen this many frames …
FAR_WAY = 2.5  # … that has gone this far over the ground (working px) from where it began …
FAR_SPEED = 0.2  # … at no less than this a frame (what a jolt shows «moves» begins nowhere and goes nowhere)
FAR_BODY = 1.5  # working px around a stranger's own samples: what moves there is the stranger
CLICK_ON = 0.9  # this part of the object's own place changed against the pictures before the click: it came there
CLICK_SLOW = 0.5  # … or this part, of a slow one (Strangers.click)
CLICK_THING = 4.0  # … and that place did not stand out of the ground around it before (this many `level`s): a thing
# that stood there and a passer now over it look the same at the click — the thing that stood is the one clicked
CLICK_LONG = 12  # … a way seen this many frames with its middle on the mark: half of the place new is enough
CLICK_RING = (5, 8, 11, 14)  # … nor of the ground's own places these far around it (working px) …
CLICK_GROUND = 1.5  # … than this many times what nine in ten of those do
CLICK_NEAR = 0.5  # … and the moving thing's middle is within the object's own half size of the click (a slow one's:
# this many px more)
BEFORE = 40  # frames before the click the wide look is shown (TargetTracker._judge): what it needs, and some more
WATCHED = 2 * FAR_LAG + FAR_HITS  # … and the fewest that will do (Strangers.blind with fewer)
SOMEONE = 3.0  # object's reaches: a moving thing this near that did not begin at the object makes its leaving doubtful
WARM_STEP = 22  # … this many of them a frame (two frames for all: some 25 ms each on the station's PC)
KEPT = BEFORE + 8  # working frames kept for that
FAR_WAS = 2 * MOVES_LAG_MAX + 1  # frames of a way kept: as far back as the judge's pictures go
EDGE = 0.2  # part of the frame from its edge: an object last seen there and gone on outwards is «за кадром»


def _weights(n: int):
    r = (np.arange(n) - (n - 1) / 2) / (WINDOW * n)
    w = np.exp(-0.5 * (r[:, None] ** 2 + r[None, :] ** 2))
    return (w / w.sum()).astype(np.float64)


def sample(img, cx: float, cy: float, step: float, n: int):
    """An n×n picture of `img` around (cx, cy), `step` pixels of the frame a sample (block averages, then a triangle
    filter to the exact place: no aliasing, a fraction of a pixel kept). Outside the frame: its edge repeated."""
    h, w = img.shape
    b = max(1, int(step))
    span = n * step
    m = int(math.ceil(span / b)) + 3
    x0 = int(math.floor(cx - span / 2)) - b
    y0 = int(math.floor(cy - span / 2)) - b
    if x0 >= 0 and y0 >= 0 and x0 + m * b <= w and y0 + m * b <= h:
        part = img[y0 : y0 + m * b, x0 : x0 + m * b]
    else:
        ys = np.clip(np.arange(y0, y0 + m * b), 0, h - 1)
        xs = np.clip(np.arange(x0, x0 + m * b), 0, w - 1)
        part = img[ys][:, xs]
    part = part.astype(np.float32, copy=False)
    coarse = part if b == 1 else part.reshape(m, b, m, b).mean((1, 3))
    width = max(1.0, step / b)
    out = []
    for c0, origin in ((cx, x0), (cy, y0)):
        centres = (c0 - span / 2 + (np.arange(n) + 0.5) * step - origin) / b - 0.5
        d = np.abs(np.arange(m)[None, :] - centres[:, None]) / width
        k = np.maximum(0.0, 1.0 - d).astype(np.float32)
        out.append(k / np.maximum(k.sum(1, keepdims=True), 1e-6))
    kx, ky = out
    return ky @ coarse @ kx.T


def thing_size(img, cx: float, cy: float, limit: float) -> float:
    """The size (pixels of `img`, up to `limit`) of the thing right under (cx, cy): the SMALLEST blob there that stands
    out (the first peak, over sizes, of the difference of two Gaussians), not the strongest one — a car of 9 px lies on
    ground whose own patches are far bigger and often stronger (zone_tracker.target_size measures those). 0.0: none."""
    h, w = img.shape
    sizes, found = [], []
    sigma = 0.9
    while 2.83 * sigma <= limit:
        stride = max(1, int(sigma / 3))
        r = int(3 * BLOB_K * sigma / stride) + 1
        ys = np.clip(int(cy) + np.arange(-r, r + 1) * stride, 0, h - 1)
        xs = np.clip(int(cx) + np.arange(-r, r + 1) * stride, 0, w - 1)
        win = img[np.ix_(ys, xs)].astype(np.float64)
        d2 = ((ys - cy) ** 2)[:, None] + ((xs - cx) ** 2)[None, :]
        means = []
        for one in (sigma, BLOB_K * sigma):
            weights = np.exp(-d2 / (2.0 * one * one))
            means.append(float((weights * win).sum() / weights.sum()))
        sizes.append(2.83 * sigma)
        found.append(abs(means[0] - means[1]))
        sigma *= 1.25
    if not found:
        return 0.0
    need = max(BLOB_MIN, BLOB_PART * max(found))
    for i, value in enumerate(found):
        peak = (i == 0 or value >= found[i - 1]) and (i == len(found) - 1 or value > found[i + 1])
        if value >= need and peak:
            return sizes[i]
    return 0.0


def _soft(a):
    """A 3×3 mean: a thin line that falls on one pixel in one frame and between two in the next looks the same."""
    p = np.pad(np.asarray(a, dtype=np.float32), 1, mode="edge")
    rows = p[:-2] + p[1:-1] + p[2:]
    return (rows[:, :-2] + rows[:, 1:-1] + rows[:, 2:]) / 9.0


class Moves:
    """What moves against the ground around the object: the picture now against the same ground some frames ago, and
    twice as many (a thing that moved shows in both where it is NOW; where it was shows in one only). The old picture
    is laid onto the new one by the ground's known motion, then fitted a sample or two; a sample «changed» only when
    it is outside what its 3×3 neighbours were (so half a sample of misfit changes nothing). Still ground gives zeros:
    nothing is added to anything."""

    def __init__(self):
        self.reset()

    def reset(self):
        self.left = self.left_before = False  # it was seen gone from where this (the last) first picture had it
        self.step = 0.0
        self.gx = self.gy = 0.0  # the ground's way since the click, pixels of the frame
        self.forget()

    def forget(self):
        """The pictures so far say nothing about the next one (the ground's motion not known for a frame, another
        size of the samples). What was SEEN stays: a thing that left its place is still one that moves."""
        self.step = 0.0
        self.gx = self.gy = 0.0  # the ground's way since then, pixels of the frame
        self.forgot = True  # (for the one who follows a motion over these pictures: its way begins anew too)
        self.left_before, self.left = self.left or self.left_before, False
        self.past = []  # (picture, x, y): its corner in the ground's own coordinates, samples
        self.first = None  # the picture right after the click, and the object's middle in it
        self.them = []
        self.fresh = True  # the next picture is that one (also after a frame with the ground's motion unknown)
        self.ghost = None  # (how much the click's place has changed, its corner in the last picture: x, y)
        self.two = None  # what moves NOW (differs from both old pictures), every sample of the last picture
        self.now = None  # the last picture
        self.seen = 0

    def see(self, picture, ox, oy, step, moved, hole, core=0, at=None, others=()):
        """`picture` (its corner at (ox, oy) of the frame, `step` pixels a sample) after the ground moved `moved`
        (pixels of the frame) since the last one; `hole`: (first, size) samples of the middle the object's look fills
        (left out when the old picture is fitted); `core`: samples the object itself is wide, `at` (y, x) samples of
        the picture: its middle (None: the middle of the picture). How much every sample changed (0..255), or None
        (not enough frames yet, or the old pictures lie elsewhere)."""
        if step != self.step:
            self.forget()
            self.step = step
        self.them = []  # the strangers' places that show in this frame's «changed» (x, y, how far around), samples
        self.gx += moved[0]
        self.gy += moved[1]
        ax, ay = (ox - self.gx) / step, (oy - self.gy) / step
        cur = self.now = _soft(picture)
        have = len(self.past)
        out = None
        n = min(MOVES_LAG_MAX, have // 2)
        side = cur.shape[0]
        while n > MOVES_LAG_MIN:  # as far back as the same ground is still in the picture
            _, px, py = self.past[-2 * n]
            if max(abs(ax - px), abs(ay - py)) <= (1.0 - MOVES_SAME) * side:
                break
            n = max(MOVES_LAG_MIN, n * 2 // 3)
        fitted = False
        self.ghost = None
        self.two = None
        self.seen += 1
        if self.fresh:
            self.fresh = False
            e = min(max(core, 2), hole[1])
            w = max(EMPTY_RING, e // 4)
            qy, qx = at if at is not None else (hole[0] + hole[1] // 2,) * 2
            qy, qx = qy - e // 2, qx - e // 2
            # (as far around as the picture has it on every side)
            g = min(max(1, int(round(EMPTY_REACH * e))), min(qy, qx, cur.shape[0] - qy - e, cur.shape[1] - qx - e) - w)
            # the object's own samples in that picture, how far its parts may reach around them and the ground around
            # all that: (first row, column, size, reach, ring)
            self.first = (cur, ax, ay, hole, (qy, qx, e, g, w))
            self.seen = 0
        elif self.first is not None and self.seen >= MOVES_LAG_MIN:
            old, px, py, (a, m), (qy, qx, e, g, w) = self.first
            got = None
            # (the middles of the two pictures: a wider search makes a wider picture of the same ground)
            off = (side - old.shape[0]) / 2
            if self.seen <= MOVES_CLICK and max(abs(ax - px + off), abs(ay - py + off)) <= (1.0 - MOVES_SAME) * side:
                got = self._changed(cur, old, ax - px, ay - py, hole, self._skip(others, self.seen), True)
                self.them += self._skip(others, self.seen)
            if got is False:
                # the ground's way is not known for the moment (a jolt nobody told of, the mark put elsewhere: the old
                # picture is looked for a sample or two around where it should be, not farther). Nothing is read at
                # the click's place in this frame — shifted wrongly, all of it «changed» — and the picture is KEPT:
                # the shorter comparisons below put the way right within a few frames
                pass
            elif got is None:
                # that ground is out of the picture (or long ago), or the camera has come so much closer, gone so far
                # away or rolled so far since then that the old picture can not be laid onto the new one: the next
                # picture is the new first one. Compared all the same, shifted only, the ground all around «changed»
                # and so did the click's place — the look of a thing that left it, the camera's doing alone (640, the
                # drone flying up to a standing thing: «left» after 2.5 s, the mark carried off it for 2 s and then
                # «lost» for the rest, 22 % held; 100 % with no judge)
                self.first = None
                self.fresh = True
                if self.seen > MOVES_CLICK:
                    # all that time on the same ground: whether it still moves has to be seen anew. (Gone on with
                    # its picture to other ground, it is still the thing that was seen to leave its place.)
                    self.left_before, self.left = self.left, False
            else:
                out, fx, fy = got
                ax, ay = ax + fx, ay + fy
                self.gx, self.gy = self.gx - fx * step, self.gy - fy * step
                fitted = True
                # where it was at the click is known: that place changed because it LEFT
                x0, y0 = int(round(px + a - ax)), int(round(py + a - ay))
                was = out[max(0, y0) : max(0, y0 + m), max(0, x0) : max(0, x0 + m)]
                # the object's own samples in the middle of that place, and the ground around all it may reach
                ya, xa = y0 - a + qy, x0 - a + qx
                d = g + w
                if g >= 1 and min(ya, xa) >= d and ya + e + d <= out.shape[0] and xa + e + d <= out.shape[1]:
                    self.ghost = (float(out[ya : ya + e, xa : xa + e].mean()), xa, ya)
                was[:] = 0.0
        if have >= 2 * MOVES_LAG_MIN:
            two = None
            # (a stranger that stood and went on: the place it left differs from both old pictures as well)
            self.them += self._skip(others, 2 * n, True)
            for back in (n, 2 * n):
                old, px, py = self.past[-back]
                got = self._changed(cur, old, ax - px, ay - py, hole, self._skip(others, back))
                if got is None:
                    two = None
                    break
                changed, fx, fy = got
                if not fitted:  # the ground's way so far, put right by the fit: the errors do not add up
                    ax, ay = ax + fx, ay + fy
                    self.gx, self.gy = self.gx - fx * step, self.gy - fy * step
                    fitted = True
                two = changed if two is None else np.minimum(two, changed)
            self.two = two
            if two is not None:
                out = two if out is None else np.maximum(out, two)
        self.ax, self.ay = ax, ay
        self.past.append((cur, ax, ay))
        del self.past[: -2 * MOVES_LAG_MAX]
        return out

    @staticmethod
    def _skip(others, back, upto=False):
        """Where the strangers (their places, the last one first, and how far around: samples of the picture) are
        now and were `back` frames ago (`upto`: and all the way between): neither is the ground — in the new picture,
        or in the old one laid onto it."""
        out = []
        for was, far in others:
            b = min(back, len(was) - 1)
            last = None
            for i in range(0, b + 1) if upto else (0, b):
                x, y = was[i]
                if last is None or i == b or math.hypot(x - last[0], y - last[1]) >= 0.5 * far:
                    out.append((float(x), float(y), far))
                    last = (x, y)
        return out

    def still_there(self) -> float:
        """How much of what the object was against the ground around it, at the click, is at that place now (1: all
        of it, 0: nothing: bare ground; the most of a sample each way, the ground being laid onto itself to a
        sample). Not how alike the two pictures are: ground that looks like the object all around (stones, the
        stripes of a crossing) is alike with the object gone too — so the ground under it is first guessed from the
        ground around (_bare) and taken out of both."""
        old, _, _, _, (qy, qx, e, g, w) = self.first
        _, xa, ya = self.ghost
        d = g + w
        was = self._bare(old[qy - d : qy + e + d, qx - d : qx + e + d], w)[g:-g, g:-g]
        norm = float((was * was).sum())
        if norm <= 0.0:
            return 0.0
        most = -1.0
        for sy in (-1, 0, 1):
            for sx in (-1, 0, 1):
                y, x = ya - d + sy, xa - d + sx
                now = self.now[max(y, 0) : y + e + 2 * d, max(x, 0) : x + e + 2 * d]
                if now.shape == (e + 2 * d, e + 2 * d):
                    most = max(most, float((was * self._bare(now, w)[g:-g, g:-g]).sum()) / norm)
        return most

    @staticmethod
    def _bare(box, w):
        """The middle of the box less the ground guessed there from its `w` samples wide rim: each side of the rim
        carried across (what runs through the place — the stripes of a crossing, a kerb, a shadow's edge — is taken
        out whole; a thing that stands in the middle, touching no side, stays)."""
        n = box.shape[0] - 2 * w
        top, low = box[:w, w:-w].mean(0), box[-w:, w:-w].mean(0)
        left, right = box[w:-w, :w].mean(1), box[w:-w, -w:].mean(1)
        u = ((np.arange(n) + 0.5 + w / 2) / (n + w)).astype(np.float32)
        v = 1.0 - u
        corners = v[:, None] * (v[None, :] * box[:w, :w].mean() + u[None, :] * box[:w, -w:].mean()) + u[:, None] * (
            v[None, :] * box[-w:, :w].mean() + u[None, :] * box[-w:, -w:].mean()
        )
        ground = (
            v[None, :] * left[:, None]
            + u[None, :] * right[:, None]
            + v[:, None] * top[None, :]
            + u[:, None] * low[None, :]
        )
        return box[w:-w, w:-w] - (ground - corners)

    @staticmethod
    def _changed(cur, old, dx, dy, hole, skip=(), whole=False):
        """How much every sample of `cur` differs from the old picture laid onto it (its corner (dx, dy) samples from
        the old one's), and the shift that fitted, samples (x, y); None: too little of the same ground in both. The
        ground also TURNS and grows between the two pictures (a roll, the drone climbing): laid on by a shift alone,
        its far parts miss by more than a sample and pass for things that move (a hover over a city, ±1.7° of roll:
        2–4 samples at the picture's edge) — so after the shift its turn and growth are worked out and the old picture
        is taken turned. A turn or a growth beyond TURN_MOST is not worked out: the old picture is then laid on by the
        shift alone — or, `whole`, it is said not to lie on the new one at all (None): what differs then is the
        camera's doing everywhere, and says nothing about a place; or False: the two could not be laid together
        because the ground's way between them is not known just now (a jolt, the mark put elsewhere), which a later
        picture may put right."""
        h, w = cur.shape
        H, W = old.shape
        r = MOVES_FIT + 1
        x0, y0 = int(round(dx)), int(round(dy))
        # rows and columns of the new picture the old one has (it covers one unbroken stretch of them)
        if min(h, H - y0) - max(0, -y0) < 0.4 * h or min(w, W - x0) - max(0, -x0) < 0.4 * w:
            return None
        big = old.take(np.arange(y0 - r, y0 + h + r), 0, mode="clip").take(
            np.arange(x0 - r, x0 + w + r), 1, mode="clip"
        )
        # … at every shift tried, every MOVES_FIT_EVERY-th of them
        ya, yb = max(0, r - y0), min(h, H - r - y0)
        xa, xb = max(0, r - x0), min(w, W - r - x0)
        s = MOVES_FIT_EVERY
        ny, nx = (yb - ya + s - 1) // s, (xb - xa + s - 1) // s
        if (yb - ya + 1) // 2 < 6 or (xb - xa + 1) // 2 < 6:
            return None
        part = cur[ya:yb:s, xa:xb:s]
        keep = np.ones(part.shape, dtype=np.float32)
        a, m = hole
        keep[
            max(0, -(-(a - ya) // s)) : max(0, -(-(a + m - ya) // s)),
            max(0, -(-(a - xa) // s)) : max(0, -(-(a + m - xa) // s)),
        ] = 0.0
        for x, y, far in skip:
            # (a stranger is no part of the ground: fitted along with it, a big one pulls the ground's way after itself,
            # and the whole picture then «moves» until the pictures taken meanwhile are forgotten)
            keep[
                max(0, int((y - far - ya) // s)) : max(0, int(-(-(y + far - ya) // s)) + 1),
                max(0, int((x - far - xa) // s)) : max(0, int(-(-(x + far - xa) // s)) + 1),
            ] = 0.0
        if keep.sum() < 0.3 * keep.size:
            return None
        f = MOVES_FIT
        sy_, sx_ = big.strides
        tries = np.lib.stride_tricks.as_strided(
            big[ya:, xa:], (2 * r + 1, 2 * r + 1, ny, nx), (sy_, sx_, sy_ * s, sx_ * s), writeable=False
        )
        cost = np.abs(tries[1:-1, 1:-1] - part)
        cost *= keep
        cost = cost.reshape(2 * f + 1, 2 * f + 1, -1).sum(2) * np.asarray(_SHIFT_COST)
        sy, sx = divmod(int(np.argmin(cost)), 2 * f + 1)
        sy, sx = sy - f, sx - f
        cy, cx = (h - 1) / 2, (w - 1) / 2
        py = np.arange(ya, yb, s, dtype=np.float32)[:, None]
        px = np.arange(xa, xb, s, dtype=np.float32)[None, :]
        ys_, xs_ = py - cy, px - cx
        far = math.hypot(cy + 1, cx + 1)
        p = np.zeros(4)
        top, side = big.shape[0] - 2, big.shape[1] - 2
        flat = big.reshape(-1)
        bw = big.shape[1]
        known = True
        for turn in range(TURN_FITS):
            if turn == 0:
                gx = tries[r + sy, r + sx + 1] - tries[r + sy, r + sx - 1]
                gy = tries[r + sy + 1, r + sx] - tries[r + sy - 1, r + sx]
                gap = part - tries[r + sy, r + sx]
            else:
                fx = (px + (r + sx + p[0]) + p[2] * xs_) - p[3] * ys_
                fy = (py + (r + sy + p[1]) + p[2] * ys_) + p[3] * xs_
                ix = np.clip(np.rint(fx), 1, side).astype(np.intp)
                iy = np.clip(np.rint(fy), 1, top).astype(np.intp)
                at = iy * bw + ix
                gx = flat[at + 1] - flat[at - 1]
                gy = flat[at + bw] - flat[at - bw]
                gap = part - flat[at] - 0.5 * (gx * (fx - ix) + gy * (fy - iy))
            mag = np.abs(gap)
            wgt = keep * (mag <= 3.0 * float(mag.mean()) + 1.0)
            j = np.stack((gx, gy, gx * xs_ + gy * ys_, gy * xs_ - gx * ys_)).reshape(4, -1) * 0.5
            jw = j * wgt.reshape(1, -1)
            a = jw @ j.T
            a[np.diag_indices(4)] *= 1.001
            try:
                d = np.linalg.solve(a, jw @ gap.reshape(-1))
            except np.linalg.LinAlgError:
                known = False
                p = None
                break
            p = p + d
            if max(abs(p[0]), abs(p[1])) > TURN_SHIFT or max(abs(p[2]), abs(p[3])) > TURN_MOST:
                # (a turn or a growth too big around a middle that WAS found — the shift inside what was tried — is
                # the camera's doing; a shift at the edge of that, or beyond it, is the ground's way not known)
                known = max(abs(p[0]), abs(p[1])) <= TURN_SHIFT and max(abs(sy), abs(sx)) < f
                p = None
                break
            if max(abs(d[0]), abs(d[1])) + far * math.hypot(d[2], d[3]) < TURN_DONE:
                break
        if p is None:
            if whole:
                return None if known else False
            p = np.zeros(4)
        if max(abs(p[0]), abs(p[1])) + far * math.hypot(p[2], p[3]) < 0.5:
            rows = big[r + sy - 1 : r + sy + h + 1, r + sx - 1 : r + sx + w + 1]
            ok = None
            oy0, oy1, ox0, ox1 = max(0, -y0 - sy), min(h, H - y0 - sy), max(0, -x0 - sx), min(w, W - x0 - sx)
        else:
            ys_ = np.arange(-1, h + 1, dtype=np.float32)[:, None] - cy
            xs_ = np.arange(-1, w + 1, dtype=np.float32)[None, :] - cx
            ix = np.rint((xs_ * (1.0 + p[2]) + (cx + r + sx + p[0])) - p[3] * ys_).astype(np.intp)
            iy = np.rint((ys_ * (1.0 + p[2]) + (cy + r + sy + p[1])) + p[3] * xs_).astype(np.intp)
            # (the rows and columns of `big` the old picture really has)
            ok = (
                (ix >= max(0, r - x0))
                & (ix < min(big.shape[1], W + r - x0))
                & (iy >= max(0, r - y0))
                & (iy < min(big.shape[0], H + r - y0))
            )[1:-1, 1:-1]
            np.clip(ix, 0, big.shape[1] - 1, out=ix)
            np.clip(iy, 0, big.shape[0] - 1, out=iy)
            iy *= bw
            iy += ix
            rows = flat[iy]
        lo = np.minimum(np.minimum(rows[:-2], rows[1:-1]), rows[2:])
        hi = np.maximum(np.maximum(rows[:-2], rows[1:-1]), rows[2:])
        lo = np.minimum(np.minimum(lo[:, :-2], lo[:, 1:-1]), lo[:, 2:])
        hi = np.maximum(np.maximum(hi[:, :-2], hi[:, 1:-1]), hi[:, 2:])
        changed = np.maximum(np.maximum(cur - hi, lo - cur), 0.0)
        if ok is None:
            changed[:oy0] = 0.0
            changed[oy1:] = 0.0
            changed[:, :ox0] = 0.0
            changed[:, ox1:] = 0.0
        else:
            changed *= ok
        return changed, sx, sy


class Strangers:
    """What ELSE moves over the ground, far around the object: every moving thing in a FAR-px picture around the mark
    is followed from where it first showed as a way of its own (place, speed, age). A way that began away from the
    object and keeps going is a stranger, long before it reaches the object: what moves where a stranger is never
    counts as the object's own motion. A jolt of the camera shows «motion» too — but it begins nowhere and goes nowhere:
    no way of several frames, no stranger."""

    def __init__(self):
        self.reset()

    def reset(self):
        self.gx = self.gy = 0.0  # the ground's way since the first picture, working px
        self.frames = 0  # frames seen since then
        self.past = []  # (the least and the most of every sample's 3×3 neighbours, the picture's corner on the ground)
        self.ways = []  # (_Way: on the ground, working px)
        self.last = None  # the last picture's changes: (how much every sample changed, its corner on the ground)
        self.stood = True  # a thing stood at the click's place in the oldest picture watched (click())
        self.lurks = None  # [a stranger last seen at the object and not seen since, frames it is still thought there]
        self.old = None  # watch(): the oldest picture watched and the place followed in it
        self._was = None  # … and that place in the last one

    @property
    def blind(self) -> bool:
        """It has not looked long enough to have seen a stranger come."""
        return self.frames < WATCHED

    def see(self, work, moved, mark, own, level, known=True):
        """The working picture after the ground moved `moved` (working px); `mark`: where the object is held to be,
        `own`: what begins this near it is its own motion (working px); `level`: a change this much above the
        picture's own (0..255) is a thing that moves. `known` False: a picture from BEFORE the click (before()) —
        `mark` is only the place on the ground the click will fall on, nobody knows yet what stands or moves there:
        nothing that moves is the object's own, and no place is left out as the object's."""
        h, w = work.shape
        self.frames += 1
        self.gx += moved[0]
        self.gy += moved[1]
        n = min(FAR, h, w)
        x0 = int(min(max(round(mark[0] - n / 2), 0), w - n))
        y0 = int(min(max(round(mark[1] - n / 2), 0), h - n))
        cur = _soft(work[y0 : y0 + n, x0 : x0 + n])
        ax, ay = x0 - self.gx, y0 - self.gy
        lag = min(FAR_LAG, len(self.past) // 2)
        found = []
        if lag >= 2:
            # Where the object itself was then is not the ground to lay the new picture against (a thing of its tone
            # that comes up behind it would be seen nowhere on its trail): there the other old picture alone tells.
            ys, xs = np.mgrid[0:n, 0:n]
            body = max(own - BORN_REACH - FAR_BODY, 1.0) + 1.0  # the object itself, and a sample around
            maps = []
            for back in (lag, 2 * lag):
                lo, hi, px, py, mx, my = self.past[-back]
                changed = self._changed(cur, lo, hi, px, py, ax, ay)
                maps.append((changed, np.hypot(xs + 0.5 + ax - mx, ys + 0.5 + ay - my) <= body))
            (c1, m1), (c2, m2) = maps
            two = np.where(m1, np.where(m2, 0.0, c2), np.where(m2, c1, np.minimum(c1, c2)))
            self.last = (two, ax, ay)
            found = [(x + ax, y + ay, size) for x, y, size in self._things(two, level)]
        p = np.pad(cur, 1, mode="edge")
        lo = np.minimum(np.minimum(p[:-2], p[1:-1]), p[2:])
        hi = np.maximum(np.maximum(p[:-2], p[1:-1]), p[2:])
        lo = np.minimum(np.minimum(lo[:, :-2], lo[:, 1:-1]), lo[:, 2:])
        hi = np.maximum(np.maximum(hi[:, :-2], hi[:, 1:-1]), hi[:, 2:])
        # (before the click the object's place in the picture is not known: nothing is left out of it later)
        at = (mark[0] - self.gx, mark[1] - self.gy) if known else (2e9, 2e9)
        self.past.append((lo, hi, ax, ay, *at))
        del self.past[: -2 * FAR_LAG]
        # where the object is, and was in the pictures this one is compared with: its trail on the ground
        trail = [p[4:6] for p in self.past if p[4] < 1e9] if known else []
        self._follow(found, (mark[0] - self.gx, mark[1] - self.gy), own if known else -1.0, (ax, ay, n), trail)

    def watch(self, work, place, own, level):
        """A working picture from BEFORE the object is judged (the oldest first), and where one place of the ground —
        the one the object stands on, or drives over, when the last of them is taken — is in it (working px). The
        wide look SEES who moves around that place before the object is ever judged: a passer that walks up to it is
        a stranger from the judge's first frame on. Nothing that moves in these pictures is anybody's yet (see(),
        `known`); who of them is the object says click(). `own`, `level`: as in see()."""
        moved = (0.0, 0.0) if self._was is None else (place[0] - self._was[0], place[1] - self._was[1])
        if self.old is None:
            self.old = (work, place)
        self._was = place
        self.see(work, moved, place, own, level, known=False)

    def click(self, work, mark, size, level):
        """After the last watch(): `work` is that picture, the object's middle is at `mark` in it (working px; the
        place watched, unless the object went on meanwhile), `size`: the object's (working px). The object itself may
        be one of the things that move (a car clicked while it drives): the moving thing the mark is ON — that place
        did not look so in the oldest picture — is the object, and never a stranger."""
        old, was = self.old
        # (the oldest picture's place of the ground the mark is on now)
        was = (was[0] + mark[0] - self._was[0], was[1] + mark[1] - self._was[1])
        stood = self._stands_out(old, was, size)
        last, mark = mark, (mark[0] - self.gx, mark[1] - self.gy)
        mine = None
        self.stood = stood is None or stood >= self._a_thing(old, was, size, level)
        if self.last is not None and not self.stood:
            two, ax, ay = self.last
            n = two.shape[0]
            ys, xs = np.mgrid[0:n, 0:n]
            core = np.hypot(xs + 0.5 + ax - mark[0], ys + 0.5 + ay - mark[1]) <= max(0.5 * size, 1.0)
            came = float((two[core] >= level).mean()) if core.any() else 0.0
            near = max(0.5 * size, 1.0)
            if CLICK_SLOW <= came < CLICK_ON and self._came(old, was, work, last, near, level):
                # a slow one: only its front half is new against the pictures of half a second ago (its back was there
                # then too), all of it against the oldest one — and the «middle» of what is seen to move is ahead of
                # its real one. (A passer half onto a thing that stands: the thing's bare half is as it ever was.)
                came, near = 1.0, near + CLICK_NEAR
            # what the mark is on came to this place just now: the thing that moves and has its middle there (one
            # whose edge only reaches the mark is a passer walking onto a thing that stands). A small one the wide look
            # has lost for some frames (2 px on a forest) shows no change there now: the way that ENDS on the mark —
            # at a place where nothing stood — is the clicked thing's all the same
            for way in self.ways:
                d = math.hypot(way.x - mark[0], way.y - mark[1])
                if way.missed == 0:
                    # (… or half of it, by a way seen for long: a shaking camera lays the pictures a part of a pixel
                    # aside, and the thing's rim is then not «new»)
                    seen = came >= CLICK_ON or (came >= CLICK_SLOW and way.hits >= CLICK_LONG)
                else:
                    seen = way.missed <= FAR_MISS and way.hits >= FAR_HITS
                if seen and d <= near and (mine is None or d < mine[0]):
                    mine = (d, way)
        if mine is not None:
            way = mine[1]
            way.own, way.stranger, way.long, way.hid, way.ride = True, False, False, False, None
            if self.lurks is not None and self.lurks[0] is way:
                self.lurks = None  # (it was held for a stranger hidden at the click's place: it is the object)
        # where the object was in the pictures kept: its own way there, or — it stood — the place the mark is on
        was = mine[1].was if mine is not None else []
        for i in range(1, len(self.past) + 1):
            at = was[-i] if i <= len(was) else mark if mine is None else (2e9, 2e9)
            self.past[-i] = (*self.past[-i][:4], *at)
        self.old = self._was = None

    @classmethod
    def _a_thing(cls, old, was, size, level):
        """How much a place must stand out of the ground around it to be a THING that stands there (0..255): more than
        the picture's own noise — and more than the ground's own places around it do (a city's roofs, a forest: every
        place of such ground «stands out», a thing is what does so more than they)."""
        ground = []
        for r in CLICK_RING:
            for a in range(12):
                at = (was[0] + r * math.cos(a * math.pi / 6 + r), was[1] + r * math.sin(a * math.pi / 6 + r))
                v = cls._stands_out(old, at, size)
                if v is not None:
                    ground.append(v)
        most = float(np.percentile(ground, 90)) if len(ground) >= 12 else 0.0
        return max(CLICK_THING * level, CLICK_GROUND * most)

    @staticmethod
    def _came(old, was, now, at, r, level):
        """All of the place `at` of the picture `now`, `r` px around, differs from the same ground (`was`) in the
        picture `old` — by `level`, and from all a sample's neighbours there (the two are laid to a whole pixel)."""
        h, w = now.shape
        x, y = int(round(at[0] - 0.5)), int(round(at[1] - 0.5))
        dx, dy = int(round(was[0] - at[0])), int(round(was[1] - at[1]))
        b = int(math.ceil(r)) + 1
        if not (b <= x < w - b and b <= y < h - b and b + 1 <= x + dx < w - b - 1 and b + 1 <= y + dy < h - b - 1):
            return False
        ys, xs = np.mgrid[-b : b + 1, -b : b + 1]
        core = np.hypot(xs + x + 0.5 - at[0], ys + y + 0.5 - at[1]) <= r
        cur = now[y - b : y + b + 1, x - b : x + b + 1]
        lo = hi = None
        for oy in (-1, 0, 1):
            for ox in (-1, 0, 1):
                part = old[y + dy + oy - b : y + dy + oy + b + 1, x + dx + ox - b : x + dx + ox + b + 1]
                lo = part if lo is None else np.minimum(lo, part)
                hi = part if hi is None else np.maximum(hi, part)
        gone = np.maximum(cur - hi, lo - cur)
        return bool(core.any() and float((gone[core] >= level).mean()) >= CLICK_ON)

    @staticmethod
    def _stands_out(work, place, size):
        """How much the place (working px of the picture `work`), as wide as the object, differs from the ground
        right around it (0..255); None at the picture's edge."""
        h, w = work.shape
        r = max(0.5 * size, 1.0)
        b = int(math.ceil(r)) + 3
        x, y = int(round(place[0] - 0.5)), int(round(place[1] - 0.5))
        if not (b <= x < w - b and b <= y < h - b):
            return None
        box = work[y - b : y + b + 1, x - b : x + b + 1]
        ys, xs = np.mgrid[-b : b + 1, -b : b + 1]
        d = np.hypot(xs + x + 0.5 - place[0], ys + y + 0.5 - place[1])
        inside, around = box[d <= r], box[(d > r + 1.0) & (d <= r + 3.0)]
        return float(np.abs(inside - np.median(around)).mean())

    def mine(self, x, y, far):
        """The object's own way, seen just now, is within `far` of (x, y), working px of the picture: the wide look
        itself sees the clicked thing there."""
        x, y = x - self.gx, y - self.gy
        return any(
            way.own and way.missed <= FAR_MISS and math.hypot(way.x - x, way.y - y) <= far + way.size
            for way in self.ways
        )

    def goes(self, x, y, far):
        """A motion of the object's own (begun at it) that is a thing going over the ground — seen FAR_HITS frames,
        FAR_WAY gone, FAR_SPEED a frame: what would make it a stranger, had it begun elsewhere — within `far` of
        (x, y), working px of the picture."""
        x, y = x - self.gx, y - self.gy
        return any(
            way.own and way.goes and way.missed <= FAR_MISS and math.hypot(way.x - x, way.y - y) <= far + way.size
            for way in self.ways
        )

    @staticmethod
    def _changed(cur, lo, hi, px, py, ax, ay):
        """How much every sample of `cur` is outside what the old picture had there or right beside (the ground laid
        onto itself by its known way, then a sample each way: the best of the nine)."""
        n = cur.shape[0]
        dx, dy = int(round(ax - px)), int(round(ay - py))
        out = np.zeros_like(cur)
        best = None
        for sy in (0, -1, 1):
            for sx in (0, -1, 1):
                x, y = dx + sx, dy + sy
                xa, xb, ya, yb = max(0, -x), min(n, n - x), max(0, -y), min(n, n - y)
                if xb - xa < n // 3 or yb - ya < n // 3:
                    continue
                c = cur[ya:yb:3, xa:xb:3]
                cost = float(
                    np.maximum(
                        np.maximum(
                            c - hi[ya + y : yb + y : 3, xa + x : xb + x : 3],
                            lo[ya + y : yb + y : 3, xa + x : xb + x : 3] - c,
                        ),
                        0.0,
                    ).mean()
                ) * (1.0 + 0.02 * (abs(sx) + abs(sy)))
                if best is None or cost < best[0]:
                    best = (cost, x, y, xa, xb, ya, yb)
        if best is None:
            return out
        _, x, y, xa, xb, ya, yb = best
        c = cur[ya:yb, xa:xb]
        out[ya:yb, xa:xb] = np.maximum(
            np.maximum(c - hi[ya + y : yb + y, xa + x : xb + x], lo[ya + y : yb + y, xa + x : xb + x] - c), 0.0
        )
        return out

    @staticmethod
    def _things(two, level):
        """The things that move in the picture: (x, y, size) of each, samples."""
        s = _soft(two)
        need = max(MOVES_FLOOR * float(np.percentile(s, MOVES_AROUND)), MOVES_NOISE) + level
        out = []
        b = FAR_BOX
        for _ in range(FAR_MANY):
            y, x = divmod(int(np.argmax(s)), s.shape[1])
            if s[y, x] < need:
                break
            ya, xa = max(0, y - b), max(0, x - b)
            box = s[ya : y + b + 1, xa : x + b + 1]
            ys, xs = np.nonzero(box >= need)
            out.append((xa + float(xs.mean()) + 0.5, ya + float(ys.mean()) + 0.5, math.sqrt(len(xs) / math.pi)))
            box[:] = 0.0
        return out

    def _follow(self, found, mark, own, window, trail=()):
        ways = self.ways

        def off(x, y):
            """How far (x, y) is from the object — from where it is, or was in the pictures compared with (`trail`).
            A thing longer than the part of it that was clicked (a car clicked on its roof) leaves a change behind it
            where two of those pictures both had it: that «thing», born on its trail and trailing it, is the object's
            own doing, not a stranger that came from somewhere."""
            d = math.hypot(x - mark[0], y - mark[1])
            for tx, ty in trail:
                d = min(d, math.hypot(x - tx, y - ty))
            return d

        claims = [[] for _ in found]
        for way in ways:
            way.age += 1
            x, y = way.x + way.vx, way.y + way.vy
            way.near = None
            if way.hid:
                continue  # (inside another thing: it takes only what nobody else does, below)
            gate = max(FAR_GATE, way.size) if way.missed > FAR_MISS else FAR_GATE
            for i, (fx, fy, _) in enumerate(found):
                d = math.hypot(fx - x, fy - y)
                if way.own and way.missed:
                    # The object's own motion, unseen for some frames (ground of its tone), shows again where the
                    # OBJECT is by now — the mark has followed it by its look meanwhile —, not only where this way's
                    # old speed would have brought it: a quick thing is past that gate in a few frames, and its
                    # motion, born anew beside the mark, would be a stranger sitting on the object.
                    d = min(d, math.hypot(fx - mark[0], fy - mark[1]))
                if d <= gate and (way.near is None or d < way.near[0]):
                    way.near = (d, i)
            if way.near is not None:
                claims[way.near[1]].append(way)
        for way in ways:
            if way.hid:  # it comes out of the thing it was in: a moving thing beside it that is nobody's
                for i, (fx, fy, _) in enumerate(found):
                    d = math.hypot(fx - way.x, fy - way.y)
                    if not claims[i] and d <= FAR_BOX + way.size and (way.near is None or d < way.near[0]):
                        way.near = (d, i)
                if way.near is not None:
                    claims[way.near[1]].append(way)
        # a stranger that touches the object: the two are one moving thing in this coarse picture
        close = [
            way
            for way in ways
            if way.long
            and (way.ride is not None or math.hypot(way.x - mark[0], way.y - mark[1]) <= own + way.size + FAR_GATE)
        ]
        for way in ways:
            x, y = way.x + way.vx, way.y + way.vy
            if way.own and way.near is not None and off(*found[way.near[1]][:2]) > 2 * own + way.size:
                # It went away and the object did not: not the object. SEEN away, that is — where an unseen way is
                # only thought to have gone on with its old speed proves nothing: the object turned, its motion was
                # not seen for a few frames, and its own way, «gone» straight on without it, came back to it a
                # stranger sitting on the object (640, fox, a 6-px car at 2 px a frame: the last half second 0 % held).
                way.own = False
                way.born = way.mark = (2e9, 2e9)
            host = None
            if way.near is None and way.long and way.missed < FAR_KEEP:
                # a stranger gone where another thing moves: two things this near are one in this coarse picture,
                # it is inside that one
                for other in ways:
                    if other is not way and other.near is not None and len(claims[other.near[1]]) == 1:
                        fx, fy, _ = found[other.near[1]]
                        d = math.hypot(fx - x, fy - y)
                        if d <= FAR_BOX + way.size and (host is None or d < host[0]):
                            host = (d, fx, fy)
            way.hid = host is not None
            if host is not None:
                way.missed += 1
                x, y = host[1:]
                way.seen = (x, y)
                way.vx = way.vy = 0.0
                way.ride = None
            elif way.near is None:
                way.missed += 1
                if way.missed == 1 and len(way.was) > FAR_HITS:
                    # It goes on as it went all its way here, not as its last frames say: a thing that fades (the
                    # ground of its tone) is seen less and less from its front, and so seems to slow down.
                    n = len(way.was) - 1
                    way.vx = (way.was[-1][0] - way.was[0][0]) / n
                    way.vy = (way.was[-1][1] - way.was[0][1]) / n
                    x, y = way.x + way.vx, way.y + way.vy
                if way in close and way.missed <= FAR_KEEP:
                    # … so unseen it rides on beside the object, where it was
                    if way.ride is None:
                        way.ride = (0.0, 0.0)
                    way.hid = True
                    x, y = mark[0] + way.ride[0], mark[1] + way.ride[1]
                    way.seen = (x, y)
                    way.vx = way.vy = 0.0
                elif way.ride is not None:
                    x, y = way.seen
                    way.ride = None
                    way.vx = way.vy = 0.0
            elif len(claims[way.near[1]]) == 1:
                fx, fy, size = found[way.near[1]]
                f = 0.25 if way.hits > 1 else 1.0 / (way.hits + 1)
                way.vx += f * (fx - way.x - way.vx)
                way.vy += f * (fy - way.y - way.vy)
                x, y = fx, fy
                way.seen = (x, y)
                way.hits += 1
                way.missed = 0
                way.ride = None
                way.size = max(size, 0.9 * way.size)
                gone = math.hypot(x - way.first[0], y - way.first[1])
                if way.hits >= FAR_HITS and gone >= max(FAR_WAY, FAR_SPEED * way.age):
                    way.goes = True
                gone = math.hypot(x - way.born[0], y - way.born[1])
                # A stranger goes over the ground AND past the object. What keeps its place AHEAD of the object, on the
                # line the object goes along, while the object itself goes, is a part of it: the front end of a thing
                # longer than the part clicked (a car clicked on its roof: its nose shows as a moving thing of its
                # own, ahead of the mark and beyond its reach; what is behind the mark is on its trail, above). Held
                # for a stranger, that end «came» to the object the moment the mark reached it and hid on it, and the
                # object's own motion was a stranger's from then on (640, forest, a 6-px car that stood 5 s: nothing
                # carried the mark for 300 frames, and its look alone took it onto a place of the ground that looked
                # the same). What goes BESIDE the object's line is another thing, however well it keeps up.
                wx, wy = mark[0] - way.mark[0], mark[1] - way.mark[1]  # (the mark's way since this one began)
                went = math.hypot(wx, wy)
                part = (
                    went >= FAR_WAY
                    and math.hypot(x - way.born[0] - wx, y - way.born[1] - wy) <= own
                    and (x - mark[0]) * wx + (y - mark[1]) * wy > 0.0
                    and abs((x - mark[0]) * wy - (y - mark[1]) * wx) <= own * went
                )
                if not way.own and not part and way.hits >= FAR_HITS and gone >= max(FAR_WAY, FAR_SPEED * way.age):
                    way.stranger = True
                    way.long = way.hits >= FAR_LONG and gone >= FAR_FAR
            # (one moving thing where two ways should go on: they pass each other, both go on as they went)
            way.x, way.y = x, y
            way.was.append((x, y))
            del way.was[:-FAR_WAS]
        ax, ay, n = window
        self.ways = [
            way
            for way in ways
            if way.missed <= (FAR_KEEP if way.long else FAR_MISS)
            and -2 <= way.x - ax <= n + 2
            and -2 <= way.y - ay <= n + 2
        ]
        # A stranger that stopped being seen right at the object (the two are one thing in this coarse picture, and no
        # long one — those ride on, above): what comes out of the object's place while it is not seen again may be it.
        for way in ways:
            if (
                way.stranger
                and way.missed == 1
                and math.hypot(way.x - mark[0], way.y - mark[1]) <= (own + way.size + FAR_GATE)
            ):
                self.lurks = [way, FAR_KEEP]
        if self.lurks is not None:
            self.lurks[1] -= 1
            if self.lurks[0].missed == 0 or self.lurks[1] <= 0:
                self.lurks = None
        mine = not close and self.lurks is None
        for (fx, fy, size), claimed in zip(found, claims):
            if not claimed:
                self.ways.append(_Way(fx, fy, size, mine and off(fx, fy) <= own, mark))

    def someone(self, mark, far):
        """A thing that moves within `far` of the mark (working px) and did not begin at the object: a stranger, or one
        not yet known for a stranger."""
        x, y = mark[0] - self.gx, mark[1] - self.gy
        return any(
            not way.own and way.hits >= 2 and way.missed <= FAR_MISS and math.hypot(way.x - x, way.y - y) <= far
            for way in self.ways
        )

    def bodies(self):
        """The strangers: (where each is now and was the frames before — the last one first, working px of the
        picture —, how far around its middle is the stranger)."""
        return [
            (
                np.asarray(way.was[::-1], dtype=np.float64) + (self.gx, self.gy),
                way.size + FAR_BODY + (FAR_BOX if way.hid else 0),
            )
            for way in self.ways
            if way.stranger
        ]


class _Way:
    """One moving thing's way over the ground (Strangers), working px."""

    __slots__ = (
        "x",
        "y",
        "vx",
        "vy",
        "age",
        "hits",
        "missed",
        "born",
        "seen",
        "size",
        "own",
        "stranger",
        "was",
        "near",
        "ride",
        "hid",
        "long",
        "first",
        "goes",
        "mark",
    )

    def __init__(self, x, y, size, own, mark=(2e9, 2e9)):
        self.x, self.y = x, y
        self.vx = self.vy = 0.0
        self.age, self.hits, self.missed = 0, 1, 0
        self.born = self.seen = self.first = (x, y)
        self.mark = mark  # where the mark was when it began (what goes on beside the mark is a part of the object)
        self.goes = False  # it is a thing that goes over the ground (whoever's)
        self.size = size
        self.own = own  # it began at the object: its own motion, never a stranger
        self.stranger = False
        self.long = False  # … followed a long way: such a thing does not just vanish
        self.was = [(x, y)]
        self.near = self.ride = None
        self.hid = False  # it is inside another moving thing


class Look:
    """An object's look and how well it matches every place of a picture: the normalised cross-correlation with the
    middle of the look weighted more (the weights' sum is 1)."""

    def __init__(self, patch):
        self.n = patch.shape[0]
        self.w = _weights(self.n)
        self._rows = {}
        self.set(patch)

    def set(self, patch):
        patch = np.asarray(patch, dtype=np.float64)
        self.patch = patch
        t = patch - float((self.w * patch).sum())
        self.tw = self.w * t
        self.norm = float((self.tw * t).sum())  # Σ w·t²
        self._fft = {}

    def rows(self, r: int):
        """The weights of one row of the look at each of the 2r+1 places it is tried at along a row of n+2r samples
        (the look's weights are those of a row times those of a column)."""
        got = self._rows.get(r)
        if got is None:
            one = self.w.sum(0)
            got = np.zeros((2 * r + 1, self.n + 2 * r), dtype=np.float32)
            for i in range(2 * r + 1):
                got[i, i : i + self.n] = one
            self._rows = {r: got}
        return got

    @property
    def contrast(self) -> float:
        """How much its brightness varies under the weights (0..255)."""
        return self.norm**0.5

    def learn(self, patch, rate: float):
        self.set((1.0 - rate) * self.patch + rate * np.asarray(patch, dtype=np.float64))

    def _kernels(self, shape):
        got = self._fft.get(shape)
        if got is None:
            got = (np.conj(np.fft.rfft2(self.tw, shape)), np.conj(np.fft.rfft2(self.w, shape)))
            self._fft = {shape: got}
        return got

    def scores(self, image, others=()):
        """The match (-1..1) at every place the look fits in `image`; with `others` (looks of the same size): a list of
        the maps, this look's first (the picture's own sums are worked out once for all of them)."""
        image = np.asarray(image, dtype=np.float64)
        h, w = image.shape
        n = self.n
        shape = (zt._fast_len(h), zt._fast_len(w))
        ktw, kw = self._kernels(shape)
        f1, f2 = np.fft.rfft2(image, shape), np.fft.rfft2(image * image, shape)
        oh, ow = h - n + 1, w - n + 1
        mean = np.fft.irfft2(f1 * kw, shape)[:oh, :ow]
        var = np.maximum(np.fft.irfft2(f2 * kw, shape)[:oh, :ow] - mean * mean, 0.0)
        maps = []
        for look in (self, *others):
            corr = np.fft.irfft2(f1 * look._kernels(shape)[0], shape)[:oh, :ow]
            maps.append(np.where(var > 1.0, corr / np.maximum(np.sqrt(var * look.norm), 1e-6), 0.0))
        return maps if others else maps[0]

    def score(self, patch) -> float:
        """The match of one picture as big as the look."""
        patch = np.asarray(patch, dtype=np.float64)
        mean = float((self.w * patch).sum())
        var = float((self.w * patch * patch).sum()) - mean * mean
        if var <= 1.0 or self.norm <= 0:
            return 0.0
        return float((self.tw * patch).sum() / (var * self.norm) ** 0.5)


def _best(score, near=None):
    """The best place of a score map (y, x to a fraction of a sample), its score, and how much better it is than
    anywhere farther than a few samples from it."""
    py, px, best, _ = zt._peak(score, near)
    iy, ix = int(round(py)), int(round(px))
    r = max(2, min(score.shape) // 6)
    others = score.copy()
    others[max(0, iy - r) : iy + r + 1, max(0, ix - r) : ix + r + 1] = -1.0
    rest = float(others.max()) if others.size else -1.0
    return py, px, best, best - max(rest, 0.0)


class ObjectTracker:
    """Follows one object of a gray frame (its own pixels) from frame to frame."""

    def __init__(self):
        self.mask = None  # as ZoneTracker.mask: the camera's own window in the frame, nothing is matched inside it
        self.moves = Moves()
        self.strangers = Strangers()
        self.reset()

    def reset(self):
        self.look = None  # its look now
        self.moves.reset()
        self.moves.fresh = True
        self.strangers.reset()
        self._way = []  # where the look now was found the last frames, laid onto the ground, and how much it moved there
        self._over = (0.0, 0.0)  # how the ground went since (pixels of the frame)
        self._empty = 0  # frames in a row the place of the click was seen empty of it
        self._rode = RODE + 1  # frames since it was last put where its motion is
        self._held = 0  # sure frames its look has stood on the ground by itself, not put where its motion is
        self._held_at = (0.0, 0.0)
        self._put = (0.0, 0.0)  # where its motion last put it, taken along with the ground since
        self._blob = self._origin = self._tail = None
        self._front = 0.0  # the farthest its motion has been from the tail of its way, samples
        self._anew = True
        self.learns = False  # the judge's own pictures are kept up while the wide look is shown the last frames
        self.judges = False  # the judge of motion is at work: the wide look has seen enough around the object (judge())
        self._strangers = 0
        self.carried = False
        self._born = None
        self._heading = None  # which way its motion goes over the ground (a unit vector), when its way is long enough
        self._offset = None  # the place clicked from where its motion is strongest (see _carry)
        self._proven = 0  # frames in a row that way has been measured
        self._blind = 0  # frames in a row it alone has put the mark
        self._first_at = None  # how the look at the click matches all over this frame's picture (see _first_near)
        self.in_motion = 0.0  # how much the place it was found at moves against the ground (0..1)
        self.first = None  # its look at the click
        self.pos = None  # its middle, pixels of the frame given (x, y)
        self.rel = (0.0, 0.0)  # its own motion against its surroundings, pixels a frame
        self.vel = (0.0, 0.0)  # its motion in the picture, pixels a frame (when the surroundings' is not known)
        self.step = 1.0  # pixels of the frame a sample of its look
        self.step0 = 1.0  # … at the click (its size since: step / step0)
        self.k = 1.0  # pixels of the frame a working pixel
        self.size = 0.0  # its size at the click, working px
        self.score = 0.0
        self.step_own = (0.0, 0.0)  # this frame's own step over the ground, pixels of the frame; None: a jump
        self._at_edge = False  # last seen near the frame's edge (only from there can it have left the frame)
        self.level = 1.0  # how well it has matched lately (a running mean of the found frames' scores)
        self._found = 0
        self.sure = 0  # sure frames in a row
        self.weak = 0  # frames in a row it was not found
        self.lost = False
        self.outside = False
        self.at_ground = 1.0  # the last frame: how well its look matched a given place (TargetTracker: on the ground)
        self._since = 0
        self._tries = 0
        self._lost_for = 0

    @property
    def following(self) -> bool:
        return self.look is not None

    @property
    def left(self) -> bool:
        """It was seen gone from where a picture taken earlier had it: it does move over this ground."""
        return self.moves.left or self.moves.left_before

    @property
    def scale(self) -> float:
        """Its size now against its size at the click."""
        return self.step / self.step0

    def _in_mask(self, x, y, w, h) -> bool:
        m = self.mask
        return m is not None and m[0] * w <= x <= m[2] * w and m[1] * h <= y <= m[3] * h

    def start(self, img, fx: float, fy: float, size: float, k: float) -> bool:
        """The object at (fx, fy) (fractions) of this frame; `size`: its size, working px (0 = not known); `k`: pixels
        of this frame a working pixel. False when nothing there stands out (plain ground)."""
        self.reset()
        h, w = img.shape
        self.k = float(k)
        cx, cy = fx * w, fy * h
        own = thing_size(img, cx, cy, SIZE_MAX * k) / k  # the thing under the click itself, on the frame's own pixels
        if own > 0:
            size = own
        size = min(max(size if size > 0 else SIZE_DEFAULT, SIZE_MIN), SIZE_MAX)
        self.size = size
        span = max(ROOM * size * k, float(LOOK_MIN))  # pixels of the frame
        self.step = self.step0 = max(1.0, span / LOOK)
        n = max(LOOK_MIN, int(round(span / self.step)))
        look = Look(sample(img, cx, cy, self.step, n))
        if look.contrast < FLAT:
            return False
        self.look = look
        self.first = Look(look.patch)
        self.pos = (cx, cy)
        return True

    def put(self, place):
        """Back onto `place` (pixels of the frame), standing: the ground tracker holds there and the look went astray."""
        self.pos = (float(place[0]), float(place[1]))
        self.rel = self.vel = (0.0, 0.0)
        self.lost = self.outside = False
        self.weak = self.sure = 0
        self._lost_for = 0
        self._way = []
        self._offset = None

    def rescale(self, ratio: float, k: float, tall: float | None = None):
        """The frame's own size changed `ratio` times (`tall`: its height, when not the same): the place, the motion
        and the samples' size go with it."""
        tall = ratio if tall is None else tall
        self.pos = (self.pos[0] * ratio, self.pos[1] * tall)
        self.rel = (self.rel[0] * ratio, self.rel[1] * tall)
        self.vel = (self.vel[0] * ratio, self.vel[1] * tall)
        self.step *= ratio
        self.step0 *= ratio
        self.k = float(k)
        self._over = (self._over[0] * ratio, self._over[1] * tall)
        self._way = [(x * ratio, y * tall, m) for x, y, m in self._way]
        self._put = (self._put[0] * ratio, self._put[1] * tall)
        self._held_at = (self._held_at[0] * ratio, self._held_at[1] * tall)
        # (the judge's places on the ground are in its samples, which grow with the frame: only the way goes along)

    def _search(self, img, cx, cy, radius, step=None, near=True, moved=None):
        """The best place of the look now, and of the look at the click, within `radius` (pixels of the frame) of
        (cx, cy): two of (x, y, score, how distinct), then the look-now's score map and its half-width in samples."""
        step = step or self.step
        r = max(2, int(math.ceil(radius / step)))
        r = min(r, (SPAN_MAX - self.look.n) // 2)
        n = self.look.n + 2 * r
        picture = sample(img, cx, cy, step, n)
        maps = plain = self.look.scores(picture, (self.first,))
        self._first_at = (plain[1], cx, cy, step, r)
        self._moves = went = None
        self._r = r
        if moved is not None and MOVES > 0 and (self.judges or self.learns):
            # where it is in this picture, should it be the one «at the click» (the first the judge gets: a frame
            # after the click, and a quick thing is not in its middle any more), and how many samples it fills
            core = max(2, int(round(self.size * self.scale * self.k / step)))
            c = min(core, r)
            py, px = divmod(int(np.argmax(plain[0][r - c : r + c + 1, r - c : r + c + 1])), 2 * c + 1)
            at = (r - c + py + self.look.n // 2, r - c + px + self.look.n // 2)
            self._corner = (cx - n * step / 2, cy - n * step / 2)
            # (the judge's samples are the look's own. Coarser ones were tried for the time they save — half a working
            # pixel a sample: a city and a forest then pass for things that move)
            per = self.k / step
            # the strangers in this picture's samples
            others = [((was * self.k - self._corner) / step, far * per) for was, far in self.strangers.bodies()]
            changed = self.moves.see(picture, *self._corner, step, moved, (r, self.look.n), core, at, others)
            if changed is not None and self.judges:
                # (how much changes under the look's weights at every place it is tried at: the weights are a bell
                # each way, so rows, then columns)
                rows = self.look.rows(r)
                e = rows @ changed @ rows.T
                # what changes over MOST of the picture is the ground not laid onto itself (a roll, a turn, things
                # standing high): a thing that moves stands out of that, in a small part of the picture
                half = self.look.n / 2
                floor = max(MOVES_FLOOR * self._around_them(e, self.moves.them, half), MOVES_NOISE)
                full = MOVES_FULL * max(self.first.contrast, FLAT)
                m = np.clip((e - floor) / full, 0.0, 1.0)
                self._changed = (changed, floor, full)
                near = MOVES_NEAR * self.size * self.scale + MOVES_GROW * self.weak
                d = (np.arange(2 * r + 1) - r) / max(near * self.k / step, 1.0)
                m = m * np.exp(-0.5 * (d[:, None] ** 2 + d[None, :] ** 2))
                self._moves = m
                one = plain[1]
                went = one + MOVES * m
                # its rivals are the other places that move: a still one that looks alike is not it (the object
                # crossing onto other ground looks less like its first picture than some still place does)
                went = np.where(m >= MOVES_SURE, went, -1.0)
        elif moved is None or MOVES > 0:
            self.moves.forget()
        found = []
        self._at = []
        for score in maps:
            py, px, best, distinct = _best(score, (r, r) if near else None)
            self._at.append((min(max(py, 0), score.shape[0] - 1), min(max(px, 0), score.shape[1] - 1)))
            found.append((cx + (px - r) * step, cy + (py - r) * step, min(best, 1.0), distinct))
        # (how well the place found looks like the object, whatever moves there)
        self._plain = [float(one[int(round(py)), int(round(px))]) for one, (py, px) in zip(plain, self._at)]
        # the look at the click, where it is found when — among the places that look alike — the one that moves counts
        self._went = None
        self._born = None  # (no picture of what moves in this frame: nowhere to carry the mark to)
        if went is not None:
            py, px, best, distinct = _best(went, (r, r) if near else None)
            iy, ix = min(max(int(round(py)), 0), 2 * r), min(max(int(round(px)), 0), 2 * r)
            ny, nx = (int(round(v)) for v in self._at[0])
            self._went = (
                cx + (px - r) * step,
                cy + (py - r) * step,
                best,
                distinct,
                float(plain[1][iy, ix]),
                float(self._moves[iy, ix]),
                float(self._moves[ny, nx]),
                float(plain[1][ny, nx]),
            )
            self._see_it_leave()
        return found[0], found[1], maps[0], r

    @staticmethod
    def _around_them(m, others, half):
        """What changes «all around» in the map `m` (its sample (0, 0) is `half` samples into the picture): the
        MOVES_AROUND-th percentile of the ground — the strangers are things that move, not the ground laid badly onto
        itself (a stranger and the object together fill more than the rest of the percentile: nothing «moved» then)."""
        if not others:
            return float(np.percentile(m, MOVES_AROUND))
        ground = np.ones(m.shape, dtype=bool)
        for x, y, far in others:
            far += half
            ground[
                max(0, int(y - half - far)) : max(0, int(y - half + far) + 1),
                max(0, int(x - half - far)) : max(0, int(x - half + far) + 1),
            ] = False
        return (
            float(np.percentile(m[ground], MOVES_AROUND))
            if ground.sum() >= 0.3 * ground.size
            else float(np.percentile(m, MOVES_AROUND))
        )

    def _see_it_leave(self):
        """Whether the object LEFT the place it was clicked at, and where its motion is now (`_born`, pixels of the
        frame; None: not known). The proof is a motion BORN at that place: it begins within the object's reach of it
        and is followed over the ground from frame to frame, a way from its tail to where it is strongest. What moves
        beside that way came from somewhere else: a stranger (a passer, another car). While one is near, and for
        BORN_ALONE frames after, nothing is proven and the mark is not carried — a passer crossing a standing object
        changes its place exactly as the object's own leaving would."""
        mv = self.moves
        self._born = None
        if mv.forgot:
            # the judge's pictures begin anew (a frame without the ground's motion, another size of the samples), and
            # with them the ground's own coordinates: the way of the object's motion begins anew too, at the place the
            # new first picture has the object. Kept where it was last seen, the object's own motion — gone on for
            # the frames the judge saw nothing — came back beyond its reach: a stranger, never followed again
            mv.forgot = False
            self._anew = True
        if self._anew:
            if mv.first is None:
                return
            _, px, py, _, (qy, qx, e, _, _) = mv.first
            self._tail = self._origin = self._blob = (px + qx + e / 2, py + qy + e / 2)
            self._front = 0.0
            self._anew = False
            self._empty = 0
        if self._changed is None:
            return
        changed, floor, full = self._changed
        if self._origin is None:  # (not alone: whatever moves is measured from where its look is)
            self._tail = self._blob = (mv.ax + changed.shape[1] / 2, mv.ay + changed.shape[0] / 2)
            self._front = 0.0
        per = self.k / mv.step  # samples a working pixel
        e = max(2, int(round(self.size * self.scale * per)))
        e = min(e, changed.shape[0] // 4)

        def parts(a):
            c = np.zeros((a.shape[0] + 1, a.shape[1] + 1), dtype=np.float64)
            c[1:, 1:] = a.cumsum(0).cumsum(1)
            return (c[e:, e:] - c[:-e, e:] - c[e:, :-e] + c[:-e, :-e]) / (e * e)

        m = parts(changed)
        floor2 = max(MOVES_FLOOR * self._around_them(m, mv.them, e / 2), MOVES_NOISE)
        # (a frame where the picture as a whole does not lie on the old one — a jolt, a smear — shows no strangers)
        m = (m - floor2) / full
        ys, xs = np.nonzero(m >= MOVES_SURE)
        reach = (0.5 * self.size * self.scale + BORN_REACH) * per + e / 2
        # (all in samples of the ground: the picture's corner is at (mv.ax, mv.ay) there)
        tx, ty = self._tail
        bx, by = self._blob[0] - tx, self._blob[1] - ty
        dx, dy = xs + e / 2 + mv.ax - tx, ys + e / 2 + mv.ay - ty  # from the tail of its way
        n2 = bx * bx + by * by
        t = np.clip((dx * bx + dy * by) / n2, 0.0, 1.0) if n2 > 0 else np.zeros(len(dx))
        off = np.hypot(dx - t * bx, dy - t * by)
        # what moves where a stranger is (a way of its own, begun away from the object: Strangers) is the stranger
        alien = np.zeros(len(xs), dtype=bool)
        if len(xs):
            for sx, sy, body in mv.them:
                alien |= np.hypot(xs + e / 2 - sx, ys + e / 2 - sy) <= body
            alien &= off <= BORN_ZONE * reach
        ghost = mv.ghost
        gone = (ghost[0] - floor) / full if ghost is not None else -1.0
        strangers = int(alien.sum())
        peak = None
        mine = ~alien & (off <= reach)
        if self.left and self.pos is not None and len(xs):
            # It has left and is followed: its motion is also what moves where the OBJECT is by now (the mark, gone on
            # by its look and its speed), not only beside where that motion was seen last. A quick object is beyond
            # that reach after the few frames its motion is not seen — every time the judge's pictures begin anew
            # (it rides out of the first one) — and its motion, never found again, held the mark's look to nothing
            # (640, fox, a 4-px car at 2 px a frame: 27 % held, 67 % with no judge at all).
            mx = mv.ax + (self.pos[0] + self.vel[0] - self._corner[0]) / mv.step - tx
            my = mv.ay + (self.pos[1] + self.vel[1] - self._corner[1]) / mv.step - ty
            mine |= ~alien & (np.hypot(dx - mx, dy - my) <= reach)
        if self.left and self._held > RODE:
            # its look has stood on the ground by itself for a while, sure, and no motion carried it: it stands. Whether
            # it stopped, or never left (a passer covered it and walked on), it is judged anew as at the click: the way
            # it — or that passer — came by is no longer its own, the next one walking the same path is a stranger
            mv.fresh, mv.left, mv.left_before = True, False, False
            self._anew = True
            self._held = 0
            return
        # Never back onto where it was — a working pixel behind the FARTHEST its motion has been, not behind where it
        # was found last: the place it left differs from the click's picture for good (all of it that is wider than
        # the part clicked: a car clicked on its roof), and a motion allowed a pixel back every frame walked back
        # onto that place and stayed, the object gone on (1280, forest, a 4-px car from standing: 11 % held).
        own = mine & (np.hypot(dx, dy) >= self._front - per)
        if own.any():
            v = m[ys[own], xs[own]]
            i = int(np.argmax(v))
            peak = (float(dx[own][i]) + tx, float(dy[own][i]) + ty)
        if strangers:
            self._strangers = BORN_ALONE
            self._empty = 0
        elif self._strangers > 0:
            self._strangers -= 1
            if self._strangers == 0:  # alone again: from the picture of where it is now
                mv.fresh, mv.left, mv.left_before = True, False, mv.left or mv.left_before
                self._anew = True
        if self._strangers > 0 or self._origin is None:
            self._origin = None
            return
        if peak is not None:
            self._blob = peak
            far = math.hypot(peak[0] - tx, peak[1] - ty)
            self._front = max(self._front, far)
            if far > 3 * reach:  # (its way is long: what comes near its old part is a stranger again)
                f = (far - 3 * reach) / far
                self._tail = (tx + f * (peak[0] - tx), ty + f * (peak[1] - ty))
                self._front = 3 * reach
        ox, oy = self._origin
        away = math.hypot(self._blob[0] - ox, self._blob[1] - oy) >= max(MOVED_MIN, MOVED_SIZE * self.size) * per
        stays = away and peak is not None and gone >= BORN_GONE and not self.left and mv.still_there() >= BORN_STAYS
        if stays:
            # the motion goes, and what was clicked is still at its place: it has not left it yet — or the first
            # picture had another thing touching the object (a passer right beside it at the click), and that one
            # walked off: once the motion is clear of the place, it is a stranger's
            self._empty = 0
            clear = (1.5 * self.size * self.scale + BORN_REACH) * per
            if math.hypot(self._blob[0] - ox, self._blob[1] - oy) >= clear:
                self._strangers = BORN_ALONE
                self._origin = None
        elif away and peak is not None and gone >= BORN_GONE and self._goes():
            self._empty += 1
            if self._empty >= BORN_FRAMES:
                if not self.left:
                    self._held = 0
                mv.left = True
        elif not self.left:
            self._empty = 0
        if self.left and peak is not None:
            self._born = (
                self._corner[0] + (self._blob[0] - mv.ax) * mv.step,
                self._corner[1] + (self._blob[1] - mv.ay) * mv.step,
            )
            wx, wy = self._blob[0] - self._tail[0], self._blob[1] - self._tail[1]
            far = math.hypot(wx, wy)
            self._heading = (wx / far, wy / far) if far >= reach else None

    def _first_near(self, x, y, far):
        """The best place of the look at the click within `far` pixels of (x, y): (x, y, score), or None when that
        place is not in this frame's picture."""
        scores, cx, cy, step, r = self._first_at
        px, py = (x - cx) / step + r, (y - cy) / step + r
        n = max(1, int(far / step))
        x0, x1 = max(int(round(px)) - n, 0), min(int(round(px)) + n, 2 * r)
        y0, y1 = max(int(round(py)) - n, 0), min(int(round(py)) + n, 2 * r)
        if x0 > x1 or y0 > y1:
            return None
        part = scores[y0 : y1 + 1, x0 : x1 + 1]
        ys, xs = np.mgrid[y0 : y1 + 1, x0 : x1 + 1]
        part = np.where(np.hypot(xs - px, ys - py) <= far / step, part, -1.0)
        iy, ix = divmod(int(np.argmax(part)), part.shape[1])
        return cx + (x0 + ix - r) * step, cy + (y0 + iy - r) * step, float(part[iy, ix])

    def _carry(self, x, y, best, first, anchored, gx, gy, known=True):
        """Where the mark goes in a frame its motion carries it, and whether anything SAW it there: the place CLICKED,
        not where the motion is strongest. That point is on the object's end — the part that has come onto new ground
        since the picture it is compared with, its nose — or in its middle, and stays on one of the two for frames
        on end; the place clicked is some way behind it. Put onto the point itself, the mark stood on the nose of a
        6-px car half the time, its look was renewed there, and once the motion was not seen (the judge's pictures
        beginning anew in a shaking frame) it stayed on that edge and slipped to the ground beside (640, fox, 6 px at
        0.5 px a frame: 43 % held from the worst click, 94 % with no judge at all).
        The way from the point to the place clicked is REMEMBERED (`_offset`, in the object's own size and along its
        heading: it turns and grows with the object). It BEGINS where the mark's own look has been going, in the
        frame its motion is first followed, and is measured anew by the look at the click — which need not be better
        there than anywhere else (a small thing on bare ground never is) but must be found where the place clicked
        can BE: within the object's body of where the way remembered puts it, or as far from the point as the place
        clicked can be, AND no farther from where the mark should have got to by its own going than one frame's jump
        (`JUMP`). Without the last, a patch of ground that looks the same, a whole object away from the point, was
        taken for the place clicked in one frame and the mark stood beside the object from then on (1280, a 2-px car:
        52 % held where 97 % were; a passer beside a standing thing took the mark).
        The way is PROVEN when it has been measured `PROVEN` frames in a row; only then may it put the mark alone, in
        a frame neither look says the place — for `PAUSE` frames in a row at most, and such a frame does not renew the
        look (nothing saw the object there). Then it is forgotten and the mark goes where the motion is strongest, as
        before any of this. In a frame the picture's own motion is not known nothing is measured.
        (x, y), `best`: where the look now put the mark this frame; `first`, `anchored`: the look at the click's best
        place in all the picture, and whether it is sure; (gx, gy): where the mark should be by how it has been
        going; `known`: the picture's motion since the last frame is known."""
        k = self.k
        bx, by = self._born
        unit = self.scale * k  # (pixels of the frame a working pixel of the object at its size at the click)
        body = (0.5 * self.size * self.scale + BORN_REACH) * k
        # (the point is the middle of a window as wide as the object, found within `body` of its way: farther from
        # the mark than this it is not on the same thing)
        most = (self.size * self.scale + BORN_REACH) * k
        jump = JUMP * k + math.hypot(*self.rel)
        head = self._heading
        if anchored and math.hypot(first[0] - bx, first[1] - by) <= body:
            # (its look at the click, surely found within its own body of where its motion is strongest, is the
            # place clicked to the pixel: the strongest motion is at the edge of a big object, not its middle)
            plain = (first[0], first[1])
        else:
            plain = (bx, by)
        if not known:
            self._proven = 0
            return plain[0], plain[1], True
        found = None
        if self._offset is None:
            # its motion and the mark known together for the first time: the mark is where its look has been going
            if best >= GOOD and math.hypot(x - bx, y - by) <= most and math.hypot(x - gx, y - gy) <= jump:
                found = (x, y)
            self._proven = self._blind = 0
        else:
            ox, oy, was = self._offset
            if was is not None and head is not None:  # (it has turned since: the way turns with it)
                c, s = was[0] * head[0] + was[1] * head[1], was[0] * head[1] - was[1] * head[0]
                ox, oy = ox * c - oy * s, ox * s + oy * c
            tx, ty = bx + ox * unit, by + oy * unit
            if anchored and (
                math.hypot(first[0] - tx, first[1] - ty) <= body or math.hypot(first[0] - bx, first[1] - by) <= most
            ):
                found = (first[0], first[1])
            else:
                # … and when it is not there (the point went from the object's middle to its nose, farther than its
                # body): anywhere the point can be from the place clicked
                for near in (self._first_near(tx, ty, body), self._first_near(bx, by, most)):
                    if near is not None and near[2] >= GOOD and math.hypot(near[0] - gx, near[1] - gy) <= jump:
                        found = (near[0], near[1])
                        break
                else:
                    if best >= GOOD and math.hypot(x - tx, y - ty) <= body:
                        # the look at the click found nowhere near (a smear, the object has turned a little): the
                        # look NOW, sure within the object's body of where the way remembered puts it, has been on
                        # the place clicked until this frame and says where that is. The way itself stays as it was
                        # remembered: measured by a look that is renewed on what is under it, it would creep behind
                        # the object with the look, onto ground that looks the same
                        self._blind = 0
                        return x, y, True
                    if self._proven >= PROVEN and self._blind < PAUSE:
                        self._blind += 1
                        return tx, ty, False
        if found is None:
            self._offset = None
            self._proven = self._blind = 0
            return plain[0], plain[1], True
        ox, oy = found[0] - bx, found[1] - by
        far = math.hypot(ox, oy)
        if far > most:
            ox, oy = ox * most / far, oy * most / far
        self._offset = (ox / unit, oy / unit, head)
        self._proven = min(self._proven + 1, PROVEN)
        self._blind = 0
        return bx + ox, by + oy, True

    def _reach(self) -> float:
        """What begins this near the object's middle is its own motion (working px)."""
        return 0.5 * self.size * self.scale + BORN_REACH + FAR_BODY

    def _level(self) -> float:
        """A change this much above the picture's own (0..255) is a thing that moves."""
        return MOVES_SURE * MOVES_FULL * max(self.first.contrast, FLAT)

    def watch(self, work, place):
        """A working picture from before the judge of motion begins, the oldest first, and where the ground the object
        is on (when the last of them is taken) is in it, working px: Strangers.watch. The first one begins the wide
        look anew."""
        if self.strangers.old is None:
            self.strangers.reset()
        self.strangers.watch(work, place, self._reach(), self._level())

    def judge(self, work, mark):
        """After the last watch() — `work`, the frame the object was just looked for in, `mark`: where the object is in
        it (working px): the wide look has seen who moves around the object, the judge of motion begins (from its next
        frame on, as after a click). Not when the pictures watched were too few to have seen a stranger come: the
        judge stays off."""
        self.strangers.click(work, mark, self.size * self.scale, self._level())
        self.judges = not self.strangers.blind

    def seen(self, work, moved, mark):
        """A frame that came between the last watch() and the judge's first one: the wide look sees it as it would
        have in update() (`moved`: the ground's motion to it, `mark`: where the object was found in it, working px)."""
        if self.judges:
            self.strangers.see(work, moved, mark, self._reach(), self._level())

    def _goes(self) -> bool:
        """The motion that left the object's place is a thing the wide look follows too — begun at the object, going
        on over the ground. The judge's own pictures show a change of any kind and speed (a passer too slow for the
        wide look to know as a stranger changes the object's place exactly as its leaving would): what the wide look
        cannot tell from a stranger is no proof. Asked only while the wide look sees somebody near who did not begin at
        the object (Strangers.someone), or the click fell on a thing that had STOOD there (Strangers.stood: a passer of
        2 px, too slow and small for the wide look, crossing it is all that «leaves»). A thing clicked while it went,
        with nobody around — a walker of 2 px the wide look does not see at all — leaves its place by the judge's own
        pictures alone."""
        near = (self.pos[0] / self.k, self.pos[1] / self.k), SOMEONE * self._reach()
        if not self.strangers.stood and not self.strangers.someone(*near):
            return True
        mv = self.moves
        x = (self._corner[0] + (self._blob[0] - mv.ax) * mv.step) / self.k
        y = (self._corner[1] + (self._blob[1] - mv.ay) * mv.step) / self.k
        return self.strangers.goes(x, y, self._reach())

    def _value(self, score, r, step, cx, cy, x, y) -> float:
        """The score map's value at the frame's place (x, y) (the map is centred on (cx, cy)); -1 outside it."""
        ix, iy = int(round((x - cx) / step + r)), int(round((y - cy) / step + r))
        if 0 <= iy < score.shape[0] and 0 <= ix < score.shape[1]:
            return float(score[iy, ix])
        return -1.0

    def update(self, img, moved=None, ground=None, work=None):
        """A new frame. `moved`: how the picture around the object moved since the last frame (working px), None when
        not known; `ground`: a place (pixels of the frame) to say how well the look matches THERE (at_ground). Its
        middle now (pixels of the frame), or None before start()."""
        if self.look is None:
            return None
        h, w = img.shape
        k = self.k
        if work is None or moved is None or MOVES <= 0:
            # the wide look loses the ground it has been watching: what it knew of who moves there is gone, and the
            # judge of motion with it (TargetTracker brings both back from the frames kept)
            self.strangers.reset()
            self.judges = False
        elif self.judges:
            self.strangers.see(work, moved, (self.pos[0] / k, self.pos[1] / k), self._reach(), self._level())
        if moved is not None:
            step_x, step_y = moved[0] * k + self.rel[0], moved[1] * k + self.rel[1]
        else:
            step_x, step_y = self.vel
        gx, gy = self.pos[0] + step_x, self.pos[1] + step_y
        if self.lost:
            return self._find_again(img, gx, gy, w, h)
        if not (0 <= gx <= w - 1 and 0 <= gy <= h - 1):
            self.lost = self.outside = True
            self.sure = 0
            return self.pos
        if self._in_mask(gx, gy, w, h):
            return self._coast(gx, gy)
        radius = (RADIUS if moved is not None and self.weak == 0 else RADIUS_WIDE) * k
        if moved is None:
            self._way = []
        else:
            self._over = (self._over[0] + moved[0] * k, self._over[1] + moved[1] * k)
            self._put = (self._put[0] + moved[0] * k, self._put[1] + moved[1] * k)
        self.step_own = (0.0, 0.0)
        (x, y, best, distinct), first, score, r = self._search(
            img, gx, gy, radius, moved=None if moved is None else (moved[0] * k, moved[1] * k)
        )
        if ground is not None:
            self.at_ground = self._value(score, r, self.step, gx, gy, *ground)
        # Its look at the click still found (it has not turned): that place is the one clicked, to the pixel. The look
        # now is renewed every sure frame and would creep off the middle of a big object little by little.
        anchored = first[2] >= GOOD and first[3] >= DISTINCT
        plain = self._plain[0]
        apart = math.hypot(first[0] - x, first[1] - y) > ANCHOR * self.look.n * self.step
        went = False
        if self._went is not None:
            wx, wy, wbest, wdistinct, wplain, wm, m_now, plain_now = self._went
            # the look now is not sure which of the places that look alike is it …
            tied = best < GOOD or distinct < DISTINCT
            # … or it stands on the ground, on a place that no more looks like the object at the click
            stands = (
                len(self._way) >= STANDS_FRAMES
                and math.hypot(x - self._over[0] - self._way[0][0], y - self._over[1] - self._way[0][1])
                <= STANDS_WAY * k
                and plain_now < MOVES_LOOK
                and all(m is not None and m < MOVES_SURE for _, _, m in self._way)
            )
            # … or it has just jumped, unlike how it has been going (onto another thing that looks the same)
            jumped = math.hypot(
                x - self.pos[0] - moved[0] * k - self.rel[0], y - self.pos[1] - moved[1] * k - self.rel[1]
            ) > JUMP * k + math.hypot(*self.rel)
            went = (
                self._born is None  # (its own motion, followed over the ground, says more: the mark is carried by it)
                and wbest >= GOOD
                and wdistinct >= DISTINCT
                and wplain >= MOVES_LOOK
                and wm >= MOVES_SURE
                and self.left
                and self._strangers == 0
                and m_now <= 0.5 * wm
                and (stands or ((tied or jumped) and math.hypot(wx - gx, wy - gy) <= JUMP * k + math.hypot(*self.rel)))
                and (
                    wplain >= plain_now or plain_now < GOOD
                )  # (the object at the click is not surely where the look is)
                and math.hypot(wx - x, wy - y) > ANCHOR * self.look.n * self.step
            )
        # the look now is renewed on what is under it: when the object walks off slowly it stays on the ground, which
        # looks nearly the same. The look at the click found where something MOVES, the look now on still ground: the
        # object is the one that moves.
        if went:
            # from here on: against the picture where it surely is
            self.moves.fresh, self.moves.left, self.moves.left_before = True, False, True
            self._anew = True
            self._offset = None
            x, y, best, distinct, plain = wx, wy, min(wbest, 1.0), wdistinct, wplain
        elif anchored and (best < WEAK or not apart):
            x, y, best, distinct = first
            plain = self._plain[1]
        # the motion born at its place is followed alone (no stranger near): the object is where that motion is,
        # whatever its look says. (Carried only when the look was in doubt or far from the motion, a slow walker and a
        # small car stayed behind on ground that looks the same: m-walker 97 → 72 %, m-small 88 → 76 %.)
        self.carried = self._born is not None
        at = (x - self._over[0], y - self._over[1])  # (over the ground)
        if self.carried or went or self._held == 0:
            self._held, self._held_at = (0 if self.carried or went else 1), at
        elif math.hypot(at[0] - self._held_at[0], at[1] - self._held_at[1]) > HELD_WAY * k:
            self._held, self._held_at = 1, at  # (it goes)
        elif best >= GOOD:
            self._held += 1
        if self.carried:
            x, y, seen = self._carry(x, y, best, first, anchored, gx, gy, moved is not None)
            self._rode = 0
            self._put = (x, y)
        else:
            self._rode = min(self._rode + 1, RODE + 1)
            if self._rode > RODE:  # (its motion has not put it for long: what was remembered of it is old)
                self._offset = None
            if (
                not went
                and self.left
                and self._rode <= RODE
                and moved is not None
                # (from where its motion last put it, that place taken along with the ground: measured from where
                # the mark has been going on meanwhile, a wrong speed alone would keep it going)
                and math.hypot(x - self._put[0], y - self._put[1])
                > max(JUMP, 0.5 * self.size * self.scale + BORN_REACH) * k + math.hypot(*self.rel) * self._rode
            ):
                # its motion, followed until now, is not seen for a moment, and its look is found somewhere it cannot
                # have got to: it goes on as it moved
                return self._coast(gx, gy)
        self.score = best
        self.in_motion = 0.0
        if self._moves is not None and self.left:
            self.in_motion = max(0.0, self._value(self._moves, self._r, self.step, gx, gy, x, y))
        # (places that look the same — the stripes of a crossing — are no rivals of the one that moves)
        alone = distinct >= DISTINCT or self.in_motion >= MOVES_SURE
        if not self.carried and (best < max(WEAK, DROP * self.level) or not alone):
            self.sure = 0
            return self._coast(gx, gy)
        old = self.pos
        self.pos = (x, y)
        here = (x - self._over[0], y - self._over[1], self._went[6] if self._went is not None else None)
        self._way = ([] if went else self._way[-STANDS_FRAMES + 1 :]) + [here]
        self._at_edge = not (EDGE * w <= x <= (1 - EDGE) * w and EDGE * h <= y <= (1 - EDGE) * h)
        self.weak = 0
        self._lost_for = 0
        self._found += 1
        self.level += 0.1 * ((plain if went else best) - self.level)
        if self.carried:
            self.sure += 1
            self.vel = (0.5 * (x - old[0]) + 0.5 * self.vel[0], 0.5 * (y - old[1]) + 0.5 * self.vel[1])
            if moved is not None:
                own = self.step_own = (x - old[0] - moved[0] * k, y - old[1] - moved[1] * k)
                # (where its motion is strongest hops about inside the object from frame to frame: a hop is no speed,
                # and a moment of going on as it moved would take the mark away with it)
                hop = math.hypot(own[0] - self.rel[0], own[1] - self.rel[1])
                f = 0.3 * min(1.0, JUMP * k / hop) if hop > 0 else 0.0
                self.rel = (self.rel[0] + f * (own[0] - self.rel[0]), self.rel[1] + f * (own[1] - self.rel[1]))
            if seen:  # (put by the way remembered alone, nothing saw it there: its look is not renewed)
                self.look.learn(sample(img, x, y, self.step, self.look.n), LEARN)
        elif best >= GOOD:
            # only a sure frame says how it moves (an unsure one may be a little off: its place is taken, the motion
            # it would show is not)
            if not went:
                self.vel = (0.5 * (x - old[0]) + 0.5 * self.vel[0], 0.5 * (y - old[1]) + 0.5 * self.vel[1])
            if moved is not None:
                own = (x - old[0] - moved[0] * k, y - old[1] - moved[1] * k)
                # a step unlike how it has been going is a jump (to another thing that looks the same), not travel
                jump = math.hypot(own[0] - self.rel[0], own[1] - self.rel[1])
                jumped = jump > JUMP * k + math.hypot(*self.rel) and not went
                self.step_own = None if jumped else own
                # (the step back onto it is the way it went meanwhile, not its speed; and a jump while another thing
                # that moves is at it is no speed either: taken for one, it sent the mark flying off along the jump —
                # a thing crossing right over the object, the mark 12 px aside in one frame and 80 px away 30 frames
                # later. With nobody near, a jump is how a mark left behind on the ground gets to know its speed.)
                if not went and not (jumped and self._strangers > 0):
                    self.rel = (0.3 * own[0] + 0.7 * self.rel[0], 0.3 * own[1] + 0.7 * self.rel[1])
            self.sure += 1
            self.look.learn(sample(img, x, y, self.step, self.look.n), 1.0 if went else LEARN)
        else:
            self.sure = 0
        return self.pos

    def _coast(self, gx, gy):
        """Not seen this frame (hidden, smeared): it goes on as it moved; for long = lost, looked for along that way."""
        self.weak += 1
        self.pos = (gx, gy)
        self.rel = (self.rel[0] * REL_KEEP, self.rel[1] * REL_KEEP)
        if self.weak > COAST:
            self.lost = True
            self._since = 0
        return self.pos

    def _find_again(self, img, gx, gy, w, h):
        """Lost: its place goes on with the picture around it and its own last motion; every FIND_EVERY-th frame it is
        looked for around a point along that motion (in turn: as it moved, slower, faster), a part growing with the
        time lost, at one of several sizes in turn, with its look now and at the click."""
        self._lost_for += 1
        self.pos = (gx, gy)
        self.rel = (self.rel[0] * REL_KEEP, self.rel[1] * REL_KEEP)
        gone = not (-0.1 * w <= gx <= 1.1 * w and -0.1 * h <= gy <= 1.1 * h)
        if gone and self._at_edge:  # (last seen in the middle of the frame: hidden there, not «за кадром»)
            self.outside = True
        self._since += 1
        if self._since < FIND_EVERY:
            return self.pos
        self._since = 0
        scale = FIND_SCALES[self._tries % len(FIND_SCALES)]
        lead = FIND_LEADS[(self._tries // len(FIND_SCALES)) % len(FIND_LEADS)]
        self._tries += 1
        back = (1.0 - lead) * min(self._lost_for + COAST, 240)
        cx, cy = gx - self.rel[0] * back, gy - self.rel[1] * back
        cx, cy = min(max(cx, 0.0), w - 1.0), min(max(cy, 0.0), h - 1.0)
        radius = (RADIUS_WIDE + FIND_GROW * self._lost_for) * self.k
        step = max(min(1.0, self.step0), self.step * scale)  # (step0 < 1: the frame shrank since the click)
        found = None
        now, first, _, _ = self._search(img, cx, cy, radius, step, near=False)
        for got, by_first in ((now, False), (first, True)):
            if got[2] >= FIND_GOOD and got[3] >= FIND_DISTINCT and (found is None or got[2] > found[2]):
                found = (got[0], got[1], got[2], by_first)
        if found is None or self._in_mask(found[0], found[1], w, h):
            return self.pos
        x, y, best, by_first = found
        self.score = best
        self.step = step
        if by_first:
            self.look.set(self.first.patch)
        self.pos = (x, y)
        self._offset = None
        self.lost = self.outside = False
        self.level = best
        self.weak = 0
        self.sure = 1
        self._lost_for = 0
        self.vel = (0.0, 0.0)
        return self.pos


class TargetTracker:
    """What the station follows after a click: the ground there (zone_tracker.ZoneTracker) until the object clicked
    shows it moves against that ground, then the object (ObjectTracker). The same face as ZoneTracker (aim, update,
    position, lost, outside, following, size, score, mask); `update` also takes the frame's own luma."""

    def __init__(self):
        self.ground = zt.ZoneTracker()
        self.obj = ObjectTracker()
        self._probe = zt.ZoneTracker()  # only its _surroundings: the picture's motion around the object
        self._mask = None
        self._errors = set()
        self.reset()

    def _report(self, exc):
        """An error in the object's part never stops the ground tracker, but it is written to the crash reports, once
        per kind: otherwise a flight shows only «it does not follow»."""
        key = (type(exc).__name__, str(exc))
        if key not in self._errors:
            self._errors.add(key)
            sys.excepthook(type(exc), exc, exc.__traceback__)

    @property
    def mask(self):
        return self._mask

    @mask.setter
    def mask(self, value):
        self._mask = value
        self.ground.mask = self.obj.mask = self._probe.mask = value

    def reset(self):
        self.ground.reset()
        self.obj.reset()
        self.moving = False  # the object leads
        self._aim = None
        self._prev = None  # the last frame's texture (for the surroundings' motion around the object)
        self._away = 0
        self._from = (
            None  # (dx, dy), working px: where the object's look was first surely seen away from the ground's place
        )
        self._unsure = self._run = 0
        self._seen = 0
        self._stood = 0  # frames it has stood away from it without going on
        self._unbroken = False  # the object's look has been sure in every frame since it was last at the ground's place
        self._img_shape = None
        self._shown = None
        self._moved = (0.0, 0.0)
        self._kept = []  # the last working frames, the oldest first (those before the click too, when given)
        self._warm = None  # the wide look is being shown them: [frames, the object's ground in each, how many shown]
        self._wait = 0  # frames until they may be enough to try again

    def aim(self, fx: float, fy: float):
        self.reset()
        self.ground.aim(fx, fy)
        self._aim = (min(max(fx, 0.0), 1.0), min(max(fy, 0.0), 1.0))
        self._shown = self._aim

    # --- what the runtime and camera_zone read -----------------------------------------------------------------
    @property
    def following(self) -> bool:
        return self.obj.following if self.moving else self.ground.following

    @property
    def lost(self) -> bool:
        return self.obj.lost if self.moving else self.ground.lost

    @property
    def outside(self) -> bool:
        return self.obj.outside if self.moving else self.ground.outside

    @property
    def score(self) -> float:
        return self.obj.score if self.moving else self.ground.score

    @property
    def size(self) -> float:
        """The target's size, a fraction of the frame's width (0 = not known): as measured at the click, grown or
        shrunk with the object while it leads."""
        return self.ground.size * (self.obj.scale if self.moving else 1.0)

    @property
    def position(self):
        return self._shown

    @property
    def retakes(self) -> int:
        return self.ground.retakes

    # --- a frame ------------------------------------------------------------------------------------------------
    def update(self, frame, luma=None, before=None):
        """A new gray frame (float, 0..255, WORK_WIDTH wide) and, when there is one, the same frame's own luma (any
        size): the target's middle now, fractions of the frame (None before any aim). `before`: the working frames
        of the same video right before this one, the oldest first (read by the first frame after an aim: what the
        station saw before the click)."""
        gray = np.asarray(frame, dtype=np.float32)
        texture = zt._bandpass(gray)
        if before is not None:
            self._kept = list(before[-KEPT:])
        try:
            return self._update(gray, texture, luma)
        finally:
            self._prev = texture
            self._kept.append(gray)
            del self._kept[:-KEPT]

    def _trace(self, gray, x, y):
        """Where the ground at (x, y) (working px) of this frame is in the frames kept before it: (frames, places),
        the oldest first, this one last. It is followed back by the picture's motion around it; where that motion
        cannot be told (another scene, a smear) the frames before are not used — a history that may not be this
        ground's is no history."""
        works, places = [gray], [(x, y)]
        # (the pictures as they are, at half the size: from one frame to the next the light does not change, and taking
        # it out of forty frames is most of what this costs)
        # Every frame is laid against this one (looked for around where the one after it was found), not against its
        # neighbour: forty steps one after another would add their small errors up to a working pixel.
        now, gone, step = zt._half(gray), (0.0, 0.0), (0.0, 0.0)
        h, w = gray.shape
        for work in reversed(self._kept[-BEFORE:]):
            work = np.asarray(work, dtype=np.float32)
            if work.shape != gray.shape:
                break
            found = self._probe._surroundings(
                gray, x, y, gone[0] + step[0], gone[1] + step[1], halves=(now, zt._half(work))
            )
            if found is None:
                break
            step, gone = (found[0] - gone[0], found[1] - gone[1]), found
            if not (0 <= x + gone[0] <= w - 1 and 0 <= y + gone[1] <= h - 1):
                break
            works.append(work)
            places.append((x + gone[0], y + gone[1]))
        return works[::-1], places[::-1]

    def _judge(self, gray, moved):
        """The judge of motion works only while the wide look knows who moves around the object (ObjectTracker.judges):
        a judge that has not SEEN a passer come takes its motion for the clicked thing's own, and the mark goes away
        with it — worse than no judge, and nothing says so. Right after a click, and whenever the wide look lost its
        ground, it is shown the last frames kept (also those from before the click), a part of them a frame: the ground
        the object is on is followed back through them (_trace), then the wide look watches them, the oldest first.
        Too few of them (the video's first second, a pause, another camera or frame size): no judge until enough have
        come — the mark goes by the object's look alone meanwhile, as with no judge at all. `moved`: how the picture
        around the object moved since the last frame (working px), None when not known."""
        obj = self.obj
        mark = self._mark(gray)
        if mark is None and self._own:
            # the wide look saw the object's own way under its look a frame ago, and lost its ground in this one (a
            # frame without the ground's motion): the object is where its look is, no guess — the last frames kept
            # are watched anew from there (waiting for the ground tracker's word, a small quick thing is far away
            # before the judge works again, and its motion is then a stranger's)
            mark = (obj.pos[0] / obj.k, obj.pos[1] / obj.k)
        self._warm_up(gray, moved, mark)
        self._own = bool(
            obj.judges
            and obj.pos is not None
            and obj.strangers.mine(obj.pos[0] / obj.k, obj.pos[1] / obj.k, max(1.0, 0.5 * obj.size * obj.scale))
        )
        # (the two frames the wide look is shown them in, the judge's own pictures go on from the click: it says
        # nothing yet, but what it then says is what it would have said watching all at the click)
        self.obj.learns = self._warm is not None

    def _mark(self, gray):
        """Where the object is in this frame (working px) — None while the station itself does not know: the ground
        tracker still shows the mark and the object's own look is somewhere else (the object may have begun to move,
        or its look went to a thing passing by: _object_leads will tell, the judge must not be told a guess)."""
        obj = self.obj
        if obj.pos is None:
            return None
        own = (obj.pos[0] / obj.k, obj.pos[1] / obj.k)
        if self.moving or self._shown is None or self.ground.lost:
            return own
        h, w = gray.shape
        shown = (self._shown[0] * w, self._shown[1] * h)
        near = max(1.0, 0.5 * obj.size * obj.scale)
        return shown if math.hypot(own[0] - shown[0], own[1] - shown[1]) <= near else None

    def _warm_up(self, gray, moved, mark):
        obj = self.obj
        if obj.judges or not obj.following or MOVES <= 0:
            self._warm = None
            return
        warm = self._warm
        if warm is not None:
            if moved is None or obj.lost or warm[0][-1].shape != gray.shape:
                warm = self._warm = None  # (the ground watched cannot be laid onto this frame: anew, from this one)
            else:
                # a frame that came while the last ones are shown: seen after them, as any frame after the click
                warm[4].append((gray, moved, (obj.pos[0] / obj.k, obj.pos[1] / obj.k)))
        if warm is None:
            if self._wait > 0:
                self._wait -= 1
                return
            if obj.lost or mark is None:
                return
            works, places = self._trace(gray, *mark)
            if len(works) < WATCHED:
                self._wait = WATCHED - len(works) - 1
                return
            warm = self._warm = [works, places, 0, mark, []]
            if WARM_STEP < len(works):
                return  # (this frame's part was the way back)
        works, places, shown, mark, later = warm
        upto = min(len(works), shown + WARM_STEP)
        for work, place in zip(works[shown:upto], places[shown:upto]):
            obj.watch(work, place)
        warm[2] = upto
        if upto == len(works):
            # who of them is the object is told by the frame the way back began in (the click's own, after a click)
            obj.judge(works[-1], mark)
            for work, went, at in later:
                obj.seen(work, went, at)
            self._warm = None

    def _around(self, texture, x, y):
        """How the picture around (x, y) (working px) moved since the last frame, or None."""
        if self._prev is None:
            return None
        self._probe._prev = self._prev
        got = self._probe._surroundings(texture, x, y, *self._moved)
        if got is not None:
            self._moved = got
        return got

    def _update(self, gray, texture, luma):
        h, w = gray.shape
        img = gray if luma is None else luma
        ih, iw = img.shape
        k = iw / w
        was, self._img_shape = self._img_shape, img.shape
        if was is not None and was != img.shape and self.obj.pos is not None:
            # the frame's own size changed (another preset, or this frame came without its luma): the object's place,
            # motion and the size of its samples are in the frame's pixels
            self.obj.rescale(iw / was[1], k, ih / was[0])
        starting = self._aim is not None
        if not self.moving:
            shown = self.ground.update(gray, texture)
        if starting:
            fx, fy = self._aim
            self._aim = None
            try:
                started = self.obj.start(img, fx, fy, self.ground.size * w, k)
                self._warm, self._wait, self._own = None, 0, False
                self._judge(gray, None)
            except Exception as exc:  # noqa: BLE001 - the object's look only adds to the ground tracker
                started = False
                self._report(exc)
                self.obj.reset()
            if started and self.ground.lost:
                # plain ground with one thing on it (a boat on the water): nothing for the ground tracker, the object
                # itself is all there is to follow
                self.moving = True
                self._shown = (fx, fy)
                return self._shown
            self._shown = shown
            return shown
        if self.moving:
            return self._follow_object(texture, gray, img, w, h, iw, ih, k)
        self._shown = shown
        if not self.obj.following:
            return shown
        ground = self.ground
        tied = ground.following and not ground.lost
        op = self.obj.pos
        place = None
        if tied and shown is not None:
            place = (shown[0] * iw, shown[1] * ih)
        moved = ground.moved if tied else None
        if moved is None or self._from is not None:
            # away from the ground's place the picture moves otherwise (a yaw turns it, a climb stretches it): the
            # object's own motion is counted against the ground right around it
            moved = self._around(texture, op[0] / k, op[1] / k) or moved
        try:
            self.obj.update(img, moved, place, gray)
            self._judge(gray, moved)
            leads = self._object_leads(tied, place, k)
        except Exception as exc:  # noqa: BLE001 - the object's look only adds to the ground tracker
            self._report(exc)
            self.obj.reset()
            return shown
        if leads:
            self.moving = True
            self._shown = (self.obj.pos[0] / iw, self.obj.pos[1] / ih)
        return self._shown

    def _object_leads(self, tied, place, k) -> bool:
        """The object's look is surely somewhere else than the ground it was clicked on — and it WENT there, sure in
        every frame of the way. A look found again after a weak or hidden moment may be another thing that looks the
        same (the next parked car): while the ground's place holds, the object is then put back onto it."""
        obj = self.obj
        if not tied:
            # the ground tracker lost its patch (the object took most of it away, or left the frame with it) while the
            # object's own look held all along
            # (ground that left the frame is «за кадром» as before, whatever the look still matches at the edge)
            if obj.lost or obj.sure == 0:
                self._unbroken = False
            self._away = 0
            return self._unbroken and obj.sure >= SURE_RUN and not obj.outside and not self.ground.outside
        off = ((obj.pos[0] - place[0]) / k, (obj.pos[1] - place[1]) / k)
        near = math.hypot(*off) < max(MOVED_MIN, MOVED_SIZE * obj.size)
        self._unsure = 0 if obj.sure else self._unsure + 1
        # the motion born at the click's place is followed away from it, and the object is put where that motion is:
        # that alone says it went (no look-alike is born where the object was)
        self._seen = self._seen + 1 if obj._born is not None and not obj.lost and not near else 0
        if self._seen >= MOVED_FRAMES:
            return True
        if not obj.lost and obj.sure == 0 and self._unsure <= PAUSE and obj.left:
            # an unsure moment of a thing that was seen to leave its place: it is not put back onto the ground's
            # place (it is not there), its run of sure frames and its way go on (a small object over mottled ground
            # is unsure every few frames: put back each time, it never got away)
            return False
        self._run = self._run + 1 if obj.sure else 0
        if obj.lost or obj.sure == 0:
            self._unbroken = False
            self._away = self._stood = 0
            self._from = None
            if not near:
                obj.put(place)
            return False
        if near:
            self._unbroken = True
            self._away = self._stood = 0
            self._from = None
            return False
        if obj.step_own is None:  # it jumped: the way starts anew
            self._from = (0.0, 0.0)
        elif self._from is None:
            self._from = (0.0, 0.0)  # its own way over the ground since it was first surely seen away from the place
        else:
            self._from = (self._from[0] + obj.step_own[0] / k, self._from[1] + obj.step_own[1] / k)
        # a thing that keeps going over the ground is the object; one that stands is — unless the ground's place itself
        # is seen empty of it — maybe a look-alike (the next parked car, a patch of the same grass). Its way is summed
        # against the ground right around it: the offset from the ground's place changes by itself when the drone
        # yaws or climbs (the third review, 2026-12-25).
        drives = math.hypot(*self._from) >= TRAVEL
        if not self._unbroken:  # sure again, but somewhere else than it was last surely seen going
            self._away = 0
            if self._run < SURE_RUN:
                return False
            if not drives:
                self._stood += 1
                if self._stood >= STOOD:
                    obj.put(place)
                    self._stood = 0
                    self._from = None
                return False
            self._unbroken = True
        # (at_ground -1: the ground's place is outside what was searched, so not known)
        gone = obj.carried or (obj.at_ground <= obj.score - GONE if obj.at_ground > -1.0 else drives)
        if self._run >= SURE_RUN and gone:
            self._away += 1
        else:
            self._away = 0
            if obj.at_ground <= -1.0:
                self._stood += 1
                if self._stood >= STOOD:  # stands far from the ground's place, which still holds: back onto it
                    obj.put(place)
                    self._unbroken = False
                    self._stood = 0
                    self._from = None
        return self._away >= MOVED_FRAMES

    def _follow_object(self, texture, gray, img, w, h, iw, ih, k):
        op = self.obj.pos
        moved = self._around(texture, op[0] / k, op[1] / k)
        pos = self.obj.update(img, moved, work=gray)
        self._judge(gray, moved)
        if pos is not None and not self.obj.lost:
            self._shown = (min(max(pos[0] / iw, 0.0), 1.0), min(max(pos[1] / ih, 0.0), 1.0))
        return self._shown
