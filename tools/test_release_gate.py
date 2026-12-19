"""Release gate E13 and the light verify of a release commit (release_policy + release_gate)."""

import subprocess

import pytest
import release_gate
import release_policy as rp

RELEASE = ["VERSION.json", "src/app/version.py", "src/app/changelog.json", "src/app/firmware_pin.py"]


def run(kind="", status="completed", event="push"):
    return {"event": event, "status": status, "kind": kind}


def test_only_the_four_release_files_make_a_release_diff():
    assert rp.release_only(RELEASE)
    assert rp.release_only(["VERSION.json", "src/app/version.py"])
    assert rp.release_only(["src\\app\\firmware_pin.py"]), "a Windows path counts the same"
    assert not rp.release_only([]), "an empty diff is no release"
    for other in ("src/app/main.py", ".github/workflows/verify.yml", "tools/release_policy.py", "src/app/version.pyc"):
        assert not rp.release_only(RELEASE + [other]), other
    assert not rp.release_only(["src/app/changelog.json.bak"])


def test_a_run_is_full_unless_only_the_light_job_ran():
    assert (
        rp.verify_kind("success", {"verify": "success", "linux-tests (1)": "success", "release-light": "skipped"})
        == "full"
    )
    assert rp.verify_kind("success", {"verify": "success"}) == "full", "a run from before the light job"
    assert rp.verify_kind("success", {"verify": "success", "release-light": "success"}) == "light"
    assert rp.verify_kind("failure", {"verify": "failure"}) == ""
    assert rp.verify_kind("cancelled", {}) == ""


def test_a_full_green_verify_of_the_commit_itself_is_enough():
    assert rp.gate([run("full")], [], ["src/app/main.py"])[0] == "ok"
    assert rp.gate([run(""), run("full", event="workflow_dispatch")], [], ["src/app/main.py"])[0] == "ok"


def test_the_light_path_needs_a_release_only_diff_a_full_parent_and_the_light_job():
    assert rp.gate([run("light")], [run("full")], RELEASE)[0] == "ok"
    verdict, why = rp.gate([run("light")], [run("")], RELEASE)
    assert verdict == "fail" and "parent" in why
    assert rp.gate([run("light")], [run("light")], RELEASE)[0] == "fail", "a light parent is not a full one"
    assert rp.gate([run("")], [run("full")], RELEASE)[0] == "fail", "the light job itself must be green"
    assert rp.gate([], [run("full")], RELEASE)[0] == "fail"


def test_any_other_file_in_the_diff_needs_the_full_run():
    for other in ("src/app/main.py", ".github/workflows/automated-ota.yml", "tools/release_gate.py"):
        verdict, why = rp.gate([run("light")], [run("full")], RELEASE + [other])
        assert verdict == "fail" and "more than the release files" in why, other


def test_a_pull_request_run_never_counts():
    assert rp.gate([run("full", event="pull_request")], [], RELEASE)[0] == "fail"
    assert rp.gate([run("light")], [run("full", event="pull_request")], RELEASE)[0] == "fail"


def test_a_run_still_going_is_waited_for():
    assert rp.gate([run(status="in_progress")], [], ["src/app/main.py"])[0] == "wait"
    assert rp.gate([run("light")], [run(status="queued")], RELEASE)[0] == "wait"
    assert rp.gate([run("light")], [run(status="queued")], RELEASE + ["src/app/main.py"])[0] == "fail"


def test_the_base_of_a_release_pr_must_have_a_full_green_verify():
    assert rp.base_state([run("full")]) == "yes"
    assert rp.base_state([run("light")]) == "no"
    assert rp.base_state([run(""), run(status="in_progress")]) == "wait"
    assert rp.base_state([run("full", event="pull_request")]) == "no"
    assert rp.base_state([]) == "no"


def _classify(paths, states, wait_minutes=30):
    answers = iter(states)
    slept = []
    light = release_gate.classify(
        "base",
        "head",
        wait_minutes,
        runs=lambda sha: next(answers),
        diff=lambda a, b: paths,
        sleep=slept.append,
    )
    return light, len(slept)


def test_classify_picks_light_only_for_a_release_diff_on_a_green_base(tmp_path, monkeypatch):
    out = tmp_path / "out"
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    assert _classify(RELEASE, [[run("full")]]) == (True, 0)
    assert "light=true" in out.read_text()
    assert _classify(RELEASE + ["src/app/main.py"], []) == (False, 0), "no look at the base for another diff"
    assert _classify(RELEASE, [[run("")]]) == (False, 0)
    assert _classify(RELEASE, [[run(status="in_progress")], [run("full")]]) == (True, 1), "waits for the base"
    assert _classify(RELEASE, [[run(status="in_progress")]] * 3, wait_minutes=0) == (False, 0), "never waits forever"


def test_gate_cli_reads_the_parent_and_its_diff():
    seen = {}

    def runs(sha):
        return {"rel": [run("light")], "par": [run("full")]}[sha]

    def diff(a, b):
        seen["diff"] = (a, b)
        return RELEASE

    assert release_gate.gate("rel", 0, runs=runs, diff=diff, parent=lambda sha: "par", sleep=lambda s: None)
    assert seen["diff"] == ("par", "rel")
    assert not release_gate.gate(
        "rel",
        0,
        runs=runs,
        diff=lambda a, b: RELEASE + ["src/app/main.py"],
        parent=lambda s: "par",
        sleep=lambda s: None,
    )


def test_gate_without_a_parent_needs_a_full_run_of_the_commit():
    def no_parent(sha):
        raise subprocess.CalledProcessError(128, "git")

    assert not release_gate.gate("rel", 0, runs=lambda s: [run("light")], parent=no_parent, sleep=lambda s: None)
    assert release_gate.gate("rel", 0, runs=lambda s: [run("full")], parent=no_parent, sleep=lambda s: None)


@pytest.mark.parametrize("bad", [["git", "diff"], OSError("no gh")])
def test_classify_that_cannot_tell_runs_the_full_matrix(bad, tmp_path, monkeypatch):
    out = tmp_path / "out"
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))

    def broken(*args, **kwargs):
        if isinstance(bad, list):
            raise subprocess.CalledProcessError(1, bad)
        raise bad

    monkeypatch.setattr(release_gate, "changed", broken)
    assert release_gate.main(["classify", "--base", "a", "--head", "b"]) == 0
    assert "light=false" in out.read_text()


@pytest.mark.parametrize(
    "status,ok", [("identical", True), ("behind", True), ("ahead", False), ("diverged", False), ("", False)]
)
def test_only_a_commit_of_main_may_be_released(status, ok):
    assert rp.on_main(status) is ok
    assert release_gate.on_main("abc", status=lambda sha: status) is ok


def test_a_compare_that_cannot_be_read_refuses_the_release():
    def broken(sha):
        raise subprocess.CalledProcessError(1, "gh")

    assert release_gate.on_main("abc", status=broken) is False
    assert release_gate.on_main("abc", status=lambda sha: (_ for _ in ()).throw(OSError("no gh"))) is False
