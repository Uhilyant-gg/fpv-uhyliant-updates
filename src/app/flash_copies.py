"""The saved copies of a camera's whole flash chip, for the programmer (owner, 2026-12-23): which of them belong to the
camera under the clip, and which writing did not get to its end.

Copies come from two places: read from a running camera over the network (camera_flash_backup, each checked by MD5) and
read by the programmer before a writing (camera_flash, «…-full.bin»). A writing that has begun leaves a mark next to the
copy it was made after; the mark goes when the whole chip was compared. What the chip holds after a broken writing is
kept as «…-part.bin» and never offered.
"""

from __future__ import annotations

import hashlib
import re
import time
from dataclasses import dataclass
from pathlib import Path

import nor_layout as nl

WHOLE = "flash-all.bin"  # camera_flash_backup's name for the whole chip
WRITING = ".writing"
HEAD = nl.ENV_ADDR + nl.ENV_SIZE  # the loader and its settings: what tells one camera from another
SHOWN = 3
STAMPS = (
    (re.compile(r"\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2}"), "%Y-%m-%d_%H-%M-%S"),
    (re.compile(r"\d{8}-\d{6}"), "%Y%m%d-%H%M%S"),
)


@dataclass(frozen=True)
class SavedCopy:
    path: Path
    label: str


def same_camera(one: bytes, other: bytes) -> bool:
    """The same MAC in the loader's settings. Settings lost on one side, or a MAC in neither: the same loader."""
    envs = nl.env_in(one), nl.env_in(other)
    macs = [env.get("ethaddr", "").strip().lower() for env in envs]
    if all(envs) and any(macs):
        return macs[0] == macs[1]
    return one[: nl.BOOT_SIZE] == other[: nl.BOOT_SIZE]


def _when(name: str, path: Path) -> float:
    for pattern, form in STAMPS:
        found = pattern.search(name)
        if found:
            try:
                return time.mktime(time.strptime(found[0], form))
            except (ValueError, OverflowError):
                pass
    return path.stat().st_mtime


def _whole(path: Path) -> bool:
    """The file is as it was saved: camera_flash_backup keeps the MD5 next to it (an older copy may have none)."""
    sums = path.with_name("md5.txt")
    if path.name != WHOLE or not sums.exists():
        return True
    found = re.search(rf"(?m)^([0-9a-f]{{32}})\s+{re.escape(WHOLE)}$", sums.read_text("utf-8", "replace"))
    return found is not None and hashlib.md5(path.read_bytes()).hexdigest() == found[1]


def saved_copies(now: bytes, camera: bytes, programmer: Path, network: Path | None) -> list[SavedCopy]:
    """The copies of this camera that differ from what the chip holds: from a running camera first, the newest first.

    now: the chip's content; camera: a content whose loader settings are whole, when the chip's are lost."""
    found = []
    places = [(p, p.parent.name, 0) for p in Path(network).glob("*/" + WHOLE)] if network else []
    places += [(p, p.name, 1) for p in Path(programmer).glob("*-full.bin")]
    for path, name, by_programmer in places:
        try:
            if path.stat().st_size != len(now):
                continue
            with open(path, "rb") as file:
                head = file.read(HEAD)
            if nl.env_in(head) and same_camera(camera, head):
                found.append((by_programmer, -_when(name, path), path, name))
        except OSError:
            continue
    out = []
    for by_programmer, when, path, name in sorted(found, key=lambda item: item[:2]):
        try:
            if path.read_bytes() == now or not _whole(path):
                continue
        except OSError:
            continue
        date = time.strftime("%d.%m.%Y %H:%M", time.localtime(-when))
        who = "програматором" if by_programmer else STAMPS[0][0].split(name)[0].strip() or "з камери"
        out.append(SavedCopy(path, f"{date} · {who}"))
        if len(out) == SHOWN:
            break
    return out


def begin(copy: Path) -> None:
    copy.with_name(copy.name + WRITING).write_text(time.strftime("%Y-%m-%d %H:%M:%S"), encoding="ascii")


def end(copy: Path) -> None:
    copy.with_name(copy.name + WRITING).unlink(missing_ok=True)


def unfinished(now: bytes, programmer: Path) -> Path | None:
    """The copy made before a writing of this camera that did not get to its end."""
    for mark in sorted(Path(programmer).glob("*-full.bin" + WRITING), reverse=True):
        copy = mark.with_name(mark.name[: -len(WRITING)])
        try:
            with open(copy, "rb") as file:
                head = file.read(HEAD)
            if copy.stat().st_size == len(now) and same_camera(now, head):
                return copy
        except OSError:
            continue
    return None
