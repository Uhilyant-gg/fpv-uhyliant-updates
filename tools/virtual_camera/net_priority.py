"""Telemetry and control keep their rate and latency on a saturated link while the video gives way (Linux, root).

Owner 2026-12-16: «телеметрія має мати максимальний пріоритет і відвалюватись остання». Everything real except the
flight controller and the link: the camera's own agent (src/agent/uhagent.c, the x86 build), the station's own frames
and socket (src/app/camera_agent.py: build_frame, build_status_request, parse_fc_data, mark_first), two network
namespaces joined by a veth whose egress is a 4 Mbit/s bottleneck holding the camera's own queue discipline (prio
with pfifo_fast's priomap: three bands, as eth0 on the SSC30KQ):

    uhq-cam: the agent + a MOCK flight controller on a pty (never a real one: the channels it gets are only counted)
             + «main video» 6 Mbit/s (priority 0 = band 1, as Waybeam's stream) + «camera 2» 2 Mbit/s (priority 1 =
             band 2, as Waybeam's uh_thermal from fw#69)
    uhq-pc:  the station's socket: status requests 2×/s asking for the flight controller's data, the channels 50×/s,
             and 6 Mbit/s of other traffic back through the same kind of bottleneck

Measured: the flight controller's bytes (the mock writes a stamped record every 10 ms) from the pty to the station
(latency, share that arrived), the channels from the station to the pty (latency, share), and what each video got.
«before» = the agent with prio=0 and an unmarked station socket (as up to 2.1.31).

    sudo python -m virtual_camera.net_priority run --agent PATH [--seconds 8] [--before]   (from tools/; JSON line)

Measured 2026-12-16 (GitHub runner, 8 s; see the PR): numbers in docs/notes/control-fc.md.
"""

from __future__ import annotations

import argparse
import json
import os
import select
import socket
import struct
import subprocess
import sys
import threading
import time
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
APP = TOOLS.parent / "src" / "app"
CAM, PC = "uhq-cam", "uhq-pc"
CAM_IP, PC_IP = "10.77.0.1", "10.77.0.2"
AGENT_PORT, VIDEO_PORT, SECOND_PORT, BACK_PORT = 5770, 5600, 5601, 5900
LINK = "4mbit"
VIDEO_BPS, SECOND_BPS, BACK_BPS = 6_000_000, 2_000_000, 6_000_000
KEY = bytes(range(16))
RECORD = struct.Struct("<2sIQ")  # b"\xa5T", number, CLOCK_MONOTONIC ns when the mock FC wrote it (16 bytes)
TEL_EVERY_S = 0.010
RC_EVERY_S = 0.020
MARK_CH = 7  # the channel that carries the frame's number (1000 + n % 1000) to the mock flight controller


AGENT_X86 = TOOLS.parent / "build" / "uhagent-x86_64"  # tools/build_agent.py --x86


def available() -> str:
    """ "" when the bench can run here, else why not (in Ukrainian, as the other benches)."""
    import shutil

    if not sys.platform.startswith("linux"):
        return "не Linux"
    for tool in ("ip", "tc"):
        if not shutil.which(tool):
            return f"немає {tool}"
    if os.geteuid() != 0:
        return "потрібен root"
    if not AGENT_X86.exists():
        return "немає агента x86 (tools/build_agent.py --x86)"
    try:
        import PySide6.QtCore  # noqa: F401
    except ImportError:
        return "немає PySide6"
    return ""


def sh(*args, check=True):
    return subprocess.run(list(args), check=check, capture_output=True, text=True)


def netns_up():
    netns_down()
    sh("ip", "netns", "add", CAM)
    sh("ip", "netns", "add", PC)
    sh("ip", "link", "add", "uhq-c", "netns", CAM, "type", "veth", "peer", "name", "uhq-p", "netns", PC)
    for ns, dev, ip in ((CAM, "uhq-c", CAM_IP), (PC, "uhq-p", PC_IP)):
        sh("ip", "-n", ns, "addr", "add", f"{ip}/24", "dev", dev)
        sh("ip", "-n", ns, "link", "set", dev, "up")
        sh("ip", "-n", ns, "link", "set", "lo", "up")
        # The bottleneck, and under it the camera's own queue discipline (pfifo_fast's three bands and priomap).
        sh(
            "ip",
            "netns",
            "exec",
            ns,
            "tc",
            "qdisc",
            "add",
            "dev",
            dev,
            "root",
            "handle",
            "1:",
            "tbf",
            "rate",
            LINK,
            "burst",
            "16kb",
            "latency",
            "2s",
        )
        sh("ip", "netns", "exec", ns, "tc", "qdisc", "add", "dev", dev, "parent", "1:1", "handle", "10:", "prio")


def netns_down():
    for ns in (CAM, PC):
        sh("ip", "netns", "del", ns, check=False)


def flood(dst, bps, priority, stop, sent, size=1200):
    """A video-like stream: ``size``-byte datagrams paced to ``bps``, with the socket priority Waybeam's would have."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_PRIORITY, priority)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 1 << 20)
    payload = bytes(size)
    every = size * 8 / bps
    due = time.perf_counter()
    while not stop.is_set():
        try:
            s.sendto(payload, dst)
            sent[0] += size
        except OSError:
            pass
        due += every
        pause = due - time.perf_counter()
        if pause > 0:
            time.sleep(pause)


def sink(port, stop, got):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1 << 21)
    s.bind(("0.0.0.0", port))
    s.settimeout(0.2)
    while not stop.is_set():
        try:
            got[0] += len(s.recv(4096))
        except OSError:
            pass


def msp_channels(buf: bytearray):
    """MSP_SET_RAW_RC frames the agent wrote (whole ones taken off ``buf``): their channels."""
    out = []
    while True:
        i = buf.find(b"$M<")
        if i < 0 or len(buf) < i + 5:
            return out
        size = buf[i + 3]
        if len(buf) < i + 6 + size:
            return out
        if buf[i + 4] == 200:
            out.append(struct.unpack(f"<{size // 2}H", bytes(buf[i + 5 : i + 5 + size])))
        del buf[: i + 6 + size]


def camera_role(agent: str, seconds: float, prio: bool):
    """Inside uhq-cam: the agent, the mock flight controller, the two videos. Prints one JSON line."""
    import termios
    import tty

    master, slave = os.openpty()
    tty.setraw(slave)
    attrs = termios.tcgetattr(slave)
    attrs[2] |= termios.CLOCAL | termios.CREAD
    attrs[4] = attrs[5] = termios.B115200
    termios.tcsetattr(slave, termios.TCSANOW, attrs)
    os.set_blocking(master, False)
    sys.path.insert(0, str(APP))
    import camera_agent as ca

    work = Path(f"/run/{CAM}")
    work.mkdir(exist_ok=True)
    link = {"port": os.ttyname(slave), "baud": 115200, "protocol": "MSP"}
    conf = ca.config_text(link, KEY, "stop", [], control=True, hold_ms=1000)
    conf = conf.replace(f"udp={ca.UDP_PORT}", f"udp={AGENT_PORT}") + f"prio={1 if prio else 0}\nheard=\n"
    (work / "conf").write_text(conf)
    proc = subprocess.Popen([agent, str(work / "conf")], stderr=subprocess.DEVNULL)
    stop = threading.Event()
    video, second, back = [0], [0], [0]
    threads = [
        threading.Thread(target=flood, args=((PC_IP, VIDEO_PORT), VIDEO_BPS, 0, stop, video), daemon=True),
        # camera 2 below the main video only with fw#69's uh_thermal (before: the same band as the main video)
        threading.Thread(
            target=flood, args=((PC_IP, SECOND_PORT), SECOND_BPS, 1 if prio else 0, stop, second), daemon=True
        ),
        threading.Thread(target=sink, args=(BACK_PORT, stop, back), daemon=True),
    ]
    for t in threads:
        t.start()
    print("ready", flush=True)
    written, rc_seen, buf = 0, {}, bytearray()
    end = time.monotonic() + seconds + 2.0
    due = time.perf_counter()
    try:
        while time.monotonic() < end:
            os.write(master, RECORD.pack(b"\xa5T", written, time.monotonic_ns()))
            written += 1
            try:
                buf += os.read(master, 65536)
            except BlockingIOError:
                pass
            now = time.monotonic_ns()
            for ch in msp_channels(buf):
                if len(ch) > MARK_CH and ch[MARK_CH] >= 1000:
                    rc_seen.setdefault(ch[MARK_CH] - 1000, now)
            due += TEL_EVERY_S
            pause = due - time.perf_counter()
            if pause > 0:
                time.sleep(pause)
    finally:
        stop.set()
        proc.kill()
        proc.wait()
    print(json.dumps({"written": written, "rc": rc_seen, "videoSent": video[0], "secondSent": second[0]}), flush=True)


def station_role(seconds: float, prio: bool):
    """Inside uhq-pc: the station's socket and frames, the video sinks, traffic back. Prints one JSON line."""
    sys.path.insert(0, str(APP))
    import camera_agent as ca

    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1 << 20)
    if prio:
        ca.mark_first(sock, socket.AF_INET)
    # Non-blocking, as the station's own socket (camera_agent._udp): a send never waits, a frame the full queue
    # refuses is lost and counted so. A 2-ms timeout here once made sendto itself time out on the saturated link
    # (verify 49892144292: TimeoutError in the «before» run) and stopped the bench instead of measuring it.
    sock.setblocking(False)
    agent = (CAM_IP, AGENT_PORT)

    def send(frame):
        try:
            sock.sendto(frame, agent)
        except OSError:  # BlockingIOError / ENOBUFS: dropped, as the station drops it
            pass

    stop = threading.Event()
    video, second, back = [0], [0], [0]
    threads = [
        threading.Thread(target=sink, args=(VIDEO_PORT, stop, video), daemon=True),
        threading.Thread(target=sink, args=(SECOND_PORT, stop, second), daemon=True),
        threading.Thread(target=flood, args=((CAM_IP, BACK_PORT), BACK_BPS, 0, stop, back), daemon=True),
    ]
    for t in threads:
        t.start()
    seq, rc_sent, tel, stream = 1, {}, [], bytearray()
    start = time.monotonic()
    next_status = next_rc = start
    received = 0
    while time.monotonic() - start < seconds:
        now = time.monotonic()
        if now >= next_status:
            send(ca.build_status_request(seq, 0, KEY, fc_data=True, control=True))
            seq += 1
            next_status += 0.5
        if now >= next_rc:
            n = len(rc_sent)
            channels = [1500] * 8
            channels[MARK_CH] = 1000 + n % 1000
            send(ca.build_frame(seq, channels, KEY))
            rc_sent[n % 1000] = time.monotonic_ns()
            seq += 1
            next_rc += RC_EVERY_S
        if not select.select([sock], [], [], 0.002)[0]:
            continue
        try:
            data = sock.recv(4096)
        except OSError:
            continue
        piece = ca.parse_fc_data(data, KEY)
        if not piece:
            continue
        at = time.monotonic_ns()
        stream += piece[1]
        while len(stream) >= RECORD.size:
            i = stream.find(b"\xa5T")
            if i < 0:
                stream.clear()
                break
            if len(stream) < i + RECORD.size:
                del stream[:i]
                break
            _, n, t = RECORD.unpack(bytes(stream[i : i + RECORD.size]))
            del stream[: i + RECORD.size]
            tel.append((at - t) / 1e6)
            received += 1
    stop.set()
    time.sleep(0.3)
    print(
        json.dumps(
            {"tel": tel, "rcSent": rc_sent, "rcCount": seq, "video": video[0], "second": second[0], "back": back[0]}
        ),
        flush=True,
    )


def stats(values):
    if not values:
        return {"n": 0, "p50": None, "p95": None, "max": None}
    v = sorted(values)
    return {
        "n": len(v),
        "p50": round(v[len(v) // 2], 1),
        "p95": round(v[min(len(v) - 1, int(len(v) * 0.95))], 1),
        "max": round(v[-1], 1),
    }


def run(agent: str, seconds: float = 8.0, before: bool = False) -> dict:
    netns_up()
    try:
        here = [sys.executable, "-m", "virtual_camera.net_priority"]
        flags = ["--seconds", str(seconds)] + (["--before"] if before else [])
        cam = subprocess.Popen(
            ["ip", "netns", "exec", CAM, *here, "camera", "--agent", agent, *flags],
            cwd=TOOLS,
            stdout=subprocess.PIPE,
            text=True,
        )
        assert cam.stdout.readline().strip() == "ready"
        time.sleep(0.5)  # the agent up and the videos filling the link
        pc = subprocess.run(
            ["ip", "netns", "exec", PC, *here, "station", *flags],
            cwd=TOOLS,
            capture_output=True,
            text=True,
            timeout=120,
        )
        cam_out = json.loads(cam.communicate(timeout=60)[0].strip().splitlines()[-1])
        if pc.returncode:
            raise RuntimeError(pc.stderr)
        st = json.loads(pc.stdout.strip().splitlines()[-1])
    finally:
        netns_down()
    # The telemetry: the mock wrote one record every 10 ms while the station listened (its own seconds).
    tel_expected = seconds / TEL_EVERY_S
    rc_lat = [(cam_out["rc"][k] - st["rcSent"][k]) / 1e6 for k in st["rcSent"] if k in cam_out["rc"]]
    rc_lat = [x for x in rc_lat if 0 <= x < 5000]  # a wrapped number (n % 1000) from another second is no sample
    return {
        "before": before,
        "telemetry": {**stats(st["tel"]), "share": round(min(1.0, len(st["tel"]) / tel_expected), 3)},
        "control": {**stats(rc_lat), "share": round(len(rc_lat) / max(1, len(st["rcSent"])), 3)},
        "videoKbps": round(st["video"] * 8 / seconds / 1000),
        "secondKbps": round(st["second"] * 8 / seconds / 1000),
        "link": LINK,
    }


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("role", choices=("run", "camera", "station"))
    ap.add_argument("--agent", default="")
    ap.add_argument("--seconds", type=float, default=8.0)
    ap.add_argument("--before", action="store_true")
    a = ap.parse_args(argv)
    if a.role == "camera":
        camera_role(a.agent, a.seconds, not a.before)
    elif a.role == "station":
        station_role(a.seconds, not a.before)
    else:
        print(json.dumps(run(a.agent, a.seconds, a.before)))


if __name__ == "__main__":
    main()
