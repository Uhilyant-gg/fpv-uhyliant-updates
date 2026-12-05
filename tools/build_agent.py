"""Builds the camera agent (src/agent/uhagent.c) for the SSC30KQ (ARMv7, musl, static) with zig.

The station package carries the result at src/app/agent/uhagent-armv7; the station installs it on the
camera over SSH. CI runs this before packaging (pip install ziglang).

    python tools/build_agent.py          the camera's build (ARMv7)
    python tools/build_agent.py --x86    an x86-64 build for the virtual camera (tools/virtual_camera), build/
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "src" / "agent" / "uhagent.c"
OUT = ROOT / "src" / "app" / "agent" / "uhagent-armv7"
OUT_X86 = ROOT / "build" / "uhagent-x86_64"
TARGETS = {
    "arm": (OUT, ["-target", "arm-linux-musleabihf", "-mcpu=cortex_a7"]),
    "x86": (OUT_X86, ["-target", "x86_64-linux-musl"]),
}


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    out, target = TARGETS["x86" if "--x86" in argv else "arm"]
    out.parent.mkdir(parents=True, exist_ok=True)
    command = [
        sys.executable,
        "-m",
        "ziglang",
        "cc",
        *target,
        "-Os",
        "-static",
        "-s",
        "-Wall",
        "-Werror",
        "-o",
        str(out),
        str(SOURCE),
    ]
    result = subprocess.run(command)
    if result.returncode == 0:
        print(f"camera agent: {out} ({out.stat().st_size // 1024} KB)")
    return result.returncode


if __name__ == "__main__":
    sys.exit(main())
