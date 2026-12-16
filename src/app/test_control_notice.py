"""The message line's words when the radio's control starts, stops or is lost (owner 2026-12-16, «5Б»). A mock agent:
nothing is ever sent to a drone."""

from control_notice import NOTE_S, ControlNotice


class Agent:
    health = ("off", "")

    def control_health(self):
        return self.health


def test_control_on_lost_back_and_off_is_said_and_recorded():
    agent, now, events, black = Agent(), [100.0], [], []
    notice = ControlNotice(
        agent,
        lambda: "COM19",
        record=lambda level, text: events.append((level, text)),
        black_box=lambda text, level: black.append(text),
        clock=lambda: now[0],
        timer=False,
    )
    notice.tick()
    agent.health = ("waiting", "")
    notice.tick()
    assert notice.message == {} and events == []
    agent.health = ("ok", "")
    notice.tick()
    notice.tick()
    assert notice.message == {"level": "info", "text": "Керування з пульта ввімкнено · COM19"}
    now[0] += NOTE_S + 1
    notice.tick()
    assert notice.message == {}
    agent.health = ("lost", "камера не відповідає")
    notice.tick()
    now[0] += NOTE_S * 3
    notice.tick()  # stays while it is lost
    assert notice.message == {"level": "bad", "text": "Керування з пульта втрачено: камера не відповідає"}
    agent.health = ("ok", "")
    notice.tick()
    assert notice.message["text"] == "Керування з пульта відновлено"
    agent.health = ("off", "")
    notice.tick()
    assert notice.message == {"level": "warn", "text": "Керування з пульта вимкнено"}
    assert [level for level, _ in events] == ["info", "error", "info", "warning"]
    assert black == [text for _, text in events]


def test_off_before_it_ever_steered_says_nothing_and_a_lost_one_that_stops_goes_away():
    agent, now = Agent(), [0.0]
    notice = ControlNotice(agent, lambda: "", clock=lambda: now[0], timer=False)
    agent.health = ("lost", "пульт не відповідає")
    notice.tick()
    assert notice.message == {}
    agent.health = ("ok", "")
    notice.tick()
    assert notice.message["text"] == "Керування з пульта ввімкнено"
    agent.health = ("lost", "пульт не відповідає")
    notice.tick()
    agent.health = ("off", "")
    notice.tick()
    assert notice.message["level"] == "bad"
    now[0] += NOTE_S + 1
    notice.tick()
    assert notice.message == {}


def test_the_agent_tells_off_waiting_ok_and_lost():
    import time
    from types import SimpleNamespace

    from camera_agent import CameraAgent

    def health(via="script", enabled=True, hold=False, state="active", age=0.0):
        agent = SimpleNamespace(
            _enabled=enabled,
            _hold_frames=hold,
            _adopting_until=0.0,
            _actions=SimpleNamespace(via=via),
            _status={"state": state},
            _status_at=time.monotonic() - age,
        )
        return CameraAgent.control_health(agent)[0]

    assert health() == "ok"
    assert health(enabled=False) == "off" and health(hold=True) == "off"
    assert health(state="idle") == "waiting"
    assert health(state="hold") == "lost" and health(state="failsafe") == "lost"
    assert health(via="") == "lost" and health(age=10.0) == "lost"
