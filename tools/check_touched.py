"""One command before every push (owner, 2026-12-25): formats the code and runs the tests of what this branch changed.

    python tools/check_touched.py            # against origin/main, unsaved changes included
    python tools/check_touched.py --list     # only says which tests it would run

* ``ruff format`` and ``ruff check`` of src and tools, as CI does.
* The tests that changed, and those that name a changed module, screen or script. Several processes side by side;
  the files of ``ALONE_AFTER`` (they measure time) after the others, one at a time.
* The camera agent changed (src/agent): all the tests of the real agent run in this PC's Linux (WSL), because Windows skips
  them; any other change: those of them that were chosen. A skipped one counts as failed there. The files are copied into Linux first: over /mnt/c they take minutes.
  Every process has a network and a /tmp of its own there: the agent's tests share fixed ports and /tmp/uh_* files.
The full suite stays with CI.
"""

from __future__ import annotations

import argparse
import importlib.util
import io
import os
import re
import subprocess
import sys
import tarfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools" / "ci"))
import ci_pytest  # noqa: E402 - the recorded seconds of every test file

DISTRO = os.environ.get("UH_WSL", "Ubuntu-26.04")
TEST_DIRS = ("src/app", "tools", "src")  # the folder pytest runs in, longest first where they nest
PARTS = max(2, min(6, (os.cpu_count() or 4) // 2))  # half of the PC: the owner works on it too
PIECE_S = 20.0  # a file longer than two of these is split into such parts (Linux: tools/ci/part.py)
LIMIT_S = 600
LIBRARIES = "uh-libraries"  # what this Linux lacks, beside the copied code
OLD = "find /tmp -maxdepth 1 -name 'uh-check-*' -mmin +60 -exec rm -rf {} +"  # of a run that was stopped by force
# A network, processes, /tmp and a clock of its own, no administrator rights needed. The clock: this Linux starts when it is
# asked for, and tests that move a time a minute back fail on one that is a minute old.
ALONE = (
    "unshare --user --map-root-user --net --mount --pid --fork --mount-proc --time --monotonic 86400 --boottime 86400"
)
OWN_TESTS = {"tools/meet_worker/": "tools/test_meet_worker.py"}  # a folder whose test names no file of it
NEEDS_AGENT = re.compile(r"\bagent_cc\b")
# Tests that measure the tracker's own time: beside the other packs they measure the PC (3 ms alone, 6-8 ms beside
# five packs, the process's own time too). They run when the others are done, one file at a time.
ALONE_AFTER = ("src/app/test_zone_tracker.py",)
COMMON = 40  # a module named by more test files than this is everybody's: only its own tests here, the rest in CI


def git(*args) -> str:
    return subprocess.run(["git", *args], cwd=ROOT, check=True, capture_output=True, encoding="utf-8").stdout


def changed(base: str) -> list[str]:
    paths = git("-c", "core.quotepath=off", "diff", "--name-only", "--no-renames", f"{base}...HEAD").splitlines()
    paths += git("-c", "core.quotepath=off", "diff", "--name-only", "--no-renames", "HEAD").splitlines()
    paths += git("-c", "core.quotepath=off", "ls-files", "--others", "--exclude-standard").splitlines()
    return sorted(set(paths))


def is_test(path: str) -> bool:
    name = path.rsplit("/", 1)[-1]
    return path.startswith(("src/", "tools/")) and name.startswith("test_") and name.endswith(".py")


def all_tests() -> dict[str, str]:
    paths = git("ls-files", "--cached", "--others", "--exclude-standard", "src", "tools").splitlines()
    return {
        p: (ROOT / p).read_text(encoding="utf-8", errors="replace")
        for p in paths
        if is_test(p) and (ROOT / p).is_file()
    }


def named(path: str) -> re.Pattern:
    """How a test names this file: a module imported, patched or read; a screen, a script or a data file by its full name."""
    name = path.rsplit("/", 1)[-1]
    full = rf"(?<![\w.-]){re.escape(name)}(?![\w-])"
    if not name.endswith(".py"):
        return re.compile(full)
    stem = re.escape(name.removesuffix(".py"))
    return re.compile(rf"{full}|^\s*(?:from\s+{stem}\b|import\s[^\n]*\b{stem}\b)|[\"']{stem}[\"'.]", re.M)


def select(paths: list[str], tests: dict[str, str]) -> tuple[list[str], list[str]]:
    """(the test files to run, notes for the person)."""
    chosen, notes = {p for p in paths if p in tests}, []
    for path in paths:
        if is_test(path) or not path.startswith(("src/", "tools/", ".github/", ".claude/")):
            continue
        name = named(path)
        found = {t for t, text in tests.items() if name.search(text)}
        found |= {t for place, t in OWN_TESTS.items() if path.startswith(place) and t in tests}
        if len(found) > COMMON:
            stem = path.rsplit("/", 1)[-1].rsplit(".", 1)[0].lower()
            own = {t for t in found if t.rsplit("/", 1)[-1].startswith(f"test_{stem}")}
            notes.append(f"{path}: {len(found)} test files name it, {len(own)} of its own run here, the rest in CI")
            found = own
        chosen |= found
    return sorted(chosen), notes


def folder(test: str) -> str:
    return next(d for d in TEST_DIRS if test.startswith(d + "/"))


def jobs(tests: list[str], platform: str, split: bool) -> list[tuple[str, list[str], str]]:
    """[(folder, its files, UH_PART)]: long files alone (split where it may be), the others packed by their seconds."""
    seconds = ci_pytest.load_table(key=platform)
    out = []
    for where in TEST_DIRS:
        mine = [t for t in tests if folder(t) == where]
        for test in [t for t in mine if split and seconds.get(t, 1.0) > 2 * PIECE_S]:
            parts = int(seconds[test] // PIECE_S) + 1
            out += [(where, [test], f"{i}/{parts}") for i in range(1, parts + 1)]
            mine.remove(test)
        packs = min(PARTS, max(1, round(sum(seconds.get(t, 1.0) for t in mine) / 20)))
        owner = ci_pytest.plan(mine, packs, seconds)
        out += [(where, [t for t in mine if owner[t] == i], "") for i in range(1, packs + 1) if i in owner.values()]
    return out


def apart(tests: list[str]) -> tuple[list[str], list[str]]:
    """(the tests that run side by side, those of ALONE_AFTER among them)."""
    return [t for t in tests if t not in ALONE_AFTER], [t for t in tests if t in ALONE_AFTER]


def windows(job) -> tuple[int, str]:
    where, files, _part = job
    names = [str(Path(t).relative_to(where)) for t in files]
    out = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", *names],
        cwd=ROOT / where,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        timeout=LIMIT_S,
    )
    return out.returncode, out.stdout.decode("utf-8", "replace")


def wsl(script: str, data: bytes = b"") -> tuple[int, str]:
    """A bash script in Linux. ``data`` goes to its standard input, so the script itself travels in the command."""
    command = ["wsl.exe", "-d", DISTRO, "-e", "bash", "-c", script]  # -e: no second shell in between
    out = subprocess.run(command, input=data, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=LIMIT_S)
    return out.returncode, out.stdout.decode("utf-8", "replace").replace("\0", "")


def mavlink_files() -> list[tuple[Path, str]]:
    """pymavlink as it is installed here (plain Python): this Linux has every other library, and nothing is downloaded."""
    spec = importlib.util.find_spec("pymavlink")
    if spec is None or not spec.submodule_search_locations:
        return []
    home = Path(next(iter(spec.submodule_search_locations)))
    found = [*home.glob("*.py"), *home.glob("generator/*.py"), *home.glob("dialects/*.py")]
    found += [home / "dialects" / v / f"{n}.py" for v in ("v10", "v20") for n in ("__init__", "all", "ardupilotmega")]
    return [(f, f"{LIBRARIES}/pymavlink/{f.relative_to(home).as_posix()}") for f in found if f.is_file()]


def copy_to_linux(target: str) -> None:
    box = io.BytesIO()
    paths = git("ls-files", "--cached", "--others", "--exclude-standard", "src", "tools", "VERSION.json").splitlines()
    with tarfile.open(fileobj=box, mode="w") as tar:
        for path in paths:
            if not path.startswith("tools/assets/") and (ROOT / path).is_file():
                tar.add(ROOT / path, arcname=path)
        for path, name in mavlink_files():
            tar.add(path, arcname=name)
    code, text = wsl(f"{OLD}; rm -rf {target} && mkdir -p {target} && tar -xf - -C {target}", box.getvalue())
    if code:
        raise RuntimeError(f"the files did not get into Linux: {text[-300:]}")


def linux(job, target: str) -> tuple[int, str]:
    where, files, part = job
    names = " ".join(t.removeprefix(where + "/") for t in files)
    inside = (
        f"ip link set lo up && mount --bind {target} /mnt && mount -t tmpfs tmpfs /tmp && cd /mnt/{where} && "
        f"QT_QPA_PLATFORM=offscreen PYTHONPATH=/mnt/tools/ci:/mnt/{LIBRARIES} UH_PART={part} "
        f"python3 -m pytest -q -p no:cacheprovider -p part -p no_skip {names}"
    )
    return wsl(f"{ALONE} bash -c '{inside}'")


def run(title: str, todo, one) -> bool:
    good, start = True, time.monotonic()
    with ThreadPoolExecutor(PARTS) as pool:
        for job, (code, text) in zip(todo, pool.map(one, todo)):
            last = (text.strip().splitlines() or ["no output"])[-1]
            print(
                f"{'ok ' if not code else 'BAD'} {title} {' '.join(Path(t).name for t in job[1])[:90]} {job[2]}: {last}"
            )
            if code:
                good = False
                print(text[-6000:])
    print(f"{title}: {time.monotonic() - start:.0f} s")
    return good


def ruff() -> bool:
    good = subprocess.run(["ruff", "format", "src", "tools"], cwd=ROOT).returncode == 0
    return subprocess.run(["ruff", "check", "src", "tools"], cwd=ROOT).returncode == 0 and good


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base", default="origin/main")
    ap.add_argument("--list", action="store_true")
    a = ap.parse_args()
    paths, tests = changed(a.base), all_tests()
    chosen, notes = select(paths, tests)
    real = sorted(t for t, text in tests.items() if NEEDS_AGENT.search(text) and t.startswith("src/app/"))
    agent = real if any(p.startswith("src/agent/") for p in paths) else [t for t in real if t in chosen]
    print(
        f"{len(paths)} changed files, {len(chosen)} test files"
        + (f", {len(agent)} with the real agent" if agent else "")
    )
    print("\n".join(notes))
    if a.list:
        print("\n".join(chosen + [f"(Linux) {t}" for t in agent]))
        return 0
    good = ruff()
    key = ci_pytest.platform_key()
    beside, after = apart(chosen)
    good = run("tests", jobs(beside, key, False), windows) and good
    for test in after:
        good = run("tests (alone)", [(folder(test), [test], "")], windows) and good
    if agent and os.name == "nt":
        target = f"/tmp/uh-check-{os.getpid()}"
        try:
            copy_to_linux(target)
            good = run("agent (Linux)", jobs(agent, "linux", True), lambda job: linux(job, target)) and good
        except (OSError, RuntimeError, subprocess.SubprocessError) as error:
            good = False
            print(f"BAD the real agent's tests did NOT run ({error}): CI will be the first to run them")
        finally:
            try:
                wsl(f"rm -rf {target}")
            except (OSError, subprocess.SubprocessError):
                pass
    print("ALL GOOD" if good else "NOT GOOD")
    return 0 if good else 1


if __name__ == "__main__":
    sys.exit(main())
