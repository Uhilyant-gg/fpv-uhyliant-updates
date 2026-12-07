"""Where the floating windows of the flight screen stand: never one over another (owner's rule).

Pure functions, no Qt. A window is (x, y, w): its left and top edges and its width as fractions of the flight
area (the area under the flight bar, right of the side panel); its height follows from the 16:9 picture:
h = w * 9 / 16 * aspect, aspect = the area's width / height. A missing window (closed, or in its own Windows
window) is None in the lists and takes no room.

What the station does with them:
- a new window: the first free place, top-right then down, then the next column to the left (the zone starts
  bottom-right, `next_spot`); no room: every window gets smaller together, then they are tiled (`settle`);
- the pilot drops a window: it snaps to the edges and to the other windows; where it lands it stays, the windows
  it would cover move aside (onto its old place when it was dropped right onto one: they swap), and only when they
  have no room anywhere it goes to the free place nearest to the drop itself (`drop`);
- «Вільне розміщення» on: a dropped window stays exactly where it was put, and only when it would cover another one
  it stops right next to it; the others never move (`free_drop`);
- the pilot resizes a window: never past its neighbours or the area's edges (`max_width`);
- the area changes its shape, or saved places overlap: moved apart, smaller together if needed, tiled as the last
  resort (`settle`).
"""

from __future__ import annotations

import math

MIN_WIDTH, MAX_WIDTH = 0.12, 0.7
DEFAULT_WIDTH = 0.3
GAP = 0.006  # between two windows (fractions of the area's width; the same fraction of its height)
MARGIN = 0.01  # from the area's edges for a window the station places
SNAP = 0.012  # a dropped window closer than this to an edge or another window's side sticks to it
EPS = 1e-9


def height(w, aspect):
    """A 16:9 window's height as a fraction of the area's height."""
    return w * 9 / 16 * aspect


def widest(aspect):
    """The widest a window may be: MAX_WIDTH, and never taller than the area."""
    return min(MAX_WIDTH, 1 / (9 / 16 * aspect))


def _box(rect, aspect):
    x, y, w = rect
    return x, y, w, height(w, aspect)


def overlap(a, b, aspect, gap=GAP):
    """The two windows touch (closer than the gap)."""
    ax, ay, aw, ah = _box(a, aspect)
    bx, by, bw, bh = _box(b, aspect)
    return (
        ax < bx + bw + gap - EPS and bx < ax + aw + gap - EPS and ay < by + bh + gap - EPS and by < ay + ah + gap - EPS
    )


def on_screen(rect, aspect):
    x, y, w, h = _box(rect, aspect)
    return x >= -EPS and y >= -EPS and x + w <= 1 + EPS and y + h <= 1 + EPS


def is_free(rect, others, aspect):
    return on_screen(rect, aspect) and all(not overlap(rect, o, aspect) for o in others if o is not None)


def no_overlaps(rects, aspect):
    shown = [r for r in rects if r is not None]
    return all(on_screen(r, aspect) for r in shown) and all(
        not overlap(a, b, aspect) for i, a in enumerate(shown) for b in shown[i + 1 :]
    )


def _clamp_rect(x, y, w, aspect):
    w = max(min(w, widest(aspect)), 0.0)
    h = height(w, aspect)
    return min(max(x, 0.0), 1.0 - w), min(max(y, 0.0), max(1.0 - h, 0.0)), w


def _spots(target, w, others, aspect):
    """Places worth trying for a window of width w: the wanted one, the corners, and next to every other window."""
    tx, ty = target
    h = height(w, aspect)
    xs = {tx, 0.0, 1.0 - w, MARGIN, 1.0 - w - MARGIN}
    ys = {ty, 0.0, 1.0 - h, MARGIN, 1.0 - h - MARGIN}
    for o in others:
        if o is None:
            continue
        ox, oy, ow, oh = _box(o, aspect)
        xs |= {ox, ox + ow + GAP, ox - w - GAP, ox + ow - w}
        ys |= {oy, oy + oh + GAP, oy - h - GAP, oy + oh - h}
    return {_clamp_rect(cx, cy, w, aspect)[:2] for cx in xs for cy in ys}


def nearest_free(target, w, others, aspect):
    """The free place for a window of width w nearest to target (x, y); None when there is none."""
    w = min(w, widest(aspect))
    spots = [p for p in _spots(target, w, others, aspect) if is_free((p[0], p[1], w), others, aspect)]
    if not spots:
        return None
    x, y = min(spots, key=lambda p: ((p[0] - target[0]) ** 2 + (p[1] - target[1]) ** 2, -p[0], p[1]))
    return x, y, w


def fit(rect, others, aspect, shrink=True):
    """rect where it is when free, else the nearest free place; a bit smaller (down to MIN_WIDTH) when nothing is free
    at its size. None: no room even at the smallest size."""
    x, y, w = _clamp_rect(*rect, aspect)
    w = max(w, min(MIN_WIDTH, widest(aspect)))
    while True:
        spot = nearest_free((x, y), w, others, aspect)
        if spot is not None:
            return spot
        if not shrink or w <= MIN_WIDTH + EPS:
            return None
        w = max(MIN_WIDTH, w * 0.85)


def snap(rect, others, aspect, threshold=SNAP):
    """A dropped window sticks to the area's edges and to the sides of the other windows near it."""
    x, y, w = _clamp_rect(*rect, aspect)
    h = height(w, aspect)
    xs, ys = [0.0, 1.0 - w], [0.0, 1.0 - h]
    for o in others:
        if o is None:
            continue
        ox, oy, ow, oh = _box(o, aspect)
        xs += [ox + ow + GAP, ox - w - GAP, ox, ox + ow - w]
        ys += [oy + oh + GAP, oy - h - GAP, oy, oy + oh - h]
    bx = min(xs, key=lambda c: abs(c - x))
    by = min(ys, key=lambda c: abs(c - y))
    if abs(bx - x) <= threshold:
        x = bx
    if abs(by - y) <= threshold * aspect:
        y = by
    return _clamp_rect(x, y, w, aspect)


def next_spot(rects, w, aspect, from_bottom=False):
    """Where a new window goes (owner decision): the first in the top-right corner, each next one right under the one
    before; when the column is full, a new column to its left. The zone window starts in the bottom-right corner (the
    top-right corner is kept for the camera's own USB picture, owner 2026-12-07). None: no free place at that size."""
    w = min(w, widest(aspect))
    h = height(w, aspect)
    others = [r for r in rects if r is not None]
    x = 1 - w - MARGIN
    while x >= -EPS:
        if from_bottom:
            y = 1 - h - MARGIN
            while y >= -EPS:
                if is_free((x, y, w), others, aspect):
                    return x, y, w
                above = [
                    oy - h - GAP
                    for ox, oy, ow, oh in (_box(o, aspect) for o in others)
                    if ox < x + w and x < ox + ow and oy - h - GAP < y
                ]
                y = max(above) if above else y - h - GAP
        else:
            y = MARGIN
            while y + h <= 1 + EPS:
                if is_free((x, y, w), others, aspect):
                    return x, y, w
                # Right under the lowest window that is in the way in this column.
                below = [
                    oy + oh + GAP
                    for ox, oy, ow, oh in (_box(o, aspect) for o in others)
                    if ox < x + w and x < ox + ow and oy + oh + GAP > y
                ]
                y = min(below) if below else y + h + GAP
        x -= w + GAP
    return None


def tile(count, aspect, cap=DEFAULT_WIDTH):
    """The last resort: count windows of one size in a grid from the top-right corner down, columns to the left; the
    biggest size that fits (on a tiny area smaller than MIN_WIDTH: no overlap comes first)."""
    if count <= 0:
        return []
    k = 9 / 16 * aspect
    best = None
    for cols in range(1, count + 1):
        rows = math.ceil(count / cols)
        w = min(
            cap,
            widest(aspect),
            (1 - 2 * MARGIN - (cols - 1) * GAP) / cols,
            (1 - 2 * MARGIN - (rows - 1) * GAP) / rows / k,
        )
        if best is None or w > best[0] + EPS:
            best = (w, cols, rows)
    w, cols, rows = best
    h = height(w, aspect)
    return [(1 - MARGIN - w - (i // rows) * (w + GAP), MARGIN + (i % rows) * (h + GAP), w) for i in range(count)]


def settle(rects, aspect, order=None):
    """Every window on the area and apart from the others. The windows earlier in `order` keep their place first
    (the one used last); those in the way move to the nearest free place; when one has no room, every window gets
    smaller together (never below MIN_WIDTH) and it is tried again; at last they are tiled."""
    indices = [i for i, r in enumerate(rects) if r is not None]
    order = [i for i in (order or []) if i in indices] + [i for i in indices if i not in (order or [])]
    if not order:
        return list(rects)
    scale = 1.0
    while True:
        placed = list(rects)
        for i in order:
            placed[i] = None
        ok = True
        for i in order:
            x, y, w = rects[i]
            w = max(min(w * scale, widest(aspect)), min(MIN_WIDTH, w))
            spot = fit((x, y, w), placed, aspect, shrink=False)
            if spot is None:
                ok = False
                break
            placed[i] = spot
        if ok:
            return placed
        if all(rects[i][2] * scale <= MIN_WIDTH + EPS for i in order):
            break
        scale *= 0.9
    out = list(rects)
    for i, spot in zip(order, tile(len(order), aspect, cap=max(rects[i][2] for i in order))):
        out[i] = spot
    return out


def drop(index, rect, rects, aspect, old=None):
    """The pilot dropped window `index` at rect (moved or resized). It stays there (snapped); the windows it would
    cover move aside: a window it was dropped right onto (the drop's middle inside it) goes to its old place when that
    is free (they swap), any other to the free place nearest to where it was, a bit smaller if needed. When they have no
    room, the dropped window goes to the free place nearest to the drop instead, and the others stay."""
    out = list(rects)
    out[index] = None
    others = [r for r in out if r is not None]
    x, y, w = _clamp_rect(rect[0], rect[1], max(min(rect[2], widest(aspect)), min(MIN_WIDTH, widest(aspect))), aspect)
    x, y, w = snap((x, y, w), others, aspect)
    out[index] = (x, y, w)
    covered = [j for j, r in enumerate(rects) if j != index and r is not None and overlap(out[index], r, aspect)]
    if not covered:
        return out
    cx, cy = x + w / 2, y + height(w, aspect) / 2
    moved = list(out)
    for j in covered:
        moved[j] = None
    for j in sorted(covered, key=lambda j: -_area_over(out[index], rects[j], aspect)):
        jx, jy, jw, jh = _box(rects[j], aspect)
        target = (jx, jy)
        if old is not None and jx <= cx <= jx + jw and jy <= cy <= jy + jh:
            target = (old[0], old[1])  # dropped right onto it: it takes the dropped window's old place
        spot = fit((target[0], target[1], jw), moved, aspect)
        if spot is None:
            break
        moved[j] = spot
    else:
        return moved
    # No room to move them aside: the dropped window takes the free place nearest to the drop.
    keep = list(rects)
    keep[index] = None
    spot = fit((x, y, w), keep, aspect)
    if spot is None:
        keep[index] = (x, y, w)
        return settle(keep, aspect, order=[j for j in range(len(rects)) if j != index] + [index])
    keep[index] = spot
    return keep


def free_drop(index, rect, rects, aspect):
    """«Вільне розміщення» (owner, 2026-12-07: «вільне розміщення не прибирати, просто прибрати накладання»): the
    dropped window stays exactly where and as big as the pilot put it (no snapping); only when it would lie over another
    window it stops at the nearest free place next to it (its side against the neighbour's). The others never move."""
    out = list(rects)
    out[index] = None
    w = max(min(rect[2], widest(aspect)), min(MIN_WIDTH, widest(aspect)))
    x, y, w = _clamp_rect(rect[0], rect[1], w, aspect)
    spot = fit((x, y, w), out, aspect)
    if spot is None:  # no room at all, even small: the others make room the usual way
        out[index] = (x, y, w)
        return settle(out, aspect, order=[j for j in range(len(rects)) if j != index] + [index])
    out[index] = spot
    return out


def _area_over(a, b, aspect):
    ax, ay, aw, ah = _box(a, aspect)
    bx, by, bw, bh = _box(b, aspect)
    return max(0.0, min(ax + aw, bx + bw) - max(ax, bx)) * max(0.0, min(ay + ah, by + bh) - max(ay, by))


def max_width(index, right, top, rects, aspect):
    """Resizing by the bottom-left corner (the top-right corner stays): the widest the window may grow before it
    touches a neighbour or leaves the area."""
    others = [r for j, r in enumerate(rects) if j != index and r is not None]
    cap = min(widest(aspect), right, (1 - top) / (9 / 16 * aspect))

    def fits(w):
        return all(not overlap((right - w, top, w), o, aspect) for o in others)

    low = min(MIN_WIDTH, cap)
    if not fits(low):
        return low
    if fits(cap):
        return cap
    high = cap
    for _ in range(40):
        mid = (low + high) / 2
        if fits(mid):
            low = mid
        else:
            high = mid
    return low
