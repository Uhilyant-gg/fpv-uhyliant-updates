"""Telemetry and control first on a saturated link (net_priority.py; Linux, root; CI job virtual-camera-e2e). Owner
2026-12-16: «телеметрія має мати максимальний пріоритет і відвалюватись остання». The camera's queue behind a 4 Mbit/s
link with 8 Mbit/s of video: before (prio=0, as up to 2.1.31) the flight controller's data waited behind the video;
now it keeps its rate and arrives within tens of milliseconds, the controls too, and the second stream gives way first."""

import pytest

from virtual_camera import net_priority

WHY = net_priority.available()


@pytest.mark.skipif(bool(WHY), reason=WHY or "")
# Real queues and milliseconds on a shared runner: one rerun, said in the job summary (tools/ci/ci_pytest.py).
@pytest.mark.flaky(reruns=1)
def test_telemetry_and_control_keep_their_rate_and_latency_while_the_video_gives_way():
    agent = str(net_priority.AGENT_X86)
    before = net_priority.run(agent, before=True)
    after = net_priority.run(agent)
    print("before", before)
    print("after ", after)
    tel, rc = after["telemetry"], after["control"]
    assert tel["share"] >= 0.95 and tel["p95"] is not None and tel["p95"] <= 60, after
    assert rc["share"] >= 0.9 and rc["p95"] is not None and rc["p95"] <= 60, after
    assert after["videoKbps"] >= 2500, "the main video still gets most of the link"
    assert after["secondKbps"] < after["videoKbps"] / 4, "camera 2 gives way first"
    # The bench is real: the same link without the priority held the telemetry behind the video.
    # (the channels are latest-wins on the agent's 50-Hz tick: two frames in one tick = one written, ~6 % here)
    assert before["telemetry"]["p95"] is None or before["telemetry"]["p95"] > 3 * tel["p95"] + 100, before
