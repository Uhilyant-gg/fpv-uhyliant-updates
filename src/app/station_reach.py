"""«Адреса станції» works by itself (owner, 2026-12-10, option «А»: «доробити, щоб працювало саме»).

With «Адреса станції» the camera sends its video (and the sound in it) to this PC's public IPv4 address. The station:

1. opens the camera's video port on the router itself: UPnP-IGD first, then PCP, then NAT-PMP (where UPnP is
   missing), for an hour at a time, renewed at half the time; a router that keeps only permanent mappings gets one,
   and every mapping the station made is given back at exit. A port of another device is never taken.
2. tells a network where it cannot work: a shared (grey) address from the provider (the router's own address is
   100.64/10, or not the one the internet sees), two routers one behind the other (the router's address is private),
   a router that refuses or has UPnP off;
3. proves it: on the ground the camera (through its SSH, the station's key) sends one small UDP packet to the
   PC's public address and port, and the station looks whether it came. From the camera in the field (over
   WireGuard) it is the real way; from the home network the router must turn the packet back (NAT loopback, many
   cannot): then it is said so, never as a failure. Video arriving on «Адреса станції» is a proof too.
   From outside too (owner 2026-12-10, «як у сервера групи»): a Cloudflare TURN relay (credentials from uh-meet, as
   wireguard_hub's check) sends the same kind of packet to the public address and port; the listener on the video port
   sees it or not: «відкрито ✓ (перевірено ззовні)» / «закрито». Looked at again every 45 s while closed, 10 min when
   open, at once after a network change. A port forwarded by hand turns green by itself.
4. looks again when this PC changes network (wireguard_hub.networkChanged), every 10 minutes and at each renewal.

What is wrong is said in simple Ukrainian in «Зв’язок» and in the camera's ⚙ «Тип підключення» (greyed with the
reason). The pilot still chooses the type: the station never switches by itself.
"""

from __future__ import annotations

import ipaddress
import re
import secrets
import threading
import time

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot

import nat_pmp
import push_video as pv
from udp_probes import PROBE_PREFIX, PROBES, note_probe  # noqa: F401 - note_probe: connections_runtime's listener

TICK_MS = 5000
CHECK_EVERY_S = 600.0
NO_INTERNET_RETRY_S = 30.0  # without internet the look is cheap (nothing answers) and its return must be seen soon
CHECK_IDLE_S = 1800.0  # no camera has «Адреса станції» chosen: only whether it could work
LEASE_S = 3600
SECOND_STREAM_STEP = 1  # rtp_relay.THERMAL_PORT_STEP: the USB camera's own stream comes to the next port
TEST_LEASE_S = 120
PROOF_OK_EVERY_S = 600.0
PROOF_BAD_EVERY_S = 60.0
PROOF_UNKNOWN_EVERY_S = 300.0
PROOF_WAIT_S = 2.5
CLOSE_WAIT_S = 4.0
OUTSIDE_OK_EVERY_S = 600.0
OUTSIDE_BAD_EVERY_S = 45.0
OUTSIDE_NONE_EVERY_S = 600.0  # no relay to send from (no hub / no TURN key): asked again later

METHODS = {"upnp": "UPnP", "pcp": "PCP", "natpmp": "NAT-PMP"}
# States of this PC's network for «Адреса станції».
WORKS = ("public", "open")
NEVER = ("no-internet", "cgnat", "double-nat", "mismatch")
NO_PORT = ("refused", "conflict", "no-upnp")

# (short words for a chip / the flight bar, the whole reason).
NET_TEXT = {
    "public": ("біла адреса ПК", "ПК має білу адресу {ip}: камера шле відео прямо сюди, роутер не потрібен."),
    "open": (
        "порт відкрито ({method})",
        "Роутер сам відкрив порт {port} ({method}): камера шле відео на {ip}:{port}. Станція тримає порт відкритим і"
        " закриє його при виході.",
    ),
    "cgnat": (
        "сіра адреса провайдера",
        "Сіра адреса від провайдера (Starlink/SIM) — «Адреса станції» не працюватиме, виберіть WireGuard.",
    ),
    "double-nat": (
        "два роутери",
        "Два роутери один за одним: порт відкривається лише на ближньому — «Адреса станції» не"
        " працюватиме. Виберіть WireGuard або переведіть модем провайдера в режим моста.",
    ),
    "mismatch": (
        "сіра адреса або VPN",
        "Роутер має адресу {router}, а інтернет бачить {ip}: сіра адреса провайдера або увімкнено VPN — «Адреса"
        " станції» не працюватиме. Вимкніть VPN або виберіть WireGuard.",
    ),
    "refused": (
        "роутер не відкрив порт",
        "Роутер не дозволяє відкрити порт — увімкніть автоматичне відкриття портів (UPnP) у налаштуваннях роутера або виберіть WireGuard.",
    ),
    "conflict": (
        "порт {port} зайнятий",
        "Роутер уже віддав порт {port} іншому пристрою ({holder}) — звільніть його в налаштуваннях роутера або"
        " виберіть WireGuard.",
    ),
    "no-upnp": (
        "вхід з інтернету вимкнено на роутері",
        "Роутер не дозволяє відкрити порт — увімкніть автоматичне відкриття портів (UPnP) у налаштуваннях роутера або виберіть"
        " WireGuard.",
    ),
    "no-internet": ("немає інтернету", "На ПК немає інтернету — «Адреса станції» не працює."),
}
PROOF_TEXT = {
    "outside": ("відкрито ✓ (перевірено ззовні)", "Перевірено ззовні: пакет з інтернету дійшов на {ip}:{port}."),
    "closed": (
        "закрито",
        "Перевірено ззовні: пакет з інтернету на {ip}:{port} не дійшов. Роутер не пропускає порт або його блокує"
        " брандмауер.",
    ),
    "ok": ("перевірено ✓", "Перевірено: пакет з камери дійшов на {ip}:{port}."),
    "manual": (
        "порт відкрито вручну ✓",
        "Роутер сам порт не відкрив, але його відкрито вручну: пакет з камери дійшов на {ip}:{port}.",
    ),
    "video": ("відео надходить ✓", "Відео з камери надходить на {ip}:{port}."),
    "hairpin": (
        "вдома не перевірити",
        "Порт відкрито, але з домашньої мережі роутер не повертає пакети на свою ж адресу."
        " Вдома виберіть «Локальна»; з SIM/Starlink на дроні «Адреса станції» має працювати.",
    ),
    "blocked": (
        "камера не достукується",
        "Порт відкрито, але камера не достукується: її пакет не дійшов на {ip}:{port}. Роутер не пересилає порт або"
        " його блокує брандмауер — виберіть WireGuard.",
    ),
}


def forward_steps(port, lan, gateway, every_s=OUTSIDE_BAD_EVERY_S) -> list:
    """How to forward a UDP port by hand, step by step (under «▸ Як це зробити»): the same for the group server's
    port (wireguard_hub) and the camera's video port («Адреса станції»)."""
    where = f" ({gateway})" if gateway else ""
    return [
        f"Натисніть «Відкрити налаштування роутера»{where} і увійдіть: логін і пароль зазвичай на наклейці роутера.",
        "Знайдіть розділ «Переадресація портів» (Port Forwarding, Virtual Server або NAT).",
        f"Додайте правило: протокол UDP, порт {port} (зовнішній і внутрішній), адреса ПК {lan or 'цього ПК'}.",
        "Збережіть. Або просто увімкніть там UPnP — тоді станція відкриє порт сама.",
        f"Станція перевіряє сама кожні {int(every_s)} с: коли порт відкриється, тут стане зелено.",
    ]


def run_outside(outside, address, port, wait_s=PROOF_WAIT_S, probes=PROBES, sleep=time.sleep) -> str:
    """The check from outside: 'ok' (the relay's packet arrived) / 'lost' / 'unknown' (no relay to send from)."""
    nonce = secrets.token_hex(6)
    probes.expect(nonce)
    try:
        try:
            sent = outside(address, port, PROBE_PREFIX + nonce.encode())
        except Exception:  # noqa: BLE001 - the relay could not be reached
            sent = None
        if not sent:
            return "unknown"
        end = time.monotonic() + wait_s
        while time.monotonic() < end:
            if probes.arrived(nonce):
                return "ok"
            sleep(0.05)
        return "ok" if probes.arrived(nonce) else "lost"
    finally:
        probes.forget(nonce)


def default_gateway() -> str:
    """This PC's router (Windows: the best route's next hop), or "" when unknown."""
    try:
        from wireguard_hub import _gateway

        return _gateway().split("/")[0]
    except Exception:  # noqa: BLE001 - no gateway known: no NAT-PMP/PCP
        return ""


# --- the router ----------------------------------------------------------------------------------------------------
class PortOpener:
    """UPnP-IGD, then PCP, then NAT-PMP: whichever the router speaks."""

    def __init__(self, upnp, lan: str, gateway: str = "", natpmp=None, pcp=None, tag: str = "", spare: int = 0):
        """``tag`` (the tunnel's port only): this station's own name in the router's list, so another station's
        mapping of the same port is known to be another PC's; ``spare``: how many next ports are asked for then."""
        self.upnp = upnp
        self.lan = lan
        self.tag = re.sub(r"[^0-9a-f]", "", str(tag))[:10]
        self.spare = max(0, int(spare))
        self.natpmp = natpmp if natpmp is not None else (nat_pmp.NatPmp(gateway) if gateway else None)
        self.pcp = pcp if pcp is not None else (nat_pmp.Pcp(gateway, lan) if gateway and lan else None)
        self._pmp_answered: bool | None = None

    def router_ip(self) -> str:
        """The router's own internet address (UPnP, else NAT-PMP), "" when the router does not tell."""
        ip = self.upnp.external_ip()
        if not ip and self.natpmp is not None:
            ip = self.natpmp.external_ip()
            self._pmp_answered = bool(ip) or self._pmp_answered
        return ip

    def open(self, port: int, lease: int) -> dict:
        """{ok, method, lease, externalPort, answered, code, holder}."""
        answered, code, holder = False, 0, ""
        if self.upnp.found():
            # Two stations behind one router both want this port outside: the second asks for the next one (to its
            # own same port inside) and tells the cloud the port it really got.
            for outside in range(int(port), int(port) + 1 + (self.spare if self.tag else 0)):
                if self.tag:
                    result = self.upnp.add(
                        outside, self.lan, lease, f"{pv.OWN_DESCRIPTION} wg {self.tag}", internal=port, only_mine=True
                    )
                else:
                    result = self.upnp.add(outside, self.lan, lease)
                if result.get("ok"):
                    return {"ok": True, "method": "upnp", "lease": result["lease"], "externalPort": outside}
                if outside == int(port):
                    answered, code, holder = (
                        bool(result.get("answered")),
                        result.get("code", 0),
                        result.get("holder", ""),
                    )
                if not result.get("holder"):
                    break  # refused for another reason: the next port would be refused too
        lifetime = lease or LEASE_S
        try_natpmp = self.natpmp is not None
        if self.pcp is not None:
            result = self.pcp.map_udp(port, lifetime)
            if result.get("ok"):
                return {
                    "ok": True,
                    "method": "pcp",
                    "lease": result.get("lifetime", lifetime),
                    "externalPort": result.get("externalPort") or int(port),
                }
            if not result.get("answered"):
                try_natpmp = try_natpmp and self._pmp_answered is True  # the same router port: silent for both
            elif result.get("code") != nat_pmp.PCP_UNSUPP_VERSION:
                answered, code = True, code or result.get("code", 0)
                try_natpmp = False
        if try_natpmp:
            result = self.natpmp.map_udp(port, lifetime)
            if result.get("ok"):
                return {
                    "ok": True,
                    "method": "natpmp",
                    "lease": result.get("lifetime", lifetime),
                    "externalPort": result.get("externalPort") or int(port),
                }
            if result.get("answered"):
                answered, code = True, code or result.get("code", 0)
        return {"ok": False, "method": "", "answered": answered, "code": code, "holder": holder}

    def close(self, port: int, method: str, outside: int = 0) -> bool:
        """``outside``: the router's port when it is not the same as this PC's (UPnP removes by that one)."""
        try:
            if method == "upnp":
                return self.upnp.remove(int(outside or port))
            if method == "pcp" and self.pcp is not None:
                return self.pcp.unmap(port)
            if method == "natpmp" and self.natpmp is not None:
                return self.natpmp.unmap(port)
        except OSError:
            return False
        return False


def default_opener(lan: str):
    return PortOpener(pv.Upnp(), lan, default_gateway())


def router_state(router: str, seen: str) -> str:
    """'' when the router's address is this network's public one (or unknown), else why it is not."""
    if not router:
        return ""
    try:
        address = ipaddress.IPv4Address(router)
    except ValueError:
        return ""
    if address in pv.CGNAT:
        return "cgnat"
    if address.is_private:
        return "double-nat"
    if not pv.is_public_ipv4(router):
        return "cgnat"
    return "mismatch" if router != seen else ""


def assess(ports, opener, public_ip, lan: str, test_port: int, clock=time.monotonic, lease=LEASE_S) -> dict:
    """This PC's network for «Адреса станції»: {state, publicIp, routerIp, lanIp, method, code, holder, maps, at}.

    The ``ports`` wanted (cameras with «Адреса станції» chosen) are opened and kept; with none, ``test_port`` is
    opened for a short time and given back at once: only to learn whether the router lets the station do it."""
    seen = ""
    try:
        seen = public_ip() or ""
    except Exception:  # noqa: BLE001 - no answer = no internet
        seen = ""
    net = {"publicIp": seen, "routerIp": "", "lanIp": lan, "method": "", "code": 0, "holder": "", "maps": {}}
    net["at"] = clock()
    if not seen:
        return {**net, "state": "no-internet"}
    if lan and lan == seen:
        return {**net, "state": "public"}
    router = opener.router_ip() if opener is not None else ""
    net["routerIp"] = router
    blocked = router_state(router, seen)
    if blocked:
        return {**net, "state": blocked}
    if opener is None or not lan:
        return {**net, "state": "no-upnp"}
    wanted = sorted({int(p) for p in ports if p})
    first = None
    for port in wanted or [int(test_port)]:
        result = opener.open(port, lease if wanted else TEST_LEASE_S)
        first = first or result
        if result.get("ok"):
            if wanted:
                net["maps"][port] = {**result, "at": clock(), "lan": lan}
            else:
                opener.close(port, result["method"])
            first = result if not first.get("ok") else first
    if first and first.get("ok"):
        return {**net, "state": "open", "method": first["method"]}
    state = "no-upnp"
    if first and first.get("answered"):
        state = "conflict" if first.get("code") == pv.CONFLICT else "refused"
    return {**net, "state": state, "code": (first or {}).get("code", 0), "holder": (first or {}).get("holder", "")}


def run_proof(send, host, address, port, wait_s=PROOF_WAIT_S, probes=PROBES, sleep=time.sleep) -> str:
    """'ok' (arrived) / 'lost' (sent, not arrived) / 'unknown' (the camera could not send)."""
    nonce = secrets.token_hex(6)
    probes.expect(nonce)
    try:
        try:
            sent = send(host, address, port, nonce)
        except Exception:  # noqa: BLE001 - the camera could not be asked
            sent = False
        if not sent:
            return "unknown"
        end = time.monotonic() + wait_s
        while time.monotonic() < end:
            if probes.arrived(nonce):
                return "ok"
            sleep(0.05)
        return "ok" if probes.arrived(nonce) else "lost"
    finally:
        probes.forget(nonce)


def _fmt(text: str, **values) -> str:
    return text.format(**{k: (v if v not in (None, "") else "—") for k, v in values.items()})


class StationReach(QObject):
    changed = Signal()
    _assessed = Signal(object)
    _proved = Signal(str, object)
    _outside_done = Signal(int, object)

    def __init__(
        self,
        connections,
        devices,
        send_probe=None,
        make_opener=default_opener,
        public_ip=pv.public_ip_https,
        lan_ip=pv.lan_address,
        clock=time.monotonic,
        run_async=True,
        timer=True,
        outside=None,
        gateway=default_gateway,
    ):
        super().__init__()
        # The check from outside (wireguard_hub.send_from_outside): data to the public ip:port from a TURN relay.
        self._outside_fn = outside
        self._gateway_fn = gateway
        self._outside: dict[int, dict] = {}  # external port -> {state: ok|lost|unknown, at, ip}
        self._outside_busy = False
        self._outside_asked: set[str] = (
            set()
        )  # the camera ⚙ «Перевірити порт ззовні»: these cameras' ports looked at now
        self._connections = connections
        self._devices = devices
        self._send = send_probe
        self._make_opener = make_opener
        self._public_ip = public_ip
        self._lan_ip = lan_ip
        self._clock = clock
        self._run_async = run_async
        self._router_lock = threading.Lock()
        self._net: dict = {}
        self._opener = None
        self._maps: dict[int, dict] = {}  # every port the station opened on the router (closed at exit)
        self._assessed_ports: frozenset = frozenset()
        self._busy = False
        self._dirty = True
        self._flying = False
        self._proof: dict[str, dict] = {}
        self._proof_busy = False
        self._revision = 0
        self._closed = False
        self._assessed.connect(self._apply)
        self._proved.connect(self._apply_proof)
        self._outside_done.connect(self._apply_outside)
        self._timer = QTimer(self)
        self._timer.setInterval(TICK_MS)
        self._timer.timeout.connect(self.tick)
        if timer:
            self._timer.start()
            QTimer.singleShot(1500, self.tick)

    # --- for QML -----------------------------------------------------------------------------------------------
    @Property(int, notify=changed)
    def revision(self):
        return self._revision

    @Property("QVariantMap", notify=changed)
    def network(self):
        net = {k: v for k, v in self._net.items() if k not in ("maps", "opener")}
        if net:
            short, text = self._net_words(self._net.get("state", ""), next(iter(self._maps), 0))
            net.update(short=short, text=text)
        return net

    @Slot(str, result="QVariantMap")
    def verdictFor(self, device_id):
        return self.verdict(device_id)

    @Slot(bool)
    def setFlying(self, flying):
        self._flying = bool(flying)

    @Slot()
    def networkChanged(self):
        """This PC moved to another network: the old router's mappings are not ours to keep (that router is gone);
        everything is looked at again now."""
        self._dirty = True
        self._maps = {}
        self._proof = {}
        self._outside = {}
        self.tick()

    @Slot()
    def recheck(self):
        """Look at the router again now (link_autofix: the video on «Адреса станції» is lost), keeping the ports
        already opened: the same as the 10-minute look, only sooner."""
        self._dirty = True
        self.tick()

    @Slot(str)
    def checkOutside(self, device_id):
        """The camera ⚙ «Перевірити порт ззовні»: the router looked at again and this camera's port checked from the
        internet now (the same outside probe as every few minutes), whichever way its video goes."""
        if not device_id:
            return
        port = self._port(device_id)
        if port:
            self._outside.pop(self.external_port(port), None)
        self._outside_asked.add(str(device_id))
        self._dirty = True
        self.tick()
        self._emit()

    @Slot(str, result=bool)
    def outsideChecking(self, device_id):
        """«Перевірити порт ззовні» was pressed and its answer has not come yet."""
        return str(device_id) in self._outside_asked

    # --- used by connections_runtime -----------------------------------------------------------------------------
    def external_port(self, port: int) -> int:
        """The router's port the camera sends to (PCP/NAT-PMP may give another one than asked)."""
        mapped = self._maps.get(int(port or 0))
        return int(mapped.get("externalPort") or port) if mapped else int(port or 0)

    def bind(self, port: int) -> dict:
        """«Визначити адресу» for one camera (connections_runtime's binder, in its worker thread): the network is
        checked and ``port`` opened and kept. The old bind_this_network answer: ready / manual / grey / no-internet."""
        ports = self._ports() | {int(port), int(port) + SECOND_STREAM_STEP}
        net = self._assess(ports)
        self._assessed.emit(net)
        state = net.get("state", "")
        legacy = (
            "ready"
            if state in WORKS
            else ("manual" if state in NO_PORT else ("no-internet" if state == "no-internet" else "grey"))
        )
        return {
            "state": legacy,
            "publicIp": net.get("publicIp", ""),
            "routerIp": net.get("routerIp", ""),
            "lanIp": net.get("lanIp", ""),
            "port": int(port),
            "forwarded": int(port) in net.get("maps", {}),
            "message": self._net_words(state, port)[1],
        }

    def verdict(self, device_id) -> dict:
        """{level: ok|warn|bad|checking, blocked, short, text, detail, publicIp, port, method}."""
        port = self._port(device_id)
        net = self._net
        state = net.get("state", "")
        ip = net.get("publicIp", "")
        external = self.external_port(port)
        out = {"publicIp": ip, "port": external, "method": net.get("method", ""), "state": state}
        if not net:
            return {
                **out,
                "level": "checking",
                "blocked": False,
                "short": "перевіряю мережу…",
                "text": "",
                "detail": "",
            }
        short, text = self._net_words(state, port)
        out["detail"] = self._detail(port)
        out["gateway"] = net.get("gateway", "")
        outside = self._outside.get(external, {}) if ip and self._outside.get(external, {}).get("ip") == ip else {}
        out["outside"] = outside.get("state", "")
        if outside.get("state") == "ok" and state != "no-internet":  # proven from the internet: forwarded by hand too
            words = PROOF_TEXT["outside"]
            return {
                **out,
                "level": "ok",
                "blocked": False,
                "short": words[0],
                "text": _fmt(words[1], ip=ip, port=external),
            }
        steps = forward_steps(external, net.get("lanIp", ""), net.get("gateway", "")) if state not in NEVER else []
        opened = state == "public" or int(port or 0) in self._maps
        if outside.get("state") == "lost" and opened and not self._video_arrives(device_id):
            words = PROOF_TEXT["closed"]
            return {
                **out,
                "level": "bad",
                "blocked": False,  # said, never switched: the pilot chooses (owner 2026-12-10)
                "short": words[0],
                "text": _fmt(words[1], ip=ip, port=external),
                "steps": steps,
            }
        proof = self._proof.get(device_id, {})
        proved = proof.get("state")
        if self._video_arrives(device_id):
            proved = "video"
        if proved in ("ok", "video") and state not in ("no-internet",):
            key = "manual" if state in NO_PORT + ("double-nat",) and proved == "ok" else proved
            words = PROOF_TEXT[key]
            return {
                **out,
                "level": "ok",
                "blocked": False,
                "short": words[0],
                "text": _fmt(words[1], ip=ip, port=external),
            }
        if state in NEVER or state in NO_PORT:
            return {**out, "level": "bad", "blocked": True, "short": short, "text": text, "steps": steps}
        if proved == "lost" and proof.get("where") == "outside":
            words = PROOF_TEXT["blocked"]
            return {
                **out,
                "level": "bad",
                "blocked": True,
                "short": words[0],
                "text": _fmt(words[1], ip=ip, port=external),
                "steps": steps,
            }
        if proved == "lost":
            words = PROOF_TEXT["hairpin"]
            return {**out, "level": "warn", "blocked": False, "short": words[0], "text": words[1]}
        return {**out, "level": "ok", "blocked": False, "short": short, "text": text}

    # --- the work ----------------------------------------------------------------------------------------------
    def _net_words(self, state, port):
        net = self._net
        short, text = NET_TEXT.get(state, ("", ""))
        values = {
            "ip": net.get("publicIp", ""),
            "router": net.get("routerIp", ""),
            "port": self.external_port(port) if port else "",
            "method": METHODS.get(net.get("method", ""), ""),
            "holder": net.get("holder", ""),
        }
        return _fmt(short, **values), _fmt(text, **values)

    def _detail(self, port) -> str:
        mapped = self._maps.get(int(port or 0))
        if not mapped:
            return ""
        method = METHODS.get(mapped.get("method", ""), "")
        lease = int(mapped.get("lease") or 0)
        every = min(CHECK_EVERY_S, lease / 2) if lease else CHECK_EVERY_S
        when = f"оновлюю кожні {max(1, round(every / 60))} хв" + (
            "" if lease else " (роутер дає лише постійний — закрию при виході)"
        )
        return f"порт {mapped.get('externalPort', port)} відкрито ({method}) · {when}"

    def _port(self, device_id) -> int:
        try:
            return int(self._connections.pushPortFor(device_id) or 0)
        except Exception:  # noqa: BLE001
            return 0

    def _video_arrives(self, device_id) -> bool:
        selected = (getattr(self._connections, "selected", {}) or {}).get(device_id)
        if selected != "static":
            return False
        arrives = getattr(self._connections, "video_arrives", None)
        return bool(arrives and arrives(device_id))

    def _wanted(self) -> dict:
        ports = getattr(self._connections, "static_ports", None)
        return dict(ports()) if ports else {}

    def _ports(self) -> set:
        """Every port to keep open: each camera's video port and the next one (its USB camera's own stream)."""
        video = {int(p) for p in self._wanted().values() if p}
        return video | {p + SECOND_STREAM_STEP for p in video}

    def _assess(self, ports) -> dict:
        with self._router_lock:
            if self._closed:
                return dict(self._net)
            try:
                lan = self._lan_ip() or ""
            except Exception:  # noqa: BLE001
                lan = ""
            opener = None
            try:
                opener = self._make_opener(lan) if lan else None
            except Exception:  # noqa: BLE001
                opener = None
            test = next(iter(sorted(ports)), 0) or pv.BASE_PORT
            try:
                net = assess(ports, opener, self._public_ip, lan, test, clock=self._clock)
            except Exception:  # noqa: BLE001 - a broken router answer is «no UPnP», never a crash
                net = {"state": "no-upnp", "publicIp": "", "lanIp": lan, "maps": {}, "at": self._clock()}
            try:
                net["gateway"] = self._gateway_fn() or ""
            except Exception:  # noqa: BLE001 - no router known: no «Відкрити налаштування роутера»
                net["gateway"] = ""
            net["opener"] = opener
            net["ports"] = frozenset(ports)
            return net

    def _due(self) -> bool:
        if not self._net or self._dirty:
            return True
        age = self._clock() - self._net.get("at", -1e9)
        renew = [int(m.get("lease") or 0) / 2 for m in self._maps.values() if m.get("lease")]
        wanted = frozenset(self._ports())
        if age >= min([CHECK_EVERY_S if wanted else CHECK_IDLE_S] + renew):
            return True
        if self._net.get("state") == "no-internet" and age >= NO_INTERNET_RETRY_S:
            return True  # «no internet» at the start was remembered for 10-30 min after it came back (audit 2.1.48, S9)
        return wanted != self._assessed_ports and self._net.get("state") not in NEVER

    @Slot()
    def tick(self):
        if self._closed:
            return
        if not (getattr(self._connections, "statuses", None) or {}):
            return  # no camera on the home screen: nothing to look at
        if not self._busy and self._due():
            self._busy = True
            self._dirty = False
            ports = self._ports()

            def work():
                self._assessed.emit(self._assess(ports))

            self._start(work, "station-reach")
        self._prove_next()
        self._outside_next()

    def _start(self, work, name):
        if self._run_async:
            threading.Thread(target=work, name=name, daemon=True).start()
        else:
            work()

    def _apply(self, net):
        net = dict(net or {})
        if not net:
            self._busy = False
            return
        self._busy = False
        before = self._net.get("publicIp")
        self._opener = net.pop("opener", None) or self._opener
        self._assessed_ports = net.pop("ports", frozenset())
        for port, mapped in (net.get("maps") or {}).items():
            self._maps[int(port)] = {**mapped, "opener": self._opener}
        self._net = net
        if before and before != net.get("publicIp"):
            self._proof = {}
            self._outside = {}
        ip = net.get("publicIp", "")
        adopt = getattr(self._connections, "adopt_public", None)
        if ip and adopt is not None:
            adopt(ip, net.get("lanIp", ""))
        self._emit()

    def _emit(self):
        self._revision += 1
        self.changed.emit()
        refresh = getattr(self._connections, "reach_changed", None)
        if refresh is not None:
            refresh()

    # --- the camera's test packet ------------------------------------------------------------------------------
    def _prove_next(self):
        if self._send is None or self._flying or self._proof_busy or not self._net:
            return
        net = self._net
        ip = net.get("publicIp", "")
        if not ip or net.get("state") in NEVER:
            return
        selected = getattr(self._connections, "selected", {}) or {}
        active = getattr(self._devices, "activeId", "") or ""
        candidates = [d for d, kind in selected.items() if kind == "static"] + ([active] if active else [])
        for device_id in dict.fromkeys(candidates):
            proof = self._proof.get(device_id, {})
            every = {"ok": PROOF_OK_EVERY_S, "lost": PROOF_BAD_EVERY_S}.get(proof.get("state"), PROOF_UNKNOWN_EVERY_S)
            if proof and self._clock() - proof.get("at", -1e9) < every:
                continue
            held = getattr(self._connections, "push_port_held", None)
            if held is not None and not held(device_id):
                continue  # nobody listens on the video port: the packet could not be seen
            alone = getattr(self._connections, "leave_alone", None)
            if alone is not None and alone(device_id):
                continue  # another station flies it, or it is not known yet
            host = self._connections.control_host(device_id)
            port = self._port(device_id)
            if not host or not port:
                continue
            statuses = (getattr(self._connections, "statuses", {}) or {}).get(device_id, {})
            where = "lan" if statuses.get("local", {}).get("state") == "available" else "outside"
            external = self.external_port(port)
            self._proof_busy = True

            def work(device_id=device_id, host=host, external=external, where=where):
                result = run_proof(self._send, host, ip, external, wait_s=PROOF_WAIT_S)
                self._proved.emit(device_id, {"state": result, "where": where, "ip": ip, "port": external})

            self._start(work, "station-reach-proof")
            return

    # --- the check from outside --------------------------------------------------------------------------------
    def _outside_next(self):
        """One video port at a time: a packet from a TURN relay to the public ip:port, seen by whoever holds the port
        (the pre-flight listener or the flight's relay). Only a port somebody listens on: else it could not be seen."""
        if self._outside_fn is None or self._outside_busy or not self._net:
            return
        net = self._net
        ip = net.get("publicIp", "")
        if not ip or net.get("state") in NEVER:
            if self._outside_asked:  # no public address to check: the verdict already says why
                self._outside_asked.clear()
                self._emit()
            return
        selected = getattr(self._connections, "selected", {}) or {}
        held = getattr(self._connections, "push_port_held", None)
        candidates = list(self._outside_asked) + [d for d, kind in selected.items() if kind == "static"]
        active = getattr(self._devices, "activeId", "") or ""
        if active and net.get("state") in NO_PORT:  # the router refuses: only a port forwarded by hand can work
            candidates.append(active)
        for device_id in dict.fromkeys(candidates):
            asked = device_id in self._outside_asked
            self._outside_asked.discard(device_id)  # answered below, or it cannot be (nobody listens on its port)
            if held is not None and not held(device_id):
                if asked:
                    self._emit()
                continue
            port = self._port(device_id)
            if not port:
                continue
            external = self.external_port(port)
            last = self._outside.get(external, {})
            every = {"ok": OUTSIDE_OK_EVERY_S, "lost": OUTSIDE_BAD_EVERY_S}.get(last.get("state"), OUTSIDE_NONE_EVERY_S)
            if last and last.get("ip") == ip and self._clock() - last.get("at", -1e9) < every:
                continue
            self._outside_busy = True

            def work(external=external):
                result = run_outside(self._outside_fn, ip, external)
                self._outside_done.emit(external, {"state": result, "ip": ip})

            self._start(work, "station-reach-outside")
            return

    def _apply_outside(self, port, result):
        self._outside_busy = False
        result = dict(result or {})
        if result.get("ip") != self._net.get("publicIp"):
            return  # this PC moved meanwhile: the answer is about the old address
        before = self._outside.get(int(port), {}).get("state")
        self._outside[int(port)] = {**result, "at": self._clock()}
        if before != result.get("state"):
            self._emit()

    def _apply_proof(self, device_id, result):
        self._proof_busy = False
        result = dict(result or {})
        if result.get("ip") != self._net.get("publicIp"):
            return  # the PC moved meanwhile: looked at again
        if result.get("state") == "unknown" and self._proof.get(device_id, {}).get("state") in ("ok", "lost"):
            result["state"] = self._proof[device_id]["state"]  # a camera that could not send now changes nothing
        result["at"] = self._clock()
        old = self._proof.get(device_id, {}).get("state")
        self._proof[device_id] = result
        if old != result.get("state"):
            self._emit()

    # --- at exit -------------------------------------------------------------------------------------------------
    def close_all(self) -> int:
        """Every port the station opened on the router is given back; the number closed."""
        closed = 0
        with self._router_lock:
            self._closed = True
            for port, mapped in list(self._maps.items()):
                opener = mapped.get("opener") or self._opener
                if opener is not None and opener.close(port, mapped.get("method", "")):
                    closed += 1
            self._maps = {}
        return closed

    @Slot()
    def shutdown(self, wait_s=CLOSE_WAIT_S):
        """Returns the thread that gives the router's ports back (None: there are none), waited for wait_s at most."""
        self._timer.stop()
        if not self._maps:
            self._closed = True
            return None
        worker = threading.Thread(target=self.close_all, name="station-reach-close", daemon=True)
        worker.start()
        worker.join(wait_s)
        return worker
