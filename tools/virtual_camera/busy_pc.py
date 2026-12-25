"""The station on a busy PC (bench 2.1.52, 2026-12-25: other programs took the whole processor, all of Python stood up to
6.2 s, the video was gone up to 7 s, the control frames 1–3 s): how it holds with and without its priority.

No drone and no camera: this program sends the virtual camera's clip as RTP and receives the control frames (at a high
priority, so the measure itself is not held up); a second process is the station's own ControlLoop, RtpRelay, video player
and stall watch; more processes take the processor (``--hogs`` per core) and, if asked, memory (``--eat-mb``). One line per variant:

    before   as 2.1.52: no priority at all (the thread's own one was refused by Windows, fine_timer)
    thread   the thread of the controls raised, the process not
    flight   what the station does now: the thread and the process «above normal» (pc_priority)
    high     the same with the class «high», to see whether it would give more

    python tools/virtual_camera/busy_pc.py --hogs 0      # a try without any load
    python tools/virtual_camera/busy_pc.py               # about a minute of full load: NEVER while a drone is flown or tested

It refuses to load the PC while the real station runs. Windows only (the priorities are Windows').
"""

from __future__ import annotations

import argparse
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "src" / "app"
VARIANTS = ("before", "thread", "flight", "high")
WARM_S = 4.0  # the player opens, the load is not on yet
LOAD_MAX_S = 60.0  # all variants together
KEEP_FREE_MB = 1500  # the load never takes memory below this
HOG = (
    """
import sys, time, os, psutil
end, eat, parent = time.time() + float(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
kept = []
while time.time() < end and psutil.pid_exists(parent):
    if len(kept) * 16 < eat and psutil.virtual_memory().available > %d * 1048576:
        kept.append(bytearray(os.urandom(4096)) * 4096)
    for block in kept:
        block[::4096] = bytes(len(block) // 4096)
    sum(i * i for i in range(200000))
"""
    % KEEP_FREE_MB
)


def gaps(times, start, end) -> dict:
    """The gaps between arrivals from `start` to `end` (the time before the first and after the last one counts)."""
    seen = [start, *(t for t in times if start <= t <= end), end]
    out = sorted(b - a for a, b in zip(seen, seen[1:]))
    return {
        "n": len(seen) - 2,
        "maxMs": round(out[-1] * 1000),
        "p99Ms": round(out[int(0.99 * (len(out) - 1))] * 1000),
        "over50ms": sum(1 for g in out if g > 0.05),
        "over200ms": sum(1 for g in out if g > 0.2),
    }


def station_runs(names=None) -> bool:
    import psutil

    names = names if names is not None else [p.info["name"] or "" for p in psutil.process_iter(["name"])]
    return any(n.lower() == "fpv-uhyliant.exe" for n in names)


# --- the station's process ------------------------------------------------------------------------------------------
def station(args) -> int:
    sys.path.insert(0, str(APP))
    from PySide6.QtCore import QCoreApplication, QTimer
    from PySide6.QtMultimedia import QVideoSink

    import camera_agent
    import fine_timer
    import gui_stall
    import low_latency_player
    import pc_priority
    import push_video
    import rtp_relay

    app = QCoreApplication([])
    fine_timer.enable()
    if args.station == "before":
        fine_timer.raise_this_thread = lambda *a, **k: False
    told = {}
    if args.station in ("flight", "high"):
        level = pc_priority.HIGH if args.station == "high" else pc_priority.ABOVE_NORMAL
        priority = pc_priority.FlightPriority(level=level)
        told = priority.take()
    frames, stalls = [], []
    out = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)

    class Agent:
        def tick(self):
            out.sendto(b"tick", ("127.0.0.1", args.control))

        def copy(self):
            out.sendto(b"copy", ("127.0.0.1", args.control))

    agent = Agent()
    loop = camera_agent.ControlLoop(agent.tick, agent.copy)
    relay = rtp_relay.RtpRelay(args.video, args.video + 10)
    if not relay.start():
        print(json.dumps({"error": "the video port is taken"}))
        return 1
    player, sink = low_latency_player.LowLatencyPlayer(), QVideoSink()
    sink.videoFrameChanged.connect(lambda _frame: frames.append(time.time()))
    player.videoSink = sink
    player.source = str(push_video.write_sdp(Path(args.folder), "busy", args.video + 10))
    player.play()
    watch = gui_stall.StallWatch(on_stall=lambda info: stalls.append((time.time(), info)))
    beat = QTimer()
    beat.timeout.connect(watch.beat)
    beat.start(gui_stall.BEAT_MS)

    def look():
        while True:
            time.sleep(gui_stall.SAMPLE_MS / 1000)
            watch.check()

    threading.Thread(target=look, daemon=True).start()
    loop.start()
    QTimer.singleShot(int((args.until - time.time()) * 1000), app.quit)
    app.exec()
    loop.stop()
    Path(args.folder, "station.json").write_text(
        json.dumps({"frames": frames, "stalls": stalls, "priority": told}), encoding="utf-8"
    )
    os._exit(0)  # the player's threads are not waited for: the measure is written


# --- the camera, the drone and the load ------------------------------------------------------------------------------
def send_video(port, stop):
    from virtual_camera import video

    clip, sock = video.Clip(), socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    seq, n, start = 0, 0, time.perf_counter()
    while not stop.is_set():
        nals = clip.frames[n % len(clip.frames)]
        pieces = [p for nal in nals for p in video.payload_pieces(nal, clip.codec)]
        for i, piece in enumerate(pieces):
            last = i == len(pieces) - 1
            stamp = n * video.CLOCK // clip.fps
            sock.sendto(video.rtp_packet(piece, seq, stamp, last, clip.payload_type, 7), ("127.0.0.1", port))
            seq += 1
        n += 1
        time.sleep(max(0.0, start + n / clip.fps - time.perf_counter()))


def hear_control(sock, heard, stop):
    sock.settimeout(0.5)
    while not stop.is_set():
        try:
            if sock.recv(64) == b"tick":
                heard.append(time.time())
        except TimeoutError:
            continue


def free_ports():
    """A port for the video (the player's is ten above it) and the bound socket of the control frames."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        probe.bind(("127.0.0.1", 0))
        video_port = probe.getsockname()[1] // 2 * 2
    control = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    control.bind(("127.0.0.1", 0))
    return video_port if video_port < 65000 else 50000, control


def run(variant, seconds, hogs, eat_mb) -> dict:
    import psutil

    stop, heard = threading.Event(), []
    video_port, control = free_ports()
    load = []
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        for target, args in ((send_video, (video_port, stop)), (hear_control, (control, heard, stop))):
            threading.Thread(target=target, args=args, daemon=True).start()
        start = time.time() + WARM_S
        end = start + seconds
        command = [sys.executable, __file__, "--station", variant, "--until", str(end + 1), "--folder", folder]
        command += ["--video", str(video_port), "--control", str(control.getsockname()[1])]
        # The measuring process is «high»; a child of it starts as an ordinary program, as the station does.
        child = subprocess.Popen(command, creationflags=getattr(subprocess, "NORMAL_PRIORITY_CLASS", 0))
        try:
            time.sleep(max(0.0, start - time.time()))
            psutil.cpu_percent(None)
            for _ in range(hogs):
                load.append(
                    subprocess.Popen(
                        [
                            sys.executable,
                            "-c",
                            HOG,
                            str(end - time.time()),
                            str(eat_mb // max(hogs, 1)),
                            str(os.getpid()),
                        ],
                        creationflags=getattr(subprocess, "NORMAL_PRIORITY_CLASS", 0),
                    )
                )
            time.sleep(max(0.0, end - time.time()))
            cpu, free = psutil.cpu_percent(None), psutil.virtual_memory().available
        finally:
            for hog in load:
                hog.kill()
        try:
            child.wait(30)
        except subprocess.TimeoutExpired:
            child.kill()
        stop.set()
        try:
            told = json.loads(Path(folder, "station.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {"variant": variant, "error": "the station's process gave no answer"}
    stalls = [info for at, info in told["stalls"] if at >= start]
    return {
        "variant": variant,
        "pcCpuPct": round(cpu),
        "pcFreeMb": round(free / 1048576),
        "control": gaps(heard, start, end),
        "video": gaps(told["frames"], start, end),
        "stalls": len(stalls),
        "longestStallMs": max((s["ms"] for s in stalls), default=0),
        "priority": told["priority"],
        "stallSaid": max(stalls, key=lambda s: s["ms"], default={}).get("pcCpuPct"),
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--hogs", type=float, default=3.0, help="busy processes per logical core (0 = no load)")
    parser.add_argument("--eat-mb", type=int, default=0, help="memory the load takes, MB in all")
    parser.add_argument("--seconds", type=float, default=15.0, help="of load per variant")
    parser.add_argument("--variants", default=",".join(VARIANTS))
    for name in ("--station", "--folder"):
        parser.add_argument(name, default="", help=argparse.SUPPRESS)
    for name in ("--video", "--control"):
        parser.add_argument(name, type=int, default=0, help=argparse.SUPPRESS)
    parser.add_argument("--until", type=float, default=0, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if sys.platform != "win32":
        parser.error("Windows only")
    if args.station:
        return station(args)
    variants = [v for v in args.variants.split(",") if v]
    if not variants or any(v not in VARIANTS for v in variants):
        parser.error(f"variants: {', '.join(VARIANTS)}")
    loaded = args.hogs > 0 or args.eat_mb > 0
    if loaded and args.seconds * len(variants) > LOAD_MAX_S:
        parser.error(f"at most {LOAD_MAX_S:g} s of load in all")
    if loaded and station_runs():
        parser.error("the real station runs on this PC: no load")
    sys.path[:0] = [str(ROOT / "tools"), str(APP)]
    import fine_timer
    import psutil

    fine_timer.enable()
    psutil.Process().nice(psutil.HIGH_PRIORITY_CLASS)
    hogs = round(args.hogs * (os.cpu_count() or 1))
    if loaded:
        hogs = max(hogs, 1)
    for variant in variants:
        print(json.dumps(run(variant, args.seconds, hogs, args.eat_mb), ensure_ascii=False), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
