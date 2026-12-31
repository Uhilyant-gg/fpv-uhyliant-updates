"""A made-up camera behind a made-up link, recorded by the station's own recorder: checks tools/link_trace.py without a drone.

The link is the bench's one (tools/auto_bench/sim.c): one queue whose tail (``head``: whose oldest) is dropped, the rows of
«uhlink 1». The camera is what Waybeam's «sidecar» says of itself, on a clock of its own that runs a little fast."""

from __future__ import annotations

import random
import struct
import sys
from collections import deque
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parents[1] / "src" / "app"))
import link_recorder  # noqa: E402

COLUMNS = ("t", "up_kbps", "up_ms", "up_loss", "down_ms", "down_loss")
WIRE = 60
MTU = 1400


def read_trace(path):
    head, rows = {}, []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        if line.startswith("#"):
            key, _, value = line[1:].strip().partition("=")
            if value:
                head[key] = float(value)
        elif line:
            rows.append(dict(zip(COLUMNS, map(float, line.split(",")))))
    return head, rows


class _Asks:
    """The prober's socket: what it sends is taken by the made-up link."""

    def __init__(self):
        self.sent = []

    def sendto(self, data, _to):
        self.sent.append(data)


def record(
    folder,
    head,
    rows,
    kbps=1500,
    fps=30,
    seed=1,
    sidecar=True,
    drift=40e-6,
    camera2=0,
    head_drop=False,
    restart=None,
    encoder=None,
):
    """The recording's file. Times inside are whole ms; ``sidecar`` False: a camera that says no frame times;
    ``restart`` (at, back): between these seconds the camera is off, then its clock and numbers begin anew;
    ``encoder`` (at, by, told): only its encoder begins anew, its numbers go on ``by`` further, its stream id is another
    one if ``told``."""
    rng, now = random.Random(seed), [0]
    recorder = link_recorder.LinkRecorder(
        folder, clock=lambda: 1000 + now[0] / 1e6, wall=lambda: 1.8e9, threaded=False, free=lambda _: 1 << 40
    )
    prober, asks = recorder._prober, _Asks()
    prober.host = "camera"
    half, buffer = bool(head.get("half")), head.get("buffer_kb", 128) * 1000
    off, back = (round(s * 1e6) for s in restart or (1e9, 1e9))
    cam = lambda t: int((7_000_000_000 if t < back else 9_000_000 - back) + t * (1 + drift))  # noqa: E731
    queue, waiting, free, last_up, last_down = deque(), 0, 0.0, 0, 0
    air, downs = deque(), deque()  # (arrives, what, data)
    seq, seq2, frame, at_row, next_frame = 65_000, 100, 0, 0, 0
    again, by, told_new = encoder or (1e9, 0, False)
    stream = 1

    def push(what, data, sent=None):
        nonlocal waiting
        queue.append((what, data, len(data) + WIRE))
        waiting += len(data) + WIRE

    for ms in range(int(rows[-1]["t"]) + 1):
        t = now[0] = ms * 1000
        while at_row + 1 < len(rows) and rows[at_row + 1]["t"] <= ms:
            at_row += 1
        row = rows[at_row]
        if t == back:
            seq, frame, next_frame = 30_000, 0, t
        if t == round(again * 1e6):
            seq, frame, stream = seq + by, 0, stream + bool(told_new)
        if t >= next_frame and not off <= t < back:
            next_frame += 1_000_000 // fps
            size = int(kbps * 125 / fps * rng.lognormvariate(-0.016, 0.18) * (4 if frame == 0 else 1))
            count, ts = size // MTU + 1, frame * 3000 & 0xFFFFFFFF
            for i in range(count):
                body = MTU if i < count - 1 else max(60, size - MTU * i)
                rtp = struct.pack("!BBHI", 0x80, 97 | (0x80 if i == count - 1 else 0), (seq + i) & 0xFFFF, ts)
                push("rtp", rtp + struct.pack("!I", stream) + bytes(body))
            if sidecar:
                told = struct.pack(">IBBBBIIQQHHQQ", link_recorder.SIDECAR_MAGIC, 1, 2, 0, 2, 1, ts, frame, cam(t),
                                   seq & 0xFFFF, count, cam(t - 9000), cam(t + 300))  # fmt: skip
                push("side", told + struct.pack(">IBBBBBBH", size, 0, 0, 0, 0, 0, 0, 0))
            seq, frame = seq + count, frame + 1
        if camera2 and ms % 40 == 7:
            for i in range(camera2 * 5 // MTU + 1):
                push("rtp", struct.pack("!BBHI", 0x80, 99, seq2 & 0xFFFF, cam(t) * 9 // 100 & 0xFFFFFFFF) + bytes(MTU))
                seq2 += 1
        if ms % 20 == 11:
            prober.ask(asks, recorder._clock())
            data = asks.sent.pop()
            if half:
                push("ask", data)
            elif rng.random() * 100 >= row["down_loss"]:
                last_down = max(last_down + 1, t + (row["down_ms"] * (1 + abs(rng.gauss(0, 0.03)))) * 1000)
                downs.append((last_down, data))
        while waiting > buffer and queue:
            waiting -= (queue.popleft() if head_drop else queue.pop())[2]
        free = max(free, t)
        while queue and row["up_kbps"] > 0 and free < t + 1000:
            what, data, size = queue.popleft()
            waiting -= size
            free += size * 8000 / row["up_kbps"]
            if rng.random() * 100 < row["up_loss"]:
                continue
            way = row["down_ms"] if what == "ask" else row["up_ms"]
            there = free + way * (1 + abs(rng.gauss(0, 0.03))) * 1000
            if what == "ask":
                last_down = max(last_down + 1, there)
                downs.append((last_down, data))
            else:
                last_up = max(last_up + 1, there)
                air.append((last_up, what, data))
        while downs and downs[0][0] <= t + 999:
            at, data = downs.popleft()
            if sidecar and not off <= at < back:
                magic, version, _, number = struct.unpack(">IBBxxQ", data)
                push("side", struct.pack(">IBBxxQQQ", magic, version, 4, number, cam(at), cam(at + 100)))
        while air and air[0][0] <= t + 999:
            at, what, data = air.popleft()
            now[0] = at
            (recorder.packet if what == "rtp" else prober.take)(data, recorder._clock())
        if ms % 250 == 0:
            now[0] = t
            recorder.write()
    recorder.close()
    return recorder.path
