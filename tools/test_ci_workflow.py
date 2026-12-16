"""verify.yml keeps its promises: one «verify» status over every job, the light job only on the release path, the chaos
halves together run every scenario once, the shards cover everything (tools/ci/ci_pytest.py)."""

import re
from pathlib import Path

import release_policy as rp
from virtual_camera import chaos

ROOT = Path(__file__).resolve().parents[1]
VERIFY = (ROOT / ".github/workflows/verify.yml").read_text(encoding="utf-8")
OTA = (ROOT / ".github/workflows/automated-ota.yml").read_text(encoding="utf-8")


def jobs(text):
    """{job id: its block} of a workflow (two-space job ids under «jobs:»)."""
    body = text.split("\njobs:\n", 1)[1]
    parts = re.split(r"^  ([A-Za-z0-9_-]+):\n", body, flags=re.M)
    return dict(zip(parts[1::2], parts[2::2]))


def test_the_one_status_is_verify_and_it_waits_for_every_job():
    found = jobs(VERIFY)
    assert "verify" in found, "branch protection and the release gate read the status «verify»"
    needs = re.search(r"needs: \[([^\]]+)\]", found["verify"]).group(1)
    assert {n.strip() for n in needs.split(",")} == set(found) - {"verify"}
    assert "if: ${{ always() }}" in found["verify"], "a failed job must make «verify» red, not skipped"


def test_the_light_job_runs_only_on_the_release_path_and_the_rest_only_off_it():
    found = jobs(VERIFY)
    assert f"name: {rp.LIGHT_JOB}" in found["release-light"]
    assert "needs.changes.outputs.light == 'true'" in found["release-light"]
    for name, block in found.items():
        if name in ("changes", "release-light", "verify"):
            continue
        assert "needs: changes" in block and "needs.changes.outputs.light != 'true'" in block, name
    light = found["release-light"]
    for check in ("ruff check", "check_release_pin.py", "build_agent.py", "project_doctor.py", "test_release_gate.py"):
        assert check in light, check
    for test in ("test_whats_new_qml.py", "test_own_firmware.py", "test_updater_engine.py"):
        assert test in light, test


def test_the_chaos_halves_run_every_scenario_exactly_once():
    halves = re.findall(r"^\s+only: (.+)$", jobs(VERIFY)["virtual-camera-chaos"], flags=re.M)
    keys = [key for half in halves for key in half.split()]
    assert len(halves) == 2
    assert sorted(keys) == sorted(key for key, _title, _run in chaos.PLAN), "a new scenario needs a half"


def test_the_long_suites_are_sharded_and_say_their_reruns():
    found = jobs(VERIFY)
    for name in ("linux-tests", "windows-full-suite"):
        block = found[name]
        assert "shard: [1, 2, 3]" in block and "-p ci_pytest" in block and "rerun_summary.py" in block, name
    assert "pull_request" in found["windows-full-suite"], "not on PRs, as before"
    assert "--reruns" not in VERIFY and "--reruns" not in OTA, "a retry only for tests marked flaky, never for all"


def test_the_release_waits_for_e13_and_shards_its_own_tests():
    found = jobs(OTA)
    assert "tools/release_gate.py gate" in found["verified-source"]
    assert "shard: [1, 2, 3]" in found["source-checks"] and "-p ci_pytest" in found["source-checks"]
    assert "needs: [verified-source, source-checks, windows]" in found["sign-publish"]
