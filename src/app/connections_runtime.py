"""Connection choice per camera, with live reachability of every connection type.

Each type is probed in the background (a TCP connect to the camera's video port)
so the home screen shows current status without blocking the UI. "Fly" becomes
possible only after the pilot picks a type that is reachable right now, and the
video then uses that type's address.
"""

from __future__ import annotations

import ipaddress
import socket
import threading
import time

import shiboken6
from PySide6.QtCore import Property, QObject, Qt, QTimer, Signal, Slot

import camera_journal
import connection_profiles as cp
import link_auto
import push_video as pv
from rtp_relay import plain_ip
import udp_probes

PUSH_FRESH_S = 3.0
LOCAL_DETAIL_S = 10.0  # the camera ⚙ «Локальна мережа»: this PC's adapters read again at most this often
# The path the camera's agent answered on last (camera_agent, owner 2026-12-11 «завжди відновлюватись»): the station's
# other work (settings, SSH) goes that way while it is this fresh.
AGENT_PATH_FRESH_S = 3.0
# That address is still known as this camera's for so long after the answer (its logins, its host key). Not for ever: the
# address may be another camera's later (DHCP, another group's hub).
AGENT_HOST_KEPT_S = 30.0
# wireguard_hub.NETWORK and DIRECT_NET: the group's tunnel addresses and the direct ones (one connection, two hosts)
WG_NETWORKS = (ipaddress.ip_network("10.47.0.0/16"), ipaddress.ip_network("10.64.0.0/12"))


def in_tunnel(host) -> bool:
    """An address of the station's WireGuard networks: a second way to a camera, never its place in the LAN."""
    try:
        address = ipaddress.ip_address(str(host or "").split("%", 1)[0])
    except ValueError:
        return False
    return any(address in network for network in WG_NETWORKS)


def video_via(sender):
    """The flight's record: the way the video itself comes, by its sender's address (None: no video yet)."""
    try:
        address = ipaddress.ip_address(str(sender or "").split("%", 1)[0])
    except ValueError:
        return None
    return "tunnel" if any(address in network for network in WG_NETWORKS) else "direct"


# Read the camera on every periodic check (5 s); it never happens in flight, and the
# SSH session stays open between reads. After a failed login wait a minute.
INSPECT_EVERY_S = 5.0
INSPECT_RETRY_S = 60.0
OURS_INSPECT_EVERY_S = 60.0  # our camera while its agent answers
SETUP_RETRY_S = 60.0
# The camera could not be reached for the write (it was restarting, owner's drone 2026-12-10: tried at 13:18:14 while
# its power was off, the video target written only at 13:19:15, 40 s after it answered): tried again this soon, and at
# once when it answers (_apply_probe).
SETUP_UNREACHABLE_RETRY_S = 3.0
# Waybeam on the camera not up yet (camera_setup «starting»: just after a reboot or power-on): tried again every
# SETUP_STARTING_RETRY_S for SETUP_STARTING_FAST_S after the first such answer, then at the usual SETUP_RETRY_S
# (bench 2026-12-11: the minute's wait made the picture come 73 s after the camera was back instead of ≤5 s).
SETUP_STARTING_RETRY_S = 2.0
SETUP_STARTING_FAST_S = 40.0
# Another station is named as the camera's pilot (camera_setup «foreign»): after a power-on the agent names the former one
# for its first 20 s, and a handover may come while the write is on its way. Tried again soon for the same first 40 s.
SETUP_FOREIGN_RETRY_S = 5.0
SETUP_YOUNG_S = 60.0  # a camera up for less may still name its former pilot
SETUP_LABELS = {
    "starting": "камера запускає відео",
    "no-access": "станція не може увійти на камеру",
    "unsafe": "ключ камери змінився",
    "failed": "камера не налаштувалась",
    "foreign": "камерою керує інша станція",
}
BIND_LABELS = {"grey": "сіра адреса", "no-internet": "немає інтернету"}

# The PC's own address for «Адреса станції» (owner, 2026-12-05, ★2): the LAN address is looked at on every
# check (5 s, no packet sent), the public one every minute; a change the station can mend it mends by itself.
PUBLIC_EVERY_S = 60.0
NOTE_KEEP_S = 600.0

PROBE_INTERVAL_MS = 5000
DELAY_OLD_S = 35.0  # the flight bar shows a delay at most this old, then none (a camera without our agent: 30 s)
# At start a camera is neither online nor offline («перевіряю») until it is heard or this long passed: two knocks
# (one at once, one 5 s later), within the 10 s search (owner D6).
PRESENCE_WINDOW_S = 8.0

UNSEEN_LONG_S = 24 * 3600  # not seen for a day longer than another camera: not «checking» at the start, «Не в мережі»
PROBE_TIMEOUT_S = 1.5
PUNCH_PORT = 9  # discard: the packet only opens the way, nothing answers it


def cs_target(address: str, port) -> str:
    """udp://address:port, an IPv6 address in brackets."""
    return f"udp://[{address}]:{port}" if ":" in str(address) else f"udp://{address}:{port}"


def _ipv6_global(address) -> bool:
    import ipv6_check

    return ipv6_check.is_global(address)


def tcp_probe(host: str, port: int, timeout: float = PROBE_TIMEOUT_S) -> int | None:
    """Return the TCP connect time in ms, or None when the camera does not answer. Timed with perf_counter: on
    Windows (Python 3.11) time.monotonic steps by 15.6 ms, so a LAN ping read 1 or 16 ms at random."""
    started = time.perf_counter()
    try:
        with socket.create_connection((host, port), timeout=timeout):
            pass
    except OSError:
        return None
    return max(1, round((time.perf_counter() - started) * 1000))


OURS_PROBE_PORT = 22  # our own firmware: SSH (key only) answers, there is no RTSP


def lan_toward(host: str) -> str:
    """This PC's own address on the way to ``host`` (a UDP 'connect' sends nothing), or "" when there is none."""
    try:
        family = socket.AF_INET6 if ":" in host else socket.AF_INET
        with socket.socket(family, socket.SOCK_DGRAM) as sock:
            sock.connect((host, 9))
            return str(sock.getsockname()[0])
    except OSError:
        return ""


class ConnectionsRuntime(QObject):
    changed = Signal()
    _probed = Signal(str, str, str, object, float)  # device id, type, host, latency ms or None, clock() it was sent
    _bound = Signal(str, object)
    _setupDone = Signal(str, object)
    _inspected = Signal(str, str, object)
    usbVideoRead = Signal(str, "QVariantMap")  # camera id, {usb: [names], uptimeS}: second_camera
    _ipv6Checked = Signal(str, object)
    _publicRead = Signal(object)
    _pcV6Read = Signal()
    _adaptersRead = Signal(object)

    def __init__(
        self,
        devices,
        store,
        prober=tcp_probe,
        interval_ms=PROBE_INTERVAL_MS,
        run_async=True,
        listen=True,
        sdp_folder=None,
        binder=None,
        clock=time.monotonic,
        camera_setup=None,
        camera_inspect=None,
        camera_inspect_close=None,
        relay=None,
        ipv6_check=None,
        address_watch=None,
        wall_clock=None,
        lan_for=None,
        wireguard=None,
        pc_ipv6=None,
    ):
        super().__init__()
        # Our own firmware flies over the internet through the group's WireGuard hub (wireguard_hub): «Через
        # WireGuard» (the camera's tunnel address; its video to the hub's). No ZeroTier (removed 2026-12-08).
        self._wireguard = wireguard
        # Our own firmware (own_firmware) has no RTSP: on the LAN the camera pushes to this PC's address toward it.
        self._lan_for = lan_for or lan_toward
        # (lan_address(), public_ip()) of this PC, or None: nothing watched (tests, the first-run smoke).
        self._address_watch = address_watch
        self._wall = wall_clock or (lambda: time.strftime("%H:%M"))
        self._address_notes: dict[str, dict] = {}
        self._public_at = -1e9
        self._public_busy = False
        self._rebinding: dict[str, dict] = {}
        self._force_setup: set[str] = set()
        # The pilot changed the connection type of a camera of ours, or this PC changed network: the camera is
        # pointed at the new way at once, in flight too (owner, 2026-12-08: ≤10 s to video).
        self._urgent: set[str] = set()
        # camera_agent.video_mine: another station of the group flies this camera, its video is never pointed here
        # (owner 2026-12-11, «А»: one pilot; the others never take the drone's video away from it by opening the camera).
        self.video_owner = None
        # camera_agent.leave_alone: on the home screen no login to a camera another station flies, nor right after the
        # start, until the group has said who flies.
        self.leave_alone = lambda device_id: False
        # The same from memory alone, for what is looked at many times a second: flown, or the camera is being asked.
        self.flown_by_other = lambda device_id: self.leave_alone(device_id)
        self.being_asked = lambda device_id: False
        self.listed_elsewhere = lambda device_id: False  # … open here or not: the group says another station flies it
        self._left_alone: set[str] = set()  # cameras whose video's address waits for that
        self._opened = ""  # the camera open in the flight screen at the last look
        self._publicRead.connect(self._apply_public)
        # «IPv6» in «Зв’язок» (owner, 2026-12-05): only shows whether a direct path could work.
        import ipv6_check as _ipv6

        self._ipv6_check = ipv6_check or _ipv6.check
        self._ipv6: dict[str, dict] = {}
        self._ipv6_busy: set[str] = set()
        self._ipv6Checked.connect(self._apply_ipv6)
        # «IPv6» for our firmware (owner, 2026-12-08): the camera pushes to this PC's public IPv6 and is reached at
        # its own; the PC's address is read again every few seconds (a UDP «connect»: nothing is sent).
        self._pc_ipv6_read = pc_ipv6 or _ipv6.pc_address
        self._pc_v6 = ("", -1e9)
        self._pc_v6_seen = None
        self._pc_v6_busy = False
        self._pc_v6_worker = None
        self._pcV6Read.connect(self._watch_pc_ipv6)
        self._adaptersRead.connect(self._adapters_came)
        # Pushed video passes through the station on its way to the player (see rtp_relay).
        self._relay_factory = relay
        self._relays: dict[str, object] = {}
        self.port_keeper = 0  # a video port another station of this PC keeps for its own flight (video_port_desk)
        self._port_told: dict[str, str] = {}  # what the journal of this flight knows of the video's port
        self._camera_inspect = camera_inspect
        self._camera_inspect_close = camera_inspect_close
        self._inspect_busy: set[str] = set()
        self._inspect_at: dict[str, tuple[float, bool]] = {}
        self._inspected.connect(self._apply_inspect)
        self._camera_setup = camera_setup
        self._setup: dict[str, dict] = {}
        self._setup_busy: set[str] = set()
        self._starting_since: dict[
            str, float
        ] = {}  # device → clock() of the first «not yet» (starting, foreign) in a row
        self._setupDone.connect(self._apply_setup)
        self._listen = listen
        self._listening_paused = False
        self._sockets: dict[int, object] = {}
        self._push_seen: dict[int, float] = {}
        self._clock = clock
        self._sdp_folder = sdp_folder
        self._binder = binder
        self._bind_status: dict = {}
        # «Адреса станції» works by itself (station_reach, owner 2026-12-10 «А»): the router's port, the check, why not.
        self._reach = None
        self._bound.connect(self._apply_bind)
        self._devices = devices
        self._store = store
        self._prober = prober
        self._run_async = run_async
        self._addresses = store.load()
        # The connection the pilot chose last time, per camera (owner, 2026-12-08: the station remembers
        # everything); only noted, nothing is joined or set up until the camera is checked as usual.
        self._selected: dict[str, str] = {d: a["chosen"] for d, a in self._addresses.items() if a.get("chosen")}
        self._statuses: dict[str, dict[str, dict]] = {}
        # device -> clock() until which it may still be «checking»; -inf once it was heard (its silence = offline).
        self._unheard_until: dict[str, float] = {}
        # (device, host) -> the agent's own fresh delay by that way (ms) or None (startup_cameras)
        self.agent_path_ms = lambda device_id, host: None
        self.agent_path_age = lambda device_id, host: 0.0  # seconds since the answer that number is from
        self._probed_at: dict[tuple, float] = {}  # (device, kind) -> clock() of its last probe's result
        self._answered_at: dict[tuple, float] = {}  # (device, kind) -> clock() its last result really speaks of
        self._window_timer = QTimer(self)  # says «offline» the moment the window passes
        self._window_timer.setSingleShot(True)
        self._window_timer.setInterval(int(PRESENCE_WINDOW_S * 1000) + 100)
        # Qt lets an ordinary timer come 5 % early (Linux): still «checking» then, and nothing says «offline» later.
        self._window_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._window_timer.timeout.connect(self.changed.emit)
        self._restart_told: dict[str, str] = {}
        self._restart_timer = QTimer(self)  # while a camera is «restarting»: its end is told at once
        self._restart_timer.setInterval(1000)
        self._restart_timer.timeout.connect(self._look_at_restarts)
        self._agent_path: dict[str, tuple[str, float]] = {}  # device -> (host the agent answered on, time.monotonic())
        self._agent_answered: dict[str, tuple[str, float]] = {}  # … and where it answered (heard_outside)
        self._knocks = camera_journal.Knocks(clock=clock)  # our camera's SSH port knocked only when its agent is silent
        self.video_paused = (
            lambda device_id: False
        )  # camera_agent: this station paused that camera's video (home screen)
        self._in_flight: set[tuple[str, str]] = set()
        self._probed.connect(self._apply_probe)
        self._timer = QTimer(self)
        self._timer.setInterval(interval_ms)
        self._timer.timeout.connect(self.refresh)
        # «Авто» (link_auto): per camera, ON unless the pilot clicked a chip; the video path is picked by itself.
        self._picks = {}  # camera -> a person's choices of its network in this run
        self._auto_store = link_auto.AutoStore.beside(store)
        self._adapters: list = []
        self._adapters_at = None
        self._adapters_busy = False
        # The camera ⚙: the order «Авто» tries the kinds in and the kinds it may take («Дозволено»), per camera.
        self._link_prefs = link_auto.LinkPrefs.beside(store)
        self._auto_state: dict[str, link_auto.AutoState] = {}
        self._switches: dict[str, link_auto.Switch] = {}
        self._path_events: list[dict] = []
        self._auto_timer = QTimer(self)
        self._auto_timer.setInterval(link_auto.AUTO_TICK_MS)
        self._auto_timer.timeout.connect(self.auto_tick)
        self._built_cameras = None  # the same without which one flies (_devices_changed)
        self._built_from = None  # the list of cameras the statuses were last made from (_streams_changed)
        for name, take in (("changed", self._devices_changed), ("streamsChanged", self._streams_changed)):
            signal = getattr(devices, name, None)
            if signal is not None:
                signal.connect(take)
        self._rebuild()

    # --- properties used by QML ------------------------------------------------
    @Property("QVariantMap", notify=changed)
    def statuses(self):
        return self._statuses

    @Property("QVariantMap", notify=changed)
    def presence(self):
        """{device id: "online" (it answers now) / "checking" (just started, not heard yet) / "restarting" (the station
        itself restarts or updates it and it is due back) / "offline"}. Only a real
        answer counts: its SSH or agent, or its video — never a router port proven open from outside. A camera not
        heard yet and long unseen is «offline» from the start: it never stands among the live ones."""
        out = {}
        unseen = self._long_unseen()
        for device_id in self._statuses:
            if self._answers(device_id):
                self._heard(device_id)
                out[device_id] = "online"
            elif camera_journal.restart_pending(device_id):
                out[device_id] = "restarting"
            else:
                waiting = self._clock() < self._unheard_until.get(device_id, -1e18) and device_id not in unseen
                out[device_id] = "checking" if waiting else "offline"
        if "restarting" in out.values() and not self._restart_timer.isActive():
            self._restart_told = dict(out)
            self._restart_timer.start()
        return out

    def answerAge(self, device_id, kind) -> float:
        """Seconds since the moment the last result of this connection speaks of (it answered or not); inf when never
        probed. A knock: when it was sent. The agent's answer: when it came, not when it was looked at: for 12 s after the
        power was cut the pilot read «виберіть «Локальна мережа»» (bench 2.1.52)."""
        return self._clock() - self._answered_at.get((device_id, kind), float("-inf"))

    def _long_unseen(self) -> set:
        """The cameras last seen much earlier than the one seen last (or never, while others were): the retired camera
        stood first in the list for 8 s after every station start, before the live one (bench 2.1.46)."""
        every = getattr(self._devices, "seenAll", None)
        known = every() if callable(every) else None  # one pass over the cameras, not one per camera
        seen = {}
        for item in self._devices.homeItems:
            stamp = getattr(self._devices, "seenAt", None)
            device_id = item.get("id", "")
            if known is not None:
                seen[device_id] = known.get(device_id, 0)
            else:
                seen[device_id] = stamp(device_id) if callable(stamp) else int(item.get("lastObservedAt") or 0)
        newest = max(seen.values(), default=0)
        return {d for d, at in seen.items() if newest - at > UNSEEN_LONG_S}

    def _look_at_restarts(self):
        now = self.presence
        if "restarting" not in now.values():
            self._restart_timer.stop()
        if now != self._restart_told:
            self._restart_told = now
            self.changed.emit()

    def _answers(self, device_id) -> bool:
        statuses = self._statuses.get(device_id, {})
        if any(entry.get("state") == "available" for kind, entry in statuses.items() if kind != "static"):
            return True
        return self._video_arrives(device_id)

    def _heard(self, device_id):
        self._unheard_until[device_id] = -1e18

    def _open_window(self, device_id):
        self._unheard_until[device_id] = self._clock() + PRESENCE_WINDOW_S
        self._window_timer.start()

    @Property("QVariantMap", notify=changed)
    def selected(self):
        return dict(self._selected)

    @Property("QVariantMap", notify=changed)
    def cameraFacts(self):
        import camera_inspect as ci

        result = {}
        for device_id, addresses in self._addresses.items():
            facts = addresses.get("facts")
            if facts:
                result[device_id] = {
                    "summary": ci.summary(facts),
                    "firmware": ci.firmware_name(facts),
                    "freeMb": round(facts["freeKb"] / 1024, 1) if facts.get("freeKb") else 0,
                    "starlinkFromCamera": addresses.get("starlinkSource") == "camera",
                    "video": dict(facts.get("video") or {}),
                    # «Для діагностики»: how far the camera's clock was off before the station set it.
                    "clockOffsetS": facts.get("clockOffsetS"),
                    "clockSynced": facts.get("clockSynced"),
                }
        return result

    @Property("QVariantMap", notify=changed)
    def ipv6(self):
        return {k: dict(v) for k, v in self._ipv6.items()}

    @Slot(str)
    def checkIpv6(self, device_id):
        """Look whether the PC and this camera have IPv6 and a direct path works; in the background."""
        if not device_id or device_id in self._ipv6_busy:
            return
        facts = self._addresses.get(device_id, {}).get("facts") or {}
        camera = list(facts.get("ipv6") or []) if "ipv6" in facts else None
        self._ipv6_busy.add(device_id)

        def work():
            try:
                result = self._ipv6_check(camera)
            except Exception:  # noqa: BLE001
                result = {"state": "unknown", "text": "не вдалося перевірити"}
            self._tell("_ipv6Checked", device_id, result)

        if self._run_async:
            threading.Thread(target=work, name="ipv6-check", daemon=True).start()
        else:
            work()

    def _apply_ipv6(self, device_id, result):
        self._ipv6_busy.discard(device_id)
        self._ipv6[device_id] = dict(result or {})
        self.changed.emit()

    @Property("QVariantMap", notify=changed)
    def cameraSetup(self):
        return {k: dict(v) for k, v in self._setup.items()}

    @Slot(str)
    def retryCameraSetup(self, device_id):
        self._setup.pop(device_id, None)
        self._auto_setup(device_id)

    @Property("QVariantMap", notify=changed)
    def bindStatus(self):
        return dict(self._bind_status)

    @Property("QVariantMap", notify=changed)
    def addressNotes(self):
        """{device id: {state: working|done|failed, text}}: what happened to the PC's address for pushed video."""
        return {k: dict(v) for k, v in self._address_notes.items()}

    @Property("QVariantList", constant=True)
    def types(self):
        return [
            {
                "key": kind,
                "label": cp.LABELS[kind],
                "hint": cp.HINTS[kind],
                "needsAddress": kind in cp.ADDRESS_TYPES or kind == "cloud",
            }
            for kind in cp.TYPES
        ]

    # --- slots -----------------------------------------------------------------
    @Slot()
    def start(self):
        for device_id, until in list(self._unheard_until.items()):
            if until > -1e18:
                self._open_window(device_id)  # the window counts from the first knock, not from building the runtime
        self.refresh()
        self._timer.start()
        self._auto_timer.start()

    def _tell(self, signal: str, *args):
        """From a worker thread: its result to the screen's thread. The station closed meanwhile: there is nobody to tell,
        and it is no error (bench 2.1.47: a crash report at the closing that met a camera being read)."""
        try:
            getattr(self, signal).emit(*args)
        except RuntimeError:
            if shiboken6.isValid(self):
                raise

    @Slot()
    def stop(self):
        self._timer.stop()
        self._auto_timer.stop()
        self._restart_timer.stop()
        self._close_listeners()
        self._stop_relays()

    @Slot()
    def pauseListening(self):
        """Before a flight: free the video ports for the player and close camera sessions."""
        if not self._listening_paused and self._path_events:
            self._path_events = []  # «Зв’язок» shows this flight's path events only
            self.changed.emit()
        self._listening_paused = True
        self._close_listeners()
        if self._camera_inspect_close is not None:
            self._camera_inspect_close()

    @Slot()
    def resumeListening(self):
        self._listening_paused = False
        self._port_told = {}
        self._stop_relays()
        self._sync_listeners()

    def _stop_relays(self):
        for relay in self._relays.values():
            relay.stop()
        self._relays.clear()

    def relay_window(self, device_id):
        """Stream counters of the last window of the camera's pushed video; None without it."""
        relay = self.relay_for(device_id)
        return relay.window() if relay is not None else None

    def relay_for(self, device_id):
        """The relay the camera's pushed video goes through now; None without one."""
        return self._relays.get(device_id)

    def pushCodecFor(self, device_id) -> str:
        """The codec of the camera's pushed video (h264/h265), or '' when it is not known."""
        return str(self._addresses.get(device_id, {}).get("pushCodec", "") or "")

    def control_host(self, device_id) -> str:
        """Where the station can reach the camera to change its settings, in flight too.

        The selected connection if it reaches the camera, otherwise any other that does,
        on the station's own networks only (local or WireGuard). A static IP or Starlink's
        public address carry video, but the camera is not logged in to through them.
        """
        import ipaddress

        statuses = self._statuses.get(device_id, {})
        selected = self._selected.get(device_id)
        # The path the camera's agent answers on right now wins (it is proven, the probes below are seconds old):
        # after a change of address the station follows the camera at once.
        host, at = self._agent_path.get(device_id, ("", -1e9))
        if host and time.monotonic() - at <= AGENT_PATH_FRESH_S and self.agent_path_allowed(device_id, host):
            return host
        if selected == "starlink" and statuses.get("starlink", {}).get("state") == "available":
            # «IPv6» chosen for our firmware (owner, 2026-12-08): the agent and the settings go to the camera's own
            # IPv6 address (key-only SSH, the agent's frames signed with a key).
            return self._host(device_id, "starlink")
        order = ([selected] if selected in ("local", "cloud") else []) + ["cloud", "local"]
        for kind in order:
            if statuses.get(kind, {}).get("state") == "available":
                host = self._host(device_id, kind)
                try:
                    private = ipaddress.ip_address(host).is_private
                except ValueError:
                    private = False
                # The station logs in to cameras only on its own networks (LAN, WireGuard),
                # never over the open internet: Starlink's public address is for video only.
                if private:
                    return host
        return ""

    def over_tunnel(self, device_id) -> bool | None:
        """Does the video or the control of this camera go over the WireGuard tunnel now? None = not known. The control
        may be on a quicker LAN path while the video stays where the pilot put it."""
        from wireguard_hub import in_tunnel

        if self._selected.get(device_id) == "cloud":
            return True
        return in_tunnel(self.control_host(device_id))

    def video_outside(self, device_id) -> bool:
        """The chosen way of the video goes past the tunnel and the local network: «Адреса станції», IPv6."""
        return self._selected.get(device_id) in ("static", "starlink")

    def heard_outside(self, device_id) -> bool:
        """The camera's agent answers now past the tunnel, and the video is not sent into it. Only a fresh answer counts:
        the checks of the other ways are minutes old in flight."""
        from wireguard_hub import in_tunnel

        host, at = self._agent_answered.get(device_id, ("", -1e9))
        fresh = bool(host) and time.monotonic() - at <= AGENT_PATH_FRESH_S
        return fresh and self._selected.get(device_id) != "cloud" and not in_tunnel(host)

    # --- the camera's agent finds its way (owner 2026-12-11, «камера сама знаходить станцію») ---------------------
    def note_agent_path(self, device_id, host):
        """camera_agent: its agent answered (or was moved) on this path."""
        if device_id and host:
            now = time.monotonic()
            # The first word of a path may be only the camera's call from it; the next ones are answers to this station.
            if self._agent_path.get(device_id, ("", 0))[0] == str(host):
                self._agent_answered[device_id] = (str(host), now)
            self._agent_path[device_id] = (str(host), now)

    def device_at(self, host) -> str:
        """The saved camera at this address, by every way the station knows to it, else "" (an archived one never). What
        its agent answered just now is proven (signed with the camera's key) and wins over the records: the station may
        reach a camera at a tunnel address no hub of its own ever gave out (trial 2.1.54-rc1, faults 1 and 10)."""
        host = str(host or "").strip()
        if not host:
            return ""
        saved = [str(x.get("id") or "") for x in list(self._devices.items) if x.get("id") and not x.get("archived")]
        now = time.monotonic()
        heard = [(at, d) for d, (at_host, at) in list(self._agent_path.items()) if at_host == host and d in saved]
        if heard and now - max(heard)[0] <= AGENT_HOST_KEPT_S:
            return max(heard)[1]
        # A tunnel address left in a record (a camera once found only there) may be another camera's by now: the
        # tunnels' own books are asked before it.
        ways = [lambda d: [self._host(d, "local")], self._other_hosts]
        for hosts in reversed(ways) if in_tunnel(host) else ways:
            for device_id in saved:
                if host in hosts(device_id):
                    return device_id
        return ""

    def _other_hosts(self, device_id) -> list:
        """The camera's addresses besides the LAN: both tunnel ones (the way in use changes by itself) and its IPv6."""
        hosts = [self._host(device_id, "cloud"), self._host(device_id, "starlink")]
        for name in ("address_of", "direct_of"):
            look = getattr(self._wireguard, name, None)
            if callable(look):
                hosts.append(look(device_id))
        return hosts

    def agent_path_allowed(self, device_id, host) -> bool:
        """A path the station may talk to the camera's agent on: its own networks (private IPv4: the LAN, WireGuard),
        or the camera's global IPv6 only when the pilot chose «IPv6». Never the open IPv4 internet."""
        import ipaddress

        try:
            address = ipaddress.ip_address(str(host or "").split("%", 1)[0])
        except ValueError:
            return False
        if address.version == 4:
            return address.is_private and not address.is_loopback and not address.is_unspecified
        return self._selected.get(device_id) == "starlink" and address.is_global

    def agent_paths(self, device_id) -> list:
        """Every way to the camera's agent the station knows: the pilot's own type first, then the LAN and WireGuard
        (and the camera's IPv6 with «IPv6»). Whether it works is what the agent's answers say, not a TCP probe."""
        hosts = []
        selected = self._selected.get(device_id)
        for kind in ([selected] if selected in ("local", "cloud", "starlink") else []) + ["local", "cloud", "starlink"]:
            try:
                host = self._host(device_id, kind)
            except Exception:  # noqa: BLE001 - that way is not set up
                host = ""
            if host and host not in hosts and self.agent_path_allowed(device_id, host):
                hosts.append(host)
        return hosts

    def video_follow_port(self, device_id, host) -> int:
        """The video's port when the camera may move its video to the address the station talks to it from on this
        path: only a path of the pilot's own type (LAN / WireGuard / IPv6), never «Адреса станції» (its public address
        is not where the requests come from). 0 = the video stays where it is."""
        import ipaddress

        selected = self._selected.get(device_id, "local")
        port = self.pushPortFor(device_id)
        if not port or not self._pushes(device_id):
            return 0
        try:
            address = ipaddress.ip_address(str(host or "").split("%", 1)[0])
        except ValueError:
            return 0
        tunnel = address.version == 4 and any(address in network for network in WG_NETWORKS)
        if selected == "cloud":
            return port if tunnel and self._wg(device_id) else 0
        if selected == "starlink":
            return port if address.version == 6 and address.is_global else 0
        if selected == "local":
            return port if address.version == 4 and address.is_private and not tunnel else 0
        return 0

    @Slot(str)
    def probeSelected(self, device_id):
        """In flight, when the video is lost: is the camera itself reachable right now?"""
        kind = self._selected.get(device_id)
        if kind in ("local", "starlink", "cloud") and device_id in self._statuses:
            self._probe(device_id, kind, force=True)

    def factsFor(self, device_id) -> dict:
        """What the station read on the camera last (camera_inspect facts)."""
        return dict(self._addresses.get(device_id, {}).get("facts") or {})

    @Slot(str, result=int)
    def pushPortFor(self, device_id):
        return int(self._addresses.get(device_id, {}).get("pushPort", 0))

    @Slot(str)
    def bindThisNetwork(self, device_id):
        """Find this network's public address, check it and open the camera's port on the router."""
        if device_id not in self._statuses or self._bind_status.get("busy"):
            return
        port = self._ensure_push_port(device_id)
        self._bind_status = {"deviceId": device_id, "busy": True, "state": "", "message": "Перевіряю мережу…"}
        self._update_push_statuses()
        binder = self._binder or (
            self._reach.bind
            if self._reach is not None
            else (lambda p: pv.bind_this_network(p, pv.Upnp(), pv.public_ip_https, pv.lan_address))
        )

        def work():
            try:
                result = binder(port)
            except Exception:
                result = {"state": "no-internet", "message": "Не вдалося перевірити мережу."}
            self._tell("_bound", device_id, result)

        if self._run_async:
            threading.Thread(target=work, daemon=True).start()
        else:
            work()

    @Slot()
    def pcNetworkChanged(self):
        """This PC moved to another network (wireguard_hub.networkChanged, seen within 2 s): its public address is
        read again now («Адреса станції» rebound) and every camera of ours is pointed at this PC's new address on
        the chosen way (a new LAN address); WireGuard's own address does not change."""
        self._public_at = -1e9
        self._urgent.update(self._statuses)
        self.refresh()

    @Slot(str)
    def wgWayChanged(self, device_id):
        """«Через WireGuard» of this camera goes through its other host now (direct ↔ the group's hub): it is looked at
        there at once and its video is pointed at this station's address on that network."""
        if device_id in self._statuses:
            self._urgent.add(device_id)
            self.refresh()

    @Slot(str, str, result=bool)
    def select(self, device_id, kind):
        """The pilot clicked a chip: that kind, and «Авто» goes off for this camera (setAuto turns it back on)."""
        if kind not in cp.TYPES or device_id not in self._statuses:
            return False
        self._picks[device_id] = self._picks.get(device_id, 0) + 1
        self._auto_store.set(device_id, False)
        return self._switch_to(device_id, kind, "manual", "manual")

    def _switch_to(self, device_id, kind, by, reason):
        """Point the camera's video at ``kind``. The station's end never closes: the relay (or the pre-flight
        listener) holds the camera's one push port on every address (IPv4 and IPv6), so the old path's packets keep
        coming until the camera re-points its single destination (live, no Waybeam restart, a full frame asked at
        once); the switch is watched (auto_tick) until a packet comes the new way."""
        old = self._selected.get(device_id, "")
        self._selected[device_id] = kind
        self._keep_choice(device_id, kind)
        self._switches.pop(device_id, None)
        if old and old != kind:
            try:
                address, port = self._video_target(device_id)
                target = cs_target(address, port) if address and port else ""
            except Exception:  # noqa: BLE001 - not known yet: the watch ends by its timeout
                target = ""
            self._switches[device_id] = link_auto.Switch(
                old,
                kind,
                by,
                reason,
                self._clock(),
                target,
                self._addresses.get(device_id, {}).get("pushConfigured", ""),
                self._packet_age(device_id),
            )
        self.changed.emit()
        if kind == "static" and self._by_station(self._addresses.get(device_id, {})):
            # Our firmware keeps «Адреса станції» fresh only while it is chosen (_pushed): looked at again now.
            self._public_at = -1e9
            self._watch_addresses()
        self._urgent.add(device_id)
        if kind == "cloud" and self._wg(device_id):
            self._probe(device_id, kind, force=True)
            self._auto_setup(device_id)
        elif kind == "static":
            self._update_push_statuses()
            self._auto_setup(device_id)
        else:
            self._probe(device_id, kind, force=True)
            self._auto_setup(device_id)
        return True

    # --- «Авто»: the station picks the video path by itself (link_auto) -------------------------------------------
    @Slot(str, result=bool)
    def autoFor(self, device_id):
        return self._auto_store.on(device_id)

    @Slot(str, result=int)
    def picksFor(self, device_id):
        """How many times a person chose this camera's network or «Авто»: what the station changes itself is not in it."""
        return self._picks.get(device_id, 0)

    @Slot(str, bool)
    def setAuto(self, device_id, on):
        self._picks[device_id] = self._picks.get(device_id, 0) + 1
        if self._auto_store.set(device_id, bool(on)):
            self._auto_state.pop(device_id, None)  # a fresh look: no hysteresis carried from before
            self.changed.emit()

    @Slot(str, result="QVariantMap")
    def linkPrefsFor(self, device_id):
        """The camera ⚙: {order: [kinds, «Авто» tries the first first], allowed: {kind: bool}}."""
        return {
            "order": self._link_prefs.order(device_id),
            "allowed": {k: self._link_prefs.allowed(device_id, k) for k in link_auto.KINDS},
        }

    @Slot(str, str, bool)
    def setAllowed(self, device_id, kind, on):
        """«Дозволено» off: «Авто» never takes this kind for this camera (the video moves off it as soon as another
        kind carries it; nothing is cut before that)."""
        if self._link_prefs.set_allowed(device_id, kind, bool(on)):
            self._auto_state.pop(device_id, None)
            self.changed.emit()

    @Slot(str, str, int)
    def moveKind(self, device_id, kind, delta):
        """↑ (-1) / ↓ (+1): the kind earlier or later in the order «Авто» tries."""
        if self._link_prefs.move(device_id, kind, int(delta)):
            self._auto_state.pop(device_id, None)
            self.changed.emit()

    @Slot(str, result=str)
    def switchingFor(self, device_id):
        """The kind the video is being moved to now ("" when no change is in progress)."""
        switch = self._switches.get(device_id)
        return switch.new if switch is not None else ""

    @Property("QVariantList", notify=changed)
    def pathEvents(self):
        """This flight's path changes, newest LAST: [{time: "HH:MM", text}]."""
        return [dict(e) for e in self._path_events]

    @Slot(str, result="QVariantMap")
    def availableKinds(self, device_id):
        """{local|cloud|static|starlink: {available, reason}}: whether each way can carry the video now and, when not,
        why in one short sentence. From what the station already knows (statuses, WireGuard, «Адреса станції»'s
        check): nothing is probed here."""
        statuses = self._statuses.get(device_id, {})
        state = self._auto_state.get(device_id)
        now = self._clock()
        out = {}
        for kind in ("local", "cloud", "static", "starlink"):
            entry = statuses.get(kind) or {}
            available = entry.get("state") == "available"
            reason = "" if available else self._why_not(device_id, kind, entry)
            resting = state.resting(kind, now) if state is not None else 0.0
            if available and resting:
                reason = f"Відео цим шляхом не пішло: Авто спробує знову за {max(1, round(resting))} с"
            out[kind] = {"available": available, "reason": reason, "allowed": self._link_prefs.allowed(device_id, kind)}
        return out

    def _why_not(self, device_id, kind, entry) -> str:
        state = entry.get("state", "")
        if state == "checking" or not state:
            return "Перевіряю…"
        if kind == "local":
            return "Камера не в цій мережі"
        if kind == "cloud":
            if self._wireguard is None:
                return "WireGuard групи не налаштовано"
            hub = getattr(self._wireguard, "state", "")
            if hub == "joining":
                return "Підключаюся до WireGuard групи"
            if hub != "ready":
                return "WireGuard групи не налаштовано"
            if state == "unconfigured":
                return "Камеру ще не підготовлено для WireGuard"
            return "Камера не відповідає через WireGuard"
        if kind == "starlink":
            label = str(entry.get("label") or "")
            if "ПК" in label:
                return "На ПК немає IPv6"
            if state == "unconfigured":
                return "У камери немає IPv6"
            return "Камера не відповідає по IPv6"
        # «Адреса станції»
        verdict = self._reach.verdict(device_id) if self._reach is not None else {}
        if verdict.get("blocked"):
            return str(verdict.get("short") or "ПК не має білої адреси")
        if state == "unconfigured":
            bind = self._bind_status if self._bind_status.get("deviceId") == device_id else {}
            return "Визначаю адресу ПК…" if bind.get("busy") else "ПК не має білої адреси"
        return "Адресу станції ще не перевірено ззовні"

    def _packet_age(self, device_id):
        """Seconds since the camera's newest video packet on this PC (the listener or the flight's relay); None when
        none came yet. Reads only what is in memory."""
        ages = []
        port = self.pushPortFor(device_id)
        seen = self._push_seen.get(port) if port else None
        if seen is not None:
            ages.append(max(0.0, self._clock() - seen))
        relay = self._relays.get(device_id)
        age_of = getattr(relay, "last_packet_age", None)
        if age_of is not None:
            try:
                age = age_of()
            except Exception:  # noqa: BLE001
                age = None
            if age is not None:
                ages.append(max(0.0, age))
        return min(ages) if ages else None

    def _path_event(self, text):
        self._path_events = (self._path_events + [{"time": self._wall(), "text": text}])[-link_auto.EVENTS_KEEP :]
        import flight_recorder

        flight_recorder.event("path-switch", text)
        self.changed.emit()

    @Slot()
    def auto_tick(self):
        """Every AUTO_TICK_MS: watch the switches in progress and let «Авто» pick. Only memory is read (no IO)."""
        self._look_again()
        now = self._clock()
        for device_id in list(self._statuses):
            self._watch_switch(device_id, now)
            if not self._auto_store.on(device_id) or device_id in self._switches or device_id in self._setup_busy:
                continue
            owner = self.video_owner
            if callable(owner) and not owner(device_id):
                continue  # another station of the group flies this camera: its video is never moved from here
            state = self._auto_state.setdefault(device_id, link_auto.AutoState())
            current = self._selected.get(device_id, "")
            state.follow(current)
            age = self._packet_age(device_id)
            if age is not None and age <= PUSH_FRESH_S:
                state.had_video = True
            # Its video came on this kind and stopped, while somebody on this PC listens for it.
            lost = state.had_video and self.push_port_held(device_id) and (age is None or age > link_auto.VIDEO_LOST_S)
            choice = state.decide(
                now,
                current,
                self._statuses[device_id],
                lost,
                order=self._link_prefs.order(device_id),
                allowed=self._link_prefs.allowed_set(device_id),
            )
            if choice is None:
                continue
            kind, reason = choice
            # Nothing chosen before («first»): the way is only taken, there is no switch to watch.
            self._switch_to(device_id, kind, "auto", reason)

    def _watch_switch(self, device_id, now):
        switch = self._switches.get(device_id)
        if switch is None:
            return
        age = self._packet_age(device_id)
        configured = self._addresses.get(device_id, {}).get("pushConfigured", "")
        setup = self._setup.get(device_id, {})
        written_at = (
            setup.get("at")
            if setup.get("state") in ("configured", "already")
            and setup.get("target") == switch.target
            and setup.get("at", -1e9) >= switch.started - 0.05
            else None
        )
        if switch.done(now, age, configured, written_at):
            del self._switches[device_id]
            state = self._auto_state.get(device_id)
            if state is not None:
                state.follow(switch.new)
                state.had_video = True
            self._path_event(switch.done_text(now))
            return
        switch.sample(age)
        if not switch.expired(now):
            return
        del self._switches[device_id]
        state = self._auto_state.setdefault(device_id, link_auto.AutoState())
        state.rest(switch.new, now)
        back = (
            switch.by == "auto"
            and switch.reason == "better"
            and self._auto_store.on(device_id)
            and self._statuses.get(device_id, {}).get(switch.old, {}).get("state") == "available"
        )
        self._path_event(switch.failed_text(back))
        if back:
            self._switch_to(device_id, switch.old, "auto", "back")

    def _keep_choice(self, device_id, kind):
        """The pilot's chosen connection, written next to the camera's addresses (None: forgotten)."""
        entry = self._addresses.get(device_id, {})
        if entry.get("chosen") == kind:
            return
        if kind:
            self._addresses[device_id] = {**entry, "chosen": kind}
        elif "chosen" in entry:
            entry = {k: v for k, v in entry.items() if k != "chosen"}
            if entry:
                self._addresses[device_id] = entry
            else:
                self._addresses.pop(device_id, None)
        else:
            return
        try:
            self._store.save(self._addresses)
        except OSError:
            pass  # chosen for this run; only not remembered

    @Slot(str, str, result=str)
    def addressFor(self, device_id, kind):
        return self._addresses.get(device_id, {}).get(kind, "")

    @Slot(str, str, str, result=bool)
    def setAddress(self, device_id, kind, address):
        if kind not in cp.ADDRESS_TYPES:
            return False
        try:
            value = cp.validate_address(kind, address)
        except ValueError:
            return False
        self._addresses.setdefault(device_id, {})[kind] = value
        if kind == "starlink":
            self._addresses[device_id]["starlinkSource"] = "manual"
        if kind == "static":
            self._ensure_push_port(device_id)
            # Typed by the pilot until the station's own «визначити» fills it (_apply_bind sets "station").
            self._addresses[device_id]["staticSource"] = "manual"
        self._store.save(self._addresses)
        self._rebuild()
        if kind != "static":
            self._probe(device_id, kind, force=True)
        else:
            self._auto_setup(device_id)
        return True

    # --- the group's shared camera addresses -------------------------------------------
    LINK_KEYS = ("starlink",)

    def links_for(self, device_id):
        addresses = self._addresses.get(device_id, {})
        return {k: addresses[k] for k in self.LINK_KEYS if addresses.get(k)}

    def apply_links(self, device_id, links):
        """Addresses of a group camera as another pilot set them (only valid values are kept)."""
        if not isinstance(links, dict):
            return False
        changed = False
        if links.get("starlink") and links["starlink"] != self._addresses.get(device_id, {}).get("starlink"):
            try:
                value = cp.validate_address("starlink", links["starlink"])
            except ValueError:
                value = ""
            if value:
                self._addresses.setdefault(device_id, {})["starlink"] = value
                self._addresses[device_id]["starlinkSource"] = "group"
                self._store.save(self._addresses)
                self._rebuild()
                changed = True
        return changed

    @Slot(str, str)
    def clearAddress(self, device_id, kind):
        addresses = self._addresses.get(device_id, {})
        if kind in addresses:
            del addresses[kind]
            addresses.pop(kind + "Source", None)
            if not addresses:
                self._addresses.pop(device_id, None)
            self._store.save(self._addresses)
            if self._selected.get(device_id) == kind:
                self._selected.pop(device_id)
                self._keep_choice(device_id, None)
            self._rebuild()

    @Slot(str, result=bool)
    def canFly(self, device_id):
        return cp.can_fly(self._selected.get(device_id, ""), self._statuses.get(device_id, {}))

    @Slot()
    def refresh(self):
        self._watch_pc_ipv6()
        for device_id, statuses in self._statuses.items():
            for kind, entry in statuses.items():
                if entry["state"] in ("unconfigured", "unsupported"):
                    continue
                if kind not in ("cloud", "static") or (kind == "cloud" and self._wg(device_id)):
                    self._probe(device_id, kind)
        self._update_push_statuses()
        self._watch_addresses()
        for device_id in list(self._statuses):
            self._punch(device_id)  # every 5 s: the routers keep the way open
            self._auto_setup(device_id)
            self._auto_inspect(device_id)

    # --- used by the video runtime ---------------------------------------------
    @Slot(str, result=bool)
    def oursFor(self, device_id):
        """Every camera the station connects to runs Uhiles (owner, 2026-12-08): video only pushed, no RTSP."""
        return True

    @Slot(str, result="QVariantMap")
    def linksFor(self, device_id):
        """The camera ⚙ «Зв’язок» block for our firmware (owner «Б», 2026-12-08): every address the station knows,
        shown, never typed. {local|cloud|starlink: {address, state, ok, reason, label}, video: text, chosen}."""
        statuses = self._statuses.get(device_id, {})
        out = {"chosen": self._selected.get(device_id, "")}
        for kind in ("local", "cloud", "starlink"):
            status = statuses.get(kind) or {}
            state = status.get("state", "")
            out[kind] = {
                "address": self._host(device_id, kind),
                "state": state,
                "ok": state == "available",
                # Why a way does not work now; "" while it answers or is being checked.
                "reason": "" if state in ("available", "checking", "") else str(status.get("label") or ""),
                "label": self.labelFor(device_id, kind),
                "latencyMs": status.get("latencyMs"),
            }
        out["local"].update(self._local_detail(out["local"]["address"]))
        out["starlink"]["pcAddress"] = self._pc_ipv6() or ""
        facts = self._addresses.get(device_id, {}).get("facts") or {}
        # The camera's own WireGuard: when its tunnel last shook hands with the hub (camera_inspect, uhwg status).
        out["cloud"]["handshakeAt"] = facts.get("wgHandshakeAt")
        out["static"] = self._static_link(device_id, statuses.get("static") or {})
        out["video"] = self._video_text(device_id)
        out["videoWhere"] = self._video_where(device_id)
        return out

    def _local_detail(self, camera) -> dict:
        """The camera ⚙ «Локальна мережа»: this PC's LAN address toward the camera and whether both are on one
        subnet (the PC adapter's own mask; read at most every LOCAL_DETAIL_S)."""
        if not camera or ":" in str(camera):
            return {"pcAddress": "", "sameSubnet": None}
        now = self._clock()
        if not self._adapters_busy and (self._adapters_at is None or now - self._adapters_at > LOCAL_DETAIL_S):
            self._adapters_at = now
            if self._run_async:
                # Never on the screen's thread: on a busy PC Windows answers late (pc_adapters). Until then the last list.
                self._adapters_busy = True
                threading.Thread(
                    target=lambda: self._tell("_adaptersRead", self._read_adapters()), name="pc-adapters", daemon=True
                ).start()
            else:
                self._adapters = self._read_adapters()
        try:
            ip = ipaddress.ip_address(camera)
        except ValueError:
            return {"pcAddress": "", "sameSubnet": None}
        for adapter in self._adapters:
            try:
                if ip in ipaddress.ip_network(adapter["network"]):
                    return {"pcAddress": adapter["address"], "sameSubnet": True}
            except (KeyError, ValueError):
                continue
        return {
            "pcAddress": self._lan_for(camera) if self._adapters else "",
            "sameSubnet": False if self._adapters else None,
        }

    @staticmethod
    def _read_adapters() -> list:
        try:
            import pc_network

            return pc_network.read_adapters()
        except Exception:  # noqa: BLE001 - shown as unknown
            return []

    def _adapters_came(self, adapters):
        self._adapters_busy = False
        if adapters != self._adapters:
            self._adapters = adapters
            self.changed.emit()

    @Slot(str, str)
    def recheckKind(self, device_id, kind):
        """The camera ⚙ «Перевірити шлях»: this way probed again now (IPv6 also its direct-path check)."""
        if device_id not in self._statuses or kind not in cp.TYPES:
            return
        if kind == "starlink":
            self.checkIpv6(device_id)
        if (self._statuses[device_id].get(kind) or {}).get("state") not in ("unconfigured", "unsupported"):
            self._probe(device_id, kind, force=True)

    def _static_link(self, device_id, status) -> dict:
        """«Адреса станції» in the camera ⚙: the PC's public address and port, and why it cannot work now."""
        state = status.get("state", "")
        address = self._addresses.get(device_id, {}).get("static", "")
        port = self._external_port(self.pushPortFor(device_id))
        verdict = self._reach.verdict(device_id) if self._reach is not None else {}
        reason = ""
        if state not in ("available", "checking", ""):
            reason = verdict.get("text") or str(status.get("label") or "")
        return {
            "address": f"{address}:{port}" if address and port else address,
            "state": state,
            "ok": state == "available",
            "reason": reason,
            "label": self.labelFor(device_id, "static"),
            "level": verdict.get("level", ""),
            "text": verdict.get("text", ""),
            "short": verdict.get("short", ""),
            "detail": verdict.get("detail", ""),
            "blocked": bool(verdict.get("blocked")),
            # For «Відкрити налаштування роутера» and «▸ Як це зробити» (the same as the group server's port).
            "gateway": verdict.get("gateway", ""),
            "steps": list(verdict.get("steps") or []),
            "outside": verdict.get("outside", ""),
        }

    def _video_text(self, device_id) -> str:
        """«Відео зараз іде: <type> → цей ПК» for our firmware (the camera pushes to the chosen type only); the address
        itself only in the hover hint (``videoWhere``, owner 2026-12-12: no raw IPs in the pilot's text)."""
        kind = self._selected.get(device_id, "")
        if not kind:
            return "Тип підключення не вибрано: відео не йде"
        address, port = self._video_target(device_id)
        label = self.labelFor(device_id, kind)
        if not address:
            return f"{label}: станція ще не знає, куди слати відео"
        arrives = " ✓" if self._video_arrives(device_id) else " · відео поки не надходить"
        return f"{label} → цей ПК{arrives}"

    def _video_where(self, device_id) -> str:
        """Where the camera sends the video («ip:port», «[v6]:port»), for the hover hint; "" when not known."""
        if not self._selected.get(device_id, ""):
            return ""
        address, port = self._video_target(device_id)
        if not address:
            return ""
        return f"[{address}]:{port}" if ":" in str(address) else f"{address}:{port}"

    def _wg(self, device_id) -> bool:
        """Our firmware: its «cloud» way is WireGuard (the group's hub)."""
        return self._wireguard is not None

    @Slot(str, result=bool)
    def wireguardFor(self, device_id):
        return self._wg(device_id)

    @Slot(str, str, result=str)
    def labelFor(self, device_id, kind):
        """The connection's name for this camera: «Через WireGuard» for our firmware's «cloud» way."""
        if kind == "cloud" and self._wg(device_id):
            return "Через WireGuard"
        if kind == "starlink":
            return "IPv6"
        return cp.LABELS.get(kind, "")

    def _pushes(self, device_id) -> bool:
        """The camera's video comes pushed to this PC: always (Uhiles' Waybeam only pushes)."""
        return True

    def host_for(self, device) -> str:
        """Address the video should use for this camera, by the selected connection type."""
        device_id = device.get("id", "")
        kind = self._selected.get(device_id, "local")
        if kind in ("starlink", "cloud"):
            return self._host(device_id, kind)
        return str(device.get("host", "")).strip()

    def push_url_for(self, device) -> str:
        """For "Static IP" the camera sends RTP here; the player opens it through an SDP file."""
        device_id = device.get("id", "")
        port = self.pushPortFor(device_id)
        if not self._pushes(device_id) or not port or self._sdp_folder is None:
            return ""
        addresses = self._addresses[device_id]
        player_port = port
        payload = addresses.get("pushPayload")
        if self._relay_factory is not None:
            self.pauseListening()  # the relay takes the push port from the pre-flight listener
            relay = self._relays.pop(device_id, None)
            if relay is not None:
                relay.stop()
            held = [p for p in (port, port + 1) if not pv.port_free(p)]  # asked while the station itself has let it go
            forward = pv.free_loopback_port()
            relay = self._relay_factory(port, forward, codec=addresses.get("pushCodec", "h265")) if forward else None
            if relay is not None and hasattr(relay, "senders"):
                # The camera's own addresses are always its video's (audit B3): its LAN address and its tunnel's.
                own = (
                    str(device.get("host", "")).strip(),
                    self._host(device_id, "cloud"),
                    self._host(device_id, "starlink"),
                )
                relay.senders.expected = {plain_ip(a) for a in own if a}
            if relay is not None and relay.start():
                self._relays[device_id] = relay
                player_port = forward
                # The relay hands the video on with its own fixed type: the SDP names that one, never a learnt type.
                payload = getattr(relay, "forward_payload", payload)
            self._tell_video_port(device_id, port, held, device_id in self._relays)
        path = pv.write_sdp(self._sdp_folder, device_id, player_port, addresses.get("pushCodec", "h265"), payload)
        return path.as_uri()

    def _tell_video_port(self, device_id, port, held, relayed):
        """The flight's journal: at the opening of the video its port was another program's, or the relay did not start.
        The same is told once a flight, however often the video is opened. A port taken later is not seen here."""
        if port in held and port == self.port_keeper:
            text = (
                f"Картинку цієї камери тримає інша станція FPV Uhyliant на цьому ПК (порт {port}): там триває політ або "
                "дрон озброєний. Щоб відео було тут, закрийте ту станцію після посадки"
            )
        elif port in held:
            text = f"Порт відео {port} зайняла інша програма на цьому ПК: відео може не дійти до станції"
        elif not relayed:
            text = f"Відео з порту {port} йде без перевірки: втрати не рахуються, зіпсовані кадри не ховаються"
        elif held:
            text = f"Порт камери 2 {port + 1} зайняла інша програма на цьому ПК: її картинка може не дійти до станції"
        else:
            text = ""
        if text and self._port_told.get(device_id) != text:
            import flight_recorder

            flight_recorder.event("video-port", text, port=port, held=bool(held), relay=relayed)
        self._port_told[device_id] = text

    # --- «Адреса станції» by itself (station_reach) -------------------------------------
    def set_reach(self, reach):
        self._reach = reach

    def _external_port(self, port) -> int:
        return self._reach.external_port(port) if self._reach is not None and port else int(port or 0)

    def second_stream_step(self, device_id) -> int:
        """How far the camera's second stream (its USB camera) goes past its video's port: 1 at home, another step
        when the router mapped «Адреса станції»'s two ports to others (PCP / NAT-PMP)."""
        port = int(self._addresses.get(device_id, {}).get("pushPort") or 0)
        if not port or self._selected.get(device_id) != "static":
            return 1
        step = self._external_port(port + 1) - self._external_port(port)
        return step if 0 < abs(step) <= 1000 else 1  # Waybeam takes -1000..1000

    def static_ports(self) -> dict:
        """{device id: video port} of the cameras with «Адреса станції» chosen: the ports kept open on the router."""
        return {
            d: int(a["pushPort"])
            for d, a in self._addresses.items()
            if d in self._statuses and a.get("pushPort") and self._selected.get(d) == "static"
        }

    def video_arrives(self, device_id) -> bool:
        return self._video_arrives(device_id)

    def push_port_held(self, device_id) -> bool:
        """Somebody on this PC listens on the camera's video port now (the pre-flight listener or the relay)."""
        port = self.pushPortFor(device_id)
        return bool(port) and (port in self._sockets or device_id in self._relays)

    def adopt_public(self, ip, lan=""):
        """The station's own check found this PC's public address: every camera without one takes it, nothing is
        typed (owner 2026-12-10). A camera with «Адреса станції» chosen follows a change by _follow_public (notes, the
        camera rewritten); an address the pilot typed is never replaced."""
        if not cp.is_ipv4(ip):
            return
        changed = False
        for device_id in self._statuses:
            if self._selected.get(device_id) == "static":
                continue
            addresses = self._addresses.setdefault(device_id, {})
            if addresses.get("static") and not self._by_station(addresses):
                continue
            if addresses.get("static") == ip:
                continue
            addresses.update(static=ip, staticSource="station", lanIp=lan or addresses.get("lanIp", ""))
            self._ensure_push_port(device_id)
            changed = True
        if changed:
            try:
                self._store.save(self._addresses)
            except OSError:
                pass
            self._rebuild()

    def reach_changed(self):
        self._update_push_statuses()

    # --- internals -------------------------------------------------------------
    def _devices_changed(self):
        """Opening and leaving a flight reads the cameras again and changes nothing here: then the screen is not told,
        each ``changed`` counts every line of every camera anew."""
        self._built_from = getattr(self._devices, "items", None)
        apart = ("active", "lastObservedAt", "lastSeenAddress")  # devices._TOLD_APART
        cameras = [{k: v for k, v in x.items() if k not in apart} for x in self._devices.homeItems]
        before = (self._built_cameras, self._shown())
        self._built_cameras = cameras
        self._rebuild(tell=False)
        if before != (cameras, self._shown()):
            self.changed.emit()

    def _shown(self):
        statuses = {d: {kind: dict(entry) for kind, entry in s.items()} for d, s in self._statuses.items()}
        return statuses, dict(self._selected), dict(self._unheard_until)

    def _streams_changed(self):
        """A change of the cameras comes as «changed» and «streamsChanged» in a row, from one reading of the list (every
        reading makes a new one, devices._load): the second time there is nothing new here."""
        if self._built_from is None or self._built_from is not getattr(self._devices, "items", None):
            self._devices_changed()

    def _port(self, device_id):
        return OURS_PROBE_PORT  # no RTSP on Uhiles: the camera is reachable when its SSH answers

    def _host(self, device_id, kind):
        if kind == "local":
            device = next((d for d in self._devices.items if d.get("id") == device_id), {})
            return str(device.get("host", "")).strip()
        if kind in cp.ADDRESS_TYPES:
            return self._addresses.get(device_id, {}).get(kind, "")
        if kind == "cloud" and self._wg(device_id):
            # direct while the camera answers there, else its place on the group's hub (wireguard_hub.way_of)
            host = getattr(self._wireguard, "camera_host", None)
            return host(device_id) if callable(host) else self._wireguard.address_of(device_id)
        return ""

    def _wg_hint(self) -> str:
        state = getattr(self._wireguard, "state", "")
        if state == "joining":
            return "підключаюся до хаба групи"
        if state != "ready":
            if getattr(self._wireguard, "kept", False) is True:
                return "на цьому ПК його налаштувала для себе інша станція"
            return "не налаштовано"
        return "камеру ще не підготовлено"

    def _rebuild(self, tell=True):
        statuses = {}
        for device in self._devices.homeItems:
            device_id = device.get("id", "")
            old = self._statuses.get(device_id, {})
            entry = {}
            self._ensure_push_port(device_id)
            for kind in cp.TYPES:
                if kind == "cloud" and self._wireguard is None:
                    # «Через WireGuard»: the group's hub.
                    entry[kind] = cp.status_entry("unsupported", None, "WireGuard не запущено")
                elif kind == "starlink" and not self._host(device_id, kind):
                    # «IPv6»: shown, not chosen until both sides have a public IPv6 address.
                    entry[kind] = cp.status_entry("unconfigured", None, "у камери немає IPv6")
                elif kind == "starlink" and not self._pc_ipv6():
                    entry[kind] = cp.status_entry("unconfigured", None, "на ПК немає IPv6")
                elif kind == "cloud" and not self._host(device_id, kind):
                    entry[kind] = cp.status_entry("unconfigured", None, "WireGuard: " + self._wg_hint())
                elif not self._host(device_id, kind):
                    entry[kind] = cp.status_entry("unconfigured")
                elif kind == "static":
                    entry[kind] = (
                        old.get(kind)
                        if old.get(kind, {}).get("state") in ("available", "unavailable")
                        else cp.status_entry("unavailable", None, "чекає камеру")
                    )
                elif kind in old and old[kind]["state"] not in ("unconfigured", "unsupported"):
                    entry[kind] = old[kind]
                else:
                    entry[kind] = cp.status_entry("checking")
            statuses[device_id] = entry
            if device_id not in self._unheard_until:
                self._open_window(device_id)
        self._statuses = statuses
        self._unheard_until = {k: v for k, v in self._unheard_until.items() if k in statuses}
        self._selected = {k: v for k, v in self._selected.items() if k in statuses}
        self._update_push_statuses(emit=False)
        self._sync_listeners()
        if tell:
            self.changed.emit()

    def forget(self, device_id):
        """A camera deleted from the archive: its addresses, push port and chosen connection go."""
        self._selected.pop(device_id, None)
        self._switches.pop(device_id, None)
        self._auto_state.pop(device_id, None)
        self._auto_store.forget(device_id)
        self._link_prefs.forget(device_id)
        if self._addresses.pop(device_id, None) is not None:
            self._store.save(self._addresses)
            self._sync_listeners()

    # --- video pushed by the camera to this PC ("Static IP") ------------------------
    def forget_push_port(self, device_id):
        """«Втрачено»: the camera's own port on this PC is given up (a restored camera gets a new one and is set
        up again). Returns the port to close on the router, 0 when it had none."""
        addresses = self._addresses.get(device_id) or {}
        port = int(addresses.pop("pushPort", 0) or 0)
        if port:
            addresses.pop("pushPayload", None)
            self._store.save(self._addresses)
            self._sync_listeners()
        return port

    def _ensure_push_port(self, device_id):
        addresses = self._addresses.setdefault(device_id, {})
        if not addresses.get("pushPort"):
            used = {a.get("pushPort") for a in self._addresses.values() if a.get("pushPort")}
            addresses["pushPort"] = pv.free_port(used)
            self._store.save(self._addresses)
        return addresses["pushPort"]

    def _note_packet(self, port, when=None, payload=None):
        first = self._clock() - self._push_seen.get(port, -1e9) > PUSH_FRESH_S
        self._push_seen[port] = self._clock() if when is None else when
        if payload is not None:
            # The video's RTP payload type is learnt from the packets themselves.
            for addresses in self._addresses.values():
                if addresses.get("pushPort") == port and addresses.get("pushPayload") != payload:
                    addresses["pushPayload"] = payload
                    self._store.save(self._addresses)
        if first:
            before = self._push_shown()
            self._update_push_statuses(emit=False)
            if self._push_shown() != before:
                self.changed.emit()

    def _push_shown(self):
        """What a camera's packet can change on the screen: the «Адреса станції» chip and «heard from»."""
        return {d: (s.get("static"), self._unheard_until.get(d)) for d, s in self._statuses.items()}

    def _update_push_statuses(self, emit=True):
        now = self._clock()
        for device_id, statuses in self._statuses.items():
            if "static" not in statuses:
                continue
            verdict = self._reach.verdict(device_id) if self._reach is not None else {}
            if statuses["static"]["state"] == "unconfigured" or (
                statuses["static"]["state"] == "unsupported" and not self._addresses.get(device_id, {}).get("static")
            ):
                bind = self._bind_status if self._bind_status.get("deviceId") == device_id else {}
                label = "визначаю адресу…" if bind.get("busy") else BIND_LABELS.get(bind.get("state"))
                if verdict.get("blocked"):
                    # Greyed with the reason (owner 2026-12-10): the station knows it cannot work on this network.
                    statuses["static"] = cp.status_entry("unsupported", None, verdict.get("short"))
                else:
                    statuses["static"] = cp.status_entry("unconfigured", None, label)
                continue
            port = self.pushPortFor(device_id)
            fresh = port and now - self._push_seen.get(port, -1e9) <= PUSH_FRESH_S
            if not fresh:
                # In flight (or with the video open) the relay holds the push port, not the listener: its packets
                # count too, else the chip went grey 3 s after the player opened (owner, 2026-12-07).
                fresh = self._relay_fresh(device_id)
            setup = self._setup.get(device_id, {}).get("state")
            bind = self._bind_status.get("state") if self._bind_status.get("deviceId") == device_id else None
            waiting = SETUP_LABELS.get(setup) or BIND_LABELS.get(bind) or "чекає камеру"
            if not fresh and verdict.get("level") == "warn":
                waiting = verdict.get("short") or waiting
            # Video that arrives on the push port by ANOTHER type (IPv6, WireGuard, LAN) proves nothing for «Адреса
            # станції» (owner 2026-12-15: green on a blocked address): only the chosen type's packets count, else the
            # outside check's own proof (verdict["outside"] == "ok"; level «ok» also means just «not known to be bad»).
            if fresh and self._selected.get(device_id) != "static":
                fresh = False
            proved = verdict.get("outside") == "ok" and not verdict.get("blocked")
            # The station paused the camera's video on the home screen (camera_agent: its agent answers, the video
            # comes back at «▶ Політ»): no packets then is no fault of the path.
            paused = not fresh and self._selected.get(device_id) == "static" and self._paused(device_id)
            if fresh:
                statuses["static"] = cp.status_entry("available", None, "камера надсилає")
            elif paused:
                statuses["static"] = cp.status_entry("available", None, "відео на паузі до польоту")
            elif proved:
                statuses["static"] = cp.status_entry("available", None, "порт відкрито, перевірено ззовні")
            elif verdict.get("blocked"):
                statuses["static"] = cp.status_entry("unsupported", None, verdict.get("short"))
            else:
                statuses["static"] = cp.status_entry("unavailable", None, waiting)
            if fresh:
                self._note_seen(device_id, "")
            if self._video_arrives(device_id):
                self._heard(device_id)
        if emit:
            self.changed.emit()

    def _video_arrives(self, device_id) -> bool:
        """The camera's pushed video reaches this PC now (the pre-flight listener or the flight's relay)."""
        port = self.pushPortFor(device_id)
        if port and self._clock() - self._push_seen.get(port, -1e9) <= PUSH_FRESH_S:
            return True
        return self._relay_fresh(device_id) or self._paused(device_id)

    def _paused(self, device_id) -> bool:
        """The camera's video paused by this station on the home screen (camera_agent sets ``video_paused``)."""
        try:
            return bool(self.video_paused(device_id))
        except Exception:  # noqa: BLE001 - not known: not paused
            return False

    def _relay_fresh(self, device_id) -> bool:
        relay = self._relays.get(device_id)
        age_of = getattr(relay, "last_packet_age", None)
        if age_of is None:
            return False
        age = age_of()
        return age is not None and age <= PUSH_FRESH_S

    def _sync_listeners(self):
        if not self._listen or self._listening_paused:
            return
        wanted = {self.pushPortFor(d) for d in self._statuses if self.pushPortFor(d)}
        for port in list(self._sockets):
            if port not in wanted:
                self._sockets.pop(port).close()
        for port in wanted - set(self._sockets):
            from PySide6.QtNetwork import QHostAddress, QUdpSocket

            sock = QUdpSocket(self)
            if sock.bind(QHostAddress(QHostAddress.Any), port):
                sock.readyRead.connect(lambda port=port, sock=sock: self._drain(port, sock))
                self._sockets[port] = sock
            else:
                sock.deleteLater()

    def _drain(self, port, sock):
        payload, video = None, False
        while sock.hasPendingDatagrams():
            packet = bytes(sock.receiveDatagram(2048).data())
            if udp_probes.note_probe(packet):
                continue  # the camera's test packet for «Адреса станції» (station_reach), never video
            video = True
            payload = pv.rtp_payload_type(packet) or payload
        if video:
            self._note_packet(port, payload=payload)

    def _close_listeners(self):
        for sock in self._sockets.values():
            sock.close()
        self._sockets.clear()

    def _apply_bind(self, device_id, result):
        self._bind_status = {"deviceId": device_id, "busy": False, **result}
        rebind = self._rebinding.pop(device_id, None)
        old = self._addresses.get(device_id, {}).get("static", "")
        ok = result.get("state") in ("ready", "manual") and bool(result.get("publicIp"))
        if rebind is not None:
            # Said before the camera is written: its answer (_apply_setup) has the last word.
            if not ok:
                self._force_setup.discard(device_id)
                self._note(
                    device_id,
                    "failed",
                    "IP ПК змінилась, камера шле на стару адресу: "
                    + (result.get("message") or "не вдалося визначити нову"),
                )
            elif result["publicIp"] == old:
                self._force_setup.discard(device_id)
                self._note(
                    device_id,
                    "done",
                    f"о {self._wall()} ПК отримав нову адресу в мережі: роутер знову пересилає відео на нього",
                )
            elif result.get("state") == "manual":
                self._note(
                    device_id, "failed", "IP ПК змінилась, а роутер не відкрив порт сам: " + result.get("message", "")
                )
            else:
                self._note(
                    device_id, "working", f"IP ПК змінилась ({old} → {result['publicIp']}): переналаштовую камеру"
                )
        if ok:
            # The station's own: set before the camera is written, so a change of the PC's address is followed.
            self._addresses.setdefault(device_id, {}).update(staticSource="station", lanIp=result.get("lanIp", ""))
            self.setAddress(device_id, "static", result["publicIp"])
            self._addresses[device_id].update(staticSource="station", lanIp=result.get("lanIp", ""))
            self._store.save(self._addresses)
        self._update_push_statuses()

    # --- the PC's own address for pushed video (★2) -----------------------------------
    def _note(self, device_id, state, text):
        self._address_notes[device_id] = {"state": state, "text": text, "at": self._clock()}
        self.changed.emit()

    def _pushed(self):
        """Devices whose camera sends video to this PC: (device id, its addresses)."""
        # Our firmware sends to «Адреса станції» only when the pilot chose it: otherwise a change of the PC's public
        # address is nothing to follow (no router to open, no camera to point there).
        return [
            (d, a)
            for d, a in self._addresses.items()
            if d in self._statuses and a.get("static") and a.get("pushPort") and self._selected.get(d) == "static"
        ]

    @staticmethod
    def _by_station(addresses):
        # Before 2.0.54 the source was not saved: an IPv4 was the station's own «визначити», a name was typed.
        source = addresses.get("staticSource")
        if source:
            return source == "station"
        return cp.is_ipv4(addresses.get("static", ""))

    def _watch_addresses(self):
        now = self._clock()
        for device_id, note in list(self._address_notes.items()):
            if note["state"] == "done" and now - note["at"] > NOTE_KEEP_S:
                del self._address_notes[device_id]
        if self._address_watch is None:
            return
        pushed = self._pushed()
        if not pushed:
            return
        lan_fn, public_fn = self._address_watch
        try:
            lan = lan_fn() or ""
        except Exception:
            lan = ""
        for device_id, addresses in pushed:
            known = addresses.get("lanIp", "")
            if lan and known and lan != known and self._by_station(addresses):
                self._rebind(device_id, known, lan)
        if self._public_busy or now - self._public_at < PUBLIC_EVERY_S:
            return
        self._public_busy, self._public_at = True, now

        def work():
            try:
                ip = public_fn() or ""
            except Exception:
                ip = ""
            self._tell("_publicRead", ip)

        if self._run_async:
            threading.Thread(target=work, name="public-ip", daemon=True).start()
        else:
            work()

    def _apply_public(self, ip):
        self._public_busy = False
        try:
            self._follow_public(ip)
        finally:
            for device_id in [d for d in self._statuses if self._selected.get(d) == "static"]:
                if device_id not in self._rebinding:
                    self._auto_setup(device_id)  # held while the address was read (_video_target)

    def _follow_public(self, ip):
        if not ip:
            return  # no internet: «Зв’язок» says that by itself
        for device_id, addresses in self._pushed():
            old = addresses.get("static", "")
            if not cp.is_ipv4(old) or old == ip:
                continue
            if self._by_station(addresses):
                self._rebind(device_id, old, ip)
            else:
                self._note(
                    device_id,
                    "failed",
                    f"IP ПК змінилась ({old} → {ip}), а адресу станції вписано вручну: камера шле на стару",
                )

    def _rebind(self, device_id, old, new):
        if device_id in self._rebinding or self._bind_status.get("busy"):
            return
        self._rebinding[device_id] = {"old": old, "new": new}
        self._force_setup.add(device_id)  # the camera is told the new address even in flight: its video is gone anyway
        self._note(device_id, "working", f"IP ПК змінилась ({old} → {new}): переналаштовую роутер і камеру")
        self.bindThisNetwork(device_id)

    # --- configure the camera itself (over SSH, on the local network) -------------
    def _auto_setup(self, device_id):
        """Point the camera at the pilot's static IP as soon as that is possible and safe."""
        owner = self.video_owner
        if callable(owner) and not owner(device_id):
            return
        # A handover or a takeover (_urgent) goes first: the group's list may still name the former pilot.
        if device_id not in self._urgent and self.listed_elsewhere(device_id):
            self._left_alone.add(device_id)  # auto_tick comes back to it at once
            return
        addresses = self._addresses.get(device_id, {})
        address, port = self._video_target(device_id)
        # In flight the station leaves the camera alone — unless its video is gone anyway: a camera of ours whose
        # video does not arrive is pointed at the way it answers now (the PC moved to another network mid-flight).
        silent = not self._video_arrives(device_id)
        urgent = device_id in self._force_setup or device_id in self._urgent
        paused = self._listening_paused and not urgent and not silent
        if self._camera_setup is None or not address or not port or paused:
            return
        # Through the station's own networks: the LAN or WireGuard (the camera in the field).
        host = self.control_host(device_id)
        if not host and device_id in self._force_setup:
            self._force_setup.discard(device_id)
            self._note(
                device_id,
                "failed",
                "IP ПК змінилась, а до камери немає шляху (локальна мережа чи WireGuard): вона шле на стару адресу",
            )
        if device_id in self._setup_busy or not host:
            return
        self._urgent.discard(device_id)
        self._punch(device_id)
        target = cs_target(address, port)
        if addresses.get("pushConfigured") == target and not silent:
            return
        # Written already and still no video: looked at again once a minute. A write that did not reach the camera is
        # tried again within seconds, and a camera that restarted since the write (it forgets the target at power-off,
        # S01uhforget) gets it at once.
        last = self._setup.get(device_id, {})
        since = self._clock() - last.get("at", -1e9)
        restarted = self._restarted_since(device_id, since)
        if restarted:
            self._starting_since.pop(device_id, None)  # a new boot: its own quick tries
        wait = self._setup_wait(device_id, last.get("state"))
        if last.get("target") == target and since < wait and not restarted:
            return
        if self.leave_alone(device_id):  # right before the login: the question may cost the camera one of its own
            self._left_alone.add(device_id)
            return
        self._setup_busy.add(device_id)
        self._setup[device_id] = {
            "state": "working",
            "message": "Налаштовую камеру…",
            "target": target,
            "at": self._clock(),
        }
        self.changed.emit()

        def work():
            try:
                result = self._camera_setup(host, address, port)
            except Exception:
                result = {"state": "failed", "message": ""}
            self._tell("_setupDone", device_id, dict(result, target=target))

        if self._run_async:
            threading.Thread(target=work, daemon=True).start()
        else:
            work()

    def takeVideo(self, device_id):
        """This station became the camera's pilot (a handover or a takeover): its video comes here at once."""
        self._urgent.add(device_id)
        if self._setup.get(device_id, {}).get("state") == "foreign":
            self._setup.pop(device_id)  # refused while the other station had it: not waited out now
        self._starting_since.pop(device_id, None)  # its quick tries from now (a write may be on its way, refused yet)
        self._auto_setup(device_id)

    def _setup_wait(self, device_id, state) -> float:
        """How long after a write that ended in ``state`` it is tried again."""
        if state == "unreachable":
            return SETUP_UNREACHABLE_RETRY_S
        if state in ("starting", "foreign"):
            since = self._starting_since.get(device_id)
            if state == "foreign" and not self._maybe_ours_soon(device_id):
                return SETUP_RETRY_S
            if since is not None and self._clock() - since < SETUP_STARTING_FAST_S:
                return SETUP_STARTING_RETRY_S if state == "starting" else SETUP_FOREIGN_RETRY_S
        return SETUP_RETRY_S

    def _maybe_ours_soon(self, device_id) -> bool:
        """The camera said another station has it. That passes within seconds only after the camera's own restart (its
        agent names the former pilot at first), and only the camera open here cannot wait a minute for it; else that
        station flies, and every look is a login on its camera."""
        return device_id == self._active_id() or self._restarted_since(device_id, SETUP_YOUNG_S)

    def _active_id(self) -> str:
        return str(getattr(self._devices, "activeId", "") or "")

    def _look_again(self):
        """A camera left alone until now, or refused on the home screen and just opened: its video's address at once.
        Looked at twice a second, so it never asks the camera itself: ``_auto_setup`` does, when it has to log in."""
        held = lambda d: self.flown_by_other(d) or self.being_asked(d) or self.listed_elsewhere(d)  # noqa: E731
        for device_id in [d for d in self._left_alone if not held(d)]:
            self._left_alone.discard(device_id)
            self._auto_setup(device_id)
        opened, before = self._active_id(), self._opened
        self._opened = opened
        if opened and opened != before and self._setup.get(opened, {}).get("state") == "foreign":
            self._starting_since[opened] = self._clock()
            self._auto_setup(opened)

    def _retry_setup_soon(self, device_id, seconds):
        """The periodic check runs every 5 s: a quicker retry gets its own one-shot timer (the real station only)."""
        if not self._run_async:
            return
        QTimer.singleShot(int(seconds * 1000) + 50, self, lambda: self._auto_setup(device_id))

    @staticmethod
    def _restarted_since(device_id, seconds) -> bool:
        """The camera's agent answers and its uptime is younger than ``seconds``: the camera started again since."""
        return camera_journal.device_agent_alive(device_id) and not camera_journal.device_up_for(device_id, seconds)

    def _pc_ipv6(self) -> str:
        """This PC's public IPv6 address or '' (read at most once a second). On the real station the read (a socket
        call that took 2.4 s on a cold start, 2.1.39) runs in a worker thread and the last answer is returned
        meanwhile; the screen's thread never waits for it."""
        address, at = self._pc_v6
        if self._clock() - at < 1.0:
            return address
        if not self._run_async:
            return self._read_pc_ipv6_now()
        if not self._pc_v6_busy:
            self._pc_v6_busy = True
            if self._pc_v6_worker is None:
                from gui_offload import Worker

                self._pc_v6_worker = Worker("pc-ipv6")
            self._pc_v6_worker.submit(self._read_pc_ipv6_job)
        return address

    def _read_pc_ipv6_now(self) -> str:
        try:
            address = str(self._pc_ipv6_read() or "")
        except Exception:  # noqa: BLE001 - no IPv6 is an answer, never an error
            address = ""
        self._pc_v6 = (address, self._clock())
        return address

    def _read_pc_ipv6_job(self):
        """In the worker's thread: read, then tell the screen's thread (queued) to look at the new answer."""
        try:
            self._read_pc_ipv6_now()
        finally:
            self._pc_v6_busy = False
        self._pcV6Read.emit()

    def _watch_pc_ipv6(self):
        """The PC's IPv6 address changed (another network, a new temporary address): «IPv6» cameras are pointed at
        the new one at once, in flight too (≤10 s, owner 2026-12-08); the type's state follows."""
        users = list(self._statuses)
        if not users:
            return
        address = self._pc_ipv6()
        if self._run_async and self._pc_v6[1] < -1e8:
            return  # not read even once yet: the worker's answer comes back through _pcV6Read
        if address == self._pc_v6_seen:
            return
        self._pc_v6_seen = address
        self._urgent.update(d for d in users if self._selected.get(d) == "starlink")
        self._rebuild()
        self.changed.emit()

    def _punch(self, device_id):
        """«IPv6»: a tiny packet from the video port to the camera's address opens the routers' IPv6 firewalls
        (stateful: a reply is let in) for the video the camera pushes back to that port."""
        if self._selected.get(device_id) != "starlink":
            return
        camera = self._host(device_id, "starlink")
        port = self._addresses.get(device_id, {}).get("pushPort")
        if not camera or not port:
            return
        relay = self._relays.get(device_id)
        if relay is not None and hasattr(relay, "punch"):
            relay.punch(camera)
            return
        sock = self._sockets.get(port)
        if sock is not None:
            from PySide6.QtNetwork import QHostAddress

            sock.writeDatagram(b"\0", QHostAddress(camera), PUNCH_PORT)

    def _video_target(self, device_id):
        """(address, port) the camera should send its video to; ('', port) when none is known yet.

        Uhiles (pushed only): the PC's public address ONLY when the pilot chose «Адреса станції»; «Через WireGuard» = this station's tunnel address;
        else this PC's address on the LAN toward the camera. Always the type the pilot chose: the station never
        moves to another one by itself (owner, 2026-12-08). Real camera 2026-12-08: after the PC changed network its
        video went to the PC's public address the router never passes."""
        addresses = self._addresses.get(device_id, {})
        port = self._ensure_push_port(device_id)
        if self._selected.get(device_id) == "static":
            # A public address not read again yet after the PC changed network is never written (_apply_public).
            return ("" if self._public_busy else addresses.get("static")), self._external_port(port)
        if self._selected.get(device_id) == "cloud":
            if not self._wg(device_id):
                return "", port
            own = getattr(self._wireguard, "own_address_for", None)  # this station's address on the camera's network
            return (own(device_id) if callable(own) else self._wireguard.own_address()), port
        if self._selected.get(device_id) == "starlink":
            return self._pc_ipv6(), port
        camera = self._host(device_id, "local")
        return (self._lan_for(camera) if camera else ""), port

    # --- read facts from the camera itself ------------------------------------------
    def _auto_inspect(self, device_id):
        """Read the camera's IDs and facts whenever it is reachable, so nobody types them."""
        if self._camera_inspect is None or device_id in self._inspect_busy:
            return
        # While the video plays the station leaves the camera alone (pauseListening) — but our firmware's video is
        # always pushed, so it plays from the start: what was never read (firmware version, video settings) is read
        # once even then (2.0.62: «ПЗ камери: версію ще не прочитано» on our firmware).
        facts = (self._addresses.get(device_id) or {}).get("facts") or {}
        # Facts kept from another firmware before the camera was flashed with Uhiles do not count.
        known = bool(facts) and str(facts.get("variant", "")).lower() == "uhyliant"
        if self._listening_paused and known:
            return
        statuses = self._statuses.get(device_id, {})
        if statuses.get("local", {}).get("state") == "available":
            channel = "local"
        elif statuses.get("cloud", {}).get("state") == "available":
            channel = "cloud"
        else:
            return
        at, ok = self._inspect_at.get(device_id, (-1e9, False))
        host = self._host(device_id, channel)
        every = INSPECT_EVERY_S if ok else INSPECT_RETRY_S
        if ok and camera_journal.agent_alive(host):
            # Our camera's agent answers: it has not restarted, what was read stays true (a full SSH login every 5 s
            # was the rest of the load on the owner's camera, 2026-12-08). Read again once a minute.
            every = OURS_INSPECT_EVERY_S
        if self._clock() - at < every - 0.5 or self.leave_alone(device_id):
            return
        self._inspect_busy.add(device_id)
        self._inspect_at[device_id] = (self._clock(), False)

        def work():
            try:
                result = self._camera_inspect(host)
            except Exception:
                result = {"state": "failed"}
            self._tell("_inspected", device_id, channel, result)

        if self._run_async:
            threading.Thread(target=work, daemon=True).start()
        else:
            work()

    def _apply_inspect(self, device_id, channel, result):
        self._inspect_busy.discard(device_id)
        if self._listening_paused and self._camera_inspect_close is not None:
            self._camera_inspect_close()  # a read while the video plays: the session does not stay open
        if result.get("state") != "read" or device_id not in self._statuses:
            return
        self._inspect_at[device_id] = (self._clock(), True)
        if result.get("usbVideo"):
            self.usbVideoRead.emit(device_id, result["usbVideo"])
        addresses = self._addresses.setdefault(device_id, {})
        old_pins = (addresses.get("facts") or {}).get("ircutPins") or []
        addresses["facts"] = {k: result[k] for k in cp.FACT_KEYS if k in result}
        if not addresses["facts"].get("ircutPins") and old_pins:
            addresses["facts"]["ircutPins"] = old_pins  # a camera before v0.2.8 has no uhircut to read them from
        fill = getattr(self._devices, "fillIdentity", None)
        if fill is not None:
            fill(device_id, {k: result.get(k) for k in ("platform", "sensor")})
        note_firmware = getattr(self._devices, "note_firmware", None)
        if note_firmware is not None:
            from camera_inspect import firmware_name

            note_firmware(device_id, firmware_name(addresses["facts"]))
        addresses_changed = False
        camera_v6 = [a for a in result.get("ipv6") or [] if _ipv6_global(a)]
        if camera_v6 and addresses.get("starlinkSource") != "manual":
            # Seen through the tunnel the camera is in the field: its public IPv6 comes from Starlink. Our firmware:
            # always its own (the «IPv6» way), read wherever it answers.
            if addresses.get("starlink") != camera_v6[0] or addresses.get("starlinkSource") != "camera":
                addresses.update(starlink=camera_v6[0], starlinkSource="camera")
                addresses_changed = True
        push = result.get("push")
        forgot = push is not None and bool(addresses.get("pushConfigured")) and push != addresses["pushConfigured"]
        if forgot:
            # The camera forgot the station's address (power-off, camera_guard) or it was changed: write it again.
            addresses.pop("pushConfigured", None)
            self._setup.pop(device_id, None)
        self._store.save(self._addresses)
        if addresses_changed:
            self._rebuild()
            self.refresh()
        else:
            self.changed.emit()
        if forgot:
            self._auto_setup(device_id)

    def _apply_setup(self, device_id, result):
        self._setup_busy.discard(device_id)
        if device_id in self._force_setup and result.get("state") != "starting":  # «starting»: still being tried
            self._force_setup.discard(device_id)
            if result.get("state") in ("configured", "already"):
                self._note(device_id, "done", f"о {self._wall()} камеру переналаштовано на нову адресу ПК")
            elif result.get("state") != "foreign":
                self._note(
                    device_id,
                    "failed",
                    "IP ПК змінилась, а камеру не вдалося переналаштувати: вона шле на стару адресу",
                )
        self._setup[device_id] = dict(result, at=self._clock())
        if result.get("state") in ("starting", "foreign"):
            self._starting_since.setdefault(device_id, self._clock())
        else:
            self._starting_since.pop(device_id, None)
        wait = self._setup_wait(device_id, result.get("state"))
        if wait < SETUP_RETRY_S:
            self._retry_setup_soon(device_id, wait)
        import flight_recorder

        flight_recorder.event(
            "video-target", str(result.get("message") or ""), state=result.get("state"), target=result.get("target")
        )
        addresses = self._addresses.setdefault(device_id, {})
        if result.get("state") in ("configured", "already"):
            addresses["pushConfigured"] = result["target"]
            if result.get("codec") in ("h264", "h265"):
                addresses["pushCodec"] = result["codec"]
            self._store.save(self._addresses)
        self._update_push_statuses()

    def _note_seen(self, device_id, address):
        # When and where the camera answered last: the ⚙ of a camera that is not online says it.
        note = getattr(self._devices, "noteSeen", None)
        if note is not None:
            try:
                note(device_id, address)
            except Exception:
                pass

    def _probe(self, device_id, kind, force=False):
        host = self._host(device_id, kind)
        if not host or (device_id, kind) in self._in_flight:
            return
        port = self._port(device_id)
        if camera_journal.agent_alive(host):
            # Our camera's agent answers there (2×/s): alive, its SSH port is left alone (owner's camera, 2026-12-08:
            # a knock every 5 s per connection type was most of the ~90 «Exit before auth» a minute).
            rtt = camera_journal.last_state(host).get("rttMs")
            age = max(0.0, time.monotonic() - camera_journal.agent_heard(host))
            self._apply_probe(
                device_id, kind, host, max(1, int(rtt)) if isinstance(rtt, (int, float)) else 1, self._clock() - age
            )
            return
        rtt = self.agent_path_ms(device_id, host)
        if rtt is not None:
            self._apply_probe(
                device_id, kind, host, max(1, int(rtt)), self._clock() - self.agent_path_age(device_id, host)
            )
            return
        if not force and not self._knocks.needed(host, device_id, flying=self._listening_paused):
            entry = self._statuses[device_id][kind]
            if (
                self._listening_paused
                and kind == self._selected.get(device_id)
                and entry.get("latencyMs") is not None
                and self._clock() - self._probed_at.get((device_id, kind), float("-inf")) > DELAY_OLD_S
            ):
                # In flight an old number is no number (bench 2.1.48, bug 4: 34 ms for minutes, 1-3 ms in truth).
                self._statuses[device_id][kind] = cp.status_entry(entry["state"], None, None)
                self.changed.emit()
            # Answered a knock less than KNOCK_KEEP_S ago, or the camera's agent answers at its other address (its
            # WireGuard / IPv6 address is then knocked only every OTHER_KNOCK_S): its status stays.
            return
        self._in_flight.add((device_id, kind))
        sent = self._clock()  # goes with the knock: the agent may answer, and another knock go, before this one is back

        def work():
            try:
                latency = self._prober(host, port)
            except Exception:
                latency = None
            self._knocks.done(host, latency is not None)
            self._tell("_probed", device_id, kind, host, latency, sent)

        if self._run_async:
            threading.Thread(target=work, daemon=True).start()
        else:
            work()

    def _apply_probe(self, device_id, kind, host, latency, at=None):
        """`at`: clock() of the moment this speaks of: the knock was sent, the agent's answer came."""
        self._in_flight.discard((device_id, kind))
        if device_id not in self._statuses or self._host(device_id, kind) != host:
            return  # the camera or its address changed while probing
        state = "available" if latency is not None else "unavailable"
        self._probed_at[(device_id, kind)] = self._clock()
        self._answered_at[(device_id, kind)] = self._clock() if at is None else at
        self._statuses[device_id][kind] = cp.status_entry(state, latency, None)
        if state == "available":
            self._heard(device_id)
            self._note_seen(device_id, host)
        if state == "available" and not self._selected.get(device_id) and self._link_prefs.allowed(device_id, kind):
            # Nothing chosen yet: the first connection that answers is chosen by itself (never one that is not
            # «Дозволено» in the camera ⚙); «Авто» then moves it to the best one in the pilot's order.
            self._selected[device_id] = kind
        self.changed.emit()
        if state == "available" and kind in ("local", "cloud", "starlink"):
            # React at once: the camera just became reachable.
            self._auto_inspect(device_id)
            self._auto_setup(device_id)
