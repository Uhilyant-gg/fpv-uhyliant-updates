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


def rule_state(program, run=subprocess.run):
    """None: no rule; True: the rule allows this program; False: it names another one (an older install).

    Reading needs no administrator rights."""
    try:
        result = run(
            ["netsh", "advfirewall", "firewall", "show", "rule", f"name={RULE}", "verbose"],
            capture_output=True,
            text=True,
            timeout=15,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if result.returncode != 0:
        return None
    return str(program).lower() in str(result.stdout or "").lower()


def add_rule_elevated(program, run=subprocess.run, update=False):
    """Asks Windows once for administrator rights and adds the rule (or points the old one at this program);
    True when it allows this program afterwards."""
    head = ["advfirewall", "firewall", "set", "rule", f"name={RULE}", "new"] if update else None
    args = (head or ["advfirewall", "firewall", "add", "rule", f"name={RULE}"]) + [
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
    return rule_state(program, run) is True


def ensure_tftp_allowed(program=None, run=subprocess.run, platform=None):
    """'ok' (allowed or not Windows), 'declined' (the pilot said no or it failed)."""
    if not _windows(platform):
        return "ok"
    program = program or sys.executable
    state = rule_state(program, run)
    if state is True:
        return "ok"
    return "ok" if add_rule_elevated(program, run, update=state is False) else "declined"
