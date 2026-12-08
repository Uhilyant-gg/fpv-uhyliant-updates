"""Connection choice per camera, with live reachability of every connection type.

Each type is probed in the background (a TCP connect to the camera's video port)
so the home screen shows current status without blocking the UI. "Fly" becomes
possible only after the pilot picks a type that is reachable right now, and the
video then uses that type's address.
"""

from __future__ import annotations

import socket
import threading
import time

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot

import camera_journal
import connection_profiles as cp
import push_video as pv
import zerotier_local as zt

PUSH_FRESH_S = 3.0
# Read the camera on every periodic check (5 s); it never happens in flight, and the
# SSH session stays open between reads. After a failed login wait a minute.
INSPECT_EVERY_S = 5.0
INSPECT_RETRY_S = 60.0
OURS_INSPECT_EVERY_S = 60.0  # our camera while its agent answers
SETUP_RETRY_S = 60.0
SETUP_LABELS = {
    "no-access": "потрібен пароль камери",
    "unsafe": "ключ камери змінився",
    "failed": "камера не налаштувалась",
}
BIND_LABELS = {"grey": "сіра адреса", "no-internet": "немає інтернету"}

# The PC's own address for «Адреса станції» (owner, 2026-12-05, ★2): the LAN address is looked at on every
# check (5 s, no packet sent), the public one every minute; a change the station can mend it mends by itself.
PUBLIC_EVERY_S = 60.0
REJOIN_EVERY_S = 30.0
NOTE_KEEP_S = 600.0

PROBE_INTERVAL_MS = 5000
PROBE_TIMEOUT_S = 1.5
PUNCH_PORT = 9  # discard: the packet only opens the way, nothing answers it


def cs_target(address: str, port) -> str:
    """udp://address:port, an IPv6 address in brackets."""
    return f"udp://[{address}]:{port}" if ":" in str(address) else f"udp://{address}:{port}"


def _ipv6_global(address) -> bool:
    import ipv6_check

    return ipv6_check.is_global(address)


def tcp_probe(host: str, port: int, timeout: float = PROBE_TIMEOUT_S) -> int | None:
    """Return the TCP connect time in ms, or None when the camera does not answer."""
    started = time.monotonic()
    try:
        with socket.create_connection((host, port), timeout=timeout):
            pass
    except OSError:
        return None
    return max(1, round((time.monotonic() - started) * 1000))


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
    _probed = Signal(str, str, str, object)  # device id, type, host, latency ms or None
    _ztSnapshot = Signal(object)
    _bound = Signal(str, object)
    _setupDone = Signal(str, object)
    _inspected = Signal(str, str, object)
    _ipv6Checked = Signal(str, object)
    _publicRead = Signal(object)

    def __init__(
        self,
        devices,
        store,
        prober=tcp_probe,
        interval_ms=PROBE_INTERVAL_MS,
        run_async=True,
        zerotier=None,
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
        # Our own firmware flies over the internet through the group's WireGuard hub (wireguard_hub): for those
        # cameras «Через ZeroTier» is «Через WireGuard» (the camera's tunnel address; its video to the hub's).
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
        self._publicRead.connect(self._apply_public)
        self._rejoin_at: dict[str, float] = {}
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
        # Pushed video passes through the station on its way to the player (see rtp_relay).
        self._relay_factory = relay
        self._relays: dict[str, object] = {}
        self._camera_inspect = camera_inspect
        self._camera_inspect_close = camera_inspect_close
        self._inspect_busy: set[str] = set()
        self._inspect_at: dict[str, tuple[float, bool]] = {}
        self._inspected.connect(self._apply_inspect)
        self._camera_setup = camera_setup
        self._setup: dict[str, dict] = {}
        self._setup_busy: set[str] = set()
        self._setupDone.connect(self._apply_setup)
        self._listen = listen
        self._listening_paused = False
        self._sockets: dict[int, object] = {}
        self._push_seen: dict[int, float] = {}
        self._clock = clock
        self._sdp_folder = sdp_folder
        self._binder = binder
        self._bind_status: dict = {}
        self._bound.connect(self._apply_bind)
        self._zerotier = zerotier
        self._zt = {"service": "missing", "nodeId": "", "networks": {}, "peers": {}}
        self._zt_busy = False
        self._ztSnapshot.connect(self._apply_zerotier)
        self._devices = devices
        self._store = store
        self._prober = prober
        self._run_async = run_async
        self._addresses = store.load()
        # The connection the pilot chose last time, per camera (owner, 2026-12-08: the station remembers
        # everything); only noted, nothing is joined or set up until the camera is checked as usual.
        self._selected: dict[str, str] = {d: a["chosen"] for d, a in self._addresses.items() if a.get("chosen")}
        self._statuses: dict[str, dict[str, dict]] = {}
        self._knocks = camera_journal.Knocks(clock=clock)  # our camera's SSH port knocked only when its agent is silent
        self._in_flight: set[tuple[str, str]] = set()
        self._probed.connect(self._apply_probe)
        self._timer = QTimer(self)
        self._timer.setInterval(interval_ms)
        self._timer.timeout.connect(self.refresh)
        for name in ("changed", "streamsChanged"):
            signal = getattr(devices, name, None)
            if signal is not None:
                signal.connect(self._devices_changed)
        self._rebuild()

    # --- properties used by QML ------------------------------------------------
    @Property("QVariantMap", notify=changed)
    def statuses(self):
        return self._statuses

    @Property("QVariantMap", notify=changed)
    def selected(self):
        return dict(self._selected)

    @Property(str, notify=changed)
    def zerotierState(self):
        return self._zt.get("service", "missing") if self._zerotier is not None else "missing"

    @Property(str, notify=changed)
    def zerotierText(self):
        return zt.SERVICE_TEXT.get(self.zerotierState, "")

    @Property(str, notify=changed)
    def zerotierNodeId(self):
        return self._zt.get("nodeId", "")

    @Property("QVariantMap", notify=changed)
    def cameraFacts(self):
        import camera_inspect as ci

        result = {}
        for device_id, addresses in self._addresses.items():
            facts = addresses.get("facts")
            if facts:
                result[device_id] = {
                    "summary": ci.summary(facts),
                    "ztFromCamera": addresses.get("ztSource") == "camera",
                    "starlinkFromCamera": addresses.get("starlinkSource") == "camera",
                    "video": dict(facts.get("video") or {}),
                }
                if "ztInstalled" in facts:
                    # False = the camera's firmware has no ZeroTier (said on its home card).
                    result[device_id]["ztInstalled"] = bool(facts["ztInstalled"])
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
            self._ipv6Checked.emit(device_id, result)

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
        self.refresh()
        self._timer.start()

    @Slot()
    def stop(self):
        self._timer.stop()
        self._close_listeners()
        self._stop_relays()

    @Slot()
    def pauseListening(self):
        """Before a flight: free the video ports for the player and close camera sessions."""
        self._listening_paused = True
        self._close_listeners()
        if self._camera_inspect_close is not None:
            self._camera_inspect_close()

    @Slot()
    def resumeListening(self):
        self._listening_paused = False
        self._stop_relays()
        self._sync_listeners()

    def _stop_relays(self):
        for relay in self._relays.values():
            relay.stop()
        self._relays.clear()

    def relay_window(self, device_id):
        """Stream counters of the last window for pushed video, or the main player's pulled video (the station's
        own RTSP client, 2026-12-05); None without either."""
        relay = self.relay_for(device_id)
        return relay.window() if relay is not None else None

    def relay_for(self, device_id):
        """The relay the main video of this camera goes through now: pushed, else pulled; None without one."""
        relay = self._relays.get(device_id)
        if relay is None and device_id:
            import rtp_relay

            relay = rtp_relay.pulled_relay()
        return relay

    def pushCodecFor(self, device_id) -> str:
        """The codec of the camera's pushed video (h264/h265), or '' when it is not known."""
        return str(self._addresses.get(device_id, {}).get("pushCodec", "") or "")

    def control_host(self, device_id) -> str:
        """Where the station can reach the camera to change its settings, in flight too.

        The selected connection if it reaches the camera, otherwise any other that does,
        on the station's own networks only (local or ZeroTier). A static IP or Starlink's
        public address carry video, but the camera is not logged in to through them.
        """
        import ipaddress

        statuses = self._statuses.get(device_id, {})
        selected = self._selected.get(device_id)
        if (
            selected == "starlink"
            and self._ours(device_id)
            and statuses.get("starlink", {}).get("state") == "available"
        ):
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
                # The station logs in to cameras only on its own networks (LAN, ZeroTier),
                # never over the open internet: Starlink's public address is for video only.
                if private:
                    return host
        return ""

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
        binder = self._binder or (lambda p: pv.bind_this_network(p, pv.Upnp(), pv.public_ip_https, pv.lan_address))

        def work():
            try:
                result = binder(port)
            except Exception:
                result = {"state": "no-internet", "message": "Не вдалося перевірити мережу."}
            self._bound.emit(device_id, result)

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
        for device_id in self._statuses:
            if self._ours(device_id):
                self._urgent.add(device_id)
        self.refresh()

    @Slot(str, str, result=bool)
    def select(self, device_id, kind):
        if kind not in cp.TYPES or device_id not in self._statuses:
            return False
        self._selected[device_id] = kind
        self._keep_choice(device_id, kind)
        self.changed.emit()
        if kind == "static" and self._ours(device_id) and self._by_station(self._addresses.get(device_id, {})):
            # Our firmware keeps «Адреса станції» fresh only while it is chosen (_pushed): looked at again now.
            self._public_at = -1e9
            self._watch_addresses()
        if self._ours(device_id) and kind in ("local", "static", "cloud", "starlink"):
            self._urgent.add(device_id)
        if kind == "cloud" and self._wg(device_id):
            self._probe(device_id, kind, force=True)
            self._auto_setup(device_id)
        elif kind == "cloud":
            self._join_camera_network(device_id)
            self.refresh()
        elif kind == "static":
            self._update_push_statuses()
            self._auto_setup(device_id)
        else:
            self._probe(device_id, kind, force=True)
            self._auto_setup(device_id)
        return True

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

    @Slot(str, result=str)
    def zerotierNetworkFor(self, device_id):
        return self._addresses.get(device_id, {}).get("ztNetwork", "")

    @Slot(str, result=str)
    def zerotierNodeFor(self, device_id):
        return self._addresses.get(device_id, {}).get("ztNode", "")

    @Slot(str, str, str, result=bool)
    def setZeroTier(self, device_id, network_id, node_id):
        """Camera's ZeroTier network and node IDs entered by a person; both empty removes them."""
        return self._set_zerotier(device_id, network_id, node_id, "manual")

    def _set_zerotier(self, device_id, network_id, node_id, source):
        addresses = self._addresses.setdefault(device_id, {})
        if (
            addresses.get("ztNetwork") != str(network_id).strip().lower()
            or addresses.get("ztNode") != str(node_id).strip().lower()
        ):
            addresses["ztSource"] = source
        if not str(network_id).strip() and not str(node_id).strip():
            addresses.pop("ztNetwork", None)
            addresses.pop("ztNode", None)
            addresses.pop("ztSource", None)
        else:
            try:
                network, node = zt.validate_network_id(network_id), zt.validate_node_id(node_id)
            except ValueError:
                return False
            addresses.update(ztNetwork=network, ztNode=node)
        if not addresses:
            self._addresses.pop(device_id, None)
        self._store.save(self._addresses)
        if self._selected.get(device_id) == "cloud" and "ztNetwork" not in addresses:
            self._selected.pop(device_id)
            self._keep_choice(device_id, None)
        self._rebuild()
        self.refresh()
        return True

    # --- the group's shared camera addresses -------------------------------------------
    LINK_KEYS = ("ztNetwork", "ztNode", "starlink")

    def links_for(self, device_id):
        addresses = self._addresses.get(device_id, {})
        return {k: addresses[k] for k in self.LINK_KEYS if addresses.get(k)}

    def apply_links(self, device_id, links):
        """Addresses of a group camera as another pilot set them (only valid values are kept)."""
        if not isinstance(links, dict):
            return False
        changed = False
        if links.get("ztNetwork") and links.get("ztNode"):
            current = self._addresses.get(device_id, {})
            if (current.get("ztNetwork"), current.get("ztNode")) != (links["ztNetwork"], links["ztNode"]):
                changed = self._set_zerotier(device_id, links["ztNetwork"], links["ztNode"], "group") or changed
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

    def set_group_zerotier(self, device_id, network_id, node_id):
        return self._set_zerotier(device_id, network_id, node_id, "group")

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
        self._refresh_zerotier()

    # --- used by the video runtime ---------------------------------------------
    def _ours(self, device_id) -> bool:
        """The camera runs our own firmware (Waybeam: video only pushed, no RTSP).

        Remembered: while «Підготовка камери» prepares it again (after «Оновити», a 5-minute check) its «prepared»
        note is gone for a while, and the camera taken for an official one got «Адреса станції» — the PC's public
        address — as its video target (real camera, 2026-12-08: no video after the PC changed network)."""
        device = next((d for d in getattr(self._devices, "items", []) if d.get("id") == device_id), {})
        prepared = (device.get("openipcIdentity") or {}).get("prepared") or {}
        addresses = self._addresses.get(device_id)
        if not prepared:
            return bool((addresses or {}).get("ours"))
        ours = bool(prepared.get("ours"))
        if addresses is not None and bool(addresses.get("ours")) != ours:
            if ours:
                addresses["ours"] = True
            else:
                addresses.pop("ours", None)
            self._store.save(self._addresses)
        return ours

    @Slot(str, result=bool)
    def oursFor(self, device_id):
        return self._ours(device_id)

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
            }
        out["video"] = self._video_text(device_id)
        return out

    def _video_text(self, device_id) -> str:
        """«Відео зараз іде: <type> → <where>» for our firmware (the camera pushes to the chosen type only)."""
        kind = self._selected.get(device_id, "")
        if not kind:
            return "Тип підключення не вибрано: відео не йде"
        address, port = self._video_target(device_id)
        label = self.labelFor(device_id, kind)
        if not address:
            return f"{label}: станція ще не знає, куди слати відео"
        where = f"[{address}]:{port}" if ":" in str(address) else f"{address}:{port}"
        arrives = " ✓" if self._video_arrives(device_id) else " · відео поки не надходить"
        return f"{label} → {where}{arrives}"

    def _wg(self, device_id) -> bool:
        """Our firmware: its «cloud» way is WireGuard (no ZeroTier on our image)."""
        return self._ours(device_id) and self._wireguard is not None

    @Slot(str, result=bool)
    def wireguardFor(self, device_id):
        return self._wg(device_id)

    @Slot(str, str, result=str)
    def labelFor(self, device_id, kind):
        """The connection's name for this camera: «Через WireGuard» for our firmware's «cloud» way."""
        if kind == "cloud" and self._wg(device_id):
            return "Через WireGuard"
        if kind == "starlink" and self._ours(device_id):
            return "IPv6"
        return cp.LABELS.get(kind, "")

    def _pushes(self, device_id) -> bool:
        """The camera's video comes pushed to this PC: «Адреса станції», or our firmware on the LAN / WireGuard."""
        selected = self._selected.get(device_id)
        return selected == "static" or (self._ours(device_id) and selected in (None, "local", "cloud", "starlink"))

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
        if self._relay_factory is not None:
            self.pauseListening()  # the relay takes the push port from the pre-flight listener
            relay = self._relays.pop(device_id, None)
            if relay is not None:
                relay.stop()
            forward = pv.free_loopback_port()
            relay = self._relay_factory(port, forward, codec=addresses.get("pushCodec", "h265")) if forward else None
            if relay is not None and relay.start():
                self._relays[device_id] = relay
                player_port = forward
        path = pv.write_sdp(
            self._sdp_folder, device_id, player_port, addresses.get("pushCodec", "h265"), addresses.get("pushPayload")
        )
        return path.as_uri()

    # --- internals -------------------------------------------------------------
    def _devices_changed(self):
        self._rebuild()

    def _port(self, device_id):
        if self._ours(device_id):
            return OURS_PROBE_PORT  # no RTSP on our firmware: the camera is reachable when its SSH answers
        for stream in getattr(self._devices, "streams", []):
            if stream.get("device_id") == device_id and stream.get("enabled"):
                try:
                    return int(stream.get("port"))
                except (TypeError, ValueError):
                    break
        return cp.DEFAULT_VIDEO_PORT

    def _host(self, device_id, kind):
        if kind == "local":
            device = next((d for d in self._devices.items if d.get("id") == device_id), {})
            return str(device.get("host", "")).strip()
        if kind in cp.ADDRESS_TYPES:
            return self._addresses.get(device_id, {}).get(kind, "")
        if kind == "cloud" and self._wg(device_id):
            return self._wireguard.address_of(device_id)
        if kind == "cloud":
            addresses = self._addresses.get(device_id, {})
            if addresses.get("ztNetwork") and addresses.get("ztNode"):
                return zt.rfc4193_address(addresses["ztNetwork"], addresses["ztNode"])
        return ""

    def _wg_hint(self) -> str:
        state = getattr(self._wireguard, "state", "")
        if state == "joining":
            return "підключаюся до хаба групи"
        if state != "ready":
            return "не налаштовано"
        return "камеру ще не підготовлено"

    def _rebuild(self):
        statuses = {}
        for device in self._devices.homeItems:
            device_id = device.get("id", "")
            old = self._statuses.get(device_id, {})
            entry = {}
            ours = self._ours(device_id)
            if ours:
                self._ensure_push_port(device_id)
            for kind in cp.TYPES:
                if ours and kind == "cloud" and self._wireguard is None:
                    # No ZeroTier in our firmware, only WireGuard.
                    entry[kind] = cp.status_entry("unsupported", None, "не для прошивки Uhiles")
                elif ours and kind == "starlink" and not self._host(device_id, kind):
                    # «IPv6»: shown, not chosen until both sides have a public IPv6 address.
                    entry[kind] = cp.status_entry("unconfigured", None, "у камери немає IPv6")
                elif ours and kind == "starlink" and not self._pc_ipv6():
                    entry[kind] = cp.status_entry("unconfigured", None, "на ПК немає IPv6")
                elif ours and kind == "cloud" and not self._host(device_id, kind):
                    entry[kind] = cp.status_entry("unconfigured", None, "WireGuard: " + self._wg_hint())
                elif kind == "cloud" and self._zerotier is None and not (ours and self._wireguard is not None):
                    entry[kind] = cp.status_entry("unsupported")
                elif not self._host(device_id, kind):
                    entry[kind] = cp.status_entry("unconfigured", None, "вказати мережу" if kind == "cloud" else None)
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
        self._statuses = statuses
        self._selected = {k: v for k, v in self._selected.items() if k in statuses}
        self._update_push_statuses(emit=False)
        self._sync_listeners()
        self.changed.emit()

    def forget(self, device_id):
        """A camera deleted from the archive: its addresses, push port and chosen connection go."""
        self._selected.pop(device_id, None)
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
            self._update_push_statuses()

    def _update_push_statuses(self, emit=True):
        now = self._clock()
        for device_id, statuses in self._statuses.items():
            if "static" not in statuses:
                continue
            if statuses["static"]["state"] == "unconfigured":
                bind = self._bind_status if self._bind_status.get("deviceId") == device_id else {}
                label = "визначаю адресу…" if bind.get("busy") else BIND_LABELS.get(bind.get("state"))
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
            statuses["static"] = (
                cp.status_entry("available", None, "камера надсилає")
                if fresh
                else cp.status_entry("unavailable", None, waiting)
            )
            if fresh:
                self._note_seen(device_id, "")
        if emit:
            self.changed.emit()

    def _video_arrives(self, device_id) -> bool:
        """The camera's pushed video reaches this PC now (the pre-flight listener or the flight's relay)."""
        port = self.pushPortFor(device_id)
        if port and self._clock() - self._push_seen.get(port, -1e9) <= PUSH_FRESH_S:
            return True
        return self._relay_fresh(device_id)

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
        payload = None
        while sock.hasPendingDatagrams():
            packet = bytes(sock.receiveDatagram(2048).data())
            payload = pv.rtp_payload_type(packet) or payload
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
            if d in self._statuses
            and a.get("static")
            and a.get("pushPort")
            and (not self._ours(d) or self._selected.get(d) == "static")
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
            self._publicRead.emit(ip)

        if self._run_async:
            threading.Thread(target=work, name="public-ip", daemon=True).start()
        else:
            work()

    def _apply_public(self, ip):
        self._public_busy = False
        try:
            self._follow_public(ip)
        finally:
            for device_id in [d for d in self._statuses if self._ours(d) and self._selected.get(d) == "static"]:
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
        addresses = self._addresses.get(device_id, {})
        address, port = self._video_target(device_id)
        # In flight the station leaves the camera alone — unless its video is gone anyway: a camera of ours whose
        # video does not arrive is pointed at the way it answers now (the PC moved to another network mid-flight).
        silent = self._ours(device_id) and not self._video_arrives(device_id)
        urgent = device_id in self._force_setup or device_id in self._urgent
        paused = self._listening_paused and not urgent and not silent
        if self._camera_setup is None or not address or not port or paused:
            return
        # Through the station's own networks: the LAN or ZeroTier (the camera in the field).
        host = self.control_host(device_id)
        if not host and device_id in self._force_setup:
            self._force_setup.discard(device_id)
            self._note(
                device_id,
                "failed",
                "IP ПК змінилась, а до камери немає шляху (локальна мережа чи ZeroTier): вона шле на стару адресу",
            )
        if device_id in self._setup_busy or not host:
            return
        self._urgent.discard(device_id)
        self._punch(device_id)
        target = cs_target(address, port)
        if addresses.get("pushConfigured") == target and not silent:
            return
        # Written already and still no video (the camera restarted and forgot it): looked at again once a minute.
        last = self._setup.get(device_id, {})
        if last.get("target") == target and self._clock() - last.get("at", -1e9) < SETUP_RETRY_S:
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
            self._setupDone.emit(device_id, dict(result, target=target))

        if self._run_async:
            threading.Thread(target=work, daemon=True).start()
        else:
            work()

    def _pc_ipv6(self) -> str:
        """This PC's public IPv6 address or '' (read at most once a second)."""
        address, at = self._pc_v6
        if self._clock() - at >= 1.0:
            try:
                address = str(self._pc_ipv6_read() or "")
            except Exception:  # noqa: BLE001 - no IPv6 is an answer, never an error
                address = ""
            self._pc_v6 = (address, self._clock())
        return address

    def _watch_pc_ipv6(self):
        """The PC's IPv6 address changed (another network, a new temporary address): «IPv6» cameras are pointed at
        the new one at once, in flight too (≤10 s, owner 2026-12-08); the type's state follows."""
        users = [d for d in self._statuses if self._ours(d)]
        if not users:
            return
        address = self._pc_ipv6()
        if address == self._pc_v6_seen:
            return
        self._pc_v6_seen = address
        self._urgent.update(d for d in users if self._selected.get(d) == "starlink")
        self._rebuild()
        self.changed.emit()

    def _punch(self, device_id):
        """«IPv6»: a tiny packet from the video port to the camera's address opens the routers' IPv6 firewalls
        (stateful: a reply is let in) for the video the camera pushes back to that port."""
        if self._selected.get(device_id) != "starlink" or not self._ours(device_id):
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

        The official firmware: «Адреса станції» (its RTSP is pulled otherwise). Our firmware (pushed only): the PC's
        public address ONLY when the pilot chose «Адреса станції»; «Через WireGuard» = this station's tunnel address;
        else this PC's address on the LAN toward the camera. Always the type the pilot chose: the station never
        moves to another one by itself (owner, 2026-12-08). Real camera 2026-12-08: after the PC changed network its
        video went to the PC's public address the router never passes."""
        addresses = self._addresses.get(device_id, {})
        if not self._ours(device_id):
            return addresses.get("static"), addresses.get("pushPort")
        port = self._ensure_push_port(device_id)
        if self._selected.get(device_id) == "static":
            # A public address not read again yet after the PC changed network is never written (_apply_public).
            return ("" if self._public_busy else addresses.get("static")), port
        if self._selected.get(device_id) == "cloud":
            return (self._wireguard.own_address() if self._wg(device_id) else ""), port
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
        # Facts kept from the official firmware before the camera was flashed with ours do not count.
        known = bool(facts) and (not self._ours(device_id) or str(facts.get("variant", "")).lower() == "uhyliant")
        if self._listening_paused and (known or not self._ours(device_id)):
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
        if ok and self._ours(device_id) and camera_journal.agent_alive(host):
            # Our camera's agent answers: it has not restarted, what was read stays true (a full SSH login every 5 s
            # was the rest of the load on the owner's camera, 2026-12-08). Read again once a minute.
            every = OURS_INSPECT_EVERY_S
        if self._clock() - at < every - 0.5:
            return
        self._inspect_busy.add(device_id)
        self._inspect_at[device_id] = (self._clock(), False)

        def work():
            try:
                result = self._camera_inspect(host)
            except Exception:
                result = {"state": "failed"}
            self._inspected.emit(device_id, channel, result)

        if self._run_async:
            threading.Thread(target=work, daemon=True).start()
        else:
            work()

    def _apply_inspect(self, device_id, channel, result):
        import camera_inspect as ci

        self._inspect_busy.discard(device_id)
        if self._listening_paused and self._camera_inspect_close is not None:
            self._camera_inspect_close()  # a read while the video plays: the session does not stay open
        if result.get("state") != "read" or device_id not in self._statuses:
            return
        self._inspect_at[device_id] = (self._clock(), True)
        addresses = self._addresses.setdefault(device_id, {})
        old_pins = (addresses.get("facts") or {}).get("ircutPins") or []
        addresses["facts"] = {k: result[k] for k in cp.FACT_KEYS if k in result}
        if not addresses["facts"].get("ircutPins") and old_pins:
            addresses["facts"]["ircutPins"] = old_pins  # our firmware has no majestic to read them from
        fill = getattr(self._devices, "fillIdentity", None)
        if fill is not None:
            fill(device_id, {k: result.get(k) for k in ("platform", "sensor")})
        network, node = ci.valid_zt(result)
        zt_changed = False
        if network and (not addresses.get("ztNetwork") or addresses.get("ztSource") == "camera"):
            zt_changed = (addresses.get("ztNetwork"), addresses.get("ztNode")) != (network, node)
            addresses.update(ztNetwork=network, ztNode=node, ztSource="camera")
        camera_v6 = [a for a in result.get("ipv6") or [] if _ipv6_global(a)]
        if (channel == "cloud" or self._ours(device_id)) and camera_v6 and addresses.get("starlinkSource") != "manual":
            # Seen through ZeroTier the camera is in the field: its public IPv6 comes from Starlink. Our firmware:
            # always its own (the «IPv6» way), read wherever it answers.
            if addresses.get("starlink") != camera_v6[0] or addresses.get("starlinkSource") != "camera":
                addresses.update(starlink=camera_v6[0], starlinkSource="camera")
                zt_changed = True
        push = result.get("push")
        forgot = push is not None and bool(addresses.get("pushConfigured")) and push != addresses["pushConfigured"]
        if forgot:
            # The camera forgot the station's address (power-off, camera_guard) or it was changed: write it again.
            addresses.pop("pushConfigured", None)
            self._setup.pop(device_id, None)
        self._store.save(self._addresses)
        if zt_changed:
            self._rebuild()
            self.refresh()
        else:
            self.changed.emit()
        if forgot:
            self._auto_setup(device_id)

    def _apply_setup(self, device_id, result):
        self._setup_busy.discard(device_id)
        if device_id in self._force_setup:
            self._force_setup.discard(device_id)
            if result.get("state") in ("configured", "already"):
                self._note(device_id, "done", f"о {self._wall()} камеру переналаштовано на нову адресу ПК")
            else:
                self._note(
                    device_id,
                    "failed",
                    "IP ПК змінилась, а камеру не вдалося переналаштувати: вона шле на стару адресу",
                )
        self._setup[device_id] = dict(result, at=self._clock())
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
        ours = port == OURS_PROBE_PORT and self._ours(device_id)
        if ours and camera_journal.agent_alive(host):
            # Our camera's agent answers there (2×/s): alive, its SSH port is left alone (owner's camera, 2026-12-08:
            # a knock every 5 s per connection type was most of the ~90 «Exit before auth» a minute).
            rtt = camera_journal.last_state(host).get("rttMs")
            self._apply_probe(device_id, kind, host, max(1, int(rtt)) if isinstance(rtt, (int, float)) else 1)
            return
        if ours and not force and not self._knocks.needed(host):
            return  # answered a knock less than KNOCK_KEEP_S ago: its status stays
        self._in_flight.add((device_id, kind))

        def work():
            try:
                latency = self._prober(host, port)
            except Exception:
                latency = None
            if ours:
                self._knocks.done(host, latency is not None)
            self._probed.emit(device_id, kind, host, latency)

        if self._run_async:
            threading.Thread(target=work, daemon=True).start()
        else:
            work()

    def _apply_probe(self, device_id, kind, host, latency):
        self._in_flight.discard((device_id, kind))
        if device_id not in self._statuses or self._host(device_id, kind) != host:
            return  # the camera or its address changed while probing
        state = "available" if latency is not None else "unavailable"
        label = None
        if kind == "cloud" and latency is not None and not self._wg(device_id):
            label = zt.path_label(self._zt, self._addresses[device_id]["ztNode"], latency)
        self._statuses[device_id][kind] = cp.status_entry(state, latency, label)
        if state == "available":
            self._note_seen(device_id, host)
        if state == "available" and not self._selected.get(device_id):
            # Nothing chosen yet: the first connection that answers is chosen by itself; the pilot can
            # pick another on the camera's card.
            self._selected[device_id] = kind
        self.changed.emit()
        if state == "available" and (kind in ("local", "cloud") or (kind == "starlink" and self._ours(device_id))):
            # React at once: the camera just became reachable.
            self._auto_inspect(device_id)
            self._auto_setup(device_id)

    # --- ZeroTier ----------------------------------------------------------------
    def _refresh_zerotier(self):
        if self._zerotier is None or self._zt_busy:
            return
        self._zt_busy = True

        def work():
            try:
                snapshot = self._zerotier.snapshot()
            except Exception:
                snapshot = {"service": "stopped", "nodeId": "", "networks": {}, "peers": {}}
            self._ztSnapshot.emit(snapshot)

        if self._run_async:
            threading.Thread(target=work, daemon=True).start()
        else:
            work()

    def _apply_zerotier(self, snapshot):
        self._zt_busy = False
        self._zt = snapshot
        for device_id, statuses in self._statuses.items():
            addresses = self._addresses.get(device_id, {})
            if "cloud" not in statuses or not addresses.get("ztNetwork") or self._wg(device_id):
                continue
            state, label = zt.cloud_status(snapshot, addresses["ztNetwork"], addresses["ztNode"])
            if label == "не в мережі" and self._selected.get(device_id) == "cloud":
                # The PC left the camera's network (ZeroTier reset, the network forgotten): it joins again by
                # itself, at most every 30 s (owner, 2026-12-05, ★4).
                if self._clock() - self._rejoin_at.get(device_id, -1e9) >= REJOIN_EVERY_S:
                    self._rejoin_at[device_id] = self._clock()
                    self._join_camera_network(device_id)
                label = "ПК не в мережі камери: входжу знову"
            if state == "ready":
                self._probe(device_id, "cloud")
            else:
                statuses["cloud"] = cp.status_entry("unavailable", None, label)
        self.changed.emit()

    def _join_camera_network(self, device_id):
        network = self._addresses.get(device_id, {}).get("ztNetwork")
        if self._zerotier is None or not network or network in self._zt.get("networks", {}):
            return
        if self._run_async:
            threading.Thread(target=self._zerotier.join, args=(network,), daemon=True).start()
        else:
            self._zerotier.join(network)
