#!/usr/bin/env python3
"""The name, publisher and version that Windows shows for our programs (file Properties, the task manager).

    python tools/exe_identity.py write FOLDER          one version file per program, for PyInstaller's --version-file
    python tools/exe_identity.py check PROGRAM.exe...  the built programs really carry them

The version is the one in src/app/version.py, X.Y.Z or a trial's X.Y.Z-rcN. Until 2.1.54 the programs had none of this.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PUBLISHER = "FPV Uhyliant"
PROGRAMS = {
    "FPV-Uhyliant": "FPV Uhyliant ground station",
    "FPV-Uhyliant-Launcher": "FPV Uhyliant launcher",
    "FPV-Uhyliant-Update": "FPV Uhyliant update helper",
}
TEMPLATE = """VSVersionInfo(
  ffi=FixedFileInfo(filevers={numbers}, prodvers={numbers}, mask=0x3f, flags=0x0, OS=0x40004, fileType=0x1,
                    subtype=0x0, date=(0, 0)),
  kids=[
    StringFileInfo([StringTable('040904B0', [
{strings}
    ])]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])
  ]
)
"""


def station_version(root=ROOT) -> str:
    text = (Path(root) / "src" / "app" / "version.py").read_text(encoding="utf-8")
    return re.search(r'^VERSION = "([^"\n]*)"', text, flags=re.M).group(1)


def numbers(version: str) -> tuple[int, int, int, int]:
    found = re.fullmatch(r"(\d+)\.(\d+)\.(\d+)(?:-rc(\d+))?", version)
    if not found:
        raise ValueError(f"not a version X.Y.Z or X.Y.Z-rcN: {version!r}")
    return tuple(int(part or 0) for part in found.groups())


def strings(name: str, version: str) -> dict[str, str]:
    trial = " (trial build)" if "-rc" in version else ""
    return {
        "CompanyName": PUBLISHER,
        "FileDescription": PROGRAMS[name] + trial,
        "FileVersion": version,
        "InternalName": name,
        "OriginalFilename": f"{name}.exe",
        "ProductName": "FPV Uhyliant",
        "ProductVersion": version,
    }


def version_file(name: str, version: str) -> str:
    lines = [f"      StringStruct({key!r}, {value!r})," for key, value in strings(name, version).items()]
    return TEMPLATE.format(numbers=numbers(version), strings="\n".join(lines))


def write(folder, version: str) -> None:
    Path(folder).mkdir(parents=True, exist_ok=True)
    for name in PROGRAMS:
        (Path(folder) / f"{name}.txt").write_text(version_file(name, version), encoding="utf-8", newline="\n")


def strings_in(info) -> dict[str, str]:
    """The texts only: beside them stands the list of languages, whose items are plain numbers."""
    items = [item for kid in info.kids for table in kid.kids for item in table.kids]
    return {item.name: item.val for item in items if not isinstance(item, int)}


def read_strings(exe) -> dict[str, str]:
    from PyInstaller.utils.win32.versioninfo import read_version_info_from_executable

    info = read_version_info_from_executable(str(exe))
    return strings_in(info) if info else {}


def wrong(exe, version: str, read=read_strings) -> list[str]:
    has = read(exe)
    expected = strings(Path(exe).stem, version)
    return [
        f"{Path(exe).name}: {key} is {has.get(key)!r}, not {value!r}"
        for key, value in expected.items()
        if has.get(key) != value
    ]


def main(args) -> int:
    if len(args) == 2 and args[0] == "write":
        write(args[1], station_version())
        return 0
    if len(args) >= 2 and args[0] == "check":
        found = [line for exe in args[1:] for line in wrong(exe, station_version())]
        print("\n".join(found) or f"name, publisher and version are in {len(args) - 1} program(s)")
        return 1 if found else 0
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
