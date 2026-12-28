"""The switch actions and the learned stick order of each radio, on disk (``controller-radios.json``).

``{"last": name, "radios": {name: {"actions": {...}, "sticks": {...}}}}``; a name = controller_serial.radio_name.

Two programs' parts write here, both on the screen's thread: controller_actions (its radio's own record) and
cloud_station (a record made on another PC). So nobody writes the whole file from memory: a writer takes the file as it
is now and changes its one record, and ``generation`` tells controller_actions that the cloud changed something.

In the cloud every radio is a record of its own (cloud_station). ``last`` and the order of the records (the one used
last stands last) are this PC's alone: plugging a radio in changes nothing for the other PCs (review of #1025).

The older ``controller-actions.json`` said nothing about the radio. It is never written: an older station of the same
account still has its own (review of #1025: it erased the records of the new one, and the other way round).
"""

from __future__ import annotations

from pathlib import Path

from controller_serial import radio_name
from json_store import read_json, read_json_dict, write_json_atomic

FILE = "controller-radios.json"
OLD_FILE = "controller-actions.json"
MAX_RADIOS = 16  # so many radios' records are kept; the one not used for the longest goes first

generation = 0  # grows with every record the cloud put here


def valid(record) -> bool:
    return isinstance(record, dict) and all(isinstance(record.get(part, {}), dict) for part in ("actions", "sticks"))


def load(path) -> tuple[dict, str]:
    """(radio → its record, the radio used last or "")."""
    data = read_json_dict(path)
    found = data.get("radios")
    radios = {n: r for n, r in found.items() if radio_name(n) and valid(r)} if isinstance(found, dict) else {}
    return radios, radio_name(data.get("last")) or ""


def _write(path, radios, last):
    for name in [n for n in radios if n != last][: max(0, len(radios) - MAX_RADIOS)]:
        del radios[name]
    write_json_atomic(path, {"last": last, "radios": radios})


def save(path, name, record) -> None:
    """This radio's record, made here."""
    radios, _last = load(path)
    radios.pop(name, None)
    radios[name] = record
    _write(path, radios, name)


def used(path, name) -> None:
    """This radio is plugged in: kept for this PC only, no record is made or changed."""
    radios, last = load(path)
    if last == name:
        return
    if name in radios:
        radios[name] = radios.pop(name)
    _write(path, radios, name)


def put(path, name, record) -> bool:
    """The record another PC made; controller_actions looks at the file again."""
    global generation
    if not radio_name(name) or not valid(record):
        return False
    radios, last = load(path)
    radios.pop(name, None)
    radios[name] = record
    _write(path, radios, last)
    generation += 1
    return True


def old_actions(path) -> bool:
    """Actions saved before 2.1.54, without a radio, wait beside and nothing has been written here yet."""
    if Path(path).exists():
        return False
    data = read_json(Path(path).with_name(OLD_FILE))
    return isinstance(data, dict) and bool(data.get("actions") or data.get("swap"))
