"""CI-only pytest plugin: parallel shards by test file, and every rerun of a flaky test said out loud.

Loaded by the workflows only (``PYTHONPATH=<repo>/tools/ci python -m pytest -p ci_pytest ...``); a local run is untouched.

* ``UH_SHARD=i/N`` keeps the test files of shard ``i`` of ``N``. Every shard collects the same tests (pytest's own
  collection, so nothing new is ever missed), splits the FILES longest first over N bins by the seconds recorded in
  ``test_durations.json`` beside this file (this platform's table; a new file counts ``DEFAULT_S``) and runs its own bin. Each file
  lands in exactly one shard: the shards together run every test the unsharded run would.
  The split is made over ALL files of the table, whichever folder this run is about: src/app and tools run one after the
  other in the same job, and split apart each looked even while their sums were not.
* ``UH_SHARD_OWN_S=236,0,0``: the seconds every shard spends beside its tests (one number a shard, the same text in all of
  them): a shard with steps of its own gets fewer files.
* ``UH_RERUN_LOG=path``: a test marked ``@pytest.mark.flaky(reruns=1)`` (pytest-rerunfailures) that failed once and was
  run again is written there, one line each; the workflow puts the lines into the job summary and a warning, so a
  rerun never passes unseen. Nothing is rerun without the marker (no global ``--reruns``).
* ``UH_DURATIONS_OUT=path``: the seconds each file took (setup + call + teardown), to refresh the table:
  ``python tools/ci/ci_pytest.py merge linux|windows out1.json out2.json ...`` (several runs at once: the median).
"""

from __future__ import annotations

import json
import math
import os
import statistics
import sys
from collections import defaultdict
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
DURATIONS = Path(__file__).with_name("test_durations.json")
DEFAULT_S = 1.0


def platform_key() -> str:
    return "windows" if sys.platform.startswith("win") else "linux"


def parse_shard(text: str | None):
    """``"2/3"`` -> (2, 3); empty -> None; anything else is an error (a typo must not run nothing or everything)."""
    if not text:
        return None
    try:
        index, total = (int(x) for x in text.split("/"))
    except ValueError:
        raise ValueError(f"UH_SHARD must look like 2/3, not {text!r}") from None
    if not 1 <= index <= total:
        raise ValueError(f"UH_SHARD {text!r}: the shard must be 1..{total}")
    return index, total


def parse_own(text: str | None, shards: int) -> list[float]:
    """``"236,0,0"`` -> what each shard is loaded with before the first file; empty -> nothing. A wrong text is an error."""
    if not text:
        return [0.0] * shards
    try:
        own = [float(x) for x in text.split(",")]
    except ValueError:
        own = []
    if len(own) != shards or not all(math.isfinite(x) and x >= 0 for x in own):
        raise ValueError(f"UH_SHARD_OWN_S must be {shards} numbers of seconds like 236,0,0, not {text!r}")
    return own


def plan(files, shards: int, seconds: dict, own=None) -> dict:
    """{file: shard 1..N}: longest file first into the least loaded shard (ties by name, so every shard agrees). ``own``:
    what the shards are loaded with already."""
    loads = list(own or [0.0] * shards)
    owner = {}
    for name in sorted(set(files), key=lambda f: (-seconds.get(f, DEFAULT_S), f)):
        i = min(range(shards), key=lambda k: (loads[k], k))
        loads[i] += seconds.get(name, DEFAULT_S)
        owner[name] = i + 1
    return owner


def load_table(path: Path = DURATIONS, key: str | None = None) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8")).get(key or platform_key(), {})
    except (OSError, ValueError):
        return {}


def _file_of(item) -> str:
    path = Path(str(getattr(item, "path", None) or item.fspath)).resolve()
    try:
        return path.relative_to(ROOT).as_posix()
    except ValueError:
        return path.as_posix()


def pytest_collection_modifyitems(config, items):
    spec = parse_shard(os.environ.get("UH_SHARD"))
    if not spec:
        return
    index, total = spec
    table = load_table()
    # The table's files too: this run may be about one folder, the job runs the other one as well. A file that is gone
    # from the disk does not count.
    files = {_file_of(item) for item in items} | {name for name in table if (ROOT / name).is_file()}
    owner = plan(files, total, table, parse_own(os.environ.get("UH_SHARD_OWN_S"), total))
    keep, drop = [], []
    for item in items:
        (keep if owner[_file_of(item)] == index else drop).append(item)
    if drop:
        config.hook.pytest_deselected(items=drop)
    items[:] = keep
    mine = sorted({_file_of(item) for item in keep})
    config._uh_shard_files = mine  # noqa: SLF001 - our own note for the summary line
    config._uh_all_elsewhere = bool(drop) and not keep  # noqa: SLF001


_seconds: dict[str, float] = defaultdict(float)
_reruns: list[str] = []


def pytest_runtest_logreport(report):
    name = report.nodeid.split("::", 1)[0]
    _seconds[name] += getattr(report, "duration", 0.0) or 0.0
    if report.outcome == "rerun":
        _reruns.append(report.nodeid)


def pytest_terminal_summary(terminalreporter, config):
    files = getattr(config, "_uh_shard_files", None)
    if files is not None:
        terminalreporter.write_line(f"shard {os.environ.get('UH_SHARD')}: {len(files)} test files")
    if _reruns:
        terminalreporter.write_sep("!", f"{len(_reruns)} flaky test(s) failed once and passed on their one rerun")
        for nodeid in _reruns:
            terminalreporter.write_line(f"RERUN {nodeid}")


def pytest_sessionfinish(session, exitstatus):
    if exitstatus == pytest.ExitCode.NO_TESTS_COLLECTED and getattr(session.config, "_uh_all_elsewhere", False):
        session.exitstatus = (
            pytest.ExitCode.OK
        )  # this folder's files are all in the other shards; an empty folder stays red
    log = os.environ.get("UH_RERUN_LOG")
    if log and _reruns:
        with open(log, "a", encoding="utf-8") as out:
            for nodeid in _reruns:
                out.write(f"{os.environ.get('UH_SHARD_LABEL', '')} {nodeid}".strip() + "\n")
    out_path = os.environ.get("UH_DURATIONS_OUT")
    if out_path:
        base = Path(str(session.config.rootpath)).resolve()
        table = {}
        for name, value in _seconds.items():
            path = (base / name).resolve()
            try:
                key = path.relative_to(ROOT).as_posix()
            except ValueError:
                key = path.as_posix()
            table[key] = round(table.get(key, 0.0) + value, 2)
        old = {}
        try:
            old = json.loads(Path(out_path).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
        old.update(table)
        Path(out_path).write_text(json.dumps(old, indent=1, sort_keys=True), encoding="utf-8")


def merge(key: str, paths, target: Path = DURATIONS) -> dict:
    """The measured seconds of one platform's shards (UH_DURATIONS_OUT files) become that platform's table; a file that
    several runs measured gets the median, so one slow runner does not decide."""
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    seen = defaultdict(list)
    for path in paths:
        for name, value in json.loads(Path(path).read_text(encoding="utf-8")).items():
            seen[name].append(value)
    data[key] = {name: round(statistics.median(values), 2) for name, values in sorted(seen.items())}
    target.write_text(json.dumps(data, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    return data[key]


if __name__ == "__main__":
    if len(sys.argv) >= 4 and sys.argv[1] == "merge":
        merged = merge(sys.argv[2], sys.argv[3:])
        print(f"{sys.argv[2]}: {len(merged)} files, {sum(merged.values()):.0f} s")
    else:
        raise SystemExit(__doc__)
