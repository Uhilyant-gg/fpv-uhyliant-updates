"""Log in to a camera over SSH; point Uhiles' video (Waybeam) at the station (camera_outgoing).

The station logs in over its own link to the camera (LAN, WireGuard, IPv6). Commands are built only
from validated values (an IPv4 address or host name, a port number), never from
free text, and only a fixed set of commands is ever sent.

Host keys: on the first connection to a camera on a private address the key is
remembered (trust on first use); afterwards a different key is refused. The key is also pinned to the saved
camera itself (HostPins, audit 2026-12-15 B2): the same camera found at another address must show the same key,
so a camera record pointed at someone else's SSH never gets the station's passwords there.
"""

from __future__ import annotations

import contextlib
import ipaddress
import os
import re
import threading
import time
from pathlib import Path
from typing import Callable, Iterable

import camera_journal
import camera_pace
import json_store
import camera_outgoing
import connection_profiles as cp

DEFAULT_CREDENTIALS = (("root", "12345"),)  # OpenIPC factory password (a camera still to be flashed)
CODEC_FROM_CAMERA = {"h264": "h264", "h265": "h265", "hevc": "h265", "avc": "h264"}

MESSAGES = {
    "configured": "Камеру налаштовано: вона надсилатиме відео на станцію.",
    "already": "Камера вже надсилає відео на станцію.",
    # Where the password is typed: the home card's «Ввести пароль» (camera_add.start: «Введіть пароль камери»).
    "no-access": "Не вдалося увійти в камеру: на ній інший пароль. На головному екрані натисніть під камерою "
    "«Ввести пароль».",
    "unsafe": "Камера відповіла іншим ключем, ніж раніше. З міркувань безпеки налаштування не змінено.",
    "unreachable": "Камера недоступна в локальній мережі. Налаштування застосуються, коли вона з’явиться.",
    "failed": "Камера не прийняла налаштування. Перевірте, що на ній прошивка Uhiles.",
    "foreign": "Камерою зараз керує інша станція: її відео не чіпаю.",
    "starting": "Камера ще запускає відео — повторюю за кілька секунд.",
}
# camera_outgoing.set_command's exit codes that mean «Waybeam is not up yet», not a refusal (bench 2026-12-11: a
# camera 3 s after its reboot answered 3, the next try came a minute later and the picture 73 s after the camera was
# back; the message blamed the firmware): 3 = Waybeam not running yet, 4 = running, its HTTP API not answering yet.
STARTING_CODES = (3, 4)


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


def setup_commands(target: str, me: str = "") -> list[str]:
    """Waybeam's outgoing.server = the station's address, set live (camera_outgoing: never a Waybeam restart)."""
    if not re.fullmatch(camera_outgoing.TARGET_PATTERN, target):
        raise ValueError("target-invalid")
    return [camera_outgoing.set_command(target, me)]


READ_COMMANDS = {
    "outgoing": camera_outgoing.READ_COMMAND,
    "codec": f"json_cli -g .video0.codec -i {camera_outgoing.OWN_CONFIG}",
}


class HostPins:
    """Each saved camera's SSH host key («type base64»), whatever address it is at (audit 2026-12-15, B2).

    ``device_of(host)`` names the saved camera at an address ('' for an address that is no saved camera: a camera
    being added, its key is pinned once it is saved and logged into again)."""

    def __init__(self, path: Path, device_of: Callable[[str], str]):
        self.path = Path(path)
        self.device_of = device_of
        self._lock = threading.Lock()
        data = json_store.read_json(self.path, {})
        self._pins = {str(k): str(v) for k, v in (data.get("pins") or {}).items()} if isinstance(data, dict) else {}

    @staticmethod
    def line(key) -> str:
        return f"{key.get_name()} {key.get_base64()}"

    def _device(self, host) -> str:
        try:
            return str(self.device_of(str(host or "")) or "")
        except Exception:  # noqa: BLE001 - no device known = no pin, never a failed login because of it
            return ""

    def pinned(self, host) -> str:
        device = self._device(host)
        with self._lock:
            return self._pins.get(device, "") if device else ""

    def verdict(self, host, key) -> str:
        """'ok' (the pinned key or no pin yet) or 'other' (this camera had another key)."""
        pinned = self.pinned(host)
        return "other" if pinned and pinned != self.line(key) else "ok"

    def remember(self, host, key) -> None:
        device = self._device(host)
        if not device:
            return
        line = self.line(key)
        with self._lock:
            if self._pins.get(device) == line:
                return
            self._pins[device] = line
            try:
                json_store.write_json_atomic(self.path, {"pins": dict(self._pins)}, indent=1)
            except OSError:
                pass

    def forget(self, host) -> None:
        """The camera was flashed from scratch by this station: its new key is expected."""
        device = self._device(host)
        with self._lock:
            if device and self._pins.pop(device, None) is not None:
                try:
                    json_store.write_json_atomic(self.path, {"pins": dict(self._pins)}, indent=1)
                except OSError:
                    pass

    def prepare(self, host_keys, host, port=22) -> None:
        """A key remembered for this ADDRESS that is not the camera's pinned key is dropped from this login's list, so
        the policy below sees the address as new and checks the pin before any password is sent."""
        pinned = self.pinned(host)
        if not pinned:
            return
        for name in (host, f"[{host}]:{port}"):
            keys = host_keys.lookup(name) if hasattr(host_keys, "lookup") else None
            if keys and not any(f"{k.get_name()} {k.get_base64()}" == pinned for k in keys.values()):
                try:
                    del host_keys[name]
                except (KeyError, TypeError):
                    pass


# The station's pins (startup_cameras sets them; None in tests and tools: address-only trust as before).
HOST_PINS: HostPins | None = None


def load_known_hosts(client, path):
    """Read the cameras' known keys. A damaged file (cut by a power loss, zero-filled) used to block SSH to every
    camera, and the message blamed the camera (audit 2.1.48, S11): it is set aside and the keys are learnt again
    (the pinned keys, HOST_PINS, are kept apart and still guard a camera already known)."""
    try:
        client.load_host_keys(str(path))
        return True
    except Exception:  # noqa: BLE001 - whatever the file holds, a login must still be possible
        try:
            os.replace(str(path), str(path) + ".damaged")
        except OSError:
            pass
        client._host_keys_filename = None  # paramiko reads this file again before it saves: it is gone now
        return False


def trust_on_first_use_policy():
    """Accept an unknown host key only for a camera on a private network, and only the first time.

    A host whose key is already remembered never reaches this policy: paramiko refuses a changed
    key itself (BadHostKeyException). Any other unknown host is refused.
    """
    import paramiko

    class PinnedKeyMismatch(paramiko.SSHException):
        pass

    class TrustOnFirstUse(paramiko.MissingHostKeyPolicy):
        def missing_host_key(self, client, hostname, key):
            host = hostname[1:].split("]:", 1)[0] if hostname.startswith("[") else hostname
            try:
                private = ipaddress.ip_address(host).is_private
            except ValueError:
                private = False
            if not private:
                raise paramiko.SSHException("unknown host key")
            pins = HOST_PINS
            if pins is not None and pins.verdict(host, key) == "other":
                raise PinnedKeyMismatch(host)  # this camera had another key: someone else answers at this address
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
# Refusals in a row on one camera, whatever the login (Тести 2.1.3: in the first seconds after the update's reboot the
# camera refused the station ~3 times a second, «1 fails» in its log, from several pollers each with its own login):
# the next login to it waits its turn, one at a time, BACKOFF_FIRST_S, then twice as long after each refusal, up to
# BACKOFF_MAX_S. A login it takes clears it; forgotten BACKOFF_FORGET_S after the last refusal. Worker threads only.
BACKOFF_FIRST_S = 1.0
BACKOFF_MAX_S = 8.0
BACKOFF_FORGET_S = 60.0
_streak: dict = {}  # host → (refusals in a row, clock() of the last one)
_next_slot: dict = {}  # host → clock() the next waiting login may start
_taken: dict = {}  # host → the mark of the key the camera took last: offered first (in memory only)
_round = threading.local()  # .refused: a key was refused in this thread's key_round, the next key goes at once
clock = time.monotonic
sleep = time.sleep


def _login_mark(host, username, secret) -> tuple:
    """Which login this is (in memory only, like the login itself). A key by its public part: the station has several
    (this PC's own, the account's, older ones), and one refused says nothing about the next (trial 2.1.54, 2026-12-26:
    the PC's key was refused, the account's was then never tried and the camera could not be opened)."""
    pkey = getattr(secret, "pkey", None)
    if pkey is not None:
        return (host, username, "key", pkey.get_base64())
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
        host = mark[0]
        if _taken.get(host) == mark:
            _taken.pop(host, None)
        count, at = _streak.get(host, (0, 0.0))
        now = clock()
        if mark[2] == "key" and getattr(_round, "refused", None) is not None:
            if _round.refused:  # the station's several keys in one round are one refusal, not a growing wait
                _streak[host] = (max(count, 1), now)
                return
            _round.refused = True
        _streak[host] = ((count if now - at <= BACKOFF_FORGET_S else 0) + 1, now)


def _backoff(host, mark=None) -> float:
    """Seconds this login waits before it may try the camera (0 = at once): after refusals, one at a time."""
    if threading.current_thread() is threading.main_thread():
        return 0.0
    if mark is not None and mark[2] == "key" and getattr(_round, "refused", None):
        return 0.0  # the station's next key in the same round; a password always waits its turn
    with _refused_lock:
        count, at = _streak.get(host, (0, 0.0))
        now = clock()
        if not count or now - at > BACKOFF_FORGET_S:
            return 0.0
        gap = min(BACKOFF_MAX_S, BACKOFF_FIRST_S * 2 ** (count - 1))
        slot = max(at + gap, _next_slot.get(host, 0.0), now)
        _next_slot[host] = slot + gap
        return slot - now


@contextlib.contextmanager
def key_round():
    """One round through the logins of one camera: the station's several keys count as one refusal in it."""
    before, _round.refused = getattr(_round, "refused", None), False
    try:
        yield
    finally:
        _round.refused = before


def key_taken_first(host, credentials) -> list:
    """These logins, the key this camera took last in front (which key a camera knows is proven only by a login: the
    record's note may be older, or say only that the station lists are there)."""
    logins = [tuple(x) for x in credentials]
    with _refused_lock:
        taken = _taken.get(host)
    if taken is None:
        return logins
    return sorted(logins, key=lambda x: _login_mark(host, x[0], x[1]) != taken)


def _note_taken(host, mark=None):
    with _refused_lock:
        if mark is not None and mark[2] == "key":
            _taken[host] = mark
        _streak.pop(host, None)
        _next_slot.pop(host, None)


def forget_refused(host, username, secret):
    """The camera has just been given this password (camera_passwords.ensure_now): its earlier refusal no longer holds,
    so it is tried at once."""
    with _refused_lock:
        _refused.pop(_login_mark(host, username, secret), None)


def forget_refusals():
    """For the tests."""
    with _refused_lock:
        _refused.clear()
        _taken.clear()
        _streak.clear()
        _next_slot.clear()


class CameraShell:
    """One SSH session to a camera (paramiko), with trust-on-first-use host keys. A login the camera refused
    is refused here for REFUSED_PAUSE_S without connecting: every poller used to try it again every few seconds,
    and each try costs the single-core camera a whole SSH handshake (2026-12-07, our firmware)."""

    def __init__(
        self,
        host: str,
        username: str,
        password: str,
        known_hosts: Path,
        client_factory=None,
        timeout=10,
        port=22,
        other_logins=(),
    ):
        self.other_logins = list(other_logins)  # tried in turn when the camera refuses the first one
        self.host, self.username, self.password, self.port = host, username, password, port
        self.known_hosts = Path(known_hosts)
        self.client_factory = client_factory
        self.timeout = timeout
        self.client = None

    def __enter__(self):
        if not self.other_logins:
            return self._enter()
        with key_round():
            logins = key_taken_first(self.host, [(self.username, self.password), *self.other_logins])
            for at, (self.username, self.password) in enumerate(logins, 1):
                try:
                    return self._enter()
                except SetupError as error:
                    if error.state != "no-access" or at == len(logins):
                        raise

    def _enter(self):
        # Only cameras on the station's own networks: the local LAN or the WireGuard tunnel (private addresses).
        if not ipaddress.ip_address(self.host).is_private:
            raise SetupError("unreachable")
        mark = _login_mark(self.host, self.username, self.password)
        if not self.client_factory and _refused_recently(mark):
            raise SetupError("no-access")
        wait = 0.0 if self.client_factory else _backoff(self.host, mark)
        if wait > 0:
            sleep(wait)
            if _refused_recently(mark):  # refused meanwhile by another poller's try of this same login
                raise SetupError("no-access")
        if self.client_factory:
            client = self.client_factory()
        else:
            import paramiko

            client = paramiko.SSHClient()
            if self.known_hosts.exists():
                load_known_hosts(client, self.known_hosts)
            if HOST_PINS is not None:
                HOST_PINS.prepare(client.get_host_keys(), self.host, self.port)
            client.set_missing_host_key_policy(trust_on_first_use_policy())
        try:
            # A station_ssh_key.KeyLogin in place of the password: our firmware takes keys only.
            pkey = getattr(self.password, "pkey", None)
            with camera_pace.turn(self.host):  # a young camera: one login or command at a time, spaced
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
            if name in ("BadHostKeyException", "PinnedKeyMismatch"):
                camera_journal.note(self.host, self._login_text(), "чужий ключ камери", answered=True)
                raise SetupError("unsafe") from None
            if name in ("AuthenticationException", "BadAuthenticationType"):
                # Its thread says which of the station's tools asked (trial 2.1.54-rc1: 19 refusals nobody could name).
                who = threading.current_thread().name
                camera_journal.note(self.host, self._login_text(), "вхід не прийнято · " + who, answered=True)
                if not self.client_factory:
                    _note_refused(mark)
                raise SetupError("no-access") from None
            camera_journal.note(self.host, self._login_text(), "не відповідає: " + name)
            raise SetupError("unreachable") from None
        if not self.client_factory:
            _note_taken(self.host, mark)
            try:
                self.known_hosts.parent.mkdir(parents=True, exist_ok=True)
                client.save_host_keys(str(self.known_hosts))
            except OSError:
                pass  # a full disk: the login itself worked, the camera's key is learnt again next time
            pins = HOST_PINS
            transport = client.get_transport() if pins is not None else None
            if transport is not None:
                pins.remember(self.host, transport.get_remote_server_key())
        self.client = client
        # Who logged in (its thread's name: «fc-link», «starlink-dish», «camera-photo»…): repeated logins in the flight
        # recorder name their caller (2.1.2: a login every ~10 s, its caller had to be guessed).
        camera_journal.note(self.host, self._login_text(), "так · " + threading.current_thread().name, answered=True)
        if not self.client_factory and camera_pace.needs_look(self.host):
            self._look_uptime()
        return self

    def _look_uptime(self):
        """How long the camera has been up (nothing told it lately): a young one gets its commands spaced."""
        try:
            _stdin, stdout, _stderr = self.client.exec_command(camera_pace.UPTIME_COMMAND, timeout=self.timeout)
            camera_pace.note_uptime(self.host, stdout.read().decode("ascii", "replace").strip())
        except Exception:  # noqa: BLE001 - only a hint
            pass

    def _login_text(self) -> str:
        return "SSH: вхід " + ("ключем станції" if getattr(self.password, "pkey", None) is not None else "паролем")

    def run(self, command: str) -> tuple[int, str]:
        started = time.monotonic()
        try:
            with camera_pace.turn(self.host):
                started = time.monotonic()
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
        with camera_pace.turn(self.host):
            self._put(path, tmp, data, mode, progress)

    def _put(self, path, tmp, data, mode, progress):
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

    def get(self, path: str, size: int, progress=None) -> bytes:
        """Reads a file (or a flash partition, /dev/mtdN) from the camera through the shell: at most size bytes.
        progress(got) is told after every piece (camera_flash_backup: «Зберігаю копію флешки · N %»)."""
        camera_journal.note(self.host, f"читання {path} ({size} Б)", "")
        with camera_pace.turn(self.host):
            _stdin, stdout, _stderr = self.client.exec_command(f"cat {path}", timeout=self.timeout * 6)
            out = bytearray()
            while len(out) < size:
                piece = stdout.read(min(PUT_PIECE, size - len(out)))
                if not piece:
                    break
                out += piece
                if progress is not None:
                    progress(len(out))
            code = exit_status(stdout.channel, self.timeout * 6)
        if code != 0:
            raise OSError(f"could not read {path}")
        return bytes(out)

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
    if HOST_PINS is not None:
        HOST_PINS.forget(host)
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
    with key_round():
        return _with_camera(host, key_taken_first(host, credentials), shell, action)


def _with_camera(host, credentials, shell, action) -> dict:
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
    me: str = "",
) -> dict:
    """Point the camera's outgoing stream at ``address:port``. Never raises. ``me``: this station's id on the camera; one
    that another station flies is left alone («foreign», camera_outgoing.guard)."""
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
        for command in setup_commands(target, me):
            code, _ = session.run(command)
            if code in STARTING_CODES:
                return {"state": "starting", "message": MESSAGES["starting"]}
            if code == camera_outgoing.FOREIGN_CODE:
                return {"state": "foreign", "message": MESSAGES["foreign"]}
            if code != 0:
                return {"state": "failed", "message": MESSAGES["failed"]}
        return {"state": "configured", "message": MESSAGES["configured"], "codec": codec, "target": target}

    with camera_pace.first(host):  # the picture too goes before the side questions
        return with_camera(host, credentials, shell, apply)
