"""«Супровід об'єкта»: the grid «a passer at a STANDING thing in the first moments after the click» (the review of
PR #987, 2026-12-28).

    python tools/target_bench/early.py [--out rows.json] [--part 1/6] [--limit N] [--family NAME]

The pilot clicks a still thing of 2–5 working px (8–20 px of a 1280-px frame) while a passer is right at it: walking
up to it, half over it, or just stepping off it. The reviewer found a CLASS there: the judge of motion, blind for its
first 24 frames, took the passer's motion for the clicked thing's own, the mark went away with the passer and nothing
said «lost» — 33 scenes of 334, held with the judge off. The families are the reviewer's own six, and one nobody had
tried (a light passer over a dark thing):

- neighbours: the first scene found and what is next to it (0.3–0.6 px a frame, over the thing at frame 3–8);
- sizes: other sizes of the thing and the passer, four directions;
- grounds: other grounds;
- 1280: a 1280-px frame;
- leaving: the passer was right over the thing 3 or 8 frames BEFORE the click and is stepping off it;
- starts: the passer is right over the thing at frame 1 … 40;
- dark thing: the tones the other way round, a 640-px and a 1280-px frame.

Every scene has the frames BEFORE the click too (passers.before): the station watches the video before the pilot
clicks, and that is what tells a thing that comes from the clicked one. Three ways are tracked: «judge» (the station:
the judge of motion, having seen those frames), «blind» (the judge with no frame before the click: a click in the
video's first moment) and «no judge». «Worse»: held without the judge, not held with it and no «lost» said. For the
station («judge») this has to be 0; «blind» says what the frames before the click are worth.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import passers  # noqa: E402

WAYS = ("judge", "blind", "no judge")
DARK, LIGHT = 60.0, 235.0


def cases():
    """(family, pixels of the frame a working pixel, the clicked thing's brightness, then passers.cases()'s own: the
    ground, the thing's size, the passer's size, its brightness, its speed, its direction, the frame it is right over
    the click — negative: before the click —, 0, 0)."""
    for speed in (0.3, 0.4, 0.5, 0.6):
        for start in (3, 4, 5, 6, 7, 8):
            for angle in (0.0, 0.8):
                yield "neighbours", 2, LIGHT, 3, 3, 4, DARK, speed, angle, start, 0, 0
    for size, passer in ((3, 5), (3, 6), (4, 4), (4, 5), (5, 5), (5, 8), (2, 3), (2, 4)):
        for angle in (0.0, 0.8, 1.6, 3.1):
            yield "sizes", 2, LIGHT, 3, size, passer, DARK, 0.4, angle, 5, 0, 0
    for ground in (1, 2, 5, 7):
        for size, passer in ((3, 4), (5, 5)):
            for speed, start in ((0.4, 5), (0.4, 8), (0.6, 4), (0.6, 8), (1.2, 3)):
                for angle in (0.0, 0.8):
                    yield "grounds", 2, LIGHT, ground, size, passer, DARK, speed, angle, start, 0, 0
    for ground in (3, 5, 7):
        for size, passer in ((2.25, 4), (3, 4), (5, 5)):
            for speed, start in ((0.2, 10), (0.4, 5), (0.4, 8), (0.6, 4)):
                yield "1280", 4, LIGHT, ground, size, passer, DARK, speed, 0.0, start, 0, 0
    for ground in (3, 5, 7):
        for size, passer, tone in ((3, 4, DARK), (5, 5, DARK), (3, 5, 200.0)):
            for speed, start in ((0.4, -3), (0.4, -8), (0.8, -3)):
                for angle in (0.0, 0.8):
                    yield "leaving", 2, LIGHT, ground, size, passer, tone, speed, angle, start, 0, 0
    for ground in (3, 5):
        for size, passer, tone in ((3, 4, DARK), (5, 5, DARK), (3, 5, 200.0)):
            for speed in (0.4, 0.8):
                for start in (1, 10, 15, 20, 25, 30, 40):
                    yield "starts", 2, LIGHT, ground, size, passer, tone, speed, 0.0, start, 0, 0
    for k, ground in ((2, 3), (2, 5), (4, 3)):
        for size, passer in ((3, 4), (5, 5)):
            for speed, start in ((0.4, 5), (0.4, 8), (0.6, 3), (0.4, -3), (0.4, 1)):
                for angle in (0.0, 0.8):
                    yield "dark thing", k, DARK, ground, size, passer, LIGHT, speed, angle, start, 0, 0


FAMILIES = tuple(dict.fromkeys(case[0] for case in cases()))


def track(case, ways=WAYS):
    family, k, thing, *scene = case
    row = passers.track(tuple(scene), k, thing, ways)
    row["case"] = list(case)
    return row


def summary(rows, ways=WAYS):
    """{family: {way: (held, lost, taken)}} and, for each way with the judge, the scenes it made worse: held without
    the judge, taken with it, nothing said."""
    table, worse = {}, {way: [] for way in ways if way != "no judge"}
    for row in rows:
        for way in ways:
            got = table.setdefault(row["case"][0], {}).setdefault(way, [0, 0, 0])
            got[0 if row[way]["held"] else 1 if row[way]["lost"] else 2] += 1
        for way in worse:
            if row["no judge"]["held"] and not row[way]["held"] and not row[way]["lost"]:
                worse[way].append(row["case"])
    return table, worse


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", default="", help="every scene's result, JSON (with --part: added to what is there)")
    ap.add_argument("--part", default="", help="I/N: only the I-th of N parts (a few minutes at a time)")
    ap.add_argument("--limit", type=int, default=0, help="about this many scenes, evenly picked (a quick look)")
    ap.add_argument("--family", default="", help="only this family")
    ap.add_argument("--ways", default=",".join(WAYS), help="the ways to track, of: " + ", ".join(WAYS))
    args = ap.parse_args(argv)
    ways = tuple(way for way in WAYS if way in args.ways.split(","))
    jobs = [case for case in cases() if not args.family or case[0] == args.family]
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
    for job in jobs:
        rows.append(track(job, ways))
        if args.out:
            Path(args.out).write_text(json.dumps(rows), encoding="utf-8")
    table, worse = summary(rows, ways)
    for family, got in table.items():
        print(f"{family:11}" + "   ".join("{}: held {:3} lost {:3} taken {:3}".format(way, *got[way]) for way in ways))
    for way, found in worse.items():
        print(f"worse with the judge ({way}):", len(found))
        for case in found:
            print("  ", case)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
