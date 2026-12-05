"""Does the camera's UDP really get in to this PC? A real test on the ground (owner, 2026-12-05, ★8).

Reading the Windows Firewall rule (firewall_rule.video_rule_state) only says whether our rule is there: a disabled
rule, a block rule above it or another firewall still stop the video, and pushed video has no TCP to fall back to.
So, on the ground, when the active camera answers on the local network, the station opens a UDP port of its own,
asks the camera over SSH to send one small packet to it (`nc -u`), and waits two seconds:

- arrived → «ok»: the firewall lets this program's UDP in;
- did not arrive while the camera did send → «blocked»: «Дозволити UDP» on the home screen (Windows asks once);
- the camera could not send (no login, no `nc`) → «unknown»: nothing is said, the rule check stays.

Never in flight (no SSH then); again every 10 minutes when fine, every minute while blocked, and at once after
«Дозволити UDP».
"""

from __future__ import annotations

import ipaddress
import secrets
import socket
import threading
import time

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot

CHECK_MS = 5000
OK_EVERY_S = 600.0
BLOCKED_EVERY_S = 60.0
UNKNOWN_EVERY_S = 300.0
WAIT_S = 2.0


def probe_command(address, port, nonce):
    """The camera's shell: one UDP packet to this PC. 127 = no `nc` there."""
    ipaddress.IPv4Address(address)  # only an address, never anything a shell could read as more
    return f"printf 'UHUDP{nonce}' | nc -u -w1 {address} {int(port)} >/dev/null 2>&1; echo $?"


def route_source(host):
    """This PC's address on the way to ``host`` (no packet is sent)."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.connect((host, 9))
            return probe.getsockname()[0]
    except OSError:
        return ""


def run_check(host, send, source=route_source, wait_s=WAIT_S):
    """'ok' / 'blocked' / 'unknown'. ``send(host, address, port, nonce)`` → True when the camera sent the packet."""
    try:
        ip = ipaddress.IPv4Address(source(host) or "")
    except ValueError:
        return "unknown"
    if ip.is_unspecified:
        return "unknown"  # never every network of the PC, only the one towards the camera
    address = str(ip)
    nonce = secrets.token_hex(6)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.bind((address, 0))  # only the address the camera is told to send to, not every network of the PC
        sock.settimeout(0.2)
        port = sock.getsockname()[1]
        try:
            sent = send(host, address, port, nonce)
        except Exception:  # noqa: BLE001 - the camera could not be asked: nothing is known
            sent = False
        if not sent:
            return "unknown"
        end = time.monotonic() + wait_s
        while time.monotonic() < end:
            try:
                data, _ = sock.recvfrom(256)
            except OSError:
                continue
            if data.startswith(b"UHUDP" + nonce.encode()):
                return "ok"
    return "blocked"


class UdpCheck(QObject):
    changed = Signal()
    _done = Signal(str, str)

    def __init__(
        self, devices, connections, send, firewall=None, check=run_check, clock=time.monotonic, run_async=True
    ):
        super().__init__()
        self._devices = devices
        self._connections = connections
        self._send = send
        self._firewall = firewall
        self._check = check
        self._clock = clock
        self._run_async = run_async
        self._flying = False
        self._busy = False
        self._results: dict[str, tuple[str, float]] = {}
        self._done.connect(self._apply)
        self._timer = QTimer(self)
        self._timer.setInterval(CHECK_MS)
        self._timer.timeout.connect(self.tick)
        if firewall is not None and hasattr(firewall, "changed"):
            firewall.changed.connect(self._firewall_changed)

    @Slot()
    def start(self):
        self._timer.start()

    @Slot(bool)
    def setFlying(self, flying):
        self._flying = bool(flying)

    @Property(str, notify=changed)
    def state(self):
        """The active camera: '' (not tested), 'ok', 'blocked', 'unknown'."""
        device_id = getattr(self._devices, "activeId", "") or ""
        return self._results.get(device_id, ("", 0))[0]

    def _firewall_changed(self):
        # After «Дозволити UDP» (Windows said yes) the test runs again at once.
        if getattr(self._firewall, "state", "") == "ok":
            for device_id, (state, _at) in list(self._results.items()):
                if state == "blocked":
                    self._results[device_id] = (state, -1e9)
            self.tick()

    @Slot()
    def tick(self):
        if self._flying or self._busy:
            return
        device_id = getattr(self._devices, "activeId", "") or ""
        item = next((x for x in getattr(self._devices, "items", []) if x.get("id") == device_id), None)
        if not item or item.get("archived"):
            return
        statuses = self._connections.statuses.get(device_id, {})
        if statuses.get("local", {}).get("state") != "available":
            return  # only a camera on this PC's own network can be asked
        host = str(item.get("host") or "")
        state, at = self._results.get(device_id, ("", -1e9))
        every = {"ok": OK_EVERY_S, "blocked": BLOCKED_EVERY_S, "unknown": UNKNOWN_EVERY_S}.get(state, 0.0)
        if not host or self._clock() - at < every:
            return
        self._busy = True

        def work():
            try:
                result = self._check(host, self._send)
            except Exception:  # noqa: BLE001
                result = "unknown"
            self._done.emit(device_id, result)

        if self._run_async:
            threading.Thread(target=work, name="udp-check", daemon=True).start()
        else:
            work()

    def _apply(self, device_id, result):
        self._busy = False
        old = self._results.get(device_id, ("", 0))[0]
        self._results[device_id] = (result, self._clock())
        if self._firewall is not None and hasattr(self._firewall, "tested"):
            self._firewall.tested(result)
        if result != old:
            self.changed.emit()
