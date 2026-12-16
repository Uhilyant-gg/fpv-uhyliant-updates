"""Put the flaky tests that needed their one rerun (UH_RERUN_LOG, tools/ci/ci_pytest.py) into the job summary and warnings.

    python tools/ci/rerun_summary.py PATH      nothing when PATH is missing or empty; never fails the job

A rerun that passed is not a red job, but it must never pass unseen: each one is a warning on the run's page and a line
in its summary, so a test that starts failing for real shows up as «rerun every time» long before it is hidden.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path


def lines_of(path: str) -> list[str]:
    try:
        return [line.strip() for line in Path(path).read_text(encoding="utf-8").splitlines() if line.strip()]
    except OSError:
        return []


def summary(lines: list[str]) -> str:
    if not lines:
        return ""
    out = [f"### ⚠ {len(lines)} flaky test(s) failed once and passed on their one rerun", ""]
    out += [f"- `{line}`" for line in lines]
    out += ["", "A rerun hides nothing: if the same test shows here again, find its cause (docs/notes/testing.md)."]
    return "\n".join(out) + "\n"


def main(argv=None) -> int:
    args = sys.argv[1:] if argv is None else argv
    lines = lines_of(args[0]) if args else []
    if not lines:
        print("no flaky test needed a rerun")
        return 0
    for line in lines:
        print(f"::warning title=Flaky test rerun::{line}")
    target = os.environ.get("GITHUB_STEP_SUMMARY")
    if target:
        with open(target, "a", encoding="utf-8") as out:
            out.write(summary(lines))
    else:
        print(summary(lines))
    return 0


if __name__ == "__main__":
    sys.exit(main())
