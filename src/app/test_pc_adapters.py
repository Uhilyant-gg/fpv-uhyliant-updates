"""The PC's adapters are read without holding Python's lock (busy PC, 2026-12-26: one psutil call stopped the control
frames and the video for seconds)."""

import re
import sys
import threading
import time
from pathlib import Path

import pc_adapters
import pytest

HERE = Path(__file__).parent


def test_the_station_never_asks_psutil_for_the_networks():
    """psutil.net_if_stats() held Python's lock up to 3.9 s with the PC at 100 %."""
    bad = [
        p.name
        for p in HERE.glob("*.py")
        if not p.name.startswith("test_") and p.name != "pc_adapters.py"
        if re.search(r"\bnet_(if_addrs|if_stats|io_counters|connections)\s*\(", p.read_text(encoding="utf-8"))
    ]
    assert not bad, f"use pc_adapters.read() instead: {bad}"


@pytest.mark.skipif(sys.platform != "win32", reason="Windows' own list")
def test_windows_gives_the_same_adapters_as_psutil():
    import psutil

    ours, theirs = pc_adapters.read(), pc_adapters._psutil()
    assert {(a.name, a.up, a.ipv4) for a in ours} == {(a.name, a.up, a.ipv4) for a in theirs}
    speeds = {a.name: a.speed for a in theirs}
    assert all(a.speed == speeds[a.name] for a in ours if a.up and a.speed < 4294)  # psutil counts no further
    # A tunnel (no hardware address) never before a real network: preparing a camera over UART tries them in order.
    hardware = {n for n, items in psutil.net_if_addrs().items() if any(i.family == psutil.AF_LINK for i in items)}
    order = [a.name in hardware for a in ours]
    assert order == sorted(order, reverse=True)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows' own list")
def test_reading_every_five_seconds_leaves_nothing_behind():
    """Structures made at every read stayed in ctypes for ever: 20 KB each time (Python 3.11, review of #992)."""
    import ctypes

    pc_adapters.read()
    before = len(ctypes.Structure.__subclasses__())
    for _ in range(20):
        pc_adapters.read()
    assert len(ctypes.Structure.__subclasses__()) == before


def test_windows_refuses_the_list_and_every_reader_goes_on(monkeypatch):
    import camera_flash
    import pc_network
    import route_discovery

    def refuse():
        raise OSError(5, "GetAdaptersAddresses")

    monkeypatch.setattr(pc_adapters, "read", refuse)
    assert (
        pc_network.read_adapters() == [] and camera_flash.local_ipv4() == [] and route_discovery.adapter_names() == {}
    )


@pytest.mark.skipif(sys.platform != "win32", reason="Windows' own list")
def test_the_call_leaves_pythons_lock_free():
    """Asked through a library that gives the lock back (ctypes.WinDLL), never one that keeps it (PyDLL)."""
    import ctypes

    seen = []
    real = ctypes.WinDLL

    class Spy(real):
        def __init__(self, name, *args, **kwargs):
            seen.append(name)
            super().__init__(name, *args, **kwargs)

    ctypes.WinDLL = Spy
    pc_adapters._library.cache_clear()
    try:
        pc_adapters.read()
    finally:
        ctypes.WinDLL = real
        pc_adapters._library.cache_clear()
    assert seen == ["iphlpapi"] and not issubclass(real, ctypes.PyDLL)


def test_every_system_gives_a_list():
    adapters = pc_adapters.read()
    assert all(isinstance(a.name, str) and isinstance(a.up, bool) and a.speed >= 0 for a in adapters)
    assert any(address == "127.0.0.1" for a in adapters for address, _mask in a.ipv4)


def test_the_screen_never_waits_for_the_adapters(tmp_path, monkeypatch):
    """The camera ⚙ «Локальна мережа»: Windows answers late, the screen's thread goes on with the last list."""
    import pc_network
    from connection_profiles import ConnectionStore
    from connections_runtime import ConnectionsRuntime
    from PySide6.QtCore import QCoreApplication, QObject, Signal

    app = QCoreApplication.instance() or QCoreApplication([])

    class Devices(QObject):
        changed = Signal()
        items = homeItems = []
        activeId = ""

    slow = threading.Event()
    asked = []

    def read():
        asked.append(threading.current_thread())
        slow.wait(10)
        return [{"name": "Ethernet", "address": "192.168.1.5", "network": "192.168.1.0/24"}]

    monkeypatch.setattr(pc_network, "read_adapters", read)
    rt = ConnectionsRuntime(Devices(), ConnectionStore(tmp_path / "c.json"), run_async=True)
    told = []
    rt.changed.connect(lambda: told.append(1))
    assert rt._local_detail("192.168.1.10") == {"pcAddress": "", "sameSubnet": None}  # at once: not known yet
    rt._local_detail("192.168.1.10")  # asked again meanwhile: no second thread
    slow.set()
    end = time.monotonic() + 5
    while not told and time.monotonic() < end:
        app.processEvents()
        time.sleep(0.01)
    assert told and len(asked) == 1 and asked[0] is not threading.main_thread()
    assert rt._local_detail("192.168.1.10") == {"pcAddress": "192.168.1.5", "sameSubnet": True}
