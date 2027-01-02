"""The flight controller wired to the camera: found by the station, its data brought over SSH.

Finding it (only while the drone is not armed): the station lists the camera's serial ports
(never the console, never ttyS0). A packet with a correct checksum names the protocol:
- MAVLink (ArduPilot, PX4, INAV) - the flight controller sends it by itself;
- MSP (Betaflight, INAV) - it answers a short "which flight controller are you?" question, or streams its OSD;
- CRSF - its own frames.
First every port is only listened to (nothing written) at its own speed and at 115200: a flight controller that
streams is found with no write and no speed change. Then only the quiet ports are asked, each speed on all of them
before the next; a speed changes only after listening again just before it (anything arriving = no change), and
the old speed is put back after. A port with anything streaming never gets another speed (the camera's UART driver
is what hung the owner's camera, see AUTO_BAUDS). (No port by hand: owner 2026-12-10.)

On the ground the station also looks by itself (owner, 2026-12-07: our firmware has no msposd, the station must
find the Betaflight itself): every camera on the home screen whose flight controller is not known yet, not more
than once in 10 minutes, never while armed, and never while another reader (another station) uses its ports.
Only "which flight controller are you?" is ever asked; nothing is written to the flight controller's settings.

Bringing the data: through our agent on the camera when it runs there with this port in its config (protocol v5,
owner 2026-12-07: an SSH session running `cat` cost the camera ≈10 % CPU in dropbear): the agent reads the port and
sends its bytes over its tagged UDP link (camera_agent.fc_start); MSP questions go to it as read-only command ids.
Otherwise (an older agent, a camera without it, the agent not answering, a configurator on the PC that must write
anything) the station reads the port through its own SSH session to the camera, as before (encrypted, on the
station's networks only). It switches to the agent by itself once the agent can, and back when it stops. MAVLink
goes to the station's MAVLink reader on this PC (UDP 127.0.0.1), MSP and CRSF straight to theirs. Only fixed
commands built from a checked port name and a speed from a fixed list are sent.
"""

from __future__ import annotations

import logging
import re
import socket
import threading
import time

import gui_offload
from pathlib import Path
from rate_log import RateLog

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot

from crsf_runtime import crc8_dvb_s2
from fc_failsafe import ACTION_PARAMS
from fc_switches import KNOB_PARAMS, MAV_PARAM_NAMES
import fc_advice
import thread_start
from msp_runtime import MSP_FC_VARIANT, MspParser, build_request, poll_command
from json_store import read_json_dict, write_json_atomic

# Code audit 2.1.37 (topic «Керування»): a failure in the data path is logged (first at once, then one line per 10 s).
fc_log = RateLog(logging.getLogger(__name__))


BAUDS = (115200, 57600, 230400, 460800, 921600, 420000, 38400, 19200, 9600)
# What the station tries by itself, in this order (115200 first: a Betaflight's MSP port). The owner's SSC30KQ (our
# firmware, Betaflight streaming on ttyS3 at 115200) hung twice on 2026-12-07 while its UARTs were switched to other
# speeds. The camera's UART driver (OpenIPC linux, drivers/sstar/serial/ms_uart.c) reprograms a port only when its
# speed CHANGES: the UART clock's parent, the FIFO clear, the divisor latch (which overwrites the interrupt enable
# register) and the DMA reset, with nothing guarding them from the receive interrupt. Opening a port at the speed it
# already has (115200 everywhere, as #380) never hung. So other speeds are tried only on ports that stay QUIET (no
# byte arrives), one change at a time, after listening again just before it; a port with anything streaming is never
# switched by the station (the pilot can set its speed by hand). Each change is written to the camera's own log
# first (PROBE_LOG): a camera that hangs on a step is not sent that step again.
AUTO_BAUDS = (115200, 57600, 230400, 420000, 921600, 460800, 38400, 19200, 9600)
NEVER_PORTS = ("/dev/ttyS0",)  # the camera's console, whatever the kernel command line says
WRITES_MAX = 64  # SSH writes waiting for a stuck channel before new ones are dropped
PROTOCOLS = ("MAVLink", "MSP", "CRSF")
PARAM_TICK_MS = 1000
PARAM_FIRST_TICK_MS = 250  # the first list of a stream: its ARM switch is known in half a second (bench 2.1.46, bug 1)
PARAM_SWEEP_S = 60
PARAM_FIRST_SWEEPS = 3  # … and asked for again at once while some of its switches have not come
PARAM_BATCH = 8


def _param_turn(i):
    """The switches (RCn_OPTION) first, then the mode channel, the rudder and the battery, the reversed channels, the knobs
    last: nothing else is read later for them."""
    name = MAV_PARAM_NAMES[i]
    return 3 if name in KNOB_PARAMS else 0 if name.endswith("_OPTION") else 2 if name.endswith("_REVERSED") else 1


PARAM_ORDER = tuple(sorted(range(len(MAV_PARAM_NAMES)), key=_param_turn))
PORT_RE = re.compile(r"^/dev/tty(?:AMA|S)\d{1,2}$")
LIST_COMMAND = "ls /dev/ttyAMA* /dev/ttyS* 2>/dev/null; echo ---; cat /proc/cmdline"
# "Which flight controller are you?" in MSP v1, written as octal for busybox printf.
MSP_ASK = "\\044\\115\\074\\000\\002\\002"
MAVLINK_LOCAL_PORT = 14550
# The readers the station left on the camera last time (a dropped SSH session may leave them running).
PID_FILE = "/tmp/fpv-uhyliant-fc.pid"
STOP_OLD = f"[ -f {PID_FILE} ] && kill $(cat {PID_FILE}) 2>/dev/null; rm -f {PID_FILE}"
# Someone (this or another station) reads a port of this camera now: the ground search leaves it alone.
READER_BUSY = f"[ -f {PID_FILE} ] && kill -0 $(head -n1 {PID_FILE}) 2>/dev/null && echo busy"
SURVEY_EVERY_S = 600  # a camera whose flight controller was not found is looked at again after 10 minutes
SURVEY_TICK_MS = 30000
FIRST_DATA_MS = (
    8000  # after «▶» the controller's data are due within this (bench 2.1.46: 2–6 s); silence is said after it
)
SEARCH_EVERY_S = 60  # the flown camera's flight controller is not looked for more often
ROUTE_TICK_MS = 1000  # how often the station looks whether the data should come through the agent or SSH
READER_WAIT_MS = 30000  # the SSH reader could not set the port's speed yet (WAIT_CODE): tried again after this
# … unless the camera's agent answers: then the SSH reader never logs in at all; the data wait for the agent, which the
# station starts again with the port once its own report says the camera has settled (camera_agent). 2.1.2 logged in
# every 30 s to hear «wait»; 2.1.3 still every 10 minutes, and the third hang of «Тести 2.1.3» (2026-12-10 01:03:11)
# came right in such a login's `stty -F /dev/ttyS3` while Betaflight streamed. The agent silent: the 30-s retry.
AGENT_START_WAIT_S = 45.0  # the station's agent is being started: no SSH reader on the UART before this
AGENT_START_RETRY_S = 300.0  # after such a wait in vain the SSH reader is used this long
AGENT_GRACE_S = 6.0  # through the agent and it cannot give the data this long: the SSH reader instead
VARIANTS = {"BTFL": "Betaflight", "INAV": "INAV", "ARDU": "ArduPilot", "EMUF": "EmuFlight", "PX4": "PX4"}
# A CRSF port where a radio receiver sends its channels TO the camera (the scan saw RC_CHANNELS / LINK_STATISTICS):
# not the flight controller's receiver input, never driven.
RECEIVER_OUT = "RX"
VARIANTS[RECEIVER_OUT] = "приймач"
# The flight controller's receiver input (CRSF) the camera's scan found: the channels go there as CRSF (owner
# 2026-12-10: «на польотнику режим crsf, тож камера має автоматично це виявити і посилати сигнал crsf»).
RC_BAUDS = (420000, 416666, 400000, 115200)
AUTOPILOTS = {3: "ArduPilot", 12: "PX4"}


def check_port(port: str) -> str:
    if not PORT_RE.match(str(port or "")):
        raise ValueError("port")
    return port


def check_baud(baud) -> int:
    if int(baud) not in BAUDS:
        raise ValueError("baud")
    return int(baud)


def parse_ports(text: str) -> list[str]:
    """Serial ports of the camera, without the one the camera's own console uses."""
    ports_part, _, cmdline = str(text or "").partition("---")
    console = re.search(r"console=(tty\w+)", cmdline)
    console_dev = f"/dev/{console.group(1)}" if console else ""
    ports = [p for p in ports_part.split() if PORT_RE.match(p) and p != console_dev]
    return sorted(set(ports), key=lambda p: (not p.startswith("/dev/ttyAMA"), p))


STTY_FLAGS = "raw -echo -echoe -echok"
# The camera's own log of every speed change, kept across a hang (it is on the flash): «<boot id> <time> begin|end
# <port> <speed>». A «begin» without its «end» from an earlier boot = the camera hung on that step.
PROBE_LOG = "/etc/uhyliant-fc-probe.log"
BOOT_ID = "/proc/sys/kernel/random/boot_id"
# «<port> <speed>» once the station saw (or set) the flight controller's port at that speed in this boot (/tmp: gone at
# a reboot). An agent (re)started in the same boot then does not touch the port at all (not even `stty -F` to read
# it: every open of the UART runs its driver's start-up). Any speed change the station makes removes it first.
SPEED_MARK = "/tmp/uh-fc-speed"
# Uhiles 0.2.13+ (S00uhuart): every UART but the console set to 115200 raw at boot, before anything opens it, and held
# open from then on (never read), one line «<port> 115200» each. The station trusts it like SPEED_MARK: a port listed
# there at the wanted speed is never opened only to read or set its speed (the third hang of «Тести 2.1.3», 2026-12-10
# 01:03:11: the camera died during the SSH reader's `stty -F /dev/ttyS3` READ while Betaflight streamed at 115200).
UART_BOOT = "/tmp/uh-uart-boot"
# Uhiles 0.2.14+ finds the flight controller itself at every boot (S00uhfc → `uhagent --scan-fc --hold`; owner
# 2026-12-10: «підключаєш будь-який польотник, камера сканує і зберігає»): every UART but the console opened once,
# the saved one (/etc/uhfc.conf) taken in under a second, else every port at the common speeds. The station then
# only reads its result (SCAN_STATE) and never searches or changes a speed on that camera.
SCAN_INIT = "/etc/init.d/S00uhfc"
SCAN_STATE = "/tmp/uhfc.state"
SCAN_COMMAND = f"[ -e {SCAN_INIT} ] && {{ echo scanner=1; cat {SCAN_STATE} 2>/dev/null; }}"
SCAN_WAIT_S = 5  # the camera is still scanning (≈7 s at most): read again after this
# The camera's own scan read again while the data come (read-only: one login, `cat` of its result; nothing is opened,
# listened to or changed on a UART). Owner's drone 2026-12-10, 2.1.9: the station kept a flight controller found by its
# own older SSH search (ttyS3 MSP, no scan read ever), so it never saw the CRSF receiver input (ttyS2) the camera had
# found and saved, and the controls went over MSP, which Betaflight with a CRSF receiver does not take. Now the scan is
# read once for such a record, and again after every camera restart (the agent's uptime), at most every SCAN_REFRESH_S.
SCAN_REFRESH_S = 10
SCAN_TICK_MS = 2000
# A camera's UART speed is changed only once the camera has settled (owner's SSC30KQ 2026-12-08 21:11/21:13 and
# 2026-12-09 17:18: it hung ~70 s after power-on, CPU at 100 %, right after the station started its agent with the
# flight controller's port): at least SETTLE_S after boot and with the CPU less than BUSY_CPU % busy, and the agent's
# start changes it at most once a boot (CHANGED_MARK). A change that has to wait is not made: the command exits
# WAIT_CODE (the reader, the search) or the agent starts without the port (camera_agent), and the station tries again.
# The CPU, NEVER the load average («Тести 2.1.3», 2026-12-10): on the SSC30KQ with Waybeam ~12 SigmaStar MI driver
# threads (vpe0_P0_MAIN, vif0_P0_MAIN, venc0_P0_MAIN, mi_log…) always sit in D state, so the load stays at 12–13 with
# the CPU 90 % idle; «load < 2» never came true and the port stayed at 9600 for good («польотник не видно»).
SETTLE_S = 120
BUSY_CPU = 70  # % of the CPU busy over half a second (/proc/stat: idle + iowait = not busy)
CHANGED_MARK = "/tmp/uh-fc-speed-changed"
WAIT_CODE = 5
# The CPU busy % on the camera (busybox ash): /proc/stat's «cpu» line twice, half a second apart.
_STAT_READ = "read -r _ ka kb kc kd ke kf kg kh _ < /proc/stat"
_STAT_SUM = "${ka:-0}+${kb:-0}+${kc:-0}+${kd:-0}+${ke:-0}+${kf:-0}+${kg:-0}+${kh:-0}"
CPU_BUSY = (
    f"$( {_STAT_READ}; t=$(({_STAT_SUM})); i=$((${{kd:-0}}+${{ke:-0}})); "
    f"sleep 0.5 2>/dev/null || sleep 1; {_STAT_READ}; t=$(({_STAT_SUM}-t)); i=$((${{kd:-0}}+${{ke:-0}}-i)); "
    'if [ "$t" -gt 0 ]; then echo $(( (t-i)*100/t )); else echo 0; fi )'
)
CALM = f'[ "$(cut -d. -f1 /proc/uptime)" -ge {SETTLE_S} ] && [ "{CPU_BUSY}" -lt {BUSY_CPU} ]'
# Why a change must wait, as the camera says it: «young» / «busy» / «once» (already changed in this boot).
WHY_WAIT = (
    f'if ! [ "$(cut -d. -f1 /proc/uptime)" -ge {SETTLE_S} ]; then echo young; '
    f'elif ! [ "{CPU_BUSY}" -lt {BUSY_CPU} ]; then echo busy; else echo once; fi'
)
WAIT_S = {"busy": 60, "once": 600}  # «young»: until SETTLE_S after boot
QUIET_BYTES = 8  # fewer bytes than this in a second = a quiet port (a floating wire gives a byte or two)
READ_1S = "(timeout 1 cat <&4 2>/dev/null || timeout -t 1 cat <&4 2>/dev/null)"


def _mark(port: str, baud: int) -> str:
    """This port's line in SPEED_MARK (one line a port: the others kept)."""
    keep = f"grep -v '^{port} ' {SPEED_MARK} 2>/dev/null"
    return f"{{ {keep}; echo '{port} {baud}'; }} > {SPEED_MARK}.t && mv {SPEED_MARK}.t {SPEED_MARK}"


def _known(port: str, baud: int) -> str:
    """True on the camera when this port is known at this speed in this boot (set by the station or by the image at
    boot): nothing opens it to read or set its speed then."""
    return f"grep -qx '{port} {baud}' {SPEED_MARK} {UART_BOOT} 2>/dev/null"


def _may_change(port: str) -> str:
    """True on the camera when the agent's start (or the SSH reader) may change this port's speed now: a settled camera,
    and not changed by the station in this boot yet (CHANGED_MARK: one line a port changed)."""
    return f"{{ {CALM} && ! grep -qx '{port}' {CHANGED_MARK} 2>/dev/null; }}"


def _changed(port: str) -> str:
    return f"echo '{port}' >> {CHANGED_MARK}"


def stty(port: str, baud: int) -> str:
    """The port to this speed in raw mode. Known at it in this boot (_known): nothing at all, the port is not even
    opened. Else set at once, in ONE open (never read first: every open of the camera's UART runs its driver's
    start-up, and a read was what the camera died on), only when the camera has settled and the station has not
    changed a speed in this boot yet; else the command exits WAIT_CODE."""
    port, baud = check_port(port), check_baud(baud)
    return (
        f"{{ [ -c {port} ] || exit 3; if {_known(port, baud)}; then true; else "
        f"{_may_change(port)} || exit {WAIT_CODE}; {_note('begin', port, baud)}; {_changed(port)}; "
        f"stty -F {port} {baud} {STTY_FLAGS} 2>/dev/null && {_mark(port, baud)}; s=$?; {_note('end', port, baud)}; "
        f"[ $s = 0 ]; fi; }}"
    )


def _note(word: str, port: str, baud: int) -> str:
    """The camera's own log line, and the same into its syslog (tag uhuart: the camera black box keeps it across
    a watchdog reset on our firmware)."""
    drop = f"sed -i '\\#^{port} #d'"
    forget = f"{drop} {SPEED_MARK} 2>/dev/null; {drop} {UART_BOOT} 2>/dev/null; " if word == "begin" else ""
    return (
        f'{forget}echo "$(cat {BOOT_ID} 2>/dev/null) $(date +%s) {word} {port} {baud}" >> {PROBE_LOG}; '
        f'logger -t uhuart "probe {port} {baud} {word}" 2>/dev/null; sync'
    )


def speed_command(port: str) -> str:
    """The speed the port has now: from the marks when it is known in this boot (the port is not opened), else
    stty reads it (no change)."""
    port = check_port(port)
    known = f"sed -n 's#^{port} ##p' {SPEED_MARK} {UART_BOOT} 2>/dev/null | head -n 1"
    return (
        f'{STOP_OLD}; [ -c {port} ] || exit 3; s=$({known}); if [ -n "$s" ]; then echo "speed $s baud;"; '
        f"else stty -F {port} 2>/dev/null | head -n 1; fi"
    )


WAIT_WORD = "UHFC-WAIT"  # speed_once's answer when the change has to wait: «UHFC-WAIT <why> <uptime s>»


def speed_once(port: str, baud: int, hold: str = "") -> str:
    """The port to this speed unless it is known at it in this boot (_known: set by the station, or by the image at
    boot): then the port is not touched at all, not even opened to read it. Else it is set in ONE open, never read
    first, only on a settled camera and once a boot (_may_change), noted begin/end in the camera's log like a
    search's (PROBE_LOG); else nothing is changed, hold runs (the agent starts without the port) and the camera
    answers WAIT_WORD with the reason and its uptime."""
    port, baud = check_port(port), check_baud(baud)
    wait = f"{hold}; " if hold else ""
    return (
        f"{_known(port, baud)} || {{ [ -c {port} ] && if {_may_change(port)}; then {_note('begin', port, baud)}; "
        f"{_changed(port)}; stty -F {port} {baud} {STTY_FLAGS} 2>/dev/null && {_mark(port, baud)}; "
        f"{_note('end', port, baud)}; "
        f'else {wait}echo "{WAIT_WORD} $({WHY_WAIT}) $(cut -d. -f1 /proc/uptime)"; fi; }}'
    )


def parse_wait(text: str):
    """(why, seconds to wait) from a WAIT_WORD answer, else None."""
    found = re.search(rf"{WAIT_WORD} (young|busy|once) (\d+)", str(text or ""))
    if not found:
        return None
    why, uptime = found.group(1), int(found.group(2))
    return why, (max(10, SETTLE_S - uptime + 5) if why == "young" else WAIT_S[why])


def parse_speed(text: str) -> int | None:
    found = re.search(r"speed\s+(\d+)", str(text or ""))
    return int(found.group(1)) if found else None


def probe_command(port: str, baud: int, current, ask: bool, guard: bool, limit: int = 2048) -> str:
    """One look at a port, holding it open the whole time (one open = the port is set up once).
    baud != current: the speed changes. With guard, first listen at the current speed: anything arriving = exit 4,
    nothing changed. The change is noted in the camera's log before it is made. ask: one MSP "which flight controller
    are you?" in the middle of the second of listening; else nothing is written. Bytes come back as hex text."""
    port, baud = check_port(port), check_baud(baud)
    change = baud != current
    parts = [STOP_OLD, f"[ -c {port} ] || exit 3", f"exec 4<>{port} || exit 3"]
    if change and guard:
        parts.append(f'n=$( {READ_1S} | head -c 64 | wc -c); [ "$n" -ge {QUIET_BYTES} ] && {{ echo BUSY; exit 4; }}')
    if change:
        parts.append(f"{CALM} || exit {WAIT_CODE}")  # a search changes speeds only on a settled camera too
        parts.append(_note("begin", port, baud))
        parts.append(f"stty -F {port} {baud} {STTY_FLAGS} 2>/dev/null || {{ {_note('end', port, baud)}; exit 3; }}")
    else:
        parts.append(f"stty -F {port} {STTY_FLAGS} 2>/dev/null || exit 3")
    read = f"{READ_1S} | head -c {int(limit)} | od -An -v -tx1"
    parts.append(f"(sleep 0.3; printf '{MSP_ASK}' >&4) & {read}" if ask else read)
    if change:
        parts.append(_note("end", port, baud))
    return "; ".join(parts)


# Before a search: keep the log short, say whether the last speed change never ended (the camera hung on it).
HANG_COMMAND = (
    f"[ -f {PROBE_LOG} ] && tail -n 80 {PROBE_LOG} > {PROBE_LOG}.t && mv {PROBE_LOG}.t {PROBE_LOG}; "
    f"echo BOOT $(cat {BOOT_ID} 2>/dev/null); tail -n 1 {PROBE_LOG} 2>/dev/null; "
    f'echo UP $(cut -d. -f1 /proc/uptime) "{CPU_BUSY}"'
)


def parse_settle(text: str):
    """Seconds to wait before a search may change speeds on this camera (0 = now), from HANG_COMMAND's «UP» line:
    its uptime and the CPU busy % (none = an older answer: the probe's own CALM check still guards every change)."""
    found = re.search(r"^UP (\d+) (\d+)\s*$", str(text or ""), re.M)
    if not found:
        return 0
    uptime, busy = int(found.group(1)), int(found.group(2))
    if uptime < SETTLE_S:
        return max(10, SETTLE_S - uptime + 5)
    return WAIT_S["busy"] if busy >= BUSY_CPU else 0


def camera_calm(report) -> bool:
    """The agent's report says the camera has settled: SETTLE_S after boot and the CPU less than BUSY_CPU % busy.
    The load average is not looked at (see BUSY_CPU); an agent that sends no CPU figure = not known calm."""
    report = report or {}
    uptime, busy = report.get("uptimeS"), report.get("cpuBusy")
    return (
        isinstance(uptime, (int, float)) and isinstance(busy, (int, float)) and uptime >= SETTLE_S and busy < BUSY_CPU
    )


class _Wait(Exception):
    """The camera said a speed change must wait (WAIT_CODE)."""


def parse_hang(text: str):
    """(port, speed) of a change that began in an earlier boot and never ended, else None."""
    boot, last = "", []
    for line in str(text or "").splitlines():
        words = line.split()
        if words[:1] == ["BOOT"]:
            boot = words[1] if len(words) > 1 else ""
        elif words and words[0] != "UP":
            last = words
    if len(last) == 5 and last[2] == "begin" and last[0] != boot and PORT_RE.match(last[3]) and last[4].isdigit():
        return (last[3], int(last[4]))
    return None


def sample_command(port: str, baud: int) -> str:
    """Listen for about a second; ask MSP once in the middle. Bytes come back as hex text."""
    port, baud = check_port(port), check_baud(baud)
    read = f"(timeout 1 cat {port} 2>/dev/null || timeout -t 1 cat {port} 2>/dev/null)"
    return (
        f"{STOP_OLD}; {stty(port, baud)} || exit 3; "
        f"(sleep 0.3; printf '{MSP_ASK}' > {port}) & {read} | head -c 2048 | od -An -v -tx1"
    )


def stream_command(port: str, baud: int) -> str:
    """Read the port for as long as the channel is open; what the station sends goes to the port."""
    port, baud = check_port(port), check_baud(baud)
    return (
        f"{STOP_OLD}; {stty(port, baud)} || exit 3; "
        f"exec 3<&0; cat <&3 > {port} & echo $! > {PID_FILE}; echo $$ >> {PID_FILE}; exec cat {port}"
    )


def reader_action(port: str, baud: int) -> str:
    """The SSH reader's line in the camera's black box (camera_journal)."""
    return f"fc-link: SSH-читач {port} {baud} (stty лише коли швидкість невідома)"


def _journal(host, action, result):
    try:
        import camera_journal

        camera_journal.note(host, action, result)
    except Exception:  # noqa: BLE001 - only the report
        pass


def parse_hex(text: str) -> bytes:
    return bytes(int(h, 16) for h in re.findall(r"\b[0-9a-fA-F]{2}\b", str(text or "")))


def identify(data: bytes) -> dict | None:
    """{protocol, detail} when the bytes hold valid packets of a known protocol."""
    if not data:
        return None
    try:
        from pymavlink.dialects.v20 import ardupilotmega as mavlink

        parser = mavlink.MAVLink(None)
        parser.robust_parsing = True
        # Only messages the dialect knows: pymavlink returns an unknown message id without checking its CRC, so
        # line noise (a receiver on another port, measured on the real camera 2026-12-07) looked like MAVLink.
        messages = [
            m
            for m in (parser.parse_buffer(data) or [])
            if m.get_type() != "BAD_DATA" and not m.get_type().startswith("UNKNOWN")
        ]
    except Exception:
        messages = []
    if len(messages) >= 2:
        beat = next((m for m in messages if m.get_type() == "HEARTBEAT"), None)
        return {"protocol": "MAVLink", "detail": AUTOPILOTS.get(getattr(beat, "autopilot", -1), "")}
    frames = [f for f in MspParser().feed(data) if f.direction == ">"]
    if frames:
        variant = next((f.payload[:4].decode("ascii", "ignore") for f in frames if f.command == MSP_FC_VARIANT), "")
        return {"protocol": "MSP", "detail": VARIANTS.get(variant, variant)}
    if crsf_stream(data):
        return {"protocol": "CRSF", "detail": ""}
    return None


# CRSF frames start with a device address: the flight controller, the radio, the TX module, the receiver.
CRSF_ADDRESSES = frozenset({0xC8, 0xEA, 0xEE, 0xEC})
CRSF_MIN_SHARE = 0.5  # a real CRSF line is frames end to end; noise has a stray valid frame now and then


def crsf_stream(data: bytes) -> bool:
    """The bytes are a CRSF stream: ≥2 frames that start with a CRSF address and pass the CRC, together covering at
    least half of the bytes. A stream read at the wrong speed is noise, and noise once in a while holds a frame whose
    one-byte CRC happens to match: the old check (any 2 frames, no address) called ~7 % of 4 KB of noise «CRSF» and
    took a MAVLink port heard at the wrong speed for a receiver (virtual camera e2e 11а, 2026-12-11)."""
    data = bytes(data or b"")
    frames = covered = i = 0
    while i + 4 <= len(data):
        length = data[i + 1]
        end = i + 2 + length
        if data[i] in CRSF_ADDRESSES and 2 <= length <= 62 and end <= len(data):
            if crc8_dvb_s2(data[i + 2 : end - 1]) == data[end - 1]:
                frames, covered, i = frames + 1, covered + end - i, end
                continue
        i += 1  # not a frame here: look at the next byte
    return frames >= 2 and covered >= CRSF_MIN_SHARE * len(data)


PROBE_PAUSE_S = 0.5  # one look at a time, with a pause between them


def _sample(session, port, baud, current, ask=False, guard=False, limit=2048):
    code, text = session.run(probe_command(port, baud, current, ask=ask, guard=guard, limit=limit))
    if code == WAIT_CODE:
        raise _Wait()
    return code, parse_hex(text)


def _wanted(found, wanted_protocol):
    return bool(found) and (not wanted_protocol or found["protocol"] == wanted_protocol)


def _listen(session, port, bauds, wanted_protocol, avoid, wait):
    """Listen without writing: at the port's own speed (when it is one of ours), then at the first speed.
    {kind: found|stream|quiet|denied|avoided, found, current, original}."""
    first = bauds[0]
    wait()
    code, text = session.run(speed_command(port))
    if code in (2, 3):  # 2: the shell could not open it
        return {"kind": "denied"}
    original = parse_speed(text)
    if original in bauds and original != first:
        code, data = _sample(session, port, original, original)
        found = identify(data)
        if code == 0 and _wanted(found, wanted_protocol):
            return {"kind": "found", "found": {"port": port, "baud": original, **found}, "current": original}
        wait()
    if original != first and (port, first) in avoid:
        return {"kind": "avoided", "current": original, "original": original}
    # The first speed even under a stream: every station since 2.0.34 opened the ports at 115200 without harm.
    code, data = _sample(session, port, first, original)
    if code in (2, 3):
        return {"kind": "denied"}
    found = identify(data)
    if _wanted(found, wanted_protocol):
        return {"kind": "found", "found": {"port": port, "baud": first, **found}, "current": first}
    kind = "stream" if len(data) >= QUIET_BYTES or found else "quiet"
    return {"kind": kind, "current": first, "original": original}


def survey(session, ports, bauds=AUTO_BAUDS, wanted_protocol="", pause=time.sleep, avoid=(), first_only=True):
    """Every port listened to first (nothing written, no speed but the first), then only the quiet ones asked,
    each speed on all of them before the next, a speed changed only while nothing arrives, the old speed put back
    after. {found, rows: {port: {kind, ...}}, hung}: hung = the speed change the camera hung on last time."""
    ports = [p for p in ports if p not in NEVER_PORTS]
    _code, text = session.run(HANG_COMMAND)
    hung = parse_hang(text)
    settle = parse_settle(text)
    if settle:  # a young or busy camera: nothing listened to or changed, the station looks again later
        return {"found": None, "rows": {}, "hung": hung, "wait": settle}
    try:
        return _survey(session, ports, bauds, wanted_protocol, pause, avoid, first_only, hung)
    except _Wait:
        return {"found": None, "rows": {}, "hung": hung, "wait": WAIT_S["busy"]}


def _survey(session, ports, bauds, wanted_protocol, pause, avoid, first_only, hung):
    avoid = {(str(p), int(b)) for p, b in avoid} | ({hung} if hung else set())
    started = [False]

    def wait():
        if started[0]:
            pause(PROBE_PAUSE_S)
        started[0] = True

    def done(found):
        return {"found": found, "rows": rows, "hung": hung}

    rows, found = {}, None
    for port in ports:
        rows[port] = row = _listen(session, port, bauds, wanted_protocol, avoid, wait)
        if row["kind"] == "found":
            found = found or row["found"]
            if first_only:
                return done(found)
    quiet = [p for p in ports if rows[p]["kind"] == "quiet"]
    for baud in bauds:
        for port in list(quiet):
            if found and first_only:
                break
            row = rows[port]
            if (port, baud) in avoid:
                continue
            wait()
            code, data = _sample(session, port, baud, row["current"], ask=True, guard=True)
            if code == 4:
                row["kind"] = "stream"  # it came alive: never another speed under it
            elif code in (2, 3):
                continue  # this speed cannot be set here (busybox's stty knows only the standard ones)
            else:
                row["current"] = baud
                got = identify(data)
                if _wanted(got, wanted_protocol):
                    row.update(kind="found", found={"port": port, "baud": baud, **got})
                    found = found or row["found"]
                elif len(data) >= QUIET_BYTES or got:
                    row["kind"] = "stream"
            if row["kind"] != "quiet":
                quiet.remove(port)
    for port in quiet:  # the old speed back on every port that stayed quiet
        row = rows[port]
        original = row.get("original")
        if original and original != row["current"] and original in BAUDS and (port, original) not in avoid:
            wait()
            code, _data = _sample(session, port, original, row["current"], guard=True)
            if code == 0:
                row["current"] = original
    return done(found)


NAME_LOOKS = 2  # MAVLink names its autopilot once a second (HEARTBEAT); 2048 bytes of a fast stream may miss it


def _name_mavlink(session, found, pause=time.sleep):
    """A MAVLink find without the autopilot's name: listen again at the same speed (nothing written, no change),
    longer, until a HEARTBEAT says who it is."""
    if not found or found.get("protocol") != "MAVLink" or found.get("detail"):
        return found
    for _ in range(NAME_LOOKS):
        pause(PROBE_PAUSE_S)
        code, data = _sample(session, found["port"], found["baud"], found["baud"], limit=65536)
        named = identify(data) if code == 0 else None
        if named and named.get("protocol") == "MAVLink" and named.get("detail"):
            return {**found, "detail": named["detail"]}
    return found


def detect(session, ports=None, bauds=AUTO_BAUDS, wanted_protocol="", pause=time.sleep, avoid=(), report=None):
    """The first port and speed that speak a known protocol, else None. report (a dict) gets the survey."""
    if ports is None:
        _code, text = session.run(LIST_COMMAND)
        ports = parse_ports(text)
    result = survey(session, ports, bauds, wanted_protocol, pause, avoid)
    result["found"] = _name_mavlink(session, result.get("found"), pause)
    if report is not None:
        report.update(result)
    return result["found"]


def parse_scan(text: str):
    """The camera's own scan (SCAN_COMMAND's output): None for an image without the scanner, else {status: found /
    none / failed / scanning, port, baud, protocol, variant, quick, found: [{port, baud, protocol, detail}], unknown:
    [ports], hung: "port speed", waiting / waiting_rc: the saved controller's ports, silent at the scan}."""
    out = {"found": [], "unknown": []}
    scanner = False
    for line in (text or "").splitlines():
        key, sep, value = line.strip().partition("=")
        if not sep:
            continue
        if key == "scanner":
            scanner = True
        elif key == "found":
            parts = value.split()
            if len(parts) >= 3 and parts[1].isdigit():
                variant = parts[3] if len(parts) > 3 and parts[3] != "-" else ""
                out["found"].append(
                    {
                        "port": parts[0],
                        "baud": int(parts[1]),
                        "protocol": parts[2],
                        "detail": VARIANTS.get(variant, variant),
                    }
                )
        elif key == "unknown":
            if value.split():
                out["unknown"].append(value.split()[0])
        else:
            out[key] = value
    if not scanner:
        return None
    out.setdefault("status", "scanning")
    return out


def scan_link(scan: dict) -> dict | None:
    """The flight controller the station reads from the camera's scan: its chosen one when the station has a reader
    for that protocol, else the first that has one (LTM / SmartPort are only shown). With "rc": the flight
    controller's CRSF receiver input on another port (scan_rc), where the channels go."""
    found = list((scan or {}).get("found") or [])
    chosen = [f for f in found if f["port"] == scan.get("port") and str(f["baud"]) == str(scan.get("baud"))]
    for item in chosen + found:
        if item["protocol"] in PROTOCOLS:
            try:
                check_port(item["port"])
                check_baud(item["baud"])
            except (TypeError, ValueError):
                continue
            link = dict(item)
            rc = scan_rc(scan, link)
            if rc:
                link["rc"] = rc
            return link
    return scan_waiting(scan) if not found else None


def scan_waiting(scan: dict) -> dict | None:
    """The saved flight controller that was silent at the camera's start (its power may come later): the camera keeps its
    ports open at its speeds and names them («waiting=», «waiting_rc=»), so it is read there as soon as it speaks."""
    words = str((scan or {}).get("waiting") or "").split()
    if len(words) < 3 or words[2] not in PROTOCOLS:
        return None
    try:
        port, baud = check_port(words[0]), int(words[1])
        check_baud(baud)
    except (TypeError, ValueError):
        return None
    variant = words[3] if len(words) > 3 and words[3] != "-" else ""
    link = {"port": port, "baud": baud, "protocol": words[2], "detail": VARIANTS.get(variant, variant)}
    rc = str(scan.get("waiting_rc") or "").split()
    rc = check_rc({"port": rc[0], "baud": rc[1], "protocol": rc[2]}) if len(rc) >= 3 else None
    if rc and rc["port"] != port:
        link["rc"] = rc
    return link


def check_rc(rc) -> dict | None:
    """A receiver-input port as {port, baud, protocol: "CRSF"}, or None."""
    try:
        port = check_port((rc or {}).get("port"))
        baud = int((rc or {}).get("baud"))
    except (TypeError, ValueError, AttributeError):
        return None
    if baud not in RC_BAUDS or (rc or {}).get("protocol") != "CRSF":
        return None
    return {"port": port, "baud": baud, "protocol": "CRSF"}


def scan_rc(scan: dict, link: dict) -> dict | None:
    """The flight controller's CRSF receiver input the camera found on ANOTHER port than the telemetry link: the
    scan's own «rc=<port> <speed> CRSF» (agents from 2026-12-10), else (an older scan) a CRSF port among «found=»
    that is not a receiver's output. None: the channels go to the link's own port in its protocol."""
    rc = None
    words = str((scan or {}).get("rc") or "").split()
    if len(words) >= 3:
        rc = check_rc({"port": words[0], "baud": words[1], "protocol": words[2]})
    elif "rc" not in (scan or {}):
        for item in (scan or {}).get("found") or []:
            if item.get("protocol") == "CRSF" and item.get("detail") != VARIANTS[RECEIVER_OUT]:
                rc = check_rc(item)
                if rc:
                    break
    if not rc or rc["port"] == (link or {}).get("port"):
        return None
    return rc


def link_text(link: dict) -> str:
    if not link:
        return ""
    port = link["port"].replace("/dev/", "")
    detail = f" · {link['detail']}" if link.get("detail") else ""
    return f"{link['protocol']} · порт {port} · {link['baud']}{detail}"


# A camera without the FC scanner (an older image): the way is to update it, never a port by hand (owner 2026-12-10).
UPDATE_ADVICE = "оновіть прошивку камери (Uhiles 0.2.14+ сама знаходить польотник)"


def scan_reason(scan: dict, streams=None) -> str:
    """Why the camera's own scan found no flight controller the station can read."""
    if scan.get("status") == "failed":
        return "камера не змогла перевірити порти"
    others = [f for f in scan.get("found") or [] if f["protocol"] not in PROTOCOLS]
    if others:
        item = others[0]
        return f"на {item['port'].replace('/dev/', '')} {item['protocol']} ({item['baud']}) — станція його не читає"
    hung = scan.get("hung", "")
    text = "на портах камери нічого не відповідає; підключіть польотник"
    names = [p.replace("/dev/", "") for p in streams or scan.get("unknown") or []]
    if names:
        text = fc_advice.unknown_stream(names)  # which speeds the camera tries and what to set (audit 2.1.48, U15)
    if hung:
        port, _, speed = hung.partition(" ")
        text += f" (камера колись зависла на {port.replace('/dev/', '')} {speed} — цю швидкість пропущено)"
    return text


class _NotWanted(Exception):
    """The flight this SSH reader was started for is over."""


def _end(channel, shell):
    """Close an SSH reader's channel and its login; a camera that is gone is no error."""
    for closer in (lambda: channel and channel.close(), lambda: shell and shell.__exit__(None, None, None)):
        try:
            closer()
        except Exception:  # noqa: BLE001
            pass


class FcLinkRuntime(QObject):
    """Finds the flight controller on the camera and brings its data to the station's readers."""

    changed = Signal()
    _detected = Signal(str, object)
    _data = Signal(int, bytes)
    rawData = Signal(bytes)  # everything the flight controller sends (for the port bridge)
    _ended = Signal(int)
    _scan_read = Signal(str, object)

    def __init__(
        self,
        devices,
        connections,
        shell_for,
        store_path: Path,
        mavlink=None,
        msp=None,
        crsf=None,
        router=None,
        may_probe=lambda: True,
        run_async=True,
        clock=time.monotonic,
    ):
        super().__init__()
        self._devices = devices
        self._connections = connections
        self._shell_for = shell_for
        self._path = Path(store_path)
        self._mavlink, self._msp, self._crsf, self._router = mavlink, msp, crsf, router
        self._may_probe = may_probe
        self._run_async = run_async
        # Code audit 2.1.26: paramiko's sendall waits without a limit when the SSH window is full or a rekey runs (24 s);
        # the MSP questions (a screen timer) and the configurator's bytes go through one writer thread instead.
        self._writer = gui_offload.Worker("fc-ssh-write")
        self._writes_lock = threading.Lock()
        self._writes_waiting = 0
        self._clock = clock
        self._store = self._load()
        self._active = False
        self._peek = ""  # a camera read on the home screen only to learn the drone's arm state (station reopened)
        self._state = "idle"  # idle, searching, none, streaming, waiting
        self._generation = 0
        self._channel = None
        self._shell = None
        self._reader_lock = threading.Lock()  # the reader's thread hands them over, the screen's thread takes them
        self._searched_at = {}
        # The first look of a flight may listen on the ports; a later one only reads what the camera itself found.
        self._may_listen = False
        self._listening = False
        self._looked = {}  # device → time.time(): the last look of this flight that got an answer
        self.stream_device = ""  # the camera whose flight controller the readers hear (camera_agent: whose switches)
        self._wait_until = {}  # device → clock(): its camera is young or busy, no search on it before then
        self._reader_wait = False  # the SSH reader ended because a speed change has to wait (WAIT_CODE)
        self._udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self._detected.connect(self._apply_detected)
        self._data.connect(self._route)
        self._ended.connect(self._stream_ended)
        self._retry = QTimer(self)
        self._retry.setSingleShot(True)
        self._retry.setInterval(3000)
        self._retry.timeout.connect(self._start)
        self._poll = QTimer(self)
        self._poll.setInterval(250)
        self._poll.timeout.connect(self._ask_msp)
        self._poll_index = 0
        # ArduPilot (MAVLink through the agent): its switches, rudder arming and battery limits are READ (audit 2.1.37
        # Є): 8 parameters every PARAM_TICK_MS, the whole list once, then again every PARAM_SWEEP_S.
        self._params = QTimer(self)
        self._params.setInterval(PARAM_TICK_MS)
        self._params.timeout.connect(self._ask_params)
        self._param_index = 0
        self._param_rest = 0
        self._param_sweeps = 0
        self._data_at = -1e9
        self._told_streaming = -1
        self._external = False
        self._surveying = ""  # the camera the ground search is listening on now
        self.leave_alone = lambda device_id: False  # camera_agent.leave_alone: another station flies it
        self._survey = QTimer(self)
        self._survey.setInterval(SURVEY_TICK_MS)
        self._survey.timeout.connect(self.surveyOnce)
        self._agent = None  # camera_agent.CameraAgent: the data through it when it can (use_agent)
        self._via_agent = False
        self._agent_bad_since = None
        self._route_timer = QTimer(self)
        self._route_timer.setInterval(ROUTE_TICK_MS)
        self._route_timer.timeout.connect(self._check_route)
        self._waited_at = None  # the SSH reader's last try had to wait (WAIT_CODE): when
        self._coming_gave_up = -1e9  # waited for the station's agent in vain: when (the SSH reader then)
        self._calm_timer = QTimer(self)  # while it waits and the agent answers: no login until the camera is calm
        self._calm_timer.setInterval(ROUTE_TICK_MS)
        self._calm_timer.timeout.connect(self._after_wait)
        self._scan_reading = ""  # the camera whose scan result is being read now (read-only)
        self._scan_tried = {}  # device → clock(): its scan result was last asked for then
        self._scan_read.connect(self._apply_scan_read)
        self._scan_timer = QTimer(self)
        self._scan_timer.setInterval(SCAN_TICK_MS)
        self._scan_timer.timeout.connect(self.refreshScan)
        self._first_data = QTimer(self)
        self._first_data.setSingleShot(True)
        self._first_data.setInterval(FIRST_DATA_MS)
        self._first_data.timeout.connect(self.changed)

    def use_agent(self, agent):
        """The camera agent (protocol v5) brings the flight controller's data when it can; SSH otherwise."""
        self._agent = agent

    # --- saved per camera: what was found (old records may still carry a port set by hand: ignored) ---------
    def _load(self) -> dict:
        return read_json_dict(self._path)

    def forget(self, device_id):
        """A camera deleted from the archive: what was found on its UART goes."""
        if self._store.pop(device_id, None) is not None:
            self._save()

    def _save(self):
        try:
            write_json_atomic(self._path, self._store, ensure_ascii=False)
        except OSError:
            pass

    def _device(self):
        return getattr(self._devices, "activeId", "") or self._peek

    def _peeking(self) -> bool:
        return bool(self._peek) and not getattr(self._devices, "activeId", "")

    def peek(self, device_id):
        """The station opened again while its agent was steering a drone (owner 2026-12-11, «А»): the flight
        controller's data are read on the home screen only to learn whether the drone is armed — its saved port only,
        never a search (that listens on every port of a camera whose drone may be flying). "" ends it."""
        device_id = str(device_id or "")
        if device_id == self._peek:
            return
        self._peek = device_id
        if getattr(self._devices, "activeId", ""):
            return  # the flight screen has the data already
        if device_id:
            self._active = True
            self._start()
        else:
            self.setActive(False)

    def _entry(self, device=None) -> dict:
        return dict(self._store.get(self._device() if device is None else device, {}))

    def _link(self, device=None) -> dict:
        """The port, speed and protocol to use: what was found (no port by hand any more, owner 2026-12-10)."""
        entry = self._entry(device)
        found = entry.get("found") or {}
        link = {k: found.get(k) for k in ("port", "baud", "protocol")}
        link["detail"] = found.get("detail", "")
        try:
            check_port(link["port"])
            check_baud(link["baud"])
        except (TypeError, ValueError):
            return {}
        # The receiver input the camera found goes with the camera's own find.
        rc = check_rc(found.get("rc"))
        if rc and rc["port"] != link["port"]:
            link["rc"] = rc
        return link if link.get("protocol") in PROTOCOLS else {}

    # --- what QML shows ---------------------------------------------------------------------
    @Property(str, notify=changed)
    def text(self):
        link = self._use_link()
        if self._state == "searching":
            return "шукаю польотник на портах камери…"
        if self._reader_link() is not None and not link:
            return "чекаю дані від камери (керує інша станція)"
        if self._state == "streaming" and link:
            return "дані надходять · " + link_text(link) + (" · через камеру" if self._via_agent else "")
        if self._state == "waiting" and link:
            return "чекаю дані · " + link_text(link)
        if link:
            return link_text(link)
        if self._state == "none":
            streams = [p.replace("/dev/", "") for p in self._entry().get("streams") or []]
            if streams:
                return f"на {', '.join(streams)} невідомий потік: " + UPDATE_ADVICE
            return "польотник на портах камери не знайдено"
        return "ще не шукали"

    def alive(self) -> bool:
        """For the link doctor: the flight controller's data came through the camera just now."""
        return self._state == "streaming" and self._clock() - self._data_at <= 2.0

    def data_age(self) -> float:
        """Seconds since the flight controller's last data."""
        return self._clock() - self._data_at

    @Property(bool, notify=changed)
    def streaming(self):
        return self._state == "streaming"

    # --- one camera from its ⚙ on the home screen (owner, 2026-12-05 «менше кнопок») ----------------
    @Slot(str, result=bool)
    def hasFcFor(self, device_id):
        """The station (or the camera's own scan) found this camera's flight controller."""
        return bool(self._entry(str(device_id or "")).get("found"))

    @Slot(str, result="QVariantMap")
    def lineFor(self, device_id):
        """The camera ⚙ «Польотник» line (owner «Б», 2026-12-08): {text, ok} — «Betaflight (MSP) · ttyS3 · 115200 ✓ ·
        через агента камери», or «не знайдено» with the reason. Live state only for the camera flown now."""
        device_id = str(device_id or "")
        link = self._link(device_id)
        live = device_id == self._device()
        if live and self._state == "searching":
            return {"text": "шукаю на портах камери…", "ok": None}
        scan = self._entry(device_id).get("scan")
        if not link and scan:
            return {"text": "не знайдено: " + scan_reason(scan, self._entry(device_id).get("streams")), "ok": False}
        if not link:
            if live and self._state == "none":
                streams = [p.replace("/dev/", "") for p in self._entry(device_id).get("streams") or []]
                if streams:
                    reason = f"на {', '.join(streams)} невідомий потік — " + UPDATE_ADVICE
                else:
                    reason = "на портах камери нічого не відповідає"
                if self._entry(device_id).get("scanAbsent") and not streams:
                    reason += "; " + UPDATE_ADVICE
                return {"text": "не знайдено: " + reason, "ok": False}
            return {"text": "не знайдено: станція ще не шукала (шукає, коли камеру вибрано для польоту)", "ok": None}
        name = f"{link['detail']} ({link['protocol']})" if link.get("detail") else link["protocol"]
        parts = [name, link["port"].replace("/dev/", ""), str(link["baud"])]
        if link.get("rc"):  # the channels go to the flight controller's CRSF receiver input on another port
            parts.append(f"приймач CRSF: {link['rc']['port'].replace('/dev/', '')}")
        text = " · ".join(parts)
        if live and self._state == "streaming":
            return {"text": text + " ✓" + (" · через камеру" if self._via_agent else ""), "ok": True}
        late = bool(scan_waiting(scan))  # silent at the camera's start: waited for, not «found»
        if live and self._state == "waiting":
            if scan and not late:
                return {
                    "text": text + " · даних немає: можливо, підключено інший польотник",
                    "ok": None,
                }
            return {"text": text + " · чекаю дані", "ok": None}
        if late:
            return {"text": text + " · чекаю дані", "ok": None}
        if scan:
            return {"text": text + " · камера знайшла сама", "ok": True}
        return {"text": text + " · знайдено раніше", "ok": True}

    @Slot(str, result="QVariantMap")
    def plainFor(self, device_id):
        """The ⚙ «Польотник» line in plain words (owner 2026-12-20): {plain: «Betaflight · знайдено автоматично»,
        tech: «ttyS3 · 115200 · приймач CRSF: ttyS2»} — the ports and speeds go to «Для діагностики»."""
        device_id = str(device_id or "")
        line = self.lineFor(device_id)
        link = self._link(device_id)
        if not link:
            return {"plain": line["text"], "tech": ""}
        name = link.get("detail") or link["protocol"]
        parts = [link["port"].replace("/dev/", ""), str(link["baud"])]
        if link.get("rc"):
            parts.append(f"приймач CRSF: {link['rc']['port'].replace('/dev/', '')}")
        base = f"{link['detail']} ({link['protocol']})" if link.get("detail") else link["protocol"]
        rest = line["text"][len(" · ".join([base] + parts)) :]
        tech = " · ".join(parts)
        if "через камеру" in rest:
            tech += " · через камеру"
        if rest.startswith(" ✓"):
            note = "працює"
        elif rest.startswith(" · даних немає") or rest.startswith(" · чекаю дані"):
            note = rest[3:]
        else:
            note = "знайдено автоматично"
        return {"plain": f"{name} · {note}", "tech": tech}

    # --- control -------------------------------------------------------------------------------
    @Slot(bool)
    def setActive(self, active):
        self._active = bool(active)
        if self._active:
            self._may_listen = True
            self._looked.clear()
            self._scan_timer.start()
            self._first_data.start()
            self._start()
        else:
            self._scan_timer.stop()
            self._first_data.stop()
            self._stop()
            self._state = "idle" if not self._use_link() else self._state
            self.changed.emit()

    @Property(bool, notify=changed)
    def expecting(self):
        """The flight screen has just opened and the controller's data are due: not «польотник не видно» yet."""
        return self._active and self._first_data.isActive()

    @Slot()
    def search(self):
        """Look for the flight controller again (the pilot asked)."""
        entry = self._entry()
        entry.pop("found", None)
        self._store[self._device()] = entry
        self._searched_at.pop(self._device(), None)
        self._may_listen = True
        self._looked.pop(self._device(), None)
        self._save()
        self._restart()

    # --- on the ground, by itself: cameras on the home screen ------------------------------------
    def startSurvey(self):
        self._survey.start()
        QTimer.singleShot(5000, self.surveyOnce)

    def _scan_stale(self, device) -> bool:
        """The camera restarted since its scan was read (the agent's uptime says so): a new flight controller may have
        been found at that boot, so the result is read again (one short login per camera restart)."""
        scan = self._entry(device).get("scan") or {}
        if not scan.get("at") or device != self._device():
            return False
        return self._booted_since(scan["at"])

    def _booted_since(self, at) -> bool:
        """The active camera restarted after `at` (time.time()), from its agent's uptime; False when not known."""
        uptime = self._agent_report().get("uptimeS")
        if not at or not isinstance(uptime, (int, float)) or uptime <= 0:
            return False
        return time.time() - uptime > float(at) + 30

    def _scan_due(self, device) -> bool:
        """The camera's own scan should be read (again): a flight controller known without it (the station's own
        older search, before the camera scanned by itself), or the camera restarted since it was read (a camera that
        had no scanner then: since that was seen)."""
        entry = self._entry(device)
        if not entry.get("found") or device != self._device():
            return False
        if entry.get("scan"):
            return self._booted_since(entry["scan"].get("at"))
        if entry.get("scanAbsent"):
            return self._booted_since(entry["scanAbsent"])
        return True

    @Slot()
    def refreshScan(self):
        """Reads the active camera's own scan result when due (_scan_due): read-only, never a search. A new receiver
        input (rc) goes into the agent's config by itself (camera_agent: on the ground); another telemetry port moves
        the data there. Only while the camera's agent answers (a camera still starting gets no login)."""
        device = self._device()
        if not self._active or not device or self._scan_reading or self._surveying or self._state == "searching":
            return
        if self._clock() - self._scan_tried.get(device, -1e9) < SCAN_REFRESH_S or not self._scan_due(device):
            return
        if not self._agent_report():
            return  # the camera is starting (no login then); its agent's report also tells a restart
        if self._reader_link() is not None:
            return  # another station flies it: that station reads the camera's scan
        host = self._host()
        if not host:
            return
        self._scan_tried[device] = self._clock()
        self._scan_reading = device

        def work():
            result = None
            try:
                with self._shell_for(host) as session:
                    _code, text = session.run(SCAN_COMMAND)
                scan = parse_scan(text)
                if scan is None:
                    result = {"absent": True}
                elif scan["status"] != "scanning":
                    scan["at"] = time.time()
                    result = {"found": scan_link(scan), "streams": scan["unknown"], "scan": scan}
            except Exception as error:
                fc_log.warn("fc-scan", "flight controller scan read failed", error)
                result = None
            self._scan_read.emit(device, result)

        self._run(work, lambda: self._scan_read.emit(device, None))

    def _apply_scan_read(self, device, result):
        if device == self._scan_reading:
            self._scan_reading = ""
        if not result:
            return  # no answer, or still scanning: asked again after SCAN_REFRESH_S
        entry = dict(self._store.get(device, {}))
        before = self._link(device)
        if result.get("absent"):
            entry["scanAbsent"] = time.time()  # an image without the scanner: the station's own find stays
        else:
            entry.pop("scanAbsent", None)
            # The camera's own scan is the truth (as _apply_detected): another flight controller, or none, replaces it.
            entry["scan"] = {k: v for k, v in result["scan"].items() if k != "unknown"}
            if result["found"]:
                entry["found"] = result["found"]
            elif not (self._state == "streaming" and device == self._device()):
                entry.pop("found", None)  # (a scan that found nothing on a port whose data come right now missed it)
            entry["streams"] = list(result.get("streams") or [])
        self._store[device] = entry
        self._save()
        after = self._link(device)
        data = ("port", "baud", "protocol")
        if self._active and device == self._device() and [before.get(k) for k in data] != [after.get(k) for k in data]:
            self._restart()  # the data come from another port now (or none was found)
        else:
            self.changed.emit()

    def _wants_survey(self, item) -> bool:
        device = item.get("id", "")
        if not device or item.get("archived") or item.get("onboardingState", "ready") != "ready":
            return False
        if not (item.get("openipcIdentity") or {}).get("prepared"):
            return False  # only cameras on the home screen
        if self.hasFcFor(device) or self._clock() - self._searched_at.get(device, -1e9) < SURVEY_EVERY_S:
            return False
        if self._clock() < self._wait_until.get(device, -1e9):
            return False
        # The flying camera looks for itself (setActive); the ground search never touches it then.
        return not (self._active and device == self._device())

    @Slot()
    def surveyOnce(self):
        if self._surveying or self._state == "searching" or not self._may_probe():
            return
        for item in list(getattr(self._devices, "items", []) or []):
            if not self._wants_survey(item) or self.leave_alone(item["id"]):
                continue
            device = item["id"]
            host = self._connections.control_host(device)
            if not host:
                continue
            self._surveying = device
            self._searched_at[device] = self._clock()
            if device == self._device():
                self._state = "searching"
                self.changed.emit()

            def work(device=device, host=host):
                result = None
                try:
                    with self._shell_for(host) as session:
                        _code, busy = session.run(READER_BUSY)
                        if "busy" not in busy:
                            _code, text = session.run(LIST_COMMAND)
                            ports = parse_ports(text)
                            result = self._detect(session, device, ports)
                except Exception as error:
                    fc_log.warn("fc-detect", "flight controller search failed", error)
                    result = None
                self._detected.emit(device, result)

            self._run(work, lambda: self._detected.emit(device, None))
            return

    def _restart(self):
        self._stop()
        self.changed.emit()
        if self._active:
            self._start()

    def _host(self):
        device = self._device()
        return self._connections.control_host(device) if device else ""

    def _run(self, work, refused):
        """``refused`` tells the job's usual failure when the PC has no memory for its thread: a search allowed on the
        ground must not begin later in the air."""
        if self._run_async:
            thread_start.start(threading.Thread(target=work, name="fc-link", daemon=True), refused)
        else:
            work()

    def _start(self):
        if not self._active or self._channel is not None or self._via_agent or self._state == "searching":
            return
        if self._surveying:
            self._retry.start()  # the ground search is listening on a camera's ports: wait for it
            return
        host = self._host()
        if not host:
            self._retry.start()
            return
        reader = self._reader_link()
        if reader is not None:
            # Another station of the group flies this camera: its agent's port, its data through that agent only
            # (owner 2026-12-11: the reader sees the flight too). Never a search, a scan read or an SSH reader here.
            if reader:
                self._open_stream(host, reader)
            else:
                self._retry.start()  # its port is not known yet
            return
        link = self._link()
        if link:
            # The port known before gives its data at once, also after the camera restarted: whatever its new scan says
            # is read beside it (refreshScan) and moves the data if the port changed. Before, a scan older than the
            # restart went the way of a search, the search was not due (once a minute), and nothing tried again: no
            # flight controller data until landing (bench 2.1.46, bug 2: the camera restarted 58 s after «▶»).
            self._open_stream(host, link)
            self.refreshScan()
            return
        if self._peeking():
            return  # only the saved port when peeking: never a search
        device = self._device()
        if self._search_due(device):
            self._search(device, host)
        else:
            self._retry.start()  # looked at again: never a dead end for the rest of the flight

    def _search_due(self, device) -> bool:
        """The flown camera with no flight controller known is looked at now. Listening on its ports only at the first look
        of a flight (_may_listen), never while armed, not more than once a minute. Later looks only read the camera's own
        scan (_detect), and only when it can say something new: the last one got no answer, or the camera restarted."""
        if self._clock() < self._wait_until.get(device, -1e9):
            return False
        if not self._may_probe() or self._clock() - self._searched_at.get(device, -1e9) <= SEARCH_EVERY_S:
            self._may_listen = False
            return False
        looked = self._looked.get(device)
        return self._may_listen or looked is None or (self._camera_scans(device) and self._booted_since(looked))

    def _search(self, device, host):
        self._state = "searching"
        self._searched_at[device] = self._clock()
        self._listening, self._may_listen = self._may_listen, False
        listen = self._listening
        self.changed.emit()

        def work():
            result = None
            try:
                with self._shell_for(host) as session:
                    _code, text = session.run(LIST_COMMAND)
                    ports = parse_ports(text)
                    result = self._detect(session, device, ports, listen=listen)
            except Exception as error:
                fc_log.warn("fc-detect", "flight controller search failed", error)
                result = None
            self._detected.emit(device, result)

        def refused():
            # Nothing was looked at: the flight's one listening search is still due, and at once (_search_due asks
            # again whether the drone is on the ground).
            self._may_listen = self._may_listen or listen
            self._searched_at.pop(device, None)
            self._detected.emit(device, None)

        self._run(work, refused)

    def _detect(self, session, device, ports, try_ports=None, bauds=AUTO_BAUDS, protocol="", listen=True):
        """detect() with the speed changes this camera hung on before left out; what was heard is kept. A camera that
        scans by itself (Uhiles 0.2.14+) is only read: nothing is opened, listened to or changed. listen=False: another
        camera is left alone too."""
        _code, text = session.run(SCAN_COMMAND)
        scan = parse_scan(text)
        if scan is not None:
            if scan["status"] == "scanning":
                return {"ports": ports, "found": None, "streams": [], "wait": SCAN_WAIT_S, "scan": scan}
            scan["at"] = time.time()
            return {"ports": ports, "found": scan_link(scan), "streams": scan["unknown"], "wait": 0, "scan": scan}
        if not listen:
            return {"ports": ports, "found": None, "streams": [], "wait": 0}
        report = {}
        avoid = [tuple(pair) for pair in self._entry(device).get("avoid") or []]
        found = detect(session, ports if try_ports is None else try_ports, bauds, protocol, avoid=avoid, report=report)
        rows = report.get("rows") or {}
        return {
            "ports": ports,
            "found": found,
            "hung": report.get("hung"),
            "streams": [p for p, row in rows.items() if row.get("kind") == "stream"],
            "wait": report.get("wait") or 0,
        }

    def _apply_detected(self, device, result):
        if device == self._surveying:
            self._surveying = ""
        wait = (result or {}).get("wait") or 0
        if wait and not (result or {}).get("found"):
            # The camera is young or busy: nothing was searched; the same search again once it has settled.
            self._searched_at.pop(device, None)
            self._wait_until[device] = self._clock() + wait
            if device == self._device():
                self._state = "waiting"
                self._may_listen = self._may_listen or self._listening
            self.changed.emit()
            if self._active and device == self._device():
                QTimer.singleShot(int(wait * 1000), self, self._start)
            return
        entry = dict(self._store.get(device, {}))
        if result is not None:
            self._looked[device] = time.time()
            entry["ports"] = result["ports"]
            if result.get("scan") is not None:
                # The camera's own scan is the truth: another flight controller, or none, replaces the old find.
                entry["scan"] = {k: v for k, v in result["scan"].items() if k != "unknown"}
                if not result["found"]:
                    entry.pop("found", None)
            if result["found"]:
                entry["found"] = result["found"]
            entry["streams"] = list(result.get("streams") or [])
            hung = result.get("hung")
            avoid = [list(pair) for pair in entry.get("avoid") or []]
            if hung and list(hung) not in avoid:
                # The camera hung on this speed change last time (its own log says so): never again.
                entry["avoid"] = avoid + [list(hung)]
        self._store[device] = entry
        self._save()
        if device == self._device():
            self._state = "idle" if (result and result["found"]) else "none"
        self.changed.emit()
        if self._active and device == self._device() and self._link():
            self._start()
        elif self._active:
            self._retry.start()

    # --- bringing the data -------------------------------------------------------------------------
    @Property(str, notify=changed)
    def route(self):
        """How the data come now: "agent", "ssh" or ""."""
        if self._via_agent:
            return "agent"
        return "ssh" if self._channel is not None else ""

    def _agent_can(self, link) -> bool:
        agent = self._agent
        if agent is None or self._external or not link:
            return False
        try:
            return bool(agent.fc_ready(link))
        except Exception:  # noqa: BLE001 - the SSH reader then
            return False

    def _check_route(self):
        """Every second while the data come: to the agent once it can, back to SSH when it stops giving them."""
        if not self._active or self._state == "searching":
            return
        link = self._use_link()
        if self._via_agent:
            agent = self._agent
            try:
                ok = bool(agent.fc_ready(link) and agent.fc_flowing())
            except Exception:  # noqa: BLE001
                ok = False
            if ok or self._clock() - self._data_at <= 2.0:
                self._agent_bad_since = None
                return
            if self._agent_bad_since is None:
                self._agent_bad_since = self._clock()
            elif self._clock() - self._agent_bad_since >= AGENT_GRACE_S:
                self._agent_bad_since = None
                self._restart()
        elif self._agent_can(link):
            self._restart()  # the SSH reader (or its retry) stops; the agent reads the port from now on

    def _open_stream(self, host, link):
        if self._agent_can(link):
            self._open_agent(link)
            return
        if self._reader_link() is not None:
            self._wait_for_agent()  # a reader station: the pilot's agent only, never an SSH login on the port
            return
        if not self._external and (self._agent_report() or self._camera_scans() or self._agent_coming()):
            # The agent answers but has not got this port yet (the camera was young or busy at its start): no SSH
            # login to the camera's UART meanwhile; the data come through the agent once it has the port. A camera
            # that finds its flight controller itself (S00uhfc, Uhiles 0.2.14+) is never read over SSH at all, also
            # while its agent is still starting (2.1.5 on the owner's drone: at every «Почати політ» the SSH reader
            # opened /dev/ttyS3 for ~5 s before the agent answered, the open that hangs the SSC30KQ under
            # Betaflight's stream): the data wait for the agent.
            self._wait_for_agent()
            return
        self._generation += 1
        generation = self._generation
        self._state = "waiting"
        if self._router is not None:
            self._router.select(link["protocol"])
        if link["protocol"] == "MAVLink":
            self._ensure_mavlink_listens()
        self._stream_begins()
        self.changed.emit()
        command = stream_command(link["port"], link["baud"])
        protocol = link["protocol"]
        action = reader_action(link["port"], link["baud"])

        def work():
            started, result = time.monotonic(), "не почато"
            shell = channel = None  # this thread's own until they are handed over (then _close ends them)
            try:
                login = self._shell_for(host)
                session = login.__enter__()
                shell = login
                if generation != self._generation:
                    raise _NotWanted
                channel = session.client.get_transport().open_session()
                # The reader's own command in the camera's black box too (it is no session.run: before, only the
                # login showed, 2026-12-10).
                _journal(host, action, "почато")
                channel.exec_command(command)
                result = "читаю"
                reading = channel
                with self._reader_lock:
                    # Audit 2.1.48, S7: the pilot left the flight while the login ran. Kept here, the channel stood in
                    # the way of the next flight's reader (_start sees one and returns): no data until a restart.
                    if generation != self._generation:
                        raise _NotWanted
                    self._shell, self._channel = shell, channel
                    shell = channel = None
                while generation == self._generation:
                    data = reading.recv(4096)
                    if not data:
                        break
                    self._take(generation, protocol, bytes(data))
                if generation == self._generation:  # the camera ended it: its exit status says why
                    code = reading.recv_exit_status()
                    self._reader_wait = code == WAIT_CODE
                    result = "чекає спокійної камери" if code == WAIT_CODE else f"код {code}"
                else:
                    result = "зупинено станцією"
            except _NotWanted:
                result = "зупинено станцією до читання"
            except Exception as error:
                result = f"помилка {type(error).__name__}"
            _end(channel, shell)
            _journal(host, action, f"{result} · {round(time.monotonic() - started, 1)} с")
            self._ended.emit(generation)

        self._run(work, lambda: self._ended.emit(generation))
        if link["protocol"] == "MSP" and not self._external:
            self._poll.start()
        self._route_timer.start()

    def _open_agent(self, link):
        """The agent reads the port and sends its bytes; the same parsers as the SSH reader's take them."""
        self._generation += 1
        generation = self._generation
        self._state = "waiting"
        self._via_agent = True
        self._agent_bad_since = None
        self._data_at = self._clock()  # the grace starts now
        if self._router is not None:
            self._router.select(link["protocol"])
        if link["protocol"] == "MAVLink":
            self._ensure_mavlink_listens()
        self._stream_begins()
        self.changed.emit()
        protocol = link["protocol"]
        self._agent.fc_start(lambda data: self._take(generation, protocol, bytes(data)))
        if protocol == "MSP" and not self._external:
            self._poll.start()
        if protocol == "MAVLink" and not self._external:
            self._param_index, self._param_rest, self._param_sweeps = 0, 0, 0
            self._params.start(PARAM_FIRST_TICK_MS)
        self._route_timer.start()

    def _stream_begins(self):
        """The readers are told whose data come now: what another drone's controller said about itself is forgotten."""
        device, before = self._device(), self.stream_device
        self.stream_device = device
        for reader in (self._msp, self._mavlink):
            begin = getattr(reader, "start_polling", None)
            if callable(begin):
                begin(same_controller=not before or before == device)

    def _ensure_mavlink_listens(self):
        """The station's MAVLink reader must listen where the bridge sends (UDP 14550 on this PC)."""
        m = self._mavlink
        if m is None:
            return
        endpoint = str(getattr(m, "endpoint", ""))
        listens = endpoint.startswith("udpin:") and endpoint.endswith(f":{MAVLINK_LOCAL_PORT}")
        connected = (getattr(m, "telemetry", {}) or {}).get("connected") is True
        if not connected and (not listens or not getattr(m, "enabled", True)):
            m.configure(f"udpin:127.0.0.1:{MAVLINK_LOCAL_PORT}", 57600, True)

    def write(self, data: bytes) -> bool:
        """Bytes to the flight controller (from the PC's configurator through the port bridge). Only the SSH reader
        writes anything: the agent passes read questions only (setExternal moves the data to SSH)."""
        channel = self._channel
        if channel is None:
            return False
        return self._send(channel, bytes(data))

    def _send(self, channel, data) -> bool:
        """Bytes to the SSH reader's channel, never waited for on the screen's thread; False when dropped (the channel
        stuck with WRITES_MAX waiting: a dead link, the reader is closed by its own silence check)."""
        if not self._run_async:
            try:
                channel.sendall(data)
                return True
            except Exception:  # noqa: BLE001
                return False
        with self._writes_lock:
            if self._writes_waiting >= WRITES_MAX:
                return False
            self._writes_waiting += 1

        def job():
            try:
                channel.sendall(data)
            except Exception:  # noqa: BLE001 - a closed channel: the reader ends by itself
                pass
            finally:
                with self._writes_lock:
                    self._writes_waiting -= 1

        self._writer.submit(job)
        return True

    def setExternal(self, on: bool):
        """A configurator on the PC talks to the flight controller: the station's own questions stop,
        so its answers are not mixed with the configurator's."""
        self._external = bool(on)
        if on:
            self._poll.stop()
            self._params.stop()
            if self._via_agent:
                self._restart()  # the configurator writes: through SSH only
        elif (self._channel is not None or self._via_agent) and (self._use_link() or {}).get("protocol") == "MSP":
            self._poll.start()

    def _take(self, generation, protocol, data):
        """In the reader's own thread: the bytes are parsed here, never on the GUI thread (owner, 2026-12-07,
        «А»: a Betaflight streaming its OSD froze the screen). The GUI hears only that data started to come;
        the readers tell the screen themselves, a few times a second."""
        if generation != self._generation:
            return
        if self._external:  # the port bridge, only while a configurator is attached (else no GUI event per chunk)
            self.rawData.emit(data)
        self._data_at = self._clock()
        if protocol == "MAVLink":
            try:
                self._udp.sendto(data, ("127.0.0.1", MAVLINK_LOCAL_PORT))
            except OSError as error:
                fc_log.warn("mavlink-forward", "MAVLink bytes not handed to the local port", error)
        elif protocol == "MSP" and self._msp is not None:
            self._msp.feed(data)
        elif protocol == "CRSF" and self._crsf is not None:
            self._crsf.feed(data)
        if self._state != "streaming" and self._told_streaming != generation:
            self._told_streaming = generation
            self._data.emit(generation, b"")

    def _route(self, generation, data):
        if generation != self._generation:
            return
        if data:
            self.rawData.emit(bytes(data))
            self._data_at = self._clock()
        if self._state != "streaming":
            self._state = "streaming"
            self.changed.emit()
        if not data:
            return
        protocol = (self._link() or {}).get("protocol")
        if protocol == "MAVLink":
            try:
                self._udp.sendto(data, ("127.0.0.1", MAVLINK_LOCAL_PORT))
            except OSError as error:
                fc_log.warn("mavlink-forward", "MAVLink bytes not handed to the local port", error)
        elif protocol == "MSP" and self._msp is not None:
            self._msp.feed(data)
        elif protocol == "CRSF" and self._crsf is not None:
            self._crsf.feed(data)

    def _ask_params(self):
        """The next 8 ArduPilot parameters to read through the agent; after the whole list a pause (PARAM_SWEEP_S)."""
        if self._param_rest > 0:
            self._param_rest -= 1
            return
        if not self._via_agent or self._external:
            return
        slot = PARAM_ORDER[self._param_index : self._param_index + PARAM_BATCH]
        batch = [i for i in slot if MAV_PARAM_NAMES[i] not in ACTION_PARAMS]
        try:
            if batch:
                self._agent.fc_ask_params(batch)
        except Exception:  # noqa: BLE001
            pass
        self._param_index += len(slot)
        if self._param_index >= len(PARAM_ORDER):
            self._param_index = 0
            self._param_sweeps += 1
            if self._param_sweeps < PARAM_FIRST_SWEEPS and getattr(self._mavlink, "switches_known", True) is False:
                return
            self._params.setInterval(PARAM_TICK_MS)
            self._param_rest = PARAM_SWEEP_S * 1000 // PARAM_TICK_MS

    def _ask_msp(self):
        # msp_runtime.next_question: first which switch is ARM (34 MODE_RANGES), then MSP_STATUS (ARM) every other question,
        # live values and the controller's settings in turn.
        if self._msp is not None:
            command = self._msp.next_question()
        else:
            command = poll_command(self._poll_index)
            self._poll_index += 1
        if self._via_agent:
            try:
                self._agent.fc_ask(command)
            except Exception:  # noqa: BLE001
                pass
            return
        channel = self._channel
        if channel is not None:
            self._send(channel, build_request(command))

    def _stream_ended(self, generation):
        if generation != self._generation:
            return
        self._close()
        self._state = "waiting" if self._use_link() else "idle"
        self.changed.emit()
        wait, self._reader_wait = self._reader_wait, False
        if self._active and wait:
            # The port's speed has to change and the camera is young or busy: not a login every 3 s meanwhile.
            if self._agent_report():
                self._wait_for_agent()  # the agent gets the port when the camera has settled: no login to ask it
            else:
                self._waited_at = self._clock()
                QTimer.singleShot(READER_WAIT_MS, self._start)
        elif self._active:
            self._retry.start()

    def _use_link(self) -> dict:
        """The port the data come from for the camera flown now: the pilot's agent's when another station flies it."""
        reader = self._reader_link()
        return self._link() if reader is None else reader

    def _reader_link(self, device=None):
        """None: this station may read the camera itself. Else another station of the group flies it and this one only
        reads its state: the port that station's agent reads ({} = not known yet)."""
        agent, device = self._agent, device or self._device()
        reads_only = getattr(agent, "reads_only", None)
        try:
            if not device or not callable(reads_only) or not reads_only(device):
                return None
            link = dict(agent.reader_link(device) or {})
        except Exception:  # noqa: BLE001 - an agent stand-in without these
            return None
        try:
            check_port(link.get("port"))
            check_baud(link.get("baud"))
        except (TypeError, ValueError):
            return {}
        return link if link.get("protocol") in PROTOCOLS else {}

    def _agent_report(self) -> dict:
        agent = self._agent
        if agent is None:
            return {}
        try:
            return dict(agent.report_for(self._device()) or {})
        except Exception:  # noqa: BLE001 - no report: the camera itself says it, as before
            return {}

    def _camera_scans(self, device=None) -> bool:
        """The camera finds its flight controller itself (its scan result was read: S00uhfc, Uhiles 0.2.14+). Its FC
        port is opened only by the camera (the scan, then the agent), never by an SSH login of the station."""
        return bool(self._entry(device).get("scan"))

    def _agent_coming(self) -> bool:
        """The station keeps its agent on this camera (it is being started now): the data wait for it, up to
        AGENT_START_WAIT_S, before an SSH login reads the camera's UART."""
        if self._clock() - self._coming_gave_up < AGENT_START_RETRY_S:
            return False  # waited AGENT_START_WAIT_S for nothing: the SSH reader meanwhile
        coming = getattr(self._agent, "coming_for", None)
        try:
            return bool(callable(coming) and coming(self._device()))
        except Exception:  # noqa: BLE001 - no agent: the SSH reader as before
            return False

    def _wait_for_agent(self):
        self._waited_at = self._clock()
        self._state = "waiting"
        self.changed.emit()
        self._calm_timer.start()

    def _after_wait(self):
        """Every second while the data wait for the agent: start again when the agent can read the port itself. Never an
        SSH login while the agent answers. The agent gone silent: the old 30-s retry (the SSH reader)."""
        if not self._active or self._waited_at is None:
            self._calm_timer.stop()
            return
        since = self._clock() - self._waited_at
        if self._reader_link() is not None:
            ready = self._agent_can(self._use_link())  # a reader station: the pilot's agent only, however long
        elif self._agent_report() or self._camera_scans():
            ready = self._agent_can(self._use_link()) or self._external
        elif self._agent_coming():
            ready = self._agent_can(self._use_link()) or self._external
            if not ready and since >= AGENT_START_WAIT_S:
                self._coming_gave_up = self._clock()
                ready = True
        else:
            ready = since >= READER_WAIT_MS / 1000
        if ready:
            self._calm_timer.stop()
            self._waited_at = None
            self._start()

    def _close(self):
        self._poll.stop()
        self._params.stop()
        self._route_timer.stop()
        if self._via_agent:
            self._via_agent = False
            try:
                self._agent.fc_stop()
            except Exception:  # noqa: BLE001
                pass
        with self._reader_lock:
            channel, shell = self._channel, self._shell
            self._channel = self._shell = None
        _end(channel, shell)

    def _stop(self):
        self._generation += 1
        self._retry.stop()
        self._calm_timer.stop()
        self._waited_at = None
        self._close()
        if self._state in ("streaming", "waiting"):
            self._state = "idle"
