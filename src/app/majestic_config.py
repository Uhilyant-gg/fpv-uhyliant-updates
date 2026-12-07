"""majestic's settings as majestic itself runs them, read on the camera (over SSH).

The official OpenIPC firmware (2026-12) keeps in /etc/majestic.yaml only the keys that differ from majestic's built-in
defaults: an untouched camera has an EMPTY file (found on the owner's SSC30KQ, 2.6.12.05-lite, on 2026-12-07). Its
``cli`` (yaml-cli) reads only that file, so ``cli -g .video0.size`` answers nothing (exit 1) for every key still at
its default, though majestic has the key and runs with a value. majestic's own API answers every key with the value it
runs with (/api/v1/config.json), with no login when asked from the camera itself (127.0.0.1); /api/v1/set changes one
key, applies it and saves it (404 for a key this majestic does not have).

Nothing here is required: when the API does not answer (an older majestic, a login asked) the station knows only what
``cli -g`` says, as before.
"""

from __future__ import annotations

import json
import re
import time
import weakref

COMMAND = "wget -q -T 5 -O- http://127.0.0.1/api/v1/config.json 2>/dev/null"
_KEY = re.compile(r"^(\.[A-Za-z][A-Za-z0-9]*){2}$")
_VALUE = re.compile(r"^[A-Za-z0-9.x:_-]+$")
_CLI_GET = re.compile(r"^cli -g (\.[A-Za-z][A-Za-z0-9]*\.[A-Za-z][A-Za-z0-9]*)(?: 2>/dev/null)?$")
_CACHE: weakref.WeakKeyDictionary = weakref.WeakKeyDictionary()
MAX_AGE_S = 60.0  # a camera's defaults do not change; what the station sets is in the file (cli -g) anyway


def parse(text) -> dict:
    """config.json as {section: {key: value}}; {} when it is not that."""
    try:
        data = json.loads(str(text or "").strip() or "null")
    except ValueError:
        return {}
    if not isinstance(data, dict):
        return {}
    return {k: v for k, v in data.items() if isinstance(v, dict)}


def _text(value) -> str | None:
    if isinstance(value, dict):  # a key described with its range: its value
        for name in ("value", "current", "default"):
            if name in value:
                return _text(value[name])
        return None
    if value is None or isinstance(value, (list, dict)):
        return None
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def value(config: dict, key: str) -> str | None:
    """The value of ``.section.key`` as ``cli -g`` would print it, or None when majestic has no such key."""
    if not _KEY.match(str(key or "")):
        return None
    section, name = key[1:].split(".", 1)
    values = (config or {}).get(section)
    if not isinstance(values, dict) or name not in values:
        return None
    return _text(values[name])


def effective(session, max_age: float = MAX_AGE_S, clock=time.monotonic) -> dict:
    """majestic's running settings through this SSH session (kept ``max_age`` seconds per session)."""
    try:
        at, config = _CACHE[session]
        if max_age > 0 and clock() - at < max_age:
            return config
    except (KeyError, TypeError):
        pass
    try:
        code, out = session.run(COMMAND)
    except Exception:
        code, out = 1, ""
    config = parse(out) if code == 0 else {}
    try:
        _CACHE[session] = (clock(), config)
    except TypeError:
        pass
    return config


def set_command(key: str, new_value: str) -> str:
    """majestic's own API on the camera: the key set, applied and saved (validated: never a shell word)."""
    if not _KEY.match(str(key or "")) or not _VALUE.match(str(new_value or "")):
        raise ValueError("key-invalid")
    return f"wget -q -T 5 -O /dev/null 'http://127.0.0.1/api/v1/set?{key[1:]}={new_value}' 2>/dev/null"


def fill(answers: dict, commands: dict, session) -> dict:
    """``answers`` ({name: (exit code, output)} of ``commands``) with every failed ``cli -g .section.key`` answered from
    majestic's running settings when it has that key (asked once, only when one failed)."""
    out = dict(answers)
    config = None
    for name, command in commands.items():
        match = _CLI_GET.match(str(command or "").strip())
        answer = out.get(name)
        if not match or (isinstance(answer, tuple) and answer[0] == 0 and str(answer[1]).strip()):
            continue
        if config is None:
            config = effective(session)
        found = value(config, match.group(1))
        if found is not None:
            out[name] = (0, found)
    return out
