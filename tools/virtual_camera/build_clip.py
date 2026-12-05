"""Build tools/virtual_camera/flight.h265: the virtual camera's own video (owner, 2026-12-05: a white rectangle
flashed in the middle of the simulator's picture every 0.5 s).

The camera used to send the station's decode-probe clip (src/app/probe/decode-probe.h265), which carries a white
square on every 15th frame on purpose: decode_probe.py times this PC's share of the delay by it. A camera must send
a plain picture, so it gets its own clip: 6 s of a real FPV flight (fast turns between trees: the video work needs
real motion, 2026-12-05), 1280×720, 30 fps, H.265 at 2 Mbit/s like the SSC30KQ, a key frame every second, no
B-frames, headers before every key frame. Needs PyAV with libx265.

The footage: «Lake Elkhorn, Columbia, MD DJI FPV Drone (Normal Mode)» by Hector Alejandro, CC BY 3.0, via
Wikimedia Commons (https://commons.wikimedia.org/wiki/File:Lake_Elkhorn,_Columbia,_MD_DJI_FPV_Drone_(Normal_Mode).webm);
cut, scaled and re-encoded. The video bench downloads it (tools/video_bench/clips.json, «lake»):

    python tools/virtual_camera/build_clip.py --source <lake.webm> --start 60.5
"""

from __future__ import annotations

import argparse
from fractions import Fraction
from pathlib import Path

import av

TARGET = Path(__file__).with_name("flight.h265")
START_S, SECONDS, FPS = 60.5, 6.0, 30  # the busiest 6 s of the lake flight (VMAF motion)
WIDTH, HEIGHT = 1280, 720


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description="the virtual camera's clip from real FPV footage")
    parser.add_argument("--source", required=True, help="the FPV video (lake.webm from the video bench)")
    parser.add_argument("--start", type=float, default=START_S)
    args = parser.parse_args(argv)
    start = args.start
    with av.open(args.source) as src, av.open(str(TARGET), "w", format="hevc") as out:
        stream = out.add_stream("libx265", rate=FPS)
        stream.width, stream.height, stream.pix_fmt = WIDTH, HEIGHT, "yuv420p"
        stream.bit_rate = 2_000_000
        stream.time_base = Fraction(1, FPS)
        stream.options = {
            "preset": "fast",
            "x265-params": "keyint=30:min-keyint=30:bframes=0:repeat-headers=1:log-level=error",
        }
        video = src.streams.video[0]
        src.seek(int(start / video.time_base), stream=video)
        wanted, n = int(SECONDS * FPS), 0
        for frame in src.decode(video):
            t = float(frame.pts * video.time_base)
            if t < start - 1e-3 or t < start + n / FPS - 0.5 / FPS:
                continue  # before the start, or a source frame between two of ours (the source may run faster)
            picture = frame.reformat(WIDTH, HEIGHT, "yuv420p")
            picture.pts, picture.time_base = n, Fraction(1, FPS)
            for packet in stream.encode(picture):
                out.mux(packet)
            n += 1
            if n >= wanted:
                break
        for packet in stream.encode(None):
            out.mux(packet)
    print(TARGET, TARGET.stat().st_size, "bytes,", n, "frames")


if __name__ == "__main__":
    main()
