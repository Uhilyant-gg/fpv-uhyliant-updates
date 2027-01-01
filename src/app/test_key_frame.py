"""The station asks the camera for a full frame when the video is damaged (owner, 2026-12-05)."""

from key_frame import KeyFrameRequester, damage_pct


def make(host="10.0.0.2"):
    calls, now = [], [100.0]
    req = KeyFrameRequester(
        lambda h, path: calls.append((h, path)) or {"state": "applied"},
        lambda: host,
        clock=lambda: now[0],
        run_async=False,
    )
    return req, calls, now


def test_losses_ask_for_a_full_frame_at_most_every_min_gap():
    req, calls, now = make()
    assert not req.observe(0.2), "a trace of loss is not damage"
    assert req.observe(2.5) and calls == [("10.0.0.2", "/request/idr")]
    now[0] += 0.1
    assert not req.observe(2.5), "never a burst"
    now[0] += 0.1
    assert req.observe(1.0) and len(calls) == 2


def test_nothing_is_asked_without_a_camera():
    req, calls, _ = make(host="")
    assert not req.observe(10) and not req.damaged() and calls == []


def test_a_failing_camera_never_breaks_the_station():
    req = KeyFrameRequester(lambda h, p: 1 / 0, lambda: "10.0.0.2", run_async=False)
    assert req.damaged() and req.asked == 1


def test_while_packets_come_without_a_picture_the_camera_is_asked_every_time():
    """Owner's drone, 2026-12-09: 5 minutes without a picture, the video kept coming and nothing asked."""
    req, calls, now = make()
    assert req.observe(0, waiting=True), "no loss at all, but the picture waits for a full frame"
    now[0] += 1.0
    assert req.observe(0, waiting=True) and len(calls) == 2
    now[0] += 1.0
    assert not req.observe(0, waiting=False) and len(calls) == 2, "the picture is back: nothing more"


def make_firm(bitrate_answer='{"ok":true,"data":{"field":"video0.bitrate","value":780}}'):
    calls, texts, now = [], [], [100.0]

    def text(host, path):
        texts.append(path)
        return (200, bitrate_answer) if path.startswith("/api/v1/get") else (200, '{"ok":true}')

    req = KeyFrameRequester(
        lambda h, path: calls.append(path) or {"state": "applied"},
        lambda: "10.0.0.2",
        clock=lambda: now[0],
        run_async=False,
        text=text,
    )
    return req, calls, texts, now


def test_no_full_frame_after_a_while_asks_waybeam_more_firmly():
    """Owner's drone 2026-12-10: the grey haze went only when a preset change set the encoder's bitrate."""
    req, calls, texts, now = make_firm()
    assert req.damaged(0.0) and texts == [] and calls == ["/request/idr"], "first the usual ask"
    now[0] += 0.5
    assert req.damaged(1.6)
    assert texts == [
        "/api/v1/get?video0.bitrate",
        "/api/v1/set?video0.bitrate=779",
        "/api/v1/set?video0.bitrate=780",
    ], "one step aside and straight back: the rate ends as it was"
    assert calls[-1] == "/request/idr" and req.nudges == 1
    now[0] += 0.5
    assert req.damaged(2.1) and len(texts) == 3, "not again within NUDGE_GAP_S"
    now[0] += 5.0
    assert req.damaged(7.1) and len(texts) == 6


def test_an_unreadable_bitrate_changes_nothing():
    req, calls, texts, now = make_firm(bitrate_answer="not json")
    assert req.damaged(3.0) and texts == ["/api/v1/get?video0.bitrate"] and calls == ["/request/idr"]
    assert req.nudges == 0


def test_after_an_outage_a_full_frame_is_asked_though_nothing_counts_as_loss():
    req, calls, _ = make()
    assert not req.observe(damage_pct({"lossPct": 0.0, "cutPackets": 0}))
    assert req.observe(damage_pct({"lossPct": 0.0, "cutPackets": 40})) and calls == [("10.0.0.2", "/request/idr")]
    assert damage_pct({"lossPct": 2.5}) == 2.5 and damage_pct({}) == 0
