"""A photo from the camera itself (owner, 2026-12-09: «це фото можна зробити замість останнього кадру»).

When the video is lost the station shows the last decoded frame at once; then it asks the camera for a JPEG made by
its own encoder (Waybeam's /api/v1/snapshot.jpg: the MJPEG channel on the same picture as the video, encoded only
on request, so the live video pays nothing while nobody asks). The encoder's HTTP API listens on the camera's
127.0.0.1 only: the request goes through the station's SSH login (a direct-tcpip channel, no command run).

A camera whose image has the snapshot switched off answers 503, an older one 404: no photo, the video frame stays.
"""

from __future__ import annotations

import socket

PATH = "/api/v1/snapshot.jpg"
PORT = 80
MAX_BYTES = 4 * 1024 * 1024  # a 1080p JPEG at q90 is ≈0.5 MB
TIMEOUT_S = 6.0  # Waybeam waits ≤1.5 s for a frame of the MJPEG channel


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
