"""Made-up flights over real pictures, with the target's true place in every frame (the replay bench, bench.py).

A still from a real FPV clip (or the owner's recordings) is the ground; the camera sways, jolts, yaws, rolls and comes
closer over it as a drone does, 60 frames a second. The target is a point of the picture the pilot would click (the
most textured spot near the middle); where it lies in each frame is known exactly.

Moving objects (owner 2026-12-25, «Супровід об'єкта» must follow what MOVES): a made-up vehicle (Mover) drives over the
same ground along an arc — from 0.7 % to 10 % of the frame's width, a walker's pace to a fast car, turning (its look
changes), hidden for a moment, painted like the ground under it, stopping and going on — while the camera hovers,
shakes, rolls, yaws or follows it (MOVING). Its true middle in every frame is known exactly.
"""

from __future__ import annotations

import math

import numpy as np

FPS = 60
W, H = 640, 360  # the made-up view (the station's trackers scale it down / crop it themselves); set_view changes it
REF_W = 640  # the camera's own motions (sway, jolts, vibration) are given in pixels of a view this wide
HFOV_DEG = 120.0


_PLANES: list = [None, None]  # the picture itself and its planes: an id() alone is given again to a new picture


def _bilinear(img, gx, gy):
    h, w = img.shape[:2]
    if _PLANES[0] is not img:  # per colour, flat: gathering one plane at a time is several times faster
        _PLANES[:] = [img, [np.ascontiguousarray(img[..., c]).ravel() for c in range(img.shape[2])]]
    planes = _PLANES[1]
    gx = np.clip(gx, 0, w - 2.001)
    gy = np.clip(gy, 0, h - 2.001)
    x0, y0 = gx.astype(np.int32), gy.astype(np.int32)
    fx, fy = gx - x0, gy - y0
    i = (y0 * w + x0).ravel()
    w00 = ((1 - fx) * (1 - fy)).ravel()
    w01 = (fx * (1 - fy)).ravel()
    w10 = ((1 - fx) * fy).ravel()
    w11 = (fx * fy).ravel()
    out = np.empty(gx.shape + (len(planes),), np.float32)
    for c, p in enumerate(planes):
        v = p.take(i) * w00 + p.take(i + 1) * w01 + p.take(i + w) * w10 + p.take(i + w + 1) * w11
        out[..., c] = v.reshape(gx.shape)
    return out


def pick_target(still, rng):
    """A textured point near the middle (as a pilot clicks a thing, not plain ground): source pixels (x, y)."""
    g = still.mean(2)
    h, w = g.shape
    best, where = -1.0, (w / 2, h / 2)
    for _ in range(300):
        x = rng.uniform(0.38 * w, 0.62 * w)
        y = rng.uniform(0.38 * h, 0.62 * h)
        r = 10
        patch = g[int(y) - r : int(y) + r, int(x) - r : int(x) + r]
        gy, gx = np.gradient(patch)
        sxx, syy, sxy = (gx * gx).mean(), (gy * gy).mean(), (gx * gy).mean()
        corner = (sxx * syy - sxy * sxy) - 0.05 * (sxx + syy) ** 2  # Harris: a corner, not an edge
        if corner > best:
            best, where = corner, (x, y)
    return where


class Motion:
    """The camera over the still: centre (x, y) in source pixels, turn (rad), zoom, light, noise, blur at time t."""

    def __init__(self, kind: str, src_w: int, src_h: int, seed: int = 0):
        self.kind = kind
        self.sw, self.sh = src_w, src_h
        rng = np.random.default_rng(seed)
        self.phase = rng.uniform(0, 2 * math.pi, 8)
        self.jolts = [(t, rng.uniform(-1, 1, 2)) for t in np.arange(0.4, 30, rng.uniform(0.5, 0.9))]
        self.px_per_deg = src_w / HFOV_DEG  # source px for one degree of yaw at zoom 1
        self.grow = 0.0  # extra zoom reached in 6 s (MOVING «grow»)

    def at(self, t: float):
        if self.grow:  # the drone comes down on the object: the picture grows (the other kinds keep their own zoom)
            dx, dy, ang, zoom, light, noise = self._at(t)
            return dx, dy, ang, zoom * (1.0 + self.grow * min(t / 6.0, 1.0)), light, noise
        return self._at(t)

    def _at(self, t: float):
        p = self.phase
        u = self.sw / REF_W  # source px per pixel of the REF_W-wide view at zoom 1
        sway = np.array(
            [
                6 * math.sin(2 * math.pi * 0.7 * t + p[0]) + 3 * math.sin(2 * math.pi * 1.3 * t + p[1]),
                5 * math.sin(2 * math.pi * 0.6 * t + p[2]) + 3 * math.sin(2 * math.pi * 1.7 * t + p[3]),
            ]
        )
        vib = 0.8 * np.array([math.sin(2 * math.pi * 12 * t + p[4]), math.sin(2 * math.pi * 14 * t + p[5])])
        cx, cy, ang, zoom, light, noise = 0.0, 0.0, 0.03 * math.sin(2 * math.pi * 0.5 * t + p[6]), 1.0, 1.0, 2.0
        off = sway + vib
        if self.kind == "shake":
            vib = 2.5 * np.array([math.sin(2 * math.pi * 22 * t + p[4]), math.sin(2 * math.pi * 19 * t + p[5])])
            off = sway + vib
            for t0, d in self.jolts:  # gusts and bumps: 25–45 px in 50 ms, back in ~0.3 s
                if t >= t0:
                    k = (t - t0) / 0.05
                    rise = min(k, 1.0)
                    fall = math.exp(-max(0.0, t - t0 - 0.05) / 0.12)
                    off = off + d * 35 * rise * fall
        elif self.kind == "yaw":
            yaw_deg = 38 * math.sin(2 * math.pi * 0.5 * t + p[7])  # up to 120°/s
            cx += yaw_deg * self.px_per_deg / u
        elif self.kind == "roll":
            ang = 0.35 * math.sin(2 * math.pi * 0.4 * t + p[6])
        elif self.kind == "approach":
            zoom = 1.0 + 1.2 * min(t / 8.0, 1.0)
            ang = 0.25 * min(t / 8.0, 1.0)
        elif self.kind == "vibe":
            # a drone's own vibration and a hand-held / gusty hover (owner 2026-12-17, «тремтіння картинки в вікні
            # зуму»): every frame a new small jolt (≈3 px), a quick roll wobble (±1.5° at 9 and 14 Hz) on top of the sway
            k, f = divmod(t * FPS, 1.0)  # a new jolt every frame, moving smoothly from one to the next (the smear)
            j0 = np.random.default_rng((int(k) + 100) * 7919 + int(p[0] * 1000)).normal(0, 2.2, 2)
            j1 = np.random.default_rng((int(k) + 101) * 7919 + int(p[0] * 1000)).normal(0, 2.2, 2)
            off = sway + j0 + (j1 - j0) * f + 2.0 * np.array([math.sin(2 * math.pi * 23 * t + p[4]), 0.0])
            ang = 0.026 * math.sin(2 * math.pi * 9 * t + p[6]) + 0.012 * math.sin(2 * math.pi * 14 * t + p[7])
        elif self.kind == "dark":
            light = 0.3 * (1 + 0.2 * math.sin(2 * math.pi * 2 * t))
            noise = 7.0
        return (off[0] + cx) * u, (off[1] + cy) * u, ang, zoom, light, noise


BLUR_STEPS = (0.0, 1 / 3, 2 / 3, 1.0)  # parts of the smear's time the views are taken at (the last: the frame's own)
_GRID = np.mgrid[0:H, 0:W].astype(np.float32)


def set_view(width: int):
    """The made-up view's width (16:9). 640 is the bench's old size: a 1280-px still shown at half its pixels, so an
    object of 0.7 % of the width is 4.5 px. A camera gives 1280 or 1920: the same object is 9 or 13 px there, and that
    is what the station's tracker gets (owner 2026-12-25: a pedestrian and a small object must be measured as the
    camera shows them). The camera's motions stay the same share of the picture."""
    global W, H, _GRID
    W, H = int(width), int(width) * 9 // 16
    _GRID = np.mgrid[0:H, 0:W].astype(np.float32)


def _look(still, cx, cy, ang, xs, ys, mover, t):
    """The still as the camera at (cx, cy) turned by ang sees it, the moving object (if any) painted where it is at t."""
    c, s = math.cos(ang), math.sin(ang)
    sx, sy = cx + c * xs - s * ys, cy + s * xs + c * ys
    img = _bilinear(still, sx, sy)
    if mover is not None:
        mover.paint(img, sx, sy, t)
    return img


def render(still, centre, motion: Motion, t: float, rng, prev_t: float | None = None, mover=None):
    """The view at time t (RGB uint8 H×W×3) and the map source→view for the truth. `mover`: an object moving over the
    ground (Mover), painted into the picture before the light, the smear and the noise."""
    dx, dy, ang, zoom, light, noise = motion.at(t)
    sh, sw = still.shape[:2]
    cx, cy = centre[0] + dx, centre[1] + dy
    u = sw / W  # source px per view px at zoom 1
    ys, xs = _GRID
    xs, ys = (xs - W / 2) * u / zoom, (ys - H / 2) * u / zoom
    img = _look(still, cx, cy, ang, xs, ys, mover, t)
    if prev_t is not None:  # motion blur: the views over the last half frame averaged (fast moves smear)
        pdx, pdy, pang, pzoom, _, _ = motion.at(prev_t)
        if math.hypot((dx - pdx) / u, (dy - pdy) / u) > 2.0:
            for f in BLUR_STEPS[:-1]:
                when = prev_t + (t - prev_t) * f
                sdx, sdy, sang, _, _, _ = motion.at(when)
                img = img + _look(still, centre[0] + sdx, centre[1] + sdy, sang, xs, ys, mover, when)
            img = img / len(BLUR_STEPS)
    img = img * light
    if noise:
        img = img + rng.normal(0, noise, img.shape[:2])[..., None]
    frame = np.clip(img, 0, 255).astype(np.uint8)
    return frame, (cx, cy, ang, zoom, u)


def seen_view(still, centre, motion: Motion, t: float, prev_t: float | None = None):
    """The view a frame's picture shows as a whole (the window shake's truth): render's view, or for a frame smeared by
    a fast move (two views averaged) the one between them — its picture sits there, not at the newer view."""
    dx, dy, ang, zoom, _, _ = motion.at(t)
    u = still.shape[1] / W
    cx, cy = centre[0] + dx, centre[1] + dy
    if prev_t is not None:
        pdx, pdy, _, _, _, _ = motion.at(prev_t)
        if math.hypot((dx - pdx) / u, (dy - pdy) / u) > 2.0:
            seen = [motion.at(prev_t + (t - prev_t) * f) for f in BLUR_STEPS]
            cx = centre[0] + sum(v[0] for v in seen) / len(seen)
            cy = centre[1] + sum(v[1] for v in seen) / len(seen)
            ang = sum(v[2] for v in seen) / len(seen)
    return cx, cy, ang, zoom, u


def project(point, view):
    """Where a source point lies in the view (view pixels)."""
    cx, cy, ang, zoom, u = view
    dx, dy = point[0] - cx, point[1] - cy
    c, s = math.cos(-ang), math.sin(-ang)
    return (c * dx - s * dy) * zoom / u + W / 2, (s * dx + c * dy) * zoom / u + H / 2


# --- an object moving over the ground --------------------------------------------------------------------------------
# name: the camera's motion (Motion.kind), the object's length (part of the frame's width), its speed (frame widths a
# second: a walker from 40 m ≈ 0.015, a car ≈ 0.07–0.12, a fast one close by 0.25), and what else happens.
MOVING = {
    "m-walker": {"cam": "hover", "size": 0.007, "speed": 0.015},
    "m-small": {"cam": "hover", "size": 0.007, "speed": 0.08},
    "m-small-shake": {"cam": "shake", "size": 0.015, "speed": 0.12},
    "m-small-yaw": {"cam": "yaw", "size": 0.015, "speed": 0.08},
    "m-mid": {"cam": "hover", "size": 0.03, "speed": 0.08},
    "m-mid-roll": {"cam": "roll", "size": 0.03, "speed": 0.12},
    "m-mid-follow": {"cam": "vibe", "size": 0.03, "speed": 0.25, "follow": 0.9},
    "m-big": {"cam": "hover", "size": 0.06, "speed": 0.12},
    "m-huge-follow": {"cam": "hover", "size": 0.10, "speed": 0.12, "follow": 0.8},
    "m-turn": {"cam": "hover", "size": 0.03, "speed": 0.12, "radius": 0.05},
    "m-hide": {"cam": "hover", "size": 0.03, "speed": 0.08, "hide": ((1.5, 1.9), (3.6, 4.1))},
    "m-camo": {"cam": "hover", "size": 0.03, "speed": 0.08, "look": "camo"},
    "m-stop-go": {"cam": "hover", "size": 0.03, "speed": 0.10, "stops": ((1.0, 3.0),)},
    "m-grow": {"cam": "hover", "size": 0.02, "speed": 0.06, "grow": 0.8, "follow": 0.9},
    # A pedestrian as a drone's camera shows one (owner 2026-12-25): a figure standing upright in the picture, 0.7 % of
    # the width tall from 40 m (1.4 % from 20 m), walking 0.8 of its height a second (1.4 m/s), its legs and arms
    # swinging with every step, a long shadow beside it. Far slower than «m-walker» (a car's shape at a runner's pace).
    "m-person": {"cam": "hover", "size": 0.007, "speed": 0.006, "look": "person"},
    "m-person-vibe": {"cam": "vibe", "size": 0.007, "speed": 0.006, "look": "person"},
    "m-person-near": {"cam": "shake", "size": 0.014, "speed": 0.012, "look": "person"},
}
FOLLOW_LAG_S = 0.25  # a pilot keeping the object in the picture is this late


class Mover:
    """A vehicle seen from above driving along an arc over the still: where it is (source px) and how it is turned at
    time t, and its picture painted into a view. `size`: its length, part of the frame's width; `speed`: frame widths a
    second; `radius`: the arc's (frame widths); `hide`: (from, to) seconds it is not seen (under a tree); `stops`:
    (from, to) seconds it stands; `look`: "car", "camo" (painted like the ground elsewhere, a little lighter) or
    "person" (an upright walking figure, `size` its height: its picture changes with every step)."""

    def __init__(self, still, start, size, speed, seed=0, radius=0.13, look="car", hide=(), stops=(), **_):
        self.early = False  # before t = 0 (the frames before the click) it is already driving, not standing
        rng = np.random.default_rng(seed + 77)
        sw = still.shape[1]
        self.start = (float(start[0]), float(start[1]))
        self.length = max(3.0, size * sw)
        self.width = max(2.0, self.length * 0.5)
        self.speed = speed * sw  # source px a second
        self.radius = radius * sw * (1.0 if rng.random() < 0.5 else -1.0)  # left or right
        self.h0 = math.pi / 2 if rng.random() < 0.5 else -math.pi / 2  # up or down first: the arc spreads sideways
        self.hide, self.stops = tuple(hide), tuple(stops)
        self.sun = rng.uniform(0, 2 * math.pi)
        self.person = look == "person"
        if self.person:
            self._person_tones(still, rng)
            self._gait = {}
            self.reach = 1.6 * self.length + 3
        else:
            self._sprite(still, rng, look)

    def _sprite(self, still, rng, look):
        """Its picture from above (RGB, float) and how solid each pixel is, one source px a pixel, nose towards +x; a
        soft shadow beside it."""
        length, width = self.length, self.width
        pad = max(2, int(round(width * 0.35)) + 1)
        h, w = int(math.ceil(width)) + 2 * pad, int(math.ceil(length)) + 2 * pad
        ys, xs = np.mgrid[0:h, 0:w].astype(np.float32)
        u, v = (xs - (w - 1) / 2) / (length / 2), (ys - (h - 1) / 2) / (width / 2)  # -1..1 over the body
        edge_u, edge_v = (1 - np.abs(u)) * length / 2, (1 - np.abs(v)) * width / 2  # px inside the body's edge
        body = np.clip(np.minimum(edge_u, edge_v) + 0.5, 0.0, 1.0)
        sx, sy = self.start
        r = int(max(8, length))
        y0, x0 = (
            int(np.clip(sy - r, 0, still.shape[0] - 2 * r - 1)),
            int(np.clip(sx - r, 0, still.shape[1] - 2 * r - 1)),
        )
        ground = still[y0 : y0 + 2 * r, x0 : x0 + 2 * r].reshape(-1, 3).mean(0)
        if look == "camo":
            # the ground from elsewhere in the still, a little lighter: almost nothing to tell it from where it drives
            oy = int(rng.integers(0, still.shape[0] - h))
            ox = int(rng.integers(0, still.shape[1] - w))
            rgb = still[oy : oy + h, ox : ox + w].astype(np.float32).copy()
            rgb += ground - rgb.reshape(-1, 3).mean(0) + 14.0
        else:
            lum = float(ground.mean())
            tone = lum + (1 if lum < 128 else -1) * rng.uniform(60, 95)  # stands out from its ground
            tint = rng.uniform(-22, 22, 3)
            rgb = np.empty((h, w, 3), np.float32)
            rgb[:] = np.clip(tone + tint, 10, 245)
            glass = ((u > 0.15) & (u < 0.55) & (np.abs(v) < 0.8)) | ((u > -0.8) & (u < -0.55) & (np.abs(v) < 0.8))
            rgb[glass] = np.clip(tone + tint - (1 if tone > 100 else -1) * 70, 10, 245)
            roof = (u > -0.5) & (u < 0.1) & (np.abs(v) < 0.55)
            rgb[roof] += 12.0
            rgb += rng.normal(0, 4.0, (h, w, 1)).astype(np.float32)
        shadow = np.clip(np.minimum(edge_u + pad * 0.6, edge_v + pad * 0.6) / max(pad * 0.6, 1.0), 0.0, 1.0)
        shadow = np.roll(shadow, (pad // 2, pad // 2), (0, 1)) * 0.4 * (1.0 - body)
        if look == "camo":
            shadow = shadow * 0.25
        self.rgb = np.ascontiguousarray(rgb * body[..., None])  # premultiplied by how solid it is
        self.alpha = np.ascontiguousarray(body)
        self.shadow = np.ascontiguousarray(shadow)
        self.half = (w / 2.0, h / 2.0)
        self.reach = math.hypot(w, h) / 2 + 1

    def _person_tones(self, still, rng):
        sx, sy = self.start
        r = int(max(8, self.length))
        y0 = int(np.clip(sy - r, 0, still.shape[0] - 2 * r - 1))
        x0 = int(np.clip(sx - r, 0, still.shape[1] - 2 * r - 1))
        lum = float(still[y0 : y0 + 2 * r, x0 : x0 + 2 * r].mean())
        sign = 1 if lum < 128 else -1
        body = lum + sign * rng.uniform(40, 80)  # clothes stand out less than a car's paint
        tint = rng.uniform(-18, 18, 3)
        self._tones = (
            np.clip(body + tint, 10, 245),  # the body
            np.clip(body + tint - sign * 30, 10, 245),  # the head
            np.clip(body - sign * 45 + rng.uniform(-10, 10, 3), 10, 245),  # the legs
        )

    def _person(self, phase: float, sideways: float):
        """The walking figure's picture at a moment of its step (`phase`, rad; `sideways`: how much of its walk is
        across the picture, -1..1): head up, one source px a pixel, drawn 4× finer and averaged (it is a few pixels)."""
        key = (int(phase / (2 * math.pi) * 16) % 16, int(round(sideways * 4)))
        got = self._gait.get(key)
        if got is not None:
            return got
        phase, sideways = key[0] * 2 * math.pi / 16, key[1] / 4
        tall = self.length
        side = int(math.ceil(3.0 * tall)) + 4
        fine = 4
        ys, xs = (np.mgrid[0 : side * fine, 0 : side * fine].astype(np.float32) + 0.5) / fine - side / 2
        ys, xs = ys / tall, xs / tall  # in heights of the figure, from its middle

        def limb(x0, y0, x1, y1, thick):
            dx, dy = x1 - x0, y1 - y0
            along = np.clip(((xs - x0) * dx + (ys - y0) * dy) / max(dx * dx + dy * dy, 1e-9), 0.0, 1.0)
            return np.hypot(xs - x0 - along * dx, ys - y0 - along * dy) <= thick / 2

        swing = math.sin(phase)
        bob = -0.02 * abs(math.cos(phase))
        stride = 0.22 * sideways * swing  # a foot's way from under the hips, heights
        parts = [  # (mask, tone): later ones lie over earlier ones
            (limb(0.0, 0.08 + bob, stride, 0.5, 0.11), 2),
            (limb(0.0, 0.08 + bob, -stride, 0.5, 0.11), 2),
            (limb(-0.02, -0.32 + bob, -0.02, 0.1 + bob, 0.26), 0),
            (limb(0.0, -0.28 + bob, -0.7 * stride, 0.02 + bob, 0.08), 0),
            (limb(0.0, -0.28 + bob, 0.7 * stride, 0.02 + bob, 0.08), 0),
            (limb(0.0, -0.43 + bob, 0.0, -0.41 + bob, 0.15), 1),
        ]
        rgb = np.zeros((side * fine, side * fine, 3), np.float32)
        solid = np.zeros((side * fine, side * fine), np.float32)
        for mask, tone in parts:
            rgb[mask] = self._tones[tone]
            solid[mask] = 1.0
        # its shadow: from the feet over the ground, away from the sun, as long as the figure
        ex, ey = math.cos(self.sun), math.sin(self.sun) * 0.5
        shadow = limb(0.0, 0.5, 0.9 * ex, 0.5 + 0.9 * ey, 0.2).astype(np.float32) * 0.35 * (1.0 - solid)

        def coarse(a):
            return a.reshape(side, fine, side, fine, *a.shape[2:]).mean((1, 3))

        got = self._gait[key] = (
            np.ascontiguousarray(coarse(rgb * solid[..., None])),
            np.ascontiguousarray(coarse(solid)),
            np.ascontiguousarray(coarse(shadow)),
            side / 2.0,
        )
        return got

    def _driven(self, t: float) -> float:
        """Seconds it has been moving by time t (its stops taken out)."""
        return t - sum(max(0.0, min(t, b) - a) for a, b in self.stops)

    def at(self, t: float):
        """(x, y, heading rad) on the still at time t."""
        th = self.speed * self._driven(t if self.early else max(0.0, t)) / self.radius
        h = self.h0 + th
        x = self.start[0] + self.radius * (math.sin(h) - math.sin(self.h0))
        y = self.start[1] - self.radius * (math.cos(h) - math.cos(self.h0))
        return x, y, h

    def seen(self, t: float) -> bool:
        return not any(a <= t < b for a, b in self.hide)

    def paint(self, img, sx, sy, t: float):
        """Paints it into a view: `sx`, `sy` are the still's coordinates of every pixel of `img`."""
        if not self.seen(t):
            return
        ox, oy, h = self.at(t)
        near = (np.abs(sx - ox) < self.reach) & (np.abs(sy - oy) < self.reach)
        if not near.any():
            return
        dx, dy = sx[near] - ox, sy[near] - oy
        if self.person:
            # upright in the picture whichever way it walks; a step of 0.41 of its height, two steps a cycle
            phase = 2 * math.pi * self.speed * self._driven(max(0.0, t)) / (0.82 * self.length)
            rgb_, alpha_, shadow_, half = self._person(phase, math.cos(h))
            lu, lv = dx + half - 0.5, dy + half - 0.5
        else:
            rgb_, alpha_, shadow_ = self.rgb, self.alpha, self.shadow
            c, s = math.cos(h), math.sin(h)
            lu, lv = c * dx + s * dy + self.half[0] - 0.5, -s * dx + c * dy + self.half[1] - 0.5
        hh, ww = alpha_.shape
        ok = (lu >= 0) & (lu < ww - 1) & (lv >= 0) & (lv < hh - 1)
        if not ok.any():
            return
        lu, lv = lu[ok], lv[ok]
        x0, y0 = lu.astype(np.int32), lv.astype(np.int32)
        fx, fy = (lu - x0)[:, None], (lv - y0)[:, None]

        def take(a):
            a = a if a.ndim == 3 else a[..., None]
            top = a[y0, x0] * (1 - fx) + a[y0, x0 + 1] * fx
            bottom = a[y0 + 1, x0] * (1 - fx) + a[y0 + 1, x0 + 1] * fx
            return top * (1 - fy) + bottom * fy

        alpha, shadow = take(alpha_), take(shadow_)
        shade = 1.0 + 0.22 * math.cos(h - self.sun)  # the sun on its side as it turns: its look changes
        idx = np.flatnonzero(near)[ok]
        flat = img.reshape(-1, img.shape[-1])
        flat[idx] = flat[idx] * (1 - shadow) * (1 - alpha) + take(rgb_) * shade


def moving_scene(still, kind: str, target, seed: int):
    """The made-up flight of a MOVING kind: (camera motion, the object, where the camera looks at time t)."""
    spec = MOVING[kind]
    motion = Motion(spec["cam"], still.shape[1], still.shape[0], seed=seed)
    motion.grow = float(spec.get("grow", 0.0))
    mover = Mover(still, target, seed=seed, **{k: v for k, v in spec.items() if k not in ("cam", "grow", "follow")})
    follow = float(spec.get("follow", 0.0))

    def centre(t: float):
        if not follow:
            return target
        x, y, _ = mover.at(t - FOLLOW_LAG_S)
        return target[0] + follow * (x - target[0]), target[1] + follow * (y - target[1])

    return motion, mover, centre
