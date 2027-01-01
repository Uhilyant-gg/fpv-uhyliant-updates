#!/usr/bin/env python3
"""Writes the trial version (VERSION in the environment, X.Y.Z-rcN) into the source of one trial build.

Run only by .github/workflows/trial-build.yml: its checkout is thrown away, nothing is committed. Any other version is
refused, so a release's number never gets the test mode (trial_station/trial_main.py refuses it once more when it starts).
"""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TRIAL = re.compile(r"[0-9]+\.[0-9]+\.[0-9]+-rc[0-9]+")


def write(root, version) -> None:
    if not TRIAL.fullmatch(version):
        raise ValueError(f"not a trial version X.Y.Z-rcN: {version!r}")
    code = Path(root) / "src" / "app" / "version.py"
    text, count = re.subn(
        r'^VERSION = "[^"\n]*"', f'VERSION = "{version}"', code.read_text(encoding="utf-8"), flags=re.M
    )
    if count != 1:
        raise ValueError("version.py: one line «VERSION = …» is expected")
    code.write_text(text, encoding="utf-8", newline="\n")
    meta = Path(root) / "VERSION.json"
    data = json.loads(meta.read_text(encoding="utf-8")) | {"version": version}
    meta.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")


def main() -> int:
    try:
        write(ROOT, os.environ.get("VERSION", ""))
    except ValueError as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1
    print("trial version", os.environ["VERSION"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
