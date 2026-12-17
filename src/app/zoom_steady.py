"""The zoom window held still (owner 2026-12-17: «проблема змазування це тремтіння картинки в вікні зуму, потрібна
стабілізація»).

Until 2.1.35 the zoom window's cut stood on the followed point in every frame: whatever the point did, the picture did
too — the tracker's own error (pixels along an edge, a jolt's smear), the drone's vibration and its roll all came into
the window enlarged ×2…×8. Here the cut moves with the GROUND around the target instead: in every frame the motion of
the picture around the cut (shift, turn and scale, «similarity») is measured from many small pieces of it, phase
correlation first, then Lucas–Kanade to a hundredth of a pixel — on the video's own luma around the cut (the tracker's
320-px picture is too coarse: a ×3 cut is 28 px there), and the cut is carried by exactly that motion, so what it shows
stands still.
On top of it, slowly:

- the cut is drawn towards the followed point (the target keeps the window's middle): a small difference — the
  tracker's own jitter — very slowly (TAU_SLOW), a big one — the target really moves, it was found again — quickly
  (TAU_FAST), a jump bigger than SNAP of the window at once; a target moving over the ground (a car) is followed by
  its own speed too (no lag behind it);
- its turn goes back to the video's own (TAU_ROLL): the drone's quick roll wobble stays out of the window, a lasting
  bank comes in smoothly; its scale back to the pilot's zoom (TAU_SCALE) as the drone comes closer.

The cut is placed to a fraction of a pixel (the graphics card enlarges it from the video's own pixels) and kept inside
the picture; when the target leaves the picture (the cut cannot follow it to the edge) the window stops on its last
picture (`frozen`) instead of sliding along the frame's edge.

Runs in the tracker's own thread (zone_tracker), ≈1–3 ms a frame: nothing on the GUI thread.
Universal: no camera, resolution, frame rate or flight controller is assumed; the frame's own time gives the time
step. NOT verified on the drone (test day).
"""

from __future__ import annotations

import math

try:  # as zone_tracker: the station starts without numpy, the zoom window then stays as before
    import numpy as np
except Exception:  # noqa: BLE001
    np = None

REGION_MIN = 48  # px: the piece of picture around the cut whose motion is measured, at least …
REGION_MAX = 144  # … at most (a bigger one is measured on every 2nd / 4th pixel: the video's own, not the tracker's)
REGION_K = 1.3  # … this much bigger than the cut
LOWPASS = 0.22  # cycles/px: finer detail (the sensor's noise in the dark) does not take part in the first match
Q_COARSE = 0.06  # the whole piece matched at least this sure (0…1): its motion is believed
FINE_STEP = 48  # px: a piece of 96 is refined on every 2nd pixel, of 144 on every 3rd (as exact, cheaper)
HALF_MIN = 96  # px: a piece this big is first matched at half the size
FINE_ITER = 6  # refining steps at most …
FINE_DONE = 0.01  # … fewer when a step moves the piece's corners less than this (px)
FINE_MIN_PX = 200  # pixels of the piece left inside both frames needed to refine
HUBER = 1.5  # residuals beyond this × their median size count less (a moving thing in the piece, a glint)
TURN_MAX = 0.12  # rad a frame (≈ 400°/s at 60 fps): more is a wrong match, the shift alone is taken
SCALE_STEP_MAX = 0.1  # ln(scale) a frame
TAU_SLOW = 1.0  # s: the tracker's own jitter (a difference within PULL_IN of the window) is followed this slowly
TAU_FAST = 0.1  # s: a difference of PULL_OUT of the window and more (the target moves) this quickly
PULL_IN = 0.04  # of the window's width
PULL_OUT = 0.15
TAU_DRIFT = 0.3  # s: the target's own motion over the ground (a car) is taken from this long …
DRIFT_MIN = 0.35  # … and only beyond this many px a frame at 60 fps (below: the tracker's own jitter)
SNAP = 0.6  # of the window's width: a jump this far (found again elsewhere) is taken at once
TAU_ROLL = 1.2  # s: the window's turn goes back to the video's own this slowly (no roll wobble, a bank comes in)
TAU_SCALE = 0.8  # s: its scale back to the pilot's zoom
ANGLE_MAX = 0.6  # rad: never turned further from the video than this
SCALE_MIN, SCALE_MAX = 0.6, 1.6
DT_MIN, DT_MAX, DT_DEFAULT = 1 / 240, 0.25, 1 / 60

_WINDOWS: dict = {}


def _hann(h: int, w: int):
    key = (h, w)
    got = _WINDOWS.get(key)
    if got is None:
        win = np.outer(np.hanning(h + 2)[1:-1], np.hanning(w + 2)[1:-1]).astype(np.float32)
        ky = np.fft.fftfreq(h)[:, None]
        kx = np.fft.rfftfreq(w)[None, :]
        low = np.exp(-(kx * kx + ky * ky) / (2 * LOWPASS * LOWPASS)).astype(np.float32)
        perfect = float(np.fft.irfft2(low, (h, w))[0, 0])  # the peak of a perfect match
        if len(_WINDOWS) > 16:
            _WINDOWS.clear()
        got = _WINDOWS[key] = (win, low, perfect)
    return got


def _sub(m, p, q) -> float:
    """The peak's place between three samples, −0.5…0.5: a Gaussian through them (the low-passed peak's own shape; a
    plain parabola pulls the place towards whole pixels by up to 0.15 px)."""
    if m > 0 and q > 0 and p > 0:
        m, p, q = math.log(m), math.log(p), math.log(q)
    d = m - 2.0 * p + q
    if abs(d) < 1e-12:
        return 0.0
    return max(-0.5, min(0.5, 0.5 * (m - q) / d))


def phase_shift(a, b):
    """How far the picture moved from a to b (dx, dy, px; a fraction of a pixel) and how sure (0…1), for one pair or a
    stack of pairs (…, h, w): phase correlation, the pieces windowed, the finest detail (noise) left out."""
    a = np.asarray(a, np.float32)
    b = np.asarray(b, np.float32)
    h, w = a.shape[-2:]
    win, low, perfect = _hann(h, w)
    a = (a - a.mean(axis=(-2, -1), keepdims=True)) * win
    b = (b - b.mean(axis=(-2, -1), keepdims=True)) * win
    r = np.fft.rfft2(b) * np.conj(np.fft.rfft2(a))
    r = r / np.maximum(np.abs(r), 1e-6) * low
    c = np.fft.irfft2(r, (h, w))
    flat = c.reshape(-1, h * w)
    best = flat.argmax(axis=1)
    out = []
    for k, i in enumerate(best):
        cc = c.reshape(-1, h, w)[k]
        iy, ix = divmod(int(i), w)
        p = cc[iy, ix]
        dy = iy + _sub(cc[(iy - 1) % h, ix], p, cc[(iy + 1) % h, ix])
        dx = ix + _sub(cc[iy, (ix - 1) % w], p, cc[iy, (ix + 1) % w])
        dy = dy - h if dy > h / 2 else dy
        dx = dx - w if dx > w / 2 else dx
        out.append((float(dx), float(dy), float(p / perfect)))
    return out if a.ndim > 2 else out[0]


SIDES = (24, 32, 40, 48, 64, 72, 80, 96, 108, 120, 128, 144, 160)  # sizes the FFT is quick at


def _half(img):
    return (img[::2, ::2] + img[1::2, ::2] + img[::2, 1::2] + img[1::2, 1::2]) * 0.25


def _smooth(img):
    """A light blur (1-2-1 both ways): the gradients of a noisy, dark frame steady."""
    p = np.pad(img, 1, mode="edge")
    r = p[:, :-2] + 2 * p[:, 1:-1] + p[:, 2:]
    return (r[:-2] + 2 * r[1:-1] + r[2:]) * (1 / 16)


def _bilinear(img, xs, ys):
    h, w = img.shape
    inside = (xs >= 0) & (ys >= 0) & (xs <= w - 1.001) & (ys <= h - 1.001)
    xs = np.clip(xs, 0, w - 1.001)
    ys = np.clip(ys, 0, h - 1.001)
    x0 = xs.astype(np.int32)
    y0 = ys.astype(np.int32)
    fx, fy = xs - x0, ys - y0
    flat = img.ravel()
    i = y0 * w + x0
    v = (flat.take(i) * (1 - fx) + flat.take(i + 1) * fx) * (1 - fy) + (
        flat.take(i + w) * (1 - fx) + flat.take(i + w + 1) * fx
    ) * fy
    return v, inside


def refine(prev, cur, x0, y0, side, start):
    """The shift, turn and scale taking the piece of prev at (x0, y0, side) onto cur, to a hundredth of a pixel
    (Lucas–Kanade, inverse compositional, with the light's gain and offset and robust weights), from `start` (a, b, tx,
    ty as motion() returns). None when it cannot be told."""
    step = max(1, min(3, side // FINE_STEP))
    h, w = cur.shape
    py0, px0 = max(0, y0 - 1), max(0, x0 - 1)
    t = _smooth(prev[py0 : y0 + side + 1, px0 : x0 + side + 1])[y0 - py0 : y0 - py0 + side, x0 - px0 : x0 - px0 + side]
    gy, gx = np.gradient(t)
    t, gx, gy = t[::step, ::step], gx[::step, ::step], gy[::step, ::step]
    yy, xx = np.mgrid[0:side:step, 0:side:step].astype(np.float32)
    cx0, cy0 = x0 + (side - 1) / 2, y0 + (side - 1) / 2
    xx, yy = xx + x0 - cx0, yy + y0 - cy0  # about the piece's middle
    t, gx, gy, xx, yy = (v.ravel().astype(np.float32) for v in (t, gx, gy, xx, yy))
    sd = np.stack([gx * xx + gy * yy, gy * xx - gx * yy, gx, gy, t, np.ones_like(t)], 1)
    # the start, about the piece's middle: x' = A·x + c  (x about the middle in both frames' pixels)
    a, b, tx, ty = start
    m = np.array([[a, -b, a * cx0 - b * cy0 + tx - cx0], [b, a, b * cx0 + a * cy0 + ty - cy0], [0, 0, 1]], np.float64)
    corners = np.array([[-side / 2, -side / 2, 1], [side / 2, side / 2, 1]], np.float64).T
    # only the part of cur the piece can land on is smoothed (the start's place and a margin)
    reach = side * 0.75 + 8
    mx, my = m[0, 2] + cx0, m[1, 2] + cy0
    bx0, by0 = int(max(0, mx - reach)), int(max(0, my - reach))
    bx1, by1 = int(min(w, mx + reach + 1)), int(min(h, my + reach + 1))
    if bx1 - bx0 < 8 or by1 - by0 < 8:
        return None
    cs = _smooth(cur[by0:by1, bx0:bx1])
    for _ in range(FINE_ITER):
        px = m[0, 0] * xx + m[0, 1] * yy + (m[0, 2] + cx0 - bx0)
        py = m[1, 0] * xx + m[1, 1] * yy + (m[1, 2] + cy0 - by0)
        warped, inside = _bilinear(cs, px, py)
        if inside.sum() < FINE_MIN_PX:
            return None
        err = warped - t
        med = float(np.median(np.abs(err[inside]))) + 1e-3
        k = HUBER * med / 0.6745
        weights = np.where(inside, np.minimum(1.0, k / np.maximum(np.abs(err), 1e-6)), 0.0).astype(np.float32)
        wsd = sd * weights[:, None]
        hess = sd.T @ wsd
        try:
            dp = np.linalg.solve(hess + np.eye(6) * 1e-6, wsd.T @ err)
        except np.linalg.LinAlgError:
            return None
        da, db, dtx, dty = (float(v) for v in dp[:4])
        step_m = np.array([[1 + da, -db, dtx], [db, 1 + da, dty], [0, 0, 1]], np.float64)
        try:
            m = m @ np.linalg.inv(step_m)
        except np.linalg.LinAlgError:
            return None
        moved = np.abs((np.linalg.inv(step_m) - np.eye(3)) @ corners)[:2].max()
        if moved < FINE_DONE:
            break
    a, b = float(m[0, 0]), float(m[1, 0])
    # back to the frame's own pixels: x' = A(x − c0) + c0 + t'  →  tx = t' + c0 − A·c0
    tx = float(m[0, 2]) + cx0 - (a * cx0 - b * cy0)
    ty = float(m[1, 2]) + cy0 - (b * cx0 + a * cy0)
    return a, b, tx, ty


def _decimated(plane, x0, y0, w, h, d):
    """The plane's box (x0, y0, w, h px; a multiple of d) at 1/d of the size: the middle 2×2 of every d×d (d = 1: as it
    is), float32."""
    box = plane[y0 : y0 + h, x0 : x0 + w]
    if d == 1:
        return box.astype(np.float32)
    v = box.reshape(h // d, d, w // d, d)
    o1, o2 = d // 2 - 1, d // 2
    return (v[:, o1, :, o1].astype(np.float32) + v[:, o1, :, o2] + v[:, o2, :, o1] + v[:, o2, :, o2]) * 0.25


def motion_full(prev, cur, cx: float, cy: float, half: float, guess=(0.0, 0.0)):
    """motion() on the video's own picture (its luma plane, any size): around the cut only, at 1/1, 1/2 or 1/4 of the
    size so the piece measured is at most REGION_MAX px — the cut stays tens of pixels wide however big it is in the
    frame (on the tracker's 320-px picture a ×3 cut was 28 px: a twentieth of a pixel there was a pixel in the
    window). Same answer as motion(): x' = a·x − b·y + tx, y' = b·x + a·y + ty in the plane's pixels."""
    h, w = cur.shape
    want = max(2.0, 2 * half * REGION_K)
    d = 1
    while want / d > REGION_MAX and d < 4:
        d *= 2
    side = max(REGION_MIN, min(REGION_MAX, want / d))
    reach = (side * 0.3 + 8) * d + max(abs(guess[0]), abs(guess[1]))  # full px the picture may have moved
    r = side * d / 2 + reach
    x0 = int(max(0, (cx - r) // d * d))
    y0 = int(max(0, (cy - r) // d * d))
    x1 = int(min(w // d * d, math.ceil((cx + r) / d) * d))
    y1 = int(min(h // d * d, math.ceil((cy + r) / d) * d))
    if x1 - x0 < REGION_MIN // 2 * d or y1 - y0 < REGION_MIN // 2 * d:
        return None
    lp = _decimated(prev, x0, y0, x1 - x0, y1 - y0, d)
    lc = _decimated(cur, x0, y0, x1 - x0, y1 - y0, d)
    o = (d - 1) / 2  # a small pixel's middle in the plane's pixels: d·x + x0 + o
    got = motion(lp, lc, (cx - x0 - o) / d, (cy - y0 - o) / d, half / d, (guess[0] / d, guess[1] / d), side)
    if got is None:
        return None
    a, b, tx, ty = got
    ox, oy = x0 + o, y0 + o
    return a, b, d * tx + ox - (a * ox - b * oy), d * ty + oy - (b * ox + a * oy)


def motion(prev, cur, cx: float, cy: float, half: float, guess=(0.0, 0.0), side=None):
    """The picture's motion from prev to cur around (cx, cy) (px): (a, b, tx, ty) — x' = a·x − b·y + tx,
    y' = b·x + a·y + ty — or None when there is nothing to match (plain ground, a dark or smeared frame). `half`: half
    the cut's size; `guess`: where the motion so far says it went (a fast turn moves the picture further than the piece
    could see). First the shift alone (phase correlation of the whole piece), then shift, turn and scale exactly."""
    h, w = cur.shape
    side = int(min(side or max(REGION_MIN, min(REGION_MAX, 2 * half * REGION_K)), w, h))
    side = max((n for n in SIDES if n <= side), default=0)
    if not side:
        return None
    x0 = int(round(cx - side / 2))
    y0 = int(round(cy - side / 2))
    x0, y0 = max(0, min(w - side, x0)), max(0, min(h - side, y0))
    gx, gy = int(round(guess[0])), int(round(guess[1]))
    x1, y1 = max(0, min(w - side, x0 + gx)), max(0, min(h - side, y0 + gy))
    pa, pb = prev[y0 : y0 + side, x0 : x0 + side], cur[y1 : y1 + side, x1 : x1 + side]
    if side >= HALF_MIN:  # the first match at half the size (4× cheaper; the refining makes it exact)
        dx, dy, q = phase_shift(_half(pa), _half(pb))
        dx, dy = 2 * dx, 2 * dy
    else:
        dx, dy, q = phase_shift(pa, pb)
    if q < Q_COARSE:
        return None
    shift = (1.0, 0.0, float(dx + x1 - x0), float(dy + y1 - y0))
    fine = refine(prev, cur, x0, y0, side, shift)
    if fine is None:
        return shift
    a, b, tx, ty = fine
    if abs(math.atan2(b, a)) > TURN_MAX or abs(math.log(max(1e-6, math.hypot(a, b)))) > SCALE_STEP_MAX:
        return shift
    # the refined motion of the piece's middle must stay near the first match (a wrong slide along an edge)
    mx, my = x0 + (side - 1) / 2, y0 + (side - 1) / 2
    if math.hypot(a * mx - b * my + tx - mx - shift[2], b * mx + a * my + ty - my - shift[3]) > 3.0 + side / 32:
        return shift
    return fine


class ZoomSteady:
    """The zoom window's cut, frame after frame: where (px), its turn (rad) and scale, held still on the ground.

    `update(luma, target, lost, outside, cut, dt)`: the new frame (its own luma, full size), the followed
    point in it (fractions, None = not known), whether the tracker lost it / it left the frame, the cut's size
    (fractions of the frame's width and height) and the time since the last frame (s). Returns the pose for this
    frame (`pose`) or None before the first."""

    def __init__(self):
        self.reset()

    def reset(self):
        self._prev = None
        self._pose = None  # [x, y, angle, scale], px of the frame
        self._v = (0.0, 0.0)  # the cut's middle moved this much last frame (px)
        self._last_target = None
        self._drift = (0.0, 0.0)  # the target's own motion over the ground, px a second
        self.frozen = False

    def aim(self):
        """A new target: the cut starts on it."""
        self.reset()

    @staticmethod
    def _gain(dist: float, dt: float) -> float:
        k = (dist - PULL_IN) / (PULL_OUT - PULL_IN)
        k = max(0.0, min(1.0, k))
        k = k * k * (3 - 2 * k)
        tau = TAU_SLOW + (TAU_FAST - TAU_SLOW) * k
        return 1.0 - math.exp(-dt / tau)

    def _limits(self, w, h, cw, ch, angle, scale):
        """How far the cut's middle must stay from the frame's edges (x, y), its turned corners inside."""
        c, s = abs(math.cos(angle)), abs(math.sin(angle))
        hw, hh = cw * scale / 2, ch * scale / 2
        return c * hw + s * hh, s * hw + c * hh

    def update(self, luma, target, lost: bool, outside: bool, cut, dt: float = DT_DEFAULT):
        if np is None or luma is None:
            return None
        h, w = luma.shape
        cw, ch = max(2.0, cut[0] * w), max(2.0, cut[1] * h)
        dt = DT_DEFAULT if not dt or dt <= 0 else max(DT_MIN, min(DT_MAX, dt))
        seen = target is not None and not lost
        tp = (target[0] * w, target[1] * h) if target is not None else None
        prev, self._prev = self._prev, luma
        pose = self._pose
        if pose is None:
            if not seen:
                return None
            self._pose = pose = [tp[0], tp[1], 0.0, 1.0]
            self._last_target = tp
            self.frozen = False
            return self._out(pose, tp, w, h, cw, ch)
        if self.frozen:
            if not seen:
                return self._out(pose, tp, w, h, cw, ch)
            self.frozen = False  # back in sight: the cut starts on it again
            pose[0], pose[1] = tp
            self._v = (0.0, 0.0)
            self._drift = (0.0, 0.0)
        else:
            x, y, angle, scale = pose
            m = None
            if prev is not None and prev.shape == luma.shape:
                m = motion_full(prev, luma, x, y, max(cw, ch) * scale / 2, self._v)
            if m is None:  # nothing to match: the followed point's own motion, else stand
                if seen and self._last_target is not None:
                    m = (1.0, 0.0, tp[0] - self._last_target[0], tp[1] - self._last_target[1])
                else:
                    m = (1.0, 0.0, 0.0, 0.0)
            a, b, tx, ty = m
            nx, ny = a * x - b * y + tx, b * x + a * y + ty
            self._v = (nx - x, ny - y)
            angle += math.atan2(b, a)
            scale *= math.hypot(a, b)
            if seen and self._last_target is not None:
                # the target's own motion over the ground (not the ground's): the window goes with it (no lag behind
                # a driving car); its slow, small part is the tracker's own jitter and is left out
                lx, ly = self._last_target
                rx = (tp[0] - (a * lx - b * ly + tx)) / dt
                ry = (tp[1] - (b * lx + a * ly + ty)) / dt
                k = 1.0 - math.exp(-dt / TAU_DRIFT)
                self._drift = (self._drift[0] + (rx - self._drift[0]) * k, self._drift[1] + (ry - self._drift[1]) * k)
                speed = math.hypot(*self._drift)
                over = max(0.0, speed - DRIFT_MIN * 60) / max(speed, 1e-9)
                nx, ny = nx + self._drift[0] * over * dt, ny + self._drift[1] * over * dt
            elif not seen:
                self._drift = (0.0, 0.0)
            if seen:
                ex, ey = tp[0] - nx, tp[1] - ny
                dist = math.hypot(ex, ey) / (cw * scale)
                if dist > SNAP:
                    nx, ny = tp
                else:
                    k = self._gain(dist, dt)
                    nx, ny = nx + k * ex, ny + k * ey
            angle *= math.exp(-dt / TAU_ROLL)
            scale = math.exp(math.log(scale) * math.exp(-dt / TAU_SCALE))
            angle = max(-ANGLE_MAX, min(ANGLE_MAX, angle))
            scale = max(SCALE_MIN, min(SCALE_MAX, scale))
            lx, ly = self._limits(w, h, cw, ch, angle, scale)
            if 2 * lx >= w or 2 * ly >= h:  # bigger than the picture: smaller, as big as fits
                fit = min(w / (2 * lx), h / (2 * ly)) * 0.999
                scale *= fit
                lx, ly = lx * fit, ly * fit
            nx = max(lx, min(w - lx, nx))
            ny = max(ly, min(h - ly, ny))
            pose[:] = [nx, ny, angle, scale]
        if tp is not None and not lost:
            self._last_target = tp
        out = self._out(pose, tp, w, h, cw, ch)
        if lost and outside:
            self.frozen = True  # left the picture: the window stops on its last picture
        elif seen and not (-0.02 <= out["spotX"] <= 1.02 and -0.02 <= out["spotY"] <= 1.02):
            self.frozen = True  # the cut stands at the picture's edge, the target went on out of it
        out["frozen"] = self.frozen
        return out

    def _out(self, pose, tp, w, h, cw, ch):
        x, y, angle, scale = pose
        spot = (0.5, 0.5)
        if tp is not None:
            dx, dy = tp[0] - x, tp[1] - y
            c, s = math.cos(-angle), math.sin(-angle)
            spot = ((c * dx - s * dy) / (cw * scale) + 0.5, (s * dx + c * dy) / (ch * scale) + 0.5)
        # plain floats: numpy numbers do not cross into QML (they arrive there as nothing)
        return {
            "x": float(x / w),
            "y": float(y / h),
            "angle": float(angle),
            "scale": float(scale),
            "spotX": float(spot[0]),
            "spotY": float(spot[1]),
            "frozen": bool(self.frozen),
        }
