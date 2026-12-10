import re
import urllib.parse

import pytest

import camera_outgoing
import camera_setup as cs


class FakeCamera:
    def __init__(self, password="12345", codec="h265", servers=(), fail=None):
        self.password, self.codec, self.servers = password, codec, list(servers)
        self.fail = fail
        self.commands = []
        self.logins = []

    def shell(self, host, username, password):
        camera = self

        class Session:
            def __enter__(self):
                camera.logins.append((host, username, password))
                if camera.fail:
                    raise cs.SetupError(camera.fail)
                if password != camera.password:
                    raise cs.SetupError("no-access")
                return self

            def __exit__(self, *exc):
                return False

            def run(self, command):
                camera.commands.append(command)
                if command == cs.READ_COMMANDS["codec"]:
                    return 0, camera.codec
                if command == camera_outgoing.READ_COMMAND:
                    if not camera.servers:
                        return 0, ""
                    return 0, "outgoing:\n  servers:\n" + "".join(f"    - {x}\n" for x in camera.servers)
                if camera_outgoing.API in command:
                    server = re.search(r"outgoing\.server=([^&']+)", command).group(1)
                    camera.servers = [urllib.parse.unquote(server)]
                    return 0, ""
                return 127, ""

        return Session()


def test_configures_the_outgoing_stream_with_the_factory_password():
    camera = FakeCamera()
    result = cs.configure_push(
        "192.168.1.10", "93.170.12.5", 5602, [("root", "")] + list(cs.DEFAULT_CREDENTIALS), camera.shell
    )
    assert result["state"] == "configured" and result["codec"] == "h265"
    assert camera.servers == ["udp://93.170.12.5:5602"], "Waybeam's outgoing.server: the station only"
    assert camera.logins == [("192.168.1.10", "root", "12345")], "an empty session password is skipped"


def test_session_password_is_tried_first():
    camera = FakeCamera(password="secret")
    result = cs.configure_push(
        "192.168.1.10", "93.170.12.5", 5600, [("root", "secret"), ("root", "12345")], camera.shell
    )
    assert result["state"] == "configured"
    assert len(camera.logins) == 1


def test_nothing_is_changed_when_already_configured():
    camera = FakeCamera(servers=["udp://93.170.12.5:5600"], codec="H264")
    result = cs.configure_push("192.168.1.10", "93.170.12.5", 5600, cs.DEFAULT_CREDENTIALS, camera.shell)
    assert result["state"] == "already" and result["codec"] == "h264"
    assert not any(camera_outgoing.API in c for c in camera.commands)


def test_wrong_passwords_ask_for_the_camera_password():
    camera = FakeCamera(password="other")
    result = cs.configure_push("192.168.1.10", "93.170.12.5", 5600, [("root", "a"), ("root", "12345")], camera.shell)
    assert result["state"] == "no-access"
    assert "пароль" in result["message"]
    assert len(camera.logins) == 2


@pytest.mark.parametrize("state", ["unsafe", "unreachable"])
def test_connection_problems_stop_without_retrying(state):
    camera = FakeCamera(fail=state)
    result = cs.configure_push("192.168.1.10", "93.170.12.5", 5600, [("root", "a"), ("root", "12345")], camera.shell)
    assert result["state"] == state
    assert len(camera.logins) == 1


def test_camera_refusing_the_setting_is_reported():
    camera = FakeCamera()
    original = camera.shell

    def shell(*args):
        session = original(*args)
        run = session.run
        session.run = lambda command: (5, "") if camera_outgoing.API in command else run(command)
        return session

    assert cs.configure_push("192.168.1.10", "93.170.12.5", 5600, cs.DEFAULT_CREDENTIALS, shell)["state"] == "failed"


@pytest.mark.parametrize("code", [3, 4])
def test_waybeam_not_up_yet_is_waiting_not_a_refusal(code):
    # Bench 2026-12-11: 3 s after the camera's reboot the write answered «код 3» (Waybeam not running yet) and the
    # station said «Перевірте, що на ній прошивка Uhiles».
    camera = FakeCamera()
    original = camera.shell

    def shell(*args):
        session = original(*args)
        run = session.run
        session.run = lambda command: (code, "") if camera_outgoing.API in command else run(command)
        return session

    result = cs.configure_push("192.168.1.10", "93.170.12.5", 5600, cs.DEFAULT_CREDENTIALS, shell)
    assert result["state"] == "starting"
    assert "Uhiles" not in result["message"]


@pytest.mark.parametrize(
    "address,port",
    [("93.170.12.5; reboot", 5600), ("$(reboot)", 5600), ("93.170.12.5", 80), ("93.170.12.5", 70000), ("", 5600)],
)
def test_only_validated_values_reach_the_camera(address, port):
    camera = FakeCamera()
    assert cs.configure_push("192.168.1.10", address, port, cs.DEFAULT_CREDENTIALS, camera.shell)["state"] == "failed"
    assert camera.commands == [] and camera.logins == []


def test_setup_commands_reject_anything_but_a_plain_target():
    assert (
        "outgoing.server=udp%3A%2F%2Fdrone.example.net%3A5600&" in cs.setup_commands("udp://drone.example.net:5600")[0]
    )
    with pytest.raises(ValueError):
        cs.setup_commands("udp://x:5600;reboot")


def test_shell_refuses_public_addresses(tmp_path):
    shell = cs.CameraShell("93.170.12.5", "root", "12345", tmp_path / "known", client_factory=object)
    with pytest.raises(cs.SetupError) as error:
        shell.__enter__()
    assert error.value.state == "unreachable"


@pytest.mark.parametrize(
    "error,state",
    [("AuthenticationException", "no-access"), ("BadHostKeyException", "unsafe"), ("socket", "unreachable")],
)
def test_shell_maps_ssh_errors(tmp_path, error, state):
    import socket

    import paramiko

    def raise_error():
        if error == "AuthenticationException":
            raise paramiko.AuthenticationException("bad password")
        if error == "BadHostKeyException":
            key = paramiko.RSAKey.generate(1024)
            raise paramiko.BadHostKeyException("192.168.1.10", key, key)
        raise socket.timeout("timed out")

    class Client:
        closed = False

        def connect(self, *args, **kwargs):
            raise_error()

        def close(self):
            Client.closed = True

    shell = cs.CameraShell("192.168.1.10", "root", "12345", tmp_path / "known", client_factory=Client)
    with pytest.raises(cs.SetupError) as raised:
        shell.__enter__()
    assert raised.value.state == state
    assert Client.closed


def test_first_use_policy_only_trusts_private_hosts():
    import paramiko

    policy = cs.trust_on_first_use_policy()
    key = paramiko.RSAKey.generate(1024)
    client = paramiko.SSHClient()
    policy.missing_host_key(client, "[192.168.1.10]:22", key)
    policy.missing_host_key(client, "10.0.0.5", key)
    assert client.get_host_keys().lookup("[192.168.1.10]:22") and client.get_host_keys().lookup("10.0.0.5")
    for host in ("93.170.12.5", "[93.170.12.5]:22", "camera.example.net"):
        with pytest.raises(paramiko.SSHException):
            policy.missing_host_key(client, host, key)


def test_shell_put_gives_up_when_the_camera_never_finishes():
    import time as _time

    import pytest

    from camera_setup import CameraShell

    class Channel:
        closed = False

        def exit_status_ready(self):
            return False

        def recv_exit_status(self):  # paramiko's own wait: forever
            raise AssertionError("must not wait without a limit")

        def shutdown_write(self):
            pass

        def close(self):
            Channel.closed = True

    class Stream:
        channel = Channel()

        def write(self, data):
            pass

        def flush(self):
            pass

        def read(self):
            return b""

    class Client:
        def exec_command(self, command, timeout=None):
            return Stream(), Stream(), Stream()

    shell = CameraShell("10.0.0.2", "root", "x", "/nonexistent", timeout=0.05)
    shell.client = Client()
    started = _time.monotonic()
    with pytest.raises(TimeoutError):
        shell.put("/usr/bin/uhagent", b"x", 0o755)
    with pytest.raises(TimeoutError):
        shell.run("true")
    assert _time.monotonic() - started < 2 and Channel.closed


def test_a_refused_login_is_not_tried_again_at_once(monkeypatch, tmp_path):
    """Every poller used to retry a refused password every few seconds: each try is a whole SSH handshake on the
    single-core camera (2026-12-07, our firmware: 219 refused logins in 18 minutes)."""
    import paramiko

    import camera_setup as cs

    tries = []

    class Client:
        def load_host_keys(self, _path):
            pass

        def set_missing_host_key_policy(self, _policy):
            pass

        def connect(self, host, **kwargs):
            tries.append(kwargs.get("password"))
            raise paramiko.AuthenticationException("no")

        def close(self):
            pass

    monkeypatch.setattr(paramiko, "SSHClient", Client)
    monkeypatch.setattr(cs, "_refused", {})
    known = tmp_path / "known_hosts"
    for _ in range(3):
        with pytest.raises(cs.SetupError) as error:
            cs.CameraShell("192.168.0.9", "root", "12345", known).__enter__()
        assert error.value.state == "no-access"
    assert tries == ["12345"], "one real try, then refused without connecting"
    with pytest.raises(cs.SetupError):
        cs.CameraShell("192.168.0.9", "root", "another", known).__enter__()
    assert tries == ["12345", "another"], "another login is still tried"
    monkeypatch.setattr(cs.time, "monotonic", lambda: 1e12)
    with pytest.raises(cs.SetupError):
        cs.CameraShell("192.168.0.9", "root", "12345", known).__enter__()
    assert len(tries) == 3, "tried again after the pause"


def test_refusals_in_a_row_space_every_next_login_to_that_camera(tmp_path, monkeypatch):
    """Тести 2.1.3: in the first seconds after the update's reboot the camera refused the station ~3 times a second
    («1 fails» in its log), several pollers each with its own login. After a refusal every login to that camera waits
    its turn, one at a time, the gap doubling; the login it takes clears it."""
    import threading
    import time

    import paramiko

    import camera_setup as cs

    tries = []
    accept = {"yes": False}

    class Client:
        def load_host_keys(self, _path):
            pass

        def set_missing_host_key_policy(self, _policy):
            pass

        def connect(self, host, **kwargs):
            tries.append((time.monotonic(), kwargs.get("password")))
            if not accept["yes"]:
                raise paramiko.AuthenticationException("no")

        def save_host_keys(self, _path):
            pass

        def close(self):
            pass

    monkeypatch.setattr(paramiko, "SSHClient", Client)
    monkeypatch.setattr(cs, "BACKOFF_FIRST_S", 0.1)
    monkeypatch.setattr(cs, "BACKOFF_MAX_S", 0.4)
    known = tmp_path / "known_hosts"

    def login(secret):
        try:
            cs.CameraShell("192.168.0.9", "root", secret, known).__enter__()
            return "ok"
        except cs.SetupError as error:
            return error.state

    def in_thread(secrets):
        out = []
        worker = threading.Thread(target=lambda: out.extend(login(s) for s in secrets))
        worker.start()
        worker.join(10)
        return out

    assert in_thread(["a", "b", "c", "d"]) == ["no-access"] * 4
    gaps = [round(b[0] - a[0], 2) for a, b in zip(tries, tries[1:])]
    assert gaps[0] >= 0.09 and gaps[1] >= 0.19 and gaps[2] >= 0.39, gaps
    # Three pollers at once, each with its own login: one at a time, never together.
    tries.clear()
    threads = [threading.Thread(target=login, args=(s,)) for s in ("e", "f", "g")]
    for t in threads:
        t.start()
    for t in threads:
        t.join(10)
    times = sorted(t for t, _ in tries)
    assert len(times) == 3 and all(b - a >= 0.35 for a, b in zip(times, times[1:])), times
    # The camera takes a login: the next ones go at once again.
    accept["yes"] = True
    assert in_thread(["h"]) == ["ok"]
    tries.clear()
    started = time.monotonic()
    assert in_thread(["i"]) == ["ok"] and time.monotonic() - started < 0.1
    # The screen's thread never waits here.
    accept["yes"] = False
    login("j")
    started = time.monotonic()
    login("k")
    assert time.monotonic() - started < 0.1
