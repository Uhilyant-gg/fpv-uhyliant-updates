"""Read from the camera what a technician would otherwise type: ZeroTier IDs, the
Starlink IPv6 address, firmware variant, flash size and free space.

Only a fixed set of read-only commands is sent. Every parser tolerates a missing
command or an unexpected answer: the value then stays unknown.
"""

from __future__ import annotations

import ipaddress
import re

import camera_outgoing
import camera_setup as cs
import majestic_config
import zerotier_local as zt

READ_ONLY_COMMANDS = {
    "ztInfo": "zerotier-cli info",
    "ztNetworks": "zerotier-cli listnetworks",
    "ipv6": "ip -6 -o addr show scope global",
    "release": "cat /etc/os-release",
    "mtd": "cat /proc/mtd",
    "overlay": "df -k /overlay",
    # What the camera's video service (majestic) is set to send.
    "videoCodec": "cli -g .video0.codec",
    "videoSize": "cli -g .video0.size",
    "videoFps": "cli -g .video0.fps",
    "videoBitrate": "cli -g .video0.bitrate",
    "videoGop": "cli -g .video0.gopSize",
    # Where the camera sends its video by itself (the station's static IP): it forgets it at power-on (camera_guard).
    "outgoing": camera_outgoing.READ_COMMAND,
    # The camera's chip and sensor, so the station knows the hardware without asking anyone.
    # U-Boot's «soc» first: on the official firmware 2026-12 ``ipcinfo --chip-name`` names only the family
    # («ssc33x» on the owner's SSC30KQ, 2026-12-07), which no firmware is pinned for.
    "chip": "fw_printenv -n soc 2>/dev/null | grep . || ipcinfo --chip-name",
    "sensor": "ipcinfo --short-sensor",
    # The IR-cut filter's two pins (majestic's nightMode): kept by the station for our firmware, which has no
    # majestic (camera_agent passes them to the agent).
    "ircut": "cli -g .nightMode.irCutPin1; cli -g .nightMode.irCutPin2",
}


def parse_ircut(text: str) -> list:
    """[pin1, pin2] from majestic's nightMode, or [] (none, unknown, or our firmware: no majestic)."""
    values = [line.strip().strip('"') for line in str(text or "").splitlines() if line.strip()]
    pins = [int(v) for v in values if v.isdigit() and int(v) < 512]
    return pins if len(pins) == 2 and pins[0] != pins[1] else []


def parse_token(text: str) -> str:
    """One short hardware name (e.g. "gk7205v300", "imx307"), or empty."""
    value = text.strip().splitlines()[0].strip() if text.strip() else ""
    return value if re.fullmatch(r"[A-Za-z0-9_.-]{2,32}", value) else ""


def parse_video(codec: str, size: str, fps: str, bitrate: str, gop: str) -> dict:
    """The camera's own video settings; a value it did not give stays out."""

    def number(text):
        try:
            value = float(text.strip())
        except ValueError:
            return None
        return int(value) if value == int(value) else value

    video = {}
    codec = codec.strip().lower()
    if codec in ("h264", "h265"):
        video["codec"] = codec
    if re.fullmatch(r"\d{3,4}x\d{3,4}", size.strip()):
        video["size"] = size.strip()
    for key, text in (("fps", fps), ("bitrateKbps", bitrate), ("gopS", gop)):
        value = number(text)
        if value is not None and value > 0:
            video[key] = value
    return video


def parse_zt_node(text: str) -> str:
    match = re.search(r"^200 info ([0-9a-f]{10}) ", text, re.M)
    return match.group(1) if match else ""


def parse_zt_networks(text: str) -> list[dict]:
    """Joined networks; the header line ("<nwid> <name> ...") is skipped."""
    networks = []
    for line in text.splitlines():
        parts = line.split()
        if len(parts) >= 6 and parts[:2] == ["200", "listnetworks"] and re.fullmatch(r"[0-9a-f]{16}", parts[2]):
            networks.append({"id": parts[2], "status": parts[5] if len(parts) > 5 else ""})
    return networks


def pick_network(networks: list[dict]) -> str:
    """The camera's network: the only one, or the only one that is up."""
    if len(networks) == 1:
        return networks[0]["id"]
    up = [n for n in networks if n["status"] == "OK"]
    return up[0]["id"] if len(up) == 1 else ""


def parse_global_ipv6(text: str) -> list[str]:
    """Public IPv6 addresses (not ZeroTier/ULA, not link-local)."""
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


def read_facts(session) -> dict:
    def run(key):
        code, output = session.run(READ_ONLY_COMMANDS[key])
        return output if code == 0 else ""

    zt_info = run("ztInfo")
    facts = {
        "ztInstalled": bool(zt_info),
        "ztNode": parse_zt_node(zt_info),
        "ztNetwork": pick_network(parse_zt_networks(run("ztNetworks"))) if zt_info else "",
        "ipv6": parse_global_ipv6(run("ipv6")),
        "flashMb": parse_flash_mb(run("mtd")),
        "freeKb": parse_free_kb(run("overlay")),
    }
    facts.update(parse_release(run("release")))
    facts["ircutPins"] = parse_ircut(run("ircut"))
    facts["platform"] = parse_token(run("chip"))
    facts["sensor"] = parse_token(run("sensor"))
    # A key at majestic's default is not in /etc/majestic.yaml (official firmware 2026-12): majestic says its value.
    video_keys = ("videoCodec", "videoSize", "videoFps", "videoBitrate", "videoGop")
    read = {k: run(k) for k in video_keys}
    video = majestic_config.fill(
        {k: (0, text) if text.strip() else (1, "") for k, text in read.items()},
        {k: READ_ONLY_COMMANDS[k] for k in video_keys},
        session,
    )
    facts["video"] = parse_video(*(video[k][1] for k in video_keys))
    # "" = the camera sends to nobody (no «outgoing:» section: it forgot at power-off).
    facts["push"] = camera_outgoing.parse(run("outgoing"))["target"]
    return facts


def inspect_camera(host: str, credentials, shell) -> dict:
    """Facts about the camera, or a login/connection problem. Never raises."""

    def action(session):
        return {"state": "read", **read_facts(session)}

    return cs.with_camera(host, credentials, shell, action)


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
        last = "no-access"
        for username, password in self._credentials(host):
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

    def _close(self, host: str):
        with self._lock:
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


def summary(facts: dict) -> str:
    """One line for the camera settings, in plain language."""
    if not facts:
        return ""
    parts = []
    variant = "" if str(facts.get("variant", "")).lower() == "uhyliant" else facts.get("variant")
    name = " ".join(x for x in (facts.get("firmware"), variant, facts.get("version")) if x)
    if name:
        parts.append(name)
    if facts.get("flashMb"):
        parts.append(f"флеш {facts['flashMb']} МБ")
    if facts.get("freeKb"):
        parts.append(f"вільно {facts['freeKb'] / 1024:.1f} МБ".replace(".", ","))
    if str(facts.get("variant", "")).lower() != "uhyliant":
        # Uhiles has WireGuard only, never ZeroTier (owner 10Б): not a missing part there.
        parts.append("ZeroTier є" if facts.get("ztInstalled") else "ZeroTier немає")
    return " · ".join(parts)


def valid_zt(facts: dict) -> tuple[str, str]:
    """Network and node IDs from the facts if both are well-formed, else empty strings."""
    try:
        return zt.validate_network_id(facts.get("ztNetwork")), zt.validate_node_id(facts.get("ztNode"))
    except ValueError:
        return "", ""
