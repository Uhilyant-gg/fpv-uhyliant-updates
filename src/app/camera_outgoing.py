"""Where the camera sends its video by itself: Waybeam's ``outgoing.server`` in /etc/waybeam.json (Uhiles).

Uhiles keeps one destination, ``outgoing.server`` with ``outgoing.enabled``; its S01uhforget empties them at every
power-on. The station sets them LIVE through Waybeam's own HTTP API on the camera (``/api/v1/set`` on 127.0.0.1, run
over SSH with wget): both keys are Waybeam's live «outgoing» group (the socket is re-pointed, the sound follows the
video's socket), and /api/v1/set also saves them to /etc/waybeam.json, so the read below sees them. The read answers
in majestic's old «outgoing:» form (``parse`` reads that), so every caller stays as it is. A camera without
/etc/waybeam.json (not Uhiles: only to be flashed) is never changed: the write fails there.

NEVER a Waybeam restart (2026-12-09, the owner's SSC30KQ hung four times in 20 minutes): the station used to write
the file with json_cli and run ``S95waybeam restart`` after every power-on; the restart killed Waybeam while it was
still bringing the sensor up, the next start found the MI pipeline half torn down («MI_VENC_IMPL_DestroyChn Unable to
stop»), vpe/vif/venc threads stayed in D state, the load climbed to 13 and the watchdog reset the camera a few minutes
later. Waybeam itself documents the same wedge (CRASH_LOG.md: a restart wedges vpe0_P0_MAIN). Waybeam still starting
(its API not up yet) = tried for a few seconds, then the write fails and the station tries again later; Waybeam not
running = fails, nothing is started.

The image sets the rest of the video's own settings (intra refresh «uhyliant», qpDelta 0, sound, snapshot) itself,
once after every new image (firmware S01uhforget + waybeam-image.conf): the station no longer writes them.
"""

from __future__ import annotations

import re
import urllib.parse

OWN_CONFIG = "/etc/waybeam.json"  # our own firmware
OWN = f"[ -f {OWN_CONFIG} ]"
API = "http://127.0.0.1/api/v1/set"  # Waybeam's own HTTP API, on the camera itself only
API_TRIES = 3
# The new destination gets a full frame at once (owner's drone 2026-12-10, a power cycle in flight: Uhiles sends a full
# frame only when asked, the stream reached the station mid-way, and every ask waited for an agent not up yet: the
# picture came 9 s after the camera answered). Asked in the same login, right after the socket was re-pointed.
IDR = "http://127.0.0.1/request/idr"  # Waybeam still starting: tried this many times, a second apart (the SSH command's 10 s cover them)
TARGET_PATTERN = r"udp://(?:[A-Za-z0-9.-]+|\[[0-9a-fA-F:]+\]):\d{4,5}"  # never a shell word
_TARGET = re.compile(TARGET_PATTERN)

_READ_OWN = (
    f"u=$(json_cli -g .outgoing.server -i {OWN_CONFIG} 2>/dev/null | tr -d '\"');"
    f" e=$(json_cli -g .outgoing.enabled -i {OWN_CONFIG} 2>/dev/null);"
    " [ -n \"$u\" ] && printf 'outgoing:\\n  servers:\\n    - url: %s\\n      enabled: %s\\n' \"$u\" \"${e:-false}\""
)
READ_COMMAND = f"if {OWN}; then {_READ_OWN}; fi; true"


FOREIGN_CODE = 6  # another station's flight: its video is not touched (guard)
PILOT_NOTE = "/tmp/uhagent.armed"  # the camera agent's own word, every second: at=<uptime s>, pilot=<station id>
PILOT_FRESH_S = 5
SESSION = "/tmp/uhagent.session"  # the running agent's settings (camera_agent_wire.SESSION)
_ID = re.compile(r"[0-9a-f]{1,16}")

# Who is the camera's pilot now and its station's name, for «Пристрої» (read-only; named lines only: the session file
# holds the agent's key too).
PILOT_COMMAND = (
    f"echo now=$(cut -d. -f1 /proc/uptime); sed -n -e '/^at=/p' -e '/^armed=/p' -e '/^pilot=/p' {PILOT_NOTE} 2>/dev/null; "
    f"sed -n -e 's/^id=/s_id=/p' -e 's/^name=/s_name=/p' -e 's/^owner=/s_owner=/p' -e 's/^owner_name=/s_owner_name=/p' "
    f"{SESSION} 2>/dev/null"
)


def parse_pilot(text) -> dict:
    """PILOT_COMMAND's answer → {'id', 'name' ('' = not told), 'armed'}; {} = nobody, an old note or an agent before
    2.1.54."""
    said = {}
    for line in str(text or "").splitlines():
        name, sep, value = line.strip().partition("=")
        if sep:
            said.setdefault(name, value.strip())
    try:
        age = int(said["now"]) - int(said["at"])
    except (KeyError, ValueError):
        return {}
    pilot = said.get("pilot", "")
    if not _ID.fullmatch(pilot) or not -1 <= age <= PILOT_FRESH_S:
        return {}
    name = next(
        (said.get(n, "") for i, n in (("s_owner", "s_owner_name"), ("s_id", "s_name")) if said.get(i) == pilot), ""
    )
    name = "".join(c for c in name if c.isprintable())[:40]
    return {"id": pilot, "name": name, "armed": said.get("armed") == "1"}


def guard(me: str) -> str:
    """Shell text before the write: ends with FOREIGN_CODE when the camera's agent names another station as the pilot
    (owner 2026-12-31: «коли летить якась станція, ніяка інша не може перебити її відео»; a station that had just
    started did not know yet who flies). "" (no id of this station's own) and an agent before 2.1.54: no such word."""
    if not _ID.fullmatch(str(me or "")):
        return ""
    return (
        f"uh_p=$(sed -n 's/^pilot=//p' {PILOT_NOTE} 2>/dev/null); uh_t=$(sed -n 's/^at=//p' {PILOT_NOTE} 2>/dev/null);"
        " uh_n=$(cut -d. -f1 /proc/uptime);"
        f' [ -n "$uh_p" ] && [ "$uh_p" != "{me}" ] && [ $((uh_n - ${{uh_t:-0}})) -le {PILOT_FRESH_S} ]'
        f" && exit {FOREIGN_CODE};"
    )


def set_command(target: str, me: str = "") -> str:
    """Waybeam's one destination, the station's udp address (validated: never a shell word), set live through its
    API (see the module's notes: never a restart). Exit 0 = applied; 3 = Waybeam not running; 4 = its API did not
    take it; 5 = Waybeam asked for a restart (it never should for these keys); 6 = another station flies (guard). Fails on a camera without Uhiles."""
    if not _TARGET.fullmatch(str(target or "")):
        raise ValueError("target-invalid")
    query = f"outgoing.server={urllib.parse.quote(target, safe='')}&outgoing.enabled=true"
    live = (
        "i=0; while :; do"
        f" r=$(wget -q -T 2 -O - '{API}?{query}' 2>/dev/null);"
        " case \"$r\" in *reinit_pending*) exit 5;; *'\"ok\":true'* | *'\"ok\": true'*)"
        f" wget -q -T 2 -O /dev/null '{IDR}' 2>/dev/null; exit 0;; esac;"
        " pidof waybeam >/dev/null || exit 3;"
        f" i=$((i+1)); [ $i -ge {API_TRIES} ] && exit 4; sleep 1;"
        " done"
    )
    return f"{OWN} && ( {guard(me)} {live} )"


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
