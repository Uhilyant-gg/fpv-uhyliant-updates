"""Older station keys kept beside the current one (Credential Manager ``<name>-old``: 32-byte keys, newest last).

A PC that joins a cloud account takes the account's key; cameras it flashed with its own stay reachable (SSH) and
recognised (flash mark) through these. Keys are only added.
"""

from __future__ import annotations

SIZE = 32
KEEP = 8


def split(raw) -> list:
    raw = bytes(raw or b"")
    return [raw[i : i + SIZE] for i in range(0, len(raw) - len(raw) % SIZE, SIZE)]


def old_keys(vault, name) -> list:
    try:
        return split(vault.get(name + "-old"))
    except Exception:  # noqa: BLE001 - no key store or nothing readable: no older keys
        return []


def keep_old(vault, name, keys) -> None:
    """A failed read raises: the kept keys are not written over by the new one alone."""
    every = split(vault.get(name + "-old"))
    fresh = [bytes(k) for k in keys if len(k) == SIZE and bytes(k) not in every]
    if fresh:
        vault.put(name + "-old", b"".join((every + fresh)[-KEEP:]))
