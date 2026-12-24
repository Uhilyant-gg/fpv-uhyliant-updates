"""A second station never stops an agent that flies or may fly (audit 2.1.48, F1 + F2): two stations around the agent
stand-in, and the guard before every kill (its own shell text: test_agent_guard_shell.py)."""

import time

import pytest

import camera_agent as ca
from test_control_handover import World, pilot_and_reader, station

A, B = b"a" * 32, b"b" * 32
ID_A, ID_B = ca.owner_of(A), ca.owner_of(B)


def _answers(agent, times=2):
    for _ in range(times):
        agent._ask_status()
        agent._read_answers()


def _look(agent, times=1):
    for _ in range(times):
        agent._next_try = 0.0
        agent._ensure()
        _answers(agent, 1)


def _alone(tmp_path):
    world = World()
    a, shell, link = station(tmp_path, world, "ПК А", A, 0x11)
    a._ensure()
    _answers(a)
    assert a.enabled and a.controlRole == "pilot"
    return world, a, shell, link


def _again(tmp_path, world, a):
    """The PC of A starts the station again: the parked agent is taken back."""
    vault = a._vault
    (tmp_path / "again").mkdir()
    again, shell, link = station(tmp_path / "again", world, "ПК А", A, 0x33)
    again._vault = vault
    again._ensure()
    _answers(again, 3)
    return again, shell, link


def _second(tmp_path, world, armed=None):
    b, shell, link = station(tmp_path, world, "ПК Б", B, 0x22)
    b._telemetry.telemetry = {"armed": armed}
    return b, shell, link


def _started(shell):
    return any("start-stop-daemon" in c for c in shell.ran)


def test_a_parked_agent_taken_back_is_marked_in_use(tmp_path):
    world, a, *_ = _alone(tmp_path)
    a.close()
    assert world.said("control") == "0"
    a, *_ = _again(tmp_path, world, a)
    assert a.enabled and world.said("control") == "2", "the camera's file says it may steer again"


def test_a_second_station_never_stops_a_taken_back_agent(tmp_path):
    world, a, *_ = _alone(tmp_path)
    a.close()
    a, *_ = _again(tmp_path, world, a)
    a._telemetry.telemetry = {"armed": True}
    flying = world.agent
    b, shell, _ = _second(tmp_path, world)
    _look(b, 3)
    assert world.agent is flying and not _started(shell) and b.controlRole == "reader"


def test_an_older_station_flies_a_taken_back_agent_still_marked_parked(tmp_path):
    """2.1.48 never writes the mark back: its flying agent says control=0. It is read, never replaced, while it talks."""
    world, a, *_ = _alone(tmp_path)
    a.close()
    a, *_ = _again(tmp_path, world, a)
    world.session_file = world.session_file.replace("control=2", "control=0")
    a._telemetry.telemetry = {"armed": True}
    flying = world.agent
    b, shell, _ = _second(tmp_path, world)
    for _ in range(4):
        world.now += 5
        _answers(a, 1)
        _look(b)
    assert world.agent is flying and not _started(shell) and b.controlRole == "reader"


def test_the_mark_is_tried_again_after_a_broken_login(tmp_path):
    world, a, *_ = _alone(tmp_path)
    a.close()
    vault = a._vault
    (tmp_path / "again").mkdir()
    a, shell, _ = station(tmp_path / "again", world, "ПК А", A, 0x33)
    a._vault = vault
    run, broken = shell.run, [2]

    def breaks(command):
        if command.startswith("uh_unpark=") and broken[0]:
            broken[0] -= 1
            raise OSError("link down")
        return run(command)

    shell.run = breaks
    a._ensure()
    _answers(a, 3)
    assert world.said("control") == "0"
    a._unpark_next = 0.0
    a._ensure()
    a._unpark_next = 0.0
    a._ensure()
    assert world.said("control") == "2"


@pytest.mark.parametrize("answer", [OSError("ssh timed out"), (1, ""), (0, ""), (0, "owner=")])
def test_a_session_that_could_not_be_read_is_never_nobody_here(tmp_path, answer):
    world, a, *_ = _alone(tmp_path)
    a._telemetry.telemetry = {"armed": True}
    flying = world.agent
    b, shell, _ = _second(tmp_path, world)
    run, bad = shell.run, [2]

    def once(command):
        if command == ca.READ_SESSION and bad[0]:
            bad[0] -= 1
            if isinstance(answer, Exception):
                raise answer
            return answer
        return run(command)

    shell.run = once
    b._ensure()
    assert world.agent is flying and not _started(shell) and b.controlRole == ""
    assert 0 < b._next_try - time.monotonic() <= ca.RETRY_UNREACHABLE_S + 0.01, "looked at again soon"
    _look(b)
    assert world.agent is flying and not _started(shell)
    _look(b)
    assert world.agent is flying and b.controlRole == "reader"


def test_an_agent_started_between_the_look_and_the_start_is_left_alone(tmp_path):
    """The question and the kill go in one login: what the camera said a moment ago does not count."""
    world = World()
    b, shell, _ = _second(tmp_path, world, armed=False)
    run = shell.run
    others = []

    def slow(command):
        out = run(command)
        if command == ca.READ_SESSION and not others:
            a, *_ = station(tmp_path, world, "ПК А", A, 0x11)
            a._ensure()
            others.append(world.agent)
        return out

    shell.run = slow
    b._ensure()
    assert world.agent is others[0] and not _started(shell)
    assert ca.CONF not in shell.files, "nothing written either"
    _look(b)
    assert b.controlRole == "reader"


def test_a_fresh_armed_note_of_another_station_stops_a_status_only_start(tmp_path):
    world = World()
    world.notes[ID_A] = "1"
    b, shell, _ = _second(tmp_path, world, armed=False)
    _look(b, 2)
    assert world.agent is None and not _started(shell)
    world.notes.clear()
    _look(b)
    assert world.agent is not None


def test_a_drone_left_on_the_ground_long_ago_is_taken_at_once(tmp_path):
    world, a, *_ = _alone(tmp_path)
    a.close()
    world.now += ca.READER_YIELD_S + 1
    b, shell, _ = _second(tmp_path, world, armed=False)
    b._ensure()
    assert _started(shell) and world.agent.pilot == ID_B


def test_a_drone_just_left_is_taken_once_its_pilot_is_silent_and_it_stands(tmp_path):
    world, a, *_ = _alone(tmp_path)
    a.close()
    world.now += 3
    left = world.agent
    b, shell, _ = _second(tmp_path, world, armed=False)
    _look(b, 2)
    assert world.agent is left and b.controlRole == "reader"
    world.now += ca.TAKEOVER_S
    b._telemetry.telemetry = {"armed": True}
    _look(b, 2)
    assert world.agent is left, "it flies: never"
    b._telemetry.telemetry = {"armed": None}
    _look(b, 2)
    assert world.agent is left, "it may fly: not yet"
    b._telemetry.telemetry = {"armed": False}
    _look(b, 2)
    assert world.agent is not left and world.agent.pilot == ID_B and b.controlRole == "pilot"


def test_a_pilot_whose_agent_was_replaced_reads_and_may_take_the_drone_back(tmp_path):
    """An older second station killed the flying agent: the pilot's station sees whose agent runs there now."""
    world, (a, sa, la), (b, *_) = pilot_and_reader(tmp_path)
    a._telemetry.telemetry = b._telemetry.telemetry = {"armed": None}
    b._end_reader()
    world.agent = None
    b._install(None, control=False, kill=True)
    assert world.agent.pilot == ID_B
    run = sa.run
    sa.run = lambda c: (0, "4242\n") if c == ca.STEERING_PIDS else run(c)
    a._status_at = a._started_at = time.monotonic() - ca.SILENT_S - 1
    _look(a, 3)
    assert a.controlRole == "reader" and not a.enabled and "ПК Б" in a.pilotLabel
    world.now += ca.TAKEOVER_S + 1
    _answers(a, 1)
    assert a.canTakeOver


def test_a_pilot_by_handover_whose_note_was_lost_keeps_the_controls(tmp_path):
    """The camera's file still names the old pilot: no reason to give the controls up; the note is written again."""
    world, (a, *_), (b, sb, _) = pilot_and_reader(tmp_path)
    a.offerTo(ID_B)
    _answers(b, 1)
    run, broken = sb.run, [1]

    def breaks(command):
        if "owner=" in command and "sed -i -e" in command and broken[0]:
            broken[0] -= 1
            raise OSError("link down")
        return (0, "4242\n") if command == ca.STEERING_PIDS else run(command)

    sb.run = breaks
    b.acceptOffer()
    b._read_answers()
    assert b.enabled and world.said("owner") == ID_A
    b._telemetry.telemetry = {"armed": True}
    b._status_at = b._started_at = time.monotonic() - ca.SILENT_S - 1
    b._next_try = b._owner_next = 0.0
    b._ensure()
    assert b.enabled and b._session, "its own key may still steer"
    b._owner_next = 0.0
    b._ensure()
    assert len([c for c in sb.ran if "owner=" in c and "sed -i -e" in c]) == 1, "written again (the first broke off)"


def test_the_pilot_of_an_agent_with_the_controls_off_may_hand_the_drone_over(tmp_path):
    world, (a, *_), (b, *_) = pilot_and_reader(tmp_path)
    a._control_off_live()
    a._held_off = True
    a.offerTo(ID_B)
    _answers(b, 1)
    assert b.offerFrom


@pytest.mark.parametrize("vault", [True, False])
def test_an_agent_this_pc_started_without_credential_manager_is_no_other_station(tmp_path, vault):
    """CI of #898, step «Втрачено»: the session names no id then, only this PC; the station joined its own agent as a
    reader (its camera 2 stayed empty)."""
    world = World()
    a, *_ = station(tmp_path, world, "ПК А", A, 0x11)
    a._vault, a._fc_link._link = None, lambda *_: None  # no flight controller found: it steers nothing
    a._ensure()
    _answers(a)
    assert world.said("owner") == "" and world.said("control") == "0"
    old = world.agent
    (tmp_path / "again").mkdir()
    again, shell, _ = station(tmp_path / "again", world, "ПК А", A, 0x33)
    again._vault = again._vault if vault else None
    _look(again, 2)
    assert world.agent is not old and _started(shell) and again.controlRole == "pilot"


@pytest.mark.parametrize("name, control", [("ПК Б", "0"), ("ПК А", "2")])
def test_but_not_one_of_another_pc_nor_one_that_may_steer(tmp_path, name, control):
    world = World()
    a, *_ = station(tmp_path, world, "ПК А", A, 0x11)
    a._vault = None
    if control == "0":
        a._fc_link._link = lambda *_: None
    a._ensure()
    _answers(a)
    assert world.said("control") == control
    old = world.agent
    (tmp_path / "again").mkdir()
    again, shell, _ = station(tmp_path / "again", world, name, B, 0x33)
    _look(again, 2)
    assert world.agent is old and not _started(shell)
