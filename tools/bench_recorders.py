#!/usr/bin/env python3
"""The recorder inside the station (dvr_own) against the one in a process of its own (dvr_first), real encoders, by turns.

    python tools/bench_recorders.py [--fps 60] [--seconds 10] [--turns 2] [--busy 0] [--ways own,first,first-normal]

It behaves as the flying station does: «above normal» class, a control beat of 4 ms, a picture handed over by the screen's
thread at each step. Nothing of the station, its settings or its records is touched (a temporary folder). ``--busy N`` starts N
processes that take the whole processor: never beside a station that is in use.
A line of json for each record; the PC's load before it is in the line: numbers from a loaded PC are no numbers. For memory
start the tool anew for each way: an encoder that ran once in this process stays loaded.
Ways: own, first, first-normal (the helper at the ordinary class), none (no record: what the PC itself does to the picture),
first-kill (the helper is killed in the middle).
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
import dvr_spare  # noqa: E402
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


class NoRecorder:
    encoder, packets, whole, trouble = "", 0, True, ""

    def __init__(self, path, over):
        self._over = over

    def configure(self, options):
        pass

    def start(self):
        pass

    def send(self, frame):
        return True

    def send_audio(self, pcm, at):
        return True

    def stop(self):
        self._over(True)


def played(path):
    """Every picture and piece of sound really decoded, as a player does."""
    with av.open(str(path)) as file:
        shown = sum(1 for _ in file.decode(video=0))
    with av.open(str(path)) as file:
        heard = sum(f.samples for f in file.decode(audio=0)) / file.streams.audio[0].rate if file.streams.audio else 0
    return shown, round(heard, 2)


def one(app, way, pool, args, folder, turn):
    own = way in ("own", "none")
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
    kind = NoRecorder if way == "none" else kind
    recorder = kind(path, over.append)
    recorder.configure({"rate": args.fps, "quality": "high", "sound": "1"})
    beats, late, hand, flying = [], [], [], threading.Event()
    memory = [0.0, 0.0]
    # Looked up once, before the record: a walk over the PC's processes holds Python's lock and spoils the beats (+6 ms).
    ready_helper = None if own else dvr_first.standby()._process
    helpers = tree(ready_helper.pid) if ready_helper else []
    its_start = used(helpers)[0]
    me = psutil.Process()

    def controls():
        fine_timer.raise_this_thread()
        while not flying.is_set():
            beats.append(time.perf_counter())
            time.sleep(0.004)

    def watch():
        while not flying.wait(0.5):
            memory[0] = max(memory[0], used([me])[1])
            memory[1] = max(memory[1], used(helpers)[1])

    threading.Thread(target=controls, daemon=True).start()
    threading.Thread(target=watch, daemon=True).start()
    mine = used([me])[0]
    psutil.cpu_percent()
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
        if way == "first-kill" and number == count // 2:
            recorder._process.kill()
        recorder.send_audio(bytes(2 * (48000 // args.fps)), number * 1_000_000 // args.fps)
        if first_out is None and recorder.packets:
            first_out = round((time.perf_counter() - began) * 1000)
    wall = time.perf_counter() - began
    mine = used([me])[0] - mine
    its = max(0.0, used(helpers)[0] - its_start)
    whole_pc = psutil.cpu_percent()
    helper_class = str(helpers[0].nice()) if helpers and helpers[0].is_running() else ""
    helper_names = [process.name() for process in helpers if process.is_running()]
    at = time.perf_counter()
    recorder.stop()
    while not over and time.perf_counter() - at < 10:
        app.processEvents()
        time.sleep(0.002)
    stopped = time.perf_counter() - at
    flying.set()
    dvr_first.like_station = like
    gaps = [(b - a) * 1000 for a, b in zip(beats, beats[1:])]
    step = 1000 / args.fps
    screen = {
        "way": way,
        "load_before": load,
        "load_of_others": round(whole_pc - (mine + its) / wall / psutil.cpu_count() * 100, 1),
        "shown": count,
        "steps_late_over_4ms": sum(ms > 4 for ms in late),
        "steps_lost": sum(ms > step for ms in late),
        "step_late_ms": [part(late, 0.5), part(late, 0.99), part(late, 1)],
        "beat_ms": [part(gaps, 0.5), part(gaps, 0.999), part(gaps, 1)],
        "cores_station": round(mine / wall, 2),
        "mb_station": round(memory[0]),
    }
    if way == "none":
        return screen
    played_pictures, played_sound = played(path)
    with av.open(str(path)) as file:
        times = sorted(float(p.pts * p.time_base) for p in file.demux(video=0) if p.pts is not None)
    steps = [(b - a) * 1000 for a, b in zip(times, times[1:])]
    return {
        **screen,
        "encoder": recorder.encoder,
        "taken": took,
        "in_file": len(times),
        "played": played_pictures,
        "played_sound_s": played_sound,
        "whole": recorder.whole,
        "trouble": recorder.trouble,
        "hole_ms": round(max(steps), 1),
        "hand_ms": [part(hand, 0.5), part(hand, 0.99), part(hand, 1)],
        "first_written_ms": first_out,
        "stop_ms": round(stopped * 1000),
        "helper_processes": helper_names,
        "helper_class": helper_class,
        "cores_helper": round(its / wall, 2),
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
    if sys.prefix != sys.base_prefix:
        # An environment's python.exe only starts the real one: the helper's priority would go to the wrong process. The
        # packaged program is one process, and so must the helper be here.
        os.environ["PYTHONPATH"] = os.pathsep.join(path for path in sys.path if path)
        python = sys._base_executable
        dvr_spare.command = lambda: [python, str(Path(dvr_spare.__file__).parent / "main.py"), "--recorder-helper"]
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
