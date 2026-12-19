"""CI shards (tools/ci/ci_pytest.py): together they run every test exactly once; reruns of flaky tests are reported."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

CI = Path(__file__).resolve().parent / "ci"
sys.path.insert(0, str(CI))
import ci_pytest  # noqa: E402


def test_every_file_goes_to_exactly_one_shard_and_the_long_ones_spread():
    seconds = {"a": 100, "b": 90, "c": 10, "d": 10, "e": 5}
    files = list(seconds) + ["new_1", "new_2"]
    owner = ci_pytest.plan(files, 3, seconds)
    assert sorted(owner) == sorted(files)
    assert set(owner.values()) <= {1, 2, 3}
    assert owner["a"] != owner["b"], "the two long files never wait for each other"
    assert ci_pytest.plan(reversed(files), 3, seconds) == owner, "the same split in every shard, whatever the order"


def test_shard_spec():
    assert ci_pytest.parse_shard("") is None and ci_pytest.parse_shard(None) is None
    assert ci_pytest.parse_shard("2/3") == (2, 3)
    for bad in ("0/3", "4/3", "x", "1-3", "1/"):
        with pytest.raises(ValueError):
            ci_pytest.parse_shard(bad)


def test_the_recorded_table_has_both_platforms():
    data = json.loads(ci_pytest.DURATIONS.read_text(encoding="utf-8"))
    for key in ("linux", "windows"):
        assert data[key] and all(name.startswith(("src/app/", "tools/")) for name in data[key])


def _run(folder, shard=None, extra=(), env_extra=None):
    env = {k: v for k, v in os.environ.items() if not k.startswith("UH_")}  # never the CI run's own shard or logs
    env.update(PYTHONPATH=str(CI), **(env_extra or {}))
    if shard:
        env["UH_SHARD"] = shard
    out = subprocess.run(
        [sys.executable, "-m", "pytest", "-p", "ci_pytest", "-p", "no:cacheprovider", "-q", "-rA", *extra, "."],
        cwd=folder,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    return out.returncode, sorted(line.split()[1] for line in out.stdout.splitlines() if line.startswith("PASSED "))


def test_the_shards_together_run_what_one_run_runs(tmp_path):
    for i in range(7):
        (tmp_path / f"test_m{i}.py").write_text("".join(f"def test_{i}_{k}(): pass\n" for k in range(i + 1)))
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "test_deep.py").write_text("def test_deep(): pass\n")
    code, everything = _run(tmp_path)
    assert code == 0 and len(everything) == 29
    parts = [_run(tmp_path, f"{i}/3")[1] for i in (1, 2, 3)]
    assert all(parts), "no shard is empty here"
    assert sorted(sum(parts, [])) == everything, "each test once, none lost"


def test_a_flaky_test_is_rerun_once_and_reported(tmp_path):
    pytest.importorskip("pytest_rerunfailures")
    (tmp_path / "test_f.py").write_text(
        "import pathlib, pytest\n"
        "@pytest.mark.flaky(reruns=1)\n"
        "def test_flaky():\n"
        "    p = pathlib.Path('once')\n"
        "    if not p.exists():\n"
        "        p.write_text('x')\n"
        "        raise AssertionError('first time')\n"
        "def test_plain_fails():\n"
        "    raise AssertionError('a real failure is never rerun')\n"
    )
    log = tmp_path / "reruns.txt"
    code, passed = _run(tmp_path, env_extra={"UH_RERUN_LOG": str(log)})
    assert code == 1, "the unmarked failure still fails"
    assert passed == ["test_f.py::test_flaky"]
    assert log.read_text().split() == ["test_f.py::test_flaky"]


def test_no_skip_turns_a_skip_into_a_failure_but_not_an_xfail(tmp_path):
    (tmp_path / "test_s.py").write_text(
        "import pytest\n"
        "def test_ok():\n    pass\n"
        "@pytest.mark.skipif(True, reason='no root here')\n"
        "def test_skipped():\n    pass\n"
        "@pytest.mark.xfail(reason='known')\n"
        "def test_xfail():\n    raise AssertionError\n"
    )
    done = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-p", "no_skip", str(tmp_path)],
        cwd=tmp_path,
        env={**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parent / "ci")},
        capture_output=True,
        text=True,
    )
    assert done.returncode == 1, done.stdout
    assert "1 error" in done.stdout and "1 passed" in done.stdout and "1 xfailed" in done.stdout, done.stdout
    assert "no root here" in done.stdout
