"""The agent the camera starts at boot (Uhiles S97uhagent): the station writes its status-only config, finds that agent
with its boot key at once (no SSH) after a camera restart, and changes nothing on an image without the boot start."""

from __future__ import annotations

import json
import time

import pytest

import camera_agent as ca
from test_camera_agent import Fc, Vault, make, status_bytes

BOOT_KEY = bytes([7]) * 16
FC = {"port": "/dev/ttyS2", "baud": 115200, "protocol": "MSP"}


def _counting_random():
    n = [0]

    def random(size):
        n[0] += 1
        return bytes([n[0]]) * size

    return random


def _image(shell, look):
    """The camera answers BOOT_LOOK: «none» (no boot start: Uhiles 2.1.33 and older) or the md5 of its boot config."""
    plain = shell.run

    def run(command):
        if command == ca.BOOT_LOOK:
            shell.ran.append(command)
            return 0, look[0] + "\n"
        return plain(command)

    shell.run = run


def _answers(sock):
    sock.answers = []

    def recv(_n):
        if not sock.answers:
            raise BlockingIOError
        return sock.answers.pop(0)

    sock.recv = recv


def _boot_vault(made):
    vault = Vault()
    record = {"cam": {"key": BOOT_KEY.hex(), "made": made, "fc": dict(FC)}}
    vault.put(ca.BOOT_VAULT, json.dumps(record).encode())
    return vault


def _signed_by(data, key):
    return ca.mac(key, data[: -ca.MAC_LEN]) == data[-ca.MAC_LEN :]


def test_the_boot_config_is_written_once_status_only_with_a_key_of_its_own(tmp_path):
    vault = Vault()
    agent, shell, sock, *_ = make(tmp_path, vault=vault)
    agent._random = _counting_random()
    agent._fc_link = Fc("MSP", rc={"port": "/dev/ttyS1", "baud": 420000, "protocol": "CRSF"})
    look = ["0" * 32]
    _image(shell, look)
    agent._ensure()
    assert agent._session
    text = shell.files[ca.BOOT_CONF][0].decode()
    assert shell.files[ca.BOOT_CONF][1] == 0o600
    lines = text.splitlines()
    assert "control=0" in lines, "the boot agent never has the controls"
    assert "port=/dev/ttyS2" in lines and "baud=115200" in lines and "protocol=msp" in lines
    assert not [x for x in lines if x.startswith(("rc_", "fs="))], "never the channels' own port"
    assert any(x.startswith("owner=") for x in lines) and any(x.startswith("wkey=") for x in lines)
    record = json.loads(bytes(vault.get(ca.BOOT_VAULT)).decode())["cam"]
    assert f"key={record['key']}" in lines
    assert bytes.fromhex(record["key"]) != agent._key, "not the session's own key"
    assert record["fc"] == FC
    # The next start: the same config (another wrapped key only) is not written to the flash again.
    del shell.files[ca.BOOT_CONF]
    look[0] = ca.boot_digest(text)
    agent._install(None, control=False, kill=True)
    assert ca.BOOT_CONF not in shell.files
    again = json.loads(bytes(vault.get(ca.BOOT_VAULT)).decode())["cam"]
    assert again["key"] == record["key"], "the same boot key until it is old"


def test_an_image_without_the_boot_start_gets_nothing(tmp_path):
    """Uhiles 2.1.33 (the last verified one) and other firmware: the station starts the agent itself, as before."""
    vault = Vault()
    agent, shell, sock, *_ = make(tmp_path, vault=vault)
    _image(shell, ["none"])
    agent._ensure()
    assert agent._session and ca.CONF in shell.files
    assert ca.BOOT_CONF not in shell.files and vault.get(ca.BOOT_VAULT) is None


def test_no_credential_manager_no_boot_config(tmp_path):
    agent, shell, *_ = make(tmp_path)
    _image(shell, ["0" * 32])
    agent._ensure()
    assert agent._session and ca.BOOT_CONF not in shell.files and ca.BOOT_LOOK not in shell.ran


def test_an_old_boot_key_is_made_again(tmp_path):
    clock = [1000.0 + ca.BOOT_KEY_DAYS * 86400 + 5]
    vault = _boot_vault(1000.0)
    agent, shell, *_ = make(tmp_path, vault=vault, wall=lambda: clock[0])
    agent._boot_tried = "cam"  # its own start, not a pick-up
    _image(shell, ["0" * 32])
    agent._install(None, control=False, kill=True)
    record = json.loads(bytes(vault.get(ca.BOOT_VAULT)).decode())["cam"]
    assert record["key"] != BOOT_KEY.hex() and record["made"] == clock[0]


def test_the_cameras_own_agent_is_taken_at_once_without_ssh(tmp_path):
    """The station starts while the camera's boot agent runs: its boot key at once (no SSH login, no new agent)."""
    clock = [50_000.0]
    vault = _boot_vault(clock[0] - 3600)
    agent, shell, sock, *_ = make(tmp_path, vault=vault, wall=lambda: clock[0])
    agent._fc_link = Fc("MSP", rc={"port": "/dev/ttyS1", "baud": 420000, "protocol": "CRSF"})
    _answers(sock)
    agent._ensure()
    assert shell.ran == [], "no SSH at all"
    request = [d for d, _ in sock.sent if d[3] == 2][-1]
    assert _signed_by(request, BOOT_KEY)
    seq = int.from_bytes(request[4:8], "little")
    assert seq > 3600 * 1000, "numbers past anything an earlier boot's agent saw"
    sock.answers.append(status_bytes(seq, control=0, key=BOOT_KEY, fc=(1, 0, 0, 0, 0)))
    agent._read_answers()
    assert agent._session and agent._boot_agent and not agent._adopting_until
    assert agent._fc_conf == FC, "it reads the port the camera holds"
    assert not agent.enabled
    agent._ensure()
    assert shell.ran == [], "the same data port (the receiver input only matters with the controls): no restart"


def test_a_boot_agent_without_the_port_gets_it_by_the_usual_rules(tmp_path):
    clock = [50_000.0]
    vault = _boot_vault(clock[0] - 60)
    agent, shell, sock, *_ = make(tmp_path, vault=vault, wall=lambda: clock[0])
    _answers(sock)
    agent._ensure()
    seq = int.from_bytes([d for d, _ in sock.sent if d[3] == 2][-1][4:8], "little")
    sock.answers.append(status_bytes(seq, control=0, key=BOOT_KEY))  # the port was not held at that speed
    agent._read_answers()
    assert agent._boot_agent and agent._fc_conf is None
    agent._ensure()
    assert ca.CONF in shell.files and "port=/dev/ttyS2" in shell.files[ca.CONF][0].decode()


def test_no_answer_to_the_boot_key_gives_the_usual_start(tmp_path):
    vault = _boot_vault(time.time() - 60)
    agent, shell, sock, *_ = make(tmp_path, vault=vault)
    agent._ensure()
    assert agent._adopting_until - time.monotonic() <= ca.PARK_ADOPT_S + 0.01
    agent._adopting_until = time.monotonic() - 1
    agent._ask_status()
    assert not agent._session and agent._adopt_boot is None
    agent._ensure()
    assert ca.READ_SESSION in shell.ran, "the camera's session read, as before"
    assert ca.BOOT_VAULT in vault.data or vault.get(ca.BOOT_VAULT) is not None, "the boot key is kept"


def _running_with_boot_key(tmp_path, clock):
    vault = Vault()
    agent, shell, sock, *_ = make(tmp_path, vault=vault, wall=lambda: clock[0])
    agent._random = _counting_random()
    _image(shell, ["0" * 32])
    agent._ensure()
    assert agent._session and ca.BOOT_CONF in shell.files
    boot = bytes.fromhex(json.loads(bytes(vault.get(ca.BOOT_VAULT)).decode())["cam"]["key"])
    _answers(sock)
    shell.ran.clear()
    sock.sent.clear()
    return agent, shell, sock, boot


def test_after_a_camera_restart_its_own_agent_is_found_with_the_boot_key(tmp_path):
    """Owner's case 2026-12-17: a flight right after a camera update. The agent in use falls silent; the camera's boot
    agent answers its boot key within a second, no SSH, so a full frame can be asked at once."""
    clock = [10_000.0]
    agent, shell, sock, boot = _running_with_boot_key(tmp_path, clock)
    session_key = agent._key
    agent._ask_status()
    assert all(_signed_by(d, session_key) for d, _ in sock.sent if d[3] == 2), "an answering agent: no probe"
    agent._status_at = agent._started_at = time.monotonic() - ca.BOOT_PROBE_S - 0.1
    sock.sent.clear()
    clock[0] += 30
    agent._ask_status()
    probes = [d for d, _ in sock.sent if d[3] == 2 and _signed_by(d, boot)]
    assert len(probes) == 1
    seq = int.from_bytes(probes[0][4:8], "little")
    sock.answers.append(status_bytes(seq, control=0, key=boot, fc=(1, 0, 0, 0, 0)))
    agent._read_answers()
    assert agent._key == boot and agent._boot_agent and agent._status
    assert shell.ran == [], "no SSH"
    assert agent._seq >= seq
    sock.sent.clear()
    agent._ask_status()
    assert all(_signed_by(d, boot) for d, _ in sock.sent if d[3] == 2), "the boot agent is the one in use"


def test_controls_that_were_on_come_back_through_a_new_agent(tmp_path):
    """The boot agent never steers: controls that were on when the camera restarted go on again only through a new
    agent with a fresh key (the boot agent is replaced: it steers nothing)."""
    clock = [10_000.0]
    agent, shell, sock, boot = _running_with_boot_key(tmp_path, clock)
    agent._status = {"switchable": True}
    agent.setEnabled(True)
    assert agent.enabled
    agent._status_at = agent._started_at = time.monotonic() - 2
    agent._ask_status()
    seq = int.from_bytes([d for d, _ in sock.sent if d[3] == 2 and _signed_by(d, boot)][-1][4:8], "little")
    sock.answers.append(status_bytes(seq, control=0, key=boot, fc=(1, 0, 0, 0, 0)))
    agent._read_answers()
    assert agent._key == boot
    agent._controls_back()
    conf = shell.files[ca.CONF][0].decode()
    assert "control=1" in conf and f"key={boot.hex()}" not in conf, "a fresh key, the controls in the config"
    assert agent.enabled and agent._key != boot and not agent._boot_agent


def test_a_kill_free_start_replaces_only_the_boot_agent(tmp_path):
    """kill=False (the drone may fly): an agent that may steer is left alone; the image's boot start is not one."""
    assert ca.BOOT_STARTED in ca.STEERING_PIDS and "--scan-fc" in ca.STEERING_PIDS
    agent, shell, *_ = make(tmp_path)
    agent._install(None, control=True, kill=False)
    assert ca.STEERING_PIDS in shell.ran and ca.AGENT_PIDS not in shell.ran and ca.CONF in shell.files


def test_a_drone_without_a_flight_controller_or_camera_2_gets_a_plain_boot_config(tmp_path):
    """Universality: no flight controller found, another firmware's agent bridge off — the boot config has no port and
    nothing of our encoder; the start itself is the same."""
    vault = Vault()
    agent, shell, *_ = make(tmp_path, vault=vault, protocol="")
    agent._runs_ours = lambda device: False
    _image(shell, ["0" * 32])
    agent._ensure()
    lines = shell.files[ca.BOOT_CONF][0].decode().splitlines()
    assert "control=0" in lines
    assert not [x for x in lines if x.startswith(("port=", "rc_", "encoder=", "watch="))]
    assert json.loads(bytes(vault.get(ca.BOOT_VAULT)).decode())["cam"]["fc"] is None


def _boot_agent_at_home(tmp_path, armed, via="script", rc=None):
    """The station runs with the camera's own agent (the camera has just started), the home screen is shown."""
    clock = [50_000.0]
    vault = _boot_vault(clock[0] - 3600)
    agent, shell, sock, telemetry, actions = make(
        tmp_path, vault=vault, wall=lambda: clock[0], armed=armed, via=via, auto=True
    )
    agent._fc_link = Fc("MSP", rc=rc)
    agent._devices.activeId, agent._home = "", "cam"
    _answers(sock)
    agent._ensure()
    seq = int.from_bytes([d for d, _ in sock.sent if d[3] == 2][-1][4:8], "little")
    sock.answers.append(status_bytes(seq, control=0, key=BOOT_KEY, fc=(1, 0, 0, 0, 0)))
    agent._read_answers()
    assert agent._session and agent._boot_agent and shell.ran == []
    return agent, shell, sock, telemetry, actions


def test_the_boot_agent_is_replaced_at_home_so_the_flight_starts_without_a_break(tmp_path):
    """Bench 2.1.45, bug 5: «агент: запуск (керування по IP, заміна)» came after «▶» and took telemetry and the controls
    for 1–2 s. The one that can take the controls is started at home; «▶» only switches them on."""
    crsf = {"port": "/dev/ttyS1", "baud": 420000, "protocol": "CRSF"}
    for n, (armed, rc) in enumerate(((False, None), (None, None), (False, crsf))):
        (tmp_path / str(n)).mkdir()
        agent, shell, sock, telemetry, _ = _boot_agent_at_home(tmp_path / str(n), armed, rc=rc)
        agent._ensure()
        conf = shell.files[ca.CONF][0].decode()
        assert "control=2" in conf and not agent._boot_agent and not agent.enabled, "switchable, the controls off"
        agent._status = {"switchable": True}
        shell.ran.clear()
        agent._ensure()
        assert shell.ran == [], "once"
        telemetry.telemetry = {"armed": False}
        agent._devices.activeId = "cam"
        agent._ask_status()
        assert agent.enabled and shell.ran == [], "«▶»: the status request's bit only"


def test_the_boot_agent_stays_when_nobody_needs_another_one(tmp_path):
    for n, (armed, via) in enumerate(((True, "script"), (False, ""), (False, "joystick"))):
        (tmp_path / str(n)).mkdir()
        agent, shell, *_ = _boot_agent_at_home(tmp_path / str(n), armed, via=via)
        agent._ensure()
        assert shell.ran == [] and agent._boot_agent, (armed, via)


def test_the_boot_agent_after_a_restart_in_flight_is_not_a_control_link(tmp_path):
    clock = [10_000.0]
    agent, shell, sock, boot = _running_with_boot_key(tmp_path, clock)
    agent._status = {"switchable": True}
    agent.setEnabled(True)
    agent._status_at = agent._started_at = time.monotonic() - 2
    agent._ask_status()
    assert agent.control_health()[0] == "lost"
    seq = int.from_bytes([d for d, _ in sock.sent if d[3] == 2 and _signed_by(d, boot)][-1][4:8], "little")
    sock.answers.append(status_bytes(seq, control=0, key=boot, fc=(1, 0, 0, 0, 0)))
    agent._read_answers()
    assert agent._boot_agent and agent.control_health()[0] == "lost", "«відновлено» was said here, 8 s too early"
    assert agent.link["answering"] is False and "повертаю керування" in agent.state["text"]


def test_a_new_agent_is_not_started_twice_before_its_first_answer(tmp_path):
    """The controls look twice a second whether they may come on: an agent that has not answered yet cannot say that a
    bit is enough, and was started once more at once (a second break of 1–2 s)."""
    agent, shell, *_ = make(tmp_path, auto=True)
    agent._ensure()
    shell.ran.clear()
    agent._ask_status()
    assert not agent.enabled and shell.ran == []
    agent._status = {"switchable": True}
    agent._ask_status()
    assert agent.enabled and shell.ran == []


# --- the camera's own agent takes the controls itself (type 11, uhagent 2.1.47) ---------------------------------------
NONCE = "5a" * 16
TAKE = f"uh_take {NONCE}\n".encode()


def _asked(sock, key):
    """(sequence, text lines) of the last «take the controls» request, signed with the boot key."""
    data = [d for d, _ in sock.sent if d[3] == ca.CONTROLS_KIND][-1]
    assert _signed_by(data, key)
    text = data[9 : -ca.MAC_LEN].rstrip(b"\0").decode()
    return int.from_bytes(data[4:8], "little"), dict(line.split("=", 1) for line in text.splitlines())


def _restarted_in_flight(tmp_path, metrics=TAKE):
    clock = [10_000.0]
    agent, shell, sock, boot = _running_with_boot_key(tmp_path, clock)
    agent._status = {"switchable": True}
    agent.setEnabled(True)
    agent._telemetry.telemetry = {"armed": True, "rcChannels": [1500, 1600, 1000, 1400]}
    agent._devices.activeId = "cam"
    agent._status_at = agent._started_at = time.monotonic() - 2
    agent._ask_status()
    seq = int.from_bytes([d for d, _ in sock.sent if d[3] == 2 and _signed_by(d, boot)][-1][4:8], "little")
    sock.answers.append(status_bytes(seq, control=0, key=boot, fc=(1, 0, 0, 0, 0), metrics=metrics))
    agent._read_answers()
    shell.ran.clear()
    agent._controls_back()
    return agent, shell, sock, boot


def test_after_a_restart_in_flight_the_cameras_own_agent_takes_the_controls_without_ssh(tmp_path):
    """Owner 2026-12-22 (bench 2.1.46, bug 2): 1–2 s more without controls and telemetry, while the station logged in and
    put its own agent there. Now the camera's agent takes them: no login, no second restart, a fresh key."""
    agent, shell, sock, boot = _restarted_in_flight(tmp_path)
    assert shell.ran == [], "nothing over SSH"
    assert agent._boot_agent and agent.control_health()[0] == "lost", "not said to be back before it is"
    seq, asked = _asked(sock, boot)
    assert asked["nonce"] == NONCE and asked["port"] == "/dev/ttyS2" and asked["baud"] == "115200"
    assert asked["protocol"] == "msp" and asked["failsafe"] == "stop" and asked["timeout_ms"] == "500"
    key = ca.take_key(boot, NONCE, bytes.fromhex(asked["salt"]))
    assert ca.unwrap_key(agent._resume_secret(), asked["wkey"]) == key, "this station takes it back after a crash"
    sock.sent.clear()
    agent._take_tick()
    assert _asked(sock, boot)[0] == seq, "its answer may be lost: the very same request again"
    sock.sent.clear()
    sock.answers.append(status_bytes(seq, control=0, key=key, fec=(0, 16, 0, 0, 0, 0), fc=(1, 0, 0, 0, 0)))
    agent._read_answers()
    assert agent.enabled and agent._live and not agent._boot_agent and not agent._busy
    assert agent._key == key and shell.ran == []
    bit = [d for d, _ in sock.sent if d[3] == 2][-1]
    assert _signed_by(bit, key) and bit[11] & 2, "the controls' bit goes at once"
    agent._send_frame()
    frame = [d for d, _ in sock.sent if d[3] == 1][-1]
    assert _signed_by(frame, key) and int.from_bytes(frame[4:8], "little") < 100, "new numbers for the new key"
    stored = json.loads(bytes(agent._vault.get(ca.VAULT_KEY)).decode())
    assert stored["key"] == key.hex()


def test_a_refusal_or_silence_gives_the_usual_start_over_ssh(tmp_path):
    for n, how in enumerate(("refused", "silent")):
        (tmp_path / how).mkdir()
        agent, shell, sock, boot = _restarted_in_flight(tmp_path / how)
        seq, _ = _asked(sock, boot)
        if how == "refused":  # answered with the old key: nothing taken
            sock.answers.append(status_bytes(seq, control=0, key=boot, fc=(1, 0, 0, 0, 0)))
            agent._read_answers()
        else:
            agent._take["until"] = time.monotonic() - 0.1
            agent._take_tick()
        conf = shell.files[ca.CONF][0].decode()
        assert "control=1" in conf and agent.enabled and not agent._boot_agent, how
        assert agent._take is None and not agent._take_timer.isActive()


def test_an_older_agent_is_never_asked(tmp_path):
    """Uhiles 2.1.46 and older: its agent does not name its start, the station starts its own at once, as before."""
    agent, shell, sock, _ = _restarted_in_flight(tmp_path, metrics=b"")
    assert not [d for d, _ in sock.sent if d[3] == ca.CONTROLS_KIND]
    assert "control=1" in shell.files[ca.CONF][0].decode() and agent.enabled


def test_at_home_the_cameras_own_agent_takes_the_controls_only_when_nothing_has_to_be_renewed(tmp_path):
    """On the ground the usual start also renews the camera's boot config, its key and the program: the shorter way only
    when they are what this station would leave there now. The controls stay off until «▶»."""
    for n, same in enumerate((True, False)):
        (tmp_path / str(n)).mkdir()
        agent, shell, sock, telemetry, _ = _boot_agent_at_home(tmp_path / str(n), False)
        agent._status = {**agent._status, "take": NONCE}
        record = agent._boot_record("cam")
        digest = agent._boot_for("cam", agent._fc_link_now())[1]
        agent._boot_keep("cam", {**record, "put": agent._boot_mark(digest if same else "another")})
        agent._ensure()
        if not same:
            assert "control=2" in shell.files[ca.CONF][0].decode() and not agent._take
            continue
        assert shell.ran == [] and agent._take
        seq, asked = _asked(sock, BOOT_KEY)
        key = ca.take_key(BOOT_KEY, NONCE, bytes.fromhex(asked["salt"]))
        sock.answers.append(status_bytes(seq, control=0, key=key, fec=(0, 16, 0, 0, 0, 0), fc=(1, 0, 0, 0, 0)))
        agent._read_answers()
        assert not agent.enabled and not agent._boot_agent and agent._status["switchable"] and shell.ran == []
        agent._ensure()
        assert shell.ran == [], "nothing more to do"
        agent._devices.activeId = "cam"
        agent._ask_status()
        assert agent.enabled and shell.ran == [], "«▶»: the status request's bit only"


def test_a_station_that_only_read_the_camera_leaves_the_controls_to_its_pilot(tmp_path):
    """Two stations, the camera restarts in flight: the reader finds the boot agent (its own boot key is there), but the
    pilot's station puts the controls back; taken by the reader, the pilot would be locked out in the air."""
    agent, shell, sock, telemetry, _ = _boot_agent_at_home(tmp_path, None)
    agent._status = {**agent._status, "take": NONCE}
    agent._reader_left = ("cam", time.monotonic())
    agent._ensure()
    assert shell.ran == [] and not agent._take and agent._boot_agent


def test_a_request_that_waits_ends_with_the_session(tmp_path):
    agent, shell, sock, _ = _restarted_in_flight(tmp_path)
    assert agent._busy and agent._take
    agent._stop_sending()
    assert not agent._busy and agent._take is None and not agent._take_timer.isActive()


# --- the camera comes back while the station is already repairing its agent over SSH (bench 2.1.47, bug 3) ------------
class _Later:
    """The station's SSH work in its own thread, as in life: it goes on step by step while the screen's thread runs."""

    def __init__(self, agent, shell):
        self.agent, self.shell, self.works = agent, shell, []
        agent._run = lambda work, _refused: self.works.append(work)

    def login(self, host="10.1.1.2"):
        """The login of the oldest work ends now: the rest of it runs."""
        self.works.pop(0)()


def _repairing(tmp_path, metrics=TAKE, armed=True):
    """Controls on, the camera silent for SILENT_S: the station's own repair waits for its SSH login; now the camera's
    own agent answers."""
    clock = [10_000.0]
    agent, shell, sock, boot = _running_with_boot_key(tmp_path, clock)
    agent._status = {"switchable": True}
    agent.setEnabled(True)
    agent._telemetry.telemetry = {"armed": armed, "rcChannels": [1500, 1600, 1000, 1400]}
    later = _Later(agent, shell)
    agent._status_at = agent._started_at = time.monotonic() - ca.SILENT_S - 1
    shell.ran.clear()
    shell.files.clear()
    agent._ensure()
    assert agent._busy and len(later.works) == 1, "the station's own repair is on its way"
    agent._ask_status()
    return agent, shell, sock, boot, later


def _boot_agent_answers(agent, sock, boot, metrics=TAKE):
    seq = int.from_bytes([d for d, _ in sock.sent if d[3] == 2 and _signed_by(d, boot)][-1][4:8], "little")
    sock.answers.append(status_bytes(seq, control=0, key=boot, fc=(1, 0, 0, 0, 0), metrics=metrics))
    agent._read_answers()
    assert agent._boot_agent
    agent._controls_back()  # the single shot


def _it_takes_them(agent, sock, boot):
    seq, asked = _asked(sock, boot)
    key = ca.take_key(boot, NONCE, bytes.fromhex(asked["salt"]))
    sock.answers.append(status_bytes(seq, control=0, key=key, fec=(0, 16, 0, 0, 0, 0), fc=(1, 0, 0, 0, 0)))
    agent._read_answers()
    return key


def test_the_cameras_agent_is_asked_although_the_stations_repair_already_runs(tmp_path):
    """21:43 on the bench: the repair began 2 s before the camera's agent answered; it was not asked and the controls came
    15 s later, over SSH."""
    agent, shell, sock, boot, later = _repairing(tmp_path)
    _boot_agent_answers(agent, sock, boot)
    key = _it_takes_them(agent, sock, boot)
    assert agent.enabled and agent._live and agent._key == key and not agent._boot_agent
    assert not agent._busy and shell.ran == [], "no login was needed"
    later.login()  # the old repair gets its login only now
    assert not [c for c in shell.ran if c != ca.STEERING_PIDS and c != ca.AGENT_LOOK], shell.ran
    assert shell.files == {}, "nothing is written over the agent that steers"
    assert agent._key == key and agent.enabled and not agent._busy
    agent._send_frame()
    assert _signed_by([d for d, _ in sock.sent if d[3] == 1][-1], key)


def test_a_repair_that_already_changes_the_camera_is_left_to_finish(tmp_path):
    """It stops the camera's own agent in a moment: asked now, that one would take the controls and be stopped with them."""
    agent, shell, sock, boot, later = _repairing(tmp_path)
    put, seen = shell.put, []

    def while_it_writes(path, data, mode):
        if not seen:
            seen.append(path)
            _boot_agent_answers(agent, sock, boot)
        return put(path, data, mode)

    shell.put = while_it_writes
    later.login()
    assert seen and not [d for d, _ in sock.sent if d[3] == ca.CONTROLS_KIND], "not asked"
    assert agent.enabled and not agent._boot_agent and agent._key != boot and not agent._busy
    assert "control=1" in shell.files[ca.CONF][0].decode()


def test_an_older_camera_agent_does_not_stop_the_repair(tmp_path):
    """Uhiles 2.1.46 and older cannot take the controls: the repair on its way goes on, not a second one from the start."""
    agent, shell, sock, boot, later = _repairing(tmp_path)
    _boot_agent_answers(agent, sock, boot, metrics=b"")
    assert agent._busy and len(later.works) == 1
    later.login()
    assert agent.enabled and not agent._boot_agent and agent._key != boot


def test_the_cameras_agent_refuses_after_the_repair_was_given_up_a_new_repair_comes(tmp_path):
    agent, shell, sock, boot, later = _repairing(tmp_path)
    _boot_agent_answers(agent, sock, boot)
    assert agent._take
    agent._take["until"] = time.monotonic() - 0.1
    agent._take_tick()
    assert len(later.works) == 2 and agent._busy, "started again"
    later.login()
    assert agent._boot_agent and agent._busy and shell.files == {}, "the first one does nothing any more"
    later.login()
    assert agent.enabled and not agent._boot_agent and not agent._busy and ca.CONF in shell.files


def test_a_repair_that_fails_never_leaves_a_flying_drone_with_the_cameras_status_agent(tmp_path):
    """The camera's agent answers, so nothing looked silent any more, and a failed login was never tried again."""
    for n, how in enumerate(("no login", "the start failed")):
        (tmp_path / str(n)).mkdir()
        agent, shell, sock, boot, later = _repairing(tmp_path / str(n))
        _boot_agent_answers(agent, sock, boot, metrics=b"")
        shell_for, run = agent._shell_for, shell.run
        if how == "no login":

            def refused(host):
                raise OSError("not yet")

            agent._shell_for = refused
        else:
            shell.run = lambda command: (1, "") if "uhagent.conf" in command else run(command)
        later.login()
        assert agent._boot_agent and agent.enabled, how
        assert agent._next_try - time.monotonic() <= ca.RETRY_UNREACHABLE_S + 0.1, how
        agent._shell_for, shell.run = shell_for, run
        agent._next_try = 0.0
        agent._status_at = time.monotonic()  # it answers all along
        agent._ensure()
        assert len(later.works) == 1, how
        later.login()
        assert not agent._boot_agent and agent.enabled and agent._key != boot, how


def test_other_work_on_the_camera_ends_and_the_controls_come_back(tmp_path):
    """Whatever kept the station busy at that moment, it looks again when it is over."""
    clock = [10_000.0]
    agent, shell, sock, boot = _running_with_boot_key(tmp_path, clock)
    agent._status = {"switchable": True}
    agent.setEnabled(True)
    agent._telemetry.telemetry = {"armed": True}
    agent._status_at = agent._started_at = time.monotonic() - 2
    agent._ask_status()
    agent._busy = True  # its own short work over SSH
    _boot_agent_answers(agent, sock, boot)
    assert not agent._take
    agent._finish("drop", None)
    agent._ensure()
    assert agent._take, "asked"
    _it_takes_them(agent, sock, boot)
    assert agent.enabled and not agent._boot_agent


def test_the_cameras_status_agent_is_no_flight_controller_that_ignores_the_channels(tmp_path):
    """Bench 2.1.47: «Польотник не бере канали пульта» 8 s after the restart: the camera's own agent gives them to nobody."""
    agent, shell, sock, boot, later = _repairing(tmp_path)
    agent._judge._miss_since = time.monotonic() - 60  # the silent camera's last frames, matched by nobody
    _boot_agent_answers(agent, sock, boot, metrics=b"")
    agent._telemetry.telemetry = {"armed": False, "fcFailsafe": "ok", "rcChannels": [1000, 1000, 1000, 1000]}
    for _ in range(2):
        agent._send_frame()
        agent._judge_read()
        agent._judge._miss_since = time.monotonic() - 60
    assert agent.takes is None and agent.controlOff == {}


# --- the controls always come back (found by the review of #885) ----------------------------------------------------


def _camera_with_an_agent(shell, session, pids="812\n"):
    """An agent that may steer runs on the camera; its session file says ``session()``."""
    run = shell.run

    def answer(command):
        if command == ca.STEERING_PIDS:
            shell.ran.append(command)
            return 0, pids
        if command == ca.READ_SESSION:
            shell.ran.append(command)
            return 0, session() + "\nstarted=40\nnow=52\n"
        return run(command)

    shell.run = answer
    return run


def _looks(agent, later, quiet):
    """_ensure's next look, the camera silent for ``quiet`` seconds."""
    agent._status_at = agent._started_at = time.monotonic() - quiet
    agent._next_try = min(agent._next_try, time.monotonic())
    agent._ensure()
    while later.works:
        later.login()


def test_the_controls_come_back_when_the_answers_of_the_take_over_were_lost(tmp_path):
    """The camera's agent took the controls, but every answer was lost and the login failed with it: it runs with a key
    the station never heard to work. The next look reads the key from the camera; nothing is stopped."""
    agent, shell, sock, boot, later = _repairing(tmp_path)
    _boot_agent_answers(agent, sock, boot)
    _, asked = _asked(sock, boot)
    key = ca.take_key(boot, NONCE, bytes.fromhex(asked["salt"]))
    later.works.clear()  # the dropped repair
    agent._take["until"] = time.monotonic() - 0.1
    agent._take_tick()
    shell_for = agent._shell_for

    def refused(_host):
        raise OSError("link down")

    agent._shell_for = refused
    later.login()
    assert agent._next_try - time.monotonic() <= ca.RETRY_UNREACHABLE_S + 0.01
    agent._shell_for = shell_for  # the link is back
    session = ca.session_text("control=2\nfailsafe=hold\n", key, agent._resume_secret(), "PC")
    _camera_with_an_agent(shell, lambda: session)
    shell.ran.clear()
    shell.files.clear()
    _looks(agent, later, quiet=6)
    assert agent._key == key and agent.enabled and agent._live and not agent._boot_agent and not agent._busy
    assert set(shell.ran) == {ca.STEERING_PIDS, ca.READ_SESSION} and not shell.files, "nothing stopped or written"
    sock.sent.clear()
    agent._send_frame()
    frame = [d for d, _ in sock.sent if d[3] == 1][-1]
    assert _signed_by(frame, key)
    seq = int.from_bytes([d for d, _ in _status_requests(agent, sock)][-1][4:8], "little")
    sock.answers.append(status_bytes(seq, control=0, key=key, fc=(1, 0, 0, 0, 0)))
    agent._read_answers()
    assert agent.enabled and agent._key == key and time.monotonic() - agent._status_at < 1


def _status_requests(agent, sock):
    sock.sent.clear()
    agent._ask_status()
    return [x for x in sock.sent if x[0][3] == 2]


def test_the_controls_come_back_when_ssh_broke_right_after_the_start(tmp_path):
    agent, shell, sock, boot, later = _repairing(tmp_path)
    run = shell.run

    def breaks(command):
        if "start-stop-daemon" in command:
            raise OSError("connection reset")  # the agent runs, the station never hears it
        return run(command)

    shell.run = breaks
    later.login()
    assert (
        not agent._busy and agent._next_try - time.monotonic() <= ca.RETRY_UNREACHABLE_S + 0.01
    ), "in flight: soon again"
    session, conf = (shell.files[path][0].decode() for path in (ca.SESSION_NEXT, ca.CONF))
    key = bytes.fromhex(next(x for x in conf.splitlines() if x.startswith("key="))[4:])
    shell.run = run
    _camera_with_an_agent(shell, lambda: session)
    shell.files.clear()
    _looks(agent, later, quiet=6)
    assert agent._key == key != boot and agent.enabled and not shell.files


@pytest.mark.parametrize("whose", ["another station", "the same key", "no session file"])
def test_an_agent_that_is_not_a_lost_one_of_ours_is_left_alone(tmp_path, whose):
    """Another station's agent may be flying the drone; with the key this station uses only the link is down."""
    agent, shell, sock, boot, later = _repairing(tmp_path)
    later.works.clear()
    agent._busy = False
    before = agent._key
    secret = b"o" * 32 if whose == "another station" else agent._resume_secret()
    key = before if whose == "the same key" else bytes(16)
    text = "" if whose == "no session file" else ca.session_text("control=1\n", key, secret, "PC")
    _camera_with_an_agent(shell, lambda: text)
    shell.ran.clear()
    shell.files.clear()
    _looks(agent, later, quiet=ca.SILENT_S + 1)
    if whose == "another station":
        # Its own agent is gone (audit 2.1.48 F1): nothing it sends is taken; it looks whose agent runs there and reads it.
        assert not agent.enabled and not agent._session and not shell.files
        assert set(shell.ran) == {ca.STEERING_PIDS, ca.READ_SESSION} and "інша станція" in agent.message
        return
    assert agent._key == before and agent.enabled and not shell.files and not agent._busy
    assert set(shell.ran) == {ca.STEERING_PIDS, ca.READ_SESSION}
    assert ca.RETRY_UNREACHABLE_S < agent._next_try - time.monotonic() <= ca.RETRY_RUNNING_S + 0.01


@pytest.mark.parametrize("armed", [True, None, False])
def test_the_controls_come_back_in_the_air_after_the_port_had_to_wait(tmp_path, armed):
    """The camera is too young to touch the controller's port: the agent starts without it, so nobody steers. A drone in
    the air got its controls back only after the landing."""
    agent, shell, sock, boot, later = _repairing(tmp_path, armed=armed)
    run, young = shell.run, [True]

    def waits(command):
        if "start-stop-daemon" in command and young[0]:
            shell.ran.append(command)
            return 0, "UHFC-WAIT young 46"
        return run(command)

    shell.run = waits
    later.login()
    assert agent.enabled and ca.rc_of(agent._fc_conf) is None and agent._fc_wait_why == "young"
    said = {"cpuBusy": 5, "fc": {"configured": False}}
    agent._status, agent._status_at = said | {"uptimeS": 50}, time.monotonic()
    agent._ensure()
    assert not later.works, "not before the camera has settled"
    young[0] = False
    agent._status, agent._status_at = said | {"uptimeS": 400}, time.monotonic()
    agent._fc_wait_until = 0.0
    agent._ensure()
    if armed is not False:  # on the known ground at once, as before
        assert not later.works, "not at every look"
        agent._started_at -= ca.PORT_RETRY_S
        agent._ensure()
    assert len(later.works) == 1
    later.login()
    assert agent.enabled and ca.rc_of(agent._fc_conf) and agent._steering


@pytest.mark.parametrize("status", [{}, {"fc": {"configured": True}}])
@pytest.mark.parametrize("armed", [True, None])
def test_an_agent_whose_port_the_station_only_does_not_know_is_never_restarted_in_the_air(tmp_path, armed, status):
    """The station's record has no port, but the agent does not say so itself: it may be steering the drone."""
    agent, shell, sock, boot, later = _repairing(tmp_path, armed=armed)
    later.login()
    agent._fc_conf = None
    agent._status, agent._status_at = status and status | {"uptimeS": 400, "cpuBusy": 5}, time.monotonic()
    agent._ensure()
    assert not later.works


def test_a_drone_left_armed_gets_its_controls_back_only_in_the_flight_screen(tmp_path):
    """The camera restarts in flight, the start's answer is lost, the pilot leaves («Вийти»): nothing steers from the home
    screen (owner 2026-12-24), an agent is there again, and the flight screen opened again switches the controls on."""
    agent, shell, sock, boot, later = _repairing(tmp_path, armed=True)
    later.works.clear()
    agent._busy = False
    agent._home, agent._seen_active = "cam", "cam"
    agent._status = {"switchable": True}
    agent._devices.activeId = ""
    agent._active_changed()
    assert not agent.enabled and agent._left == "cam"
    _looks(agent, later, quiet=ca.SILENT_S + 1)
    agent._send_frame()
    assert not agent.enabled and not [d for d, _ in sock.sent if d[3] == 1 and _signed_by(d, agent._key)]
    agent._status, agent._status_at = {"switchable": True}, time.monotonic()
    agent._devices.activeId = "cam"
    agent._active_changed()
    assert agent.enabled
    sock.sent.clear()
    agent._send_frame()
    assert [d for d, _ in sock.sent if d[3] == 1 and _signed_by(d, agent._key)], "the sticks go on"


def test_an_agent_with_the_port_is_never_restarted_in_the_air(tmp_path):
    agent, shell, sock, boot, later = _repairing(tmp_path, armed=True)
    later.login()
    assert ca.rc_of(agent._fc_conf)
    agent._status, agent._status_at = {"uptimeS": 400, "cpuBusy": 5}, time.monotonic()
    crsf = {"port": "/dev/ttyS1", "baud": 420000, "protocol": "CRSF"}
    agent._fc_link.rc = crsf  # the scan names another input for the channels
    agent._ensure()
    assert not later.works, "it steers now: only on the known ground"


def test_the_new_pilots_note_on_the_camera_never_ends_a_repair(tmp_path):
    """_become_pilot's own SSH work never set _busy: its end let a second repair begin beside the first one, or the old one
    stop the agent that had just taken the controls."""
    agent, shell, sock, boot, later = _repairing(tmp_path)
    agent._finish("owner", None)
    assert agent._busy and agent._repair is not None
    agent._next_try = 0.0
    agent._ensure()
    assert len(later.works) == 1, "one repair at a time"
    _boot_agent_answers(agent, sock, boot)
    key = _it_takes_them(agent, sock, boot)
    shell.ran.clear()
    later.login()
    assert not any("kill" in c for c in shell.ran) and not shell.files and agent._key == key


def test_no_frame_can_carry_an_old_number_under_a_new_key(tmp_path):
    """The control thread takes a number and the key at any moment: a large old number under the new key would make the
    agent refuse every later frame as an old one."""
    agent, shell, sock, boot, later = _repairing(tmp_path)
    with agent._ctl_lock:
        agent._seq = 900_000
    old, seen, lock = agent._key, [], agent._ctl_lock

    class Watched:
        def __enter__(self):
            seen.append((agent._seq, agent._key))
            return lock.__enter__()

        def __exit__(self, *exc):
            seen.append((agent._seq, agent._key))
            return lock.__exit__(*exc)

    agent._ctl_lock = Watched()
    later.login()
    assert agent._key != old and (0, agent._key) in seen
    assert not [x for x in seen if x[1] != old and x[0] >= 900_000], seen


def _waits(shell, why):
    """The camera starts every agent without the controller's port: it has to wait."""
    run, starts = shell.run, []

    def answer(command):
        if "start-stop-daemon" in command:
            starts.append(command)
            return 0, f"UHFC-WAIT {why} 400"
        return run(command)

    shell.run = answer
    return starts


def test_a_busy_camera_is_not_loaded_with_a_start_at_every_look(tmp_path):
    agent, shell, sock, boot, later = _repairing(tmp_path, armed=True)
    starts = _waits(shell, "busy")
    later.login()
    for _ in range(5):
        agent._status = {"uptimeS": 400, "cpuBusy": 40, "fc": {"configured": False}}
        agent._status_at = time.monotonic()
        agent._ensure()
        while later.works:
            later.login()
    assert len(starts) == 1


def test_an_old_word_of_no_port_stops_nothing(tmp_path):
    """The camera is silent since: another station's agent may fly the drone there by now."""
    agent, shell, sock, boot, later = _repairing(tmp_path, armed=None)
    _waits(shell, "young")
    later.login()
    agent._status = {"uptimeS": 400, "cpuBusy": 5, "fc": {"configured": False}}
    agent._started_at, agent._status_at = time.monotonic() - 60, time.monotonic() - 15
    agent._fc_wait_until = 0.0
    agent._ensure()
    assert not later.works


def test_a_station_opened_again_keeps_its_hold_when_it_finds_its_lost_agent(tmp_path):
    """Owner 2026-12-11: reopened in flight, no frame goes before that camera's flight screen is shown."""
    agent, shell, sock, boot, later = _repairing(tmp_path, armed=True)
    later.works.clear()
    agent._busy = False
    agent._devices.activeId = ""
    agent._hold_frames, agent._resume = True, "cam"
    key = bytes([0x5A]) * 16
    session = ca.session_text("control=1\nfailsafe=hold\n", key, agent._resume_secret(), "PC")
    _camera_with_an_agent(shell, lambda: session)
    _looks(agent, later, quiet=ca.SILENT_S + 1)
    assert agent._key == key and agent._hold_frames
    sock.sent.clear()
    agent._send_frame()
    assert not [d for d, _ in sock.sent if d[3] == 1]


def test_a_link_that_breaks_before_the_start_leaves_the_lost_agent_findable(tmp_path):
    """The take-over's answers are lost, the station's own start follows and the link breaks after its files are written,
    before the start command: the agent that has the controls still runs, with its own session file."""
    agent, shell, sock, boot, later = _repairing(tmp_path)
    _boot_agent_answers(agent, sock, boot)
    _, asked = _asked(sock, boot)
    lost = ca.take_key(boot, NONCE, bytes.fromhex(asked["salt"]))
    later.works.clear()
    agent._take["until"] = time.monotonic() - 0.1
    agent._take_tick()
    run = shell.run

    def breaks(command):
        if "start-stop-daemon" in command:
            raise OSError("link down")
        return run(command)

    shell.run = breaks
    later.login()
    shell.run = run
    assert ca.SESSION not in shell.files, "the running agent's file is as it was"
    assert (
        ca.START.index("kill") < ca.START.index(f"mv -f {ca.SESSION_NEXT} {ca.SESSION}") < ca.START.index("start-stop")
    )
    session = ca.session_text("control=2\nfailsafe=hold\n", lost, agent._resume_secret(), "PC")
    _camera_with_an_agent(shell, lambda: session)
    _looks(agent, later, quiet=6)
    assert agent._key == lost and agent.enabled and agent._live


def test_a_failed_login_is_forgotten_once_the_same_agent_answers(tmp_path):
    """Else every later gap of 3 s in the link would start a login in flight."""
    agent, shell, sock, boot, later = _repairing(tmp_path)
    shell_for = agent._shell_for

    def refused(_host):
        raise OSError("link down")

    agent._shell_for = refused
    later.login()
    agent._shell_for = shell_for
    seq = int.from_bytes(_status_requests(agent, sock)[-1][0][4:8], "little")
    sock.answers.append(status_bytes(seq, key=agent._key, fc=(1, 0, 0, 0, 0)))
    agent._read_answers()
    agent._next_try = 0.0
    agent._status_at = agent._started_at = time.monotonic() - 4
    agent._ensure()
    assert not later.works


def test_the_other_cameras_boot_keys_stay_when_the_key_store_could_not_be_read(tmp_path):
    vault = _boot_vault(1.0)
    agent = make(tmp_path)[0]
    read, agent._vault = vault.get, vault

    def broken(_key):
        raise OSError("the key store did not answer")

    vault.get = broken
    agent._boot_keep("other", {"key": "00" * 16, "made": 2.0})
    vault.get = read
    assert list(json.loads(bytes(read(ca.BOOT_VAULT)).decode())) == ["cam"]
    agent._boot_keep("other", {"key": "00" * 16, "made": 2.0})
    assert sorted(json.loads(bytes(read(ca.BOOT_VAULT)).decode())) == ["cam", "other"]


def test_a_boot_key_that_could_not_be_read_is_not_replaced_on_the_camera(tmp_path):
    vault = _boot_vault(time.time() - 60)
    agent = make(tmp_path)[0]
    agent._vault = vault
    agent._resume_secret = lambda: b"s" * 32
    known = agent._boot_for("cam", agent._fc_link_now())
    read = vault.get

    def broken(_key):
        raise OSError("the key store did not answer")

    vault.get = broken
    assert agent._boot_for("cam", agent._fc_link_now()) is None, "no new key the station would not keep"
    vault.get = read
    assert agent._boot_for("cam", agent._fc_link_now())[2]["key"] == known[2]["key"]
