"""The zone window follows the ground the pilot right-clicked (owner, 2026-12-07).

«Зона має слідкувати за точкою, на якій був клік правої кнопки мишки»: the drone moves, the zone keeps showing
the same patch of ground. No GPS: the station tracks the picture itself. At the click it keeps a small patch of
the main video around the point (gray, downscaled to WORK_WIDTH) and finds it again in every next frame by
normalised cross-correlation (FFT, a few hundred microseconds), near where the motion so far says it should be.
The patch slowly takes in the new look of the ground while the match is sure (turns, height changes). When the
point leaves the frame or the match stays poor, the zone stops on the last good spot and says «ціль втрачено»;
the station keeps looking for the patch over the whole frame now and then and goes on by itself when it is
back. A new right click aims anew.

Frames come from the main video's decoder thread (LowLatencyPlayer, primary): only the newest waits, the work
runs in this module's own thread, never on the GUI thread. Each place found is kept with its frame's time; the zone
window says which frame it shows (FrameMirror.mirrored → showFrame) and gets that frame's place, so its picture and
its cut always belong to one frame (owner, 2026-12-08: the zone shook while the drone swayed on the spot).

What moves (owner 2026-12-25, «Супровід об'єкта»): this module's ZoneTracker holds a PLACE ON THE GROUND. The runtime
drives object_tracker.TargetTracker: ZoneTracker for still ground and, once the clicked thing moves against that ground,
an object-sized look followed on the frame's own pixels (`luma_of`, given with every frame).

The zoom window held still (owner 2026-12-17, «тремтіння картинки в вікні зуму, потрібна стабілізація»): while it is
open (`setZoomCut`) the same thread works out its cut for every frame (zoom_steady: on the ground around the target,
from the video's own luma), and the window gets the very frame on the screen TOGETHER with that frame's cut, in one
step on the GUI thread (`zoomPose` + its own video output: `addZoomOutput`) — its picture and its cut can never belong
to two frames, whatever the screen's timing.
"""

from __future__ import annotations

import sys
import threading
import time
import weakref
from collections import OrderedDict

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot

import zoom_steady

try:  # the station must start even when numpy cannot load (a package built without it): the zone then stands still
    import numpy as np
except Exception:  # noqa: BLE001 - ImportError or a broken C extension in a frozen build
    np = None

AVAILABLE = np is not None
WORK_WIDTH = 320  # the frame is tracked at this width (720p → 4× smaller)
PATCH = 40  # the tracked patch, working pixels (160 px of a 720p frame)
RADIUS = 32  # how far the patch is looked for around where it should be, working pixels a frame
GOOD = 0.8  # a match this sure lets the patch take in the new look of the ground
WEAK = 0.65  # below: this frame did not find it
LOST_AFTER = 4  # weak frames in a row before the target counts as lost
# The target went under the camera's own zone window (it stays where the pilot put it, owner 2026-12-10): the ground
# there is hidden by the window, so the zone's middle goes on as it moved, at most this many frames, then lost.
COAST_MAX = 150
FIND_AGAIN = 0.85  # a whole-frame match this sure brings a lost target back
FIND_EVERY = 3  # while lost, the whole frame is searched every N-th frame
# A lost target is looked for as it may look NOW (owner's audit 2026-12-25: found again only at the very size and turn
# it was lost at; after a roll or a climb never): each search that does not find it as it was tries one of these in turn — (how many times bigger it is
# than its look, how far it is turned, rad).
FIND_TRIES = ((0.8, 0.0), (1.25, 0.0), (1.0, 0.22), (1.0, -0.22), (0.64, 0.0), (1.56, 0.0))
LEARN = 0.12  # how much of the new look the patch takes in a sure frame
# Steadying the zone (owner, 2026-12-08: «при зависанні потрібно прибрати тряску зображення в вікні призумлювання»).
# His recording: hanging on the spot the drone sways (the picture moves by up to 13 working px a frame); the zone's
# picture stands still only when its cut follows the ground exactly, in the very frame it shows. What must NOT move
# the zone is the match's own error: a few hundredths of a pixel on textured ground, but pixels along a long edge
# (only the way across it is sure; the zone slid along a door's edge by tens of pixels). So the zone's middle takes in
# a difference within the match's own error only slowly and any bigger one at once.
STILL_GAIN = 0.03  # a difference within the match's error moves the zone by this part of it a frame
ERROR_IN = 3.0  # differences up to this many errors of the match are its error (both directions together)
ERROR_OUT = 5.0  # from this many on the ground really moved: the zone goes there at once
ERROR_K = 0.08  # the match's error ≈ ERROR_K·√((1 − score) / curvature) (measured on made-up ground with noise)
ERROR_MIN = 0.05  # working pixels
ERROR_MAX = 3.0
CARRY_MIN = 1.5  # working px: along a plain edge the zone goes with its surroundings from this far a frame on
SLIDE_STEPS = (2.0, 4.0, 8.0, 16.0)  # how far along its flattest direction the match is tried (working px)
SLIDE_DROP = 0.01  # the score falls less than this (or than twice the match's own 1 − score) = it could be there too
RIDGE = 16.0  # the match slides this far with the same score: a plain edge, nothing known along it
NEAR = 1e-5  # among matches as good (an edge), the one nearest where it should be wins: score − NEAR·distance²
FLAT = 4.0  # a patch whose brightness varies less than this (0..255) has nothing to follow
FLAT_TEXTURE = 1.0  # … or whose texture (the band-passed picture) varies less than this
BAND = 8.0  # σ (working px) of the light taken out of the picture before matching (_bandpass)
SYNCED_S = 0.5  # the zone window said which frame it shows this recently: its place follows that frame
RESTART_AFTER = 5  # frames in a row the tracker failed on: it starts anew where the zone stands
KEEP = 32  # places of the newest frames kept for the zone window's frame
FRAMES_STALE_S = 1.0  # no frame of the big view this long: the station cannot follow a target itself (the camera may)
ZOOM_KEEP = 6  # frames on the screen kept for the zoom window while their cut is worked out
BEFORE_KEEP = 48  # working frames before a click kept (object_tracker.BEFORE, and those that came while it was taken)
BEFORE_GAP_S = 0.5  # frames this far apart (a pause, another stream) are not one picture's history
ZOOM_STALE_S = 0.5  # no held-still frame this long: the zoom window cuts the main video itself again (as before)
# How big the clicked target is (owner 2026-12-10: the zone zooms so the target takes about a third of the window):
# the scale at which the ground around the click stands out most from its surroundings (a scale-normalised
# difference of Gaussians at the click, the classic blob size). Working px; diameter ≈ 2√2·σ.
BLOB_SIGMAS = (1.5, 2.0, 3.0, 4.0, 6.0, 8.0, 11.0, 16.0, 22.0)
BLOB_K = 1.6
BLOB_MIN = 3.0  # a difference (0..255) below this at every scale: no blob, the size is not known
# The target's surroundings first (owner 2026-12-10, «ремонтуй захват правою кнопкою»: his recording indoors, a dark
# room, the drone held by hand). A jolt smears the frame and changes its exposure: the small patch alone then matched a
# plain lit wall 27 px away (score 0.79 ≥ WEAK), the zone jumped there and learnt the wall. So every frame the much
# bigger piece of picture AROUND the target is found first (plenty of texture even in the dark, smear and all): it
# says where the target must be now. The patch is matched only close to that place; a frame where it does not match
# there moves the zone with its surroundings (the ground does not jump) and teaches the patch nothing.
CTX = 96  # the surroundings: this square around the target (working px), never inside the camera's window
CTX_RADIUS = 48  # how far the surroundings are looked for around where they should be, working px a frame
CTX_SPREAD = 2  # half-size px: the surroundings match as well this far off = they slide (an edge)
CTX_GAP = 6  # working px the surroundings keep from the frame's edges and the camera's window
CTX_OK = 0.5  # the surroundings found at least this sure: the target is where they say
CTX_EQUAL = 0.04  # places of the surroundings scoring at most this much below the best count as equally good
FINE_RADIUS = 8  # the patch is looked for this close to where its surroundings put it (parallax, a moving target)
CARRIED_MAX = 45  # frames in a row the patch did not match while its surroundings carried the zone: then lost
RETAKE_AFTER = 4  # frames in a row carried by sure surroundings: the target's look changed (turned, grew) …
RETAKE_SCORE = 0.4  # … while the patch still matched at least this well …
RETAKE_NEAR = 2.0  # … this close (working px) to where its surroundings put it, every one of those frames
REL_KEEP = 0.8  # the target's own motion against its surroundings (a moving car) fades by this a frame unseen
DISTINCT = 0.1  # a lost target is taken back only where it matches this much better than anywhere else
ANCHOR_OK = 0.6  # the look at the click must still match this well where the patch learns its new look
ANCHOR_PX = 2.0  # … and this close to it (working px)


_KERNELS: dict = {}


def _bandpass(frame):
    """The picture's texture without its light (owner 2026-12-10, a dark room lit by one lamp): the picture minus its
    blur of σ BAND (the lamp's glow, the exposure's swings out). Matched on the plain picture, a patch was mostly its
    brightness slope: any lit wall with the same slope matched it by 0.8–0.99. Nothing finer is taken out: the fine
    grain is what tells where along an edge the target is."""
    h, w = frame.shape
    kernel = _KERNELS.get((h, w))
    if kernel is None:
        ky = np.fft.fftfreq(h)[:, None]
        kx = np.fft.rfftfreq(w)[None, :]
        f2 = (kx * kx + ky * ky) * (2.0 * np.pi * np.pi)
        kernel = 1.0 - np.exp(-f2 * BAND**2)
        _KERNELS.clear()
        _KERNELS[(h, w)] = kernel
    return np.fft.irfft2(np.fft.rfft2(frame) * kernel, (h, w))


def _fast_len(n: int) -> int:
    """The smallest length ≥ n made of 2, 3 and 5 only: the FFT of an awkward length (a prime) is many times slower."""
    best = 1 << max(0, (n - 1).bit_length())
    p5 = 1
    while p5 < best:
        p35 = p5
        while p35 < best:
            m = p35
            while m < n:
                m *= 2
            best = min(best, m)
            p35 *= 3
        p5 *= 5
    return best


def _warped(frame, scale: float, angle: float):
    """The frame as it would look with everything `scale` times smaller and turned back by `angle` (about its middle,
    bilinear, the edge repeated): a target that grew or turned looks in it as its look was taken."""
    h, w = frame.shape
    ys, xs = np.mgrid[0:h, 0:w].astype(np.float32)
    xs -= (w - 1) / 2
    ys -= (h - 1) / 2
    c, s = float(np.cos(angle)) * scale, float(np.sin(angle)) * scale
    gx = np.clip(c * xs - s * ys + (w - 1) / 2, 0, w - 1.001)
    gy = np.clip(s * xs + c * ys + (h - 1) / 2, 0, h - 1.001)
    x0, y0 = gx.astype(np.int32), gy.astype(np.int32)
    fx, fy = gx - x0, gy - y0
    flat = frame.ravel()
    i = y0 * w + x0
    top = flat[i] * (1 - fx) + flat[i + 1] * fx
    bottom = flat[i + w] * (1 - fx) + flat[i + w + 1] * fx
    return top * (1 - fy) + bottom * fy


def _unwarped(x: float, y: float, w: int, h: int, scale: float, angle: float):
    """Where a place (x, y: middles, as the tracker counts them) of the _warped picture lies in the frame itself."""
    c, s = float(np.cos(angle)) * scale, float(np.sin(angle)) * scale
    dx, dy = x - w / 2, y - h / 2
    return c * dx - s * dy + w / 2, s * dx + c * dy + h / 2


def _half(frame):
    """The picture at half the size (2×2 averages): the surroundings are found there, 4× cheaper."""
    h, w = frame.shape[0] // 2 * 2, frame.shape[1] // 2 * 2
    return frame[:h:2, :w:2] + frame[1:h:2, :w:2] + frame[:h:2, 1:w:2] + frame[1:h:2, 1:w:2]


def _ncc(image, templ):
    """Normalised cross-correlation of a zero-mean template at every place it fits in the image (-1..1)."""
    h, w = image.shape
    ph, pw = templ.shape
    n = ph * pw
    shape = (_fast_len(h), _fast_len(w))  # the places that fit never wrap round, whatever the padding
    corr = np.fft.irfft2(np.fft.rfft2(image, shape) * np.conj(np.fft.rfft2(templ, shape)), shape)
    corr = corr[: h - ph + 1, : w - pw + 1]
    s = np.zeros((h + 1, w + 1))
    s[1:, 1:] = image.cumsum(0).cumsum(1)
    q = np.zeros((h + 1, w + 1))
    q[1:, 1:] = (image * image).cumsum(0).cumsum(1)

    def window(t):
        return t[ph:, pw:] - t[:-ph, pw:] - t[ph:, :-pw] + t[:-ph, :-pw]

    sums, squares = window(s), window(q)
    var = np.maximum(squares - sums * sums / n, 0.0)
    norm = np.sqrt(var * float((templ * templ).sum()))
    return np.where(norm > 1e-6, corr / np.maximum(norm, 1e-6), 0.0)


def _peak(score, near=None):
    """The best place (y, x) to a fraction of a pixel, its score, and its error: (error across the surest direction,
    working px; two (unit direction (x, y), how many times bigger the error is along it)), from the peak's shape.
    `near` (y, x): where it should be; of places that match as well (along an edge) the nearest one is taken."""
    pick = score
    if near is not None:
        ys = (np.arange(score.shape[0]) - near[0]) ** 2
        xs = (np.arange(score.shape[1]) - near[1]) ** 2
        pick = score - NEAR * (ys[:, None] + xs[None, :])
    iy, ix = np.unravel_index(int(np.argmax(pick)), score.shape)
    best = float(score[iy, ix])
    error = (ERROR_MAX, [((1.0, 0.0), 1.0), ((0.0, 1.0), 1.0)])
    if not (0 < iy < score.shape[0] - 1 and 0 < ix < score.shape[1] - 1):
        return float(iy), float(ix), best, error
    n = score[iy - 1 : iy + 2, ix - 1 : ix + 2].astype(np.float64)
    gx, gy = (n[1, 2] - n[1, 0]) / 2, (n[2, 1] - n[0, 1]) / 2
    hxx, hyy = n[1, 2] - 2 * n[1, 1] + n[1, 0], n[2, 1] - 2 * n[1, 1] + n[0, 1]
    hxy = (n[2, 2] - n[2, 0] - n[0, 2] + n[0, 0]) / 4
    curv = -np.array([[hxx, hxy], [hxy, hyy]])  # positive at a peak: how fast the match falls off
    vals, vecs = np.linalg.eigh(curv)
    if vals[1] > 1e-9:
        across = min(max(ERROR_K * (max(1.0 - best, 1e-4) / float(vals[1])) ** 0.5, ERROR_MIN), ERROR_MAX)
        u = (float(vecs[0, 1]), float(vecs[1, 1]))  # the surest way (across an edge)
        v = (float(vecs[0, 0]), float(vecs[1, 0]))  # the flattest way (along an edge)
        slide = _slide(score, iy, ix, v, best)
        error = (across, [(u, 1.0), (v, float("inf") if slide >= RIDGE else max(1.0, slide / 2 / across))])
    if vals[0] > 1e-9:  # a true peak: one Newton step to its top
        dx, dy = np.linalg.solve(curv, np.array([gx, gy]))
    else:  # a ridge (an edge): only across it, one direction at a time
        dx = 0.0 if hxx > -1e-9 else gx / -hxx
        dy = 0.0 if hyy > -1e-9 else gy / -hyy
    return iy + max(-0.5, min(0.5, float(dy))), ix + max(-0.5, min(0.5, float(dx))), best, error


def _slide(score, iy, ix, v, best) -> float:
    """How far (working px) the match can slide from its peak along direction v with almost the same score."""
    h, w = score.shape
    drop = max(SLIDE_DROP, 2.0 * (1.0 - best))
    slid = 0.0
    for d in SLIDE_STEPS:
        for sign in (1.0, -1.0):
            y, x = iy + sign * d * v[1], ix + sign * d * v[0]
            if not (0 <= y < h - 1 and 0 <= x < w - 1):
                continue
            y0, x0 = int(y), int(x)
            fy, fx = y - y0, x - x0
            near = (
                score[y0, x0] * (1 - fx) * (1 - fy)
                + score[y0, x0 + 1] * fx * (1 - fy)
                + score[y0 + 1, x0] * (1 - fx) * fy
                + score[y0 + 1, x0 + 1] * fx * fy
            )
            if best - float(near) < drop:
                slid = d
    return slid


def target_size(frame, cx: float, cy: float) -> float:
    """The diameter (working px) of the blob at (cx, cy): the σ where the difference of Gaussians there is the
    strongest, times 2√2. 0.0 when nothing there stands out (plain ground)."""
    h, w = frame.shape
    best, best_s = 0.0, 0.0
    for s in BLOB_SIGMAS:
        r = int(3 * BLOB_K * s) + 1
        x0, x1 = max(0, int(cx) - r), min(w, int(cx) + r + 1)
        y0, y1 = max(0, int(cy) - r), min(h, int(cy) + r + 1)
        if x1 - x0 < 3 or y1 - y0 < 3:
            continue
        win = frame[y0:y1, x0:x1]
        d2 = ((np.arange(y0, y1) - cy) ** 2)[:, None] + ((np.arange(x0, x1) - cx) ** 2)[None, :]
        means = []
        for sigma in (s, BLOB_K * s):
            weights = np.exp(-d2 / (2.0 * sigma * sigma))
            means.append(float((weights * win).sum() / weights.sum()))
        diff = abs(means[0] - means[1])
        if diff > best:
            best, best_s = diff, s
    if best < BLOB_MIN:
        return 0.0
    return 2.0 * 2.0**0.5 * best_s


def _patch_sub(frame, cx, cy):
    """The PATCH×PATCH patch with its middle at (cx, cy), to a fraction of a pixel (bilinear)."""
    h, w = frame.shape
    x0 = min(max(cx - PATCH / 2, 0.0), w - PATCH - 1.0)
    y0 = min(max(cy - PATCH / 2, 0.0), h - PATCH - 1.0)
    ix, iy = int(x0), int(y0)
    fx, fy = x0 - ix, y0 - iy
    a = frame[iy : iy + PATCH + 1, ix : ix + PATCH + 1]
    top = a[:-1, :-1] * (1 - fx) + a[:-1, 1:] * fx
    bottom = a[1:, :-1] * (1 - fx) + a[1:, 1:] * fx
    return top * (1 - fy) + bottom * fy


class SteadyPoint:
    """The zone's middle (working pixels): follows the found point exactly, stands through the match's own error.

    A difference within ERROR_IN errors of the match (measured in each direction: along an edge the error is wide)
    is taken in by STILL_GAIN only, from ERROR_OUT errors on all of it at once (no lag behind a real move, none behind
    a sway), smoothly between. Along a plain edge the match slides anywhere with the same score: that part of the
    difference is not taken at all (`ridge`)."""

    def __init__(self, x: float, y: float):
        self.pos = np.array([x, y], dtype=np.float64)
        self.error = None  # smoothed error of the match, working px (the first match's own at first)
        self.ridge = False  # the last match was a plain edge: only the way across it counted

    def update(self, x: float, y: float, error=None, carried=None):
        """`carried`: how the target's surroundings moved it since the last frame (dx, dy), when known: along a plain
        edge the zone goes with them (the match says nothing that way), never stays behind its target."""
        across, directions = error or (ERROR_MAX, [((1.0, 0.0), 1.0), ((0.0, 1.0), 1.0)])
        self.error = across if self.error is None else self.error + 0.3 * (across - self.error)
        diff = np.array([x, y]) - self.pos
        parts = []
        self.ridge = False
        for u, k in directions:
            u = np.asarray(u, dtype=np.float64)
            if k == float("inf"):  # nothing known this way
                diff = diff - float(diff @ u) * u
                along = 0.0 if carried is None else float(np.asarray(carried, dtype=np.float64) @ u)
                if abs(along) >= CARRY_MIN:  # less is within what the surroundings themselves can tell
                    self.pos = self.pos + along * u
                self.ridge = True
            else:
                parts.append(float(diff @ u) / (self.error * k))
        # one measure for both directions: a real move is followed whole, never split into a followed part and a
        # held part
        r = float(np.sqrt(sum(p * p for p in parts)))
        t = min(max((r - ERROR_IN) / (ERROR_OUT - ERROR_IN), 0.0), 1.0)
        gain = STILL_GAIN + (1 - STILL_GAIN) * t * t * (3 - 2 * t)
        self.pos = self.pos + gain * diff
        return float(self.pos[0]), float(self.pos[1])


class ZoneTracker:
    """Follows one patch of a gray frame from frame to frame (no Qt, no threads: the tests drive it)."""

    def __init__(self):
        # The camera's own zone window lies in the frame (camera_zone, owner 2026-12-10): it shows the same ground
        # enlarged, so the patch is never taken from inside it (fractions x0, y0, x1, y1; None = nothing there).
        self.mask = None
        self.reset()

    def _in_mask(self, x, y, w, h, pad: float = 0.0) -> bool:
        """(x, y) working px lies in the camera's window (grown by `pad` working px on every side)."""
        m = self.mask
        return m is not None and m[0] * w - pad <= x <= m[2] * w + pad and m[1] * h - pad <= y <= m[3] * h + pad

    def _masked(self, score, w, h):
        """The score of every place whose middle lies in the mask set to -1 (a copy)."""
        m = self.mask
        if m is None:
            return score
        score = score.copy()
        x0, x1 = max(0, int(m[0] * w - PATCH / 2)), max(0, int(m[2] * w - PATCH / 2) + 1)
        y0, y1 = max(0, int(m[1] * h - PATCH / 2)), max(0, int(m[3] * h - PATCH / 2) + 1)
        score[y0:y1, x0:x1] = -1.0
        return score

    def reset(self):
        self._templ = None  # zero-mean float patch, the current look
        self._first = None  # the look at the click, for finding it again
        self._pos = None  # the patch's middle, working pixels (x, y): steadied
        self._steady = None  # SteadyPoint of the patch's middle
        self._found = None  # where the next search starts from (the zone's middle, working px)
        self._vel = (0.0, 0.0)  # how the zone's middle moves a frame
        self._rel = (0.0, 0.0)  # how the target moves against its surroundings a frame (0 for the ground)
        self._prev = None  # the last frame: its surroundings of the target are found in the next one
        self._carried = 0  # frames in a row the surroundings carried the zone (the patch did not match)
        self._carried_sure = 0  # … and the surroundings were sure every way (not along an edge) each time
        self._near_look = None  # this frame: the patch's place where it half matches right at its surroundings' place
        self.retakes = 0  # times the patch took the target's look anew
        # the zone's place is tied to the picture: the patch matched, or the surroundings carried it from a frame where it
        # was tied. A frame where neither held breaks the tie: surroundings found after it are of some other place.
        self._tied = False
        self.moved = None  # this frame: how the target's surroundings moved since the last one (working px), if known
        self._ctx_slides = True  # the last surroundings matched as well along a line (an edge)
        self._shown = None  # the smoothed middle, fractions of the frame
        self._shape = None
        self._weak = 0
        self._coast = 0
        self._since_search = 0
        self._tries = 0  # searches for a lost target so far (which of FIND_TRIES is next)
        self._aim = None  # (fx, fy): taken at the next frame
        self._offset = (0.0, 0.0)
        self.lost = False
        # lost because it left the frame (owner 2026-12-11: «ціль за кадром», released after 2 s unless it comes back),
        # not lost inside it (searched for as long as it takes)
        self.outside = False
        self.score = 0.0
        self.size = 0.0  # the target's size at the click, fraction of the frame's width (0 = not known)

    def aim(self, fx: float, fy: float):
        """Follow the ground at (fx, fy), fractions of the frame, from the next frame on."""
        self.reset()
        self._aim = (min(max(fx, 0.0), 1.0), min(max(fy, 0.0), 1.0))

    @property
    def following(self) -> bool:
        return self._templ is not None

    @property
    def position(self) -> tuple[float, float] | None:
        """Where the zone's middle is now, fractions of the frame."""
        return self._shown

    def _patch_at(self, frame, cx, cy):
        h, w = frame.shape
        x0 = int(round(cx - PATCH / 2))
        y0 = int(round(cy - PATCH / 2))
        x0, y0 = min(max(x0, 0), w - PATCH), min(max(y0, 0), h - PATCH)
        return frame[y0 : y0 + PATCH, x0 : x0 + PATCH], x0, y0

    def _start(self, raw, frame):
        fx, fy = self._aim
        self._aim = None
        h, w = frame.shape
        cx, cy = fx * w, fy * h
        patch, x0, y0 = self._patch_at(frame, cx, cy)
        self._shown = (fx, fy)
        try:
            self.size = target_size(raw, cx, cy) / w
        except Exception:  # noqa: BLE001 - the size only helps the zoom; the tracking goes on without it
            self.size = 0.0
        # a click near the edge: the patch lies inside the frame, the zone's middle keeps its distance to it
        self._offset = (cx - (x0 + PATCH / 2), cy - (y0 + PATCH / 2))
        plain, _, _ = self._patch_at(raw, cx, cy)
        if float(plain.std()) < FLAT or float(patch.std()) < FLAT_TEXTURE:  # sky, water, a plain field: nothing there
            self.lost = True
            return
        self._templ = patch - patch.mean()
        self._first = self._templ.copy()
        self._pos = (x0 + PATCH / 2, y0 + PATCH / 2)
        self._steady = SteadyPoint(*self._pos)
        self._found, self._vel = self._pos, (0.0, 0.0)
        self._tied = True
        self._shape = frame.shape
        self.lost = self.outside = False

    def _search(self, frame, cx, cy, radius, templ=None):
        """The best place of the patch (or `templ`) within `radius` of (cx, cy): (middle x, middle y, score, error)."""
        h, w = frame.shape
        x0 = max(0, int(cx - PATCH / 2 - radius))
        y0 = max(0, int(cy - PATCH / 2 - radius))
        x1 = min(w, int(cx + PATCH / 2 + radius) + 1)
        y1 = min(h, int(cy + PATCH / 2 + radius) + 1)
        if x1 - x0 < PATCH or y1 - y0 < PATCH:
            return cx, cy, -1.0, None
        near = (cy - PATCH / 2 - y0, cx - PATCH / 2 - x0)
        py, px, best, error = _peak(_ncc(frame[y0:y1, x0:x1], self._templ if templ is None else templ), near)
        return x0 + px + PATCH / 2, y0 + py + PATCH / 2, best, error

    def _search_both(self, frame, cx, cy, radius):
        """The patch's look now within `radius` of (cx, cy); when that is not sure, its look at the click too (the look
        now may have taken in a smeared frame): the surer place, and whether the look at the click found it."""
        found = self._search(frame, cx, cy, radius)
        if found[2] >= GOOD:
            return (*found, False)
        first = self._search(frame, cx, cy, radius, self._first)
        if first[2] > found[2]:
            return (*first, True)
        return (*found, False)

    def _keeps_its_look(self, frame, x, y) -> bool:
        """The patch may take in the look at (x, y) only when the look at the click is still found right there: else a
        smeared or flashed frame would teach it something else and it would creep away from the target («template
        drift»: the owner's recording, the zone slid off the clicked box onto the wall)."""
        fx, fy, score, _ = self._search(frame, x, y, ANCHOR_PX + 1, self._first)
        return score >= ANCHOR_OK and abs(fx - x) <= ANCHOR_PX and abs(fy - y) <= ANCHOR_PX

    def _find_again(self, frame):
        """The whole frame (never inside the camera's window): the place that matches the target's look (now or at the
        click) best, and only when it matches clearly better than anywhere else (a lit wall that matches a little
        everywhere is no target). Each search tries the target as it was lost and, not found so, the next of FIND_TRIES
        (bigger, smaller, turned): (x, y, score, whether it was found at another size or turn — its look is then taken anew)."""
        h, w = frame.shape
        x, y, score = self._find_in(frame)  # as it was lost: every search, as before
        if score >= FIND_AGAIN or self.mask is not None:  # (the camera's window is laid in the frame unwarped)
            return x, y, score, False
        self._tries += 1
        scale, angle = FIND_TRIES[self._tries % len(FIND_TRIES)]
        wx, wy, other = self._find_in(_warped(frame, scale, angle))
        wx, wy = _unwarped(wx, wy, w, h, scale, angle)
        if other < FIND_AGAIN or not (PATCH / 2 <= wx <= w - PATCH / 2 and PATCH / 2 <= wy <= h - PATCH / 2):
            return x, y, score, False
        return wx, wy, other, True

    def _find_in(self, frame):
        best = (0.0, 0.0, -1.0)
        h, w = frame.shape
        for templ in (self._templ, self._first):
            score = self._masked(_ncc(frame, templ), w, h)
            py, px, top, _ = _peak(score)
            iy, ix = int(round(py)), int(round(px))
            others = score.copy()
            others[max(0, iy - PATCH // 2) : iy + PATCH // 2 + 1, max(0, ix - PATCH // 2) : ix + PATCH // 2 + 1] = -1.0
            if top - float(others.max()) < DISTINCT:
                continue
            if top > best[2]:
                best = (px + PATCH / 2, py + PATCH / 2, top)
        return best

    def _context_box(self, cx, cy, w, h):
        """The surroundings of (cx, cy): a CTX square inside the frame and outside the camera's window (cut away on the
        side that keeps most of it). None when too little is left."""
        # CTX_GAP from the frame's edges and the window: the surroundings must be able to move every way (a box at the
        # edge cannot be found past it, and its motion that way read as none: the zone stayed behind its target)
        g = CTX_GAP
        x0, x1 = max(g, int(cx - CTX / 2)), min(w - g, int(cx + CTX / 2))
        y0, y1 = max(g, int(cy - CTX / 2)), min(h - g, int(cy + CTX / 2))
        m = self.mask
        if m is not None:
            mx0, my0, mx1, my1 = m[0] * w - g, m[1] * h - g, m[2] * w + g, m[3] * h + g
            if x0 < mx1 and mx0 < x1 and y0 < my1 and my0 < y1:
                cuts = [
                    (x0, y0, min(x1, int(mx0)), y1),
                    (max(x0, int(mx1) + 1), y0, x1, y1),
                    (x0, y0, x1, min(y1, int(my0))),
                    (x0, max(y0, int(my1) + 1), x1, y1),
                ]
                x0, y0, x1, y1 = max(cuts, key=lambda c: max(0, c[2] - c[0]) * max(0, c[3] - c[1]))
        if x1 - x0 < PATCH or y1 - y0 < PATCH:
            return None
        return x0, y0, x1, y1

    def _surroundings(self, frame, cx, cy, vx, vy, halves=None):
        """How the picture around the target moved since the last frame (dx, dy, working px), or None when it cannot
        be told (no texture there, or nothing matches sure enough). Looked for around the motion so far (vx, vy), at
        half the working size (the patch then finds the exact place close by). `halves`: the two pictures to tell it
        from, the older first, already at half the size of `frame` (the frames before a click: object_tracker)."""
        prev = self._prev
        if halves is None:
            if prev is None or prev.shape != frame.shape:
                return None
            halves = (_half(prev), _half(frame))
        h, w = frame.shape
        box = self._context_box(cx, cy, w, h)
        if box is None:
            return None
        x0, y0, x1, y1 = (v // 2 for v in box)
        small_prev, small = halves
        templ = small_prev[y0:y1, x0:x1]
        if float(templ.std()) < FLAT_TEXTURE / 2:
            return None
        templ = templ - templ.mean()
        r, hx, hy = CTX_RADIUS / 2, vx / 2, vy / 2
        sh, sw = small.shape
        sx0, sy0 = max(0, int(x0 + hx - r)), max(0, int(y0 + hy - r))
        sx1, sy1 = min(sw, int(x1 + hx + r) + 1), min(sh, int(y1 + hy + r) + 1)
        if sx1 - sx0 < x1 - x0 or sy1 - sy0 < y1 - y0:
            return None
        score = _ncc(small[sy0:sy1, sx0:sx1], templ)
        best = float(score.max())
        if best < CTX_OK:
            return None
        # Of the places that match as well as the best (within its own noise: a long edge, a row of equal boxes, grain)
        # the one nearest to where the surroundings should be (the motion so far) is taken. A guess slid along an edge
        # would feed the next one and the zone would run along it (the owner's recording of 2026-12-08: a door's edge).
        ys = (np.arange(score.shape[0]) - (y0 + hy - sy0)) ** 2
        xs = (np.arange(score.shape[1]) - (x0 + hx - sx0)) ** 2
        equal = score >= best - min(max(SLIDE_DROP, 2.0 * (1.0 - best)), CTX_EQUAL)
        iy, ix = np.unravel_index(int(np.argmin(np.where(equal, ys[:, None] + xs[None, :], np.inf))), score.shape)
        # as good somewhere farther (they lie along an edge themselves): their motion that way is not known
        ey, ex = np.nonzero(equal)
        self._ctx_slides = bool(np.max((ey - iy) ** 2 + (ex - ix) ** 2) > CTX_SPREAD**2)
        fy = fx = 0.0
        if 0 < iy < score.shape[0] - 1:  # to a fraction of a pixel (a parabola through the peak)
            a, b, c = score[iy - 1, ix], score[iy, ix], score[iy + 1, ix]
            fy = float(min(0.5, max(-0.5, 0.5 * (a - c) / (a - 2 * b + c)))) if a - 2 * b + c < -1e-9 else 0.0
        if 0 < ix < score.shape[1] - 1:
            a, b, c = score[iy, ix - 1], score[iy, ix], score[iy, ix + 1]
            fx = float(min(0.5, max(-0.5, 0.5 * (a - c) / (a - 2 * b + c)))) if a - 2 * b + c < -1e-9 else 0.0
        return 2.0 * (sx0 + ix + fx - x0), 2.0 * (sy0 + iy + fy - y0)

    def _coast_on(self, x, y, w, h):
        """Hidden under the camera's window: the zone's middle goes on with its surroundings (or as it moved), at most
        COAST_MAX frames, then lost and searched for over the whole frame, never inside the window. Gone out of the
        frame meanwhile: lost (never held at the frame's edge)."""
        self._coast += 1
        gone = not (0.0 <= x <= w - 1.0 and 0.0 <= y <= h - 1.0)
        if self._coast > COAST_MAX or gone:
            self.lost = True
            self.outside = gone
            self._since_search = 0
            return self._shown
        self._weak = 0
        self._found = self._pos = (x, y)
        self._steady = SteadyPoint(x, y)
        self._shown = ((x + self._offset[0]) / w, (y + self._offset[1]) / h)
        return self._shown

    def update(self, frame, texture=None) -> tuple[float, float] | None:
        """A new gray frame (float, 0..255): the zone's middle now, fractions (or None before any aim). `texture`: the
        frame band-passed already (object_tracker.TargetTracker works it out once for both of its trackers)."""
        if texture is None:
            texture = _bandpass(np.asarray(frame, dtype=np.float32))
        self.moved = None
        try:
            return self._update(frame, texture)
        finally:
            self._prev = texture

    def _carry(self, x, y, w, h, frame=None):
        """The patch did not match close to where its surroundings put it (a smeared frame, a flash of the lamp): the
        zone goes on with its surroundings, the patch learns nothing; for long = lost — unless the surroundings were
        sure all along: then the target itself changed its look (the drone rolled or came closer, the replay bench
        2026-12-17: lost after CARRIED_MAX frames though the zone stood on it) and the patch takes its look there."""
        self._carried += 1
        self._rel = (self._rel[0] * REL_KEEP, self._rel[1] * REL_KEEP)
        near = self._near_look
        self._carried_sure = self._carried_sure + 1 if not self._ctx_slides and near is not None else 0
        if frame is not None and self._carried_sure >= RETAKE_AFTER:
            x, y = near  # the patch's own place (it agrees with its surroundings', to a fraction of a pixel)
            self._retake(frame, x, y)
            self._found = self._pos = (x, y)
            self._steady.pos = np.array([x, y], dtype=np.float64)
            self._shown = ((x + self._offset[0]) / w, (y + self._offset[1]) / h)
            return self._shown
        if self._carried > CARRIED_MAX:
            self.lost = True
            self._since_search = 0
            return self._shown
        self._found = self._pos = (x, y)
        self._steady.pos = np.array([x, y], dtype=np.float64)
        self._shown = ((x + self._offset[0]) / w, (y + self._offset[1]) / h)
        return self._shown

    def _retake(self, frame, x, y, first=True):
        """The patch's look (now and, with `first`, «at the click») taken anew at (x, y) of this frame."""
        patch = _patch_sub(frame, x, y)
        if float(patch.std()) < FLAT_TEXTURE:
            return
        self._templ = patch - patch.mean()
        if first:
            self._first = self._templ.copy()
        self._carried = self._carried_sure = 0
        self.retakes += 1

    def _update(self, raw, frame):
        if self._aim is not None:
            self._start(raw, frame)
            return self._shown
        if self._templ is None:
            return self._shown
        if frame.shape != self._shape:  # another camera or size: what was followed is gone
            self.lost = True
            self._shape = frame.shape
            self._pos = None
            self._prev = None
        h, w = frame.shape
        margin = PATCH / 2
        if self.lost:
            self._since_search += 1
            if self._since_search < FIND_EVERY:
                return self._shown
            self._since_search = 0
            x, y, score, changed = self._find_again(frame)
            self.score = score
            if score < FIND_AGAIN:
                return self._shown
            if changed:  # found bigger, smaller or turned: followed from here on as it looks now (its look at the
                # click is kept: were this match a wrong one, the clicked target can still be known again)
                self._retake(frame, x, y, first=False)
            self.lost, self.outside, self._weak, self._carried, self._tied = False, False, 0, 0, True
            self._pos = self._found = (x, y)
            self._vel = self._rel = (0.0, 0.0)
            self._steady = SteadyPoint(x, y)
            self._shown = ((x + self._offset[0]) / w, (y + self._offset[1]) / h)
            return self._shown
        px, py = self._found
        self._ctx_slides = True
        self._near_look = None
        moved = self._surroundings(frame, px, py, *self._vel) if self._tied else None
        self.moved = moved
        if moved is not None:
            # the target is where its surroundings went (plus its own motion against them): a jolt, a smeared frame or
            # a change of light moves them as it moves the target, and they are far bigger than the patch
            guess_x, guess_y = px + moved[0] + self._rel[0], py + moved[1] + self._rel[1]
        else:
            guess_x, guess_y = px + self._vel[0], py + self._vel[1]
        # Owner 2.1.13: «ціль не тримається за вікном зони». The window covers the ground with the zone's own picture,
        # so the patch matched worse (and slid, and slowed down) as soon as it TOUCHED the window, its middle still
        # outside: those weak frames counted as lost. While the patch overlaps the window nothing is matched: the
        # zone's middle goes on with its surroundings (or the motion from before it). Out again, the target is taken
        # back only on a sure match, else it coasts on.
        if self._in_mask(guess_x, guess_y, w, h, PATCH / 2 + 1):
            if moved is not None:
                # nothing to match here: the surroundings alone say where it is (never the motion from before: it
                # would carry the zone on across a scene that stands still)
                self._rel = (self._rel[0] * REL_KEEP, self._rel[1] * REL_KEEP)
                self._vel = (guess_x - px, guess_y - py)
            else:
                self._tied = False  # coasting on the motion so far only: no surroundings to trust after it
            return self._coast_on(guess_x, guess_y, w, h)
        if guess_x < margin or guess_y < margin or guess_x > w - margin or guess_y > h - margin:
            # the ground leaves the frame: the patch no longer fits, whatever matches at the edge is not it
            self.lost = self.outside = True
            self._since_search = 0
            return self._shown
        came_out = self._coast > 0
        by_first = False
        if moved is not None and not came_out:
            # close to where the surroundings put it, with its look now or at the click: only a sure match moves the
            # zone. Looked for a little wider than that (a long edge must show it is one: RIDGE), taken only that close.
            x, y, score, error, by_first = self._search_both(frame, guess_x, guess_y, RIDGE + 2)
            off = np.array([x - guess_x, y - guess_y])
            if error is not None:
                for u, k in error[1]:
                    if k == float("inf"):  # along a plain edge: any place on it is as close
                        u = np.asarray(u, dtype=np.float64)
                        off = off - float(off @ u) * u
            # the patch's own place where it still half matches right where its surroundings put it (the target
            # turned or grew: its look changed, its place did not): two ways agree on it
            self._near_look = (
                (x, y) if score >= RETAKE_SCORE and float(np.hypot(x - guess_x, y - guess_y)) <= RETAKE_NEAR else None
            )
            if float(np.hypot(*off)) > FINE_RADIUS and score < GOOD + DISTINCT:
                score = -1.0  # far from its surroundings and not clearly it: not the target
            if score < GOOD:
                score = min(score, WEAK - 1e-6)  # unsure where its surroundings are sure: they carry the zone
        else:
            x, y, score, error = self._search(frame, guess_x, guess_y, RADIUS * 2 if came_out else RADIUS)
            if score < WEAK and not came_out:  # a jolt: look wider once
                x2, y2, score2, error2 = self._search(frame, px, py, RADIUS * 2)
                if score2 > score:
                    x, y, score, error = x2, y2, score2, error2
        self.score = score
        if score >= WEAK and self._in_mask(x, y, w, h, PATCH / 2):
            score = -1.0  # (partly) inside the camera's zone window: the same ground enlarged, never the target itself
        if came_out:
            if score < GOOD:
                return self._coast_on(guess_x, guess_y, w, h)  # not sure yet: coasts on, looked for again next frame
            self._coast = 0
            self._steady = SteadyPoint(x, y)
            px, py = x - self._vel[0], y - self._vel[1]  # the motion from before the window goes on
        if x < margin + 0.5 or y < margin + 0.5 or x > w - margin - 0.5 or y > h - margin - 0.5:
            self.lost = self.outside = True  # the patch touches the frame's edge: the ground is leaving it
            self._since_search = 0
            return self._shown
        if score < WEAK:
            if moved is not None:
                self._vel = (guess_x - px, guess_y - py)
                return self._carry(guess_x, guess_y, w, h, frame)
            self._weak += 1
            self._tied = False
            if self._weak >= LOST_AFTER:
                self.lost = True
                self._since_search = 0
            return self._shown
        self._weak = 0
        self._carried = self._carried_sure = 0
        self._tied = True
        carried = (
            None
            if moved is None or came_out or self._ctx_slides
            else (moved[0] + self._rel[0], moved[1] + self._rel[1])
        )
        self._pos = self._steady.update(x, y, error, carried)
        anchored = score >= GOOD and (by_first or self._keeps_its_look(frame, x, y))
        if moved is not None and not came_out and anchored:
            own = np.array([self._pos[0] - px - moved[0], self._pos[1] - py - moved[1]])
            for u, k in error[1]:
                if k == float("inf"):  # along a plain edge its own motion is not known
                    u = np.asarray(u, dtype=np.float64)
                    own = own - float(own @ u) * u
            self._rel = (0.5 * own[0] + 0.5 * self._rel[0], 0.5 * own[1] + 0.5 * self._rel[1])
        else:  # not proven by its look at the click: what it showed of its own motion fades
            self._rel = (self._rel[0] * REL_KEEP, self._rel[1] * REL_KEEP)
        # the next search starts from where the zone stands, moved as it moves (never from a point slid along an edge)
        self._vel = (0.6 * (self._pos[0] - px) + 0.4 * self._vel[0], 0.6 * (self._pos[1] - py) + 0.4 * self._vel[1])
        self._found = self._pos
        if anchored:
            # the new look is taken to a fraction of a pixel: where it was found across an edge, where the zone
            # stands along it (only the way across is sure there): the patch never creeps along an edge
            (ux, uy), _ = error[1][0]
            if not self._steady.ridge:  # sure every way
                lx, ly = x, y
            else:
                across = (x - self._pos[0]) * ux + (y - self._pos[1]) * uy
                lx, ly = self._pos[0] + across * ux, self._pos[1] + across * uy
            patch = _patch_sub(frame, lx, ly)
            self._templ = (1 - LEARN) * self._templ + LEARN * (patch - patch.mean())
        self._shown = ((self._pos[0] + self._offset[0]) / w, (self._pos[1] + self._offset[1]) / h)
        return self._shown


class Places:
    """The target's place in each frame looked at, by the frame's time (s), for the frame on the screen (owner
    2026-12-17: «картинка в області зуму ривчата»: the zoom window took the newest place found, of a frame not yet on
    the screen, so its picture jumped by the drone's shake of one frame).

    `at(t)`: the place found in that very frame; a frame the tracker skipped: between the places of its neighbours;
    a frame not looked at yet (the tracker still at it): where the places before it go, at most AHEAD_S on, never
    further (a turn the tracker has not seen is not guessed)."""

    AHEAD_S = 0.05
    TOLERANCE_S = 0.0005

    def __init__(self, keep: int = KEEP):
        self._keep = keep
        self._items: list[tuple[float, tuple[float, float], bool]] = []  # by time

    def clear(self):
        self._items.clear()

    def has(self, t: float) -> bool:
        return any(abs(t - when) <= self.TOLERANCE_S for when, _, _ in self._items)

    def add(self, t: float, pos, lost: bool = False):
        if pos is None:
            return
        item = (float(t), (float(pos[0]), float(pos[1])), bool(lost))
        items = self._items
        i = len(items)
        while i > 0 and items[i - 1][0] > item[0]:
            i -= 1
        if i > 0 and abs(items[i - 1][0] - item[0]) <= self.TOLERANCE_S:
            items[i - 1] = item
        else:
            items.insert(i, item)
        del items[: max(0, len(items) - self._keep)]

    def newest(self):
        return self._items[-1] if self._items else None

    def at(self, t: float):
        """(place (fractions), lost) for the frame of time t, or None before any place."""
        items = self._items
        if not items:
            return None
        for when, pos, lost in reversed(items):
            if abs(when - t) <= self.TOLERANCE_S:
                return pos, lost
        if t < items[0][0]:
            return items[0][1], items[0][2]
        after = next((k for k, it in enumerate(items) if it[0] > t), None)
        if after is not None:  # skipped by the tracker: between its neighbours
            (t0, p0, l0), (t1, p1, _) = items[after - 1], items[after]
            if l0:
                return p0, l0
            k = (t - t0) / max(t1 - t0, 1e-9)
            return (p0[0] + (p1[0] - p0[0]) * k, p0[1] + (p1[1] - p0[1]) * k), l0
        t1, p1, l1 = items[-1]
        if l1 or len(items) < 2:
            return p1, l1
        t0, p0, l0 = items[-2]
        if l0 or t1 - t0 <= 0 or t1 - t0 > 0.1:
            return p1, l1
        ahead = min(t - t1, self.AHEAD_S)
        k = ahead / (t1 - t0)
        return (p1[0] + (p1[0] - p0[0]) * k, p1[1] + (p1[1] - p0[1]) * k), l1


class Before:
    """The working frames of the last moments of one video, the newest last: what the station saw BEFORE the pilot
    clicked (object_tracker: who moved around the click's place is known at the click, not two dozen frames after).
    It holds only frames that follow each other in the same picture: after a pause, time going back or jumping, a
    working picture of another shape (another aspect) what was seen before is forgotten — it is not this picture's
    history. The frame's own SIZE is not in it: the working picture is WORK_WIDTH wide whatever the stream's size, so
    another preset (and «Авто» changing it in flight) leaves the history as it is."""

    def __init__(self, keep: int = BEFORE_KEEP):
        self._keep = keep
        self.clear()

    def clear(self):
        self._frames = []
        self._at = self._when = None

    def __len__(self):
        return len(self._frames)

    def stale(self, at) -> bool:
        """Its last frame came so long before `at` (s, monotonic) that the next one would begin it anew."""
        return self._at is not None and at is not None and not 0 <= at - self._at <= BEFORE_GAP_S

    def add(self, gray, at=None, when=None):
        """`at`: when the frame came (s, monotonic); `when`: its own time in the video (µs), if it has one."""
        gap = self.stale(at)
        if when is not None and self._when is not None and not 0 < when - self._when <= BEFORE_GAP_S * 1e6:
            gap = True
        if gap or (self._frames and self._frames[-1].shape != gray.shape):
            self._frames = []
        self._at, self._when = at, when
        self._frames.append(gray)
        del self._frames[: -self._keep]

    def until(self, gray):
        """The frames right before `gray` (the very array given to add), the oldest first; none when it is not here."""
        for i in range(len(self._frames) - 1, -1, -1):
            if self._frames[i] is gray:
                return self._frames[:i]
        return []


class Histories:
    """A Before for every source of frames (a player: the main camera, «Камера 2»): each one's own last moments, kept
    while its frames go to the screen whether or not anything is followed on it. Changing the camera that is followed
    does not touch the other one's; a source that gave no frame for BEFORE_GAP_S is forgotten (its history would
    begin anew with its next frame anyway)."""

    def __init__(self, keep: int = BEFORE_KEEP):
        self._keep = keep
        self._rings = {}  # id(source) → (the source itself, weakly where it can be; its Before)

    def __len__(self):
        return len(self._rings)

    def clear(self):
        self._rings = {}

    def _ring(self, source):
        got = self._rings.get(id(source))
        if got is not None and (got[0]() if isinstance(got[0], weakref.ref) else got[0]) is source:
            return got[1]
        try:
            held = None if source is None else weakref.ref(source)
        except TypeError:
            held = source
        ring = Before(self._keep)
        self._rings[id(source)] = (held, ring)
        return ring

    def add(self, source, gray, at=None, when=None):
        self._ring(source).add(gray, at, when)
        if len(self._rings) > 1:
            for key in [k for k, (_, ring) in self._rings.items() if k != id(source) and ring.stale(at)]:
                del self._rings[key]

    def of(self, source):
        """The frames kept of this source, the oldest first."""
        got = self._rings.get(id(source))
        return list(got[1]._frames) if got is not None else []

    def until(self, gray):
        """Before.until, in the history the frame is in."""
        for _, ring in self._rings.values():
            got = ring.until(gray)
            if got:
                return got
        return []


LUMA_FORMATS = ("yuv420p", "yuvj420p", "nv12", "yuv422p", "yuvj422p", "yuv444p", "yuvj444p", "gray", "nv21")


def luma_of(frame):
    """A decoded PyAV frame's own luma (uint8, full size; its Y plane as it is, no copy), for the zoom window's
    steadying; another pixel format is made gray by FFmpeg."""
    if not frame.width or not frame.height:
        return None
    if frame.format.name not in LUMA_FORMATS:
        frame = frame.reformat(format="gray")
    plane = frame.planes[0]
    rows = np.frombuffer(memoryview(plane), dtype=np.uint8)
    rows = rows[: plane.line_size * frame.height].reshape(frame.height, plane.line_size)
    return rows[:, : frame.width]


def gray_of(frame):
    """A decoded PyAV frame as a small gray picture (float32, WORK_WIDTH wide), scaled by FFmpeg."""
    if not frame.width or not frame.height:
        return None
    height = max(PATCH + 2, int(round(frame.height * WORK_WIDTH / frame.width)))
    small = frame.reformat(width=WORK_WIDTH, height=height, format="gray")
    plane = small.planes[0]
    rows = np.frombuffer(memoryview(plane), dtype=np.uint8)
    rows = rows[: plane.line_size * height].reshape(height, plane.line_size)
    return rows[:, :WORK_WIDTH].astype(np.float32)


class ZoneTrackerRuntime(QObject):
    """The tracker for QML (`zoneTracker`): the zone's middle while it follows the ground, and whether it lost it."""

    changed = Signal()
    shownChanged = Signal()
    zoomChanged = Signal()
    _moved = Signal()
    _displayed = Signal("qint64")

    def __init__(self, parent=None):
        super().__init__(parent)
        # What follows the click: the ground there, or the object itself once it moves against the ground
        # (object_tracker.TargetTracker, «Супровід об'єкта»: the station decides by itself).
        from object_tracker import TargetTracker

        self._tracker = TargetTracker()
        self._lock = threading.Lock()
        self._wake = threading.Event()
        self._frame = None  # the newest gray frame waiting for the tracker
        # the last working frames of every source, also while nothing is followed: read at a click
        self._before = Histories()
        self._active = False
        self._aim = None
        self._state = {"x": 0.5, "y": 0.5, "following": False, "lost": False, "outside": False, "size": 0.0}
        self._published = dict(self._state)
        self._places = OrderedDict()  # frame time (µs) → the zone's state found in that frame, newest last
        self._showing = None  # the frame time the zone window shows, waiting for its place
        self._synced_at = -1.0  # when the zone window last said which frame it shows
        self._shown = {"valid": False, "x": 0.0, "y": 0.0, "w": 0.0, "h": 0.0}
        self._thread = None
        self._stop = False
        # 2.1.1 drone tests: the GUI thread reset the tracker while its thread was inside a frame (float * None) and
        # the zone never followed again. Only the tracker's own thread touches the tracker; a close or a new aim is
        # a request it takes before its next frame, and a frame begun before it is thrown away (`_generation`).
        self._reset = False
        self._generation = 0
        self._errors = set()  # kinds of error already written to the crash reports (each once)
        self._failed = 0  # frames in a row the tracker could not take
        self._book = Places()  # the places by the frames' times: the frame on the screen's own, or foreseen
        self._seen_at = -1e9  # the tracked player's last frame (whether the station can follow a target itself)
        # the zoom window held still (zoom_steady): its cut's size (fractions; 0 = closed), the cut of each frame, the
        # frames on the screen waiting for their cut, its video outputs
        self._steady = zoom_steady.ZoomSteady()
        self._cut = (0.0, 0.0)
        self._poses = OrderedDict()  # frame time (µs) → the zoom window's cut in that frame
        self._screen_frames = OrderedDict()  # frame time (µs) → the QVideoFrame on the screen
        self._zoom_wait = None  # the frame on the screen whose cut is still being worked out
        self._zoom_outputs = []
        self._zoom_pose = {"valid": False}
        self._zoom_steady = False
        self._zoom_at = -1e9
        self._zoom_check = QTimer(self)
        self._zoom_check.setInterval(250)
        self._zoom_check.timeout.connect(self._zoom_stale)
        self._moved.connect(self._publish)
        self._displayed.connect(self.showFrame)

    # --- from the decoder thread -----------------------------------------------------------------------
    def offer(self, frame, source=None, tracked=True):
        """A decoded frame going to the screen (any thread). Its small gray picture is kept for a moment either way
        (Histories: a click reads what moved around it just before), each source's apart: `source` is whose frame it
        is (the player). `tracked`: it is the followed camera's — only those are followed, and only while a target
        is held."""
        now = time.monotonic()
        if tracked:
            self._seen_at = now
        if not AVAILABLE:
            return
        try:
            gray = gray_of(frame)
        except Exception:  # noqa: BLE001 - a frame FFmpeg cannot scale: the next one will do
            return
        if gray is None:
            return
        when = int(frame.time * 1_000_000) if frame.time is not None else None  # as the shown QVideoFrame's startTime
        if not (tracked and self._active):
            with self._lock:
                self._before.add(source, gray, now, when)
            return
        # the frame's own pixels: a small object is followed there (a 9-px person is 2 px of the working picture), and
        # the zoom window is held still on them. Free for the usual formats (the Y plane as it is); another format
        # would be converted here, on the decoder's thread: only for the open zoom window, as before
        luma = None
        if frame.format.name in LUMA_FORMATS or (self._cut[0] > 0 and when is not None):
            try:
                luma = luma_of(frame)
            except Exception:  # noqa: BLE001 - the working picture alone; the zoom window then cuts the video itself
                luma = None
        with self._lock:
            self._before.add(source, gray, now, when)
            self._frame = (gray, when, luma)
        self._wake.set()

    def can_track(self) -> bool:
        """The station can follow a target itself: numpy is here and the big view's frames reach it (owner 2026-12-17,
        «Б»: the station leads, the camera's own tracker only where it cannot)."""
        return AVAILABLE and time.monotonic() - self._seen_at < FRAMES_STALE_S

    def offer_gray(self, gray, when=None, luma=None, source=None, tracked=True):
        """The tests: a gray frame straight in (its time in µs, as the shown frame's startTime; `luma`: the frame's own
        full-size luma for the zoom window; `source`, `tracked`: as in offer)."""
        now = time.monotonic()
        if tracked:
            self._seen_at = now
        if not AVAILABLE:
            return
        gray = gray.astype(np.float32)
        with self._lock:
            self._before.add(source, gray, now, when)
            if self._active and tracked:
                self._frame = (gray, when, luma)
        if self._active and tracked:
            self._wake.set()

    # --- the tracker's own thread --------------------------------------------------------------------
    def _run(self):
        last_when = None
        aimed = False  # the next frame is the first one after an aim: it reads the frames before it
        while not self._stop:
            self._wake.wait(0.5)
            self._wake.clear()
            with self._lock:
                frame, self._frame = self._frame, None
                aim, self._aim = self._aim, None
                reset, self._reset = self._reset, False
                generation = self._generation
                aimed = aimed or aim is not None
                before = self._before.until(frame[0]) if aimed and frame is not None else None
            if reset:
                self._tracker.reset()
                self._steady.reset()
            if aim is not None:
                self._tracker.aim(*aim)
                self._steady.aim()
                last_when = None
            if frame is None or self._stop:
                continue
            frame, when, luma = frame
            aimed = False
            pos = self._take(frame, luma, before)
            if pos is None:
                continue
            pose = None
            cut = self._cut
            if luma is not None and cut[0] > 0 and when is not None:
                dt = (when - last_when) / 1e6 if last_when is not None and when is not None else None
                last_when = when
                pose = self._steady_pose(luma, pos, cut, dt)
            state = {
                "x": float(pos[0]),
                "y": float(pos[1]),
                "following": self._tracker.following,
                "lost": self._tracker.lost,
                "outside": self._tracker.lost and self._tracker.outside,
                "size": float(self._tracker.size),
            }
            with self._lock:
                if generation != self._generation:  # closed or aimed anew while this frame was looked at
                    continue
                self._state = state
                if when is not None:
                    self._places[when] = state
                    self._places.move_to_end(when)
                    while len(self._places) > KEEP:
                        self._places.popitem(last=False)
                    self._book.add(when / 1e6, pos, self._tracker.lost)
                    if pose is not None:
                        self._poses[when] = {**pose, "frameW": luma.shape[1], "frameH": luma.shape[0]}
                        self._poses.move_to_end(when)
                        while len(self._poses) > KEEP:
                            self._poses.popitem(last=False)
            self._moved.emit()

    def _steady_pose(self, luma, pos, cut, dt):
        """The zoom window's held-still cut in this frame (zoom_steady), None when it cannot be worked out (the window
        then cuts the main video itself, as before)."""
        lost = self._tracker.lost
        try:
            return self._steady.update(luma, pos, lost, lost and self._tracker.outside, cut, dt)
        except Exception as exc:  # noqa: BLE001 - only the zoom window's steadying: the tracking goes on
            key = ("steady", type(exc).__name__, str(exc))
            if key not in self._errors:
                self._errors.add(key)
                sys.excepthook(type(exc), exc, exc.__traceback__)
            self._steady.reset()
            return None

    def _take(self, frame, luma=None, before=None):
        """One frame into the tracker (with its own full-size luma, when there is one): a frame it cannot take is skipped (written to the crash reports once per kind
        of error), the thread and the zone go on; after several in a row it starts anew where the zone stands."""
        try:
            pos = self._tracker.update(frame, luma, before)
        except Exception as exc:  # noqa: BLE001 - one bad frame must never stop the zone for the whole session
            key = (type(exc).__name__, str(exc))
            if key not in self._errors:
                self._errors.add(key)
                sys.excepthook(type(exc), exc, exc.__traceback__)
            self._failed += 1
            if self._failed >= RESTART_AFTER:
                self._failed = 0
                shown = self._tracker.position
                self._tracker.reset()
                if shown is not None:
                    self._tracker.aim(*shown)
            return None
        self._failed = 0
        return pos

    def _ensure_thread(self):
        if self._thread is None or not self._thread.is_alive():
            self._stop = False
            self._thread = threading.Thread(target=self._run, name="zone-tracker", daemon=True)
            self._thread.start()

    # --- on the GUI thread ----------------------------------------------------------------------------------
    def _publish(self):
        """A place was found. The zone window follows its own frames: only the place of the frame it shows."""
        if self._zoom_wait is not None:
            self._zoom_show(self._zoom_wait)
        if time.monotonic() - self._synced_at < SYNCED_S:
            if self._showing is not None:
                self._show_place(self._showing)
            return
        with self._lock:
            state = dict(self._state)
        self._tell(state)

    def _tell(self, state):
        if state != self._published:
            self._published = state
            self.changed.emit()

    def _show_place(self, when) -> bool:
        """The zone takes the place found in the frame `when`; a frame the tracker skipped: between its neighbours'.
        False when the tracker has not got to it yet: meanwhile the place goes on as the places before it moved
        (Places.at, owner 2026-12-17 «картинка в області зуму ривчата»: the window never waits, never lags the main
        video) and the frame's own place is taken when found, if it is still on the screen."""
        with self._lock:
            state = self._places.get(when)
            exact = state is not None
            if state is None and self._places:
                newest = next(reversed(self._places.values()))
                got = self._book.at(when / 1e6)
                if got is not None and not newest["lost"]:
                    state = {**newest, "x": got[0][0], "y": got[0][1]}
                    exact = any(t > when for t in self._places)  # skipped: the tracker took a newer one
                else:
                    state = dict(newest)
        if state is None:
            return False
        if exact:
            self._showing = None
        self._tell(dict(state))
        return exact

    def displayed(self, when, frame=None):
        """The tracked player puts the frame of this startTime (µs) on the screen (any thread, just before the frame
        goes into the video output): the zoom window and the frame on the video take that frame's place; `frame` (the
        QVideoFrame itself) is shown in the held-still zoom window with its own cut."""
        if self._active and when is not None:
            if frame is not None and self._cut[0] > 0:
                with self._lock:
                    self._screen_frames[int(when)] = frame
                    while len(self._screen_frames) > ZOOM_KEEP:
                        self._screen_frames.popitem(last=False)
            self._displayed.emit(int(when))

    @Slot("qint64")
    def showFrame(self, when):
        """The main video's frame with this startTime (µs) is on the screen: its place now, or when found."""
        when = int(when)
        if when < 0:  # a frame without its time: the newest place, as before
            return
        self._synced_at = time.monotonic()
        if not self._show_place(when):
            self._showing = when
        self._zoom_show(when)

    # --- the zoom window held still (zoom_steady), on the GUI thread ----------------------------------------------
    def _zoom_show(self, when):
        """The frame `when` is on the screen: the zoom window shows it with its own cut, both in this one step (the
        scene takes them together). Its cut not worked out yet: when it is (_publish); the tracker skipped this
        frame (a newer one has its cut): the window keeps its last frame."""
        with self._lock:
            pose = self._poses.get(when)
            frame = self._screen_frames.get(when)
            newer = any(t > when for t in self._poses)
        if pose is None or frame is None:
            self._zoom_wait = when if (frame is not None and not newer and self._cut[0] > 0) else None
            return
        self._zoom_wait = None
        pose = {**pose, "valid": True}
        if pose.get("frozen") and self._zoom_pose.get("valid"):
            # the target left the picture: the window keeps its last picture and cut, dimmed
            pose = {**self._zoom_pose, "frozen": True, "spotX": pose["spotX"], "spotY": pose["spotY"]}
        self._zoom_pose = pose
        self.zoomChanged.emit()  # the window's cut first (its bindings now), then its picture: one step for the scene
        if not pose.get("frozen"):
            for output in list(self._zoom_outputs):
                sink = self._sink_of(output)
                if sink is None:
                    continue
                try:
                    sink.setVideoFrame(frame)
                except RuntimeError:  # the window was closed meanwhile
                    self._zoom_outputs.remove(output)
        self._zoom_at = time.monotonic()
        self._set_zoom_steady(True)

    def _set_zoom_steady(self, value):
        value = bool(value)
        if value != self._zoom_steady:
            self._zoom_steady = value
            if value:
                self._zoom_check.start()
            else:
                self._zoom_check.stop()
                self._zoom_pose = {"valid": False}
            self.zoomChanged.emit()

    def _zoom_stale(self):
        if time.monotonic() - self._zoom_at > ZOOM_STALE_S:
            self._set_zoom_steady(False)

    def _zoom_forget(self):
        with self._lock:
            self._poses.clear()
            self._screen_frames.clear()
        self._zoom_wait = None
        self._set_zoom_steady(False)

    @staticmethod
    def _sink_of(output):
        from PySide6.QtMultimedia import QVideoSink

        if isinstance(output, QVideoSink):
            return output
        try:
            sink = output.property("videoSink")
        except RuntimeError:
            return None
        return sink if isinstance(sink, QVideoSink) else None

    @Slot(QObject)
    def addZoomOutput(self, output):
        """The zoom window's own video output (TargetZoom): gets the frame on the screen with its held-still cut."""
        if output is not None and output not in self._zoom_outputs:
            self._zoom_outputs.append(output)

    @Slot(QObject)
    def removeZoomOutput(self, output):
        if output in self._zoom_outputs:
            self._zoom_outputs.remove(output)

    @Slot(float, float)
    def setZoomCut(self, w, h):
        """The zoom window's cut: its width and height, fractions of the frame's (0 = no window: nothing steadied)."""
        cut = (max(0.0, min(1.0, float(w))), max(0.0, min(1.0, float(h))))
        if cut[0] <= 0 or cut[1] <= 0:
            cut = (0.0, 0.0)
        if cut != self._cut:
            self._cut = cut
            if not cut[0]:
                self._zoom_forget()

    @Property(bool, notify=zoomChanged)
    def zoomSteady(self):
        """The zoom window gets held-still frames (else it cuts the main video itself, as before)."""
        return self._zoom_steady

    @Property("QVariantMap", notify=zoomChanged)
    def zoomPose(self):
        """The held-still cut of the frame in the zoom window: its middle (x, y: fractions of the frame), turn (angle,
        rad), scale, where the target is in the window (spotX, spotY: fractions), frozen (the target left the
        picture: the last picture stays), the frame's size (frameW, frameH px); valid."""
        return self._zoom_pose

    def aim(self, fx: float, fy: float):
        """The pilot right-clicked (fractions of the main video's frame): follow the ground there."""
        with self._lock:
            self._aim = (float(fx), float(fy))
            self._generation += 1
            self._frame = None
            self._places.clear()  # places of the old aim never come back
            self._book.clear()
            self._state = {
                "x": float(fx),
                "y": float(fy),
                "following": False,
                "lost": False,
                "outside": False,
                "size": 0.0,
            }
        self._showing = None
        self._synced_at = -1.0
        self._published = dict(self._state)
        self._zoom_forget()
        self.changed.emit()
        self._wake.set()

    def set_active(self, active: bool, fx: float = 0.5, fy: float = 0.5):
        """The zone window opened (start at its saved middle) or closed (nothing is tracked)."""
        active = bool(active)
        if active == self._active:
            return
        self._active = active
        if active:
            if AVAILABLE:
                self._ensure_thread()
            self.aim(fx, fy)
        else:
            with self._lock:
                self._frame = None
                self._aim = None
                self._reset = True  # done by the tracker's own thread, never under it
                self._generation += 1
                self._places.clear()
                self._book.clear()
                self._state = {**self._state, "following": False, "lost": False, "outside": False}
            self._zoom_forget()
            self._wake.set()
            self._published = dict(self._state)
            self.changed.emit()

    def shutdown(self):
        self._stop = True
        self._wake.set()

    @Property(float, notify=changed)
    def x(self):
        return self._published["x"]

    @Property(float, notify=changed)
    def y(self):
        return self._published["y"]

    @Property(bool, notify=changed)
    def following(self):
        """The zone follows the ground now (its middle is x, y)."""
        return bool(self._published["following"] and not self._published["lost"])

    @Property(bool, notify=changed)
    def lost(self):
        """The followed ground is out of sight: the zone stands on the last good spot."""
        return bool(self._published["lost"])

    @Property(bool, notify=changed)
    def outside(self):
        """Lost because the target left the frame (not lost inside it)."""
        return bool(self._published["lost"] and self._published.get("outside"))

    @Property(bool, notify=changed)
    def searchable(self):
        """There is a look of the target to look for (a click on plain ground has none): a lost one is searched."""
        return bool(self._published["following"])

    @Property(float, notify=changed)
    def size(self):
        """The target's size at the click, a fraction of the frame's width (0 = not known)."""
        return float(self._published.get("size", 0.0))

    @Property("QVariantMap", notify=shownChanged)
    def shown(self):
        """The part of the main video's frame the zone window shows now (fractions: x, y, w, h; valid), as the zone
        window itself placed it: the corner marks on the main video lie exactly on it (owner, 2026-12-07)."""
        return self._shown

    @Slot(float, float, float, float)
    def setShown(self, x, y, w, h):
        shown = {"valid": w > 0 and h > 0, "x": float(x), "y": float(y), "w": float(w), "h": float(h)}
        if shown != self._shown:
            self._shown = shown
            self.shownChanged.emit()

    @Slot()
    def clearShown(self):
        if self._shown["valid"]:
            self._shown = {**self._shown, "valid": False}
            self.shownChanged.emit()


_runtime: ZoneTrackerRuntime | None = None


def install(runtime: ZoneTrackerRuntime | None):
    """The station's one tracker, fed by the main video's decoder."""
    global _runtime
    _runtime = runtime


def offer(frame, source=None, tracked=True):
    runtime = _runtime
    if runtime is not None:
        runtime.offer(frame, source, tracked)


def displayed(when, frame=None):
    """The tracked player puts the frame of this startTime (µs) on the screen (its pacing or GUI thread); `frame`: that
    QVideoFrame (for the held-still zoom window)."""
    runtime = _runtime
    if runtime is not None:
        runtime.displayed(when, frame)
