"""The switch actions and the learned stick order of each radio, on disk (``controller-radios.json``).

``{"last": name, "radios": {name: {"actions": {key: action}, "sticks": {...}}}}``; a name = controller_serial.radio_name,
an action = ``{"channel", "low", "high", "at"}`` or ``{"at"}`` = taken off; ``at``: when the pilot did it (seconds).

Two programs' parts write here, both on the screen's thread: controller_actions (what was changed on this PC) and
cloud_station (what was changed on another one). So nobody writes the file from memory: a writer takes it as it is now
and changes its own part; one that cannot be read now is not written either (OSError).

Between the PCs of an account the ACTIONS are joined one by one, the later ``at`` of each wins, whenever and in whatever
order the PCs meet the cloud (reviews of #1025: a whole file, then a whole record, lost what was just assigned).
``last`` and the stick order stay on this PC: every PC learns the order from the first movements.

The older ``controller-actions.json`` said nothing about the radio. It is never written: an older station of the same
account still has its own.
"""

from __future__ import annotations

import json
import time
from pathlib import Path

from controller_serial import radio_name
from json_store import read_json, write_json_atomic

FILE = "controller-radios.json"
OLD_FILE = "controller-actions.json"
MAX_RADIOS = 100  # only so that the file cannot grow without end; the one not used for the longest goes first

generation = 0  # grows with every record the cloud changed here


def _part(record, name) -> dict:
    found = record.get(name) if isinstance(record, dict) else None
    return found if isinstance(found, dict) else {}


def _actions(record) -> dict:
    return {k: v for k, v in _part(record, "actions").items() if isinstance(v, dict)}


def _at(action) -> int:
    at = (action or {}).get("at")
    return at if isinstance(at, int) and not isinstance(at, bool) else 0


def load(path) -> tuple[dict, str]:
    """(radio → its record, the radio used last or ""). OSError: the file is there and cannot be read now; a damaged one
    is as good as none (json_store has put its copy back if there was one)."""
    missing = object()
    data = read_json(path, missing)
    if data is missing and Path(path).exists():
        try:
            data = json.loads(Path(path).read_text(encoding="utf-8"))
        except ValueError:
            data = None
    data = data if isinstance(data, dict) else {}
    radios = {
        name: {"actions": _actions(record), "sticks": _part(record, "sticks")}
        for name, record in _part(data, "radios").items()
        if radio_name(name)
    }
    return radios, radio_name(data.get("last")) or ""


def _write(path, radios, last):
    for name in [n for n in radios if n != last][: max(0, len(radios) - MAX_RADIOS)]:
        del radios[name]
    write_json_atomic(path, {"last": last, "radios": radios})


def _taken_last(radios, name) -> dict:
    """This radio's record, put at the end: it is the one used last."""
    radios[name] = radios.pop(name, None) or {"actions": {}, "sticks": {}}
    return radios[name]


def change(path, name, changes) -> None:
    """What the pilot has done to this radio's actions here: key → {channel, low, high}, or None = taken off."""
    radios, _last = load(path)
    actions = _taken_last(radios, name)["actions"]
    for key, action in changes.items():
        actions[key] = {**(action or {}), "at": max(int(time.time()), _at(actions.get(key)) + 1)}
    _write(path, radios, name)


def learned(path, name, sticks) -> None:
    """This radio's stick order."""
    radios, _last = load(path)
    _taken_last(radios, name)["sticks"] = dict(sticks)
    _write(path, radios, name)


def used(path, name) -> None:
    """This radio is plugged in: kept for this PC only, no record is made or changed."""
    radios, last = load(path)
    if last == name:
        return
    if name in radios:
        _taken_last(radios, name)
    _write(path, radios, name)


# --- the account's other PCs ---------------------------------------------------------------------------------------
def shared(path) -> dict:
    """radio → what of its record the other PCs get; a radio whose actions were never touched is not told."""
    return {name: {"actions": r["actions"]} for name, r in load(path)[0].items() if r["actions"]}


def join(one, other) -> dict:
    """Both records' actions, of each the later one. The same for (one, other) and (other, one)."""
    mine, theirs = _actions(one), _actions(other)

    def later(key):
        found = [a[key] for a in (mine, theirs) if key in a]
        return max(found, key=lambda action: (_at(action), json.dumps(action, sort_keys=True)))

    return {"actions": {key: later(key) for key in sorted({*mine, *theirs})}}


def put(path, name, record) -> bool:
    """What the cloud holds of this radio, joined with what is here now; controller_actions looks at the file again."""
    global generation
    if not radio_name(name):
        return False
    radios, last = load(path)
    if name not in radios and len(radios) >= MAX_RADIOS:
        return True  # no room: the cloud keeps it
    here = radios.setdefault(name, {"actions": {}, "sticks": {}})
    actions = join(here, record)["actions"]
    if actions != here["actions"]:
        here["actions"] = actions
        _write(path, radios, last)
        generation += 1
    return True


def restored(data):
    """The file from a copy the pilot restores: what it says is his newest wish, else the cloud would undo it."""
    now = int(time.time())
    for record in _part(data, "radios").values():
        for action in _actions(record).values():
            action["at"] = now
    return data


def old_actions(path) -> bool:
    """Actions saved before 2.1.54, without a radio, wait beside and nothing has been written here yet."""
    if Path(path).exists():
        return False
    data = read_json(Path(path).with_name(OLD_FILE))
    return isinstance(data, dict) and bool(data.get("actions") or data.get("swap"))
