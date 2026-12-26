#!/usr/bin/env python3
"""Is the test mode of the trial station (tools/trial_station) absent from a built package?

    python tools/check_no_test_mode.py dist/FPV-Uhyliant

Run on the built package itself, not on the build's command: every program in it is opened as PyInstaller packed it.
Looked for: the modules' names, and the name of the file the test mode writes, inside the code of every module and in
the plain files, so that a renamed module is found too. A package that cannot be read is a failure, not a pass.
Exit code 0 = absent, 1 = found, 2 = the package could not be checked.
"""

from __future__ import annotations

import sys
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
MARK = b"test-mode.json"  # trial_server.py; test_no_test_mode.py holds the two together
FORBIDDEN = frozenset(p.stem for p in (TOOLS / "trial_station").glob("*.py")) | {"trial_ctl", "trial_station_bench"}


class Unreadable(Exception):
    pass


def program_parts(exe):
    """(name, code) of everything inside a program built by PyInstaller."""
    from PyInstaller.archive.readers import CArchiveReader

    archive = CArchiveReader(str(exe))
    for name, entry in archive.toc.items():
        if entry[-1] == "z":
            modules = archive.open_embedded_archive(name)
            for module in modules.toc:
                yield module, modules.extract(module, raw=True) or b""
        else:
            yield name, archive.extract(name) or b""


def found_in(parts) -> list[str]:
    out = []
    for name, code in parts:
        if FORBIDDEN & set(name.replace("\\", "/").replace("/", ".").split(".")):
            out.append(name)
        elif MARK in code:
            out.append(f"{name} (names {MARK.decode()})")
    return out


def check(package, read=program_parts) -> list[str]:
    package = Path(package)
    programs = sorted(package.glob("*.exe"))
    if not programs:
        raise Unreadable(f"no program in {package}")
    out = []
    for exe in programs:
        try:
            parts = list(read(exe))
        except Exception as error:  # noqa: BLE001 - whatever is wrong with it, it was not checked
            raise Unreadable(f"{exe.name}: {error!r}") from error
        if not any(name == "json" or name.startswith("json.") for name, _code in parts):
            raise Unreadable(f"{exe.name}: Python's own modules are not seen in it")
        out += [f"{exe.name}: {name}" for name in found_in(parts)]
    files = (p for p in package.rglob("*") if p.is_file() and p not in programs)
    out += found_in((p.relative_to(package).as_posix(), p.read_bytes()) for p in files)
    return out


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 1:
        print(__doc__, file=sys.stderr)
        return 2
    try:
        found = check(argv[0])
    except Unreadable as error:
        print(f"ERROR: the package was not checked: {error}", file=sys.stderr)
        return 2
    for name in found:
        print(f"the test mode is in the package: {name}")
    if not found:
        print("the test mode of the trial station is not in the package")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
