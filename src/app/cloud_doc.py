"""Merging this PC's data with the cloud's, record by record (pure: no files, no network).

The cloud's document is ``{"v": 1, "items": {key: {"at": seconds, "v": value}}}``; ``v`` None = deleted. This PC keeps,
per key, what was last agreed with the cloud (``base``), what it holds now (``h``) and since when (``at``), all as
hashes. A side that did not change since the agreement gives way; when both changed, the later one wins; a key this
PC never agreed on takes the cloud's (a new PC's defaults never replace the account's).
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass

# Only these can be deleted by their absence: a missing settings file or secret is never a reason to delete the others'.
DELETABLE = ("device:", "server:")


def digest(value) -> str:
    if value is None:
        return ""
    text = json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def observe(local: dict, seen: dict, observable, now: int) -> dict:
    """What this PC holds now, noted beside what it last agreed (``seen`` is not changed)."""
    state = {key: dict(entry) for key, entry in seen.items()}
    for key, value in local.items():
        current = digest(value)
        entry = state.get(key)
        if entry is None:
            state[key] = {"base": None, "h": current, "at": now}
        elif entry.get("h") != current:
            entry.update(h=current, at=now)
    for key, entry in state.items():
        if key not in local and key.startswith(DELETABLE) and entry.get("h") and observable(key):
            entry.update(h="", at=now)
    return state


def changed_here(state: dict) -> bool:
    return any(entry.get("h") != entry.get("base") for entry in state.values())


@dataclass
class Merge:
    items: dict  # the cloud's new items
    apply: dict  # key -> value (None = delete) to put on this PC
    push: bool  # the cloud's items changed


def merge(local: dict, state: dict, remote: dict, observable, joins=None) -> Merge:
    """``joins``: the start of a key → join(mine, theirs): such records are put together, neither side wins as a whole
    (a side may be None)."""
    items, apply, push = dict(remote), {}, False
    gone = {
        k for k, e in state.items() if not e.get("h") and k not in local and k.startswith(DELETABLE) and observable(k)
    }
    for key in set(local) | set(remote) | gone:
        entry = state.get(key) or {}
        theirs = items.get(key)
        join = next((how for start, how in (joins or {}).items() if key.startswith(start)), None)
        if join is not None and observable(key):
            here, there = local.get(key), (theirs or {}).get("v")
            both = join(here, there)
            if digest(both) != digest(there):
                items[key], push = (
                    {"at": max(int(entry.get("at") or 0), int((theirs or {}).get("at") or 0)), "v": both},
                    True,
                )
            if digest(both) != digest(here):
                apply[key] = both
            continue
        if key not in local and key not in gone:
            # Never had it here (or a settings file went missing): taken once, never again after it was agreed.
            if theirs is not None and theirs.get("v") is not None and observable(key):
                if entry.get("base") != digest(theirs["v"]):
                    apply[key] = theirs["v"]
            continue
        value = local.get(key)
        mine = {"at": int(entry.get("at") or 0), "v": value}
        if theirs is None:
            if value is not None:
                items[key], push = mine, True
            continue
        if digest(theirs.get("v")) == digest(value):
            continue
        base = entry.get("base")
        if base is None:
            wins_mine = False  # a new PC takes the account's
        elif entry.get("h") == base:
            wins_mine = False
        elif digest(theirs.get("v")) == base:
            wins_mine = True
        else:
            wins_mine = mine["at"] > int(theirs.get("at") or 0)
        if wins_mine:
            items[key], push = mine, True
        else:
            apply[key] = theirs.get("v")
    return Merge(items, apply, push)


def settle(state: dict, local: dict, result: Merge, applied) -> dict:
    """The agreement after a sync: every key this PC now holds as the cloud does. A change that still waits to be
    applied keeps its old entry, so the next sync sees it again."""
    out = {key: dict(entry) for key, entry in state.items()}
    for key, item in result.items.items():
        if key in result.apply and key not in applied:
            continue
        if key not in local and key not in applied and key not in out:
            continue  # another server's record: carried along, not this PC's
        agreed = digest(item.get("v"))
        out[key] = {"base": agreed, "h": agreed, "at": int(item.get("at") or 0)}
    return out
