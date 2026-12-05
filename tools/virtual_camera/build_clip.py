"""Build tools/virtual_camera/flight.h265: the virtual camera's own video (owner, 2026-12-05: a white rectangle
flashed in the middle of the simulator's picture every 0.5 s).

The camera used to send the station's decode-probe clip (src/app/probe/decode-probe.h265), which carries a white
square on every 15th frame on purpose: decode_probe.py times this PC's share of the delay by it. A camera must send
a plain picture, so it gets its own clip: 6 s of the teaching flight, 1280×720, 30 fps, H.265 at 2 Mbit/s like the
SSC30KQ, a key frame every second, no B-frames, headers before every key frame. Needs PyAV with libx265.

    python tools/virtual_camera/build_clip.py
"""

from __future__ import annotations

from fractions import Fraction
from pathlib import Path

import av

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "src" / "app" / "demo" / "demo-main.mp4"
TARGET = Path(__file__).with_name("flight.h265")
START_S, SECONDS, FPS = 5.0, 6.0, 30
WIDTH, HEIGHT = 1280, 720


def main() -> None:
    with av.open(str(SOURCE)) as src, av.open(str(TARGET), "w", format="hevc") as out:
        stream = out.add_stream("libx265", rate=FPS)
        stream.width, stream.height, stream.pix_fmt = WIDTH, HEIGHT, "yuv420p"
        stream.bit_rate = 2_000_000
        stream.time_base = Fraction(1, FPS)
        stream.options = {
            "preset": "fast",
            "x265-params": "keyint=30:min-keyint=30:bframes=0:repeat-headers=1:log-level=error",
        }
        video = src.streams.video[0]
        src.seek(int(START_S / video.time_base), stream=video)
        wanted, n = int(SECONDS * FPS), 0
        for frame in src.decode(video):
            t = float(frame.pts * video.time_base)
            if t < START_S - 1e-3 or t < START_S + n / FPS - 0.5 / FPS:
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
