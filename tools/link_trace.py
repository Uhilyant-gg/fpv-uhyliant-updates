"""Reads a recording of a real link (src/app/link_recorder.py): its figures, and the trace «uhlink 1» for tools/auto_bench.

    python tools/link_trace.py link.jsonl.gz                     what the link did (a text in Ukrainian)
    python tools/link_trace.py link.jsonl.gz --out road          road-000.csv, road-120.csv … of 120 s for bench.py --trace

How the parts are told from each other (one stream shows neither the link's speed nor its bare delay by itself):

- the camera's clock against the PC's: a line through the quickest clock exchanges (an exchange cannot tell which way is the
  longer one: a CONSTANT difference between the two ways is unseen, every change of it is seen);
- the speed: a frame leaves the camera in one burst, so its packets arrive as far apart as the link lets them through;
- our own queue against a longer route: a queue can stand only while the camera sends about as much as the link carries. A
  delay that stays up while the link is far from full is the route's;
- losses while the queue is at its top are the full buffer's (the bench makes them itself), the others are the link's;
- one queue for both ways (LTE) or not: whether the commands got late together with the video.
"""

from __future__ import annotations

import argparse
import bisect
import json
import sys
import zlib
from collections import deque
from pathlib import Path

STEP_US = 20_000
CUT_S = 120  # the bench holds 200 s at most
WIRE = 60  # IP, UDP and WireGuard on every packet, as the bench counts them
FAST_KBPS = 95_000.0
QUEUE_US = 30_000  # a queue worth the name
LONGEST_US = 3 * 3600 * 1_000_000  # a recording is 2 h at most
BACK_US = 40_000_000  # lines are not in order of time: 30 s wait for a disk, 5 s for an answer
GAP_US = 60_000_000  # the station writes a line every second: a longer leap must be borne out by what follows
FULL = 0.8  # the camera sends at least this part of the link's speed: a queue can stand


def _unpacked(path):
    """The file's bytes up to the very place where it is cut or damaged (as in flight_recorder: gzip.open drops much of
    what is good before that place)."""
    unpack = zlib.decompressobj(31)
    with open(path, "rb") as file:
        while not unpack.eof and (piece := file.read(65536)):
            before = unpack.copy()
            try:
                yield unpack.decompress(piece)
            except zlib.error:
                try:
                    for at in range(len(piece)):
                        yield before.decompress(piece[at : at + 1])
                except zlib.error:
                    pass
                return


def _lines(path):
    """The recording's lines up to the first that cannot be one of its own. After a power cut a file ends in zeros or
    rubbish, and these unpack into pieces of real lines or real lines said again."""
    rest, said, newest, waits = b"", set(), 0, None
    for data in _unpacked(path):
        *whole, rest = (rest + data).split(b"\n")
        for text in whole:
            try:
                line = json.loads(text.decode("ascii"))
            except ValueError:
                return
            if not isinstance(line, dict):
                return
            if line.get("k") not in (None, "end"):
                try:
                    times = _times(line)
                except (KeyError, IndexError, TypeError, ValueError):
                    return
                if text in said or not times or max(times) < newest - BACK_US or max(times) > LONGEST_US:
                    return
                said.add(text)
                leap = newest and max(times) > newest + GAP_US
                newest = max(newest, *times)
            else:
                leap = False
            if waits:  # the line after it goes on from there: the PC slept, or the disk stood
                yield waits
            waits = line if leap else None
            if not leap:
                yield line


def _whole(*values):
    if any(type(value) is not int for value in values):
        raise TypeError


def _times(line) -> list:
    """The moments a line tells of; raises when it is not a whole line of its kind."""
    kind = line["k"]
    if kind in ("f", "p"):
        for row in line["rows"]:
            if len(row) != (10 if kind == "f" else 4):
                raise ValueError
            _whole(*(row[:7] if kind == "f" else row if row[3] is not None else row[:1]))
        return [row[0] for row in line["rows"]]
    if kind == "h":
        for row in line["rows"]:
            at, stream, seq, types, sets = row
            _whole(at, stream, seq, *types)
            for each in sets:
                bytes.fromhex(each)
        return [row[0] for row in line["rows"]]
    if kind == "q":
        _whole(*line["row"][:2])
        if len(line["row"]) != 11:
            raise ValueError
        return line["row"][:2]
    _whole(line["t"])
    if kind == "x":
        return [line["t"]]
    lists = {"c": ("dt", "dn"), "s": ("dt", "b", "n")}.get(kind, ("dt", "b", "dn", "dts"))
    if len({len(line[name]) for name in lists}) != 1:
        raise ValueError
    for name in lists:
        _whole(*line[name])
    if kind != "s":
        _whole(line["n"])
    if kind in ("v", "w", "a"):
        _whole(line["ts"])
    return [line["t"], line["t"] + sum(line["dt"])]


def load(path) -> dict:
    """The recording's lines as lists; a file cut short or damaged at its end (the PC went off) is read as far as it is
    good. ``new``: [(the old stream's last packet, the new one's first)], where the camera's encoder began anew."""
    out: dict = {"head": {}, "v": [], "w": [], "a": [], "s": [], "f": [], "p": [], "c": [], "q": [], "x": [], "end": {}}
    out["h"] = []  # whole pictures and parameter sets; not in recordings made before 2.1.54
    out["new"] = []
    top: dict = {}
    for line in _lines(path):
        kind = line.get("k")
        if kind is None:
            if line.get("format") != "uh-link" or line.get("version") != 1:
                raise ValueError("не запис каналу uh-link 1")
            out["head"] = line
        elif kind in ("f", "p", "h"):
            out[kind] += line["rows"]
        elif kind == "q":
            out["q"].append(line["row"])
        elif kind == "x":
            out["x"].append(line)
        elif kind == "end":
            out["end"] = line
        elif kind == "c":
            t, n = line["t"], line["n"]
            for dt, dn in zip(line["dt"], line["dn"]):
                t, n = t + dt, n + dn
                out["c"].append((t, n))
        elif kind == "s":
            t = line["t"]
            for dt, size, n in zip(line["dt"], line["b"], line["n"]):
                t += dt
                out["s"].append((t, size, n))
        elif kind in ("v", "w", "a"):
            t, ts = line["t"], line["ts"]
            was = top.get(kind)
            n = line["n"] if was is None else was + _near(line["n"] - was, 16)
            for dt, size, dn, dts in zip(line["dt"], line["b"], line["dn"], line["dts"]):
                t, n, ts = t + dt, n + dn, (ts + dts) & 0xFFFFFFFF
                # Only the recorder's word: a leap of the numbers may as well be the losses of a link that stood.
                if out["v"] and line.pop("new", 0):
                    out["new"].append((out["v"][-1][0], t))
                out[kind].append((t, size, n, ts))
            top[kind] = n
    if not out["head"]:
        raise ValueError("не запис каналу uh-link 1")
    out["p"].sort()
    return out


def _near(step, bits):
    step &= (1 << bits) - 1
    return step - (1 << bits) if step >> (bits - 1) else step


def pct(values, part):
    values = sorted(values)
    return values[int(part * (len(values) - 1) + 0.5)] if values else None


def clock(probes):
    """f(t) = the camera's clock less the PC's at the PC's time t; None without answers."""
    good = [(t1, (t2 - t1 + t3 - t4) / 2, t4 - t1 - (t3 - t2)) for t1, t2, t3, t4 in probes if t4 is not None]
    if not good:
        return None
    best: dict = {}
    for t, off, rtt in good:
        at = t // 10_000_000
        if at not in best or rtt < best[at][2]:
            best[at] = (t, off, rtt)
    least = min(b[2] for b in best.values())
    points = [(t, off, 1 / (1 + (rtt - least) / 2000) ** 2) for t, off, rtt in best.values()]
    weight = sum(p[2] for p in points)
    mt, mo = sum(p[0] * p[2] for p in points) / weight, sum(p[1] * p[2] for p in points) / weight
    spread = sum(p[2] * (p[0] - mt) ** 2 for p in points)
    slope = sum(p[2] * (p[0] - mt) * (p[1] - mo) for p in points) / spread if len(points) > 2 and spread else 0.0
    slope = max(-3e-4, min(3e-4, slope))  # no quartz is further off
    return lambda t: mo + slope * (t - mt)


def _shifted(rec, first, last):
    """The recording from ``first`` to ``last`` (µs), its time counted from ``first``."""
    out = {**rec}
    for kind in ("v", "w", "a", "s", "c", "f", "h"):
        out[kind] = [(row[0] - first, *row[1:]) for row in rec[kind] if first <= row[0] <= last]
    out["p"] = [
        (p[0] - first, p[1], p[2], None if p[3] is None else p[3] - first) for p in rec["p"] if first <= p[0] <= last
    ]
    out["q"] = [(q[0] - first, q[1] - first, *q[2:]) for q in rec["q"] if first <= q[0] <= last]
    out["x"] = [{**x, "t": x["t"] - first} for x in rec["x"] if first <= x["t"] <= last]
    return out


def parts(rec) -> list:
    """[(begins at µs, the recording of it)]: a camera that began anew (or another one) counts its clock, frames and
    packets from another place, so nothing is measured across that. The silence between the two is in neither."""
    good = [p for p in rec["p"] if p[3] is not None]
    cuts = []
    for a, b in zip(good, good[1:]):
        (off_a, half_a), (off_b, half_b) = (((p[1] - p[0] + p[2] - p[3]) / 2, (p[3] - p[0]) / 2) for p in (a, b))
        # The true difference of the clocks is within half the exchange, whatever stood in the queue.
        if abs(off_b - off_a) <= half_a + half_b + 3e-4 * (b[0] - a[0]) + 50_000:
            continue
        times = [a[3], *(row[0] for row in rec["v"] if a[3] < row[0] < b[3]), b[3]]
        ended, began = max(zip(times, times[1:]), key=lambda pair: pair[1] - pair[0])
        cuts.append((ended, min(began, b[0])))
    # The encoder alone began anew (its settings, a crash): the clock goes on, the packets' numbers do not.
    for ended, began in rec.get("new", ()):
        if not any(ended <= c[1] + 1_000_000 and c[0] <= began + 1_000_000 for c in cuts):
            cuts.append((ended, began))
    if not cuts:
        return [(0, rec)]
    cuts.sort()
    begins = [0, *(began for _, began in cuts)]
    return [(first, _shifted(rec, first, last)) for first, last in zip(begins, [*(c[0] for c in cuts), 1 << 62])]


def around(samples, n, reach, pick=min):
    """pick() of the samples (row, value) within ``reach`` rows of each row; only min and max."""
    best: list = [None] * n
    for row, value in samples:
        if 0 <= row < n and (best[row] is None or pick(value, best[row]) == value):
            best[row] = value
    out: list = [None] * n
    line: deque = deque()
    for right in range(n + reach):
        if right < n and best[right] is not None:
            while line and pick(best[right], best[line[-1]]) == best[right]:
                line.pop()
            line.append(right)
        row = right - reach
        if row < 0:
            continue
        while line and line[0] < row - reach:
            line.popleft()
        out[row] = best[line[0]] if line else None
    return out


def held(values, first=None):
    """The gaps filled with the value before them (the first ones with the first there is, or ``first``)."""
    last = next((v for v in values if v is not None), first)
    out = []
    for value in values:
        last = value if value is not None else last
        out.append(last)
    return out


def _sums(pairs, n, reach):
    """[(a, b)] by row -> their sums over ``reach`` rows to each side."""
    left_a, left_b = [0.0], [0.0]
    for a, b in pairs:
        left_a.append(left_a[-1] + a)
        left_b.append(left_b[-1] + b)
    span = [(max(0, i - reach), min(n, i + reach + 1)) for i in range(n)]
    return [(left_a[j] - left_a[i], left_b[j] - left_b[i]) for i, j in span]


def _by_row(pairs, n):
    out = [[0.0, 0.0] for _ in range(n)]
    for row, value in pairs:
        out[row][0] += value
    return out


class Link:
    """What the recording says of the link, one value per 20 ms (µs, kbit/s, %)."""

    def __init__(self, rec: dict):
        self.rec = rec
        self.off = clock(rec["p"])
        ends = [rows[-1][0] for rows in (rec["v"], rec["w"], rec["c"], rec["p"]) if rows]
        self.n = (max(ends) if ends else 0) // STEP_US + 1
        self._sent()
        self.ups = [(p[0], p[0] - p[3]) for p in self.main if p[3] is not None]  # (arrival, one way)
        self.downs = []
        if self.off:
            for t1, _, t3, t4 in rec["p"]:
                if t4 is not None:
                    self.ups.append((t4, t4 - (t3 - self.off(t4))))
            self.downs = [(p[0], p[1] - self.off(p[0]) - p[0]) for p in rec["p"] if p[3] is not None]
        self.known = bool(self.ups)
        self._speed()
        self._bases()
        self._stalls()
        self._shared()
        self._losses()

    def _sent(self):
        """main: the video's packets in order of arrival (t, size, number, sent at in the PC's time or None, frame)."""
        told, self.main = [], []
        frames = {}
        if self.off and self.rec["f"]:
            mark = first = self.rec["f"][0][1]
            for row in self.rec["f"]:
                mark += _near(row[1] - mark, 32)
                frames[row[1]] = row
                told.append((mark - first, row[4], row[5]))
            told.sort()
        marks = [f[0] for f in told]
        # A frame whose times were lost (a full queue drops them too): between its neighbours, by its RTP time, which
        # goes on evenly with the sensor.
        guessed: dict = {}

        def guess(ts):
            if ts not in guessed:
                guessed[ts] = None
                i = bisect.bisect_left(marks, mark - first + _near(ts - mark, 32)) if marks else 0
                if 0 < i < len(marks) and told[i][1] - told[i - 1][1] < 3_000_000:
                    a, b, at = told[i - 1], told[i], mark - first + _near(ts - mark, 32)
                    guessed[ts] = a[2] + (b[2] - a[2]) * (at - a[0]) / (b[0] - a[0])
            return guessed[ts]

        for t, size, n, ts in self.rec["v"]:
            row, sent = frames.get(ts), None
            place = (n - row[2]) & 0xFFFF if row else 0
            if row and place < row[3]:
                sent = row[4] + (row[5] - row[4]) * (place + 1) / row[3] - self.off(t)
            elif self.off and (moment := guess(ts)) is not None:
                sent = moment - self.off(t)
            self.main.append((t, size, n, sent, ts))

    def _speed(self):
        """The link's speed by the spread of each frame's packets, everything of ours that came between them counted."""
        n = self.n
        everything = [(t, size + WIRE) for t, size, *_ in self.rec["v"]]
        for kind in ("w", "a", "s"):
            everything += [(row[0], row[1] + WIRE) for row in self.rec[kind]]
        everything += [(row[0], 80 + WIRE) for row in self.rec["f"]]
        everything += [(p[3], 32 + WIRE) for p in self.rec["p"] if p[3] is not None]
        everything.sort()
        times, total = [e[0] for e in everything], [0]
        for _, size in everything:
            total.append(total[-1] + size)
        self.times, self.total = times, total
        got = [[0.0, 0.0] for _ in range(n)]
        offered = [[0.0, 0.0] for _ in range(n)]
        for t, size in everything:
            offered[min(n - 1, t // STEP_US)][0] += size
        groups: dict = {}
        for p in self.main:
            groups.setdefault(p[4], []).append(p)
        for group in groups.values():
            group.sort()
            first, last = group[0], group[-1]
            spread = last[0] - first[0]
            if len(group) < 3 or spread <= 0:
                continue
            at = min(n - 1, last[0] // STEP_US)
            size = total[bisect.bisect_right(times, last[0])] - total[bisect.bisect_right(times, first[0])]
            stood = max(b[0] - a[0] for a, b in zip(group, group[1:]))
            if stood > 60_000 and stood > spread / 2:
                continue  # the link stood inside this frame: its spread is not the speed
            got[at][0] += size
            got[at][1] += spread
        rate = []
        for bits, long in _sums(got, n, 6):
            rate.append(min(FAST_KBPS, bits * 8000 / long) if long > 0 else None)
        self.rate = held(rate, 20_000.0)
        self.offered = [bits * 8000 / ((2 * 25 + 1) * STEP_US) for bits, _ in _sums(offered, n, 25)]
        slow = _sums([(r, 1.0) for r in self.rate], n, 25)
        self.full = [o >= FULL * s / k for o, (s, k) in zip(self.offered, slow)]

    def _bases(self):
        """The bare one-way delays; where a queue can stand, the least of the time around the crowded spell."""

        def base(samples, crowd=False):
            rows = [(t // STEP_US, d) for t, d in samples]
            near = held(around(rows, self.n, 25), 0.0)
            if crowd:
                self._crowded(near)
            wide = held(around(rows, self.n, 750), 0.0)
            before = held([None if full else d for d, full in zip(near, self.full)])
            return [
                min(d, wide[i] if before[i] is None else before[i]) if self.full[i] else d for i, d in enumerate(near)
            ]

        self.up = base(self.ups, crowd=True)
        self.down = base(self.downs)
        most = around([(t // STEP_US, d) for t, d in self.ups], self.n, 2, max)
        self.queue = [max(0.0, m - b) for m, b in zip(held(most, 0.0), self.up)]

    def _crowded(self, near):
        """After the camera gave way its queue still has to drain: until then the delay is the queue's too."""
        clear, left = None, 0.0
        for i in range(self.n):
            if self.full[i]:
                left = max(0.0, near[i] - (near[i] if clear is None else clear))
                continue
            left -= STEP_US * max(0.05, 1 - self.offered[i] / self.rate[i])
            if left > 0 and clear is not None and near[i] > clear + 5000:
                self.full[i] = True
            else:
                clear, left = near[i], 0.0

    def _stalls(self):
        """The link stood with our packets waiting in it: silence, then a packet that is late."""
        self.stood = [False] * self.n
        arrivals = sorted((p[0], p[1], p[3]) for p in self.main)
        for (a, _, _), (b, size, sent) in zip(arrivals, arrivals[1:]):
            if sent is None or b - a < 60_000:
                continue
            row = min(self.n - 1, b // STEP_US)
            base = self.up[row]
            begun = max(a, sent + base)
            if b - begun > 60_000 + 4 * (size + WIRE) * 8000 / max(self.rate[row], 50.0):
                for i in range(int((begun - base) // STEP_US), int((b - base) // STEP_US)):
                    if 0 <= i < self.n:
                        self.stood[i] = True

    def _kept(self):
        """KB in the queue at each moment: what came out of it while the packet sent at that moment waited."""
        out: list = [None] * self.n
        for t, _, _, sent, _ in self.main:
            if sent is None:
                continue
            row = min(self.n - 1, max(0, int(sent) // STEP_US))
            begun = min(t, sent + self.up[min(self.n - 1, t // STEP_US)])
            waited = self.total[bisect.bisect_right(self.times, t)] - self.total[bisect.bisect_right(self.times, begun)]
            out[row] = max(out[row] or 0.0, waited / 1000)
        return held(out, 0.0)

    def _losses(self):
        n = self.n
        kept = self._kept()
        top = pct([k for k, full in zip(kept, self.full) if full], 0.95) or 0.0
        # Moments the queue was full, and the wait before and after: its oldest packets were sent before it filled.
        full = [(i, 1) for i in range(n) if self.full[i] and self.queue[i] > 2 * QUEUE_US and kept[i] > 0.6 * top]
        wait = int((pct([self.queue[i] for i, _ in full], 0.95) or 0) // STEP_US) + 10
        crowd = [bool(c) for c in around(full, n, wait, max)]
        got = [[0.0, 0.0] for _ in range(n)]
        self.up_out, self.over, self.lost, buffers = [False] * n, 0, 0, []
        burst = [0.0] * n
        order = sorted(self.main, key=lambda p: p[2])
        for a in order:
            got[min(n - 1, max(0, int(a[0] - self.up[a[0] // STEP_US]) // STEP_US))][1] += 1
        for a, b in zip(order, order[1:]):
            run = b[2] - a[2] - 1
            if run <= 0:
                continue
            if run > 20_000:
                continue  # the camera's encoder began anew
            self.lost += run
            row = min(n - 1, b[0] // STEP_US)
            sent = min(n - 1, max(0, int(b[3]) // STEP_US)) if b[3] is not None else row
            if crowd[sent] and b[0] - a[0] < 150_000:  # a full queue goes on delivering: silence is a break
                self.over += run
                buffers.append((sent, run))
                continue
            begun = a[3] if a[3] is not None else a[0] - self.up[min(n - 1, a[0] // STEP_US)]
            ended = b[3] if b[3] is not None else b[0] - self.up[row]
            first, last = int(begun // STEP_US), int(ended // STEP_US)
            if ended - begun > 2 * STEP_US and run >= 3:
                for i in range(max(0, first), min(n, last)):
                    self.up_out[i] = True
            elif run >= 4:  # together: a moment's break, never the usual chance
                moment = min(n - 1, max(0, last))
                burst[moment] = max(burst[moment], 100 * run / (run + max(1, got[moment][1])))
            else:
                got[min(n - 1, max(0, last))][0] += run
        self.buffer_kb = pct([kept[row] for row, _ in buffers], 0.9)
        # A queue that drops its OLDEST packets held those too while the others waited: a bigger one.
        gone, came = _sums(_by_row(buffers, n), n, 25), _sums(got, n, 25)
        self.buffer_head_kb = pct([kept[row] * (1 + gone[row][0] / max(1, came[row][1])) for row, _ in buffers], 0.9)
        self.up_loss = []
        near, far = _sums(got, n, 5), _sums(got, n, 100)
        for out, least, (lost, came), (lost2, came2) in zip(self.up_out, burst, near, far):
            here, usual = lost / max(1, lost + came), lost2 / max(1, lost2 + came2)
            # A handful lost by chance is the usual rate; a tenth of a second much worse than its seconds is its own.
            rate = 100 * (here if lost >= 4 and here > 3 * usual else usual)
            self.up_loss.append(100.0 if out else max(least, rate))
        # Unanswered exchanges: which way was it lost? In a break both ways; else the way up's own losses are taken off.
        asks, silent = [[0.0, 0.0] for _ in range(n)], [False] * n
        row_of = [(min(n - 1, p[0] // STEP_US), p[3] is None) for p in self.rec["p"]]
        if self.half:  # dropped with the video by the full queue they share: the bench does that itself
            row_of = [(row, none) for row, none in row_of if not (none and crowd[row])]
        run: list = []
        for row, none in [*row_of, (0, False)]:
            if none:
                run.append(row)
                continue
            if len(run) >= 4:
                for i in range(run[0], run[-1] + 1):
                    silent[i] = True
            else:
                for i in run:
                    asks[i][0] += 1
            run = []
        for row, _ in row_of:
            asks[row][1] += 0 if silent[row] else 1
        self.silent = silent if self.downs else [False] * n
        self.down_loss = []
        for i, (lost, asked) in enumerate(_sums(asks, n, 100)):
            both, up = (lost / asked if asked else 0.0), min(0.9, self.up_loss[i] / 100)
            self.down_loss.append(100.0 if self.silent[i] else max(0.0, 100 * (1 - (1 - both) / (1 - up))))

    def _shared(self):
        """One queue for both ways? How much later a command got there for each ms of the video's queue."""
        ratios = []
        for t, d in self.downs:
            row = min(self.n - 1, t // STEP_US)
            if self.full[row] and self.queue[row] > QUEUE_US:
                ratios.append((d - self.down[row]) / self.queue[row])
        self.share = pct(ratios, 0.5) if len(ratios) >= 100 else None  # None: the queue never stood for 2 s
        self.half = self.share is not None and self.share > 0.5

    # --- the figures --------------------------------------------------------------------------------------------------
    def control_age(self):
        """The age in ms of the newest exchange the camera had, every 20 ms: the bench's «вік команди», measured."""
        if not self.downs:
            return []
        came = sorted((t + d, t) for t, d in self.downs)
        out, i, newest = [], 0, None
        for at in range(1_000_000, int(came[-1][0]), STEP_US):
            while i < len(came) and came[i][0] <= at:
                newest = came[i][1] if newest is None else max(newest, came[i][1])
                i += 1
            if newest is not None:
                out.append((at - newest) / 1000)
        return out

    def video_delay(self):
        """From the end of a frame's encoding to its last packet here, ms: whole frames only."""
        got: dict = {}
        for p in self.main:
            count, last = got.get(p[4], (0, 0))
            got[p[4]] = (count + 1, max(last, p[0]))
        if not self.off:
            return []
        out = []
        for row in self.rec["f"]:
            count, last = got.get(row[1], (0, 0))
            if count == row[3]:
                out.append((last - row[4] + self.off(last)) / 1000)
        return out

    def figures(self) -> dict:
        age, delay, seconds = self.control_age(), self.video_delay(), self.n * STEP_US / 1e6
        asked = len(self.rec["p"])
        used = [r for r, stood in zip(self.rate, self.stood) if not stood]
        return {
            "seconds": round(seconds, 1),
            "kbps": round(sum(p[1] for p in self.main) * 8 / seconds / 1000),
            "camera2Kbps": round(sum(p[1] for p in self.rec["w"]) * 8 / seconds / 1000),
            "lostPct": round(100 * self.lost / max(1, self.lost + len(self.main)), 2),
            "lostOfQueuePct": round(100 * self.over / max(1, self.lost), 0),
            "control50": _round(pct(age, 0.5)),
            "control95": _round(pct(age, 0.95)),
            "control99": _round(pct(age, 0.99)),
            "video50": _round(pct(delay, 0.5)),
            "video95": _round(pct(delay, 0.95)),
            "queue95": _round((pct(self.queue, 0.95) or 0) / 1000),
            "rate10": _round(pct(used, 0.1)),
            "rate50": _round(pct(used, 0.5)),
            "up50": _round((pct(self.up, 0.5) or 0) / 1000),
            "down50": _round((pct(self.down, 0.5) or 0) / 1000),
            "unansweredPct": round(100 * sum(p[3] is None for p in self.rec["p"]) / max(1, asked), 1),
            "stoodMs": 20 * sum(self.stood),
            "silentMs": 20 * sum(self.silent),
            "share": None if self.share is None else round(self.share, 2),
            "dropped": self.rec["end"].get("dropped", 0),
            "frameTimes": self.known,
        }

    def rows(self, first=0, last=None):
        """The rows of «uhlink 1»."""
        down_now = held([None] * self.n if self.half else self._downs_now(), 0.0)
        for i in range(first, min(self.n, last if last is not None else self.n)):
            rate = 0.0 if self.stood[i] else self.rate[i]
            up, down = self.up[i], self.down[i] if self.half else down_now[i]
            values = (rate, max(0.0, up) / 1000, self.up_loss[i], max(0.0, down) / 1000, self.down_loss[i])
            yield ((i - first) * 20, *values, 0, 0, 0, 0, 0)

    def _downs_now(self):
        got: list = [[] for _ in range(self.n)]
        for t, d in self.downs:
            got[min(self.n - 1, t // STEP_US)].append(d)
        return [pct(g, 0.5) if g else None for g in got]

    def save(self, path, first=0, last=None, oldest=False):
        buffer = (self.buffer_head_kb if oldest else self.buffer_kb) or max(128.0, self._seen_kb())
        head = f"# uhlink 1\n# buffer_kb={buffer:.0f}\n"
        if self.half:
            head += "# half=1\n"
        head += "# t,up_kbps,up_ms,up_loss,down_ms,down_loss,cross,greedy,scene,big2,mark\n"
        body = "\n".join(",".join(f"{v:.6g}" for v in row) for row in self.rows(first, last))
        Path(path).write_text(head + body + "\n", encoding="utf-8")
        return Path(path)

    def _seen_kb(self):
        return max((q * r / 8e6 for q, r, full in zip(self.queue, self.rate, self.full) if full), default=0.0)


def _round(value):
    return None if value is None else round(value)


def text(link: Link) -> str:
    f = link.figures()

    def of(key, unit=" мс"):
        return "немає даних" if f[key] is None else f"{f[key]}{unit}"

    share = "не видно: черга не стояла й 2 с, треба навмисне перевантажити канал"
    if f["share"] is not None:
        if f["share"] > 0.5:
            share = "ТАК, команди чекають разом із відео"
        else:
            share = "ні, команди йдуть своєю дорогою" if f["share"] < 0.2 else "частково"
        share += f" (на 1 мс черги відео команда пізніша на {f['share']} мс)"
    lines = [
        f"Запис: {f['seconds']} с, не вміщено пакетів: {f['dropped']}",
        f"Вік команди на камері: p50 {of('control50')}, p95 {of('control95')}, p99 {of('control99')}",
        f"Одна черга на команди й відео: {share}",
        f"Відео: {f['kbps']} кбіт/с, камера 2: {f['camera2Kbps']} кбіт/с; кадр у дорозі p50 {of('video50')}, p95 {of('video95')}",
        f"Втрачено пакетів відео: {f['lostPct']} %, з них через повну чергу: {f['lostOfQueuePct']:.0f} %",
        f"Канал від камери: p10 {of('rate10', '')}, p50 {of('rate50', '')} кбіт/с; черга p95 {of('queue95')}",
        f"Дорога без черги: від камери {of('up50')}, до камери {of('down50')} (порівну лише за припущенням)",
        f"Без відповіді: {f['unansweredPct']} % перевірок; канал стояв {f['stoodMs']} мс, мовчав {f['silentMs']} мс",
    ]
    if not f["frameTimes"]:
        lines.append("Камера не сказала часу кадрів (UDP 5602): затримок і віку команди в записі немає.")
    return "\n".join(lines)


def about(rec, spells) -> str:
    """What is to be known before the figures: '' = nothing."""
    lines = []
    why = rec["end"].get("why")
    if why is None:
        lines.append("Файл обірваний: станція не встигла його закінчити, прочитано до останнього цілого рядка.")
    elif why != "closed":
        said = {"size": "файл доріс до межі", "time": "минув дозволений час", "disk": "мало місця на диску"}
        lines.append(f"Запис закінчився раніше за політ: {said.get(why, f'збій диска ({why})')}.")
    if len(spells) > 1:
        lines.append(
            f"УВАГА: камера або її кодер починали наново, разів: {len(spells) - 1} (перезапуск, інші налаштування або "
            "інша камера). Кожен відрізок пораховано окремо, тиша між ними не врахована."
        )
    return "\n".join(lines)


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("recording", type=Path)
    p.add_argument("--out", type=Path, help="traces for the bench: this name and the second each begins at")
    p.add_argument("--cut", type=int, default=CUT_S, help="seconds in one trace")
    p.add_argument("--oldest", action="store_true", help="a queue that drops its oldest (bench.py --set head=1)")
    p.add_argument("--json", action="store_true")
    a = p.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    rec = load(a.recording)
    spells = [(begins, Link(part)) for begins, part in parts(rec)]
    if not a.json and (said := about(rec, spells)):
        print(said)
    for begins, link in spells:
        if a.json:  # a line for each part
            print(
                json.dumps({"fromS": round(begins / 1e6, 1), **link.figures()} if len(spells) > 1 else link.figures())
            )
        else:
            print((f"\n--- з {begins / 1e6:.0f} с ---\n" if len(spells) > 1 else "") + text(link))
    if a.out and not any(link.known for _, link in spells):
        print("Для стенда запис не годиться: без часу кадрів не видно ні затримки, ні черги.")
        return 1
    if a.out:
        step = a.cut * 50
        for begins, link in spells:
            for first in range(0, link.n if link.known else 0, step):
                if link.n - first >= 500 or first == 0:
                    second = int(begins // 1_000_000) + first // 50
                    print(link.save(a.out.with_name(f"{a.out.name}-{second:03d}.csv"), first, first + step, a.oldest))
    return 0


if __name__ == "__main__":
    sys.exit(main())
