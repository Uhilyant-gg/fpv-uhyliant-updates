"""Configure an OpenIPC camera over SSH so it sends video to the pilot's static IP.

Runs while the camera is on the station's local network. Commands are built only
from validated values (an IPv4 address or host name, a port number), never from
free text, and only a fixed set of commands is ever sent.

Host keys: on the first connection to a camera on a private address the key is
remembered (trust on first use); afterwards a different key is refused.
"""

from __future__ import annotations

import ipaddress
import re
import threading
import time
from pathlib import Path
from typing import Callable, Iterable

import camera_journal
import camera_outgoing
import connection_profiles as cp

DEFAULT_CREDENTIALS = (("root", "12345"),)  # OpenIPC factory password
CODEC_FROM_CAMERA = {"h264": "h264", "h265": "h265", "hevc": "h265", "avc": "h264"}

MESSAGES = {
    "configured": "Камеру налаштовано: вона надсилатиме відео на статичний IP пілота.",
    "already": "Камера вже надсилає відео на статичний IP пілота.",
    "no-access": "Не вдалося увійти в камеру. Введіть пароль камери в налаштуваннях.",
    "unsafe": "Камера відповіла іншим ключем, ніж раніше. З міркувань безпеки налаштування не змінено.",
    "unreachable": "Камера недоступна в локальній мережі. Налаштування застосуються, коли вона з’явиться.",
    "failed": "Камера не прийняла налаштування. Перевірте, що на ній прошивка OpenIPC.",
}


class SetupError(Exception):
    def __init__(self, state):
        super().__init__(state)
        self.state = state


def push_target(address: str, port: int) -> str:
    """udp://address:port for the camera's outgoing stream, from validated parts only."""
    if ":" in str(address or ""):
        host = "[" + cp.validate_address("starlink", address) + "]"  # our firmware's «IPv6» (Waybeam, firmware #15)
    else:
        host = cp.validate_address("static", address)
    port = int(port)
    if not 1024 <= port <= 65535:
        raise ValueError("port-invalid")
    return f"udp://{host}:{port}"


def setup_commands(target: str) -> list[str]:
    """majestic's outgoing.servers = [the station's address], then a reload (camera_outgoing)."""
    if not re.fullmatch(camera_outgoing.TARGET_PATTERN, target):
        raise ValueError("target-invalid")
    return [camera_outgoing.set_command(target), "killall -1 majestic"]


READ_COMMANDS = {
    "outgoing": camera_outgoing.READ_COMMAND,
    "codec": "cli -g .video0.codec",
}


def trust_on_first_use_policy():
    """Accept an unknown host key only for a camera on a private network, and only the first time.

    A host whose key is already remembered never reaches this policy: paramiko refuses a changed
    key itself (BadHostKeyException). Any other unknown host is refused.
    """
    import paramiko

    class TrustOnFirstUse(paramiko.MissingHostKeyPolicy):
        def missing_host_key(self, client, hostname, key):
            host = hostname[1:].split("]:", 1)[0] if hostname.startswith("[") else hostname
            try:
                private = ipaddress.ip_address(host).is_private
            except ValueError:
                private = False
            if not private:
                raise paramiko.SSHException("unknown host key")
            client.get_host_keys().add(hostname, key.get_name(), key)

    return TrustOnFirstUse()


def exit_status(channel, timeout: float) -> int:
    """The command's exit code, waiting at most ``timeout`` seconds (paramiko's own wait has no limit:
    a camera that stops answering would hang the worker forever)."""
    deadline = time.monotonic() + timeout
    while not channel.exit_status_ready():
        if time.monotonic() > deadline:
            try:
                channel.close()
            except Exception:  # noqa: BLE001
                pass
            raise TimeoutError("the camera did not finish the command in time")
        time.sleep(0.02)
    return channel.recv_exit_status()


REFUSED_PAUSE_S = 15.0  # a login the camera refused is not tried on it again this soon
PUT_PIECE = 65536  # put(): written in pieces of this size when progress is wanted
_refused: dict = {}
_refused_lock = threading.Lock()


def _login_mark(host, username, secret) -> tuple:
    """Which login this is (in memory only, like the login itself; the station's key by name)."""
    if getattr(secret, "pkey", None) is not None:
        return (host, username, "key")
    return (host, username, "password", secret)


def _refused_recently(mark) -> bool:
    with _refused_lock:
        until = _refused.get(mark, 0.0)
        if until and time.monotonic() < until:
            return True
        _refused.pop(mark, None)
        return False


def _note_refused(mark):
    with _refused_lock:
        if len(_refused) > 256:
            _refused.clear()
        _refused[mark] = time.monotonic() + REFUSED_PAUSE_S


class CameraShell:
    """One SSH session to a camera (paramiko), with trust-on-first-use host keys. A login the camera refused
    is refused here for REFUSED_PAUSE_S without connecting: every poller used to try it again every few seconds,
    and each try costs the single-core camera a whole SSH handshake (2026-12-07, our firmware)."""

    def __init__(
        self, host: str, username: str, password: str, known_hosts: Path, client_factory=None, timeout=10, port=22
    ):
        self.host, self.username, self.password, self.port = host, username, password, port
        self.known_hosts = Path(known_hosts)
        self.client_factory = client_factory
        self.timeout = timeout
        self.client = None

    def __enter__(self):
        # Only cameras on the station's own networks: the local LAN or ZeroTier (private IPv6).
        if not ipaddress.ip_address(self.host).is_private:
            raise SetupError("unreachable")
        mark = _login_mark(self.host, self.username, self.password)
        if not self.client_factory and _refused_recently(mark):
            raise SetupError("no-access")
        if self.client_factory:
            client = self.client_factory()
        else:
            import paramiko

            client = paramiko.SSHClient()
            if self.known_hosts.exists():
                client.load_host_keys(str(self.known_hosts))
            client.set_missing_host_key_policy(trust_on_first_use_policy())
        try:
            # A station_ssh_key.KeyLogin in place of the password: our firmware takes keys only.
            pkey = getattr(self.password, "pkey", None)
            client.connect(
                self.host,
                port=self.port,
                username=self.username,
                password=None if pkey is not None else self.password,
                pkey=pkey,
                timeout=self.timeout,
                auth_timeout=self.timeout,
                banner_timeout=self.timeout,
                allow_agent=False,
                look_for_keys=False,
            )
        except Exception as error:
            client.close()
            name = type(error).__name__
            if name == "BadHostKeyException":
                camera_journal.note(self.host, self._login_text(), "чужий ключ камери", answered=True)
                raise SetupError("unsafe") from None
            if name in ("AuthenticationException", "BadAuthenticationType"):
                camera_journal.note(self.host, self._login_text(), "вхід не прийнято", answered=True)
                if not self.client_factory:
                    _note_refused(mark)
                raise SetupError("no-access") from None
            camera_journal.note(self.host, self._login_text(), "не відповідає: " + name)
            raise SetupError("unreachable") from None
        if not self.client_factory:
            self.known_hosts.parent.mkdir(parents=True, exist_ok=True)
            client.save_host_keys(str(self.known_hosts))
        self.client = client
        camera_journal.note(self.host, self._login_text(), "так", answered=True)
        return self

    def _login_text(self) -> str:
        return "SSH: вхід " + ("ключем станції" if getattr(self.password, "pkey", None) is not None else "паролем")

    def run(self, command: str) -> tuple[int, str]:
        started = time.monotonic()
        try:
            _stdin, stdout, _stderr = self.client.exec_command(command, timeout=self.timeout)
            output = stdout.read().decode("utf-8", "replace").strip()
            code = exit_status(stdout.channel, self.timeout)
        except Exception as error:
            camera_journal.note(
                self.host,
                camera_journal.describe(command),
                f"помилка {type(error).__name__} за {round((time.monotonic() - started) * 1000)} мс",
            )
            raise
        camera_journal.note(
            self.host,
            camera_journal.describe(command),
            f"код {code} за {round((time.monotonic() - started) * 1000)} мс",
            answered=True,
        )
        return code, output

    def put(self, path: str, data: bytes, mode: int = 0o644, progress=None):
        """Writes a file on the camera through the shell (OpenIPC has no SFTP): a temp file, then moved.
        progress(sent, total) is told after every piece (the firmware's «Передаю прошивку · N %»)."""
        tmp = f"{path}.new"
        camera_journal.note(self.host, f"запис файлу {path} ({len(data)} Б)", "")
        stdin, stdout, _stderr = self.client.exec_command(
            f"cat > {tmp} && chmod {mode:o} {tmp} && mv {tmp} {path}", timeout=self.timeout * 6
        )
        if progress is None:
            stdin.write(data)
        else:
            view = memoryview(data)
            for at in range(0, len(data), PUT_PIECE):
                stdin.write(bytes(view[at : at + PUT_PIECE]))
                progress(min(at + PUT_PIECE, len(data)), len(data))
        stdin.flush()
        stdin.channel.shutdown_write()
        if exit_status(stdout.channel, self.timeout * 6) != 0:
            raise OSError(f"could not write {path}")

    def open_tcp(self, host: str, port: int, timeout=5.0):
        """A TCP channel from the camera to a device next to it (the Starlink dish)."""
        transport = self.client.get_transport()
        return transport.open_channel("direct-tcpip", (host, port), ("127.0.0.1", 0), timeout=timeout)

    def __exit__(self, *exc):
        self.client.close()
        return False


def forget_host(known_hosts: Path, host: str) -> bool:
    """The camera at this address was flashed from scratch by the station (camera_reflash / camera_flash): its
    new SSH key is expected, so the old one is forgotten (else every login says «unsafe»)."""
    path, host = Path(known_hosts), str(host or "").strip()
    if not host:
        return False
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return False
    names = {host, f"[{host}]:22"}
    keep = [line for line in lines if not (set(line.split(" ", 1)[0].split(",")) & names)]
    if len(keep) == len(lines):
        return False
    try:
        path.write_text("".join(line + "\n" for line in keep), encoding="utf-8")
    except OSError:
        return False
    return True


def with_camera(host: str, credentials: Iterable[tuple[str, str]], shell, action) -> dict:
    """Log in with the first working credentials and run ``action(session)``. Never raises."""
    last = "no-access"
    for username, password in credentials:
        if not password:
            continue
        try:
            with shell(host, username, password) as session:
                return action(session)
        except SetupError as error:
            last = error.state
            if last != "no-access":
                break
        except Exception:
            last = "failed"
            break
    return {"state": last, "message": MESSAGES[last]}


def configure_push(
    host: str,
    address: str,
    port: int,
    credentials: Iterable[tuple[str, str]],
    shell: Callable[[str, str, str], CameraShell],
) -> dict:
    """Point the camera's outgoing stream at ``address:port``. Never raises."""
    try:
        target = push_target(address, port)
    except ValueError:
        return {"state": "failed", "message": MESSAGES["failed"]}

    def apply(session):
        code, codec = session.run(READ_COMMANDS["codec"])
        codec = CODEC_FROM_CAMERA.get(codec.strip().strip('"').lower(), "") if code == 0 else ""
        _, outgoing = session.run(READ_COMMANDS["outgoing"])
        if camera_outgoing.parse(outgoing)["servers"] == [target]:
            return {"state": "already", "message": MESSAGES["already"], "codec": codec, "target": target}
        for command in setup_commands(target):
            code, _ = session.run(command)
            if code != 0 and not command.startswith("killall"):
                return {"state": "failed", "message": MESSAGES["failed"]}
        return {"state": "configured", "message": MESSAGES["configured"], "codec": codec, "target": target}

    return with_camera(host, credentials, shell, apply)


def join_zerotier(
    host: str,
    network_id: str,
    credentials: Iterable[tuple[str, str]],
    shell: Callable[[str, str, str], CameraShell],
) -> dict:
    """Put the camera into the group's ZeroTier network; returns its node ID. Never raises."""
    import zerotier_local

    try:
        network = zerotier_local.validate_network_id(network_id)
    except ValueError:
        return {"state": "failed", "message": MESSAGES["failed"]}

    def apply(session):
        code, info = session.run("zerotier-cli info")
        parts = info.split()
        if code != 0 or len(parts) < 3:
            return {"state": "missing", "message": "На камері немає ZeroTier."}
        try:
            node = zerotier_local.validate_node_id(parts[2])
        except ValueError:
            return {"state": "missing", "message": "На камері немає ZeroTier."}
        code, _ = session.run(f"zerotier-cli join {network}")
        if code != 0:
            return {"state": "failed", "message": MESSAGES["failed"]}
        return {"state": "joined", "node": node, "network": network}

    return with_camera(host, credentials, shell, apply)
