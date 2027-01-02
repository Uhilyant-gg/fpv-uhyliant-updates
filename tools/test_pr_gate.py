"""tools/ci/pr_gate.py: which code asks for an independent review, what keeps its mark, and when red main holds a merge."""

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools" / "ci"))
import pr_gate as g  # noqa: E402


def change(path, old="a", new="b", line=1, before="x"):
    return (
        f"diff --git a/{path} b/{path}\nindex 111..222 100644\n--- a/{path}\n+++ b/{path}\n"
        f"@@ -{line},2 +{line},2 @@\n {before}\n-{old}\n+{new}\n"
    )


@pytest.mark.parametrize(
    "path",
    [
        "src/agent/uhagent.c",
        "src/app/camera_agent.py",
        "src/app/camera_blackbox.py",
        "src/app/who_flies.py",
        "src/app/controller_runtime.py",
        "src/app/fc_failsafe.py",
        "src/app/wireguard_hub.py",
        "src/app/cloud_groups.py",
        "src/app/updater_engine.py",
        "src/app/tool_refresh.py",
        "src/release-tools/sign_release.py",
        ".claude/settings.json",
        ".claude/hooks/session_start.py",
        "tools/meet_worker/group.js",
        "tools/release_gate.py",
        ".github/workflows/verify.yml",
        "tools/ci/pr_gate.py",
    ],
)
def test_risky_code(path):
    assert g.risky(path)


@pytest.mark.parametrize(
    "path",
    [
        "src/app/HomePanel.qml",
        "src/app/test_camera_agent.py",
        "src/app/changelog.json",
        "src/app/version.py",
        "src/app/firmware_pin.py",
        "docs/notes/control-fc.md",
        "tools/meet_worker/README_UA.md",
        "tools/window_shots.py",
        "CLAUDE.md",
    ],
)
def test_what_needs_no_second_reader(path):
    assert not g.risky(path)


def test_every_name_in_the_list_still_exists():
    """A renamed module must not fall out of the review unseen."""
    files = [p.relative_to(ROOT).as_posix() for p in (ROOT / "src").rglob("*.py")]
    files += [p.relative_to(ROOT).as_posix() for p in (ROOT / "tools").rglob("*") if "node_modules" not in p.parts]
    files += [
        p.relative_to(ROOT).as_posix() for d in (".github", "src/agent", ".claude") for p in (ROOT / d).rglob("*")
    ]
    for pattern in g.RISKY:
        assert any(g.fnmatch(f, pattern) and not g._deeper(f, pattern) for f in files), pattern


def test_the_mark_belongs_to_the_risky_part_only():
    risky = change("src/app/fc_link.py")
    mark = g.fingerprint(risky)
    assert len(mark) == 12
    assert g.fingerprint(risky + change("src/app/HomePanel.qml")) == mark, "a screen does not ask for a new review"
    assert g.fingerprint(change("src/app/fc_link.py", line=90)) == mark, "main moved the lines"
    assert g.fingerprint(change("src/app/fc_link.py", new="c")) != mark
    assert g.fingerprint(risky + change("src/app/fc_scan.py")) != mark
    assert g.fingerprint(change("src/app/HomePanel.qml")) == ""
    assert g.fingerprint(change("src/app/fc_link.py", new="    b")) != mark, "in Python an indentation is the logic"
    assert g.fingerprint('diff --git "a/src/app/\\321.qml" "b/src/app/\\321.qml"\n') != "", "an unreadable name"


def test_code_moved_out_of_a_risky_file_is_risky():
    moved = "diff --git a/src/app/fc_link.py b/src/app/plain.py\nsimilarity index 100%\nrename from a\nrename to b\n"
    assert g.fingerprint(moved)


def test_the_review_is_asked_for_and_remembered():
    diff = change("src/app/fc_link.py")
    ok, why = g.review_verdict(diff, "опис")
    assert not ok and "src/app/fc_link.py" in why and "reviewed" in why
    body = f"{g.MARK} `{g.fingerprint(diff)}`\r\n\r\nопис"
    assert g.review_verdict(diff, body)[0]
    later, why = g.review_verdict(change("src/app/fc_link.py", new="c"), body)
    assert not later and "after the independent review" in why
    assert g.review_verdict(change("docs/a.md"), "")[0]


def run(conclusion, at, event="push", status="completed"):
    return {"conclusion": conclusion, "createdAt": at, "event": event, "status": status}


def test_main_is_judged_by_its_newest_finished_run():
    assert g.main_verdict([run("success", "1"), run("failure", "2")]) == "red"
    assert g.main_verdict([run("failure", "1"), run("success", "2")]) == "green"
    assert g.main_verdict([run("failure", "1"), run("cancelled", "2"), run("", "3", status="in_progress")]) == "red"
    assert g.main_verdict([run("success", "1"), run("failure", "2", event="pull_request")]) == "green"
    assert g.main_verdict([run("cancelled", "1")]) == ""


def gh(monkeypatch, runs, labels=(), package=None):
    def fake(*args, tries=3):
        if args[0] == "run":
            return json.dumps(runs if g.VERIFY in args else package or [run("success", "9")])
        return json.dumps({"labels": [{"name": x} for x in labels]})

    monkeypatch.setattr(g, "_run", fake)


def test_red_main_holds_everything_but_its_repair(monkeypatch, capsys):
    gh(monkeypatch, [run("failure", "1")])
    assert g.main_green("7") == 1
    assert "main is red" in capsys.readouterr().out
    gh(monkeypatch, [run("failure", "1")], labels=[g.FIX_LABEL])
    assert g.main_green("7") == 0
    gh(monkeypatch, [run("success", "1")])
    assert g.main_green("7") == 0
    gh(monkeypatch, [run("success", "1")], package=[run("failure", "1")])
    assert g.main_green("7") == 1, "a package that does not start is a red main too"


def test_no_answer_from_github_holds_nothing_back(monkeypatch, capsys):
    monkeypatch.setattr(g, "_run", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("HTTP 502")))
    assert g.main_green("7") == 0
    assert "::warning::" in capsys.readouterr().out


def job(name, conclusion, *steps):
    return {"name": name, "conclusion": conclusion, "steps": [{"name": s, "conclusion": c} for s, c in steps]}


def test_only_what_waited_for_main_alone_is_checked_again():
    waits = job("verify", "failure", ("Everything this commit needed is green", "success"), (g.MAIN_STEP, "failure"))
    good = job("linux-tests (1/3)", "success")
    skipped = job("windows-full-suite", "skipped")
    assert g.waits_only_for_main([good, skipped, waits])
    assert not g.waits_only_for_main([job("linux-tests (1/3)", "failure", ("Run", "failure")), waits])
    assert not g.waits_only_for_main([job("verify", "failure", ("Everything this commit needed is green", "failure"))])
    assert not g.waits_only_for_main([good])


def waiting(monkeypatch, broken=()):
    """Four open pull requests: a draft, and three whose last run waited for main; ``broken`` cannot be run again."""
    calls = []
    heads = {"a": 5, "b": 6, "c": 7}

    def fake(*args, tries=3):
        calls.append(args)
        if args[:2] == ("pr", "list"):
            rows = [{"number": 1, "isDraft": True, "headRefOid": "z"}]
            return json.dumps(rows + [{"number": n, "isDraft": False, "headRefOid": h} for h, n in heads.items()])
        if args[:2] == ("run", "list"):
            if "--branch" in args:
                return json.dumps([run("success", "1")])
            number = heads[args[args.index("--commit") + 1]]
            return json.dumps([{**run("failure", "1", event="pull_request"), "databaseId": number}])
        if args[:2] == ("run", "view"):
            return json.dumps({"jobs": [job("verify", "failure", (g.MAIN_STEP, "failure"))]})
        if args[2] in broken:
            raise RuntimeError("run is older than a month")
        return ""

    monkeypatch.setattr(g, "_run", fake)
    result = g.rerun_waiting()
    return result, [c[2] for c in calls if c[:2] == ("run", "rerun")]


def test_the_waiting_ones_are_checked_again_a_draft_is_not(monkeypatch):
    assert waiting(monkeypatch) == (0, ["5", "6", "7"])


def test_one_that_cannot_be_run_again_does_not_hold_back_the_others(monkeypatch):
    assert waiting(monkeypatch, broken=("5",)) == (1, ["5", "6", "7"])


def package(monkeypatch, *answers):
    """The runs of the package check as GitHub gives them, one answer after another (the last one stays)."""
    left = list(answers)

    def fake(*args, tries=3):
        if args[0] == "pr":
            return json.dumps({"headRefOid": "abc"})
        return json.dumps(left.pop(0) if len(left) > 1 else left[0])

    monkeypatch.setattr(g, "_run", fake)
    monkeypatch.setattr(g.time, "sleep", lambda s: None)
    return g.package("7", wait_s=30 if len(answers) > 1 else 0.05)


def test_the_package_check_is_waited_for(monkeypatch):
    def seen(conclusion, at, status="completed"):
        return {**run(conclusion, at, event="pull_request", status=status), "url": "u"}

    assert package(monkeypatch, []) == 0, "no run: nothing of the package changed"
    assert package(monkeypatch, [seen("", "1", status="in_progress")], [seen("success", "1")]) == 0
    assert package(monkeypatch, [seen("skipped", "1")], [seen("skipped", "1"), seen("success", "2")]) == 0
    assert package(monkeypatch, [seen("success", "1"), seen("failure", "2")]) == 1
    assert package(monkeypatch, [seen("skipped", "1")]) == 1, "only the draft's run: nobody checked the package"


def merged(monkeypatch, draft=True, old_verify="", main="success", body=None, base="main", labels=()):
    """What «go» did, against made-up answers of GitHub."""
    diff, calls = change("src/app/fc_link.py"), []
    body = f"{g.MARK} `{g.fingerprint(diff)}`" if body is None else body

    def fake(*args, tries=3):
        calls.append(args[:2])
        if args[:2] == ("pr", "diff"):
            return diff
        if args[:2] == ("pr", "view"):
            pr = {"state": "OPEN", "isDraft": draft, "headRefOid": "abc", "baseRefName": base}
            return json.dumps({**pr, "body": body, "labels": [{"name": x} for x in labels]})
        if args[0] == "run":
            return json.dumps([run(main, "1")])
        return old_verify if args[0] == "api" else ""

    monkeypatch.setattr(g, "_run", fake)
    return g.go("7"), [c for c in calls if c in (("pr", "ready"), ("pr", "merge"))]


def test_one_command_leads_to_the_merge_and_only_when_both_rules_are_met(monkeypatch):
    assert merged(monkeypatch) == (0, [("pr", "ready"), ("pr", "merge")])
    assert merged(monkeypatch, draft=False, old_verify="1") == (0, [("pr", "merge")])
    assert merged(monkeypatch, old_verify="1") == (1, []), "an old green «verify» would merge it at once"
    assert merged(monkeypatch, main="failure")[0] == 0, "it waits in the open: re-run by itself when main is green"
    assert merged(monkeypatch, draft=False, old_verify="1", main="failure") == (1, []), "this one would not wait"
    assert merged(monkeypatch, draft=False, old_verify="1", main="failure", labels=[g.FIX_LABEL])[0] == 0
    assert merged(monkeypatch, body="") == (1, [])
    assert merged(monkeypatch, base="tunnels/agent") == (1, []), "no checks are asked for on another branch"


def test_a_change_too_big_for_githubs_diff_is_still_judged(monkeypatch):
    def fake(*args, tries=3):
        if args[:2] == ("pr", "diff"):
            raise RuntimeError("HTTP 406: Sorry, the diff exceeded the maximum number of lines (20000)")
        return "src/app/fc_link.py\tsrc/app/fc_link.py\taaa\ndocs/a.md\tdocs/a.md\tbbb\n"

    monkeypatch.setattr(g, "_run", fake)
    mark = g.fingerprint(g._diff("7"))
    assert len(mark) == 12 and mark != g.fingerprint(g._diff("7").replace("aaa", "ccc"))
    assert mark == g.fingerprint(g._diff("7").replace("bbb", "ccc"))
    monkeypatch.setattr(g, "_run", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("HTTP 502")))
    with pytest.raises(RuntimeError):
        g._diff("7")
