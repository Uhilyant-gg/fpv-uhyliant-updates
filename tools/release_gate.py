"""Which verify a commit needs, and release gate E13 (the rules: tools/release_policy.py).

    python tools/release_gate.py classify --base SHA --head SHA [--wait-minutes 30]
        verify.yml's first job: light=true when HEAD changes only the release files against BASE and BASE (a main
        commit) has a green full verify.yml (waits for one still running); else light=false = the full matrix.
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
    out = subprocess.run(["git", "diff", "--name-only", base, head], check=True, capture_output=True, text=True)
    return out.stdout.splitlines()


def full_sha(ref: str) -> str:
    """The full commit id (``gh run list --commit`` finds nothing for a short one or for ``HEAD^``)."""
    return subprocess.run(
        ["git", "rev-parse", f"{ref}^{{commit}}"], check=True, capture_output=True, text=True
    ).stdout.strip()


def parent_of(sha: str) -> str:
    return full_sha(f"{sha}^")


def _output(**values):
    path = os.environ.get("GITHUB_OUTPUT")
    lines = [f"{k}={v}" for k, v in values.items()]
    if path:
        with open(path, "a", encoding="utf-8") as out:
            out.write("\n".join(lines) + "\n")
    print("\n".join(lines))


def classify(base: str, head: str, wait_minutes: float, runs=None, diff=None, sleep=None) -> bool:
    runs, diff, sleep = runs or runs_of, diff or changed, sleep or time.sleep
    paths = diff(base, head)
    if not rp.release_only(paths):
        _output(light="false", reason="full: the change touches more than the release files")
        return False
    deadline = time.monotonic() + wait_minutes * 60
    while True:
        state = rp.base_state(runs(base))
        if state == "yes":
            _output(light="true", reason=f"light: only {', '.join(sorted(paths))}; full verify green on {base[:8]}")
            return True
        if state == "no" or time.monotonic() >= deadline:
            _output(light="false", reason=f"full: no green full verify.yml on the base {base[:8]}")
            return False
        print(f"the base {base[:8]}: its verify.yml is still running, waiting", flush=True)
        sleep(30)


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


def gate(sha: str, wait_minutes: float, runs=None, diff=None, parent=None, sleep=None) -> bool:
    runs, diff, parent, sleep = runs or runs_of, diff or changed, parent or parent_of, sleep or time.sleep
    try:
        up = parent(sha)
        paths = diff(up, sha)
    except subprocess.CalledProcessError:
        up, paths = "", []  # no parent here (a root commit, a shallow clone): only a full verify of the commit counts
    deadline = time.monotonic() + wait_minutes * 60
    while True:
        verdict, why = rp.gate(runs(sha), runs(up) if up and rp.release_only(paths) else [], paths)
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
    c.add_argument("--base", required=True)
    c.add_argument("--head", required=True)
    c.add_argument("--wait-minutes", type=float, default=30)
    g = sub.add_parser("gate")
    g.add_argument("--sha", required=True)
    g.add_argument("--wait-minutes", type=float, default=60)
    a = ap.parse_args(argv)
    if a.cmd == "classify":
        try:
            classify(full_sha(a.base), full_sha(a.head), a.wait_minutes)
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
