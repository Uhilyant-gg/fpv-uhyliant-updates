"""SSH on port 22 (paramiko): root with the camera's password (our image: with a key in authorized_keys only); every command runs in the camera's file system with
its busybox shell (chroot), stdin, stdout, stderr and the exit code passed through as dropbear does. No SFTP (OpenIPC
has none either)."""

from __future__ import annotations

import signal
import socket
import subprocess
import threading
import time
from pathlib import Path

import logging

import paramiko

logging.getLogger("paramiko").setLevel(logging.CRITICAL)  # the station's port probes (connect, close) are no errors

ENV = {
    "PATH": "/usr/sbin:/usr/bin:/sbin:/bin",
    "HOME": "/root",
    "USER": "root",
    "LOGNAME": "root",
    "SHELL": "/bin/sh",
    "TERM": "dumb",
}


def host_key(path: Path) -> paramiko.PKey:
    """The camera's SSH key: kept, so the station's «trust on first use» knows it again after a restart."""
    if path.is_file():
        return paramiko.RSAKey(filename=str(path))
    key = paramiko.RSAKey.generate(2048)
    path.parent.mkdir(parents=True, exist_ok=True)
    key.write_private_key_file(str(path))
    return key


def _camera_signals():
    """A camera program starts with every signal at its default, even when this tool was started under nohup
    (an ignored HUP would be inherited, and majestic's «killall -1» reload could never be trapped)."""
    for number in (signal.SIGHUP, signal.SIGINT, signal.SIGQUIT):
        signal.signal(number, signal.SIG_DFL)


def run_in_camera(camera, command: str, peer=("0.0.0.0", 0)) -> subprocess.Popen:
    env = dict(ENV, SSH_CLIENT=f"{peer[0]} {peer[1]} 22", SSH_CONNECTION=f"{peer[0]} {peer[1]} {camera.ip} 22")
    return subprocess.Popen(
        ["chroot", str(camera.root), "/bin/sh", "-c", command],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=env,
        cwd="/",
        start_new_session=True,
        preexec_fn=_camera_signals,
    )


def _pump_out(stream, send):
    try:
        while True:
            data = stream.read1(65536)
            if not data:
                break
            send(data)
    except (OSError, ValueError, EOFError):
        pass


def _pump_in(channel, stdin):
    try:
        while True:
            data = channel.recv(65536)
            if not data:
                break
            stdin.write(data)
            stdin.flush()
    except (OSError, ValueError, EOFError):
        pass
    finally:
        try:
            stdin.close()
        except OSError:
            pass


def execute(camera, channel, command: str, peer):
    camera.note_ssh(command)
    try:
        process = run_in_camera(camera, command, peer)
    except OSError:
        channel.send_exit_status(127)
        channel.close()
        return
    out = threading.Thread(target=_pump_out, args=(process.stdout, channel.sendall), daemon=True)
    err = threading.Thread(target=_pump_out, args=(process.stderr, channel.sendall_stderr), daemon=True)
    threading.Thread(target=_pump_in, args=(channel, process.stdin), daemon=True).start()
    out.start()
    err.start()
    code = process.wait()
    # A child left in the background (… &) may hold the output open: as dropbear, do not wait for it long.
    out.join(1.0)
    err.join(0.2)
    try:
        channel.send_exit_status(code)
        channel.shutdown_write()
        channel.close()
    except (OSError, EOFError, paramiko.SSHException):
        pass


class CameraServer(paramiko.ServerInterface):
    def __init__(self, camera, peer):
        self.camera, self.peer = camera, peer

    def get_allowed_auths(self, username):
        # Our image (camera.ours): SSH keys only, no password login at all.
        return "publickey" if getattr(self.camera, "ours", False) else "password"

    def check_auth_password(self, username, password):
        ok = username == "root" and self.camera.login_matches(password)
        self.camera.note_login(username, ok)
        return paramiko.AUTH_SUCCESSFUL if ok else paramiko.AUTH_FAILED

    def check_auth_publickey(self, username, key):
        ok = username == "root" and getattr(self.camera, "ours", False) and self.camera.key_allowed(key)
        self.camera.note_login(f"{username} (key)", ok)
        return paramiko.AUTH_SUCCESSFUL if ok else paramiko.AUTH_FAILED

    def check_channel_request(self, kind, chanid):
        return paramiko.OPEN_SUCCEEDED if kind == "session" else paramiko.OPEN_FAILED_ADMINISTRATIVELY_PROHIBITED

    def check_channel_exec_request(self, channel, command):
        text = command.decode("utf-8", "replace") if isinstance(command, bytes) else str(command)
        threading.Thread(target=execute, args=(self.camera, channel, text, self.peer), daemon=True).start()
        return True

    def check_channel_pty_request(self, *args):
        return True

    def check_channel_shell_request(self, channel):
        threading.Thread(target=execute, args=(self.camera, channel, "/bin/sh -i", self.peer), daemon=True).start()
        return True

    def check_channel_env_request(self, channel, name, value):
        return False


class SshServer:
    def __init__(self, camera, key: paramiko.PKey, host, port=22):
        self.camera, self.key = camera, key
        self.sock = socket.socket(socket.AF_INET6 if ":" in str(host) else socket.AF_INET, socket.SOCK_STREAM)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind((host, port))
        self.sock.listen(16)
        self.transports: list[paramiko.Transport] = []
        threading.Thread(target=self._accept, name="ssh", daemon=True).start()

    def _accept(self):
        while True:
            try:
                client, peer = self.sock.accept()
            except OSError:
                return
            self.camera.note_connect(peer)
            if getattr(self.camera, "cut", False):
                threading.Thread(target=self._silent, args=(client,), daemon=True).start()
                continue
            threading.Thread(target=self._session, args=(client, peer), daemon=True).start()

    def _silent(self, client):
        """The link is cut (console «обрив»): the connection is never answered while it lasts, then closed."""
        while getattr(self.camera, "cut", False):
            time.sleep(0.2)
        client.close()

    def drop_sessions(self):
        """The link was cut: the sessions open now die (the station's side times out or sees them closed)."""
        for transport in list(self.transports):
            transport.close()

    def _session(self, client, peer):
        transport = paramiko.Transport(client)
        transport.local_version = "SSH-2.0-dropbear_2022.83"
        transport.add_server_key(self.key)
        self.transports.append(transport)
        try:
            transport.start_server(server=CameraServer(self.camera, peer))
            channels = []  # kept: paramiko closes a channel nobody holds
            while transport.is_active():
                channel = transport.accept(1.0)
                channels = [c for c in channels if not c.closed]
                if channel is not None:
                    channels.append(channel)
        except (paramiko.SSHException, EOFError, OSError):
            pass
        finally:
            transport.close()
            if transport in self.transports:
                self.transports.remove(transport)

    def close(self):
        try:
            self.sock.shutdown(socket.SHUT_RDWR)  # wakes the accept() waiting in its thread
        except OSError:
            pass
        try:
            self.sock.close()
        except OSError:
            pass
        for transport in list(self.transports):
            transport.close()
