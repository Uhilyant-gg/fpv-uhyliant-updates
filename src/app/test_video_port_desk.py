"""O9: two stations of one PC. The one at rest gives the video port to the one that opens a flight; the one in flight
never does. Two real processes and real sockets on ports of their own."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

import push_video as pv

REAL_PORTS = True

STATION = r"""
import sys, tempfile
from pathlib import Path
from PySide6.QtCore import QCoreApplication, QObject, QTimer, Signal
import connection_profiles as cp
import rtp_relay
from connections_runtime import ConnectionsRuntime
from video_port_desk import VideoPortDesk

class Devices(QObject):
    changed = Signal()
    streamsChanged = Signal()
    items = [{"id": "c1", "host": "192.168.1.10", "onboardingState": "ready"}]
    streams = []
    @property
    def homeItems(self):
        return self.items

port, role = int(sys.argv[1]), sys.argv[2]
desks = tuple(int(d) for d in sys.argv[3].split(","))
app = QCoreApplication(sys.argv)
tmp = Path(tempfile.mkdtemp())
store = cp.ConnectionStore(tmp / "c.json")
store.save({"c1": {"static": "93.170.12.5", "pushPort": port}})
rt = ConnectionsRuntime(Devices(), store, run_async=False, sdp_folder=tmp, relay=rtp_relay.RtpRelay)
rt._selected["c1"] = "static"
desk = VideoPortDesk(rt, lambda: role == "flies", desks)
assert desk.open()
if role == "flies":
    desk.url_for({"id": "c1"})
    assert "c1" in rt._relays
if role == "opens":
    desk.url_for({"id": "c1"})
    print("picture" if "c1" in rt._relays else "no picture", flush=True)
    rt.stop()
    sys.exit(0)
print("ready", flush=True)
QTimer.singleShot(30000, app.quit)
app.exec()
"""


def _station(port, role, desks):
    return subprocess.Popen(
        [sys.executable, "-c", STATION, str(port), role, desks],
        cwd=Path(__file__).parent,
        stdout=subprocess.PIPE,
        text=True,
        encoding="utf-8",
    )


@pytest.mark.parametrize("first, second_gets", [("rests", "picture"), ("flies", "no picture")])
def test_the_station_at_rest_gives_the_port_and_the_one_in_flight_keeps_it(first, second_gets):
    start = 24600 + os.getpid() % 200 * 20
    base = next(p for p in range(start, start + 1000, 10) if all(pv.port_free(p + n) for n in range(6)))
    desks = f"{base + 2},{base + 3}"
    one = _station(base, first, desks)
    try:
        assert one.stdout.readline().strip() == "ready"
        two = _station(base, "opens", desks)
        assert two.communicate(timeout=60)[0].strip() == second_gets
        assert one.poll() is None and not (first == "flies" and pv.port_free(base)), "the first keeps its own"
    finally:
        one.kill()
        one.communicate()


def test_startup_asks_the_desk():
    from source_text import startup_text

    source = startup_text()
    assert "v.push_resolver = video_port_desk.url_for" in source
    assert "VideoPortDesk(connections, lambda: rt.account.inFlight)" in source
