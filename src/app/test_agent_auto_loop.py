"""«Авто» on the camera (owner 2026-12-15): the agent's own adaptation loop, second by second, in C. The real
uhagent.c is built for the host together with src/agent/test_auto_loop.c (its main renamed) and the address and
undefined-behaviour sanitizers: video lost or figures gone = step by step down to the lowest limits (never stopped),
a Starlink handover forgiven, losses and ping step down, the quick climb back, the heat easing, bitrate and frames
together."""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
TEST = ROOT / "src" / "agent" / "test_auto_loop.c"
SANITIZE = ["-fsanitize=address,undefined", "-fno-sanitize-recover=undefined", "-fno-omit-frame-pointer"]


def test_auto_loop_on_the_camera(tmp_path):
    cc = shutil.which("gcc") or shutil.which("cc")
    if not cc or os.name == "nt":  # the agent is a Linux program
        pytest.skip("no C compiler")
    out = tmp_path / "auto_loop"
    subprocess.run([cc, "-Wall", "-Werror", "-O1", "-g", "-pthread", *SANITIZE, "-o", str(out), str(TEST)], check=True)
    env = dict(os.environ, ASAN_OPTIONS="detect_leaks=0", UBSAN_OPTIONS="print_stacktrace=1")
    result = subprocess.run([str(out)], cwd=tmp_path, env=env, capture_output=True, text=True, timeout=60)
    print(result.stdout)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "0 failure(s)" in result.stdout
