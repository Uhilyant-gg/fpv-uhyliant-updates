"""Bench of 2.1.53, F2: the first flight right after the camera's start had the picture at once and the controls 12–15 s
later. The agent's start took turns with a dozen side questions (camera_pace), and the camera's own agent, which could take
the controls by one request, was kept waiting for that start."""

import hashlib
import threading
import time

import pytest

import camera_agent as ca
import camera_pace as cp
from test_camera_agent import status_bytes
from test_camera_agent_boot import TAKE, _asked, _image, _Later, _running_with_boot_key, _signed_by


@pytest.fixture(autouse=True)
def _clean():
    cp.reset()
    yield
    cp.reset()


def _start(work):
    thread = threading.Thread(target=work)
    thread.start()
    return thread


def test_the_first_work_goes_before_the_questions_that_already_wait(monkeypatch):
    monkeypatch.setattr(cp, "GAP_S", 0.01)
    cp.note_uptime("cam", 20)
    order, go = [], threading.Event()

    def side(n):
        go.wait(5)
        for _ in range(4):
            with cp.turn("cam"):
                order.append("side")

    def agent():
        with cp.first("cam"):
            go.set()
            for _ in range(5):
                with cp.turn("cam"):
                    time.sleep(0.01)
                    order.append("agent")

    threads = [_start(lambda n=n: side(n)) for n in range(6)] + [_start(agent)]
    for t in threads:
        t.join(20)
    assert order.count("side") == 24, "every question is asked in the end"
    assert order.index("agent") <= 1 and order[: order.index("agent") + 5].count("agent") == 5, order


def test_the_questions_do_not_wait_for_ever_nor_for_another_camera(monkeypatch):
    monkeypatch.setattr(cp, "GAP_S", 0.0)
    monkeypatch.setattr(cp, "FIRST_MAX_S", 0.3)
    cp.note_uptime("cam", 20)
    cp.note_uptime("other", 20)
    took = {}

    def side(host):
        began = time.monotonic()
        with cp.turn(host):
            took[host] = time.monotonic() - began

    with cp.first("cam"):  # a login that hangs
        for t in [_start(lambda h=h: side(h)) for h in ("cam", "other")]:
            t.join(10)
    assert took["other"] < 0.25 <= took["cam"], took


def test_the_spacing_stays_for_the_first_work_too():
    now, slept = [0.0], []
    clock, sleep = cp.clock, cp.sleep
    cp.clock = lambda: now[0]
    cp.sleep = lambda s: (slept.append(round(s, 2)), now.__setitem__(0, now[0] + s))
    try:
        cp.note_uptime("cam", 20)

        def work():
            with cp.first("cam"):
                for _ in range(3):
                    with cp.turn("cam"):
                        now[0] += 0.1

        _start(work).join(5)
    finally:
        cp.clock, cp.sleep = clock, sleep
    assert slept == [0.4, 0.4], "a camera that has just booted is still not flooded (2026-12-09: it hung)"


def _start_on_its_way(tmp_path, flown, program="same"):
    """The camera restarted on the ground with the controls off; after SILENT_S the station's own start is on its way."""
    clock = [10_000.0]
    agent, shell, sock, boot = _running_with_boot_key(tmp_path, clock)
    digest = agent._boot_for("cam", agent._fc_link_now())[1]
    _image(shell, [digest])
    agent._boot_keep("cam", {**agent._boot_record("cam"), "put": agent._boot_mark(digest)})
    plain, md5 = shell.run, hashlib.md5(agent._binary.read_bytes()).hexdigest()
    look = md5 if program == "same" else "0" * 32
    shell.run = lambda c: (shell.ran.append(c), (0, f"{look}\n{look}\n"))[1] if c == ca.AGENT_LOOK else plain(c)
    agent._held_off = False
    if not flown:
        agent._devices.activeId, agent._home = "", "cam"
    later = _Later(agent, shell)
    agent._status_at = agent._started_at = time.monotonic() - ca.SILENT_S - 1
    shell.files.clear()
    agent._ensure()
    assert agent._busy and len(later.works) == 1
    agent._ask_status()
    return agent, shell, sock, boot, later


def _own_agent_answers(agent, sock, boot, metrics=TAKE):
    seq = int.from_bytes([d for d, _ in sock.sent if d[3] == 2 and _signed_by(d, boot)][-1][4:8], "little")
    sock.answers.append(status_bytes(seq, control=0, key=boot, fc=(1, 0, 0, 0, 0), metrics=metrics))
    agent._read_answers()
    agent._repair_not_needed()  # the single shot


def _takes(agent, sock, boot):
    seq, asked = _asked(sock, boot)
    key = ca.take_key(boot, TAKE.decode().split()[1], bytes.fromhex(asked["salt"]))
    sock.answers.append(status_bytes(seq, control=0, key=key, fec=(0, 16, 0, 0, 0, 0), fc=(1, 0, 0, 0, 0)))
    agent._read_answers()
    return key


@pytest.mark.parametrize("flown", (True, False))
def test_the_cameras_own_agent_answers_while_the_start_writes_its_files(tmp_path, flown):
    """10:08:06 on the bench: the start had put its config at 0.6 s and stopped the camera's agent only at 9.5 s."""
    agent, shell, sock, boot, later = _start_on_its_way(tmp_path, flown)
    put = shell.put

    def writes(path, data, mode):
        put(path, data, mode)
        if path == ca.CONF:
            _own_agent_answers(agent, sock, boot)

    shell.put = writes
    later.login()
    assert not any("start-stop-daemon" in c for c in shell.ran), "the agent that takes the controls is not stopped"
    assert ca.SESSION_NEXT not in shell.files and shell.ran[-1] == ca._drop_own_files(agent._me()), "no key left there"
    key = _takes(agent, sock, boot)
    assert agent._key == key and not agent._busy and not agent._boot_agent
    agent._ask_status()
    assert agent.enabled is flown, "on at once in the flight screen; at home they stay off"
    assert later.works == []


def test_an_agent_that_cannot_take_them_or_has_an_old_program_is_replaced_as_before(tmp_path):
    for name, metrics, program in (("older firmware", b"", "same"), ("another program", TAKE, "other")):
        (tmp_path / name).mkdir()
        agent, shell, sock, boot, later = _start_on_its_way(tmp_path / name, True, program)
        put = shell.put

        def writes(path, data, mode, put=put, agent=agent, sock=sock, boot=boot, metrics=metrics):
            put(path, data, mode)
            if path == (ca.CONF if metrics == b"" else ca.AGENT):
                _own_agent_answers(agent, sock, boot, metrics)

        shell.put = writes
        later.login()
        assert any("start-stop-daemon" in c for c in shell.ran), name
        assert agent._session and not agent._boot_agent and agent._key != boot and not agent._busy, name


def test_the_controls_do_not_wait_for_the_boot_config(tmp_path):
    """1.6 s on the bench between the agent's start and the station hearing of it: the look at the boot config."""
    agent, shell, sock, boot, later = _start_on_its_way(tmp_path, True)
    seen, plain = [], shell.run

    def run(command):
        if command == ca.BOOT_LOOK:
            seen.append(agent._busy)
        return plain(command)

    shell.run = run
    later.login()
    assert seen == [False], "the start is told first"
