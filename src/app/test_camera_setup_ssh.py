"""Real SSH (paramiko client and server): login, host-key memory and the camera commands."""

import socket
import threading
import urllib.parse

import paramiko
import pytest

import camera_setup as cs


class FakeCameraServer(paramiko.ServerInterface):
    def __init__(self, camera):
        self.camera = camera
        self.event = threading.Event()

    def check_auth_password(self, username, password):
        self.camera["logins"] = self.camera.get("logins", 0) + 1
        ok = username == "root" and password == self.camera["password"]
        return paramiko.AUTH_SUCCESSFUL if ok else paramiko.AUTH_FAILED

    def get_allowed_auths(self, username):
        return "password"

    def check_channel_request(self, kind, chanid):
        return paramiko.OPEN_SUCCEEDED if kind == "session" else paramiko.OPEN_FAILED_ADMINISTRATIVELY_PROHIBITED

    def check_channel_exec_request(self, channel, command):
        command = command.decode()
        self.camera["commands"].append(command)
        config = self.camera["config"]
        output, code = "", 0
        # Uhiles: Waybeam's /etc/waybeam.json through json_cli
        if command.startswith("json_cli -g .video0.codec"):
            output = "h265"
        elif "json_cli -g .outgoing.server" in command:
            output = "outgoing:\n  servers:\n    - " + config["server"] + "\n" if config.get("server") else ""
        elif "/api/v1/set?outgoing.server=" in command:
            # Waybeam's live API through wget on the camera (camera_outgoing): applied and saved by Waybeam itself
            server = command.split("/api/v1/set?outgoing.server=")[1].split("&")[0]
            config["server"] = urllib.parse.unquote(server)
        elif command in self.camera.get("answers", {}):
            output = self.camera["answers"][command]
        else:
            code = 127

        def reply():
            # like a real sshd: acknowledge the exec request first, then answer
            channel.send(output.encode())
            channel.send_exit_status(code)
            channel.close()

        threading.Timer(0.02, reply).start()
        return True


def serve(camera, host_key):
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    listener.bind(("127.0.0.1", 0))
    listener.listen(5)

    def loop():
        while True:
            try:
                connection, _ = listener.accept()
            except OSError:
                return
            transport = paramiko.Transport(connection)
            transport.add_server_key(host_key)
            try:
                transport.start_server(server=FakeCameraServer(camera))
            except Exception:
                continue

    threading.Thread(target=loop, daemon=True).start()
    return listener


@pytest.fixture
def camera():
    data = {"password": "12345", "config": {"server": ""}, "commands": []}
    key = paramiko.RSAKey.generate(2048)
    listener = serve(data, key)
    data["port"] = listener.getsockname()[1]
    data["listener"] = listener
    yield data
    listener.close()


def shell_for(camera, known):
    return lambda host, user, password: cs.CameraShell(host, user, password, known, port=camera["port"], timeout=5)


def test_real_ssh_configures_the_camera_and_remembers_its_key(camera, tmp_path):
    known = tmp_path / "camera_known_hosts"
    result = cs.configure_push("127.0.0.1", "93.170.12.5", 5602, cs.DEFAULT_CREDENTIALS, shell_for(camera, known))
    assert result["state"] == "configured", result
    assert result["codec"] == "h265"
    assert camera["config"] == {"server": "udp://93.170.12.5:5602"}
    assert not any("restart" in c for c in camera["commands"]), "never a Waybeam restart (it wedged the camera)"
    assert known.exists() and known.read_text().strip(), "the camera's key is remembered"

    again = cs.configure_push("127.0.0.1", "93.170.12.5", 5602, cs.DEFAULT_CREDENTIALS, shell_for(camera, known))
    assert again["state"] == "already"


def test_real_ssh_wrong_password(camera, tmp_path):
    camera["password"] = "changed"
    result = cs.configure_push(
        "127.0.0.1", "93.170.12.5", 5600, cs.DEFAULT_CREDENTIALS, shell_for(camera, tmp_path / "known")
    )
    assert result["state"] == "no-access"
    assert camera["config"]["server"] == ""


def test_real_ssh_refuses_a_camera_whose_key_changed(camera, tmp_path):
    known = tmp_path / "known"
    assert (
        cs.configure_push("127.0.0.1", "93.170.12.5", 5600, cs.DEFAULT_CREDENTIALS, shell_for(camera, known))["state"]
        == "configured"
    )
    impostor = {"password": "12345", "config": {"server": ""}, "commands": []}
    other = serve(impostor, paramiko.RSAKey.generate(2048))
    try:
        # same host and port as remembered, different key
        camera["listener"].close()
        known.write_text(
            known.read_text().replace(f"[127.0.0.1]:{camera['port']}", f"[127.0.0.1]:{other.getsockname()[1]}")
        )
        impostor["port"] = other.getsockname()[1]
        result = cs.configure_push("127.0.0.1", "93.170.12.5", 5600, cs.DEFAULT_CREDENTIALS, shell_for(impostor, known))
    finally:
        other.close()
    assert result["state"] == "unsafe"
    assert impostor["commands"] == [], "nothing is sent to an unknown device"


def test_real_ssh_reads_the_camera_facts(camera, tmp_path):
    import camera_inspect as ci

    camera["answers"] = {
        "cat /etc/os-release": 'NAME="OpenIPC"\nBUILD_OPTION="fpv"',
    }
    result = ci.inspect_camera("127.0.0.1", cs.DEFAULT_CREDENTIALS, shell_for(camera, tmp_path / "known"))
    assert result["state"] == "read"
    assert result["variant"] == "fpv"
    assert not any(c.startswith("cli -s") or c.startswith("killall") for c in camera["commands"]), "read only"


def test_real_ssh_pool_keeps_one_session_for_frequent_reads(camera, tmp_path):
    import camera_inspect as ci

    camera["answers"] = {"cat /etc/os-release": 'NAME="OpenIPC"\nBUILD_OPTION="fpv"'}
    pool = ci.InspectorPool(lambda _host: list(cs.DEFAULT_CREDENTIALS), shell_for(camera, tmp_path / "known"))
    try:
        for _ in range(4):
            assert pool.inspect("127.0.0.1")["variant"] == "fpv"
    finally:
        pool.close_all()
    assert camera["logins"] == 1, "frequent reads use one SSH login"
