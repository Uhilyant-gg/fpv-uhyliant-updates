"""The launcher and the update helper beside the installed program, put back from the running version's package.

The installer puts FPV-Uhyliant-Launcher.exe and FPV-Uhyliant-Update.exe (each with its own folder of files,
``_launcher`` / ``_update``) in the install folder; an update replaces only app/current. Each package carries
both, so the program copies them out: a newer build replaces an older one, and a launcher that an antivirus
took away (Windows Defender's false alarm on 2.0.54, owner 2026-12-06) comes back by itself.
"""

from __future__ import annotations

import os
import shutil
import time
from pathlib import Path

LAUNCHER = ('FPV-Uhyliant-Launcher.exe', '_launcher')
HELPER = ('FPV-Uhyliant-Update.exe', '_update')
STAMP = 'uh-version.txt'


def _stamp(folder: Path) -> str:
    try:
        return (folder / STAMP).read_text(encoding='utf-8').strip()
    except OSError:
        return ''


def needs_refresh(root, tool, version) -> bool:
    """True when the install folder lacks this tool or holds another version's build of it."""
    exe, lib = tool
    r = Path(root)
    shipped = r / 'app' / 'current'
    if not (shipped / exe).is_file() or not (shipped / lib).is_dir():
        return False  # a package without it (built before 2.0.55): nothing to copy
    return not (r / exe).is_file() or not (r / lib).is_dir() or _stamp(r / lib) != str(version)


def remove_leftovers(root, tool) -> None:
    """The exe and folder an earlier copy put aside (``.old``: it was running then) are deleted at the next start.

    An old one-file launcher left as FPV-Uhyliant-Launcher.exe.old was named a trojan by Windows Defender
    (owner, «Тести 2.0.55»): the same false alarm as on 2.0.54, it must not stay in the install folder."""
    exe, lib = tool
    r = Path(root)
    try:
        (r / (exe + '.old')).unlink(missing_ok=True)
    except OSError:
        pass  # still running: deleted next time
    shutil.rmtree(r / (lib + '.old'), ignore_errors=True)


def refresh_tool(root, tool, version, attempts=1, wait=0.5, sleep=time.sleep) -> bool:
    """Copy the tool (its exe and its folder) from app/current into the install folder when needed.

    The old exe and folder are renamed aside first (a running exe can be renamed, never overwritten), so a
    failure part-way puts them back. True when copied."""
    if root is None:
        return False
    remove_leftovers(root, tool)
    if not needs_refresh(root, tool, version):
        return False
    exe, lib = tool
    r = Path(root)
    shipped = r / 'app' / 'current'
    for attempt in range(max(1, attempts)):
        if attempt:
            sleep(wait)
        if _copy(r, shipped, exe, lib, str(version)):
            return True
    return False


def _copy(r: Path, shipped: Path, exe: str, lib: str, version: str) -> bool:
    new_exe, new_lib = r / (exe + '.new'), r / (lib + '.new')
    old_exe, old_lib = r / (exe + '.old'), r / (lib + '.old')
    for leftover in (new_exe, old_exe):
        try:
            leftover.unlink(missing_ok=True)
        except OSError:
            pass
    for leftover in (new_lib, old_lib):
        shutil.rmtree(leftover, ignore_errors=True)
    moved_exe = moved_lib = swapped_lib = False
    try:
        shutil.copytree(shipped / lib, new_lib)
        (new_lib / STAMP).write_text(version, encoding='utf-8')
        shutil.copy2(shipped / exe, new_exe)
        if (r / lib).exists():
            os.replace(r / lib, old_lib)
            moved_lib = True
        if (r / exe).exists():
            os.replace(r / exe, old_exe)
            moved_exe = True
        os.replace(new_lib, r / lib)
        swapped_lib = True
        os.replace(new_exe, r / exe)
    except OSError:
        # Put back what was there; the next start (or update) tries again.
        try:
            if swapped_lib:
                shutil.rmtree(r / lib, ignore_errors=True)
            if moved_lib and not (r / lib).exists():
                os.replace(old_lib, r / lib)
            if moved_exe and not (r / exe).exists():
                os.replace(old_exe, r / exe)
        except OSError:
            pass
        shutil.rmtree(new_lib, ignore_errors=True)
        try:
            new_exe.unlink(missing_ok=True)
        except OSError:
            pass
        return False
    shutil.rmtree(old_lib, ignore_errors=True)
    try:
        old_exe.unlink(missing_ok=True)  # a running old exe stays as .old until the next refresh
    except OSError:
        pass
    return True
