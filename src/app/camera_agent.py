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
import json
import logging
import os
import queue
import socket
import struct
import threading
import time
import weakref
from pathlib import Path

import arm_block
import camera_journal
import camera_pace
import fc_advice
import fc_failsafe
from PySide6.QtCore import Property, QObject, QSocketNotifier, Qt, QTimer, Signal, Slot
import fine_timer
import firmware_pin
import fc_link as fc_link_mod
import rc_readback
import stick_axes
import thread_start
import who_flies
from rate_log import RateLog
from json_store import read_json

from camera_agent_wire import (  # noqa: F401 - the whole moved part stays reachable as camera_agent.X
    UDP_PORT,
    STATION_PORT,
    PATH_SILENT_S,
    PATH_SWITCH_S,
    PATH_FRESH_S,
    PATH_PROBE_S,
    PATH_SAMPLES,
    PATH_FASTER_MS,
    PATH_FASTER_PART,
    PATH_HOLD_S,
    VERSION,
    MAC_LEN,
    SEND_MS,
    CLOSE_STOP_S,
    READ_FALLBACK_MS,
    COPY_MS,
    CHANNELS_MAX_AGE,
    STATUS_MS,
    ANSWER_MAX_AGE,
    FAILSAFE_LATER,
    NOT_CONNECTED,
    NUMBERS_MAX_AGE,
    SILENT_REASON,
    LOSS_WINDOW,
    LOSS_MIN_SENT,
    AUTO_RETRY_S,
    NOT_USED,
    NOT_USED_PREFIXES,
    HOME_OFF,
    ARM_UP_REASON,
    CONTROL_ARM_UP,
    CONTROL_PREARM_HELD,
    CONTROL_CRSF_ONLY,
    CONTROL_FORMER_READER,
    CONTROL_SLOW_PORT,
    CRSF_ONLY_REASON,
    SLOW_PORT_REASON,
    slow_port,
    CONTROL_MAP_WAIT,
    CONTROL_ARM_HELD,
    CONTROL_NOT_TAKEN,
    ARM_MAP_WAIT_S,
    SWITCH_MAP_PROTOCOLS,
    ARM_LOOK_S,
    ARM_QUIET_S,
    ARM_ANSWER_S,
    ARM_WORD_S,
    ARM_WORD_ASKS,
    RADIO_GAP_S,
    ADOPT_S,
    PARK_ADOPT_S,
    UNPARK_WAIT_S,
    VAULT_KEY,
    ORPHAN_TEXT,
    ADOPT_LATE_ASKS,
    ENSURE_MS,
    SILENT_S,
    RETRY_UNREACHABLE_S,
    RETRY_FAILED_S,
    RETRY_RUNNING_S,
    PORT_RETRY_S,
    READER_YIELD_S,
    FORMER_READER_REASON,
    READER_LOOK_S,
    READER_GROUND_S,
    STATUS_HEAD,
    FC_DATA_HEAD,
    FC_HOLD_S,
    FC_HOLD_MAX,
    FC_FRESH_S,
    MSP_READS,
    CHANNELS,
    AGENT,
    ROM_AGENT,
    OVERLAY_AGENT,
    AGENT_LOOK,
    DROP_OVERLAY_AGENT,
    CONF,
    INIT,
    BOOT_CONF,
    BOOT_INIT,
    BOOT_STARTED,
    BOOT_VAULT,
    BOOT_KEY_DAYS,
    BOOT_LOOK,
    BOOT_PROBE_S,
    HELLO_AFTER_S,
    HELLO_KEPT,
    BINARY,
    FAILSAFE_MODES,
    STATION_FAILSAFES,
    HOLD_DEFAULT_S,
    HOLD_MIN_S,
    HOLD_MAX_S,
    HOLD_OLD_MAX_S,
    STATES,
    AGENT_PIDS,
    KILL_AGENTS,
    AGENT_RUNS,
    STEERING_PIDS,
    PID_FILE,
    SESSION,
    SESSION_NEXT,
    RESUME_SECRET,
    WRAP_LABEL,
    READ_SESSION,
    start_text,
    START,
    ROM_START,
    _NO_FC_SED,
    NO_FC,
    STOP,
    PARK,
    FORGET,
    mac,
    build_frame,
    _u16,
    PRIO_TOS,
    mark_first,
    build_status_request,
    PRESETS_TEXT_MAX,
    KEYS_DIR,
    OFFER_KIND,
    TAKE_KIND,
    ACCEPT_KIND,
    SEQ_MAX,
    OFFER_S,
    OFFER_RESEND_S,
    PILOT_STATE_S,
    READER_ASK_S,
    OPEN_KIND,
    PARKED_S,
    TAKEOVER_IDLE_S,
    TAKEOVER_S,
    taken_by_time,
    ACCEPT_WAIT_S,
    ASK_READ_S,
    ASKED_S,
    GROUND_WORD_S,
    NAMES_WAIT_S,
    CLAIM_REPEAT_S,
    _PILOT_LINE,
    _READER_LINE,
    _OFFER_LINE,
    _CHANGES_LINE,
    NAME_SEP,
    build_offer,
    build_claim,
    CONTROLS_KIND,
    build_take,
    start_key,
    take_key,
    take_text,
    TAKE_EVERY_MS,
    TAKE_WAIT_S,
    slot_label,
    parse_slots,
    join_command,
    node_line,
    owner_command,
    ZONE_KIND,
    ZONE_OFF,
    ZONE_UNIT,
    ZONE_VEL_MAX,
    ZONE_LOCK,
    ZONE_ARM,
    ZONE_AGE_MAX,
    build_zone_target,
    CAMERA_TARGET_KIND,
    _TRK_LINE,
    parse_camera_target,
    build_presets_table,
    build_msp_ask,
    build_param_ask,
    parse_fc_data,
    FcOrder,
    ENCODER_PATH_MAX,
    AGENT_PATHS,
    ENCODER_ANSWER_HEAD,
    build_encoder_request,
    parse_encoder_answer,
    _CPU_LINE,
    _FPS_LINE,
    FPS_REASONS,
    _ZONE_LINE,
    _BOOT_LINE,
    _HEAT_LINE,
    _PAUSE_LINE,
    _pause_line,
    _heat_line,
    _LAT_LINE,
    _boot_line,
    _lat_line,
    _fps_line,
    VIDEO_BLOCK,
    TRENDS,
    _video_block,
    HELLO_LEN,
    _median,
    flight_recorder_mod,
    build_hello,
    parse_hello,
    _ROAM_LINE,
    parse_status,
    OWN_ENCODER,
    ENCODER_WAIT_S,
    ENCODER_BUSY_PAUSE_MS,
    ENCODER_TRIES,
    ENCODER_QUEUE_S,
    encoder_key,
    SSH_IDR,
    SSH_IDR_GAP_S,
    SSH_IDR_TRIES,
    IDR_SSH_AFTER_S,
    JUDGE_CUT_S,
    agent_step,
    config_text,
    foreign_text,
    wrap_key,
    unwrap_key,
    owner_of,
    _plain,
    session_text,
    boot_text,
    boot_digest,
    boot_seq,
    session_record,
    agent_guard,
    guard_said,
    own_agent_only,
    unpark_command,
    GUARD_REFUSED,
    STATION_NOTE,
    HEARD,
    CLAIM,
    fc_conf,
    data_part,
    rc_of,
    own_receiver,
    rc_route,
    start_command,
    clean_hold,
    wait_text,
    _uptime_text,
    health_line,
    control_loss,
)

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
            thread_start.start(threading.Thread(target=self._run, args=(stop,), name="control", daemon=True))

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


class Repair:
    """The station's own start of an agent over SSH (_install), in a thread of its own. The screen's thread may give it up
    (drop) until the thread begins to change something on the camera; from then on it is left to finish."""

    def __init__(self):
        self._lock = threading.Lock()
        self._state = ""

    def begin(self) -> bool:
        """The work's thread, before its first change or its result: False = given up, nothing more is done or told."""
        with self._lock:
            if self._state != "dropped":
                self._state = "begun"
            return self._state == "begun"

    @property
    def dropped(self) -> bool:
        return self._state == "dropped"

    def drop(self) -> bool:
        """The screen's thread: True = nothing was changed and nothing will be."""
        with self._lock:
            if self._state != "begun":
                self._state = "dropped"
            return self._state == "dropped"


FILES_WAIT_S = 5.0  # a start waits this long for the one before it to be done with its files on the camera
OFF_AGAIN_MS = 100  # «controls off» is asked again until the agent confirms it…
OFF_WAIT_S = 5.0  # …this long so often, then with every usual request (2×/s)
LEFT_FOR_S = 3600.0  # a drone left in the air may still be there this long
OFF_CLOSE_S = 0.6  # the station quits: at most this long for the same
REPORT_SECOND_S = 0.9  # a numbered second of the link's figures (QTimer's 1 s may come a little early)


def _drop_own_files(me: str) -> str:
    """The start was refused after its files were put: this station's own ones go (the config carries a key)."""
    return (
        f"grep -qx id={me} {CONF} 2>/dev/null && rm -f {CONF}; "
        f"grep -qx owner={me} {SESSION_NEXT} 2>/dev/null && rm -f {SESSION_NEXT}; true"
    )


# A controller stops the motors a moment after its ARM channel went low (INAV: a delay the owner sets, up to 1 s): an arm
# state younger than this after the switch moved may still be the old one.
ARM_SETTLES_S = 1.1


WHO_WAIT_S = 12  # the side readers of a camera just opened wait this long at most to hear who flies it


def _switches_partly(telemetry) -> bool:
    """An ARM switch may still come: a Rover's mode channel, which an older agent never asks for, is none (fcArmNamed)."""
    return telemetry.get("fcSwitchesKnown") is False and telemetry.get("fcArmNamed") is not True


def _without_receiver(telemetry: dict, kind) -> dict:
    """An ArduPilot without a receiver (rcReceived 0): for «Прийняти» its 16 values count only when nothing can be missed (a
    switch without its name never is compared), else no channels, as the drone counts them. «Забрати» looks at them always:
    the pilot is gone and ArduPilot goes on showing his last ones (RC_Channels::read_input returns before any of them is
    changed), which is where the switches stand; whether it still flies on that throttle is asked (handover_why, last_gas)."""
    known = telemetry.get("fcSwitchesKnown") is not False and arm_block.mode_channel_named(telemetry.get("fcSwitches"))
    if telemetry.get("rcReceived") != 0 or kind == TAKE_KIND or known:
        return telemetry
    return {**telemetry, "rcChannels": [], "rcHeld": None, "rcSinceArmed": None}


class CameraAgent(QObject):
    changed = Signal()
    cameraTarget = Signal(object)  # the camera's own tracker, a line a tracked frame (parse_camera_target)
    # The station opened again while its agent steered a drone that is ARMED (owner 2026-12-11, «А»): the flight screen
    # of that camera is opened by itself (QML: connectDevice). Its id.
    resumeFlight = Signal(str)
    _done = Signal(str, object)
    _flyer_told = Signal(str, str)  # a camera has said who flies it, and its /etc/os-release

    _encoder_out = Signal(str, object)  # (path, waiter) from any thread: sent on the station's own thread
    arm_hold = None  # arm_block.ArmHold: set by the station («Заборона арму»)
    _reader = False  # (set per instance) another station of the group steers this camera
    _claim = None
    _slots_seq = None  # (the key, the number) of the newest answer who steers was taken from (_read_answers)
    _take_seq = None  # the number of the last «take» asked: of the old key's count, though answered with the new one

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
        # … and that agent asked to take the controls (_take_ask): the request that waits for its answer, the start (its
        # number) already asked, the flight controller's port the agent before the restart had.
        self._take = None
        self._take_asked = ""
        self._fc_before = None
        self._repair: Repair | None = None  # the station's own start of an agent, while it runs
        self._start_lost = False  # one in flight broke off: our agent may run there with a key not known here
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
        self.group_unsure = lambda: False  # … and whether, right after the start, the group has not said it yet
        self.group_flown = (
            lambda device_id: ""
        )  # who of the group flies this camera by the group's own list ('' = nobody)
        self._who_asked = ("", 0.0)  # (the opened camera, since when its side readers wait to hear who flies it)
        self._who_read = ""  # the opened camera whose session file was read since it was opened
        self._foreign: dict[str, str] = {}  # camera -> the other station whose agent runs there (never stopped by us)
        self._secret = None  # RESUME_SECRET, read once
        self._station_name = socket.gethostname()
        self.station_node = None  # () -> this station's place in its group (startup_cameras)
        # One pilot for the group's stations (owner 2026-12-11, «А»): who steers, the offers and the takeovers.
        self.reports = None  # station_reports.StationReports (set by the station): every change goes to «Звіти»
        self.pilot_name = None  # callable: the account's name, shown to the other stations beside the station's
        self._reader = False  # this station reads the agent's status only: another station is the pilot
        self._claim = (
            None  # {"kind", "until", "seq", "at"}: accepted / taking over, the agent has not named this station yet
        )
        self._offer = None  # {"id", "station", "pilot", "until"}: this pilot offers the drone to that station
        self._offer_cancel_until = 0.0  # a cancelled offer is repeated until this time while the agent still lists it
        self._offer_sent_at = 0.0
        self._declined_until = 0.0  # the offer this station said «Ні» to is not asked again until it runs out
        self._read_control = ""  # «control=» of the session file this reader joined with ("0" = parked, or status only)
        self._read_owner = ""
        self._unpark_next = 0.0  # when the taken-back parked agent is marked in use (again); 0 with _unparked = now
        self._unparked = True
        self._owner_noted = (
            True  # the camera's session names this station (False: a new pilot whose note is not there yet)
        )
        self._owner_noted_at = -1e9
        self._owner_command = None
        self._owner_next = 0.0
        self._unpark_wait = 0.0  # the controls wait for that mark until then
        self._reader_left = None  # (camera, when) this station stopped reading it: its agent fell silent (A5)
        self._quiet = None  # (camera, since when, its agent was heard before) another station's camera is silent
        self._was_reader = ""  # that camera, until this pilot opens its flight anew: no controls by themselves (F7)
        # _arm_unsettled: when the read-back's ARM switch was first seen to disagree with «armed»
        self._arm_apart_at = None
        self._asked = None  # (_ask_key of the question the person pressed on once, when)
        self._unnamed_at = None  # since when the drone's switches are waited for (_ready_to_steer)
        self._match_hint = ""  # handoverHint: this radio vs the drone's channels while an offer / a takeover waits
        self._pilot_seen = None  # the pilot the agent named last (a change goes to «Звіти»)
        self._claimed = ("", 0)  # (camera, kind) of the last «Прийняти» / «Забрати» the agent has not settled yet
        self._open_at = -1e9  # «this station's flight is open» was said to the agent (_open_say)
        self._role_note = ""  # «Керування забрала станція Y» / «Керування передано станції X»
        self._joined_epoch = 0.0
        self._joined_mono = 0.0
        self._auto_next = 0.0
        self._held_off = False  # setEnabled(False) (no button any more: tests, a future «off»): no auto-on this run
        self._enabled = False  # the controls go through the agent
        self._live = False  # on through the status request (control=2), not by a restart
        self._files = threading.Lock()  # one start at a time writes its files on the camera (_install)
        self._installing_fs = self._running_fs = None  # the failsafe in the running agent's config
        self._session = False  # the agent runs on the camera with our key (status at least)
        self._started_at = 0.0
        self._next_try = 0.0
        self._feeds = []  # who takes the camera's health from the agent (attach)
        self._busy = False
        self._key = b""
        # A key of its own per start of the agent (start_key): (the key it was made from, the agent's number, the key).
        self._start = None
        self._confirm = 0  # the former key is back (_former_status): the last number asked before that
        self._confirm_control = False  # and the controls' bit said with it
        self._former = None  # the key read with before this one (_end_reader): the agent may have made it the pilot's
        self._hello_seqs = []  # requests tagged with the key itself, whose answer may name a new start
        self._host = ""
        self._device = ""  # the camera the agent runs on: its address is followed, not another camera's
        self._seq = 0
        self._zone_seq = 0  # «Зона»'s targets (type 6): a sequence of their own
        self._sock = None
        self._notifier = None
        self._status: dict = {}
        self._status_at = 0.0
        self._answer_at = -1e9  # the last answer itself: a move to another path lends _status_at a second (_move_to)
        self._steered_at = 0.0  # this station's last channels went out
        # seq -> (asked at by time.perf_counter, frames sent by then, the path asked). Not time.monotonic: on Windows
        # (Python 3.11) it steps by 15.6 ms, the delay read 0 or 16 ms and the agent moved paths on that noise.
        self._pings: dict[int, tuple] = {}
        self.tape = None  # link_recorder's recording of a test day (off as a rule)
        self._rtt_ms = None
        # The paths to the camera the agent answered on (or called the station from): host -> {"rtt": [ms...],
        # "at": last answer, "hello": last call}; owner 2026-12-11, «завжди відновлюватись»: whichever works, quickest.
        self._paths: dict[str, dict] = {}
        self._hello_seq = 0  # the agent's last call taken (its own count, from 1)
        self._probe_at = 0.0
        self._moved_at = 0.0  # the last move to a quicker path
        self._sent: list = []
        self._judge_heard = 0.0  # the camera's last answer at the last look of the judge
        self._judge = rc_readback.TakesJudge()  # does the flight controller take them (its read-back, over time)
        self._refused = ""  # the camera whose controller was last read not to; gone only when it is read to (or «off»)
        self._axes = stick_axes.StickAxes()  # does each stick move its own axis (a warning only)
        self._axes_of = None  # whose verdict it is (the camera)
        self._sent_count = 0  # control frames sent this session
        self._counts: list = []  # (frames sent when asked, frames the camera had taken) per status answer
        self._fec_pct = 0  # spares for the video the station wants (VideoFec sets it)
        # The presets on the camera (video_presets): the camera it is meant for, its chosen number (None: nothing chosen,
        # the camera keeps what it has), the link's last second, the table and when it was last sent.
        self._video_device = ""
        self._video_want: dict | None = None
        self._video_report: dict = {}
        self._video_report_at = 0.0
        self._camera_two_big = False
        self._video_report_no = 0  # each second's own number (0…255): the camera judges each second once
        self._video_report_no_at = -1e9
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
        self._take_timer = QTimer(self)
        self._take_timer.setInterval(TAKE_EVERY_MS)
        self._take_timer.timeout.connect(self._take_tick)
        self._done.connect(self._finish)
        self._flyer_told.connect(self._on_flyer_told, Qt.ConnectionType.QueuedConnection)
        self._who = who_flies.WhoFlies(self._way_to, self._ask_flyer)
        # camera_inspect.InspectorPool.through_open: what the work says, None = no session of ours is open there.
        self.through_open_session = lambda host, work: None
        self.release_told = lambda device, text: None  # camera_prepare: the version read in the same login
        self.flyer_told = lambda device: None  # camera_prepare: that login is over, whatever it has heard
        # The control frames go from their own thread (ControlLoop), never paced by the screen's thread: a 1-s screen
        # stall held them 983 ms (bench 2026-12-10). The lock keeps the numbers, the sent frames and the judge whole.
        self._ctl_lock = threading.Lock()
        self._armed_seen = None  # the flight controller's last «armed» the control thread could read
        self._switches_seen = None  # … and its ARM / mode switches (fc_switches)
        self._arm_map = (
            "",
            None,
        )  # (camera, its controller's switches as last named): kept while a poll leaves them out
        self._map_wait_s = ARM_MAP_WAIT_S
        self._arm_map_part = False  # … only some of them so far (ArduPilot tells them one by one)
        self._ground_at = ("", 0.0)  # (camera, since when its controller says «disarmed» without naming its switches)
        self._unread_at = (
            "",
            0.0,
        )  # (camera, since when the controls are on with its failsafe not read: _failsafe_line)
        self._arm_look = (
            0.0  # the flight screen opened with the controls already on: no frame before the ARM switch is looked at
        )
        # The ARM switch and a camera restart (bench 2.1.47, bug 2): what the controller said about ARM last (camera, its
        # word, when), how many status requests ago while the camera answers, since when frames with the switch up go out
        # (0 = they do not), and whether the look above is at a drone surely on the ground (then it has no end but the
        # switch down or the controller's «armed»).
        self._arm_word = ("", None, 0.0)
        self._arm_word_gaps = 0
        self._arm_clean = False  # «disarmed» was its last word and no frame since could have armed it
        self._arm_low_at = 0.0  # when the camera last took a frame with the switch down
        self._arm_out_at = 0.0
        self._arm_ground = False
        self._radio_gap_at = 0.0  # since when the radio gives no channels while the controls are on (0 = it does)
        self._switches_part = False  # the switches read last (_switches_seen) are only a part of the controller's
        self._armed_at_seen = None  # when the controller said «armed» / «disarmed» last (its reader's own time)
        self._risk_at = self._risk_from = 0.0  # the last frame that may have armed the drone (_note_risk)
        self._rudder_seen = None  # … and the stick that arms it (rudderArm; {} = rudder arming off)
        self._rudder_known = False  # ArduPilot's ARMING_RUDDER was read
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
        self._closing_over = False  # the quit waits no longer: closing_over
        self._closed = (
            False  # close() was called: whatever still comes in while the station closes starts nothing again
        )
        self._seen_active = ""
        self._state_seen: dict = {}
        self._state_timer = QTimer(self)
        self._state_timer.setInterval(1000)
        self._state_timer.timeout.connect(self._state_look)
        # The camera ⚙ open on the home screen (no camera flown): its agent is started for that camera, so the window
        # shows the chip, CPU, uptime and bitrate (2.1.13: all «—», the agent ran only on the flown camera).
        self._watch = ""
        self.trial = ""  # follow_trial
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
        # The flight screen left with the controls on (_leave_control): the camera whose drone was not known on the ground
        # then («» = none), and the request that said «off», repeated until the agent confirms it.
        self._left = ""
        self._left_at = 0.0
        self._off_seq = 0
        self._off_until = 0.0
        self._off_timer = QTimer(self)
        self._off_timer.setInterval(OFF_AGAIN_MS)
        self._off_timer.timeout.connect(self._off_again)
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
        self._who_asked, self._who_read = ("", 0.0), ""  # somebody else may have taken it since the last look
        self._arm_apart_at = None  # another drone's switch and arm state
        if device != self._device:
            self._leave_control()  # at once, not at the next status request
        elif device:
            self._back_in_flight()
        if device:
            if self._quiet and self._quiet[0] != device:
                self._quiet = None  # nobody looks at that camera from here on: its silence would be an old story
            self._home = device
            self._was_reader = ""  # the pilot opened this flight here and now
            if (self._session or self._reader) and device == self._device and self._sock is not None:
                self._ask_status()  # the video's pause ends (or a reader says «opened») now, not in 0.5 s
        if device and device == self._device and self._enabled and not self._hold_frames:
            self._arm_look = time.monotonic() + ARM_LOOK_S
            self._arm_guard()  # what the station knows from before the controller's data went is as good here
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
        QTimer.singleShot(0, self, self._ensure)

    def _wanted(self) -> str:
        """The camera the agent should run on: the flown one, else the one whose ⚙ is open on the home screen, else the
        one this station left steering (reopened in flight), else one that waits to hear a station (``trial``)."""
        return getattr(self._devices, "activeId", "") or self._watch or self._resume or self.trial or self._home_known()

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
        if self._left == self._device and self._armed():
            return False  # left with the drone maybe in the air: the picture is there the moment the pilot is back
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

    def _arm_waits(self, armed, switches) -> bool:
        """The controls stayed on at the home screen (the controller's data were gone at «Вийти») and the flight screen
        opened again: with the ARM switch up the first frame would arm a drone on the ground. Nothing goes until the
        switch is seen down; a drone known armed gets its frames at once, one whose state is not known after ARM_LOOK_S
        at most (it may fly). A drone surely on the ground (_arm_ground) stays so while nothing goes to it, also with its
        data gone again. Control thread and the screen's."""
        if not self._arm_look:
            return False
        if armed is False:
            self._arm_ground = True
        channels = self._channels_now()
        if armed is not True and channels is None:
            return True  # no radio now: no frame could go anyway, and its ARM switch is not seen
        named = arm_block.main_entries(self._switches_or_last(switches))  # PREARM left up arms nothing
        up = arm_block.arm_on(channels or [], named)
        if armed is True or up is False or (time.monotonic() >= self._arm_look and not (self._arm_ground and up)):
            self._arm_look, self._arm_ground = 0.0, False
            return False
        return True

    def _switches_or_last(self, switches):
        """The controller's switches as given, else the ones this camera's controller named last. Any thread. Only a part of
        them (ArduPilot names them one by one, again after a restart) never replaces the whole list known before."""
        if switches is not None and not (self._switches_part and self._map_whole()):
            return switches
        return self._arm_map[1] if self._arm_map[0] == self._device else None

    def _note_word(self, armed):
        """The controller's word on ARM, kept for the time its data are gone (the camera restarts). Any thread."""
        if armed is None or getattr(self._fc_link, "stream_device", None) not in (None, self._device):
            return  # nothing said, or it is still the last camera's controller
        self._arm_word = (self._device, armed, time.monotonic())
        self._arm_word_gaps = 0
        self._arm_clean = armed is False

    def _word_look(self):
        """Twice a second: the word is kept, and it is old once the camera answers but its controller says nothing any
        more: from then on the arm state is not known (somebody else may arm the drone). «Disarmed» stays while the camera
        takes this station's frames and none since could have armed it: after a restart the controls may be back long
        before the controller's data, and the camera may go away again."""
        self._switch_map()  # a map that came after the controls went on: a restart needs it
        armed = (getattr(self._telemetry, "telemetry", None) or {}).get("armed")
        if armed is not None:
            self._note_word(armed)
        elif self._arm_word[1] is False and self._arm_clean and time.monotonic() - self._arm_low_at < ARM_QUIET_S:
            self._arm_word_gaps = 0
        elif self._arm_word[1] is not None and not self._arm_look and not self._unheard():
            self._arm_word_gaps += 1
            if self._arm_word_gaps > ARM_WORD_ASKS:
                self._arm_word = ("", None, 0.0)

    def _unheard(self) -> bool:
        """Nothing sent now reaches the flight controller, as far as the station can know: the camera has not said a word
        for ARM_QUIET_S, or only an agent answers that steers nothing (the camera's own one, one without the controller's
        port). Any thread."""
        heard = max(self._status_at, self._fc_heard_at, self._started_at)
        return self._boot_agent or self._no_port() or time.monotonic() - heard >= ARM_QUIET_S

    def _sure_ground(self) -> bool:
        """The drone is on the ground although its controller says nothing now: «disarmed» was its last word, and no frame
        that the camera may have taken has armed it since. A frame with the ARM switch up sent later than ARM_WORD_S
        before that word = it may have armed the drone after it, so it may fly (False). Up for longer and still
        «disarmed» = the controller refuses it. Any thread."""
        device, armed, at = self._arm_word
        if armed is not False or device != self._device:
            return False
        return not self._arm_out_at or self._arm_out_at < at - ARM_WORD_S

    def _arm_guard(self):
        """The controls (re)start: with the ARM switch up over a drone surely on the ground, nothing goes until it is seen
        down (camera restart, bench 2.1.47, bug 2; raised while the agent was starting, audit 2.1.26 A6).

        Three cases, whichever way the controls come back:
        * known disarmed before: held, however long, and the pilot is told «вимкніть ARM» (control_off);
        * known armed: at once with ARM, it may be flying;
        * not known (its data were gone before, this station has just started, it was armed a moment before the restart):
          at once with ARM too. A held frame would leave a flying drone in its failsafe, and «вимкніть ARM» would make
          the pilot stop its motors in the air; on the ground the switch was raised by the pilot's own hand and the
          controller's own protection is still there. The worse mistake is the one in the air."""
        armed = (getattr(self._telemetry, "telemetry", None) or {}).get("armed")
        self._note_word(armed)
        channels, switches = self._channels_now(), self._switch_map()
        # No channels at this very moment: the first ones are looked at (down = they go at once).
        up = bool(arm_block.arm_on(channels, switches) if channels else arm_block.arm_switches(switches))
        if up and (armed is False or (armed is None and self._sure_ground())):
            self._hold_for_arm()
        elif armed is True or (armed is None and self._arm_word[:2] == (self._device, True)):
            self._arm_look, self._arm_ground = 0.0, False
        elif up:
            self._arm_ground = False  # one step: the control thread never sees a hold that is off for a moment
        # The switch down: a hold is left as it is. The control thread ends it by itself, and may have begun it only now,
        # with the switch raised after the look above.

    def _note_guard(self):
        """The camera's journal says what was decided about a switch that is up (the black box, a bench check)."""
        if not self._arm_switch_on():
            return
        if self._arm_ground:
            text = "дрон був роззброєний — команди чекають, поки ARM на пульті вимкнуть"
        else:
            text = "мотори були увімкнені" if self._arm_word[1] else "стан дрона до цього невідомий"
            text += " — команди йдуть одразу"
        camera_journal.note(self._host, "агент: керування повертається, ARM на пульті увімкнено: " + text, "так")

    def _hold_for_arm(self):
        self._arm_ground = True  # before the look: the control thread reads both
        self._arm_look = time.monotonic() + ARM_LOOK_S

    def _arm_forget(self):
        """The controls end here: what was known about ARM was about them (another station may fly the drone now)."""
        self._arm_look, self._arm_ground, self._arm_out_at = 0.0, False, 0.0
        self._risk_at = self._risk_from = self._radio_gap_at = 0.0
        self._ban_forget()

    def _ban_forget(self):
        """«Заборона арму» begins anew with the controls: an old hold would take the ARM of a drone taken over in the air."""
        if self.arm_hold is not None:
            self.arm_hold.forget()

    def _raised_in_gap(self, channels, switches, armed) -> bool:
        """Control thread: the radio is back (its cable, its power) with the ARM switch up over a drone surely on the
        ground. The controller may not have seen the gap (the agent holds the last channels) and would arm: nothing goes
        until the switch is seen down. Known armed, or not known = at once: a cable that falls out in flight gives the
        drone back with the first frame. A drone that a stick may have armed since its last word is not known either."""
        since, self._radio_gap_at = self._radio_gap_at, 0.0
        if not since or time.monotonic() - since < RADIO_GAP_S:
            return False
        if armed is True or not arm_block.arm_on(channels, arm_block.main_entries(switches)):  # not PREARM alone
            return False
        if not (self._sure_ground() and self._arm_clean and self._still_disarmed()):
            return False
        self._hold_for_arm()
        return True

    def _raised_unheard(self, channels, switches) -> bool:
        """Control thread: the ARM switch goes up while nothing reaches a drone surely on the ground: that frame would be
        the first one its camera takes when it is back, so it does not go (nor any other until the switch is down)."""
        if self._arm_out_at or not arm_block.arm_on(channels, arm_block.main_entries(switches)):
            return False
        if not self._unheard() or not self._sure_ground():
            return False
        self._hold_for_arm()
        return True

    def _note_arm_out(self, sent, switches):
        """Control thread: since when the frames that go out have the ARM switch up (the switch not known: any of them may)."""
        up = arm_block.arm_on(sent, arm_block.main_entries(switches))  # PREARM left up arms nothing
        # ArduPilot arms by the yaw stick too, with the switch down (its setting not read yet: any frame may have).
        unread = not self._rudder_known and (self._fc_conf or {}).get("protocol") == "MAVLink"
        if up is not False or unread or arm_block.rudder_arms(sent, self._rudder_seen):
            self._arm_clean = False
        if up is None:
            self._arm_out_at = time.monotonic()
        elif up:
            self._arm_out_at = self._arm_out_at or time.monotonic()
        elif not self._unheard():
            self._arm_out_at = 0.0
            self._arm_low_at = time.monotonic()

    def _note_risk(self, sent, switches):
        """Control thread: a frame went out that may arm the drone (its ARM switch up or not known, the yaw stick where
        ArduPilot arms). ``_risk_from``: since when without a break the KNOWN switch or stick has been there. The stick with
        the switch already up is a new try of its own: a switch the controller refused says nothing about it."""
        up = arm_block.may_arm(sent, switches)
        stick = arm_block.rudder_arms(sent, self._rudder_seen)
        if up is False and not stick:
            self._risk_from = 0.0
            return
        now = time.monotonic()
        self._risk_at = now
        self._risk_from = now if up is None or (up and stick) else self._risk_from or now

    def _still_disarmed(self) -> bool:
        """The controller's «disarmed» is newer than anything of ours that may have armed it: it came ARM_ANSWER_S after
        the last such frame, or that long after the switch went up (it refuses to arm). Else «Заборона арму» starts no
        hold: a low ARM would stop the motors of a drone that has just taken off (audit 2.1.48 F3)."""
        if not self._risk_at:
            return True
        at = self._armed_at_seen
        if at is None:
            at = time.monotonic() - ARM_WORD_S  # a reader that does not say when: as old as «disarmed» is ever shown
        return at >= (self._risk_from or self._risk_at) + ARM_ANSWER_S

    def _release_frames(self):
        """That camera's flight screen is shown: the frames go again (the failsafe ends here)."""
        if not self._hold_frames:
            return
        self._hold_frames = False
        self._resume = ""
        self._peek("")
        if self._enabled and self._session:
            self._arm_guard()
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
            camera_journal.note(self._host, "агент: мотори увімкнено — відкриваю польотний екран", "так")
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
        QTimer.singleShot(0, self, self._ensure)

    def follow_trial(self, device_id):
        """A camera on a trial start of a new firmware keeps it only when it hears a station (camera_copies): with no
        flight and no camera ⚙ open its agent is asked, as the home screen's camera; "" = no such camera."""
        if device_id != self.trial:
            self.trial = str(device_id or "")
            self._next_try = 0.0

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

    def held_seconds(self) -> float:
        """How long THIS camera really holds: what its agent says, else (an older agent) HOLD_OLD_MAX_S at most. The former
        pilot's sticks still going out after a change of pilot: their time, while a fresh answer says so and no channels
        of this station went out since; not known which of the two are held = the longer time, never said too short."""
        if not self._session or not self._status:
            return self._hold_s
        said, held = self._status.get("holdMs"), self._status.get("heldMs")
        own = min(self._hold_s, HOLD_OLD_MAX_S) if said is None else said / 1000
        if held is None:
            return own
        now_so = time.monotonic() - self._status_at <= ANSWER_MAX_AGE and self._steered_at < self._status_at
        return held / 1000 if now_so else max(own, held / 1000)

    @Property(str, constant=True)
    def failsafeDoes(self):
        """Under «Без сигналу», the same for every controller (owner 2026-12-25, fc_failsafe.DOES)."""
        return fc_failsafe.DOES

    @Property(str, notify=changed)
    def holdNote(self):
        """Under «Тримати»: this camera holds less than chosen ("" = as chosen). Plain words, no warning (owner 2026-12-24)."""
        if not self._session or not self._status or self._status.get("holdMs") is not None:
            return ""
        if self._hold_s <= HOLD_OLD_MAX_S:
            return ""
        return f"Ця камера триматиме {HOLD_OLD_MAX_S:g} с: довше вміє новіша прошивка камери."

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
            self._message = "Новий час тримання діятиме після перезапуску камери на землі."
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
        """«Керування з пульта: …» for «Пульт» and «Обладнання» → «Дрон» (owner 2026-12-10, no switch): {text, level}."""
        return self.state_line()

    def state_line(self) -> dict:
        if self._enabled:
            st = self._status
            if self._adopting_until:
                return {"text": "станція повернулась: продовжую керування…", "level": "warn"}
            if self._idle_at_home():
                return {"text": HOME_OFF, "level": "off"}
            if self.control_off().get("key") == "arm":
                return {"text": ARM_UP_REASON, "level": "bad"}
            if not st or time.monotonic() - self._status_at > ANSWER_MAX_AGE:
                return {"text": "камера не відповідає: невідомо, чи дрон слухає пульт", "level": "bad"}
            if self._boot_agent:
                return {"text": "камера перезапустилась: повертаю керування…", "level": "warn"}
            state = st.get("state")
            if state in ("hold", "failsafe"):
                return {
                    "text": "зв’язок зник — "
                    + ("тримаю останні команди" if state == "hold" else "працює фейлсейв дрона"),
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
            return {"text": "запускаю прошивку камери…", "level": "unknown"}
        reason = self.auto_reason()
        # Only what keeps the controls off for good is red; waiting, the radio as a joystick, the flight controller:
        # amber. Grey ("off") = simply not used, nothing wrong (owner 2026-12-11: no radio on this PC is no problem):
        # no radio here, the drone's own receiver in charge, another station flies it.
        if reason in NOT_USED or reason.startswith(NOT_USED_PREFIXES):
            return {"text": reason, "level": "off"}
        bad = reason.startswith("у цій збірці") or (reason != "" and reason == self.stuckText)
        if not bad and not getattr(self._devices, "activeId", "") and not reason.startswith("пульт як джойстик"):
            # The home screen: the controls are off there, and that is right. What they wait for (the controller's data, a
            # camera picked, its port) is no trouble of the radio: «Пульт: потрібна увага» stood there after every fresh
            # start and every «Вийти» (bench 2.1.46, row 6; 2.1.45, bug 6 was the same with the controls still «on»).
            return {"text": HOME_OFF, "level": "off"}
        stops = ("порт польотника заповільний", ARM_UP_REASON, CRSF_ONLY_REASON)
        bad = bad or (reason.startswith(stops) and self._flown())
        return {"text": reason or "вмикаю…", "level": "bad" if bad else "warn"}

    @Property(str, notify=changed)
    def failsafe(self):
        return self._failsafe

    @Property(str, notify=changed)
    def message(self):
        if self._message or not self._enabled or self._running_fs in (None, self._failsafe):
            return self._message
        return FAILSAFE_LATER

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
            "failsafe": "зв’язок зник: працює фейлсейв дрона",
            "idle": "чекаю канали",
        }[st["state"]]
        parts = [state]
        route = rc_route(self._running_link())
        if route:
            parts.append("через " + route)
        if st.get("rcBad"):
            rc = rc_of(self._running_link()) or {}
            parts.append(f"⚠ порт {str(rc.get('port', '')).replace('/dev/', '')} не на швидкості {rc.get('baud', '')}")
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

    def _report(self, max_age=ANSWER_MAX_AGE):
        st = self._status
        if not self._session or not st or time.monotonic() - self._status_at > max_age:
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
        if mine and self.video_paused(self._device):
            # At home the camera rests and sends no video: neither its setting nor a frame counted while it went to
            # sleep is a frame rate (the ⚙ said 5, 15, 30 к/с in turn, bench 2.1.44).
            return {"paused": True}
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
        report = self._report(NUMBERS_MAX_AGE) if mine else {}
        video = self._video_for(mine, report, video)
        real = video.get("realFps")
        fps = round(real) if real is not None else video.get("fps")
        uptime = report.get("uptimeS")
        reason = "" if report else self._health_reason(device_id, mine, report)
        return {
            "tempC": report.get("tempC"),
            "cpu": report.get("cpuBusy"),
            "uptimeText": _uptime_text(uptime) if uptime else "",
            "heatLevel": report.get("heatLevel") or 0,
            "fps": fps or 0,
            "reason": reason,
            # The agent is there but silent: the ⚙ says so in amber and offers «Перезапустити агент».
            "silent": reason == SILENT_REASON,
            "canRestart": reason == SILENT_REASON and self._may_restart(device_id),
        }

    def _may_restart(self, device_id) -> bool:
        """«Перезапустити агент» from the home screen's ⚙: only for the agent this station runs on that camera, with no
        camera flown, no controls on and no other station reading — nothing then steers the drone."""
        return (
            bool(device_id)
            and device_id == self._device
            and not self._busy
            and not self._reader
            and not self._enabled
            and not (getattr(self._devices, "activeId", "") or "")
        )

    @Slot(str)
    def restartFor(self, device_id):
        """«Перезапустити агент» (camera ⚙): the status-only agent is put on the camera again. Never in flight."""
        device_id = str(device_id or "")
        if not self._may_restart(device_id):
            return
        self._next_try = 0.0
        self._install(self._fc_link_now(), control=False, kill=True)

    def _health_reason(self, device_id, mine, report) -> str:
        """Why the ⚙ status line has no numbers, in a few words."""
        if report:
            return "камера ще не дала цифр"
        active = getattr(self._devices, "activeId", "") or ""
        if active and active != device_id:
            return "цифри — лише з камери, на якій зараз політ"
        if not self._has_agent(device_id):
            return "оновіть прошивку камери"
        just_started = self._status_at < self._started_at and time.monotonic() - self._started_at < SILENT_S
        if self._busy or not mine or not self._session or just_started:
            return "запускаю прошивку камери…"
        return SILENT_REASON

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
            return f"працює для іншої станції («{self.foreign_for(self._wanted())}»): ця станція її не чіпає"
        if self.stuck_for(self._wanted()):
            return "не відповідає станції (лишилась від станції до перезапуску)"
        if not self._session:
            return "ще не запущена"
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
        # The camera's own agent after a restart answers but steers nothing: not the control link yet.
        answering = bool(st) and time.monotonic() - self._status_at <= ANSWER_MAX_AGE and not self._boot_agent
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
        if not self._enabled or self._boot_agent:
            return  # the camera's own agent after a restart gives the channels to nobody: no fault of the controller's
        telemetry = getattr(self._telemetry, "telemetry", None) or {}  # one snapshot: the channels and when they came
        read = telemetry.get("rcChannels")
        protocol = (rc_of(self._running_link()) or {}).get("protocol", "")
        with self._ctl_lock:
            before = self._judge.verdict
            heard = max(self._status_at, self._started_at)
            if time.monotonic() - heard > JUDGE_CUT_S or heard - self._judge_heard > JUDGE_CUT_S:
                self._judge.cut()  # the camera is, or just was, silent: the channels did not reach it
            self._judge_heard = heard
            after = self._judge.note_read(
                time.monotonic() if now is None else now, read, protocol, telemetry.get("rcChannelsAt")
            )
            frames = self._judge.frames()
        if after is not None:
            self._refused = "" if after else self._device
        if after is not before:
            self.changed.emit()
        self._judge_axes(time.monotonic() if now is None else now, telemetry, frames, protocol)

    def _judge_axes(self, now, telemetry, frames, protocol):
        """Does each stick move its own axis (stick_axes)? Said in «Обладнання», never a reason to hold the controls."""
        source = getattr(self._fc_link, "stream_device", None)
        if source is not None and source != self._device:
            return  # the last camera's controller
        look = getattr(self._actions, "stickTrail", None)
        trail = look() if callable(look) else []
        told = self._axes.words()
        if self._axes_of != self._device or not trail:
            self._axes_of = self._device
            self._axes.reset()  # another drone, or the radio went: another one may come back
        if trail:
            read, came = telemetry.get("rcChannels"), telemetry.get("rcChannelsAt")
            self._axes.note(now, trail, frames, read, came, stick_axes.axes_of(telemetry), protocol)
        if self._axes.words() != told:
            self.changed.emit()

    @Property(str, notify=changed)
    def fixHint(self):
        if self.takes is not False:
            return ""
        rc = rc_of(self._running_link()) or {}
        if rc.get("protocol") == "MAVLink":
            # Its own system number when that is why (audit 2.1.48, U14), else the usual two parameters.
            return fc_advice.mavlink_control_hint(getattr(self._telemetry, "telemetry", None))
        if rc.get("protocol") == "CRSF":
            port = str(rc.get("port", "")).replace("/dev/", "")
            return (
                f"Польотник має брати приймач CRSF з того UART, що з’єднаний з {port} камери "
                "(Betaflight / INAV: «Receiver» → «Serial» · CRSF; «Ports» → «Serial Rx» на цьому UART)."
            )
        return "Betaflight / INAV: «Receiver» → «MSP RX input» (вкладка «Конфігурація») і зберегти; подіє після наступного ввімкнення польотника."

    # --- what the pilot does ----------------------------------------------------------------
    def _armed(self) -> bool:
        """Maybe armed: True unless the flight controller says it is disarmed (no telemetry = maybe)."""
        return (getattr(self._telemetry, "telemetry", None) or {}).get("armed") is not False

    def control_health(self) -> tuple[str, str]:
        """Is this station's radio steering the drone now (control_notice): ("off" | "waiting" | "ok" | "lost", why)."""
        if not self._enabled or self._hold_frames or self._adopting_until:
            return "off", ""
        if self._idle_at_home():
            return "off", ""  # nothing goes to the drone from the home screen
        if getattr(self._actions, "via", "") != "script":
            return "lost", "пульт не відповідає"
        st = self._status
        if not st or time.monotonic() - self._status_at > ANSWER_MAX_AGE:
            return "lost", "камера не відповідає"
        if self._boot_agent:
            # the camera's own agent after a restart takes the frames and gives them to nobody (bench 2.1.45, bug 5:
            # «відновлено» was said 8 s too early)
            return "lost", "камера перезапустилась"
        if self._arm_look and self.control_off().get("key") == "arm":
            return "off", ""  # nothing goes to the drone until the ARM switch is down
        state = st.get("state")
        if state in ("hold", "failsafe"):
            return "lost", "зв’язок зник, " + (
                "дрон тримає останні команди" if state == "hold" else "працює фейлсейв дрона"
            )
        return ("ok" if state == "active" else "waiting"), ""

    def command_watch(self) -> dict:
        """Read only, for the flight bar (link_panel): are this station's commands expected to reach the drone, why
        they do not, how long the camera's status answers are late beyond their pace, the agent's state."""
        health, why = self.control_health()
        if health == "off":
            return {"controls": False, **self.reader_watch()}
        state = (self._status or {}).get("state", "")
        if why not in ("пульт не відповідає", "камера перезапустилась"):
            why = ""  # the silence and the agent's state say it themselves
        # A break of the link may start the verdict anew (the camera restarted): «not known yet» is no «takes them again».
        if not why and (self.takes is False or self.takes is None and self._refused and self._refused == self._device):
            why = "польотник не бере команди"
        late = time.monotonic() - self._status_at - STATUS_MS / 1000
        return {
            "controls": True,
            "lostWhy": why,
            "silentS": round(max(0.0, late), 2),
            "agentState": state,
            "rttMs": self._rtt_ms,
            "ctrlLossPct": control_loss(self._counts),
            "holdS": self.held_seconds() if self._running_fs == "hold" else None,
            "mayTake": self.idleNote != "",
        }

    def reader_watch(self) -> dict:
        """Read only, for the flight bar: another station flies the camera and this one only looks; how long the camera's
        answers are late beyond their pace. In every state of ``video_elsewhere``: no video is no alarm there, so the
        camera's silence must be one. {} = this station does not only look."""
        device = getattr(self._devices, "activeId", "") or self._device
        if not self.video_elsewhere(device):
            return {}
        now = time.monotonic()
        if self._quiet and self._quiet[0] == device:
            since = self._quiet[1]  # goes on through every new try to read the camera, until its agent answers
        elif self._session and (self._reader or self._boot_agent):
            since = max(self._status_at, self._started_at)
        else:
            since = now  # never read, and the camera answers over SSH
        late = now - since - STATUS_MS / 1000
        return {"reader": True, "silentS": round(max(0.0, late), 2)}

    def control_off(self) -> dict:
        """The flight screen is open and the radio of this PC is ready, but the drone does not listen to it and only the
        pilot can change that (bench 2.1.45, bug 2: the ARM switch up before «▶», everything green, 65 s without a word):
        {key, level, text, brief, todo}; {} = the radio steers, or it is not the one that steers here (none connected, a
        joystick, the drone's own receiver, another station), or the station itself is still busy (its own lines say
        that)."""
        if self._reader or not self._flown() or getattr(self._actions, "via", "") != "script":
            return {}
        telemetry = getattr(self._telemetry, "telemetry", None) or {}
        hold = self.arm_hold
        if self._enabled and hold is not None and hold.stuck:
            return dict(CONTROL_PREARM_HELD if hold.only_prearm else CONTROL_ARM_HELD)
        armed = telemetry.get("armed")
        if self._enabled and not self._arm_look:
            if self.takes is False:
                return dict(CONTROL_NOT_TAKEN, todo=self.fixHint)
            sticks = self._axes.line() if armed is False and self._axes_of == self._device else {}
            hole = self._failsafe_line(telemetry) if armed is False else {}
            if sticks and hole.get("level") == "bad":
                sticks["todo"] += f" І ще: {hole['text']}. {hole['todo']}"  # both are told: one never hides the other
            return sticks or hole
        if armed is None and self._arm_look and self._arm_ground:
            armed = False  # held after a camera restart: said at once, not only when the controller's data are back
        if armed is False and self._was_reader == self._device and self._session:
            return dict(CONTROL_FORMER_READER)
        # Off, and not because the drone's own receiver steers it.
        off = not self._enabled and self._session and not own_receiver(telemetry)
        if armed is None and off and self._crsf_only(telemetry):
            return dict(CONTROL_CRSF_ONLY)
        slow = slow_port(self._fc_link_now()) if off else 0
        if slow and armed is not True:
            return dict(CONTROL_SLOW_PORT, text=CONTROL_SLOW_PORT["text"].format(baud=slow))
        # Held frames are always said: an RSSI / LQ may come from the very channels this station gives the controller.
        if armed is False and (self._arm_look or not own_receiver(telemetry)):
            if self._arm_switch_on():
                return dict(CONTROL_ARM_UP)
            if not self._enabled and self._session and rc_of(self._fc_link_now()) and self._map_waits(telemetry):
                return dict(CONTROL_MAP_WAIT)
        return {}

    @Property("QVariantMap", notify=changed)
    def controlOff(self):
        return self.control_off()

    @Property(str, notify=changed)
    def leaveWarning(self):
        """What «Вийти» or closing the station does to a drone that this station's radio steers ("" = it does not steer it).
        Both end the commands at once, also with «Тримати» (owner 2026-12-24: _leave_control); only an agent that cannot
        be told so (not switchable, or it does not answer now) still holds the last ones for its time. The questions
        said «на сам дрон це не впливає» (bench 2.1.46)."""
        if not self._enabled or self._reader or self._idle_at_home():
            return ""
        told = self._off_works() and time.monotonic() - self._status_at <= ANSWER_MAX_AGE
        if self._running_fs == "hold" and not told:
            held = f"{self.held_seconds():g}".replace(".", ",")
            then = f"дрон ще {held} с триматиме останні команди, а потім спрацює фейлсейв дрона"
        else:
            then = "за кілька секунд спрацює фейлсейв дрона"
        others = ""
        if self.stations:
            # «Вийти» leaves the station on the line, closing it does not. An agent before 2.1.54 knows only the silence:
            # while this station is open nobody can take the drone.
            steers = self._pilot_steer_age() is not None
            when = f"Через {TAKEOVER_S:g} с" if steers else f"Якщо закрити станцію, через {TAKEOVER_S:g} с"
            others = f" {when} дрон зможе забрати інша станція групи."
        return (
            "Дроном керує пульт через цю станцію. Після виходу команди припиняться одразу: "
            f"{then}.{others} Спершу посадіть дрон."
        )

    def _refuse(self, text):
        self._message = text
        self.changed.emit()

    def _crsf_only(self, telemetry) -> bool:
        """The controller's data come, but only as CRSF (its telemetry to a receiver has no arm state)."""
        link = self._fc_link_now() or {}
        return (
            telemetry.get("provider") == "CRSF"
            and telemetry.get("connected") is True
            and link.get("protocol") == "CRSF"
        )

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
        device = self._control_camera()
        if device and device == self._was_reader:
            return FORMER_READER_REASON
        if not device:
            # Not «польотника нема»: no camera is picked, so none was looked at (bench 2.1.40, after «Вийти»).
            return (
                "камеру не вибрано: відкрийте її польотний екран"
                if getattr(self._devices, "items", None)
                else "камеру ще не додано"
            )
        if not rc_of(self._control_link(device)):
            return "польотник не знайдено на порту камери"
        slow = slow_port(self._control_link(device))
        if slow and not own_receiver(getattr(self._telemetry, "telemetry", None)):
            return SLOW_PORT_REASON.format(baud=slow)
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
        if armed is not False:
            self._ground_at = ("", 0.0)
        if armed is None and self._crsf_only(telemetry):
            return CRSF_ONLY_REASON
        if armed is None:
            return "чекаю даних польотника: вмикаю, лише коли дрон точно на землі"
        if armed:
            return "чекаю, поки дрон на землі (роззброєний)"
        if self._arm_switch_on():
            return ARM_UP_REASON
        if self._map_waits(telemetry):
            return "чекаю, які тумблери налаштовано в польотнику"
        if not self._session:
            return "запускаю прошивку камери…"
        if not self._flown():
            # Owner 2026-12-17 («дрон армиться, коли користувач в головному меню»): the agent stays on the home screen
            # since 2.1.33 (#732), and the controls came on there by themselves; the radio's ARM then armed the drone.
            return HOME_OFF
        return ""

    def _control_camera(self) -> str:
        """The camera the controls belong to now: the flown one, the one whose ⚙ is open, the one last flown (the
        home screen keeps no camera picked), else the only camera there is with an agent. "" = none to speak of."""
        device = self._wanted()
        if device:
            return device
        items = getattr(self._devices, "items", None)
        ids = [d.get("id") for d in items if isinstance(d, dict)] if isinstance(items, list) else []
        able = [i for i in ids if i and self._has_agent(i)]
        return able[0] if len(able) == 1 else ""

    def _control_link(self, device) -> dict:
        """That camera's flight controller port as fc_link found it ({} = none). With no camera picked fc_link's
        «current» one is nobody, so it is asked by the camera's id."""
        get = getattr(self._fc_link, "_link", None)
        try:
            if not callable(get):
                return {}
            if device and not getattr(self._devices, "activeId", ""):
                try:
                    return get(device)
                except TypeError:  # an fc_link without the per-camera look (tests)
                    pass
            return get()
        except Exception:  # noqa: BLE001 - no flight controller known
            return {}

    def _flown(self) -> bool:
        """That camera's flight screen is open (the agent's camera is the active one): the only place the controls come
        on. The home screen (its kept agent, a camera ⚙) never steers a drone on the ground."""
        active = getattr(self._devices, "activeId", "") or ""
        return bool(active) and active == self._device

    def _idle_at_home(self) -> bool:
        """The controls are «on» but nothing goes to the drone: the home screen or a camera's ⚙ (_frames_allowed).
        «Чекаю канали пульта» there can never come true (bench 2.1.45, bug 6)."""
        return self._enabled and not self._flown()

    def _arm_switch_on(self) -> bool:
        """The radio's ARM switch (the controller's own, fc_switches) is on now: switching the controls on would send it
        (audit 2.1.26 A6: Betaflight / ArduPilot usually refuse to arm then, other firmwares may not). Not known, or only
        PREARM = False."""
        channels = self._channels_now()
        return bool(channels) and arm_block.arm_on(channels, arm_block.main_entries(self._switch_map())) is True

    def _switch_map(self):
        """The controller's switches (fc_switches); while its data come without them, the ones it named last."""
        telemetry = getattr(self._telemetry, "telemetry", None) or {}
        switches, whole = telemetry.get("fcSwitches"), not _switches_partly(telemetry)
        source = getattr(self._fc_link, "stream_device", None)
        if source is not None and source != self._device:
            switches = None  # the last camera's controller: its data are still the ones read
        if switches is not None and (whole or not self._map_whole()):
            self._arm_map = (self._device, switches)
            self._arm_map_part = not whole
        return self._arm_map[1] if self._arm_map[0] == self._device else None

    def named_switches(self):
        """For the words of «Заборона арму»: the switches its hold goes by (None: this controller named none yet)."""
        return self._switch_map()

    def _map_whole(self) -> bool:
        """This camera's controller named all its switches (a part of them says nothing about an ARM switch not seen)."""
        return self._arm_map[0] == self._device and self._arm_map[1] is not None and not self._arm_map_part

    def _map_waits(self, telemetry) -> bool:
        """The controller said «disarmed» but not yet which switch arms it (a slower question): the controls wait for that
        a moment, or they would come on with the ARM switch up. A controller that never says gets them after
        ARM_MAP_WAIT_S; one that says it has no such list, at once."""
        self._switch_map()
        if self._map_whole() or telemetry.get("fcSwitchesKnown") is True:
            return False
        if str((self._fc_link_now() or {}).get("protocol") or "").upper() not in SWITCH_MAP_PROTOCOLS:
            return False  # CRSF telemetry never names them: nothing to wait for
        if self._ground_at[0] != self._device:
            self._ground_at = (self._device, time.monotonic())
        return time.monotonic() - self._ground_at[1] < self._map_wait_s

    def _failsafe_line(self, telemetry) -> dict:
        """A warning only (owner 2026-12-24): it never keeps the controls off nor makes them wait."""
        verdict = self._fc_notices(telemetry)
        if verdict is not None:
            self._unread_at = ("", 0.0)
            return fc_failsafe.line(verdict)
        if self._unread_at[0] != self._device:
            self._unread_at = (self._device, time.monotonic())
        # The first seconds, while the controller is being asked: «перевіряю», no amber that goes out by itself.
        return fc_failsafe.line(None, asking=time.monotonic() - self._unread_at[1] < self._map_wait_s)

    def _fc_notices(self, telemetry):
        """Would this camera's controller notice that the frames stopped (fc_failsafe)? None = not read (yet)."""
        source = getattr(self._fc_link, "stream_device", None)
        if source is not None and source != self._device:
            return None  # the last camera's controller
        verdict = telemetry.get("fcFailsafe")
        rc = rc_of(self._fc_link_now())
        data = str((fc_conf(self._fc_link_now()) or {}).get("protocol") or "").upper()
        if data != "MAVLINK" and rc and rc["protocol"].upper() != "MSP":
            return fc_failsafe.OK  # its CRSF input: a receiver that fell silent, whatever the MSP modes are
        return verdict

    def _auto(self):
        """The controls on by themselves when nothing stands in the way (twice a second, with the status request)."""
        if self._enabled or self._busy or not self._session or self._adopting_until or self._reader or self._claim:
            return
        if not self._flown():
            return  # the home screen: never (auto_reason says why)
        self._back_in_flight()
        if self._enabled or self._held_off or time.monotonic() < self._auto_next or self.auto_reason() != "":
            return
        if not self._unparked and time.monotonic() < self._unpark_wait:
            return  # the camera hears first that this agent is in use again (a second station looks there)
        if not self._status and time.monotonic() - self._started_at < ANSWER_MAX_AGE:
            return  # just started: its first answer says whether a bit is enough, or it would be started once more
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
        self._was_reader = ""  # (_auto stops before this while it is set: a press of the pilot)
        self._held_off = not on
        if self._armed():
            known = (getattr(self._telemetry, "telemetry", None) or {}).get("armed") is True
            self._refuse(
                "Вмикати й вимикати керування можна лише на землі (мотори вимкнені)."
                if known
                else "Станція не знає, чи увімкнені мотори (немає даних польотника): перемикати не можна."
            )
            return
        if on and self._arm_switch_on():
            self._refuse("Вимкніть ARM тумблером на пульті: з увімкненим ARM керування не вмикається.")
            return
        if not on:
            self._refused = ""  # the pilot's own new start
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
        elif slow_port(link):
            self._refuse(CONTROL_SLOW_PORT["text"].format(baud=slow_port(link)) + ". " + CONTROL_SLOW_PORT["todo"])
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
        elif not (self._boot_current(self._device, link) and self._take_ask(link, control=True)):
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
        if not self._enabled:
            self._ban_forget()  # again: a control tick begun before the switch-off may have ended after it
        self._arm_guard()
        self._note_guard()
        self._enabled = True
        self._reader_left = None  # the pilot itself: no other station is waited for on this camera any more
        self._live = live
        with self._ctl_lock:
            self._judge.reset()  # a new route or a new switch-on: the verdict is earned again
        self._axes.reset()  # maybe with another radio, or this one put right meanwhile
        self._message = ""
        if self._hold_frames:
            self._message = (
                "Працює фейлсейв дрона: керування продовжиться, щойно відкриється польотний екран цієї камери."
            )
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
        self._arm_forget()
        self._copy_timer.stop()
        self._copy = None
        self._enabled = False
        self._live = False
        self._note_steering(False)
        self._message = "Керування через станцію вимкнено."
        self._ask_status()  # the bit goes off at once
        self.changed.emit()

    def _off_works(self) -> bool:
        """The agent on the camera switches the controls off by the status request's bit (control=2)."""
        return self._live or bool(self._status.get("switchable"))

    def _leave_control(self):
        """That camera's flight screen is no longer open: the controls end, armed or not (owner 2026-12-24: «керування
        тільки в польотному екрані», «після «Вийти» припиняти команди одразу», also with «Тримати»). No frames is not
        enough: the agent would hold the last sticks. So the control bit goes off (uhagent.c then writes nothing at all
        to the flight controller and drops what waits in its queue) and the request is repeated until the agent
        confirms. A lost link or a crashed station never comes here: the hold goes on as chosen.
        An agent without the switch only gets no more frames (_frames_allowed) and ends its own hold."""
        if not self._enabled or self._reader or self._hold_frames or self._flown() or not self._session:
            return
        armed = (getattr(self._telemetry, "telemetry", None) or {}).get("armed")
        maybe_flies = armed is True or (armed is None and not self._sure_ground())
        if not self._off_works():
            return  # _ask_status: on the known ground it is started again without the controls
        device, sent = self._device, self._seq
        self._left, self._left_at = (device if maybe_flies else ""), time.monotonic()
        self._off_seq = sent + 1  # before the request: it must go out, not the end of this session
        self._off_until = time.monotonic() + OFF_WAIT_S
        self._off_timer.start()
        self._control_off_live()
        camera_journal.note(
            self._host,
            "агент: польотний екран закрито — керування вимкнено"
            + (" (дрон міг бути в повітрі)" if maybe_flies else " (дрон на землі)"),
            "так",
        )

    def _off_waits(self) -> bool:
        """The agent has not confirmed yet that the controls are off (OFF_WAIT_S at most; the usual requests go on after
        it and carry the same bit)."""
        return bool(self._off_seq) and time.monotonic() < self._off_until

    def _off_again(self):
        if self._off_seq and self._off_waits() and self._session and not self._enabled:
            self._ask_status()
            return
        if self._off_seq and not self._enabled:
            camera_journal.note(self._host, "агент: камера не підтвердила, що керування вимкнено", "ні")
        self._off_done()

    def _off_done(self):
        self._off_seq, self._off_until = 0, 0.0
        self._off_timer.stop()

    def _back_in_flight(self):
        """The flight screen of the camera left with its drone maybe in the air is open again: the controls go on at once
        (the first switch-on of a session waits for the known ground; this one goes on, as before 2026-12-24 when they
        stayed on at home). The first frame carries the sticks as they are now; the ARM switch is guarded as ever."""
        if not self._left or self._left != self._device or self._enabled or self._reader or not self._session:
            return
        if not self._armed() or time.monotonic() - self._left_at > LEFT_FOR_S:
            self._left = ""  # on the ground: the usual switch-on (_auto) with all its checks
            return
        if self._busy or self._adopting_until or self._claim or not self._flown():
            return
        if not self._status.get("switchable") or getattr(self._actions, "via", "") != "script":
            return  # asked again with every status request (_auto): the camera or the radio may come back
        self._left = ""
        self._off_done()
        self._control_on(live=True)
        self._ask_status()

    def _off_at_close(self):
        """The station quits with the drone maybe in the air, the pilot having confirmed it: the agent is told «off»
        here, for OFF_CLOSE_S at most (it answers in one round trip)."""
        if not self._off_works() or self._sock is None:
            return
        self._send_timer.stop()
        self._copy_timer.stop()
        self._copy = None
        end = time.monotonic() + OFF_CLOSE_S
        first = 0
        while True:
            seq = self._next_seq()
            first = first or seq
            try:
                request = build_status_request(seq, self._fec_pct, self._wire(), control=False, hold_ms=self.hold_ms())
                self._sock.sendto(request, (self._host, UDP_PORT))
            except (OSError, ValueError):
                pass
            if self._run_async:
                time.sleep(0.05)
            for status in self._answers_now():
                if status["seq"] >= first and not status.get("control"):
                    return
            if time.monotonic() >= end or not self._run_async:
                return

    def _answers_now(self) -> list:
        """The status answers waiting in the socket (the station quits: nothing else reads them)."""
        out = []
        for _ in range(200):
            try:
                data, _ = self._recv()
            except (OSError, ValueError):
                break
            status = parse_status(data, self._wire())
            if status is not None:
                out.append(status)
        return out

    @Slot(str)
    def setFailsafe(self, mode):
        if mode in STATION_FAILSAFES and mode != self._failsafe:
            self._failsafe = mode
            self._save()
            self._message = ""  # what is still to come says ``message`` itself, for as long as it is true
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
        camera (read-only, one SSH login), and the same agent is resumed with it; never restarted. The home screen's camera
        is asked first who flies it: a flown one is only joined, with what that same login has read."""
        if self._use_told_session(device, host):
            return
        if self._only_at_home(device) and self.leave_alone(device):
            self._use_told_session(device, host)  # (it may have answered at once)
            return
        self._adopt_read = device
        self._busy = True
        self.changed.emit()

        def work():
            try:
                with camera_pace.first(host), self._shell_for(host) as shell:
                    out = self._session_of(shell)
            except Exception:  # noqa: BLE001 - the camera does not answer now: looked at again
                out = None
            self._done.emit("session", (device, host, out))

        self._run(work, lambda: self._done.emit("session", (device, host, None)))

    @staticmethod
    def _session_of(shell) -> str | None:
        code, out = shell.run(READ_SESSION)
        # Its last line is the camera's clock: without it the answer is cut off.
        return out if code == 0 and any(x.startswith("now=") for x in str(out or "").splitlines()) else None

    def _only_at_home(self, device) -> bool:
        """Nobody here opened this camera or its ⚙, nor left it steering: it is only the one used last."""
        return not (self._is_mine(device) or self._steering or self._watch or self._resume or self.trial)

    def _way_to(self, device) -> str:
        return str(self._control_host(device) or "")

    def _ask_flyer(self, device, host):
        """who_flies asks: somebody of this station wants to log in to a camera not opened here. Through the session the
        station keeps open to it, when there is one: that costs the camera no login."""

        def question(shell):
            text = shell.run(who_flies.COMMAND)[1]
            return self._session_of(shell), text, firmware_pin.whole_release(*shell.run(firmware_pin.RELEASE_WHOLE))

        def work():
            release = ""
            try:
                told = self.through_open_session(host, question)
                if told is None:
                    with camera_pace.first(host), self._shell_for(host) as shell:
                        told = question(shell)
                session, text, release = told
                self._heard_note(device, session, text)
            except Exception as error:  # noqa: BLE001 - the camera does not answer now: asked again
                if getattr(error, "state", "") == "no-access":
                    self._who.heard(device, None)  # it answers and lets nobody in: nothing to wait for
                else:
                    self._who.missed(device)
            self._flyer_told.emit(device, str(release or ""))

        self._run(work, lambda: self._who.missed(device))

    def _heard_note(self, device, session, text, at=None):
        flown, up = who_flies.judge(text, self.own_id())
        if flown and who_flies.pilot_silent(text) and self._left_steering(device, session):
            flown = False  # the silent pilot is this very station: closed by a crash in flight, started again
        soon, unsure = who_flies.may_say_soon(text), 0 if who_flies.unsure(text) else None
        return self._who.heard(device, flown, up, session or "", at, soon=soon, unsure=unsure)

    def note_flown(self, device, shell, cleared_ago=None):
        """For work that takes the camera away (a flash, a restart), in its own login right before it: another station
        flies it now. A silent pilot whose arm state is not known does so until his time is over, as everywhere. None: not
        known yet, asked again by who_flies.settle (its table is the rule). Opened here is no proof that it is flown here.
        ``cleared_ago``: a flash that restarted the camera itself heard a clear «nobody» this many seconds ago."""
        before = self._take_word(device)
        text, session = shell.run(who_flies.COMMAND)[1], self._session_of(shell)
        said, up = who_flies.judge(text, self.own_id())
        if up is None:  # the camera did not answer this: nothing is learned from it
            return True if before == "flown" else False if self.answers_here(device) else None
        if self._heard_note(device, session, text, time.monotonic()):
            return True
        if said is None and before == "flown":
            return True  # no word does not take back «flown»
        word = self._take_word(device, listen=False)
        if word in ("flown", "unsure"):
            return True if word == "flown" else None
        if who_flies.nobody_yet(text, up) and not self.answers_here(device):
            # ... unless it was the flash's own restart, within the time a «nobody» holds.
            return False if cleared_ago is not None and 0 <= cleared_ago - up <= who_flies.FREE_S else None
        return False

    def _take_word(self, device, listen=True) -> str:
        """What is known without asking, for work that takes the camera away: "own" = steered from here or its agent
        answers as this station's own, "flown" = another station flies it, "unsure" = not known yet, "" = nobody is known
        to. ``listen``: the last answer of the agent this station reads counts too."""
        if not device:
            return ""
        if self._answers_as_own(device):
            return "own"
        if self.listed_elsewhere(device):
            return "flown"
        if listen and self._reader and device == self._device:
            if time.monotonic() - self._status_at <= ANSWER_MAX_AGE:
                self._heard_flown()
            named = (self._status.get("videoPause") or {}).get("asked") is not None
            if not named and self._status.get("fcArmed") is True:
                return "flown"  # an older agent does not say who flies, but the motors run
        unsure = self._who.unclear(device)
        if self._who.flown(device) and not unsure:
            return "flown"
        return "unsure" if unsure or self.group_unsure() else ""

    def _left_steering(self, device, session) -> bool:
        """This station steered this very camera when it stopped. The camera's session alone is no proof: it names who
        started the agent, also after the drone was handed over when the new pilot could not write there. The mark and
        the kept key both go when the drone is given away or taken. Still running, its own agent session is the proof
        once the agent has named this station as the pilot: the drone may be flown with a radio of its own."""
        record = session_record(session, self._wall(), self._resume_secret(create=False)) if session else None
        if not (record and record["mine"]):
            return False
        return (self._answers_as_own(device) and self._pilot_seen == self._me()) or (
            self._steering and self._stored_session().get("device") == device
        )

    def _on_flyer_told(self, device, release):
        if release:
            self.release_told(device, release)
        self.flyer_told(device)
        if device == self._wanted() and not self._session and self._ensure_timer.isActive():
            self._ensure()  # the agent's own work has waited for it too

    def _use_told_session(self, device, host) -> bool:
        """The login that asked who flies has read the other station's session too: joined with no second reading."""
        text = self._who.take_text(device)
        record = session_record(text, self._wall(), self._resume_secret(create=False)) if text else None
        if not record or record["mine"]:
            return False
        self._adopt_read = device
        self._busy = True
        self._done.emit("session", (device, host, text))
        return True

    def _run(self, work, refused):
        """``refused`` tells the job's usual failure when the PC has no memory for its thread: none of these jobs waits
        for one, they are decided by the state of now (an agent replaced on the ground must not be replaced in the air)."""
        if self._run_async:
            thread_start.start(threading.Thread(target=work, name="camera-agent", daemon=True), refused)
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

    def _guard_for(self, control, left=""):
        """agent_guard for this station: run in the same command as the kill."""
        pilot = self._session and not self._reader and time.monotonic() - self._status_at <= FC_FRESH_S
        known = "*" if pilot and self._pilot().get("id") == self._me() != "0" else ""
        return agent_guard(self._me(), _plain(self._station_name) or "станція", control, left, known)

    def _own_agent(self, command) -> str:
        """STOP or PARK for this station's own agent only, looked at on the camera right before it."""
        me = self._me()
        own = own_agent_only(me, _plain(self._station_name) or "станція")
        return own + (_drop_own_files(me) + "; " if command == STOP else "") + command

    def _install(self, link, control, kill, left=""):
        """Puts the agent (if it differs) and a fresh config on the camera and starts it. kill=False: an agent
        already running there is left alone (it may be flying the drone) and nothing is changed. Another station's agent
        is never stopped (agent_guard), except the one ``left`` parked there. link: the flight
        controller's port (status only too: its data are read through the agent on fc_link's request)."""
        link = fc_conf(link) or self._fc_link_now()
        device = self._wanted()
        host = self._control_host(device)
        if not host:
            self._refuse(NOT_CONNECTED)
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
            start=True,
            node=self._node(),
        )
        session = session_text(conf, key, self._resume_secret(), self._station_name)
        boot = self._boot_for(device, link)
        # Our firmware carries the agent in /usr/bin: a station without its own build starts that one.
        binary = self._binary.read_bytes() if self._binary.is_file() else None
        guard, me = self._guard_for(control, left), self._me()
        self._busy = True
        repair = self._repair = Repair()
        if control or kill:
            self._message = ""
        self.changed.emit()

        def work():
            reached = told = False
            pace = camera_pace.first(host)  # a young camera: these steps before the station's side questions
            files = self._files  # held from this start's first file on the camera to its last step
            holds = False
            try:
                with pace, self._shell_for(host) as shell:
                    reached = True
                    if not kill:
                        # An agent that may steer, never the image's FC scanner nor its status-only boot start.
                        _code, pids = shell.run(STEERING_PIDS)
                        if str(pids or "").strip():
                            found = shell.run(READ_SESSION)[1] if control else ""
                            if repair.begin():
                                self._done.emit("running", (device, host, found, control))
                            return
                    start = START
                    if binary is not None:
                        want = hashlib.md5(binary).hexdigest()
                        _code, out = shell.run(AGENT_LOOK)
                    # Nothing running is touched before the start itself, unless a new program is put: until then the
                    # camera's own agent may still answer and take the controls (_controls_back, _repair_not_needed).
                    # Bench 2.1.53: held from here on, it kept a flight 12-15 s without the controls.
                    step = agent_step(out, want) if binary is not None else "keep"
                    if repair.dropped or (step != "keep" and not repair.begin()):
                        return
                    refused = guard_said(*shell.run(guard))
                    if refused:
                        if repair.begin():
                            self._done.emit("start", ("refused", refused, control))
                        return
                    if binary is not None:
                        if step != "keep":
                            # The scanner runs on: put = a new file moved in.
                            refused = guard_said(*shell.run(f"{guard}; {KILL_AGENTS}; true"))
                            if refused:
                                self._done.emit("start", ("refused", refused, control))
                                return
                        if step == "drop":
                            _code, out = shell.run(DROP_OVERLAY_AGENT)
                            # still the removed copy (the scanner holds it): the image's own one from /rom this boot
                            step, start = ("keep", START) if str(out).strip() == want else ("keep", ROM_START)
                        if step == "put":
                            shell.put(AGENT, binary, 0o755)
                    holds = files.acquire(timeout=FILES_WAIT_S)
                    if not repair.dropped:
                        shell.put(CONF, conf.encode(), 0o600)
                    if not repair.dropped:
                        shell.put(SESSION_NEXT, session.encode(), 0o600)
                    if not repair.begin():
                        shell.run(_drop_own_files(me))
                        return
                    code, out = shell.run(f"{guard}; {start_command(link, start)}")
                    refused = guard_said(code, out)
                    if refused:
                        shell.run(_drop_own_files(me))
                        self._done.emit("start", ("refused", refused, control))
                        return
                    waited = fc_link_mod.parse_wait(out) if link else None
                    if code != 0:
                        result = ("failed", control)
                    elif waited:  # started without the flight controller's port (and so without the controls)
                        result = (host, key, None, waited[1], control, waited[0], False)
                    else:
                        result = (host, key, link, control)
                    pace.end()
                    told = True
                    tell(result)  # before the boot config: the controls need not wait for that
                    if boot is not None and code == 0:
                        self._boot_put(shell, device, *boot)
            except Exception:
                if told or not repair.begin():
                    return
                # Not reached at all (the camera still restarting): tried again soon, not in RETRY_FAILED_S.
                tell(("failed" if reached else "unreachable", control))
            finally:
                if holds:
                    files.release()

        def tell(result):
            camera_journal.note(
                host,
                "агент: запуск ("
                + ("керування з пульта" if control else "лише стан")
                + (", заміна" if kill else "")
                + ")",
                "працює" if result[0] == host else "не вдалося",
            )
            self._done.emit("start", result)

        def refused():
            if repair.begin():
                tell(("unreachable", control))

        self._run(work, refused)

    @Slot()
    def ensureNow(self):
        """«Обладнання»'s auto-fix (hardware_autofix): the agent stopped answering, look at it now rather than at the next
        timer tick. The same safe rules as the timer: an agent that may be steering the drone is never killed."""
        self._ensure()

    def _ensure(self):
        """Every few seconds, on the ground and in flight: the connected camera has our agent answering; start it (status
        only) if not."""
        if self._busy or self._closed:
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
                    self._was_reader = device
                    if not (self._quiet and self._quiet[0] == device):
                        self._quiet = (device, max(self._status_at, self._started_at), True)
                self._end_reader()
            elif self._left_for_good():
                owner = self._read_owner
                self._end_reader()
                self._install(None, control=False, kill=True, left=owner)
            return
        if self._session and device != self._device and self._off_waits():
            return  # the camera left behind hears first that the controls are off (_ask_status goes on from there)
        if not self._unparked and self._session and time.monotonic() >= self._unpark_next:
            self._unpark()
        if not self._owner_noted and self._session and time.monotonic() >= self._owner_next:
            self._note_owner()
        if not device or time.monotonic() < self._next_try:
            return
        if self._former_reader_silent(device, READER_LOOK_S):
            self._end_silent_boot(device)
        if self._enabled:
            if self._boot_agent and device == self._device and time.monotonic() - self._status_at <= FC_FRESH_S:
                # The camera restarted and only its own agent answers: whatever failed before is tried again, or a flying
                # drone would stay without its controls (that agent is not silent, so nothing below looks at it).
                self._controls_back()
                return
            # The controls are on and the agent went silent (the camera rebooted in flight: nothing runs there now).
            # Started again with the controls the pilot turned on; an agent still running there is never touched
            # (kill=False: it may be steering the drone and only the link is down).
            heard = max(self._status_at, self._started_at)
            # A start that broke off is looked at again at once: the agent may run there with a key not heard of here.
            silent = FC_FRESH_S if self._start_lost else SILENT_S
            if self._session and device == self._device and time.monotonic() - heard >= silent:
                self._install(None, control=True, kill=False)
                return
            link = self._fc_link_now()
            if (
                self._session
                and device == self._device
                and link
                and rc_of(link) != rc_of(self._fc_conf)
                and (
                    self._steers_nothing() or (getattr(self._telemetry, "telemetry", None) or {}).get("armed") is False
                )
                and self._fc_may_retry()
            ):
                # The camera's scan named the flight controller's receiver input after the controls went on (2.1.9 on
                # the owner's drone: they went over MSP to a Betaflight that takes CRSF): the agent is started again
                # with it, the controls on. Only on the known ground; in the air the channels stay where they go — unless
                # they go nowhere: an agent without the port steers nothing, and a flying drone waits for its controls.
                self._install(link, control=True, kill=True)
            return
        if not self._has_agent(device):
            return  # no build to put there, and only our firmware has the agent already
        if self._session and device == self._device:
            if self._adopt_boot is not None and self._pilot_awaited(device):
                return  # the boot key's trial still runs (PARK_ADOPT_S): nothing is put there before the pilot's start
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
                # That agent can never take the controls. With a radio here it is replaced on the home screen already:
                # replaced after «▶» it cut telemetry and the controls off for 1–2 s (bench 2.1.45, bug 5).
                before_flight = self._boot_agent and not self._flown() and getattr(self._actions, "via", "") == "script"
                if (
                    link
                    and (want != self._fc_conf or before_flight)
                    and (not self._armed() or unknown_idle)
                    and self._fc_may_retry()
                ):
                    # The flight controller was found (or set by hand) after the agent started: its port goes into a
                    # fresh config, so its data come through the agent. On the known ground, or with the arm state
                    # unknown when this agent never had the controls (status only: it steers nothing). CI chaos
                    # 2026-12-11: «only on the known ground» was a dead end — with the camera's own scan the arm
                    # state comes only through the agent that has the port. Known armed: left as it is.
                    if self._boot_agent and self._yield_to_pilot(device):
                        return  # this station only read the camera: its pilot puts the controls back first (A5)
                    if self._only_at_home(device) and self.leave_alone(device):
                        return  # an old key is only being tried, or the image's agent answers, and another station flies
                    if self._boot_current(device, link) and self._take_ask(link, control=False):
                        return  # the camera's own agent takes them itself: no login, no restart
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
            if self._only_at_home(device) and self._group_leaves(device):
                return  # another station flies it (or the group has not said yet who does): no login
            if self._adopt_read != device:
                self._read_session(device, host)
                return
            if self._only_at_home(device) and self.leave_alone(device):
                self._adopt_read = ""  # no agent there, but it is flown (it restarted): read again, nothing put there
                return
        if self._yield_to_pilot(device):
            return
        # An agent left running may be flying the drone: replaced only when the drone is known on the ground, or when
        # the station never gave it the controls.
        self._install(None, control=False, kill=self._may_replace())

    def _left_for_good(self) -> bool:
        """The agent this station reads was left parked by its own one (closed on the ground), which is silent since: a
        reader may put its own agent there — never while the drone is known armed, and with its arm state not known only
        after READER_YIELD_S (a station up to 2.1.48 leaves that mark on an agent it flies again)."""
        now = time.monotonic()
        if self._read_control != "0" or self._claim or self._enabled or now - self._status_at > ANSWER_MAX_AGE:
            return False
        pilot = self._pilot()
        if not pilot or pilot.get("id") != self._read_owner:
            return False
        armed = (getattr(self._telemetry, "telemetry", None) or {}).get("armed")
        if armed is True or self.offerFrom:
            return False
        nothing_there = self._fc_conf is None  # no flight controller's port: that agent steers nothing
        return self.pilotSilentS >= (PARKED_S if armed is False or nothing_there else READER_YIELD_S)

    def _unpark(self):
        """The parked agent is this station's again: the camera's session file says so before the controls go on, and
        until it does it is tried again (a broken login must not leave a flying agent marked as parked)."""
        self._unpark_next = time.monotonic() + RETRY_RUNNING_S
        device, host, me = self._device, self._host, self._me()

        def work():
            try:
                with self._shell_for(host) as shell:
                    ok = not self._closing_over and shell.run(unpark_command(me))[0] == 0
            except Exception:  # noqa: BLE001 - tried again
                ok = False
            self._done.emit("unpark", (device, ok))

        self._run(work, lambda: self._done.emit("unpark", (device, False)))

    def _yield_to_pilot(self, device) -> bool:
        """This station only read the camera and its agent fell silent (audit 2.1.26 A5): no agent is put there by this
        one for READER_YIELD_S (READER_GROUND_S when the drone is known disarmed) — the pilot station's own start (with
        the controls) comes first, and this one then joins it as a reader again."""
        if not self._pilot_awaited(device):
            if self._reader_left and self._reader_left[0] == device:
                self._reader_left = None
            return False
        self._adopt_read = ""  # the camera's session file is read again: the pilot's new agent is joined
        self._boot_tried = ""  # and its own boot agent asked again: after a short break it may be the one that answers
        self._next_try = time.monotonic() + READER_LOOK_S
        return True

    def _former_reader_silent(self, device, silent) -> bool:
        """The reader of before found the camera's own boot agent after a restart, and that one is silent now: the
        pilot's station has put its agent there, or the camera is gone again."""
        return bool(
            self._session
            and self._boot_agent
            and not self._enabled
            and device == self._device
            and self._reader_left
            and self._reader_left[0] == device
            and time.monotonic() - max(self._status_at, self._started_at) >= silent
        )

    def _end_silent_boot(self, device):
        """That key is of no use any more: the camera's session file is read again, and its pilot's agent joined."""
        if not (self._quiet and self._quiet[0] == device):
            self._quiet = (device, max(self._status_at, self._started_at), True)
        self._boot_agent = False
        self._stop_sending()
        self._adopt_read = ""

    def _pilot_awaited(self, device) -> bool:
        left = self._reader_left
        if not left or left[0] != device:
            return False
        ground = (getattr(self._telemetry, "telemetry", None) or {}).get("armed") is False
        return time.monotonic() - left[1] < (READER_GROUND_S if ground else READER_YIELD_S)

    def _own_lost_agent(self, device, session) -> dict | None:
        """The agent found running on the camera is this station's own, with a key it does not use: its start or take-over
        worked and the answer was lost with the link. Its session file (READ_SESSION's answer) as a record, or None:
        another station's agent, which may be flying the drone; the key in use, so only the link is down; no file."""
        if not self._enabled or not self._session or device != self._device:
            return None
        record = session_record(session, self._wall(), self._resume_secret(create=False)) or {}
        return record if record.get("key") and bytes.fromhex(record["key"]) != self._key else None

    def _take_found(self, device, host, record):
        """The controls go on through the station's own lost agent, with its key; nothing is stopped. Until then nobody
        steers the drone (its failsafe runs), and an agent that may steer is never replaced in the air."""
        self._arm_guard()  # before the new key: the control thread's next frame is one the agent takes
        self._boot_agent = False
        self._boot_probe = None
        self._fc_wait_until = 0.0
        self._fc_wait_why = ""
        self._adopt(device, host, dict(record, device=device), running=True)
        self._adopting_until = 0.0  # no trial: when it does not answer, it is looked at again like any silent agent
        self._fc_restart()
        self._store_session()
        camera_journal.note(
            host, "агент: на камері працює наш агент — ключ прочитано з неї, керування продовжено", "так"
        )

    def _no_port(self) -> bool:
        """The running agent was started without the flight controller's port (it had to wait, or was not found yet), so no
        channel goes anywhere: the station's own record and the agent's word (before its first answer: the camera's, at
        the start). Any thread."""
        if self._fc_conf is not None:
            return False
        said = ((self._status or {}).get("fc") or {}).get("configured")
        return said is False or (said is None and bool(self._fc_wait_why))

    def _steers_nothing(self) -> bool:
        """_no_port, said by the agent itself just now: it may be stopped in the air for one with the port. A wrong or an
        old «nothing» would stop an agent that flies a drone (another station's by now, maybe). Not more often than
        PORT_RETRY_S: a camera that says «busy» at every start is not to be loaded with starts."""
        now = time.monotonic()
        said = ((self._status or {}).get("fc") or {}).get("configured")
        fresh = self._status_at >= self._started_at and now - self._status_at <= FC_FRESH_S
        return self._no_port() and said is False and fresh and now - self._started_at >= PORT_RETRY_S

    def _stop_on_camera(self, kind):
        """Another camera is opened: the agent this station leaves on the old one stops."""
        host = self._control_host(self._device) or self._host
        command, late = self._own_agent(STOP), self._late_at()
        self._busy = True
        self.changed.emit()

        def work():
            try:
                with self._shell_for(host) as shell:
                    if not late():
                        shell.run(command)
                ok = True
            except Exception:
                ok = False
            self._done.emit(kind, ok)

        self._run(work, lambda: self._done.emit(kind, False))

    def _wire(self) -> bytes:
        """The key this station's packets are tagged with now: the agent's start's own (start_key) once the agent named
        its start, else the key itself (an older agent, or before its first answer)."""
        start, key = getattr(self, "_start", None), self._key
        return start[2] if start and start[0] == key else key

    def _former_ask(self):
        """Joined anew after a silence, no answer yet. The agent may have made this station the pilot meanwhile (its claim
        or «opened» came through, the answers were lost), and it takes no other key for its pilot: asked with the
        former key too, its numbers going on. The controls' bit stays as it was last said."""
        former = self._former
        if not former or not self._reader or self._status or former["device"] != self._device:
            return
        former["seq"] += 1
        wire = former["start"][2] if former["start"] and former["start"][0] == former["key"] else former["key"]
        try:
            self._sock.sendto(
                build_status_request(former["seq"], 0, wire, fc_data=self._fc_on, control=former["control"]),
                (self._host, UDP_PORT),
            )
        except OSError:
            pass

    def _former_status(self, data):
        """The answer to _former_ask that names this station the pilot brings its key back into use, no more: another station
        may have taken the drone since, so who flies is said by an answer to a question asked from now on (written into
        the camera's file by mistake, this station's name cost the flying one its controls). Any other answer is
        the last one before the agent reads the new key: that one goes on. Only an answer to a question asked since: an
        old one, recorded, may be from the time when this station was the pilot."""
        former = self._former
        if not former or not self._reader or self._status or former["device"] != self._device:
            return False
        wire = former["start"][2] if former["start"] and former["start"][0] == former["key"] else former["key"]
        status = parse_status(data, wire)
        if status is None or not former["from"] < status["seq"] <= former["seq"]:
            return False
        if ((status.get("slots") or {}).get("pilot") or {}).get("id") != self._me():
            return False
        self._former = None
        self._new_key(former["key"], former["seq"])
        self._start = former["start"]
        self._joined_epoch, self._joined_mono = former["epoch"]
        self._confirm, self._confirm_control = former["seq"], former["control"]
        return True

    def _said_control(self) -> bool:
        """The controls' bit of a reader's request. With the former key back and nobody named yet it stays as last said:
        the agent may know this station as the pilot, and the bit switched off ends its «Тримати» in the air."""
        if self._confirm and not self._status:
            return self._confirm_control
        return self._enabled and self._live

    def _start_from(self, status, seq, asked):
        """An answer tagged with the key itself names the agent's start: from here its own key is used. Only the answer
        to a request of ours (an old answer, recorded, names an old start)."""
        nonce = status.get("start") or ""
        start, key = getattr(self, "_start", None), self._key
        if not nonce or not key or (start and start[0] == key and start[1] == nonce):
            return
        if not asked and seq not in getattr(self, "_hello_seqs", ()):
            return
        self._start = (key, nonce, start_key(key, nonce))

    def _hello(self, video):
        """The agent in use is silent though it had named its start: maybe it started again (the camera restarted) and
        made a new number. A status request tagged with the key itself is answered by any start, and changes nothing."""
        start = getattr(self, "_start", None)
        if not start or start[0] != self._key or self._sock is None or self._silent_for() < HELLO_AFTER_S:
            return
        seq = self._next_seq()
        self._hello_seqs = (self._hello_seqs + [seq])[-HELLO_KEPT:]
        try:
            self._sock.sendto(build_status_request(seq, 0, self._key, fc_data=self._fc_on), (self._host, UDP_PORT))
        except OSError:
            pass

    def _new_key(self, key, seq):
        """The running agent's key from now on and the number its packets count on from. The numbers first: the control
        thread reads the key, then takes a number. An old, large one under the new key would make the agent refuse all
        that follow it, with the status still answered: nothing would ever repair that."""
        with self._ctl_lock:
            self._seq = seq
            self._sent_count = 0
            self._key = key
        self._zone_seq = seq
        self._slots_seq = None  # the numbers begin anew: the first answer with this key is the newest
        self._start_lost = False
        self._confirm = 0

    def _finish(self, kind, result):
        if self._closed:
            return  # an agent's start that ends while the station closes takes nothing back
        if kind == "owner" and result and result[1] and self._owner_command and result[0] == self._owner_command[0]:
            self._owner_noted, self._owner_noted_at = True, time.monotonic()
        if kind == "unpark":
            device, ok = result
            if device == self._device and self._session:
                self._unparked = self._unparked or ok
                self._unpark_wait = 0.0 if ok else self._unpark_wait
            return
        if kind != "owner":  # the new pilot's note on the camera (_become_pilot) is no work the others wait for
            self._busy = False
        if kind == "running":  # an agent that may steer was found there by a start with kill=False: never stopped
            device, host, session, control = result
            record = self._own_lost_agent(device, session)
            if record:
                self._repair = None
                self._take_found(device, host, record)
                self.changed.emit()
                return
            if self._enabled and device == self._device and self._foreign_there(session):
                kind, result = "start", ("refused", "foreign", control)
        if kind == "running":
            kind, result = "start", ("running", control)
        if kind == "start":
            self._repair = None
            status, control = result[0], result[-1]
            if status == "refused":
                self._start_refused(result[1])
            elif status == "running":
                self._next_try = time.monotonic() + RETRY_RUNNING_S  # someone else's agent: left alone
                if self._steering and self._adopt_read == self._device and self._orphan != self._device:
                    self._orphan = self._device
                    camera_journal.note(
                        self._host_of(self._device), "агент: ключа сесії немає, станція не може з ним говорити", "ні"
                    )
                    self._message = "Прошивка камери не відповідає станції."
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
                if self._enabled:  # the controls wait for it: soon again (_ensure)
                    self._start_lost = True
                    self._next_try = time.monotonic() + RETRY_UNREACHABLE_S
            else:
                if control:
                    self._arm_guard()  # before the new key: the control thread's next frame is one the agent takes
                self._host, self._fc_conf = result[0], result[2]
                self._new_key(result[1], 0)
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
                self._unparked = self._owner_noted = True
                self._boot_agent = False
                self._boot_probe = None
                self._reader = False
                self._pilot_seen = self._claim = self._offer = None
                self._started_at = time.monotonic()
                self._answer_at = time.monotonic()  # this station has just started the agent: nobody else has the drone
                self._next_try = 0.0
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
            if out is not None:
                self._who_read = device
            if out is None and device == self._wanted() and not (self._quiet and self._quiet[0] == device):
                self._quiet = (device, time.monotonic(), False)
            elif out is not None and self._quiet and self._quiet[0] == device and not self._quiet[2]:
                self._quiet = None  # it answers again; an agent that fell silent ends its silence itself (_status_at)
            if self._session or device != self._wanted():
                pass
            elif out is None:
                # Not read: another station's agent may be flying there. Never «nobody here» (audit 2.1.48 F2).
                self._adopt_read = self._boot_tried = ""
                self._next_try = time.monotonic() + RETRY_UNREACHABLE_S
            elif record and record.get("key"):
                self._foreign.pop(device, None)
                record["device"] = device
                if not self._steering:
                    record["control"] = "0"  # this station never gave it the controls: status only
                self._adopt(device, host, record)
                return
            elif record and self._own_unnamed(record):
                self._foreign.pop(device, None)
                self._next_try = 0.0  # this PC's own parked agent, its key is lost: the usual rules
                self._ensure()
            elif record and not record["mine"] and self._free(record):
                self._foreign.pop(device, None)
                self._next_try = 0.0
                if not self._yield_to_pilot(device):  # parked, and nobody talks to it for long: this station's own
                    self._install(None, control=False, kill=True, left=record["owner"] or record["ownerName"])
            elif record and not record["mine"]:
                # Another station's agent, maybe steering the drone: left alone, looked at again later (it may stop).
                # «control=0» too: a station up to 2.1.48 flies an agent it parked with that mark (audit 2.1.48 F1).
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
            elif record.get("oldAgent") and record["control"] == "0" and not self._session and device == self._wanted():
                # An agent from before the group's stations knows no readers: parked, it is replaced as ever.
                self._install(None, control=False, kill=True, left=record["owner"] or record["ownerName"])
        elif kind == "stop":
            self._message = "Керування через станцію вимкнено."
        if kind in ("stop", "drop") and self._ensure_timer.isActive():
            QTimer.singleShot(0, self, self._ensure)  # another camera may be waiting for its agent
        self.changed.emit()

    def _free(self, record) -> bool:
        """Another station's agent marked as parked (or never given the controls) that no station has asked anything for
        READER_YIELD_S, by the agent's own word: nobody flies with it."""
        silent = record.get("silentS")
        return record["control"] == "0" and silent is not None and silent >= READER_YIELD_S

    def _own_unnamed(self, record) -> bool:
        """A parked agent that names no station's id, only this PC: started while Credential Manager did not work
        (agent_guard takes it for this station's own too)."""
        mine = _plain(self._station_name) or "станція"
        return not record["owner"] and record["control"] == "0" and record["ownerName"] == mine

    def _foreign_there(self, session) -> bool:
        if not self._owner_noted or time.monotonic() - self._owner_noted_at < SILENT_S:
            return False  # a pilot by handover, still named there by the old one (or in this look): its key may steer
        record = session_record(session, self._wall(), self._resume_secret(create=False))
        return bool(record and not record["mine"] and record["owner"])

    def _start_refused(self, why):
        """agent_guard ended the start: nothing was stopped or changed. The camera is looked at again soon."""
        self._adopt_read = ""
        self._next_try = time.monotonic() + READER_LOOK_S
        if why == "foreign" and self._enabled:
            # Another station's agent runs where this pilot's one was: its own is gone, nothing it sends is taken. It
            # joins that one as a reader, and may take the drone back there («Забрати керування»).
            self._stop_claim()
            self._stop_sending()
            self._forget_session()
            self._next_try = 0.0
            self._message = "На камері вже працює інша станція: керування звідси не йде."
            camera_journal.note(self._host, "агент: на камері вже агент іншої станції, приєднуюсь до нього", "ні")
        elif (
            why == "foreign"
            and self._session
            and not self._reader
            and time.monotonic() - max(self._status_at, self._started_at) >= SILENT_S
        ):
            # Status only, and its agent is gone: another station's one runs there. That one is joined as a reader.
            self._boot_agent = False
            self._stop_sending()
            self._next_try = 0.0
        elif why == "armed":
            self._message = "Дрон цієї камери зараз у польоті з іншої станції: чекаю, камеру не чіпаю."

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
        self._take_end()
        self._off_done()
        feed = getattr(self._actions, "setFeeding", None)
        if callable(feed) and self._enabled:
            feed(False)
        self._send_timer.stop()
        self._arm_forget()
        self._arm_word = ("", None, 0.0)
        self._rudder_known = False  # the next camera's controller is asked afresh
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
        self._axes.reset()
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
            self._armed_at_seen = telemetry.get("armedAt")
            self._note_word(self._armed_seen)
            self._switches_seen = telemetry.get("fcSwitches")
            self._switches_part = _switches_partly(telemetry)
            if "rudderArm" in telemetry:
                self._rudder_seen = telemetry.get("rudderArm") or {}  # {} = off, or not read yet
            self._rudder_known = self._rudder_known or "armingRudder" in telemetry
        except Exception:  # noqa: BLE001 - read while the screen changed it: the last values stand
            pass
        return self._armed_seen, self._switches_seen

    def _send_frame(self):
        """The radio's channels as they are; nothing is sent without them (the agent's failsafe then). Runs in the
        control thread (ControlLoop): it never waits for the screen."""
        sock, host, key = self._sock, self._host, self._wire()
        if sock is None or self._hold_frames or (self._reader and not self._claim):
            # reopened: no frame before that camera's flight screen is shown (the drone's failsafe goes on); another
            # station steers: none of this one's channels go out
            return
        if not self._frames_allowed():
            return
        channels = self._channels_now()
        if channels is None:
            self._radio_gap_at = self._radio_gap_at or time.monotonic()
            return
        armed, switches = self._armed_for_hold()
        known = self._switches_or_last(switches)
        if self._raised_in_gap(channels, known, armed) or self._raised_unheard(channels, known):
            return
        hold = self.arm_hold
        if hold is not None:
            # «Заборона арму» (arm_block): a critical problem keeps the controller's ARM switch off while the drone is
            # known disarmed (and on while a hold goes on with the arm state turned unknown).
            channels = hold.apply(channels, armed, known, self._rudder_seen, may_start=self._still_disarmed())
        sent = [int(round(v)) for v in channels]
        self._note_arm_out(sent, known)
        self._note_risk(sent, known)
        with self._ctl_lock:
            self._seq += 1
            seq = self._seq
            self._sent = sent
            self._judge.note_sent(time.monotonic(), sent)
        frame = build_frame(seq, sent, key)
        try:
            sock.sendto(frame, (host, UDP_PORT))
            self._steered_at = time.monotonic()
            with self._ctl_lock:
                self._sent_count += 1
            tape = self.tape
            if tape is not None:
                tape.control(seq)
        except (OSError, ValueError) as error:
            control_log.warn("control-send", "control frame not sent", error)
        self._copy = (sock, host, frame)

    def _frames_allowed(self) -> bool:
        """Control frames go only from that camera's flight screen, whatever the drone does (owner 2026-12-24: «головне
        правило - керування тільки в польотному екрані»; it replaces his rule of 2026-12-17, frames from home while the
        drone is known armed). Any flight controller, any ARM channel: nothing at all is sent, not one channel lowered.
        Control thread: reads what the screen set."""
        if self._closed or not self._flown() or not (self._enabled or self._claim):
            return False  # (a frame begun just as the controls went off)
        return not self._arm_look or not self._arm_waits(*self._armed_for_hold())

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
        self._leave_control()
        if self._session and not self._busy and active != self._device and not self._off_waits():
            if not active and not self._enabled:
                # «Вийти» (home screen, no camera picked): the status-only agent STAYS on the camera and keeps
                # answering (2.1.5 on the owner's drone: it was killed at every «Вийти», so every «Почати політ»
                # started it again and fc_link meanwhile logged in to open the FC's UART, the open that hangs the
                # SSC30KQ under Betaflight's stream ~1 in 10; every agent start opens that port again too).
                pass
            elif self._left == self._device and self._armed():
                # Another camera is flown now and this drone may still be in the air: nothing is stopped on its camera (the
                # agent goes on without the controls), and the pilot coming back finds it by the camera's session file.
                self._stop_sending()
                self._adopt_read = self._boot_tried = ""
                self._next_try = 0.0
                QTimer.singleShot(0, self, self._ensure)
                return
            # The pilot picked another camera: this one's agent stops. The controls are off already (_leave_control); an
            # agent whose controls cannot be switched is stopped on the known ground only.
            elif not self._enabled or not self._armed():
                kind = "stop" if self._enabled else "drop"
                self._stop_sending()
                self._stop_on_camera(kind)
                return
        elif self._session and not self._busy and self._enabled and not self._hold_frames and not self._flown():
            # The home screen with the controls on and an agent that cannot switch them off (_leave_control): known on
            # the ground it is started again without them. Maybe in the air it gets no frames and ends its hold itself.
            if not self._armed():
                self._stop_sending()
                self._install(None, control=False, kill=True)
                camera_journal.note(self._host, "агент: головний екран — керування вимкнено (дрон на землі)", "так")
                return
        self._retarget()
        if self._sock is None:
            return
        self._judge_read()
        self._word_look()
        self._choose_path()
        video = self._video_request()
        # The other paths first (a quicker one's answer comes before the one in use: never a later number that makes
        # the request in use «old» on the agent).
        self._probe_paths(video)
        self._claim_repeat()  # before the request: its answer already says what came of it
        self._open_say()
        seq = self._next_seq()
        self._pings[seq] = (time.perf_counter(), self._sent_count, self._host)
        if self._reader:  # the agent takes only a reader's wish for the flight controller's data (it sees the flight)
            request = build_status_request(seq, 0, self._wire(), fc_data=self._fc_on, control=self._said_control())
        else:
            # This station only read the camera, which started again: who flew it comes first, nothing of the video is ours.
            awaited = self._pilot_awaited(self._device)
            request = build_status_request(
                seq,
                self._fec_pct,
                self._wire(),
                fc_data=self._fc_on,
                control=self._enabled and self._live,
                video=video,
                hold_ms=self.hold_ms(),
                follow_port=0 if awaited else self._follow_port(self._host),
                pause_video=self.pause_video() and not awaited,
                flight=self._flown() and not awaited,
            )
        try:
            self._sock.sendto(request, (self._host, UDP_PORT))
        except OSError:
            pass
        self._hello(video)
        self._former_ask()
        self._boot_probe = self._boot_probe_key()
        if self._boot_probe:
            # The camera may have restarted: its own boot agent is asked too (numbers from the boot key's own clock).
            key, record = self._boot_probe
            probe_seq = boot_seq(float(record["made"]), self._wall())
            self._hello_seqs = (self._hello_seqs + [probe_seq])[-HELLO_KEPT:]
            probe = build_status_request(
                probe_seq,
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
        if self._enabled and self._boot_agent and time.monotonic() - self._status_at <= ANSWER_MAX_AGE:
            if self._may_take(self._link_before()):
                self._controls_back()  # it could not be asked when it first answered (the station was busy)
        elif self._boot_agent and time.monotonic() - self._status_at <= ANSWER_MAX_AGE:
            self._repair_not_needed()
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
            hello = parse_hello(data, self._wire())
            if hello is not None:
                self._heard_hello(source, hello)
                continue
            piece = parse_fc_data(data, self._wire())
            if piece is not None:
                self._fc_take(*piece)
                continue
            target = parse_camera_target(data, self._wire())
            if target is not None:
                self.cameraTarget.emit(target)
                continue
            answer = parse_encoder_answer(data, self._wire())
            if answer is not None:
                self._enc_answer(answer)
                continue
            take = self._take
            taken = take is not None and parse_status(data, take["key"]) is not None
            if taken:
                self._take_taken()
            wire = signed = self._wire()
            status = parse_status(data, wire)
            plain = status is None and wire != self._key
            if plain:
                # tagged with the key itself: the agent's answer to a «hello» (it started again, or this is the first)
                status = parse_status(data, self._key)
                asked = self._pings.get(status["seq"]) if status is not None else None
                if asked is not None and len(asked) > 3:  # a slower path's delay: for the eyes only, nothing else of it
                    self._pings.pop(status["seq"])
                    path = self._path(asked[2])
                    path["shownAt"] = time.monotonic()
                    path["shown"] = (path["shown"] + [round((time.perf_counter() - asked[0]) * 1000)])[-PATH_SAMPLES:]
                    continue
                if status is not None and status["seq"] not in getattr(self, "_hello_seqs", ()):
                    continue
            if status is None:
                if self._former_status(data):
                    continue
            if status is None:
                probe = self._boot_probe
                status = parse_status(data, probe[0]) if probe else None
                if status is None:
                    continue
                self._take_boot_agent(*probe, status)
                signed = probe[0]
            if self._reader and status["seq"] <= self._confirm:
                continue
            asked = self._pings.pop(status["seq"], None)
            self._start_from(status, status["seq"], asked is not None)
            if asked is not None:
                at, sent, path = asked[:3]
                rtt = round((time.perf_counter() - at) * 1000)  # perf_counter: monotonic steps 15.6 ms on Windows
                self._path_answered(path or source, rtt)
                if path and path != self._host:
                    continue  # a probe of another path: its delay only (the one in use gives the status)
                self._rtt_ms = rtt
                if self._counts and status["frames"] < self._counts[-1][1]:
                    self._counts = []  # the agent started again: its count began from zero
                self._counts = (self._counts + [(sent, status["frames"])])[-LOSS_WINDOW:]
            # Two answers may change places on the way (audit 2026-12-31, K1): who steers is taken from the newest one only,
            # else the drone just given away would be this station's again for a moment. The answer to a «hello» too, but
            # its own number is never the measure: the agent does not keep it. Nor is the number of the «take» (asked several
            # times, so answered several times): under the new key it is far ahead of all that follow, for hours or weeks.
            newest, foreign = self._slots_seq, status["seq"] == self._take_seq
            if newest is not None and newest[0] == signed and self._status and (foreign or status["seq"] < newest[1]):
                status = {**status, "slots": self._status.get("slots")}
            elif not plain and not foreign:
                self._slots_seq = (signed, status["seq"])
            self._status = status
            self._status_at = self._answer_at = time.monotonic()
            self._former = None  # the key in use is answered
            if self._quiet and self._quiet[0] == self._device:
                self._quiet = None
            if self.tape is not None and asked is not None:
                self.tape.status(at, sent, status)
            if self._off_seq and status["seq"] >= self._off_seq and not status.get("control"):
                self._off_done()
            self._start_lost = False  # the key in use works: no agent of ours is lost
            if self._message == NOT_CONNECTED:
                self._message = ""
                self.changed.emit()
            if taken and self._enabled:
                self._ask_status()  # the controls' bit at once
            elif take is not None and status["seq"] == take["seq"] and self._take is take:
                self._take_failed("не взяв")
            self._note_pause(status.get("videoPause"))
            self._role_from(status, counted=not plain)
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
                if parked and status.get("switchable"):
                    self._unparked = False
                    self._unpark_wait = time.monotonic() + UNPARK_WAIT_S
                    self._unpark()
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
        return self._paths.setdefault(host, {"rtt": [], "at": 0.0, "hello": 0.0, "shown": [], "shownAt": 0.0})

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
        called from works camera → station; the station moves there at once when the one in use is silent.

        After a cut of every path the camera calls on all of them in one moment: the slower one's call, 40 ms after the
        one in use had called too, took the commands away for seconds, or to and fro. Both called = the answers decide
        (_choose_path, at the next request)."""
        if not host or not self._session:
            return
        # Only a newer call than any heard in this session: a copy played back from elsewhere moves nothing.
        if hello["seq"] <= self._hello_seq:
            return
        self._hello_seq = hello["seq"]
        now = time.monotonic()
        self._path(host)["hello"] = now
        if host == self._host or now - self._path(self._host)["hello"] <= PATH_FRESH_S:
            return
        if self._silent_for() >= PATH_SILENT_S and self._path_allowed(host):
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
        hosts += [h for h in list(self._paths) if h not in hosts and self._path_allowed(h)]  # (worker threads ask too)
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
        never the video's port (the pilot's type is never changed by a probe).

        A probe of a SLOWER path comes after the next request on the one in use, and the agent refuses its number as
        old: it was never answered, the tunnel's delay stayed «—» while the agent was asked over the LAN (2026-12-31).
        So its delay is also asked by a request tagged with the key itself (as _hello): the agent answers it whenever it
        comes and takes nothing from it, its check of the numbers stays as it is. That delay is only SHOWN (pathsFor):
        _choose_path goes by the numbered probes as ever. Its samples are 15 s old beside the 1.5 s of the path in use, so
        a short stall of the LAN would send the controls through the tunnel, and they would stay there. An agent that
        names no start: only the numbered one, as before."""
        if not self._session or self._sock is None or not self._key:
            return
        now = time.monotonic()
        if self._silent_for() < PATH_SILENT_S and now - self._probe_at < PATH_PROBE_S:
            return
        others = self._path_candidates()
        if not others:
            return
        self._probe_at = now
        start = self._start
        plain = bool(start) and start[0] == self._key and self._silent_for() < PATH_SILENT_S
        for host in others:
            if plain:
                seq = self._next_seq()
                self._pings[seq] = (time.perf_counter(), self._sent_count, host, "shown")
                try:
                    self._sock.sendto(build_status_request(seq, 0, self._key, fc_data=self._fc_on), (host, UDP_PORT))
                except OSError:
                    pass
            seq = self._next_seq()
            self._pings[seq] = (time.perf_counter(), self._sent_count, host)
            if self._reader:  # as on the path in use: only the wish for the flight controller's data
                request = build_status_request(
                    seq, 0, self._wire(), fc_data=self._fc_on, control=self._enabled and self._live
                )
            else:
                request = build_status_request(
                    seq,
                    self._fec_pct,
                    self._wire(),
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
        answer: the clearly quicker one (median of its last delays), at most once per PATH_HOLD_S.

        A path the camera only called from is one it is heard on, maybe not one that takes the commands: its delays are
        of long ago. It is the last choice when the one in use is silent, and never «the quicker one» (the commands went
        every 10 s into a path that was dead station → camera)."""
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
        answered = {h: p for h, p in fresh.items() if now - p["at"] <= PATH_FRESH_S}
        if self._silent_for() >= PATH_SWITCH_S:
            if not answered and now - self._path(self._host)["hello"] <= PATH_FRESH_S:
                return  # the camera called from the one in use too: this request goes both ways, the answers decide
            best = min(fresh, key=lambda h: (h not in answered, _median(fresh[h]["rtt"]) if fresh[h]["rtt"] else 1e9))
            self._move_to(best, "шлях до камери змінився")
            return
        mine = self._paths.get(self._host, {}).get("rtt") or []
        if len(mine) < PATH_SAMPLES or now - self._moved_at < PATH_HOLD_S:
            return
        ours = _median(mine)
        quick = {h: _median(p["rtt"]) for h, p in answered.items() if len(p["rtt"]) >= PATH_SAMPLES}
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

    def path_ms(self, device_id, host):
        """The last delay of this path to the camera for the screen, None when there is none of the last probes'."""
        at, delays = self._path_shown(host) if device_id == self._device else (0.0, [])
        return delays[-1] if delays and time.monotonic() - at <= 2.5 * PATH_PROBE_S else None

    def path_age(self, host) -> float:
        """Seconds since the answer path_ms is from."""
        return max(0.0, time.monotonic() - self._path_shown(host)[0])

    def _path_shown(self, host):
        path = self._paths.get(host)
        if path is None:
            return 0.0, []
        return max((path["at"], path["rtt"]), (path["shownAt"], path["shown"]), key=lambda one: one[0])

    def pathsFor(self, device_id) -> dict:
        """The paths to the camera and their last delays (Зв’язок / tests)."""
        if device_id != self._device:
            return {}
        out = {}
        for host, path in self._paths.items():
            delays = path["rtt"] or path["shown"]
            out[host] = {"rttMs": _median(delays) if delays else None, "inUse": host == self._host}
        return out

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
            frame = build_zone_target(self._zone_seq, x, y, vx, vy, self._wire(), off, flags, age_ms)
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
            self._sock.sendto(build_encoder_request(seq, item["path"], self._wire()), (self._host, UDP_PORT))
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
        for newer in self._enc_queue:
            if newer["key"] == item["key"]:  # a newer one of the same kind came meanwhile: that one goes, in its turn
                newer["waits"], newer["tries"] = item["waits"] + newer["waits"], item["tries"]
                break
        else:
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
        if self._session and self._at_session(host) and self._runs_ours(self._device):
            return True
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

    def _at_session(self, host) -> bool:
        """This address belongs to the camera of the session: the path in use, or another way to the same camera. The
        path moves by itself, so who asks may still name the one before (trial 2.1.54-rc1: no full frame after a cut)."""
        if not host or not self._device:
            return False
        if host == self._host:
            return True
        items = list(getattr(self._devices, "items", None) or [])
        if any(x.get("host") == host and x.get("id") != self._device and not x.get("archived") for x in items):
            return False  # another camera has this address now
        if host in self._path_candidates():
            return True
        item = next((x for x in items if x.get("id") == self._device), {})
        try:
            return host in (str(item.get("host") or ""), self._control_host(self._device))
        except Exception:  # noqa: BLE001 - no address now
            return False

    NO_AGENT = {"state": "failed", "message": "Прошивка камери ще не відповідає. Спробуйте за хвилину"}

    # A camera without Uhiles (only to be flashed): nothing on it takes the station's video settings.
    NOT_OURS = {"state": "unsupported", "message": "Камера ще не на прошивці Uhiles"}

    def encoder_call(self, host, path) -> dict:
        """KeyFrameRequester / CameraNight on our firmware (Waybeam through the agent): {"state": ...}. A full frame
        asked while the agent does not answer yet goes over SSH (SSH_IDR), from a worker thread only. Another station
        flies this camera: nothing is sent (its agent takes no request from here), never an SSH login either."""
        asked = host  # SSH goes where it was asked: the agent's own path may be the one that is silent
        if self._session and self._at_session(host):
            host = self._host  # the agent is asked on the path it answers on
        if self._reader and host and host == self._host:
            return {"state": "failed", "message": self.readOnlyWhy}
        idr = (
            path == "/request/idr"
            and threading.current_thread() is not threading.main_thread()
            and self.ours_host(asked)
        )
        if idr and self._idr_direct(host):
            # Sent to the agent at once, never waiting for its answer (the relay asks again until a whole full frame
            # comes). An agent silent IDR_SSH_AFTER_S (a power cycle in flight, owner's drone 2026-12-10: the session
            # still stood 20 s): over SSH too, in a thread of its own, so the quick asks go on meanwhile.
            if time.monotonic() - max(self._status_at, self._started_at) >= IDR_SSH_AFTER_S:
                thread_start.start(
                    threading.Thread(target=self._idr_over_ssh, args=(asked,), name="key-frame-ssh", daemon=True),
                    lambda: None,  # asked again until a full frame comes
                )
            return {"state": "applied"}
        if idr and not self._answering(host):
            return self._idr_over_ssh(asked)  # no agent session yet (it is being started): SSH is the only way
        status = self.encoder(host, path)
        if status is None and not self.runs_ours_at(host):
            if idr:
                return self._idr_over_ssh(asked)
            return dict(self.NO_AGENT if self.ours_host(asked) else self.NOT_OURS)
        if idr and status == 0:
            return self._idr_over_ssh(asked)  # the agent did not pass it on: over SSH too
        self._idr_ssh_left = SSH_IDR_TRIES  # the agent carries the asks again
        if status is None or 200 <= status < 300:
            return {"state": "applied"}
        return {"state": "failed", "message": "Камера не відповіла. Спробуйте ще раз"}

    def _idr_direct(self, host) -> bool:
        """A full frame asked from the agent of the camera at this address straight from this (worker) thread: no queue on the
        station's own thread, no wait for the answer (it is read and dropped there). False when no agent session of
        ours has that camera (then the usual way)."""
        sock, key, at = self._sock, self._wire(), self._host
        if not (self._session and not self._reader and sock is not None and key and at and self._at_session(host)):
            return False
        if not self._runs_ours(self._device):
            return False
        try:
            sock.sendto(build_encoder_request(self._next_seq(), "/request/idr", key), (at, UDP_PORT))
        except (OSError, ValueError, AttributeError):
            return False
        self.idr_direct += 1
        camera_journal.note(at, "агент → повний кадр (напряму)", "надіслано")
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
        if self._run_async and not thread_start.up(self._fc_thread):
            self._fc_thread = threading.Thread(target=self._fc_loop, name="fc-agent", daemon=True)
            thread_start.start(self._fc_thread)
        if self._session and not self._busy:
            self._ask_status()  # at once, not at the next half second

    def fc_stop(self):
        """No more data: the agent lets the port go at the next status request (or by itself after 3 s)."""
        self._fc_on = False
        self._fc_sink = None
        self._fc_restart()

    def _may_ask(self) -> bool:
        """The agent takes the read-only questions from the pilot; a reader hears the answers. Once the pilot is silent
        nobody asks, and a Betaflight / INAV says nothing by itself: the arm state would be gone in 3 s, the channels in
        8 s, and «Забрати керування» (20 s) could never be allowed. An older agent drops a reader's questions.
        A pilot that never steered through the camera may only sit on its home screen, where nobody asks: with the flight
        open here it is asked too, else the drone is never known as disarmed and this flight never gets it (the agent
        drops these while that pilot asks by itself)."""
        if not self._reader:
            return True
        steer_age = self._pilot_steer_age()
        if steer_age is None and self._flown():
            return True
        return max(self._pilot_silence(), steer_age or 0.0) >= READER_ASK_S

    def fc_ask(self, command) -> bool:
        """One MSP read question to the flight controller through the agent."""
        if not self._fc_on or self._sock is None or not self._key or int(command) not in MSP_READS:
            return False
        if not self._may_ask():
            return False
        seq = self._next_seq()
        try:
            self._sock.sendto(build_msp_ask(seq, [command], self._wire()), (self._host, UDP_PORT))
            return True
        except (OSError, ValueError):
            return False

    def fc_ask_params(self, indexes) -> bool:
        """ArduPilot parameters to READ through the agent (fc_switches.MAV_PARAM_NAMES indexes): the answers come back
        as PARAM_VALUE in the flight controller's own data."""
        if not self._fc_on or self._sock is None or not self._key or not self._may_ask():
            return False
        try:
            self._sock.sendto(build_param_ask(self._next_seq(), indexes, self._wire()), (self._host, UDP_PORT))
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

    def set_camera_two_big(self, big: bool):
        """Camera 2 is on the pilot's full screen: said with every status request, the camera forgets it 3 s after the
        last one (never saved; a station that only looks sends no such word)."""
        self._camera_two_big = bool(big)

    def set_video_report(self, report: dict):
        """Once a second in flight: the link as the station saw it (losses, uneven arrival, ping, video lost)."""
        now = time.monotonic()
        if now - self._video_report_no_at >= REPORT_SECOND_S:
            # A new number at most once a real second, however often the figures come (e2e 10d+++: twice a second
            # counted each second twice on the camera and a Starlink handover stepped «Авто» down).
            self._video_report_no = (self._video_report_no + 1) & 0xFF
            self._video_report_no_at = now
        self._video_report = {**dict(report or {}), "second": self._video_report_no} if report else {}
        self._video_report_at = now

    def set_presets_table(self, text: str, table_id: int):
        """The station's presets and «Авто»'s limits: sent when the camera holds another table."""
        self._table = (text, int(table_id))
        self._table_sent_at = 0.0
        self._send_table()

    def _video_request(self) -> dict | None:
        if self._video_want is None or not self._video_device or self._video_device != self._device:
            return {"number": 0} if self._table else None
        fresh = time.monotonic() - self._video_report_at < 2.5  # figures older than this are not «this second»
        report = self._video_report if fresh else {}
        return {**self._video_want, "report": report, "cameraTwoBig": self._camera_two_big}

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
            self._sock.sendto(build_presets_table(seq, text, self._wire()), (self._host, UDP_PORT))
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

    def own_id(self) -> str:
        """``_me`` for the video's push (camera_outgoing.guard), "" while this station has no secret yet: asked from a
        worker thread, so it is never made here."""
        secret = self._resume_secret(create=False)
        return owner_of(secret) if secret else ""

    def _node(self) -> str:
        """This station's place in its group ('' = none): the name the camera takes a station away by."""
        try:
            return str(self.station_node() or "") if self.station_node is not None else ""
        except Exception:  # noqa: BLE001
            return ""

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

    def video_elsewhere(self, device_id) -> bool:
        """For the screen: no video of this camera here is no fault, another station flies it. Unlike ``video_mine`` it
        holds through this station's tries to read a camera that fell silent (its boot key) and while the pilot's
        station puts its agent back after a camera restart. Whoever steers the drone from here is never told so."""
        if self._reader and device_id == self._device:
            return True
        if not device_id or self._enabled:
            return False
        awaited = self._pilot_awaited(device_id)
        if self._session and not (self._adopting_until and self._adopt_parked):
            return awaited and self._boot_agent and device_id == self._device
        # The reading ended by silence and nothing has answered since: one outage, one alarm (reader_watch).
        fell_silent = bool(self._quiet and self._quiet[0] == device_id and self._quiet[2])
        return awaited or fell_silent or device_id in self._foreign

    def flown_elsewhere(self, device_id) -> bool:
        """For this station's side readers (the dish on the drone, «Обладнання», the logs after a flight): another station
        flies this camera, so no login of theirs takes its one core from the pilot's video. Before the agent has told
        who flies, the group's list does; an agent that answers to this station knows better than the list."""
        if self.video_elsewhere(device_id):
            return True
        if not device_id or self._enabled or (self._has_answer() and device_id == self._device):
            return False
        try:
            return bool(self.group_flown(device_id))
        except Exception:  # noqa: BLE001 - not known: read as ever
            return False

    def _has_answer(self) -> bool:
        """This station has an agent session, and not one it only tries: a parked or boot key that nothing has answered yet
        says nothing about who flies (review of PR 1082: a viewer that flew this camera before logged in meanwhile)."""
        return self._session and not (self._adopting_until and self._adopt_parked)

    def pilot_notes(self, device_id) -> bool:
        """For camera_guard: the pilot's own station leaves the camera its notes, so this one, which only watches, does not
        log in for them. Without notes a camera last known disarmed restarts its network (3 min), later itself (15 min):
        so only while the pilot's station was heard by the agent within TAKEOVER_S (a gap in this station's own link counts
        as silence too), never by the group's list alone on the camera opened here."""
        if not device_id or self._enabled:
            return False
        if self._reader and device_id == self._device and self._status:
            # (The home screen goes on reading the camera watched last.) An armed one is never restarted for want of
            # notes, and this station's own questions to its agent count as one.
            fresh = time.monotonic() - self._status_at <= ANSWER_MAX_AGE
            armed = self._status.get("fcArmed")
            return self._pilot_silence() < TAKEOVER_S or (
                fresh and armed is not False and (armed is True or self._heard_flown() is True)
            )
        if device_id != (getattr(self._devices, "activeId", "") or ""):
            try:
                # Who flies holds for up to 10 minutes, a camera without notes for 3: a flight may have ended since.
                return self.leave_alone(device_id) and (self._group_leaves(device_id) or not self._who.stale(device_id))
            except Exception:  # noqa: BLE001 - not known: noted as ever
                return False
        # Just opened: who flies is not read yet, or this station is only joining the pilot's agent.
        joining = device_id in self._foreign or (self._reader and device_id == self._device)
        if self._has_answer() and not self._reader:
            return False
        return self.flyer_unknown(device_id) or (joining and self._just_opened(device_id))

    def leave_alone(self, device_id) -> bool:
        """For what the home screen does on a camera by itself (its video's address, its facts, the guard's notes, the
        check after a start, the search of its flight controller): another station flies it, or it is not known yet, from
        the group (after a start) or from the camera itself (bench 2.1.54-rc14/rc15: a station's start alone took the
        pilot's second video down to 1-9 fps). Asked only right before a login: it may make one of its own. Never for the
        camera opened here or the one whose agent answers to this station."""
        if self._is_mine(device_id):
            return False
        return self._group_leaves(device_id) or self._camera_says(device_id) is not False

    def flown_by_other(self, device_id) -> bool:
        """Known now (only memory is read): another station flies it, or the group has not said yet who does."""
        if self._is_mine(device_id):
            return False
        return self._group_leaves(device_id) or self._who.flown(device_id)

    def flown_unsure(self, device_id) -> bool:
        """Nobody has said yet who flies: the camera has just started, the group was not heard after this station's start,
        or the camera was opened here only now. What takes the camera away waits then (who_flies.settle)."""
        word = self._take_word(device_id)
        if word == "own":
            return not self.answers_here(device_id)
        return word == "unsure" or (word == "" and self.flyer_unknown(device_id))

    def answers_here(self, device_id) -> bool:
        """The pilot's own station: no failed question stops the restart he has confirmed. A session just taken up again
        is no proof before its agent has answered: the drone may have been taken meanwhile. Nor is an older answer, from
        the moment another station may take the drone (the agent's pilot_left): this station unheard for TAKEOVER_S, or
        without channels for TAKEOVER_IDLE_S; at home at once."""
        if self._take_word(device_id) != "own" or not (self._enabled or self._status):
            return False
        age = time.monotonic() - self._answer_at
        if age < ANSWER_MAX_AGE:
            return True
        steer = (self._status.get("slots") or {}).get("steerMs")
        return self._flown() and not taken_by_time(age, None if steer is None else steer / 1000 + age)

    @Slot(str, result=str)
    def restartWhy(self, device_id):
        """Why this camera is not restarted from here ("" = it may be): said in place of the button. Asks nothing."""
        held = self.restart_held(device_id)
        return "Дроном керує інша станція: перезапустити камеру може лише вона." if held else ""

    def restart_held(self, device_id) -> bool:
        """The same for the restart itself. Only memory is read: another station flies this camera, the one opened here
        too. A station that merely reads its agent hears there when the pilot has landed: then anybody may restart it."""
        if not device_id or self._answers_as_own(device_id):
            return False
        # An agent before 2.1.54 names no pilot: another station's on a camera not read here counts, landed or not.
        return self._take_word(device_id) == "flown" or (not self._reader and device_id in self._foreign)

    def _answers_as_own(self, device_id) -> bool:
        """Steered from here, or its agent answers to this station as its own (the one the camera's image starts names
        whoever prepared the camera: no proof)."""
        if device_id != self._device:
            return False
        return self._enabled or (self._has_answer() and not self._reader and not self._boot_agent)

    def flown_word(self, device_id) -> str:
        """Only memory is read: the camera itself has said that another station flies it: "fresh" / "old"; "" = no."""
        if self._is_mine(device_id) or not self._who.flown(device_id):
            return ""
        return "old" if self._who.stale(device_id) else "fresh"

    def ask_who_flies(self, device_id) -> bool:
        """The person has pressed «▶»: an old word is asked again. → ``flyer_told`` comes with the answer."""
        return not self._is_mine(device_id) and self._who.ask_again(device_id)

    def being_asked(self, device_id) -> bool:
        """Only memory is read: the camera was asked who flies it and its word is waited for (seconds); nobody is known to."""
        if self._is_mine(device_id) or self.flown_by_other(device_id):
            return False
        return self._ensure_timer.isActive() and self._who.asking(device_id)

    def _is_mine(self, device_id) -> bool:
        """Opened in the flight screen here, or its agent answers to this station as its own (no camera at all counts)."""
        if not device_id or device_id == (getattr(self._devices, "activeId", "") or ""):
            return True
        if device_id != self._device or self._boot_of_flown(device_id):
            return False
        return self._enabled or (self._has_answer() and not self._reader)

    def _boot_of_flown(self, device_id) -> bool:
        """A camera another station flies has restarted, and the agent its image started answers to this one (it prepared
        the camera): that is no word about who flies."""
        opened = device_id == (getattr(self._devices, "activeId", "") or "")
        return self._boot_agent and not self._enabled and not opened and self._who.flown(device_id)

    def _group_leaves(self, device_id) -> bool:
        return self.listed_elsewhere(device_id) or bool(self.group_unsure())

    def _camera_says(self, device_id):
        """Does another station fly it, as the camera itself says: its agent's answers while this station reads them, else
        one login for all who want to know (who_flies). None: being asked."""
        if self._reader and device_id == self._device and time.monotonic() - self._status_at <= ANSWER_MAX_AGE:
            said = self._heard_flown()
            if said is not None:
                return said
        if not self._ensure_timer.isActive():
            return self._who.flown(device_id)
        return self._who.word(device_id)

    def _heard_flown(self):
        """The last answer of the agent this station reads: flown by another one? None: it does not say. No home screen asks
        for the video's pause = a flight screen is open (paused without being asked = «Авто» on a weak link, in flight).
        Remembered: it holds when the link falls silent. The agent a camera's image starts says «not asked» for its first
        2 minutes whatever the pilot's screen is: a camera just powered on counts as flown until then, as a guess. Its
        pilot, if there is one, puts his own agent there meanwhile. A pilot who steered
        until he fell silent flies on, as in the camera's note, when nothing says whether the drone is armed."""
        asked = (self._status.get("videoPause") or {}).get("asked")
        if asked is None:
            return None
        armed, silent = self._status.get("fcArmed"), (self._pilot().get("silentMs") or 0) / 1000
        heard = silent < TAKEOVER_S
        steered = (self._status.get("slots") or {}).get("steerMs") is not None and bool(self._status.get("control"))
        flown = who_flies.flies(armed, heard, asked is False, steered and not heard)
        unsure = silent if flown and armed is None and not heard else None
        # As boot_unknown in uhagent.c: an agent with no controls in it that has had no pilot yet.
        up, slots = self._status.get("uptimeS"), self._status.get("slots") or {}
        idle = not (self._status.get("control") or self._status.get("switchable") or slots.get("changes"))
        guess = bool(flown and armed is not True and idle and up is not None and up < who_flies.START_S)
        return self._who.heard(
            self._device, flown, up if guess else None, at=self._status_at, unsure=unsure, guess=guess
        )

    def listed_elsewhere(self, device_id) -> bool:
        """The group says another station flies this camera, and its agent does not answer to this one as its own."""
        if not device_id or (
            device_id == self._device and (self._enabled or (self._has_answer() and not self._reader))
        ):
            return False
        return bool(self.group_flown(device_id))

    def _just_opened(self, device_id) -> bool:
        now = time.monotonic()
        if self._who_asked[0] != device_id:
            self._who_asked = (device_id, now)
        return now - self._who_asked[1] < WHO_WAIT_S

    def flyer_unknown(self, device_id) -> bool:
        """The flight screen has just opened this camera and its agent was not read yet, so somebody may be flying it: the
        side readers wait for that first word (their logins together are what slows the pilot's video), at most
        WHO_WAIT_S. A camera without our firmware has no agent to ask: never."""
        if not device_id or device_id != (getattr(self._devices, "activeId", "") or ""):
            return False
        if self._enabled or ((self._has_answer() or self._reader) and device_id == self._device):
            return False
        if self._who_read == device_id or device_id in self._foreign:
            return False
        if not self._ensure_timer.isActive() or not self._runs_ours(device_id):
            return False
        return self._just_opened(device_id)

    def pilot_here(self, device_id) -> bool:
        """The agent of this camera answered just now, and it takes its controls from this station (an older agent names
        no pilot: it has only the station that started it). An old answer says nothing: another one may fly since."""
        if not device_id or device_id != self._device or not self._session or self._reader or not self._status:
            return False
        if time.monotonic() - self._status_at > ANSWER_MAX_AGE:
            return False
        if self._boot_agent and not self._enabled:
            return False  # the image's own agent names the station that prepared the camera, whoever flies it
        pilot = self._pilot()
        return (not pilot or pilot.get("id") == self._me()) and not self.video_elsewhere(device_id)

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
        name, node = self._slot_name(), self._node()
        self._busy = True

        def work():
            try:
                with self._shell_for(host) as shell:
                    code, _out = shell.run(join_command(me, key, name, start=True, node=node))
                ok = code == 0
                record["oldAgent"] = code == 3
            except Exception:  # noqa: BLE001 - the camera does not answer now: tried again later
                ok = False
            camera_journal.note(host, "агент: керує інша станція, ця читає стан", "так" if ok else "ні")
            self._done.emit("join", (device, host, key if ok else None, record))

        self._run(work, lambda: self._done.emit("join", (device, host, None, record)))

    def _start_reader(self, device, host, key, record):
        self._device, self._host, self._key = device, host, key
        self._fc_conf = (record or {}).get("fc")
        self._running_fs = (record or {}).get("failsafe")
        self._read_control = (record or {}).get("control", "")
        self._read_owner = (record or {}).get("owner", "")
        self._unparked = self._owner_noted = True
        self._session = True
        self._reader = True
        self._left = ""  # another pilot has the drone: nothing of ours goes on
        self._reader_left = None  # the pilot's agent runs again: joined (A5)
        self._pilot_seen = self._claim = self._offer = None
        self._joined_epoch = self._wall()
        self._joined_mono = self._mono()
        self._confirm = 0
        self._started_at = time.monotonic()
        self._answer_at = -1e9  # the camera it joins has not answered yet (the last answer may be another camera's)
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
        # The key was answered: the agent knows it (one it never answered replaces nothing).
        if self._status or self._confirm:
            self._former = {
                "device": self._device,
                "key": self._key,
                "start": self._start,
                "seq": self._seq,
                "from": self._seq,
                "control": self._said_control(),
                "epoch": (self._joined_epoch, self._joined_mono),
            }
        elif self._former:
            # Joined once more with nothing heard: another station may have taken the drone since, so an answer to what
            # was asked before this counts no more either.
            self._former["from"] = self._former["seq"]
        if self._claim or self._enabled:
            self._stop_claim()
        self._heard_flown()
        self._stop_sending()
        self._reader = False
        self._claim = self._asked = None
        self._adopt_read = ""  # the camera's session file is read again: who flies it now
        self._next_try = 0.0
        self.changed.emit()

    def _stop_claim(self):
        feed = getattr(self._actions, "setFeeding", None)
        if callable(feed):
            feed(False)
        self._send_timer.stop()
        self._arm_forget()
        self._copy_timer.stop()
        self._copy = None
        self._enabled = False
        self._live = False
        self._note_steering(False)

    def _role_from(self, status, counted=True):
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
        # Told only by an answer to something sent after the last claim: the agent takes no smaller number any more, so a
        # claim still on its way can never make this station the pilot after it said «не вдалося» (audit 2026-12-31, K3).
        # `counted`: not the answer to a «hello», whose number the agent does not keep.
        claim = self._claim
        if claim is None and not mine and self._reader:
            self._claimed = ("", 0)  # joined anew (another key) and another station is the pilot: that press is over
        if claim and counted and not mine and time.monotonic() > claim["until"] and status["seq"] > claim["seq"]:
            kind = self._claim["kind"]
            self._claim = None
            self._stop_claim()
            self._message = (
                "Передача не вдалася: станція-пілот уже забрала пропозицію."
                if kind == ACCEPT_KIND
                else f"Забрати керування не вдалося: {self._why_kept(pilot, slots.get('steerMs'))}"
            )

    def _why_kept(self, pilot, steer) -> str:
        """Why «Забрати» did not work: the pilot steers again, its station is back on the line (and
        may be without channels), or neither: the request itself was lost."""
        if taken_by_time((pilot.get("silentMs") or 0) / 1000, None if steer is None else steer / 1000):
            return "запит не дійшов до камери. Спробуйте ще раз."
        steers = steer is not None and steer < 2000  # its channels of this moment
        return f"{self._label(pilot)} " + ("знову керує." if steers else "знову на зв’язку.")

    def _become_pilot(self):
        # Nobody pressed «Прийняти» / «Забрати» here: the opened flight, however late its answer is. A press counts also when
        # its answers were lost and the camera was joined anew meanwhile (_claimed): the drone may be in the air, and only
        # here the controls go on past «лише на землі».
        pressed = self._claimed[1] if self._claimed[0] == self._device else 0
        pressed = (self._claim or {}).get("kind") or pressed
        opened = not pressed and self._open_at > 0
        kind = OPEN_KIND if opened else pressed or TAKE_KIND
        self._claimed = ("", 0)
        self._was_reader = ""
        self._claim = None
        self._reader = False
        self._role_note = ""
        self._foreign.pop(self._device, None)
        self._epoch = self._joined_epoch
        self._epoch_mono = self._joined_mono
        self._store_session()  # this station's key steers now: kept for its next start
        if not opened:  # an opened flight gets its controls as any other: _auto, with all its conditions
            if not self._enabled:
                self._control_on(live=True)
            self._note_steering(True)
        take = getattr(self._connections, "takeVideo", None)
        if callable(take):
            take(self._device)  # the video comes to the new pilot at once
        secret = self._resume_secret()
        command = owner_command(self._me(), self._slot_name(), wrap_key(secret, self._key) if secret else "")
        host = self._host

        self._owner_noted = False
        self._owner_command = (host, command)
        self._note_owner()
        text, why = {
            ACCEPT_KIND: ("Керування прийнято: тепер керуєте ви.", "handover-in"),
            OPEN_KIND: ("Політ відкрито: цей дрон тепер ваш.", "opened-in"),
        }.get(kind, ("Керування забрано: тепер керуєте ви.", "takeover-in"))
        self._message = "" if opened else text
        self._note_change(text, why, self._pilot(), report=not opened)
        self._ask_status()

    def _note_owner(self):
        """The camera's session names this station as the pilot now; tried again until it is written (another station and
        this one's own next start go by it)."""
        self._owner_next = time.monotonic() + RETRY_RUNNING_S
        host, command = self._owner_command

        def work():
            try:
                with self._shell_for(host) as shell:
                    ok = not self._closing_over and shell.run(command)[0] == 0
            except Exception:  # noqa: BLE001 - tried again
                ok = False
            self._done.emit("owner", (host, ok))

        self._run(work, lambda: self._done.emit("owner", (host, False)))

    def _become_reader(self, pilot):
        offered = bool(self._offer and self._offer["id"] == pilot["id"])
        # Nobody flew here: no alarm, no report. Left with the drone maybe in the air is not that.
        in_air = (self._left == self._device and self._armed()) or (
            getattr(self._telemetry, "telemetry", None) or {}
        ).get("armed") is True
        home = not offered and not self._enabled and not self._flown() and not in_air
        self._offer = None
        self._joined_epoch = self._epoch or self._wall()  # this key's numbers count from its own start
        self._joined_mono = self._epoch_mono if self._epoch else self._mono()
        self._stop_claim()
        self._reader = True
        self._left = ""  # another pilot has the drone: nothing of ours goes on
        self._adopting_until = 0.0
        self._forget_session()  # this station's key only reads now; the camera's session names the new pilot
        self._foreign[self._device] = pilot.get("station") or "інша станція"
        if offered:
            text = f"Керування передано: тепер керує {self._label(pilot)}."
        elif home:
            text = f"Політ із цим дроном відкрила {self._label(pilot)}."
        else:
            text = f"Керування забрала {self._label(pilot)}."
        self._role_note = text
        self._message = "" if home else text
        why = "handover-out" if offered else "opened-out" if home else "takeover-out"
        self._note_change(text, why, pilot, report=not home)

    def _note_change(self, text, why, pilot, report=True):
        camera_journal.note(self._host, "агент: " + text, "так")
        try:
            import flight_recorder

            flight_recorder.event("control-" + why, pilot=(pilot or {}).get("station", ""))
        except Exception:  # noqa: BLE001 - no recorder running
            pass
        reports = self.reports
        if report and reports is not None:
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
            self._sock.sendto(build_offer(self._next_seq(), target, self._wire()), (self._host, UDP_PORT))
        except OSError:
            pass

    def _offer_look(self):
        """Our offer: still pending, or run out (the drone stays with this station)."""
        self._offer_repeat()
        offer = self._offer
        if offer is None or self._reader:
            return
        if time.monotonic() > offer["until"]:
            # The agent counts its 15 s from the offer's arrival: taken back there too, else the other station could still
            # accept what this one calls over (audit 2026-12-31, K2).
            self._offer_take_back()
            self._message = f"Станція «{offer['station']}» не прийняла дрон: керування лишилось у вас."
            self.changed.emit()

    def _pilot_silence(self) -> float:
        if not self._reader or not self._status:
            return 0.0
        return (self._pilot().get("silentMs") or 0) / 1000 + (time.monotonic() - self._status_at)

    def _pilot_steer_age(self) -> float | None:
        """How long ago the pilot's last channels reached the drone; None: the agent does not say (before 2.1.54, or this
        pilot has never steered through it: it may fly with a radio of its own)."""
        steer = (self._status.get("slots") or {}).get("steerMs") if self._status else None
        return None if steer is None else steer / 1000 + (time.monotonic() - self._status_at)

    def _pilot_idle(self) -> float | None:
        """How long the pilot has not steered (audit 2026-12-31, M2); None: that does not count here. A drone with its own
        radio receiver, or a camera with no flight controller, is not steered through the camera at all: there only the
        station's whole silence counts, as before."""
        if self._fc_conf is None or own_receiver(getattr(self._telemetry, "telemetry", None)):
            return None
        return self._pilot_steer_age()

    def _may_be_taken(self) -> bool:
        """Another station may take the drone now: the agent's own rule (pilot_left), on the figures it said."""
        return taken_by_time(self._pilot_silence(), self._pilot_idle())

    def _arm_unsettled(self, telemetry) -> bool:
        """The read-back's ARM switch and the arm state disagree and no arm state came after that was first seen: the
        motors may have started or stopped this moment. An answer ARM_SETTLES_S later says which it is, also for a
        lost link, where a controller keeps the last pilot's switch on or shows its failsafe's low one for long."""
        armed, switches = telemetry.get("armed"), telemetry.get("fcSwitches")
        on = arm_block.arm_on(telemetry.get("rcChannels"), arm_block.main_entries(switches))
        if armed is None or on is None or on == armed:
            self._arm_apart_at = None
            return False
        said, read = telemetry.get("armedAt"), telemetry.get("rcChannelsAt")
        if said is None or read is None:
            return False
        if self._arm_apart_at is None:
            self._arm_apart_at = read
        return said <= self._arm_apart_at + ARM_SETTLES_S

    def _this_drone(self) -> dict:
        """The telemetry, {} while it is still the last camera's controller (_switch_map)."""
        if (getattr(self._fc_link, "stream_device", "") or self._device) != self._device:
            return {}
        return getattr(self._telemetry, "telemetry", None) or {}

    def _ask_key(self, kind, why):
        """A press answers this question only: this drone, what is asked (Ask.what; nothing when the radio matches, None: a
        refusal), every switch on both radios where it stands now, and the throttle as far from the drone's as now."""
        drone = self._this_drone()
        switches = self._channels_now(), drone.get("rcChannels"), drone.get("rcHeld")
        what = None if why and not isinstance(why, arm_block.Ask) else getattr(why, "what", frozenset())
        return (kind, self._device), switches, getattr(why, "gap", 0.0), what

    @staticmethod
    def _same_ask(before, now) -> bool:
        """Nearer to the drone's throttle, or a stick that trembles, is the same question; MATCH_US further is a new one.
        So is anything more that is asked about; less is not (a pot that trembles at the edge of «the same place»)."""
        if before[3] is None or now[3] is None or not now[3] <= before[3]:
            return False
        further = now[2] - before[2] > arm_block.MATCH_US
        return before[0] == now[0] and not further and all(map(arm_block.unmoved, before[1], now[1]))

    def _ready_to_steer(self, kind=ACCEPT_KIND) -> str:
        """Why this station cannot take the drone now ("" = it can): its radio must give the channels already, and its
        ARM / mode switches and throttle must be where the drone flies on (arm_block.handover_why, audit 2.1.26 A1); on
        a drone known disarmed only ARM must be off."""
        if getattr(self._actions, "via", "") != "script":
            return "Спершу підключіть пульт через наш скрипт (усі канали): без нього дрон піде у failsafe."
        channels = self._channels_now()
        if channels is None:
            return "Пульт не дає каналів: увімкніть його й перевірте підключення."
        telemetry = _without_receiver(self._this_drone(), kind)
        said = telemetry.get("armedAt")
        if self._arm_unsettled(telemetry):
            return "Станція перевіряє, чи працюють мотори. Зачекайте секунду."
        clock, came = time.monotonic(), telemetry.get("rcChannelsAt")
        now = arm_block.armed_now(telemetry.get("armed"), said, came)
        partly = telemetry.get("fcSwitchesKnown") is False
        self._unnamed_at = (self._unnamed_at or clock) if partly else None
        kept = telemetry.get("provider") == "MAVLink"  # there only an ArduPilot names its switches
        held = arm_block.RC_HELD_S if kept else arm_block.MSP_RC_HELD_S
        lost = now is not False and came is not None and clock - came > held
        learned = getattr(self._actions, "throttleChannel", None)
        throttle = learned() if callable(learned) else None
        throttle = arm_block.THROTTLE if throttle is None else throttle
        if kept:
            keeps_gas = telemetry.get("rcReceived") == 0 and telemetry.get("fcFailsafe") != fc_failsafe.OK
        else:  # a Betaflight before 2026.6.1 with MSP OVERRIDE: the last frame's throttle counts for ever (fc_failsafe)
            keeps_gas = telemetry.get("provider") == "MSP" and self._fc_notices(telemetry) not in (None, fc_failsafe.OK)
        return arm_block.handover_why(
            channels,
            None if lost else telemetry.get("rcChannels"),
            telemetry.get("fcSwitches"),
            now,
            take=kind == TAKE_KIND,
            throttle=throttle,
            drone_throttle=arm_block.drone_throttle(telemetry.get("provider"), throttle),
            whole=not partly,
            kept=kept,
            arm_named=telemetry.get("fcArmNamed"),
            since=telemetry.get("rcSinceArmed"),
            received=telemetry.get("rcReceived"),
            last=None if lost else telemetry.get("rcHeld"),
            grounded=telemetry.get("armedSaid") is False and said is not None and clock - said <= GROUND_WORD_S,
            reading=partly and clock - self._unnamed_at < NAMES_WAIT_S,
            mode=telemetry.get("flightMode"),
            last_gas=keeps_gas,
            unnamed=telemetry.get("fcUnnamed"),
            # «Тримати» longer than the pilot's silence: the drone still flies on the old pilot's throttle.
            held=self._status.get("state") in ("active", "hold"),
        )

    def _match_look(self):
        """«Прийняти» / «Забрати» waits: the live hint whether this radio matches the drone (with every status answer)."""
        hint, kind = "", ACCEPT_KIND if self.offerFrom else TAKE_KIND
        looks = self._reader and not self._claim and bool(self.offerFrom or self.canTakeOver)
        if looks:
            hint = self._ready_to_steer(kind)
        elif self._claim:
            # Watched on while the claim waits: begun anew with every answer it would never settle, and a lost «Забрати»
            # would not be sent again on a drone in its failsafe (its ARM reads low while the motors run).
            self._arm_unsettled(
                _without_receiver(getattr(self._telemetry, "telemetry", None) or {}, self._claim.get("kind"))
            )
        else:
            self._arm_apart_at = None  # the next offer looks anew
        old = self._asked and (
            not looks  # the pilot is back, or nothing is offered any more
            or not self._same_ask(self._asked[0], self._ask_key(kind, hint))
            or time.monotonic() - self._asked[1] > ASKED_S
        )
        if old:
            self._asked = None  # something changed, or it was long ago: asked anew
        if old or hint != self._match_hint:
            self._match_hint = hint
            self.changed.emit()

    @Property(bool, notify=changed)
    def radioReady(self):
        """This station's radio gives its channels: without it no drone can be taken («Підключіть пульт»)."""
        return getattr(self._actions, "via", "") == "script" and self._channels_now() is not None

    @Property(str, notify=changed)
    def handoverHint(self):
        """What to set on this station's radio before «Прийняти» / «Забрати керування» ("" = it matches the drone)."""
        return self._match_hint

    @Property(bool, notify=changed)
    def handoverAsk(self):
        """The hint is a question, not a refusal: the person may take the drone all the same, by two presses."""
        return isinstance(self._match_hint, arm_block.Ask)

    @Property(bool, notify=changed)
    def handoverAsked(self):
        """Pressed once on that question: the next press takes the drone."""
        return self._asked is not None

    @Slot()
    def forgetAsked(self):
        """The window closed, «Ні» too: the first press counts no more."""
        self._asked = None
        self.changed.emit()

    def _claim_now(self, kind):
        why, now = self._ready_to_steer(kind), time.monotonic()
        key = self._ask_key(kind, why)
        if isinstance(why, arm_block.Ask):
            if self._asked is None or not self._same_ask(self._asked[0], key) or now - self._asked[1] > ASKED_S:
                self._asked, self._match_hint = (key, now), why
                return False
            if now - self._asked[1] < ASK_READ_S:
                return False  # a double click is no answer
        elif why:
            self._refuse(why)
            return False
        if self._sock is None or not self._key:
            return False
        # The channels go out first (the agent drops a reader's), so the agent takes them from the very next frame: no
        # gap the flight controller would see.
        self._claimed = (self._device, kind)
        self._claim = {"kind": kind, "until": time.monotonic() + ACCEPT_WAIT_S, "seq": 0, "at": 0.0, "agreed": key}
        self._asked = None
        if (getattr(self._telemetry, "telemetry", None) or {}).get("armed") is None:
            # «disarmed» of before says nothing: the station that flew it may have armed it since.
            self._arm_word = ("", None, 0.0)
        self._control_on(live=True)
        self._send_frame()
        self._claim_send()
        self._ask_status()
        return True

    def _open_say(self):
        """This station's flight is open while another one is the camera's pilot: said with the status requests. The agent
        makes this station the pilot only when that one sits on its home screen and the drone is disarmed (owner
        2026-12-31: «пілот — той, хто відкрив політ»); in every other case nothing happens."""
        now = time.monotonic()
        if not self._reader or self._claim or not self._flown() or not self._status or self._sock is None:
            return
        if self.offerFrom or (getattr(self._telemetry, "telemetry", None) or {}).get("armed") is True:
            return
        if now - self._open_at < CLAIM_REPEAT_S:
            return
        self._open_at = now
        try:
            self._sock.sendto(
                build_claim(self._next_seq(), OPEN_KIND, self._wire(), self.hold_ms()), (self._host, UDP_PORT)
            )
        except OSError:
            pass

    def _claim_send(self):
        self._claim["seq"], self._claim["at"] = self._next_seq(), time.monotonic()
        try:
            claim = build_claim(self._claim["seq"], self._claim["kind"], self._wire(), self.hold_ms())
            self._sock.sendto(claim, (self._host, UDP_PORT))
        except OSError:
            pass

    def _claim_repeat(self):
        """«Прийняти» / «Забрати» is ONE UDP packet (audit 2026-12-31, K3): sent again with the next status requests, only
        while it may still be waited for, the agent's last answer still allows it and the radio still matches."""
        claim, now = self._claim, time.monotonic()
        if claim is None or not self._reader or now > claim["until"] or now - claim["at"] < CLAIM_REPEAT_S:
            return
        if claim["kind"] == ACCEPT_KIND:
            offer = (self._status.get("slots") or {}).get("offer")
            allowed = bool(offer) and offer["to"] == self._me()
        else:
            allowed = self._may_be_taken()
        why = self._ready_to_steer(claim["kind"]) if allowed else None
        if why == "" or (why and self._same_ask(claim["agreed"], self._ask_key(claim["kind"], why))):
            self._claim_send()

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
        return int(self._pilot_silence())

    @Property(str, notify=changed)
    def pilotState(self):
        """For a reader: «мовчить 12 с» (nothing comes from the pilot's station) or «не керує 31 с» (on the line, no
        channels); "" = it steers. Once the drone may be taken: the one of the two that allows it."""
        if not self._reader:
            return ""
        silent, idle = self._pilot_silence(), self._pilot_idle() or 0.0
        if silent >= PILOT_STATE_S and (silent >= TAKEOVER_S or idle < TAKEOVER_IDLE_S):
            return f"мовчить {int(silent)} с"
        return f"не керує {int(idle)} с" if idle >= PILOT_STATE_S else ""

    @Property(bool, notify=changed)
    def canTakeOver(self):
        """The pilot's station is silent for TAKEOVER_S, or on the line without steering for TAKEOVER_IDLE_S (the agent's
        own counts): this station may take the drone."""
        fresh = self._status and time.monotonic() - self._status_at <= ANSWER_MAX_AGE
        return bool(self._reader and fresh and not self._claim and self._may_be_taken())

    @Property(str, notify=changed)
    def idleNote(self):
        """The pilot's own side of it: nothing of this station's reaches the drone and another station may take it."""
        fresh = self._status and time.monotonic() - self._status_at <= ANSWER_MAX_AGE
        if self._reader or not self._session or not fresh or not self.stations or not self._may_be_taken():
            return ""
        return "Ви не керуєте дроном: інша станція може його забрати"

    @Slot(str)
    def offerTo(self, station_id):
        """«Передати керування» → that station: it is asked; the drone stays here until it accepts (OFFER_S)."""
        if self._reader or not self._session or self._sock is None:
            return
        target = next((r for r in self.stations if r["id"] == station_id), None)
        if target is None:
            return
        self._offer = {**target, "until": time.monotonic() + OFFER_S}
        self._offer_cancel_until = 0.0
        self._offer_sent_at = time.monotonic()
        try:
            self._sock.sendto(build_offer(self._next_seq(), station_id, self._wire()), (self._host, UDP_PORT))
        except OSError:
            pass
        self._message = ""
        self.changed.emit()

    @Slot()
    def cancelOffer(self):
        if self._offer is None or self._sock is None:
            return
        self._offer_take_back()
        self.changed.emit()

    def _offer_take_back(self):
        self._offer = None
        self._offer_cancel_until = time.monotonic() + OFFER_RESEND_S
        self._offer_sent_at = time.monotonic()
        try:
            self._sock.sendto(build_offer(self._next_seq(), "", self._wire()), (self._host, UDP_PORT))
        except OSError:
            pass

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
    def _boot_records(self, strict=False) -> dict:
        """strict: a vault that could not be read raises (before a write: all cameras' keys are in one record)."""
        if self._vault is None:
            return {}
        try:
            raw = self._vault.get(BOOT_VAULT)
        except Exception:  # noqa: BLE001
            if strict:
                raise
            return {}
        try:
            records = json.loads(bytes(raw).decode()) if raw else {}
            return records if isinstance(records, dict) else {}
        except Exception:  # noqa: BLE001 - nothing stored, or broken: a new key is made
            return {}

    def _boot_record(self, device, strict=False) -> dict | None:
        """This camera's boot key {key, made, fc}, or None (never written there, no Credential Manager)."""
        record = self._boot_records(strict).get(str(device or ""))
        try:
            if len(bytes.fromhex(record["key"])) == 16 and float(record["made"]) > 0:
                return record
        except (TypeError, KeyError, ValueError):
            pass
        return None

    def _boot_keep(self, device, record):
        try:
            records = self._boot_records(strict=True)
            records[str(device)] = record
            self._vault.put(BOOT_VAULT, json.dumps(records).encode())
        except Exception:  # noqa: BLE001 - no Credential Manager: the camera's boot agent is found over SSH then
            pass

    def _boot_for(self, device, link):
        """(text, md5, record) of the boot config this station wants on the camera, or None (no Credential Manager:
        the key could not be kept). The same key until it is BOOT_KEY_DAYS old."""
        secret = self._resume_secret()
        if self._vault is None or not secret or not device:
            return None
        try:
            record = self._boot_record(device, strict=True)
        except Exception:  # noqa: BLE001 - not known: a new key would go to the camera and not be kept here
            return None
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
            node=self._node(),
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
            self._boot_keep(device, {**record, "put": self._boot_mark(digest)})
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
        Controls that were on go on again once it takes them (_take_ask), else through a new agent with a fresh key."""
        self._boot_probe = None
        self._boot_agent = True
        if rc_of(self._fc_conf):
            self._fc_before = (self._device, self._fc_conf)
        self._fc_conf = record.get("fc") if (status.get("fc") or {}).get("configured") else None
        self._epoch = float(record["made"])
        self._epoch_mono = self._mono() - max(0.0, self._wall() - self._epoch)
        self._new_key(key, boot_seq(self._epoch, self._wall()))
        self._counts = []
        self._fc_wait_until = 0.0
        self._fc_wait_why = ""
        self._started_at = time.monotonic()
        self._answer_at = -1e9  # the camera it joins has not answered yet (the last answer may be another camera's)
        self._running_fs = None
        with self._ctl_lock:
            self._judge.reset()  # nobody gets the channels now: the verdict is earned again
        self._axes.reset()
        self._fc_restart()
        self._store_session()
        camera_journal.note(self._host, "агент: камера перезапустилась, її власний агент уже відповідає", "так")
        if self._enabled:
            self._live = False
            QTimer.singleShot(0, self, self._controls_back)
        else:
            QTimer.singleShot(0, self, self._repair_not_needed)

    def _repair_not_needed(self):
        """The controls are not on (the home screen, or a flight just opened), and the camera's own agent answered while the
        station's start over SSH was on its way. That one is given up while it has stopped nothing yet, when the camera's
        agent has all it would bring: the agent takes the rest by one signed request (_ensure). Bench 2.1.53: ▶ pressed
        meanwhile got its controls only after that start, 15 s later."""
        if self._enabled or not self._boot_agent or not self._busy or self._repair is None or self._take:
            return
        nonce, link = self._status.get("take") or "", self._fc_link_now()
        if not nonce or nonce == self._take_asked or rc_of(link) is None or not self._resume_secret():
            return
        if not self._boot_current(self._device, link) or not self._repair.drop():
            return
        self._repair = None
        self._busy = False
        self._next_try = 0.0
        camera_journal.note(self._host, "агент: камера відповіла сама, запуск по SSH скасовано", "так")
        self._ensure()
        self._auto()  # a flight is open already: the controls too, at once

    def _controls_back(self):
        """The controls were on when the camera restarted: its own agent takes them; an older one, or one that cannot, goes
        and a new agent with them is started. The station's repair over SSH may be on its way already (the camera was
        silent for SILENT_S, bench 2.1.47, bug 3: 15 s more without the controls): given up while it has changed nothing
        yet. Any other work is waited for (_ask_status and _ensure look again)."""
        if not self._enabled or not self._boot_agent:
            return
        link = self._link_before()
        if self._busy:
            if not self._may_take(link) or self._repair is None or not self._repair.drop():
                return
            self._repair = None
            self._busy = False
            camera_journal.note(self._host, "агент: камера відповіла сама, запуск по SSH скасовано", "так")
        if not self._take_ask(link, control=True):
            self._install(None, control=True, kill=True)

    def _link_before(self):
        """The flight controller's port for the controls: as found now, else the one the agent before the restart had."""
        link = self._fc_link_now()
        if rc_of(link) is None and self._fc_before and self._fc_before[0] == self._device:
            return self._fc_before[1]
        return link

    def _may_take(self, link) -> bool:
        """The controls are on and the camera's own agent, started at boot, can be asked to take them now."""
        nonce = self._status.get("take") or ""
        # An agent that named its start takes the request only with that start's key: asked once it is in use.
        named = self._status.get("start") or ""
        return bool(
            self._enabled
            and self._boot_agent
            and not self._take
            and nonce
            and (not named or self._wire() != self._key)
            and nonce != self._take_asked
            and self._sock is not None
            and rc_of(fc_conf(link)) is not None
            and self._resume_secret()
        )

    def _boot_mark(self, digest) -> str:
        """The boot config and the agent program this station leaves on a camera, in one word (kept with the boot key)."""
        binary = hashlib.md5(self._binary.read_bytes()).hexdigest() if self._binary.is_file() else "-"
        return f"{digest}:{binary}"

    def _boot_current(self, device, link) -> bool:
        """On the ground: the camera's own agent has all this station would give one it starts now (the boot config with
        a key that is not old, the program). Else the station starts its own, which also renews them."""
        record = self._boot_record(device) if self._boot_agent else None
        boot = self._boot_for(device, link) if record else None
        return bool(boot) and boot[2]["key"] == record["key"] and record.get("put") == self._boot_mark(boot[1])

    def _take_ask(self, link, control) -> bool:
        """Asks the camera's own agent (started at boot, status only) to take the controls: True = asked, the answer comes
        within TAKE_WAIT_S or the station starts its own agent as before. Asked once a start of that agent. control:
        they are switched on right after (else they stay off until «▶»)."""
        nonce, secret, link = self._status.get("take") or "", self._resume_secret(), fc_conf(link)
        if self._take or not self._boot_agent or self._sock is None or not secret or rc_of(link) is None:
            return False
        if not nonce or nonce == self._take_asked:
            return False
        if self._status.get("start") and self._wire() == self._key:
            return False  # its start's key is not in use yet: asked with the next answer
        salt = self._random(16)
        key = take_key(self._wire(), nonce, salt)
        seq = self._next_seq()
        try:
            text = take_text(nonce, salt, link, self._failsafe, self.hold_ms(), wrap_key(secret, key))
            packet = build_take(seq, text, self._wire())
        except ValueError:
            return False
        self._take_asked = nonce
        self._take_seq = seq
        self._take = {
            "packet": packet,
            "seq": seq,
            "key": key,
            "link": link,
            "failsafe": self._failsafe,
            "control": control,
            "until": time.monotonic() + TAKE_WAIT_S,
        }
        self._busy = True  # nothing else is started on the camera meanwhile
        self._take_send()
        self._take_timer.start()
        self.changed.emit()
        return True

    def _take_send(self):
        try:
            self._sock.sendto(self._take["packet"], (self._host, UDP_PORT))
        except (OSError, AttributeError):
            pass  # the next one goes in TAKE_EVERY_MS

    def _take_tick(self):
        if self._take is None:
            self._take_timer.stop()
        elif time.monotonic() >= self._take["until"]:
            self._take_failed("не відповів")
        else:
            self._take_send()

    def _take_end(self):
        """The request is over, whatever came of it."""
        take, self._take = self._take, None
        self._take_timer.stop()
        if take is not None:
            self._busy = False
        return take

    def _take_failed(self, why):
        """The camera's own agent did not take the controls: the station's own one, by the usual rules."""
        take = self._take_end()
        camera_journal.note(self._host, f"агент: агент камери {why} керування, запускаю новий", "ні")
        if self._enabled:
            self._controls_back()
        elif take["control"]:
            self.setEnabled(True)  # looked at afresh: a second has passed
        else:
            self._ensure()

    def _take_taken(self):
        """The camera's own agent answered with the new key: it is an agent like any the station starts now, the controls
        switched by the status request's bit."""
        take = self._take_end()
        if self._enabled or take["control"]:
            self._arm_guard()  # before the new key: the control thread's next frame is one the agent takes
        self._new_key(take["key"], 0)
        self._counts = []
        self._boot_agent = False
        self._boot_probe = None
        read, self._fc_conf = self._fc_conf, take["link"]
        if data_part(read) != data_part(take["link"]):
            self._fc_restart()
        self._fc_wait_until = 0.0
        self._fc_wait_why = ""
        self._running_fs = take["failsafe"]
        self._started_at = time.monotonic()
        self._epoch = self._wall()
        self._epoch_mono = self._mono()
        self._store_session()
        self._orphan = ""
        self._foreign.pop(self._device, None)
        camera_journal.note(self._host, "агент: агент камери взяв керування (без входу по SSH)", "так")
        if self._enabled or take["control"]:
            self._control_on(live=True)
        else:
            self._note_steering(False)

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

    def _park(self, wait_s=None) -> bool:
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
        command, late = self._own_agent(PARK), self._late_at()
        self._stop_sending()
        camera_journal.note(host, "агент: станція закрилась на землі — агент лишився без керування", "так")

        def park():
            try:
                with self._shell_for(host) as shell:
                    if not late():
                        shell.run(command)
            except Exception:  # noqa: BLE001 - the camera may be gone already: its session says control as it was
                pass

        if not self._run_async:
            park()
            return True
        self._closing = threading.Thread(target=park, name="agent-park", daemon=True)
        self._closing.start()
        self._closing.join(CLOSE_STOP_S if wait_s is None else wait_s)
        return True

    def _late_at(self):
        """Tells the thread that stops or parks the agent that its login came too late: another station may have the drone
        by now (PARKED_S), or this one has started again (closing_over)."""
        limit = time.monotonic() + PARKED_S
        return lambda: self._closing_over or time.monotonic() >= limit

    def closing_over(self):
        """The quit waits no longer: a login that is still on its way does nothing on the camera any more. The process
        may live on while the station starts again."""
        self._closing_over = True
        if self._repair is not None:
            self._repair.drop()  # an agent's start that has changed nothing there yet

    def _parked(self, device) -> bool:
        record = self._stored_session()
        return record.get("parked") is True and record.get("device") == device

    def _adopt(self, device, host, record=None, running=False) -> bool:
        """The station starts again while its agent may still steer the drone (it closed or crashed in flight): the
        stored key is used at once and the controls go on (no arm check: this goes on, it is not a new switch-on). The
        agent has ADOPT_S to answer; if not, the usual rules (an agent maybe in the air is left alone). record: the key
        read from the camera (READ_SESSION) when Credential Manager had none. running: this station flies already, so
        a hold of the frames stays as it is."""
        if record is None:
            self._adopt_tried = device
            record = self._stored_session()
        if record.get("device") != device:
            return False
        # Parked at a quit on the ground (_park): status only, nothing held, the controls as at any flight start.
        parked = record.get("parked") is True and not self._steering
        self._device = device
        self._host = host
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
        self._new_key(bytes.fromhex(record["key"]), min(int(elapsed * 1000) + 1000, SEQ_MAX))
        self._session = True
        self._unparked = self._owner_noted = True
        self._reader = False
        self._pilot_seen = self._claim = self._offer = None
        self._started_at = time.monotonic()
        self._answer_at = -1e9  # the camera it joins has not answered yet (the last answer may be another camera's)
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
        if not running:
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
            QTimer.singleShot(0, self, self._ensure)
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
            QTimer.singleShot(0, self, self._ensure)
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

    def close(self, wait_s=None):
        """The station quits: no control frame goes out from here on. The thread that still works on the camera (parks or
        stops the agent), or None; wait_s: how long it is waited for here (CLOSE_STOP_S).

        On the known ground its agent is parked (status only, its key kept: _park) for a quick
        start next time, or stopped when it cannot be parked; maybe in the air it keeps its failsafe (the station's
        frames stop anyway) and nothing starts it again. The pilot confirmed that quit: the controls go off at once, no
        hold (_off_at_close); the station opened again in flight takes the agent back as ever."""
        self._closed = True
        self._closing = None
        if self._reader:  # another station's agent: nothing is done on the camera
            self._ensure_timer.stop()
            self._stop_sending()
            self._reader = False
            return None
        was_on, running = self._enabled, self._session
        armed = self._armed()
        self._ensure_timer.stop()
        flying = was_on and armed
        if not flying and self._park(wait_s):
            return self._closing
        if flying and running and not self._hold_frames:
            self._off_at_close()
        command, late = self._own_agent(STOP), self._late_at()
        self._stop_sending()
        # Maybe in the air (armed or not known, owner 2026-12-10): nothing is done on the camera — the agent goes to its
        # failsafe as on any link loss and waits; its key stays in Credential Manager for the station's next start.
        # An agent whose key is lost may still be the one that steered: the next start looks at it the same careful way.
        self._note_steering(flying or bool(self._orphan and self._steering and not running))
        if flying:
            return None
        self._forget_session()
        host = self._host
        if not running or not host:
            return None

        def stop_agent():
            try:
                with self._shell_for(host) as shell:
                    if not late():
                        shell.run(command)
            except Exception:  # noqa: BLE001 - the camera may be gone already
                pass

        if not self._run_async:
            stop_agent()
            return None
        # Code audit 2.1.26 (C3): an SSH login to a camera that is gone waited up to ~10 s and the station's quit with it.
        # The quit waits CLOSE_STOP_S at most; an agent not stopped by then only goes to its failsafe (no frames come).
        self._closing = threading.Thread(target=stop_agent, name="agent-stop", daemon=True)
        self._closing.start()
        self._closing.join(CLOSE_STOP_S if wait_s is None else wait_s)
        return self._closing
