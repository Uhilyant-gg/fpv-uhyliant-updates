"""Builds the camera agent (src/agent/uhagent.c) for the SSC30KQ (ARMv7, musl, static) with zig.

The station package carries the result at src/app/agent/uhagent-armv7; the station installs it on the
camera over SSH. CI runs this before packaging (pip install ziglang).
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "src" / "agent" / "uhagent.c"
OUT = ROOT / "src" / "app" / "agent" / "uhagent-armv7"


def main() -> int:
    OUT.parent.mkdir(parents=True, exist_ok=True)
    command = [
        sys.executable,
        "-m",
        "ziglang",
        "cc",
        "-target",
        "arm-linux-musleabihf",
        "-mcpu=cortex_a7",
        "-Os",
        "-static",
        "-s",
        "-Wall",
        "-Werror",
        "-o",
        str(OUT),
        str(SOURCE),
    ]
    result = subprocess.run(command)
    if result.returncode == 0:
        print(f"camera agent: {OUT} ({OUT.stat().st_size // 1024} KB)")
    return result.returncode


if __name__ == "__main__":
    sys.exit(main())
