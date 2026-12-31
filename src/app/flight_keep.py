"""Which flights stay in the black box folder: KEEP_BYTES in all (audit 2026-12-31, finding 7).

Up to 2.1.54 the newest 200 flights stayed. On the owner's PC 183 of them were bench runs without ARM: they pushed real
flights out. Now, over the limit, runs in which the motors never were on go first, the oldest first; then the oldest flights with
ARM. Never the flight that runs, nor the one that just ended (its summary is on the screen).

Which flight is older is not asked of its folder's name alone: a PC whose clock went back named the newest flight as the oldest,
and it was deleted. ORDER_FILE holds the flights in the order they came. Nothing here runs on the screen's thread.
"""

from __future__ import annotations

import os
import re
import shutil
import threading
import time
from pathlib import Path

from flight_files import HEADER
from json_store import read_json_dict, write_json_atomic

KEEP_BYTES = 2 * 1024**3  # the coordinator's choice (2026-12-31), the owner may change it
ORDER_FILE = "order.json"  # {"flights": [[folder's name, armed or null = not looked yet], ...]}, the oldest first
NAME = re.compile(r"^\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2}")
GOING = "~removing "
WRITTEN_S = 3600.0  # a flight without its end, written to this lately: another station of this PC flies

_turn = threading.Lock()  # the thread of the flight before may still be at it


def flights(root) -> list[Path]:
    """The flight folders this station wrote, by name. Never anything else in the folder."""
    try:
        return sorted(p for p in Path(root).iterdir() if NAME.match(p.name) and p.is_dir() and (p / HEADER).exists())
    except OSError:
        return []


def size(folder: Path) -> int:
    total = 0
    for place, _, names in os.walk(folder):
        for name in names:
            try:
                total += os.stat(os.path.join(place, name)).st_size
            except OSError:
                pass
    return total


def was_armed(folder: Path) -> bool:
    """Were the motors on in this flight? One that cannot be read counts as armed: it stays longer."""
    try:
        for name, sign in (("events.jsonl", b'"armed"'), ("seconds.jsonl", b'"armed": true')):
            if not (folder / name).exists():
                continue
            with open(folder / name, "rb") as file:
                end = b""
                while piece := file.read(1 << 20):
                    if sign in end + piece:
                        return True
                    end = piece[-len(sign) :]
    except OSError:
        return True
    return False


def _in_order(root: Path, newest: Path | None):
    """[(folder, armed or None)], the oldest first. Flights not seen before are newer than all that were."""
    here = {p.name: p for p in flights(root)}
    known = {}
    said = read_json_dict(root / ORDER_FILE).get("flights")
    for entry in said if isinstance(said, list) else []:
        if isinstance(entry, list) and len(entry) == 2 and isinstance(entry[0], str) and entry[0] in here:
            known[entry[0]] = entry[1] if isinstance(entry[1], bool) else None
    new = [name for name in here if name not in known]
    if newest is not None and newest.name in new:
        new.remove(newest.name)
        new.append(newest.name)
    return [(here[name], known.get(name)) for name in [*known, *new]]


def _write_order(root: Path, order):
    entries = [[folder.name, armed] for folder, armed in order]
    if len(entries) < 2 or read_json_dict(root / ORDER_FILE).get("flights") == entries:
        return  # one flight has no order
    try:
        write_json_atomic(root / ORDER_FILE, {"flights": entries}, ensure_ascii=False, indent=0)
    except OSError:
        pass  # a full disk: the names tell the order until it can be written


def _being_written(folder: Path) -> bool:
    if (folder / "summary.json").exists():
        return False
    try:
        return abs(time.time() - max(f.stat().st_mtime for f in folder.iterdir())) < WRITTEN_S
    except (OSError, ValueError):
        return True


def _remove(folder: Path) -> bool:
    """All of it or nothing: Windows does not rename a folder with an open file, while a deletion takes what it can."""
    going = folder.with_name(GOING + folder.name)
    try:
        folder.rename(going)
    except OSError:
        return False
    shutil.rmtree(going, ignore_errors=True)
    return True


def tidy(root, newest: Path | None = None, running=lambda: None, cap: int | None = None) -> list[Path]:
    """After a flight. ``newest``: the one that just ended; ``running``: () -> the folder of the flight that runs now (it
    may begin meanwhile). The flights that stay, the oldest first."""
    cap = KEEP_BYTES if cap is None else cap
    root = Path(root)
    with _turn:
        try:
            left = [p for p in root.iterdir() if p.name.startswith(GOING) and NAME.match(p.name[len(GOING) :])]
        except OSError:
            return []
        for folder in left:  # the station was closed in the middle of a deletion
            shutil.rmtree(folder, ignore_errors=True)
        order = _in_order(root, newest)
        sizes = {folder: size(folder) for folder, _ in order}
        total = sum(sizes.values())
        if total > cap:
            order = [(folder, was_armed(folder) if armed is None else armed) for folder, armed in order]
            gone = set()
            for folder, _ in sorted(order, key=lambda entry: entry[1]):  # keeps the order inside both kinds
                if total <= cap:
                    break
                if folder == newest or folder == running() or _being_written(folder):
                    continue
                if _remove(folder):
                    gone.add(folder)
                    total -= sizes[folder]
            # A flight that has not ended may still arm.
            order = [(f, armed if (f / "summary.json").exists() else None) for f, armed in order if f not in gone]
        _write_order(root, order)
        return [folder for folder, _ in order]
