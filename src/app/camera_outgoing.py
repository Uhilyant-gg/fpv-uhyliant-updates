"""Where the camera sends its video by itself («Адреса станції»): majestic's ``outgoing.servers`` list.

Since 2026-08 majestic keeps every destination as an entry of ``outgoing.servers`` (``outgoing.enabled`` and
``outgoing.server`` were one value for all and are gone; writing them through the API answers 404). A camera with no
``outgoing:`` section publishes nowhere. The station owns that section on its cameras: it writes exactly one entry,
the station's own udp address, and the «forget at power-off» script (camera_guard) removes the whole section.

The section is rewritten in /etc/majestic.yaml directly (awk, then majestic reloads), so it never depends on which
``cli`` build the camera has (sequence support in yaml-cli came in 2026-07, and it cannot start a new list).

Our own firmware (own_firmware; Waybeam instead of majestic) keeps one destination, ``outgoing.server`` with
``outgoing.enabled``, in /etc/waybeam.json; its S01uhforget empties them at every power-on. The same commands work on
both: on a camera with /etc/waybeam.json they set it with json_cli and restart Waybeam, and the read answers in the
same «outgoing:» form, so every caller stays as it is.

The same write keeps our firmware's video on intra refresh (owner, 2026-12-07): ``video0.resilience`` «uhyliant» (no
periodic full frames, a wave heals losses; our image from 0.2.3 knows it, an older one falls back to «off») and
``video0.qpDelta`` 0 (a full frame asked for after a loss is as sharp as the others, never Waybeam's starved −12). An
update that keeps the settings (sysupgrade without -n) keeps the old waybeam.json too: this sets them on every camera
at the next connect, with the restart the address needs anyway.
"""

from __future__ import annotations

import re

CONFIG = "/etc/majestic.yaml"
OWN_CONFIG = "/etc/waybeam.json"  # our own firmware
OWN = f"[ -f {OWN_CONFIG} ]"
# Our firmware's video settings the station owns (Waybeam's keys; see above).
OWN_VIDEO = (("video0.resilience", "uhyliant"), ("video0.qpDelta", "0"))
OWN_RESTART = "for s in /etc/init.d/S*waybeam*; do [ -x \"$s\" ] && \"$s\" restart >/dev/null 2>&1; done; true"
TARGET_PATTERN = r"udp://(?:[A-Za-z0-9.-]+|\[[0-9a-fA-F:]+\]):\d{4,5}"  # never a shell word
_TARGET = re.compile(TARGET_PATTERN)

# The majestic.yaml without its top-level «outgoing:» section (until the next top-level line).
_DROP = "awk '/^outgoing:/{s=1;next} s&&/^[^ #]/{s=0} !s' " + CONFIG

_READ_OWN = (
    f"u=$(json_cli -g .outgoing.server -i {OWN_CONFIG} 2>/dev/null | tr -d '\"');"
    f" e=$(json_cli -g .outgoing.enabled -i {OWN_CONFIG} 2>/dev/null);"
    " [ -n \"$u\" ] && printf 'outgoing:\\n  servers:\\n    - url: %s\\n      enabled: %s\\n' \"$u\" \"${e:-false}\""
)
READ_COMMAND = (
    f"if {OWN}; then {_READ_OWN}; else"
    " awk '/^outgoing:/{s=1;print;next} s&&/^[^ #]/{s=0} s' " + CONFIG + " 2>/dev/null; fi; true"
)
CLEAR_COMMAND = (
    f"[ -f {CONFIG} ] && grep -q '^outgoing:' {CONFIG} && {_DROP} > {CONFIG}.uh && cat {CONFIG}.uh > {CONFIG};"
    f" rm -f {CONFIG}.uh; true"
)
RELOAD = "killall -1 majestic 2>/dev/null; true"


def set_command(target: str) -> str:
    """majestic.yaml with one destination: the station's udp address (validated: never a shell word). On our own
    firmware: Waybeam's outgoing.server, then Waybeam restarts."""
    if not _TARGET.fullmatch(str(target or "")):
        raise ValueError("target-invalid")
    video = "".join(f" && json_cli -s .{key} {value} -i {OWN_CONFIG}" for key, value in OWN_VIDEO)
    own = (
        f"json_cli -s .outgoing.server '{target}' -i {OWN_CONFIG}"
        f" && json_cli -s .outgoing.enabled true -i {OWN_CONFIG}{video} && {OWN_RESTART}"
    )
    return (
        f"if {OWN}; then {own}; else touch {CONFIG} && {_DROP} > {CONFIG}.uh"
        f" && printf 'outgoing:\\n  servers:\\n    - %s\\n' '{target}' >> {CONFIG}.uh"
        f" && cat {CONFIG}.uh > {CONFIG}; rm -f {CONFIG}.uh; fi"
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
