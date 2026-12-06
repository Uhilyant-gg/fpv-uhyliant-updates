"""ZeroTier on the camera (owner, 2026-12-06, option «А»): the station installs it itself, like the agent.

The official OpenIPC SSC30KQ builds carry no ZeroTier. «Підготовка камери» copies our own build of ZeroTier One
1.14.2 (tools/build_zerotier.py: pinned source, static ARMv7; never 1.16+, see CLAUDE.md «ZeroTier licence») and
its start script onto a camera that has no ZeroTier, starts it and checks it answers; the group's network is then
joined by the usual flow (camera_setup.join_zerotier). A firmware's own ZeroTier is left alone.

On the camera: the program /usr/sbin/zerotier-one (zerotier-cli and zerotier-idtool are links to it), its identity
and networks in /etc/zerotier-one (kept across reboots; /var/lib/zerotier-one points there, where zerotier-cli
looks), the other side's internet addresses (peers.d) in RAM only — S01uhforget (camera_guard) and this script.
"""

from __future__ import annotations

import hashlib
import time
from pathlib import Path

import zerotier_local

VERSION = "1.14.2"
BINARY = Path(__file__).resolve().parent / "agent" / "zerotier-one-armv7"
PROGRAM = "/usr/sbin/zerotier-one"
HOME = "/etc/zerotier-one"
INIT = "/etc/init.d/S90uhzerotier"
START_S = 90.0  # a new identity takes a while on the camera's CPU the first time

INIT_SCRIPT = f"""#!/bin/sh
# FPV Uhyliant: ZeroTier One {VERSION} (installed by the station; do not edit).
# Identity and networks stay in {HOME}; the other side's internet addresses (peers.d) only in RAM.
D={HOME}
case "$1" in
  start)
    [ -x {PROGRAM} ] || exit 0
    mkdir -p $D /var/lib
    if [ -d /var/lib/zerotier-one ] && [ ! -L /var/lib/zerotier-one ]; then
      [ -f $D/identity.secret ] || cp -a /var/lib/zerotier-one/. $D/ 2>/dev/null
      rm -rf /var/lib/zerotier-one
    fi
    [ -L /var/lib/zerotier-one ] || ln -s $D /var/lib/zerotier-one
    if ! grep -q "$D/peers.d tmpfs" /proc/mounts; then
      rm -rf $D/peers.d; mkdir -p $D/peers.d; mount -t tmpfs -o size=512k tmpfs $D/peers.d
    fi
    modprobe tun 2>/dev/null
    [ -e /dev/net/tun ] || {{ mkdir -p /dev/net; mknod /dev/net/tun c 10 200; }} 2>/dev/null
    pidof zerotier-one >/dev/null || {PROGRAM} -d $D </dev/null >/dev/null 2>&1
    ;;
  stop) killall zerotier-one 2>/dev/null ;;
  restart) $0 stop; sleep 1; $0 start ;;
esac
"""
INIT_MD5 = hashlib.md5(INIT_SCRIPT.encode()).hexdigest()


def _md5(session, path: str) -> str:
    _, out = session.run(f"md5sum {path} 2>/dev/null | cut -d' ' -f1")
    return str(out).strip()


def node_of(info: str) -> str:
    """The node address from «zerotier-cli info» («200 info <node> <version> ONLINE»), else ""."""
    parts = str(info).split()
    if len(parts) >= 3 and parts[0] == "200":
        try:
            return zerotier_local.validate_node_id(parts[2])
        except ValueError:
            return ""
    return ""


def install(session, binary: bytes, clock=time.monotonic, sleep=time.sleep, start_s=START_S) -> dict:
    """Puts ZeroTier on the camera when it has none and starts it. Returns {"state": ..., "node": ...}:
    "ours" (ours, running), "firmware" (the camera's own ZeroTier, left alone), "no-space", "failed"."""
    _, out = session.run(f"[ -f {INIT} ] && echo ours; command -v zerotier-one zerotier-cli 2>/dev/null")
    lines = str(out).split()
    if "ours" not in lines and lines:
        _, info = session.run("zerotier-cli info 2>/dev/null")
        return {"state": "firmware", "node": node_of(info)}
    wanted = hashlib.md5(binary).hexdigest()
    if _md5(session, PROGRAM) != wanted:
        # Room on the camera's flash for it (the old copy goes away).
        # Room on the camera's flash for it (the old copy goes away). An unreadable df never stops it: the write
        # itself then tells.
        _, out = session.run(
            f"echo free=$(df -k {PROGRAM.rsplit('/', 1)[0]} 2>/dev/null | awk 'NR>1{{a=$(NF-2)}} END{{print a}}'); "
            f"echo size=$(ls -l {PROGRAM} 2>/dev/null | awk '{{print $5}}')"
        )
        found = dict(line.split("=", 1) for line in str(out).splitlines() if "=" in line)
        free, size = found.get("free", "").strip(), found.get("size", "").strip()
        if free.isdigit():
            free_kb = int(free) + (int(size) // 1024 if size.isdigit() else 0)
            if free_kb < len(binary) // 1024 + 128:
                return {"state": "no-space", "node": ""}
        session.run(f"{INIT} stop 2>/dev/null; killall zerotier-one 2>/dev/null; true")
        try:
            session.put(PROGRAM, binary, 0o755)
        except OSError:
            session.run(f"rm -f {PROGRAM}.new")
            return {"state": "no-space" if not free.isdigit() else "failed", "node": ""}
        if _md5(session, PROGRAM) != wanted:
            return {"state": "failed", "node": ""}
    session.run("ln -sf zerotier-one /usr/sbin/zerotier-cli; ln -sf zerotier-one /usr/sbin/zerotier-idtool")
    if _md5(session, INIT) != INIT_MD5:
        session.put(INIT, INIT_SCRIPT.encode(), 0o755)
        if _md5(session, INIT) != INIT_MD5:
            return {"state": "failed", "node": ""}
    session.run(f"{INIT} start")
    deadline = clock() + start_s
    while True:
        _, info = session.run("zerotier-cli info 2>/dev/null")
        node = node_of(info)
        if node:
            return {"state": "ours", "node": node}
        if clock() >= deadline:
            return {"state": "failed", "node": ""}
        sleep(2.0)


def has_zerotier(state: str) -> bool:
    return state in ("ours", "firmware")
