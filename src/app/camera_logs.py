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


def pull(folder, host_for, shell_for, tries: int = TRIES, wait_s: float = WAIT_S, sleep=time.sleep) -> bool:
    """Reads the camera's logs into ``folder/camera-logs``; host_for() is asked each try (it may have moved)."""
    out = Path(folder) / flight_recorder.CAMERA_LOGS
    last_error = ""
    for attempt in range(max(1, tries)):
        if attempt:
            sleep(wait_s)
        host = ""
        try:
            host = str(host_for() or "")
        except Exception:  # noqa: BLE001
            host = ""
        if not host:
            last_error = "адреса камери невідома"
            continue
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
            return True
        except Exception as error:  # noqa: BLE001 - the camera may be off: tried again
            last_error = f"{type(error).__name__}: {error}"
    try:
        out.mkdir(parents=True, exist_ok=True)
        (out / "README.txt").write_text(f"Логи камери не прочитано: {last_error}\n", encoding="utf-8")
    except OSError:
        pass
    return False
