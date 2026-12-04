"""A small read-only TFTP server (RFC 1350, block size option RFC 2348) for the camera's boot loader.

It serves only the files given to it, from memory, and only while the camera is being flashed; nothing on the
PC's disk is reachable through it. U-Boot's `tftpboot` asks for a file by name and the station sends it.
"""

from __future__ import annotations

import socket
import struct
import threading

RRQ, DATA, ACK, ERROR, OACK = 1, 3, 4, 5, 6
DEFAULT_BLOCK = 512
MAX_BLOCK = 1468  # fits one Ethernet frame
RETRIES = 6


class TftpServer:
    def __init__(self, files: dict[str, bytes], host: str, port: int = 69, timeout: float = 1.5):
        """`host`: the PC's own address on the camera's network (never every interface)."""
        self._files = dict(files)
        self._timeout = timeout
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._sock.bind((host, port))
        self._sock.settimeout(0.3)
        self.port = self._sock.getsockname()[1]
        self.sent: dict[str, int] = {}  # name → bytes sent (progress)
        self.done: list[str] = []
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._serve, name="tftp", daemon=True)

    def start(self):
        self._thread.start()
        return self

    def stop(self):
        self._stop.set()
        self._thread.join(2)
        self._sock.close()

    def _serve(self):
        while not self._stop.is_set():
            try:
                packet, peer = self._sock.recvfrom(2048)
            except socket.timeout:
                continue
            except OSError:
                return
            if len(packet) < 4 or struct.unpack("!H", packet[:2])[0] != RRQ:
                continue
            parts = packet[2:].split(b"\0")
            name = parts[0].decode("latin-1").lstrip("/")
            options = {
                parts[i].decode("latin-1").lower(): parts[i + 1].decode("latin-1") for i in range(2, len(parts) - 1, 2)
            }
            threading.Thread(target=self._send, args=(name, options, peer), daemon=True).start()

    def _send(self, name, options, peer):
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.settimeout(self._timeout)
        try:
            data = self._files.get(name)
            if data is None:
                sock.sendto(struct.pack("!HH", ERROR, 1) + b"File not found\0", peer)
                return
            block = DEFAULT_BLOCK
            if "blksize" in options:
                try:
                    block = max(8, min(MAX_BLOCK, int(options["blksize"])))
                except ValueError:
                    block = DEFAULT_BLOCK
                oack = struct.pack("!H", OACK) + b"blksize\0" + str(block).encode() + b"\0"
                if "tsize" in options:
                    oack += b"tsize\0" + str(len(data)).encode() + b"\0"
                if not self._exchange(sock, peer, oack, 0):
                    return
            number = 1
            offset = 0
            while True:
                chunk = data[offset : offset + block]
                packet = struct.pack("!HH", DATA, number & 0xFFFF) + chunk
                if not self._exchange(sock, peer, packet, number & 0xFFFF):
                    return
                offset += len(chunk)
                self.sent[name] = offset
                if len(chunk) < block:
                    self.done.append(name)
                    return
                number += 1
        finally:
            sock.close()

    def _exchange(self, sock, peer, packet, number) -> bool:
        for _ in range(RETRIES):
            sock.sendto(packet, peer)
            try:
                while True:
                    reply, addr = sock.recvfrom(2048)
                    if addr != peer or len(reply) < 4:
                        continue
                    op, got = struct.unpack("!HH", reply[:4])
                    if op == ERROR:
                        return False
                    if op == ACK and got == number:
                        return True
            except socket.timeout:
                continue
        return False


def local_address_towards(camera_ip: str) -> str:
    """The PC's own address on the way to the camera (for U-Boot's serverip)."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect((camera_ip, 9))
        return s.getsockname()[0]
    finally:
        s.close()
