"""«Супровід об'єкта» on a second camera (owner 2026-12-28): pictures as a thermal camera gives them.

    python tools/target_bench/second_camera.py [--out rows.json] [--part 1/3] [--limit N]

Gray, with little texture (smooth warm and cold ground, a few roofs and a road), the sensor's noise and its fixed
pattern, hot spots standing here and there. 640x512 and smaller (384x288, 256x192: the same view on fewer pixels), 25,
10 and 5 frames a second (the camera's «Авто» may go that low). Speeds are given a SECOND, so the same thing goes five
times as far a frame at 5 frames a second as at 25. The frames reach the tracker as the station gives them
(`zone_tracker.gray_of` and `luma_of` of a decoded gray frame).

The clicked thing is hot (8 or 16 px of a 640-px frame) or faint (little warmer than the ground); it stands, goes slowly
(25 px/s) or fast (70 px/s). Alone; another hot thing passes beside it or right over it; it is hidden for a second
(under a roof); the camera pans; it drives past a standing hot spot that looks like it.

Held: at the end the mark is within 5 working px of the clicked thing and not «lost». Lost: the station says «шукаю».
Taken: neither — the mark is elsewhere (on another thing or left behind) and the station does not say so.
One process, one thread, idle priority: the station may be flying on this PC.
"""

from __future__ import annotations

import os

for _name in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS"):
    os.environ.setdefault(_name, "1")

import argparse  # noqa: E402
import json  # noqa: E402
import sys  # noqa: E402
import time  # noqa: E402
from pathlib import Path  # noqa: E402

import av  # noqa: E402
import numpy as np  # noqa: E402

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[1] / "src" / "app"))

import object_tracker as ot  # noqa: E402
import zone_tracker as zt  # noqa: E402
from passers import low_priority  # noqa: E402

BASE = 640  # the scene is given in pixels of a frame this wide («u»); a smaller camera sees the same on fewer pixels
SIZES = ((640, 512), (384, 288), (256, 192))
RATES = (25, 10, 5)  # frames a second
SPEEDS = (0.0, 25.0, 70.0)  # u a second
THINGS = ((8.0, 120.0), (16.0, 120.0), (8.0, 35.0))  # (size, u; warmer than the ground by this much, 0..255)
KINDS = (
    "alone",
    "another passes beside",
    "another passes over it",
    "hidden for a second",
    "the camera pans",
    "past a hot spot",
)
SECONDS = 6.0
MEET_S = 3.0  # the other thing is level with it / the middle of the second it is hidden / it is beside the hot spot
PAN = 40.0  # u a second
HELD = 5.0  # working px
WORLD = (1000, 1400)  # u
NOISE = 2.5  # the sensor's noise (0..255) and
PATTERN = 1.0  # … its fixed pattern (columns), the same in every frame
_ground: dict = {}


def _blur(a, sigma):
    h, w = a.shape
    ky, kx = np.fft.fftfreq(h)[:, None], np.fft.rfftfreq(w)[None, :]
    return np.fft.irfft2(np.fft.rfft2(a) * np.exp(-(kx * kx + ky * ky) * (2.0 * np.pi * np.pi) * sigma**2), (h, w))


def ground(scale):
    """The ground as a thermal camera sees it, a sample a u, softened for a camera of `scale` pixels a u."""
    if scale not in _ground:
        rng = np.random.default_rng(11)
        h, w = WORLD
        fine, wide = _blur(rng.normal(0, 1, WORLD), 14.0), _blur(rng.normal(0, 1, WORLD), 60.0)
        g = 95.0 + 10.0 * fine / fine.std() + 18.0 * wide / wide.std()
        ys, xs = np.mgrid[0:h, 0:w].astype(np.float32)
        g += 14.0 * np.exp(-(((ys - 0.35 * xs - 260.0) / 7.0) ** 2))  # a road, warmer
        for _ in range(9):  # roofs, warmer or colder
            y, x, hh, ww = rng.uniform(0, h), rng.uniform(0, w), rng.uniform(25, 60), rng.uniform(30, 80)
            g[int(y) : int(y + hh), int(x) : int(x + ww)] += rng.choice((-22.0, 25.0))
        _ground.clear()
        _ground[scale] = _blur(g, max(1.2, 0.5 / scale)).astype(np.float32)
    return _ground[scale]


def look(g, cx, cy, scale, w, h):
    """The frame's ground: its top left corner at (cx, cy) u, `scale` pixels a u."""
    gx = cx + (np.arange(w) + 0.5) / scale
    gy = cy + (np.arange(h) + 0.5) / scale
    x0, y0 = np.floor(gx).astype(int), np.floor(gy).astype(int)
    fx, fy = (gx - x0).astype(np.float32)[None, :], (gy - y0).astype(np.float32)[:, None]
    top = g[np.ix_(y0, x0)] * (1 - fx) + g[np.ix_(y0, x0 + 1)] * fx
    low = g[np.ix_(y0 + 1, x0)] * (1 - fx) + g[np.ix_(y0 + 1, x0 + 1)] * fx
    return top * (1 - fy) + low * fy


def warm(frame, x, y, size, tone):
    """A warm thing with soft edges, `size` px across, at (x, y) px of the frame."""
    r = max(size / 2.0, 0.8)
    reach = int(r * 1.6) + 2
    x0, x1 = max(0, int(x) - reach), min(frame.shape[1], int(x) + reach + 1)
    y0, y1 = max(0, int(y) - reach), min(frame.shape[0], int(y) + reach + 1)
    if x0 >= x1 or y0 >= y1:
        return
    dx = (np.arange(x0, x1) + 0.5 - x)[None, :]
    dy = (np.arange(y0, y1) + 0.5 - y)[:, None]
    frame[y0:y1, x0:x1] += tone * np.exp(-(((dx * dx + dy * dy) / (r * r)) ** 2))


def cases():
    for width, height in SIZES:
        for rate in RATES:
            for speed in SPEEDS:
                for thing in range(len(THINGS)):
                    for kind in range(len(KINDS)):
                        yield width, height, rate, speed, thing, kind


def scene(case):
    """The frames (uint8, the camera's own size) and where the clicked thing is in each (fractions of the frame)."""
    width, height, rate, speed, thing, kind = case
    size, tone = THINGS[thing]
    scale = width / BASE
    g, rng = ground(scale), np.random.default_rng(hash(case) % 2**32)
    name = KINDS[kind]
    pan = PAN if name == "the camera pans" else 0.0
    view_h = height / scale  # u
    # in the frame's middle at MEET_S; the camera hovers (sways a little) or pans
    start = (500.0 - speed * MEET_S, 480.0)
    cam0 = (500.0 - BASE / 2 - pan * MEET_S, 480.0 - view_h / 2)
    spots = []
    while len(spots) < 5:  # hot spots standing here and there, never by the thing's way
        sx, sy = rng.uniform(cam0[0], cam0[0] + BASE + pan * SECONDS), rng.uniform(cam0[1], cam0[1] + view_h)
        if abs(sy - start[1]) > 60.0:
            spots.append((sx, sy, rng.uniform(6.0, 14.0), rng.uniform(90.0, 130.0)))
    if name == "past a hot spot":
        spots.append((500.0, start[1] + 1.5 * size, size, tone))  # looks like it, beside its way (or beside it)
    pattern = rng.normal(0, PATTERN, width).astype(np.float32)[None, :]
    frames, truth = [], []
    for i in range(int(SECONDS * rate)):
        t = i / rate
        cx = cam0[0] + pan * t + 5.0 * np.sin(2 * np.pi * 0.4 * t)
        cy = cam0[1] + 4.0 * np.sin(2 * np.pi * 0.27 * t + 1.0)
        frame = look(g, cx, cy, scale, width, height)
        ox, oy = start[0] + speed * t, start[1]
        for sx, sy, ssize, stone in spots:
            warm(frame, (sx - cx) * scale, (sy - cy) * scale, ssize * scale, stone)
        shown = 0.0 if name == "hidden for a second" and abs(t - MEET_S) < 0.5 else 1.0
        warm(frame, (ox - cx) * scale, (oy - cy) * scale, size * scale, tone * shown)
        if name in ("another passes beside", "another passes over it"):
            aside = 1.5 * size if name == "another passes beside" else 0.0
            warm(frame, (ox + 50.0 * (t - MEET_S) - cx) * scale, (oy + aside - cy) * scale, 1.2 * size * scale, 120.0)
        frame = frame + pattern + rng.normal(0, NOISE, frame.shape)
        frames.append(np.clip(frame, 0, 255).astype(np.uint8))
        truth.append(((ox - cx) * scale / width, (oy - cy) * scale / height))
    return frames, truth


def track(case):
    frames, truth = scene(case)
    tracker = ot.TargetTracker()
    tracker.aim(*truth[0])
    spent, far, lost_frames = [], [], 0
    for picture, (tx, ty) in zip(frames, truth):
        decoded = av.VideoFrame.from_ndarray(picture, format="gray")
        work, luma = zt.gray_of(decoded), zt.luma_of(decoded)
        began = time.perf_counter()
        pos = tracker.update(work, luma)
        spent.append(time.perf_counter() - began)
        far.append(float(np.hypot((pos[0] - tx) * work.shape[1], (pos[1] - ty) * work.shape[0])))
        lost_frames += bool(tracker.lost)
    lost = bool(tracker.lost)
    return {
        "case": list(case),
        "end": far[-1],
        "lost": lost,
        "held": far[-1] <= HELD and not lost,
        "lost_s": lost_frames / case[2],  # seconds it said «шукаю» on the way
        "ms": float(np.median(spent[1:]) * 1000),
    }


def count(rows):
    held, lost = sum(r["held"] for r in rows), sum(r["lost"] for r in rows)
    return held, lost, len(rows) - held - lost


def summary(rows):
    """{what: {value: (held, lost, taken)}} over every way the scenes are told apart."""
    keys = (
        ("frames a second", lambda c: c[2]),
        ("size", lambda c: f"{c[0]}x{c[1]}"),
        ("speed, px/s", lambda c: c[3]),
        ("thing", lambda c: ("hot 8", "hot 16", "faint 8")[c[4]]),
        ("scene", lambda c: KINDS[c[5]]),
    )
    table = {"all": {"": count(rows)}}
    for name, pick in keys:
        for row in rows:
            table.setdefault(name, {}).setdefault(pick(row["case"]), []).append(row)
        table[name] = {value: count(got) for value, got in table[name].items()}
    return table


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", default="", help="every scene's result, JSON")
    ap.add_argument(
        "--part", default="", help="i/n: the i-th of n parts of the grid (in pieces, beside a flying station)"
    )
    ap.add_argument("--limit", type=int, default=0, help="about this many scenes, evenly picked (a quick look)")
    args = ap.parse_args(argv)
    jobs = list(cases())
    if args.limit:
        jobs = jobs[:: max(1, len(jobs) // args.limit)]
    if args.part:
        i, n = (int(v) for v in args.part.split("/"))
        jobs = jobs[i - 1 :: n]
    print(len(jobs), "scenes", flush=True)
    low_priority()
    rows = [track(job) for job in jobs]
    if args.out:
        Path(args.out).write_text(json.dumps(rows), encoding="utf-8")
    show(rows)
    return 0


def show(rows):
    for name, values in summary(rows).items():
        for value, (held, lost, taken) in values.items():
            print(f"{name:16} {value!s:24} held {held:3}  lost {lost:3}  taken {taken:3}")
    for width, height in SIZES:
        got = [r["ms"] for r in rows if r["case"][0] == width]
        if got:
            print(f"a frame, {width}x{height}: {float(np.median(got)):.1f} ms")


if __name__ == "__main__":
    raise SystemExit(main())
