"""Our agent on the camera: its status for the station, and the drone's controls over IP (P0.12).

The station puts the agent on the camera and starts it whenever it connects the camera (owner, 2026-12-05:
«агент завжди, керування окремо»). Twice a second the station asks its status: the agent's state, the chip's
temperature, the load and what the video encoder really sends (majestic's /metrics lines, read on the camera);
these feed «Обладнання», the flight bar's Mbit/s and the temperature warnings, so the station needs no HTTP or
SSH polling for them while the agent answers. The agent writes to the flight controller only when the pilot
has the controls on (they come on by themselves on the known ground, owner 2026-12-10).

Controls (owner, 2026-12-03, R2D2 items 17 and 18):

radio → station (our Lua script, every channel) → UDP → the agent on the camera → the flight controller's
UART (MSP_SET_RAW_RC or MAVLink RC_CHANNELS_OVERRIDE), 50 times a second.

Safety, decided here and kept simple:
* no switch (owner 2026-12-10: «прибери тумблер повністю скрізь»): the controls come on by themselves once the radio
  (our script), a flight controller port and the agent are there and the drone is KNOWN disarmed (unknown = wait);
  not while the flight controller reports its own receiver on the air (RSSI / LQ): that one steers;
* a station closed or crashed in flight finds the agent it left steering (the key in Credential Manager) and takes the
  controls back at once, armed or not: that is going on, not switching on; closing in flight stops nothing on the
  camera (the agent's failsafe until the station is back), closing on the ground stops the agent as before;
* on only with the radio's channels through our script (all channels, exact positions) and a found
  flight-controller port speaking MSP or MAVLink;
* the agent's own failsafe on the camera, like a receiver's: «Без сигналу» (send nothing, the flight
  controller's own failsafe — recommended), «Тримати» (last channels for a second, then nothing),
  «Задані значення» (the positions the pilot saved);
* a fresh random key every time the agent is set up, written over SSH and deleted from the camera as soon as
  the agent has read it; every frame carries an HMAC-SHA256 tag with it (the key itself never goes on the
  wire) and a sequence number that only grows for the whole session (no replay);
* the station starts the agent (status only) when it connects the camera, restarts it with control on and off, and
  stops it when the station quits; Uhiles 2.1.34+ also starts it at boot by itself (S97uhagent), status only and
  never with the controls, from a config the station wrote with a key of that camera's own (BOOT_CONF): the station
  takes it at once with that key, and the controls still come on only through a new agent with a fresh key;
* an agent already running on the camera (left by an earlier station session, maybe still flying) is killed
  and replaced only when the drone is known to be on the ground; otherwise it is left alone;
* only fresh channels go out: when the radio has not given them for CHANNELS_MAX_AGE, nothing is sent and
  the agent's failsafe takes over;
* an unknown arm state (no telemetry) counts as armed: nothing is switched then;
* the station checks that the flight controller really takes the channels (its own RC read-back) and
  says what to change in the flight controller when it does not;
* every control frame goes twice, the copy COPY_MS later (owner, 2026-12-05, «К1»): a lost frame still
  arrives, 5 ms late instead of 20; the copy has the same number and tag, so the agent drops it quietly and
  never applies a frame twice or an old one.

Spare packets for the video (owner, 2026-12-05, «В1», video_fec.py): every status request carries the spares
in % the station wants; the agent then watches the video majestic sends and adds the spares after each frame.

The flight controller's data (protocol v5, owner, 2026-12-07, «запускай»): the agent's config names the port and speed
the station found; while fc_link asks (fc_start), every status request says so and the agent sends the port's bytes
back in numbered tagged pieces, put in order here (FcOrder) and handed to fc_link's parsers in a thread of their own
(never on the GUI thread). MSP questions go to the agent as command ids (fc_ask); it writes only read-only ones. No SSH
session reads the port then (that cost the camera ≈10 % CPU in dropbear).
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import queue
import re
import socket
import struct
import threading
import time
import weakref
import urllib.parse
from pathlib import Path

import arm_block
import camera_journal
import camera_pace
import camera_metrics
from PySide6.QtCore import Property, QObject, QSocketNotifier, Qt, QTimer, Signal, Slot
import camera_temp
import fine_timer
import fc_link as fc_link_mod
import rc_readback
from rate_log import RateLog
from json_store import read_json

UDP_PORT = 5770
# The station's own port for the agent (owner 2026-12-11, «камера сама знаходить станцію»): the agent answers to it and,
# when it hears nothing, calls it there (hello, below), so a station started again on this PC hears the camera at once.
# Busy (another program) = any free port, as before.
STATION_PORT = 5769
# Paths to the camera (LAN, WireGuard, IPv6): the one in use silent this long = the others are asked too, every status
# request; anyway each of them is asked every PATH_PROBE_S to measure its delay.
PATH_SILENT_S = 1.0
PATH_SWITCH_S = 1.5  # the one in use silent this long and another answered (or the camera called from it): moved there
PATH_FRESH_S = 1.0  # «answered» above: within this long
PATH_PROBE_S = 5.0
PATH_SAMPLES = 3  # a quicker path wins on the median of its last delays...
PATH_FASTER_MS = 15  # ...when it is this much quicker
PATH_FASTER_PART = 0.3  # ...and this part of the delay in use
PATH_HOLD_S = 10.0  # after a move for speed, no other move for speed this long (never flaps)
# 2: HMAC-SHA256 tag instead of the key; 3: status with the camera's health and /metrics; 4: copies of control
# frames, spares for the video (the percent in the status request, their counts in the answer); 5: the flight
# controller's data through the agent (type 0x84), MSP questions (type 4)
VERSION = 5
MAC_LEN = 16
SEND_MS = 20
CLOSE_STOP_S = 3.0  # the station's quit waits this long for the agent's STOP on the camera
READ_FALLBACK_MS = 100  # the answers' safety-net read while the socket's notifier wakes the reads
COPY_MS = 5  # the copy of each control frame goes this much later (a short break takes only one of them)
CHANNELS_MAX_AGE = 0.2  # s: older radio channels are not sent to the drone
STATUS_MS = 500  # the camera's status 2×/s (P0.12 step 1)
ANSWER_MAX_AGE = 1.5  # s: an older status = «камера не відповідає» on the OSD
LOSS_WINDOW = 10  # status answers (≈5 s) the loss of control frames is counted over
LOSS_MIN_SENT = 50  # fewer frames sent in the window: no loss figure yet
AUTO_RETRY_S = 10.0  # the controls did not come on by themselves: looked at again after this
# auto_reason() texts that only mean «not used» (grey in «Обладнання» / «Пульт», never amber): no radio on this PC,
# the drone's own receiver in charge, another station is the pilot.
NOT_USED = ("пульт не підключено", "вмикається лише в польотному екрані")
NOT_USED_PREFIXES = ("на польотнику свій приймач на зв’язку", "керує ")
ADOPT_S = 3.0  # a station started again: the agent left steering has this long to answer with the stored key
# A station closed on the ground leaves its agent parked (status only, owner 2026-12-16 «Автоперевірка 2.1.31»: the first
# picture after the station's start took ~4 s, the flight controller 11 s): taken back with the stored key at the next
# start, a full frame in milliseconds. Not answering this long (the camera restarted meanwhile): the usual start.
PARK_ADOPT_S = 1.0
# Credential Manager takes only its own prefixes (windows_secret_store._target): «camera-agent/session» was refused, so
# no key was ever kept and a station opened again in flight could not talk to its agent (2.1.15, owner's drone
# 2026-12-11: 73 s after a close the old agent kept running, the station got no status and no FC data for good).
VAULT_KEY = "station/camera-agent-session"
ORPHAN_TEXT = "агент камери не відповідає станції — перезапустіть камеру (вимкніть і ввімкніть живлення)"
# After ADOPT_S this many more asks go unanswered before a resume is given up (a GUI stall at the station's start).
ADOPT_LATE_ASKS = 3
ENSURE_MS = 5000  # how often the station checks that the agent runs on the connected camera (and at once on a new one)
SILENT_S = 20.0  # no status answer this long: the station looks whether the agent still runs
RETRY_UNREACHABLE_S = 5.0  # the camera could not be reached at all (it restarts): tried again this soon
RETRY_FAILED_S = 60.0  # the agent could not be put on the camera: next try after this
RETRY_RUNNING_S = 30.0  # another agent runs and the drone may be flying: look again after this
# A reader whose agent fell silent (the camera restarted) leaves the camera to the pilot station this long, unless the
# drone is known disarmed (audit 2.1.26 A5); it looks whether the pilot's agent runs again every READER_LOOK_S.
READER_YIELD_S = 90.0
READER_LOOK_S = 5.0
STATUS_HEAD = 63
FC_DATA_HEAD = 10
FC_HOLD_S = 0.05  # a piece of the FC's data that overtook a lost one waits this long for it, then goes on
FC_HOLD_MAX = 64  # pieces held at most
FC_FRESH_S = 3.0  # fc_ready: the agent answered this recently, saying it reads the port
# MSP commands that only read the flight controller (the agent keeps the same list: it writes no other).
MSP_READS = frozenset({1, 2, 3, 4, 5, 10, 32, 34, 101, 102, 103, 104, 105, 106, 107, 108, 109, 110, 111, 130, 134, 150})
CHANNELS = 16
AGENT = "/usr/bin/uhagent"
# Uhiles carries the station's own agent in its read-only image (/rom); an older station put its build on the flash
# overlay (jffs2), which hides the image's one. The drone, 2.1.24: the image's agent was another build of the same source,
# so every update wrote 150 KB to flash again. Uhiles 2.1.25+ carries the station's binary byte for byte: an overlay
# copy is then removed, so the image's own agent is used and nothing is written.
ROM_AGENT = "/rom" + AGENT
OVERLAY_AGENT = "/overlay/root" + AGENT
AGENT_LOOK = (
    f"for f in {AGENT} {ROM_AGENT}; do m=$(md5sum $f 2>/dev/null | cut -d' ' -f1); echo ${{m:--}}; done; "
    f"[ -e {OVERLAY_AGENT} ] && echo overlay || echo -"
)
# The overlay copy goes, the kernel forgets the cached name, and /usr/bin/uhagent is read again (the image's one).
# A temp file a failed put left there (AGENT.new) goes too. The drone, 2.1.25: right after an update from 2.1.24 the
# image's FC scanner was started from the OLD overlay copy and keeps it mapped, so /usr/bin/uhagent still reads as the
# old program until the camera restarts, and a put onto it failed (mv) again and again, 160 KB on flash each time, the
# agent never started. Then the image's own copy is started from /rom for this boot (ROM_START) and nothing is written.
DROP_OVERLAY_AGENT = (
    f"rm -f {OVERLAY_AGENT} {AGENT}.new; sync; echo 2 > /proc/sys/vm/drop_caches; "
    f"md5sum {AGENT} 2>/dev/null | cut -d' ' -f1"
)
CONF = "/etc/uhagent.conf"
INIT = "/etc/init.d/S98uhagent"  # 2.0.39–2.0.42 started the agent at boot: removed now
# Uhiles from 2.1.34 starts the agent at boot by itself (S97uhagent, owner's case 2026-12-17: a flight begun ≈20 s after a
# camera update waited for the station to log in and start the agent, the first picture 3.7–3.95 s): from BOOT_CONF, a
# status-only config with a key of this camera's own (Credential Manager BOOT_VAULT, per camera). The image never gives
# that agent the controls (control=0, no receiver input) and puts the flight controller's port in only when that boot
# already holds it at that speed. The station finds it with that key at once (no SSH) and turns the controls on, as
# ever, only by starting its own agent with a fresh key. Written only when it changes (the flash), never on an image
# without BOOT_INIT (Uhiles 2.1.33 and older, other firmware: the station starts the agent as before).
BOOT_CONF = "/etc/uhagent.boot"
BOOT_INIT = "/etc/init.d/S97uhagent"
BOOT_STARTED = (
    "uhagent.boot.conf"  # the image's start reads its config from /tmp/uhagent.boot.conf: in its command line
)
BOOT_VAULT = "station/camera-agent-boot"
# The boot key is used by agent after agent (one a boot): the numbers of every request count the milliseconds since the
# key was made, so nothing sent to an earlier boot's agent is ever taken by a later one. A new key well before the
# numbers run out (2^32 ms ≈ 49 days).
BOOT_KEY_DAYS = 30
BOOT_LOOK = (
    f"[ -x {BOOT_INIT} ] && {{ grep -v '^wkey=' {BOOT_CONF} 2>/dev/null | md5sum | cut -d' ' -f1; }} || echo none"
)
BOOT_PROBE_S = 1.0  # the agent in use silent this long (the camera restarts): the boot key is tried too
BINARY = Path(__file__).resolve().parent / "agent" / "uhagent-armv7"
FAILSAFE_MODES = ("stop", "hold", "values")  # the agent's numbering (its status answer)
# What the station offers: «Задані положення» is gone (owner 2026-12-10); an old saved «values» reads as «stop».
STATION_FAILSAFES = ("stop", "hold")
# «Тримати останні команди» (owner, 2026-12-10): how long the agent keeps the last channels after the link is gone
# (after the 0.5 s timeout), typed by the pilot in seconds; 3 s recommended. The agent takes 0…HOLD_MAX_S.
HOLD_DEFAULT_S = 3.0
HOLD_MIN_S = 0.5
HOLD_MAX_S = 10.0
STATES = {0: "idle", 1: "active", 2: "hold", 3: "failsafe"}

# The image's own flight controller scan (Uhiles 0.2.14+, S00uhfc) is the same program: `uhagent --scan-fc --hold`,
# and it stays after boot holding the UARTs open (a later open of a held port runs no driver start-up). It is NOT the
# station's agent: never taken for one (2.1.5 on the owner's drone, 10 of 10 boots: `pidof uhagent` saw the scanner,
# the station never started its own agent, nothing answered /request/idr, the screen waited for a full frame for
# ever), never stopped by the station (its held ports would be opened afresh), and no reason for start-stop-daemon
# to refuse the start («already running»: it matched /usr/bin/uhagent): the agent is matched by its own pid file.
AGENT_PIDS = (
    "for p in $(pidof uhagent); do "
    "tr '\\000' ' ' < /proc/$p/cmdline 2>/dev/null | grep -q -- --scan-fc || echo $p; done"
)
KILL_AGENTS = f"for p in $({AGENT_PIDS}); do kill $p 2>/dev/null; done"
AGENT_RUNS = f'[ -n "$({AGENT_PIDS})" ]'
# An agent that may be steering the drone: never the one the image started at boot (S97uhagent: status only, always).
STEERING_PIDS = (
    "for p in $(pidof uhagent); do "
    f"case \"$(tr '\\000' ' ' < /proc/$p/cmdline 2>/dev/null)\" in *--scan-fc*|*{BOOT_STARTED}*) ;; *) echo $p;; esac; done"
)
PID_FILE = "/tmp/uhagent.pid"
# The running agent's session on the camera, in RAM (0600, gone at power-off; never in /etc, the flash): its settings,
# WHICH STATION owns it, and its key wrapped with that station's own secret (RESUME_SECRET, Credential Manager). Every
# station of a group logs in as root on the camera (uh_keys): only the owning station can resume the agent (opened
# again without the key in Credential Manager); another one reads only «керує станція X» and never stops that agent.
SESSION = "/tmp/uhagent.session"
RESUME_SECRET = "station/agent-resume-secret"
WRAP_LABEL = b"uhagent-session"
# The session file, only while the agent it belongs to runs (our pid file, the agent's own command line), and the
# camera's clock: the resumed session's numbers start past everything the old one can have sent.
READ_SESSION = (
    f"p=$(cat {PID_FILE} 2>/dev/null); c=$(tr '\\000' ' ' < /proc/$p/cmdline 2>/dev/null); "
    f'case "$c" in *--scan-fc*) ;; *uhagent*) cat {SESSION} 2>/dev/null ;; esac; '
    "echo now=$(cut -d. -f1 /proc/uptime)"
)


# Start: the agent reads its config once, then the config (with the key) is deleted; SESSION (put beside it) gets the
# camera's clock at the start. No init script.
def start_text(program: str = AGENT) -> str:
    return (
        f"{KILL_AGENTS}; rm -f {INIT}; sleep 1; "
        f"start-stop-daemon -S -b -q -m -p {PID_FILE} -x {program} -- {CONF}; sleep 1; "
        f"rm -f {CONF}; echo started=$(cut -d. -f1 /proc/uptime) >> {SESSION}; {AGENT_RUNS}"
    )


START = start_text()
ROM_START = start_text(ROM_AGENT)  # the image's own agent, while /usr/bin/uhagent still shows a removed copy
# The flight controller's port has to wait (a young or busy camera, fc_link.speed_once): the agent starts without it
# and without the controls; the station puts the port in once the camera has settled.
_NO_FC_SED = "sed -i -e '/^port=/d' -e '/^baud=/d' -e '/^protocol=/d' -e 's/^control=.*/control=0/'"
NO_FC = f"{_NO_FC_SED} {SESSION} 2>/dev/null; {_NO_FC_SED} {CONF}"
STOP = f"{KILL_AGENTS}; rm -f {CONF} {INIT} {PID_FILE} {SESSION}; true"
# The station quits on the ground: its agent stays (status only); the camera's session says «no controls», so any other
# station may replace it (session_record: control 0 is never «another station flies it»).
PARK = f"[ -f {SESSION} ] && sed -i 's/^control=.*/control=0/' {SESSION}; true"
FORGET = f"rm -f {CONF} {INIT}; true"  # in the air: the agent keeps its failsafe, nothing restarts it at boot


def mac(key: bytes, data: bytes) -> bytes:
    return hmac.new(key, data, hashlib.sha256).digest()[:MAC_LEN]


def build_frame(seq: int, channels, key: bytes, kind: int = 1) -> bytes:
    values = [max(800, min(2200, int(round(v)))) for v in list(channels)[:32]]
    body = (
        b"UH"
        + bytes([VERSION, kind])
        + struct.pack("<IB", seq & 0xFFFFFFFF, len(values))
        + struct.pack(f"<{len(values)}H", *values)
    )
    return body + mac(key, body)


def _u16(value, low=0, high=0xFFFF) -> int:
    try:
        return max(low, min(high, int(round(float(value)))))
    except (TypeError, ValueError):
        return low


# The controls and the status first on every link (owner 2026-12-16, «телеметрія має мати максимальний пріоритет і
# відвалюватись остання»): DSCP 46 «EF», as the camera's agent marks its answers (uhagent.c PRIO_DSCP). Windows keeps
# the mark only under a QoS policy (an ordinary program's IP_TOS is accepted and dropped); Linux and the routers that
# honour DSCP keep it. The video never shares this socket.
PRIO_TOS = 0xB8


def mark_first(sock, family) -> bool:
    """The agent socket marked EF where the system keeps it; False when refused (nothing else changes)."""
    try:
        if family == socket.AF_INET6:
            sock.setsockopt(socket.IPPROTO_IPV6, getattr(socket, "IPV6_TCLASS", 67), PRIO_TOS)
        else:
            sock.setsockopt(socket.IPPROTO_IP, socket.IP_TOS, PRIO_TOS)
        if hasattr(socket, "SO_PRIORITY"):  # Linux: the PC's own queue too (band 0 of pfifo_fast, as on the camera)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_PRIORITY, 6)
        return True
    except (OSError, AttributeError):
        return False


def build_status_request(
    seq: int,
    fec_pct: int,
    key: bytes,
    fc_data: bool = False,
    control: bool = False,
    video: dict | None = None,
    hold_ms: int | None = None,
    follow_port: int = 0,
    pause_video: bool = False,
) -> bytes:
    """A status request: the spares for the video in % (0 = none), whether the flight controller's data are wanted
    (bit 0), for an agent started with control=2, whether the controls are on (bit 1), and whether the main video may
    pause (bit 2: the home screen, no flight; agents from 2026-12-16 keep the pause only while these requests come). With ``video`` (the presets
    on the camera, owner 2026-12-09): the chosen preset's number (0 none, 1 «Авто», 2…10 the keys 2…9 and 0, 11 the
    pilot's own values), the link's last second as the station saw it (losses ×100 %, uneven arrival ms, ping ms or
    0xFFFF, flags: bit 0 measured, bit 1 the video is lost) and the pilot's own kbps, fps, width, height."""
    pct = max(0, min(50, int(fec_pct)))
    flags = (1 if fc_data else 0) | (2 if control else 0) | (4 if pause_video else 0)
    if follow_port and hold_ms is None:
        hold_ms = int(HOLD_DEFAULT_S * 1000)  # value 12 comes after the hold time
    values = [pct, flags]
    if video is None and hold_ms is not None:
        video = {"number": 0}
    if video is not None:
        report = video.get("report") or {}
        own = tuple(video.get("own") or (0, 0, 0, 0))
        ping = report.get("latencyMs")
        values += [
            _u16(video.get("number"), 0, 11),
            _u16(float(report.get("lossPct") or 0) * 100),
            _u16(report.get("jitterMs") or 0),
            0xFFFF if ping is None else _u16(ping, 0, 0xFFFE),
            (1 if report else 0) | (2 if report.get("lost") else 0),
            *(_u16(v) for v in own[:4]),
        ]
        values += [0] * (4 - len(own[:4]))
    if hold_ms is not None:
        values.append(_u16(hold_ms, 0, int(HOLD_MAX_S * 1000)))
    if follow_port:
        # (value 12, agents with «uh_roam») the camera's video goes to the address this request comes from, this port.
        values.append(_u16(follow_port, 0, 0xFFFF))
    body = b"UH" + bytes([VERSION, 2]) + struct.pack(f"<IB{len(values)}H", seq & 0xFFFFFFFF, len(values), *values)
    return body + mac(key, body)


PRESETS_TEXT_MAX = 510  # bytes of the presets' table in one packet (255 values)

# Group stations and ONE pilot (owner 2026-12-11, «А»): every station that opens a camera already flown by another one
# puts a key of its own on the camera (KEYS_DIR, its own SSH login = group membership) and reads the agent's status only.
# The drone changes hands only (a) when the pilot offers it (type 7) and that station accepts within OFFER_S (type 10),
# or (b) when a station takes it (type 8) after the pilot said nothing for TAKEOVER_S: the AGENT checks that silence, so
# no station can grab a drone whose pilot is alive. The failsafe meanwhile is the pilot's own one, unchanged.
KEYS_DIR = "/tmp/uhagent.keys"
OFFER_KIND, TAKE_KIND, ACCEPT_KIND = 7, 8, 10
SEQ_MAX = 0xFFFFFFFF - 1_000_000  # a resumed count never wraps (the agent compares 32-bit numbers)
OFFER_S = 15.0
OFFER_RESEND_S = 5.0  # a cancelled offer is sent again for this long while the agent still shows it
TAKEOVER_S = 10.0
ACCEPT_WAIT_S = 3.0  # accepted / taken but the agent still names another pilot after this: given up
_PILOT_LINE = re.compile(r"^uh_pilot ([0-9a-f]{1,16}) (-?\d+) (\S+)$", re.M)
_READER_LINE = re.compile(r"^uh_reader ([0-9a-f]{1,16}) (-?\d+) (\S+)$", re.M)
_OFFER_LINE = re.compile(r"^uh_offer ([0-9a-f]{1,16}) (-?\d+)$", re.M)
_CHANGES_LINE = re.compile(r"^uh_changes (\d+)$", re.M)
NAME_SEP = "\x1f"  # «station<SEP>pilot» in one slot name


def build_offer(seq: int, target_id: str, key: bytes) -> bytes:
    """The pilot offers the drone to a reader (its id), or takes the offer back (empty id)."""
    raw = "".join(c for c in str(target_id or "").lower() if c in "0123456789abcdef")[:16].encode("ascii")
    if len(raw) % 2:
        raw += bytes(1)
    body = b"UH" + bytes([VERSION, OFFER_KIND]) + struct.pack("<IB", seq & 0xFFFFFFFF, len(raw) // 2) + raw
    return body + mac(key, body)


def build_claim(seq: int, kind: int, key: bytes) -> bytes:
    """A reader accepts the drone offered to it (ACCEPT_KIND) or takes it from a silent pilot (TAKE_KIND)."""
    if kind not in (TAKE_KIND, ACCEPT_KIND):
        raise ValueError(kind)
    body = b"UH" + bytes([VERSION, kind]) + struct.pack("<IB", seq & 0xFFFFFFFF, 0)
    return body + mac(key, body)


def slot_label(raw: str) -> dict:
    """A slot's name from the agent (percent-encoded «station<SEP>pilot») → {station, pilot}."""
    text = urllib.parse.unquote(raw) if raw and raw != "-" else ""
    station, _sep, person = text.partition(NAME_SEP)
    return {"station": station.strip() or "інша станція", "pilot": person.strip()}


def parse_slots(metrics: str) -> dict:
    """The agent's lines about the stations (agents from 2026-12-11; {} from older ones)."""
    found = _PILOT_LINE.search(metrics or "")
    if not found:
        return {}
    pilot = {"id": found.group(1), "silentMs": max(0, int(found.group(2))), **slot_label(found.group(3))}
    readers = [
        {"id": m.group(1), "silentMs": max(0, int(m.group(2))), **slot_label(m.group(3))}
        for m in _READER_LINE.finditer(metrics)
    ]
    offer = _OFFER_LINE.search(metrics)
    changes = _CHANGES_LINE.search(metrics)
    return {
        "pilot": pilot,
        "readers": readers,
        "offer": {"to": offer.group(1), "leftMs": max(0, int(offer.group(2)))} if offer else None,
        "changes": int(changes.group(1)) if changes else 0,
    }


def join_command(owner_id: str, key: bytes, name: str) -> str:
    """A reader's key for the agent (KEYS_DIR, root only, read once and deleted by the agent)."""
    import shlex

    text = f"id={owner_id}\nkey={key.hex()}\nname={name}\n"
    path = f"{KEYS_DIR}/{owner_id}"
    return (
        f"[ -d {KEYS_DIR} ] || exit 3; umask 077; printf %s {shlex.quote(text)} > {path}.tmp && mv -f {path}.tmp {path}"
    )


def owner_command(owner_id: str, name: str, wkey: str) -> str:
    """The session file names the new pilot (after a handover or a takeover): only it can resume the agent later."""
    import shlex

    lines = f"owner={owner_id}\nowner_name={_plain(name.split(NAME_SEP)[0]) or 'станція'}\n" + (
        f"wkey={wkey}\n" if wkey else ""
    )
    return (
        f"[ -f {SESSION} ] || exit 0; sed -i -e '/^owner=/d' -e '/^owner_name=/d' -e '/^wkey=/d' {SESSION}; "
        f"printf %s {shlex.quote(lines)} >> {SESSION}"
    )


ZONE_KIND = 6
ZONE_OFF = 1  # flags bit 0: the camera forgets the target
ZONE_UNIT = 10000  # uh_zone's coordinates: the main picture's width / height
ZONE_VEL_MAX = 32767  # units a second (int16 on the wire; uh_zone itself takes up to 40000)


ZONE_LOCK = 2  # type 6 flags: the camera captures the object at x, y itself (its own tracker, owner 2026-12-15)
ZONE_ARM = 4  # … a capture may come: the camera keeps its newest frames (the click is taken on the frame the pilot saw)
ZONE_AGE_MAX = 2000  # ms


def build_zone_target(
    seq: int, x: int, y: int, vx: int, vy: int, key: bytes, off: bool = False, flags: int = 0, age_ms: int = 0
) -> bytes:
    """«Зона»'s target for the agent (type 6, owner 2026-12-10): x, y in 0..10000 of the main picture, vx, vy in units
    a second, sent with every tracked frame. Its sequence is its own (zone_seq), never the controls' one: a target that
    overtakes a control frame on the way must not make that frame «old» on the agent. `flags` ZONE_LOCK (with `age_ms`:
    how old the frame the pilot clicked is) / ZONE_ARM: the camera's own tracker (a 6th value, older agents take 5)."""
    x = max(0, min(ZONE_UNIT, int(x)))
    y = max(0, min(ZONE_UNIT, int(y)))
    vx = max(-ZONE_VEL_MAX, min(ZONE_VEL_MAX, int(vx)))
    vy = max(-ZONE_VEL_MAX, min(ZONE_VEL_MAX, int(vy)))
    bits = int(bool(off)) | (int(flags) & (ZONE_LOCK | ZONE_ARM))
    if bits & (ZONE_LOCK | ZONE_ARM):
        age = max(0, min(ZONE_AGE_MAX, int(age_ms)))
        body = (
            b"UH" + bytes([VERSION, ZONE_KIND]) + struct.pack("<IB2H2h2H", seq & 0xFFFFFFFF, 6, x, y, vx, vy, bits, age)
        )
    else:
        body = b"UH" + bytes([VERSION, ZONE_KIND]) + struct.pack("<IB2H2hH", seq & 0xFFFFFFFF, 5, x, y, vx, vy, bits)
    return body + mac(key, body)


CAMERA_TARGET_KIND = 0x86
_TRK_LINE = re.compile(r"^trk s=(\d) x=(\d+) y=(\d+) q=(-?\d+) n=(\d+)$")


def parse_camera_target(data: bytes, key: bytes) -> dict | None:
    """The camera's own tracker, one line a tracked frame through the agent (type 0x86): {"state": 0 none / 1 holds /
    2 searches / 3 out of the frame, "x", "y" (fractions of the picture), "score" (0..1), "n"}, else None."""
    if len(data) < FC_DATA_HEAD + MAC_LEN or data[:2] != b"UH" or data[2] != VERSION or data[3] != CAMERA_TARGET_KIND:
        return None
    _seq, length = struct.unpack_from("<IH", data, 4)
    if len(data) != FC_DATA_HEAD + length + MAC_LEN:
        return None
    if not key or not hmac.compare_digest(mac(key, data[:-MAC_LEN]), data[-MAC_LEN:]):
        return None
    m = _TRK_LINE.match(data[FC_DATA_HEAD : FC_DATA_HEAD + length].decode("ascii", "replace").strip())
    if not m:
        return None
    return {
        "state": int(m.group(1)),
        "x": min(int(m.group(2)), ZONE_UNIT) / ZONE_UNIT,
        "y": min(int(m.group(3)), ZONE_UNIT) / ZONE_UNIT,
        "score": max(-1.0, min(1.0, int(m.group(4)) / 100.0)),
        "n": int(m.group(5)),
    }


def build_presets_table(seq: int, text: str, key: bytes) -> bytes:
    """The station's video presets for the camera to keep (type 5): their text, NUL-padded to whole values."""
    raw = text.encode("ascii")
    if len(raw) > PRESETS_TEXT_MAX:
        raise ValueError("presets table too long")
    if len(raw) % 2:
        raw += bytes(1)
    body = b"UH" + bytes([VERSION, 5]) + struct.pack("<IB", seq & 0xFFFFFFFF, len(raw) // 2) + raw
    return body + mac(key, body)


def build_msp_ask(seq: int, commands, key: bytes) -> bytes:
    """MSP questions for the flight controller: command ids only, each one a read (the agent builds the frame)."""
    ids = [int(c) for c in list(commands)[:8]]
    if not ids or any(c not in MSP_READS for c in ids):
        raise ValueError(f"not an MSP read: {ids!r}")
    body = b"UH" + bytes([VERSION, 4]) + struct.pack(f"<IB{len(ids)}H", seq & 0xFFFFFFFF, len(ids), *ids)
    return body + mac(key, body)


def parse_fc_data(data: bytes, key: bytes):
    """A piece of the flight controller's data from the agent: (seq, bytes), else None."""
    if len(data) < FC_DATA_HEAD + MAC_LEN or data[:2] != b"UH" or data[2] != VERSION or data[3] != 0x84:
        return None
    seq, length = struct.unpack_from("<IH", data, 4)
    if len(data) != FC_DATA_HEAD + length + MAC_LEN:
        return None
    if not key or not hmac.compare_digest(mac(key, data[:-MAC_LEN]), data[-MAC_LEN:]):
        return None
    return seq, bytes(data[FC_DATA_HEAD : FC_DATA_HEAD + length])


class FcOrder:
    """The agent's pieces back in their order. A piece that overtook a lost one waits FC_HOLD_S for it; after that
    the gap is skipped (the parsers find the next whole packet by themselves). An old or repeated piece is dropped."""

    def __init__(self, hold_s: float = FC_HOLD_S, clock=time.monotonic):
        self._hold, self._clock = hold_s, clock
        self.reset()

    def reset(self):
        self._next = None
        self._held: dict[int, tuple[float, bytes]] = {}
        self.lost = 0

    def push(self, seq: int, data: bytes) -> list[bytes]:
        if self._next is None or (seq < self._next and self._next - seq > 1000):
            self._next, self._held = seq, {}  # the first piece, or the agent started again (its count from 1)
        if seq < self._next or seq in self._held:
            return []
        self._held[seq] = (self._clock(), data)
        if len(self._held) > FC_HOLD_MAX:
            return self._skip()
        return self._release()

    def flush(self) -> list[bytes]:
        """Gaps older than the hold are given up on."""
        if self._held and self._clock() - min(at for at, _ in self._held.values()) >= self._hold:
            return self._skip()
        return []

    def _skip(self):
        first = min(self._held)
        self.lost += first - self._next
        self._next = first
        return self._release()

    def _release(self) -> list[bytes]:
        out = []
        while self._next in self._held:
            out.append(self._held.pop(self._next)[1])
            self._next += 1
        return out


ENCODER_PATH_MAX = 64
# Answered by the agent itself on our firmware (/night/*: the IR-cut filter's pins; Waybeam has no night mode).
AGENT_PATHS = (b"/request/idr", b"/night/on", b"/night/off")
ENCODER_ANSWER_HEAD = 12


def build_encoder_request(seq: int, path: str, key: bytes) -> bytes:
    """A request to the camera's own video encoder through the agent (our firmware: Waybeam's local API), e.g.
    "/api/v1/set?video0.bitrate=4096" or "/request/idr". The agent passes nothing else."""
    raw = path.encode("ascii")
    if len(raw) > ENCODER_PATH_MAX or not (raw.startswith(b"/api/v1/") or raw in AGENT_PATHS):
        raise ValueError(f"not an encoder request: {path!r}")
    if any(b <= 32 or b > 126 for b in raw):
        raise ValueError(f"not an encoder request: {path!r}")
    if len(raw) % 2:
        raw += b"\0"
    body = b"UH" + bytes([VERSION, 3]) + struct.pack("<IB", seq & 0xFFFFFFFF, len(raw) // 2) + raw
    return body + mac(key, body)


def parse_encoder_answer(data: bytes, key: bytes) -> dict | None:
    """The agent's answer to an encoder request: its HTTP status (0 = the encoder did not answer, 400 = refused,
    503 = another request still running) and the start of the body."""
    if len(data) < ENCODER_ANSWER_HEAD + MAC_LEN or data[:2] != b"UH" or data[2] != VERSION or data[3] != 0x83:
        return None
    seq, status, blen = struct.unpack_from("<IHH", data, 4)
    if len(data) != ENCODER_ANSWER_HEAD + blen + MAC_LEN:
        return None
    if not key or not hmac.compare_digest(mac(key, data[:-MAC_LEN]), data[-MAC_LEN:]):
        return None
    body = data[ENCODER_ANSWER_HEAD : ENCODER_ANSWER_HEAD + blen].decode("utf-8", "replace")
    return {"seq": seq, "status": status, "body": body}


# The agent's own line after the /metrics lines (old stations skip it: no «venc» in it).
_CPU_LINE = re.compile(r"^uh_cpu_busy_pct (\d+)$", re.M)
# «uh_fps <delivered ×10> <sensor> <wanted> <reason> <fixes>» (agents from 2026-12-10): the frames the camera really
# gives, read on the camera from SigmaStar's /proc (Waybeam's own figures give the configured rate, never the real).
_FPS_LINE = re.compile(r"^uh_fps (-?\d+) (-?\d+) (-?\d+) (\d+) (\d+)$", re.M)
FPS_REASONS = {1: "sensor-fixing", 2: "sensor-stuck", 3: "encoder"}
# «uh_zone_fast <forwarded> <dropped as old>» (agents from 2026-12-10): the agent takes «Зона»'s target as type 6.
_ZONE_LINE = re.compile(r"^uh_zone_fast (\d+) (\d+)( \d+)?$", re.M)


# «uh_boot <uptime s at the first delivered frame, -1 not yet> <uptime s now>» and «uh_lat <frame interval ms×10>
# <intra-refresh wave ms, -1 unknown> <mean frame kbit×10, -1 unknown>» (agents from 2026-12-15): the time from power-on
# to the first frame, and the parts of the latency the camera itself knows. Old agents have neither line.
_BOOT_LINE = re.compile(r"^uh_boot (-?\d+) (\d+)$", re.M)
# «uh_heat <level 0|1|2> <warm 0.1 °C> <hot 0.1 °C> <rises>» (agents from 2026-12-15, audit №9): the agent eases the
# video for the chip's heat (level 1: bitrate −25 %, ≤30 frames; level 2: −50 %), never stops it. Old agents: none.
_HEAT_LINE = re.compile(r"^uh_heat (\d) (\d+) (\d+) (\d+)$", re.M)
_PAUSE_LINE = re.compile(r"^uh_pause ([01]) ([01]) (\d+)$", re.M)


def _pause_line(metrics: str) -> dict | None:
    """«uh_pause <asked> <paused> <pauses>» (agents from 2026-12-16): the station's own pause of the main video."""
    found = _PAUSE_LINE.search(metrics)
    if not found:
        return None
    return {"asked": found.group(1) == "1", "paused": found.group(2) == "1", "count": int(found.group(3))}


def _heat_line(metrics: str) -> dict:
    found = _HEAT_LINE.search(metrics)
    if not found:
        return {}
    level, warm, hot, rises = (int(v) for v in found.groups())
    return {"level": level, "warmC": warm / 10, "hotC": hot / 10, "rises": rises}


_LAT_LINE = re.compile(r"^uh_lat (\d+) (-?\d+) (-?\d+)$", re.M)


def _boot_line(metrics: str) -> dict:
    found = _BOOT_LINE.search(metrics)
    if not found:
        return {}
    first, now = (int(v) for v in found.groups())
    return {"firstFrameS": first if first >= 0 else None, "uptimeS": now}


def _lat_line(metrics: str) -> dict:
    found = _LAT_LINE.search(metrics)
    if not found:
        return {}
    frame10, wave, kbit10 = (int(v) for v in found.groups())
    return {
        "frameMs": round(frame10 / 10, 1),
        "healMs": wave if wave >= 0 else None,
        "frameKbit": round(kbit10 / 10, 1) if kbit10 >= 0 else None,
    }


def _fps_line(metrics: str) -> dict:
    found = _FPS_LINE.search(metrics)
    if not found:
        return {}
    real10, sensor, want, reason, fixes = (int(v) for v in found.groups())
    return {
        "realFps": round(real10 / 10, 1) if real10 >= 0 else None,
        "sensorFps": sensor if sensor >= 0 else None,
        "wantFps": want or None,
        "fpsReason": FPS_REASONS.get(reason, ""),
        "fpsFixes": fixes,
    }


VIDEO_BLOCK = 19  # the presets' block after the /metrics lines (flag bit 5)
TRENDS = {1: "down", 2: "up"}


def _video_block(data: bytes, at: int) -> dict:
    table_id, number, flags, w, h, fps, kbps, enc, share, reason, why, trend = struct.unpack_from(
        "<IBBHHBHHBBBB", data, at
    )
    return {
        "presets": True,
        "tableId": table_id,
        "number": number,
        "known": bool(flags & 1),
        "noStation": bool(flags & 2),
        "failed": bool(flags & 4),
        "size": f"{w}x{h}" if w and h else "",
        "fps": fps,
        "bitrateKbps": kbps,
        "encoderKbps": enc,
        "sharePct": share,
        "reason": reason,
        "why": why,
        "trend": TRENDS.get(trend, ""),
    }


HELLO_LEN = 18


def _median(values) -> float:
    ordered = sorted(values)
    return float(ordered[len(ordered) // 2]) if ordered else 0.0


def flight_recorder_mod():
    """flight_recorder, imported late (it is optional in tests); None when missing."""
    try:
        import flight_recorder

        return flight_recorder
    except Exception:  # noqa: BLE001
        return None


def build_hello(seq: int, uptime_s: int, quiet_ms: int | None, state: int, control: bool, key: bytes) -> bytes:
    """The agent's call to the station (type 0x86, tests; the agent makes it itself)."""
    quiet = 0xFFFFFFFF if quiet_ms is None else max(0, min(0xFFFFFFFE, int(quiet_ms)))
    body = b"UH" + bytes([VERSION, 0x86]) + struct.pack("<IIIBB", seq, uptime_s, quiet, state, int(control))
    return body + mac(key, body)


def parse_hello(data: bytes, key: bytes) -> dict | None:
    """The agent calls the station (it heard nothing from it for 2 s, or keeps a path open): signed with the session
    key, so only this station's agent is believed. None = not a hello or not ours."""
    if len(data) != HELLO_LEN + MAC_LEN or data[:2] != b"UH" or data[2] != VERSION or data[3] != 0x86:
        return None
    if not key or not hmac.compare_digest(mac(key, data[:HELLO_LEN]), data[HELLO_LEN:]):
        return None
    seq, uptime, quiet, state, control = struct.unpack_from("<IIIBB", data, 4)
    return {
        "seq": seq,
        "uptimeS": uptime,
        "quietMs": None if quiet == 0xFFFFFFFF else quiet,
        "state": STATES.get(state, "idle"),
        "control": bool(control),
    }


_ROAM_LINE = re.compile(r"^uh_roam (\d+) (\d+) (\d+) (\d+)$", re.M)


def parse_status(data: bytes, key: bytes) -> dict | None:
    if len(data) < STATUS_HEAD + MAC_LEN or data[:2] != b"UH" or data[2] != VERSION or data[3] != 0x82:
        return None
    mlen = struct.unpack_from("<H", data, STATUS_HEAD - 2)[0]
    extra = len(data) - (STATUS_HEAD + mlen + MAC_LEN)
    if extra not in (0, VIDEO_BLOCK) or (extra and not data[29] & 32):
        return None
    if not key or not hmac.compare_digest(mac(key, data[:-MAC_LEN]), data[-MAC_LEN:]):
        return None
    seq, state, frames, rejected, age, failsafe, control, temp, load, uptime, flags = struct.unpack_from(
        "<IBIIHBBhHIB", data, 4
    )
    fec_pct, flows, fec_data, fec_spares, copies = struct.unpack_from("<BBIII", data, 30)
    fc_flags, fc_bytes, fc_packets, fc_asks, fc_refused = struct.unpack_from("<BIIII", data, 44)
    metrics = data[STATUS_HEAD : STATUS_HEAD + mlen].decode("utf-8", "replace")
    busy = _CPU_LINE.search(metrics)
    roam = _ROAM_LINE.search(metrics)
    return {
        # The agent calls the station when it is quiet and moves the video to it (value 12): its counts, or None.
        "roam": (
            {
                "level": int(roam.group(1)),
                "follows": int(roam.group(2)),
                "hellos": int(roam.group(3)),
                "refused": int(roam.group(4)),
            }
            if roam
            else None
        ),
        "seq": seq,
        "state": STATES.get(state, "idle"),
        "frames": frames,
        "rejected": rejected,
        "ageMs": None if age == 0xFFFF else age,
        "failsafe": FAILSAFE_MODES[failsafe] if failsafe < 3 else "stop",
        "control": bool(control),
        "tempC": None if temp == 0x7FFF else round(temp / 10, 1),
        "load": None if load == 0xFFFF else round(load / 100, 2),
        "uptimeS": uptime,
        # Real CPU busy % (agents from 2026-12-07; None from older ones): the load average is no measure on the
        # SSC30KQ, whose vendor kernel threads in D state keep it at 12–13 with the CPU 40 % idle.
        "cpuBusy": min(int(busy.group(1)), 100) if busy else None,
        "metricsOk": bool(flags & 1),
        "encoderBridge": bool(flags & 8),
        # control=2: the controls are switched by the status request, the agent is never restarted for it.
        "switchable": bool(flags & 16),
        # The channels' port cannot be written: at another speed than the camera's scan set, or it does not open.
        "rcBad": bool(flags & 128),
        "holdLive": bool(flags & 64),  # takes the hold time from the status request (no restart)
        "sent": camera_metrics.parse_sent(metrics) if flags & 1 else {},
        "fec": {
            "pct": fec_pct,
            "watching": bool(flags & 2),
            "samePort": bool(flags & 4),
            "flows": flows,
            "data": fec_data,
            "spares": fec_spares,
        },
        "copies": copies,
        # The presets on the camera (agents from 2026-12-09): what its encoder holds and what «Авто» does.
        "video": _video_block(data, STATUS_HEAD + mlen) if extra else {"presets": False},
        "fps": _fps_line(metrics),
        "boot": _boot_line(metrics),
        "heat": _heat_line(metrics),
        "videoPause": _pause_line(metrics),
        "latency": _lat_line(metrics),
        "zoneFast": bool(_ZONE_LINE.search(metrics)),
        # «uh_zone_fast <fwd> <old> <tracker lines passed>» (agents from 2026-12-15): it passes the camera's own tracker
        # (type 6 lock/arm, type 0x86 back)
        "cameraTracker": bool((m := _ZONE_LINE.search(metrics)) and m.group(3)),
        "slots": parse_slots(metrics),
        "fc": {
            "configured": bool(fc_flags & 1),
            "reading": bool(fc_flags & 2),
            "speedBad": bool(fc_flags & 4),
            "openFailed": bool(fc_flags & 8),
            "protocol": "MSP" if fc_flags & 16 else "MAVLink" if fc_flags & 32 else "CRSF" if fc_flags & 64 else "",
            "rcCrsf": bool(fc_flags & 128),  # the channels go as CRSF RC_CHANNELS_PACKED
            "bytes": fc_bytes,
            "packets": fc_packets,
            "asks": fc_asks,
            "refused": fc_refused,
        },
    }


# Our own firmware (own_firmware): the Waybeam encoder's HTTP API is on the camera itself only; the agent passes the
# station's requests to it (type 3) and counts the video's bitrate itself (Waybeam has no venc /metrics).
OWN_ENCODER = "127.0.0.1:80"
ENCODER_WAIT_S = 1.5  # an answer from the camera's encoder through the agent
# The agent's bridge makes ONE HTTP request at a time and answers 503 «busy» to any other meanwhile («Тести 2.1.5»: the
# «Зона» tile sent its target and «enabled=1» at once, the second came back 503 and the zone never came on). So the
# station sends one at a time per camera and queues the rest (GUI thread); a «busy» answer is sent again after
# ENCODER_BUSY_PAUSE_MS, at most ENCODER_TRIES sends in all; a newer queued request to the same path with the same keys
# replaces the older one (the zone's target at ≤5×/s never piles up). A waiter queued behind others waits up to
# ENCODER_QUEUE_S longer than one answer.
ENCODER_BUSY_PAUSE_MS = 150
ENCODER_TRIES = 5
ENCODER_QUEUE_S = 4.0


def encoder_key(host, path) -> tuple:
    """What makes two encoder requests the same kind: the camera, the path and the set of its query keys (the values
    may differ: the newer one is what the station wants now)."""
    base, _, query = str(path).partition("?")
    keys = tuple(sorted({k for k, _ in urllib.parse.parse_qsl(query, keep_blank_values=True)}))
    return host, base, keys


# A full frame before the agent answers («Тести 2.1.3», 2026-12-10: the picture came ≈14 s after «Почати політ» — our
# firmware sends a full frame only when asked, and the ask went only through the agent, which starts after the FC port's
# stty and its own start). Meanwhile Waybeam is asked over SSH: one login, a wget on the camera's 127.0.0.1. At most
# SSH_IDR_TRIES times, SSH_IDR_GAP_S apart, until the agent carries the asks again.
SSH_IDR = "wget -q -T 2 -O /dev/null http://127.0.0.1/request/idr"
SSH_IDR_GAP_S = 1.0
SSH_IDR_TRIES = 6
# A full frame goes to the agent straight from the asking thread (owner's bench 2026-12-16: the first picture after
# «▶ Політ» came at 2.5–2.8 s; the video was there at 1.1 s, but the ask waited for the station's own thread, busy
# opening the flight screen, and then went over SSH, ≈1.3 s more). SSH only when the agent said nothing this long.
IDR_SSH_AFTER_S = 3.0


def agent_step(look, want) -> str:
    """What the station does with the camera's agent program, from AGENT_LOOK's answer (md5 of /usr/bin/uhagent, of
    the image's /rom copy, «overlay» when the flash holds a copy): «keep» it, «drop» the overlay copy (the image's own
    is the station's), or «put» the station's build."""
    lines = (str(look or "").split() + ["-", "-", "-"])[:3]
    have, rom, overlay = lines
    if rom == want and overlay == "overlay":
        return "drop"
    return "keep" if have == want else "put"


def config_text(
    link: dict | None,
    key: bytes,
    failsafe: str,
    values,
    control: bool = True,
    ours: bool = False,
    ircut_pins=None,
    switchable: bool = False,
    hold_ms: int = int(HOLD_DEFAULT_S * 1000),
    owner_id: str = "",
    name: str = "",
) -> str:
    """The agent's config. link: the flight controller's port (read on the station's request; written only with
    control, and MSP read questions). control needs an MSP or MAVLink link. ours: a camera with our own firmware (the
    bridge to its encoder, the bitrate counted by the agent)."""
    link = fc_conf(link)
    steer = rc_of(link) is not None
    control = bool(control and steer)
    # switchable: started with the controls OFF, switched on and off by the station's signed status request (no
    # restart: real camera 2026-12-08, every restart touched the flight controller's port and the camera hung).
    mode = 1 if control else (2 if switchable and steer else 0)
    lines = [f"udp={UDP_PORT}", f"key={key.hex()}", f"control={mode}"]
    if owner_id:  # the starting station = the first pilot (group stations, owner 2026-12-11)
        lines += [f"id={owner_id}", f"name={''.join(c for c in name if c not in chr(10) + chr(13))[:60]}"]
    if link:
        lines += [
            f"port={link['port']}",
            f"baud={int(link['baud'])}",
            f"protocol={link['protocol'].lower()}",
        ]
        if link.get("rc"):  # the flight controller's CRSF receiver input on another port: the channels go there
            lines += [
                f"rc_port={link['rc']['port']}",
                f"rc_baud={int(link['rc']['baud'])}",
                f"rc_protocol={link['rc']['protocol'].lower()}",
            ]
    lines += [
        f"failsafe={failsafe if failsafe in FAILSAFE_MODES else 'stop'}",
        f"temp_cmd={camera_temp.COMMAND}",
        # From which °C the agent eases the video (0.1 °C): agents of 2.1.31 and older default to 90 °C, this config
        # gives every agent the owner's 87 °C without a new firmware.
        f"heat={camera_temp.EASE_C * 10},{camera_temp.EASE_HOT_C * 10}",
        "timeout_ms=500",
        f"hold_ms={_u16(hold_ms, 0, int(HOLD_MAX_S * 1000))}",
    ]
    if ours:
        lines += [f"encoder={OWN_ENCODER}", "watch=1"]
        pins = [x for x in (ircut_pins or []) if isinstance(x, int) and not isinstance(x, bool) and 0 <= x < 512]
        if len(pins) == 2 and pins[0] != pins[1]:
            lines.append(f"ircut={pins[0]},{pins[1]}")
    if values:
        lines.append("fs=" + ",".join(str(max(800, min(2200, int(v)))) for v in list(values)[:CHANNELS]))
    return "\n".join(lines) + "\n"


def foreign_text(name: str) -> str:
    return f"камерою керує інша станція («{name}»): цю камеру не чіпаю — перезапустіть камеру, щоб керувати звідси"


def wrap_key(secret: bytes, key: bytes) -> str:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    nonce = os.urandom(12)
    return (nonce + AESGCM(secret).encrypt(nonce, key, WRAP_LABEL)).hex()


def unwrap_key(secret: bytes, text: str) -> bytes | None:
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    try:
        raw = bytes.fromhex(text)
        return AESGCM(secret).decrypt(raw[:12], raw[12:], WRAP_LABEL)
    except (ValueError, InvalidTag):
        return None


def owner_of(secret: bytes) -> str:
    """A station's id in the session file: from its secret, telling nothing of it."""
    return hashlib.sha256(b"uhagent-owner" + secret).hexdigest()[:16]


def _plain(text) -> str:
    return "".join(c for c in str(text or "") if c.isprintable() and c not in "=")[:40].strip()


def session_text(conf: str, key: bytes, secret: bytes | None, name: str) -> str:
    """SESSION: the agent's config without its key, the owning station and the key wrapped for that station only."""
    lines = [line for line in conf.splitlines() if not line.startswith("key=")]
    if secret:
        lines += [f"owner={owner_of(secret)}", f"wkey={wrap_key(secret, key)}"]
    lines.append(f"owner_name={_plain(name) or 'станція'}")
    return "\n".join(lines) + "\n"


def boot_text(link, key: bytes, secret: bytes | None, station_name: str, **conf) -> str:
    """BOOT_CONF: the status-only config the image starts its agent with at boot (the flight controller's data port, never
    the channels' own one), and the owning station's lines (as in SESSION) the agent ignores."""
    text = config_text(data_part(fc_conf(link)), key, "stop", [], control=False, switchable=False, **conf)
    return text + session_text("", key, secret, station_name)


def boot_digest(text: str) -> str:
    """BOOT_LOOK's md5 of a boot config: without its wrapped key (a new nonce every time), so an unchanged one is never
    written to the flash again."""
    kept = "".join(line + "\n" for line in str(text).splitlines() if not line.startswith("wkey="))
    return hashlib.md5(kept.encode()).hexdigest()


def boot_seq(made: float, wall: float) -> int:
    """The first number for a boot key's agent: the milliseconds since the key was made (never one an earlier boot's
    agent saw)."""
    return min(max(0, int((wall - made) * 1000)) + 1000, SEQ_MAX)


def session_record(text, wall: float, secret: bytes | None = None) -> dict | None:
    """READ_SESSION's answer → {owner, ownerName, mine} and, for the owning station (its secret unwraps the key), the same
    record Credential Manager keeps (key, port, failsafe, epoch); None when no agent of ours runs there with a session
    (an older start, a camera started again). epoch: the agent's start in wall time, from the camera's own clock."""
    values = {}
    for line in str(text or "").splitlines():
        name, sep, value = line.partition("=")
        if sep and name.strip() and name.strip() not in values:
            values[name.strip()] = value.strip()
    try:
        started, now = int(values["started"]), int(values["now"])
    except (KeyError, ValueError):
        return None
    if not 0 <= started <= now or not (values.get("owner") or values.get("owner_name")):
        return None
    mine = bool(secret) and values.get("owner") == owner_of(secret)
    record = {
        "owner": values.get("owner", ""),
        "ownerName": _plain(values.get("owner_name")) or "інша станція",
        "mine": mine,
        "control": values.get("control", ""),
    }
    names = {p.lower(): p for p in fc_link_mod.PROTOCOLS}
    link = None
    if values.get("port"):
        link = {
            "port": values.get("port"),
            "baud": values.get("baud"),
            "protocol": names.get(values.get("protocol", "").lower()),
        }
        if values.get("rc_port"):
            link["rc"] = {
                "port": values["rc_port"],
                "baud": values.get("rc_baud"),
                "protocol": names.get(values.get("rc_protocol", "").lower()),
            }
    failsafe = values.get("failsafe")
    # The agent's port and failsafe (no secret in them): a reader that becomes the pilot goes on with them.
    record.update(fc=fc_conf(link), failsafe=failsafe if failsafe in FAILSAFE_MODES else "stop")
    key = unwrap_key(secret, values.get("wkey", "")) if mine else None
    if key and len(key) == 16:
        record.update(key=key.hex(), epoch=wall - (now - started))
    return record


def fc_conf(link) -> dict | None:
    """The part of fc_link's link the agent needs (fc_link checked the port's name; here only that it is one path
    on one line, and a speed from the fixed list), or None."""
    port = str((link or {}).get("port") or "")
    if not port.startswith("/") or any(c.isspace() for c in port) or len(port) > 120:
        return None
    try:
        baud = fc_link_mod.check_baud((link or {}).get("baud"))
    except (TypeError, ValueError):
        return None
    protocol = (link or {}).get("protocol")
    if protocol not in fc_link_mod.PROTOCOLS:
        return None
    out = {"port": port, "baud": baud, "protocol": protocol}
    rc = (link or {}).get("rc") or {}
    rc_port = str(rc.get("port") or "") if isinstance(rc, dict) else ""
    try:
        rc_baud = int(rc.get("baud")) if rc_port else 0
    except (TypeError, ValueError):
        rc_baud = 0
    if (
        rc_port.startswith("/")
        and not any(c.isspace() for c in rc_port)
        and len(rc_port) <= 120
        and rc_port != port
        and rc_baud in fc_link_mod.RC_BAUDS
        and rc.get("protocol") == "CRSF"
    ):
        out["rc"] = {"port": rc_port, "baud": rc_baud, "protocol": "CRSF"}
    return out


def data_part(link) -> dict | None:
    """The flight controller's data port of a fc_conf link (without the channels' own port): what the agent reads."""
    return {k: v for k, v in link.items() if k != "rc"} if link else None


def rc_of(link) -> dict | None:
    """Where the agent sends the channels: the flight controller's CRSF receiver input the camera found (link "rc"),
    else the flight controller's own port in its protocol (MSP_SET_RAW_RC, MAVLink RC override, CRSF). None: no
    flight controller known."""
    link = fc_conf(link)
    if not link:
        return None
    return dict(link.get("rc") or {k: link[k] for k in ("port", "baud", "protocol")})


def own_receiver(telemetry: dict) -> str:
    """The flight controller hears its own radio receiver (owner 2026-12-10, rule 4): «RSSI 87» / «LQ 100»; "" = no.
    MSP gives RSSI only from a receiver; ArduPilot's from RC_CHANNELS (RADIO_STATUS is a telemetry radio, not this)."""
    telemetry = telemetry or {}
    lq = telemetry.get("linkQuality")
    if isinstance(lq, (int, float)) and lq > 0:
        return f"LQ {int(lq)}"
    rssi = telemetry.get("rssi")
    source = telemetry.get("rssiSource")
    if isinstance(rssi, (int, float)) and 0 < rssi < 255 and source in (None, "", "RC_CHANNELS"):
        return f"RSSI {int(rssi)}"
    return ""


def rc_route(link) -> str:
    """«CRSF (ttyS2)»: how and where the channels go, for the pilot."""
    rc = rc_of(link)
    return f"{rc['protocol']} ({rc['port'].replace('/dev/', '')})" if rc else ""


def start_command(link, start: str = START) -> str:
    """START, with the flight controller's port at the speed the station's search found. The old agent is left
    running while the port's speed is READ (it holds the port open: no extra open of the UART), and only a different
    speed is changed: a speed
    change while the flight controller streams is what hung the owner's SSC30KQ (the UART driver reprograms its
    clock/DMA, real camera 2026-12-08: the camera vanished right after `stty … 115200` at every agent restart). A
    change is noted in the camera's own log first (fc_link.PROBE_LOG: a hang on it is found by the next search and
    never tried again). The agent itself never changes a speed; it sets only the raw mode."""
    link = fc_conf(link)
    try:
        port, baud = fc_link_mod.check_port(link["port"]), fc_link_mod.check_baud(link["baud"])
    except (TypeError, ValueError):  # no link, or not a camera port name
        return start
    return f"{fc_link_mod.speed_once(port, baud, hold=NO_FC)}; {start}"


def clean_hold(value) -> float:
    """The pilot's hold time in seconds, kept to HOLD_MIN_S…HOLD_MAX_S in steps of 0.1 s (unknown = the default)."""
    try:
        seconds = float(str(value).replace(",", "."))
    except (TypeError, ValueError):
        return HOLD_DEFAULT_S
    if seconds != seconds:  # NaN
        return HOLD_DEFAULT_S
    return round(max(HOLD_MIN_S, min(HOLD_MAX_S, seconds)), 1)


def wait_text(why: str, seconds: float) -> str:
    """Why the flight controller's port is not set up yet, for the pilot."""
    left = max(1, round(seconds))
    if why == "young":
        return f"камера щойно ввімкнулась, порт польотника налаштую за {left} с."
    if why == "busy":
        return "процесор камери зайнятий: порт польотника налаштую, щойно він звільниться."
    return (
        "швидкість порту польотника вже мінялась після ввімкнення камери: перезавантажте камеру (вимкнути й увімкнути)."
    )


def _uptime_text(seconds) -> str:
    seconds = int(seconds)
    days, rest = divmod(seconds, 86400)
    hours, rest = divmod(rest, 3600)
    minutes = rest // 60
    if days:
        return f"{days} д {hours} год"
    if hours:
        return f"{hours} год {minutes} хв"
    return f"{minutes} хв"


def health_line(online: bool, report: dict, video: dict, reason: str = "") -> str:
    """«На зв’язку · чип 47 °C · процесор 12 % · працює 2 год 5 хв · 3,9 Мбіт/с · 60 к/с»; «—» for what is unknown.

    The bitrate is what the camera really sends (the agent's /metrics), else its setting; the frames its setting.
    Nothing known at all: «На зв’язку · <reason>», never a row of dashes (2.1.13 showed only «—»)."""
    dash = "—"
    temp = report.get("tempC")
    busy = report.get("cpuBusy")
    uptime = report.get("uptimeS")
    sent = (report.get("sent") or {}).get("0")
    kbps = sent if sent else video.get("bitrateKbps")
    # The frames the camera really gives (the agent reads them on the camera), else its setting.
    real = video.get("realFps")
    fps = round(real) if real is not None else video.get("fps")
    # The CPU busy % only: the load average is no CPU figure on the SSC30KQ (12–13 with the CPU 90 % idle).
    cpu = f"{busy} %" if busy is not None else dash
    head = "На зв’язку" if online else "Не в мережі"
    if temp is None and busy is None and not uptime and not kbps and not fps:
        return head + " · " + (reason or "камера ще не дала цифр")
    parts = [
        head,
        "чип " + (f"{temp:.0f} °C" if temp is not None else dash),
        "процесор " + cpu,
        "працює " + (_uptime_text(uptime) if uptime else dash),
        (f"{kbps / 1000:.1f} Мбіт/с".replace(".", ",") if kbps else dash + " Мбіт/с"),
        (f"{fps:g} к/с" if fps else dash + " к/с"),
    ]
    return " · ".join(parts)


def control_loss(counts) -> float | None:
    """Control frames lost on the way, %: the frames the camera took against the frames the station sent over
    the last status answers. None while too few were sent to tell."""
    if len(counts) < 2:
        return None
    sent = counts[-1][0] - counts[0][0]
    taken = counts[-1][1] - counts[0][1]
    if sent < LOSS_MIN_SENT:
        return None
    return round(max(0.0, min(100.0, (1 - taken / sent) * 100)), 1)


# Code audit 2.1.37 (topic «Керування»): a failure of the control loop or of a control frame's send used to vanish; now
# the first one of each kind is logged at once and then at most one line per 10 s (the loop runs 50 times a second).
_log = logging.getLogger(__name__)
control_log = RateLog(_log)


class ControlLoop:
    """Sends the control frames every SEND_MS (and each one's copy COPY_MS later) from its own «control» thread.

    Bench 2026-12-10 (2.1.15): the frames went from a timer on the screen's thread; the screen stood ~1 s and the
    drone got no frame for 983 ms («hold»). Now the screen can stand: the frames still go. Same calls as the QTimer
    it replaces (start / stop / isActive); stop never waits for the thread (it ends at its next tick by itself).
    Without a thread (tests) it only says whether it runs: the tests send the frames themselves."""

    def __init__(self, tick, copy, threaded=True, every_s=SEND_MS / 1000, copy_s=COPY_MS / 1000):
        # Weak: the agent (a QObject) must not sit in a reference cycle with its own loop; Python would then free it
        # in whatever thread collects next, and Qt crashes on Linux (conftest.py, 2026-12-07).
        self._tick = weakref.WeakMethod(tick) if hasattr(tick, "__self__") else (lambda: tick)
        self._copy = weakref.WeakMethod(copy) if hasattr(copy, "__self__") else (lambda: copy)
        self._threaded = threaded
        self._every_s, self._copy_s = every_s, copy_s
        self._stop: threading.Event | None = None
        self.ticks = 0  # frames tried (tests, the flight log)

    def isActive(self) -> bool:  # noqa: N802 - QTimer's name
        return self._stop is not None

    def start(self):
        if self._stop is not None:
            return
        self._stop = stop = threading.Event()
        if self._threaded:
            threading.Thread(target=self._run, args=(stop,), name="control", daemon=True).start()

    def stop(self):
        if self._stop is not None:
            self._stop.set()
        self._stop = None

    def _run(self, stop):
        # Code audit 2.1.26 (D1): stop.wait(5 ms) took 15.9 ms on Windows (its 15.6-ms tick), the frames went ~15 / 31 ms
        # apart. fine_timer.sleep_until sleeps with time.sleep (~1 ms precise); each frame is due from the loop's own
        # start (due += every), so a late wake never shifts the ones after it.
        due = time.perf_counter()  # never time.monotonic: 15.6-ms steps on Windows before Python 3.13 (fine_timer)
        fine_timer.raise_this_thread()  # the controls above the video's decoder and the screen (owner 2026-12-16)
        while not stop.is_set():
            tick, copy = self._tick(), self._copy()
            if tick is None or copy is None:
                return  # the agent is gone
            try:
                sent_at = time.perf_counter()
                tick()
                self.ticks += 1
                del tick
                if fine_timer.sleep_until(sent_at + self._copy_s, stop):
                    break
                copy()
                del copy
            except Exception as error:  # noqa: BLE001 - one bad tick must not end the drone's controls
                control_log.warn("control-tick", "control loop: a tick failed (the loop goes on)", error)
            due += self._every_s
            now = time.perf_counter()
            if due < now - self._every_s:
                due = now  # fell far behind (the PC stood): no burst of old frames, the next one now
            fine_timer.sleep_until(due, stop)


class CameraAgent(QObject):
    changed = Signal()
    cameraTarget = Signal(object)  # the camera's own tracker, a line a tracked frame (parse_camera_target)
    # The station opened again while its agent steered a drone that is ARMED (owner 2026-12-11, «А»): the flight screen
    # of that camera is opened by itself (QML: connectDevice). Its id.
    resumeFlight = Signal(str)
    _done = Signal(str, object)

    _encoder_out = Signal(str, object)  # (path, waiter) from any thread: sent on the station's own thread
    arm_hold = None  # arm_block.ArmHold: set by the station («Заборона арму»)
    _reader = False  # (set per instance) another station of the group steers this camera
    _claim = None

    def __init__(
        self,
        devices,
        connections,
        shell_for,
        fc_link,
        controller_actions,
        telemetry,
        settings_path: Path | None = None,
        binary: Path = BINARY,
        run_async=True,
        socket_factory=None,
        random=os.urandom,
        vault=None,
        wall=time.time,
        mono=time.monotonic,
    ):
        super().__init__()
        self._devices, self._connections, self._shell_for = devices, connections, shell_for
        self._fc_link, self._actions, self._telemetry = fc_link, controller_actions, telemetry
        self._settings_path = settings_path
        self._binary = binary
        self._run_async = run_async
        self._socket_factory = socket_factory or self._udp
        self._random = random
        # Credential Manager: the running agent's key (and its device, port, when it was made), so a station that closed
        # or crashed in flight takes the controls back at its next start (owner 2026-12-10); deleted on the ground.
        self._vault = vault
        self._wall = wall
        # The same moment on the PC's monotonic clock (counts from its boot, never stepped): a resume takes the larger of
        # the two elapsed times, so a wall clock set back (time sync) never gives numbers the agent already saw (A9).
        self._mono = mono
        self._epoch = 0.0  # wall time the running session's key was made (a resumed session's counts start past it)
        self._epoch_mono = 0.0
        self._adopting_until = 0.0  # a resumed session not yet answered: given up after ADOPT_S
        self._adopt_parked = False  # … and it was parked at a quit on the ground (_park)
        self._adopt_tried = ""  # the camera a resume was tried for in this run (once) with Credential Manager's key
        self._adopt_read = ""  # … and with the key read from the camera itself (SESSION, over SSH)
        self._adopt_late = 0  # asks sent after ADOPT_S with no answer yet
        # The agent the image started at boot (S97uhagent, BOOT_CONF): the camera it was looked for with its boot key in
        # this run, the record being tried, the probe while the agent in use is silent, and whether it is the one in use.
        self._boot_tried = ""
        self._adopt_boot = None
        self._boot_probe = None
        self._boot_agent = False
        # Reopened in flight (owner 2026-12-11): the camera whose agent this station left steering. Its agent is taken
        # back on the home screen with the controls' bit on but NO frames sent («головне, щоб failsafe продовжився,
        # поки я не зайду в польотний екран»): the drone stays in its failsafe until that camera's flight screen is
        # shown, then the frames go again. Its arm state is read meanwhile (fc_link.peek): armed → resumeFlight.
        self._resume = ""
        self._hold_frames = False
        self._resume_told = False
        # The camera whose agent may still steer the drone (the station gave it the controls) and whose key is lost (not
        # in Credential Manager, not on the camera: an agent started by 2.1.15 or older): nobody can talk to it; it is
        # never killed while the drone may fly, and the pilot is told to restart the camera.
        self._orphan = ""
        self._foreign: dict[str, str] = {}  # camera -> the other station whose agent runs there (never stopped by us)
        self._secret = None  # RESUME_SECRET, read once
        self._station_name = socket.gethostname()
        # One pilot for the group's stations (owner 2026-12-11, «А»): who steers, the offers and the takeovers.
        self.reports = None  # station_reports.StationReports (set by the station): every change goes to «Звіти»
        self.pilot_name = None  # callable: the account's name, shown to the other stations beside the station's
        self._reader = False  # this station reads the agent's status only: another station is the pilot
        self._claim = None  # {"kind", "until"}: accepted / taking over, the agent has not named this station yet
        self._offer = None  # {"id", "station", "pilot", "until"}: this pilot offers the drone to that station
        self._offer_cancel_until = 0.0  # a cancelled offer is repeated until this time while the agent still lists it
        self._offer_sent_at = 0.0
        self._declined_until = 0.0  # the offer this station said «Ні» to is not asked again until it runs out
        self._reader_left = None  # (camera, when) this station stopped reading it: its agent fell silent (A5)
        self._match_hint = ""  # handoverHint: this radio vs the drone's channels while an offer / a takeover waits
        self._pilot_seen = None  # the pilot the agent named last (a change goes to «Звіти»)
        self._role_note = ""  # «Керування забрала станція Y» / «Керування передано станції X»
        self._joined_epoch = 0.0
        self._joined_mono = 0.0
        self._auto_next = 0.0
        self._held_off = False  # setEnabled(False) (no button any more: tests, a future «off»): no auto-on this run
        self._enabled = False  # the controls go through the agent
        self._live = False  # on through the status request (control=2), not by a restart
        self._installing_fs = self._running_fs = None  # the failsafe in the running agent's config
        self._session = False  # the agent runs on the camera with our key (status at least)
        self._started_at = 0.0
        self._next_try = 0.0
        self._feeds = []  # who takes the camera's health from the agent (attach)
        self._busy = False
        self._key = b""
        self._host = ""
        self._device = ""  # the camera the agent runs on: its address is followed, not another camera's
        self._seq = 0
        self._zone_seq = 0  # «Зона»'s targets (type 6): a sequence of their own
        self._sock = None
        self._notifier = None
        self._status: dict = {}
        self._status_at = 0.0
        # seq -> (asked at by time.perf_counter, frames sent by then, the path asked). Not time.monotonic: on Windows
        # (Python 3.11) it steps by 15.6 ms, the delay read 0 or 16 ms and the agent moved paths on that noise.
        self._pings: dict[int, tuple] = {}
        self._rtt_ms = None
        # The paths to the camera the agent answered on (or called the station from): host -> {"rtt": [ms...],
        # "at": last answer, "hello": last call}; owner 2026-12-11, «завжди відновлюватись»: whichever works, quickest.
        self._paths: dict[str, dict] = {}
        self._hello_seq = 0  # the agent's last call taken (its own count, from 1)
        self._probe_at = 0.0
        self._moved_at = 0.0  # the last move to a quicker path
        self._sent: list = []
        self._judge = rc_readback.TakesJudge()  # does the flight controller take them (its read-back, over time)
        self._sent_count = 0  # control frames sent this session
        self._counts: list = []  # (frames sent when asked, frames the camera had taken) per status answer
        self._fec_pct = 0  # spares for the video the station wants (VideoFec sets it)
        # The presets on the camera (video_presets): the camera it is meant for, its chosen number (None: nothing chosen,
        # the camera keeps what it has), the link's last second, the table and when it was last sent.
        self._video_device = ""
        self._video_want: dict | None = None
        self._video_report: dict = {}
        self._video_report_at = 0.0
        self._table: tuple[str, int] | None = None
        self._table_sent_at = 0.0
        self._message = ""
        self._failsafe = self._load()
        # The encoder bridge, one request at a time (GUI thread): the queue, the one sent ({"seq", "item"}; seq None
        # while a «busy» one waits to be sent again). An item = {"path", "key", "waits": [waiter...], "tries"}.
        self._enc_queue: list[dict] = []
        self._enc_flight: dict | None = None
        self._fc_conf = None  # the flight controller's port the running agent has in its config
        self._fc_wait_until = 0.0  # the port could not go in yet (young or busy camera): not tried before then
        self._fc_wait_why = ""  # why: young / busy / once (fc_link.parse_wait)
        self._fc_wait_uptime = None  # the camera's uptime (the agent's report) when the port had to wait
        self._fc_on = False  # fc_link wants the flight controller's data through the agent
        self._fc_sink = None  # where they go (fc_link's parsers), called in the FC thread
        self._fc_gen = 0  # a new fc_start or agent session: pieces of the old one are not mixed in
        self._fc_order = FcOrder()
        self._fc_queue: queue.Queue = queue.Queue()
        self._fc_thread = None
        self._fc_heard_at = 0.0  # the last piece of the flight controller's data
        self._encoder_out.connect(self._send_encoder)
        self._enc_timer = QTimer(self)  # no answer to the one sent
        self._enc_timer.setSingleShot(True)
        self._enc_timer.timeout.connect(self._enc_timeout)
        self._enc_retry = QTimer(self)  # a «busy» one is sent again
        self._enc_retry.setSingleShot(True)
        self._enc_retry.setInterval(ENCODER_BUSY_PAUSE_MS)
        self._enc_retry.timeout.connect(self._enc_resend)
        self._done.connect(self._finish)
        # The control frames go from their own thread (ControlLoop), never paced by the screen's thread: a 1-s screen
        # stall held them 983 ms (bench 2026-12-10). The lock keeps the numbers, the sent frames and the judge whole.
        self._ctl_lock = threading.Lock()
        self._armed_seen = None  # the flight controller's last «armed» the control thread could read
        self._switches_seen = None  # … and its ARM / mode switches (fc_switches)
        self._send_timer = ControlLoop(self._send_frame, self._send_copy, threaded=run_async)
        self._copy = None
        self._copy_timer = QTimer(self)
        self._copy_timer.setSingleShot(True)
        self._copy_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._copy_timer.setInterval(COPY_MS)
        self._copy_timer.timeout.connect(self._send_copy)
        self._status_timer = QTimer(self)
        self._status_timer.setInterval(STATUS_MS)
        self._status_timer.timeout.connect(self._ask_status)
        # The answers are read all the time, not only with the channels: status only (control off) never sends
        # them, so nothing read them and the station took a working agent for a silent one (real camera, 2.0.63).
        self._read_timer = QTimer(self)
        self._read_timer.setInterval(SEND_MS)
        self._read_timer.timeout.connect(self._read_answers)
        self._ensure_timer = QTimer(self)
        self._ensure_timer.setInterval(ENSURE_MS)
        self._ensure_timer.timeout.connect(self._ensure)
        self._seen_active = ""
        self._state_seen: dict = {}
        self._state_timer = QTimer(self)
        self._state_timer.setInterval(1000)
        self._state_timer.timeout.connect(self._state_look)
        # The camera ⚙ open on the home screen (no camera flown): its agent is started for that camera, so the window
        # shows the chip, CPU, uptime and bitrate (2.1.13: all «—», the agent ran only on the flown camera).
        self._watch = ""
        # The camera last flown (or this station's stored agent's camera at start): its agent stays on the home screen
        # too, so «▶ Політ» finds it answering (the picture and the flight controller at once) and the station can pause
        # its video meanwhile (owner, bench 2.1.32: 4.7 Mbit/s, CPU 53 %, 84–85 °C on the ground for nothing).
        self._home = ""
        self._pause_seen = None  # the agent's last «paused» report (the journal notes each change)
        self._idr_lock = threading.Lock()
        self._idr_ssh_busy = False
        self._idr_ssh_at = -1e9
        self._idr_ssh_left = SSH_IDR_TRIES
        self.idr_over_ssh = 0  # how many full frames were asked over SSH (tests, the flight log)
        self.idr_direct = 0  # how many were sent to the agent straight from the asking thread
        notify = getattr(devices, "changed", None)
        if notify is not None and hasattr(notify, "connect"):
            notify.connect(self._active_changed)

    def start(self):
        """The station runs: keep the agent on the connected camera (status only until the controls come on)."""
        if self._steering and not getattr(self._devices, "activeId", ""):
            self._resume = str(self._stored_session().get("device") or "")
        elif not getattr(self._devices, "activeId", ""):
            self._home = str(self._stored_session().get("device") or "")
        self._ensure_timer.start()
        self._state_timer.start()

    def _state_look(self):
        """«Керування пультом: …» follows the radio and the flight controller also while no agent answers (nothing else
        tells the screen then)."""
        self._resume_look()
        line = self.state_line()
        if line != self._state_seen:
            self._state_seen = line
            self.changed.emit()

    def _active_changed(self):
        """«Почати політ» (another active camera): its agent is started at once, not at the next 5-s look."""
        device = getattr(self._devices, "activeId", "") or ""
        if device == self._seen_active:
            return
        self._seen_active = device
        if device:
            self._home = device
            if self._session and device == self._device and not self._reader and self._sock is not None:
                self._ask_status()  # the video's pause ends now, not at the next status request (≤ 0.5 s)
        if device and self._hold_frames:
            if device == self._device:
                self._release_frames()
            else:
                self._hold_frames = False  # another camera flown: this one's agent follows the usual rules
                self._resume = ""
                self._peek("")
        if not device or not self._ensure_timer.isActive():
            return
        self._next_try = 0.0
        if self._session and device != self._device:
            self._ask_status()  # the old camera's agent is dropped first; _finish then starts the new one
            return
        QTimer.singleShot(0, self._ensure)

    def _wanted(self) -> str:
        """The camera the agent should run on: the flown one, else the one whose ⚙ is open on the home screen, else the
        one this station left steering (reopened in flight)."""
        return getattr(self._devices, "activeId", "") or self._watch or self._resume or self._home_known()

    def _note_pause(self, pause):
        """The journal (and the black box) note when the camera's video paused or came back."""
        paused = None if not pause else bool(pause.get("paused"))
        if paused is None or paused == self._pause_seen:
            return
        first = self._pause_seen is None
        self._pause_seen = paused
        if first and not paused:
            return
        camera_journal.note(
            self._host,
            "агент: відео камери на паузі (головний екран)" if paused else "агент: відео камери знову йде",
            "так",
        )

    def _home_known(self) -> str:
        """The home screen's camera (see _home) while it is still one of the station's cameras."""
        home = self._home
        items = getattr(self._devices, "items", None)
        if home and isinstance(items, list) and not any(isinstance(d, dict) and d.get("id") == home for d in items):
            return ""
        return home

    def _home_follow(self):
        """The home screen's camera follows the video that reaches this PC (bench 2.1.34, E3822A: a camera never flown
        with this station since its update had no home agent, so it streamed 4 Mbit/s on the home screen; owner rule
        «будь-який дрон»): with no flight, no camera ⚙ and no reopened flight, a camera of the station's whose video
        arrives now becomes the home camera when the one kept there is unknown or its video does not arrive. Its agent
        then starts status only (never the controls), pauses the video and writes the camera's boot config, so the
        next boot starts the agent by itself. The home camera stays while its video arrives (paused counts), so two
        cameras on at once never take the agent from each other in turns."""
        if getattr(self._devices, "activeId", "") or self._watch or self._resume or self._hold_frames or self._reader:
            return
        arrives = getattr(self._connections, "video_arrives", None)
        items = getattr(self._devices, "items", None)
        if not callable(arrives) or not isinstance(items, list):
            return

        def streams(device) -> bool:
            try:
                return bool(arrives(device))
            except Exception:  # noqa: BLE001 - not known: not streaming
                return False

        home = self._home_known()
        if home and streams(home):
            return
        for item in items:
            device = item.get("id") if isinstance(item, dict) else ""
            if device and device != home and streams(device) and self._has_agent(device):
                self._home = str(device)
                self._next_try = 0.0
                camera_journal.note(
                    self._host_of(device), "агент: відео камери на головному екрані — ставлю на паузу", "так"
                )
                return

    def pause_video(self) -> bool:
        """The camera's main video may pause now (status request bit 2): the home screen, no flight open, nothing that
        needs the picture (camera ⚙), never with the controls on, never maybe armed, never a reopened station that
        may be in flight. Owner 2026-12-16 («пауза відео на головному екрані»)."""
        if getattr(self._devices, "activeId", "") or self._watch or self._resume or self._hold_frames:
            return False
        if self._reader or self._enabled or not self._session or self._device != self._home_known():
            return False
        return (getattr(self._telemetry, "telemetry", None) or {}).get("armed") is not True

    def video_paused(self, device_id) -> bool:
        """This station paused that camera's video (its agent says so, freshly): the home screen's chips stay green."""
        pause = self._status.get("videoPause") or {}
        return bool(
            device_id
            and device_id == self._device
            and self._session
            and pause.get("paused")
            and time.monotonic() - self._status_at <= ANSWER_MAX_AGE * 2
        )

    def watched(self) -> str:
        """The camera whose ⚙ is open on the home screen ("" = none): its settings blocks ask it too."""
        return self._watch

    def holding(self) -> bool:
        """The controls are on but no frames go: reopened, the flight screen of that camera not shown yet."""
        return self._hold_frames and self._enabled

    def _release_frames(self):
        """That camera's flight screen is shown: the frames go again (the failsafe ends here)."""
        if not self._hold_frames:
            return
        self._hold_frames = False
        self._resume = ""
        self._peek("")
        if self._enabled and self._session:
            feed = getattr(self._actions, "setFeeding", None)
            if callable(feed):
                feed(True)
            self._send_timer.start()
            self._message = ""
            camera_journal.note(self._host, "агент: польотний екран відкрито, керування продовжено", "так")
        self.changed.emit()

    def _peek(self, device):
        peek = getattr(self._fc_link, "peek", None)
        if callable(peek):
            peek(device)

    def _resume_look(self):
        """Reopened, the agent taken back on the home screen: the drone KNOWN armed → that camera's flight screen opens
        by itself; known disarmed → the controls go off as at «Вийти» on the ground; unknown → home, failsafe goes on."""
        if not self._hold_frames or not self._resume or getattr(self._devices, "activeId", ""):
            return
        armed = (getattr(self._telemetry, "telemetry", None) or {}).get("armed")
        if armed is True and not self._resume_told and self._status:
            self._resume_told = True
            camera_journal.note(self._host, "агент: дрон заармлено — відкриваю польотний екран", "так")
            self.resumeFlight.emit(self._resume)
        elif armed is False:
            self._hold_frames = False
            self._resume = ""
            self._peek("")
            self._ask_status()  # no camera wanted now: the controls go off (on the known ground), the agent stays

    @Slot(str)
    def watchFor(self, device_id):
        """The camera ⚙ opened (its id) or closed (""): with no camera flown, the agent follows that camera. Closing
        leaves it running there (status only), as after «Вийти»."""
        device_id = str(device_id or "")
        if device_id == self._watch:
            return
        self._watch = device_id
        if not device_id or getattr(self._devices, "activeId", "") or not self._ensure_timer.isActive():
            return
        self._next_try = 0.0
        if self._session and device_id != self._device:
            self._ask_status()  # the other camera's agent is dropped first; _finish then starts this one
            return
        QTimer.singleShot(0, self._ensure)

    def attach(self, *feeds):
        """Objects with take_agent_report(report) get every fresh status (bitrate, temperature, load)."""
        self._feeds = [f for f in feeds if f is not None]

    # --- settings: the failsafe stays, control itself is off at every start ------------------
    def _load(self):
        data = read_json(self._settings_path, {})
        mode = data.get("failsafe") if data.get("failsafe") in STATION_FAILSAFES else "stop"
        self._hold_s = clean_hold(data.get("holdS"))
        # The station's agent had the controls when the station last stopped (a crash, or «Вийти» from the station in
        # the air): an agent left on the camera may be steering the drone, it is replaced only on the known ground.
        self._steering = data.get("steering") is True
        return mode

    def _save(self):
        if not self._settings_path:
            return
        import json

        self._settings_path.parent.mkdir(parents=True, exist_ok=True)
        self._settings_path.write_text(
            json.dumps(
                {
                    "failsafe": self._failsafe,
                    "holdS": self._hold_s,
                    "steering": self._steering,
                }
            ),
            encoding="utf-8",
        )

    # --- what QML shows ------------------------------------------------------------------
    @Property(bool, notify=changed)
    def enabled(self):
        return self._enabled

    @Property(bool, notify=changed)
    def busy(self):
        return self._busy

    def _has_agent(self, device=None) -> bool:
        """The station's own build to put there, or our firmware, which carries the agent already."""
        device = device or self._wanted()
        return self._binary.is_file() or (bool(device) and self._runs_ours(device))

    @Property(bool, notify=changed)
    def available(self):
        return self._has_agent()

    @Property(float, notify=changed)
    def holdSeconds(self):
        return self._hold_s

    @Property(float, constant=True)
    def holdDefault(self):
        return HOLD_DEFAULT_S

    @Property(float, constant=True)
    def holdMax(self):
        return HOLD_MAX_S

    @Property(float, constant=True)
    def holdMin(self):
        return HOLD_MIN_S

    def hold_ms(self) -> int:
        return int(round(self._hold_s * 1000))

    @Slot("QVariant", result=bool)
    def setHoldSeconds(self, value):
        """The pilot typed the hold time. Goes to the running agent with the next status request (≤0.5 s, in the air
        too: no restart); an agent that does not take it from there gets it at its next start on the ground."""
        try:
            typed = float(str(value).replace(",", "."))
        except (TypeError, ValueError):
            self._refuse(f"Час тримання — число секунд від {HOLD_MIN_S:g} до {HOLD_MAX_S:g}.".replace(".", ","))
            return False
        seconds = clean_hold(typed)
        changed = seconds != self._hold_s
        self._hold_s = seconds
        self._save()
        if self._session and not self._status.get("holdLive"):
            self._message = "Новий час тримання діятиме після перезапуску агента камери на землі."
        elif changed:
            self._message = ""
        if self._session and not self._busy:
            self._ask_status()  # at once, not at the next half second
        self.changed.emit()
        return seconds == round(typed, 1)

    @Slot()
    def resetHold(self):
        self.setHoldSeconds(HOLD_DEFAULT_S)

    @Property(str, notify=changed)
    def blockReason(self):
        """Why «Керування дроном через станцію» cannot be switched on now («Тести 2.1.3»: it stayed off without a
        word); "" = it can (or it is on)."""
        return self.block_reason()

    def block_reason(self) -> str:
        if self._enabled:
            return ""
        return self.auto_reason()

    @Property("QVariantMap", notify=changed)
    def state(self):
        """«Керування пультом: …» for «Пульт» and «Обладнання» → «Дрон» (owner 2026-12-10, no switch): {text, level}."""
        return self.state_line()

    def state_line(self) -> dict:
        if self._enabled:
            st = self._status
            if self._adopting_until:
                return {"text": "станція повернулась: продовжую керування…", "level": "warn"}
            if not st or time.monotonic() - self._status_at > ANSWER_MAX_AGE:
                return {"text": "камера не відповідає — працює failsafe", "level": "bad"}
            state = st.get("state")
            if state in ("hold", "failsafe"):
                return {
                    "text": "зв’язок зник — " + ("тримаю останні команди" if state == "hold" else "failsafe"),
                    "level": "bad",
                }
            if state == "idle":
                return {"text": "чекаю канали пульта", "level": "warn"}
            age = st.get("ageMs")
            parts = ["працює"]
            if isinstance(age, (int, float)):
                parts.append(f"{int(round(age))} мс")
            route = rc_route(self._running_link())
            if route:
                parts.append("через " + route)
            if self.takes is False:
                return {
                    "text": "польотник не бере канали — " + (self.fixHint or "перевірте приймач польотника"),
                    "level": "bad",
                }
            return {
                "text": " · ".join(parts),
                "level": "warn" if isinstance(age, (int, float)) and age >= 100 else "ok",
            }
        if self._busy:
            return {"text": "запускаю агента камери…", "level": "unknown"}
        reason = self.auto_reason()
        # Only what keeps the controls off for good is red; waiting, the radio as a joystick, the flight controller:
        # amber. Grey ("off") = simply not used, nothing wrong (owner 2026-12-11: no radio on this PC is no problem):
        # no radio here, the drone's own receiver in charge, another station flies it.
        if reason in NOT_USED or reason.startswith(NOT_USED_PREFIXES):
            return {"text": reason, "level": "off"}
        bad = reason.startswith("у цій збірці") or (reason != "" and reason == self.stuckText)
        return {"text": reason or "вмикаю…", "level": "bad" if bad else "warn"}

    @Property(str, notify=changed)
    def failsafe(self):
        return self._failsafe

    @Property(str, notify=changed)
    def message(self):
        return self._message

    @Property(str, notify=changed)
    def text(self):
        if not self._enabled:
            return "вимкнено"
        if self._busy:
            return "встановлюю на камеру…"
        st = self._status
        if not st or time.monotonic() - self._status_at > 3:
            return "камера не відповідає"
        state = {
            "active": "керування йде",
            "hold": "зв’язок зник: тримаю останні положення",
            "failsafe": "зв’язок зник: failsafe",
            "idle": "чекаю канали",
        }[st["state"]]
        parts = [state]
        route = rc_route(self._running_link())
        if route:
            parts.append("через " + route)
        if st.get("rcBad"):
            rc = rc_of(self._running_link()) or {}
            parts.append(
                f"⚠ порт {str(rc.get('port', '')).replace('/dev/', '')} не на швидкості {rc.get('baud', '')}: "
                "перезапустіть камеру"
            )
        if self._rtt_ms is not None:
            parts.append(f"затримка {self._rtt_ms} мс")
        takes = self.takes
        if takes is True:
            parts.append("польотник приймає канали ✓")
        elif takes is False:
            parts.append("⚠ польотник не бере канали")
        return " · ".join(parts)

    def foreign_for(self, device_id) -> str:
        """The other station of the group whose agent runs on this camera ("" = none): this one leaves it alone."""
        if self._reader and device_id and device_id == self._device:
            return self._pilot_text()
        return self._foreign.get(device_id, "") if device_id and not self._session else ""

    def stuck_for(self, device_id) -> bool:
        """The agent on this camera runs, may still steer the drone, and the station has no key to talk to it: no status,
        no flight controller data, no presets until the camera is restarted."""
        return bool(device_id) and not self._session and (device_id == self._orphan or device_id in self._foreign)

    @Property(str, notify=changed)
    def stuckText(self):
        """«Обладнання»: why nothing comes from the camera's agent, for the camera flown now ("" = nothing stuck)."""
        device = self._wanted()
        if self._reader:
            return ""  # another station flies it; this one reads its state (not stuck)
        other = self.foreign_for(device)
        if other:
            return foreign_text(other)
        return ORPHAN_TEXT if self.stuck_for(device) else ""

    @Property("QVariantMap", notify=changed)
    def report(self):
        """The camera's health from the agent: {} while the agent does not run or does not answer."""
        return self._report()

    def _report(self):
        st = self._status
        if not self._session or not st or time.monotonic() - self._status_at > ANSWER_MAX_AGE:
            return {}
        return {
            "tempC": st.get("tempC"),
            "load": st.get("load"),
            "cpuBusy": st.get("cpuBusy"),
            "uptimeS": st.get("uptimeS"),
            "metricsOk": st.get("metricsOk"),
            "sent": dict(st.get("sent") or {}),
            "control": st.get("control"),
            # The video eased for the chip's heat (0 none, 1 warm, 2 hot); None from agents without it.
            "heatLevel": (st.get("heat") or {}).get("level"),
        }

    def report_for(self, device_id) -> dict:
        """The agent's report only for the camera it runs on (the flight recorder): {} for any other."""
        return self._report() if device_id and device_id == self._device else {}

    def coming_for(self, device_id) -> bool:
        """The station keeps (or is putting) its agent on this camera: fc_link waits for it instead of an SSH reader
        on the camera's UART (2.1.5: the reader opened /dev/ttyS3 for 6 s at «Почати політ» while the agent started)."""
        return bool(device_id) and self._ensure_timer.isActive() and self._has_agent(device_id)

    def _video_for(self, mine, report, video) -> dict:
        """The video figures: the agent's own (what the encoder holds, the frames really given) over the setting."""
        video = dict(video or {})
        if report:
            agent_video = self._status.get("video") or {}
            for key in ("fps", "bitrateKbps"):
                if not video.get(key) and agent_video.get(key):
                    video[key] = agent_video[key]
            real = (self._status.get("fps") or {}).get("realFps")
            if real is not None:
                video["realFps"] = real
        return video

    @Slot(str, bool, "QVariantMap", result=str)
    def healthFor(self, device_id, online, video):
        """The camera ⚙ status line (owner «Б», 2026-12-08): link, chip temperature, CPU, uptime, bitrate + fps.
        The agent runs on the camera flown now: another camera's numbers are «—» (never another camera's)."""
        mine = bool(device_id) and device_id == self._device
        report = self._report() if mine else {}
        video = self._video_for(mine, report, video)
        return health_line(bool(online), report, video, self._health_reason(device_id, mine, report))

    @Slot(str, "QVariantMap", result="QVariantMap")
    def numbersFor(self, device_id, video):
        """The camera ⚙ numbers row (2.1.26): {tempC, cpu, uptimeText, heatLevel, fps} (None = unknown) and why there
        are none ({reason}); only for the camera the agent runs on, never another camera's."""
        mine = bool(device_id) and device_id == self._device
        report = self._report() if mine else {}
        video = self._video_for(mine, report, video)
        real = video.get("realFps")
        fps = round(real) if real is not None else video.get("fps")
        uptime = report.get("uptimeS")
        return {
            "tempC": report.get("tempC"),
            "cpu": report.get("cpuBusy"),
            "uptimeText": _uptime_text(uptime) if uptime else "",
            "heatLevel": report.get("heatLevel") or 0,
            "fps": fps or 0,
            "reason": "" if report else self._health_reason(device_id, mine, report),
        }

    def _health_reason(self, device_id, mine, report) -> str:
        """Why the ⚙ status line has no numbers, in a few words."""
        if report:
            return "камера ще не дала цифр"
        active = getattr(self._devices, "activeId", "") or ""
        if active and active != device_id:
            return "цифри — лише з камери, на якій зараз політ"
        if not self._has_agent(device_id):
            return "агента камери немає: оновіть прошивку Uhiles"
        just_started = self._status_at < self._started_at and time.monotonic() - self._started_at < SILENT_S
        if self._busy or not mine or not self._session or just_started:
            return "запускаю агента камери…"
        return "агент камери не відповідає"

    @Property(str, notify=changed)
    def agentText(self):
        """«Обладнання» → «Камера»: is our agent on the camera and answering."""
        if not self._has_agent():
            return ""
        report = self._report()
        if self._busy and not report:
            # Our firmware carries the agent: it is started there, not put on (2.0.62 showed «ставлю на камеру…»).
            if self._session:
                return "не відповідає · перезапускаю…"
            return "запускаю…" if self._runs_ours(self._wanted()) else "ставлю на камеру…"
        if self._reader:
            return f"працює · керує {self._pilot_text()}, ця станція лише читає стан" if report else "не відповідає"
        if self.foreign_for(self._wanted()):
            return f"працює для іншої станції («{self.foreign_for(self._wanted())}»): ця станція його не чіпає"
        if self.stuck_for(self._wanted()):
            return "не відповідає станції (лишився від станції до перезапуску) — перезапустіть камеру"
        if not self._session:
            return "ще не запущено"
        if not report:
            return "не відповідає"
        parts = ["працює"]
        if self._rtt_ms is not None:
            parts.append(f"відповідь {self._rtt_ms} мс")
        if not report.get("metricsOk"):
            parts.append("бітрейт камера не дає")
        return " · ".join(parts)

    @Property("QVariantMap", notify=changed)
    def link(self):
        """The control link as the camera sees it, for the OSD «Керування по IP» (P0.12 step 1): how long ago the
        camera got the last control frame, how many frames were lost on the way, and the agent's state."""
        if not self._enabled:
            return {"on": False}
        st = self._status
        answering = bool(st) and time.monotonic() - self._status_at <= ANSWER_MAX_AGE
        return {
            "on": True,
            "answering": answering,
            "state": st.get("state", "") if answering else "",
            "ageMs": st.get("ageMs") if answering else None,
            "lossPct": control_loss(self._counts) if answering else None,
            "rttMs": self._rtt_ms if answering else None,
        }

    @Property("QVariant", notify=changed)
    def takes(self):
        """Does the flight controller follow the channels (from its own RC read-back)."""
        if not self._enabled:
            return None
        return self._judge.verdict

    def _judge_read(self, now=None):
        """One look at the flight controller's read-back (twice a second, with the status request)."""
        if not self._enabled:
            return
        read = (getattr(self._telemetry, "telemetry", None) or {}).get("rcChannels")
        protocol = (rc_of(self._running_link()) or {}).get("protocol", "")
        with self._ctl_lock:
            before = self._judge.verdict
            after = self._judge.note_read(time.monotonic() if now is None else now, read, protocol)
        if after is not before:
            self.changed.emit()

    @Property(str, notify=changed)
    def fixHint(self):
        if self.takes is not False:
            return ""
        rc = rc_of(self._running_link()) or {}
        if rc.get("protocol") == "MAVLink":
            return "ArduPilot: перевірте SYSID_MYGCS = 255 і що RC_OVERRIDE_TIME не 0."
        if rc.get("protocol") == "CRSF":
            port = str(rc.get("port", "")).replace("/dev/", "")
            return (
                f"Польотник має брати приймач CRSF з того UART, що з’єднаний з {port} камери "
                "(Betaflight / INAV: «Receiver» → «Serial» · CRSF; «Ports» → «Serial Rx» на цьому UART)."
            )
        return "Betaflight / INAV: «Receiver» → «MSP RX input» (вкладка «Конфігурація»), зберегти й перезавантажити."

    # --- what the pilot does ----------------------------------------------------------------
    def _armed(self) -> bool:
        """Maybe armed: True unless the flight controller says it is disarmed (no telemetry = maybe)."""
        return (getattr(self._telemetry, "telemetry", None) or {}).get("armed") is not False

    def control_health(self) -> tuple[str, str]:
        """Is this station's radio steering the drone now (control_notice): ("off" | "waiting" | "ok" | "lost", why)."""
        if not self._enabled or self._hold_frames or self._adopting_until:
            return "off", ""
        if getattr(self._actions, "via", "") != "script":
            return "lost", "пульт не відповідає"
        st = self._status
        if not st or time.monotonic() - self._status_at > ANSWER_MAX_AGE:
            return "lost", "камера не відповідає"
        state = st.get("state")
        if state in ("hold", "failsafe"):
            return "lost", "зв’язок зник, " + ("дрон тримає останні команди" if state == "hold" else "failsafe")
        return ("ok" if state == "active" else "waiting"), ""

    def _refuse(self, text):
        self._message = text
        self.changed.emit()

    def auto_reason(self) -> str:
        """Why the controls do not come on by themselves now ("" = they may). Owner 2026-12-10: no switch; the first
        switch-on of an agent session only on the KNOWN ground."""
        if not self._has_agent():
            return "у цій збірці станції немає програми для камери"
        if self._reader:
            return f"керує {self._pilot_text()}"
        via = getattr(self._actions, "via", "")
        if via == "joystick":
            return "пульт як джойстик: керувати дроном можна лише через наш скрипт (усі канали)"
        if via != "script":
            return "пульт не підключено"
        try:
            link = self._fc_link._link() if hasattr(self._fc_link, "_link") else {}
        except Exception:  # noqa: BLE001 - no flight controller known
            link = {}
        if not rc_of(link):
            return "польотник не знайдено на порту камери"
        left = self._fc_wait_until - time.monotonic()
        if self._fc_wait_why:
            return "порт польотника ще не налаштовано: " + wait_text(self._fc_wait_why, left)
        if self.stuckText:
            return self.stuckText
        telemetry = getattr(self._telemetry, "telemetry", None) or {}
        receiver = own_receiver(telemetry)
        if receiver:
            return f"на польотнику свій приймач на зв’язку ({receiver}): керує він, станція не вмикається"
        armed = telemetry.get("armed")
        if armed is None:
            return "чекаю даних польотника: вмикаю, лише коли дрон точно на землі"
        if armed:
            return "чекаю, поки дрон на землі (роззброєний)"
        if self._arm_switch_on():
            return "опустіть тумблер ARM на пульті: з увімкненим ARM керування не вмикається"
        if not self._session:
            return "запускаю агента камери…"
        if not self._flown():
            # Owner 2026-12-17 («дрон армиться, коли користувач в головному меню»): the agent stays on the home screen
            # since 2.1.33 (#732), and the controls came on there by themselves; the radio's ARM then armed the drone.
            return "вмикається лише в польотному екрані"
        return ""

    def _flown(self) -> bool:
        """That camera's flight screen is open (the agent's camera is the active one): the only place the controls come
        on. The home screen (its kept agent, a camera ⚙) never steers a drone on the ground."""
        active = getattr(self._devices, "activeId", "") or ""
        return bool(active) and active == self._device

    def _arm_switch_on(self) -> bool:
        """The radio's ARM switch (the controller's own, fc_switches) is on now: switching the controls on would send it
        (audit 2.1.26 A6: Betaflight / ArduPilot usually refuse to arm then, other firmwares may not). Not known = False."""
        channels = self._channels_now()
        switches = (getattr(self._telemetry, "telemetry", None) or {}).get("fcSwitches")
        return bool(channels) and arm_block.arm_on(channels, switches) is True

    def _auto(self):
        """The controls on by themselves when nothing stands in the way (twice a second, with the status request)."""
        if self._enabled or self._busy or not self._session or self._adopting_until or self._reader or self._claim:
            return
        if not self._flown():
            return  # the home screen: never (auto_reason says why)
        if self._held_off or time.monotonic() < self._auto_next or self.auto_reason() != "":
            return
        self._auto_next = time.monotonic() + AUTO_RETRY_S  # a failed start is not tried again twice a second
        self.setEnabled(True)

    @Slot(bool)
    def setEnabled(self, on):
        on = bool(on)
        if on == self._enabled or self._busy:
            return
        if self._reader:
            self._refuse(f"Дроном керує {self._pilot_text()}: керування вмикається лише передачею від неї.")
            return
        self._held_off = not on
        if self._armed():
            known = (getattr(self._telemetry, "telemetry", None) or {}).get("armed") is True
            self._refuse(
                "Вмикати й вимикати керування можна лише на землі (дрон не заармлено)."
                if known
                else "Станція не знає, чи дрон заармлено (немає телеметрії польотника): перемикати не можна."
            )
            return
        if on and self._arm_switch_on():
            self._refuse("Опустіть тумблер ARM на пульті: з увімкненим ARM керування не вмикається.")
            return
        if not on:
            if self._live and self._session:
                self._control_off_live()  # the agent stays, its port stays open: only the bit goes off
                return
            # Off on the ground: the agent goes on with the status only (a fresh key, no flight-controller port).
            self._stop_sending()
            self._install(None, control=False, kill=True)
            return
        link = self._fc_link._link() if hasattr(self._fc_link, "_link") else {}
        if not self._has_agent():
            self._refuse("У цій збірці станції немає програми для камери.")
        elif getattr(self._actions, "via", "") != "script":
            self._refuse("Спершу пульт через наш скрипт (усі канали): «Інструкції» на головному екрані.")
        elif not rc_of(link):
            self._refuse(
                "Польотник має бути знайдений на порту камери (MSP, MAVLink або CRSF): «Обладнання» → «Порт польотника»."
            )
        elif (
            self._session
            and self._status.get("switchable")
            and fc_conf(link) == self._fc_conf
            and self._running_fs == self._failsafe
        ):
            # The agent runs with this port and control=2: switched on by the next status request, no restart.
            self._control_on(live=True)
            self._ask_status()
        else:
            self._install(link, control=True, kill=True)

    def _note_steering(self, on: bool):
        if on != self._steering:
            self._steering = on
            try:
                self._save()
            except OSError:
                pass

    def _may_replace(self) -> bool:
        """An agent on the camera that is not our session's may be stopped: the drone is known on the ground, or the
        station never gave that agent the controls (status only: it steers nothing; the image's FC scanner is no agent
        at all). Before, «maybe armed» (no telemetry, and with no agent none comes) left any agent there for ever."""
        return not self._armed() or not self._steering

    def _control_on(self, live=False):
        self._note_steering(True)
        self._enabled = True
        self._live = live
        with self._ctl_lock:
            self._judge.reset()  # a new route or a new switch-on: the verdict is earned again
        self._message = ""
        if self._hold_frames:
            self._message = "Дрон у failsafe: керування продовжиться, щойно відкриється польотний екран цієї камери."
            self.changed.emit()
            return
        feed = getattr(self._actions, "setFeeding", None)
        if callable(feed):
            feed(True)
        self._send_timer.start()
        self.changed.emit()

    def _control_off_live(self):
        feed = getattr(self._actions, "setFeeding", None)
        if callable(feed):
            feed(False)
        self._send_timer.stop()
        self._copy_timer.stop()
        self._copy = None
        self._enabled = False
        self._live = False
        self._note_steering(False)
        self._message = "Керування через станцію вимкнено."
        self._ask_status()  # the bit goes off at once
        self.changed.emit()

    @Slot(str)
    def setFailsafe(self, mode):
        if mode in STATION_FAILSAFES and mode != self._failsafe:
            self._failsafe = mode
            self._save()
            self._message = "Новий failsafe діятиме, коли знову ввімкнете керування." if self._enabled else ""
            self.changed.emit()

    # --- on the camera ------------------------------------------------------------------
    def _control_host(self, device=None):
        device = device or self._wanted()
        return self._connections.control_host(device) if device else ""

    def _host_of(self, device) -> str:
        try:
            return self._control_host(device) or self._host
        except Exception:  # noqa: BLE001 - no address now
            return self._host

    def _read_session(self, device, host):
        """No key in Credential Manager (or it went unanswered): the running agent's own session file is read from the
        camera (read-only, one SSH login), and the same agent is resumed with it; never restarted."""
        self._adopt_read = device
        self._busy = True
        self.changed.emit()

        def work():
            try:
                with self._shell_for(host) as shell:
                    code, out = shell.run(READ_SESSION)
                result = (device, host, out if code == 0 else "")
            except Exception:  # noqa: BLE001 - the camera does not answer now: the usual rules then
                result = (device, host, "")
            self._done.emit("session", result)

        self._run(work)

    def _run(self, work):
        if self._run_async:
            threading.Thread(target=work, name="camera-agent", daemon=True).start()
        else:
            work()

    def _ircut_pins(self, device):
        """The IR-cut filter's pins the station read from the camera (camera_inspect: uhircut); none = the agent asks
        the camera itself."""
        facts = getattr(self._connections, "factsFor", None)
        try:
            return list((facts(device) if callable(facts) else {}).get("ircutPins") or [])
        except Exception:  # noqa: BLE001 - no pins = no night mode on our firmware
            return []

    def _runs_ours(self, device) -> bool:
        # The station's connections remember our firmware while «Підготовка камери» prepares it again (its note
        # is gone for a while after «Оновити»): the agent our image carries is started then too.
        ours_for = getattr(self._connections, "oursFor", None)
        if callable(ours_for):
            try:
                return bool(ours_for(device))
            except Exception:  # noqa: BLE001 - fall back to the device's own note
                pass
        item = next((x for x in getattr(self._devices, "items", []) if x.get("id") == device), {})
        return bool(((item.get("openipcIdentity") or {}).get("prepared") or {}).get("ours"))

    def _running_link(self):
        """Where the running agent sends the channels (its config), else where the station would send them."""
        return self._fc_conf if self._session and self._fc_conf else self._fc_link_now()

    def _fc_link_now(self):
        """The flight controller's port fc_link uses for the connected camera (found or set by hand), or None."""
        get = getattr(self._fc_link, "_link", None)
        device = self._wanted()
        try:
            if callable(get) and device and not getattr(self._devices, "activeId", ""):
                # The home screen's camera (not flown now): its own find, so the agent started there already has the
                # flight controller's port and «▶ Політ» need not start it again (bench 2.1.32: FC data at 9.8 s).
                try:
                    return fc_conf(get(device))
                except TypeError:  # an fc_link without the per-camera look (tests)
                    pass
            return fc_conf(get() if callable(get) else None)
        except Exception:  # noqa: BLE001 - no flight controller known
            return None

    def _install(self, link, control, kill):
        """Puts the agent (if it differs) and a fresh config on the camera and starts it. kill=False: an agent
        already running there is left alone (it may be flying the drone) and nothing is changed. link: the flight
        controller's port (status only too: its data are read through the agent on fc_link's request)."""
        link = fc_conf(link) or self._fc_link_now()
        device = self._wanted()
        host = self._control_host(device)
        if not host:
            self._refuse("Камера не підключена.")
            return
        self._device = device
        key = self._random(16)
        self._installing_fs = self._failsafe
        conf = config_text(
            link,
            key,
            self._failsafe,
            [],
            control=control,
            ours=self._runs_ours(device),
            ircut_pins=self._ircut_pins(device),
            switchable=True,
            hold_ms=self.hold_ms(),
            owner_id=self._me(),
            name=self._slot_name(),
        )
        session = session_text(conf, key, self._resume_secret(), self._station_name)
        boot = self._boot_for(device, link)
        # Our firmware carries the agent in /usr/bin: a station without its own build starts that one.
        binary = self._binary.read_bytes() if self._binary.is_file() else None
        self._busy = True
        if control or kill:
            self._message = ""
        self.changed.emit()

        def work():
            reached = False
            try:
                with self._shell_for(host) as shell:
                    reached = True
                    if not kill:
                        # An agent that may steer, never the image's FC scanner nor its status-only boot start.
                        _code, pids = shell.run(STEERING_PIDS)
                        if str(pids or "").strip():
                            self._done.emit("start", ("running", control))
                            return
                    start = START
                    if binary is not None:
                        want = hashlib.md5(binary).hexdigest()
                        _code, out = shell.run(AGENT_LOOK)
                        step = agent_step(out, want)
                        if step != "keep":
                            shell.run(f"{KILL_AGENTS}; true")  # the scanner runs on: put = a new file moved in
                        if step == "drop":
                            _code, out = shell.run(DROP_OVERLAY_AGENT)
                            # still the removed copy (the scanner holds it): the image's own one from /rom this boot
                            step, start = ("keep", START) if str(out).strip() == want else ("keep", ROM_START)
                        if step == "put":
                            shell.put(AGENT, binary, 0o755)
                    shell.put(CONF, conf.encode(), 0o600)
                    shell.put(SESSION, session.encode(), 0o600)
                    code, out = shell.run(start_command(link, start))
                    if boot is not None and code == 0:
                        self._boot_put(shell, device, *boot)
                waited = fc_link_mod.parse_wait(out) if link else None
                if waited:  # started without the flight controller's port (and so without the controls)
                    result = (
                        "start",
                        (host, key, None, waited[1], control, waited[0], False) if code == 0 else ("failed", control),
                    )
                else:
                    result = ("start", (host, key, link, control) if code == 0 else ("failed", control))
            except Exception:
                # Not reached at all (the camera still restarting): tried again soon, not in RETRY_FAILED_S.
                result = ("start", ("failed" if reached else "unreachable", control))
            camera_journal.note(
                host,
                "агент: запуск ("
                + ("керування по IP" if control else "лише стан")
                + (", заміна" if kill else "")
                + ")",
                "працює" if result[1][0] == host else "не вдалося",
            )
            self._done.emit(*result)

        self._run(work)

    @Slot()
    def ensureNow(self):
        """«Обладнання»'s auto-fix (hardware_autofix): the agent stopped answering, look at it now rather than at the next
        timer tick. The same safe rules as the timer: an agent that may be steering the drone is never killed."""
        self._ensure()

    def _ensure(self):
        """Every few seconds, on the ground and in flight: the connected camera has our agent answering; start it (status
        only) if not."""
        if self._busy:
            return
        self._home_follow()
        device = self._wanted()
        if self._reader:
            # Another station flies this camera: never installed over, never stopped. A silent agent (the camera
            # restarted, or this station's key was not taken) ends the reading; the camera's session is read again.
            if device != self._device or time.monotonic() - max(self._status_at, self._started_at) >= SILENT_S:
                if device == self._device:
                    # audit 2.1.26 A5: the camera may have restarted in flight. The pilot station puts its agent back
                    # with the controls; this one must not get there first (it would be the pilot of an agent with
                    # the controls off, and the real pilot locked out until landing).
                    self._reader_left = (device, time.monotonic())
                self._end_reader()
            return
        if not device or time.monotonic() < self._next_try:
            return
        if self._enabled:
            # The controls are on and the agent went silent (the camera rebooted in flight: nothing runs there now).
            # Started again with the controls the pilot turned on; an agent still running there is never touched
            # (kill=False: it may be steering the drone and only the link is down).
            heard = max(self._status_at, self._started_at)
            if self._session and device == self._device and time.monotonic() - heard >= SILENT_S:
                self._install(None, control=True, kill=False)
                return
            link = self._fc_link_now()
            if (
                self._session
                and device == self._device
                and link
                and rc_of(link) != rc_of(self._fc_conf)
                and (getattr(self._telemetry, "telemetry", None) or {}).get("armed") is False
                and self._fc_may_retry()
            ):
                # The camera's scan named the flight controller's receiver input after the controls went on (2.1.9 on
                # the owner's drone: they went over MSP to a Betaflight that takes CRSF): the agent is started again
                # with it, the controls on. Only on the known ground; in the air the channels stay where they go.
                self._install(link, control=True, kill=True)
            return
        if not self._has_agent(device):
            return  # no build to put there, and only our firmware has the agent already
        if self._session and device == self._device:
            heard = max(self._status_at, self._started_at)
            if time.monotonic() - heard < SILENT_S:
                link = self._fc_link_now()
                old = (
                    self._status.get("encoderBridge")
                    and not (self._status.get("video") or {}).get("presets")
                    and self._binary.is_file()
                )
                if old and not self._armed():
                    # An older agent (no presets on the camera, owner «3 А»): our own build replaces it on the ground.
                    self._install(link, control=False, kill=True)
                    return
                armed = (getattr(self._telemetry, "telemetry", None) or {}).get("armed")
                unknown_idle = armed is None and not self._steering
                # The boot agent has only the data port: compared without the channels' own one.
                want = data_part(link) if self._boot_agent else link
                if link and want != self._fc_conf and (not self._armed() or unknown_idle) and self._fc_may_retry():
                    # The flight controller was found (or set by hand) after the agent started: its port goes into a
                    # fresh config, so its data come through the agent. On the known ground, or with the arm state
                    # unknown when this agent never had the controls (status only: it steers nothing). CI chaos
                    # 2026-12-11: «only on the known ground» was a dead end — with the camera's own scan the arm
                    # state comes only through the agent that has the port. Known armed: left as it is.
                    self._install(link, control=False, kill=True)
                return
            if self._status_at < self._started_at and time.monotonic() - self._started_at < SILENT_S + RETRY_FAILED_S:
                return  # started and never answered: restarting it every 20 s only loads the camera
        try:
            host = self._control_host(device)
        except Exception:  # noqa: BLE001 - no address yet
            return
        if not host:
            return
        if not self._session:
            # The station's agent may still steer the drone (the station closed or crashed with the controls on): the
            # same agent is resumed with its key — from Credential Manager at once, else read from the camera. The
            # camera's session file is read before ANY agent there is replaced: one owned by another station of the
            # group is never stopped by this one (it may be flying the drone).
            if (self._steering or self._parked(device)) and self._adopt_tried != device and self._adopt(device, host):
                return
            if not self._steering and self._boot_tried != device:
                # The image started its agent at boot with this station's boot key: taken at once, with no SSH.
                record = self._boot_record(device)
                if record:
                    self._boot_tried = device
                    self._adopt_boot = record
                    self._adopt(
                        device,
                        host,
                        {
                            "device": device,
                            "key": record["key"],
                            "control": "0",
                            "epoch": record["made"],
                            "parked": True,
                        },
                    )
                    return
            if self._adopt_read != device:
                self._read_session(device, host)
                return
        if self._yield_to_pilot(device):
            return
        # An agent left running may be flying the drone: replaced only when the drone is known on the ground, or when
        # the station never gave it the controls.
        self._install(None, control=False, kill=self._may_replace())

    def _yield_to_pilot(self, device) -> bool:
        """This station only read the camera and its agent fell silent (audit 2.1.26 A5): no agent is put there by this
        one for READER_YIELD_S unless the drone is known disarmed — the pilot station's own start (with the controls)
        comes first, and this one then joins it as a reader again."""
        left = self._reader_left
        if not left or left[0] != device:
            return False
        if (getattr(self._telemetry, "telemetry", None) or {}).get("armed") is False:
            self._reader_left = None
            return False
        if time.monotonic() - left[1] >= READER_YIELD_S:
            self._reader_left = None
            return False
        self._adopt_read = ""  # the camera's session file is read again: the pilot's new agent is joined
        self._next_try = time.monotonic() + READER_LOOK_S
        return True

    def _run_on_camera(self, lines, kind):
        host = self._control_host(self._device) or self._host
        self._busy = True
        self.changed.emit()

        def work():
            try:
                with self._shell_for(host) as shell:
                    for line in lines:
                        shell.run(line)
                ok = True
            except Exception:
                ok = False
            self._done.emit(kind, ok)

        self._run(work)

    def _finish(self, kind, result):
        self._busy = False
        if kind == "start":
            status, control = result[0], result[-1]
            if status == "running":
                self._next_try = time.monotonic() + RETRY_RUNNING_S  # someone else's agent: left alone
                if self._steering and self._adopt_read == self._device and self._orphan != self._device:
                    self._orphan = self._device
                    camera_journal.note(
                        self._host_of(self._device), "агент: ключа сесії немає, станція не може з ним говорити", "ні"
                    )
                    self._message = (
                        "Агент камери не відповідає станції: перезапустіть камеру (вимкніть і ввімкніть живлення)."
                    )
            elif status in ("failed", "unreachable"):
                # «unreachable» = no login at all (the camera restarts: ⚙, an update). Bench 2.1.33: it waited 60 s too,
                # so a flight begun right after the restart had no agent (no full frame on request, first picture at
                # 4–5 s, the preset not applied): now tried again in a few seconds until the camera answers.
                wait = RETRY_UNREACHABLE_S if status == "unreachable" else RETRY_FAILED_S
                if status == "unreachable":
                    self._boot_tried = ""  # still booting: its own agent is looked for with the boot key again
                self._next_try = time.monotonic() + wait
                if control:
                    self._message = "Не вдалося встановити програму на камеру."
            else:
                self._host, self._key, self._fc_conf = result[0], result[1], result[2]
                if len(result) == 7:  # the port had to wait: in again once the camera has settled
                    wait_s, asked, why = result[3], result[4], result[5]
                    self._fc_wait_until = time.monotonic() + wait_s
                    self._fc_wait_why = why
                    self._fc_wait_uptime = (self._report() or {}).get("uptimeS")
                    if asked:
                        self._message = "Керування не ввімкнулось: " + wait_text(why, wait_s)
                else:
                    self._fc_wait_until = 0.0
                    self._fc_wait_why = ""
                self._fc_restart()
                self._session = True
                self._boot_agent = False
                self._boot_probe = None
                self._reader = False
                self._pilot_seen = self._claim = self._offer = None
                self._started_at = time.monotonic()
                self._next_try = 0.0
                with self._ctl_lock:
                    self._seq = 0
                    self._sent_count = 0
                self._zone_seq = 0
                self._status = {}
                self._counts = []
                self._open_socket()
                self._status_timer.start()
                self._read_timer.start()
                self._live = False
                self._running_fs = self._installing_fs
                self._epoch = self._wall()
                self._epoch_mono = self._mono()
                self._store_session()
                self._orphan = ""
                self._adopt_read = ""  # a later loss of this session reads the camera's session file again
                self._foreign.pop(self._device, None)
                if control:
                    self._control_on()
                else:
                    self._note_steering(
                        False
                    )  # the agent that may have steered is gone (replaced, or the camera restarted)

        elif kind == "session":
            device, host, out = result
            record = session_record(out, self._wall(), self._resume_secret(create=False))
            if self._session or device != self._wanted():
                pass
            elif record and record.get("key"):
                self._foreign.pop(device, None)
                record["device"] = device
                if not self._steering:
                    record["control"] = "0"  # this station never gave it the controls: status only
                self._adopt(device, host, record)
                return
            elif record and not record["mine"] and record["control"] != "0":
                # Another station's agent, maybe steering the drone: left alone, looked at again later (it may stop).
                if self._foreign.get(device) != record["ownerName"]:
                    camera_journal.note(host, f"агент: керує інша станція («{record['ownerName']}»), не чіпаю", "так")
                self._foreign[device] = record["ownerName"]
                self._adopt_read = ""
                self._next_try = time.monotonic() + RETRY_RUNNING_S
                self._join(device, host, record)  # its state read-only, with a key of this station's own
            else:
                self._foreign.pop(device, None)
                self._next_try = 0.0  # no key there: the usual rules (an agent that may steer the drone stays)
                self._ensure()
        elif kind == "join":
            device, host, key, record = result
            if key and not self._session and device == self._wanted():
                self._start_reader(device, host, key, record)
        elif kind == "owner":
            pass
        elif kind == "stop":
            self._message = "Керування через станцію вимкнено."
        if kind in ("stop", "drop") and self._ensure_timer.isActive():
            QTimer.singleShot(0, self._ensure)  # another camera may be waiting for its agent
        self.changed.emit()

    # --- the channels, 50 times a second ------------------------------------------------
    @staticmethod
    def _udp(host):
        family = socket.AF_INET6 if ":" in host else socket.AF_INET
        sock = socket.socket(family, socket.SOCK_DGRAM)
        sock.setblocking(False)
        try:  # the agent calls the station back on this port (hello): the same after the station starts again
            sock.bind(("::" if family == socket.AF_INET6 else "0.0.0.0", STATION_PORT))
        except OSError:
            pass  # busy: any free port, as before (the camera then finds the station only by its requests)
        try:  # the flight controller's data wait here while the GUI thread is busy
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1 << 20)
        except OSError:
            pass
        mark_first(sock, family)
        return sock

    def _open_socket(self):
        self._close_socket()
        try:
            self._sock = self._socket_factory(self._host)
        except OSError:
            self._sock = None
        # The answers are read the moment they arrive («Тести 2.1.18», owner's drone: read only on the 20-ms timer,
        # ≈16–31 ms on Windows, the bar said 12 / 15 / 21 ms for minutes while the camera answered a ping in 1 ms).
        # The timer stays as the fallback.
        fileno = getattr(self._sock, "fileno", None)
        if callable(fileno):
            try:
                notifier = QSocketNotifier(fileno(), QSocketNotifier.Type.Read, self)
                notifier.activated.connect(self._data_here)
                self._notifier = notifier
            except (OSError, TypeError, ValueError):
                self._notifier = None
        # Code audit 2.1.26 (D3): with the notifier the timer is only a safety net (a missed wake): it no longer wakes
        # the screen's thread 50 times a second for an empty read.
        self._read_timer.setInterval(READ_FALLBACK_MS if getattr(self, "_notifier", None) is not None else SEND_MS)

    def _data_here(self, *_):
        self._read_answers()

    def _close_socket(self):
        notifier, self._notifier = getattr(self, "_notifier", None), None
        if notifier is not None:
            notifier.setEnabled(False)
            notifier.deleteLater()
        if self._sock is not None:
            try:
                self._sock.close()
            except OSError:
                pass
        self._sock = None

    def _stop_sending(self):
        """The controls stop; the session (key, socket, status) ends too: a new one is started after this."""
        feed = getattr(self._actions, "setFeeding", None)
        if callable(feed) and self._enabled:
            feed(False)
        self._send_timer.stop()
        self._copy_timer.stop()
        self._copy = None
        self._status_timer.stop()
        self._read_timer.stop()
        self._close_socket()
        if self._enabled:
            self._note_steering(False)
        self._enabled = False
        self._live = False
        self._hold_frames = False
        self._session = False
        self._key = b""
        self._paths = {}
        self._hello_seq = 0
        with self._ctl_lock:
            self._sent = []
            self._judge.reset()
            self._sent_count = 0
        self._counts = []
        self._status = {}
        self._rtt_ms = None

    def _next_seq(self) -> int:
        """The next number for anything sent to the agent (any thread: the control thread numbers frames too)."""
        with self._ctl_lock:
            self._seq += 1
            return self._seq

    def _send(self):
        """One control frame now (tests; the control thread calls _send_frame itself)."""
        self._read_answers()
        self._send_frame()
        if not self._run_async and self._copy is not None:
            self._copy_timer.start()

    def _channels_now(self):
        """The radio's channels for the drone and how old they are, read without the screen's thread when the
        radio gives them so (controller_actions.liveChannels); None = nothing to send."""
        live = getattr(self._actions, "liveChannels", None)
        if callable(live):
            got = live()
            if got is None:
                return None
            channels, age = got
        else:
            if getattr(self._actions, "via", "") != "script":
                return None
            age = getattr(self._actions, "channelsAge", None)
            age = age() if callable(age) else None
            channels = list(getattr(self._actions, "channels", []) or [])
        if age is None or age > CHANNELS_MAX_AGE:
            return None  # old channels are never sent: the agent's failsafe takes over
        return list(channels)[:CHANNELS] or None

    def _armed_for_hold(self):
        """The flight controller's «armed» and its switches (fc_switches) for «Заборона арму» (control thread): the
        last readable values; switches None = not known now (the hold keeps the last ones it was given)."""
        try:
            telemetry = getattr(self._telemetry, "telemetry", None) or {}
            self._armed_seen = telemetry.get("armed")
            self._switches_seen = telemetry.get("fcSwitches")
        except Exception:  # noqa: BLE001 - read while the screen changed it: the last values stand
            pass
        return self._armed_seen, self._switches_seen

    def _send_frame(self):
        """The radio's channels as they are; nothing is sent without them (the agent's failsafe then). Runs in the
        control thread (ControlLoop): it never waits for the screen."""
        sock, host, key = self._sock, self._host, self._key
        if sock is None or self._hold_frames or (self._reader and not self._claim):
            # reopened: no frame before that camera's flight screen is shown (the drone's failsafe goes on); another
            # station steers: none of this one's channels go out
            return
        if not self._frames_allowed():
            return
        channels = self._channels_now()
        if channels is None:
            return
        hold = self.arm_hold
        if hold is not None:
            # «Заборона арму» (arm_block): a critical problem keeps the controller's ARM switch off while the drone is
            # known disarmed (and on while a hold goes on with the arm state turned unknown).
            armed, switches = self._armed_for_hold()
            channels = hold.apply(channels, armed, switches)
        sent = [int(round(v)) for v in channels]
        with self._ctl_lock:
            self._seq += 1
            seq = self._seq
            self._sent = sent
            self._judge.note_sent(time.monotonic(), sent)
        frame = build_frame(seq, sent, key)
        try:
            sock.sendto(frame, (host, UDP_PORT))
            with self._ctl_lock:
                self._sent_count += 1
        except (OSError, ValueError) as error:
            control_log.warn("control-send", "control frame not sent", error)
        self._copy = (sock, host, frame)

    def _frames_allowed(self) -> bool:
        """Control frames go only from that camera's flight screen, or from the home screen while the drone is KNOWN
        armed (left in flight: never handed to its failsafe by a click). Owner 2026-12-17: the radio's ARM armed the
        drone from the home screen. Any flight controller, any ARM channel: nothing at all is sent, not one channel
        lowered. Control thread: reads what the screen set (the last arm state it could read)."""
        if self._flown():
            return True
        armed, _ = self._armed_for_hold()
        return armed is True

    def _send_copy(self):
        """The same frame again (same number and tag): the agent takes whichever comes first."""
        pending, self._copy = self._copy, None
        if pending is None:
            return
        sock, host, frame = pending
        if sock is None or sock is not self._sock or host != self._host:
            return  # the session or the address changed meanwhile
        try:
            sock.sendto(frame, (host, UDP_PORT))
        except (OSError, ValueError) as error:
            control_log.warn("control-copy", "control frame's copy not sent", error)

    def _retarget(self):
        """The camera's address may change in flight (another route): the same key and count go there."""
        try:
            host = self._control_host(self._device)
        except Exception:  # noqa: BLE001 - keep the old address
            return
        if host and host != self._host:
            self._host = host
            self._open_socket()

    def _ask_status(self):
        active = self._wanted()
        if self._reader and active != self._device:
            self._end_reader()  # another station's agent: never stopped by this one
            return
        if self._session and not self._busy and active != self._device:
            if not active and not self._enabled:
                # «Вийти» (home screen, no camera picked): the status-only agent STAYS on the camera and keeps
                # answering (2.1.5 on the owner's drone: it was killed at every «Вийти», so every «Почати політ»
                # started it again and fc_link meanwhile logged in to open the FC's UART, the open that hangs the
                # SSC30KQ under Betaflight's stream ~1 in 10; every agent start opens that port again too).
                pass
            elif not active and self._live and not self._armed():
                self._control_off_live()  # the controls off by the status request's bit; the agent stays
                return
            # The pilot picked another camera (or left this one with control on): its agent stops, with control on
            # only on the ground. Maybe in the air control stays, so the drone is not handed to its failsafe by a click.
            elif not self._enabled or not self._armed():
                kind = "stop" if self._enabled else "drop"
                self._stop_sending()
                self._run_on_camera([STOP], kind)
                return
        elif self._session and not self._busy and self._enabled and not self._hold_frames and not self._flown():
            # The home screen with the controls on: «Вийти» from the flight screen (the agent is kept for the home
            # screen since 2.1.33, so the camera is still the wanted one) or a camera ⚙ left them on. Known on the
            # ground: off, as «Вийти» did before 2.1.33. Maybe in the air: they stay, but _send_frame sends nothing
            # unless the drone is KNOWN armed (owner 2026-12-17: no ARM-capable frames from the home screen).
            if not self._armed():
                if self._live:
                    self._control_off_live()
                else:
                    self._stop_sending()
                    self._install(None, control=False, kill=True)
                camera_journal.note(self._host, "агент: головний екран — керування вимкнено (дрон на землі)", "так")
                return
        self._retarget()
        if self._sock is None:
            return
        self._judge_read()
        self._choose_path()
        video = self._video_request()
        # The other paths first (a quicker one's answer comes before the one in use: never a later number that makes
        # the request in use «old» on the agent).
        self._probe_paths(video)
        seq = self._next_seq()
        self._pings[seq] = (time.perf_counter(), self._sent_count, self._host)
        if self._reader:  # the agent takes only a reader's wish for the flight controller's data (it sees the flight)
            request = build_status_request(seq, 0, self._key, fc_data=self._fc_on, control=self._enabled and self._live)
        else:
            request = build_status_request(
                seq,
                self._fec_pct,
                self._key,
                fc_data=self._fc_on,
                control=self._enabled and self._live,
                video=video,
                hold_ms=self.hold_ms(),
                follow_port=self._follow_port(self._host),
                pause_video=self.pause_video(),
            )
        try:
            self._sock.sendto(request, (self._host, UDP_PORT))
        except OSError:
            pass
        self._boot_probe = self._boot_probe_key()
        if self._boot_probe:
            # The camera may have restarted: its own boot agent is asked too (numbers from the boot key's own clock).
            key, record = self._boot_probe
            probe = build_status_request(
                boot_seq(float(record["made"]), self._wall()),
                self._fec_pct,
                key,
                fc_data=self._fc_on,
                video=video,
                hold_ms=self.hold_ms(),
                pause_video=self.pause_video(),
            )
            try:
                self._sock.sendto(probe, (self._host, UDP_PORT))
            except OSError:
                pass
        self._offer_look()
        if self._adopting_until and time.monotonic() > self._adopting_until:
            # A GUI stall right after the station's start must not end it: answers waiting in the socket are read, and
            # it is given up only when a few more asks went unanswered.
            self._read_answers()
            self._adopt_late += 1
            if self._adopting_until and self._adopt_late > (0 if self._adopt_parked else ADOPT_LATE_ASKS):
                self._adopt_failed()
        self._auto()
        self.changed.emit()

    def _recv(self):
        """(data, the address it came from) or None; a test socket without recvfrom = the path in use."""
        recvfrom = getattr(self._sock, "recvfrom", None)
        if not callable(recvfrom):
            return self._sock.recv(2048), self._host
        data, source = recvfrom(2048)
        host = str(source[0] if isinstance(source, tuple) else source or "")
        if host.startswith("::ffff:"):
            host = host[7:]
        return data, host.split("%", 1)[0] or self._host

    def _read_answers(self):
        while self._sock is not None:
            try:
                data, source = self._recv()
            except (BlockingIOError, OSError):
                break
            hello = parse_hello(data, self._key)
            if hello is not None:
                self._heard_hello(source, hello)
                continue
            piece = parse_fc_data(data, self._key)
            if piece is not None:
                self._fc_take(*piece)
                continue
            target = parse_camera_target(data, self._key)
            if target is not None:
                self.cameraTarget.emit(target)
                continue
            answer = parse_encoder_answer(data, self._key)
            if answer is not None:
                self._enc_answer(answer)
                continue
            status = parse_status(data, self._key)
            if status is None:
                probe = self._boot_probe
                status = parse_status(data, probe[0]) if probe else None
                if status is None:
                    continue
                self._take_boot_agent(*probe, status)
            asked = self._pings.pop(status["seq"], None)
            if asked is not None:
                at, sent, path = asked
                rtt = round((time.perf_counter() - at) * 1000)  # perf_counter: monotonic steps 15.6 ms on Windows
                self._path_answered(path or source, rtt)
                if path and path != self._host:
                    continue  # a probe of another path: its delay only (the one in use gives the status)
                self._rtt_ms = rtt
                if self._counts and status["frames"] < self._counts[-1][1]:
                    self._counts = []  # the agent started again: its count began from zero
                self._counts = (self._counts + [(sent, status["frames"])])[-LOSS_WINDOW:]
            self._status = status
            self._status_at = time.monotonic()
            self._note_pause(status.get("videoPause"))
            self._role_from(status)
            self._match_look()
            if self._adopting_until and not self._reader and self._adopt_boot is not None:
                record, self._adopt_boot = self._adopt_boot, None
                self._adopting_until = 0.0
                self._adopt_parked = False
                self._adopt_read = ""
                self._boot_agent = True
                self._fc_conf = record.get("fc") if (status.get("fc") or {}).get("configured") else None
                self._store_session()
                camera_journal.note(self._host, "агент: агент, запущений камерою, відповів (без входу по SSH)", "так")
            if self._adopting_until and not self._reader:
                self._adopting_until = 0.0  # the agent left steering answered with our stored key: going on
                parked, self._adopt_parked = self._adopt_parked, False  # taken back: stored below, no longer parked
                self._orphan = ""
                self._adopt_read = ""
                self._store_session()  # a key read from the camera is kept too, for the next start
                camera_journal.note(
                    self._host,
                    "агент: станція знову з агентом (без нового запуску)"
                    if parked
                    else "агент: станція повернулась, керування продовжено",
                    "так",
                )
            self._idr_ssh_left = SSH_IDR_TRIES  # the agent answers: a later silence may ask over SSH again
            if status.get("uptimeS"):
                camera_pace.note_uptime(self._host, status["uptimeS"])  # a young camera's SSH work is spaced
            self._send_table()
            camera_journal.heard(
                self._host,
                agent=True,
                device=self._device,
                state={
                    **{k: status.get(k) for k in ("tempC", "cpuBusy", "uptimeS", "control", "state", "failsafe")},
                    "sent": dict(status.get("sent") or {}),
                    "rttMs": self._rtt_ms,
                },
            )
            report = self._report()
            for feed in self._feeds:
                try:
                    feed.take_agent_report(report)
                except Exception:  # noqa: BLE001 - one reader's error never stops the status
                    pass
        cutoff = time.perf_counter() - 10
        self._pings = {k: v for k, v in self._pings.items() if v[0] > cutoff}

    # --- whichever path works, the quickest (owner 2026-12-11, «камера сама знаходить станцію») ---------------------
    def _path(self, host) -> dict:
        return self._paths.setdefault(host, {"rtt": [], "at": 0.0, "hello": 0.0})

    def _path_answered(self, host, rtt):
        if not host:
            return
        path = self._path(host)
        path["at"] = time.monotonic()
        path["rtt"] = (path["rtt"] + [rtt])[-PATH_SAMPLES:]
        note = getattr(self._connections, "note_agent_path", None)
        if callable(note) and host == self._host and self._device:
            note(self._device, host)  # the station's other work (settings, SSH) goes this way too

    def _heard_hello(self, host, hello):
        """The camera called: it heard nothing from the station for a while (or keeps this path open). The path it
        called from works camera → station; the station moves there at once when the one in use is silent."""
        if not host or not self._session:
            return
        # Only a newer call than any heard in this session: a copy played back from elsewhere moves nothing.
        if hello["seq"] <= self._hello_seq:
            return
        self._hello_seq = hello["seq"]
        self._path(host)["hello"] = time.monotonic()
        if host != self._host and self._silent_for() >= PATH_SILENT_S and self._path_allowed(host):
            self._move_to(host, "камера сама знайшла станцію")

    def _silent_for(self) -> float:
        heard = max(self._status_at, self._started_at)
        return time.monotonic() - heard

    def _path_candidates(self) -> list:
        """Every way to the camera the station may use: the connections' (LAN, WireGuard, the IPv6 the pilot chose) and
        the addresses the camera called from; only the station's own networks (never the open internet)."""
        hosts = []
        listed = getattr(self._connections, "agent_paths", None)
        if callable(listed) and self._device:
            try:
                hosts = [str(h) for h in listed(self._device) if h]
            except Exception:  # noqa: BLE001 - only the path in use then
                hosts = []
        hosts += [h for h in self._paths if h not in hosts and self._path_allowed(h)]
        return [h for h in hosts if h != self._host and (":" in h) == (":" in self._host)]

    def _path_allowed(self, host) -> bool:
        allowed = getattr(self._connections, "agent_path_allowed", None)
        if callable(allowed) and self._device:
            try:
                return bool(allowed(self._device, host))
            except Exception:  # noqa: BLE001 - unknown = no
                return False
        return False

    def _probe_paths(self, video):
        """The other paths get a status request too: every request while the one in use is silent, else every
        PATH_PROBE_S (their delay). Same flags as the one in use (never switches the controls or the FC's data off),
        never the video's port (the pilot's type is never changed by a probe)."""
        if not self._session or self._sock is None or not self._key:
            return
        now = time.monotonic()
        if self._silent_for() < PATH_SILENT_S and now - self._probe_at < PATH_PROBE_S:
            return
        others = self._path_candidates()
        if not others:
            return
        self._probe_at = now
        for host in others:
            seq = self._next_seq()
            self._pings[seq] = (time.perf_counter(), self._sent_count, host)
            if self._reader:  # as on the path in use: only the wish for the flight controller's data
                request = build_status_request(
                    seq, 0, self._key, fc_data=self._fc_on, control=self._enabled and self._live
                )
            else:
                request = build_status_request(
                    seq,
                    self._fec_pct,
                    self._key,
                    fc_data=self._fc_on,
                    control=self._enabled and self._live,
                    video=video,
                    hold_ms=self.hold_ms(),
                    pause_video=self.pause_video(),  # never a probe that ends the pause
                )
            try:
                self._sock.sendto(request, (host, UDP_PORT))
            except OSError:
                pass

    def _choose_path(self):
        """The one in use silent and another answered (or the camera called from it): moved there at once. Both
        answer: the clearly quicker one (median of its last delays), at most once per PATH_HOLD_S."""
        if not self._session:
            return
        now = time.monotonic()
        fresh = {
            h: p
            for h, p in self._paths.items()
            if h != self._host
            and (now - p["at"] <= PATH_FRESH_S or now - p["hello"] <= PATH_FRESH_S)
            and (":" in h) == (":" in self._host)
            and self._path_allowed(h)
        }
        if not fresh:
            return
        if self._silent_for() >= PATH_SWITCH_S:
            best = min(fresh, key=lambda h: _median(fresh[h]["rtt"]) if fresh[h]["rtt"] else 1e9)
            self._move_to(best, "шлях до камери змінився")
            return
        mine = self._paths.get(self._host, {}).get("rtt") or []
        if len(mine) < PATH_SAMPLES or now - self._moved_at < PATH_HOLD_S:
            return
        ours = _median(mine)
        quick = {h: _median(p["rtt"]) for h, p in fresh.items() if len(p["rtt"]) >= PATH_SAMPLES}
        if not quick:
            return
        best = min(quick, key=quick.get)
        if quick[best] <= ours - max(PATH_FASTER_MS, ours * PATH_FASTER_PART):
            self._moved_at = now
            self._move_to(best, f"швидший шлях до камери ({quick[best]:.0f} мс замість {ours:.0f})")

    def _move_to(self, host, why):
        """The same session (key, count) goes on over another path; the agent answers wherever a signed request
        comes from, and the video follows only on the pilot's own type (_follow_port)."""
        if not host or host == self._host:
            return
        old = self._host
        self._host = host
        self._status_at = max(self._status_at, time.monotonic() - PATH_SILENT_S)  # one quiet second to answer
        note = getattr(self._connections, "note_agent_path", None)
        if callable(note) and self._device:
            note(self._device, host)
        camera_journal.note(host, f"агент: {why} ({old} → {host})", "так")
        recorder = getattr(flight_recorder_mod(), "event", None)
        if callable(recorder):
            recorder("agent-path", why, old=old, new=host)
        self.changed.emit()

    def _follow_port(self, host) -> int:
        """The video's port when the camera's video should follow the station to the address this request comes
        from: only on the path of the pilot's own type (LAN, WireGuard, IPv6), never «Адреса станції»."""
        follow = getattr(self._connections, "video_follow_port", None)
        if not callable(follow) or not self._device or not self._runs_ours(self._device):
            return 0
        try:
            return int(follow(self._device, host) or 0)
        except Exception:  # noqa: BLE001 - not known = never moved
            return 0

    def pathsFor(self, device_id) -> dict:
        """The paths to the camera and their last delays (Зв’язок / tests)."""
        if device_id != self._device:
            return {}
        return {
            h: {"rttMs": _median(p["rtt"]) if p["rtt"] else None, "inUse": h == self._host}
            for h, p in self._paths.items()
        }

    # --- the camera's encoder through the agent (our own firmware) ---------------------------
    def _answering(self, host) -> bool:
        """The agent runs at this address and answered its last status requests (2 a second)."""
        return self.runs_ours_at(host) and time.monotonic() - self._status_at <= ANSWER_MAX_AGE

    def runs_ours_at(self, host) -> bool:
        """The agent answers from this address on a camera with our firmware (its encoder only through the agent)."""
        return bool(
            host
            and self._session
            and host == self._host
            and self._runs_ours(self._device)
            and self._status.get("encoderBridge")
        )

    def zone_fast_at(self, host) -> bool:
        """The agent at this address takes «Зона»'s target as type 6 (every frame, no answer, no queue)."""
        return self.runs_ours_at(host) and bool(self._status.get("zoneFast"))

    def camera_tracker_at(self, host) -> bool:
        """The agent at this address passes the camera's own tracker (lock / arm, its answers as type 0x86)."""
        return self.zone_fast_at(host) and bool(self._status.get("cameraTracker"))

    def rtt_ms(self):
        """The agent's last answer time (ms), None while unknown."""
        return self._rtt_ms

    def zone_target(self, host, x, y, vx=0, vy=0, off=False, flags=0, age_ms=0) -> bool:
        """«Зона»'s target to the camera at once (GUI thread; one datagram, never waits). False = not sent: the caller
        uses the encoder bridge then. flags ZONE_LOCK / ZONE_ARM: the camera's own tracker (camera_tracker_at)."""
        if not self.zone_fast_at(host) or self._sock is None or not self._key or self._reader:
            return False
        self._zone_seq += 1
        try:
            frame = build_zone_target(self._zone_seq, x, y, vx, vy, self._key, off, flags, age_ms)
            self._sock.sendto(frame, (self._host, UDP_PORT))
        except (OSError, ValueError, struct.error):
            return False
        return True

    def _send_encoder(self, path, wait):
        """GUI thread: the request joins the queue (a queued one of the same kind is replaced: its waiters get the
        newer one's answer) and goes when the bridge is free."""
        if self._sock is None or not self._key or wait.get("host") != self._host:
            wait["event"].set()
            return
        key = encoder_key(wait.get("host"), path)
        waits = []
        for i, item in enumerate(self._enc_queue):
            if item["key"] == key:
                waits = self._enc_queue.pop(i)["waits"]
                break
        self._enc_queue.append({"path": path, "key": key, "waits": waits + [wait], "tries": 0})
        self._enc_next()

    @staticmethod
    def _enc_finish(item, status, body=""):
        for wait in item["waits"]:
            wait["status"], wait["body"] = status, body
            wait["event"].set()

    def _enc_live(self, item) -> bool:
        """Still wanted and still for the camera the agent runs on; else its waiters hear «no answer»."""
        item["waits"] = [w for w in item["waits"] if not w.get("gone")]
        if not item["waits"]:
            return False
        if (
            self._sock is None
            or not self._key
            or self._reader
            or any(w.get("host") != self._host for w in item["waits"])
        ):
            self._enc_finish(item, 0)
            return False
        return True

    def _enc_transmit(self, item) -> bool:
        if not self._enc_live(item):
            return False
        seq = self._next_seq()
        try:
            self._sock.sendto(build_encoder_request(seq, item["path"], self._key), (self._host, UDP_PORT))
        except (OSError, ValueError):
            self._enc_finish(item, 0)
            return False
        item["tries"] += 1
        self._enc_flight = {"seq": seq, "item": item}
        wait_s = max(float(w.get("wait_s") or ENCODER_WAIT_S) for w in item["waits"])
        self._enc_timer.start(int(wait_s * 1000))
        return True

    def _enc_next(self):
        while self._enc_flight is None and self._enc_queue:
            self._enc_transmit(self._enc_queue.pop(0))

    def _enc_answer(self, answer):
        flight = self._enc_flight
        if flight is None or flight["seq"] != answer["seq"]:
            return  # a late answer to one the station stopped waiting for
        self._enc_timer.stop()
        item = flight["item"]
        if answer["status"] == 503 and str(answer["body"]).strip() == "busy" and item["tries"] < ENCODER_TRIES:
            # The bridge still works on another request (one the station gave up on): the same one again shortly.
            self._enc_flight = {"seq": None, "item": item}
            self._enc_retry.start()
            return
        self._enc_flight = None
        self._enc_finish(item, answer["status"], answer["body"])
        self._enc_next()

    def _enc_resend(self):
        flight = self._enc_flight
        if flight is None or flight["seq"] is not None:
            return
        self._enc_flight = None
        item = flight["item"]
        for i, newer in enumerate(self._enc_queue):
            if newer["key"] == item["key"]:  # a newer one of the same kind came meanwhile: that one goes instead
                newer = self._enc_queue.pop(i)
                item = {**newer, "waits": item["waits"] + newer["waits"], "tries": item["tries"]}
                break
        self._enc_transmit(item)
        self._enc_next()

    def _enc_timeout(self):
        flight = self._enc_flight
        if flight is None or flight["seq"] is None:
            return
        self._enc_flight = None
        self._enc_finish(flight["item"], 0)
        self._enc_next()

    def _enc_wait(self, host, path, wait_s) -> dict:
        """A worker thread: the request through the GUI thread's queue, and its answer (status 0 = none)."""
        wait = {"event": threading.Event(), "status": 0, "body": "", "host": host, "wait_s": wait_s}
        self._encoder_out.emit(path, wait)
        if not wait["event"].wait(wait_s + ENCODER_QUEUE_S):
            wait["gone"] = True  # still queued: never sent now
        return wait

    def encoder(self, host, path, wait_s: float = ENCODER_WAIT_S) -> int | None:
        """One request to the camera's encoder through the agent: its HTTP status (0 = no answer), or None when this
        camera is not ours / the agent does not run there. From the station's own thread it does not wait (None
        back after sending: the answer is not needed there)."""
        if not self.runs_ours_at(host):
            return None
        if threading.current_thread() is threading.main_thread():
            wait = {"event": threading.Event(), "status": 0, "body": "", "host": host, "wait_s": wait_s}
            self._send_encoder(path, wait)  # queued like any other; nobody waits for the answer
            camera_journal.note(host, "агент → відео " + camera_journal.describe(path), "надіслано")
            return None
        wait = self._enc_wait(host, path, wait_s)
        camera_journal.note(
            host,
            "агент → відео " + camera_journal.describe(path),
            f"HTTP {wait['status']}" if wait["status"] else "без відповіді",
            answered=bool(wait["status"]),
        )
        return wait["status"]

    def encoder_json(self, host, path, wait_s: float = ENCODER_WAIT_S) -> dict | None:
        """One request to the camera's encoder through the agent and its JSON answer (the agent passes ≤1000 bytes).
        Only from a worker thread (it waits). None = not ours / no answer / not JSON; {"httpStatus": N, ...} else."""
        if not self.runs_ours_at(host) or threading.current_thread() is threading.main_thread():
            return None
        wait = self._enc_wait(host, path, wait_s)
        camera_journal.note(
            host,
            "агент → відео " + camera_journal.describe(path),
            f"HTTP {wait['status']}" if wait["status"] else "без відповіді",
            answered=bool(wait["status"]),
        )
        if not wait["status"]:
            return None
        try:
            data = json.loads(wait["body"] or "{}")
        except ValueError:
            data = None
        if not isinstance(data, dict):
            # An error page (Waybeam's 404 for a path it has not): the status alone, so the caller can tell «not
            # there» from «no answer».
            return {"httpStatus": wait["status"]} if wait["status"] >= 400 else None
        data["httpStatus"] = wait["status"]
        return data

    def encoder_text(self, host, path, wait_s: float = ENCODER_WAIT_S) -> tuple[int, str]:
        """One request to the camera's encoder through the agent: (HTTP status, the answer's text, ≤1000 bytes, maybe
        cut short). (0, "") = not ours / no answer. Only from a worker thread (it waits)."""
        if not self.runs_ours_at(host) or threading.current_thread() is threading.main_thread():
            return 0, ""
        wait = self._enc_wait(host, path, wait_s)
        return int(wait["status"] or 0), str(wait["body"] or "")

    def ours_host(self, host) -> bool:
        """A saved camera at this address runs our firmware: its encoder API is never asked over the network
        (Waybeam listens on 127.0.0.1 only), only through the agent."""
        if not host:
            return False
        for item in list(getattr(self._devices, "items", []) or []):
            device = item.get("id", "")
            if not device or item.get("archived") or not self._runs_ours(device):
                continue
            try:
                if host in (str(item.get("host") or ""), self._control_host(device)):
                    return True
            except Exception:  # noqa: BLE001 - no address yet
                continue
        return False

    NO_AGENT = {"state": "failed", "message": "Агент камери ще не відповідає. Спробуйте за хвилину"}

    # A camera without Uhiles (only to be flashed): nothing on it takes the station's video settings.
    NOT_OURS = {"state": "unsupported", "message": "Камера ще не на прошивці Uhiles"}

    def encoder_call(self, host, path) -> dict:
        """KeyFrameRequester / CameraNight on our firmware (Waybeam through the agent): {"state": ...}. A full frame
        asked while the agent does not answer yet goes over SSH (SSH_IDR), from a worker thread only. Another station
        flies this camera: nothing is sent (its agent takes no request from here), never an SSH login either."""
        if self._reader and host and host == self._host:
            return {"state": "failed", "message": self.readOnlyWhy}
        idr = (
            path == "/request/idr"
            and threading.current_thread() is not threading.main_thread()
            and self.ours_host(host)
        )
        if idr and self._idr_direct(host):
            # Sent to the agent at once, never waiting for its answer (the relay asks again until a whole full frame
            # comes). An agent silent IDR_SSH_AFTER_S (a power cycle in flight, owner's drone 2026-12-10: the session
            # still stood 20 s): over SSH too, in a thread of its own, so the quick asks go on meanwhile.
            if time.monotonic() - max(self._status_at, self._started_at) >= IDR_SSH_AFTER_S:
                threading.Thread(target=self._idr_over_ssh, args=(host,), name="key-frame-ssh", daemon=True).start()
            return {"state": "applied"}
        if idr and not self._answering(host):
            return self._idr_over_ssh(host)  # no agent session yet (it is being started): SSH is the only way
        status = self.encoder(host, path)
        if status is None and not self.runs_ours_at(host):
            if idr:
                return self._idr_over_ssh(host)
            return dict(self.NO_AGENT if self.ours_host(host) else self.NOT_OURS)
        if idr and status == 0:
            return self._idr_over_ssh(host)  # the agent did not pass it on: over SSH too
        self._idr_ssh_left = SSH_IDR_TRIES  # the agent carries the asks again
        if status is None or 200 <= status < 300:
            return {"state": "applied"}
        return {"state": "failed", "message": "Камера не відповіла. Спробуйте ще раз"}

    def _idr_direct(self, host) -> bool:
        """A full frame asked from the agent at this address straight from this (worker) thread: no queue on the
        station's own thread, no wait for the answer (it is read and dropped there). False when no agent session of
        ours runs at this address (then the usual way)."""
        sock, key, at = self._sock, self._key, self._host
        if not (self._session and not self._reader and sock is not None and key and host and host == at):
            return False
        if not self._runs_ours(self._device):
            return False
        try:
            sock.sendto(build_encoder_request(self._next_seq(), "/request/idr", key), (at, UDP_PORT))
        except (OSError, ValueError, AttributeError):
            return False
        self.idr_direct += 1
        camera_journal.note(host, "агент → повний кадр (напряму)", "надіслано")
        return True

    def _idr_over_ssh(self, host) -> dict:
        """One full frame asked over SSH while the agent does not answer (see SSH_IDR)."""
        with self._idr_lock:
            now = time.monotonic()
            if self._idr_ssh_busy or self._idr_ssh_left <= 0 or now - self._idr_ssh_at < SSH_IDR_GAP_S:
                if self._idr_ssh_left <= 0:
                    # Seen in the journal (one line with its count): why no full frame was asked («Тести 2.1.13»).
                    camera_journal.note(host, "повний кадр через SSH не просили: спроби вичерпано", "")
                return dict(self.NO_AGENT)
            self._idr_ssh_busy, self._idr_ssh_at = True, now
            self._idr_ssh_left -= 1
        code = -1
        try:
            with self._shell_for(host) as shell:
                code, _ = shell.run(SSH_IDR)
        except Exception:  # noqa: BLE001 - a full frame is a help, never a failure
            code = -1
        finally:
            with self._idr_lock:
                self._idr_ssh_busy = False
        self.idr_over_ssh += 1
        camera_journal.note(host, "повний кадр через SSH (агент ще не відповідає)", "так" if code == 0 else "ні")
        return {"state": "applied"} if code == 0 else dict(self.NO_AGENT)

    # --- the flight controller's data through the agent (protocol v5) -----------------------------
    def _fc_may_retry(self) -> bool:
        """The flight controller's port may go into the agent's config again (one SSH login, fc_link.speed_once).
        Decided from the agent's own report, never by asking the camera: «young»/«busy» = once the camera has settled
        (uptime and CPU busy %; an agent without the CPU figure: the old timer); «once» (a speed already changed in
        this boot) = only after the camera restarted (its uptime went back), never again in the same boot."""
        why = self._fc_wait_why
        if not why:
            return time.monotonic() >= self._fc_wait_until
        report = self._report() or {}
        uptime = report.get("uptimeS")
        if isinstance(uptime, (int, float)) and isinstance(self._fc_wait_uptime, (int, float)):
            if uptime + 5 < self._fc_wait_uptime:
                return True  # the camera restarted: a new boot, the port is looked at afresh
        if why == "once":
            return False
        if report.get("cpuBusy") is None:
            return time.monotonic() >= self._fc_wait_until
        return fc_link_mod.camera_calm(report)

    def fc_ready(self, link) -> bool:
        """The agent on the connected camera has this port in its config and can read it: fc_link may take the data
        from it instead of its own SSH reader. A reader station gets the same data (owner 2026-12-11: it sees the flight
        too), through the pilot's agent only."""
        st = self._status
        fc = st.get("fc") or {}
        return bool(
            self._session
            and self._sock is not None
            # the flown camera, or (reopened, home screen) the one whose arm state is read before its flight screen
            and self._device == (getattr(self._devices, "activeId", "") or self._resume)
            and st
            and time.monotonic() - self._status_at <= FC_FRESH_S
            and fc.get("configured")
            and not fc.get("speedBad")
            and not fc.get("openFailed")
            and self._fc_conf is not None
            and data_part(self._fc_conf) == data_part(fc_conf(link))
        )

    def reads_only(self, device_id) -> bool:
        """Another station of the group flies this camera and this one reads its state: nothing of this station's may
        touch the camera (no SSH reader or search on its flight controller's port, no MSP questions)."""
        return bool(self._reader and device_id and device_id == self._device)

    def reader_link(self, device_id) -> dict:
        """The flight controller's port the pilot's agent reads (from the camera's session file), for a reader station's
        fc_link: its data come from there ({} = not known: none of the pilot's agent's config read)."""
        if not self.reads_only(device_id):
            return {}
        return dict(data_part(self._fc_conf) or {})

    def fc_flowing(self) -> bool:
        """The agent says it sends the data now (or a piece came in the last seconds)."""
        fc = self._status.get("fc") or {}
        fresh = time.monotonic() - self._status_at <= FC_FRESH_S
        return bool(fresh and fc.get("reading")) or time.monotonic() - self._fc_heard_at <= FC_FRESH_S

    def fc_start(self, sink):
        """Ask the agent for the flight controller's data; sink(bytes) gets them in order, in a thread of its own."""
        self._fc_sink = sink
        self._fc_on = True
        self._fc_restart()
        if self._run_async and (self._fc_thread is None or not self._fc_thread.is_alive()):
            self._fc_thread = threading.Thread(target=self._fc_loop, name="fc-agent", daemon=True)
            self._fc_thread.start()
        if self._session and not self._busy:
            self._ask_status()  # at once, not at the next half second

    def fc_stop(self):
        """No more data: the agent lets the port go at the next status request (or by itself after 3 s)."""
        self._fc_on = False
        self._fc_sink = None
        self._fc_restart()

    def fc_ask(self, command) -> bool:
        """One MSP read question to the flight controller through the agent."""
        if not self._fc_on or self._sock is None or not self._key or int(command) not in MSP_READS:
            return False
        if self._reader:
            return False  # the agent takes MSP questions from the pilot only; a reader hears the answers to the pilot's
        seq = self._next_seq()
        try:
            self._sock.sendto(build_msp_ask(seq, [command], self._key), (self._host, UDP_PORT))
            return True
        except (OSError, ValueError):
            return False

    def _fc_restart(self):
        self._fc_gen += 1
        if self._run_async:
            self._fc_queue.put((self._fc_gen, None, None))
        else:
            self._fc_order.reset()

    def _fc_take(self, seq, data):
        self._fc_heard_at = time.monotonic()
        if not self._fc_on:
            return
        if self._run_async:
            self._fc_queue.put((self._fc_gen, seq, data))
            return
        self._fc_deliver(self._fc_order.push(seq, data) + self._fc_order.flush())

    def _fc_deliver(self, pieces):
        sink = self._fc_sink
        for piece in pieces:
            if sink is None:
                return
            try:
                sink(piece)
            except Exception:  # noqa: BLE001 - one bad piece never stops the data
                pass

    def _fc_loop(self):
        """The FC thread: pieces in order, then fc_link's parsers (never on the GUI thread)."""
        gen = None
        while True:
            try:
                item_gen, seq, data = self._fc_queue.get(timeout=0.02)
            except queue.Empty:
                item_gen = None
            if item_gen is not None and item_gen != gen:
                gen = item_gen
                self._fc_order.reset()
            if item_gen is not None and seq is not None and item_gen == self._fc_gen:
                self._fc_deliver(self._fc_order.push(seq, data))
            if gen == self._fc_gen:
                self._fc_deliver(self._fc_order.flush())

    # --- spare packets for the video ---------------------------------------------------------
    def set_fec(self, pct: int):
        """The spares for the video in % (0 = none): goes to the camera with the next status request."""
        self._fec_pct = max(0, min(50, int(pct)))

    def fec_state(self) -> dict | None:
        """What the camera's agent does for the video's spares now; None while it does not answer."""
        st = self._status
        if not self._session or not st or time.monotonic() - self._status_at > ANSWER_MAX_AGE:
            return None
        return dict(st.get("fec") or {})

    # --- the video presets on the camera (video_presets) -------------------------------------------
    def set_video(self, device: str, want: dict | None):
        """The chosen preset of the active camera ({"number", "own"}; None: nothing chosen): goes with every status
        request to that camera's agent."""
        self._video_device, self._video_want = device or "", want

    def set_video_report(self, report: dict):
        """Once a second in flight: the link as the station saw it (losses, uneven arrival, ping, video lost)."""
        self._video_report = dict(report or {})
        self._video_report_at = time.monotonic()

    def set_presets_table(self, text: str, table_id: int):
        """The station's presets and «Авто»'s limits: sent when the camera holds another table."""
        self._table = (text, int(table_id))
        self._table_sent_at = 0.0
        self._send_table()

    def _video_request(self) -> dict | None:
        if self._video_want is None or not self._video_device or self._video_device != self._device:
            return {"number": 0} if self._table else None
        fresh = time.monotonic() - self._video_report_at < 2.5  # figures older than this are not «this second»
        return {**self._video_want, "report": self._video_report if fresh else {}}

    def _send_table(self):
        """The table to the camera's agent when its status shows another one (≤ once a second: a lost one goes again)."""
        st = self._status
        video = st.get("video") or {}
        if self._table is None or self._sock is None or not video.get("presets") or self._reader:
            return
        text, table_id = self._table
        if video.get("tableId") == table_id or time.monotonic() - self._table_sent_at < 1.0:
            return
        self._table_sent_at = time.monotonic()
        seq = self._next_seq()
        try:
            self._sock.sendto(build_presets_table(seq, text, self._key), (self._host, UDP_PORT))
        except (OSError, ValueError):
            pass

    def video_state(self) -> dict | None:
        """What the camera's encoder holds and what «Авто» on it does (None while its agent does not answer, or for a
        camera that is not the active one); "presets" False from an agent that keeps none."""
        st = self._status
        if (
            not self._session
            or not st
            or time.monotonic() - self._status_at > ANSWER_MAX_AGE
            or (getattr(self._devices, "activeId", "") or "") != self._device
        ):
            return None
        video = dict(st.get("video") or {"presets": False})
        video.update(st.get("fps") or {})  # the frames really delivered (realFps…), when the agent reads them
        heat = (st.get("heat") or {}).get(
            "level"
        )  # the camera eases the video for its heat (uh_heat); old agents: none
        if heat is not None:
            video["heatLevel"] = heat
        if video.get("presets") and self._table is not None:
            video["tableOk"] = video.get("tableId") == self._table[1]
        video["at"] = time.strftime("%H:%M:%S")
        return video

    def lost(self):
        """«Втрачено»: nothing more goes to the drone and the station forgets this agent's key at once. No SSH:
        the camera is not to be logged into any more; the agent itself keeps only its failsafe."""
        if self._enabled:
            self._message = "Керування через станцію зупинено: камеру втрачено."
        self._ensure_timer.stop()
        self._stop_sending()
        self._note_steering(False)
        self._forget_session()
        self._device = ""
        self.changed.emit()
        self._ensure_timer.start()

    # --- one pilot among the group's stations (owner 2026-12-11, «А») ------------------------
    def _me(self) -> str:
        """This station's id on the camera (the same one the session file names its owner with)."""
        secret = self._resume_secret()
        return owner_of(secret) if secret else "0"

    def _slot_name(self) -> str:
        person = ""
        try:
            person = str(self.pilot_name() if callable(self.pilot_name) else "").strip()
        except Exception:  # noqa: BLE001 - no account: the station's name alone
            person = ""
        name = _plain(self._station_name) or "станція"
        return f"{name}{NAME_SEP}{_plain(person)}" if person else name

    def video_mine(self, device_id) -> bool:
        """May this station point the camera's video at itself: not while another station of the group flies it."""
        if self._reader and device_id == self._device:
            return False
        return not (device_id in self._foreign and not self._session)

    def _pilot(self) -> dict:
        return (self._status.get("slots") or {}).get("pilot") or {}

    @staticmethod
    def _label(slot) -> str:
        station = (slot or {}).get("station") or "інша станція"
        person = (slot or {}).get("pilot") or ""
        return f"станція «{station}»" + (f" ({person})" if person else "")

    def _pilot_text(self) -> str:
        pilot = self._pilot()
        if pilot:
            return self._label(pilot)
        return f"станція «{self._foreign.get(self._device) or 'інша станція'}»"

    def _join(self, device, host, record):
        """Another station flies this camera: this one puts a key of its own there and reads the agent's status."""
        me = self._me()
        if me == "0" or self._busy:
            return  # no Credential Manager: no id of its own on the camera
        key = self._random(16)
        name = self._slot_name()
        self._busy = True

        def work():
            try:
                with self._shell_for(host) as shell:
                    code, _out = shell.run(join_command(me, key, name))
                ok = code == 0
            except Exception:  # noqa: BLE001 - the camera does not answer now: tried again later
                ok = False
            camera_journal.note(host, "агент: керує інша станція, ця читає стан", "так" if ok else "ні")
            self._done.emit("join", (device, host, key if ok else None, record))

        self._run(work)

    def _start_reader(self, device, host, key, record):
        self._device, self._host, self._key = device, host, key
        self._fc_conf = (record or {}).get("fc")
        self._running_fs = (record or {}).get("failsafe")
        self._session = True
        self._reader = True
        self._reader_left = None  # the pilot's agent runs again: joined (A5)
        self._pilot_seen = self._claim = self._offer = None
        self._joined_epoch = self._wall()
        self._joined_mono = self._mono()
        self._started_at = time.monotonic()
        with self._ctl_lock:
            self._seq = 0
            self._sent_count = 0
        self._zone_seq = 0
        self._status = {}
        self._counts = []
        self._open_socket()
        self._status_timer.start()
        self._read_timer.start()
        self._ask_status()

    def _end_reader(self):
        if self._claim or self._enabled:
            self._stop_claim()
        self._stop_sending()
        self._reader = False
        self._claim = None
        self._adopt_read = ""  # the camera's session file is read again: who flies it now
        self._next_try = 0.0
        self.changed.emit()

    def _stop_claim(self):
        feed = getattr(self._actions, "setFeeding", None)
        if callable(feed):
            feed(False)
        self._send_timer.stop()
        self._copy_timer.stop()
        self._copy = None
        self._enabled = False
        self._live = False
        self._note_steering(False)

    def _role_from(self, status):
        """Each status answer names the pilot: this station becomes it, or stops being it, only as the agent says."""
        slots = status.get("slots") or {}
        pilot = slots.get("pilot")
        if not pilot:
            return  # an older agent: the station that started it is the only one
        mine = pilot["id"] == self._me()
        before, self._pilot_seen = self._pilot_seen, pilot["id"]
        if mine and self._reader:
            self._become_pilot()
        elif not mine and not self._reader:
            self._become_reader(pilot)
        elif before is not None and before != pilot["id"] and not mine:
            self._note_change(f"Дрон передано: тепер керує {self._label(pilot)}", "between", pilot)
        if self._claim and not mine and time.monotonic() > self._claim["until"]:
            kind = self._claim["kind"]
            self._claim = None
            self._stop_claim()
            self._message = (
                "Передача не вдалася: станція-пілот уже забрала пропозицію."
                if kind == ACCEPT_KIND
                else f"Забрати керування не вдалося: {self._label(pilot)} знову на зв’язку."
            )

    def _become_pilot(self):
        kind = (self._claim or {}).get("kind", TAKE_KIND)
        self._claim = None
        self._reader = False
        self._role_note = ""
        self._foreign.pop(self._device, None)
        self._epoch = self._joined_epoch
        self._epoch_mono = self._joined_mono
        self._store_session()  # this station's key steers now: kept for its next start
        if not self._enabled:
            self._control_on(live=True)
        self._note_steering(True)
        take = getattr(self._connections, "takeVideo", None)
        if callable(take):
            take(self._device)  # the video comes to the new pilot at once
        secret = self._resume_secret()
        command = owner_command(self._me(), self._slot_name(), wrap_key(secret, self._key) if secret else "")
        host = self._host

        def work():
            try:
                with self._shell_for(host) as shell:
                    shell.run(command)
            except Exception:  # noqa: BLE001 - only the next start's resume needs it
                pass
            self._done.emit("owner", None)

        self._run(work)
        text = (
            "Керування прийнято: тепер керуєте ви." if kind == ACCEPT_KIND else "Керування забрано: тепер керуєте ви."
        )
        self._message = text
        self._note_change(text, "handover-in" if kind == ACCEPT_KIND else "takeover-in", self._pilot())
        self._ask_status()

    def _become_reader(self, pilot):
        offered = bool(self._offer and self._offer["id"] == pilot["id"])
        self._offer = None
        self._joined_epoch = self._epoch or self._wall()  # this key's numbers count from its own start
        self._joined_mono = self._epoch_mono if self._epoch else self._mono()
        self._stop_claim()
        self._reader = True
        self._adopting_until = 0.0
        self._forget_session()  # this station's key only reads now; the camera's session names the new pilot
        self._foreign[self._device] = pilot.get("station") or "інша станція"
        if offered:
            text = f"Керування передано: тепер керує {self._label(pilot)}."
        else:
            text = f"Керування забрала {self._label(pilot)}."
        self._role_note = text
        self._message = text
        self._note_change(text, "handover-out" if offered else "takeover-out", pilot)

    def _note_change(self, text, why, pilot):
        camera_journal.note(self._host, "агент: " + text, "так")
        try:
            import flight_recorder

            flight_recorder.event("control-" + why, pilot=(pilot or {}).get("station", ""))
        except Exception:  # noqa: BLE001 - no recorder running
            pass
        reports = self.reports
        if reports is not None:
            reports.write(
                "control",
                text,
                extra={
                    "control": {
                        "why": why,
                        "camera": self._device,
                        "thisStation": self._station_name,
                        "pilotNow": {k: (pilot or {}).get(k, "") for k in ("station", "pilot")},
                    }
                },
            )
        self.changed.emit()

    def _offer_repeat(self):
        """An offer / a cancel is ONE UDP packet (audit 2.1.37): it is sent again (at most once a second) while the
        agent's own status, newer than that send, still disagrees: no offer there for ours, or one still standing
        after «скасувати»."""
        if self._reader or self._sock is None or not self._status:
            return
        now = time.monotonic()
        if self._status_at <= self._offer_sent_at or now - self._offer_sent_at < 1.0:
            return
        agent_offer = (self._status.get("slots") or {}).get("offer")
        offer = self._offer
        if offer is not None and now <= offer["until"] and not agent_offer:
            target = offer["id"]
        elif offer is None and now <= self._offer_cancel_until and agent_offer:
            target = ""
        else:
            return
        self._offer_sent_at = now
        try:
            self._sock.sendto(build_offer(self._next_seq(), target, self._key), (self._host, UDP_PORT))
        except OSError:
            pass

    def _offer_look(self):
        """Our offer: still pending, or run out (the drone stays with this station)."""
        self._offer_repeat()
        offer = self._offer
        if offer is None or self._reader:
            return
        if time.monotonic() > offer["until"]:
            self._offer = None
            self._message = f"Станція «{offer['station']}» не прийняла дрон: керування лишилось у вас."
            self.changed.emit()

    def _ready_to_steer(self, kind=ACCEPT_KIND) -> str:
        """Why this station cannot take the drone now ("" = it can): its radio must give the channels already, and its
        ARM / mode switches and throttle must be where the drone flies on (arm_block.handover_why, audit 2.1.26 A1)."""
        if getattr(self._actions, "via", "") != "script":
            return "Спершу підключіть пульт через наш скрипт (усі канали): без нього дрон піде у failsafe."
        channels = self._channels_now()
        if channels is None:
            return "Пульт не дає каналів: увімкніть його й перевірте підключення."
        telemetry = getattr(self._telemetry, "telemetry", None) or {}
        return arm_block.handover_why(
            channels,
            telemetry.get("rcChannels"),
            telemetry.get("fcSwitches"),
            telemetry.get("armed"),
            take=kind == TAKE_KIND,
        )

    def _match_look(self):
        """«Прийняти» / «Забрати» waits: the live hint whether this radio matches the drone (with every status answer)."""
        hint = ""
        if self._reader and not self._claim and (self.offerFrom or self.canTakeOver):
            hint = self._ready_to_steer(ACCEPT_KIND if self.offerFrom else TAKE_KIND)
        if hint != self._match_hint:
            self._match_hint = hint
            self.changed.emit()

    @Property(str, notify=changed)
    def handoverHint(self):
        """What to set on this station's radio before «Прийняти» / «Забрати керування» ("" = it matches the drone)."""
        return self._match_hint

    def _claim_now(self, kind):
        why = self._ready_to_steer(kind)
        if why:
            self._refuse(why)
            return False
        if self._sock is None or not self._key:
            return False
        # The channels go out first (the agent drops a reader's), so the agent takes them from the very next frame: no
        # gap the flight controller would see.
        self._claim = {"kind": kind, "until": time.monotonic() + ACCEPT_WAIT_S}
        self._control_on(live=True)
        self._send_frame()
        try:
            self._sock.sendto(build_claim(self._next_seq(), kind, self._key), (self._host, UDP_PORT))
        except OSError:
            pass
        self._ask_status()
        return True

    @Property(str, notify=changed)
    def controlRole(self):
        """ "pilot": this station steers the drone; "reader": another one does; "" = no agent session."""
        if not self._session:
            return ""
        return "reader" if self._reader else "pilot"

    @Property(str, notify=changed)
    def pilotLabel(self):
        return self._pilot_text() if self._reader else ""

    @Property(bool, notify=changed)
    def readOnly(self):
        """Another station of the group flies the camera on the screen: this one only looks (owner 2026-12-11)."""
        return bool(self._session and self._reader)

    @Property(str, notify=changed)
    def readOnlyWhy(self):
        """The reason every control that would change the drone or the camera is greyed here ("" = none)."""
        if not (self._session and self._reader):
            return ""
        return f"Керує {self._pilot_text()}: змінювати камеру й дрон може лише вона."

    @Property(str, notify=changed)
    def roleNote(self):
        return self._role_note

    @Property("QVariantList", notify=changed)
    def stations(self):
        """The group's stations that read this camera now: the pilot may offer them the drone."""
        if self._reader or not self._session:
            return []
        slots = self._status.get("slots") or {}
        return [
            {"id": r["id"], "station": r["station"], "pilot": r["pilot"], "label": self._label(r)}
            for r in slots.get("readers") or []
        ]

    @Property("QVariantMap", notify=changed)
    def offer(self):
        """This pilot's offer waiting for an answer: {station, label, leftS}."""
        offer = self._offer
        if offer is None:
            return {}
        left = max(0, int(offer["until"] - time.monotonic() + 0.99))
        return {"station": offer["station"], "label": offer["label"], "leftS": left}

    @Property(str, notify=changed)
    def offerFrom(self):
        """Another station offers this one the drone: «<pilot> передає вам дрон — прийняти?» ("" = none)."""
        if not self._reader or self._claim or time.monotonic() < self._declined_until:
            return ""
        slots = self._status.get("slots") or {}
        offer = slots.get("offer")
        if not offer or offer["to"] != self._me() or time.monotonic() - self._status_at > ANSWER_MAX_AGE:
            return ""
        return self._label(slots.get("pilot"))

    @Property(int, notify=changed)
    def pilotSilentS(self):
        if not self._reader or not self._status:
            return 0
        heard = (self._pilot().get("silentMs") or 0) / 1000 + (time.monotonic() - self._status_at)
        return int(heard)

    @Property(bool, notify=changed)
    def canTakeOver(self):
        """The pilot station has said nothing for TAKEOVER_S (the agent's own count): this one may take the drone."""
        fresh = self._status and time.monotonic() - self._status_at <= ANSWER_MAX_AGE
        return bool(self._reader and fresh and not self._claim and self.pilotSilentS >= TAKEOVER_S)

    @Slot(str)
    def offerTo(self, station_id):
        """«Передати керування» → that station: it is asked; the drone stays here until it accepts (OFFER_S)."""
        if self._reader or not self._session or not self._enabled or self._sock is None:
            return
        target = next((r for r in self.stations if r["id"] == station_id), None)
        if target is None:
            return
        self._offer = {**target, "until": time.monotonic() + OFFER_S}
        self._offer_cancel_until = 0.0
        self._offer_sent_at = time.monotonic()
        try:
            self._sock.sendto(build_offer(self._next_seq(), station_id, self._key), (self._host, UDP_PORT))
        except OSError:
            pass
        self._message = ""
        self.changed.emit()

    @Slot()
    def cancelOffer(self):
        if self._offer is None or self._sock is None:
            return
        self._offer = None
        self._offer_cancel_until = time.monotonic() + OFFER_RESEND_S
        self._offer_sent_at = time.monotonic()
        try:
            self._sock.sendto(build_offer(self._next_seq(), "", self._key), (self._host, UDP_PORT))
        except OSError:
            pass
        self.changed.emit()

    @Slot()
    def acceptOffer(self):
        if self.offerFrom:
            self._claim_now(ACCEPT_KIND)
            self.changed.emit()

    @Slot()
    def declineOffer(self):
        offer = (self._status.get("slots") or {}).get("offer") or {}
        self._declined_until = time.monotonic() + (offer.get("leftMs") or OFFER_S * 1000) / 1000 + 1
        self.changed.emit()

    @Slot()
    def takeOver(self):
        """«Забрати керування» (confirmed): the agent gives it only if the pilot is still silent."""
        if self.canTakeOver:
            self._claim_now(TAKE_KIND)
            self.changed.emit()

    # --- the session kept across a station restart (owner 2026-12-10) ------------------------
    def _store_session(self, parked=False):
        if self._vault is None or not self._key:
            return
        record = {
            "device": self._device,
            "host": self._host,
            "key": self._key.hex(),
            "epoch": self._epoch,
            "mono": self._epoch_mono,
            "fc": self._fc_conf,
            "failsafe": self._running_fs,
        }
        if parked:
            record.update(parked=True, control="0")
        try:
            self._vault.put(VAULT_KEY, json.dumps(record).encode())
        except Exception:  # noqa: BLE001 - no Credential Manager: no resume, nothing else changes
            pass

    # --- the agent the image starts at boot (S97uhagent) ------------------------------------------------------------
    def _boot_records(self) -> dict:
        if self._vault is None:
            return {}
        try:
            raw = self._vault.get(BOOT_VAULT)
            records = json.loads(bytes(raw).decode()) if raw else {}
            return records if isinstance(records, dict) else {}
        except Exception:  # noqa: BLE001 - nothing stored, or broken: a new key is made
            return {}

    def _boot_record(self, device) -> dict | None:
        """This camera's boot key {key, made, fc}, or None (never written there, no Credential Manager)."""
        record = self._boot_records().get(str(device or ""))
        try:
            if len(bytes.fromhex(record["key"])) == 16 and float(record["made"]) > 0:
                return record
        except (TypeError, KeyError, ValueError):
            pass
        return None

    def _boot_keep(self, device, record):
        records = self._boot_records()
        records[str(device)] = record
        try:
            self._vault.put(BOOT_VAULT, json.dumps(records).encode())
        except Exception:  # noqa: BLE001 - no Credential Manager: the camera's boot agent is found over SSH then
            pass

    def _boot_for(self, device, link):
        """(text, md5, record) of the boot config this station wants on the camera, or None (no Credential Manager:
        the key could not be kept). The same key until it is BOOT_KEY_DAYS old."""
        secret = self._resume_secret()
        if self._vault is None or not secret or not device:
            return None
        record = self._boot_record(device)
        now = self._wall()
        if not record or not 0 <= now - float(record["made"]) < BOOT_KEY_DAYS * 86400:
            record = {"key": self._random(16).hex(), "made": now}
        record = {**record, "fc": data_part(fc_conf(link))}
        text = boot_text(
            link,
            bytes.fromhex(record["key"]),
            secret,
            self._station_name,
            ours=self._runs_ours(device),
            ircut_pins=self._ircut_pins(device),
            hold_ms=self.hold_ms(),
            owner_id=self._me(),
            name=self._slot_name(),
        )
        return text, boot_digest(text), record

    def _boot_put(self, shell, device, text, digest, record):
        """On an image that starts the agent at boot: its config written when it differs (the flash), the key kept.
        Never fails the agent's start."""
        try:
            _code, out = shell.run(BOOT_LOOK)
            have = str(out or "").strip()
            if not have or have == "none":
                return  # Uhiles 2.1.33 and older, other firmware: no boot start, nothing written
            if have != digest:
                shell.put(BOOT_CONF, text.encode(), 0o600)
                camera_journal.note(self._host_of(device), "агент: налаштування запуску при старті камери", "так")
            self._boot_keep(device, record)
        except Exception:  # noqa: BLE001 - the camera starts no agent at boot then; the station does, as before
            pass

    def _boot_probe_key(self):
        """(key, record) to try beside the agent in use: it is silent (the camera restarts) and the camera has a boot
        key of this station's."""
        if not self._session or self._reader or self._adopting_until or self._silent_for() < BOOT_PROBE_S:
            return None
        record = self._boot_record(self._device)
        if not record or bytes.fromhex(record["key"]) == self._key:
            return None
        return bytes.fromhex(record["key"]), record

    def _take_boot_agent(self, key, record, status):
        """The camera restarted and its own boot agent answered: it is the one in use now (status only), with no SSH.
        Controls that were on go on again only through a new agent with a fresh key (this one steers nothing)."""
        self._boot_probe = None
        self._key = key
        self._boot_agent = True
        self._fc_conf = record.get("fc") if (status.get("fc") or {}).get("configured") else None
        self._epoch = float(record["made"])
        self._epoch_mono = self._mono() - max(0.0, self._wall() - self._epoch)
        with self._ctl_lock:
            self._seq = boot_seq(self._epoch, self._wall())
            self._sent_count = 0
        self._zone_seq = self._seq
        self._counts = []
        self._fc_wait_until = 0.0
        self._fc_wait_why = ""
        self._started_at = time.monotonic()
        self._running_fs = None
        self._fc_restart()
        self._store_session()
        camera_journal.note(self._host, "агент: камера перезапустилась, її власний агент уже відповідає", "так")
        if self._enabled:
            self._live = False
            QTimer.singleShot(0, self._controls_back)

    def _controls_back(self):
        """The controls were on when the camera restarted: a new agent with them (the boot agent, status only, goes)."""
        if self._enabled and self._boot_agent and not self._busy:
            self._install(None, control=True, kill=True)

    def _resume_secret(self, create=True) -> bytes | None:
        """This station's own secret the session file's key is wrapped with (Credential Manager; made once)."""
        if self._secret is None and self._vault is not None:
            try:
                raw = self._vault.get(RESUME_SECRET)
                if (not raw or len(bytes(raw)) != 32) and create:
                    raw = self._random(32)
                    self._vault.put(RESUME_SECRET, raw)
                self._secret = bytes(raw) if raw and len(bytes(raw)) == 32 else None
            except Exception:  # noqa: BLE001 - no Credential Manager: the file names the owner, no key in it
                self._secret = None
        return self._secret

    def _stored_session(self) -> dict:
        if self._vault is None:
            return {}
        try:
            raw = self._vault.get(VAULT_KEY)
            record = json.loads(bytes(raw).decode()) if raw else {}
            bytes.fromhex(record["key"])
            return record if isinstance(record, dict) else {}
        except Exception:  # noqa: BLE001 - nothing stored, or broken
            return {}

    def _forget_session(self):
        if self._vault is None:
            return
        try:
            self._vault.delete(VAULT_KEY)
        except Exception:  # noqa: BLE001 - nothing stored
            pass

    def _park(self) -> bool:
        """The station quits on the known ground (owner 2026-12-16): its agent stays on the camera with the controls off
        (as after «Вийти»), its key in Credential Manager; the next start takes it back at once (a full frame in
        milliseconds, the flight controller's data at once) instead of starting a new one over SSH (~4 s to the first
        picture, ~11 s to the flight controller). Not without Credential Manager, nor when the controls cannot go off
        without a restart (an agent started without the switch): then it is stopped as before."""
        host = self._host
        if not self._session or not host or not self._key or self._vault is None:
            return False
        if self._enabled and not (self._live and self._status.get("switchable")):
            return False
        if self._enabled:
            self._control_off_live()  # the controls' bit off by this status request; the agent stays
        self._store_session(parked=True)
        self._stop_sending()
        camera_journal.note(host, "агент: станція закрилась на землі — агент лишився без керування", "так")

        def park():
            try:
                with self._shell_for(host) as shell:
                    shell.run(PARK)
            except Exception:  # noqa: BLE001 - the camera may be gone already: its session says control as it was
                pass

        if not self._run_async:
            park()
            return True
        worker = threading.Thread(target=park, name="agent-park", daemon=True)
        worker.start()
        worker.join(CLOSE_STOP_S)
        return True

    def _parked(self, device) -> bool:
        record = self._stored_session()
        return record.get("parked") is True and record.get("device") == device

    def _adopt(self, device, host, record=None) -> bool:
        """The station starts again while its agent may still steer the drone (it closed or crashed in flight): the
        stored key is used at once and the controls go on (no arm check: this goes on, it is not a new switch-on). The
        agent has ADOPT_S to answer; if not, the usual rules (an agent maybe in the air is left alone). record: the key
        read from the camera (READ_SESSION) when Credential Manager had none."""
        if record is None:
            self._adopt_tried = device
            record = self._stored_session()
        if record.get("device") != device:
            return False
        # Parked at a quit on the ground (_park): status only, nothing held, the controls as at any flight start.
        parked = record.get("parked") is True and not self._steering
        self._device = device
        self._host = host
        self._key = bytes.fromhex(record["key"])
        self._fc_conf = record.get("fc")
        self._running_fs = record.get("failsafe")
        self._epoch = float(record.get("epoch") or 0.0)
        elapsed = max(0.0, self._wall() - self._epoch)
        try:
            mono = float(record["mono"])
        except (KeyError, TypeError, ValueError):
            mono = None  # read from the camera (its own clock gave the epoch), or an older record
        if mono is not None and 0.0 < mono <= self._mono():
            elapsed = max(elapsed, self._mono() - mono)  # the wall clock set back since: the monotonic one counts
        self._epoch_mono = self._mono() - elapsed
        # The agent only takes numbers above the last it saw: the first session counted ≤ 1000 a second.
        with self._ctl_lock:
            self._seq = min(int(elapsed * 1000) + 1000, SEQ_MAX)
            self._sent_count = 0
        self._zone_seq = self._seq
        self._session = True
        self._reader = False
        self._pilot_seen = self._claim = self._offer = None
        self._started_at = time.monotonic()
        self._status = {}
        self._sent_count = 0
        self._counts = []
        self._open_socket()
        self._status_timer.start()
        self._read_timer.start()
        self._adopting_until = time.monotonic() + (PARK_ADOPT_S if parked else ADOPT_S)
        self._adopt_late = 0
        self._adopt_parked = parked
        # Reopened on the home screen: the frames wait for this camera's flight screen (the failsafe goes on).
        self._hold_frames = not parked and getattr(self._devices, "activeId", "") != device
        if self._hold_frames:
            self._resume = device
            self._resume_told = False
            self._peek(device)
        if record.get("control") != "0" and not parked:  # an agent started with control=0 only reports
            self._control_on(live=True)
        self._ask_status()
        return True

    def _adopt_failed(self):
        if self._adopt_boot is not None:
            # No agent answers the boot key (an image without the boot start, another station's config): as before.
            self._adopt_boot = None
            self._adopt_parked = False
            self._adopting_until = 0.0
            self._stop_sending()
            self._next_try = 0.0
            QTimer.singleShot(0, self._ensure)
            return
        if self._adopt_parked:
            # The parked agent is gone (the camera restarted meanwhile): the usual start, nothing that may steer.
            self._adopt_parked = False
            host = self._host
            self._adopting_until = 0.0
            self._stop_sending()
            self._forget_session()
            self._next_try = 0.0
            camera_journal.note(host, "агент: залишеного агента вже немає — запускаю новий", "так")
            QTimer.singleShot(0, self._ensure)
            return
        self._adopting_until = 0.0
        if self._hold_frames:
            self._hold_frames = False
            self._resume = ""
            self._peek("")
        camera_journal.note(self._host, "агент: станція повернулась, керування продовжити не вдалося", "ні")
        self._stop_sending()
        self._note_steering(True)  # still maybe steering: never killed while the drone may fly
        self._next_try = 0.0

    def close(self):
        """The station quits. On the known ground its agent is parked (status only, its key kept: _park) for a quick
        start next time, or stopped when it cannot be parked; maybe in the air it keeps its failsafe (the station's
        frames stop anyway) and nothing starts it again."""
        if self._reader:  # another station's agent: nothing is done on the camera
            self._ensure_timer.stop()
            self._stop_sending()
            self._reader = False
            return
        was_on, running = self._enabled, self._session
        armed = self._armed()
        self._ensure_timer.stop()
        flying = was_on and armed
        if not flying and self._park():
            return
        self._stop_sending()
        # Maybe in the air (armed or not known, owner 2026-12-10): nothing is done on the camera — the agent goes to its
        # failsafe as on any link loss and waits; its key stays in Credential Manager for the station's next start.
        # An agent whose key is lost may still be the one that steered: the next start looks at it the same careful way.
        self._note_steering(flying or bool(self._orphan and self._steering and not running))
        if flying:
            return
        self._forget_session()
        host = self._host
        if not running or not host:
            return

        def stop_agent():
            try:
                with self._shell_for(host) as shell:
                    shell.run(STOP)
            except Exception:  # noqa: BLE001 - the camera may be gone already
                pass

        if not self._run_async:
            stop_agent()
            return
        # Code audit 2.1.26 (C3): an SSH login to a camera that is gone waited up to ~10 s and the station's quit with it.
        # The quit waits CLOSE_STOP_S at most; an agent not stopped by then only goes to its failsafe (no frames come).
        worker = threading.Thread(target=stop_agent, name="agent-stop", daemon=True)
        worker.start()
        worker.join(CLOSE_STOP_S)
