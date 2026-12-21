"""One camera = one ID, whatever its address (owner, 2026-12-05: option 1).

The station's id for a camera (devices.new_device_id, its short code on the ⚙) is written onto the camera by
«Підготовка камери» (/etc/uhyliant-id: on the camera's overlay, kept across reboots, gone after a reflash), and
the camera's network MAC addresses are kept in its record (identity['mac'] = the main one, identity['macs'] = all).
A camera found by a search is matched to a saved one by, in order:

1. the id read from the camera (preparation reads it over SSH: a camera that answers with another saved camera's
   id is that camera, see ``decide``);
2. its MAC address (the search reads it from this PC's neighbour table, no login, nothing sent to the camera);
3. its IP address only when nothing above tells (the old behaviour), and never when the MAC belongs to another
   saved camera.

So a camera whose DHCP address changed keeps its record, ID, name and own password; two cameras that swapped
addresses are not mixed up; a reflashed camera (id gone) is still known by its MAC and gets its id again.

The chip's own serial (owner's plan 2026-12-22, «one camera = one id» for licences) is the camera's lasting identity:
burnt into the SoC (SigmaStar's eFuse id through OpenIPC's ``ipcinfo -i``, the same one uhmac makes a lost MAC from;
another chip: /sys/devices/soc0/serial_number or /proc/cpuinfo's «Serial»), it survives any reflash, erase or new
MAC. Read with the id and MACs (identity['chip']); a camera whose chip says nothing is known by its MAC as before.
"""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

ID_FILE = "/etc/uhyliant-id"
_ID = re.compile(r"^[0-9A-Za-z_-]{1,64}$")
_MAC = re.compile(
    r"([0-9A-Fa-f]{2})[:-]([0-9A-Fa-f]{2})[:-]([0-9A-Fa-f]{2})[:-]([0-9A-Fa-f]{2})[:-]([0-9A-Fa-f]{2})[:-]([0-9A-Fa-f]{2})"
)
_NEIGHBOUR = re.compile(r"(\d{1,3}(?:\.\d{1,3}){3})\D[^\n]*?" + _MAC.pattern)

# The chip's serial, every source on its own line, the first valid one wins (read-only, busybox sh).
CHIP_COMMAND = (
    'echo "chip $(ipcinfo -i 2>/dev/null | head -n 1)"; '
    'echo "chip $(cat /sys/devices/soc0/serial_number 2>/dev/null | head -n 1)"; '
    "echo \"chip $(sed -n 's/^Serial[^:]*:[[:space:]]*//p' /proc/cpuinfo 2>/dev/null | head -n 1)\""
)
# Reads the id, every interface's MAC and the chip's serial in one go (busybox sh).
READ_COMMAND = (
    f"echo \"id $(cat {ID_FILE} 2>/dev/null)\"; "
    "for i in /sys/class/net/*; do n=${i##*/}; [ \"$n\" = lo ] || echo \"mac $n $(cat $i/address 2>/dev/null)\"; done; "
    + CHIP_COMMAND
)
_SERIAL = re.compile(r"^[0-9a-f]{8,64}$")


def valid_id(value) -> bool:
    return bool(_ID.match(str(value or "")))


def write_command(device_id: str) -> str:
    if not valid_id(device_id):
        raise ValueError("bad camera id")
    return f"printf '%s\\n' {device_id} > {ID_FILE}.tmp && mv {ID_FILE}.tmp {ID_FILE} && sync"


def normalize_mac(value) -> str:
    """'00-11-22-AA-BB-CC' → '00:11:22:aa:bb:cc'; '' for no address, broadcast, multicast or all zeros."""
    match = _MAC.search(str(value or ""))
    if not match:
        return ""
    mac = ":".join(match.groups()).lower()
    if mac in ("00:00:00:00:00:00", "ff:ff:ff:ff:ff:ff") or int(mac[:2], 16) & 1:
        return ""
    return mac


def normalize_chip(value) -> str:
    """A chip serial as lowercase hex ('0x' and spaces dropped), or '' when it is none: not 8–64 hex digits, or all
    zeros / all f (an unreadable eFuse; the same rule as the firmware's uhmac)."""
    text = re.sub(r"[\s:-]", "", str(value or "")).lower()
    text = text[2:] if text.startswith("0x") else text
    if not _SERIAL.match(text) or not text.strip("0") or not text.strip("f"):
        return ""
    return text


def parse_read(text) -> dict:
    """READ_COMMAND's answer → {'cameraId', 'mac' (eth0, else the first), 'macs' (all), 'chip' (serial or '')}."""
    camera_id, macs, main, chip = "", [], "", ""
    for line in str(text or "").splitlines():
        parts = line.split()
        if parts[:1] == ["id"] and len(parts) > 1 and valid_id(parts[1]):
            camera_id = parts[1]
        elif parts[:1] == ["chip"] and not chip:
            chip = normalize_chip("".join(parts[1:]))
        elif parts[:1] == ["mac"] and len(parts) > 2:
            mac = normalize_mac(parts[2])
            if mac and mac not in macs:
                macs.append(mac)
                if parts[1] == "eth0":
                    main = mac
    return {"cameraId": camera_id, "mac": main or (macs[0] if macs else ""), "macs": macs, "chip": chip}


def parse_neighbours(text) -> dict:
    """`arp -a` (Windows, any language) or /proc/net/arp → {ip: mac}."""
    out = {}
    for line in str(text or "").splitlines():
        match = _NEIGHBOUR.search(line)
        if match:
            mac = normalize_mac(match.group(0)[len(match.group(1)) :])
            if mac:
                out[match.group(1)] = mac
    return out


def neighbour_macs(run=subprocess.run, proc=Path("/proc/net/arp")) -> dict:
    """This PC's neighbour table (whom it just talked to on its own network). Never raises; {} when unknown.
    A camera behind a router or reached over the internet has no entry: it is matched by its id or address."""
    try:
        if os.name == "nt":
            done = run(
                ["arp", "-a"],
                capture_output=True,
                timeout=5,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            return parse_neighbours(bytes(done.stdout or b"").decode("utf-8", "ignore"))
        return parse_neighbours(proc.read_text(encoding="utf-8", errors="ignore"))
    except Exception:  # noqa: BLE001 - no MAC = matched by address, as before
        return {}


def unique_neighbours(table) -> dict:
    """The neighbour table without MACs seen at more than one address: Windows keeps an old entry for a while, so a
    camera that got a new DHCP address shows its MAC at both (owner's PC, 2026-12-08: the old address then took the
    camera's record). Such a MAC proves nothing about either address."""
    table = dict(table or {})
    seen: dict = {}
    for ip, mac in table.items():
        seen[mac] = seen.get(mac, 0) + 1
    return {ip: mac for ip, mac in table.items() if seen.get(mac) == 1}


def address_of(macs, table, besides="") -> str:
    """The one address where this PC sees one of these MACs (besides ``besides``), "" when none or several."""
    macs = {normalize_mac(m) for m in macs or ()} - {""}
    hits = sorted({ip for ip, mac in dict(table or {}).items() if mac in macs and ip != besides})
    return hits[0] if len(hits) == 1 else ""


def known_macs(item) -> set:
    identity = item.get("openipcIdentity") or {}
    macs = {normalize_mac(identity.get("mac"))}
    macs.update(normalize_mac(x) for x in identity.get("macs") or [] if isinstance(identity.get("macs"), list))
    macs.discard("")
    return macs


def chip_of(item) -> str:
    """The chip serial a saved camera's record knows, or ''."""
    return normalize_chip((item.get("openipcIdentity") or {}).get("chip"))


def match_saved(items, host="", mac="", camera_id="", chip=""):
    """The saved camera (deviceGroup 01; an archived one too, so a search never re-adds it) a found camera is: by its
    id, its chip serial, its MAC, then its address."""
    cameras = [x for x in items if x.get("deviceGroup") == "01"]
    if camera_id:
        found = next((x for x in cameras if x.get("id") == camera_id), None)
        if found:
            return found
    chip = normalize_chip(chip)
    if chip:
        found = next((x for x in cameras if chip_of(x) == chip), None)
        if found:
            return found
    mac = normalize_mac(mac)
    if mac:
        found = next((x for x in cameras if mac in known_macs(x)), None)
        if found:
            return found
    host = str(host or "").strip()
    if not host:
        return None
    found = next((x for x in cameras if str(x.get("host", "")).strip() == host), None)
    if found and mac and known_macs(found) and mac not in known_macs(found):
        # Another network card answers at this address: a different camera took it (two swapped addresses, or
        # a new one on the old address). A record that knows its MACs is not given to it.
        return None
    return found


def decide(device_id, camera_id, items, has_own=False, prepared=False):
    """What preparation does with the id it read from the camera at this record's address:
    ('write', '') no id there yet (a new or reflashed camera); ('ok', '') ours already;
    ('other', X) the camera is another saved camera X (addresses swapped): the records' addresses are fixed,
    nothing is written; ('adopt', X) a camera another station (outside a group) named first: this record takes
    its id, so one drone has one ID everywhere — only for a record this station has not prepared yet;
    ('write', '') when this station already prepared it or set its own password on it (its record counts)."""
    if not camera_id or camera_id == device_id:
        return ("ok", "") if camera_id else ("write", "")
    if any(x.get("id") == camera_id for x in items):
        return ("other", camera_id)
    if has_own or prepared or not valid_id(camera_id):
        return ("write", "")
    return ("adopt", camera_id)
