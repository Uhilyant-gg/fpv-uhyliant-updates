"""«Супровід об'єкта» (till 2026-12-25 «Захват цілі») replay bench (owner 2026-12-17: «захват погано тримає ціль, картинка в області зуму ривчата»).

Measures, old against new, on made-up flights over real pictures (scenes.py: the target's true place is known) and on
real clips (no truth: forward-backward error and how much the zoom window's picture jumps):

- on target: the share of screen refreshes (60 Hz) where the zoom window's middle is within 1 % of the frame's width of
  the target in the frame shown then;
- lost: the share where the station says «шукаю…» / «за кадром»;
- jitter: how far the target jumps in the zoom window from one screen refresh to the next (RMS and 95th percentile),
  % of the window's width (×3 zoom, window 26 % of the screen as the station's default).

The ways compared (`--ways`):
- `cam`: 2.1.34 with the camera's tracker leading (its place reaches the station ≤5×/s, for the camera's own newer
  frame: ahead of the picture by the video's delay). Its tracking itself is taken as perfect (the truth).
- `old`: 2.1.34's station tracker (zone_tracker on every frame) with the zoom window taking its newest place whatever
  frame is on the screen.
- `tmpl`: zone_tracker, the zoom window synchronised with the frame on screen (zone_tracker.Places).
- `net`: the learned tracker (neural_tracker, ONNX Runtime) with the same synchronisation.
- `was`: the tracker of git `origin/main` (TARGET_BENCH_OLD), shown as `tmpl` (the «before» of a comparison);
- `obj`: what the station ships since «Супровід об'єкта» (object_tracker.TargetTracker): `tmpl` for still ground, the
  object's own look once it moves against the ground; the same synchronisation.
- `steady`: `tmpl` with the zoom window held still on the ground (zoom_steady: the picture's own motion around the cut,
  shift + turn + scale, the cut drawn slowly to the target), the window showing the frame its cut was found for.

«Window shake» (owner 2026-12-17, «тремтіння картинки в вікні зуму»): how far the zoom window's picture moves against
the ground from one screen refresh to the next — the cut's four corners carried back onto the still (the made-up
flight's truth), px of a 500-px wide window (RMS, 95th percentile) — and its roll: the turn of the picture in the
window against the ground, degrees a refresh (RMS). A window standing still on the ground: 0.

Run: python tools/target_bench/bench.py --stills DIR_OR_VIDEOS... [--clips VIDEOS...] [--seconds 8]
"""

from __future__ import annotations

import argparse
import json
import math
import os
import sys
import time
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[1] / "src" / "app"))

import scenes  # noqa: E402
import zone_tracker as zt  # noqa: E402
import zoom_steady  # noqa: E402

DISPLAY_S = 0.020  # a decoded frame waits this long for its moment on the screen (frame_pacing: 10–30 ms)
VIDEO_DELAY_S = 0.12  # the camera's sensor → the station's screen (camera_zone.LEAD_S)
CAM_EVERY_S = 0.2  # the camera tracker's place reaches the station this often (agent bridge, ≤5×/s)
CAM_HALF_RTT_S = 0.03
ZOOM = 3.0
WINDOW = 0.26  # the zoom window's width, part of the screen (≈ the video's width)
ON_TARGET = 0.01  # within 1 % of the frame's width
ALL_KINDS = ("hover", "shake", "vibe", "yaw", "roll", "approach", "dark")
MOVING_KINDS = tuple(scenes.MOVING)  # an object driving over the ground (--kinds moving)
WINDOW_PX = 500  # the zoom window's width for the shake in px (26 % of a 1920-px screen)
CUT = WINDOW / ZOOM  # the cut's width and height, fractions of the frame's (a 16:9 window on a 16:9 picture)


def luma(frame):
    """A frame's own brightness (float32): the station's Y plane. A frame kept gray already (--width) is taken as is."""
    return frame.astype(np.float32) if frame.ndim == 2 else frame.mean(2, dtype=np.float32)


def gray_small(rgb):
    """As zone_tracker.gray_of: gray, WORK_WIDTH wide (area average)."""
    g = luma(rgb)
    k = g.shape[1] // zt.WORK_WIDTH
    h = g.shape[0] // k * k
    return g[:h].reshape(h // k, k, zt.WORK_WIDTH, k).mean((1, 3))


_OLD = None


def old_zone_tracker():
    """zone_tracker as released (git main: 2.1.34), loaded beside the new one."""
    global _OLD
    if _OLD is None:
        import importlib.util
        import subprocess
        import tempfile

        root = HERE.parents[1]
        ref = os.environ.get("TARGET_BENCH_OLD", "origin/main")
        text = subprocess.run(
            ["git", "show", f"{ref}:src/app/zone_tracker.py"], cwd=root, capture_output=True, check=True
        ).stdout
        path = Path(tempfile.mkdtemp()) / "zone_tracker_old.py"
        path.write_bytes(text)
        spec = importlib.util.spec_from_file_location("zone_tracker_old", path)
        _OLD = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(_OLD)
    return _OLD


def make_tracker(way, probe):
    if way in ("old", "was"):
        return old_zone_tracker().ZoneTracker()
    if way in ("net", "hyb"):
        import neural_tracker as nt

        return nt.NeuralZoneTracker(probe.session) if way == "net" else nt.HybridTracker(probe.session)
    if way == "obj":
        import object_tracker

        return object_tracker.TargetTracker()
    return zt.ZoneTracker()


def run_tracker(way, frames, aim, probe, slow=1.0, fps=scenes.FPS, before=None):
    """The tracker's thread over the frames (only the newest waits): per frame, its place (fractions) or None when it
    was never looked at, the time its place was ready, and lost. `steady`: the zoom window's held-still cut too, worked
    out in the same thread (its time counts): `places[i]` is then (place, pose). `before`: the frames right before the
    click, the oldest first — the station keeps them and gives them to «Супровід об'єкта» with the click's frame (its
    one-off time counts as that frame's)."""
    old = [gray_small(f) for f in before] if before is not None and way == "obj" else None
    steady = zoom_steady.ZoomSteady() if way == "steady" else None
    tracker = make_tracker("tmpl" if way == "steady" else way, probe)
    tracker.aim(*aim)
    n = len(frames)
    places = [None] * n
    ready = [math.inf] * n
    lost = [False] * n
    last = [None]
    busy_until = -1.0
    pending = None
    k = 0
    times = []

    def take(i, start):
        nonlocal busy_until
        f = frames[i]
        inp = f if way == "net" else (gray_small(f), f) if way == "hyb" else gray_small(f)
        own_luma = luma(f) if steady is not None else None  # the station: the frame's Y plane
        if way == "obj":  # the station gives it the frame's own luma too (zone_tracker.luma_of)
            own = luma(f)
            t0 = time.perf_counter()
            pos = tracker.update(inp, own, old if i == 0 else None)
        else:
            t0 = time.perf_counter()
            pos = tracker.update(inp)
        if steady is not None:
            step = (i - last[0]) / fps if last[0] is not None else 1 / fps
            last[0] = i
            pose = steady.update(own_luma, pos, bool(tracker.lost), bool(tracker.outside), (CUT, CUT), step)
            pos = (pos, pose) if pos is not None else None
        dt = (time.perf_counter() - t0) * slow
        times.append(dt)
        busy_until = start + dt
        places[i] = pos
        ready[i] = busy_until
        lost[i] = bool(tracker.lost)

    while k < n:
        t = k / fps
        if pending is not None and busy_until <= t:
            take(pending, max(busy_until, pending / fps))
            pending = None
            continue
        if busy_until <= t:
            take(k, t)
        else:
            pending = k
        k += 1
    if pending is not None:
        take(pending, max(busy_until, pending / fps))
    return places, ready, lost, times


def display(way, places, ready, lost, n, fps=scenes.FPS):
    """What the zoom window centres on at every screen refresh: (shown frame index, centre (fractions), lost)."""
    out = []
    refreshes = np.arange(0.0, (n - 1) / fps, 1 / 60.0) + 0.37 / 60 + DISPLAY_S
    book = zt.Places()
    for v in refreshes:
        k = int(math.floor((v - DISPLAY_S) * fps + 1e-9))
        if k < 0:
            continue
        if way == "steady":
            # the window shows the newest frame up to the one on the screen whose cut is ready (it waits for it)
            done = [i for i in range(max(0, k - 30), k + 1) if ready[i] <= v and places[i] is not None]
            if not done:
                continue
            j = max(done)
            place, pose = places[j]
            if pose is None:
                continue
            out.append((j, place, lost[j], pose))
        elif way == "old":
            done = [i for i in range(max(0, k - 30), min(n, k + 3)) if ready[i] <= v and places[i] is not None]
            if not done:
                continue
            j = max(done, key=lambda i: ready[i])
            out.append((k, places[j], lost[j]))
        else:
            for i in range(max(0, k - 30), min(n, k + 3)):
                if places[i] is not None and ready[i] <= v and not book.has(i / fps):
                    book.add(i / fps, places[i], lost[i])
            got = book.at(k / fps)
            if got is None:
                continue
            out.append((k, got[0], got[1]))
    return out


def camera_display(truth, n):
    """2.1.34 with the camera's tracker leading (taken as perfect): its newest report's place, for its newer frame."""
    out = []
    refreshes = np.arange(0.0, (n - 1) / scenes.FPS, 1 / 60.0) + 0.37 / 60 + VIDEO_DELAY_S
    for v in refreshes:
        k = int(math.floor((v - VIDEO_DELAY_S) * scenes.FPS + 1e-9))
        sent = math.floor((v - CAM_HALF_RTT_S) / CAM_EVERY_S) * CAM_EVERY_S
        j = min(n - 1, max(0, int(round(sent * scenes.FPS))))
        if k < 0:
            continue
        out.append((k, (truth[j][0] / scenes.W, truth[j][1] / scenes.H), False))
    return out


def metrics(shown, truth, size=0.0):
    """On target %, lost %, centre error median (% width), jitter RMS / p95 (% of the zoom window's width). `size`: the
    moving object's length (part of the frame's width): «hit» = the share of refreshes the mark lies on the object
    (within half its length, at least ON_TARGET), lost or not."""
    if not shown:
        return {"on": 0.0, "hit": 0.0, "lost": 100.0, "err": 100.0, "jit": 0.0, "jit95": 0.0}
    errs, offs, losts = [], [], []
    for item in shown:
        k, was_lost = item[0], item[2]
        fx, fy = (item[3]["x"], item[3]["y"]) if len(item) > 3 else item[1]
        tx, ty = truth[k][0] / scenes.W, truth[k][1] / scenes.H
        dx, dy = fx - tx, (fy - ty) * scenes.H / scenes.W  # both in frame widths
        errs.append(math.hypot(dx, dy))
        offs.append((dx, dy))
        losts.append(was_lost)
    crop = WINDOW / ZOOM
    jumps = [math.hypot(a[0] - b[0], a[1] - b[1]) / crop for a, b in zip(offs[1:], offs[:-1])]
    jumps = np.asarray(jumps) * 100
    errs = np.asarray(errs)
    return {
        "on": float((errs <= ON_TARGET).mean() * 100),
        "hit": float((errs <= max(ON_TARGET, size / 2)).mean() * 100),
        "lost": float(np.mean(losts) * 100),
        "err": float(np.median(errs) * 100),
        "jit": float(np.sqrt((jumps**2).mean())) if len(jumps) else 0.0,
        "jit95": float(np.percentile(jumps, 95)) if len(jumps) else 0.0,
    }


def _on_still(view, x, y):
    """A point of the view (px) on the still (source px)."""
    cx, cy, ang, zoom, u = view
    dx, dy = (x - scenes.W / 2) * u / zoom, (y - scenes.H / 2) * u / zoom
    c, s = math.cos(ang), math.sin(ang)
    return cx + c * dx - s * dy, cy + s * dx + c * dy


def window_pose(item):
    """The cut a screen refresh shows: frame index, (middle x, y in view px, turn rad, scale), held (not lost/frozen)."""
    k, place, was_lost = item[0], item[1], item[2]
    if len(item) > 3:
        p = item[3]
        return k, (p["x"] * scenes.W, p["y"] * scenes.H, p["angle"], p["scale"]), not (was_lost or p["frozen"])
    return k, (place[0] * scenes.W, place[1] * scenes.H, 0.0, 1.0), not was_lost


def shake(shown, views):
    """The zoom window's picture against the ground between screen refreshes: its corners' motion (px of a
    WINDOW_PX-wide window: RMS, p95) and its turn (degrees a refresh, RMS); only while the target is held."""
    moves, turns, prev = [], [], None
    half_w, half_h = CUT * scenes.W / 2, CUT * scenes.H / 2
    for item in shown:
        k, (x, y, angle, scale), held = window_pose(item)
        if not held:
            prev = None
            continue
        view = views[k]
        c, s = math.cos(angle), math.sin(angle)
        corners = []
        for ox, oy in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
            dx, dy = ox * half_w * scale, oy * half_h * scale
            corners.append(_on_still(view, x + c * dx - s * dy, y + s * dx + c * dy))
        turn = view[2] + angle
        px_per_src = WINDOW_PX / (2 * half_w * scale) * view[3] / view[4]  # window px per still px
        if prev is not None:
            moved = np.mean([math.hypot(a[0] - b[0], a[1] - b[1]) for a, b in zip(corners, prev[0])])
            moves.append(moved * px_per_src)
            turns.append(math.degrees(turn - prev[1]))
        prev = (corners, turn)
    m = np.asarray(moves) if moves else np.zeros(1)
    r = np.asarray(turns) if turns else np.zeros(1)
    return {
        "shake": float(np.sqrt((m**2).mean())),
        "shake95": float(np.percentile(m, 95)),
        "roll": float(np.sqrt((r**2).mean())),
    }


def load_stills(paths, per_video=2):
    """Pictures for the ground: image files, or frames out of videos (a few, spread over each)."""
    import av

    stills = []
    for p in paths:
        p = Path(p)
        if p.suffix.lower() in (".png", ".jpg", ".jpeg"):
            import PIL.Image

            stills.append((p.stem, np.asarray(PIL.Image.open(p).convert("RGB"))))
            continue
        with av.open(str(p)) as c:
            s = c.streams.video[0]
            dur = float(c.duration or 0) / 1e6
            for i in range(per_video):
                c.seek(int(dur * (0.25 + 0.5 * i / max(1, per_video - 1)) * 1e6))
                for f in c.decode(video=0):
                    wide = max(1280, min(scenes.W, f.width))  # never fewer pixels than the view shows
                    img = f.to_ndarray(format="rgb24", width=wide, height=int(round(wide * f.height / f.width / 2) * 2))
                    stills.append((f"{p.stem[:24]}#{i}", np.ascontiguousarray(img, dtype=np.float32)))
                    break
            del s
    return stills


def _render_scene(job):
    """One made-up flight (a worker process): its frames and the target's true place in each. A scenes.MOVING kind: an
    object drives over the ground, the truth is its middle."""
    name, still, kind, seconds, seed, *more = job
    width = more[0] if more else 0  # the view's width when not the bench's 640 (its frames are then kept gray:
    if width:  # 360 colour frames of 1280×720 are 1 GB, and the trackers only read their brightness)
        scenes.set_view(width)
    rng = np.random.default_rng(seed)
    target = scenes.pick_target(still, rng)
    mover = None
    if kind in scenes.MOVING:
        motion, mover, centre = scenes.moving_scene(still, kind, target, seed)
    else:
        motion = scenes.Motion(kind, still.shape[1], still.shape[0], seed=seed)
    n = int(seconds * scenes.FPS)
    frames, truth, views = [], [], []
    for k in range(n):
        t = k / scenes.FPS
        prev_t = t - 0.5 / scenes.FPS
        at = target if mover is None else centre(t)
        frame, view = scenes.render(still, at, motion, t, rng, prev_t=prev_t, mover=mover)
        frames.append(np.rint(frame.mean(2)).astype(np.uint8) if width else frame)
        truth.append(scenes.project(target if mover is None else mover.at(t)[:2], view))
        views.append(scenes.seen_view(still, at, motion, t, prev_t=prev_t))
    return name, kind, frames, truth, views


BEFORE = 40  # frames before the click given to the tracker (the station keeps about 1.5 s of them)


def _render_before(job, count=BEFORE):
    """The `count` frames right before the click of the same made-up flight (_render_scene's job): the camera moves
    as it will, an object that drives is driving already. Their noise is drawn apart, so the flight's own frames are
    the same with and without them."""
    name, still, kind, seconds, seed, *more = job
    width = more[0] if more else 0
    if width:
        scenes.set_view(width)
    target = scenes.pick_target(still, np.random.default_rng(seed))
    rng = np.random.default_rng(seed + 1_000_003)
    mover = None
    if kind in scenes.MOVING:
        motion, mover, centre = scenes.moving_scene(still, kind, target, seed)
    else:
        motion = scenes.Motion(kind, still.shape[1], still.shape[0], seed=seed)
    frames = []
    for k in range(-count, 0):
        t = k / scenes.FPS
        at = target if mover is None else centre(t)
        if mover is not None:
            mover.early = True
        frame, _ = scenes.render(still, at, motion, t, rng, prev_t=t - 0.5 / scenes.FPS, mover=mover)
        if mover is not None:
            mover.early = False
        frames.append(np.rint(frame.mean(2)).astype(np.uint8) if width else frame)
    return frames


def synthetic(stills, ways, seconds, probe, slow, kinds=ALL_KINDS, seed=1, workers=0, width=0):
    """The flights are made in worker processes; the trackers run here one after another (their timing counts)."""
    import multiprocessing as mp

    jobs = [(name, still, kind, seconds, seed, width) for name, still in stills for kind in kinds]
    rows = []
    workers = workers or max(1, min(6 if not width else 3, (mp.cpu_count() or 2) - 2))

    def scenes_made(pool):
        # made a batch at a time, then tracked with the processor free: the trackers' own time decides which frames
        # they skip and when their places are ready, so no rendering may run beside them
        for i in range(0, len(jobs), workers):
            part = jobs[i : i + workers]
            yield from zip(pool.map(_render_scene, part), pool.map(_render_before, part))

    with mp.get_context("spawn").Pool(workers) as pool:
        for (name, kind, frames, truth, views), before in scenes_made(pool):
            n = len(frames)
            aim = (truth[0][0] / scenes.W, truth[0][1] / scenes.H)
            row = {"still": name, "kind": kind}
            size = scenes.MOVING[kind]["size"] if kind in scenes.MOVING else 0.0
            runs = {}
            for way in ways:
                if way == "cam":
                    shown = camera_display(truth, n)
                    row[way] = {**metrics(shown, truth, size), **shake(shown, views)}
                    continue
                kind_of = way
                if kind_of not in runs:
                    runs[kind_of] = run_tracker(kind_of, frames, aim, probe, slow, before=before)
                places, ready, lost, times = runs[kind_of]
                shown = display(way, places, ready, lost, n)
                row[way] = {**metrics(shown, truth, size), **shake(shown, views)}
                row[way]["ms"] = float(np.median(times) * 1000)
                row[way]["ms95"] = float(np.percentile(times, 95) * 1000)
            rows.append(row)
            print(json.dumps(row, ensure_ascii=False), flush=True)
    return rows


def _shift(a, b):
    """How far picture b is moved against picture a (px), phase correlation to a fraction of a pixel."""
    win = np.outer(np.hanning(a.shape[0]), np.hanning(a.shape[1]))
    fa, fb = np.fft.fft2((a - a.mean()) * win), np.fft.fft2((b - b.mean()) * win)
    r = fa * np.conj(fb)
    c = np.fft.ifft2(r / np.maximum(np.abs(r), 1e-9)).real
    iy, ix = np.unravel_index(int(np.argmax(c)), c.shape)
    h, w = c.shape

    def sub(m, p, q, n):
        d = m - 2 * p + q
        return 0.0 if abs(d) < 1e-12 else 0.5 * (m - q) / d

    dy = sub(c[(iy - 1) % h, ix], c[iy, ix], c[(iy + 1) % h, ix], h)
    dx = sub(c[iy, (ix - 1) % w], c[iy, ix], c[iy, (ix + 1) % w], w)
    y, x = iy + dy, ix + dx
    y = y - h if y > h / 2 else y
    x = x - w if x > w / 2 else x
    return -x, -y


CLIP_BOX = None  # (x, y, w, h): only this part of the clip's picture (a screen recording's main video)


def clip_frames(path, start_frac, count, before=None):
    """`before` (a list): filled with the frames right before the first one, up to BEFORE, the oldest first."""
    import av

    frames = []
    with av.open(str(path)) as c:
        s = c.streams.video[0]
        total = s.frames or 0
        if not total:
            total = sum(1 for _ in c.decode(video=0))
            c.seek(0)
        first = int(total * start_frac)
        fps = float(s.average_rate or 30)
        for k, f in enumerate(c.decode(video=0)):
            if k < first - (BEFORE if before is not None else 0):
                continue
            if CLIP_BOX is not None:
                x, y, w, h = CLIP_BOX
                part = np.ascontiguousarray(f.to_ndarray(format="rgb24")[y : y + h, x : x + w])
                f = av.VideoFrame.from_ndarray(part, format="rgb24")
            (before if k < first else frames).append(f.to_ndarray(format="rgb24", width=scenes.W, height=scenes.H))
            if len(frames) >= count:
                break
    return frames, fps


def zoom_jitter(frames, shown):
    """How the zoom window's picture moves between screen refreshes on a real clip (no truth): the cut as the window
    shows it (turned, to a fraction of a pixel) against the one before, their own motion measured (shift, turn, scale:
    zoom_steady.motion) — px of a WINDOW_PX-wide window (RMS, p95) and degrees (RMS) — only while the target is held
    (a lost one's window stands while the picture flies on: that is the loss, counted apart)."""
    side = int(round(CUT * scenes.W)) // 8 * 8
    grid = (np.mgrid[0:side, 0:side].astype(np.float32) - (side - 1) / 2)[::-1]
    jumps, turns, prev = [], [], None
    for item in shown:
        k, (x, y, angle, scale), held = window_pose(item)
        if not held:
            prev = None
            continue
        g = frames[k].astype(np.float32).mean(2)
        c, s = math.cos(angle), math.sin(angle)
        gx, gy = grid[0] * scale, grid[1] * scale
        xs, ys = x - 0.5 + c * gx - s * gy, y - 0.5 + s * gx + c * gy
        if xs.min() < 0 or ys.min() < 0 or xs.max() > scenes.W - 1.01 or ys.max() > scenes.H - 1.01:
            prev = None
            continue
        cut, _ = zoom_steady._bilinear(g, xs, ys)
        cut = cut.reshape(side, side)
        if prev is not None:
            m = zoom_steady.motion(prev, cut, side / 2, side / 2, side / 3)
            if m is not None:
                a, b, tx, ty = m
                corners = ((0, 0), (side, 0), (side, side), (0, side))
                moved = np.mean(
                    [math.hypot(a * px - b * py + tx - px, b * px + a * py + ty - py) for px, py in corners]
                )
                jumps.append(moved * WINDOW_PX / side)
                turns.append(math.degrees(math.atan2(b, a)))
        prev = cut
    j = np.asarray(jumps) if jumps else np.zeros(1)
    r = np.asarray(turns) if turns else np.zeros(1)
    return float(np.sqrt((j**2).mean())), float(np.percentile(j, 95)), float(np.sqrt((r**2).mean()))


def real(clips, ways, probe, slow, seconds=8.0, starts=(0.2, 0.5, 0.8)):
    """Real clips (no truth): lost %, and how the zoom window's picture jumps (its own pictures compared)."""
    rows = []
    for path in clips:
        for start in starts:
            before = []
            frames, fps = clip_frames(path, start, int(seconds * 60), before)
            if len(frames) < 30:
                continue
            frames = frames[: int(seconds * fps)]
            rng = np.random.default_rng(3)
            tx, ty = scenes.pick_target(np.asarray(frames[0], np.float32), rng)
            aim = (tx / scenes.W, ty / scenes.H)
            row = {"clip": f"{Path(path).stem[:24]}@{start}", "fps": fps}
            runs = {}
            for way in ways:
                if way == "cam":
                    continue
                kind_of = way
                if kind_of not in runs:
                    runs[kind_of] = run_tracker(kind_of, frames, aim, probe, slow, fps, before=before)
                places, ready, lost, times = runs[kind_of]
                shown = display(way, places, ready, lost, len(frames), fps)
                jit, jit95, roll = zoom_jitter(frames, shown)
                held = [window_pose(s)[2] for s in shown]
                row[way] = {"lost": float(100 - np.mean(held) * 100), "jit": jit, "jit95": jit95, "roll": roll}
            rows.append(row)
            print(json.dumps(row, ensure_ascii=False), flush=True)
    return rows


REAL_NEAR = 0.025  # a mark this close to the middle read by eye (part of the width) is on the object, however small


def annotated(folder, ways, probe, only=""):
    """Real footage with a moving object (real_clips.json: its middle read by eye every 0.5 s): the tracker follows it
    from the first point (the click), every frame; «hit» = the share of the later points where the mark lies on the
    object (within half its size, at least REAL_NEAR), «lost» = where the station says so."""
    spec = json.loads((HERE / "real_clips.json").read_text(encoding="utf-8"))
    rows = []
    for clip in spec["clips"]:
        path = Path(folder) / clip["file"]
        if not path.is_file():
            print(f"{clip['name']}: no {path} (its address is in real_clips.json)")
            continue
        for seg in clip["segments"]:
            name = f"{clip['name']}/{seg['name']}"
            if only and only not in name:
                continue
            points = seg["points"]
            before = []
            frames, times = segment_frames(path, seg["start"], points[-1][0], before)
            old = [gray_small(f) for f in before]
            row = {"clip": name}
            for way in ways:
                tracker = make_tracker(way, probe)
                tracker.aim(points[0][1] / 100, points[0][2] / 100)
                places, spent = [], []
                for i, f in enumerate(frames):
                    inp = gray_small(f)
                    own = f.mean(2, dtype=np.float32) if way == "obj" else None  # the station: the Y plane, for free
                    t0 = time.perf_counter()
                    pos = tracker.update(inp, own, old if i == 0 else None) if way == "obj" else tracker.update(inp)
                    spent.append(time.perf_counter() - t0)
                    places.append((pos, bool(tracker.lost)))
                hits, lost, far = [], [], []
                for t, x, y in points[1:]:
                    k = int(np.argmin(np.abs(np.asarray(times) - t)))
                    pos, was_lost = places[k]
                    d = math.hypot(pos[0] - x / 100, (pos[1] - y / 100) * scenes.H / scenes.W) if pos else 1.0
                    hits.append(d <= max(REAL_NEAR, seg["size"] / 2))
                    lost.append(was_lost)
                    far.append(d)
                row[way] = {
                    "hit": float(np.mean(hits) * 100),
                    "lost": float(np.mean(lost) * 100),
                    "err": float(np.median(far) * 100),
                    "ms": float(np.median(spent) * 1000),
                    "moving": bool(getattr(tracker, "moving", False)),
                }
            rows.append(row)
            print(json.dumps(row, ensure_ascii=False), flush=True)
    return rows


def segment_frames(path, start, seconds, before=None):
    """A clip's frames from `start` for `seconds` (RGB, scenes.W×scenes.H) and their times from the start (s).
    `before` (a list): filled with the frames right before `start`, up to BEFORE, the oldest first."""
    import av

    frames, times = [], []
    with av.open(str(path)) as c:
        c.seek(int(max(0.0, start - 3.0) * 1e6))
        for f in c.decode(video=0):
            if f.time is None:
                continue
            if f.time < start - 1e-3:
                if before is not None:
                    before.append(f.to_ndarray(format="rgb24", width=scenes.W, height=scenes.H))
                    del before[:-BEFORE]
                continue
            if f.time > start + seconds + 0.05:
                break
            frames.append(f.to_ndarray(format="rgb24", width=scenes.W, height=scenes.H))
            times.append(f.time - start)
    return frames, times


def real_summary(rows, ways):
    lines = ["| справжнє відео | " + " | ".join(ways) + " |", "|---|" + "---|" * len(ways)]
    mean = {"clip": "УСЕ", **{w: {k: np.mean([r[w][k] for r in rows]) for k in ("hit", "lost", "ms")} for w in ways}}
    for r in rows + [mean]:
        cells = [f"{r[w]['hit']:.0f} % на об'єкті · {r[w]['lost']:.0f} % втр · {r[w]['ms']:.1f} мс" for w in ways]
        lines.append(f"| {r['clip']} | " + " | ".join(cells) + " |")
    return "\n".join(lines)


def summary(rows, ways):
    lines = ["| сцена | " + " | ".join(ways) + " |", "|---|" + "---|" * len(ways)]
    groups = {}
    for r in rows:
        groups.setdefault(r["kind"], []).append(r)
    groups["УСЕ"] = rows
    for kind, rs in groups.items():
        cells = []
        for w in ways:
            on = np.mean([r[w]["on"] for r in rs])
            hit = np.mean([r[w].get("hit", r[w]["on"]) for r in rs])
            ms = np.mean([r[w].get("ms", 0.0) for r in rs])
            lost = np.mean([r[w]["lost"] for r in rs])
            jit = np.mean([r[w]["jit"] for r in rs])
            err = np.mean([r[w]["err"] for r in rs])
            sh = np.mean([r[w]["shake"] for r in rs])
            roll = np.mean([r[w]["roll"] for r in rs])
            cells.append(
                f"{on:.0f} % на цілі · {hit:.0f} % на об'єкті · {lost:.0f} % втр · похибка {err:.2f} % · "
                f"трясіння {jit:.1f} % · вікно {sh:.1f} px/кадр, крен {roll:.2f}°/кадр · {ms:.1f} мс"
            )
        lines.append(f"| {kind} | " + " | ".join(cells) + " |")
    return "\n".join(lines)


def clip_summary(rows, ways):
    lines = ["| кліп | " + " | ".join(ways) + " |", "|---|" + "---|" * len(ways)]
    for r in rows + [
        {
            "clip": "УСЕ",
            **{w: {k: np.mean([x[w][k] for x in rows]) for k in ("lost", "jit", "jit95", "roll")} for w in ways},
        }
    ]:
        cells = [
            f"{r[w]['lost']:.0f} % втр · вікно {r[w]['jit']:.1f} px/кадр (p95 {r[w]['jit95']:.1f}), "
            f"крен {r[w]['roll']:.2f}°/кадр"
            for w in ways
        ]
        lines.append(f"| {r['clip']} | " + " | ".join(cells) + " |")
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--stills", nargs="*", default=[])
    ap.add_argument("--clips", nargs="*", default=[])
    ap.add_argument("--real", default="", help="a folder with the clips of real_clips.json (a moving object, marked)")
    ap.add_argument("--only", default="", help="--real: only the segments whose name has this")
    ap.add_argument("--per-video", type=int, default=2)
    ap.add_argument("--ways", default="cam,old,tmpl,net")
    ap.add_argument("--seconds", type=float, default=8.0)
    ap.add_argument("--slow", type=float, default=1.0, help="the tracker's time × this (a busier PC)")
    ap.add_argument("--kinds", default=",".join(ALL_KINDS))
    ap.add_argument(
        "--width",
        type=int,
        default=0,
        help="made-up scenes: the view's width (1280, 1920: what a camera gives; default 640, the old bench)",
    )
    ap.add_argument("--out", default="")
    ap.add_argument("--set", default="", help="module.NAME=value,… : try other constants (tuning)")
    ap.add_argument("--clip-box", default="", help="x,y,w,h: only this part of the clips' picture")
    a = ap.parse_args(argv)
    if a.clip_box:
        global CLIP_BOX
        CLIP_BOX = tuple(int(v) for v in a.clip_box.split(","))
    ways = a.ways.split(",")
    for item in filter(None, a.set.split(",")):
        name, value = item.split("=")
        module, const = name.rsplit(".", 1)
        setattr(__import__(module), const, type(getattr(__import__(module), const))(value))
    probe = None
    if "net" in ways or "hyb" in ways:
        import neural_tracker as nt

        probe = nt.Probe()
        if not probe.run():
            print("learned tracker unavailable:", probe.why)
            ways = [w for w in ways if w not in ("net", "hyb")]
        else:
            print(f"learned tracker: {probe.device} {probe.ms:.1f} ms")
    rows, clip_rows = [], []
    if a.stills:
        stills = load_stills(a.stills, a.per_video)
        kinds = tuple(k for name in a.kinds.split(",") for k in (MOVING_KINDS if name == "moving" else (name,)))
        if a.width:
            if a.width % zt.WORK_WIDTH or "net" in ways or "hyb" in ways or "steady" in ways:
                ap.error("--width: a multiple of 320, and not with net, hyb or steady (they need the colours)")
            scenes.set_view(a.width)
        rows = synthetic(stills, ways, a.seconds, probe, a.slow, kinds, width=a.width)
        print(summary(rows, ways))
    if a.clips:
        clip_rows = real(a.clips, ways, probe, a.slow, a.seconds)
        print(clip_summary(clip_rows, [w for w in ways if w != "cam"]))
    real_rows = []
    if a.real:
        real_ways = [w for w in ways if w != "cam"]
        real_rows = annotated(a.real, real_ways, probe, a.only)
        if real_rows:
            print(real_summary(real_rows, real_ways))
    if a.out:
        out = {"synthetic": rows, "clips": clip_rows, "real": real_rows}
        Path(a.out).write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
