from __future__ import annotations

import socket
import subprocess
import sys
import threading

import pytest

import camera_setup
import station_ssh_key


class Vault:
    available = True

    def __init__(self):
        self.data = {}

    def get(self, key):
        return self.data.get(key)

    def put(self, key, value):
        self.data[key] = bytes(value)


def test_one_key_per_station_kept_only_in_the_store():
    vault = Vault()
    first = station_ssh_key.StationSshKey(vault).public_line()
    assert station_ssh_key.PUBLIC_LINE.fullmatch(first) and first.endswith(" uhyliant-station")
    assert list(vault.data) == ["station/ssh-key"] and len(vault.data["station/ssh-key"]) == 32
    assert station_ssh_key.StationSshKey(vault).public_line() == first  # the same key next start
    assert "station" in repr(station_ssh_key.StationSshKey(vault).login())


def test_no_store_no_key_and_a_broken_store_is_never_replaced():
    class Off:
        available = False

    assert station_ssh_key.StationSshKey(Off()).public_line() == ""
    assert not station_ssh_key.StationSshKey(Off()).login()

    class Broken(Vault):
        def get(self, key):
            raise OSError("locked")

    broken = Broken()
    assert station_ssh_key.StationSshKey(broken).public_line() == "" and broken.data == {}


def test_env_keys_only_plain_public_keys():
    line = station_ssh_key.StationSshKey(Vault()).public_line()
    other = station_ssh_key.StationSshKey(Vault()).public_line()
    assert station_ssh_key.env_keys([line, other, line]) == f"{line};{other}"
    for bad in ("ssh-rsa AAAA", line + "; reboot", line + "'", "", "ssh-ed25519 AAAA $(id)"):
        with pytest.raises(ValueError):
            station_ssh_key.env_keys([bad])


def test_camera_shell_logs_in_with_the_station_key_only(tmp_path):
    """A real SSH server (paramiko) that, like our firmware, takes this station's key and refuses passwords."""
    import paramiko

    vault = Vault()
    station = station_ssh_key.StationSshKey(vault)
    allowed = station.login().pkey
    host_key = paramiko.Ed25519Key(file_obj=__import__("io").StringIO(_host_key_text()))

    class Server(paramiko.ServerInterface):
        def get_allowed_auths(self, username):
            return "publickey"

        def check_auth_password(self, username, password):
            return paramiko.AUTH_FAILED

        def check_auth_publickey(self, username, key):
            ok = username == "root" and key.asbytes() == allowed.asbytes()
            return paramiko.AUTH_SUCCESSFUL if ok else paramiko.AUTH_FAILED

    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen(4)
    port = listener.getsockname()[1]

    served = []

    def serve():
        for _ in range(2):
            conn, _ = listener.accept()
            transport = paramiko.Transport(conn)
            transport.add_server_key(host_key)
            transport.start_server(server=Server())
            served.append(transport)

    threading.Thread(target=serve, daemon=True).start()
    known = tmp_path / "known"
    with camera_setup.CameraShell("127.0.0.1", "root", station.login(), known, port=port) as shell:
        assert shell.client.get_transport().is_authenticated()
    with pytest.raises(camera_setup.SetupError) as refused:
        with camera_setup.CameraShell("127.0.0.1", "root", "12345", known, port=port):
            pass
    assert refused.value.state == "no-access"
    listener.close()
    for transport in served:
        transport.close()


def _host_key_text():
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    return (
        Ed25519PrivateKey.generate()
        .private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.OpenSSH, serialization.NoEncryption())
        .decode()
    )


def test_the_cameras_list_of_station_keys():
    """Audit 2026-12-15, №5: the group's keys on the camera, this station's own always first, each key once."""
    import station_ssh_key as sk

    own = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOwn uhyliant-station"
    other = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOther uhyliant-station"
    assert sk.wanted_keys(
        [other, own, "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOwn another-comment", "x'; reboot"], own
    ) == [
        own,
        other,
    ]
    assert sk.wanted_keys([other], "") == [], "no own key: nothing written (never a camera this station cannot reach)"
    assert sk.same_keys(f"{other}\n{own}\n", [own, other])
    assert not sk.same_keys(f"{own}\n", [own, other])
    command = sk.camera_keys_command([own, other])
    assert command.endswith("&& /usr/bin/uhkeys apply") and f"'{own}' '{other}'" in command
    import pytest

    with pytest.raises(ValueError):
        sk.camera_keys_command([own, "x'; reboot"])
    with pytest.raises(ValueError):
        sk.camera_keys_command([])  # the camera answers 0 to an empty list and takes nobody away


@pytest.mark.skipif(sys.platform == "win32", reason="needs a shell")
@pytest.mark.parametrize("before", ("old key", None))
@pytest.mark.parametrize("code", (0, 1, 5, 77))
def test_the_new_key_list_stays_whatever_the_camera_answers(tmp_path, code, before):
    """The camera lets the new keys in and finishes by this list later; its answer says whether it is done."""
    sk, own = station_ssh_key, "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOwn uhyliant-station"
    keys, tool = tmp_path / "etc/uhyliant/station_keys", tmp_path / "uhkeys"
    keys.parent.mkdir(parents=True)
    if before:
        keys.write_text(before)
    tool.write_text(f"#!/bin/sh\nexit {code}\n")
    tool.chmod(0o755)
    command = sk.camera_keys_command([own]).replace("/etc/uhyliant", str(keys.parent))
    done = subprocess.run(["sh", "-c", command.replace("/usr/bin/uhkeys", str(tool))], timeout=10)
    assert done.returncode == code
    assert keys.read_text().strip() == own and [x.name for x in keys.parent.iterdir()] == ["station_keys"]
