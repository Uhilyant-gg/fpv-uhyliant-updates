"""The Windows Firewall rule for flashing over an adapter: checked first, added once, elsewhere nothing."""

import subprocess

import firewall_rule as fr


class Run:
    def __init__(self, present_after=True, present=False):
        self.calls, self.present, self.present_after = [], present, present_after

    def __call__(self, argv, **kw):
        self.calls.append((argv, kw))
        if argv[0] == "powershell":
            self.present = self.present_after
            return subprocess.CompletedProcess(argv, 0, "", "")
        return subprocess.CompletedProcess(argv, 0 if self.present else 1, "", "")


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
