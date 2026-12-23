"""Windows Firewall: let a camera fetch the firmware from the station over TFTP (owner, 2.0.45).

Flashing over a USB-UART adapter has the camera's boot loader download the files from the station's own TFTP
server (UDP port 69, then a reply port). Windows Firewall blocks that by default. Before the first flashing the
station adds one inbound rule for itself only, UDP, from the local subnet only: Windows asks the pilot once
(«Так»). Elsewhere (Linux, macOS) nothing is needed.
"""

import base64
import json
import os
import subprocess
import sys

RULE = "FPV Uhyliant - camera flashing (TFTP)"
# Owner, 2026-12-05: the camera's video over UDP (RTP from the camera, or pushed to this PC). From any address:
# the camera may come over WireGuard, IPv6 or the internet; only this program, only UDP, only inbound.
VIDEO_RULE = "FPV Uhyliant - camera video (UDP)"


def _dev_station():
    return bool(os.environ.get("FPV_DEV_STATION"))


def _program(program=None):
    """This program as Windows Firewall sees it: from a .venv the running image is the base Python."""
    if program:
        return program
    return getattr(sys, "_base_executable", sys.executable) if _dev_station() else sys.executable


def _name(name):
    """«Станція (розробка)» has rules of its own: the installed station's ones are never pointed at Python."""
    return f"{name} (dev)" if _dev_station() else name


def _windows(platform=None):
    return (platform or sys.platform) == "win32"


def _quiet(platform=None) -> dict:
    """No console window flashing at every start, and netsh's text in its own code page (Windows: the OEM one, cp866
    on a Ukrainian PC; ``text=True`` read it as cp1251) with any byte it cannot read replaced (code audit 2.1.26, C5)."""
    if not _windows(platform):
        return {"text": True, "errors": "replace"}
    return {
        "encoding": "oem",
        "errors": "replace",
        "creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000),
    }


def rule_state(program, run=subprocess.run, name=RULE):
    """None: no rule; True: the rule allows this program; False: it names another one (an older install).

    Reading needs no administrator rights."""
    try:
        result = run(
            ["netsh", "advfirewall", "firewall", "show", "rule", f"name={name}", "verbose"],
            capture_output=True,
            timeout=15,
            **_quiet(),
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if result.returncode != 0:
        return None
    if str(program).lower() in str(result.stdout or "").lower():
        return True
    if str(program).isascii():
        return False
    # netsh prints in the OEM code page: a path with letters it has not (a Windows user «Іван» on cp866, any name
    # on cp437) comes back as «?», the rule looked missing, the video said «Windows не дала дозволу» and the pilot
    # was asked again at every start (audit 2.1.48, U10). Windows itself is asked for the rule's program, as bytes.
    return str(program).lower() in [p.lower() for p in rule_programs(name, run)]


PROGRAMS_SCRIPT = (
    "$p = @(Get-NetFirewallRule -DisplayName $env:FPV_FW_RULE -ErrorAction Stop | "
    "Get-NetFirewallApplicationFilter | ForEach-Object { $_.Program }); "
    "[Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes(($p -join [char]10)))"
)


def rule_programs(name, run=subprocess.run) -> list:
    """The programs the rules of this name allow, exactly as Windows keeps them (any letters: the answer travels as
    base64, no code page in the way). No administrator rights needed. [] when unknown."""
    try:
        result = run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", PROGRAMS_SCRIPT],
            capture_output=True,
            timeout=30,
            **_quiet(),
            env={**os.environ, "FPV_FW_RULE": name},
        )
        if result.returncode != 0:
            return []
        text = base64.b64decode(str(result.stdout or "").strip(), validate=True).decode("utf-8")
    except (OSError, subprocess.SubprocessError, ValueError):
        return []
    return [line.strip() for line in text.splitlines() if line.strip()]


def add_rule_elevated(program, run=subprocess.run, update=False, name=RULE, remote="localsubnet"):
    """Asks Windows once for administrator rights and adds the rule (or points the old one at this program);
    True when it allows this program afterwards."""
    head = ["advfirewall", "firewall", "set", "rule", f"name={name}", "new"] if update else None
    args = (head or ["advfirewall", "firewall", "add", "rule", f"name={name}"]) + [
        "dir=in",
        "action=allow",
        "protocol=UDP",
        f"program={program}",
        f"remoteip={remote}",
        "profile=any",
        "enable=yes",
    ]
    # The arguments travel as JSON in the environment, never pasted into the command text.
    outer = (
        "$a = $env:FPV_FW_ARGS | ConvertFrom-Json; "
        "try { $p = Start-Process netsh -Verb RunAs -WindowStyle Hidden -Wait -PassThru -ArgumentList $a; "
        "exit $p.ExitCode } catch { exit -1 }"
    )
    quoted = ['"' + a.replace('"', "") + '"' if " " in a else a for a in args]
    try:
        run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", outer],
            capture_output=True,
            timeout=180,
            **_quiet(),
            env={**os.environ, "FPV_FW_ARGS": json.dumps(quoted)},
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return rule_state(program, run, name) is True


def ensure_tftp_allowed(program=None, run=subprocess.run, platform=None):
    """'ok' (allowed or not Windows), 'declined' (the pilot said no or it failed)."""
    if not _windows(platform):
        return "ok"
    program = _program(program)
    state = rule_state(program, run, _name(RULE))
    if state is True:
        return "ok"
    return "ok" if add_rule_elevated(program, run, update=state is False, name=_name(RULE)) else "declined"


def video_rule_state(program=None, run=subprocess.run, platform=None):
    """'ok' (allowed, or not Windows), 'missing' (no rule for this program yet)."""
    if not _windows(platform):
        return "ok"
    return "ok" if rule_state(_program(program), run, _name(VIDEO_RULE)) is True else "missing"


def allow_video_udp(program=None, run=subprocess.run, platform=None, force=False):
    """Adds the video rule (one Windows «Так»): 'ok' or 'declined'. ``force``: a real test found UDP blocked
    although the rule is there (switched off, say): it is written again, enabled."""
    if not _windows(platform):
        return "ok"
    program = _program(program)
    state = rule_state(program, run, _name(VIDEO_RULE))
    if state is True and not force:
        return "ok"
    added = add_rule_elevated(program, run, update=state is not None, name=_name(VIDEO_RULE), remote="any")
    return "ok" if added else "declined"
