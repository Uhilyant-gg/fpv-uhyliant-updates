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
    assert "needs: [verified-source, source-checks, windows, deploy-cloud]" in found["sign-publish"]


def test_the_release_deploys_the_cloud_before_the_stations_and_never_without_its_key():
    found = jobs(OTA)
    assert "needs: [verified-source, cloud-token]" in found["windows"]
    token = found["cloud-token"]
    assert "::error" in token and "exit 1" in token, "a missing key fails loudly, never skips"
    deploy = found["deploy-cloud"]
    assert "wrangler@4 deploy" in deploy and "working-directory: tools/meet_worker" in deploy
    assert "secrets.CLOUDFLARE_API_TOKEN" in deploy and "secrets.CLOUDFLARE_ACCOUNT_ID" in deploy
    assert "test_account_worker.mjs" in deploy


def test_a_skipped_network_bench_fails_the_job():
    """virtual-camera-net / -e2e: every bench pytest line loads tools/ci/no_skip.py, so a missing root/WireGuard/netns is
    a red job, not a quiet green one (the benches skip themselves when their environment is missing)."""
    found = jobs(VERIFY)
    for job, files in (
        ("virtual-camera-net", ("test_hub_probe.py", "test_relay_nat.py", "test_net_move.py", "test_net_priority.py")),
        ("virtual-camera-e2e", ("test_e2e.py",)),
    ):
        lines = found[job].splitlines()
        for name in files:
            line = next(x for x in lines if name in x and "pytest" in x)
            assert "-p no_skip" in line, (job, name)
        for env_line in (x for x in lines if "-p no_skip" in x):
            assert "tools/ci" in env_line or "PYTHONPATH" in found[job], env_line


def test_launcher_and_updater_tests_run_on_linux_and_windows():
    """The tests directly in src/ (launcher, rollback, updater hand-off, start ack ...) are not under src/app or tools/,
    so each job has its own step; Linux, the Windows full suite and the release's Windows source-checks all run them."""
    for name, block in (
        ("linux-tests", jobs(VERIFY)["linux-tests"]),
        ("windows-full-suite", jobs(VERIFY)["windows-full-suite"]),
        ("source-checks", jobs(OTA)["source-checks"]),
    ):
        assert "--ignore=app --ignore=agent --ignore=release-tools" in block, name


def test_the_release_runs_only_from_main():
    assert "on_main(sha)" in (ROOT / "tools/release_gate.py").read_text(encoding="utf-8")
    assert "release_gate.py gate" in jobs(OTA)["verified-source"]


def test_other_drones_run_on_every_change_and_all_of_them_on_main():
    """Owner plan 2026-12-17 (universality): every change passes at least one other drone than the bench one."""
    found = jobs(VERIFY)
    drones_job = found["virtual-camera-drones"]
    assert "fromJSON(needs.changes.outputs.drones)" in drones_job and "--drone" in drones_job
    assert "fail-fast: false" in drones_job and "test_drone_e2e.py" in drones_job and "-p no_skip" in drones_job
    assert "drones.pick_for_pr(pr)" in found["changes"] and "drones.OTHER" in found["changes"]
