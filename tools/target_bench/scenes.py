"""Made-up flights over real pictures, with the target's true place in every frame (the replay bench, bench.py).

A still from a real FPV clip (or the owner's recordings) is the ground; the camera sways, jolts, yaws, rolls and comes
closer over it as a drone does, 60 frames a second. The target is a point of the picture the pilot would click (the
most textured spot near the middle); where it lies in each frame is known exactly.
"""

from __future__ import annotations

import math

import numpy as np

FPS = 60
W, H = 640, 360  # the made-up view (the station's trackers scale it down / crop it themselves)
HFOV_DEG = 120.0


_PLANES: dict = {}


def _bilinear(img, gx, gy):
    h, w = img.shape[:2]
    planes = _PLANES.get(id(img))
    if planes is None:  # per colour, flat: gathering one plane at a time is several times faster
        _PLANES.clear()
        planes = _PLANES[id(img)] = [np.ascontiguousarray(img[..., c]).ravel() for c in range(img.shape[2])]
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
        self.px_per_deg = (W / HFOV_DEG) * (src_w / W)  # source px for one degree of yaw at zoom 1

    def at(self, t: float):
        p = self.phase
        u = self.sw / W  # source px per view px at zoom 1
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


def render(still, centre, motion: Motion, t: float, rng, prev_t: float | None = None):
    """The view at time t (RGB uint8 H×W×3) and the map source→view for the truth."""
    dx, dy, ang, zoom, light, noise = motion.at(t)
    sh, sw = still.shape[:2]
    cx, cy = centre[0] + dx, centre[1] + dy
    u = sw / W  # source px per view px at zoom 1
    ys, xs = _GRID
    xs, ys = (xs - W / 2) * u / zoom, (ys - H / 2) * u / zoom
    c, s = math.cos(ang), math.sin(ang)
    img = _bilinear(still, cx + c * xs - s * ys, cy + s * xs + c * ys)
    if prev_t is not None:  # motion blur: the views over the last half frame averaged (fast moves smear)
        pdx, pdy, pang, pzoom, _, _ = motion.at(prev_t)
        if math.hypot((dx - pdx) / u, (dy - pdy) / u) > 2.0:
            for f in BLUR_STEPS[:-1]:
                sdx, sdy, sang, _, _, _ = motion.at(prev_t + (t - prev_t) * f)
                c2, s2 = math.cos(sang), math.sin(sang)
                mx, my = centre[0] + sdx, centre[1] + sdy
                img = img + _bilinear(still, mx + c2 * xs - s2 * ys, my + s2 * xs + c2 * ys)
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
