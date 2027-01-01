"""Two rules every pull request meets before it is merged (owner, 2026-12-25, «Аудит робочого процесу», 1 and 2).

    python tools/ci/pr_gate.py review N         verify.yml, job «changes»: a change of risky code (RISKY: controls, camera
                                                agent, network, cloud, updates) carries the mark of an independent review.
    python tools/ci/pr_gate.py reviewed N       puts that mark into the pull request, after the review and its fixes.
    python tools/ci/pr_gate.py go N             the one way to a merge: checks both rules now, then «Ready for review» and
                                                GitHub's auto-merge. Refuses a draft whose commit has an old green «verify».
    python tools/ci/pr_gate.py package N        verify.yml, job «verify»: the Windows package of this commit starts
                                                (its workflow is not a required check: a change of notes has none).
    python tools/ci/pr_gate.py main N           verify.yml, job «verify»: main's last finished runs are green, or the pull
                                                request has the label «fix-main» (it repairs main).
    python tools/ci/pr_gate.py rerun-waiting    main-recovered.yml: main is green again, so the pull requests that waited
                                                only for that are checked again by themselves.

The mark is the fingerprint of the risky part of the change (git patch-id of GitHub's own diff, spaces included: in Python
they are the logic): a new commit in risky code asks for a new review, a merge of main or a change of a text does not. It reminds, it does not prove: whoever can edit the
pull request can write it.
"""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
import sys
import time
from fnmatch import fnmatch

FIX_LABEL = "fix-main"
MAIN_STEP = "Main is green"  # the step's name in verify.yml: rerun-waiting looks for it
MARK = "Незалежна перевірка:"
MARK_LINE = re.compile(rf"^{re.escape(MARK)}\s*`?([0-9a-f]{{12}})`?\s*$", re.M)
VERIFY = "verify.yml"
PACKAGE = "windows-first-run-acceptance.yml"  # packaged-first-run, about 4 min beside verify's 10
PACKAGE_WAIT_S = 900
UNREADABLE = "(a name git wrote in quotes)"
MAIN_EVENTS = ("push", "schedule", "workflow_dispatch")
RED = ("failure", "timed_out", "startup_failure")  # cancelled is not a verdict

APP = "src/app/"
RISKY = (
    "src/agent/*",
    "src/*.py",  # the launcher and the updater's hand-over (src/app has its own lines below)
    "src/release-tools/*",
    ".github/*",
    ".claude/settings.json",  # runs on the owner's PC at every session's start
    ".claude/hooks/*",
    "tools/ci/*",
    "tools/meet_worker/*",
    "tools/build_agent.py",
    "tools/build_release.py",
    "tools/check_release_pin.py",
    "tools/release_*.py",
    *(
        APP + name
        for name in (
            # controls and the flight controller
            "arm_block.py backend.py controller_*.py crsf_runtime.py fc_*.py fine_timer.py key_hold.py main.py "
            "mavlink_runtime.py msp_runtime.py "
            "pc_memory.py pc_power.py pc_priority.py radio_drive.py radio_settings.py radio_setup.py rc_readback.py stick_order.py "
            # the camera: agent, firmware, flash
            "camera_agent*.py camera_blackbox.py camera_flash*.py camera_guard.py camera_prepare.py camera_reflash.py camera_setup.py "
            "ch341a.py "
            "firmware_download.py flash_*.py own_firmware.py tftp_server.py uboot_console.py who_flies.py "
            # network
            "camera_outgoing.py camera_peers.py connection_profiles.py connections_runtime.py direct_*.py firewall_rule.py group_*.py hub_probe.py link_auto*.py "
            "local_path.py meet.py nat_pmp.py push_video.py route_discovery.py rtp_relay.py "
            "starlink_control.py station_reach.py turn_relay.py udp_*.py "
            "video_fec*.py video_firewall.py wireguard_hub.py "
            # cloud, accounts, secrets
            "account.py camera_credentials.py camera_pass*.py camera_release.py cloud_*.py invite_code.py key_rotation.py licences.py "
            "pairing.py settings_sync.py station_ssh_key.py windows_secret_store.py "
            # updates
            "tool_refresh.py update_*.py updater_*.py"
        ).split()
    ),
)


def risky(path: str) -> bool:
    """Code of the listed kinds. Tests, notes and screens are not: CI and the owner's eyes are for those."""
    name = path.rsplit("/", 1)[-1]
    if path == UNREADABLE:
        return True
    if name.startswith("test_") or name.endswith((".md", ".json")) and path.startswith(("src/", "tools/", "docs/")):
        return False
    return any(fnmatch(path, pattern) and not _deeper(path, pattern) for pattern in RISKY)


def _deeper(path: str, pattern: str) -> bool:
    """fnmatch's * crosses «/»: a pattern with a file name means that folder only, «folder/*» everything under it."""
    return not pattern.endswith("/*") and path.count("/") != pattern.count("/")


def files_of(diff: str) -> list[tuple[str, str]]:
    """[(path, its part of the diff)]. A moved file counts by its old name too."""
    parts = re.split(r"^(?=diff --git )", diff, flags=re.M)
    found = []
    for part in parts:
        head = re.match(r"diff --git a/(.+?) b/(.+)$", part, flags=re.M)
        if head:
            found.append((head.group(2), part))
            if head.group(1) != head.group(2):
                found.append((head.group(1), part))
        elif part.startswith("diff --git "):
            found.append((UNREADABLE, part))
    return found


def fingerprint(diff: str) -> str:
    """'' = nothing risky; else 12 hex digits that stay the same while the risky part of the change does."""
    parts = {path: part for path, part in files_of(diff) if risky(path)}
    if not parts:
        return ""
    text = "".join(parts[path] for path in sorted(parts))
    out = subprocess.run(
        ["git", "patch-id", "--verbatim"],
        input=text.encode("utf-8", "surrogateescape"),
        check=True,
        capture_output=True,
    ).stdout.decode()
    ids = "".join(sorted(line.split()[0] for line in out.splitlines() if line.strip()))
    # patch-id sees only lines: a part without any (a binary, a mode, a pure move) counts by its own text.
    ids += "".join(parts[path] for path in sorted(parts) if "\n@@ " not in parts[path])
    return hashlib.sha256(ids.encode("utf-8", "surrogateescape")).hexdigest()[:12]


def review_verdict(diff: str, body: str) -> tuple[bool, str]:
    mark = fingerprint(diff)
    if not mark:
        return True, "nothing risky changed: no independent review needed"
    seen = MARK_LINE.findall((body or "").replace("\r\n", "\n"))
    if mark in seen:
        return True, f"independent review done ({mark})"
    names = ", ".join(sorted({p for p, _ in files_of(diff) if risky(p)})[:8])
    why = "risky code changed after the independent review" if seen else "risky code without an independent review"
    return False, (
        f"{why}: {names}. Give the diff to the agent «reviewer», fix what it finds, then run "
        "«python tools/ci/pr_gate.py reviewed N» and re-run this job (skill «merge»)."
    )


def main_verdict(runs: list[dict]) -> str:
    """'red' / 'green' by main's newest finished run (a re-run counts by its new result), '' when there is none."""
    runs = [r for r in runs if r.get("event") in MAIN_EVENTS and r.get("status") == "completed"]
    for run in sorted(runs, key=lambda r: r.get("createdAt", ""), reverse=True):
        if run.get("conclusion") in RED:
            return "red"
        if run.get("conclusion") == "success":
            return "green"
    return ""


def waits_only_for_main(jobs: list[dict]) -> bool:
    """A red run whose only red step anywhere is «Main is green»."""
    failed = [j for j in jobs if j.get("conclusion") not in ("success", "skipped")]
    steps = [s.get("name") for j in failed for s in j.get("steps", []) if s.get("conclusion") == "failure"]
    return len(failed) == 1 and steps == [MAIN_STEP]


def _run(*args, tries=3) -> str:
    for left in range(tries - 1, -1, -1):
        out = subprocess.run(["gh", *args], capture_output=True, encoding="utf-8", errors="surrogateescape")
        if out.returncode == 0:
            return out.stdout
        if not left:
            raise RuntimeError((out.stderr or "gh failed").strip())
        time.sleep(3)
    raise AssertionError


def _pr(number: str, fields: str) -> dict:
    return json.loads(_run("pr", "view", number, "--json", fields))


def _diff(number: str) -> str:
    try:
        return _run("pr", "diff", number, tries=2)
    except RuntimeError as error:
        if "exceeded the maximum" not in str(error) and "too_large" not in str(error):
            raise
    # GitHub gives no diff over 20 000 lines: the names and the contents' ids stand for it (then a merge of main that
    # touches the same files asks for a new review too).
    fields = ".[] | [(.previous_filename // .filename), .filename, .sha] | @tsv"
    lines = _run("api", f"repos/{{owner}}/{{repo}}/pulls/{number}/files", "--paginate", "--jq", fields).splitlines()
    rows = [line.split("\t") for line in lines if line]
    return "".join(f"diff --git a/{old} b/{new}\nindex {sha}\n" for old, new, sha in rows)


def _error(text: str) -> int:
    print(f"::error::{text}")
    return 1


def review(number: str) -> int:
    ok, why = review_verdict(_diff(number), _pr(number, "body")["body"])
    if ok:
        print(why)
        return 0
    return _error(why)


def reviewed(number: str) -> int:
    mark = fingerprint(_diff(number))
    if not mark:
        print("nothing risky changed: no mark needed")
        return 0
    body = MARK_LINE.sub("", (_pr(number, "body")["body"] or "").replace("\r\n", "\n")).strip()
    _run("pr", "edit", number, "--body", f"{MARK} `{mark}`\n\n{body}", tries=1)
    print(f"{MARK} {mark}")
    return 0


def red_on_main() -> list[str]:
    """The workflows whose last finished run on main is red: verify, and the check that the Windows package starts."""
    fields, red = "status,conclusion,event,createdAt", []
    for workflow in (VERIFY, PACKAGE):
        runs = _run("run", "list", "--workflow", workflow, "--branch", "main", "--limit", "30", "--json", fields)
        if main_verdict(json.loads(runs)) == "red":
            red.append(workflow)
    return red


def held_by_main(number: str) -> list[str]:
    """The red workflows that hold this pull request; [] for main's repair, and when GitHub does not answer."""
    try:
        red = red_on_main()
        if red and FIX_LABEL in {x["name"] for x in _pr(number, "labels")["labels"]}:
            print("main is red, this one repairs it")
            return []
        return red
    except (RuntimeError, ValueError) as error:
        # The change itself is green, and a release asks main again (release_gate, E13).
        print(f"::warning::main's state is unknown ({error}), not held back")
        return []


def main_green(number: str) -> int:
    red = held_by_main(number)
    if not red:
        print("not held back by main")
        return 0
    return _error(
        f"main is red ({', '.join(red)}): only its repair is merged now (label «{FIX_LABEL}», then re-run this job). "
        "This check runs again by itself when main is green. Repaired, but its old run stays red: "
        f"gh workflow run {red[0]} --ref main"
    )


def package(number: str, wait_s: float = PACKAGE_WAIT_S) -> int:
    """No run = its files did not change. A skipped one is the draft's: the one of «Ready for review» is still to come."""
    head, end = _pr(number, "headRefOid")["headRefOid"], time.monotonic() + wait_s
    while True:
        fields = "status,conclusion,event,createdAt,url"
        runs = json.loads(_run("run", "list", "--workflow", PACKAGE, "--commit", head, "--json", fields))
        runs = sorted((r for r in runs if r["event"] == "pull_request"), key=lambda r: r["createdAt"])
        last = runs[-1] if runs else None
        if last is None or last["conclusion"] == "success":
            print("the Windows package: " + ("starts" if last else "nothing in it changed"))
            return 0
        if last["conclusion"] in RED:
            return _error(f"the Windows package does not start: {last['url']} (re-run it, then this job)")
        if time.monotonic() >= end:
            return _error(f"no result of the Windows package check: {last['url']}")
        time.sleep(20)


def go(number: str) -> int:
    pr = _pr(number, "state,isDraft,headRefOid,baseRefName")
    if pr["state"] != "OPEN":
        return _error(f"the pull request is {pr['state']}")
    if pr["baseRefName"] != "main":  # another branch asks for no checks: GitHub would merge into it at once
        return _error(f"it stands on «{pr['baseRefName']}»: that one goes first, then this one is moved to main")
    if review(number):
        return 1
    red = held_by_main(number)
    # A green «verify» that is already on the commit: GitHub merges at once, whatever is found out later.
    checks = f"repos/{{owner}}/{{repo}}/commits/{pr['headRefOid']}/check-runs?check_name=verify"
    ready = _run("api", checks, "--jq", '.check_runs[] | select(.conclusion == "success") | .id').strip()
    if ready and pr["isDraft"]:
        return _error(
            "this commit has a green «verify» from an earlier run: GitHub would merge it at once, unchecked. "
            "Make a new commit (git commit --allow-empty -m …), push it, then run this again."
        )
    if ready and red:
        return _error(f"main is red ({', '.join(red)}) and this one would be merged at once: again when main is green")
    if pr["isDraft"]:
        _run("pr", "ready", number)
    _run("pr", "merge", number, "--auto", "--squash")
    print("GitHub merges it by itself when everything is green" + (", main first: it is red now" if red else ""))
    return 0


def rerun_waiting() -> int:
    if red := red_on_main():
        print("main is still red:", *red)
        return 0
    bad = 0
    for pr in json.loads(
        _run("pr", "list", "--state", "open", "--limit", "100", "--json", "number,isDraft,headRefOid")
    ):
        if pr["isDraft"]:
            continue
        try:
            fields = "databaseId,status,conclusion,event,createdAt"
            runs = json.loads(_run("run", "list", "--workflow", VERIFY, "--commit", pr["headRefOid"], "--json", fields))
            runs = sorted((r for r in runs if r["event"] == "pull_request"), key=lambda r: r["createdAt"])
            if not runs or runs[-1]["conclusion"] != "failure":
                continue
            run = str(runs[-1]["databaseId"])
            if waits_only_for_main(json.loads(_run("run", "view", run, "--json", "jobs"))["jobs"]):
                _run("run", "rerun", run, "--failed")
                print(f"#{pr['number']}: checked again")
        except (RuntimeError, ValueError) as error:  # one that cannot be re-run must not hold back the others
            print(f"::warning::#{pr['number']} was not checked again: {error}")
            bad = 1
    return bad


def main(argv: list[str]) -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    commands = {"review": review, "reviewed": reviewed, "go": go, "package": package, "main": main_green}
    if argv == ["rerun-waiting"]:
        return rerun_waiting()
    if len(argv) == 2 and argv[0] in commands and argv[1].isdigit():
        return commands[argv[0]](argv[1])
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
