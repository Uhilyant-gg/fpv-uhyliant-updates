""".claude/hooks/session_start.py: the project folder goes forward only when nothing in it can be lost; compactions are counted."""

import importlib.util
import io
import json
import os
import subprocess
import sys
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
    assert "a local file is in the way" in hook.sync()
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


def start(source, transcript, where, **more):
    """The hook as Claude Code runs it: a process of its own, JSON on stdin."""
    done = subprocess.run(
        [sys.executable, str(HOOK)],
        input=json.dumps({"source": source, "transcript_path": transcript and str(transcript), **more}).encode(),
        capture_output=True,
        cwd=where,
        env={**os.environ, "CLAUDE_PROJECT_DIR": str(where)},
        timeout=30,
    )
    assert done.returncode == 0 and not done.stderr, done.stderr
    return done.stdout.decode("utf-8").strip()


def transcript(tmp_path, earlier):
    record = json.dumps({"type": "system", "subtype": "compact_boundary"})
    only_a_word = json.dumps({"type": "user", "text": 'a search for "compact_boundary"', "x": "compact_boundary"})
    path = tmp_path / "сесія.jsonl"
    odd = [
        record[:-5],
        only_a_word,
        '["compact_boundary"]',
        '{"a": "compact_boundary"}',
        '["compact_boundary",' + "[" * 200_000,
    ]
    path.write_text("\n".join([only_a_word, *[record] * earlier, *odd]) + "\n", encoding="utf-8")
    return path


def test_the_third_compaction_asks_for_a_hand_over(tmp_path):
    assert start("compact", transcript(tmp_path, 1), tmp_path) == "", "the second: the work goes on"
    assert "Compaction number 3 " in start("compact", transcript(tmp_path, 2), tmp_path)
    assert "Compaction number 9 " in start("compact", transcript(tmp_path, 8), tmp_path)


def test_a_compaction_never_moves_the_folder_and_a_start_never_counts(folder, tmp_path):
    many = transcript(tmp_path, 8)
    assert "hands over" in start("compact", many, folder[1])
    assert (folder[1] / "CLAUDE.md").read_text(encoding="utf-8") == "old", "work is going on in it"
    said = start("startup", many, folder[1])
    assert "is updated now" in said and "Compaction" not in said


def test_a_sub_agent_that_compacts_is_not_told_to_hand_the_session_over(tmp_path):
    assert start("compact", transcript(tmp_path, 8), tmp_path, agent_id="a1", agent_type="reviewer") == ""


def test_a_lost_transcript_does_not_stop_the_session(tmp_path):
    assert "FileNotFoundError" in start("compact", tmp_path / "none.jsonl", tmp_path)
    assert "TypeError" in start("compact", None, tmp_path)


@pytest.mark.parametrize("raw", [b"", b"[]", b"5", b"null", b"\xff", b'{"source":"compact"', b"[" * 200_000])
def test_unreadable_words_about_the_start_mean_an_ordinary_start(folder, monkeypatch, raw):
    monkeypatch.setattr(hook.sys, "stdin", io.TextIOWrapper(io.BytesIO(raw)))
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(folder[1]))
    assert "is updated now" in hook.main()


def test_without_a_network_the_rules_are_still_named_as_unchecked(folder, monkeypatch):
    monkeypatch.setattr(hook.sys, "stdin", None)
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(folder[1]))
    git(folder[1], "remote", "set-url", "origin", str(folder[0] / "gone"))
    assert "whether the project folder is up to date" in hook.main()
