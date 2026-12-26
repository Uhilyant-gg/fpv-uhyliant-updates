"""This PC's network adapters, read without holding Python's lock.

psutil keeps the lock (the GIL) for the whole of ``net_if_addrs()`` / ``net_if_stats()``. The second one asks a Windows
service, and on a busy PC that service itself waits for the processor: measured 2026-12-26 with 36 busy processes, one
call held the lock up to 3.9 s (11 ms on a calm PC). All of Python stood meanwhile: the control frames, the video, the
radio, the screen. «Мережа ПК» asked it every 5 s of a flight, so no priority of the process or of a thread helped.
A call through ctypes gives the lock back while Windows answers: only the asking thread waits, so never ask on the
screen's thread. On Windows psutil's two functions are not to be used in the station (test_pc_adapters).
"""

from __future__ import annotations

import ipaddress
import sys
from functools import lru_cache
from typing import NamedTuple

AF_INET = 2
UP = 1  # IfOperStatusUp
SKIP_ANYCAST_MULTICAST_DNS = 0x2 | 0x4 | 0x8
BUFFER_OVERFLOW = 111
NO_DATA = 232
UNKNOWN_SPEED = 2**64 - 1


class Adapter(NamedTuple):
    name: str  # as Windows shows it: «Ethernet», «Wi-Fi»
    up: bool
    speed: int  # Mbit/s, 0 = unknown
    ipv4: tuple  # ((address, netmask), ...); netmask "" = unknown


def read(platform: str | None = None) -> list[Adapter]:
    """Every adapter of this PC, tunnels (no hardware address) last: whoever tries them in order meets the real network
    first. OSError when Windows gives no list. May take long on a busy PC."""
    return _windows() if (platform or sys.platform) == 'win32' else _psutil()


def _psutil() -> list[Adapter]:
    import socket

    import psutil

    stats = psutil.net_if_stats()
    out = []
    for name, items in psutil.net_if_addrs().items():
        stat = stats.get(name)
        ipv4 = tuple((str(a.address), str(a.netmask or '')) for a in items if a.family == socket.AF_INET and a.address)
        out.append(Adapter(name, bool(stat and stat.isup), int(getattr(stat, 'speed', 0) or 0), ipv4))
    return out


@lru_cache(maxsize=None)
def _library():
    """(the function of Windows, its structure): made once. Made at every read, ctypes would keep them for ever."""
    import ctypes as c
    from ctypes import wintypes as w

    class SocketAddress(c.Structure):
        _fields_ = [('address', c.c_void_p), ('length', c.c_int)]

    class Unicast(c.Structure):
        pass

    Unicast._fields_ = [
        ('Length', w.ULONG),
        ('Flags', w.DWORD),
        ('Next', c.POINTER(Unicast)),
        ('Address', SocketAddress),
        ('PrefixOrigin', c.c_int),
        ('SuffixOrigin', c.c_int),
        ('DadState', c.c_int),
        ('ValidLifetime', w.ULONG),
        ('PreferredLifetime', w.ULONG),
        ('LeaseLifetime', w.ULONG),
        ('OnLinkPrefixLength', c.c_uint8),
    ]

    class Addresses(c.Structure):  # IP_ADAPTER_ADDRESSES_LH up to the speeds
        pass

    Addresses._fields_ = [
        ('Length', w.ULONG),
        ('IfIndex', w.DWORD),
        ('Next', c.POINTER(Addresses)),
        ('AdapterName', c.c_char_p),
        ('FirstUnicast', c.POINTER(Unicast)),
        ('FirstAnycast', c.c_void_p),
        ('FirstMulticast', c.c_void_p),
        ('FirstDnsServer', c.c_void_p),
        ('DnsSuffix', c.c_wchar_p),
        ('Description', c.c_wchar_p),
        ('FriendlyName', c.c_wchar_p),
        ('PhysicalAddress', c.c_ubyte * 8),
        ('PhysicalAddressLength', w.DWORD),
        ('Flags', w.DWORD),
        ('Mtu', w.DWORD),
        ('IfType', w.DWORD),
        ('OperStatus', c.c_int),
        ('Ipv6IfIndex', w.DWORD),
        ('ZoneIndices', w.DWORD * 16),
        ('FirstPrefix', c.c_void_p),
        ('TransmitLinkSpeed', c.c_uint64),
        ('ReceiveLinkSpeed', c.c_uint64),
    ]
    # WinDLL (never PyDLL): Python's lock is free during the call.
    call = c.WinDLL('iphlpapi').GetAdaptersAddresses
    call.argtypes = [w.ULONG, w.ULONG, c.c_void_p, c.c_void_p, c.POINTER(w.ULONG)]
    call.restype = w.ULONG
    return call, Addresses


def _windows() -> list[Adapter]:
    import ctypes as c
    from ctypes import wintypes as w

    call, addresses = _library()
    size = w.ULONG(32 * 1024)
    for _ in range(4):  # the list may grow between two calls
        buffer = c.create_string_buffer(size.value)
        code = call(0, SKIP_ANYCAST_MULTICAST_DNS, None, buffer, c.byref(size))
        if code != BUFFER_OVERFLOW:
            break
    if code == NO_DATA:
        return []
    if code:
        raise OSError(code, 'GetAdaptersAddresses')
    out, tunnels = [], []
    item = c.cast(buffer, c.POINTER(addresses))
    while item:
        a = item.contents
        ipv4, one = [], a.FirstUnicast
        while one:
            raw = one.contents.Address
            if raw.address and raw.length >= 8 and c.cast(raw.address, c.POINTER(c.c_uint16))[0] == AF_INET:
                address = str(ipaddress.IPv4Address(c.string_at(raw.address + 4, 4)))
                prefix = one.contents.OnLinkPrefixLength
                mask = str(ipaddress.IPv4Network((0, prefix)).netmask) if prefix <= 32 else ''
                ipv4.append((address, mask))
            one = one.contents.Next
        speed = a.TransmitLinkSpeed
        (out if a.PhysicalAddressLength else tunnels).append(
            Adapter(
                a.FriendlyName or '',
                a.OperStatus == UP,
                0 if speed == UNKNOWN_SPEED else int(speed // 1_000_000),
                tuple(ipv4),
            )
        )
        item = a.Next
    return out + tunnels
