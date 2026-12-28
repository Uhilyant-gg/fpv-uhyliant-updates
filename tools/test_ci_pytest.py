"""CI shards (tools/ci/ci_pytest.py): together they run every test exactly once; reruns of flaky tests are reported."""

import json
import os
import shutil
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


def test_a_shard_with_steps_of_its_own_gets_fewer_files():
    seconds = {f"f{i}": 10 for i in range(12)}
    owner = ci_pytest.plan(seconds, 3, seconds, own=[60, 0, 0])
    loads = [sum(owner[f] == i for f in owner) * 10 for i in (1, 2, 3)]
    assert loads == [0, 60, 60] and sorted(owner) == sorted(seconds)


def test_the_seconds_of_the_shards_own_steps():
    assert ci_pytest.parse_own("", 3) == ci_pytest.parse_own(None, 3) == [0, 0, 0]
    assert ci_pytest.parse_own("270,0,0", 3) == [270, 0, 0]
    for bad in ("270", "270,0", "1,2,3,4", "x,0,0", "-1,0,0", "nan,0,0", "270;0;0"):
        with pytest.raises(ValueError):
            ci_pytest.parse_own(bad, 3)


def test_several_runs_measured_a_file_the_median_counts(tmp_path):
    runs = []
    for i, seconds in enumerate(({"src/app/a": 10, "tools/b": 1}, {"src/app/a": 90}, {"src/app/a": 12})):
        runs.append(tmp_path / f"{i}.json")
        runs[-1].write_text(json.dumps(seconds))
    target = tmp_path / "table.json"
    target.write_text(json.dumps({"windows": {"src/app/a": 7}, "linux": {"src/app/gone": 5}}))
    assert ci_pytest.merge("linux", runs, target) == {"src/app/a": 12, "tools/b": 1}
    assert json.loads(target.read_text())["windows"] == {"src/app/a": 7}, "the other platform stays"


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
    env.update({"PYTHONPATH": str(CI), **(env_extra or {})})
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


def test_two_folders_of_one_job_share_one_plan(tmp_path):
    """src/app and tools run one after the other: what the first gave a shard counts for the second."""
    (tmp_path / "tools" / "ci").mkdir(parents=True)
    shutil.copy(CI / "ci_pytest.py", tmp_path / "tools" / "ci")
    long, short = {"src/app/test_long.py": 100, "src/app/test_gone.py": 500}, {}
    for name, count, folder in (("a", 4, "src/app"), ("t", 8, "tools")):
        (tmp_path / folder).mkdir(parents=True, exist_ok=True)
        for i in range(count):
            short[f"{folder}/test_{name}{i}.py"] = 10
    for name in [*short, "src/app/test_long.py"]:
        (tmp_path / name).write_text("def test_it(): pass\n")
    table = {key: {**long, **short} for key in ("linux", "windows")}
    (tmp_path / "tools" / "ci" / "test_durations.json").write_text(json.dumps(table))
    env = {"PYTHONPATH": str(tmp_path / "tools" / "ci"), "UH_SHARD_OWN_S": "20,0,0"}
    ran = {}
    for i in (1, 2, 3):
        for folder in ("src/app", "tools"):
            code, passed = _run(tmp_path / folder, f"{i}/3", env_extra=env)
            assert code == 0, "a folder without files for this shard is no error"
            ran.setdefault(i, []).extend(f"{folder}/{x.split('::')[0]}" for x in passed)
    assert sorted(sum(ran.values(), [])) == sorted([*short, "src/app/test_long.py"]), "each once, none lost"
    # A file that is gone from the disk (500 s) takes nobody's place; the long one stays alone, shard 1's own steps count.
    assert ran[2] == ["src/app/test_long.py"]
    assert (len(ran[1]), len(ran[3])) == (5, 7), ran


def test_a_shard_without_files_is_green_and_a_folder_without_tests_is_red(tmp_path):
    (tmp_path / "test_one.py").write_text("def test_it(): pass\n")
    runs = [_run(tmp_path, f"{i}/3") for i in (1, 2, 3)]
    assert [code for code, _ in runs] == [0, 0, 0] and [len(passed) for _, passed in runs].count(1) == 1
    (tmp_path / "test_one.py").unlink()
    assert _run(tmp_path, "1/3")[0] == 5, "nothing collected at all: an error, never a quiet green"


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
