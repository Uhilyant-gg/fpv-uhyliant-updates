#!/usr/bin/env python3
"""Does Microsoft Defender take one of our built programs for a virus? For CI: only looks, removes nothing.

    python tools/defender_scan.py [--update] dist/FPV-Uhyliant [more files or folders]     --update: today's virus list first

Windows took the launcher away after 2.0.54 and the trial 2.1.54-rc3 half a minute into a flight check (both
«Trojan:Win32/Bearfoos.A!ml», a guess of its machine learning at an unsigned, never seen program).
Exit code 0 = nothing found, 4 = a program is taken for a virus (1 is Python's own, for a crash), 3 = Defender did not
work here (said, never a pass).
LIMIT: a clean answer is no promise. GitHub's machines have Microsoft's cloud switched off, so only the list of known
viruses is asked there. The guess may come from the cloud later, on the PC that runs the program.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

CLEAN, BROKEN, FOUND = 0, 3, 4


def scanner() -> Path | None:
    data = Path(os.environ.get("ProgramData", r"C:\ProgramData")) / "Microsoft/Windows Defender/Platform"
    program = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Windows Defender/MpCmdRun.exe"
    newest = sorted(data.glob("*/MpCmdRun.exe")) if data.is_dir() else []
    return next((path for path in (*reversed(newest), program) if path.is_file()), None)


def verdict(text: str) -> int:
    """By the words: the exit code 2 means both «found» and «could not scan»."""
    if re.search(r"found \d+ threats?\b", text):
        return FOUND
    return CLEAN if "found no threats" in text else BROKEN


def scan(tool, path) -> tuple[int, str]:
    # -DisableRemediation: nothing is removed, and the exclusions of the build machine do not count.
    command = [str(tool), "-Scan", "-ScanType", "3", "-File", str(Path(path).resolve()), "-DisableRemediation"]
    try:
        done = subprocess.run(command, capture_output=True, text=True, errors="replace", timeout=900)
    except (OSError, subprocess.TimeoutExpired) as error:
        return BROKEN, str(error)
    text = done.stdout + done.stderr
    return verdict(text), text


def main(args) -> int:
    update, args = "--update" in args, [a for a in args if a != "--update"]
    if not args or not all(Path(path).exists() for path in args):
        print(__doc__, file=sys.stderr)
        return BROKEN
    tool = scanner()
    if tool is None:
        print("Defender is not on this machine")
        return BROKEN
    if update:  # an old list still scans, so a failure here is only said
        try:
            code = subprocess.run([str(tool), "-SignatureUpdate"], capture_output=True, timeout=300).returncode
        except (OSError, subprocess.TimeoutExpired) as error:
            code = type(error).__name__
        print("virus list updated" if code == 0 else f"virus list NOT updated ({code})")
    results = []
    for path in args:
        result, text = scan(tool, path)
        print(f"== {path}: {({CLEAN: 'nothing found', FOUND: 'TAKEN FOR A VIRUS', BROKEN: 'not scanned'})[result]}")
        print(text.strip())
        results.append(result)
    print("Microsoft's cloud may still guess otherwise: GitHub's build machines do not ask it")
    return max(results)


if __name__ == "__main__":
    sys.stdout.reconfigure(errors="replace")
    sys.exit(main(sys.argv[1:]))
