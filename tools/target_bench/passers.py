"""«Супровід об'єкта»: the grid «a passer crosses a clicked thing that STANDS» (the reviews of PR #987).

    python tools/target_bench/passers.py [--out rows.json] [--jobs 1] [--limit N]

324 scenes on a 640-px frame: the clicked thing 2–6 working px (216 scenes) or a bare point of the ground (108), the
passer 3–8 px, light or dark, 0.4 / 1.2 / 4 working px a frame, straight or slanting, right over the clicked place at
frame 5 / 12 / 20 / 70, at frame 70 with the camera panning, or one passer after another. Every scene is tracked twice:
as the station does it, and with the judge of motion off (`object_tracker.MOVES = 0`).

Held: at the end the mark is within 5 working px of the clicked thing and not «lost». Taken: neither held nor lost —
the mark went away with the passer (or stayed aside). «Worse with the judge»: held without it, taken with it; the
judge of motion is allowed to help, not to give the mark away: no scene is worse, the first one is a regression (the
scene that once was — the passer half over the thing at the click — is guarded by test_bench.PASSER_AT_THE_CLICK).
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from multiprocessing import get_context
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "src" / "app"))

import object_tracker as ot  # noqa: E402
import zone_tracker as zt  # noqa: E402
from test_zone_tracker import _ground  # noqa: E402

W, H, K = zt.WORK_WIDTH, 180, 2  # working px; the frame's own pixels a working pixel
FRAMES = 170
BEFORE = (
    40  # frames of the same scene before the click: the station has watched the video till then (zone_tracker.Before)
)
HELD = 5.0  # working px
WAYS = ("judge", "no judge")
THING = 235.0  # the clicked thing's brightness
_canvas = {}


def canvas(seed, k=K):
    """The ground at the frame's own size (`k` of its pixels a working pixel), softened as a camera's picture is."""
    if (seed, k) not in _canvas:
        a = np.repeat(np.repeat(_ground(seed=seed)[380:820, 300:900], k, 0), k, 1).astype(np.float32)
        p = np.pad(a, 1, mode="edge")
        _canvas[seed, k] = (p[:-2, 1:-1] + p[2:, 1:-1] + p[1:-1, :-2] + p[1:-1, 2:] + 4 * a) / 8
    return _canvas[seed, k]


def paint(frame, x, y, size, tone, k=K):
    """A square thing with a darker middle, `size` working px, at (x, y) working px."""
    ys = (np.arange(frame.shape[0]) + 0.5) / k
    xs = (np.arange(frame.shape[1]) + 0.5) / k
    for part, shade in ((size / 2, tone), (size / 5, tone - 70)):
        iy, ix = np.flatnonzero(abs(ys - y) <= part), np.flatnonzero(abs(xs - x) <= part)
        if not len(iy) or not len(ix):
            return
        frame[iy[0] : iy[-1] + 1, ix[0] : ix[-1] + 1] = shade


def _frame(case, i, k, thing, rng):
    """Frame `i` of the scene (0: the click; the frames before it have negative numbers) and where the clicked thing
    is in it (working px)."""
    seed, size, passer, tone, speed, angle, start, pan, every = case
    ground = canvas(seed, k)
    ox, oy = W / 2 + 6, H / 2 - 4
    px = int(round(pan * i * k)) / k
    x0, y0 = int((140 + px) * k), 130 * k
    frame = ground[y0 : y0 + H * k, x0 : x0 + W * k].copy()
    tx = ox - px
    if size:
        paint(frame, tx, oy, size, thing, k)
    for over in [start] if not every else range(start, FRAMES + 60, every):
        way = speed * (i - over)
        paint(frame, tx + way * np.cos(angle), oy + way * np.sin(angle), passer, tone, k)
    return np.clip(frame + rng.normal(0, 1.5, frame.shape), 0, 255).astype(np.float32), (tx, oy)


def scene(case, k=K, thing=THING):
    """The frames from the click on and where the clicked thing is in each (working px)."""
    rng = np.random.default_rng(4)
    frames, truth = zip(*(_frame(case, i, k, thing, rng) for i in range(FRAMES)))
    return list(frames), list(truth)


def before(case, k=K, thing=THING, n=BEFORE):
    """The `n` frames of the same scene right before the click, the oldest first (the passer is on its way, the
    camera pans as after it): what the station saw before the pilot clicked."""
    rng = np.random.default_rng(5)  # (its own noise: the frames from the click on stay what they were)
    return [_frame(case, i, k, thing, rng)[0] for i in range(-n, 0)]


def cases():
    """(ground, the clicked thing's size — 0: a bare point, the passer's size, its brightness, its speed, its
    direction, the frame it is over the click, the camera's pan a frame, a passer every so many frames)."""
    things = ((2, 3, 235.0), (3, 4, 60.0), (3, 5, 235.0), (3, 3, 200.0), (5, 5, 200.0), (6, 3, 60.0))
    points = ((0, 3, 235.0), (0, 5, 60.0), (0, 8, 200.0))
    for size, passer, tone in things + points:
        for speed in (0.4, 1.2, 4.0):
            for angle in (0.0, 0.8):
                for start, pan, every in ((5, 0, 0), (12, 0, 0), (20, 0, 0), (70, 0, 0), (70, 0.5, 0), (40, 0, 45)):
                    yield 3, size, passer, tone, speed, angle, start, pan, every


def low_priority():
    """The grid never takes the processor from the station flying beside it."""
    if sys.platform == "win32":
        import ctypes

        kernel = ctypes.windll.kernel32
        kernel.SetPriorityClass(kernel.GetCurrentProcess(), 0x40)  # idle


def track(case, k=K, thing=THING, ways=WAYS, seen=BEFORE):
    """The scene tracked every way of `ways`: "judge" (as the station does it: it has seen the `seen` frames before
    the click), "no judge" (the judge of motion off) and, when asked, "blind" (the judge with no frame before the
    click: a click in the video's first moment)."""
    frames, truth = scene(case, k, thing)

    def work(f):
        return f.reshape(H, k, W, k).mean((1, 3))

    small = [work(f) for f in frames]
    old = [work(f) for f in before(case, k, thing, seen)] if seen else []
    row = {"case": list(case)}
    shipped = ot.MOVES
    try:
        for way in ways:
            ot.MOVES = 0.0 if way == "no judge" else shipped
            tracker = ot.TargetTracker()
            tracker.aim(truth[0][0] / W, truth[0][1] / H)
            spent = []
            for i, (full, picture) in enumerate(zip(frames, small)):
                began = time.perf_counter()
                pos = tracker.update(picture, full, before=old if i == 0 and way == "judge" else None)
                spent.append(time.perf_counter() - began)
            end = float(np.hypot(pos[0] * W - truth[-1][0], pos[1] * H - truth[-1][1]))
            lost = bool(tracker.lost)
            row[way] = {
                "end": end,
                "lost": lost,
                "held": end <= HELD and not lost,
                "ms": float(np.median(spent[1:]) * 1000),
                "click ms": float(spent[0] * 1000),
            }
    finally:
        ot.MOVES = shipped
    return row


def summary(rows):
    """{way: {"object" | "point": (held, lost, taken)}} and the scenes the judge of motion made worse."""
    table = {}
    for way in WAYS:
        for name, pick in (("object", lambda r: r["case"][1] > 0), ("point", lambda r: r["case"][1] == 0)):
            got = [r[way] for r in rows if pick(r)]
            held, lost = sum(g["held"] for g in got), sum(g["lost"] for g in got)
            table.setdefault(way, {})[name] = (held, lost, len(got) - held - lost)
    worse = [r["case"] for r in rows if r["no judge"]["held"] and not r["judge"]["held"] and not r["judge"]["lost"]]
    return table, worse


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", default="", help="every scene's result, JSON")
    ap.add_argument("--jobs", type=int, default=1, help="processes (1: the station may be flying on this PC)")
    ap.add_argument("--limit", type=int, default=0, help="about this many scenes, evenly picked (a quick look)")
    args = ap.parse_args(argv)
    jobs = list(cases())
    if args.limit:
        jobs = jobs[:: max(1, len(jobs) // args.limit)]
    print(len(jobs), "scenes", flush=True)
    if args.jobs > 1:
        with get_context("spawn").Pool(args.jobs, initializer=low_priority) as pool:
            rows = list(pool.imap(track, jobs, chunksize=4))
    else:
        low_priority()
        rows = [track(job) for job in jobs]
    if args.out:
        Path(args.out).write_text(json.dumps(rows), encoding="utf-8")
    table, worse = summary(rows)
    for way in WAYS:
        for name, (held, lost, taken) in table[way].items():
            print(f"{way:9} {name:7} held {held:3}  lost {lost:3}  taken {taken:3}")
    print("worse with the judge:", len(worse))
    for case in worse:
        print("  ", case)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
