"""The message line's words when the radio's control starts, stops or is lost (owner 2026-12-16, «5Б»). A mock agent:
nothing is ever sent to a drone."""

from control_notice import BACK_STEADY_S, NOTE_S, RESTART_GRACE_S, ControlNotice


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
    agent.health = ("lost", "пульт не відповідає")
    notice.tick()
    now[0] += NOTE_S * 3
    notice.tick()  # stays while it is lost
    assert notice.message == {"level": "bad", "text": "Керування з пульта втрачено: пульт не відповідає"}
    agent.health = ("ok", "")
    notice.tick()
    assert notice.message["text"] == "Керування з пульта відновлено"
    agent.health = ("off", "")
    notice.tick()
    assert notice.message == {"level": "warn", "text": "Керування з пульта вимкнено"}
    assert [level for level, _ in events] == ["info", "error", "info", "warning"]
    assert black == [text for _, text in events]


def test_no_answer_from_the_camera_claims_neither_lost_nor_working():
    """Bench 2.1.53, F10: only the way back was cut, the drone listened all the time, and the station said «втрачено»."""
    agent, now, events = Agent(), [0.0], []
    notice = ControlNotice(
        agent, lambda: "", record=lambda level, text: events.append(text), clock=lambda: now[0], timer=False
    )
    agent.health = ("ok", "")
    notice.tick()
    agent.health = ("lost", "камера не відповідає")
    for _ in range(3):
        now[0] += NOTE_S
        notice.tick()
    assert notice.message == {
        "level": "bad",
        "text": "Немає відповіді від камери: невідомо, чи дрон слухає пульт",
    }
    agent.health = ("ok", "")
    notice.tick()
    assert notice.message["text"] == "Камера знову відповідає, керування з пульта працює"
    agent.health = ("lost", "камера не відповідає")
    notice.tick()
    agent.health = ("lost", "зв’язок зник, працює фейлсейв дрона")  # the camera says it itself: now it is known
    notice.tick()
    assert notice.message["text"] == "Керування з пульта втрачено: зв’язок зник, працює фейлсейв дрона"
    agent.health = ("ok", "")
    notice.tick()
    assert events[-1] == "Керування з пульта відновлено"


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

    def health(via="script", enabled=True, hold=False, state="active", age=0.0, boot=False, home=False):
        agent = SimpleNamespace(
            _enabled=enabled,
            _hold_frames=hold,
            _adopting_until=0.0,
            _arm_look=0.0,
            _boot_agent=boot,
            _idle_at_home=lambda: home,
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
    assert health(home=True) == "off", "the home screen sends nothing: neither steering nor lost"
    assert health(boot=True) == "lost", "the camera's own agent after a restart never steers: not «відновлено» yet"


def test_a_restart_the_station_ordered_is_told_calmly_and_one_that_never_ends_is_red():
    """Bench 2.1.45, bug 1: «Керування з пульта втрачено» in red for the restart the pilot himself ordered in flight."""
    agent, now, restart, events = Agent(), [0.0], [False], []
    notice = ControlNotice(
        agent,
        lambda: "",
        record=lambda level, text: events.append((level, text)),
        clock=lambda: now[0],
        timer=False,
        restarting=lambda: restart[0],
    )

    def until(t):
        while now[0] < t:
            now[0] += 0.5
            notice.tick()

    agent.health = ("ok", "")
    until(1)
    restart[0] = True
    agent.health = ("lost", "камера не відповідає")
    until(40)
    assert notice.message["level"] == "info" and "перезапускається" in notice.message["text"]
    restart[0] = False  # the camera is back (and the station's restart is over), its agent is still being put
    agent.health = ("lost", "камера перезапустилась")
    until(48)
    assert notice.message["level"] == "info", "still on its way"
    # Bench 2.1.48, bug 7: the old agent answers once more before the camera goes down.
    agent.health = ("ok", "")
    until(48.5)
    agent.health = ("lost", "камера не відповідає")
    until(49)
    assert "відновлено" not in str(events), "not back yet"
    agent.health = ("ok", "")
    until(49 + BACK_STEADY_S + 0.5)
    assert notice.message == {"level": "info", "text": "Керування з пульта відновлено"}
    assert not [e for e in events if e[0] != "info"], events
    # the camera does not come back: the calm time of the restart runs out, the real alarm is said
    restart[0] = True
    agent.health = ("lost", "камера не відповідає")
    until(169)
    assert notice.message["level"] == "info"
    restart[0] = False  # camera_journal.RESTART_CALM_S is over
    until(169 + RESTART_GRACE_S + 1)
    assert notice.message["level"] == "bad" and "Немає відповіді від камери" in notice.message["text"]


def test_a_restart_ordered_when_the_controls_were_already_lost_turns_calm_too():
    agent, now, restart = Agent(), [0.0], [False]
    notice = ControlNotice(agent, lambda: "", clock=lambda: now[0], timer=False, restarting=lambda: restart[0])
    agent.health = ("ok", "")
    notice.tick()
    agent.health = ("lost", "камера не відповідає")
    notice.tick()
    assert notice.message["level"] == "bad"
    restart[0] = True
    notice.tick()
    assert notice.message["level"] == "info"


def test_a_drone_that_listens_again_is_recorded_once():
    """Bench 2.1.54: the black box had the start of «Дрон не слухає пульт», not its end."""
    agent, now, events, black = Agent(), [0.0], [], []
    agent.off, agent.takes = {}, None
    agent.control_off = lambda: agent.off
    notice = ControlNotice(
        agent,
        lambda: "",
        record=lambda level, text: events.append((level, text)),
        black_box=lambda text, level: black.append(text),
        clock=lambda: now[0],
        timer=False,
    )
    agent.health = ("ok", "")
    notice.tick()
    agent.off, agent.takes = {"key": "takes", "level": "bad", "text": "Дрон не слухає пульт"}, False
    notice.tick()
    agent.off, agent.takes = {}, None  # the camera was silent: nothing is known, nothing is said
    notice.tick()
    assert "Дрон знову слухає пульт" not in black
    agent.takes = True
    notice.tick()
    notice.tick()
    assert events.count(("info", "Дрон знову слухає пульт")) == black.count("Дрон знову слухає пульт") == 1
    # The controls switched off in between: the next flight says nothing of the last one.
    agent.off, agent.takes = {"key": "takes", "level": "bad", "text": "Дрон не слухає пульт"}, False
    notice.tick()
    agent.off, agent.takes, agent.health = {}, None, ("off", "")
    notice.tick()
    agent.takes, agent.health = True, ("ok", "")
    notice.tick()
    assert black.count("Дрон знову слухає пульт") == 1
