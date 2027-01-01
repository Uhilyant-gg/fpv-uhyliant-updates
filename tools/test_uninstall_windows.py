"""Removing the program takes what the station set up in Windows, and nothing else (fault O24).

The script runs in this PC's PowerShell with every Windows command it changes or asks anything by replaced: nothing of
the PC itself is looked at or touched."""

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src" / "app"))
import firewall_rule  # noqa: E402
import wireguard_hub  # noqa: E402

SCRIPT = ROOT / "packaging" / "uninstall-windows.ps1"
SETUP = (ROOT / "packaging" / "FPV-Uhyliant.iss").read_text(encoding="utf-8")
TUNNEL = ["FPV Uhyliant WireGuard", "FPV Uhyliant WireGuard group"]
windows = pytest.mark.skipif(sys.platform != "win32", reason="Windows PowerShell")

FAKES = r"""
# Never this PC's own folders (Windows sets ProgramFiles anew for every process, so it is set here).
if (-not (Test-Path "$env:FAKE_DIR\pf")) { exit 99 }
$env:ProgramFiles = "$env:FAKE_DIR\pf"
$env:ProgramData = "$env:FAKE_DIR\data"
function Remove-Item { param($LiteralPath, [switch]$Recurse, [switch]$Force)
  if (-not "$LiteralPath".StartsWith("$env:FAKE_DIR\")) { throw "outside the test: $LiteralPath" }
  Microsoft.PowerShell.Management\Remove-Item -LiteralPath $LiteralPath -Recurse:$Recurse -Force:$Force }
$pc = Get-Content -Raw -LiteralPath $env:FAKE_PC | ConvertFrom-Json
$global:service = $pc.service
function did($what) { Add-Content -Encoding utf8 -LiteralPath $env:FAKE_LOG -Value $what }
function Get-Process { param($Name, $ErrorAction) $pc.running | Where-Object { $Name -contains $_ } }
function Get-Service { param($Name, $ErrorAction) if ($global:service -and $Name -eq 'WireGuardTunnel$uhhub') { 'service' } }
function Get-ScheduledTask { param($TaskName, $ErrorAction) if ($pc.task -and $TaskName -eq 'FPV Uhyliant WireGuard') { 'task' } }
function Unregister-ScheduledTask { param($TaskName, [switch]$Confirm) did "task $TaskName" }
function Start-Process { param($FilePath, $ArgumentList, [switch]$Wait)
  did "run $(Split-Path -Leaf $FilePath) $ArgumentList"; if (-not $pc.stuck) { $global:service = $false } }
function Start-Sleep { }
function Get-ItemProperty { param($Path, $ErrorAction) $pc.profiles | ForEach-Object { [pscustomobject]@{ ProfileImagePath = $_ } } }
function Get-NetFirewallRule { param($DisplayName, $ErrorAction) $pc.rules | Where-Object { $_.name -eq $DisplayName } }
function Get-NetFirewallApplicationFilter { param([Parameter(ValueFromPipeline)]$Rule)
  process { [pscustomobject]@{ Program = $Rule.program } } }
function Remove-NetFirewallRule { param([Parameter(ValueFromPipeline)]$Rule) process { did "rule $($Rule.name) $($Rule.program)" } }
if ($env:FAKE_LOOK) { & $env:FAKE_SCRIPT -Program $env:FAKE_PROGRAM -Look } else { & $env:FAKE_SCRIPT -Program $env:FAKE_PROGRAM }
exit $LASTEXITCODE
"""


class Pc:
    def __init__(self, tmp_path):
        self.dir = tmp_path
        self.program = str(tmp_path / "me/AppData/Local/Programs/FPV Uhyliant/app/current/FPV-Uhyliant.exe")
        self.base = tmp_path / "data" / "FPV-Uhyliant" / "wireguard"
        self.safe = tmp_path / "pf" / "FPV-Uhyliant WireGuard"
        self.state = {"running": [], "service": True, "task": True, "profiles": [str(tmp_path / "me")]}
        mine = [{"name": n, "program": self.program} for n in (firewall_rule.RULE, firewall_rule.VIDEO_RULE)]
        self.state["rules"] = mine + [{"name": n, "program": "Any"} for n in TUNNEL]
        self.safe.mkdir(parents=True)
        (self.safe / "apply.ps1").write_text("x")
        for name in (
            "state/version.txt",
            "state/hub.pub",
            "request/version.txt",
            "hub/kind.txt",
            "hub/hub.key",
            "request/peers.txt",
        ):
            (self.base / name).parent.mkdir(parents=True, exist_ok=True)
            (self.base / name).write_text("0123456789abcdef")

    def run(self, look=False):
        (self.dir / "pc.json").write_text(json.dumps(self.state), encoding="utf-8")
        (self.dir / "fakes.ps1").write_text(FAKES, encoding="ascii")
        log = self.dir / "log.txt"
        log.unlink(missing_ok=True)
        env = {
            **os.environ,
            "FAKE_PC": str(self.dir / "pc.json"),
            "FAKE_LOG": str(log),
            "FAKE_LOOK": "1" if look else "",
            "FAKE_SCRIPT": str(SCRIPT),
            "FAKE_PROGRAM": self.program,
            "FAKE_DIR": str(self.dir),
        }
        shell = shutil.which("powershell")
        args = [shell, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", self.dir / "fakes.ps1"]
        done = subprocess.run(args, env=env, capture_output=True, timeout=120)
        assert not done.stderr.strip(), done.stderr
        return done.returncode, log.read_text(encoding="utf-8-sig").splitlines() if log.exists() else []


@pytest.fixture
def pc(tmp_path):
    return Pc(tmp_path)


@windows
def test_the_tunnel_the_task_and_the_rules_go_and_the_key_stays(pc):
    assert pc.run(look=True) == (10, []) and pc.safe.exists()
    code, did = pc.run()
    assert code == 0
    assert did == [
        f"rule {firewall_rule.RULE} {pc.program}",
        f"rule {firewall_rule.VIDEO_RULE} {pc.program}",
        f"task {wireguard_hub.TASK}",
        f"run wireguard.exe /uninstalltunnelservice {wireguard_hub.TUNNEL}",
        *(f"rule {name} Any" for name in TUNNEL),
    ]
    left = sorted(p.relative_to(pc.base).as_posix() for p in pc.base.rglob("*") if p.is_file())
    assert left == ["hub/hub.key", "request/peers.txt"] and not pc.safe.exists()


@windows
def test_a_pc_without_any_of_it_is_asked_nothing(pc):
    shutil.rmtree(pc.safe)
    pc.state.update(service=False, task=False, rules=[])
    assert pc.run(look=True) == (0, [])


@windows
@pytest.mark.parametrize("name", ["FPV-Uhyliant", "FPV-Uhyliant-Update"])
def test_nothing_is_removed_while_a_station_is_open(pc, name):
    pc.state["running"] = [name]
    assert pc.run(look=True) == (20, []) and pc.run() == (20, []) and pc.safe.exists()


@windows
@pytest.mark.parametrize("whose", ["trial", "flying", "account"])
def test_anothers_tunnel_stays_and_only_this_programs_rules_go(pc, whose):
    if whose == "trial":
        (pc.base / "state/version.txt").write_text("0123456789abcdef-trial-0123456789abcdef")
    elif whose == "flying":
        (pc.base / "request/flying-0123").write_text("1 tunnel")
    else:
        other = pc.dir / "other/AppData/Local/Programs/FPV Uhyliant/app/current/FPV-Uhyliant.exe"
        other.parent.mkdir(parents=True)
        other.write_text("x")
        pc.state["profiles"].append(str(pc.dir / "other"))
        pc.state["rules"][1]["program"] = str(other)
    code, did = pc.run()
    assert code == 0 and pc.safe.exists() and (pc.base / "state/version.txt").exists()
    assert did and all(line.startswith("rule FPV Uhyliant - ") and line.endswith(pc.program) for line in did)
    assert len(did) == (1 if whose == "account" else 2)


@windows
def test_what_stayed_is_said_and_the_rest_still_goes(pc):
    pc.state["stuck"] = True
    code, did = pc.run()
    assert code == 30 and f"rule {TUNNEL[0]} Any" in did and not pc.safe.exists()


def test_the_names_are_the_ones_the_station_makes():
    text = SCRIPT.read_bytes().decode("ascii")
    for name in (firewall_rule.RULE, firewall_rule.VIDEO_RULE, *TUNNEL, wireguard_hub.TASK, "FPV-Uhyliant WireGuard"):
        assert f"'{name}'" in text
    made = wireguard_hub.ELEVATED_SCRIPT + wireguard_hub.APPLY_SCRIPT
    assert set(re.findall(r"New-NetFirewallRule -DisplayName '([^']+)'", made)) == set(TUNNEL)
    assert (
        f"'WireGuardTunnel${wireguard_hub.TUNNEL}'" in text
        and "Join-Path $env:ProgramFiles 'FPV-Uhyliant WireGuard'" in made
    )


def test_the_uninstaller_runs_it_and_never_deletes_the_pilots_data():
    assert 'Source: "uninstall-windows.ps1"; DestDir: "{app}"' in SETUP
    assert "'{app}\\uninstall-windows.ps1'" in SETUP and "ShellExec('runas'" in SETUP and "WindowsPart <> 20" in SETUP
    gone = re.search(r"\[UninstallDelete\](.*?)\n\[", SETUP, re.S).group(1)
    assert re.findall(r'Name: "([^"]+)"', gone) == [r"{app}\app"] and "DelTree" not in SETUP
