"""«Адреса станції» by itself (station_reach, owner 2026-12-10 «А»): the router's port (UPnP / PCP / NAT-PMP) opened,
renewed and given back, a grey / double-NAT network named, the camera's test packet, the words for the pilot."""

import http.server
import re
import socket
import struct
import threading

import pytest

import connection_profiles as cp
import nat_pmp
import push_video as pv
import station_reach as sr
import udp_probes
from connections_runtime import ConnectionsRuntime

DESCRIPTION = b"""<?xml version="1.0"?><root xmlns="urn:schemas-upnp-org:device-1-0"><device><deviceList><device>
<serviceList><service><serviceType>urn:schemas-upnp-org:service:WANIPConnection:1</serviceType>
<controlURL>/ctl/IPConn</controlURL></service></serviceList></device></deviceList></device></root>"""


def fault(code):
    return (
        b'<?xml version="1.0"?><s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/"><s:Body><s:Fault>'
        b"<faultcode>s:Client</faultcode><faultstring>UPnPError</faultstring><detail><UPnPError"
        b' xmlns="urn:schemas-upnp-org:control-1-0"><errorCode>' + str(code).encode() + b"</errorCode>"
        b"<errorDescription>x</errorDescription></UPnPError></detail></s:Fault></s:Body></s:Envelope>"
    )


class FakeIgd:
    """A UPnP-IGD router's control point: GetExternalIPAddress, Get/Add/DeletePortMapping (UDP only)."""

    def __init__(self, external="93.170.12.5", refuse=0, only_permanent=False):
        self.external = external
        self.refuse = refuse  # an AddPortMapping error code (606 not authorised, 501 action failed)
        self.only_permanent = only_permanent
        self.mappings = {}  # port: {client, description, lease}
        self.actions = []

    def soap(self, action, body):
        self.actions.append(action)

        def arg(name):
            match = re.search(rb"<New" + name.encode() + rb">([^<]*)</New", body)
            return match.group(1).decode() if match else ""

        if action == "GetExternalIPAddress":
            return 200, b"<NewExternalIPAddress>" + self.external.encode() + b"</NewExternalIPAddress>"
        port = int(arg("ExternalPort") or 0)
        if action == "GetSpecificPortMappingEntry":
            held = self.mappings.get(port)
            if not held:
                return 500, fault(714)
            return 200, (
                f"<NewInternalClient>{held['client']}</NewInternalClient>"
                f"<NewPortMappingDescription>{held['description']}</NewPortMappingDescription>"
                f"<NewLeaseDuration>{held['lease']}</NewLeaseDuration>"
            ).encode()
        if action == "DeletePortMapping":
            return (200, b"<ok/>") if self.mappings.pop(port, None) else (500, fault(714))
        if action == "AddPortMapping":
            if self.refuse:
                return 500, fault(self.refuse)
            lease = int(arg("LeaseDuration") or 0)
            if self.only_permanent and lease:
                return 500, fault(725)
            held = self.mappings.get(port)
            if held and held["client"] != arg("InternalClient"):
                return 500, fault(718)
            self.inside = getattr(self, "inside", {})
            self.inside[port] = int(arg("InternalPort") or 0)
            self.mappings[port] = {
                "client": arg("InternalClient"),
                "description": arg("PortMappingDescription"),
                "lease": lease,
            }
            return 200, b"<ok/>"
        return 500, fault(401)

    def http(self, url, body=None, headers=None):
        """The client's ``http`` hook (no sockets): a fault is raised as the real _fetch raises it."""
        if body is None:
            return DESCRIPTION
        action = headers["SOAPAction"].split("#")[1].strip('"')
        status, reply = self.soap(action, body)
        if status != 200:
            raise pv.UpnpFault(pv.fault_code(reply))
        return reply

    def client(self):
        return pv.Upnp(discover=lambda: ["http://192.168.1.1:5000/rootDesc.xml"], http=self.http)


class FakePmp:
    """A router answering PCP (version 2) and/or NAT-PMP (version 0) on 5351, as packets."""

    def __init__(self, pcp=True, natpmp=True, external="93.170.12.5", refuse=0, assign=None):
        self.pcp, self.natpmp = pcp, natpmp
        self.external = external
        self.refuse = refuse
        self.assign = assign  # the external port the router gives (None: the one asked)
        self.maps = {}
        self.asked = []

    def exchange(self, gateway, payload, port=nat_pmp.PORT, waits=None):
        version = payload[0]
        self.asked.append(version)
        if version == 2:
            if not self.pcp:
                return struct.pack("!BBHI", 0, 128 + payload[1], 1, 0) if self.natpmp else None
            lifetime = struct.unpack_from("!I", payload, 4)[0]
            nonce = payload[24:36]
            internal = struct.unpack_from("!H", payload, 40)[0]
            result = self.refuse or 0
            external = self.assign or internal
            if not result:
                if lifetime:
                    self.maps[internal] = lifetime
                else:
                    self.maps.pop(internal, None)
            head = struct.pack("!BBBBII", 2, 0x81, 0, result, lifetime, 7) + bytes(12)
            ext_ip = socket.inet_aton(self.external)
            body = nonce + struct.pack("!B3xHH", 17, internal, external) + bytes(10) + b"\xff\xff" + ext_ip
            return head + body
        if not self.natpmp:
            return None
        if payload[1] == 0:
            return struct.pack("!BBHI", 0, 128, 0, 7) + socket.inet_aton(self.external)
        _, _, _, internal, _, lifetime = struct.unpack("!BBHHHI", payload)
        result = self.refuse or 0
        if not result:
            if lifetime:
                self.maps[internal] = lifetime
            else:
                self.maps.pop(internal, None)
        return struct.pack("!BBHIHHI", 0, 129, result, 7, internal, self.assign or internal, lifetime)


class NoUpnp:
    def found(self):
        return False

    def external_ip(self):
        return ""

    def remove(self, port):
        return False


def opener(igd=None, pmp=None, lan="192.168.1.20"):
    upnp = igd.client() if igd is not None else NoUpnp()
    if pmp is None:
        return sr.PortOpener(upnp, lan)
    return sr.PortOpener(
        upnp, lan, natpmp=nat_pmp.NatPmp("192.168.1.1", pmp.exchange), pcp=nat_pmp.Pcp("192.168.1.1", lan, pmp.exchange)
    )


def check(ports, op, seen="93.170.12.5", lan="192.168.1.20"):
    return sr.assess(ports, op, lambda: seen, lan, 5600)


# --- the network ------------------------------------------------------------------------------------------------
def test_upnp_opens_the_wanted_port_for_an_hour_and_keeps_it():
    igd = FakeIgd()
    net = check([5600], opener(igd))
    assert net["state"] == "open" and net["method"] == "upnp"
    assert igd.mappings[5600] == {"client": "192.168.1.20", "description": "FPV Uhyliant video", "lease": 3600}
    assert net["maps"][5600]["lease"] == 3600


def test_with_no_camera_chosen_the_port_is_only_tried_and_given_back():
    igd = FakeIgd()
    net = check([], opener(igd))
    assert net["state"] == "open" and net["maps"] == {}
    assert igd.mappings == {}, "the test mapping was removed at once"
    assert "AddPortMapping" in igd.actions and "DeletePortMapping" in igd.actions


def test_a_router_with_only_permanent_mappings_gets_one():
    igd = FakeIgd(only_permanent=True)
    net = check([5600], opener(igd))
    assert net["state"] == "open" and igd.mappings[5600]["lease"] == 0 and net["maps"][5600]["lease"] == 0


@pytest.mark.parametrize(
    "router,state",
    [("100.71.4.9", "cgnat"), ("192.168.0.5", "double-nat"), ("10.0.0.2", "double-nat"), ("93.1.1.1", "mismatch")],
)
def test_grey_and_double_nat_networks_are_named_and_nothing_is_opened(router, state):
    igd = FakeIgd(external=router)
    net = check([5600], opener(igd))
    assert net["state"] == state and net["routerIp"] == router
    assert igd.mappings == {}, "no port opened where it cannot work"


def test_router_refusing_and_upnp_off_are_told_apart():
    assert check([5600], opener(FakeIgd(refuse=606)))["state"] == "refused"
    assert check([5600], opener())["state"] == "no-upnp"


def test_another_devices_mapping_of_the_port_is_never_taken():
    igd = FakeIgd()
    igd.mappings[5600] = {"client": "192.168.1.77", "description": "NAS", "lease": 0}
    net = check([5600], opener(igd))
    assert net["state"] == "conflict" and net["holder"] == "192.168.1.77"
    assert igd.mappings[5600]["client"] == "192.168.1.77"


def test_the_stations_own_old_mapping_to_this_pcs_old_address_is_replaced():
    igd = FakeIgd()
    igd.mappings[5600] = {"client": "192.168.1.9", "description": "FPV Uhyliant video", "lease": 3600}
    assert check([5600], opener(igd))["state"] == "open"
    assert igd.mappings[5600]["client"] == "192.168.1.20"


def test_pc_with_a_white_address_needs_no_router():
    assert check([5600], opener(FakeIgd()), seen="93.170.12.5", lan="93.170.12.5")["state"] == "public"


def test_no_internet():
    assert check([5600], opener(FakeIgd()), seen="")["state"] == "no-internet"


def test_pcp_where_upnp_is_missing():
    pmp = FakePmp()
    net = check([5600], opener(pmp=pmp))
    assert net["state"] == "open" and net["method"] == "pcp" and pmp.maps == {5600: 3600}


def test_natpmp_where_the_router_does_not_speak_pcp():
    pmp = FakePmp(pcp=False)
    net = check([5600], opener(pmp=pmp))
    assert net["state"] == "open" and net["method"] == "natpmp" and pmp.maps == {5600: 3600}
    assert pmp.asked[-2:] == [2, 0], "PCP asked first, NAT-PMP after its «unsupported version»"


def test_natpmp_external_address_shows_a_grey_network():
    pmp = FakePmp(pcp=False, external="100.80.1.2")
    assert check([5600], opener(pmp=pmp))["state"] == "cgnat"


def test_pcp_refusal_is_a_refusal():
    pmp = FakePmp(refuse=2)
    assert check([5600], opener(pmp=pmp))["state"] == "refused"


def test_a_router_that_gives_another_port_is_followed():
    pmp = FakePmp(assign=40112)
    net = check([5600], opener(pmp=pmp))
    assert net["maps"][5600]["externalPort"] == 40112


def test_natpmp_and_pcp_over_real_udp():
    """The packets themselves through a socket: a router on 127.0.0.1 answering like FakePmp."""
    pmp = FakePmp(pcp=False)
    server = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    server.bind(("127.0.0.1", 0))
    port = server.getsockname()[1]
    server.settimeout(3)

    def serve():
        for _ in range(3):
            try:
                data, sender = server.recvfrom(1100)
            except OSError:
                return
            answer = pmp.exchange("", data)
            if answer:
                server.sendto(answer, sender)

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()

    def exchange(gateway, payload):
        return nat_pmp.udp_exchange(gateway, payload, port=port, waits=(1.0,))

    client = nat_pmp.NatPmp("127.0.0.1", exchange)
    assert client.external_ip() == "93.170.12.5"
    assert client.map_udp(5600, 3600) == {
        "answered": True,
        "ok": True,
        "code": 0,
        "externalPort": 5600,
        "lifetime": 3600,
    }
    assert nat_pmp.Pcp("127.0.0.1", "192.168.1.20", exchange).map_udp(5602, 3600)["code"] == nat_pmp.PCP_UNSUPP_VERSION
    server.close()
    thread.join(2)


def test_silent_router_port_is_given_up_quickly():
    assert nat_pmp.udp_exchange("127.0.0.1", b"\0\0", port=9, waits=(0.05, 0.05)) is None


def test_upnp_over_real_http_with_soap_faults():
    """A real HTTP control point: an error comes as HTTP 500 with the UPnP code inside (urllib's HTTPError)."""
    igd = FakeIgd(only_permanent=True)

    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            self._send(200, DESCRIPTION)

        def do_POST(self):
            body = self.rfile.read(int(self.headers["Content-Length"]))
            status, reply = igd.soap(self.headers["SOAPAction"].split("#")[1].strip('"'), body)
            self._send(status, reply)

        def _send(self, status, body):
            self.send_response(status)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        client = pv.Upnp(discover=lambda: [f"http://127.0.0.1:{server.server_port}/rootDesc.xml"])
        assert client.external_ip() == "93.170.12.5"
        assert client.add(5600, "192.168.1.20", 3600) == {"answered": True, "ok": True, "code": 0, "lease": 0}
        assert client.mapping(5600)["client"] == "192.168.1.20"
        assert client.remove(5600) and igd.mappings == {}
        igd.refuse = 606
        assert client.add(5600, "192.168.1.20", 3600)["code"] == 606
    finally:
        server.shutdown()


# --- the runtime ------------------------------------------------------------------------------------------------
class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


class FakeConnections:
    def __init__(self):
        self.selected = {"c1": "static"}
        self.statuses = {"c1": {"local": {"state": "available"}}}
        self.held = True
        self.host = "192.168.1.10"
        self.adopted = []
        self.arrives = False
        self.refreshed = 0

    def static_ports(self):
        return {d: 5600 for d, k in self.selected.items() if k == "static"}

    def pushPortFor(self, device_id):
        return 5600

    def control_host(self, device_id):
        return self.host

    def push_port_held(self, device_id):
        return self.held

    def video_arrives(self, device_id):
        return self.arrives

    def adopt_public(self, ip, lan):
        self.adopted.append((ip, lan))

    def reach_changed(self):
        self.refreshed += 1


class Devices:
    activeId = "c1"


def runtime(igd, send=None, conns=None, clock=None, outside=None):
    conns = conns or FakeConnections()
    clock = clock or Clock()
    reach = sr.StationReach(
        conns,
        Devices(),
        send_probe=send,
        make_opener=lambda lan: sr.PortOpener(igd.client(), lan),
        public_ip=lambda: "93.170.12.5",
        lan_ip=lambda: "192.168.1.20",
        clock=clock,
        run_async=False,
        timer=False,
        outside=outside,
        gateway=lambda: "192.168.1.1",
    )
    return reach, conns, clock


def test_runtime_opens_renews_and_gives_the_port_back_at_exit():
    igd = FakeIgd()
    reach, conns, clock = runtime(igd)
    reach.tick()
    assert igd.mappings[5600]["lease"] == 3600 and conns.adopted == [("93.170.12.5", "192.168.1.20")]
    assert igd.mappings[5601]["lease"] == 3600, "the next port too: the USB camera's own stream"
    verdict = reach.verdict("c1")
    assert verdict["level"] == "ok" and not verdict["blocked"]
    assert verdict["text"].startswith("Роутер сам відкрив порт 5600 (UPnP)")
    assert verdict["detail"] == "порт 5600 відкрито (UPnP) · оновлюю кожні 10 хв"
    adds = igd.actions.count("AddPortMapping")
    clock.now += 500
    reach.tick()
    assert igd.actions.count("AddPortMapping") == adds, "not renewed yet"
    clock.now += 200
    reach.tick()
    assert igd.actions.count("AddPortMapping") == adds + 2, "renewed (and the router looked at again) every 10 min"
    reach.shutdown()
    assert igd.mappings == {}, "given back at exit"


def test_runtime_on_a_grey_network_greys_the_type_with_the_reason():
    reach, conns, _ = runtime(FakeIgd(external="100.71.4.9"))
    reach.tick()
    verdict = reach.verdict("c1")
    assert verdict["blocked"] and verdict["short"] == "сіра адреса провайдера"
    assert verdict["text"] == (
        "Сіра адреса від провайдера (Starlink/SIM) — «Адреса станції» не працюватиме, виберіть WireGuard."
    )


def test_runtime_with_upnp_off_says_so():
    igd = FakeIgd()
    reach, _, _ = runtime(igd)
    reach._make_opener = lambda lan: sr.PortOpener(NoUpnp(), lan)
    reach.tick()
    verdict = reach.verdict("c1")
    assert verdict["blocked"] and verdict["text"].startswith("Роутер не дозволяє відкрити порт")


def sender(arrive=True, sent=True, calls=None):
    def send(host, address, port, nonce):
        if calls is not None:
            calls.append((host, address, port))
        if sent and arrive:
            udp_probes.note_probe(b"UHUDP" + nonce.encode())
        return sent

    return send


def test_the_cameras_test_packet_from_the_field_proves_the_way():
    calls = []
    reach, conns, _ = runtime(FakeIgd(), sender(calls=calls))
    conns.statuses = {"c1": {"local": {"state": "unavailable"}}}  # the camera is out there (WireGuard)
    conns.host = "10.47.0.5"
    reach.tick()
    assert calls == [("10.47.0.5", "93.170.12.5", 5600)]
    verdict = reach.verdict("c1")
    assert verdict["level"] == "ok" and verdict["text"] == "Перевірено: пакет з камери дійшов на 93.170.12.5:5600."


def test_a_lost_test_packet_from_the_field_is_a_break(monkeypatch):
    monkeypatch.setattr(sr, "PROOF_WAIT_S", 0.05)
    reach, conns, _ = runtime(FakeIgd(), sender(arrive=False))
    conns.statuses = {"c1": {"local": {"state": "unavailable"}}}
    reach.tick()
    verdict = reach.verdict("c1")
    assert verdict["blocked"] and verdict["short"] == "камера не достукується"
    assert verdict["text"].startswith("Порт відкрито, але камера не достукується")


def test_at_home_a_lost_packet_is_the_routers_missing_loopback_not_a_failure(monkeypatch):
    monkeypatch.setattr(sr, "PROOF_WAIT_S", 0.05)
    reach, conns, _ = runtime(FakeIgd(), sender(arrive=False))
    reach.tick()
    verdict = reach.verdict("c1")
    assert verdict["level"] == "warn" and not verdict["blocked"] and "не повертає пакети" in verdict["text"]


def test_a_hand_forwarded_port_proven_by_the_camera_is_fine():
    reach, conns, _ = runtime(FakeIgd(refuse=606), sender())
    conns.statuses = {"c1": {"local": {"state": "unavailable"}}}
    reach.tick()
    verdict = reach.verdict("c1")
    assert verdict["level"] == "ok" and verdict["short"] == "порт відкрито вручну ✓"


def test_no_test_packet_in_flight_or_without_a_listener():
    calls = []
    reach, conns, _ = runtime(FakeIgd(), sender(calls=calls))
    reach.setFlying(True)
    reach.tick()
    reach.setFlying(False)
    conns.held = False
    reach.tick()
    assert calls == []


def test_no_test_packet_from_a_camera_another_station_flies():
    calls, alone = [], [True]
    reach, conns, _ = runtime(FakeIgd(), sender(calls=calls))
    conns.leave_alone = lambda device_id: alone[0]
    reach.tick()
    assert calls == []
    alone[0] = False
    reach.tick()
    assert len(calls) == 1


def test_video_arriving_is_a_proof_too():
    reach, conns, _ = runtime(FakeIgd(external="100.71.4.9"))
    reach.tick()
    conns.arrives = True
    assert reach.verdict("c1")["level"] == "ok"


def test_network_change_forgets_the_old_routers_mappings_and_looks_again():
    igd = FakeIgd()
    reach, conns, _ = runtime(igd)
    reach.tick()
    igd2 = FakeIgd(external="100.71.4.9")
    reach._make_opener = lambda lan: sr.PortOpener(igd2.client(), lan)
    reach.networkChanged()
    assert reach.verdict("c1")["state"] == "cgnat" and reach._maps == {}


def test_bind_answers_like_the_old_bind_this_network():
    reach, _, _ = runtime(FakeIgd())
    result = reach.bind(5602)
    assert result["state"] == "ready" and result["forwarded"] and result["publicIp"] == "93.170.12.5"
    reach2, _, _ = runtime(FakeIgd(external="100.71.4.9"))
    assert reach2.bind(5602)["state"] == "grey"


def test_probe_packets_are_never_video():
    assert udp_probes.note_probe(b"UHUDPabc") is True
    assert udp_probes.note_probe(bytes([0x80, 0x61]) + bytes(10)) is False


# --- connections_runtime with it --------------------------------------------------------------------------------
class Store:
    def __init__(self):
        self.data = {}

    def load(self):
        return {}

    def save(self, data):
        self.data = data


class Model:
    def __init__(self):
        self.homeItems = self.items = [{"id": "c1", "host": "192.168.1.10"}]


class Reach:
    def __init__(self, verdict):
        self._verdict = verdict

    def verdict(self, device_id):
        return dict(self._verdict)

    def external_port(self, port):
        return 40112 if port else 0

    def bind(self, port):
        return {"state": "grey", "publicIp": "100.71.4.9", "message": "сіра"}


def connections(verdict):
    rt = ConnectionsRuntime(Model(), Store(), listen=False, run_async=False)
    rt.set_reach(Reach(verdict))
    return rt


def test_the_home_chip_is_greyed_with_the_reason():
    rt = connections({"blocked": True, "short": "сіра адреса провайдера", "level": "bad", "text": "Сіра…"})
    rt.reach_changed()
    assert rt.statuses["c1"]["static"] == cp.status_entry("unsupported", None, "сіра адреса провайдера")
    rt.adopt_public("100.71.4.9", "192.168.1.20")
    assert rt.addressFor("c1", "static") == "100.71.4.9", "the public address is filled in by itself"
    assert rt.statuses["c1"]["static"]["state"] == "unsupported"
    link = rt.linksFor("c1")["static"]
    assert link["blocked"] and link["reason"] == "Сіра…" and link["address"] == "100.71.4.9:40112"


def test_a_working_network_waits_for_the_camera_and_sends_to_the_routers_port():
    rt = connections({"blocked": False, "short": "порт відкрито (UPnP)", "level": "ok", "text": "Роутер…"})
    rt.adopt_public("93.170.12.5", "192.168.1.20")
    rt.select("c1", "static")
    assert rt.statuses["c1"]["static"]["state"] == "unavailable"
    assert rt._video_target("c1") == ("93.170.12.5", 40112)
    assert rt.static_ports() == {"c1": rt.pushPortFor("c1")}


def test_a_typed_address_is_never_replaced():
    rt = connections({"blocked": False, "level": "ok"})
    rt.setAddress("c1", "static", "drone.ddns.net")
    rt.adopt_public("93.170.12.5", "192.168.1.20")
    assert rt.addressFor("c1", "static") == "drone.ddns.net"


def relay(arrive=True, sent=True, calls=None):
    """wireguard_hub.send_from_outside: a TURN relay sending to the PC's public ip:port (None = no relay)."""

    def send(ip, port, data):
        if calls is not None:
            calls.append((ip, port))
        if sent and arrive:
            udp_probes.note_probe(data)
        return True if sent else None

    return send


def test_the_video_port_checked_from_outside_and_again_by_itself(monkeypatch):
    # Owner 2026-12-10: «Адреса станції» checked from outside as the group server's port, again by itself.
    monkeypatch.setattr(sr, "PROOF_WAIT_S", 0.05)
    calls = []
    state = {"arrive": False}

    def send(ip, port, data):
        calls.append((ip, port))
        if state["arrive"]:
            udp_probes.note_probe(data)
        return True

    reach, conns, clock = runtime(FakeIgd(), outside=send)
    reach.tick()
    assert calls == [("93.170.12.5", 5600)]
    verdict = reach.verdict("c1")
    assert verdict["level"] == "bad" and verdict["short"] == "закрито" and not verdict["blocked"], verdict
    assert verdict["gateway"] == "192.168.1.1" and "UDP, порт 5600" in verdict["steps"][2]
    clock.now += 30
    reach.tick()
    assert len(calls) == 1, "not before 45 s"
    clock.now += 20
    state["arrive"] = True
    reach.tick()
    assert len(calls) == 2
    verdict = reach.verdict("c1")
    assert verdict["level"] == "ok" and verdict["short"] == "відкрито ✓ (перевірено ззовні)"
    clock.now += 300
    reach.tick()
    assert len(calls) == 2, "open: looked at again only in 10 min"
    reach.networkChanged()
    assert len(calls) == 3, "at once after this PC changed network"


def test_the_camera_window_checks_the_port_from_outside_now_whatever_the_type(monkeypatch):
    # The camera ⚙ «Перевірити порт ззовні» (owner 2026-12-16): the same outside probe, at once, on any chosen way.
    monkeypatch.setattr(sr, "PROOF_WAIT_S", 0.05)
    calls = []

    def send(ip, port, data):
        calls.append((ip, port))
        return True

    conns = FakeConnections()
    conns.selected = {"c1": "local"}
    reach, conns, clock = runtime(FakeIgd(), outside=send, conns=conns)
    reach.tick()
    assert calls == [], "LAN chosen: not looked at by itself"
    reach.checkOutside("c1")
    assert calls == [("93.170.12.5", 5600)] and not reach.outsideChecking("c1")
    assert reach.verdict("c1")["outside"] == "lost"
    reach.checkOutside("c1")
    assert len(calls) == 2, "pressed again: checked again at once, not in 45 s"
    conns.held = False
    reach.checkOutside("c1")
    assert len(calls) == 2 and not reach.outsideChecking("c1"), "nobody listens on the port: nothing to see, not stuck"


def test_a_port_forwarded_by_hand_turns_green_from_outside_and_the_type_is_never_switched():
    reach, conns, _ = runtime(FakeIgd(refuse=606), outside=relay())
    conns.selected = {}
    reach.tick()
    verdict = reach.verdict("c1")
    assert verdict["level"] == "ok" and not verdict["blocked"] and "ззовні" in verdict["short"]
    assert conns.selected == {}, "the pilot chooses: nothing switched"


def test_without_a_relay_nothing_is_said_and_the_router_steps_are_given():
    reach, conns, _ = runtime(FakeIgd(refuse=606), outside=relay(sent=False))
    reach.tick()
    verdict = reach.verdict("c1")
    assert verdict["outside"] == "unknown" and verdict["blocked"] and len(verdict["steps"]) == 5


def test_no_router_help_on_a_grey_network():
    reach, conns, _ = runtime(FakeIgd(external="100.71.4.9"), outside=relay())
    reach.tick()
    verdict = reach.verdict("c1")
    assert verdict["steps"] == [] and verdict["short"] == "сіра адреса провайдера"


def test_the_shared_steps_say_the_port_and_the_pc():
    steps = sr.forward_steps(5600, "192.168.1.20", "192.168.1.1")
    assert "(192.168.1.1)" in steps[0] and "UDP, порт 5600" in steps[2] and "192.168.1.20" in steps[2]
    import wireguard_hub

    assert wireguard_hub.forward_steps(51847, "a", "b") == sr.forward_steps(51847, "a", "b")


# --- the tunnel's port, two stations behind one router (direct tunnels, PR 4) -----------------------------------------
def tunnel_opener(igd, lan, tag):
    return sr.PortOpener(igd.client(), lan, tag=tag, spare=7)


def test_a_second_station_behind_the_same_router_takes_the_next_port():
    igd = FakeIgd()
    first = tunnel_opener(igd, "192.168.1.20", "aaaaaaaaaa").open(51847, 3600)
    second = tunnel_opener(igd, "192.168.1.21", "bbbbbbbbbb").open(51847, 3600)
    assert (first["ok"], first["externalPort"]) == (True, 51847)
    assert (second["ok"], second["externalPort"], second["method"]) == (True, 51848, "upnp")
    assert igd.mappings[51847]["client"] == "192.168.1.20", "the first station keeps its port"
    assert igd.mappings[51848] == {"client": "192.168.1.21", "description": "FPV Uhyliant wg bbbbbbbbbb", "lease": 3600}
    assert igd.inside[51848] == 51847, "to the tunnel's own port inside"
    # asked again (every 10 min): each keeps what it has, nothing walks further
    assert tunnel_opener(igd, "192.168.1.21", "bbbbbbbbbb").open(51847, 3600)["externalPort"] == 51848
    assert tunnel_opener(igd, "192.168.1.20", "aaaaaaaaaa").open(51847, 3600)["externalPort"] == 51847
    assert sorted(igd.mappings) == [51847, 51848]
    # given back at exit by the router's port, not this PC's
    assert tunnel_opener(igd, "192.168.1.21", "bbbbbbbbbb").close(51847, "upnp", 51848) and sorted(igd.mappings) == [
        51847
    ]


def test_this_stations_own_old_mapping_is_taken_over_and_a_strangers_is_not():
    igd = FakeIgd()
    igd.mappings[51847] = {"client": "192.168.1.9", "description": "FPV Uhyliant wg aaaaaaaaaa", "lease": 3600}
    assert tunnel_opener(igd, "192.168.1.20", "aaaaaaaaaa").open(51847, 3600)["externalPort"] == 51847  # this PC moved
    assert igd.mappings[51847]["client"] == "192.168.1.20"
    igd = FakeIgd()  # a station from before the direct tunnels: its mapping has no name, taken over as before
    igd.mappings[51847] = {"client": "192.168.1.9", "description": "FPV Uhyliant video", "lease": 3600}
    assert tunnel_opener(igd, "192.168.1.20", "aaaaaaaaaa").open(51847, 3600)["externalPort"] == 51847
    igd = FakeIgd()  # every spare port held by somebody else: said plainly, with who holds the first
    for port in range(51847, 51855):
        igd.mappings[port] = {"client": "192.168.1.77", "description": "NAS", "lease": 0}
    result = tunnel_opener(igd, "192.168.1.20", "aaaaaaaaaa").open(51847, 3600)
    assert not result["ok"] and result["holder"] == "192.168.1.77"
    assert all(m["client"] == "192.168.1.77" for m in igd.mappings.values())


def test_a_router_that_refuses_is_not_asked_for_seven_more_ports():
    igd = FakeIgd(refuse=606)
    assert not tunnel_opener(igd, "192.168.1.20", "aaaaaaaaaa").open(51847, 3600)["ok"]
    assert igd.actions.count("AddPortMapping") <= 2
