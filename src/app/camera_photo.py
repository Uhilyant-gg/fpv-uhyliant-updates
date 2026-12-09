"""A photo from the camera itself (owner, 2026-12-09: «це фото можна зробити замість останнього кадру»).

When the video is lost the station shows the last decoded frame at once; then it asks the camera for a JPEG made by
its own encoder (Waybeam's /api/v1/snapshot.jpg: the MJPEG channel on the same picture as the video, encoded only
on request, so the live video pays nothing while nobody asks). The encoder's HTTP API listens on the camera's
127.0.0.1 only: the request goes through the station's SSH login (a direct-tcpip channel, no command run).

A camera whose image has the snapshot switched off answers 503, an older one 404: no photo, the video frame stays.

The photo is asked again every 10 s while the video stays lost: one SSH login kept between them (KeptLogin), closed
KEEP_S after the last photo (2.1.2 on the owner's drone, 2026-12-09: a new login every 10 s the whole time the video
was gone).
"""

from __future__ import annotations

import socket
import threading

PATH = "/api/v1/snapshot.jpg"
PORT = 80
MAX_BYTES = 4 * 1024 * 1024  # a 1080p JPEG at q90 is ≈0.5 MB
TIMEOUT_S = 6.0  # Waybeam waits ≤1.5 s for a frame of the MJPEG channel
KEEP_S = 30.0  # the login kept this long after the last photo (link_monitor asks every 10 s while the video is lost)


def parse(raw: bytes) -> bytes | None:
    """The JPEG out of a raw HTTP answer, or None (not 200, cut short, not a JPEG)."""
    head, sep, body = raw.partition(b"\r\n\r\n")
    if not sep:
        return None
    lines = head.split(b"\r\n")
    status = lines[0].split()
    if len(status) < 2 or status[1] != b"200":
        return None
    for line in lines[1:]:
        name, _, value = line.partition(b":")
        if name.strip().lower() == b"content-length":
            try:
                length = int(value.strip())
            except ValueError:
                return None
            if len(body) < length:
                return None
            body = body[:length]
    if not body.startswith(b"\xff\xd8"):
        return None
    return body


def fetch(shell, timeout: float = TIMEOUT_S) -> bytes | None:
    """One photo through ``shell`` (camera_setup.CameraShell, logged in); None when the camera gives none."""
    channel = shell.open_tcp("127.0.0.1", PORT, timeout=timeout)
    try:
        channel.settimeout(timeout)
        channel.sendall(f"GET {PATH} HTTP/1.0\r\nHost: 127.0.0.1\r\nConnection: close\r\n\r\n".encode())
        raw = bytearray()
        want = None
        while len(raw) <= MAX_BYTES:
            try:
                chunk = channel.recv(65536)
            except (socket.timeout, TimeoutError):
                break
            if not chunk:
                break
            raw += chunk
            if want is None:
                want = _expected_size(raw)
            if want is not None and len(raw) >= want:
                break
        return parse(bytes(raw))
    finally:
        try:
            channel.close()
        except Exception:  # noqa: BLE001 - closing a dead channel
            pass


def _expected_size(raw: bytes) -> int | None:
    head, sep, _ = bytes(raw).partition(b"\r\n\r\n")
    if not sep:
        return None
    for line in head.split(b"\r\n")[1:]:
        name, _, value = line.partition(b":")
        if name.strip().lower() == b"content-length":
            try:
                return len(head) + 4 + int(value.strip())
            except ValueError:
                return None
    return None


def _alive(shell) -> bool:
    try:
        return bool(shell.client.get_transport().is_active())
    except Exception:  # noqa: BLE001 - no transport: not alive
        return False


class KeptLogin:
    """Photos through one SSH login kept between them: ``shell_for(host)`` (a camera_setup.CameraShell) is logged in
    once, used again while it is alive and the camera the same, and closed KEEP_S after the last photo (or at once
    when a photo fails on it)."""

    def __init__(self, shell_for, keep_s: float = KEEP_S, timer=threading.Timer):
        self._shell_for = shell_for
        self._keep_s = keep_s
        self._timer_factory = timer
        self._lock = threading.Lock()
        self._shell = None
        self._host = ""
        self._timer = None

    def fetch(self, host: str) -> bytes | None:
        with self._lock:
            if self._timer is not None:
                self._timer.cancel()
                self._timer = None
            shell, self._shell = self._shell, None
            if shell is not None and (self._host != host or not _alive(shell)):
                _exit(shell)
                shell = None
        if shell is None:
            shell = self._shell_for(host).__enter__()
        try:
            data = fetch(shell)
        except Exception:
            _exit(shell)  # a broken session is never kept
            raise
        with self._lock:
            if self._shell is not None:  # another photo kept its own meanwhile: one is enough
                _exit(shell)
            else:
                self._shell, self._host = shell, host
                self._timer = self._timer_factory(self._keep_s, self.close)
                self._timer.daemon = True
                self._timer.start()
        return data

    def close(self):
        with self._lock:
            shell, self._shell, self._host = self._shell, None, ""
            if self._timer is not None:
                self._timer.cancel()
                self._timer = None
        if shell is not None:
            _exit(shell)


def _exit(shell):
    try:
        shell.__exit__(None, None, None)
    except Exception:  # noqa: BLE001 - the SSH goodbye of a dead session
        pass
