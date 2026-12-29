"""«Супровід об'єкта»: the grid «the clicked thing GOES and another thing moves beside it» (the review of PR #987).

    python tools/target_bench/movers.py [--out rows.json] [--part 1/4] [--limit N]

The clicked thing, 2–5 working px (4–12 px of the frame), drives at 0.3 / 0.6 / 1 working px a frame; another thing
overtakes it (right over it, beside it, slowly, with the camera panning), comes towards it (over it, beside it), crosses
its way, or catches up and rides beside it for a while. A 640-px frame and a 1280-px one, the other thing light or dark.
Every scene is tracked twice: as the station does it, and with the judge of motion off (`object_tracker.MOVES = 0`).

Held: at the end the mark is within 5 working px of the clicked thing and not «lost». Taken: neither held nor lost —
the mark went away with the other thing (or stayed behind). «Worse with the judge»: held without it, taken with it.
The judge of motion may help, not give the mark away: this number has to be 0 on this grid, and it may not take more
than the tracker without it does. (A scene held without the judge and «lost» with it is not counted here: the station
says so.) `passers.py` asks the same of a clicked thing that stands.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[1] / "src" / "app"))

import object_tracker as ot  # noqa: E402
import passers  # noqa: E402

W, H = passers.W, passers.H  # working px
FRAMES = 200
MEET = 95  # the frame the other thing is level with the clicked one
HELD = passers.HELD
WAYS = passers.WAYS
# (name, the other's speed along the clicked thing's way — more than its own, how far aside it passes, its speed
# across, the camera's pan a frame, frames it rides beside the clicked thing)
KINDS = (
    ("overtakes over it", 0.7, 0.0, 0.0, 0.0, 0),
    ("overtakes beside", 0.7, 4.0, 0.0, 0.0, 0),
    ("overtakes slowly", 0.3, 4.0, 0.0, 0.0, 0),
    ("overtakes, the camera pans", 0.7, 0.0, 0.0, 0.5, 0),
    ("comes towards, over it", -1.4, 0.0, 0.0, 0.0, 0),
    ("comes towards, beside", -1.4, 4.0, 0.0, 0.0, 0),
    ("crosses its way", 0.0, 0.0, 0.8, 0.0, 0),
    ("rides beside it", 0.7, 4.0, 0.0, 0.0, 40),
)
# (pixels of the frame a working pixel, the clicked thing's size and brightness, the other's size and brightness)
THINGS = (
    (2, 2.0, 235.0, 4.0, 60.0),
    (2, 3.0, 235.0, 5.0, 60.0),
    (2, 3.0, 235.0, 4.0, 235.0),
    (2, 3.0, 60.0, 5.0, 235.0),
    (2, 5.0, 235.0, 5.0, 60.0),
    (2, 5.0, 235.0, 8.0, 200.0),
    (4, 2.25, 235.0, 4.5, 60.0),
    (4, 3.0, 235.0, 4.5, 60.0),
    (4, 3.0, 235.0, 4.5, 200.0),
)
SPEEDS = (0.3, 0.6, 1.0)


def cases():
    for k, size, tone, osize, otone in THINGS:
        for speed in SPEEDS:
            for kind in range(len(KINDS)):
                yield k, size, tone, osize, otone, speed, kind


def where(case, i):
    """The clicked thing and the other one in frame `i`, working px of the ground (the camera's pan not taken)."""
    _, _, _, _, _, speed, kind = case
    _, faster, aside, across, _, beside = KINDS[kind]
    x, y = 60.0 + speed * i, H / 2 - 4.0
    t = i - MEET
    # (level with it at MEET; «rides beside»: stays level for `beside` frames, then drives on)
    along = faster * (t if t < 0 else max(0, t - beside))
    return (x, y), (x + along, y + aside + across * t)


def _frame(case, i, rng):
    k, size, tone, osize, otone, _, kind = case
    pan = KINDS[kind][4]
    ground = passers.canvas(3, k)
    px = int(round(pan * i * k)) / k
    x0, y0 = int((140 + px) * k), 130 * k
    frame = ground[y0 : y0 + H * k, x0 : x0 + W * k].copy()
    (x, y), (ox, oy) = where(case, i)
    passers.paint(frame, x - px, y, size, tone, k)
    passers.paint(frame, ox - px, oy, osize, otone, k)
    return np.clip(frame + rng.normal(0, 1.5, frame.shape), 0, 255).astype(np.float32), (x - px, y)


def scene(case):
    """The frames from the click on and where the clicked thing is in each (working px)."""
    rng = np.random.default_rng(4)
    frames, truth = zip(*(_frame(case, i, rng) for i in range(FRAMES)))
    return list(frames), list(truth)


def before(case, n=passers.BEFORE):
    """The `n` frames right before the click, the oldest first: both things already drive as they do after it (the
    pilot clicks a thing that moves)."""
    rng = np.random.default_rng(5)  # (its own noise: the frames from the click on stay what they were)
    return [_frame(case, i, rng)[0] for i in range(-n, 0)]


def track(case):
    k = case[0]
    frames, truth = scene(case)
    small = [f.reshape(H, k, W, k).mean((1, 3)) for f in frames]
    old = [f.reshape(H, k, W, k).mean((1, 3)) for f in before(case)]
    row = {"case": list(case)}
    shipped = ot.MOVES
    try:
        for way in WAYS:
            ot.MOVES = shipped if way == "judge" else 0.0
            tracker = ot.TargetTracker()
            tracker.aim(truth[0][0] / W, truth[0][1] / H)
            spent, far = [], []
            for i, (full, work, (tx, ty)) in enumerate(zip(frames, small, truth)):
                began = time.perf_counter()
                pos = tracker.update(work, full, before=old if i == 0 and way == "judge" else None)
                spent.append(time.perf_counter() - began)
                far.append(float(np.hypot(pos[0] * W - tx, pos[1] * H - ty)))
            lost = bool(tracker.lost)
            row[way] = {
                "end": far[-1],
                "before": far[MEET - 25],  # (how it followed the thing before the other one came)
                "lost": lost,
                "held": far[-1] <= HELD and not lost,
                "ms": float(np.median(spent[1:]) * 1000),
            }
    finally:
        ot.MOVES = shipped
    return row


def summary(rows):
    """{way: {group: (held, lost, taken)}} — by the frame's width and by what the other thing does — and the scenes
    the judge of motion made worse."""
    groups = [("640", lambda c: c[0] == 2), ("1280", lambda c: c[0] == 4), ("all", lambda c: True)]
    groups += [(name[0], lambda c, i=i: c[6] == i) for i, name in enumerate(KINDS)]
    table = {}
    for way in WAYS:
        for name, pick in groups:
            got = [r[way] for r in rows if pick(r["case"])]
            held, lost = sum(g["held"] for g in got), sum(g["lost"] for g in got)
            table.setdefault(way, {})[name] = (held, lost, len(got) - held - lost)
    worse = [r["case"] for r in rows if r["no judge"]["held"] and not r["judge"]["held"] and not r["judge"]["lost"]]
    return table, worse


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", default="", help="every scene's result, JSON (with --part: added to what is there)")
    ap.add_argument("--part", default="", help="I/N: only the I-th of N parts (a few minutes at a time)")
    ap.add_argument("--limit", type=int, default=0, help="about this many scenes, evenly picked (a quick look)")
    args = ap.parse_args(argv)
    jobs = list(cases())
    if args.limit:
        jobs = jobs[:: max(1, len(jobs) // args.limit)]
    rows = []
    if args.part:
        i, n = (int(v) for v in args.part.split("/"))
        jobs = jobs[i - 1 :: n]
        if args.out and Path(args.out).exists():
            rows = [r for r in json.loads(Path(args.out).read_text(encoding="utf-8")) if tuple(r["case"]) not in jobs]
    print(len(jobs), "scenes", flush=True)
    passers.low_priority()
    rows += [track(job) for job in jobs]
    if args.out:
        Path(args.out).write_text(json.dumps(rows), encoding="utf-8")
    table, worse = summary(rows)
    for name in table[WAYS[0]]:
        print(
            f"{name:28}"
            + "   ".join("{}: held {:3} lost {:3} taken {:3}".format(way, *table[way][name]) for way in WAYS)
        )
    print("worse with the judge:", len(worse))
    for case in worse:
        print("  ", case[:6], KINDS[case[6]][0])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
