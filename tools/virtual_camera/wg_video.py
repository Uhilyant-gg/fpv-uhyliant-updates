"""Video through a REAL WireGuard tunnel (e2e 10г-WG; Linux with `ip`, `wg` and `sudo -n`).

The owner's drone, 2026-12-10 (station 2.1.3, Uhiles 0.2.12): with the «WireGuard» type the camera sent its video into
wg0, but only the agent and the keepalives reached the PC. Waybeam kept a CONNECTED UDP socket and the station pointed it
at the tunnel live: the kernel keeps the source address of the socket's first connect() (the camera's LAN address), and
the hub drops a packet whose source is not the camera's tunnel address. Our image 0.2.13 sends unconnected, with
payloads that fit the tunnel whole (waybeam.default_config).

Here the camera is a network namespace joined to this computer by a cable (veth) with a WireGuard tunnel over it, as
on the owner's bench (the camera and the PC on one LAN). The video is the virtual camera's own (rtsp.Streamer, the same
Waybeam model): first to the PC's LAN address, then pointed at the PC's tunnel address live, as the station does when
the pilot picks «WireGuard». The real kernel decides what arrives.

    python -m virtual_camera.wg_video send --first 198.18.77.1:5600 --then 10.47.0.1:5600 --after 1.5 --seconds 5
"""

from __future__ import annotations

import argparse
import shutil
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

NS = "uhvcam-wg"
CABLE_PC, CABLE_CAMERA = "uhwgv0", "uhwgv1"
HUB = "uhwghub"
LAN_PC, LAN_CAMERA = "198.18.77.1", "198.18.77.2"  # a benchmark range: never anyone's real LAN
TUNNEL_PC, TUNNEL_CAMERA = "10.47.0.1", "10.47.1.5"  # the group's addresses (wireguard_hub)
HUB_PORT = 21899  # below Linux's own range (32768-60999): above it any program may hold the port by chance
TUNNEL_MTU = 1420  # WireGuard's own default (outer IPv6 + its header: 1500)
TOOLS = Path(__file__).resolve().parents[1]


# --- the camera's side (runs inside the namespace) ---------------------------------------------------------------
def _address(text: str) -> tuple[str, int]:
    host, _, port = text.rpartition(":")
    return host, int(port)


def send(first, then, after, seconds, connected, payload) -> None:
    """The virtual camera's video to ``first``, pointed at ``then`` after ``after`` s (outgoing.server set live)."""
    from virtual_camera import impair, rtsp, video

    class Counted(impair.Link):
        """The camera's link; what the kernel refused is counted (Waybeam and impair.Link go on without a word)."""

        sent, refused = 0, {}

        def send(self, send, *args):
            try:
                send(*args)
                self.sent += 1
            except OSError as error:
                self.refused[str(error)] = self.refused.get(str(error), 0) + 1

    link = Counted("відео")
    start = time.monotonic()
    streamer = rtsp.Streamer(
        video.Clip(),
        link,
        lambda: first if time.monotonic() - start < after else then,
        lambda: (connected, payload),
    )
    streamer.start()
    time.sleep(seconds)
    alive = streamer.running
    streamer.stop()
    print(f"пакетів {link.sent}, відмов ядра {link.refused}, потік {'живий' if alive else 'ЗУПИНИВСЯ'}", flush=True)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Відео віртуальної камери: спершу на LAN, потім у тунель")
    sub = parser.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("send")
    s.add_argument("--first", required=True)
    s.add_argument("--then", required=True)
    s.add_argument("--after", type=float, default=1.5)
    s.add_argument("--seconds", type=float, default=5.0)
    s.add_argument("--connected", type=int, default=0)
    s.add_argument("--payload", type=int, default=1360)
    args = parser.parse_args(argv)
    send(_address(args.first), _address(args.then), args.after, args.seconds, bool(args.connected), args.payload)
    return 0


# --- this computer's side (the station's PC) ---------------------------------------------------------------------
def available() -> str:
    """'' when a real tunnel can be built here, else why not."""
    if not sys.platform.startswith("linux"):
        return "не Linux"
    for tool in ("ip", "wg", "sudo"):
        if not shutil.which(tool):
            return f"немає {tool}"
    if subprocess.run(["sudo", "-n", "true"], capture_output=True).returncode != 0:
        return "sudo просить пароль"
    return ""


def _sudo(*args, stdin=None) -> str:
    done = subprocess.run(["sudo", "-n", *args], input=stdin, capture_output=True, text=True, timeout=30)
    if done.returncode != 0:
        why = done.stderr.strip()
        if args[:1] == ("wg",) or "wg" in args[3:5]:  # what confines `wg` here, if anything (AppArmor)
            log = subprocess.run(
                ["sudo", "-n", "sh", "-c", "dmesg 2>/dev/null | grep -i apparmor | grep -i wg | tail -n 3"],
                capture_output=True,
                text=True,
            )
            why += " | " + " ".join(log.stdout.split())[:600]
        raise RuntimeError(f"{' '.join(args)}: {why}")
    return done.stdout


KEY_DIR = "/etc/wireguard"  # where AppArmor lets `wg` read a key on Ubuntu (CI: /tmp and /dev/stdin were refused)


def _keys(name: str) -> tuple[str, str]:
    """A throwaway key pair for this run: (the private half's file, root's only, removed by Bench.close; public)."""
    private = subprocess.run(["wg", "genkey"], capture_output=True, text=True, check=True).stdout.strip()
    public = subprocess.run(["wg", "pubkey"], input=private, capture_output=True, text=True, check=True).stdout.strip()
    path = f"{KEY_DIR}/{NS}-{name}.key"
    _sudo("sh", "-c", f'mkdir -p {KEY_DIR} && umask 077 && cat > "{path}"', stdin=private + "\n")
    return path, public


def mac(n: int) -> str:
    """A cable end's own address, set when it is made. Without one the kernel picks a random address and udev puts its
    own in its place a moment later (MACAddressPolicy=persistent; an address somebody set is left alone). When that
    comes after the first packets, the other end keeps the old address as good and every packet is lost: a tunnel that
    shook hands and then carried nothing, not even by the cable (CI 2026-12-24)."""
    return f"02:75:68:00:00:{n:02x}"


def cable(a: str, b: str, n: int, a_ns: str = "", b_ns: str = "") -> list[str]:
    """`ip` arguments: a veth pair whose ends (in these namespaces) have their own addresses; n: any number, one per
    pair in a network."""
    first = ["address", mac(2 * n), *(["netns", a_ns] if a_ns else [])]
    second = ["address", mac(2 * n + 1), *(["netns", b_ns] if b_ns else [])]
    return ["link", "add", a, *first, "type", "veth", "peer", "name", b, *second]


def reasons(commands, ask=None) -> str:
    """The answers of the kernel to these commands in one line each; one that fails says so."""
    out = []
    for args in commands:
        try:
            text = (ask or _sudo)(*args)
        except (RuntimeError, OSError, subprocess.SubprocessError) as error:
            text = f"не прочитано: {error}"
        out.append(f"{' '.join(args)}:\n  " + "\n  ".join(line.strip() for line in text.splitlines() if line.strip()))
    return "\n".join(out)


class Bench:
    """The camera's namespace, the cable and the tunnel; ``with Bench() as b: b.run(...)``. Everything is removed
    at the end (also after a failure)."""

    def __enter__(self):
        self.close()  # a namespace left by an interrupted run
        hub_key, hub_pub = _keys("hub")
        cam_key, cam_pub = _keys("camera")
        _sudo("ip", "netns", "add", NS)
        _sudo("ip", *cable(CABLE_PC, CABLE_CAMERA, 1, b_ns=NS))
        _sudo("ip", "address", "add", f"{LAN_PC}/24", "dev", CABLE_PC)
        _sudo("ip", "link", "set", CABLE_PC, "up")
        _sudo("ip", "-n", NS, "address", "add", f"{LAN_CAMERA}/24", "dev", CABLE_CAMERA)
        _sudo("ip", "-n", NS, "link", "set", CABLE_CAMERA, "up")
        _sudo("ip", "-n", NS, "link", "set", "lo", "up")
        # the PC's hub (wireguard_hub's uhhub)
        _sudo("ip", "link", "add", HUB, "type", "wireguard")
        _sudo("wg", "set", HUB, "listen-port", str(HUB_PORT), "private-key", hub_key,
              "peer", cam_pub, "allowed-ips", f"{TUNNEL_CAMERA}/32")  # fmt: skip
        _sudo("ip", "address", "add", f"{TUNNEL_PC}/16", "dev", HUB)
        _sudo("ip", "link", "set", HUB, "mtu", str(TUNNEL_MTU), "up")
        # the camera's wg0 (uhwg): the hub by its LAN address
        _sudo("ip", "-n", NS, "link", "add", "wg0", "type", "wireguard")
        _sudo("ip", "netns", "exec", NS, "wg", "set", "wg0", "private-key", cam_key,
              "peer", hub_pub, "allowed-ips", "10.47.0.0/16", "endpoint", f"{LAN_PC}:{HUB_PORT}",
              "persistent-keepalive", "1")  # fmt: skip
        _sudo("ip", "-n", NS, "address", "add", f"{TUNNEL_CAMERA}/16", "dev", "wg0")
        _sudo("ip", "-n", NS, "link", "set", "wg0", "up")
        return self

    def __exit__(self, *exc):
        self.close()

    @staticmethod
    def close():
        for args in (
            ("ip", "link", "del", HUB),
            ("ip", "link", "del", CABLE_PC),
            ("ip", "netns", "del", NS),
            ("rm", "-f", f"{KEY_DIR}/{NS}-hub.key", f"{KEY_DIR}/{NS}-camera.key"),
        ):
            subprocess.run(["sudo", "-n", *args], capture_output=True)

    def handshake(self, timeout=5.0) -> bool:
        """The tunnel is up (a handshake through the cable)."""
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            out = _sudo("wg", "show", HUB, "latest-handshakes").split()
            if len(out) >= 2 and out[1] != "0":
                return True
            time.sleep(0.2)
        return False

    @staticmethod
    def why() -> str:
        """Where the packets went (asked when none came): the cable's two ends with their addresses and counters, whom
        each end thinks the other is, the ways, the tunnel's counters."""
        inside = ("ip", "-n", NS)
        return reasons(
            (
                ("ip", "-s", "link", "show", CABLE_PC),
                (*inside, "-s", "link", "show", CABLE_CAMERA),
                ("ip", "neigh", "show", "dev", CABLE_PC),
                (*inside, "neigh", "show"),
                (*inside, "route", "show"),
                ("wg", "show", HUB, "transfer"),
                ("ip", "-s", "link", "show", HUB),
                (*inside, "-s", "link", "show", "wg0"),
            )
        )

    def run(self, connected: bool, payload: int, mtu: int = TUNNEL_MTU, after=1.5, seconds=5.0) -> dict:
        """The camera's video, LAN first then the tunnel. {lan, tunnel: packets from there, first: seconds from the
        last packet by the cable to the first one through the tunnel (None: never), biggest: the largest datagram, sender: what the camera's side
        says it sent, why: only when nothing came by the cable (Bench.why)}."""
        _sudo("ip", "-n", NS, "link", "set", "wg0", "mtu", str(mtu))
        # One port on exactly the two addresses the camera sends to (the PC's LAN and its tunnel address), nowhere else.
        receivers = []
        for address in (LAN_PC, TUNNEL_PC):
            receiver = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            receiver.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4 << 20)
            receiver.bind((address, receivers[0].getsockname()[1] if receivers else 0))
            receiver.settimeout(0.05)
            receivers.append(receiver)
        port = receivers[0].getsockname()[1]
        seen = {"lan": 0, "tunnel": 0, "first": None, "biggest": 0, "lanAt": None}
        stop = threading.Event()

        def receive():
            while not stop.is_set():
                for receiver in receivers:
                    try:
                        data, (source, _) = receiver.recvfrom(65536)
                    except OSError:
                        continue
                    if len(data) < 12 or data[0] >> 6 != 2:
                        continue
                    seen["biggest"] = max(seen["biggest"], len(data))
                    if source == LAN_CAMERA:
                        seen["lan"] += 1
                        seen["lanAt"] = time.monotonic()
                    elif source == TUNNEL_CAMERA:
                        seen["tunnel"] += 1
                        if seen["first"] is None and seen["lanAt"] is not None:
                            seen["first"] = time.monotonic() - seen["lanAt"]

        reader = threading.Thread(target=receive, daemon=True)
        reader.start()
        command = [
            "ip", "netns", "exec", NS, "env", f"PYTHONPATH={TOOLS}", "PYTHONDONTWRITEBYTECODE=1", sys.executable, "-m", "virtual_camera.wg_video",
            "send", "--first", f"{LAN_PC}:{port}", "--then", f"{TUNNEL_PC}:{port}", "--after", str(after),
            "--seconds", str(seconds), "--connected", str(int(connected)), "--payload", str(payload),
        ]  # fmt: skip
        try:
            seen["sender"] = _sudo(*command).strip()
            time.sleep(0.3)
        finally:
            stop.set()
            reader.join(2)
            for receiver in receivers:
                receiver.close()
        if not seen["lan"]:
            seen["why"] = self.why()
            print(f"wg_video: жодного пакета кабелем; камера: {seen['sender']}\n{seen['why']}", flush=True)
        return seen


if __name__ == "__main__":
    sys.exit(main())
