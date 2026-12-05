"""The station lets the camera's UDP video through Windows Firewall itself (owner, 2026-12-05)."""

import json
import subprocess

import firewall_rule as fr
from video_firewall import VideoFirewall


class Run:
    def __init__(self, present=False, present_after=True):
        self.calls, self.present, self.present_after, self.program = [], present, present_after, "x.exe"

    def __call__(self, argv, **kw):
        self.calls.append((argv, kw))
        if argv[0] == "powershell":
            self.present = self.present_after
            args = json.loads(kw["env"]["FPV_FW_ARGS"])
            self.program = next(a for a in args if "program=" in a).strip('"').split("=", 1)[1]
            return subprocess.CompletedProcess(argv, 0, "", "")
        name = next(a for a in argv if a.startswith("name=")).split("=", 1)[1]
        out = f"Rule Name: {name}\nProgram:  {self.program}\n" if self.present else "No rules match."
        return subprocess.CompletedProcess(argv, 0 if self.present else 1, out, "")


def test_the_video_rule_is_its_own_udp_rule_from_any_address():
    run = Run()
    assert fr.video_rule_state("x.exe", run, platform="win32") == "missing"
    assert fr.allow_video_udp("x.exe", run, platform="win32") == "ok"
    argv, kw = next(c for c in run.calls if c[0][0] == "powershell")
    args = json.loads(kw["env"]["FPV_FW_ARGS"])
    assert f"name={fr.VIDEO_RULE}" in " ".join(args).replace('"', "")
    for part in ("dir=in", "protocol=UDP", "remoteip=any", "program=x.exe"):
        assert part in args
    assert fr.video_rule_state("x.exe", run, platform="win32") == "ok"


def test_not_windows_needs_nothing():
    run = Run()
    assert fr.video_rule_state("x.exe", run, platform="linux") == "ok"
    assert fr.allow_video_udp("x.exe", run, platform="linux") == "ok" and run.calls == []


def test_the_station_offers_the_button_only_when_the_rule_is_missing():
    asked = []
    fw = VideoFirewall(
        check=lambda platform: "missing",
        allow=lambda platform: asked.append(1) or "ok",
        platform="win32",
        run_async=False,
    )
    assert fw.state == "missing" and fw.needed
    fw.allow()
    assert asked == [1] and fw.state == "ok" and not fw.needed


def test_a_no_keeps_the_button():
    fw = VideoFirewall(
        check=lambda platform: "missing", allow=lambda platform: "declined", platform="win32", run_async=False
    )
    fw.allow()
    assert fw.state == "declined" and fw.needed and "Так" in fw.text


def test_elsewhere_nothing_is_offered():
    fw = VideoFirewall(platform="linux", run_async=False)
    assert fw.state == "ok" and not fw.needed


def test_a_real_block_outranks_the_rule_and_writes_it_again():
    # ★8 (owner, 2026-12-05): the camera's test packet did not arrive although the rule reads «ok».
    asked = []
    fw = VideoFirewall(
        check=lambda platform: "ok",
        allow=lambda platform, force=False: asked.append(force) or "ok",
        platform="win32",
        run_async=False,
    )
    assert fw.state == "ok" and not fw.needed
    fw.tested("unknown")
    assert fw.state == "ok", "the camera could not send: nothing is known"
    fw.tested("blocked")
    assert fw.state == "blocked" and fw.needed and "пробний пакет" in fw.text
    fw.allow()
    assert asked == [True], "written again (a switched-off rule is switched on)"
    fw.tested("blocked")
    assert fw.state == "blocked-again" and "антивірус" in fw.text
    fw.tested("ok")
    assert fw.state == "ok" and not fw.needed


def test_force_rewrites_an_existing_rule():
    run = Run(present=True)
    assert fr.allow_video_udp("x.exe", run, platform="win32") == "ok"
    assert not any(c[0][0] == "powershell" for c in run.calls), "present: nothing to do"
    assert fr.allow_video_udp("x.exe", run, platform="win32", force=True) == "ok"
    argv, kw = next(c for c in run.calls if c[0][0] == "powershell")
    args = json.loads(kw["env"]["FPV_FW_ARGS"])
    assert args[:3] == ["advfirewall", "firewall", "set"] and "enable=yes" in args
