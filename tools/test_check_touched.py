"""tools/check_touched.py picks the tests of a change; tools/ci/part.py splits a long file without losing a test."""

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "tools" / "ci"))
import check_touched as c  # noqa: E402
import part as p  # noqa: E402

TESTS = {
    "src/app/test_fc_link.py": "import fc_link\n",
    "src/app/test_home_header_qml.py": "load('HomePanel.qml')\n",
    "src/app/test_other.py": "import fc_link_more\n",
    "tools/test_release_gate.py": "import release_gate\n",
}


def test_the_tests_that_name_the_changed_file_are_chosen():
    assert c.select(["src/app/fc_link.py"], TESTS)[0] == ["src/app/test_fc_link.py"]
    assert c.select(["src/app/HomePanel.qml"], TESTS)[0] == ["src/app/test_home_header_qml.py"]
    assert c.select(["tools/release_gate.py", "docs/a.md"], TESTS)[0] == ["tools/test_release_gate.py"]
    assert c.select(["src/app/test_other.py"], TESTS)[0] == ["src/app/test_other.py"], "a changed test runs itself"
    assert c.select(["src/app/test_gone.py"], TESTS)[0] == [], "a deleted test does not"


def test_a_module_everybody_names_brings_its_own_tests_and_says_so():
    many = {f"src/app/test_x{i}.py": "import backend" for i in range(c.COMMON + 1)}
    many["src/app/test_backend_start.py"] = "import backend"
    chosen, notes = c.select(["src/app/backend.py"], many)
    assert chosen == ["src/app/test_backend_start.py"]
    assert "the rest in CI" in notes[0]


def test_every_chosen_test_runs_exactly_once():
    tests = ["src/app/test_camera_agent.py", *TESTS, "src/test_launcher.py"]
    planned = [t for _where, files, _part in c.jobs(tests, "windows", False) for t in files]
    assert sorted(planned) == sorted(tests)
    split = [(files, part) for _w, files, part in c.jobs(tests, "linux", True) if part]
    total = int(split[0][1].split("/")[1])
    assert [part for _f, part in split] == [f"{i}/{total}" for i in range(1, total + 1)]
    assert all(files == ["src/app/test_camera_agent.py"] for files, _part in split)


@pytest.mark.parametrize("total", [1, 3, 7])
def test_the_parts_of_a_file_are_the_whole_file(total):
    items = list(range(20))
    kept = [x for i in range(1, total + 1) for x in p.part(items, f"{i}/{total}")[0]]
    assert sorted(kept) == items
    assert p.part(items, "") == (items, [])
    with pytest.raises(ValueError):
        p.part(items, "4/3")


def test_the_cloud_and_the_hook_have_tests_too():
    every = c.all_tests()
    assert "tools/test_meet_worker.py" in c.select(["tools/meet_worker/group.js"], every)[0]
    assert "tools/test_session_start_hook.py" in c.select([".claude/hooks/session_start.py"], every)[0]


def test_the_real_agents_tests_are_known_and_a_skip_there_is_a_failure():
    assert "-p no_skip" in (ROOT / "tools/check_touched.py").read_text(encoding="utf-8")
    text = (ROOT / "src/app/test_camera_agent.py").read_text(encoding="utf-8")
    assert c.NEEDS_AGENT.search(text), "the fixture that builds the agent was renamed"


def test_the_tests_that_measure_time_run_after_the_others_and_none_is_lost():
    chosen = ["src/app/test_fc_link.py", *c.ALONE_AFTER, "tools/test_release_gate.py"]
    beside, after = c.apart(chosen)
    assert after == list(c.ALONE_AFTER) and sorted(beside + after) == sorted(chosen)
    assert all((ROOT / t).is_file() for t in c.ALONE_AFTER), "a renamed file would run beside the others again"
