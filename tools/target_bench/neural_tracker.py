"""A learned tracker for «Захват цілі», tried on the replay bench (owner 2026-12-17, option «В»). NOT in the station.

VitTrack (OpenCV model zoo, Apache-2.0, 0.7 MB) through ONNX Runtime (DirectML on any DirectX 12 graphics card, else
the processor): ~3 ms a frame on this PC's RTX 3050 and ~3.6 ms on its processor. Measured on the bench (README_UA.md):
alone its place trembles by pixels every frame and on a busy picture it went over to another thing; as the template's
helper only where the template lost the target, it brought nothing more once zone_tracker took the target's new look
when it rolled / came closer (RETAKE_AFTER). So the station ships without it (~25 MB of onnxruntime saved); it stays
here to be measured again on the owner's flight recordings (option «А»).

Get the model: models/vittrack.onnx from
https://github.com/opencv/opencv_zoo/raw/main/models/object_tracking_vittrack/object_tracking_vittrack_2023sep.onnx
and `pip install onnxruntime-directml` (Windows) or `onnxruntime`.
"""

from __future__ import annotations

import os
import time
from pathlib import Path

try:
    import numpy as np
except Exception:  # noqa: BLE001 - the station starts without numpy too (the capture then stands still)
    np = None

TEMPLATE = 128  # the model's look at the target (px)
SEARCH = 256  # the square it looks in (px)
GRID = 16  # its answer: a GRID×GRID map of confidences over the search square
TEMPLATE_FACTOR = 2.0  # the look at the click: this many boxes wide
SEARCH_FACTOR = 4.0  # where it looks: this many boxes wide
MEAN = (0.485, 0.456, 0.406)
STD = (0.229, 0.224, 0.225)
SURE = 0.35  # an answer at least this confident moves the target
WINDOW = 0.25  # how much a place far from where it should be is held back (a cosine window over the map)
SCALE_GAIN = 0.15  # how much of a new size of the box is taken in a frame
SCALE_MIN, SCALE_MAX = 0.4, 3.0  # the box's size against the one at the click
SLOW_S = 0.012  # one answer slower than this (median of the first ones): too slow for the video, not used
PROBE_RUNS = 6


def model_path() -> Path:
    return Path(__file__).resolve().parent / "models" / "vittrack.onnx"


def _session(providers=None):
    """An ONNX Runtime session of the model on the best device here: (session, device name) or (None, why not)."""
    if np is None:
        return None, "numpy"
    if os.environ.get("FPV_NO_NEURAL_TRACKER"):
        return None, "off"
    path = model_path()
    if not path.is_file():
        return None, "no model"
    try:
        import onnxruntime as ort
    except Exception:  # noqa: BLE001 - not installed / a broken DLL: the template tracker alone
        return None, "no onnxruntime"
    available = ort.get_available_providers()
    wanted = providers or [p for p in ("DmlExecutionProvider", "CPUExecutionProvider") if p in available]
    options = ort.SessionOptions()
    options.log_severity_level = 3
    options.intra_op_num_threads = 2  # the decoder and the screen keep the other cores
    for provider in list(wanted):
        try:
            session = ort.InferenceSession(str(path), sess_options=options, providers=[provider])
            return session, "gpu" if provider == "DmlExecutionProvider" else "cpu"
        except Exception:  # noqa: BLE001 - this device refused the model: the next one
            continue
    return None, "no device"


_MATS: dict = {}


def _matrix(n: int, size: int):
    """The (size, n) matrix that resamples n pixels to size (a triangle filter as wide as a source pixel or an output
    one, whichever is wider: bilinear enlarging, area-like shrinking without aliasing)."""
    key = (n, size)
    m = _MATS.get(key)
    if m is None:
        scale = n / size
        width = max(1.0, scale)
        centres = (np.arange(size) + 0.5) * scale - 0.5
        d = np.abs(np.arange(n)[None, :] - centres[:, None]) / width
        m = np.maximum(0.0, 1.0 - d).astype(np.float32)
        m /= np.maximum(m.sum(1, keepdims=True), 1e-6)
        if len(_MATS) > 64:
            _MATS.clear()
        _MATS[key] = m
    return m


def crop(frame, cx: float, cy: float, side: float, size: int):
    """The side×side square of an RGB frame around (cx, cy) (outside the frame: its mean colour) as the model's input:
    (1, 3, size, size), normalised."""
    h, w = frame.shape[:2]
    s = max(4, int(round(side)))
    x0, y0 = int(round(cx - s / 2)), int(round(cy - s / 2))
    xa, ya, xb, yb = max(0, x0), max(0, y0), min(w, x0 + s), min(h, y0 + s)
    if xa >= xb or ya >= yb:
        part = np.full((s, s, 3), 114, dtype=np.uint8)
    else:
        part = frame[ya:yb, xa:xb]
        if (xa, ya, xb, yb) != (x0, y0, x0 + s, y0 + s):
            padded = np.empty((s, s, 3), dtype=frame.dtype)
            padded[:] = part.reshape(-1, 3).mean(0).astype(frame.dtype)
            padded[ya - y0 : yb - y0, xa - x0 : xb - x0] = part
            part = padded
    ry, rx = _matrix(s, size), _matrix(s, size)
    planes = np.ascontiguousarray(part.transpose(2, 0, 1), dtype=np.float32)  # (3, s, s)
    out = ry @ planes @ rx.T  # (3, size, size)
    mean = np.asarray(MEAN, np.float32)[:, None, None] * 255.0
    std = np.asarray(STD, np.float32)[:, None, None] * 255.0
    return ((out - mean) / std)[None]


_HANN = None


def _window():
    global _HANN
    if _HANN is None:
        h = np.hanning(GRID + 2)[1:-1]
        _HANN = np.outer(h, h).astype(np.float32)
    return _HANN


class NeuralTracker:
    """One target: `start` at the click, then `track` every frame (RGB uint8, any size; positions in its pixels)."""

    def __init__(self, session):
        self._session = session
        self._template = None
        self.box = 0.0  # the target's box side now (px)
        self._box0 = 0.0
        self.score = 0.0

    def start(self, frame, cx: float, cy: float, box: float):
        self._box0 = self.box = float(box)
        self._template = crop(frame, cx, cy, box * TEMPLATE_FACTOR, TEMPLATE)

    def track(self, frame, cx: float, cy: float):
        """Where the target is near (cx, cy): (x, y, score); score < SURE = not found sure enough here."""
        side = self.box * SEARCH_FACTOR
        search = crop(frame, cx, cy, side, SEARCH)
        conf, size, offset = self._session.run(None, {"template": self._template, "search": search})
        conf = conf.reshape(GRID, GRID)
        pick = conf * (1 - WINDOW) + _window() * WINDOW * conf.max()
        iy, ix = np.unravel_index(int(np.argmax(pick)), conf.shape)
        score = float(conf[iy, ix])
        self.score = score
        fx = (ix + float(offset[0, 0, iy, ix])) / GRID
        fy = (iy + float(offset[0, 1, iy, ix])) / GRID
        x, y = cx + (fx - 0.5) * side, cy + (fy - 0.5) * side
        if score >= SURE:
            bw, bh = float(size[0, 0, iy, ix]) * side, float(size[0, 1, iy, ix]) * side
            new = max(1.0, (bw * bh) ** 0.5)
            box = self.box + SCALE_GAIN * (new - self.box)
            self.box = min(max(box, self._box0 * SCALE_MIN), self._box0 * SCALE_MAX)
        return x, y, score

    def search_wide(self, frame, cx: float, cy: float, factor: float = 2.0):
        """A lost target looked for in a square `factor` times the usual (the model at the same input size)."""
        box = self.box
        self.box = box * factor
        try:
            x, y, score = self.track(frame, cx, cy)
        finally:
            self.box = box
        return x, y, score


class Probe:
    """Whether the learned tracker is usable on this PC: loaded once, timed on the first answers."""

    def __init__(self):
        self.session = None
        self.device = ""
        self.why = ""
        self.ms = 0.0
        self.done = False

    def run(self, providers=None) -> bool:
        if self.done:
            return self.session is not None
        self.done = True
        session, device = _session(providers)
        if session is None:
            self.why = device
            return False
        tracker = NeuralTracker(session)
        rng = np.random.default_rng(1)
        frame = rng.integers(0, 255, (360, 640, 3), dtype=np.uint8)
        try:
            tracker.start(frame, 320, 180, 40)
            times = []
            for _ in range(PROBE_RUNS):
                t0 = time.perf_counter()
                tracker.track(frame, 322, 181)
                times.append(time.perf_counter() - t0)
        except Exception as exc:  # noqa: BLE001 - a device that fails the model: the template tracker alone
            self.why = type(exc).__name__
            return False
        self.ms = float(np.median(times[2:])) * 1000
        if self.ms / 1000 > SLOW_S:
            self.why = f"slow {self.ms:.1f} ms"
            return False
        self.session, self.device = session, device
        return True


BOX_FRACTION = 0.07  # the target's box at the click: this part of the frame's width (a size known from the picture
BOX_MIN, BOX_MAX = 0.04, 0.14  # at the click, zone_tracker.target_size, is kept within these)
LOST_AFTER = 6  # unsure answers in a row before the target counts as lost (meanwhile it goes on as it moved)
FIND_AGAIN = 0.5  # a lost target is back where the model is at least this sure
WIDE = (2.0, 3.0)  # a lost target is looked for in squares this many times the usual, in turn
EDGE = 0.01  # the target's middle this close to the frame's edge (fraction): it is leaving the frame
FLAT = 4.0  # the clicked spot varies less than this (0..255): nothing there to follow


class NeuralZoneTracker:
    """The capture's target with the learned tracker, as zone_tracker.ZoneTracker (the runtime drives either one).

    Frames are RGB uint8 (the runtime's `rgb_of`). Positions are fractions of the frame."""

    rgb = True

    def __init__(self, session):
        self._net = NeuralTracker(session)
        self.mask = None  # the camera's own window (none any more): kept for the runtime's interface
        self.reset()

    def reset(self):
        self._aim = None
        self._pos = None  # px
        self._vel = (0.0, 0.0)
        self._shown = None
        self._weak = 0
        self._wide = 0
        self._shape = None
        self._following = False
        self.lost = False
        self.outside = False
        self.score = 0.0
        self.size = 0.0

    def aim(self, fx: float, fy: float):
        self.reset()
        self._aim = (min(max(fx, 0.0), 1.0), min(max(fy, 0.0), 1.0))

    @property
    def following(self) -> bool:
        return self._following

    @property
    def position(self):
        return self._shown

    def _start(self, frame):
        fx, fy = self._aim
        self._aim = None
        h, w = frame.shape[:2]
        x, y = fx * w, fy * h
        self._shown = (fx, fy)
        self._shape = frame.shape
        r = max(4, int(w * 0.02))
        spot = frame[max(0, int(y) - r) : int(y) + r, max(0, int(x) - r) : int(x) + r]
        if spot.size == 0 or float(spot.mean(2).std()) < FLAT:  # sky, water, a plain field: nothing to follow
            self.lost = True
            return
        size = 0.0
        try:
            import zone_tracker

            gray = frame.mean(2)
            k = gray.shape[1] / zone_tracker.WORK_WIDTH
            small = gray[:: max(1, int(round(k))), :: max(1, int(round(k)))]
            size = zone_tracker.target_size(small, fx * small.shape[1], fy * small.shape[0]) / small.shape[1]
        except Exception:  # noqa: BLE001 - only the box's size: the default does
            size = 0.0
        self.size = size
        box = min(max(2.0 * size if size else BOX_FRACTION, BOX_MIN), BOX_MAX) * w
        self._net.start(frame, x, y, box)
        self._pos = (x, y)
        self._following = True

    def update(self, frame, shift=None):
        """A new RGB frame: the target's middle now (fractions), None before any aim. `shift` (dx, dy, px of this
        frame): how the picture moved since the last frame, when known from elsewhere (the controller's turn rates)."""
        if self._aim is not None:
            self._start(frame)
            return self._shown
        if not self._following:
            return self._shown
        if frame.shape != self._shape:  # another size of the picture: looked for again where it was
            k = frame.shape[1] / max(1, self._shape[1])
            self._shape = frame.shape
            self.lost = True
            self._wide = 0
            self._pos = (self._pos[0] * k, self._pos[1] * k)
        h, w = frame.shape[:2]
        px, py = self._pos
        if self.lost:
            factor = WIDE[self._wide % len(WIDE)]
            self._wide += 1
            x, y, score = self._net.search_wide(frame, px, py, factor)
            self.score = score
            if score >= FIND_AGAIN and EDGE * w <= x <= (1 - EDGE) * w and EDGE * h <= y <= (1 - EDGE) * h:
                self.lost = self.outside = False
                self._weak = 0
                self._vel = (0.0, 0.0)
                self._pos = (x, y)
                self._shown = (x / w, y / h)
            return self._shown
        vx, vy = shift if shift is not None else self._vel
        gx, gy = px + vx, py + vy
        if not (EDGE * w <= gx <= (1 - EDGE) * w and EDGE * h <= gy <= (1 - EDGE) * h):
            self.lost = self.outside = True  # it goes out of the frame
            self._pos = (min(max(gx, 0.0), w - 1.0), min(max(gy, 0.0), h - 1.0))
            return self._shown
        x, y, score = self._net.track(frame, gx, gy)
        self.score = score
        if score < SURE:
            self._weak += 1
            self._vel = (self._vel[0] * 0.8, self._vel[1] * 0.8)
            self._pos = (gx, gy)
            if self._weak >= LOST_AFTER:
                self.lost = True
                self.outside = False
                self._wide = 0
            else:
                self._shown = (gx / w, gy / h)
            return self._shown
        self._weak = 0
        self._vel = (0.6 * (x - px) + 0.4 * self._vel[0], 0.6 * (y - py) + 0.4 * self._vel[1])
        self._pos = (x, y)
        self._shown = (x / w, y / h)
        return self._shown


FLAT_BOTH = 1.5  # the clicked spot varies less than this (0..255): nothing for either to follow
NET_LOST_AFTER = 4  # the model did not find a lost target this many frames in a row: «шукаю…» (looked for wider)


class HybridTracker:
    """zone_tracker's template matching, and the learned tracker where the template loses the target (owner
    2026-12-17, «В»).

    The replay bench (tools/target_bench): the template alone is the steadiest and most exact — the zoom window's
    picture stands — but it lost the target when the drone rolled, came closer (the target grows) or the picture was
    dark and noisy; the model alone holds those but its place trembles by pixels every frame and on a busy picture it
    went over to another thing. So the template leads every frame it holds the target (found or carried by its
    surroundings), and the model only looks when the template has lost it inside the frame: where the model is sure,
    the template starts anew there (its look now), in that very frame. Out of the frame is out of the frame (no model).
    Frames: (gray WORK_WIDTH wide, RGB). Positions are fractions of the frame."""

    rgb = True

    def __init__(self, session):
        import zone_tracker

        self._zt = zone_tracker.ZoneTracker()
        self._net = NeuralTracker(session)
        self.mask = None
        self.reset()

    def reset(self):
        self._zt.reset()
        self._aim = None
        self._shown = None
        self._vel = (0.0, 0.0)  # fractions a frame
        self._net_on = False
        self._missed = 0
        self._wide = 0
        self.lost = False
        self.outside = False
        self.score = 0.0
        self.size = 0.0
        self.found_by_model = 0  # times the model brought a lost target back (the bench)

    def aim(self, fx: float, fy: float):
        self.reset()
        self._aim = (min(max(fx, 0.0), 1.0), min(max(fy, 0.0), 1.0))

    @property
    def following(self) -> bool:
        return self._zt.following or self._net_on

    @property
    def position(self):
        return self._shown

    def _start(self, gray, rgb):
        fx, fy = self._aim
        self._aim = None
        self._zt.aim(fx, fy)
        self._shown = self._zt.update(gray)
        self.size = self._zt.size
        h, w = rgb.shape[:2]
        x, y = fx * w, fy * h
        r = max(4, int(w * 0.02))
        spot = rgb[max(0, int(y) - r) : int(y) + r, max(0, int(x) - r) : int(x) + r]
        if spot.size and float(spot.mean(2).std()) >= FLAT_BOTH:
            # the model keeps the look at the click, ready for when the template loses the target
            box = min(max(2.0 * self.size if self.size else BOX_FRACTION, BOX_MIN), BOX_MAX) * w
            self._net.start(rgb, x, y, box)
            self._net_on = True
        self.lost = not self.following
        self._shown = self._shown or (fx, fy)

    def _restart_template(self, gray, fx, fy):
        """The template starts anew at (fx, fy) on this very frame (its look there now)."""
        size = self.size
        self._zt.aim(fx, fy)
        self._zt.update(gray)
        self.size = size

    def update(self, frames, shift=None):
        gray, rgb = frames
        if self._aim is not None:
            self._start(gray, rgb)
            return self._shown
        if not self.following:
            return self._shown
        zt = self._zt
        prev = self._shown
        place = zt.update(gray) if zt.following else None
        held = place is not None and zt.following and not zt.lost
        if not held and zt.following and zt.lost and zt.outside:
            self.lost = self.outside = True  # out of the frame: the template's own search brings it back
            self.score = zt.score
            return self._shown
        if not held and self._net_on and prev is not None:
            h, w = rgb.shape[:2]
            gx = min(max((prev[0] + self._vel[0]) * w, 0.0), w - 1.0)
            gy = min(max((prev[1] + self._vel[1]) * h, 0.0), h - 1.0)
            factor = WIDE[self._wide % len(WIDE)] if self._missed >= NET_LOST_AFTER else 1.0
            if factor != 1.0:
                self._wide += 1
            nx, ny, score = (
                self._net.search_wide(rgb, gx, gy, factor) if factor != 1.0 else self._net.track(rgb, gx, gy)
            )
            self.score = score
            inside = EDGE * w <= nx <= (1 - EDGE) * w and EDGE * h <= ny <= (1 - EDGE) * h
            if score >= FIND_AGAIN and inside:
                self._restart_template(gray, nx / w, ny / h)
                place, held = (nx / w, ny / h), True
                self.found_by_model += 1
        if not held:
            self._missed += 1
            if self._missed >= NET_LOST_AFTER or not self._net_on:
                self.lost = True
                self.outside = False
            self._vel = (self._vel[0] * 0.8, self._vel[1] * 0.8)
            return self._shown
        self._missed = 0
        self._wide = 0
        self.lost = self.outside = False
        self.score = max(self.score, zt.score)
        if prev is not None:
            self._vel = (
                0.6 * (place[0] - prev[0]) + 0.4 * self._vel[0],
                0.6 * (place[1] - prev[1]) + 0.4 * self._vel[1],
            )
        self._shown = place
        return self._shown
