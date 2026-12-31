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

No Qt, no threads: zone_tracker.ZoneTrackerRuntime's own thread drives it, as it drove ZoneTracker.
"""

from __future__ import annotations

import math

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


class Look:
    """An object's look and how well it matches every place of a picture: the normalised cross-correlation with the
    middle of the look weighted more (the weights' sum is 1)."""

    def __init__(self, patch):
        self.n = patch.shape[0]
        self.w = _weights(self.n)
        self.set(patch)

    def set(self, patch):
        patch = np.asarray(patch, dtype=np.float64)
        self.patch = patch
        t = patch - float((self.w * patch).sum())
        self.tw = self.w * t
        self.norm = float((self.tw * t).sum())  # Σ w·t²
        self._fft = {}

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
        self.reset()

    def reset(self):
        self.look = None  # its look now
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

    def rescale(self, ratio: float, k: float):
        """The frame's own size changed `ratio` times: the place, the motion and the samples' size go with it."""
        self.pos = (self.pos[0] * ratio, self.pos[1] * ratio)
        self.rel = (self.rel[0] * ratio, self.rel[1] * ratio)
        self.vel = (self.vel[0] * ratio, self.vel[1] * ratio)
        self.step *= ratio
        self.step0 *= ratio
        self.k = float(k)

    def _search(self, img, cx, cy, radius, step=None, near=True):
        """The best place of the look now, and of the look at the click, within `radius` (pixels of the frame) of
        (cx, cy): two of (x, y, score, how distinct), then the look-now's score map and its half-width in samples."""
        step = step or self.step
        r = max(2, int(math.ceil(radius / step)))
        r = min(r, (SPAN_MAX - self.look.n) // 2)
        n = self.look.n + 2 * r
        picture = sample(img, cx, cy, step, n)
        maps = self.look.scores(picture, (self.first,))
        found = []
        for score in maps:
            py, px, best, distinct = _best(score, (r, r) if near else None)
            found.append((cx + (px - r) * step, cy + (py - r) * step, best, distinct))
        return found[0], found[1], maps[0], r

    def _value(self, score, r, step, cx, cy, x, y) -> float:
        """The score map's value at the frame's place (x, y) (the map is centred on (cx, cy)); -1 outside it."""
        ix, iy = int(round((x - cx) / step + r)), int(round((y - cy) / step + r))
        if 0 <= iy < score.shape[0] and 0 <= ix < score.shape[1]:
            return float(score[iy, ix])
        return -1.0

    def update(self, img, moved=None, ground=None):
        """A new frame. `moved`: how the picture around the object moved since the last frame (working px), None when
        not known; `ground`: a place (pixels of the frame) to say how well the look matches THERE (at_ground). Its
        middle now (pixels of the frame), or None before start()."""
        if self.look is None:
            return None
        h, w = img.shape
        k = self.k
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
        self.step_own = (0.0, 0.0)
        (x, y, best, distinct), first, score, r = self._search(img, gx, gy, radius)
        if ground is not None:
            self.at_ground = self._value(score, r, self.step, gx, gy, *ground)
        # Its look at the click still found (it has not turned): that place is the one clicked, to the pixel. The look
        # now is renewed every sure frame and would creep off the middle of a big object little by little.
        anchored = first[2] >= GOOD and first[3] >= DISTINCT
        if anchored and (best < WEAK or math.hypot(first[0] - x, first[1] - y) <= ANCHOR * self.look.n * self.step):
            x, y, best, distinct = first
        self.score = best
        if best < max(WEAK, DROP * self.level) or distinct < DISTINCT:
            self.sure = 0
            return self._coast(gx, gy)
        old = self.pos
        self.pos = (x, y)
        self._at_edge = not (EDGE * w <= x <= (1 - EDGE) * w and EDGE * h <= y <= (1 - EDGE) * h)
        self.weak = 0
        self._lost_for = 0
        self.level += 0.1 * (best - self.level)
        if best >= GOOD:
            # only a sure frame says how it moves (an unsure one may be a little off: its place is taken, the motion
            # it would show is not)
            self.vel = (0.5 * (x - old[0]) + 0.5 * self.vel[0], 0.5 * (y - old[1]) + 0.5 * self.vel[1])
            if moved is not None:
                own = (x - old[0] - moved[0] * k, y - old[1] - moved[1] * k)
                # a step unlike how it has been going is a jump (to another thing that looks the same), not travel
                jump = math.hypot(own[0] - self.rel[0], own[1] - self.rel[1])
                self.step_own = None if jump > JUMP * k + math.hypot(*self.rel) else own
                self.rel = (0.3 * own[0] + 0.7 * self.rel[0], 0.3 * own[1] + 0.7 * self.rel[1])
            self.sure += 1
            self.look.learn(sample(img, x, y, self.step, self.look.n), LEARN)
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
        self.reset()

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
        self._stood = 0  # frames it has stood away from it without going on
        self._unbroken = False  # the object's look has been sure in every frame since it was last at the ground's place
        self._img_shape = None
        self._shown = None
        self._moved = (0.0, 0.0)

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
    def update(self, frame, luma=None):
        """A new gray frame (float, 0..255, WORK_WIDTH wide) and, when there is one, the same frame's own luma (any
        size): the target's middle now, fractions of the frame (None before any aim)."""
        gray = np.asarray(frame, dtype=np.float32)
        texture = zt._bandpass(gray)
        try:
            return self._update(gray, texture, luma)
        finally:
            self._prev = texture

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
            self.obj.rescale(iw / was[1], k)
        starting = self._aim is not None
        if not self.moving:
            shown = self.ground.update(gray, texture)
        if starting:
            fx, fy = self._aim
            self._aim = None
            try:
                started = self.obj.start(img, fx, fy, self.ground.size * w, k)
            except Exception:  # noqa: BLE001 - the object's look only adds to the ground tracker
                started = False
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
            return self._follow_object(texture, img, w, h, iw, ih, k)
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
            self.obj.update(img, moved, place)
            leads = self._object_leads(tied, place, k)
        except Exception:  # noqa: BLE001 - the object's look only adds to the ground tracker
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
        if self._from is None:
            self._from = (0.0, 0.0)  # its own way over the ground since it was first surely seen away from the place
        elif obj.step_own is None:  # it jumped: the way starts anew
            self._from = (0.0, 0.0)
        else:
            self._from = (self._from[0] + obj.step_own[0] / k, self._from[1] + obj.step_own[1] / k)
        # a thing that keeps going over the ground is the object; one that stands is — unless the ground's place itself
        # is seen empty of it — maybe a look-alike (the next parked car, a patch of the same grass). Its way is summed
        # against the ground right around it: the offset from the ground's place changes by itself when the drone
        # yaws or climbs (the third review, 2026-12-25).
        drives = math.hypot(*self._from) >= TRAVEL
        if not self._unbroken:  # sure again, but somewhere else than it was last surely seen going
            self._away = 0
            if obj.sure < SURE_RUN:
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
        gone = obj.at_ground <= obj.score - GONE if obj.at_ground > -1.0 else drives
        if obj.sure >= SURE_RUN and gone:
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

    def _follow_object(self, texture, img, w, h, iw, ih, k):
        op = self.obj.pos
        moved = self._around(texture, op[0] / k, op[1] / k)
        pos = self.obj.update(img, moved)
        if pos is not None and not self.obj.lost:
            self._shown = (min(max(pos[0] / iw, 0.0), 1.0), min(max(pos[1] / ih, 0.0), 1.0))
        return self._shown
