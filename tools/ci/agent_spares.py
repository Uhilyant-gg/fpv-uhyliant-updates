"""The camera agent's spare packets on ARM (agent_spares.c): built with the camera's own flags (tools/build_agent.py),
run under qemu. The agent's other tests build it for the PC, where its NEON part is not compiled at all.

    python tools/ci/agent_spares.py QEMU [OUT]     QEMU: qemu-arm or qemu-arm-static
"""

from __future__ import annotations

import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

import build_agent  # noqa: E402


def main(argv: list[str]) -> int:
    qemu = argv[0]
    with tempfile.TemporaryDirectory() as folder:
        out = Path(argv[1]) if len(argv) > 1 else Path(folder) / "agent-spares"
        target = build_agent.TARGETS["arm"][1]
        source = ROOT / "tools" / "ci" / "agent_spares.c"
        flags = ["-Os", "-static", "-s", "-Wall", "-Werror", *build_agent.HARDEN]
        subprocess.run(
            [sys.executable, "-m", "ziglang", "cc", *target, *flags, "-o", str(out), str(source)], check=True
        )
        return subprocess.run([qemu, "-cpu", "cortex-a7", str(out)], timeout=100).returncode


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
