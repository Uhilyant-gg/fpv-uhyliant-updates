"""Windows Firewall: let a camera fetch the firmware from the station over TFTP (owner, 2.0.45).

Flashing over a USB-UART adapter has the camera's boot loader download the files from the station's own TFTP
server (UDP port 69, then a reply port). Windows Firewall blocks that by default. Before the first flashing the
station adds one inbound rule for itself only, UDP, from the local subnet only: Windows asks the pilot once
(«Так»). Elsewhere (Linux, macOS) nothing is needed.
"""

import json
import os
import subprocess
import sys

RULE = "FPV Uhyliant - camera flashing (TFTP)"


def _windows(platform=None):
    return (platform or sys.platform) == "win32"


def rule_present(run=subprocess.run):
    """True when the rule is already there (reading needs no administrator rights)."""
    try:
        result = run(
            ["netsh", "advfirewall", "firewall", "show", "rule", f"name={RULE}"],
            capture_output=True,
            text=True,
            timeout=15,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return result.returncode == 0


def add_rule_elevated(program, run=subprocess.run):
    """Asks Windows once for administrator rights and adds the rule; True when it is there afterwards."""
    args = [
        "advfirewall",
        "firewall",
        "add",
        "rule",
        f"name={RULE}",
        "dir=in",
        "action=allow",
        "protocol=UDP",
        f"program={program}",
        "remoteip=localsubnet",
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
            text=True,
            timeout=180,
            env={**os.environ, "FPV_FW_ARGS": json.dumps(quoted)},
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return rule_present(run)


def ensure_tftp_allowed(program=None, run=subprocess.run, platform=None):
    """'ok' (allowed or not Windows), 'declined' (the pilot said no or it failed)."""
    if not _windows(platform):
        return "ok"
    if rule_present(run):
        return "ok"
    return "ok" if add_rule_elevated(program or sys.executable, run) else "declined"
