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
runs in this module's own thread, never on the GUI thread.
"""

from __future__ import annotations

import threading
import time

from PySide6.QtCore import Property, QObject, Signal, Slot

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
FIND_AGAIN = 0.85  # a whole-frame match this sure brings a lost target back
FIND_EVERY = 3  # while lost, the whole frame is searched every N-th frame
LEARN = 0.12  # how much of the new look the patch takes in a sure frame
SMOOTH = 0.55  # the zone's middle moves this part of the way to the found point each frame
FLAT = 4.0  # a patch whose brightness varies less than this (0..255) has nothing to follow
NOTIFY_S = 1 / 30  # the screen is told at most this often


def _ncc(image, templ):
    """Normalised cross-correlation of a zero-mean template at every place it fits in the image (-1..1)."""
    h, w = image.shape
    ph, pw = templ.shape
    n = ph * pw
    shape = (h, w)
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


def _peak(score) -> tuple[float, float, float]:
    """The best place (y, x) with a sub-pixel touch, and its score."""
    iy, ix = np.unravel_index(int(np.argmax(score)), score.shape)
    best = float(score[iy, ix])

    def refine(a, b, c):
        d = a - 2 * b + c
        return 0.0 if abs(d) < 1e-9 else max(-0.5, min(0.5, 0.5 * (a - c) / d))

    dy = refine(score[iy - 1, ix], best, score[iy + 1, ix]) if 0 < iy < score.shape[0] - 1 else 0.0
    dx = refine(score[iy, ix - 1], best, score[iy, ix + 1]) if 0 < ix < score.shape[1] - 1 else 0.0
    return iy + dy, ix + dx, best


class ZoneTracker:
    """Follows one patch of a gray frame from frame to frame (no Qt, no threads: the tests drive it)."""

    def __init__(self):
        self.reset()

    def reset(self):
        self._templ = None  # zero-mean float patch, the current look
        self._first = None  # the look at the click, for finding it again
        self._pos = None  # the patch's middle, working pixels (x, y)
        self._vel = (0.0, 0.0)
        self._shown = None  # the smoothed middle, fractions of the frame
        self._shape = None
        self._weak = 0
        self._since_search = 0
        self._aim = None  # (fx, fy): taken at the next frame
        self._offset = (0.0, 0.0)
        self.lost = False
        self.score = 0.0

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

    def _start(self, frame):
        fx, fy = self._aim
        self._aim = None
        h, w = frame.shape
        cx, cy = fx * w, fy * h
        patch, x0, y0 = self._patch_at(frame, cx, cy)
        self._shown = (fx, fy)
        # a click near the edge: the patch lies inside the frame, the zone's middle keeps its distance to it
        self._offset = (cx - (x0 + PATCH / 2), cy - (y0 + PATCH / 2))
        if float(patch.std()) < FLAT:  # sky, water, a plain field: nothing to follow
            self.lost = True
            return
        self._templ = patch - patch.mean()
        self._first = self._templ.copy()
        self._pos = (x0 + PATCH / 2, y0 + PATCH / 2)
        self._shape = frame.shape
        self.lost = False

    def _search(self, frame, cx, cy, radius):
        """The best place of the patch within `radius` of (cx, cy): (middle x, middle y, score)."""
        h, w = frame.shape
        x0 = max(0, int(cx - PATCH / 2 - radius))
        y0 = max(0, int(cy - PATCH / 2 - radius))
        x1 = min(w, int(cx + PATCH / 2 + radius) + 1)
        y1 = min(h, int(cy + PATCH / 2 + radius) + 1)
        if x1 - x0 < PATCH or y1 - y0 < PATCH:
            return cx, cy, -1.0
        py, px, best = _peak(_ncc(frame[y0:y1, x0:x1], self._templ))
        return x0 + px + PATCH / 2, y0 + py + PATCH / 2, best

    def _find_again(self, frame):
        h, w = frame.shape
        best = (0.0, 0.0, -1.0)
        for templ in (self._templ, self._first):
            py, px, score = _peak(_ncc(frame, templ))
            if score > best[2]:
                best = (px + PATCH / 2, py + PATCH / 2, score)
        return best

    def update(self, frame) -> tuple[float, float] | None:
        """A new gray frame (float, 0..255): the zone's middle now, fractions (or None before any aim)."""
        if self._aim is not None:
            self._start(frame)
            return self._shown
        if self._templ is None:
            return self._shown
        if frame.shape != self._shape:  # another camera or size: what was followed is gone
            self.lost = True
            self._shape = frame.shape
            self._pos = None
        h, w = frame.shape
        margin = PATCH / 2
        if self.lost:
            self._since_search += 1
            if self._since_search < FIND_EVERY:
                return self._shown
            self._since_search = 0
            x, y, score = self._find_again(frame)
            self.score = score
            if score < FIND_AGAIN:
                return self._shown
            self.lost, self._weak, self._vel = False, 0, (0.0, 0.0)
            self._pos = (x, y)
            self._shown = ((x + self._offset[0]) / w, (y + self._offset[1]) / h)
            return self._shown
        px, py = self._pos
        guess_x, guess_y = px + self._vel[0], py + self._vel[1]
        if guess_x < margin or guess_y < margin or guess_x > w - margin or guess_y > h - margin:
            # the ground leaves the frame: the patch no longer fits, whatever matches at the edge is not it
            self.lost = True
            self._since_search = 0
            return self._shown
        x, y, score = self._search(frame, guess_x, guess_y, RADIUS)
        if score < WEAK:  # a jolt: look wider once
            x2, y2, score2 = self._search(frame, px, py, RADIUS * 2)
            if score2 > score:
                x, y, score = x2, y2, score2
        self.score = score
        if x < margin + 0.5 or y < margin + 0.5 or x > w - margin - 0.5 or y > h - margin - 0.5:
            self.lost = True  # the patch touches the frame's edge: the ground is leaving it
            self._since_search = 0
            return self._shown
        if score < WEAK:
            self._weak += 1
            if self._weak >= LOST_AFTER:
                self.lost = True
                self._since_search = 0
            return self._shown
        self._weak = 0
        self._vel = (0.6 * (x - px) + 0.4 * self._vel[0], 0.6 * (y - py) + 0.4 * self._vel[1])
        self._pos = (x, y)
        if score >= GOOD:
            patch, _, _ = self._patch_at(frame, x, y)
            self._templ = (1 - LEARN) * self._templ + LEARN * (patch - patch.mean())
        # smoothed against the jitter of the match, but moved along with the ground first (no lag behind it)
        sx, sy = self._shown[0] + self._vel[0] / w, self._shown[1] + self._vel[1] / h
        tx, ty = (x + self._offset[0]) / w, (y + self._offset[1]) / h
        self._shown = (sx + SMOOTH * (tx - sx), sy + SMOOTH * (ty - sy))
        return self._shown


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
    _moved = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._tracker = ZoneTracker()
        self._lock = threading.Lock()
        self._wake = threading.Event()
        self._frame = None  # the newest gray frame waiting for the tracker
        self._active = False
        self._aim = None
        self._state = {"x": 0.5, "y": 0.5, "following": False, "lost": False}
        self._published = dict(self._state)
        self._last_notify = 0.0
        self._shown = {"valid": False, "x": 0.0, "y": 0.0, "w": 0.0, "h": 0.0}
        self._thread = None
        self._stop = False
        self._moved.connect(self._publish)

    # --- from the decoder thread -----------------------------------------------------------------------
    def offer(self, frame):
        """A decoded frame of the main video (any thread): taken only while the zone is open."""
        if not self._active or not AVAILABLE:
            return
        try:
            gray = gray_of(frame)
        except Exception:  # noqa: BLE001 - a frame FFmpeg cannot scale: the next one will do
            return
        if gray is None:
            return
        with self._lock:
            self._frame = gray
        self._wake.set()

    def offer_gray(self, gray):
        """The tests: a gray frame straight in."""
        if self._active and AVAILABLE:
            with self._lock:
                self._frame = gray.astype(np.float32)
            self._wake.set()

    # --- the tracker's own thread --------------------------------------------------------------------
    def _run(self):
        while not self._stop:
            self._wake.wait(0.5)
            self._wake.clear()
            with self._lock:
                frame, self._frame = self._frame, None
                aim, self._aim = self._aim, None
            if aim is not None:
                self._tracker.aim(*aim)
            if frame is None or self._stop:
                continue
            pos = self._tracker.update(frame)
            if pos is None:
                continue
            state = {
                "x": float(pos[0]),
                "y": float(pos[1]),
                "following": self._tracker.following,
                "lost": self._tracker.lost,
            }
            with self._lock:
                self._state = state
            self._moved.emit()

    def _ensure_thread(self):
        if self._thread is None or not self._thread.is_alive():
            self._stop = False
            self._thread = threading.Thread(target=self._run, name="zone-tracker", daemon=True)
            self._thread.start()

    # --- on the GUI thread ----------------------------------------------------------------------------------
    def _publish(self):
        with self._lock:
            state = dict(self._state)
        now = time.monotonic()
        flags_changed = (state["following"], state["lost"]) != (self._published["following"], self._published["lost"])
        if not flags_changed and now - self._last_notify < NOTIFY_S:
            return
        self._last_notify = now
        if state != self._published:
            self._published = state
            self.changed.emit()

    def aim(self, fx: float, fy: float):
        """The pilot right-clicked (fractions of the main video's frame): follow the ground there."""
        with self._lock:
            self._aim = (float(fx), float(fy))
            self._frame = None
            self._state = {"x": float(fx), "y": float(fy), "following": False, "lost": False}
        self._published = dict(self._state)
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
                self._state = {**self._state, "following": False, "lost": False}
            self._tracker.reset()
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

    @Slot(float, float)
    def aimAt(self, fx, fy):
        self.aim(fx, fy)


_runtime: ZoneTrackerRuntime | None = None


def install(runtime: ZoneTrackerRuntime | None):
    """The station's one tracker, fed by the main video's decoder."""
    global _runtime
    _runtime = runtime


def offer(frame):
    runtime = _runtime
    if runtime is not None:
        runtime.offer(frame)
