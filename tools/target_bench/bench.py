"""«Захват цілі» replay bench (owner 2026-12-17: «захват погано тримає ціль, картинка в області зуму ривчата»).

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

DISPLAY_S = 0.020  # a decoded frame waits this long for its moment on the screen (frame_pacing: 10–30 ms)
VIDEO_DELAY_S = 0.12  # the camera's sensor → the station's screen (camera_zone.LEAD_S)
CAM_EVERY_S = 0.2  # the camera tracker's place reaches the station this often (agent bridge, ≤5×/s)
CAM_HALF_RTT_S = 0.03
ZOOM = 3.0
WINDOW = 0.26  # the zoom window's width, part of the screen (≈ the video's width)
ON_TARGET = 0.01  # within 1 % of the frame's width
ALL_KINDS = ("hover", "shake", "yaw", "roll", "approach", "dark")


def gray_small(rgb):
    """As zone_tracker.gray_of: gray, WORK_WIDTH wide (area average)."""
    g = rgb.astype(np.float32).mean(2)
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
    if way == "old":
        return old_zone_tracker().ZoneTracker()
    if way in ("net", "hyb"):
        import neural_tracker as nt

        return nt.NeuralZoneTracker(probe.session) if way == "net" else nt.HybridTracker(probe.session)
    return zt.ZoneTracker()


def run_tracker(way, frames, aim, probe, slow=1.0, fps=scenes.FPS):
    """The tracker's thread over the frames (only the newest waits): per frame, its place (fractions) or None when it
    was never looked at, the time its place was ready, and lost."""
    tracker = make_tracker(way, probe)
    tracker.aim(*aim)
    n = len(frames)
    places = [None] * n
    ready = [math.inf] * n
    lost = [False] * n
    busy_until = -1.0
    pending = None
    k = 0
    times = []

    def take(i, start):
        nonlocal busy_until
        f = frames[i]
        inp = f if way == "net" else (gray_small(f), f) if way == "hyb" else gray_small(f)
        t0 = time.perf_counter()
        pos = tracker.update(inp)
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
        if way == "old":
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


def metrics(shown, truth):
    """On target %, lost %, centre error median (% width), jitter RMS / p95 (% of the zoom window's width)."""
    if not shown:
        return {"on": 0.0, "lost": 100.0, "err": 100.0, "jit": 0.0, "jit95": 0.0}
    errs, offs, losts = [], [], []
    for k, (fx, fy), was_lost in shown:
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
        "lost": float(np.mean(losts) * 100),
        "err": float(np.median(errs) * 100),
        "jit": float(np.sqrt((jumps**2).mean())) if len(jumps) else 0.0,
        "jit95": float(np.percentile(jumps, 95)) if len(jumps) else 0.0,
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
                    img = f.to_ndarray(format="rgb24", width=1280, height=int(round(1280 * f.height / f.width / 2) * 2))
                    stills.append((f"{p.stem[:24]}#{i}", np.ascontiguousarray(img, dtype=np.float32)))
                    break
            del s
    return stills


def _render_scene(job):
    """One made-up flight (a worker process): its frames and the target's true place in each."""
    name, still, kind, seconds, seed = job
    rng = np.random.default_rng(seed)
    target = scenes.pick_target(still, rng)
    motion = scenes.Motion(kind, still.shape[1], still.shape[0], seed=seed)
    n = int(seconds * scenes.FPS)
    frames, truth = [], []
    for k in range(n):
        t = k / scenes.FPS
        frame, view = scenes.render(still, target, motion, t, rng, prev_t=t - 0.5 / scenes.FPS)
        frames.append(frame)
        truth.append(scenes.project(target, view))
    return name, kind, frames, truth


def synthetic(stills, ways, seconds, probe, slow, kinds=ALL_KINDS, seed=1, workers=0):
    """The flights are made in worker processes; the trackers run here one after another (their timing counts)."""
    import multiprocessing as mp

    jobs = [(name, still, kind, seconds, seed) for name, still in stills for kind in kinds]
    rows = []
    workers = workers or max(1, min(6, (mp.cpu_count() or 2) - 2))

    def scenes_made(pool):
        # made a batch at a time, then tracked with the processor free: the trackers' own time decides which frames
        # they skip and when their places are ready, so no rendering may run beside them
        for i in range(0, len(jobs), workers):
            yield from pool.map(_render_scene, jobs[i : i + workers])

    with mp.get_context("spawn").Pool(workers) as pool:
        for name, kind, frames, truth in scenes_made(pool):
            n = len(frames)
            aim = (truth[0][0] / scenes.W, truth[0][1] / scenes.H)
            row = {"still": name, "kind": kind}
            runs = {}
            for way in ways:
                if way == "cam":
                    row[way] = metrics(camera_display(truth, n), truth)
                    continue
                kind_of = way
                if kind_of not in runs:
                    runs[kind_of] = run_tracker(kind_of, frames, aim, probe, slow)
                places, ready, lost, times = runs[kind_of]
                row[way] = metrics(display(way, places, ready, lost, n), truth)
                row[way]["ms"] = float(np.median(times) * 1000)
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


def clip_frames(path, start_frac, count):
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
            if k < first:
                continue
            frames.append(f.to_ndarray(format="rgb24", width=scenes.W, height=scenes.H))
            if len(frames) >= count:
                break
    return frames, fps


def zoom_jitter(frames, shown):
    """How the zoom window's picture jumps between screen refreshes (% of its width): the cut around the shown place
    in the shown frame, against the one before — only while the target is held (a lost one's window stands while the
    picture flies on: that is the loss, counted apart)."""
    side = int(round(WINDOW / ZOOM * scenes.W))
    jumps, prev = [], None
    for k, (fx, fy), was_lost in shown:
        if was_lost:
            prev = None
            continue
        g = frames[k].astype(np.float32).mean(2)
        x0 = int(round(fx * scenes.W - side / 2))
        y0 = int(round(fy * scenes.H - side / 2))
        if x0 < 0 or y0 < 0 or x0 + side > scenes.W or y0 + side > scenes.H:
            prev = None
            continue
        # the cut to a fraction of a pixel: shift by the place's own fraction (as the window's cut does)
        ox, oy = fx * scenes.W - side / 2 - x0, fy * scenes.H - side / 2 - y0
        cut = g[y0 : y0 + side + 1, x0 : x0 + side + 1]
        cut = (
            cut[:-1, :-1] * (1 - ox) * (1 - oy)
            + cut[:-1, 1:] * ox * (1 - oy)
            + cut[1:, :-1] * (1 - ox) * oy
            + cut[1:, 1:] * ox * oy
        )
        if prev is not None:
            dx, dy = _shift(prev, cut)
            jumps.append(math.hypot(dx, dy) / side * 100)
        prev = cut
    j = np.asarray(jumps) if jumps else np.zeros(1)
    return float(np.sqrt((j**2).mean())), float(np.percentile(j, 95))


def real(clips, ways, probe, slow, seconds=8.0, starts=(0.2, 0.5, 0.8)):
    """Real clips (no truth): lost %, and how the zoom window's picture jumps (its own pictures compared)."""
    rows = []
    for path in clips:
        for start in starts:
            frames, fps = clip_frames(path, start, int(seconds * 60))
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
                    runs[kind_of] = run_tracker(kind_of, frames, aim, probe, slow, fps)
                places, ready, lost, times = runs[kind_of]
                shown = display(way, places, ready, lost, len(frames), fps)
                jit, jit95 = zoom_jitter(frames, shown)
                row[way] = {"lost": float(np.mean([s[2] for s in shown]) * 100), "jit": jit, "jit95": jit95}
            rows.append(row)
            print(json.dumps(row, ensure_ascii=False), flush=True)
    return rows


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
            lost = np.mean([r[w]["lost"] for r in rs])
            jit = np.mean([r[w]["jit"] for r in rs])
            err = np.mean([r[w]["err"] for r in rs])
            cells.append(f"{on:.0f} % на цілі · {lost:.0f} % втр · похибка {err:.2f} % · трясіння {jit:.1f} %")
        lines.append(f"| {kind} | " + " | ".join(cells) + " |")
    return "\n".join(lines)


def clip_summary(rows, ways):
    lines = ["| кліп | " + " | ".join(ways) + " |", "|---|" + "---|" * len(ways)]
    for r in rows + [
        {"clip": "УСЕ", **{w: {k: np.mean([x[w][k] for x in rows]) for k in ("lost", "jit", "jit95")} for w in ways}}
    ]:
        cells = [f"{r[w]['lost']:.0f} % втр · трясіння {r[w]['jit']:.1f} % (p95 {r[w]['jit95']:.1f} %)" for w in ways]
        lines.append(f"| {r['clip']} | " + " | ".join(cells) + " |")
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--stills", nargs="*", default=[])
    ap.add_argument("--clips", nargs="*", default=[])
    ap.add_argument("--per-video", type=int, default=2)
    ap.add_argument("--ways", default="cam,old,tmpl,net")
    ap.add_argument("--seconds", type=float, default=8.0)
    ap.add_argument("--slow", type=float, default=1.0, help="the tracker's time × this (a busier PC)")
    ap.add_argument("--kinds", default=",".join(ALL_KINDS))
    ap.add_argument("--out", default="")
    ap.add_argument("--set", default="", help="module.NAME=value,… : try other constants (tuning)")
    a = ap.parse_args(argv)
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
        rows = synthetic(stills, ways, a.seconds, probe, a.slow, tuple(a.kinds.split(",")))
        print(summary(rows, ways))
    if a.clips:
        clip_rows = real(a.clips, ways, probe, a.slow, a.seconds)
        print(clip_summary(clip_rows, [w for w in ways if w != "cam"]))
    if a.out:
        out = {"synthetic": rows, "clips": clip_rows}
        Path(a.out).write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
