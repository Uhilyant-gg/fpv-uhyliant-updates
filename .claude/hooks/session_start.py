"""SessionStart: the project folder is brought up to date before the session reads its rules (owner, 2026-12-25: the folder
was 106 commits behind, and sessions opened in it read old rules). Only ``main`` with nothing unsaved is moved, only forward.
After a compaction the folder is left alone (the work goes on in it) and only the compactions are counted: from the third one the
session is told to hand over (rule in CLAUDE.md; sessions with 15-27 compactions were found on 2026-12-25).
What it prints goes to the session. Never fails and never blocks the start."""

import json
import os
import subprocess
import sys
import time

OLD_RULES = "Rules may be old: read origin/main:CLAUDE.md and origin/main:docs/STATE.md."
LATE_S = 25  # the hook itself is stopped at 60 s: an update of the folder is not begun late and cut half-way
HAND_OVER_FROM = 3  # compactions, as in CLAUDE.md


def fetch() -> None:
    """No pipes: with them Windows waits for git's own children after the limit too, for as long as the network hangs."""
    nothing = subprocess.DEVNULL
    subprocess.run(
        ["git", "fetch", "--quiet", "origin", "main"],
        stdin=nothing,
        stdout=nothing,
        stderr=nothing,
        timeout=12,
        check=True,
        env={**os.environ, "GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "never"},
    )


def git(*args, timeout=10):
    return subprocess.run(
        ["git", *args], capture_output=True, encoding="utf-8", errors="replace", timeout=timeout, check=True
    ).stdout.strip()


def sync() -> str:
    start = time.monotonic()
    fetch()
    branch = git("rev-parse", "--abbrev-ref", "HEAD")
    behind = int(git("rev-list", "--count", "HEAD..origin/main"))
    if not behind:
        return ""
    if branch != "main":
        return f"This branch ({branch}) is {behind} commits behind origin/main (merge main in only when they conflict)."
    if git("status", "--porcelain", "--untracked-files=no"):
        return f"The folder is {behind} commits behind origin/main and has unsaved changes: NOT updated. {OLD_RULES}"
    if git("rev-list", "--count", "origin/main..HEAD") != "0":
        return f"Local main has commits of its own and is {behind} behind origin/main: NOT updated."
    if time.monotonic() - start > LATE_S:
        return f"The folder is {behind} commits behind origin/main; the PC is slow now, NOT updated."
    old = git("rev-parse", "HEAD")
    # --no-overwrite-ignore: a file the owner keeps under .gitignore stops the update instead of being replaced.
    try:
        git("merge", "--ff-only", "--no-overwrite-ignore", "--quiet", "origin/main", timeout=30)
    except subprocess.CalledProcessError:
        return f"The folder is {behind} commits behind origin/main and NOT updated: a local file is in the way. {OLD_RULES}"
    names = git("diff", "--name-only", old, "HEAD").splitlines()
    text = f"The project folder was {behind} commits behind and is updated now."
    if "CLAUDE.md" in names:
        text += " CLAUDE.md changed: read it again before the work, the copy loaded at the start is old."
    return text


def compactions(transcript: str) -> int:
    """With the one that has just happened: Claude Code writes its record only after this hook has ended (279 of 279 looked at).
    The word alone is not a record: it also stands in the output of commands and in texts about compactions."""
    count = 1
    with open(transcript, "rb") as lines:
        for line in lines:
            if b'"compact_boundary"' in line:
                try:
                    record = json.loads(line)
                    count += record["type"] == "system" and record["subtype"] == "compact_boundary"
                except (ValueError, KeyError, TypeError, RecursionError):
                    # cut half-way, or something else than a record
                    continue
    return count


def hand_over(transcript: str) -> str:
    count = compactions(transcript)
    if count < HAND_OVER_FROM:
        return ""
    return (
        f"Compaction number {count} of this session. CLAUDE.md, «Working economically»: after the third one a session hands over. "
        "Finish the step at hand, begin no new one, then write the short hand-over text and tell the owner in one line "
        "that the work goes on in a new session. (A sub-agent ignores this and finishes its task.)"
    )


def told() -> dict:
    """What Claude Code says about this start (JSON on stdin). By hand, from a terminal, there is nothing to wait for.
    Anything unreadable = an ordinary start: the folder is brought up to date all the same."""
    if sys.stdin is None or sys.stdin.isatty():
        return {}
    try:
        said = json.loads(sys.stdin.buffer.read())
    except (OSError, ValueError, RecursionError):
        return {}
    return said if isinstance(said, dict) else {}


def main() -> str:
    start = told()
    if start.get("source") == "compact":
        if start.get("agent_id"):  # a sub-agent compacts its own context: the session's hand-over is not its business
            return ""
        try:
            return hand_over(start["transcript_path"])
        except Exception as error:
            return f"Could not count the compactions of this session ({type(error).__name__})."
    try:
        os.chdir(os.environ.get("CLAUDE_PROJECT_DIR") or ".")
        return sync()
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        return f"Could not check whether the project folder is up to date ({type(error).__name__})."


if __name__ == "__main__":
    message = main()
    if message:
        sys.stdout.reconfigure(encoding="utf-8")
        print(message)
