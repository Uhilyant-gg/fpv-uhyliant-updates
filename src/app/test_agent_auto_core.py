"""The new «Авто»'s core (src/agent/auto_core.c: only the simulator uses it, the agent does not): its unit tests in C,
built for the host with the sanitizers. Its behaviour on whole links: tools/auto_bench/test_bench.py."""

import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TEST = ROOT / "src" / "agent" / "test_auto_core.c"
SANITIZE = ["-fsanitize=address,undefined", "-fno-sanitize-recover=undefined", "-fno-omit-frame-pointer"]


def test_the_core_by_itself(tmp_path, agent_cc):
    out = tmp_path / "auto_core"
    warn = ["-Wall", "-Wextra", "-Werror", "-Wno-missing-field-initializers"]
    subprocess.run([agent_cc, *warn, "-O1", "-g", *SANITIZE, "-o", str(out), str(TEST), "-lm"], check=True)
    env = dict(os.environ, ASAN_OPTIONS="detect_leaks=0", UBSAN_OPTIONS="print_stacktrace=1")
    result = subprocess.run([str(out)], cwd=tmp_path, env=env, capture_output=True, text=True, timeout=60)
    print(result.stdout)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "0 failure(s)" in result.stdout


def test_it_is_not_in_the_agent():
    """Switching it on is a decision of its own (2.1.55, after a comparison on a recorded Starlink)."""
    assert "auto_core" not in (ROOT / "src" / "agent" / "uhagent.c").read_text(encoding="utf-8")
    assert "auto_core" not in (ROOT / "tools" / "build_agent.py").read_text(encoding="utf-8")
