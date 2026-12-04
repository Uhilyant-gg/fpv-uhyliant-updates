"""The Windows Firewall rule for flashing over an adapter: checked first, added once, elsewhere nothing."""

import json
import subprocess

import firewall_rule as fr


class Run:
    def __init__(self, present_after=True, present=False, program="x.exe"):
        self.calls, self.present, self.present_after, self.program = [], present, present_after, program

    def __call__(self, argv, **kw):
        self.calls.append((argv, kw))
        if argv[0] == "powershell":
            self.present = self.present_after
            if self.present_after:
                args = json.loads(kw["env"]["FPV_FW_ARGS"])
                self.program = next(a for a in args if "program=" in a).strip('"').split("=", 1)[1]
            return subprocess.CompletedProcess(argv, 0, "", "")
        out = f"Rule Name: {fr.RULE}\nProgram:  {self.program}\n" if self.present else "No rules match."
        return subprocess.CompletedProcess(argv, 0 if self.present else 1, out, "")


def test_not_windows_needs_nothing():
    run = Run()
    assert fr.ensure_tftp_allowed("x.exe", run, platform="linux") == "ok" and run.calls == []


def test_a_rule_already_there_is_not_asked_again():
    run = Run(present=True)
    assert fr.ensure_tftp_allowed("x.exe", run, platform="win32") == "ok"
    assert [c[0][0] for c in run.calls] == ["netsh"], "no administrator prompt"


def test_the_rule_is_added_once_for_the_station_only_from_the_local_subnet():
    run = Run()
    assert fr.ensure_tftp_allowed(r"C:\Program Files\FPV\FPV-Uhyliant.exe", run, platform="win32") == "ok"
    elevated = next(kw for argv, kw in run.calls if argv[0] == "powershell")
    args = elevated["env"]["FPV_FW_ARGS"]
    for part in ("dir=in", "protocol=UDP", "remoteip=localsubnet", "FPV-Uhyliant.exe"):
        assert part in args
    assert "FPV-Uhyliant.exe" not in " ".join(next(a for a, k in run.calls if a[0] == "powershell")), "not in the text"


def test_a_no_is_reported():
    assert fr.ensure_tftp_allowed("x.exe", Run(present_after=False), platform="win32") == "declined"


def test_a_rule_for_another_program_is_pointed_at_this_one():
    run = Run(present=True, program=r"C:\Old\FPV-Uhyliant.exe")
    assert fr.ensure_tftp_allowed(r"C:\New\FPV-Uhyliant.exe", run, platform="win32") == "ok"
    args = json.loads(next(kw for argv, kw in run.calls if argv[0] == "powershell")["env"]["FPV_FW_ARGS"])
    assert args[:3] == ["advfirewall", "firewall", "set"] and "new" in args, "the old rule is changed, not doubled"
