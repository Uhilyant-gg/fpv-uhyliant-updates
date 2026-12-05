"""The station asks the camera for a full frame when the video is damaged (owner, 2026-12-05)."""

from key_frame import KeyFrameRequester


def make(host="10.0.0.2", simulating=False):
    calls, now = [], [100.0]
    req = KeyFrameRequester(
        lambda h, path: calls.append((h, path)) or {"state": "applied"},
        lambda: host,
        simulating=lambda: simulating,
        clock=lambda: now[0],
        run_async=False,
    )
    return req, calls, now


def test_losses_ask_for_a_full_frame_at_most_every_min_gap():
    req, calls, now = make()
    assert not req.observe(0.2), "a trace of loss is not damage"
    assert req.observe(2.5) and calls == [("10.0.0.2", "/request/idr")]
    now[0] += 0.3
    assert not req.observe(2.5)
    now[0] += 0.15
    assert req.observe(1.0) and len(calls) == 2


def test_nothing_is_asked_without_a_camera_or_in_the_simulation():
    for req, calls, _ in (make(host=""), make(simulating=True)):
        assert not req.observe(10) and not req.damaged() and calls == []


def test_a_failing_camera_never_breaks_the_station():
    req = KeyFrameRequester(lambda h, p: 1 / 0, lambda: "10.0.0.2", run_async=False)
    assert req.damaged() and req.asked == 1
