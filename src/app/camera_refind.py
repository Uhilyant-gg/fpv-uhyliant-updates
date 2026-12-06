"""The camera found again after a network flash, wherever it came back (owner, 2026-12-06, option «Б»).

The owner's SSC30KQ came back from «Прошивка з нуля» at another address (192.168.1.50 → 192.168.0.2, the wipe took
its network settings) and with another MAC, so the station waited for it in vain. Now, before ``sysupgrade``, the
station writes a random token into the camera's boot-loader settings (U-Boot env: ``fw_setenv``; the wipe never
touches it). After the flash it looks at every camera with SSH open in this PC's networks, logs in with the factory
login (the flashed camera has no other) and reads the token back: the camera that has it is the one just flashed.
"""

from __future__ import annotations

import concurrent.futures
import re
import secrets

import camera_setup

VAR = "uh_flash"
READ_COMMAND = f"fw_printenv -n {VAR} 2>/dev/null"
SSH_PORT = 22
WORKERS = 48


def new_token() -> str:
    return secrets.token_hex(8)


def set_command(token: str) -> str:
    if not re.fullmatch(r"[0-9a-f]{16}", token or ""):
        raise ValueError("bad token")
    return f"fw_setenv {VAR} {token} >/dev/null 2>&1; {READ_COMMAND}"


def write(session, token: str) -> bool:
    """True when the camera keeps the token (OpenIPC has fw_setenv; a camera without it is flashed as before)."""
    try:
        _code, out = session.run(set_command(token))
    except Exception:  # noqa: BLE001 - no token: only the old way (same address / MAC) finds it again
        return False
    return str(out or "").strip() == token


def read(host, credentials, shell) -> str:
    """The token on the camera at ``host`` ('' when none, no login or no answer). Never raises."""
    answer = camera_setup.with_camera(
        host, credentials, shell, lambda s: {"state": "ok", "token": str(s.run(READ_COMMAND)[1] or "").strip()}
    )
    return str(answer.get("token") or "") if answer.get("state") == "ok" else ""


def find(token, targets, credentials_for, shell, port_open, cancel, skip=()) -> str:
    """The address of the camera holding ``token`` among ``targets`` ('' when not found)."""
    if not token:
        return ""
    hosts = [h for h in dict.fromkeys(targets) if h and h not in set(skip)]
    if not hosts or cancel.is_set():
        return ""
    with concurrent.futures.ThreadPoolExecutor(max_workers=WORKERS, thread_name_prefix="refind") as pool:
        open_ssh = [h for h, ok in zip(hosts, pool.map(lambda h: port_open(h, SSH_PORT, cancel), hosts)) if ok]
    for host in open_ssh:
        if cancel.is_set():
            return ""
        if read(host, credentials_for(host), shell) == token:
            return host
    return ""
