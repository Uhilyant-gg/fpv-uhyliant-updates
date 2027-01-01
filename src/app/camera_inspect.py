"""Read from the camera what a technician would otherwise type: the
Starlink IPv6 address, firmware variant, flash size and free space.

Only a fixed set of read-only commands is sent, and one write: the camera's clock is set from this PC's when it is
CLOCK_SYNC_S or more off (owner 2026-12-16: always synced, no button; every read, so every connect). Every parser
tolerates a missing command or an unexpected answer: the value then stays unknown.
"""

from __future__ import annotations

import ipaddress
import re
import time

import camera_outgoing
import camera_sensor
import camera_setup as cs

READ_ONLY_COMMANDS = {
    "ipv6": "ip -6 -o addr show scope global",
    "release": "cat /etc/os-release",
    "mtd": "cat /proc/mtd",
    "overlay": "df -k /overlay",
    # Where the camera sends its video by itself (the station's static IP): it forgets it at power-on (camera_guard).
    "outgoing": camera_outgoing.READ_COMMAND,
    # The camera's chip and sensor, so the station knows the hardware without asking anyone.
    # U-Boot's «soc» first: on the official firmware 2026-12 ``ipcinfo --chip-name`` names only the family
    # («ssc33x» on the owner's SSC30KQ, 2026-12-07), which no firmware is pinned for.
    "chip": "fw_printenv -n soc 2>/dev/null | grep . || ipcinfo --chip-name",
    # The sensor by its running driver and U-Boot's setting, NEVER `ipcinfo --short-sensor`: it probes the sensor itself
    # (/dev/mem + I2C) while Waybeam drives it; on the real SSC30KQ it ran 5-10 s, failed and the camera hung
    # (2026-12-08 21:58, 12-09 17:18).
    "sensor": camera_sensor.COMMAND,
    # The IR-cut filter's two pins: Uhiles v0.2.8 knows them (uhircut: U-Boot uh_ircut or the board's own; there is
    # no majestic to read nightMode from). camera_agent passes them to the agent.
    "ircut": "uhircut",
    # The camera's clock (UTC seconds): set from this PC's when it is off (sync_clock).
    "clock": "date -u +%s",
    # The camera's own WireGuard (Uhiles): when its tunnel last shook hands with the hub («handshake=<s ago>», -1 never).
    "wg": "/usr/bin/uhwg status 2>/dev/null",
    # The USB video devices (any UVC camera or grabber; found as the camera's own uh_pip does), and how long it is up.
    "usb": 'for n in /sys/class/video4linux/video*; do [ -f "$n/device/../idVendor" ] && cat "$n/name"; done; '
    'echo "up=$(cut -d. -f1 /proc/uptime)"',
}
CLOCK_SYNC_S = 2.0  # `date` counts whole seconds: a smaller difference is its rounding


def clock_set_command(epoch: float) -> str:
    """Set the camera's clock to ``epoch`` (UTC): BusyBox `date -s @N`, else its «YYYY-MM-DD hh:mm:ss» form."""
    stamp = time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(int(epoch)))
    return f"date -u -s @{int(epoch)} >/dev/null 2>&1 || date -u -s '{stamp}' >/dev/null"


def sync_clock(session, clock_text: str, read_at: float, wall=time.time) -> dict:
    """{clockOffsetS: camera − PC in seconds before the sync, clockSynced} from the camera's ``date -u +%s`` answer read
    at PC time ``read_at``; the camera's clock is set when it is CLOCK_SYNC_S or more off. {} when unknown."""
    try:
        camera = int(str(clock_text or "").strip().splitlines()[-1])
    except (IndexError, ValueError):
        return {}
    offset = round(camera - read_at, 1)
    if abs(offset) < CLOCK_SYNC_S:
        return {"clockOffsetS": offset, "clockSynced": True}
    try:
        code, _ = session.run(clock_set_command(wall()))
    except Exception:  # noqa: BLE001 - tried again at the next read
        code = 1
    return {"clockOffsetS": offset, "clockSynced": code == 0}


def parse_wg(text: str, wall: float) -> dict:
    """«uhwg status» → {wgHandshakeAt: PC time of the camera's last handshake with the hub, -1 never}; {} unknown."""
    for line in str(text or "").splitlines():
        key, sep, value = line.partition("=")
        if sep and key.strip() == "handshake":
            try:
                age = int(value.strip())
            except ValueError:
                return {}
            return {"wgHandshakeAt": round(wall - age, 1) if age >= 0 else -1}
    return {}


def parse_usb(text: str) -> dict:
    """{usb: [the USB video devices' names], uptimeS}; {} = not known (no answer): that is not «none»."""
    lines = [line.strip() for line in str(text or "").splitlines() if line.strip()]
    if not lines or not lines[-1].startswith("up=") or not lines[-1][3:].isdigit():
        return {}
    return {"usb": list(dict.fromkeys(lines[:-1])), "uptimeS": int(lines[-1][3:])}


def parse_ircut(text: str) -> list:
    """[pin1, pin2] from uhircut (one per line), or [] (none or unknown: Uhiles before v0.2.8)."""
    values = [line.strip().strip('"') for line in str(text or "").splitlines() if line.strip()]
    pins = [int(v) for v in values if v.isdigit() and int(v) < 512]
    return pins if len(pins) == 2 and pins[0] != pins[1] else []


def parse_token(text: str) -> str:
    """One short hardware name (e.g. "gk7205v300", "imx307"), or empty."""
    value = text.strip().splitlines()[0].strip() if text.strip() else ""
    return value if re.fullmatch(r"[A-Za-z0-9_.-]{2,32}", value) else ""


def parse_global_ipv6(text: str) -> list[str]:
    """Public IPv6 addresses (not ULA, not link-local)."""
    found = []
    for match in re.finditer(r"inet6 ([0-9a-fA-F:]+)/\d+", text):
        try:
            address = ipaddress.IPv6Address(match.group(1))
        except ValueError:
            continue
        if address.is_global:
            found.append(str(address))
    return found


def parse_release(text: str) -> dict:
    values = dict(re.findall(r'^([A-Z_]+)="?([^"\n]*)"?$', text, re.M))
    # The official firmware 2026-12 is a Buildroot build (NAME=Buildroot) that names itself by OPENIPC_VERSION.
    name = values.get("NAME", "")
    if values.get("OPENIPC_VERSION") and name.lower() in ("", "buildroot"):
        name = "OpenIPC"
    variant = values.get("BUILD_OPTION", "")
    version = values.get("OPENIPC_VERSION") or values.get("VERSION_ID", "")
    if variant.lower() == "uhyliant" and values.get("UHYLIANT_VERSION"):
        # Our own image (own_firmware): its own version, not the OpenIPC base it was built from.
        name, version = "Uhiles", values["UHYLIANT_VERSION"]
    return {"firmware": name, "variant": variant, "version": version}


def parse_flash_mb(text: str) -> int:
    sizes = re.findall(r"^mtd\d+:\s+([0-9a-fA-F]+)\s", text, re.M)
    total = sum(int(size, 16) for size in sizes)
    return round(total / (1024 * 1024)) if total else 0


def parse_free_kb(text: str) -> int:
    lines = [line.split() for line in text.splitlines() if line.strip()]
    if len(lines) >= 2 and len(lines[-1]) >= 4 and lines[-1][3].isdigit():
        return int(lines[-1][3])
    return 0


def read_facts(session, wall=time.time) -> dict:
    def run(key):
        code, output = session.run(READ_ONLY_COMMANDS[key])
        return output if code == 0 else ""

    facts = {
        "ipv6": parse_global_ipv6(run("ipv6")),
        "flashMb": parse_flash_mb(run("mtd")),
        "freeKb": parse_free_kb(run("overlay")),
    }
    facts.update(parse_release(run("release")))
    facts["ircutPins"] = parse_ircut(run("ircut"))
    facts["platform"] = parse_token(run("chip"))
    facts["sensor"] = camera_sensor.of(run("sensor"))
    # "" = the camera sends to nobody (no «outgoing:» section: it forgot at power-off).
    facts["push"] = camera_outgoing.parse(run("outgoing"))["target"]
    facts.update(parse_wg(run("wg"), wall()))
    usb = parse_usb(run("usb"))
    if usb:
        facts["usbVideo"] = usb
    before = wall()
    clock = run("clock")
    after = wall()
    facts.update(sync_clock(session, clock, (before + after) / 2, wall))
    return facts


def inspect_camera(host: str, credentials, shell) -> dict:
    """Facts about the camera, or a login/connection problem. Never raises."""

    def action(session):
        return {"state": "read", **read_facts(session)}

    return cs.with_camera(host, credentials, shell, action)


OPEN_WAIT_S = 3.0


class InspectorPool:
    """Keeps one SSH session per camera open between reads.

    Reading every few seconds must not log in every time: the handshake is the
    expensive part on the camera's small CPU. The session is reused until it
    fails or ``close_all`` is called (before a flight).
    """

    def __init__(self, credentials, shell):
        import threading

        self._credentials = credentials
        self._shell = shell
        self._sessions: dict[str, object] = {}
        self._lock = threading.Lock()

    def inspect(self, host: str) -> dict:
        with self._lock:
            session = self._sessions.get(host)
        if session is not None:
            try:
                return {"state": "read", **read_facts(session)}
            except Exception:
                self._close(host)
        return self._login_and_read(host)

    def _login_and_read(self, host: str) -> dict:
        with cs.key_round():
            return self._first_that_opens(host, cs.key_taken_first(host, self._credentials(host)))

    def _first_that_opens(self, host: str, logins) -> dict:
        last = "no-access"
        for username, password in logins:
            if not password:
                continue
            shell = self._shell(host, username, password)
            try:
                session = shell.__enter__()
            except cs.SetupError as error:
                last = error.state
                if last != "no-access":
                    break
                continue
            except Exception:
                last = "failed"
                break
            try:
                facts = read_facts(session)
            except Exception:
                shell.__exit__(None, None, None)
                return {"state": "failed", "message": cs.MESSAGES["failed"]}
            with self._lock:
                self._sessions[host] = session
            return {"state": "read", **facts}
        return {"state": last, "message": cs.MESSAGES[last]}

    def through_open(self, host: str, work):
        """``work(session)`` in the session open to this camera; None: there is none, or it did not answer in
        OPEN_WAIT_S (the link broke: paramiko alone would wait for an hour), and it is closed then."""
        import threading

        with self._lock:
            session = self._sessions.get(host)
        if session is None:
            return None
        said = []

        def run():
            try:
                said.append(work(session))
            except Exception:  # noqa: BLE001 - a dead session: the caller logs in
                pass

        thread = threading.Thread(target=run, name="camera-question", daemon=True)
        thread.start()
        thread.join(OPEN_WAIT_S)
        if not said:
            self._close(host, session)
            return None
        return said[0]

    def _close(self, host: str, only=None):
        with self._lock:
            if only is not None and self._sessions.get(host) is not only:
                return  # opened anew meanwhile
            session = self._sessions.pop(host, None)
        if session is not None:
            try:
                session.__exit__(None, None, None)
            except Exception:
                pass

    def close_all(self):
        with self._lock:
            hosts = list(self._sessions)
        for host in hosts:
            self._close(host)

    @property
    def open_sessions(self) -> int:
        return len(self._sessions)


def firmware_name(facts: dict) -> str:
    """«Uhiles 2.1.25»: the firmware's name and version (the camera ⚙ firmware row)."""
    variant = "" if str(facts.get("variant", "")).lower() == "uhyliant" else facts.get("variant")
    return " ".join(x for x in (facts.get("firmware"), variant, facts.get("version")) if x)


def summary(facts: dict) -> str:
    """One line for the camera settings, in plain language."""
    if not facts:
        return ""
    parts = []
    name = firmware_name(facts)
    if name:
        parts.append(name)
    if facts.get("flashMb"):
        parts.append(f"флеш {facts['flashMb']} МБ")
    if facts.get("freeKb"):
        parts.append(f"вільно {facts['freeKb'] / 1024:.1f} МБ".replace(".", ","))
    return " · ".join(parts)
