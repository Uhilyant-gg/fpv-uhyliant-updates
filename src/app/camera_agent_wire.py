"""Our agent on the camera: constants, the wire format and the pure helpers (moved out of camera_agent.py, no change).

The frames, the status parser, the agent's command texts and its config files. Nothing here touches Qt or a socket;
camera_agent.py re-exports every name, so `camera_agent.X` keeps working for the station and the tests."""

from __future__ import annotations

import hashlib
import hmac
import os
import re
import socket
import struct
import time
import urllib.parse
from pathlib import Path

import camera_metrics
import camera_temp
import fc_link as fc_link_mod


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
# «Пульт» → «Якщо зв’язок зник»: the running agent still has the one before (camera_agent.message).
FAILSAFE_LATER = "Новий вибір діятиме, коли керування ввімкнеться знову."
NOT_CONNECTED = "Камера не підключена."
ANSWER_MAX_AGE = 1.5  # s: an older status = «камера не відповідає» on the OSD
NUMBERS_MAX_AGE = (
    8.0  # s: the camera ⚙ keeps the last numbers this long when a status is late (2.1.40: «—» flickered over WireGuard)
)
SILENT_REASON = "прошивка камери не відповідає"
LOSS_WINDOW = 10  # status answers (≈5 s) the loss of control frames is counted over
LOSS_MIN_SENT = 50  # fewer frames sent in the window: no loss figure yet
AUTO_RETRY_S = 10.0  # the controls did not come on by themselves: looked at again after this
# auto_reason() texts that only mean «not used» (grey in «Обладнання» / «Пульт», never amber): no radio on this PC,
# the drone's own receiver in charge, another station is the pilot.
HOME_OFF = "вмикається лише в польотному екрані"
NOT_USED = ("пульт не підключено", HOME_OFF)
NOT_USED_PREFIXES = ("на польотнику свій приймач на зв’язку", "керує ")
# The flight screen is open, the radio is ready, but the drone does not listen to it (camera_agent.control_off): red or
# amber in the message line, on «Обладнання» and in its «Пульт» row; ``brief`` ≤ 26 characters (HardwareCheck.shortMax).
ARM_UP_REASON = "вимкніть ARM тумблером на пульті: з увімкненим ARM керування не вмикається"
CONTROL_ARM_UP = {
    "key": "arm",
    "level": "bad",
    "text": "Керування вимкнено: вимкніть ARM тумблером на пульті",
    "brief": "вимкніть ARM на пульті",
    "todo": "Поки ARM на пульті увімкнено, дрон не слухає пульт. Вимкніть ARM тумблером — керування ввімкнеться саме.",
}
# This station only watched the drone when the camera restarted, and the station that steered it did not come back.
FORMER_READER_REASON = "дроном керувала інша станція: щоб керувати звідси, вийдіть і почніть політ знову"
CONTROL_FORMER_READER = {
    "key": "reader",
    "level": "bad",
    "text": "Керування вимкнено: дроном керувала інша станція",
    "brief": "почніть політ знову",
    "todo": "Якщо тепер керуєте ви — натисніть «Вийти» і знову «Почати політ».",
}
# The flight controller's port is too slow for 50 frames of channels a second (slow_port).
SLOW_PORT_REASON = "порт польотника заповільний для керування ({baud}): поставте в польотнику 115200"
CONTROL_SLOW_PORT = {
    "key": "slow",
    "level": "bad",
    "text": "Керування вимкнено: порт польотника заповільний ({baud})",
    "brief": "порт польотника: 115200",
    "todo": "Поставте в налаштуваннях польотника швидкість цього порту 115200. Станція побачить її сама.",
}
# The controller talks to the camera only over CRSF: its arm state is never told there, so the controls cannot come on.
CRSF_ONLY_REASON = "польотник на зв’язку лише через CRSF: під’єднайте до камери ще його UART з MSP або MAVLink"
CONTROL_CRSF_ONLY = {
    "key": "crsf",
    "level": "bad",
    "text": "Керування вимкнено: польотник не каже, чи увімкнені мотори",
    "brief": "потрібен UART з MSP",
    "todo": "Через CRSF польотник цього не передає. Під’єднайте до камери ще його UART з MSP або MAVLink.",
}
# The ban is over and the station still sends the ARM switch off: the pilot's own was not lowered since (arm_block.ArmHold).
CONTROL_ARM_HELD = {
    "key": "held",
    "level": "warn",
    "text": "ARM ще вимкнено станцією: тумблер ARM на пульті лишився увімкненим",
    "brief": "вимкніть ARM на пульті",
    "todo": "Причина заборони минула. Вимкніть ARM тумблером на пульті й увімкніть знову — тоді дрон заармиться.",
}
CONTROL_PREARM_HELD = {  # the same, but only the PREARM switch is still up
    **CONTROL_ARM_HELD,
    "text": "ARM ще вимкнено станцією: тумблер PREARM на пульті лишився увімкненим",
    "brief": "вимкніть PREARM на пульті",
    "todo": "Причина заборони минула. Вимкніть PREARM тумблером на пульті — тоді ARM знову працюватиме.",
}
CONTROL_NOT_TAKEN = {
    "key": "takes",
    "level": "bad",
    "text": "Дрон не слухає пульт",
    "brief": "дрон не слухає пульт",
}
# The controls wait this long at most for the controller to name its ARM switch. It is asked for that first (msp_runtime
# POLL_FIRST, fc_link PARAM_ORDER: under a second as a rule); 3 s ended before the answer came (bench 2.1.46, bug 1).
ARM_MAP_WAIT_S = 6.0
# Meanwhile the drone does not listen to the radio: «Обладнання» says it is still checking, never «усе працює».
CONTROL_MAP_WAIT = {
    "key": "map",
    "level": "unknown",
    "text": "Керування ще не ввімкнено: станція дізнається, який тумблер вмикає ARM",
    "brief": "перевіряю тумблер ARM",
    "todo": "Нічого робити не треба: це кілька секунд.",
}
SWITCH_MAP_PROTOCOLS = ("MSP", "MAVLINK")  # the controller can name its switches there (fc_switches)
ARM_LOOK_S = 3.0  # controls already on when the flight screen opens: this long at most to learn whether the drone flies
# The ARM switch raised while the camera restarts (camera_agent._arm_guard, bench 2.1.47, bug 2).
ARM_QUIET_S = (
    1.0  # no word from the camera this long (two status answers and the controller's data): it takes no frames
)
ARM_ANSWER_S = 2.0  # a «disarmed» this long after a frame with ARM up: made after the controller took that frame
ARM_WORD_S = (
    4.0  # «disarmed» may be this old when it is read (MSP / MAVLink keep it 3 s): an ARM sent since may be newer
)
RADIO_GAP_S = (
    1.0  # no channels from the radio this long: an ARM switch up in the first ones may have been raised meanwhile
)
ARM_WORD_ASKS = 10  # the camera answers this many status requests (5 s) without the arm state: it is not known any more
ADOPT_S = 3.0  # a station started again: the agent left steering has this long to answer with the stored key
# A station closed on the ground leaves its agent parked (status only, owner 2026-12-16 «Автоперевірка 2.1.31»: the first
# picture after the station's start took ~4 s, the flight controller 11 s): taken back with the stored key at the next
# start, a full frame in milliseconds. Not answering this long (the camera restarted meanwhile): the usual start.
PARK_ADOPT_S = 1.0
UNPARK_WAIT_S = 3.0  # the controls wait this long for the camera to hear that a parked agent is in use again
# Credential Manager takes only its own prefixes (windows_secret_store._target): «camera-agent/session» was refused, so
# no key was ever kept and a station opened again in flight could not talk to its agent (2.1.15, owner's drone
# 2026-12-11: 73 s after a close the old agent kept running, the station got no status and no FC data for good).
VAULT_KEY = "station/camera-agent-session"
# The facts only: what to do about it, «Обладнання» says for a drone known disarmed (HardwareCheck.grounded).
ORPHAN_TEXT = "прошивка камери не відповідає станції"
# After ADOPT_S this many more asks go unanswered before a resume is given up (a GUI stall at the station's start).
ADOPT_LATE_ASKS = 3
ENSURE_MS = 5000  # how often the station checks that the agent runs on the connected camera (and at once on a new one)
SILENT_S = 20.0  # no status answer this long: the station looks whether the agent still runs
RETRY_UNREACHABLE_S = 5.0  # the camera could not be reached at all (it restarts): tried again this soon
RETRY_FAILED_S = 60.0  # the agent could not be put on the camera: next try after this
PORT_RETRY_S = 15.0  # in the air, an agent without the controller's port is started again no sooner than this
RETRY_RUNNING_S = 30.0  # another agent runs and the drone may be flying: look again after this
# A reader whose agent fell silent (the camera restarted) leaves the camera to the pilot station this long, unless the
# drone is known disarmed (audit 2.1.26 A5); it looks whether the pilot's agent runs again every READER_LOOK_S.
READER_YIELD_S = 90.0
READER_LOOK_S = 5.0
READER_GROUND_S = 20.0  # the same on the known ground: long enough for the pilot station's own start (F7)
STATUS_HEAD = 63
FC_DATA_HEAD = 10
FC_HOLD_S = 0.05  # a piece of the FC's data that overtook a lost one waits this long for it, then goes on
FC_HOLD_MAX = 64  # pieces held at most
FC_FRESH_S = 3.0  # fc_ready: the agent answered this recently, saying it reads the port
# MSP commands that only read the flight controller (the agent keeps the same list: it writes no other).
MSP_READS = frozenset(
    {1, 2, 3, 4, 5, 10, 32, 34, 101, 102, 103, 104, 105, 106, 107, 108, 109, 110, 111, 130, 134, 150, 75}
)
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
# already holds it at that speed. The station finds it with that key at once (no SSH). The controls: since 2.1.47 the
# config says take=1 and that same agent takes them when the station asks, signed with that key (build_take; status only
# until then, one try a start, nobody without the key); an older agent, a refusal or no answer: the station starts its
# own agent with a fresh key, as before. Written only when it changes (the flash), never on an image without BOOT_INIT
# (Uhiles 2.1.33 and older, other firmware: the station starts the agent as before).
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
# The controls to that very agent (owner 2026-12-22: no 1–2 s without controls and telemetry after a camera restart in
# flight; bench 2.1.46, bug 2). «take=1» in BOOT_CONF lets an agent of 2.1.47 and newer give them to the station whose
# key it has, once a start, on one signed request (type 11: build_take) that names the number of this start (its status
# line «uh_take»). From it on both sides use a new key (take_key). Asked a few times, then the station starts its own
# agent over SSH as before (an older agent never says «uh_take»: at once).
TAKE_EVERY_MS = 100
TAKE_WAIT_S = 1.0
# The agent in use named its start and is silent this long: a status request tagged with the key itself goes out beside
# the usual one (start_key); HELLO_KEPT of their numbers are remembered for the answer.
HELLO_AFTER_S = 0.6
HELLO_KEPT = 8
BOOT_PROBE_S = 1.0  # the agent in use silent this long (the camera restarts): the boot key is tried too
BINARY = Path(__file__).resolve().parent / "agent" / "uhagent-armv7"
FAILSAFE_MODES = ("stop", "hold", "values")  # the agent's numbering (its status answer)
# What the station offers: «Задані положення» is gone (owner 2026-12-10); an old saved «values» reads as «stop».
STATION_FAILSAFES = ("stop", "hold")
# «Тримати останні команди» (owner, 2026-12-10): how long the agent keeps the last channels after the link is gone
# (after the 0.5 s timeout), typed by the pilot in seconds; 3 s recommended. Up to 600 s since 2026-12-24 (owner). An older
# agent knows HOLD_OLD_MAX_S at most and refuses the controls with more: it is never told more in its own field, the longer
# time goes beside it (value 13, hold_long_ms=), where only an agent that knows it looks (uhagent.c hold_of).
HOLD_DEFAULT_S = 3.0
HOLD_MIN_S = 0.5
HOLD_MAX_S = 600.0
HOLD_OLD_MAX_S = 10.0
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
# An agent that may be steering the drone: never the one the image started at boot (S97uhagent: status only;
# once it took the controls, build_take, it names itself uhagent.conf and counts as one that may steer).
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
# The next agent's, put there before START takes the running one's place (its kill, then this name): a link that breaks in
# between leaves the running agent with its own file, or nobody could ever take it back.
SESSION_NEXT = "/tmp/uhagent.session.next"
# The agent's own word: the camera's uptime at the last signed request of any station (uhagent.c heard_note, every 5 s).
HEARD = "/tmp/uhagent.heard"
RESUME_SECRET = "station/agent-resume-secret"
WRAP_LABEL = b"uhagent-session"
# The session file, only while the agent it belongs to runs (our pid file, the agent's own command line), and the
# camera's clock: the resumed session's numbers start past everything the old one can have sent.
READ_SESSION = (
    f"p=$(cat {PID_FILE} 2>/dev/null); c=$(tr '\\000' ' ' < /proc/$p/cmdline 2>/dev/null); "
    f'case "$c" in *--scan-fc*) ;; *uhagent*) cat {SESSION} 2>/dev/null; sed -n "s/^at=/heard=/p" {HEARD} 2>/dev/null ;; '
    'esac; echo now=$(cut -d. -f1 /proc/uptime)'
)


# Start: the agent reads its config once, then the config (with the key) is deleted; SESSION (put beside it) gets the
# camera's clock at the start. No init script.
def start_text(program: str = AGENT) -> str:
    return (
        f"{KILL_AGENTS}; mv -f {SESSION_NEXT} {SESSION}; rm -f {INIT}; sleep 1; "
        f"start-stop-daemon -S -b -q -m -p {PID_FILE} -x {program} -- {CONF}; sleep 1; "
        f"rm -f {CONF}; echo started=$(cut -d. -f1 /proc/uptime) >> {SESSION}; {AGENT_RUNS}"
    )


START = start_text()
ROM_START = start_text(ROM_AGENT)  # the image's own agent, while /usr/bin/uhagent still shows a removed copy
# The flight controller's port has to wait (a young or busy camera, fc_link.speed_once): the agent starts without it
# and without the controls; the station puts the port in once the camera has settled.
_NO_FC_SED = "sed -i -e '/^port=/d' -e '/^baud=/d' -e '/^protocol=/d' -e 's/^control=.*/control=0/'"
NO_FC = f"{_NO_FC_SED} {SESSION_NEXT} 2>/dev/null; {_NO_FC_SED} {CONF}"
# Before it: own_agent_only, and the files of a start that broke off (camera_agent._drop_own_files: never another station's).
STOP = f"{KILL_AGENTS}; rm -f {INIT} {PID_FILE} {SESSION}; true"
# The station quits on the ground: its agent stays (status only); the camera's session says «no controls», so another
# station may replace it once nobody talks to it any more (agent_guard). Taken back by its own station: unpark_command.
PARK = f"[ -f {SESSION} ] && sed -i 's/^control=.*/control=0/' {SESSION}; true"


def own_agent_only(me: str, name: str) -> str:
    """Shell text before STOP or PARK, in the same command: it ends here, with nothing done, when the agent is another
    station's by now. A slow login of a station that quits or opens another camera may reach this one after another
    station took the drone: that one's flying agent would be killed, or marked as parked.

    The agent's own word comes first (it names its pilot the moment that changes; 2.1.54); the new pilot writes the
    session's owner over a login of its own, maybe seconds later. Without a fresh word the session's owner counts.
    Nothing either while another station is putting its agent there (CLAIM): the word is the killed agent's for a moment."""
    import shlex

    from camera_outgoing import PILOT_FRESH_S, PILOT_NOTE

    return (
        f"uh_own={shlex.quote(me)}; uh_name={shlex.quote(name)}; "
        'uh_v() { sed -n "s/^$1=//p" "$2" 2>/dev/null | tail -n 1; }; '
        f"uh_p=$(uh_v pilot {PILOT_NOTE}); uh_t=$(uh_v at {PILOT_NOTE}); uh_now=$(cut -d. -f1 /proc/uptime); "
        f"uh_o=$(uh_v owner {CLAIM}); uh_c=$(uh_v at {CLAIM}); "
        '[ "$uh_p" = 0 ] && uh_p=; '  # a station without a secret of its own: the session's name tells which one
        f'[ -z "$uh_o" ] || [ "$uh_o" = "$uh_own$uh_name" ] || [ $((uh_now - ${{uh_c:-0}})) -gt {CLAIM_S} ] || exit 0; '
        f'if [ -n "$uh_p" ] && [ $((uh_now - ${{uh_t:-0}})) -le {PILOT_FRESH_S} ]; then [ "$uh_p" = "$uh_own" ] || exit 0; '
        f"else uh_o=$(uh_v owner {SESSION}); uh_n=$(uh_v owner_name {SESSION}); "
        '[ -z "$uh_o$uh_n" ] || [ "$uh_o" = "$uh_own" ] || [ -z "$uh_o" -a "$uh_n" = "$uh_name" ] || exit 0; fi; '
    )


# Every station's own note on the camera (camera_guard: is its drone armed), one file a station; the single old file is
# what stations up to 2.1.48 write. Only a note this young counts (the firmware's own rule too).
STATION_NOTE = "/tmp/uh_station"
NOTE_FRESH_S = 60
CLAIM = "/tmp/uhagent.claim"  # which station is starting its agent right now (two at once: agent_guard)
CLAIM_S = 20
GUARD_REFUSED = 7  # agent_guard's exit code


def agent_guard(me: str, name: str, control: bool, left: str = "", known: str = "") -> str:
    """Shell text run right before an agent on the camera is stopped, in the same command as the kill (audit 2.1.48 F1,
    F2: what the camera said in an earlier login no longer counts). It ends the command (GUARD_REFUSED, «uh_refused=…»):

    * foreign: an agent runs there that another station started. Except ``left``: that station's own agent, still marked
      as parked on the ground, whose station has been silent (the caller saw that). The agent's own word counts first
      (PILOT_NOTE: it names its pilot at once; the session's owner is written over a login of the new pilot's, and what
      the caller knew is as old as this login). ``known`` ("*" = whoever): this station was told to be that agent's pilot
      and the note about it may be lost; only for an agent that says no such word (before 2.1.54);
    * armed: another station's fresh note says its drone is armed;
    * starting: another station is starting its agent there right now.

    control=True (this station's own controls come back after a camera restart in flight) looks only at agents that may
    steer: the image's own agent steers nothing, and a reader's note says «armed» about this very flight."""
    import shlex

    from camera_outgoing import PILOT_FRESH_S, PILOT_NOTE

    head = " ".join(
        f"{k}={shlex.quote(v)}"
        for k, v in (("uh_me", me), ("uh_ctl", "1" if control else "0"), ("uh_left", left), ("uh_known", known))
    )
    text = (
        f"{head}; uh_name={shlex.quote(name)}; "
        "uh_no() { echo uh_refused=$1; exit " + str(GUARD_REFUSED) + "; }; "
        'uh_v() { sed -n "s/^$1=//p" "$2" 2>/dev/null | tail -n 1; }; '
        "uh_young() { case \"$1\" in ''|*[!0-9]*) return 1;; esac; [ $((uh_now - $1)) -le $2 ]; }; "
        "uh_now=$(cut -d. -f1 /proc/uptime); "
        f'if [ -n "$({STEERING_PIDS if control else AGENT_PIDS})" ]; then '
        f"uh_p=$(uh_v pilot {PILOT_NOTE}); uh_young \"$(uh_v at {PILOT_NOTE})\" {PILOT_FRESH_S} || uh_p=; "
        '[ "$uh_p" = 0 ] && uh_p=; '  # a station without a secret of its own: the session's name tells which one
        f"grep -q '^pilot=' {PILOT_NOTE} 2>/dev/null && uh_known=; "
        f'if [ -n "$uh_p" ] && [ "$uh_p" != "$uh_me" ]; then '
        f'[ "$uh_p" = "$uh_left" ] && [ "$(uh_v control {SESSION})" = 0 ] || uh_no foreign; '
        'elif [ -z "$uh_p" ] && [ "$uh_known" != "*" ]; then '
        f"uh_o=$(uh_v owner {SESSION}); uh_n=$(uh_v owner_name {SESSION}); uh_w=${{uh_o:-$uh_n}}; "
        'if [ -n "$uh_w" ] && [ "$uh_o" != "$uh_me" ] && { [ -n "$uh_o" ] || [ "$uh_n" != "$uh_name" ]; } '
        '&& [ "$uh_w" != "$uh_known" ]; then '
        f'[ "$uh_w" = "$uh_left" ] && [ "$(uh_v control {SESSION})" = 0 ] || uh_no foreign; fi; fi; fi; '
    )
    if not control:
        text += (
            f"for uh_f in {STATION_NOTE} {STATION_NOTE}.*; do "
            f'case "$uh_f" in *.new|{STATION_NOTE}.$uh_me) continue;; esac; '
            '[ -f "$uh_f" ] && [ "$(uh_v armed "$uh_f")" = 1 ] && [ "$(uh_v id "$uh_f")" != "$uh_me" ] '
            f'&& uh_young "$(uh_v at "$uh_f")" {NOTE_FRESH_S} && uh_no armed; done; '
            f'uh_c=$(uh_v owner {CLAIM}); [ -n "$uh_c" ] && [ "$uh_c" != "$uh_me$uh_name" ] '
            f'&& uh_young "$(uh_v at {CLAIM})" {CLAIM_S} && uh_no starting; '
        )
    return text + f'printf "at=%s\\nowner=%s\\n" "$uh_now" "$uh_me$uh_name" > {CLAIM}'


def guard_said(code, out) -> str:
    """Why agent_guard ended the command ("" = it did not)."""
    if code != GUARD_REFUSED:
        return ""
    found = re.search(r"^uh_refused=(\w+)", str(out or ""), re.M)
    return found.group(1) if found else ""


def unpark_command(me: str) -> str:
    """A parked agent taken back by its own station may steer again: the camera's session says so before the controls go
    on (audit 2.1.48 F1: «control=0» stayed there and the next station took a flying agent for a parked one)."""
    return (
        f"uh_unpark={me}; grep -qx owner={me} {SESSION} && sed -i 's/^control=0$/control=2/' {SESSION} "
        f"&& grep -qx control=2 {SESSION}"
    )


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
    flight: bool = False,
) -> bytes:
    """A status request: the spares for the video in % (0 = none), whether the flight controller's data are wanted
    (bit 0), for an agent started with control=2, whether the controls are on (bit 1), and whether the main video may
    pause (bit 2: the home screen, no flight; agents from 2026-12-16 keep the pause only while these requests come), and whether this station's flight is open (bit 3: the image's own agent does not know
    who flies after a camera restart, agents from 2.1.54). With ``video`` (the presets
    on the camera, owner 2026-12-09): the chosen preset's number (0 none, 1 «Авто», 2…10 the keys 2…9 and 0, 11 the
    pilot's own values), the link's last second as the station saw it (losses ×100 %, uneven arrival ms, ping ms or
    0xFFFF, flags: bit 0 measured, bit 1 the video is lost, bit 3 camera 2 is on the pilot's full screen, bit 2 numbered with that second's own number 0…255 in bits
    8–15: the request goes 2×/s and on every path probed, «Авто» on the camera judges each second once — audit 2.1.37
    Є; older agents read the bits they know) and the pilot's own kbps, fps, width, height."""
    pct = max(0, min(50, int(fec_pct)))
    flags = (1 if fc_data else 0) | (2 if control else 0) | (4 if pause_video else 0) | (8 if flight else 0)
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
            (1 if report else 0)
            | (2 if report.get("lost") else 0)
            | _second_flags(report)
            | (8 if video.get("cameraTwoBig") else 0),
            *(_u16(v) for v in own[:4]),
        ]
        values += [0] * (4 - len(own[:4]))
    if hold_ms is not None:
        values.append(_u16(hold_ms, 0, int(HOLD_OLD_MAX_S * 1000)))
    longer = hold_long_ms(hold_ms)
    if follow_port or longer:
        # (value 12, agents with «uh_roam») the camera's video goes to the address this request comes from, this port (0 =
        # none given).
        values.append(_u16(follow_port, 0, 0xFFFF))
    if longer:
        values.append(longer // 100)  # value 13, in 0.1 s
    body = b"UH" + bytes([VERSION, 2]) + struct.pack(f"<IB{len(values)}H", seq & 0xFFFFFFFF, len(values), *values)
    return body + mac(key, body)


def hold_long_ms(hold_ms: int | None) -> int:
    """The hold time an older agent does not know (over HOLD_OLD_MAX_S), kept to HOLD_MAX_S and to 0.1 s; 0 = not longer."""
    longer = min(int(hold_ms or 0), int(HOLD_MAX_S * 1000)) // 100 * 100
    return longer if longer > HOLD_OLD_MAX_S * 1000 else 0


def _second_flags(report: dict) -> int:
    """Bit 2 and the second's number in bits 8–15 when the figures carry one (CameraAgent.set_video_report)."""
    second = report.get("second") if report else None
    if second is None:
        return 0
    return 4 | (int(second) & 0xFF) << 8


PRESETS_TEXT_MAX = 510  # bytes of the presets' table in one packet (255 values)

# Group stations and ONE pilot (owner 2026-12-11, «А»): every station that opens a camera already flown by another one
# puts a key of its own on the camera (KEYS_DIR, its own SSH login = group membership) and reads the agent's status only.
# The drone changes hands only (a) when the pilot offers it (type 7) and that station accepts within OFFER_S (type 10),
# or (b) when a station whose radio works takes it (type 8) after the pilot's station was wholly silent for TAKEOVER_S, or is
# on the line but sent no channels for TAKEOVER_IDLE_S (audit 2026-12-31, M2; an agent before 2.1.54 knows only the silence),
# or (c) when a station opens its flight (type 9) while the pilot's one sits on its home screen with the drone disarmed
# (owner 2026-12-31: the pilot is who opened the flight; an older agent ignores it): the AGENT checks all of it, so no
# station can grab a drone that is being steered. The failsafe meanwhile is the pilot's own one, unchanged.
KEYS_DIR = "/tmp/uhagent.keys"
OFFER_KIND, TAKE_KIND, OPEN_KIND, ACCEPT_KIND = 7, 8, 9, 10
CONTROLS_KIND = 11  # the controls to the agent the image started at boot (build_take)
SEQ_MAX = 0xFFFFFFFF - 1_000_000  # a resumed count never wraps (the agent compares 32-bit numbers)
OFFER_S = 15.0
OFFER_RESEND_S = 5.0  # a cancelled offer is sent again for this long while the agent still shows it
TAKEOVER_S = 20.0  # the owner's choice, 2026-12-31: one time for both cases (it was 10 and 30 s)
TAKEOVER_IDLE_S = TAKEOVER_S
PARKED_S = 10.0  # an agent its own station left parked on the ground, silent this long: another station starts its own
PILOT_STATE_S = 3.0  # the pilot silent, or not steering, this long: said on the reader's screen
READER_ASK_S = 3.5  # the pilot silent, or not steering, this long: a reader asks the flight controller itself (the agent: TAKEOVER_MS / 6)
CLAIM_REPEAT_S = 0.4  # accept / take goes again with the next status request (one comes every STATUS_MS)
ASKED_S = 15.0  # the first press on a question of arm_block.Ask counts for so long
NAMES_WAIT_S = 5.0  # «Забрати» waits this long for the names of the drone's switches, then it asks
GROUND_WORD_S = 60.0  # «disarmed» was the last word so lately: an ARM that is up may start the motors on the ground
ASK_READ_S = 1.0  # a second press sooner is a double click, not an answer
ACCEPT_WAIT_S = 3.0  # accepted / taken but the agent still names another pilot after this: given up
_PILOT_LINE = re.compile(r"^uh_pilot ([0-9a-f]{1,16}) (-?\d+) (\S+)$", re.M)
_STEER_LINE = re.compile(r"^uh_steer (-?\d+)$", re.M)
_READER_LINE = re.compile(r"^uh_reader ([0-9a-f]{1,16}) (-?\d+) (\S+)$", re.M)
_OFFER_LINE = re.compile(r"^uh_offer ([0-9a-f]{1,16}) (-?\d+)$", re.M)
_CHANGES_LINE = re.compile(r"^uh_changes (\d+)$", re.M)
NAME_SEP = "\x1f"  # «station<SEP>pilot» in one slot name


def taken_by_time(silent: float, idle: float | None) -> bool:
    """The agent's rule (pilot_left in uhagent.c): may a station take the drone when the pilot's one has said nothing for
    ``silent`` s and has not steered for ``idle`` s (None: the agent does not say it, or it does not count here)?"""
    return silent >= TAKEOVER_S or (idle is not None and idle >= TAKEOVER_IDLE_S)


def build_offer(seq: int, target_id: str, key: bytes) -> bytes:
    """The pilot offers the drone to a reader (its id), or takes the offer back (empty id)."""
    raw = "".join(c for c in str(target_id or "").lower() if c in "0123456789abcdef")[:16].encode("ascii")
    if len(raw) % 2:
        raw += bytes(1)
    body = b"UH" + bytes([VERSION, OFFER_KIND]) + struct.pack("<IB", seq & 0xFFFFFFFF, len(raw) // 2) + raw
    return body + mac(key, body)


def build_claim(seq: int, kind: int, key: bytes, hold_ms: int | None = None) -> bytes:
    """A reader accepts the drone offered to it (ACCEPT_KIND) or takes it from a silent pilot (TAKE_KIND), or
    says that its flight is open (OPEN_KIND). ``hold_ms``:
    its own «Тримати» goes with it, so its very first channels are held for its time, not the former pilot's (the agent
    reads it as in a status request: up to HOLD_OLD_MAX_S in ms, a longer one in 0.1 s; an older agent ignores both)."""
    if kind not in (TAKE_KIND, OPEN_KIND, ACCEPT_KIND):
        raise ValueError(kind)
    values = []
    if hold_ms is not None:
        values = [_u16(hold_ms, 0, int(HOLD_OLD_MAX_S * 1000)), hold_long_ms(hold_ms) // 100]
    body = b"UH" + bytes([VERSION, kind]) + struct.pack(f"<IB{len(values)}H", seq & 0xFFFFFFFF, len(values), *values)
    return body + mac(key, body)


def start_key(key: bytes, nonce: str) -> bytes:
    """The key for one start of the agent (direct tunnels, PR 3; uhagent.c «struct slot»). An agent that was told
    ``start=1`` says its start's own number in every status answer (line «uh_start») and takes this station's packets only
    with this key; a status request tagged with the key itself is a «hello»: answered, and nothing else. So a packet
    recorded before the camera restarted is worth nothing after it."""
    return hmac.new(key, b"uh-start" + nonce.encode(), hashlib.sha256).digest()[:16]


def take_key(key: bytes, nonce: str, salt: bytes) -> bytes:
    """The key both sides use once the camera's own agent has taken the controls (never the boot key again)."""
    return hmac.new(key, b"uh-take" + nonce.encode() + salt, hashlib.sha256).digest()[:16]


def take_text(nonce: str, salt: bytes, link: dict, failsafe: str, hold_ms: int, wkey: str) -> str:
    """What the camera's own agent needs for the controls: the lines config_text gives an agent the station starts."""
    conf = config_text(link, bytes(16), failsafe, [], switchable=True, control=False, hold_ms=hold_ms).splitlines()
    names = ("port=", "baud=", "protocol=", "rc_", "failsafe=", "timeout_ms=", "hold_ms=", "hold_long_ms=")
    lines = [f"nonce={nonce}", f"salt={salt.hex()}", *(x for x in conf if x.startswith(names)), f"wkey={wkey}"]
    return "\n".join(lines) + "\n"


def build_take(seq: int, text: str, key: bytes) -> bytes:
    data = text.encode()
    data += b"\0" * (len(data) % 2)
    if len(data) > 510:
        raise ValueError("take request too long")
    body = b"UH" + bytes([VERSION, CONTROLS_KIND]) + struct.pack("<IB", seq & 0xFFFFFFFF, len(data) // 2) + data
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
    steer = _STEER_LINE.search(metrics)
    return {
        "pilot": pilot,
        "steerMs": max(0, int(steer.group(1))) if steer else None,  # since the pilot's last channels; None: not said
        "readers": readers,
        "offer": {"to": offer.group(1), "leftMs": max(0, int(offer.group(2)))} if offer else None,
        "changes": int(changes.group(1)) if changes else 0,
    }


def node_line(node: str) -> str:
    """«node=<the station's place in its group>» for the agent, '' when it has none: the camera names a station it
    takes away by it (uhwg take_away), so the agent can forget that station's controls key."""
    import re

    return f"node={node}\n" if re.fullmatch(r"[0-9a-f]{10}", str(node or "")) else ""


def join_command(owner_id: str, key: bytes, name: str, start: bool = False, node: str = "") -> str:
    """A reader's key for the agent (KEYS_DIR, root only, read once and deleted by the agent). start: as config_text's;
    node: see node_line."""
    import shlex

    text = f"id={owner_id}\nkey={key.hex()}\nname={name}\n" + ("start=1\n" if start else "") + node_line(node)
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


# ArduPilot parameter READS (audit 2.1.37 Є), in the same type-4 packet as the MSP questions: id MAV_PARAM_BASE + the
# index into fc_switches.MAV_PARAM_NAMES (= uhagent.c MAV_PARAMS); the agent builds PARAM_REQUEST_READ by that name.
# An older agent refuses these ids (nothing written): the parameters then stay unknown, as before.
MAV_PARAM_BASE = 0x100


def build_param_ask(seq: int, indexes, key: bytes) -> bytes:
    """Up to 8 ArduPilot parameters to read, by their index in MAV_PARAM_NAMES (never a write)."""
    from fc_switches import MAV_PARAM_NAMES

    ids = [int(i) for i in list(indexes)[:8]]
    if not ids or any(not 0 <= i < len(MAV_PARAM_NAMES) for i in ids):
        raise ValueError(f"not a parameter the station reads: {ids!r}")
    ids = [MAV_PARAM_BASE + i for i in ids]
    body = b"UH" + bytes([VERSION, 4]) + struct.pack(f"<IB{len(ids)}H", seq & 0xFFFFFFFF, len(ids), *ids)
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
_HOLD_LINE = re.compile(r"^uh_hold (\d{1,9})$", re.M)
_HELD_LINE = re.compile(r"^uh_held (\d{1,9})$", re.M)
_TAKE_LINE = re.compile(r"^uh_take ([0-9a-f]{32})$", re.M)
_START_LINE = re.compile(r"^uh_start ([0-9a-f]{32})$", re.M)
# «uh_armed 1|0|u»: what the flight controller itself says, read by the agent from the data it carries (u: unknown).
_ARMED_LINE = re.compile(r"^uh_armed ([01u])$", re.M)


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
        # The hold time in use, said by an agent that takes up to HOLD_MAX_S; None = an older one, HOLD_OLD_MAX_S at most.
        "holdMs": int(m.group(1)) if (m := _HOLD_LINE.search(metrics)) else None,
        # After a change of pilot, until the new one's first channels: the former pilot's sticks and their own time.
        "heldMs": int(m.group(1)) if (m := _HELD_LINE.search(metrics)) else None,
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
        # The camera's own agent (started at boot) can take the controls: the number of its start (build_take).
        "take": m.group(1) if (m := _TAKE_LINE.search(metrics)) else "",
        "start": m.group(1) if (m := _START_LINE.search(metrics)) else "",
        "fcArmed": {"1": True, "0": False}.get(m.group(1)) if (m := _ARMED_LINE.search(metrics)) else None,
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
# No status answer for so long (two lost in a row) = a cut for rc_readback: longer than its window of sent frames.
JUDGE_CUT_S = 1.3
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
    start: bool = False,
    node: str = "",
) -> str:
    """The agent's config. start: this station knows «a key of its own per start» (start_key); the station always says
    so (camera_agent.py, boot_text), an older agent skips the line. link: the flight controller's port (read on the station's request; written only with
    control, and MSP read questions). control needs an MSP or MAVLink link. ours: a camera with our own firmware (the
    bridge to its encoder, the bitrate counted by the agent)."""
    link = fc_conf(link)
    steer = rc_of(link) is not None
    control = bool(control and steer)
    # switchable: started with the controls OFF, switched on and off by the station's signed status request (no
    # restart: real camera 2026-12-08, every restart touched the flight controller's port and the camera hung).
    mode = 1 if control else (2 if switchable and steer else 0)
    lines = [f"udp={UDP_PORT}", f"key={key.hex()}", f"control={mode}"] + (["start=1"] if start else [])
    if owner_id:  # the starting station = the first pilot (group stations, owner 2026-12-11)
        lines += [f"id={owner_id}", f"name={''.join(c for c in name if c not in chr(10) + chr(13))[:60]}"]
        lines += [node_line(node).strip()] if node_line(node) else []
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
        f"hold_ms={_u16(hold_ms, 0, int(HOLD_OLD_MAX_S * 1000))}",
    ]
    if hold_long_ms(hold_ms):
        lines.append(f"hold_long_ms={hold_long_ms(hold_ms)}")
    if ours:
        lines += [f"encoder={OWN_ENCODER}", "watch=1"]
        pins = [x for x in (ircut_pins or []) if isinstance(x, int) and not isinstance(x, bool) and 0 <= x < 512]
        if len(pins) == 2 and pins[0] != pins[1]:
            lines.append(f"ircut={pins[0]},{pins[1]}")
    if values:
        lines.append("fs=" + ",".join(str(max(800, min(2200, int(v)))) for v in list(values)[:CHANNELS]))
    return "\n".join(lines) + "\n"


def foreign_text(name: str) -> str:
    return f"камерою керує інша станція («{name}»): цю камеру не чіпаю"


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
    the channels' own one), that this station may give it the controls (take=1; older agents skip the line), and the
    owning station's lines (as in SESSION) the agent ignores."""
    text = config_text(data_part(fc_conf(link)), key, "stop", [], control=False, switchable=False, start=True, **conf)
    return text + "take=1\n" + session_text("", key, secret, station_name)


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
        "silentS": None,  # how long no station has asked this agent anything; None = the camera does not say
    }
    try:
        record["silentS"] = max(0, now - int(values["heard"]))
    except (KeyError, ValueError):
        pass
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


# What 16 channels 50 times a second take, bytes a second (uhagent.c write_msp / write_mavlink / write_crsf, TICK_MS).
RC_BYTES_S = {"MSP": 38 * 50, "MAVLink": 50 * 50, "CRSF": 26 * 50}


def slow_port(link) -> int:
    """The speed of the port the channels go to when it cannot carry them (audit 2.1.48 F6), else 0."""
    rc = rc_of(link)
    return rc["baud"] if rc and rc["baud"] / 10 < RC_BYTES_S.get(rc["protocol"], 0) else 0


def own_receiver(telemetry: dict) -> str:
    """The flight controller hears its own radio receiver (owner 2026-12-10, rule 4): «RSSI 87» / «LQ 100»; "" = no.
    MSP gives RSSI only from a receiver, 0…1023; ArduPilot's from RC_CHANNELS, 0…254 (RADIO_STATUS is a telemetry radio,
    not this). A receiver that tells no RSSI: the controller itself calls it healthy and names its channels (ArduPilot
    counts there only what a receiver gave, never this station's own channels). Over MSP such a receiver is not seen."""
    telemetry = telemetry or {}
    lq = telemetry.get("linkQuality")
    if isinstance(lq, (int, float)) and lq > 0:
        return f"LQ {int(lq)}"
    rssi = telemetry.get("rssi")
    source = telemetry.get("rssiSource")
    top = 254 if source == "RC_CHANNELS" else 1023
    if isinstance(rssi, (int, float)) and 0 < rssi <= top and source in (None, "", "MSP", "RC_CHANNELS"):
        return f"RSSI {int(rssi)}"
    channels = (telemetry.get("rcChannels") or [])[: telemetry.get("rcReceived")]  # None: all of them
    if telemetry.get("rcReceiver") is True and len(channels) >= 4 and all(800 <= c <= 2200 for c in channels[:4]):
        return f"{len(channels)} каналів"
    return ""


def rc_route(link) -> str:
    """«CRSF»: how the channels go, for the pilot (the port is in the developer's report)."""
    rc = rc_of(link)
    return str(rc["protocol"]) if rc else ""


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
    return "швидкість порту польотника вже мінялась після ввімкнення камери: вдруге станція її не змінює."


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
    ]
    if video.get("paused"):  # the camera rests at home: no bitrate, no frames
        return " · ".join([*parts, "відео на паузі"])
    parts += [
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
