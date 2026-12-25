"""SessionStart: the project folder is brought up to date before the session reads its rules (owner, 2026-12-25: the folder
was 106 commits behind, and sessions opened in it read old rules). Only ``main`` with nothing unsaved is moved, only forward.
What it prints goes to the session. Never fails and never blocks the start."""

import os
import subprocess
import sys


def git(*args, timeout=10):
    return subprocess.run(
        ["git", *args], capture_output=True, encoding="utf-8", errors="replace", timeout=timeout, check=True
    ).stdout.strip()


def sync() -> str:
    git("fetch", "--quiet", "origin", "main", timeout=25)
    branch = git("rev-parse", "--abbrev-ref", "HEAD")
    behind = int(git("rev-list", "--count", "HEAD..origin/main"))
    if not behind:
        return ""
    if branch != "main":
        return f"This branch ({branch}) is {behind} commits behind origin/main: merge main in before the pull request."
    if git("status", "--porcelain", "--untracked-files=no"):
        return f"The folder is {behind} commits behind origin/main and has unsaved changes: NOT updated. Rules may be old: read origin/main:CLAUDE.md and docs/STATE.md."
    if git("rev-list", "--count", "origin/main..HEAD") != "0":
        return f"Local main has commits of its own and is {behind} behind origin/main: NOT updated."
    old = git("rev-parse", "HEAD")
    git("merge", "--ff-only", "--quiet", "origin/main", timeout=30)
    names = git("diff", "--name-only", old, "HEAD").splitlines()
    text = f"The project folder was {behind} commits behind and is updated now."
    if "CLAUDE.md" in names:
        text += " CLAUDE.md changed: read it again before the work, the copy loaded at the start is old."
    return text


if __name__ == "__main__":
    try:
        os.chdir(os.environ.get("CLAUDE_PROJECT_DIR") or ".")
        message = sync()
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        message = f"Could not check whether the project folder is up to date ({type(error).__name__})."
    if message:
        sys.stdout.reconfigure(encoding="utf-8")
        print(message)
