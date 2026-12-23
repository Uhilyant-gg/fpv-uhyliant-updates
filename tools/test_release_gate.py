"""Release gate E13 and the light verify of a release commit or of notes (release_policy + release_gate)."""

import os
import re
import subprocess
from pathlib import Path

import pytest
import release_gate
import release_policy as rp

RELEASE = ["VERSION.json", "src/app/version.py", "src/app/changelog.json", "src/app/firmware_pin.py"]
NOTES = ["docs/notes/releases.md", "CLAUDE.md"]


def run(kind="", status="completed", event="push"):
    return {"event": event, "status": status, "kind": kind}


def above(*commits):
    """The commits under the checked one, nearest first: (the diff from it to the checked commit, its runs)."""
    return [(paths, runs if isinstance(runs, list) else [run(runs)]) for runs, paths in commits]


def test_the_release_files_and_the_notes_make_a_light_diff():
    assert rp.light_only(RELEASE)
    assert rp.light_only(["VERSION.json", "src/app/version.py"])
    assert rp.light_only(["src\\app\\firmware_pin.py"]), "a Windows path counts the same"
    assert rp.light_only(RELEASE + NOTES), "a release with its notes (2.1.48)"
    assert rp.light_only(NOTES), "notes alone"
    assert rp.light_only(["docs/hardware/board.webp", "docs/VIRTUAL_CAMERA_UA.md"])
    assert not rp.light_only([]), "an empty diff proves nothing"


@pytest.mark.parametrize(
    "other",
    [
        "src/app/main.py",
        ".github/workflows/verify.yml",
        "tools/release_policy.py",
        "src/app/version.pyc",
        "src/app/changelog.json.bak",
        # code among the notes, and the look-alikes of a note
        "docs/tool.py",
        "docs/notes/run.sh",
        "docs/design/windows-concept/support.js",
        "docs/design/windows-concept/1-windows-compact.html",
        "docs/data.json",
        "docs/noextension",
        "docs/notes.md/run.py",
        "docs/../src/app/x.md",
        "src/docs/x.md",
        "Docs/x.md",
        "docsx/x.md",
        "src/CLAUDE.md",
        # read by project_doctor, the package or the owner's how-to links
        "PRODUCT_UX.md",
        "DEVELOPMENT_GUIDE.md",
        "DELIVERY_ROADMAP.md",
        "src/app/fonts/LICENSES.md",
        "tools/meet_worker/README_UA.md",
        "test/release.json",
    ],
)
def test_any_other_file_makes_the_whole_diff_full(other):
    for among in ([], RELEASE, NOTES, RELEASE + NOTES):
        assert not rp.light_only(among + [other])


def test_the_camera_firmware_pin_is_checked_whenever_a_release_file_changed():
    """Between releases the agent is ahead of the pinned firmware: notes alone must not trip over that."""
    assert rp.touches_release(RELEASE + NOTES) and rp.touches_release(["src/app/changelog.json"])
    assert not rp.touches_release(NOTES)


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
    assert rp.gate([run("full")], [])[0] == "ok"
    assert rp.gate([run(""), run("full", event="workflow_dispatch")], [])[0] == "ok"


@pytest.mark.parametrize("paths", [RELEASE, NOTES, RELEASE + NOTES])
def test_the_light_path_needs_a_light_diff_a_full_base_and_the_light_job(paths):
    assert rp.gate([run("light")], above(("full", paths)))[0] == "ok"
    verdict, why = rp.gate([run("light")], above(("", paths)))
    assert verdict == "fail" and "base" in why
    assert rp.gate([run("light")], above(("light", paths)))[0] == "fail", "a light base alone is not a full one"
    assert rp.gate([run("")], above(("full", paths)))[0] == "fail", "the light job itself must be green"
    assert rp.gate([], above(("full", paths)))[0] == "fail"
    assert rp.gate([run("light")], [])[0] == "fail", "no commit under it is known"


def test_any_other_file_in_the_diff_needs_the_full_run():
    for other in ("src/app/main.py", ".github/workflows/automated-ota.yml", "tools/release_gate.py", "docs/tool.py"):
        for paths in (RELEASE, NOTES, RELEASE + NOTES):
            verdict, why = rp.gate([run("light")], above(("full", paths + [other])))
            assert verdict == "fail" and "more than" in why, other


def test_light_commits_in_a_row_stand_on_the_full_one_under_them():
    """Notes merged after the last full verify, then the release (or the other way round)."""
    assert rp.gate([run("light")], above(("light", RELEASE), ("full", RELEASE + NOTES)))[0] == "ok"
    assert rp.gate([run("light")], above(("light", NOTES), ("light", NOTES), ("full", NOTES)))[0] == "ok"
    assert rp.gate([run("light")], above(("", RELEASE), ("full", RELEASE + NOTES)))[0] == "fail", "a red one between"
    code = RELEASE + ["src/app/main.py"]
    assert rp.gate([run("light")], above(("light", RELEASE), ("full", code)))[0] == "fail", "code since the full one"
    waiting = [run(status="in_progress")]
    assert rp.gate([run("light")], above(("light", RELEASE), (waiting, RELEASE)))[0] == "wait"


def test_a_pull_request_run_never_counts():
    of_pr = [run("full", event="pull_request")]
    assert rp.gate(of_pr, [])[0] == "fail"
    assert rp.gate([run("light")], above((of_pr, RELEASE)))[0] == "fail"


def test_a_run_still_going_is_waited_for():
    queued = [run(status="queued")]
    assert rp.gate([run(status="in_progress")], above(("", ["src/app/main.py"])))[0] == "wait"
    assert rp.gate([run("light")], above((queued, RELEASE)))[0] == "wait"
    assert rp.gate([run("light")], above((queued, RELEASE + ["src/app/main.py"])))[0] == "fail"


def test_the_base_of_a_light_commit_must_have_a_full_green_verify():
    assert rp.light_base(above(("full", NOTES))) == "yes"
    assert rp.light_base(above(("light", NOTES))) == "no"
    assert rp.light_base(above(([run(""), run(status="in_progress")], NOTES))) == "wait"
    assert rp.light_base(above(([run("full", event="pull_request")], NOTES))) == "no"
    assert rp.light_base(above(([], NOTES))) == "no"
    assert rp.light_base(above(("full", ["src/app/main.py"]))) == "code"
    assert rp.light_base([]) == "no"


def test_no_run_is_looked_up_under_a_change_of_code():
    def lazily():
        yield ["src/app/main.py"], [run("full")]
        raise AssertionError("asked for a commit further down")

    assert rp.light_base(lazily()) == "code"


def _classify(paths, states, wait_minutes=30):
    answers = iter(states)
    slept = []
    light = release_gate.classify(
        "head",
        wait_minutes,
        runs=lambda sha: next(answers),
        diff=lambda a, b: paths,
        under=lambda sha: ["base"],
        sleep=slept.append,
    )
    return light, len(slept)


def test_classify_picks_light_only_for_a_light_diff_on_a_green_base(tmp_path, monkeypatch):
    out = tmp_path / "out"
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    assert _classify(RELEASE, [[run("full")]]) == (True, 0)
    assert "light=true" in out.read_text() and "pin=true" in out.read_text()
    assert _classify(RELEASE + ["src/app/main.py"], []) == (False, 0), "no look at the base for another diff"
    assert _classify(NOTES + ["docs/tool.py"], []) == (False, 0), "code among the notes"
    assert _classify(RELEASE, [[run("")]]) == (False, 0)
    assert _classify(RELEASE, [[run(status="in_progress")], [run("full")]]) == (True, 1), "waits for the base"
    assert _classify(RELEASE, [[run(status="in_progress")]] * 3, wait_minutes=0) == (False, 0), "never waits forever"


def test_classify_of_notes_alone_is_light_without_the_firmware_pin(tmp_path, monkeypatch):
    out = tmp_path / "out"
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    assert _classify(NOTES, [[run("full")]]) == (True, 0)
    assert "light=true" in out.read_text() and "pin=false" in out.read_text()


def test_a_files_name_never_reaches_the_jobs_outputs(tmp_path, monkeypatch):
    out = tmp_path / "out"
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    sly = ["docs/a\nlight=true\npin=false\n.md", "VERSION.json"]
    assert _classify(sly, [[run("")]]) == (False, 0)
    assert "light=true" not in out.read_text()
    assert _classify(sly, [[run("full")]]) == (True, 0)
    assert "pin=false" not in out.read_text()


HISTORY = {"rel": [run("light")], "notes": [run("light")], "code": [run("full")]}


def test_gate_cli_walks_down_to_the_full_one_with_the_whole_diff_from_it():
    seen = []

    def diff(a, b):
        seen.append((a, b))
        return {"notes": RELEASE, "code": RELEASE + NOTES}[a]

    def gate(diff):
        return release_gate.gate(
            "rel", 0, runs=HISTORY.get, diff=diff, under=lambda sha: ["notes", "code"], sleep=lambda s: None
        )

    assert gate(diff)
    assert seen == [("notes", "rel"), ("code", "rel")]
    assert not gate(lambda a, b: RELEASE + ["src/app/main.py"])


def test_gate_without_a_parent_needs_a_full_run_of_the_commit():
    def gate(kind):
        return release_gate.gate("rel", 0, runs=lambda s: [run(kind)], under=lambda s: [], sleep=lambda s: None)

    assert not gate("light")
    assert gate("full")


def _repo(path):
    def git(*args):
        env = {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
        names = ["-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false"]
        return subprocess.run(
            ["git", *names, *args], cwd=path, check=True, capture_output=True, text=True, env={**os.environ, **env}
        ).stdout.strip()

    git("init", "-q", "-b", "main")
    return git


def test_code_moved_into_the_notes_is_a_change_of_code(tmp_path, monkeypatch):
    """git shows a moved file by its new name only unless told otherwise: the station would lose a file unseen."""
    git = _repo(tmp_path)
    (tmp_path / "src").mkdir()
    (tmp_path / "docs").mkdir()
    (tmp_path / "src" / "text.md").write_text("the same long text\n" * 20, encoding="utf-8")
    git("add", "-A")
    git("commit", "-q", "-m", "one")
    git("mv", "src/text.md", "docs/text.md")
    (tmp_path / "docs" / "нотатка.md").write_text("ї\n", encoding="utf-8")
    git("add", "-A")
    git("commit", "-q", "-m", "two")
    monkeypatch.chdir(tmp_path)
    paths = release_gate.changed("HEAD^", "HEAD")
    assert sorted(paths) == ["docs/text.md", "docs/нотатка.md", "src/text.md"]
    assert not rp.light_only(paths)


def test_the_commits_under_a_merge_are_mains_own(tmp_path, monkeypatch):
    """A pull request's run checks its merge with main: the first parents are main's commits, never the branch's."""
    git = _repo(tmp_path)
    git("commit", "-q", "--allow-empty", "-m", "main 1")
    first = git("rev-parse", "HEAD")
    git("checkout", "-q", "-b", "side")
    git("commit", "-q", "--allow-empty", "-m", "side")
    git("checkout", "-q", "main")
    git("commit", "-q", "--allow-empty", "-m", "main 2")
    second = git("rev-parse", "HEAD")
    git("merge", "-q", "--no-ff", "-m", "merge", "side")
    monkeypatch.chdir(tmp_path)
    assert release_gate.commits_under("HEAD") == [second, first]
    assert release_gate.commits_under(first) == []


GREEN = {"verify": "success", "linux-tests (1/3)": "success", "release-light": "skipped"}
LIGHT = {"verify": "success", "release-light": "success"}


@pytest.fixture
def history(tmp_path, monkeypatch):
    """A real main: commit(files, conclusion, jobs) writes the files and gives the commit that verify.yml run; then
    ``light()`` = what classify says of a head, ``released()`` = what the gate says of it with a green light job."""
    git, runs = _repo(tmp_path), {}
    monkeypatch.chdir(tmp_path)
    out = tmp_path.parent / f"{tmp_path.name}.out"
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))

    class History:
        count = 0

        def commit(self, files, conclusion="success", jobs=GREEN):
            self.count += 1
            for name in files:
                (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
                (tmp_path / name).write_text(f"value = {self.count}\n", encoding="utf-8")
            git("add", "-A")
            git("commit", "-q", "-m", str(self.count))
            sha = git("rev-parse", "HEAD")
            runs[sha] = [run(rp.verify_kind(conclusion, jobs))]
            return sha

        def light(self):
            out.unlink(missing_ok=True)
            head = git("rev-parse", "HEAD")
            release_gate.classify(head, 0, runs=lambda sha: runs[sha], sleep=lambda s: None)
            said = dict(line.split("=", 1) for line in out.read_text(encoding="utf-8").splitlines())
            return said["light"], said.get("pin")

        def released(self):
            head = git("rev-parse", "HEAD")
            now = {**runs, head: [run("light")]}
            return release_gate.gate(head, 0, runs=lambda sha: now[sha], sleep=lambda s: None)

    # The release files are there from the start, as in the repository: a release changes their values, never adds them.
    for name in RELEASE:
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text("value = 0\n", encoding="utf-8")
    git("add", "-A")
    git("commit", "-q", "-m", "the start")
    runs[git("rev-parse", "HEAD")] = []

    return History()


def test_notes_as_a_commit_of_their_own_over_a_release_keep_its_pin_checked(history):
    history.commit(["src/app/main.py"])
    history.commit(RELEASE, jobs=LIGHT)
    history.commit(NOTES, jobs=LIGHT)
    assert history.light() == ("true", "true") and history.released()
    history.commit(["docs/notes/video.md"], jobs=LIGHT)
    assert history.light() == ("true", "true") and history.released(), "however many notes come after it"


def test_notes_first_and_then_the_release_have_its_pin_checked(history):
    history.commit(["src/app/main.py"])
    history.commit(NOTES, jobs=LIGHT)
    assert history.light() == ("true", "false")
    history.commit(RELEASE, jobs=LIGHT)
    assert history.light() == ("true", "true") and history.released()


def test_only_success_is_green():
    for conclusion in ("failure", "cancelled", "timed_out", "startup_failure", "action_required", "skipped", "", None):
        assert rp.verify_kind(conclusion, LIGHT) == rp.verify_kind(conclusion, GREEN) == "", conclusion


@pytest.mark.parametrize("conclusion", ["failure", "cancelled"])
@pytest.mark.parametrize("files", [NOTES, RELEASE, ["src/app/main.py"]])
def test_the_search_never_passes_over_a_commit_that_is_not_green(history, conclusion, files):
    history.commit(["src/app/main.py"])
    history.commit(files, conclusion, {"verify": conclusion, "release-light": conclusion})
    history.commit(NOTES, jobs=LIGHT)
    assert history.light()[0] == "false" and not history.released()
    history.commit(["docs/notes/video.md"], jobs=LIGHT)
    assert history.light()[0] == "false" and not history.released(), "nor from further up"


def test_the_search_never_passes_over_a_commit_of_code_even_with_a_green_light_job(history):
    history.commit(["src/app/main.py"])
    history.commit(["src/app/main.py"], jobs=LIGHT)  # cannot happen by the rule; must not be believed if it does
    history.commit(NOTES)
    assert history.light()[0] == "false" and not history.released()


def test_a_commit_of_code_with_its_own_full_green_run_is_a_base(history):
    history.commit(["src/app/main.py"], "failure")
    history.commit(["src/app/other.py"])
    history.commit(NOTES)
    assert history.light() == ("true", "false") and history.released()


def test_the_search_ends_after_its_ten_commits(history):
    history.commit(["src/app/main.py"])
    for _ in range(release_gate.MAX_UNDER):
        history.commit(NOTES, jobs=LIGHT)
    assert history.light()[0] == "true"
    history.commit(NOTES, jobs=LIGHT)
    assert history.light()[0] == "false" and not history.released()


@pytest.mark.parametrize("bad", [["git", "diff"], OSError("no gh")])
def test_classify_that_cannot_tell_runs_the_full_matrix(bad, tmp_path, monkeypatch):
    out = tmp_path / "out"
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))

    def broken(*args, **kwargs):
        if isinstance(bad, list):
            raise subprocess.CalledProcessError(1, bad)
        raise bad

    monkeypatch.setattr(release_gate, "full_sha", lambda ref: ref)
    monkeypatch.setattr(release_gate, "commits_under", lambda sha: ["base"])
    monkeypatch.setattr(release_gate, "changed", broken)
    assert release_gate.main(["classify", "--head", "b"]) == 0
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


# --- a red run of the commit (audit 2.1.48 R10) ----------------------------------------------------------------------


@pytest.mark.parametrize("conclusion", ["failure", "timed_out", "startup_failure"])
@pytest.mark.parametrize("event", ["schedule", "workflow_dispatch", "push"])
def test_any_red_run_of_the_commit_stops_the_release(conclusion, event):
    red = {**run("", event=event), "conclusion": conclusion}
    verdict, why = rp.gate([run("full"), red], [])
    assert verdict == "fail" and "red" in why


def test_a_cancelled_run_beside_a_green_one_is_not_red():
    assert rp.gate([run("full"), {**run(""), "conclusion": "cancelled"}], [])[0] == "ok"


def test_a_red_run_of_a_pull_request_does_not_count():
    assert rp.gate([run("full"), {**run("", event="pull_request"), "conclusion": "failure"}], [])[0] == "ok"


def test_a_red_run_of_the_full_base_stops_the_short_path_too():
    base = [run("full"), {**run("", event="schedule"), "conclusion": "failure"}]
    assert rp.light_base(above((base, RELEASE))) == "red"
    assert rp.gate([run("light")], above((base, RELEASE)))[0] == "fail"


# --- a release file whose code changed (audit 2.1.48 R8) -------------------------------------------------------------

OLD = 'import os\nVERSION = "1.0.0"\nPINS = {"a": {"size": 1}}\n\n\ndef ok(v):\n    return v == VERSION\n'


@pytest.mark.parametrize(
    "new",
    [
        OLD.replace('"1.0.0"', '"1.0.1"').replace('"size": 1', '"size": 2'),
        "# a new note about this release\n" + OLD,
    ],
)
def test_new_values_and_comments_are_literal_changes(new):
    assert rp.literals_only(OLD, new)


@pytest.mark.parametrize(
    "new",
    [
        OLD.replace("v == VERSION", "v != VERSION"),
        OLD.replace("v == VERSION", "v == 'anything'"),
        OLD.replace('"a": {"size": 1}', '"a": {"size": 1}, "b": {}'),
        OLD.replace('"1.0.0"', 'os.environ["V"]'),
        OLD.replace('"size": 1', '"size": "1"'),
        OLD + "print(1)\n",
        "def broken(:\n",
    ],
)
def test_anything_else_is_a_change_of_code(new):
    assert not rp.literals_only(OLD, new)


@pytest.mark.parametrize("name", ["src/app/version.py", "src/app/firmware_pin.py"])
def test_the_diff_says_when_a_release_file_changed_more_than_its_values(name, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)

    def commit(text):
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        for args in (["add", "-A"], ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "x"]):
            subprocess.run(["git", *args], check=True)
        return release_gate.full_sha("HEAD")

    subprocess.run(["git", "init", "-q"], check=True)
    base = commit(OLD)
    values = commit(OLD.replace('"1.0.0"', '"1.0.1"'))
    assert rp.light_only(release_gate.changed(base, values))
    logic = commit(OLD.replace("v == VERSION", "True"))
    paths = release_gate.changed(base, logic)
    assert not rp.light_only(paths) and rp.touches_release(paths)


def test_the_real_release_files_of_the_last_releases_were_literal_changes_only():
    """Guards against a rule so strict that a normal release leaves the short path."""
    root = Path(__file__).resolve().parents[1]
    for name in ("src/app/version.py", "src/app/firmware_pin.py"):
        text = (root / name).read_text(encoding="utf-8")
        current = re.search(r'\d+\.\d+\.\d+', (root / "src/app/version.py").read_text(encoding="utf-8")).group(0)
        bumped = text.replace(current, "99.0.0")
        assert bumped != text and rp.literals_only(text, bumped), name
