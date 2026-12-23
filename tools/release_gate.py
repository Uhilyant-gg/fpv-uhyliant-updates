"""Which verify a commit needs, and release gate E13 (the rules: tools/release_policy.py).

    python tools/release_gate.py classify --head SHA [--wait-minutes 30]
        verify.yml's first job: light=true when HEAD changes only the release files and the notes since a main commit
        with a green full verify.yml (release_policy.light_base; waits for one still running); else light=false = the
        full matrix. pin=true when a release file is among them (the light job checks the camera firmware pin then).
    python tools/release_gate.py gate --sha SHA [--wait-minutes 60]
        the release pipeline's first job: exit 0 when E13 holds for SHA (release_policy.gate), 1 when it cannot.

Reads the runs with the GitHub CLI (GH_TOKEN, GH_REPO) and the diff with git (the commits must be fetched).
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time

import release_policy as rp

MAX_UNDER = 10  # how far down the full verify is looked for (the workflows fetch that many commits: fetch-depth)


def _gh(*args):
    out = subprocess.run(["gh", *args], check=True, capture_output=True, text=True).stdout
    return json.loads(out or "null")


def runs_of(sha: str) -> list[dict]:
    """verify.yml's runs of one commit, each with its kind ('full' / 'light' / '')."""
    fields = "databaseId,status,conclusion,event"
    runs = _gh("run", "list", "--workflow", "verify.yml", "--commit", sha, "--json", fields, "--limit", "20") or []
    for run in runs:
        run["kind"] = ""
        if run.get("status") == "completed" and run.get("conclusion") == "success":
            jobs = (_gh("run", "view", str(run["databaseId"]), "--json", "jobs") or {}).get("jobs", [])
            run["kind"] = rp.verify_kind(run["conclusion"], {j["name"]: j.get("conclusion") for j in jobs})
    return runs


def compare_status(sha: str) -> str:
    """GitHub's verdict on ``main...sha``: identical / behind (sha is on main), ahead / diverged (a branch commit)."""
    repo = os.environ.get("GH_REPO", "")
    out = subprocess.run(
        ["gh", "api", f"repos/{repo}/compare/main...{sha}", "--jq", ".status"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    return out.strip()


def changed(base: str, head: str) -> list[str]:
    """Every path that differs. A moved file counts by its old name too: code moved into docs/ is a change of code. A
    Python release file that changed more than its literal values also counts as code (release_policy.CODE_CHANGED)."""
    out = subprocess.run(
        ["git", "diff", "--name-only", "--no-renames", "-z", base, head], check=True, capture_output=True
    )
    paths = [p for p in out.stdout.decode("utf-8", "surrogateescape").split("\0") if p]
    return paths + [
        p + rp.CODE_CHANGED
        for p in paths
        if p in rp.RELEASE_CODE_FILES and not rp.literals_only(_content(base, p), _content(head, p))
    ]


def _content(sha: str, path: str) -> str:
    """A file of a commit; a missing one (added, removed, moved) is not Python, so it never passes as «values only»."""
    out = subprocess.run(["git", "show", f"{sha}:{path}"], capture_output=True)
    return out.stdout.decode("utf-8", "replace") if out.returncode == 0 else "("


def full_sha(ref: str) -> str:
    """The full commit id (``gh run list --commit`` finds nothing for a short one or for ``HEAD^``)."""
    return subprocess.run(
        ["git", "rev-parse", f"{ref}^{{commit}}"], check=True, capture_output=True, text=True
    ).stdout.strip()


def commits_under(sha: str) -> list[str]:
    """The commits under ``sha``, nearest first, by first parents: main's own ones (of a pull request's merge too). Only
    what was fetched: a shallow clone ends the list, and with it the search for a full verify."""
    out = subprocess.run(
        ["git", "rev-list", "--first-parent", f"--max-count={MAX_UNDER + 1}", sha],
        check=True,
        capture_output=True,
        text=True,
    )
    return out.stdout.split()[1:]


def _look(commits, head, runs, diff):
    """(the diff from it to HEAD, its runs) of each commit, asked for one by one as release_policy.light_base goes down;
    the runs only under a light diff."""
    for sha in commits:
        paths = diff(sha, head)
        yield paths, runs(sha) if rp.light_only(paths) else []


def _output(**values):
    path = os.environ.get("GITHUB_OUTPUT")
    lines = [f"{k}={v}" for k, v in values.items()]
    if path:
        with open(path, "a", encoding="utf-8") as out:
            out.write("\n".join(lines) + "\n")
    print("\n".join(lines))


def classify(head: str, wait_minutes: float, runs=None, diff=None, under=None, sleep=None) -> bool:
    runs, diff, sleep = runs or runs_of, diff or changed, sleep or time.sleep
    commits = (under or commits_under)(head)
    deadline = time.monotonic() + wait_minutes * 60
    while True:
        looked = []  # the diff from each commit asked about; the last one is from the commit that decided

        def steps(looked=looked):
            for paths, its_runs in _look(commits, head, runs, diff):
                looked.append(paths)
                yield paths, its_runs

        state = rp.light_base(steps())
        if state == "yes":
            # The whole diff since the full verify decides about the pin: a release under these notes keeps it checked.
            print(ascii(sorted(looked[-1])))  # never into the outputs: a file's name is anyone's text
            _output(
                light="true",
                pin="true" if rp.touches_release(looked[-1]) else "false",
                reason=f"light: release files and notes only; full verify green on {commits[len(looked) - 1][:8]}",
            )
            return True
        if state == "wait" and time.monotonic() < deadline:
            print("a commit under this one: its verify.yml is still running, waiting", flush=True)
            sleep(30)
            continue
        why = {
            "code": "the change touches more than the release files and the notes",
            "red": "a verify.yml run under this commit is red",
        }
        _output(light="false", reason=f"full: {why.get(state, 'no green full verify.yml under this commit')}")
        return False


def on_main(sha: str, status=None) -> bool:
    """Only a commit of main may be released (a branch's workflow_dispatch run must not ship): the release's SHA is main's
    head or an ancestor of it. Cannot tell = refused."""
    try:
        verdict = (status or compare_status)(sha)
    except (subprocess.CalledProcessError, OSError):
        verdict = "unknown"
    if rp.on_main(verdict):
        return True
    print(
        f"E13 refused for {sha}: not a commit of main (compare main...sha: {verdict}) - release from main only",
        file=sys.stderr,
    )
    return False


def gate(sha: str, wait_minutes: float, runs=None, diff=None, under=None, sleep=None) -> bool:
    runs, diff, sleep = runs or runs_of, diff or changed, sleep or time.sleep
    # Nothing under it here (a root commit, a shallow clone): only a full verify of the commit itself counts.
    commits = (under or commits_under)(sha)
    deadline = time.monotonic() + wait_minutes * 60
    while True:
        verdict, why = rp.gate(runs(sha), _look(commits, sha, runs, diff))
        if verdict == "ok":
            print(f"E13 ok for {sha}: {why}")
            return True
        if verdict == "fail" or time.monotonic() >= deadline:
            print(f"E13 refused for {sha}: {why} - fix main (or re-run verify) before releasing", file=sys.stderr)
            return False
        print(f"E13: {why} for {sha}, waiting", flush=True)
        sleep(30)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("classify")
    c.add_argument("--head", required=True)
    c.add_argument("--wait-minutes", type=float, default=30)
    g = sub.add_parser("gate")
    g.add_argument("--sha", required=True)
    g.add_argument("--wait-minutes", type=float, default=60)
    a = ap.parse_args(argv)
    if a.cmd == "classify":
        try:
            classify(full_sha(a.head), a.wait_minutes)
        except (subprocess.CalledProcessError, OSError, ValueError) as error:  # unsure = the full matrix, never less
            _output(light="false", reason=f"full: could not tell ({type(error).__name__})")
        return 0
    try:
        sha = full_sha(a.sha)
    except subprocess.CalledProcessError:
        print(f"E13 refused: {a.sha} is not a commit here", file=sys.stderr)
        return 1
    if not on_main(sha):
        return 1
    return 0 if gate(sha, a.wait_minutes) else 1


if __name__ == "__main__":
    sys.exit(main())
