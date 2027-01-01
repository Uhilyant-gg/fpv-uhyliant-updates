"""The camera's own agent (started at boot, status only) takes the controls when the station with its key asks (type 11,
owner 2026-12-22: a camera restart in flight must not cost 1–2 s more). The real C program with a real serial line (a
pty): who may ask, what a recorded request is worth, which ports, and the station's own code against it end to end."""

import os
import socket
import struct
import subprocess
import time
from pathlib import Path

import pytest

import camera_agent as ca
from udp_ports import ANSWER_S, free_udp_port, wait_listening

SOURCE = Path(__file__).resolve().parents[2] / "src" / "agent" / "uhagent.c"
BOOT_KEY = bytes(range(16))
SALT = bytes([9]) * 16
STICKS = [1500, 1600, 1000, 1400, 1000]
SILENCE_S = 0.5  # where no answer is the right one: the test always waits this long


@pytest.fixture(scope="module")
def agent_binary(tmp_path_factory, agent_cc):
    out = tmp_path_factory.mktemp("take") / "uhagent"
    subprocess.run(
        [agent_cc, "-Wall", "-Werror", "-O1", "-g", "-pthread", "-fsanitize=address,undefined", "-o", str(out), SOURCE],
        check=True,
    )
    return out


class Camera:
    """A camera's boot: a serial line the boot scan «holds», the boot config as S97uhagent makes it, the agent."""

    def __init__(self, folder, binary, held=True, take=True, port_in_conf=True, udp=None):
        import termios
        import tty

        self.folder, self.binary = folder, binary
        self.master, slave = os.openpty()
        tty.setraw(slave)
        attrs = termios.tcgetattr(slave)
        attrs[2] |= termios.CLOCAL | termios.CREAD  # as the boot scan leaves a port it holds
        attrs[4] = attrs[5] = termios.B115200
        termios.tcsetattr(slave, termios.TCSANOW, attrs)
        os.set_blocking(self.master, False)
        self._slave = slave
        self.link = {"port": os.ttyname(slave), "baud": 115200, "protocol": "MSP"}
        self.udp = udp or free_udp_port()
        (folder / "held").write_text(f"{self.link['port']} 115200\n" if held else "")
        self.session = folder / "session"
        self.take, self.port_in_conf = take, port_in_conf
        self.proc = None
        self.text = ""  # the station's own boot config (the end-to-end test)
        self.boot()

    def boot(self):
        """Power on: S97uhagent's part (the config without the owner's lines, the session file, the agent)."""
        link = self.link if self.port_in_conf else None
        text = self.text or ca.boot_text(link, BOOT_KEY, bytes(32), "PC", owner_id="ab12")
        lines = [x for x in text.splitlines() if self.take or x != "take=1"]
        owner = [x for x in lines if x.startswith(("owner=", "wkey=", "owner_name="))]
        lines = [f"udp={self.udp}" if x.startswith("udp=") else x for x in lines if x not in owner]
        keyless = [x for x in lines if not x.startswith("key=")]
        self.session.write_text("\n".join(keyless + owner) + "\nstarted=1\n")
        conf = self.folder / "uhagent.boot.conf"
        own = [f"held={self.folder / 'held'}", f"session={self.session}", f"keys={self.folder / 'keys'}"]
        conf.write_text("\n".join(lines + own) + "\ntemp_cmd=echo 40\nheard=\n")
        self.proc = subprocess.Popen([str(self.binary), str(conf)], stderr=subprocess.PIPE)
        wait_listening(self.udp, self.proc)
        time.sleep(0.3)
        assert self.proc.poll() is None

    def off(self):
        self.proc.terminate()
        self.proc.wait(5)

    def heard(self, wait=0.3):
        """What the flight controller got."""
        end, out = time.monotonic() + wait, b""
        while time.monotonic() < end:
            try:
                out += os.read(self.master, 4096)
            except (BlockingIOError, OSError):
                time.sleep(0.005)
        return out

    def hears(self, count=5):
        """The sticks reached the flight controller this many times (waited for: a busy machine is late, not wrong)."""
        end, out = time.monotonic() + ANSWER_S, b""
        while rc_frames(out) < count and time.monotonic() < end:
            out += self.heard(0.05)
        return rc_frames(out) >= count

    def command_line(self):
        return Path(f"/proc/{self.proc.pid}/cmdline").read_bytes().replace(b"\0", b" ").decode()

    def close(self):
        self.off()
        os.close(self.master)
        os.close(self._slave)


@pytest.fixture
def camera(tmp_path, agent_binary):
    made = []

    def make(**options):
        folder = tmp_path / str(len(made))
        folder.mkdir()
        made.append(Camera(folder, agent_binary, **options))
        return made[-1]

    yield make
    for one in made:
        one.close()


class Pilot:
    def __init__(self, camera, key=BOOT_KEY, wait=ANSWER_S):
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.to = ("127.0.0.1", camera.udp)
        self.key, self.seq = key, 1000
        self.hello(wait)

    def hello(self, wait):
        """The agent names its start to whoever has the key (a request that changes nothing): from here on this start's
        own key, as the station does (camera_agent_wire.start_key)."""
        self.seq += 1
        self.send(ca.build_status_request(self.seq, 0, self.key))
        status = self.answer(wait=wait)
        if status and status["start"]:
            self.key = ca.start_key(self.key, status["start"])

    def send(self, data):
        self.sock.sendto(data, self.to)
        return data

    def answer(self, key=None, wait=ANSWER_S):
        """The next status answer signed with the key, None = none came. `wait`: SILENCE_S where none is the right one."""
        end = time.monotonic() + wait
        try:
            while True:
                self.sock.settimeout(max(0.001, end - time.monotonic()))
                status = ca.parse_status(self.sock.recv(4096), key or self.key)
                if status is not None:
                    return status
        except TimeoutError:
            return None

    def ask(self, control=False, key=None, wait=ANSWER_S):
        self.seq += 1
        self.send(ca.build_status_request(self.seq, 0, key or self.key, control=control))
        return self.answer(key, wait)

    def take(self, link, nonce=None, key=None, salt=SALT, failsafe="stop"):
        nonce = self.ask()["take"] if nonce is None else nonce
        self.seq += 1
        wkey = ca.wrap_key(bytes(32), ca.take_key(self.key, nonce, salt))
        packet = ca.build_take(self.seq, ca.take_text(nonce, salt, link, failsafe, 1000, wkey), key or self.key)
        self.send(packet)
        return packet, ca.take_key(self.key, nonce, salt)

    def fly(self, key, frames=15):
        for _ in range(frames):
            self.seq += 1
            self.send(ca.build_frame(self.seq, STICKS, key))
            time.sleep(0.02)


def rc_frames(data):
    """How many MSP_SET_RAW_RC frames with the sticks went to the flight controller."""
    return data.count(struct.pack("<5H", *STICKS))


def test_the_station_with_the_key_gets_the_controls_and_they_are_off_until_switched_on(camera):
    cam = camera()
    pilot = Pilot(cam)
    before = pilot.ask()
    assert len(before["take"]) == 32 and not before["switchable"] and not before["control"]
    assert pilot.key != BOOT_KEY, "the boot agent has a key of its own for every start"
    pilot.fly(pilot.key)
    pilot.fly(BOOT_KEY)
    assert rc_frames(cam.heard()) == 0, "status only until it is asked"
    assert "uhagent.boot.conf" in cam.command_line()

    packet, key = pilot.take(cam.link)
    taken = pilot.answer(key)
    assert taken and taken["switchable"] and not taken["control"] and taken["take"] == ""
    pilot.fly(key)
    assert rc_frames(cam.heard()) == 0, "taken, but not switched on"
    pilot.key = key
    assert pilot.ask(control=True)["control"]
    pilot.fly(key)
    assert cam.hears(5)

    pilot.send(packet)
    assert pilot.answer(key)["control"], "the same request again: only its answer again, the controls stay on"
    session = cam.session.read_text()
    assert "control=2" in session and "control=0" not in session and session.count("wkey=") == 1
    record = ca.session_record(session + "now=5\n", 100.0, bytes(32))
    assert record["mine"] and record["key"] == key.hex(), "the station takes it back after a crash"
    line = cam.command_line()
    assert "uhagent" in line and ca.BOOT_STARTED not in line, "an agent that may steer: never stopped in the air"


def test_nothing_recorded_or_signed_with_the_boot_key_works_after_it(camera):
    cam = camera()
    pilot = Pilot(cam)
    packet, key = pilot.take(cam.link)
    assert pilot.answer(key)
    pilot.key = key
    assert pilot.ask(control=True)["control"]
    thief = Pilot(cam, wait=SILENCE_S)
    thief.seq = 900_000
    assert thief.ask(control=False, wait=SILENCE_S) is None, "the boot key is dead"
    thief.fly(BOOT_KEY)
    assert rc_frames(cam.heard()) == 0
    # The camera restarts: the same boot key again, but the old request names another start.
    cam.off()
    cam.boot()
    thief.send(packet)
    assert thief.answer(key, SILENCE_S) is None and thief.answer(BOOT_KEY, SILENCE_S) is None
    again = Pilot(cam)
    again.seq = 2_000_000
    status = again.ask()
    assert not status["switchable"] and len(status["take"]) == 32, "and the station still gets them"
    _, fresh = again.take(cam.link, salt=bytes([3]) * 16)
    assert again.answer(fresh)["switchable"] and fresh != key


def test_without_the_key_nobody_gets_them(camera):
    cam = camera()
    pilot = Pilot(cam)
    nonce = pilot.ask()["take"]
    thief = Pilot(cam, key=bytes(16), wait=SILENCE_S)
    _, key = thief.take(cam.link, nonce=nonce)
    assert thief.answer(key, SILENCE_S) is None and thief.answer(wait=SILENCE_S) is None
    assert pilot.ask()["take"] == nonce, "a stranger's request does not even use up the one try"


@pytest.mark.parametrize("case", ["not held", "another speed", "another port", "an agent told not to"])
def test_a_port_the_boot_scan_does_not_hold_so_is_never_opened(camera, case):
    """The first open of a port or a changed speed can hang the camera: refused, the station starts its own agent as
    before (it does that by its own rules). One try a start: a copy later gives nothing either."""
    cam = camera(held=case != "not held", take=case != "an agent told not to")
    pilot = Pilot(cam)
    link = dict(cam.link)
    if case == "another speed":
        link["baud"] = 57600
    if case == "another port":
        link["rc"] = {"port": "/dev/ttyS9", "baud": 420000, "protocol": "CRSF"}
    if case == "an agent told not to":
        assert pilot.ask()["take"] == ""
        _, key = pilot.take(link, nonce="0" * 32)
        assert pilot.answer(key, SILENCE_S) is None
        return
    packet, key = pilot.take(link)
    refused = pilot.answer()
    assert refused and not refused["switchable"] and refused["take"] == ""
    (cam.folder / "held").write_text(f"{link['port']} {link['baud']}\n")
    pilot.send(packet)
    assert pilot.answer(key, SILENCE_S) is None and "control=0" in cam.session.read_text()


def test_the_flight_controllers_port_missing_at_boot_comes_with_the_request(camera):
    cam = camera(port_in_conf=False)
    pilot = Pilot(cam)
    assert not pilot.ask()["fc"]["configured"]
    _, pilot.key = pilot.take(cam.link, failsafe="hold")
    taken = pilot.answer()
    assert taken["switchable"] and taken["fc"]["configured"] and taken["failsafe"] == "hold"
    assert pilot.ask(control=True)["control"]
    pilot.fly(pilot.key)
    assert cam.hears(5)


def _station(tmp_path, cam, monkeypatch):
    """The station's own code with the controls on over the real agent: (agent, shell, telemetry, actions, until)."""
    import json

    from PySide6.QtCore import QCoreApplication

    from test_camera_agent import Fc, Vault, make

    app = QCoreApplication.instance() or QCoreApplication([])
    monkeypatch.setattr(ca, "UDP_PORT", cam.udp)
    vault = Vault()
    made = time.time() - 3600
    record = {"cam": {"key": BOOT_KEY.hex(), "made": made, "fc": dict(cam.link)}}
    vault.put(ca.BOOT_VAULT, json.dumps(record).encode())
    agent, shell, _, telemetry, actions = make(tmp_path, vault=vault, armed=False, auto=True)
    agent._fc_link = Fc("MSP")
    agent._fc_link._link = lambda *_: dict(cam.link)
    agent._connections.control_host = lambda device: "127.0.0.1"
    agent._socket_factory = ca.CameraAgent._udp
    agent._random = os.urandom
    cam.off()
    cam.text, digest, _ = agent._boot_for("cam", cam.link)
    cam.boot()
    record["cam"]["put"] = agent._boot_mark(digest)
    vault.put(ca.BOOT_VAULT, json.dumps(record).encode())

    def until(done, seconds):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            app.processEvents()
            if agent._send_timer.isActive():
                agent._send_frame()
            if done():
                return True
            time.sleep(0.01)
        return False

    agent._ensure()
    assert until(lambda: agent.enabled and agent._live and agent._status.get("control"), 5), "«▶» with a boot agent"
    assert until(lambda: rc_frames(cam.heard(0.02)) > 0, 2) and shell.ran == []
    return agent, shell, telemetry, actions, until


def test_a_camera_restart_in_flight_end_to_end(tmp_path, camera, monkeypatch):
    """The station's own code flies, the camera restarts, its boot agent takes the controls: the flight controller gets
    the sticks again with no login at all, well under a second after the agent answers."""
    cam = camera()
    agent, shell, telemetry, _, until = _station(tmp_path, cam, monkeypatch)
    telemetry.telemetry = {"armed": True, "rcChannels": STICKS[:4]}
    cam.off()
    until(lambda: False, 1.5)  # the camera is away
    cam.heard(0.05)
    cam.boot()
    started = time.monotonic()
    assert until(lambda: rc_frames(cam.heard(0.01)) > 0, 3), agent._status
    took = time.monotonic() - started
    assert shell.ran == [], "no login: the camera's own agent has the controls"
    assert agent.enabled and not agent._boot_agent and took < 1.5, took
    print(f"the sticks were back {took:.2f} s after the agent started")
    agent._stop_sending()


def test_arm_raised_while_the_camera_restarts_never_reaches_the_flight_controller(tmp_path, camera, monkeypatch):
    """Bench 2.1.47, bug 2, with the real agent and its serial line: disarmed before, the ARM switch raised meanwhile."""
    cam = camera()
    agent, shell, telemetry, actions, until = _station(tmp_path, cam, monkeypatch)
    switches = [{"channel": 4, "name": "ARM", "kind": "arm", "block": True, "armUs": [(1700, 2100)]}]
    telemetry.telemetry = {"armed": False, "rcChannels": STICKS[:4], "fcSwitches": switches}
    assert until(lambda: agent._arm_map[1] == switches, 2)
    telemetry.telemetry = {"armed": None}
    cam.off()
    until(lambda: False, 1.3)
    actions.channels[4] = 1900
    until(lambda: False, 0.3)
    cam.heard(0.05)
    cam.boot()
    assert until(lambda: agent._live and not agent._boot_agent and agent._status.get("control"), 3), agent._status
    got = []
    until(lambda: got.append(cam.heard(0.01)), 1.0)
    assert b"".join(got).count(b"$M<") == 0, "not one frame while the switch is up"
    assert agent.controlOff["key"] == "arm" and agent.enabled and shell.ran == []
    actions.channels[4] = 1000
    assert until(lambda: rc_frames(cam.heard(0.02)) > 0, 1), "lowered: the sticks at once"
    assert agent.controlOff == {}
    agent._stop_sending()


def test_the_answers_of_the_take_over_are_lost_and_the_controls_still_come_back(tmp_path, camera, monkeypatch):
    """The camera's agent took the controls, but the link swallowed its answers and the login after them: the station
    finds its own agent running, reads the key it has now from the camera and flies on; the agent is not restarted."""
    cam = camera()
    agent, shell, telemetry, _, until = _station(tmp_path, cam, monkeypatch)
    telemetry.telemetry = {"armed": True, "rcChannels": STICKS[:4]}
    cam.off()
    until(lambda: False, 1.5)
    cam.heard(0.05)
    cam.boot()
    booted = time.monotonic()

    class Deaf:
        """The socket, with everything that comes after the take-over request lost."""

        def __init__(self, sock):
            self._sock, self.lost = sock, 0

        def recvfrom(self, size):
            data = self._sock.recvfrom(size)
            if agent._take is None and not self.lost:
                return data
            self.lost += 1
            raise BlockingIOError

        def __getattr__(self, name):
            return getattr(self._sock, name)

    shell_for, logins = agent._shell_for, []

    def login(host):
        logins.append(host)
        if len(logins) == 1:
            raise OSError("link down")
        return shell_for(host)

    def run(command):
        shell.ran.append(command)
        if command == ca.STEERING_PIDS:
            return 0, f"{cam.proc.pid}\n"
        if command == ca.READ_SESSION:
            return 0, cam.session.read_text() + f"now={1 + int(time.monotonic() - booted)}\n"
        return 0, ""

    agent._shell_for, shell.run = login, run
    agent._sock = Deaf(agent._sock)
    pid = cam.proc.pid

    def back():
        agent._ensure()
        return rc_frames(cam.heard(0.01)) > 0

    assert until(back, 15), (agent._status, shell.ran, logins)
    assert shell.ran == [ca.STEERING_PIDS, ca.READ_SESSION] and shell.files == {}, "only looked at"
    assert cam.proc.pid == pid and cam.proc.poll() is None and agent.enabled and not agent._boot_agent
    assert until(lambda: agent._status.get("control") and time.monotonic() - agent._status_at < 0.5, 3)
    print(f"the sticks were back {time.monotonic() - booted:.1f} s after the agent started")
    agent._stop_sending()


@pytest.mark.parametrize("armed", [True, False])
@pytest.mark.parametrize("point", ["asked", "taken", "steering"])
def test_the_camera_goes_away_again_right_after_it_came_back(tmp_path, camera, monkeypatch, point, armed):
    """2.1.47: the camera hung a few seconds after its video came back. The controls come back from the second restart too;
    the ARM switch raised meanwhile reaches the flight controller only when the drone may be flying."""
    cam = camera()
    agent, shell, telemetry, actions, until = _station(tmp_path, cam, monkeypatch)
    switches = [{"channel": 4, "name": "ARM", "kind": "arm", "block": True, "armUs": [(1700, 2100)]}]
    telemetry.telemetry = {"armed": armed, "rcChannels": STICKS[:4], "fcSwitches": switches}
    actions.channels[4] = 1900 if armed else 1000
    until(lambda: False, 0.6)
    telemetry.telemetry = {"armed": None}
    shell_for = agent._shell_for

    def login(host):
        if cam.proc.poll() is not None:
            raise OSError("no route")  # nobody logs in to a camera that is off
        return shell_for(host)

    agent._shell_for = login
    # Every MSP_SET_RAW_RC counts here, whatever is in it: with the ARM switch up too.
    cam_frames = lambda wait: cam.heard(wait).count(b"$M<\n\xc8")  # noqa: E731
    cam.off()
    until(lambda: False, 1.3)
    cam.boot()
    there = {
        "asked": lambda: agent._take is not None,
        "taken": lambda: not agent._boot_agent and agent._key != BOOT_KEY and agent._take_asked != "",
        "steering": lambda: cam_frames(0.01) > 0,
    }[point]
    first = agent._take_asked
    assert until(lambda: agent._take_asked != first and there(), 3), agent._status
    cam.off()
    until(lambda: False, 1.3)
    actions.channels[4] = 1900
    cam.heard(0.05)
    cam.boot()
    if armed:
        started = time.monotonic()
        assert until(lambda: cam_frames(0.01) > 0, 5), agent._status
        assert time.monotonic() - started < 3 and agent.controlOff == {}
    else:
        assert until(lambda: not agent._boot_agent and agent._status.get("control"), 5), agent._status
        until(lambda: False, 0.5)
        assert cam_frames(0.05) == 0 and agent.controlOff.get("key") == "arm"
        actions.channels[4] = 1000
        assert until(lambda: cam_frames(0.02) > 0, 1), "lowered: the sticks at once"
    assert agent.enabled and not agent._busy
    agent._stop_sending()
