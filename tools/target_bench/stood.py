"""«Супровід об'єкта»: the grid «the clicked thing STOOD at the click and then drove off» (the review of PR #987).

    python tools/target_bench/stood.py [--stills fox.webm forest.webm city.webm] [--out rows.json] [--part 1/8]
                                       [--limit N] [--width 640|1280] [--first] [--near] [--clicks N]

A vehicle of 2 / 4 / 6 working px (the bench's own, scenes.Mover: longer than wide, with glass and a roof) stands
before the click and 0.5 s after it, then drives off along an arc at 0.08 … 2 working px a frame, a 640-px frame and
a 1280-px one; at 0.2 and 1 px a frame also with the camera trembling (scenes' «vibe»), at 0.5 px a frame also standing
2 and 5 s after the click. Nine scenes a ground, size and width.

The grounds. `--stills`: frames of real videos, as bench.py takes them (the first frame of each). With the bench's
three (fox, forest, city) the scenes of 0.08 / 0.2 / 0.5 px a frame, hover, 0.5 s are the 54 the class was found and
measured on (`--first`: only those): the thing clicked there is a PART of the vehicle, and what the judge of motion
made of the rest of it kept the mark where the vehicle had stood, or sent it back there. Without `--stills`: four
made-up grounds (smooth, a field, yards — the field with soft-edged roofs —, a town with hard edges and things the
size of a vehicle: there a 2-px thing is not held by any way). They need no video, but the class does not show on
them: the code before the cure holds them as the cured one does. They guard what a made-up ground can.

Three ways are tracked, as in early.py: «judge» (the station: the judge of motion, having seen the frames before the
click), «blind» (the judge with no frame before the click) and «no judge» (`object_tracker.MOVES = 0`).

A frame is «hit» when the mark is within half the thing's length (not less than 1 % of the width) of its middle,
«lost» when the tracker says so, «wrong» when neither: the mark is somewhere else and nothing says it. «Held»: hit in
most of the last half second. «Worse with the judge»: held without it and neither held nor «lost» with it, or wrong
in 15 points more of the frames than without it. The judge of motion may help, not make it worse.

ONE scene a cell says little about a small thing on ground that looks like it, the camera trembling: there the mark is
lost at one moment or held to the end, and which of the two a pixel of the click decides (640, fox, a 5-px car at
0.3 px a frame, clicked at its middle and a frame pixel to each side: 93, 10, 98, 11, 94 % hit with no judge at all).
`--clicks N` (1 … 9) tracks every scene N times, the click a frame pixel aside each time (CLICKS), and gives the mean —
and every click's own hit %, to see the spread. `--near`: the cells that spread shows on, instead of the grid above:
the camera trembling, 3 … 6 working px, 0.2 / 0.3 / 0.5 px a frame, standing 0.5 and 2 s. With five clicks a cell's
mean still wanders some ten points by chance: a cell is «worse with the judge» only beyond that (NEAR_WORSE), a whole
group of them is compared by its mean over all its cells.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[1] / "src" / "app"))

import bench  # noqa: E402
import object_tracker as ot  # noqa: E402
import passers  # noqa: E402
import scenes  # noqa: E402
import zone_tracker as zt  # noqa: E402

WAYS = ("judge", "blind", "no judge")
GROUNDS = ("smooth", "field", "yards", "town")
SIZES = (2, 4, 6)  # the vehicle's length, working px
SPEEDS = (0.08, 0.2, 0.5, 1.0, 2.0)  # working px a frame
DRIVES = 5.5  # seconds it drives after it stood (the first measurement's: 6 s, the first half second standing)
LAST = 30  # frames at the end that say whether the mark was held
# the clicks of one scene: its middle, then a frame pixel aside (--clicks N takes the first N)
CLICKS = ((0, 0), (1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (-1, -1), (1, -1), (-1, 1))
NEAR_WORSE = 10.0  # points of the mean hit a cell of --near is below «no judge» to be named
_grounds = {}


def ground(name):
    """A made-up picture of the ground from above, 1280×720 RGB: «smooth» (snow, water: big soft spots only), «field»
    (spots of every size), «yards» (the field with roofs a little lighter or darker than it) or «town» (roofs and
    roads of any brightness: hard edges, things the size of a vehicle). A video's frame given with --stills is taken
    by its name."""
    if name not in _grounds:
        rng = np.random.default_rng({"smooth": 11, "field": 12, "town": 13, "yards": 14}[name])
        h, w = 720, 1280

        def spots(scale, weight):
            small = rng.random((h // scale + 2, w // scale + 2))
            big = np.kron(small, np.ones((scale, scale)))[:h, :w]
            for _ in range(2):  # no hard grid
                big = (big + np.roll(big, 1, 0) + np.roll(big, -1, 0) + np.roll(big, 1, 1) + np.roll(big, -1, 1)) / 5
            return weight * big

        if name == "smooth":
            img = 110 + spots(96, 50.0) + spots(32, 14.0)
        else:
            img = 30 + spots(64, 70.0) + spots(16, 45.0) + spots(4, 28.0)
        if name == "town":
            for _ in range(260):  # roofs, yards, parked things
                bw, bh = int(rng.integers(5, 70)), int(rng.integers(5, 50))
                x, y = int(rng.integers(0, w - bw)), int(rng.integers(0, h - bh))
                img[y : y + bh, x : x + bw] = rng.uniform(30, 230)
            for _ in range(5):  # roads
                y = int(rng.integers(40, h - 60))
                img[y : y + int(rng.integers(8, 16))] = rng.uniform(70, 120)
        if name == "yards":
            for _ in range(140):
                bw, bh = int(rng.integers(10, 70)), int(rng.integers(10, 50))
                x, y = int(rng.integers(0, w - bw)), int(rng.integers(0, h - bh))
                img[y : y + bh, x : x + bw] = img[y : y + bh, x : x + bw].mean() + rng.uniform(-60, 60)
        tint = np.array([1.0, 1.02, 0.96], np.float32)
        _grounds[name] = np.ascontiguousarray(np.clip(img, 5, 250)[..., None].astype(np.float32) * tint)
    return _grounds[name]


def stills(paths):
    """The first frame of each video (or the picture) becomes a ground named as the file; their names."""
    names = []
    for name, picture in bench.load_stills(paths, 1):
        names.append(name.split("#")[0])
        _grounds[names[-1]] = np.ascontiguousarray(picture, dtype=np.float32)
    return tuple(names)


def first(case):
    """One of the scenes the class was found on (with the bench's fox, forest and city: the 54)."""
    return case[3] <= 0.5 and case[4] == 0.5 and case[5] == "hover"


def cases(grounds=GROUNDS):
    """(the frame's width, ground, the vehicle's length in working px, its speed in working px a frame, seconds it
    stands after the click, the camera: «hover» or «vibe»)."""
    for width in (640, 1280):
        for name in grounds:
            for px in SIZES:
                for speed in SPEEDS:
                    yield width, name, px, speed, 0.5, "hover"
                for speed in (0.2, 1.0):
                    yield width, name, px, speed, 0.5, "vibe"
                for stands in (2.0, 5.0):
                    yield width, name, px, 0.5, stands, "hover"


def near(grounds=GROUNDS):
    """The cells one scene says little about (--near): the camera trembling, a small thing, slow, from standing."""
    for width in (640, 1280):
        for name in grounds:
            for px in (3, 4, 5, 6):
                for speed in (0.2, 0.3, 0.5):
                    for stands in (0.5, 2.0):
                        yield width, name, px, speed, stands, "vibe"


def scene(case):
    """The frames from the click on (gray, the frame's own size), where the vehicle's middle is in each (px of the
    frame) and the frames right before the click."""
    width, name, px, speed, stands, cam = case
    kind = "stood-%s-%s-%s-%s" % (px, speed, stands, cam)
    scenes.MOVING[kind] = {
        "cam": cam,
        "size": px / zt.WORK_WIDTH,
        "speed": speed * scenes.FPS / zt.WORK_WIDTH,
        "stops": ((-5.0, stands),),
    }
    view = scenes.W
    try:
        job = (name, ground(name), kind, stands + DRIVES, 1, width)
        _, _, frames, truth, _ = bench._render_scene(job)
        before = bench._render_before(job)
    finally:
        del scenes.MOVING[kind]
        scenes.set_view(view)
    return frames, truth, before


def track(case, ways=WAYS, clicks=1):
    """One scene, each way: the hit / lost / wrong % of its frames. `clicks` > 1: tracked that many times, the click
    a frame pixel aside each time (CLICKS) — the means, «each»: every click's hit %, held and said: by most clicks."""
    px = case[2]
    frames, truth, before = scene(case)
    h, w = frames[0].shape[:2]
    small = [bench.gray_small(f) for f in frames]
    old = [bench.gray_small(f) for f in before]
    near = max(0.01, px / zt.WORK_WIDTH / 2)
    real = np.array(truth)
    row = {"case": list(case)}
    shipped = ot.MOVES
    try:
        lumas = [bench.luma(full) for full in frames]
        for way in ways:
            ot.MOVES = 0.0 if way == "no judge" else shipped
            each = []
            for dx, dy in CLICKS[:clicks]:
                tracker = ot.TargetTracker()
                tracker.aim((truth[0][0] + dx) / w, (truth[0][1] + dy) / h)
                got = np.zeros((len(frames), 3))
                for i, (luma, work) in enumerate(zip(lumas, small)):
                    pos = tracker.update(work, luma, old if i == 0 and way != "blind" else None)
                    got[i] = (pos[0], pos[1], tracker.lost)
                far = np.hypot(got[:, 0] - real[:, 0] / w, (got[:, 1] - real[:, 1] / h) * h / w)[1:]
                lost = got[1:, 2] > 0.5
                hit = far <= near
                each.append(
                    {
                        "hit": float(hit.mean() * 100),
                        "lost": float(lost.mean() * 100),
                        "wrong": float((~hit & ~lost).mean() * 100),
                        "end": float(hit[-LAST:].mean() * 100),
                        "held": bool(hit[-LAST:].mean() >= 0.5),
                        "said": bool(lost[-LAST:].mean() >= 0.5),
                    }
                )
            row[way] = {key: float(np.mean([one[key] for one in each])) for key in ("hit", "lost", "wrong", "end")}
            row[way]["held"] = bool(2 * sum(one["held"] for one in each) > len(each))
            row[way]["said"] = bool(2 * sum(one["said"] for one in each) > len(each))
            if clicks > 1:
                row[way]["each"] = [one["hit"] for one in each]
    finally:
        ot.MOVES = shipped
    return row


def worse(row, way="judge", alone="no judge"):
    """The judge made this scene worse and nothing said so."""
    got, bare = row[way], row[alone]
    return (bare["held"] and not got["held"] and not got["said"]) or got["wrong"] > bare["wrong"] + 15.0


def summary(rows, ways=WAYS, grounds=GROUNDS):
    """{group: {way: (mean hit %, mean lost %, mean wrong %, scenes held)}} and the scenes each way made worse."""
    groups = [("all", lambda c: True)]
    groups += [(str(v), lambda c, v=v: c[0] == v) for v in (640, 1280)]
    groups += [(v, lambda c, v=v: c[1] == v) for v in grounds]
    groups += [("%d px" % v, lambda c, v=v: c[2] == v) for v in SIZES]
    groups += [("%s px a frame" % v, lambda c, v=v: c[3] == v) for v in SPEEDS]
    groups += [("stands %s s" % v, lambda c, v=v: c[4] == v) for v in (0.5, 2.0, 5.0)]
    groups += [(v, lambda c, v=v: c[5] == v) for v in ("hover", "vibe")]
    table = {}
    for name, pick in groups:
        mine = [r for r in rows if pick(r["case"])]
        if not mine:
            continue
        table[name] = {
            way: (
                float(np.mean([r[way]["hit"] for r in mine])),
                float(np.mean([r[way]["lost"] for r in mine])),
                float(np.mean([r[way]["wrong"] for r in mine])),
                sum(r[way]["held"] for r in mine),
                len(mine),
            )
            for way in ways
        }
    bad = {way: [r for r in rows if worse(r, way)] for way in ways if way != "no judge"}
    return table, bad


def near_table(rows, ways=WAYS):
    """The --near grid as text: every cell's mean hit % each way and every click's own, the cells a way is more than
    NEAR_WORSE points below «no judge» in, and the mean over all the cells."""
    lines, below = [], {way: 0 for way in ways}
    for r in rows:
        bare = r["no judge"]["hit"]
        text = "%-38s" % (tuple(r["case"]),)
        for way in ways:
            text += " %s %3.0f (%s)" % (way, r[way]["hit"], " ".join("%.0f" % v for v in r[way].get("each", [])))
            if r[way]["hit"] < bare - NEAR_WORSE:
                below[way] += 1
                text += " BELOW"
        lines.append(text)
    if rows:
        lines.append(
            "mean of %d cells: " % len(rows)
            + ", ".join("%s %.1f" % (way, np.mean([r[way]["hit"] for r in rows])) for way in ways)
        )
        lines.append(
            "cells more than %.0f below «no judge»: " % NEAR_WORSE
            + ", ".join("%s %d" % (way, below[way]) for way in ways if way != "no judge")
        )
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", default="", help="every scene's result, JSON (with --part: added to what is there)")
    ap.add_argument("--part", default="", help="I/N: only the I-th of N parts (a few minutes at a time)")
    ap.add_argument("--limit", type=int, default=0, help="about this many scenes, evenly picked (a quick look)")
    ap.add_argument("--width", type=int, default=0, help="only the frames this wide")
    ap.add_argument("--stills", nargs="*", default=[], help="videos or pictures for the ground (not the made-up ones)")
    ap.add_argument("--first", action="store_true", help="only the scenes the class was found on")
    ap.add_argument("--near", action="store_true", help="the cells one scene says little about (trembling camera)")
    ap.add_argument("--clicks", type=int, default=1, help="track every scene this many times, a pixel aside (1 … 9)")
    args = ap.parse_args(argv)
    grounds = stills(args.stills) if args.stills else GROUNDS
    jobs = [c for c in (near if args.near else cases)(grounds) if not args.width or c[0] == args.width]
    clicks = min(max(args.clicks, 1), len(CLICKS))
    if args.first:
        jobs = [c for c in jobs if first(c)]
    if args.limit:
        jobs = jobs[:: max(1, len(jobs) // args.limit)]
    rows = []
    if args.part:
        i, n = (int(v) for v in args.part.split("/"))
        jobs = jobs[i - 1 :: n]
    if args.out and Path(args.out).exists():
        mine = {tuple(j) for j in jobs}
        rows = [r for r in json.loads(Path(args.out).read_text(encoding="utf-8")) if tuple(r["case"]) not in mine]
    print(len(jobs), "scenes", flush=True)
    passers.low_priority()
    for job in jobs:
        rows.append(track(job, clicks=clicks))
        if args.out:
            Path(args.out).write_text(json.dumps(rows), encoding="utf-8")
    if args.near:
        print(near_table(rows))
        return 0
    table, bad = summary(rows, grounds=grounds)
    print("%-18s" % "" + "".join("%-26s" % way for way in WAYS) + " (hit/lost/wrong %, held of scenes)")
    for name, got in table.items():
        print("%-18s" % name + "".join("%3.0f/%2.0f/%2.0f  %3d of %-8d" % got[way] for way in WAYS))
    for way, found in bad.items():
        print("worse with «%s»: %d" % (way, len(found)))
        for r in found:
            print(
                "  ",
                r["case"],
                "%.0f/%.0f/%.0f" % (r[way]["hit"], r[way]["lost"], r[way]["wrong"]),
                "alone",
                "%.0f/%.0f/%.0f" % (r["no judge"]["hit"], r["no judge"]["lost"], r["no judge"]["wrong"]),
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
