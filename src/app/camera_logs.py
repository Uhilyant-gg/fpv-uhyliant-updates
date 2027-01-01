"""After a flight (the flight recorder, owner 2026-12-08): the camera's own logs into the flight's folder, so a hang or
a restart can be read next to the station's recording. Only reading commands, over the station's usual login
(our firmware: the station's key). The camera may still be landing or powered off: tried again a few times."""

from __future__ import annotations

import time
from pathlib import Path

from diagnostics_bundle import _sanitize_string

import flight_recorder

TRIES = 6
WAIT_S = 30.0
MAX_BYTES = 200_000

# (file name, read-only command)
COMMANDS = (
    ("logread.txt", f"logread 2>/dev/null | tail -c {MAX_BYTES}"),
    ("lastboot.txt", f"cat /tmp/uh-lastboot.log 2>/dev/null | head -c {MAX_BYTES}"),
    ("fc-probe.txt", "cat /etc/uhyliant-fc-probe.log 2>/dev/null | tail -c 20000"),
    ("dmesg.txt", "dmesg 2>/dev/null | tail -c 60000"),
    (
        "state.txt",
        "cat /etc/os-release 2>/dev/null; echo; uptime; echo; free 2>/dev/null; echo; df 2>/dev/null; echo; "
        "ps 2>/dev/null | head -n 60",
    ),
)


def candidates(*hosts) -> list[str]:
    """The camera's possible addresses, best first, each once; only the station's own networks (LAN, WireGuard):
    the station never logs in to a camera over the open internet."""
    import ipaddress

    seen: list[str] = []
    for host in hosts:
        host = str(host or "").strip()
        try:
            private = ipaddress.ip_address(host).is_private
        except ValueError:
            private = False
        if private and host not in seen:
            seen.append(host)
    return seen


def _hosts(host_for) -> list[str]:
    try:
        found = host_for()
    except Exception:  # noqa: BLE001
        return []
    if isinstance(found, str):
        found = [found]
    return [str(h).strip() for h in (found or []) if str(h or "").strip()]


def pull(
    folder,
    host_for,
    shell_for,
    tries: int = TRIES,
    wait_s: float = WAIT_S,
    sleep=time.sleep,
    elsewhere=lambda: False,
) -> bool:
    """Reads the camera's logs into ``folder/camera-logs``; host_for() is asked each try (it may have moved) and may
    give one address or several (the live connection, the tunnel address, the record's, where it was seen last):
    each is tried in turn. elsewhere() True = another station flies the camera: its one core is the pilot's, no login
    (bench, 2027-01-01: a viewer who left took the pilot's second video from 25 to 5 fps). Asked before every try."""
    out = Path(folder) / flight_recorder.CAMERA_LOGS
    last_error = ""
    tried: list[str] = []
    for attempt in range(max(1, tries)):
        if attempt:
            sleep(wait_s)
        if elsewhere():
            leave(folder, "дроном керує інша станція, його логи читає вона.")
            return False
        hosts = _hosts(host_for)
        if not hosts:
            last_error = last_error or "адреса камери невідома"
            continue
        for host in hosts:
            if host not in tried:
                tried.append(host)
            error = _read(out, host, shell_for)
            if not error:
                return True
            last_error = error
    try:
        out.mkdir(parents=True, exist_ok=True)
        where = f" (пробував: {', '.join(tried)})" if tried else ""
        (out / "README.txt").write_text(f"Логи камери не прочитано: {last_error}{where}\n", encoding="utf-8")
    except OSError:
        pass
    return False


def leave(folder, why: str) -> None:
    """The logs are not read, on purpose: the flight's folder says why."""
    out = Path(folder) / flight_recorder.CAMERA_LOGS
    try:
        out.mkdir(parents=True, exist_ok=True)
        (out / "README.txt").write_text(f"Логи камери не читались: {why}\n", encoding="utf-8")
    except OSError:
        pass


def _read(out: Path, host: str, shell_for) -> str:
    """The camera's logs from one address: "" when read, else why not."""
    try:
        with shell_for(host) as shell:
            out.mkdir(parents=True, exist_ok=True)
            for name, command in COMMANDS:
                _code, text = shell.run(command)
                text = _sanitize_string(str(text or ""))
                if text.strip():
                    (out / name).write_text(text, encoding="utf-8")
        (out / "README.txt").write_text(
            f"Логи камери {host}, прочитано {time.strftime('%Y-%m-%d %H:%M:%S')} після польоту (лише читання).\n",
            encoding="utf-8",
        )
        return ""
    except Exception as error:  # noqa: BLE001 - the camera may be off or elsewhere: tried again
        return f"{host}: {type(error).__name__}: {error}"
