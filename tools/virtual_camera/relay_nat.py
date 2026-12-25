"""Both ends behind a symmetric NAT, joined only through a TURN relay (e2e for src/app/turn_relay.py; Linux, root).

The owner's live test 2026-12-11: drone on Starlink, PC on a phone's mobile internet — carrier NAT on both ends, no
direct path. Here the same in network namespaces, with the real kernel WireGuard and the real TURN server coturn:

    uhr-cam (10.1.0.2, wg0) ── uhr-cnat (NAT, 203.0.113.2) ──┐
                                                             uhr-inet (the internet; coturn on 192.0.2.1:3478)
    uhr-pc (10.2.0.2, hub) ─── uhr-pnat (NAT, 198.51.100.2) ─┘

Both NATs map every new destination to a random port (nft «masquerade fully-random»: a symmetric NAT) and let in
only answers. First the direct way is tried as the rendezvous would (each end toward the other's public address):
no handshake. Then the station's bridge (turn_relay.start, the same code as the station) takes a relay address R on
coturn; the hub's endpoint for the camera = the bridge, the camera's endpoint = R (what uhwg reads from the hub's
record). Measured: seconds to the handshake, ping through the tunnel, video-sized packets camera → PC (≈4 Mbit/s) and
control packets PC → camera (50 Hz), lost ones counted.

    sudo python -m virtual_camera.relay_nat run        (from tools/; prints one JSON line)
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
APP = TOOLS.parent / "src" / "app"
NS = {"inet": "uhr-inet", "cnat": "uhr-cnat", "cam": "uhr-cam", "pnat": "uhr-pnat", "pc": "uhr-pc"}
TURN_IP, TURN_PORT = "192.0.2.1", 3478
CAM_PUBLIC, PC_PUBLIC = "203.0.113.2", "198.51.100.2"
HUB_PORT, CAM_PORT = 51847, 51848
TUNNEL_PC, TUNNEL_CAM = "10.47.0.1", "10.47.1.5"
KEY_DIR = "/etc/wireguard"  # AppArmor lets `wg` read keys there on Ubuntu (wg_video.py)
USER, PASSWORD, REALM = "uh", "relay-test", "example.test"


def available() -> str:
    """'' when the bench can be built here, else why not."""
    if not sys.platform.startswith("linux"):
        return "не Linux"
    for tool in ("ip", "wg", "nft", "turnserver", "ping"):
        if not shutil.which(tool):
            return f"немає {tool}"
    if os.geteuid() != 0 and subprocess.run(["sudo", "-n", "true"], capture_output=True).returncode != 0:
        return "потрібен root"
    return ""


def _root(*args, stdin=None, check=True) -> str:
    command = list(args) if os.geteuid() == 0 else ["sudo", "-n", *args]
    done = subprocess.run(command, input=stdin, capture_output=True, text=True, timeout=60)
    if check and done.returncode != 0:
        raise RuntimeError(f"{' '.join(args)}: {done.stderr.strip()}")
    return done.stdout


def _in(ns: str, *args, check=True) -> str:
    return _root("ip", "netns", "exec", NS[ns], *args, check=check)


def _python(ns: str, *args) -> list:
    """A command running this module's python in a namespace (the station's own turn_relay on the path)."""
    prefix = [] if os.geteuid() == 0 else ["sudo", "-n"]
    return [
        *prefix, "ip", "netns", "exec", NS[ns], "env", f"PYTHONPATH={TOOLS}{os.pathsep}{APP}", "PYTHONDONTWRITEBYTECODE=1",
        sys.executable, "-m", "virtual_camera.relay_nat", *args,
    ]  # fmt: skip


# --- helpers that run inside a namespace ----------------------------------------------------------------------------
def bridge(turn: str, camera_ip: str, camera_port: int, hub_port: int) -> int:
    """The station's bridge: prints «R <ip> <port> <local port>», then runs until stdin closes."""
    import turn_relay

    host, port = turn.rsplit(":", 1)
    ice = {"urls": [f"turn:{host}:{port}?transport=udp"], "username": USER, "credential": PASSWORD}
    relay = turn_relay.start(ice, camera_ip, camera_port, hub_port)
    if relay is None:
        print("NONE", flush=True)
        return 1
    print(f"R {relay.relay[0]} {relay.relay[1]} {relay.local_port} {relay.rtt_ms}", flush=True)
    try:
        sys.stdin.read()
    finally:
        print(f"STATS rx={relay.rx} tx={relay.tx} bound={int(relay.bound)} dead={relay.dead or '-'}", flush=True)
        relay.stop()
    return 0


def send(target: str, seconds: float, pps: int, size: int) -> int:
    host, port = target.rsplit(":", 1)
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    n, start = 0, time.monotonic()
    while time.monotonic() - start < seconds:
        s.sendto(n.to_bytes(4, "big") + bytes(max(0, size - 4)), (host, int(port)))
        n += 1
        time.sleep(max(0.0, start + n / pps - time.monotonic()))
    print(n, flush=True)
    return 0


def receive(bind: str, seconds: float) -> int:
    host, port = bind.rsplit(":", 1)
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4 << 20)
    s.bind((host, int(port)))
    s.settimeout(0.2)
    seen, end = set(), time.monotonic() + seconds
    while time.monotonic() < end:
        try:
            data, _ = s.recvfrom(65536)
        except socket.timeout:
            continue
        seen.add(int.from_bytes(data[:4], "big"))
    print(len(seen), flush=True)
    return 0


# --- the bench --------------------------------------------------------------------------------------------------
def _veth(a: str, a_if: str, a_ip: str, b: str, b_if: str, b_ip: str):
    from virtual_camera.wg_video import cable

    _root("ip", *cable(a_if, b_if, 1, NS[a], NS[b]))  # each pair is a network of its own
    for ns, ifname, ip in ((a, a_if, a_ip), (b, b_if, b_ip)):
        _root("ip", "-n", NS[ns], "address", "add", ip, "dev", ifname)
        _root("ip", "-n", NS[ns], "link", "set", ifname, "up")


def _nat(ns: str, wan: str):
    """A carrier-grade-like NAT: every new destination gets a random port (symmetric), only answers come in."""
    rules = f"""
table ip uhnat {{
  chain natout {{ type nat hook postrouting priority 100; oifname "{wan}" masquerade fully-random; }}
  chain guard {{ type filter hook forward priority 0; policy accept; iifname "{wan}" ct state new drop; }}
}}
"""
    _root("ip", "netns", "exec", NS[ns], "nft", "-f", "-", stdin=rules)
    _in(ns, "sysctl", "-qw", "net.ipv4.ip_forward=1")


def _keys(name: str) -> tuple[str, str]:
    private = subprocess.run(["wg", "genkey"], capture_output=True, text=True, check=True).stdout.strip()
    public = subprocess.run(["wg", "pubkey"], input=private, capture_output=True, text=True, check=True).stdout.strip()
    path = f"{KEY_DIR}/uhr-{name}.key"
    _root("sh", "-c", f'mkdir -p {KEY_DIR} && umask 077 && cat > "{path}"', stdin=private + "\n")
    return path, public


def close():
    for ns in NS.values():
        for pid in _root("ip", "netns", "pids", ns, check=False).split():
            _root("kill", pid, check=False)
        _root("ip", "netns", "del", ns, check=False)
    _root("rm", "-f", f"{KEY_DIR}/uhr-hub.key", f"{KEY_DIR}/uhr-cam.key", check=False)


def build() -> tuple[str, str]:
    close()
    for ns in NS.values():
        _root("ip", "netns", "add", ns)
        _root("ip", "-n", ns, "link", "set", "lo", "up")
    _veth("inet", "uhr-ic", "203.0.113.1/24", "cnat", "uhr-ci", f"{CAM_PUBLIC}/24")
    _veth("inet", "uhr-ip", "198.51.100.1/24", "pnat", "uhr-pi", f"{PC_PUBLIC}/24")
    _veth("cnat", "uhr-cc", "10.1.0.1/24", "cam", "uhr-cx", "10.1.0.2/24")
    _veth("pnat", "uhr-pp", "10.2.0.1/24", "pc", "uhr-px", "10.2.0.2/24")
    _root("ip", "-n", NS["inet"], "address", "add", f"{TURN_IP}/32", "dev", "lo")
    _in("inet", "sysctl", "-qw", "net.ipv4.ip_forward=1")
    _root("ip", "-n", NS["cnat"], "route", "add", "default", "via", "203.0.113.1")
    _root("ip", "-n", NS["pnat"], "route", "add", "default", "via", "198.51.100.1")
    _root("ip", "-n", NS["cam"], "route", "add", "default", "via", "10.1.0.1")
    _root("ip", "-n", NS["pc"], "route", "add", "default", "via", "10.2.0.1")
    _nat("cnat", "uhr-ci")
    _nat("pnat", "uhr-pi")
    hub_key, hub_pub = _keys("hub")
    cam_key, cam_pub = _keys("cam")
    _root("ip", "-n", NS["pc"], "link", "add", "uhhub", "type", "wireguard")
    _in("pc", "wg", "set", "uhhub", "listen-port", str(HUB_PORT), "private-key", hub_key,
        "peer", cam_pub, "allowed-ips", f"{TUNNEL_CAM}/32", "persistent-keepalive", "1")  # fmt: skip
    _root("ip", "-n", NS["pc"], "address", "add", f"{TUNNEL_PC}/16", "dev", "uhhub")
    _root("ip", "-n", NS["pc"], "link", "set", "uhhub", "mtu", "1420", "up")
    _root("ip", "-n", NS["cam"], "link", "add", "wg0", "type", "wireguard")
    _in("cam", "wg", "set", "wg0", "listen-port", str(CAM_PORT), "private-key", cam_key,
        "peer", hub_pub, "allowed-ips", "10.47.0.0/16", "persistent-keepalive", "1")  # fmt: skip
    _root("ip", "-n", NS["cam"], "address", "add", f"{TUNNEL_CAM}/16", "dev", "wg0")
    _root("ip", "-n", NS["cam"], "link", "set", "wg0", "mtu", "1420", "up")
    return hub_pub, cam_pub


def _handshake(hub_pub: str, cam_pub: str, timeout: float) -> float | None:
    """Seconds until both ends saw a handshake, or None."""
    start = time.monotonic()
    while time.monotonic() - start < timeout:
        hub = _in("pc", "wg", "show", "uhhub", "latest-handshakes").split()
        cam = _in("cam", "wg", "show", "wg0", "latest-handshakes").split()
        if len(hub) >= 2 and hub[1] != "0" and len(cam) >= 2 and cam[1] != "0":
            return round(time.monotonic() - start, 2)
        time.sleep(0.1)
    return None


def _flow(sender_ns, target, receiver_ns, bind, seconds, pps, size) -> dict:
    receiver = subprocess.Popen(
        _python(receiver_ns, "receive", bind, str(seconds + 1.5)), stdout=subprocess.PIPE, text=True
    )
    time.sleep(0.5)
    sent = int(
        subprocess.run(
            _python(sender_ns, "send", target, str(seconds), str(pps), str(size)),
            capture_output=True,
            text=True,
            check=True,
        ).stdout.split()[-1]
    )
    got = int(receiver.communicate(timeout=seconds + 10)[0].split()[-1])
    return {"sent": sent, "got": got, "lossPct": round(100.0 * (sent - got) / max(1, sent), 2)}


def run() -> dict:
    why = available()
    if why:
        return {"skipped": why}
    result: dict = {}
    turn = bridge_proc = None
    try:
        hub_pub, cam_pub = build()
        # 1. Direct, as the rendezvous would try it: each end toward the other's public address.
        _in("cam", "wg", "set", "wg0", "peer", hub_pub, "endpoint", f"{PC_PUBLIC}:{HUB_PORT}")
        _in("pc", "wg", "set", "uhhub", "peer", cam_pub, "endpoint", f"{CAM_PUBLIC}:{CAM_PORT}")
        result["direct"] = _handshake(hub_pub, cam_pub, 6.0)
        # 2. The relay: coturn on the internet, the station's bridge on the PC.
        prefix = [] if os.geteuid() == 0 else ["sudo", "-n"]
        turn = subprocess.Popen(
            [*prefix, "ip", "netns", "exec", NS["inet"], "turnserver", "-n", f"--listening-ip={TURN_IP}",
             f"--relay-ip={TURN_IP}", f"--listening-port={TURN_PORT}", "--lt-cred-mech", f"--user={USER}:{PASSWORD}",
             f"--realm={REALM}", "--no-tls", "--no-dtls", "--no-cli", "--min-port=49152", "--max-port=49300",
             "--log-file=stdout", "--simple-log", "--fingerprint"],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
        )  # fmt: skip
        time.sleep(1.0)
        bridge_proc = subprocess.Popen(
            _python("pc", "bridge", f"{TURN_IP}:{TURN_PORT}", CAM_PUBLIC, str(CAM_PORT), str(HUB_PORT)),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
        )
        line = bridge_proc.stdout.readline().split()
        if not line or line[0] != "R":
            result["relay"] = None
            return result
        relay_ip, relay_port, local_port, rtt = line[1], int(line[2]), int(line[3]), int(line[4])
        result["relay"] = f"{relay_ip}:{relay_port}"
        result["turnRttMs"] = rtt
        began = time.monotonic()
        _in("pc", "wg", "set", "uhhub", "peer", cam_pub, "endpoint", f"127.0.0.1:{local_port}")
        _in("cam", "wg", "set", "wg0", "peer", hub_pub, "endpoint", f"{relay_ip}:{relay_port}")
        # the hub's stale handshake from step 1 must not count: wait for a fresh one on both ends
        _in("pc", "wg", "set", "uhhub", "peer", cam_pub, "remove")
        _in("pc", "wg", "set", "uhhub", "peer", cam_pub, "allowed-ips", f"{TUNNEL_CAM}/32", "endpoint",
            f"127.0.0.1:{local_port}", "persistent-keepalive", "1")  # fmt: skip
        seconds = _handshake(hub_pub, cam_pub, 15.0)
        result["handshakeS"] = None if seconds is None else round(time.monotonic() - began, 2)
        if seconds is None:
            return result
        ping = _in("cam", "ping", "-c", "20", "-i", "0.2", "-W", "1", TUNNEL_PC, check=False)
        match = re.search(r"= [\d.]+/([\d.]+)/", ping)
        result["pingMs"] = float(match.group(1)) if match else None
        result["pingLoss"] = (re.search(r"(\d+)% packet loss", ping) or [None, None])[1]
        result["video"] = _flow("cam", f"{TUNNEL_PC}:5600", "pc", f"{TUNNEL_PC}:5600", 5.0, 400, 1300)
        result["control"] = _flow("pc", f"{TUNNEL_CAM}:5770", "cam", f"{TUNNEL_CAM}:5770", 3.0, 50, 40)
        endpoint = _in("cam", "wg", "show", "wg0", "endpoints").split()
        result["cameraEndpoint"] = endpoint[1] if len(endpoint) > 1 else ""
        return result
    finally:
        if bridge_proc is not None:
            try:
                out, _ = bridge_proc.communicate(input="", timeout=10)
                result["bridge"] = (out or "").strip().splitlines()[-1:] or [""]
            except subprocess.TimeoutExpired:
                bridge_proc.kill()
        if turn is not None:
            turn.terminate()
            try:
                log = turn.communicate(timeout=5)[0] or ""
            except subprocess.TimeoutExpired:
                turn.kill()
                log = ""
            if not result.get("handshakeS"):
                result["turnLog"] = log.splitlines()[-15:]
        close()


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Обидва кінці за симетричним NAT: лише через ретранслятор TURN")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("run")
    b = sub.add_parser("bridge")
    b.add_argument("turn")
    b.add_argument("camera_ip")
    b.add_argument("camera_port", type=int)
    b.add_argument("hub_port", type=int)
    s = sub.add_parser("send")
    s.add_argument("target")
    s.add_argument("seconds", type=float)
    s.add_argument("pps", type=int)
    s.add_argument("size", type=int)
    r = sub.add_parser("receive")
    r.add_argument("bind")
    r.add_argument("seconds", type=float)
    args = parser.parse_args(argv)
    if args.cmd == "bridge":
        return bridge(args.turn, args.camera_ip, args.camera_port, args.hub_port)
    if args.cmd == "send":
        return send(args.target, args.seconds, args.pps, args.size)
    if args.cmd == "receive":
        return receive(args.bind, args.seconds)
    print(json.dumps(run(), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
