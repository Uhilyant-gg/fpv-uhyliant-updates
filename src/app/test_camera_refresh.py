import camera_refresh as cr

ANSWER = {
    "ok": True,
    "data": {"mode": "balanced", "active": True, "total_rows": 23, "lines": {"requested": 0, "effective": 1}},
}


def test_wave_frames_from_the_cameras_answer():
    assert cr.wave_frames(ANSWER) == 23, "720p: 23 rows of 32 px, one a frame"
    two = {"ok": True, "data": {**ANSWER["data"], "lines": {"effective": 2}}}
    assert cr.wave_frames(two) == 12
    assert cr.wave_frames({"ok": True, "data": {"mode": "off", "active": False, "total_rows": 0}}) is None
    for odd in (None, {}, {"data": "x"}, {"data": {"active": True, "mode": "fast", "total_rows": "?"}}):
        assert cr.wave_frames(odd) is None


class Devices:
    activeId = "cam1"


class Relay:
    def __init__(self):
        self.refresh_frames = None

    def set_refresh(self, frames):
        self.refresh_frames = frames


class Connections:
    def __init__(self):
        self.relay = Relay()

    def control_host(self, camera):
        return "192.168.0.9"

    def relay_for(self, camera):
        return self.relay


class Agent:
    def __init__(self, ours=True, answer=ANSWER):
        self.ours, self.answer, self.asked = ours, answer, []

    def runs_ours_at(self, host):
        return self.ours

    def encoder_json(self, host, path):
        self.asked.append((host, path))
        return self.answer


def test_the_active_cameras_relay_gets_its_wave_and_a_new_relay_too():
    connections, agent = Connections(), Agent()
    refresh = cr.CameraRefresh(Devices(), connections, agent, run_async=False, poll_ms=0)
    refresh.refresh()
    assert agent.asked == [("192.168.0.9", "/api/v1/intra/status")]
    assert connections.relay.refresh_frames == 23
    connections.relay = Relay()  # the video reconnected: a new relay
    agent.answer = None  # and the camera does not answer this time (restarting, owner's drone 2026-12-10)
    refresh.refresh()
    assert connections.relay.refresh_frames == 23, "no answer: the last known wave stays (the picture heals by it)"
    agent.answer = {"ok": True, "data": {"mode": "off", "active": False, "total_rows": 0}}
    refresh.refresh()
    assert len(agent.asked) == 3, "a wave not confirmed is asked again at the next poll"
    assert connections.relay.refresh_frames is None, "intra refresh off: the old way (wait for a full frame)"


def test_the_wave_stays_while_the_cameras_agent_is_silent():
    connections, agent = Connections(), Agent()
    refresh = cr.CameraRefresh(Devices(), connections, agent, run_async=False, poll_ms=0)
    refresh.refresh()
    agent.ours = False  # the camera's power went off: no agent
    refresh.refresh()
    assert connections.relay.refresh_frames == 23, "the relay keeps healing by the wave when the video comes back"


def test_a_camera_without_our_agent_keeps_the_old_way():
    connections, agent = Connections(), Agent(ours=False)
    connections.relay.refresh_frames = 23  # left from before
    refresh = cr.CameraRefresh(Devices(), connections, agent, run_async=False, poll_ms=0)
    refresh.refresh()
    assert agent.asked == [], "majestic / no agent: nothing to ask"
    assert connections.relay.refresh_frames is None, "the relay waits for a full frame, as before"
