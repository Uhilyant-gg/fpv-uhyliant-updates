"""Builds the camera agent (src/agent/uhagent.c) for the SSC30KQ (ARMv7, musl, static) with zig.

The station package carries the result at src/app/agent/uhagent-armv7; the station installs it on the
camera over SSH. CI runs this before packaging (pip install -r tools/agent-requirements.txt). The Uhiles image carries
this very build byte for byte (fpv-uhyliant-firmware runs this script at its AGENT_COMMIT): the compiler is pinned in
tools/agent-requirements.txt, another zig is refused (it would give other bytes).

    python tools/build_agent.py          the camera's build (ARMv7)
    python tools/build_agent.py --arm64  an experiment for a Raspberry Pi (docs/ADD_CAMERA_UA.md, part 2): build/, in no
                                         package, installed by nothing
    python tools/build_agent.py --x86    an x86-64 build for the virtual camera (tools/virtual_camera), build/
"""

from __future__ import annotations

import hashlib
import re
import subprocess
import sys
from importlib import metadata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "src" / "agent" / "uhagent.c"
OUT = ROOT / "src" / "app" / "agent" / "uhagent-armv7"
OUT_X86 = ROOT / "build" / "uhagent-x86_64"
OUT_ARM64 = ROOT / "build" / "uhagent-arm64"
REQUIREMENTS = ROOT / "tools" / "agent-requirements.txt"
TARGETS = {
    "arm": (OUT, ["-target", "arm-linux-musleabihf", "-mcpu=cortex_a7"]),
    "arm64": (OUT_ARM64, ["-target", "aarch64-linux-musl", "-mcpu=cortex_a53"]),
    "x86": (OUT_X86, ["-target", "x86_64-linux-musl"]),
}


# Hardened (audit 2026-12-15, №6: the agent parses packets from the network as root): the stack protector and a static
# PIE (its address differs every start). FORTIFY needs glibc's checked functions, which musl has not: it is on in the
# image's own build (Uhiles uhagent.mk, glibc) and in the junk-packet test (test_agent_junk.py). -static-pie is a link
# flag: clang calls it «unused during compilation» when compiling, hence the -Wno.
HARDEN = ["-fstack-protector-strong", "-fPIE", "-static-pie", "-Wno-unused-command-line-argument"]


def pinned_zig() -> str:
    """The zig version tools/agent-requirements.txt pins («ziglang==X»)."""
    found = re.search(r"^ziglang==(\S+)\s*$", REQUIREMENTS.read_text(encoding="utf-8"), re.M)
    if not found:
        raise SystemExit("tools/agent-requirements.txt pins no ziglang")
    return found.group(1)


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    want = pinned_zig()
    try:
        have = metadata.version("ziglang")
    except metadata.PackageNotFoundError:
        have = "none"
    if have != want:
        print(f"ziglang {have} installed, {want} pinned: pip install -r tools/agent-requirements.txt", file=sys.stderr)
        return 1
    out, target = TARGETS["x86" if "--x86" in argv else "arm64" if "--arm64" in argv else "arm"]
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
        *HARDEN,
        "-o",
        str(out),
        str(SOURCE),
    ]
    result = subprocess.run(command)
    if result.returncode == 0:
        md5 = hashlib.md5(out.read_bytes()).hexdigest()
        print(f"camera agent: {out} ({out.stat().st_size} bytes, md5 {md5})")
    return result.returncode


if __name__ == "__main__":
    sys.exit(main())
