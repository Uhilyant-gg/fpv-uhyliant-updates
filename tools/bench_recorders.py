#!/usr/bin/env python3
"""The recorder inside the station (dvr_own) against the one in a process of its own (dvr_first), real encoders, by turns.

    python tools/bench_recorders.py [--fps 60] [--seconds 10] [--turns 2] [--busy 0] [--ways own,first,first-normal]

It behaves as the flying station does: «above normal» class, a control beat of 4 ms, a picture handed over by the screen's
thread at each step. Nothing of the station, its settings or its records is touched (a temporary folder). ``--busy N`` starts N
processes that take the whole processor: never beside a station that is in use.
A line of json for each record; the PC's load before it is in the line: numbers from a loaded PC are no numbers.
"""

import argparse
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src" / "app"))

import av  # noqa: E402
import dvr_first  # noqa: E402
import dvr_own  # noqa: E402
import fine_timer  # noqa: E402
import numpy as np  # noqa: E402
import own_encoder  # noqa: E402
import pc_priority  # noqa: E402
import psutil  # noqa: E402
from PySide6.QtCore import QCoreApplication, QSize  # noqa: E402
from PySide6.QtMultimedia import QVideoFrame, QVideoFrameFormat  # noqa: E402

POOL = 16


def pictures(width, height):
    """A detailed picture that moves, with noise: work for an encoder as from a camera."""
    rng = np.random.default_rng(3)
    big = np.kron(rng.integers(30, 220, (height // 8 + 40, width // 8 + 40)), np.ones((8, 8))).astype(np.uint8)
    out = []
    for step in range(POOL):
        frame = QVideoFrame(QVideoFrameFormat(QSize(width, height), QVideoFrameFormat.PixelFormat.Format_YUV420P))
        frame.map(QVideoFrame.MapMode.WriteOnly)
        for plane in range(3):
            np.frombuffer(frame.bits(plane), np.uint8)[:] = 128
        line = frame.bytesPerLine(0)
        noise = rng.integers(0, 12, (height, width), dtype=np.uint8)
        at = abs(step - POOL // 2) * 6
        luma = np.frombuffer(frame.bits(0), np.uint8)[: line * height].reshape(height, line)
        luma[:, :width] = big[at : at + height, at : at + width] + noise
        frame.unmap()
        out.append(frame)
    return out


def part(values, share):
    return round(sorted(values)[min(len(values) - 1, int(len(values) * share))], 3)


def used(processes):
    total = memory = 0
    for process in processes:
        try:
            times = process.cpu_times()
            total += times.user + times.system
            memory += process.memory_info().rss
        except psutil.Error:
            pass
    return total, memory / 1e6


def one(app, way, pool, args, folder, turn):
    own = way == "own"
    like = dvr_first.like_station
    if way == "first-normal":
        dvr_first.like_station = lambda process: None
    size = (args.width, args.height)
    if own:
        dvr_own.picker().warm(*size, args.fps, 12_000_000, "yuv420p")
    else:
        dvr_first.standby().warm(*size, args.fps, 12_000_000, "yuv420p")
        ready = threading.Event()
        dvr_first.standby()._submit(ready.set)
        ready.wait(60)
        time.sleep(0.3)
    load = psutil.cpu_percent(1.0)
    path, over = Path(folder) / f"{way}-{turn}.mp4", []
    kind = dvr_own.OwnRecorderPipeline if own else dvr_first.FirstRecorderPipeline
    recorder = kind(path, over.append)
    recorder.configure({"rate": args.fps, "quality": "high", "sound": "1"})
    beats, late, hand, flying = [], [], [], threading.Event()
    memory = [0.0, 0.0]
    me = psutil.Process()

    def controls():
        fine_timer.raise_this_thread()
        while not flying.is_set():
            beats.append(time.perf_counter())
            time.sleep(0.004)

    def watch():
        while not flying.wait(0.5):
            helper = getattr(recorder, "_process", None)
            memory[0] = max(memory[0], used([me])[1])
            if helper is not None:
                memory[1] = max(memory[1], used(tree(helper.pid))[1])

    threading.Thread(target=controls, daemon=True).start()
    threading.Thread(target=watch, daemon=True).start()
    mine = used([me])[0]
    began = time.perf_counter()
    recorder.start()
    first_out = None
    took = 0
    count = int(args.fps * args.seconds)
    for number in range(count):
        due = began + number / args.fps
        while (rest := due - time.perf_counter()) > 0:
            app.processEvents()
            time.sleep(min(rest, 0.002))
        late.append((time.perf_counter() - due) * 1000)
        frame = pool[number % POOL]
        at = time.perf_counter()
        frame.setStartTime(int((at - began) * 1_000_000))
        took += recorder.send(frame)
        hand.append((time.perf_counter() - at) * 1000)
        recorder.send_audio(bytes(2 * (48000 // args.fps)), number * 1_000_000 // args.fps)
        if first_out is None and recorder.packets:
            first_out = round((time.perf_counter() - began) * 1000)
    wall = time.perf_counter() - began
    mine = used([me])[0] - mine
    helper = getattr(recorder, "_process", None)
    its = used(tree(helper.pid))[0] if helper is not None else 0.0
    at = time.perf_counter()
    recorder.stop()
    while not over and time.perf_counter() - at < 10:
        app.processEvents()
        time.sleep(0.002)
    stopped = time.perf_counter() - at
    flying.set()
    dvr_first.like_station = like
    with av.open(str(path)) as file:
        times = sorted(float(p.pts * p.time_base) for p in file.demux(video=0) if p.pts is not None)
    steps = [(b - a) * 1000 for a, b in zip(times, times[1:])]
    gaps = [(b - a) * 1000 for a, b in zip(beats, beats[1:])]
    return {
        "way": way,
        "load_before": load,
        "encoder": recorder.encoder,
        "shown": count,
        "taken": took,
        "in_file": len(times),
        "whole": recorder.whole,
        "trouble": recorder.trouble,
        "hole_ms": round(max(steps), 1),
        "hand_ms": [part(hand, 0.5), part(hand, 0.99), part(hand, 1)],
        "beat_ms": [part(gaps, 0.5), part(gaps, 0.999), part(gaps, 1)],
        "step_late_ms": [part(late, 0.5), part(late, 0.99), part(late, 1)],
        "first_written_ms": first_out,
        "stop_ms": round(stopped * 1000),
        "cores_station": round(mine / wall, 2),
        "cores_helper_with_start": round(its / wall, 2),
        "mb_station": round(memory[0]),
        "mb_helper": round(memory[1]),
    }


def tree(pid):
    try:
        top = psutil.Process(pid)
        return [top, *top.children(recursive=True)]
    except psutil.Error:
        return []


def main():
    ask = argparse.ArgumentParser()
    ask.add_argument("--fps", type=int, default=60)
    ask.add_argument("--width", type=int, default=1920)
    ask.add_argument("--height", type=int, default=1080)
    ask.add_argument("--seconds", type=float, default=10)
    ask.add_argument("--turns", type=int, default=2)
    ask.add_argument("--busy", type=int, default=0)
    ask.add_argument("--ways", default="own,first")
    ask.add_argument("--encoder", default="", help="only this encoder (else the station's own choice)")
    ask.add_argument("--max-load", type=float, default=25, help="stop when the PC is busier than this before a record")
    args = ask.parse_args()
    app = QCoreApplication([])
    fine_timer.enable()
    pc_priority.FlightPriority().take()
    names = [args.encoder] if args.encoder else None
    dvr_own._picker = own_encoder.Picker(None, names=names)
    if names:
        others = [name for name in own_encoder.candidates() if name != args.encoder]
        dvr_own._picker.learn({"bad": others})
    if psutil.cpu_percent(2.0) > args.max_load:
        raise SystemExit("the PC is busy: no numbers")
    pool = pictures(args.width, args.height)
    spin = [sys.executable, "-c", "while True: pass"]
    busy = [subprocess.Popen(spin) for _ in range(args.busy)]  # noqa: S603
    try:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            for turn in range(args.turns):
                for way in args.ways.split(","):
                    print(json.dumps(one(app, way, pool, args, folder, turn)), flush=True)
    finally:
        dvr_first.standby().let_go()
        for process in busy:
            for part_of in tree(process.pid):
                part_of.kill()


if __name__ == "__main__":
    main()
