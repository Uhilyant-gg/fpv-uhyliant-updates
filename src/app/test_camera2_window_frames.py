"""«Камера 2 · USB» really shows its frames (bench 2.1.46, 2026-12-22: 25 pictures a second came for two whole flights, the
window showed none). The real relay, camera_thermal, window and player: the camera's packets go in, the frames in the
window are counted. The cause was a port: Windows gave the station's own forwarding socket (or the main video's) the
very port the window's player needed, FFmpeg failed every open («bind failed») and the window kept the same port."""

import json
import os
import socket
import subprocess
import sys
from pathlib import Path

import pytest

import push_video as pv

HERE = Path(__file__).resolve().parent
TOOLS = HERE.parents[1] / "tools"

SCRIPT = r"""
import json, os, socket, sys, tempfile, threading, time
from pathlib import Path
from PySide6.QtCore import QObject, QUrl, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuick import QQuickItem  # noqa: F401 - the window as a QQuickWindow

sys.path.append(sys.argv[1])
steal, cannot = sys.argv[2] == "steal", sys.argv[2] == "cannot"
app = QGuiApplication(sys.argv[:1])
import camera_thermal
import low_latency_player  # noqa: F401
import rtp_relay
from extra_windows import THERMAL_ID, ExtraWindowsRuntime
from test_camera_thermal import _free_pair
from virtual_camera import video

port = _free_pair()
relay = rtp_relay.RtpRelay(port, 0)
assert relay.start()

class Devices(QObject):
    changed = Signal()
    activeId = "cam"
    activeStreams = []

class Workspace(QObject):
    changed = Signal()
    state = {}

class Pip(QObject):
    changed = Signal()
    available = streamOn = True
    cannotWhy = (
        "не надсилає: ця USB-камера дає лише H264: потрібна камера або карта захоплення з форматом YUYV, NV12 чи MJPG"
    )
    def set_shown(self, on):
        pass

class Connections:
    def relay_for(self, camera):
        return relay

tmp = Path(tempfile.mkdtemp())
wins = ExtraWindowsRuntime(Devices(), Workspace(), tmp / "w.json")
thermal = camera_thermal.ThermalRuntime(Devices(), Connections(), tmp / "push", look_ms=0)
thermal.pip = Pip()
if not cannot:
    Pip.cannotWhy = ""
wins.attach_thermal(thermal)
thief = None
if steal:  # another program (or another part of the station) takes the window's port before its player does
    choose = camera_thermal.pv.free_loopback_port
    def chosen():
        global thief
        found = choose()
        if thief is None:
            thief = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            thief.bind(("0.0.0.0", found + 1))
        return found
    camera_thermal.pv.free_loopback_port = chosen

stop = threading.Event()
def camera():
    clip = video.Clip()
    out = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    out.bind(("127.0.0.1", 0))
    seq = {97: 0, 99: 0}
    for n in range(100000):
        while stop.is_set():
            time.sleep(0.05)
        frame = clip.frames[n % len(clip.frames)]
        pieces = [p for nal in frame for p in video.payload_pieces(nal, clip.codec)]
        for step, kind in ((0, 97), (1, 99))[: 1 if cannot else 2]:
            for i, piece in enumerate(pieces):
                packet = video.rtp_packet(piece, seq[kind], n * 3000, i == len(pieces) - 1, kind, kind)
                out.sendto(packet, ("127.0.0.1", port + step))
                seq[kind] += 1
        time.sleep(1 / 30)

thermal._look()
threading.Thread(target=camera, daemon=True).start()
silent = sys.argv[2] == "detached"
if silent:
    stop.set()
while not cannot and not silent and thermal._packets < 3:  # its pictures come already, as after a reconnect
    time.sleep(0.01)

engine = QQmlApplicationEngine()
context = engine.rootContext()
context.setContextProperty("extraWindows", wins)
context.setContextProperty("station", {"videoSharpen": False, "osdSourceMode": "station", "osdFontColor": "white",
    "osdOutline": True, "alertThresholds": {}, "osdElements": {}, "osdEnabledElements": [], "osdPosition": "",
    "osdMarks": [], "osdOpacity": 1, "osdScale": 1})
engine.loadData(b'''
import QtQuick
import QtQuick.Window
Window {
 width: 1200; height: 600; visible: true
 Item {
  anchors.fill: parent
  Repeater {
   model: 3
   ExtraVideoWindow { slot: index; win: extraWindows.windows[index] || ({}); baseZ: 30 + index * 4 }
  }
 }
}
''', QUrl.fromLocalFile(str(Path.cwd() / "probe.qml")))
assert engine.rootObjects(), "the window loads"
wins.restoreSession()  # the flight screen opens: camera 2's window comes by itself
shown, end = 0, time.monotonic() + (3 if cannot or silent else 15)
while time.monotonic() < end and shown < 10:
    app.processEvents()
    time.sleep(0.005)
    slot = wins._thermal_index()
    shown = wins._fps.get(slot, 0) if slot >= 0 else 0
def items(item):
    yield item
    for child in item.childItems():
        yield from items(child)
root = engine.rootObjects()[0]
dim = lambda: [i for i in items(root.contentItem()) if i.objectName() == f"extraFrozen{slot}" and i.isVisible()]
if sys.argv[2].startswith("freeze"):
    assert not dim(), "a picture that comes is not dimmed"
    stop.set()
    if sys.argv[2] == "freeze-paused":
        Pip.pauseWhy = "пауза — камера гаряча"
    wins.changed.emit()
    end = time.monotonic() + 6
    while time.monotonic() < end and not dim():
        app.processEvents()
        time.sleep(0.005)
    assert dim(), "the last picture is dimmed"
if silent:  # moved to its own Windows window, and no picture has come
    wins.setDetached(slot, True)
    app.processEvents()
    from low_latency_player import LowLatencyPlayer
    for player in {p for i in items(root.contentItem()) for p in i.findChildren(LowLatencyPlayer)}:  # its stream could not be opened
        player.stop()
    for _ in range(10):
        app.processEvents()
        time.sleep(0.005)
    own = next(w for w in app.topLevelWindows() if w is not root and w.isVisible())
    print(json.dumps({"window": slot, "marks": [], "own": [i.property("text") for i in items(own.contentItem())
        if i.objectName() == f"extraDetachedWhy{slot}" and i.isVisible()]}))
    sys.stdout.flush()
    os._exit(0)
seen = [i for i in items(root.contentItem()) if i.objectName().startswith("extraNoPicture") and i.isVisible()]
window = next(i for i in items(root.contentItem()) if i.objectName() == f"extraWindowFrame{slot}")
said = [[i.property("text"), window.x() <= i.x() and i.x() + i.width() <= window.x() + window.width()] for i in seen]
if os.environ.get("UH_SHOT"):
    root.grabWindow().save(os.environ["UH_SHOT"])
marks = [i.objectName() for i in items(root.contentItem()) if i.objectName() == "landingMarkerCross" and i.isVisible()]
print(json.dumps({"said": said, "marks": marks, "window": wins._thermal_index(), "shown": shown, "packets": thermal._packets, "port": thermal._dest[1],
    "sender": thermal._sock.getsockname()[1], "thief": thief.getsockname()[1] if thief else 0}))
sys.stdout.flush()
os._exit(0)
"""


def run_window(case):
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", PYTHONPATH=str(HERE), PYTHONIOENCODING="utf-8")
    out = subprocess.run(
        [sys.executable, "-c", SCRIPT, str(TOOLS), case], cwd=HERE, env=env, capture_output=True, timeout=60
    )
    text = out.stdout.decode("utf-8", "replace").strip().splitlines()
    assert text, out.stderr.decode("utf-8", "replace")[-2000:]
    got = json.loads(text[-1])
    assert got["window"] >= 0, got
    assert got["marks"] == [], "no landing prediction: no «+» in the middle of the window"
    return got


def test_the_window_says_why_camera_2_cannot_send():
    """Bench 2.1.46: a USB camera we cannot take; its window was black, the reason stood only in the ⚙."""
    got = run_window("cannot")
    assert got["packets"] == 0 and got["shown"] == 0
    [(said, inside)] = got["said"]
    assert said.startswith("не надсилає: ця USB-камера дає лише H264") and inside, "once, and it fits the window"


def test_a_window_on_the_second_monitor_says_there_is_no_picture():
    """Interface audit 2.1.52: on its own Windows window it was only black."""
    assert run_window("detached")["own"] == ["немає сигналу · відновлюю"]


@pytest.mark.parametrize("case", ["plain", "steal"])
def test_the_window_shows_camera_2s_frames(case):
    got = run_window(case)
    assert got["packets"] > 0 and got["shown"] >= 10, got
    assert got["said"] == [], "nothing is written over a picture that comes"
    if case == "steal":
        assert got["thief"] not in (got["port"], got["port"] + 1), "the window moved to a port of its own"


@pytest.mark.parametrize(
    "case, text", [("freeze", "картинка стоїть · чекаю нову"), ("freeze-paused", "пауза — камера гаряча")]
)
def test_a_picture_that_stands_still_is_never_shown_as_live(case, text):
    """Bench 2.1.48, bug 3: camera 2 paused for 15 s and its window showed the last picture as if it were live."""
    got = run_window(case)
    assert got["said"] == [[text, True]], got


def test_a_port_held_on_this_pc_only_is_not_free():
    """The main video's sender sits on 127.0.0.1; Windows let a check of 0.0.0.0 pass, so camera 2's window got the
    sender's own port (the owner's flight 19:30: 65488 for the main video, 65490 for camera 2)."""
    for _ in range(40):
        main = pv.free_loopback_port()
        sender = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sender.bind(("127.0.0.1", 0))
        try:
            assert main and not pv.pair_is_free(sender.getsockname()[1])
            second = pv.free_loopback_port()
            assert sender.getsockname()[1] not in (second, second + 1)
        finally:
            sender.close()


def test_camera_2s_sender_has_its_port_before_the_windows_is_chosen(tmp_path):
    from camera_thermal import ThermalRuntime
    from test_camera_thermal import Connections, Devices

    rt = ThermalRuntime(Devices(), Connections(), tmp_path, look_ms=0)
    for _ in range(20):
        rt._open_output("cam")
        own = rt._sock.getsockname()[1]  # an unbound socket has none: Windows would give it one at the first packet
        assert own and own not in (rt._dest[1], rt._dest[1] + 1)


def test_the_window_gets_a_new_port_only_when_its_own_is_taken(tmp_path):
    from camera_thermal import ThermalRuntime
    from test_camera_thermal import Connections, Devices

    rt = ThermalRuntime(Devices(), Connections(), tmp_path, look_ms=0)
    rt._look()
    first = rt.url
    assert not rt.renew() and rt.url == first, "its port is free: the player just opens it again"
    thief = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    thief.bind(("127.0.0.1", rt._dest[1]))
    try:
        assert rt.renew() and rt.url != first
    finally:
        thief.close()


def test_a_window_without_a_port_gets_one_at_the_next_look(tmp_path, monkeypatch):
    from camera_thermal import ThermalRuntime
    from test_camera_thermal import Connections, Devices

    rt = ThermalRuntime(Devices(), Connections(), tmp_path, look_ms=0)
    with monkeypatch.context() as m:
        m.setattr(pv, "free_loopback_port", lambda: 0)
        rt._look()
    assert rt.url == ""
    rt._look()
    assert rt.url.endswith(".sdp")
