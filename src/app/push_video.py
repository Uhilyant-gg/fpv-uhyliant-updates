"""Video that the camera sends to the pilot's static ("white") IPv4 address.

Starlink gives the drone a shared (CGNAT) IPv4 address, so the station cannot
connect to the camera over IPv4. The camera can connect out to the pilot's
public address instead and send RTP there. The station then plays the RTP
stream through a small SDP description, and helps the pilot prepare the home
network: find the public address, check it is really public, and ask the
router to forward the port (UPnP).
"""

from __future__ import annotations

import base64
import errno
import ipaddress
import re
import socket
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Callable
from xml.etree import ElementTree

BASE_PORT = 5600
PORTS_LOOKED_AT = 50
CODECS = {"h265": (97, "H265"), "h264": (96, "H264")}
# FFmpeg inside Qt opens only these protocols; RTP/UDP is needed for pushed video.
PROTOCOL_WHITELIST = "file,crypto,data,rtsp,rtp,udp,tcp"
CGNAT = ipaddress.ip_network("100.64.0.0/10")

WAN_SERVICES = (
    "urn:schemas-upnp-org:service:WANIPConnection:1",
    "urn:schemas-upnp-org:service:WANIPConnection:2",
    "urn:schemas-upnp-org:service:WANPPPConnection:1",
)


def sdp_text(port: int, codec: str = "h265", payload: int | None = None) -> str:
    default_payload, name = CODECS.get(codec, CODECS["h265"])
    payload = payload if isinstance(payload, int) and 96 <= payload <= 127 else default_payload
    return (
        "v=0\r\no=- 0 0 IN IP4 0.0.0.0\r\ns=FPV Uhyliant\r\nc=IN IP4 0.0.0.0\r\nt=0 0\r\n"
        f"m=video {int(port)} RTP/AVP {payload}\r\na=rtpmap:{payload} {name}/90000\r\n"
    )


def fmtp_line(payload: int, codec: str, sets: dict) -> str:
    """The SDP's parameter sets line (RFC 7798 / 6184): FFmpeg gives them to the decoder before any packet."""
    b64 = {k: base64.b64encode(v).decode("ascii") for k, v in (sets or {}).items() if v}
    if not (b64.get("sps") and b64.get("pps")):
        return ""
    if codec == "h264":
        return f"a=fmtp:{payload} packetization-mode=1;sprop-parameter-sets={b64['sps']},{b64['pps']}\r\n"
    parts = [f"sprop-{k}={b64[k]}" for k in ("vps", "sps", "pps") if b64.get(k)]
    return f"a=fmtp:{payload} " + ";".join(parts) + "\r\n"


def with_parameter_sets(sdp_path, sets: dict):
    """A copy of the player's SDP that carries the stream's parameter sets (rtp_relay keeps the newest): a decoder
    opened in the middle of the stream decodes at once instead of waiting for a full frame (owner's drone,
    2026-12-09). The path as it was when there are none yet or the file cannot be read."""
    path = Path(sdp_path)
    try:
        text = path.read_text(encoding="ascii")
    except (OSError, UnicodeDecodeError):
        return sdp_path
    match = re.search(r"a=rtpmap:(\d+) (H26[45])/", text)
    if not match:
        return sdp_path
    line = fmtp_line(int(match.group(1)), "h264" if match.group(2) == "H264" else "h265", sets)
    if not line:
        return sdp_path
    text = re.sub(r"a=fmtp:[^\r\n]*\r?\n", "", text)
    if not text.endswith("\n"):
        text += "\r\n"
    target = path.with_name(path.stem + "-ps.sdp")
    try:
        target.write_text(text + line, encoding="ascii", newline="")
    except OSError:
        return sdp_path
    return str(target)


def write_sdp(folder: Path, device_id: str, port: int, codec: str = "h265", payload: int | None = None) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    safe = re.sub(r"[^A-Za-z0-9_-]", "_", device_id) or "camera"
    path = folder / f"push-{safe}.sdp"
    path.write_text(sdp_text(port, codec, payload), encoding="ascii")
    return path


# The camera's microphone (Opus) in the video's own stream (Uhiles' Waybeam, rtp_relay.AUDIO_PT): never the video's type.
AUDIO_PAYLOAD = 98
# The thermal camera's own H.265 in the video's own stream (rtp_relay.THERMAL_PT): never the main video's type either.
THERMAL_PAYLOAD = 99


def rtp_payload_type(packet: bytes) -> int | None:
    """Dynamic RTP payload type (96-127) of a video packet, or None if it is not RTP version 2 or is the camera's sound.

    Owner's drone, 2026-12-09 («Тести 2.1.2», 4 of 5 flight starts without a picture): the type was learnt from whatever
    packet came last on the port, often a sound packet (98); the player's SDP then named the video 98 and FFmpeg dropped
    every real video packet (97)."""
    if len(packet) < 12 or packet[0] >> 6 != 2:
        return None
    payload = packet[1] & 0x7F
    return payload if 96 <= payload <= 127 and payload not in (AUDIO_PAYLOAD, THERMAL_PAYLOAD) else None


def is_public_ipv4(value: str) -> bool:
    try:
        address = ipaddress.IPv4Address(str(value).strip())
    except ValueError:
        return False
    return address.is_global and address not in CGNAT


def video_port_free(port: int) -> bool:
    """A camera can have this port and the next one (its camera 2's)."""
    return port_free(port) and port_free(port + 1)


def port_free(port: int) -> bool:
    """Nobody on this PC holds this UDP port, over IPv4 or IPv6.

    The relay's own bind cannot tell: Windows lets a plain bind of «::» pass beside another program's 0.0.0.0 or
    127.0.0.1, and that program then gets the packets. Asked exclusively it refuses in each of those cases."""
    try:
        with _dual_stack(port):
            return True
    except (OSError, OverflowError):
        return False


def _dual_stack(port: int) -> socket.socket:
    try:
        sock = socket.socket(socket.AF_INET6, socket.SOCK_DGRAM)
    except OSError:
        return _whole_port(port)  # no IPv6 on this PC
    try:
        sock.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 0)
        exclusive = getattr(socket, "SO_EXCLUSIVEADDRUSE", None)
        if exclusive is not None:
            sock.setsockopt(socket.SOL_SOCKET, exclusive, 1)
        sock.bind(("::", port))
    except OSError as error:
        sock.close()
        if error.errno in (errno.EADDRNOTAVAIL, errno.EAFNOSUPPORT, 10049, 10047):
            return _whole_port(port)  # IPv6 switched off
        raise
    return sock


def free_port(used: set[int]) -> int:
    """Even ports from 5600 up; RTP traditionally uses even numbers. One that another program of this PC holds now is
    passed over; when every one looked at is held, the first that no camera of the station has."""
    ports = [p for p in range(BASE_PORT, BASE_PORT + 2 * (len(used) + PORTS_LOOKED_AT), 2) if p not in used]
    return next((p for p in ports if video_port_free(p)), ports[0])


def _whole_port(port: int) -> socket.socket:
    """The UDP port held on every address of this PC; OSError when anyone has it on any of them. Windows lets a plain
    bind of 0.0.0.0 pass while another socket sits on 127.0.0.1 at the same port, and the packets then go to that one.
    127.0.0.1 alone is not enough: it is given while another socket has the port on 0.0.0.0. Nothing is read here."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        exclusive = getattr(socket, "SO_EXCLUSIVEADDRUSE", None)
        if exclusive is not None:
            sock.setsockopt(socket.SOL_SOCKET, exclusive, 1)
        sock.bind(("0.0.0.0", port))
    except OSError:
        sock.close()
        raise
    return sock


def pair_is_free(port: int) -> bool:
    """A player can take this port and the next one (its RTCP) now."""
    try:
        with _whole_port(port), _whole_port(port + 1):
            return True
    except (OSError, OverflowError):
        return False


def free_loopback_port() -> int:
    """An even UDP port on this PC with the next one free too (the player may use it for RTCP).

    It is let go again, so Windows may hand it to the next socket that asks for any port: whoever sends to the player
    takes a port of its own first (rtp_relay._sender, camera_thermal)."""
    for _ in range(20):
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1] & ~1
        if pair_is_free(port):
            return port
    return 0


def lan_address(target: str = "192.0.2.1") -> str:
    """This PC's address on the home network (no packet is sent)."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.connect((target, 9))
            return probe.getsockname()[0]
    except OSError:
        return ""


class UpnpFault(OSError):
    """The router answered a UPnP action with a SOAP fault: ``code`` is its UPnP error code (0 when unknown)."""

    def __init__(self, code: int = 0, text: str = ""):
        super().__init__(f"UPnP error {code}: {text}".strip())
        self.code = int(code)


# UPnP-IGD error codes said in plain words by station_reach.
ONLY_PERMANENT_LEASES = 725
CONFLICT = 718
NO_SUCH_ENTRY = 714
OWN_DESCRIPTION = "FPV Uhyliant"


def fault_code(body: bytes) -> int:
    match = re.search(rb"<(?:\w+:)?errorCode>\s*(\d+)\s*<", body or b"")
    return int(match.group(1)) if match else 0


class Upnp:
    """Minimal UPnP IGD client: discover the router, read its public address, forward a UDP port."""

    def __init__(self, discover: Callable[[], list[str]] | None = None, http: Callable | None = None):
        self._discover = discover or self._ssdp
        self._http = http or self._fetch
        self._found: tuple[str, str] | None | bool = False  # False: not looked for yet

    @staticmethod
    def _ssdp(timeout: float = 2.0) -> list[str]:
        message = (
            "M-SEARCH * HTTP/1.1\r\nHOST: 239.255.255.250:1900\r\nMAN: \"ssdp:discover\"\r\nMX: 2\r\n"
            "ST: urn:schemas-upnp-org:device:InternetGatewayDevice:1\r\n\r\n"
        ).encode()
        locations = []
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.settimeout(timeout)
            sock.sendto(message, ("239.255.255.250", 1900))
            try:
                while True:
                    data, _ = sock.recvfrom(4096)
                    match = re.search(rb"(?im)^location:\s*(\S+)", data)
                    if match:
                        locations.append(match.group(1).decode(errors="ignore"))
            except OSError:
                pass
        return locations

    @staticmethod
    def _fetch(url: str, body: bytes | None = None, headers: dict | None = None) -> bytes:
        request = urllib.request.Request(url, data=body, headers=headers or {}, method="POST" if body else "GET")
        try:
            with urllib.request.urlopen(request, timeout=3) as response:
                return response.read()
        except urllib.error.HTTPError as error:  # a SOAP fault comes as HTTP 500 with the UPnP error code inside
            try:
                text = error.read()
            except OSError:
                text = b""
            raise UpnpFault(fault_code(text), str(error.code)) from None

    def _control(self) -> tuple[str, str] | None:
        """The router's WAN service (control URL, service type), looked for once per client."""
        if self._found is not False:
            return self._found or None
        self._found = None
        try:
            locations = self._discover()
        except OSError:
            locations = []
        for location in locations:
            try:
                root = ElementTree.fromstring(self._http(location))
            except (OSError, ElementTree.ParseError, ValueError):
                continue
            for service in root.iter():
                if not service.tag.endswith("service"):
                    continue
                fields = {child.tag.split("}")[-1]: (child.text or "").strip() for child in service}
                if fields.get("serviceType") in WAN_SERVICES and fields.get("controlURL"):
                    self._found = (urllib.parse.urljoin(location, fields["controlURL"]), fields["serviceType"])
                    return self._found
        return None

    def found(self) -> bool:
        """A UPnP router answered on this network."""
        return self._control() is not None

    def _soap(self, control, service, action, arguments=""):
        body = (
            '<?xml version="1.0"?><s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/" '
            's:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/"><s:Body>'
            f'<u:{action} xmlns:u="{service}">{arguments}</u:{action}></s:Body></s:Envelope>'
        ).encode()
        headers = {"Content-Type": 'text/xml; charset="utf-8"', "SOAPAction": f'"{service}#{action}"'}
        return self._http(control, body, headers)

    def external_ip(self) -> str:
        control = self._control()
        if control is None:
            return ""
        try:
            reply = self._soap(*control, "GetExternalIPAddress")
        except OSError:
            return ""
        match = re.search(rb"<NewExternalIPAddress>([^<]*)</NewExternalIPAddress>", reply)
        return match.group(1).decode().strip() if match else ""

    @staticmethod
    def _key(port) -> str:
        return f"<NewRemoteHost></NewRemoteHost><NewExternalPort>{int(port)}</NewExternalPort><NewProtocol>UDP</NewProtocol>"

    def mapping(self, port: int) -> dict | None:
        """{client, description, lease} of the router's UDP mapping of ``port``; None when there is none or the
        router does not tell."""
        control = self._control()
        if control is None:
            return None
        try:
            reply = self._soap(*control, "GetSpecificPortMappingEntry", self._key(port))
        except OSError:
            return None

        def field(name):
            match = re.search(rb"<New" + name.encode() + rb">([^<]*)</New", reply)
            return match.group(1).decode(errors="ignore").strip() if match else ""

        client = field("InternalClient")
        if not client:
            return None
        lease = field("LeaseDuration")
        return {"client": client, "description": field("PortMappingDescription"), "lease": int(lease or 0)}

    def remove(self, port: int) -> bool:
        control = self._control()
        if control is None:
            return False
        try:
            self._soap(*control, "DeletePortMapping", self._key(port))
        except OSError:
            return False
        return True

    def add(
        self,
        port: int,
        lan_ip: str,
        lease: int = 0,
        description: str = OWN_DESCRIPTION + " video",
        internal: int = 0,
        only_mine: bool = False,
    ) -> dict:
        """{answered, ok, code, lease}: UDP ``port`` of the router forwarded to the same port of ``lan_ip`` (to
        ``internal`` when given). ``only_mine``: a mapping to another computer is this station's own (its old
        address) only with exactly this description or the one of stations before the direct tunnels; with another
        station's it is that PC's, and is left alone (two stations behind one router).

        A mapping of this port to another computer is taken over only when it is the station's own (its
        description starts with «FPV Uhyliant»: this PC's old address); another device's is never removed
        (UPnP error 718). A router that keeps only permanent mappings (725) gets one with lease 0."""
        control = self._control()
        if control is None or not lan_ip:
            return {"answered": False, "ok": False, "code": -1, "lease": 0}
        held = self.mapping(port)
        if held and held["client"] != lan_ip:
            ours = held["description"].startswith(OWN_DESCRIPTION)
            if only_mine:
                ours = held["description"] in (description, OWN_DESCRIPTION + " video")
            if not ours:
                return {"answered": True, "ok": False, "code": CONFLICT, "lease": 0, "holder": held["client"]}
            self.remove(port)
        leases = [int(lease)] + ([0] if lease else [])
        code = 0
        for value in leases:
            arguments = (
                f"<NewRemoteHost></NewRemoteHost><NewExternalPort>{int(port)}</NewExternalPort>"
                f"<NewProtocol>UDP</NewProtocol><NewInternalPort>{int(internal or port)}</NewInternalPort>"
                f"<NewInternalClient>{lan_ip}</NewInternalClient><NewEnabled>1</NewEnabled>"
                f"<NewPortMappingDescription>{description}</NewPortMappingDescription>"
                f"<NewLeaseDuration>{value}</NewLeaseDuration>"
            )
            try:
                self._soap(*control, "AddPortMapping", arguments)
            except UpnpFault as fault:
                code = fault.code
                if fault.code == ONLY_PERMANENT_LEASES and value:
                    continue
                if fault.code == CONFLICT and not held:
                    # Some routers say 718 for their own stale entry of this PC: removed, then asked once more.
                    held = {"client": "", "description": ""}
                    self.remove(port)
                    try:
                        self._soap(*control, "AddPortMapping", arguments)
                        return {"answered": True, "ok": True, "code": 0, "lease": value}
                    except OSError as again:
                        code = getattr(again, "code", 0) or CONFLICT
                return {"answered": True, "ok": False, "code": code, "lease": 0}
            except OSError:
                return {"answered": True, "ok": False, "code": 0, "lease": 0}
            return {"answered": True, "ok": True, "code": 0, "lease": value}
        return {"answered": True, "ok": False, "code": code, "lease": 0}

    def forward_udp(self, port: int, lan_ip: str, description: str = OWN_DESCRIPTION + " video") -> bool:
        """A permanent mapping (the group's WireGuard port, wireguard_hub)."""
        return bool(self.add(port, lan_ip, 0, description).get("ok"))


def public_ip_https(fetch: Callable[[str], bytes] | None = None) -> str:
    """This network's public IPv4 as seen from the internet (only an address is requested)."""
    fetch = fetch or (lambda url: urllib.request.urlopen(url, timeout=4).read())
    try:
        text = fetch("https://api.ipify.org").decode().strip()
    except (OSError, ValueError):
        return ""
    return text if is_public_ipv4(text) else ""


def bind_this_network(port: int, upnp: Upnp, public_ip: Callable[[], str], lan_ip: Callable[[], str]) -> dict:
    """Prepare the home network so the camera can send video to this PC on ``port``."""
    seen = public_ip()
    router = upnp.external_ip()
    local = lan_ip()
    result = {"publicIp": seen, "routerIp": router, "lanIp": local, "port": int(port), "forwarded": False}
    if not seen:
        result.update(state="no-internet", message="Не вдалося визначити адресу цього інтернету. Перевірте з’єднання.")
        return result
    if router and router != seen or (router and not is_public_ipv4(router)):
        result.update(
            state="grey",
            message="Провайдер дає спільну (сіру) адресу, тож камера не зможе підключитися напряму. "
            "Попросіть у провайдера білу IP-адресу або використовуйте «Через WireGuard».",
        )
        return result
    result["forwarded"] = upnp.forward_udp(port, local)
    if result["forwarded"]:
        result.update(state="ready", message=f"Готово: роутер пересилатиме відео на цей комп’ютер (порт {port}).")
    else:
        result.update(
            state="manual",
            message=f"Адресу визначено. Роутер не відкрив порт сам: перешліть UDP-порт {port} на адресу {local or 'цього комп’ютера'} у налаштуваннях роутера.",
        )
    return result
