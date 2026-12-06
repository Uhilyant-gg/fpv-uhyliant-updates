"""Where the camera sends its video by itself («Адреса станції»): majestic's ``outgoing.servers`` list.

Since 2026-08 majestic keeps every destination as an entry of ``outgoing.servers`` (``outgoing.enabled`` and
``outgoing.server`` were one value for all and are gone; writing them through the API answers 404). A camera with no
``outgoing:`` section publishes nowhere. The station owns that section on its cameras: it writes exactly one entry,
the station's own udp address, and the «forget at power-off» script (camera_guard) removes the whole section.

The section is rewritten in /etc/majestic.yaml directly (awk, then majestic reloads), so it never depends on which
``cli`` build the camera has (sequence support in yaml-cli came in 2026-07, and it cannot start a new list).
"""

from __future__ import annotations

import re

CONFIG = "/etc/majestic.yaml"
_TARGET = re.compile(r"udp://[A-Za-z0-9.-]+:\d{4,5}")

# The majestic.yaml without its top-level «outgoing:» section (until the next top-level line).
_DROP = "awk '/^outgoing:/{s=1;next} s&&/^[^ #]/{s=0} !s' " + CONFIG

READ_COMMAND = "awk '/^outgoing:/{s=1;print;next} s&&/^[^ #]/{s=0} s' " + CONFIG + " 2>/dev/null; true"
CLEAR_COMMAND = (
    f"[ -f {CONFIG} ] && grep -q '^outgoing:' {CONFIG} && {_DROP} > {CONFIG}.uh && cat {CONFIG}.uh > {CONFIG};"
    f" rm -f {CONFIG}.uh; true"
)
RELOAD = "killall -1 majestic 2>/dev/null; true"


def set_command(target: str) -> str:
    """majestic.yaml with one destination: the station's udp address (validated: never a shell word)."""
    if not _TARGET.fullmatch(str(target or "")):
        raise ValueError("target-invalid")
    return (
        f"touch {CONFIG} && {_DROP} > {CONFIG}.uh"
        f" && printf 'outgoing:\\n  servers:\\n    - %s\\n' '{target}' >> {CONFIG}.uh"
        f" && cat {CONFIG}.uh > {CONFIG}; rm -f {CONFIG}.uh"
    )


def parse(text) -> dict:
    """The «outgoing:» section as {'servers': [every destination], 'target': the first udp one that is on, or ''}."""
    servers, target = [], ""
    current = None
    for raw in str(text or "").splitlines():
        line = raw.split(" #", 1)[0].rstrip()
        stripped = line.strip()
        if stripped.startswith("- "):
            item = stripped[2:].strip().strip('"').strip("'")
            if item.startswith("url:"):
                item = item[4:].strip().strip('"').strip("'")
            current = {"url": item, "enabled": True}
            servers.append(current)
        elif current is not None and stripped.startswith("url:"):
            current["url"] = stripped[4:].strip().strip('"').strip("'")
        elif current is not None and stripped.startswith("enabled:"):
            current["enabled"] = stripped[8:].strip().strip('"').lower() != "false"
    for entry in servers:
        if entry["enabled"] and entry["url"].startswith("udp://") and not target:
            target = entry["url"]
    return {"servers": [x["url"] for x in servers], "target": target}
