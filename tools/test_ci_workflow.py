"""verify.yml keeps its promises: one «verify» status over every job, the light job only on the short path (release files
and notes), the parts of chaos and of the station's e2e together run everything once, the shards cover everything
(tools/ci/ci_pytest.py)."""

import re
import sys
from pathlib import Path

import pytest
import release_gate
import release_policy as rp

sys.path.insert(0, str(Path(__file__).resolve().parent / "ci"))
import pr_gate  # noqa: E402
from virtual_camera import chaos, e2e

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
    # A skipped required check counts as passed: only a draft's run (its name is never «verify») may be skipped.
    assert "    if: ${{ always() && !(cancelled() && github.event.pull_request.draft) }}\n" in found["verify"]


def test_the_light_job_runs_only_on_the_short_path_and_the_rest_only_off_it():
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


def steps(block):
    """The steps of a job, each as its text."""
    return re.split(r"^      - ", block.split("    steps:\n", 1)[1], flags=re.M)[1:]


def test_the_short_path_checks_everything_the_notes_and_the_release_files_could_break():
    light = steps(jobs(VERIFY)["release-light"])
    pin = next(s for s in light if "check_release_pin.py" in s and "build_agent.py" in s)
    assert "if: ${{ needs.changes.outputs.pin == 'true' }}" in pin, "between releases the agent is ahead of the pin"
    assert sum("if:" in s for s in light) == 1, "every other check runs for notes alone too"
    # What the full matrix says of any file at all, notes included.
    assert any("'*private*key*'" in s for s in light), "a key among the notes must stop here too"
    assert "pin: ${{ steps.classify.outputs.pin }}" in jobs(VERIFY)["changes"]


def test_the_full_matrix_runs_without_the_notes():
    """The short path stands on it: nothing that is tested reads the notes. Every job deletes them first, so a test
    that begins to need one fails in the full run of its own pull request, not unseen in a later short one."""
    for name, block in jobs(VERIFY).items():
        if name in ("changes", "release-light", "verify"):
            continue
        first = steps(block)
        assert "actions/checkout" in first[0], name
        gone = next(i for i, s in enumerate(first) if f"rm -rf {rp.NOTES_FOLDER.rstrip('/')} {rp.NOTES_FILE}" in s)
        assert "shell: bash" in first[gone] and "if:" not in first[gone], name
        # Only the search for private keys comes before: it must see the notes.
        between = first[1:gone]
        assert all("'*private*key*'" in s for s in between), (name, between)


def test_the_release_itself_always_checks_the_firmware_pin():
    """Whatever path verify.yml took: a version bump beside code runs the full matrix, which does not check the pin."""
    built = next(s for s in steps(jobs(OTA)["windows"]) if "check_release_pin.py" in s)
    assert "if:" not in built.split("run: |")[0] and "throw 'Camera firmware pin" in built


def test_the_package_is_built_without_the_notes():
    block = jobs(OTA)["windows"]
    assert "docs/" not in block and "docs\\" not in block and rp.NOTES_FILE not in block


def test_the_workflows_fetch_as_many_commits_as_the_gate_looks_at():
    for block in (jobs(VERIFY)["changes"], jobs(OTA)["verified-source"]):
        assert int(re.search(r"fetch-depth: (\d+)", block).group(1)) == release_gate.MAX_UNDER + 1


def test_the_chaos_parts_run_every_scenario_exactly_once():
    parts = re.findall(r"^\s+only: (.+)$", jobs(VERIFY)["virtual-camera-chaos"], flags=re.M)
    keys = [key for part in parts for key in part.split()]
    assert len(parts) == 3
    assert sorted(keys) == sorted(key for key, _title, _run in chaos.PLAN), "a new scenario needs a part"


def test_every_step_of_the_e2e_belongs_to_one_part():
    """A step in no part would never run in CI. What runs in both is only what both stand on."""
    written = [name for name in vars(e2e) if name.startswith("step_")]
    planned = [step.__name__ for _key, _part, step in e2e.PLAN]
    assert sorted(planned) == sorted(written), "a new step needs its line in e2e.PLAN, once"
    keys = [key for key, _part, _step in e2e.PLAN]
    assert len(set(keys)) == len(keys)
    assert {part for _key, part, _step in e2e.PLAN} == {*e2e.PARTS, e2e.BOTH}
    both = [key for key, part, _step in e2e.PLAN if part == e2e.BOTH]
    assert both == ["factory", "search", "bring-up", "video-address", "agent"], "a step twice is time lost"
    # And every check a step hands over to is called by somebody.
    source = (ROOT / "tools/virtual_camera/e2e.py").read_text(encoding="utf-8")
    for name in (n for n in vars(e2e) if n.startswith("run_")):
        assert len(re.findall(rf"\b{name}\(", source)) > 1, f"{name} is never called"


def test_a_part_that_does_not_exist_is_an_error_not_an_empty_run():
    with pytest.raises(ValueError):
        e2e.run("192.0.2.1", part="flihgt")


def test_the_e2e_parts_run_every_step_exactly_once():
    block = jobs(VERIFY)["virtual-camera-e2e"]
    parts = re.search(r"part: \[([^\]]+)\]", block).group(1).split(", ")
    assert sorted(parts) == sorted(e2e.PARTS), "a part without its job would never run"
    assert 'VCAM_PART: "${{ matrix.part }}"' in block and "fail-fast: false" in block
    # The job's other checks: each in one part, none in a part that does not exist.
    only = [re.search(r"if: \$\{\{ matrix\.part == '([^']+)' \}\}", s) for s in steps(block)]
    assert [m.group(1) in parts for m in only if m] == [True, True, True]
    for check in ("test_virtual_camera.py", "test_day/collect.py", "test_trial_camera.py"):
        assert sum(check in s for s in steps(block)) == 1, check


def same_plan_in_every_shard(block):
    own = re.findall(r"UH_SHARD_OWN_S:(.*)", block)
    assert len(own) == 1 and re.fullmatch(
        r" '\d+,\d+,\d+'", own[0]
    ), "plain numbers, the same in every shard, or files are lost"


def test_the_long_suites_are_sharded_and_say_their_reruns():
    found = jobs(VERIFY)
    for name in ("linux-tests", "windows-full-suite"):
        block = found[name]
        assert "shard: [1, 2, 3]" in block and "-p ci_pytest" in block and "rerun_summary.py" in block, name
        same_plan_in_every_shard(block)
    assert "pull_request" in found["windows-full-suite"], "not on PRs, as before"
    assert "--reruns" not in VERIFY and "--reruns" not in OTA, "a retry only for tests marked flaky, never for all"


def test_the_release_waits_for_e13_and_shards_its_own_tests():
    found = jobs(OTA)
    assert "tools/release_gate.py gate" in found["verified-source"]
    assert "shard: [1, 2, 3]" in found["source-checks"] and "-p ci_pytest" in found["source-checks"]
    same_plan_in_every_shard(found["source-checks"])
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
        ("virtual-camera-e2e", ("test_e2e.py", "test_trial_camera.py")),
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


# --- audit 2.1.48 part 7 ---------------------------------------------------------------------------------------------

CHANNEL = (ROOT / ".github/workflows/release-channel.yml").read_text(encoding="utf-8")


def inputs(text):
    """{input name: its line} of a workflow_dispatch form."""
    return dict(re.findall(r"^      (\w+): (\{.*\})$", text, flags=re.M))


def test_the_form_offers_no_channel_that_always_fails():
    options = re.search(r"options: \[([^\]]+)\]", inputs(OTA)["channel"]).group(1).split(", ")
    assert "stable" not in options and "test" in options


def test_the_version_and_the_notes_are_typed_every_time():
    for name in ("version", "notes"):
        line = inputs(OTA)[name]
        assert "required: true" in line and "default" not in line, name


def test_a_build_without_the_cloud_address_is_never_published():
    token = jobs(OTA)["cloud-token"]
    step = next(s for s in steps(token) if "MEET_URL" in s)
    assert "if: ${{ inputs.publish }}" in step and "vars.MEET_URL" in step and "exit 1" in step


def test_one_release_at_a_time_and_never_beside_a_channel_change():
    group = re.search(r"^concurrency:\n  group: (\S+)", CHANNEL, flags=re.M).group(1)
    assert f"concurrency: {{group: {group}, cancel-in-progress: false}}" in jobs(OTA)["sign-publish"]
    assert re.search(r"^concurrency:\n  group: release-pipeline\n  cancel-in-progress: false", OTA, flags=re.M)


def test_the_release_asks_the_releases_repository_before_it_builds_and_before_it_publishes():
    found = jobs(OTA)
    for name in ("windows", "sign-publish"):
        assert "release_channels.py release-check" in found[name], name
    publish = found["sign-publish"]
    assert publish.index("release-check") < publish.index("build_release.py") < publish.index("git tag -a")
    assert "--releases-repo" in publish
    assert "git diff --cached --quiet" in publish, "a second run has nothing to commit"
    assert "Tag already exists" not in OTA


def test_the_release_and_the_short_path_compare_the_pin_with_the_published_image():
    built = next(s for s in steps(jobs(OTA)["windows"]) if "check_release_pin.py" in s)
    assert "check_release_pin.py --published;" in built
    assert "check_release_pin.py --published\n" in jobs(VERIFY)["release-light"]
    assert "check_release_pin.py --published-only" in jobs(VERIFY)["linux-tests"]


def test_windows_tests_say_what_they_skipped_and_use_the_release_packages():
    lock = "pip install --require-hashes --no-deps -r src/requirements-windows.lock"
    windows = [b for b in [*jobs(VERIFY).values(), jobs(OTA)["source-checks"]] if "windows-latest" in b]
    assert len(windows) >= 3
    for block in windows:
        assert block.index(lock) < block.index("-r src/requirements-dev.txt")
        for line in (x for x in block.splitlines() if "-m pytest" in x):
            assert " -rsfE " in line, "what was skipped, and by name what failed: " + line


def test_no_stale_manifest_is_published_from_this_repository():
    assert not (ROOT / ".github/workflows/publish-manifests.yml").exists()
    assert not list((ROOT / "test").glob("release*.json"))
    assert (ROOT / "test/release-public-key.pem").is_file(), "the build copies it into the station"
    assert "verify_repository.py" not in VERIFY


def test_the_channel_workflow_can_be_tried_without_publishing():
    assert "type: boolean" in inputs(CHANNEL)["dry_run"] and "default: false" in inputs(CHANNEL)["dry_run"]
    run = CHANNEL.split("run: |", 1)[1]
    assert 'if [ "$DRY_RUN" = true ]' in run
    real = [line.strip() for line in run.splitlines() if "git push" in line and "--dry-run" not in line]
    assert real == ["git push origin HEAD:main"]
    assert run.index('if [ "$DRY_RUN" = true ]') < run.index("git push origin HEAD:main")
    assert "exit 0" in run[run.index('if [ "$DRY_RUN" = true ]') : run.index("git push origin HEAD:main")]


# --- owner 2026-12-25, «Аудит робочого процесу» ------------------------------------------------------------------------

FIRST_RUN = (ROOT / ".github/workflows/windows-first-run-acceptance.yml").read_text(encoding="utf-8")
RECOVERED = (ROOT / ".github/workflows/main-recovered.yml").read_text(encoding="utf-8")
READY = "types: [opened, synchronize, reopened, ready_for_review]"


def test_a_draft_runs_only_the_linux_tests_and_never_says_verify():
    """A draft's short run must not be the green «verify» that lets the same commit be merged once it is ready."""
    found = jobs(VERIFY)
    name = re.search(r"^    name: (.+)$", found["verify"], flags=re.M).group(1)
    assert name.startswith("${{ github.event.pull_request.draft && 'draft-check' || ")
    assert (
        "(github.event_name == 'pull_request' || github.ref == 'refs/heads/main') && 'verify' || 'branch-check'" in name
    )
    assert READY in VERIFY and READY in FIRST_RUN, "«Ready for review» starts the full run"
    assert "draft: ${{ github.event.pull_request.draft == true }}" in found["changes"]
    for name, block in found.items():
        if name in ("changes", "release-light", "linux-tests", "verify"):
            continue
        never_on_a_pr = "github.event_name != 'pull_request'" in block
        assert "needs.changes.outputs.draft != 'true'" in block or never_on_a_pr, name
    assert "outputs.draft" not in found["linux-tests"]
    assert "required['linux-tests'] = 'success'" in found["verify"]
    assert "if: ${{ !github.event.pull_request.draft }}" in jobs(FIRST_RUN)["packaged-first-run"]


def test_the_review_is_asked_first_and_main_last():
    found = jobs(VERIFY)
    first, last = steps(found["changes"]), steps(found["verify"])
    review = next(i for i, s in enumerate(first) if "pr_gate.py review" in s)
    assert review < next(i for i, s in enumerate(first) if "release_gate.py classify" in s)
    assert "pr_gate.py main" in last[-1] and f"name: {pr_gate.MAIN_STEP}\n" in last[-1]
    assert "pr_gate.py package" in last[-2]
    for step in (first[review], last[-2], last[-1]):
        assert "github.event_name == 'pull_request' && !github.event.pull_request.draft" in step
    for name in ("changes", "verify"):
        assert "permissions: {contents: read, actions: read, pull-requests: read}" in found[name], name


def test_the_package_check_knows_every_file_it_builds_from():
    """Red on main for a file outside its list would stay red after the repair and hold every merge."""
    body = FIRST_RUN.split("\njobs:\n", 1)[1]
    used = {m.replace("\\", "/") for m in re.findall(r"tools[\\/][\w.-]+\.(?:py|ps1|txt)", body)}
    assert len(used) >= 6
    for path in used | {"src/agent/**"}:
        assert FIRST_RUN.count(f"- '{path}'") == 2, path


def test_green_main_lets_the_waiting_ones_go():
    name = re.search(r"^name: (.+)$", VERIFY, flags=re.M).group(1)
    package = re.search(r"^name: (.+)$", FIRST_RUN, flags=re.M).group(1)
    assert f"workflows: [{name}, {package}]" in RECOVERED and "branches: [main]" in RECOVERED
    assert "pr_gate.py rerun-waiting" in RECOVERED and "actions: write" in RECOVERED


def test_the_release_looks_at_every_key_before_the_build_and_never_shows_the_signing_one():
    token = jobs(OTA)["cloud-token"]
    step = next(s for s in steps(token) if "FPV_RELEASE_PRIVATE_KEY" in s)
    assert "if: ${{ inputs.publish }}" in step and "exit 1" in step and "::error" in step
    assert "${{ secrets.FPV_RELEASE_PRIVATE_KEY != '' }}" in step
    assert "secrets.FPV_RELEASE_PRIVATE_KEY }}" not in token, "only whether it is there, not the key"
    assert "secrets.RELEASES_REPO_TOKEN" in step


def test_the_new_cloud_answers_before_the_stations_are_published():
    found = [s for s in steps(jobs(OTA)["deploy-cloud"])]
    deploy = next(i for i, s in enumerate(found) if "wrangler@4 deploy" in s)
    asks = next(i for i, s in enumerate(found) if "/v1/look/" in s)
    assert asks > deploy and "vars.MEET_URL" in found[asks] and '"401"' in found[asks] and "exit 1" in found[asks]
    assert "continue-on-error" not in found[asks]
