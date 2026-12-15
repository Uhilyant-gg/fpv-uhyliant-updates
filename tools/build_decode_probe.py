"""Build src/app/probe/decode-probe.h265: the test recording the station uses to time this PC's share of the
video delay (decode_probe.py). 3 s of the teaching flight, 1280×720, 30 fps, H.265 at 2 Mbit/s like the camera,
darkened, with a white square in the middle every 15th frame from the 7th. Needs ffmpeg with libx265.

    python tools/build_decode_probe.py
"""

import subprocess
from pathlib import Path

APP = Path(__file__).resolve().parent.parent / "src" / "app"
SOURCE = Path(__file__).resolve().parent / "assets" / "demo" / "demo-main.mp4"
TARGET = APP / "probe" / "decode-probe.h265"


def main():
    TARGET.parent.mkdir(parents=True, exist_ok=True)
    square = "drawbox=x=iw/4:y=ih/4:w=iw/2:h=ih/2:color=white:t=fill:enable='eq(mod(n\\,15)\\,7)'"
    subprocess.run(
        [
            "ffmpeg",
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-ss",
            "5",
            "-t",
            "3",
            "-i",
            str(SOURCE),
            "-vf",
            f"scale=1280:720,fps=30,eq=brightness=-0.15,{square}",
            "-an",
            "-c:v",
            "libx265",
            "-preset",
            "fast",
            "-x265-params",
            "keyint=30:bframes=0:repeat-headers=1:log-level=error",
            "-b:v",
            "2000k",
            "-f",
            "hevc",
            str(TARGET),
        ],
        check=True,
    )
    print(TARGET, TARGET.stat().st_size, "bytes")


if __name__ == "__main__":
    main()
