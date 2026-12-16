"""Where the floating windows of the flight screen stand: never one over another (owner's rule).

Pure functions, no Qt. A window is (x, y, w) or (x, y, w, h): its left and top edges, its width and height as
fractions of the flight area (the area under the flight bar, right of the side panel). Without h it is 16:9 (as every
window starts): h = w * 9 / 16 * aspect, aspect = the area's width / height; with h the pilot gave it its own shape
(owner 2026-12-16: any proportions). A missing window (closed, or in its own Windows
window) is None in the lists and takes no room.

What the station does with them:
- a new window: the first free place, top-right then down, then the next column to the left (`next_spot`); no room: every window gets smaller together, then they are tiled (`settle`);
- the pilot drops a window: it snaps to the edges and to the other windows; where it lands it stays, the windows
  it would cover move aside (onto its old place when it was dropped right onto one: they swap), and only when they
  have no room anywhere it goes to the free place nearest to the drop itself (`drop`);
- the pilot resizes a window (unlocked) by any edge or corner: each moving edge sticks to the area's edges and to
  the other windows' edges and never goes past a neighbour (`resize`);
- the area changes its shape, or saved places overlap: moved apart, smaller together if needed, tiled as the last
  resort (`settle`).
"""

from __future__ import annotations

import math

MIN_WIDTH, MAX_WIDTH = 0.12, 0.7
DEFAULT_WIDTH = 0.3
# Flush (owner 2026-12-10: «мапа і потоки відео відкриваються вверху справа в самому кутку без щілей»): no slit
# between two windows nor between a window and the area's edges; touching is not overlapping.
GAP = 0.0  # between two windows (fractions of the area's width; the same fraction of its height)
MARGIN = 0.0  # from the area's edges for a window the station places
OLD_MARGIN = (
    0.011  # up to 2.1.15 the station left 0.01 from the edges and 0.006 between windows: such a place is flushed
)
SNAP = 0.007  # an edge closer than this (≈10 px on a laptop) to an area's or a window's edge sticks to it
EPS = 1e-9
TOUCH = 1e-5  # windows this close count as touching, not overlapping (places are stored rounded to 6 decimals)


def height(w, aspect):
    """A 16:9 window's height as a fraction of the area's height."""
    return w * 9 / 16 * aspect


def widest(aspect):
    """The widest a window may be: MAX_WIDTH, and never taller than the area."""
    return min(MAX_WIDTH, 1 / (9 / 16 * aspect))


def _box(rect, aspect):
    x, y, w = rect[:3]
    return x, y, w, rect[3] if len(rect) > 3 else height(w, aspect)


def _make(rect, x, y, w):
    """The window `rect` moved to (x, y) at width w: its own shape (if it has one) scales with the width."""
    if len(rect) < 4:
        return x, y, w
    return x, y, w, rect[3] * (w / rect[2]) if rect[2] > 0 else rect[3]


def overlap(a, b, aspect, gap=GAP):
    """The two windows touch (closer than the gap)."""
    ax, ay, aw, ah = _box(a, aspect)
    bx, by, bw, bh = _box(b, aspect)
    return (
        ax < bx + bw + gap - TOUCH
        and bx < ax + aw + gap - TOUCH
        and ay < by + bh + gap - TOUCH
        and by < ay + ah + gap - TOUCH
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


def _clamp_rect(rect, aspect):
    x, y, w = rect[:3]
    if len(rect) > 3:  # the pilot's own shape: anything up to the whole area
        w, h = min(max(w, 0.0), 1.0), min(max(rect[3], 0.0), 1.0)
    else:
        w = max(min(w, widest(aspect)), 0.0)
        h = height(w, aspect)
    x, y = min(max(x, 0.0), 1.0 - w), min(max(y, 0.0), max(1.0 - h, 0.0))
    return (x, y, w, h) if len(rect) > 3 else (x, y, w)


def _spots(rect, others, aspect):
    """Places worth trying for the window: the wanted one, the corners, and next to every other window."""
    tx, ty, w, h = _box(rect, aspect)
    xs = {tx, 0.0, 1.0 - w, MARGIN, 1.0 - w - MARGIN}
    ys = {ty, 0.0, 1.0 - h, MARGIN, 1.0 - h - MARGIN}
    for o in others:
        if o is None:
            continue
        ox, oy, ow, oh = _box(o, aspect)
        xs |= {ox, ox + ow + GAP, ox - w - GAP, ox + ow - w}
        ys |= {oy, oy + oh + GAP, oy - h - GAP, oy + oh - h}
    return {_clamp_rect((cx, cy, *rect[2:]), aspect)[:2] for cx in xs for cy in ys}


def nearest_free(rect, others, aspect):
    """The free place for the window nearest to where it wants to be; None when there is none."""
    rect = _clamp_rect(rect, aspect)
    target = rect[:2]
    spots = [p for p in _spots(rect, others, aspect) if is_free((*p, *rect[2:]), others, aspect)]
    if not spots:
        return None
    x, y = min(spots, key=lambda p: ((p[0] - target[0]) ** 2 + (p[1] - target[1]) ** 2, -p[0], p[1]))
    return (x, y, *rect[2:])


def _least(aspect):
    return min(MIN_WIDTH, widest(aspect))


def fit(rect, others, aspect, shrink=True):
    """rect where it is when free, else the nearest free place; a bit smaller (down to MIN_WIDTH) when nothing is free
    at its size. None: no room even at the smallest size."""
    rect = _clamp_rect(rect, aspect)
    if rect[2] < _least(aspect):
        rect = _clamp_rect(_make(rect, rect[0], rect[1], _least(aspect)), aspect)
    while True:
        spot = nearest_free(rect, others, aspect)
        if spot is not None:
            return spot
        if not shrink or rect[2] <= MIN_WIDTH + EPS:
            return None
        rect = _make(rect, rect[0], rect[1], max(MIN_WIDTH, rect[2] * 0.85))


def snap(rect, others, aspect, threshold=SNAP):
    """A dropped window sticks to the area's edges and to the sides of the other windows near it."""
    rect = _clamp_rect(rect, aspect)
    x, y, w, h = _box(rect, aspect)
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
    return _clamp_rect((x, y, *rect[2:]), aspect)


def _edge(want, low_edge, size_min, near, far, side, others, threshold, aspect):
    """One moving edge along one axis. side: -1 the left/top edge, +1 the right/bottom one. low_edge is the still edge
    opposite; near..far is the window's span on the other axis; others are (start, end, span start, span end) along
    this axis. It sticks to the area's edges and the other windows' edges, never goes past a neighbour and never comes
    closer to the still edge than size_min."""
    marks = [0.0, 1.0]
    for start, end, _, _ in others:
        marks += [start, end]
    best = min(marks, key=lambda m: abs(m - want))
    if abs(best - want) <= threshold:
        want = best
    in_way = [o for o in others if o[2] < far - TOUCH and near < o[3] - TOUCH]
    if side > 0:
        limit = min([1.0] + [o[0] for o in in_way if o[0] >= low_edge - TOUCH])
        return min(max(want, low_edge + size_min), limit)
    limit = max([0.0] + [o[1] for o in in_way if o[1] <= low_edge + TOUCH])
    return max(min(want, low_edge - size_min), limit)


def resize(old, new, others, aspect, threshold=SNAP):
    """The pilot drags edges of a window from `old` to `new` (both (x, y, w, h)): only the edges that differ move,
    each one snapped and stopped at a neighbour (`_edge`). Returns (x, y, w, h)."""
    ox, oy, ow, oh = _box(old, aspect)
    nx, ny, nw, nh = _box(new, aspect)
    boxes = [_box(o, aspect) for o in others if o is not None]
    across = [(bx, bx + bw, by, by + bh) for bx, by, bw, bh in boxes]
    down = [(by, by + bh, bx, bx + bw) for bx, by, bw, bh in boxes]
    min_w, min_h = _least(aspect), height(_least(aspect), aspect)
    left, top, right, bottom = ox, oy, ox + ow, oy + oh
    if abs(nx - ox) > EPS:
        left = _edge(nx, right, min_w, top, bottom, -1, across, threshold, aspect)
    if abs(nx + nw - ox - ow) > EPS:
        right = _edge(nx + nw, left, min_w, top, bottom, 1, across, threshold, aspect)
    if abs(ny - oy) > EPS:
        top = _edge(ny, bottom, min_h, left, right, -1, down, threshold * aspect, aspect)
    if abs(ny + nh - oy - oh) > EPS:
        bottom = _edge(ny + nh, top, min_h, left, right, 1, down, threshold * aspect, aspect)
    return left, top, right - left, bottom - top


def keep_aspect(rect, ratio, sides, others, aspect):
    """A video window takes its picture's shape (`ratio`: width / height in pixels), so no black bands stay inside.
    `sides` are the edges just dragged ("l", "rb"…, "" when nobody dragged): a dragged side edge keeps the width, a
    top or bottom edge the height, a corner shrinks into what was dragged. A window at the screen's edge stays there,
    else the dragged edge stays. It never goes over a neighbour (it shrinks instead). Returns (x, y, w, h)."""
    x, y, w, h = _box(rect, aspect)
    k = aspect / ratio  # height per width, in fractions of the area
    inside = min(w, h / k)
    across, down = any(s in sides for s in "lr"), any(s in sides for s in "tb")
    first = (h / k, h) if down and not across else (inside, inside * k) if down else (w, w * k)
    least = _least(aspect)
    for width, tall in (first, (inside, inside * k)):
        grow = max(1.0, least / width, height(least, aspect) / tall)
        width, tall = width * grow, tall * grow
        nx = x if x <= 1e-3 else x + w - width if x + w >= 1 - 1e-3 or "r" in sides else x
        ny = y if y <= 1e-3 else y + h - tall if y + h >= 1 - 1e-3 or "b" in sides else y
        if is_free((nx, ny, width, tall), others, aspect):
            return nx, ny, width, tall
    return x, y, w, h


def flush(rect, others, aspect):
    """A saved place the station made before windows stood flush (0.01 from the edges, 0.006 apart) sticks to the
    edges and its neighbours; one the pilot put further away stays where it is."""
    return snap(rect, others, aspect, threshold=OLD_MARGIN)


def next_spot(rects, w, aspect):
    """Where a new window goes (owner decision): the first in the top-right corner, each next one right under the one
    before; when the column is full, a new column to its left. None: no free place at that size."""
    w = min(w, widest(aspect))
    h = height(w, aspect)
    others = [r for r in rects if r is not None]
    x = 1 - w - MARGIN
    while x >= -EPS:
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
            x, y, w = rects[i][:3]
            w = max(w * scale, min(MIN_WIDTH, w))
            spot = fit(_make(rects[i], x, y, w), placed, aspect, shrink=False)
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
    if rect[2] < _least(aspect):
        rect = _make(rect, rect[0], rect[1], _least(aspect))
    placed = snap(rect, others, aspect)
    x, y, w, h = _box(placed, aspect)
    out[index] = placed
    covered = [j for j, r in enumerate(rects) if j != index and r is not None and overlap(out[index], r, aspect)]
    if not covered:
        return out
    cx, cy = x + w / 2, y + h / 2
    moved = list(out)
    for j in covered:
        moved[j] = None
    for j in sorted(covered, key=lambda j: -_area_over(out[index], rects[j], aspect)):
        jx, jy, jw, jh = _box(rects[j], aspect)
        target = (jx, jy)
        if old is not None and jx <= cx <= jx + jw and jy <= cy <= jy + jh:
            target = (old[0], old[1])  # dropped right onto it: it takes the dropped window's old place
        spot = fit(_make(rects[j], target[0], target[1], jw), moved, aspect)
        if spot is None:
            break
        moved[j] = spot
    else:
        return moved
    # No room to move them aside: the dropped window takes the free place nearest to the drop.
    keep = list(rects)
    keep[index] = None
    spot = fit(placed, keep, aspect)
    if spot is None:
        keep[index] = placed
        return settle(keep, aspect, order=[j for j in range(len(rects)) if j != index] + [index])
    keep[index] = spot
    return keep


def _area_over(a, b, aspect):
    ax, ay, aw, ah = _box(a, aspect)
    bx, by, bw, bh = _box(b, aspect)
    return max(0.0, min(ax + aw, bx + bw) - max(ax, bx)) * max(0.0, min(ay + ah, by + bh) - max(ay, by))
