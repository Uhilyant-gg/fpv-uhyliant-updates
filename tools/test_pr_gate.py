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
        "src/app/controller_runtime.py",
        "src/app/fc_failsafe.py",
        "src/app/wireguard_hub.py",
        "src/app/cloud_groups.py",
        "src/app/updater_engine.py",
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
    files += [p.relative_to(ROOT).as_posix() for d in (".github", "src/agent") for p in (ROOT / d).rglob("*")]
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


def gh(monkeypatch, runs, labels=()):
    def fake(*args, tries=3):
        if args[0] == "run":
            return json.dumps(runs)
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


def test_a_draft_is_never_checked_again(monkeypatch):
    calls = []

    def fake(*args, tries=3):
        calls.append(args)
        if args[:2] == ("pr", "list"):
            return json.dumps(
                [{"number": 1, "isDraft": True, "headRefOid": "a"}, {"number": 2, "isDraft": False, "headRefOid": "b"}]
            )
        if args[:2] == ("run", "list"):
            return json.dumps([{**run("failure", "1", event="pull_request"), "databaseId": 5}])
        if args[:2] == ("run", "view"):
            return json.dumps({"jobs": [job("verify", "failure", (g.MAIN_STEP, "failure"))]})
        return ""

    monkeypatch.setattr(g, "_run", fake)
    assert g.rerun_waiting() == 0
    assert [c for c in calls if c[:2] == ("run", "rerun")] == [("run", "rerun", "5", "--failed")]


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
