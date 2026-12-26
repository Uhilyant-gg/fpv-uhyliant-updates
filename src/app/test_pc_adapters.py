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
    ours = {(a.name, a.up, a.ipv4) for a in pc_adapters.read()}
    assert ours == {(a.name, a.up, a.ipv4) for a in pc_adapters._psutil()}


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
    try:
        pc_adapters.read()
    finally:
        ctypes.WinDLL = real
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
