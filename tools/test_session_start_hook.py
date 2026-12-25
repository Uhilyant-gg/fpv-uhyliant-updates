""".claude/hooks/session_start.py: the project folder goes forward only when nothing in it can be lost."""

import importlib.util
import subprocess
from pathlib import Path

import pytest

HOOK = Path(__file__).resolve().parents[1] / ".claude" / "hooks" / "session_start.py"
spec = importlib.util.spec_from_file_location("session_start", HOOK)
hook = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hook)


def git(where, *args):
    who = ["-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false"]
    return subprocess.run(["git", *who, *args], cwd=where, check=True, capture_output=True, text=True).stdout.strip()


def commit(where, name, text):
    (where / name).write_text(text, encoding="utf-8")
    git(where, "add", name)
    git(where, "commit", "-qm", name)


@pytest.fixture
def folder(tmp_path, monkeypatch):
    far, here = tmp_path / "far", tmp_path / "here"
    far.mkdir()
    git(far, "init", "-q", "-b", "main")
    commit(far, "CLAUDE.md", "old")
    git(tmp_path, "clone", "-q", str(far), str(here))
    commit(far, "CLAUDE.md", "new")
    monkeypatch.chdir(here)
    return far, here


def test_a_clean_main_is_updated_and_the_new_rules_are_named(folder):
    said = hook.sync()
    assert (folder[1] / "CLAUDE.md").read_text(encoding="utf-8") == "new"
    assert "1 commits behind and is updated" in said and "CLAUDE.md changed" in said
    assert hook.sync() == "", "nothing new: nothing said"


def test_unsaved_work_is_never_touched(folder):
    (folder[1] / "CLAUDE.md").write_text("mine", encoding="utf-8")
    assert "NOT updated" in hook.sync()
    assert (folder[1] / "CLAUDE.md").read_text(encoding="utf-8") == "mine"


def test_an_ignored_file_of_the_owner_is_not_replaced(folder):
    far, here = folder
    (here / ".git" / "info" / "exclude").write_text("notes.txt", encoding="utf-8")
    (here / "notes.txt").write_text("mine", encoding="utf-8")
    commit(far, "notes.txt", "theirs")
    with pytest.raises(subprocess.CalledProcessError):
        hook.sync()
    assert (here / "notes.txt").read_text(encoding="utf-8") == "mine"


def test_a_slow_pc_is_left_alone(folder, monkeypatch):
    monkeypatch.setattr(hook, "LATE_S", -1)
    assert "NOT updated" in hook.sync()
    assert (folder[1] / "CLAUDE.md").read_text(encoding="utf-8") == "old"


def test_own_commits_and_other_branches_stay_where_they_are(folder):
    commit(folder[1], "mine.txt", "x")
    head = git(folder[1], "rev-parse", "HEAD")
    assert "commits of its own" in hook.sync()
    git(folder[1], "checkout", "-q", "-b", "work")
    assert "This branch (work)" in hook.sync()
    assert git(folder[1], "rev-parse", "HEAD") == head
