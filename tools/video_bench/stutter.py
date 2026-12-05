"""How evenly the station shows the video: plays a camera's stream through the station's own player
(src/app/low_latency_player.py) and times every frame handed to the screen, with the frame pacing on and off.

    python tools/video_bench/stutter.py rtsp://172.20.1.2:554/stream=0 --seconds 30

Prints for each run: frames, the spread of the intervals between frames (standard deviation and the 95th
percentile of the difference from the camera's own interval), «ривки» (an interval more than half a frame longer
or shorter than it should be) and the same seen on a 60 Hz screen (a frame that stays one refresh longer or shorter
than its neighbours: what the eye sees as a jerk). Developer tool; never packaged.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

REFRESH_HZ = 60.0
PHASES = 32
PLAYERS = []  # kept alive: a player collected while its threads end would crash the next run


def figures(times, starts):
    """Statistics of one run: ``times`` = monotonic moments the frames reached the screen, ``starts`` = their
    stream times (s)."""
    gaps = [b - a for a, b in zip(times, times[1:])]
    if len(gaps) < 10:
        return {"frames": len(times)}
    stream_gaps = [b - a for a, b in zip(starts, starts[1:]) if b > a]
    nominal = statistics.median(stream_gaps) if stream_gaps else statistics.median(gaps)
    off = sorted(abs(g - nominal) for g in gaps)
    jerks = sum(1 for g in gaps if abs(g - nominal) > nominal / 2)
    # On a 60 Hz screen a frame appears at the first refresh after it is handed over. Where the refreshes fall is
    # not known here: the average over 32 evenly spread phases (what a random screen would see).
    period = 1.0 / REFRESH_HZ
    want = max(1, round(nominal / period))
    screen_jerks = 0.0
    for phase in range(PHASES):
        shift = period * phase / PHASES
        refreshes = [int((t + shift) / period) + 1 for t in times]
        held = [b - a for a, b in zip(refreshes, refreshes[1:])]
        screen_jerks += sum(1 for h in held if h != want) / len(held) / PHASES
    return {
        "frames": len(times),
        "fps": round(len(gaps) / (times[-1] - times[0]), 2),
        "nominalMs": round(nominal * 1000, 2),
        "stdMs": round(statistics.pstdev(gaps) * 1000, 2),
        "p95OffMs": round(off[int(0.95 * (len(off) - 1))] * 1000, 2),
        "maxOffMs": round(off[-1] * 1000, 2),
        "jerksPct": round(100 * jerks / len(gaps), 2),
        "screenJerksPct": round(100 * screen_jerks, 2),
    }


def play(source, seconds, pacing):
    from PySide6.QtCore import QCoreApplication
    from PySide6.QtMultimedia import QVideoSink

    if str(ROOT / "src" / "app") not in sys.path:
        sys.path.insert(0, str(ROOT / "src" / "app"))
    import low_latency_player as llp

    app = QCoreApplication.instance() or QCoreApplication(sys.argv)
    player = llp.LowLatencyPlayer()
    player.pacing = pacing
    sink = QVideoSink()
    times, starts = [], []

    def seen(frame):
        times.append(time.monotonic())
        starts.append(frame.startTime() / 1e6)

    sink.videoFrameChanged.connect(seen)
    player.videoSink = sink
    player.source = source
    player.play()
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        app.processEvents()
        time.sleep(0.0005)
    player.stop()
    PLAYERS.append(player)
    pause = time.monotonic() + 0.5
    while time.monotonic() < pause:
        app.processEvents()
        time.sleep(0.005)
    skip = int(len(times) * 0.1)  # the first second or so: the stream settles
    return figures(times[skip:], starts[skip:])


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("source")
    parser.add_argument("--seconds", type=float, default=30)
    parser.add_argument("--rounds", type=int, default=1, help="off/on pairs, alternating")
    args = parser.parse_args(argv)
    out = []
    for _ in range(args.rounds):
        for pacing in (False, True):
            result = {"pacing": pacing, **play(args.source, args.seconds, pacing)}
            print(json.dumps(result, ensure_ascii=False), flush=True)
            out.append(result)
    return out


if __name__ == "__main__":
    main()
