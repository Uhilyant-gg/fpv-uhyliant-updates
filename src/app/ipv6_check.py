"""IPv6 on the PC and the camera, and whether a direct path works (owner, 2026-12-05: «включи»).

Only shows: nothing is changed. It tells, on the owner's own SIM cards and routers, how often the video could
go straight from the camera to the station over IPv6 (the first step towards our own link, without ZeroTier).
"""

from __future__ import annotations

import ipaddress
import socket

# The same public resolvers the station already uses for «Інтернет ПК» (link_doctor), over IPv6.
V6_HOSTS = (("2606:4700:4700::1111", 443), ("2001:4860:4860::8888", 53), ("2620:fe::fe", 443))
CAMERA_PORTS = (554, 22, 80)  # RTSP, SSH, the camera's web page: one of them answers on every camera


def is_global(address: str) -> bool:
    """A public IPv6 address: not link-local (fe80::), not private (fc00::/7), not loopback, not mapped IPv4."""
    try:
        ip = ipaddress.IPv6Address(str(address).split("%")[0])
    except ValueError:
        return False
    return ip.is_global and ip.ipv4_mapped is None


def pc_address(hosts=V6_HOSTS, make_socket=socket.socket) -> str:
    """The PC's public IPv6 address, or ''. A UDP «connect» sends nothing: Windows only picks the route."""
    for host, port in hosts:
        try:
            with make_socket(socket.AF_INET6, socket.SOCK_DGRAM) as sock:
                sock.connect((host, port))
                address = sock.getsockname()[0]
        except OSError:
            continue
        if is_global(address):
            return str(address).split("%")[0]
    return ""


def reachable(host: str, ports, timeout: float = 1.5, connect=socket.create_connection) -> bool:
    for port in ports:
        try:
            with connect((host, port), timeout=timeout):
                return True
        except OSError:
            continue
    return False


def check(camera_addresses, connect=socket.create_connection, make_socket=socket.socket) -> dict:
    """{state, text, pc, camera, internet, direct}: the line «IPv6» in «Зв’язок». Never raises.

    camera_addresses: the camera's global IPv6 addresses read by camera_inspect, or None when not read yet."""
    try:
        pc = pc_address(make_socket=make_socket)
        internet = bool(pc) and any(reachable(h, (p,), connect=connect) for h, p in V6_HOSTS[:2])
        camera = [a for a in (camera_addresses or []) if is_global(a)]
        direct = bool(pc and camera) and any(reachable(a, CAMERA_PORTS, connect=connect) for a in camera[:2])
    except Exception:  # noqa: BLE001 - a check must never take the station down
        return {"state": "unknown", "text": "не вдалося перевірити"}
    return {
        "pc": pc,
        "internet": internet,
        "camera": camera[0] if camera else "",
        "cameraKnown": camera_addresses is not None,
        "direct": direct,
        **describe(pc, internet, camera, camera_addresses is not None, direct),
    }


def describe(pc, internet, camera, camera_known, direct) -> dict:
    if pc and camera and direct:
        return {"state": "ready", "text": "є на ПК і на камері · прямий шлях працює"}
    if pc and camera:
        return {"state": "attention", "text": "є на ПК і на камері · прямий шлях закритий (роутер або оператор)"}
    pc_text = ("на ПК є" if internet else "на ПК є, але інтернету через нього немає") if pc else "на ПК немає"
    if not camera_known:
        camera_text = "камеру ще не перевірено"
    else:
        camera_text = "у камери є" if camera else "у камери немає"
    return {"state": "none", "text": pc_text + " · " + camera_text}
