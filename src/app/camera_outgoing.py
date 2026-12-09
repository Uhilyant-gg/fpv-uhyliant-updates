"""Where the camera sends its video by itself: Waybeam's ``outgoing.server`` in /etc/waybeam.json (Uhiles).

Uhiles keeps one destination, ``outgoing.server`` with ``outgoing.enabled``; its S01uhforget empties them at every
power-on. The station sets it with json_cli and restarts Waybeam; the read answers in majestic's old «outgoing:» form
(``parse`` reads that), so every caller stays as it is. A camera without /etc/waybeam.json (not Uhiles: only to be
flashed) is never changed: the write fails there.

The same write keeps Uhiles' video on intra refresh (owner, 2026-12-07): ``video0.resilience`` «uhyliant» (no
periodic full frames, a wave heals losses; our image from 0.2.3 knows it, an older one falls back to «off») and
``video0.qpDelta`` 0 (a full frame asked for after a loss is as sharp as the others, never Waybeam's starved −12). An
update that keeps the settings (sysupgrade without -n) keeps the old waybeam.json too: this sets them on every camera
at the next connect, with the restart the address needs anyway.
"""

from __future__ import annotations

import re

OWN_CONFIG = "/etc/waybeam.json"  # our own firmware
OWN = f"[ -f {OWN_CONFIG} ]"
# Our firmware's video settings the station owns (Waybeam's keys; see above).
OWN_VIDEO = (("video0.resilience", "uhyliant"), ("video0.qpDelta", "0"))
OWN_RESTART = "for s in /etc/init.d/S*waybeam*; do [ -x \"$s\" ] && \"$s\" restart >/dev/null 2>&1; done; true"
TARGET_PATTERN = r"udp://(?:[A-Za-z0-9.-]+|\[[0-9a-fA-F:]+\]):\d{4,5}"  # never a shell word
_TARGET = re.compile(TARGET_PATTERN)

_READ_OWN = (
    f"u=$(json_cli -g .outgoing.server -i {OWN_CONFIG} 2>/dev/null | tr -d '\"');"
    f" e=$(json_cli -g .outgoing.enabled -i {OWN_CONFIG} 2>/dev/null);"
    " [ -n \"$u\" ] && printf 'outgoing:\\n  servers:\\n    - url: %s\\n      enabled: %s\\n' \"$u\" \"${e:-false}\""
)
READ_COMMAND = f"if {OWN}; then {_READ_OWN}; fi; true"


def set_command(target: str) -> str:
    """Waybeam's one destination: the station's udp address (validated: never a shell word), then Waybeam
    restarts. Fails on a camera without Uhiles."""
    if not _TARGET.fullmatch(str(target or "")):
        raise ValueError("target-invalid")
    video = "".join(f" && json_cli -s .{key} {value} -i {OWN_CONFIG}" for key, value in OWN_VIDEO)
    own = (
        f"json_cli -s .outgoing.server '{target}' -i {OWN_CONFIG}"
        f" && json_cli -s .outgoing.enabled true -i {OWN_CONFIG}{video} && {OWN_RESTART}"
    )
    return f"{OWN} && {{ {own}; }}"  # braces: the restart's «; true» never hides a missing file


def parse(text) -> dict:
    """The read's «outgoing:» form as {'servers': [every destination], 'target': the first udp one that is on, or ''}."""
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
