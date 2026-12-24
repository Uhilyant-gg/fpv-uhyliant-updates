"""The camera found again after a network flash, wherever it came back (owner, 2026-12-06, options «Б» and «А»).

The owner's SSC30KQ came back from «Прошивка з нуля» at another address (192.168.1.50 → 192.168.0.2, the wipe took
its network settings) and with another MAC, so the station waited for it in vain. Now, before ``sysupgrade``, the
station writes a random token into the camera's boot-loader settings (U-Boot env: ``fw_setenv``; the wipe never
touches it) and, when U-Boot has no MAC of its own, the camera's MAC (``ethaddr``: the same MAC → the router gives
the same address again).

After the flash the station looks for it in this PC's networks: the official OpenIPC firmware (2026-12+) comes back
waiting for its first setup (a person sets the password on its page: camera_claim), an older build answers SSH
with its factory login. Either way the station reads the token back after logging in: the camera that has it is
the one just flashed.
"""

from __future__ import annotations

import concurrent.futures
import re
import secrets
import socket

import camera_identity
import camera_models
import camera_setup

VAR = "uh_flash"
READ_COMMAND = f"fw_printenv -n {VAR} 2>/dev/null"
SSH_PORT = 22
HTTP_PORT = 80
WORKERS = 48
# mDNS names the official firmware answers to (mdns is on by default): <chip>-<sensor>.local
MDNS_NAMES = tuple(f"{model.id}.local" for model in camera_models.supported())


def new_token() -> str:
    return secrets.token_hex(8)


def set_command(token: str) -> str:
    if not re.fullmatch(r"[0-9a-f]{16}", token or ""):
        raise ValueError("bad token")
    return f"fw_setenv {VAR} {token} >/dev/null 2>&1; {READ_COMMAND}"


def keep_mac_command(mac: str) -> str:
    """U-Boot keeps the camera's MAC only when it has none of its own (never overwritten)."""
    mac = camera_identity.normalize_mac(mac)
    if not mac or int(mac[:2], 16) & 1:  # no multicast address
        raise ValueError("bad mac")
    return f"fw_printenv -n ethaddr >/dev/null 2>&1 || fw_setenv ethaddr {mac} >/dev/null 2>&1; true"


def write(session, token: str, mac: str = "") -> bool:
    """True when the camera keeps the token (OpenIPC has fw_setenv; a camera without it is flashed as before)."""
    try:
        _code, out = session.run(set_command(token))
        if mac:
            try:
                session.run(keep_mac_command(mac))
            except ValueError:
                pass
    except Exception:  # noqa: BLE001 - no token: only the old way (same address / MAC) finds it again
        return False
    return str(out or "").strip() == token


def read(host, credentials, shell) -> dict:
    """{'state': 'ok', 'token'} or with_camera's state ('no-access', 'unreachable', ...). Never raises."""
    answer = camera_setup.with_camera(
        host, credentials, shell, lambda s: {"state": "ok", "token": str(s.run(READ_COMMAND)[1] or "").strip()}
    )
    return answer if answer.get("state") == "ok" else {"state": answer.get("state", "failed"), "token": ""}


def mdns_hosts(names=MDNS_NAMES) -> list:
    """The private IPv4 addresses the cameras' mDNS names resolve to on this PC (Windows 10+ resolves .local)."""
    out = []
    for name in names:
        try:
            infos = socket.getaddrinfo(name, HTTP_PORT, socket.AF_INET, socket.SOCK_STREAM)
        except (OSError, UnicodeError):
            continue
        for info in infos:
            host = info[4][0]
            if host not in out:
                out.append(host)
    return out


def candidates(targets, port_open, cancel, ports=(HTTP_PORT, SSH_PORT)) -> list:
    """The addresses among ``targets`` with the camera's web page or SSH open (in parallel)."""
    hosts = [h for h in dict.fromkeys(targets) if h]
    if not hosts or cancel.is_set():
        return []

    def open_any(host):
        return any(port_open(host, port, cancel) for port in ports)

    with concurrent.futures.ThreadPoolExecutor(max_workers=WORKERS, thread_name_prefix="refind") as pool:
        return [h for h, ok in zip(hosts, pool.map(open_any, hosts)) if ok]


def find(token, targets, credentials_for, shell, port_open, cancel, skip=(), setup_check=None) -> dict:
    """Where the camera just flashed came back: {'host', 'setup': True} (waits for its first setup: the token is
    read after it), {'host', 'setup': False} (its token read and matching) or {} when not found."""
    if not token:
        return {}
    hosts = [h for h in candidates(targets, port_open, cancel) if h not in set(skip)]
    unclaimed = []
    for host in hosts:
        if cancel.is_set():
            return {}
        if setup_check is not None and setup_check(host) is True:
            unclaimed.append(host)
            continue
        if read(host, credentials_for(host), shell).get("token") == token:
            return {"host": host, "setup": False}
    return {"host": unclaimed[0], "setup": True} if unclaimed else {}
