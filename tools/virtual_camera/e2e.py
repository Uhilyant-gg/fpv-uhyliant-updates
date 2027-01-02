"""The station's own modules against the virtual camera, end to end (no station window, no hardware):

search → «Додавання камери» (owner, 2026-12-05, option «А»): the camera starts with the official OpenIPC firmware's
behaviour (2026-12+: no factory password; «Перше налаштування камери»: a person — here this script — saves the
station's password on its page) → the window checks the camera (not flashed by this station: nothing installed, ONE
question «прошити Uhiles») → Uhiles, the only firmware the station works with (owner, 2026-12-08), from the camera's
own test image (virtual_camera_link, never offered for real hardware) over the network (the station's key, the id
and a token in U-Boot first) → keys only, preparation (the station's signed mark, id, the image's agent/guard/
«forget» checked) → Waybeam's push to the station → the agent's bridge → the flight controller found on the camera's
UART, its data through the agent → controls over IP (also with loss on the control path) → power off/on (the camera
forgets the station's address) → the PC changes network (uh-meet) → «Оновити» → «Втрачено» → factory reset.

    python tools/virtual_camera/e2e.py --host 172.20.131.76      (the camera already runs: start.ps1 / sudo)

The camera is reset to the factory state first. Needs the station's dependencies (PySide6, paramiko).
"""

from __future__ import annotations

import argparse
import json
import os
import socket
import struct
import sys
import tempfile
import time
import urllib.parse
import urllib.request
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "src" / "app"
CLIP = Path(__file__).with_name("flight.h265")  # what the camera sends (video.DEFAULT_CLIP)
ADMIN_PORT = 8099
DEVICE_ID = "vcam01"


class Admin:
    """The virtual camera's control port (power, reset, link quality, what reached the flight controller)."""

    def __init__(self, host):
        self.base = f"http://{host}:{ADMIN_PORT}"
        self._open = urllib.request.build_opener(urllib.request.ProxyHandler({})).open

    def state(self) -> dict:
        with self._open(self.base + "/vcam/state", timeout=10) as r:
            return json.loads(r.read())

    def cmd(self, text) -> str:
        request = urllib.request.Request(self.base + "/vcam/cmd", data=text.encode("utf-8"), method="POST")
        with self._open(request, timeout=120) as r:
            return r.read().decode("utf-8")

    def events(self) -> list:
        """What happened on the camera (logins, SSH commands, HTTP), newest last; each with its wall-clock time."""
        with self._open(self.base + "/vcam/events", timeout=10) as r:
            return json.loads(r.read())


# --- small stand-ins for the station's other objects (only what the modules under test touch) --------------
def make_fakes():
    from PySide6.QtCore import QObject, Signal

    class Devices(QObject):
        changed = Signal()

        def __init__(self, host):
            super().__init__()
            self.activeId = ""
            self.items = [
                {
                    "id": DEVICE_ID,
                    "deviceGroup": "01",
                    "onboardingState": "found",  # a search saved it: it waits for «Додати»
                    "host": host,
                    "displayName": "Віртуальна камера",
                    "openipcIdentity": {},
                }
            ]

        def _item(self, did):
            return next(x for x in self.items if x["id"] == did)

        def mark_prepared(self, did, info):
            self._item(did)["openipcIdentity"] = dict(self._item(did)["openipcIdentity"], prepared=dict(info))
            self._item(did)["onboardingState"] = "ready"
            self.changed.emit()

        def unprepare(self, did):
            self._item(did)["openipcIdentity"].pop("prepared", None)

        def set_onboarding(self, did, state):
            self._item(did)["onboardingState"] = state
            self.changed.emit()

        def note_camera_identity(self, did, mac="", macs=(), prepared=None, chip=""):
            ident = self._item(did)["openipcIdentity"]
            ident.update(mac=mac, macs=list(macs))
            if prepared and isinstance(ident.get("prepared"), dict):
                ident["prepared"].update(prepared)

        def adopt_id(self, did, other):
            raise AssertionError("adopt_id: the virtual camera had another station's id")

        def take_host(self, did, host, other=""):
            if other:
                raise AssertionError("take_host: the virtual camera had another saved camera's id")
            self._item(did)["host"] = host  # found again at another address after a flash (camera_add._take)
            self.changed.emit()

        def archive(self, did, reason, details):
            self._item(did).update(archived=True, archiveInfo=dict(details, reason=reason))
            return True

        def update_archive_info(self, did, **values):
            self._item(did).setdefault("archiveInfo", {}).update(values)

    class Vault:
        available = True

        def __init__(self):
            self.data = {}

        def get(self, key):
            return self.data.get(key)

        def put(self, key, value):
            self.data[key] = bytes(value)

        def delete(self, key):
            self.data.pop(key, None)

    class Connections:
        def __init__(self, host):
            self.host = host
            self.forgotten = []

        def control_host(self, device):
            return self.host

        def _host(self, device, kind):
            return ""

        def forget_push_port(self, device):
            self.forgotten.append(device)

    class FcLink:
        def __init__(self):
            self.link = {}

        def _link(self):
            return self.link

    class Actions:
        via = "script"

        def __init__(self):
            self.channels = [1500, 1500, 1000, 1500, 1000, 1000, 1000, 1000]
            self.feeding = None

        def channelsAge(self):
            return 0.01

        def setFeeding(self, on):
            self.feeding = on

    class Telemetry:
        telemetry = {"armed": False}

    return Devices, Vault, Connections, FcLink, Actions, Telemetry


class Run:
    def __init__(self, host, log=print):
        self.host, self.log = host, log
        self.admin = Admin(host)
        self.failed: list[str] = []
        self.passed = 0
        self.gc = (
            None  # main_thread_gc: this harness mostly sleeps instead of running Qt's loop, so check() collects too
        )

    def check(self, name, ok, detail=""):
        if self.gc is not None:
            self.gc.tick()
        if ok:
            self.passed += 1
            self.log(f"  ✓ {name}")
        else:
            self.failed.append(name)
            self.log(f"  ✗ {name} {detail}")
        return ok

    def wait(self, what, timeout=10.0, every=0.2):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            value = what()
            if value:
                return value
            time.sleep(every)
        return what()


def flat_white_middle(frame) -> bool:
    """The middle half of the picture is one flat white (luma > 230 at every sampled point)."""
    plane = frame.planes[0]
    data, stride, w, h = bytes(plane), plane.line_size, frame.width, frame.height
    return all(
        data[y * stride + x] > 230
        for y in range(h // 4 + 8, 3 * h // 4 - 8, 16)
        for x in range(w // 4 + 8, 3 * w // 4 - 8, 16)
    )


def claim_as_person(host, password) -> bool:
    """What a PERSON does on the camera's first-setup page (here: the virtual camera's stand-in page; the station
    itself never posts it): accepts the licence and saves the station's password."""
    import urllib.parse

    body = urllib.parse.urlencode({"accept": "1", "password": password, "password2": password}).encode()
    request = urllib.request.Request(f"http://{host}/setup", data=body, method="POST")
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(request, timeout=10) as answer:
            return answer.status < 400
    except OSError:
        return False


def _dtx_silence(heard):
    """One whole silence in the camera's sound: (arrival, RTP time, bytes, level dB) per packet. None until the sound,
    a quiet run of ≥2 s with DTX in it and the sound again have all come. «kbps» = what the silence costs on the link
    once DTX is on (from its first long pause, IP/UDP headers counted), «back_s» = how much later than its own place in
    the stream the first sound after it arrived."""
    rate, frame = 48000, 960
    base = heard[0][1]
    rows = [(at, ((ts - base) & 0xFFFFFFFF) / rate, size, level) for at, ts, size, level in heard]
    loud = [level > -30 for *_, level in rows]
    i = 0
    while i < len(rows):
        if loud[i]:
            i += 1
            continue
        j = i
        while j < len(rows) and not loud[j]:
            j += 1
        if i > 0 and j < len(rows) and rows[j - 1][1] - rows[i][1] >= 2.0:
            pauses = [k for k in range(i, j - 1) if rows[k + 1][1] - rows[k][1] >= 10 * frame / rate]
            if pauses:
                first = pauses[0]
                span = rows[j - 1][1] + frame / rate - rows[first][1]
                cost = sum(size + 28 for _, _, size, _ in rows[first + 1 : j])
                ahead = min(at - when for at, when, _, _ in rows[:j])
                return {
                    "kbps": round(cost * 8 / span / 1000, 2),
                    "silence_s": round(rows[j - 1][1] - rows[i][1], 2),
                    "packets": j - first - 1,
                    "back_s": round(rows[j][0] - rows[j][1] - ahead, 3),
                }
        i = j
    return None


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Станція проти віртуальної камери, від пошуку до «Втрачено»")
    parser.add_argument("--host", required=True, help="адреса віртуальної камери")
    parser.add_argument("--part", choices=PARTS, default="", help="лише ця частина (без неї - усе підряд)")
    args = parser.parse_args(argv)
    return 0 if run(args.host, part=args.part) else 1


def run(host, log=print, part="") -> bool:
    """Every step of PLAN in its order, or only those of one ``part`` (CI runs the parts side by side, each on its own
    camera; the steps both need run in both)."""
    if part and part not in PARTS:
        raise ValueError(f"no such part of the e2e: {part!r}, only {', '.join(PARTS)}")
    sys.path.insert(0, str(APP))
    from PySide6.QtCore import QCoreApplication

    QCoreApplication.instance() or QCoreApplication([])
    import main_thread_gc

    t = Run(host, log)
    # As the station (main.py): cycles freed only on this thread. The second and third CameraAgent of 10d0 freed by a
    # worker's collection left their timers behind: a segfault in the next processEvents (CI, 2026-12-17).
    t.gc = main_thread_gc.install(QCoreApplication.instance())
    c, took = SimpleNamespace(host=host), []
    for key, where, step in PLAN:
        if part and where not in (part, BOTH):
            continue
        since = time.monotonic()
        step(t, c)
        took.append(f"{key} {time.monotonic() - since:.0f}")
    log("\nСекунди кроків: " + ", ".join(took))
    log(f"Пройдено: {t.passed}, не пройдено: {len(t.failed)}")
    for name in t.failed:
        log(f"  ✗ {name}")
    return not t.failed


def step_factory(t, c):
    log = t.log
    log(
        "0. Камера в заводському стані (офіційна прошивка OpenIPC 2026-12: без заводського пароля) — з неї станція ставить Uhiles"
    )
    t.admin.cmd("відео втрати 0 затримка 0 тремтіння 0")
    t.admin.cmd("керування втрати 0 затримка 0 тремтіння 0")
    t.admin.cmd("скинути")
    state = t.admin.state()
    t.check("без пароля (чекає першого налаштування), без ID", not state["claimed"] and not state["cameraId"], state)


def step_search(t, c):
    import route_discovery

    host, log = c.host, t.log
    log("1. Пошук")
    import threading

    # The WSL / CI subnet is never swept: the search asks the camera's address directly, as for a saved address
    # or «Вказати IP».
    planned = route_discovery.plan_targets([], [], [host])
    t.check("пошук питає адресу камери", planned == [host], planned)

    found = route_discovery.attach_macs([route_discovery.fingerprint(host, threading.Event())])[0]
    t.check("станція впізнає OpenIPC", found["openipc"] and found["identityVerified"], found["evidence"])
    t.check("«чекає першого налаштування» (сторінка /setup.html)", found.get("setupRequired"), found["evidence"])
    t.check(
        "чип і сенсор з /metrics", found["identity"]["soc"] == "ssc30kq" and found["identity"]["sensor"] == "imx335"
    )


def agent_ask(agent, h, paths):
    """Requests to the camera's encoder through the station's queue (camera_agent: one at a time in the agent's bridge,
    a «busy» one sent again), driven on this thread: each one's waiter (status 0 = no answer)."""
    import threading

    from PySide6.QtCore import QCoreApplication

    waits = []
    for path in paths:
        waits.append({"event": threading.Event(), "status": 0, "body": "", "host": h})
        agent._send_encoder(path, waits[-1])
    end = time.monotonic() + 3 * len(paths)
    while not all(w["event"].is_set() for w in waits) and time.monotonic() < end:
        time.sleep(0.02)
        QCoreApplication.processEvents()  # the queue's timers (no answer, «busy» sent again)
        agent._read_answers()
    return waits


def _port_pair(ip):
    """Two sockets on ``ip``: an even port and the one after it (the station's push port and its second stream's)."""
    import random

    for _ in range(200):
        port = random.randrange(30000, 40000, 2)
        a, b = socket.socket(socket.AF_INET, socket.SOCK_DGRAM), socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            a.bind((ip, port))
            b.bind((ip, port + 1))
            return a, b
        except OSError:
            a.close()
            b.close()
    raise RuntimeError("no free port pair")


def _count_type(sock, payload_type, seconds):
    """(packets of this RTP type, all packets) read on ``sock`` for ``seconds``."""
    end, hits, total = time.monotonic() + seconds, 0, 0
    while time.monotonic() < end:
        sock.settimeout(max(0.01, end - time.monotonic()))
        try:
            data, _ = sock.recvfrom(65536)
        except OSError:
            continue
        total += 1
        if len(data) > 12 and data[1] & 0x7F == payload_type:
            hits += 1
    return hits, total


def _pictures(sock, payload_type, seconds):
    """Pictures (distinct RTP times) of this type read on ``sock`` for ``seconds``."""
    end, times = time.monotonic() + seconds, set()
    while time.monotonic() < end:
        sock.settimeout(max(0.01, end - time.monotonic()))
        try:
            data, _ = sock.recvfrom(65536)
        except OSError:
            continue
        if len(data) > 12 and data[1] & 0x7F == payload_type:
            times.add(data[4:8])
    return len(times)


def run_ours_second_stream(t, host, agent, receiver, side):
    """10c++. The USB camera as its own stream (owner 2026-12-16): asked by the station (``stream=1``), sent from its
    own socket to the video's port + 1, NEVER on the video's own port (an older station took it for video: a broken
    picture, 2026-12-16), slowed to 5 pictures/s for a weak link (the agent's ``level=0``) or a busy processor, never
    paused (owner 2026-12-24), and back; stopped only by an overheated chip."""
    t.log("10c++. USB-камера окремим потоком: лише на порт відео + 1, сповільнення для слабкого каналу")
    bridge = AgentBridge(agent)
    t.admin.cmd("usb yuyv")
    st = bridge.encoder_json(host, "/api/v1/pip?stream=1&pdelta=1") or {}
    t.check("камера бачить граббер і шле його окремим потоком", (st.get("stream") or {}).get("on") is True, st)
    t.check(
        "у відповіді — список USB-пристроїв і пресет (≤ 1400 байт через агента)",
        (st.get("devices") or [{}])[0].get("kind") == "grabber" and st.get("preset") == "auto",
        st,
    )
    got, total = _count_type(side, 99, 2.0)
    t.check("другий потік (тип 99) приходить на порт відео + 1", got >= 10 and got == total, (got, total))
    wrong, video = _count_type(receiver, 99, 1.5)
    t.check("на порт основного відео — жодного пакета другого потоку", wrong == 0 and video > 0, (wrong, video))
    bridge.encoder_json(host, "/api/v1/pip?level=0")
    _count_type(side, 99, 0.3)  # what was on its way
    slowed = _pictures(side, 99, 2.0)
    _, video = _count_type(receiver, 99, 0.5)
    t.check("слабкий канал: другий потік ≈5 к/с, не пауза; основне відео йде", 7 <= slowed <= 13 and video > 0, slowed)
    bridge.encoder_json(host, "/api/v1/pip?level=3")
    _count_type(side, 99, 0.3)
    back = _pictures(side, 99, 1.5)
    t.check("канал добрий: усі кадри другого потоку повертаються самі", back >= 25, back)
    # A USB camera with MJPG only (owner 2026-12-22): decoded on the camera, its CPU and heat first.
    t.admin.cmd("usb mjpg важко")
    st = bridge.encoder_json(host, "/api/v1/pip") or {}
    usb, stream = st.get("usb") or {}, st.get("stream") or {}
    t.check(
        "камера 2 лише з MJPG: тепловізор іде потоком, видно, що він дає",
        usb.get("format") == "MJPG" and stream.get("on") is True and (st.get("offers") or {}).get("32c9:2004"),
        st,
    )
    got, _ = _count_type(side, 99, 1.5)
    t.check("його картинка приходить на порт відео + 1", got >= 5, got)
    t.admin.cmd("usb mjpg зайнято")
    st = bridge.encoder_json(host, "/api/v1/pip") or {}
    _count_type(side, 99, 0.3)
    slowed = _pictures(side, 99, 2.0)
    _, video = _count_type(receiver, 99, 1.0)
    t.check(
        "процесор камери зайнятий: камера 2 сповільнена до ≈5 к/с, не пауза; основне відео йде",
        7 <= slowed <= 13 and video > 0 and st.get("slow") == "cpu",
        (slowed, video, st.get("slow"), st.get("mjpg")),
    )
    t.admin.cmd("usb mjpg жар")
    st = bridge.encoder_json(host, "/api/v1/pip") or {}
    _count_type(side, 99, 0.3)
    stopped, _ = _count_type(side, 99, 1.0)
    _, video = _count_type(receiver, 99, 1.0)
    t.check(
        "камера перегріта: зупинено лише камеру 2, основне відео йде",
        stopped == 0 and video > 0 and st.get("slow") == "heat",
        (stopped, video, st.get("slow")),
    )
    bridge.encoder_json(host, "/api/v1/pip?stream=0")
    t.admin.cmd("usb")


USB_SEEN = {"card": ("534d:0021", "Камера 2 · USB"), "mjpg": ("32c9:2004", "Тепловізор · USB"), "": ("", "")}


class CameraTwo:
    """The station's own camera 2 (camera_pip) over the real bridge, its window opening and closing with the device as
    extra_windows does. It decides by itself what to ask of the camera: nothing here asks for the stream."""

    def __init__(self, agent, host):
        from camera_pip import CameraPip

        self.now, self.window = 0.0, True
        self.pip = CameraPip(
            SimpleNamespace(activeId=DEVICE_ID),
            SimpleNamespace(control_host=lambda camera: host),
            AgentBridge(agent),
            run_async=False,
            poll_ms=0,
            clock=lambda: self.now,
        )
        self.pip.thermal = SimpleNamespace(
            can_receive=lambda camera: True, port_step=lambda camera: 1, live=True, fps=25.0, kbps=400, breaks=0
        )
        self.pip.changed.connect(self._windows)

    def _windows(self):
        self.pip.set_shown(self.window and self.pip.available)

    def look(self, times=2):
        """The station's looks, 3 s apart in the flight."""
        for _ in range(times):
            self.now += 3
            self.pip.refresh()

    def is_the(self, kind) -> bool:
        """Everything the pilot reads of camera 2 is of this device, nothing of another one."""
        pip, (dev, label) = self.pip, USB_SEEN[kind]
        texts = " ".join((pip.deviceName, pip.usbInfo, pip.summary, pip.message, pip.cannotWhy))
        return (pip.deviceId, pip.label, pip.cannotWhy) == (dev, label, "") and ("MJPG" in texts) is (kind == "mjpg")

    def said(self) -> dict:
        pip = self.pip
        return {k: getattr(pip, k) for k in ("deviceId", "label", "usbInfo", "summary", "message", "sending", "held")}


def run_ours_usb_swap(t, host, own_ip, port, agent, fly):
    """12+. Camera 2 swapped in flight (owner 2026-12-22: «камера має працювати і з uvc і з картою захоплення,
    оприділяти автоматично»): a capture card, a USB camera with MJPG only, the card again, with a gap and without one,
    with camera 2's window open and closed. Nothing is touched at the station; the controls and the video go on."""
    t.log("12+. Камера 2 міняється в польоті: карта захоплення, USB-камера лише з MJPG, знову карта")
    video, second = (socket.socket(socket.AF_INET, socket.SOCK_DGRAM) for _ in range(2))
    try:
        video.bind((own_ip, port))
        second.bind((own_ip, port + 1))
        for sock in (video, second):
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 8 << 20)
        two = CameraTwo(agent, host)

        def flown() -> dict:
            """A second of flight: what came of camera 2, of the main video, what the flight controller got."""
            _count_type(second, 99, 0.3)  # what was on its way
            _count_type(video, 99, 0.05)
            before = t.admin.state()["fc"]["frames"]
            fly(1.0)
            frames = t.admin.state()["fc"]["frames"] - before
            return {
                "камера 2": _count_type(second, 99, 0.3)[0],
                "відео": _count_type(video, 99, 0.3)[1],
                "пульт": frames,
            }

        def calm(got) -> bool:
            return got["відео"] > 0 and got["пульт"] > 20

        for kind, text in (
            ("card", "карту захоплення ввімкнено"),
            ("", "карту вийнято"),
            ("mjpg", "замість неї USB-камера лише з MJPG"),
            ("", "USB-камеру вийнято"),
            ("card", "знову карта"),
            ("mjpg", "одразу USB-камера, станція не бачила перерви"),
            ("card", "одразу карта"),
        ):
            t.admin.cmd(f"usb {kind}")
            two.look()
            got = flown()
            t.check(
                f"{text}: станція сама показує лише її, основне відео й керування йдуть",
                two.is_the(kind) and (got["камера 2"] >= 5) is bool(kind) and calm(got),
                (two.said(), got),
            )
        two.window = False
        two.pip.set_shown(False)
        t.admin.cmd("usb mjpg")
        two.look()
        got = flown()
        t.check(
            "вікно камери 2 закрите: пристрій замінено, а камера його не шле",
            two.pip.deviceId == USB_SEEN["mjpg"][0] and two.pip.held and got["камера 2"] == 0 and calm(got),
            (two.said(), got),
        )
        two.window = True
        two.pip.set_shown(True)
        two.look(1)
        got = flown()
        t.check(
            "вікно відкрито: одразу картинка нового пристрою",
            two.is_the("mjpg") and got["камера 2"] >= 5 and calm(got),
            (two.said(), got),
        )
    finally:
        video.close()
        second.close()


def run_ours_usb_after_power_on(t, host, agent, kind, text):
    """Whichever device the camera was powered on with: the station's first looks find it and have it sent."""
    two = CameraTwo(agent, host)
    two.look()
    t.check(
        f"камеру ввімкнено, а в неї вставлено {text}: камера 2 йде сама",
        two.is_the(kind) and two.pip.sending,
        two.said(),
    )


class AgentBridge:
    """camera_agent.encoder_json, but read on this thread (the e2e drives the agent by hand)."""

    def __init__(self, agent):
        self.agent = agent

    def runs_ours_at(self, h):
        return self.agent.runs_ours_at(h)

    def encoder_json(self, h, path):
        return self.encoder_json_many(h, [path])[0]

    def encoder_json_many(self, h, paths):
        """Several requests at the same moment through the station's queue: each one's JSON answer."""
        out = []
        for wait in agent_ask(self.agent, h, paths):
            if not wait["status"]:
                out.append(None)
                continue
            try:
                data = json.loads(wait["body"] or "{}")
            except ValueError:
                out.append({"httpStatus": wait["status"]})
                continue
            data["httpStatus"] = wait["status"]
            out.append(data)
        return out


def run_ours_zone(t, host, devices, connections, agent, shell, login):
    """10d++++. «Захват цілі» with the camera (owner 2026-12-16): the station's CameraZone through the real agent — the
    old «Зона» window kept on by the camera is switched off, «Точка на екрані»'s right click gives the camera the ROI
    place (``pt``) and the next right click releases it, also when both go through the agent's one-at-a-time bridge."""
    from PySide6.QtCore import QObject, Signal

    import camera_zone

    log = t.log
    log("10d++++. Захват цілі: «Зона» вимкнена, «Точка на екрані» — покращення якості в рамці")

    class Tracker(QObject):
        changed = Signal()

        def __init__(self):
            super().__init__()
            self.x, self.y, self.following, self.lost = 0.5, 0.5, True, False
            self.searchable = True

        def aim(self, x, y):
            pass

        def setShown(self, *a):
            pass

        def clearShown(self):
            pass

    bridge = AgentBridge(agent)

    def ask():
        return bridge.encoder_json(host, camera_zone.PATH) or {}

    bridge.encoder_json(host, camera_zone.PATH + "?enabled=1&roi=-6")  # kept the old window on and the ROI (≤ 2.1.30)
    tracker = Tracker()
    zone = camera_zone.CameraZone(devices, connections, bridge, tracker=tracker, run_async=False, poll_ms=0)
    zone.refresh()
    st = ask()
    t.check(
        "станція бачить API камери і вимикає старе вікно «Зони» та ROI",
        zone.available and st.get("enabled") is False and st.get("roi") == 0,
        st,
    )
    zone.setMode("point")
    zone.click(0.3, 0.7)
    st = ask()
    t.check(
        "«Точка на екрані»: правий клік ставить рамку, якість кадру камера не чіпає (без ROI), вікна немає",
        zone.hasTarget
        and zone.kind == "point"
        and st.get("pt") is None
        and st.get("roiOn") is False
        and st.get("active") is False,
        st,
    )
    t.check("у «Точці» трекер станції не працює", not zone.wants_tracking())
    zone.click(0.5, 0.5)
    st = ask()
    t.check("ще один правий клік відпустив точку: камера її забула", not zone.hasTarget and st.get("pt") is None, st)
    answers = bridge.encoder_json_many(host, [camera_zone.PATH + "?pt=1&x=5000&y=5000", camera_zone.PATH + "?off=1"])
    t.check(
        "точка і «відпустити» одночасно: обидва застосовано по черзі (без 503)",
        all(a and a.get("httpStatus") == 200 for a in answers) and ask().get("pt") is None,
        answers,
    )


def run_ours_picture(t, host, devices, connections, agent, shell, login):
    """10d++. «Картинка» (owner, 2026-12-09): the station's CameraPicture through the real agent: what the camera has,
    live changes, kept on the camera, and the saved look sent again to a camera that lost it."""

    import camera_picture

    log = t.log
    log("10d++. Картинка: яскравість, контраст, насиченість, витримка, мерехтіння, 3DNR, WDR")

    Bridge = lambda: AgentBridge(agent)  # noqa: E731

    def ask(path):
        return Bridge().encoder_json(host, path) or {}

    def shutter():
        return (ask(camera_picture.SHUTTER_GET).get("data") or {}).get("value")

    def hz():
        return ask(camera_picture.FLICKER).get("hz")

    store = Path(tempfile.mkdtemp(prefix="vcam-picture-")) / "camera-picture.json"
    pic = camera_picture.CameraPicture(devices, connections, Bridge(), store_path=store, run_async=False, poll_ms=0)
    pic.watch(DEVICE_ID)
    st = pic.stateFor(DEVICE_ID)
    t.check("станція бачить усі налаштування картинки камери", st.get("keys") == list(camera_picture.KEYS), st)
    for key, value in (("brightness", 62), ("saturation", 150), ("nr3d", 0), ("shutter", 2000)):
        pic.set(DEVICE_ID, key, value)
    st = pic.stateFor(DEVICE_ID)
    t.check("зміни застосовано без помилок", st.get("message") == "" and not st.get("busy"), st)
    with shell(host, *login) as session:
        _, files = session.run("cat /etc/uhpicture.conf")
    t.check(
        "камера зберегла картинку (uhpicture.conf)",
        "brightness=62" in files and "saturation=48" in files and "nr3d=0" in files,
        files,
    )
    t.check(
        "найдовша витримка 1/500 у Waybeam",
        shutter() == 2000,
    )
    # Someone put the camera back on its own look (and lamps on 60 Hz): the station sends its saved choices again when
    # it comes back, and anti-flicker 50 Hz, which is no choice any more (owner, 2026-12-10).
    for path in ("/api/v1/picture?brightness=auto", "/api/v1/picture?nr3d=auto", "/api/v1/flicker?hz=60"):
        ask(path)
    pic.unwatch()
    again = camera_picture.CameraPicture(devices, connections, Bridge(), store_path=store, run_async=False, poll_ms=0)
    again.tick()
    st = ask(camera_picture.PICTURE)
    t.check(
        "збережену картинку повернуто на камеру",
        st.get("brightness") == {"v": 62, "max": 100, "auto": False}
        and (st.get("nr3d") or {}).get("on") is False
        and hz() == "50",
        st,
    )
    # «Ніч» (Тести 2.1.3: the filter clicked, the picture stayed in colour): the station's CameraNight through the
    # agent — the filter, then the ISP's colour-to-grey, said only once the camera confirms it.
    import camera_night

    def night_call(h, path):
        wait = agent_ask(agent, h, [path])[0]
        return {"state": "applied" if 200 <= wait["status"] < 300 else "failed"}

    night = camera_night.CameraNight(devices, connections, night_call, Bridge().encoder_json, run_async=False)
    night.setNight(True)
    t.check(
        "«Ніч»: шторка + чорно-біла картинка, станція каже це лише після камери",
        night.mode == "night"
        and (ask(camera_picture.PICTURE).get("mono") or {}).get("on") is True
        and night.message == "Ніч: шторку прибрано, картинка чорно-біла",
        night.message,
    )
    night.setNight(False)
    t.check(
        "«День»: колір повернувся",
        (ask(camera_picture.PICTURE).get("mono") or {}).get("on") is False and "кольорова" in night.message,
        night.message,
    )
    again.resetAll(DEVICE_ID)
    st = ask(camera_picture.PICTURE)
    t.check(
        "«Як у камери»: усе знову авто, 3DNR вимкнений (станція), 50 Гц, витримка камери",
        all((st.get(k) or {}).get("auto") for k in ("brightness", "contrast", "saturation", "wdr"))
        and (st.get("nr3d") or {}).get("auto") is False
        and (st.get("nr3d") or {}).get("on") is False
        and hz() == "50"
        and shutter() == 0,
        st,
    )


def run_auto_handover(t, presets, pump, encoder):
    """10d+++ (Starlink proposal 6, owner 2026-12-11): a satellite handover (the video stops 0.5–1 s, then a few seconds
    of the gap's losses) must not lower «Авто»; loss that goes on does. The camera's agent decides (uhagent.c
    AU_SHORT_BAD, VP_LINK_OUT_MS), the station masks a ping measured across the pause (video_presets.agent_report)."""
    good = {"lossPct": 0, "jitterMs": 1, "latencyMs": 20, "lost": False, "held": False}
    presets.choose("1")
    lowest = [10**9]
    before = 0

    def watch(seconds, report):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            pump(0.5, report)
            lowest[0] = min(lowest[0], int(encoder().get("bitrate") or 10**9))

    for gap in (0.5, 1.0):
        pump(11, good)  # the link clean ≥ AU_CLEAN_BEFORE 10 s (Starlink: handovers are ≥15 s apart)
        before = before or int(pump(0.5, good).get("bitrateKbps") or 0)
        lowest[0] = 10**9
        time.sleep(gap)  # nothing from the station: the handover
        # The owner's drone, 2026-12-11 21:50: 14 %, 10.8 %, 3.5 % in three 1-s windows, the ping 1007 ms after it
        # (each pump is ~0.5 s: these are under 3 s of lossy reports, as three of the station's 1-s figures).
        watch(0.9, {**good, "held": True, "lossPct": 14, "latencyMs": 1007})
        watch(0.9, {**good, "lossPct": 10.8, "latencyMs": 1007})
        watch(0.4, {**good, "lossPct": 3.5, "latencyMs": 1007})
        watch(3, {**good, "latencyMs": 1007})
    after = int(pump(0.5, good).get("bitrateKbps") or 0)
    t.check(
        "перемикання супутника (відео стоїть 0,5 і 1 с, потім втрати й пінг 1007 мс): «Авто» не знизило якість",
        before > 0 and after >= before and lowest[0] >= min(before, after) * (100 - 35) // 100,
        (before, after, lowest[0], encoder()),
    )
    watch(6, {**good, "lossPct": 10})
    lowered = int(pump(0.5, {**good, "lossPct": 10}).get("bitrateKbps") or 0)
    t.check(
        "втрати тривають 6 с: «Авто» знижує, як і раніше",
        0 < lowered < after,
        (after, lowered),
    )


def run_auto_no_video(t, presets, pump, encoder):
    """10d+++ («Авто» на камері, owner 2026-12-15): the station still talks to the camera, but its video is lost (or
    its figures stop): the camera cannot see the link and steps down by itself, one step every 2 s after 3 s, never
    at once to the lowest and never to nothing (uhagent.c AU_QUIET_WAIT); figures again = the quick climb back."""
    good = {"lossPct": 0, "jitterMs": 1, "latencyMs": 20, "lost": False, "held": False}
    before = int(pump(3, good).get("bitrateKbps") or 0)
    early = int(pump(1.5, {**good, "lost": True}).get("bitrateKbps") or 0)
    t.check("станція не бачить відео 1,5 с: камера нічого не міняє", before > 0 and early == before, (before, early))
    first = int(pump(3, {**good, "lost": True}).get("bitrateKbps") or 0)
    t.check(
        "відео не доходить 4,5 с: камера сама знизила на один крок, не одразу до найнижчого",
        before * 55 // 100 <= first < before,
        (before, first, encoder()),
    )
    state = pump(4, {**good, "lost": True})
    lowered = int(state.get("bitrateKbps") or 0)
    t.check(
        "відео не доходить 8,5 с: камера знижує крок за кроком, причина «відео не доходить до станції»",
        0 < lowered < first and state.get("reason") == 8 and encoder().get("bitrate"),
        (first, lowered, state, encoder()),
    )
    back = t.wait(lambda: int(pump(1, good).get("bitrateKbps") or 0) >= first, 10, 0.1)
    t.check("відео знову є: камера швидко повертає якість", back, (lowered, pump(0)))
    steady = int(pump(1, good).get("bitrateKbps") or 0)
    state = pump(8)  # the station's own figures stop (its window closed, its thread stalled): requests still go
    t.check(
        "станція не надсилає дані 8 с: камера знижує сама, причина «станція не надсилає дані»",
        0 < int(state.get("bitrateKbps") or 0) < steady and state.get("reason") == 9,
        (steady, state),
    )
    pump(3, good)


def run_ours_presets(t, devices, connections, agent):
    """10d+++. Presets on the camera (owner, 2026-12-09, roadmap items 5 and 6): the station's table is kept on the
    camera, a preset goes by its number only, «Авто» runs on the camera on the station's figures and, with no station
    for 1.5 s, goes to its lowest bitrate by itself (owner «1 А, 2 Б»)."""
    import tempfile

    import video_presets

    log = t.log
    log("10d+++. Пресети на камері: таблиця, пресет за номером, «Авто» на камері, без станції — найнижчий бітрейт")
    store = video_presets.VideoPresetStore(Path(tempfile.mkdtemp()) / "video-presets.json")
    presets = video_presets.VideoPresetsRuntime(store, devices, connections, agent)

    def pump(seconds, report=None):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if report is not None:
                presets.observe(report)
            agent._ask_status()
            time.sleep(0.25)
            agent._read_answers()
            time.sleep(0.25)
        return agent.video_state() or {}

    def encoder():
        return (t.admin.state().get("encoder") or {}).get("video0", {})

    # The station's steps (owner 2026-12-17): the 30-frame 1,9 Mbit/s step and the 60-frame 6 Mbit/s top.
    mid = "8"
    mid_kbps = video_presets.DEFAULTS[mid]["bitrateKbps"]
    top = "0"
    top_kbps = video_presets.DEFAULTS[top]["bitrateKbps"]
    t.check("камера тримає таблицю пресетів станції", t.wait(lambda: pump(0.5).get("tableOk"), 6, 0.1), pump(0))
    presets.choose(mid)
    t.check(
        f"пресет {mid} за номером: камера сама поставила {mid_kbps} кбіт/с · 30 к/с",
        t.wait(lambda: pump(0.5) is not None and presets.message.startswith(f"Пресет {mid}"), 8, 0.1)
        and pump(0.5).get("number") == int(mid),
        (presets.message, encoder()),
    )
    t.check(
        f"у Waybeam {mid_kbps} кбіт/с і 30 к/с",
        encoder().get("bitrate") == mid_kbps and encoder().get("fps") == 30,
        encoder(),
    )
    presets.choose("1")
    bad = {"lossPct": 0, "jitterMs": 2, "latencyMs": 400, "lost": False}
    state = pump(5, bad)
    t.check(
        "«Авто» на камері знизило бітрейт за пінгом станції, розмір картинки той самий",
        state.get("number") == 1
        and (state.get("bitrateKbps") or 99999) < mid_kbps
        and encoder().get("size") == "1280x720",
        (state, encoder()),
    )
    time.sleep(3.0)  # the station is silent (longer than the agent's VP_LINK_OUT_MS 2.2 s)
    t.check(
        # Our image v0.2.11+ lowers Waybeam's floor (1000 → 64) and names it: «Авто»'s lowest 100 is really 100,
        # at 10 frames (bitrate and frames together, owner 2026-12-09 «А») and QP up to 48 (the SSC30KQ driver's top).
        "станція мовчить 2,2 с: камера сама пішла на найнижче «Авто» — справді 100 кбіт/с · 10 к/с, QP до 48",
        encoder().get("bitrate") == 100
        and encoder().get("fps") == 10
        and encoder().get("max_qp") == 48
        and t.admin.state().get("runningKbps") == 100,
        (encoder(), t.admin.state().get("runningKbps"), t.admin.state().get("floorKbps")),
    )
    presets.choose(mid)
    t.check(
        f"знову пресет {mid} — камера повертає {mid_kbps} · 30 к/с і звичайну межу QP",
        t.wait(lambda: pump(0.5) and encoder().get("bitrate") == mid_kbps, 6, 0.1)
        and encoder().get("fps") == 30
        and encoder().get("max_qp") == 0,
        encoder(),
    )
    run_auto_handover(t, presets, pump, encoder)
    run_auto_no_video(t, presets, pump, encoder)
    presets.choose("3")  # the lowest step, 0,1 Мбіт/с (key 2 is «Авто 2» since 2026-12-17)
    low = t.wait(lambda: pump(0.5).get("number") == 3 and pump(0).get("encoderKbps") == 100, 8, 0.1)
    t.check(
        "пресет 3 «0,1 Мбіт/с»: Waybeam справді шле 100 кбіт/с · 10 к/с, агент так і каже",
        low
        and encoder().get("bitrate") == 100
        and encoder().get("fps") == 10
        and t.admin.state().get("runningKbps") == 100,
        (pump(0), encoder(), t.admin.state().get("runningKbps")),
    )
    # Should the SigmaStar encoder still refuse it, our Waybeam runs at 1000 and says so: the station shows the truth.
    presets.choose(mid)
    t.wait(lambda: pump(0.5) and encoder().get("bitrate") == mid_kbps, 6, 0.1)
    t.admin.cmd("кодер відмовляє 1000")
    presets.choose("3")
    refused = t.wait(lambda: pump(0.5).get("number") == 3 and pump(0).get("encoderKbps") == 1000, 8, 0.1)
    t.check(
        "кодер не бере 100: камера шле 1000, агент і станція кажуть 1000, а не 100",
        refused and t.admin.state().get("runningKbps") == 1000 and video_presets.real_kbps(pump(0)) == 1000,
        (pump(0), t.admin.state().get("runningKbps")),
    )
    t.admin.cmd("кодер відмовляє 0")
    t.admin.cmd("команда rm -f /tmp/uhvenc-floor")  # waybeam.SEEN_FILE
    presets.choose(mid)
    t.wait(lambda: pump(0.5) and encoder().get("bitrate") == mid_kbps, 6, 0.1)
    # The owner's SSC30KQ (2026-12-09): its sensor mode gives 30 frames, Waybeam clamps more to 30 and keeps the
    # number asked; «Авто» said 60. The top preset asks 60 frames: the camera must ask, keep and report only 30.
    t.admin.cmd("сенсор 30")
    presets.choose(top)
    t.wait(
        lambda: pump(0.5).get("number") == video_presets.number_of(top) and encoder().get("bitrate") == top_kbps, 8, 0.1
    )
    held = t.wait(lambda: pump(0.5).get("fps") == 30 and encoder().get("fps") == 30, 6, 0.1)
    t.check(
        f"сенсор дає 30 к/с: пресет {top} (60 к/с) — камера тримає й показує 30, а не 60",
        held and t.admin.state().get("liveFps") == 30,
        (pump(0), encoder()),
    )
    presets.choose("1")
    pump(6, {"lossPct": 0, "jitterMs": 2, "latencyMs": 20, "lost": False})
    t.check(
        "«Авто» на добрій лінії не просить більше кадрів, ніж дає сенсор",
        encoder().get("fps") == 30 and pump(0).get("fps") == 30,
        (pump(0), encoder()),
    )
    t.admin.cmd("сенсор вимк")
    # The owner's SSC30KQ (2026-12-10): 5 frames for minutes after a watchdog reboot while Waybeam's API said 30.
    # The agent reads the frames really delivered; the station says how many and why.
    presets.choose(mid)
    t.wait(lambda: pump(0.5).get("number") == int(mid) and pump(0).get("realFps") == 30.0, 8, 0.1)
    t.admin.cmd("сенсор повільно 5")
    slow = t.wait(lambda: pump(0.5).get("fpsReason") == "sensor-fixing", 10, 0.1)
    presets._look()
    t.check(
        "сенсор сповільнився до 5 к/с: станція показує 5 замість 30 і причину",
        slow
        and pump(0).get("realFps") == 5.0
        and presets.fpsBrief == "камера: 5 к/с замість 30"
        and "сенсор сповільнився" in presets.fpsNote,
        (pump(0), presets.fpsNote),
    )
    t.admin.cmd("сенсор повільно вимк")
    back = t.wait(lambda: not pump(0.5).get("fpsReason") and pump(0).get("realFps") == 30.0, 10, 0.1)
    presets._look()
    t.check("сенсор знову дає 30 к/с: попередження зникло", back and presets.fpsNote == "", pump(0))


def bring_up_ours(t, host):
    """10–10b, shared with the other drones (drone_e2e.py): the camera in its factory state (official firmware) is
    added as a person would, flashed with Uhiles over the network and prepared as ours; everything the later steps use
    comes back as a namespace."""
    from PySide6.QtCore import QCoreApplication

    import camera_add
    import camera_passwords
    import camera_prepare
    import camera_reflash
    import camera_refind
    import camera_setup
    import firmware_pin
    import flash_mark
    import route_discovery
    import station_ssh_key
    import virtual_camera_link

    log = t.log
    Devices, Vault, Connections, FcLink, Actions, Telemetry = make_fakes()
    log("10. Uhiles: камера в заводському стані (офіційна)")
    t.admin.cmd("скинути")
    state = t.admin.state()
    t.check("камера на офіційній прошивці, без пароля", state["firmware"] == "official" and not state["claimed"], state)
    offer = state.get("testFirmwareOwn") or {}
    t.check("віртуальна камера пропонує й образ нашої прошивки", len(offer.get("sha256", "")) == 64, offer)

    work = Path(tempfile.mkdtemp(prefix="vcam-e2e-ours-"))
    known = work / "known_hosts"

    def shell(h, user, password):
        return camera_setup.CameraShell(h, user, password, known, timeout=20)

    def forget(h):
        return camera_setup.forget_host(known, h)

    devices = Devices(host)
    vault = Vault()
    key = station_ssh_key.StationSshKey(vault)
    passwords = camera_passwords.CameraPasswords(vault, devices, None, shell)
    passwords.ssh_key = key
    marks = flash_mark.FlashRegistry(vault, work / "flash-marks.json")

    def is_virtual(h):
        return virtual_camera_link.fetch_state(h) is not None

    prep = camera_prepare.CameraPreparation(
        devices,
        passwords,
        shell,
        run_async=False,
        timer=False,
        marks=marks,
        forget_host=forget,
        setup_check=route_discovery.setup_pending,
        is_virtual=is_virtual,
    )
    reflash = camera_reflash.CameraReflash(
        devices,
        passwords,
        shell,
        None,  # never a real release: the virtual camera's own images
        marks,
        forget_host=forget,
        prepare_again=prep.again,
        test_package=lambda h, ours=False: virtual_camera_link.test_package(h, work, ours=ours),
        ssh_key=key,
        run_async=False,
    )

    def refind(device_id, token, cancel):
        def logins(_h):  # as startup_cameras: by the record, the station's key only on Uhiles
            return passwords.refind_logins(device_id, key_only=bool(prep.updateFor(device_id)))

        return camera_refind.find(
            token, [host], logins, shell, route_discovery._tcp_open, cancel, setup_check=route_discovery.setup_pending
        )

    add = camera_add.CameraAdd(
        devices,
        prep,
        reflash,
        timer=False,
        passwords=passwords,
        shell=shell,
        marks=marks,
        setup_check=route_discovery.setup_pending,
        refind=refind,
        run_async=False,
    )
    app = QCoreApplication.instance()

    def pump(until, timeout):
        end = time.monotonic() + timeout
        last = 0.0
        while time.monotonic() < end and not until():
            app.processEvents()
            if time.monotonic() - last > 3:
                last = time.monotonic()
                add.tick()
            time.sleep(0.1)
        return until()

    add.start(DEVICE_ID)
    pump(lambda: add.phase != "check", 60)
    t.check("спершу «Перше налаштування камери» (офіційна прошивка)", add.phase == "claim", (add.phase, add.text))
    t.check("людина зберегла пароль станції", claim_as_person(host, add.claimPassword))
    pump(lambda: add.phase not in ("claim", "check"), 60)
    t.check("одне питання: прошити Uhiles з нуля", add.asking and "Uhiles" in add.question, add.phase)
    t.check(
        "до відповіді камери немає на головному екрані",
        not t.admin.state()["cameraId"] and devices.items[0]["onboardingState"] == "found",
        devices.items[0]["onboardingState"],
    )
    boots = t.admin.state()["boots"]
    add.confirm()
    t.check(
        "камера прийняла нашу прошивку й перезапускається", add.phase in ("reboot", "prepare"), (add.phase, add.text)
    )
    back = t.wait(lambda: (lambda s: s["powered"] and s["boots"] > boots and s)(t.admin.state()), timeout=180, every=1)
    t.check("камера повернулась з нашою прошивкою", bool(back) and back.get("firmware") == "uhyliant", back)

    log("10a. Перший старт нашої прошивки: ключ станції й ID з U-Boot")
    back = t.admin.state()
    t.check(
        "ключ станції в authorized_keys, ID камери на місці",
        back.get("authorizedKeys") == 1 and back.get("cameraId") == DEVICE_ID,
        (back.get("authorizedKeys"), back.get("cameraId")),
    )
    t.check("uhwg є на камері вже з першого старту (завантажено з GitHub)", back.get("wireguard") is True, back)
    login = ("root", key.login())
    forget(host)  # a new SSH key after the flash (the station forgets the old one, as «Підготовка» does)
    with shell(host, *login) as session:
        _, env = session.run("fw_printenv uh_keys uh_id 2>/dev/null; true")
        _, release = session.run(firmware_pin.RELEASE_COMMAND)
    t.check("вхід ключем станції працює", True)
    t.check("uh_keys / uh_id видалено з U-Boot", "uh_keys=" not in env and "uh_id=" not in env, env)
    t.check(
        "os-release нашої прошивки (лише з віртуальної камери)",
        firmware_pin.release_ok(release, virtual=True) and not firmware_pin.release_ok(release),
        release,
    )
    t.check("пароль не підходить (лише ключі)", passwords._try(host, add.claimPassword) == "refused")

    def port_open(port):
        try:
            socket.create_connection((host, port), timeout=2).close()
            return True
        except OSError:
            return False

    t.check("немає веб-сторінки й RTSP (порти 80 і 554 закриті)", not port_open(80) and not port_open(554))

    log("10b. Вікно саме готує камеру як нашу")
    pump(lambda: add.phase in ("done", "failed"), 240)
    t.check("«✓ Камера на головному екрані»", add.phase == "done", (add.phase, add.text, add.steps))
    prepared = devices.items[0]["openipcIdentity"].get("prepared") or {}
    t.check(
        "підготовлено як нашу: вхід ключем, агент і сторож у прошивці, Waybeam працює",
        prepared.get("ours") and prepared.get("password") == "key" and prepared.get("agent") and prepared.get("video"),
        prepared or prep.states,
    )
    mark = flash_mark.parse(t.admin.state()["flashMark"])
    t.check("на камері підписана мітка цієї станції", marks.trust(mark, [back["mac"]]) == "own", mark)

    return SimpleNamespace(**locals())


# --- the steps (PLAN below), each reading what the ones before it left in ``c`` ---------------------------------------
# 10. Uhiles, the only firmware the station works with (owner, 2026-12-08), from the official one on the camera:
# «Додавання камери» claims the official camera, asks once «прошити Uhiles» → the station writes its SSH key and the
# camera's id into U-Boot, flashes the camera's image of ours → the camera comes back with keys only (no password, no
# web page, no RTSP) → prepared → the station's address lands in waybeam.json → video arrives; the agent bridges
# Waybeam's local API; the flight controller on the camera's UART, its data and the controls over IP through the
# agent; power off/on; «Втрачено»; factory reset.


def step_bring_up(t, c):
    """10-10b: the official camera added as a person would, flashed with Uhiles, prepared as ours."""
    c.__dict__.update(vars(bring_up_ours(t, c.host)))


def step_video_address(t, c):
    import camera_outgoing
    import camera_setup

    host, passwords, shell, login = c.host, c.passwords, c.shell, c.login
    log = t.log
    log("10c. Відео на «Адресу станції» (waybeam.json)")
    # Every Waybeam start from here on is counted: the station must never restart it (2026-12-09: a restart while
    # Waybeam was starting wedged the real SSC30KQ's MI pipeline and the watchdog reset it, four times in 20 min).
    starts = t.admin.state().get("waybeamStarts")
    probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    probe.connect((host, 9))
    own_ip = probe.getsockname()[0]
    probe.close()
    receiver, side = _port_pair(own_ip)  # the video's port and the next one (the USB camera's own stream)
    # Room for a few seconds of video: with the default ~200 KB the kernel dropped datagrams while this script did
    # other work (SSH, imports), and a dropped sound packet read as the station's loss (#845, 2026-12-21).
    receiver.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 8 << 20)
    if hasattr(socket, "SO_RCVBUFFORCE"):  # Linux: root (CI's sudo) is not held to net.core.rmem_max (~200 KB)
        try:
            receiver.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUFFORCE, 8 << 20)
        except OSError:
            pass
    receiver.settimeout(5)
    port = receiver.getsockname()[1]
    result = camera_setup.configure_push(host, own_ip, port, passwords.logins(host), shell)
    t.check("станція налаштувала надсилання відео", result.get("state") == "configured", result)
    with shell(host, *login) as session:
        _, out = session.run(camera_outgoing.READ_COMMAND)
    t.check(
        "адреса станції в waybeam.json",
        camera_outgoing.parse(out)["target"] == f"udp://{own_ip}:{port}",
        out,
    )
    try:
        data, _ = receiver.recvfrom(2048)
        got = len(data) > 12 and data[0] >> 6 == 2
    except OSError as error:
        got, data = False, error
    t.check("RTP приходить на адресу станції", got, f"{own_ip}:{port} {data!r:.80}")
    t.check(
        "адреса відео поставлена наживо: Waybeam не перезапускався",
        t.admin.state().get("waybeamStarts") == starts,
        (starts, t.admin.state().get("waybeamStarts")),
    )
    c.starts, c.own_ip, c.receiver, c.side, c.port = starts, own_ip, receiver, side, port


def step_sound(t, c):
    receiver = c.receiver
    log = t.log
    log("10c+. Звук з мікрофона в потоці відео (Opus, тип 98), тиша — майже нічого (DTX)")
    import camera_audio
    import rtp_relay

    # The clip loops 2 s of beeps and 4 s of the board's empty input (build_tone.py). Read until one whole silence
    # with sound on both sides came (≤14 s): its cost on the link and how soon the sound is back after it.
    stream, decode, heard, video_too = camera_audio.OpusStream(), camera_audio.pyav_decoder(), [], False
    # Start on fresh packets: what queued up during the checks above may have overflowed the socket already.
    receiver.setblocking(False)
    try:
        while True:
            receiver.recv(4096)
    except BlockingIOError:
        pass
    receiver.settimeout(5)
    deadline = time.monotonic() + 14
    dtx = None
    while dtx is None and time.monotonic() < deadline:
        try:
            data, _ = receiver.recvfrom(4096)
        except OSError:
            break
        if rtp_relay.is_audio(data):
            now = time.monotonic()
            stream.feed(data, now)
            ts = int.from_bytes(data[4:8], "big")
            heard.append((now, ts, len(data), camera_audio.level_db(decode(data[12:]))))
            if len(heard) % 25 == 0:
                dtx = _dtx_silence(heard)
        else:
            video_too = video_too or (len(data) > 12 and data[0] >> 6 == 2)
    loud = max((level for *_, level in heard), default=camera_audio.LEVEL_FLOOR_DB)
    t.check(
        "звук іде тим самим портом, що й відео, станція його розбирає (тестовий тон)",
        len(heard) >= 50 and video_too and loud > -20,
        f"пакетів {len(heard)}, відео {video_too}, рівень {loud:.1f} дБ",
    )
    t.check(
        "тиша: камера майже нічого не шле (< 3 кбіт/с), станція не рахує її втратами",
        dtx is not None and dtx["kbps"] < 3 and stream.lost == 0,
        {**(dtx or {}), "втрачено": stream.lost},
    )
    t.check(
        "звук після тиші повертається одразу (< 1 с)",
        dtx is not None and dtx["back_s"] < 1.0,
        dtx,
    )


def step_agent(t, c):
    import camera_agent

    host, devices, shell, login, Vault, Connections, FcLink, Actions, Telemetry = (
        c.host,
        c.devices,
        c.shell,
        c.login,
        c.Vault,
        c.Connections,
        c.FcLink,
        c.Actions,
        c.Telemetry,
    )
    log = t.log
    log("10d. Агент: міст до Waybeam")
    connections = Connections(host)
    fc = FcLink()
    actions = Actions()
    telemetry = Telemetry()
    station_vault = Vault()  # Credential Manager of this PC: the agent's session key, the station's own secret
    agent = camera_agent.CameraAgent(
        devices, connections, lambda h: shell(h, *login), fc, actions, telemetry, run_async=False, vault=station_vault
    )
    # As startup_cameras wires them: what takes the camera away asks the agent who flies it. Without it this very
    # station, named as the pilot in the camera's note, counts as somebody else.
    c.reflash.flown_by_other, c.reflash.flown_unsure = agent.flown_by_other, agent.flown_unsure
    c.reflash.note_flown = agent.note_flown
    devices.activeId = DEVICE_ID
    agent._ensure()
    t.check("станція запустила агента", agent._session and t.admin.state()["agentRunning"], agent.message)

    def bridged():
        agent._ask_status()
        time.sleep(0.1)
        agent._read_answers()
        return agent.runs_ours_at(host)

    t.check("агент відповідає й має міст до енкодера", t.wait(bridged, 10, 0.3))

    def ask_status():
        agent._ask_status()
        time.sleep(0.1)
        agent._read_answers()
        return agent.report

    def encoder(path):
        return agent_ask(agent, host, [path])[0]["status"]

    c.connections, c.fc, c.actions, c.telemetry, c.station_vault, c.agent, c.ask_status, c.encoder = (
        connections,
        fc,
        actions,
        telemetry,
        station_vault,
        agent,
        ask_status,
        encoder,
    )


def step_resume(t, c):
    host, devices, shell, login, connections, fc, actions, telemetry, station_vault, agent, Vault = (
        c.host,
        c.devices,
        c.shell,
        c.login,
        c.connections,
        c.fc,
        c.actions,
        c.telemetry,
        c.station_vault,
        c.agent,
        c.Vault,
    )
    run_ours_restart_resume(
        t, host, devices, connections, agent, fc, actions, telemetry, lambda h: shell(h, *login), station_vault, Vault
    )


def step_encoder(t, c):
    host, receiver, side, agent, encoder = c.host, c.receiver, c.side, c.agent, c.encoder
    t.check("бітрейт через агента: Waybeam прийняв", encoder("/api/v1/set?video0.bitrate=3000") == 200)
    t.check(
        "Waybeam працює з новим бітрейтом",
        (t.admin.state().get("encoder") or {}).get("video0", {}).get("bitrate") == 3000,
    )
    t.check("неправильне значення Waybeam не бере", encoder("/api/v1/set?video0.bitrate=999999") == 409)
    run_ours_second_stream(t, host, agent, receiver, side)
    receiver.close()
    side.close()


def step_picture(t, c):
    import camera_refresh

    host, starts, devices, shell, login, connections, agent = (
        c.host,
        c.starts,
        c.devices,
        c.shell,
        c.login,
        c.connections,
        c.agent,
    )
    log = t.log
    log("10d+. Intra refresh замість повних кадрів щосекунди (власник, 2026-12-07)")
    video0 = (t.admin.state().get("encoder") or {}).get("video0", {})
    t.check(
        "режим «uhyliant» і qpDelta 0 тримає сам образ (станція їх не пише: це перезапуск Waybeam)",
        video0.get("resilience") == "uhyliant" and video0.get("qpDelta") == 0,
        video0,
    )
    wait = agent_ask(agent, host, [camera_refresh.PATH])[0]
    try:
        wave = camera_refresh.wave_frames(json.loads(wait["body"] or "{}"))
    except ValueError:
        wave = None
    t.check("станція знає хвилю камери: 23 кадри на 720p (≈0,4 с)", wave == 23, wait)
    run_ours_picture(t, host, devices, connections, agent, shell, login)
    run_ours_zone(t, host, devices, connections, agent, shell, login)
    run_ours_presets(t, devices, connections, agent)
    t.check(
        "агент, картинка й пресети — без жодного перезапуску Waybeam (розмір картинки не змінювався)",
        t.admin.state().get("waybeamStarts") == starts,
        (starts, t.admin.state().get("waybeamStarts")),
    )


def step_fc_search(t, c):
    import fc_link

    host, fc, shell, login = c.host, c.fc, c.shell, c.login
    log = t.log
    log("11. Польотник на UART камери")
    with shell(host, *login) as session:
        _, text = session.run(fc_link.SCAN_COMMAND)
        scan = fc_link.parse_scan(text) or {}
        found_fc = fc_link.detect(session, ports=["/dev/ttyS2"], bauds=(115200,))
    seen = {(f["port"], f["baud"], f["protocol"]) for f in scan.get("found") or []}
    t.check(
        "камера сама знайшла обидва польотники при ввімкненні (MAVLink 115200, Betaflight 57600)",
        {("/dev/ttyS2", 115200, "MAVLink"), ("/dev/ttyS3", 57600, "MSP")} <= seen and scan.get("protocol") == "MSP",
        text,
    )
    t.check(
        "станція знайшла польотник (MAVLink, ArduPilot)",
        bool(found_fc) and found_fc.get("protocol") == "MAVLink" and found_fc.get("detail") == "ArduPilot",
        found_fc,
    )
    log("11а. Пошук польотника на всіх швидкостях без зміни швидкості під потоком")
    # The MAVLink one goes to 57600 (a stream at a speed the station does not try under it); the quiet Betaflight on
    # ttyS3 answers only at 57600. The owner's SSC30KQ hung on a speed change under a stream (2026-12-07).
    t.admin.cmd("польотник швидкість 57600")
    report = {}
    with shell(host, *login) as session:
        found_bf = fc_link.detect(session, ["/dev/ttyS2", "/dev/ttyS3"], fc_link.AUTO_BAUDS, report=report)
    t.check(
        "тихий Betaflight знайдено на 57600 (ttyS3)",
        bool(found_bf)
        and found_bf.get("port") == "/dev/ttyS3"
        and found_bf.get("baud") == 57600
        and found_bf.get("detail") == "Betaflight",
        found_bf,
    )
    st = t.admin.state()
    t.check(
        "порт з потоком на іншій швидкості не перемикали",
        st["fc"]["switchedUnderStream"] == 0
        and st["fc"]["lineBaud"] == 115200
        and (report.get("rows") or {}).get("/dev/ttyS2", {}).get("kind") == "stream",
        {"fc": st["fc"], "rows": report.get("rows")},
    )
    with shell(host, *login) as session:
        _, probe_log = session.run(f"cat {fc_link.PROBE_LOG}")
    t.check("кожна зміна швидкості записана в журнал камери", "begin /dev/ttyS3 57600" in probe_log, probe_log[-400:])
    t.admin.cmd("польотник швидкість 115200")
    fc.link = {"port": "/dev/ttyS2", "baud": 115200, "protocol": "MAVLink"}


def step_scenarios(t, c):
    import fc_link

    host, shell, login = c.host, c.shell, c.login
    log = t.log

    def telemetry_now():
        """What the flight controller sends now, read through the camera's UART as the station reads it."""
        from pymavlink.dialects.v20 import ardupilotmega as mavlink

        with shell(host, *login) as session:
            _, text = session.run(fc_link.sample_command("/dev/ttyS2", 115200))
        parser = mavlink.MAVLink(None)
        parser.robust_parsing = True
        return {m.get_type(): m for m in parser.parse_buffer(fc_link.parse_hex(text)) or []}

    log("11б. Сценарії (панель «Сценарії» на польотному екрані)")
    t.check("камера каже, що вона віртуальна, і дає сценарії", t.admin.state().get("virtual") is True)
    t.admin.cmd("сценарій flight")

    def flying():
        got = telemetry_now().get("GLOBAL_POSITION_INT")
        return got is not None and got.relative_alt > 20000 and got

    t.check("«Політ»: польотник показує висоту й рух", t.wait(flying, 25, 0.5))
    t.admin.cmd("сценарій noGps")
    gps = telemetry_now().get("GPS_RAW_INT")
    t.check("«Немає GPS»: фіксу немає", gps is not None and gps.fix_type < 3, gps)
    t.admin.cmd("сценарій noGps вимк")
    t.admin.cmd("сценарій failsafe")

    def rtl():
        beat = telemetry_now().get("HEARTBEAT")
        return beat is not None and beat.custom_mode == 6 and beat

    t.check("«Failsafe»: польотник у режимі RTL (станція покаже FAILSAFE)", t.wait(rtl, 5, 0.3))
    t.admin.cmd("сценарій усі вимк")


def step_fc_data(t, c):
    host, shell, login, fc, agent, ask_status = c.host, c.shell, c.login, c.fc, c.agent, c.ask_status
    log = t.log
    log("11в. Дані польотника через агента (без SSH `cat` на камері)")
    agent._ensure()  # the flight controller is known now: its port goes into the agent's config (on the ground)
    t.check(
        "агент перезапущено з портом польотника (лише читання)",
        agent._fc_conf == {"port": "/dev/ttyS2", "baud": 115200, "protocol": "MAVLink"} and not agent.enabled,
        agent._fc_conf,
    )
    t.wait(lambda: ask_status() and agent.fc_ready(fc.link), 10, 0.3)
    t.check("агент може читати порт польотника", agent.fc_ready(fc.link), agent._status.get("fc"))
    fc_bytes = bytearray()
    written_before = t.admin.state()["fc"].get("bytesIn", 0)
    agent.fc_start(fc_bytes.extend)

    def fc_via_agent():
        from pymavlink.dialects.v20 import ardupilotmega as mavlink

        ask_status()
        parser = mavlink.MAVLink(None)
        parser.robust_parsing = True
        kinds = {m.get_type() for m in parser.parse_buffer(bytes(fc_bytes)) or []}
        return {"HEARTBEAT", "ATTITUDE"} <= kinds and kinds

    t.check("MAVLink від польотника приходить через агента", t.wait(fc_via_agent, 10, 0.3), len(fc_bytes))
    with shell(host, *login) as session:
        _, readers = session.run("pidof cat; ls /tmp/fpv-uhyliant-fc.pid 2>/dev/null; true")
    t.check("на камері немає SSH-читача `cat`", not readers.strip(), readers)
    st = t.admin.state()["fc"]
    t.check(
        "у порт MAVLink агент нічого не писав, швидкість та сама",
        st.get("bytesIn", 0) == written_before and st["lineBaud"] == 115200 and st["switchedUnderStream"] == 0,
        st,
    )
    agent.fc_stop()
    ask_status()
    fc.link = {"port": "/dev/ttyS3", "baud": 57600, "protocol": "MSP"}
    agent._ensure()
    t.wait(lambda: ask_status() and agent.fc_ready(fc.link), 10, 0.3)
    msp_bytes = bytearray()
    agent.fc_start(msp_bytes.extend)
    asked_before = t.admin.state()["betaflight"]["asked"]

    def betaflight_named():
        agent.fc_ask(2)  # MSP_FC_VARIANT
        ask_status()
        return b"$M>BTFL" in bytes(msp_bytes)

    t.check(
        "MSP-запит через агента: Betaflight відповів «BTFL»", t.wait(betaflight_named, 10, 0.3), bytes(msp_bytes)[:80]
    )
    t.check("Betaflight отримав лише запити читання", t.admin.state()["betaflight"]["asked"] > asked_before)
    agent.fc_stop()
    ask_status()
    fc.link = {"port": "/dev/ttyS2", "baud": 115200, "protocol": "MAVLink"}
    agent._ensure()
    t.wait(lambda: ask_status() and agent.fc_ready(fc.link), 10, 0.3)


def step_no_logins(t, c):
    # In its own part without the steps before it: the agent reads the MAVLink flight controller, as «fc-data» leaves it.
    c.fc.link = {"port": "/dev/ttyS2", "baud": 115200, "protocol": "MAVLink"}
    c.agent._ensure()
    t.wait(lambda: c.ask_status() and c.agent.fc_ready(c.fc.link), 10, 0.3)
    run_ours_no_logins(t, c.devices, c.connections, c.agent, c.ask_status, c.shell, c.login)


def step_controls(t, c):
    actions, agent = c.actions, c.agent
    log = t.log
    log("12. Керування по IP")
    agent.setEnabled(True)
    t.check("керування ввімкнено", agent.enabled, agent.message)

    def fly(seconds, status_every=25):
        n = 0
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            agent._send()
            n += 1
            if n % status_every == 0:
                agent._ask_status()
            time.sleep(0.02)
            agent._read_answers()

    fly(1.5)
    st = t.admin.state()
    t.check("кадри дійшли до польотника", st["fc"]["frames"] > 20, st["fc"])
    t.check("канали ті самі, що з пульта", st["fc"]["channels"][:8] == actions.channels, st["fc"]["channels"])
    link = agent.link
    t.check("OSD «Керування по IP»: камера відповідає", link.get("answering") and link.get("state") == "active", link)
    t.admin.cmd("керування втрати 20")
    agent._counts = []
    fly(6)

    def answered():  # the last status answers may be lost too: keep flying until one comes back
        fly(0.3, status_every=5)
        return agent.link.get("lossPct") is not None

    t.wait(answered, 5, 0)
    loss = agent.link.get("lossPct")
    t.check("втрати на каналі керування видно (≈20 %)", loss is not None and 8 <= loss <= 35, agent.link)
    t.admin.cmd("керування втрати 0")
    c.fly = fly


def step_usb_swap(t, c):
    run_ours_usb_swap(t, c.host, c.own_ip, c.port, c.agent, c.fly)


def step_handover(t, c):
    run_ours_handover(
        t, c.host, c.devices, c.connections, c.agent, c.fc, c.telemetry, lambda h: c.shell(h, *c.login), c.fly
    )


def step_crsf(t, c):
    run_ours_crsf(t, c.host, c.shell, c.login, c.agent, c.fc, c.actions, c.ask_status, c.fly)


def step_power_on(t, c):
    import camera_guard

    receiver, side, fc = c.receiver, c.side, c.fc
    host, shell, login, telemetry, agent = c.host, c.shell, c.login, c.telemetry, c.agent
    ask_status, encoder = c.ask_status, c.encoder
    log = t.log
    # Where the flight's steps leave off, so that this one starts the same without them: nobody listens on the video's
    # port, the flight controller the station knows is the MAVLink one.
    receiver.close()
    side.close()
    fc.link = {"port": "/dev/ttyS2", "baud": 115200, "protocol": "MAVLink"}
    log("12а. Вимкнути й увімкнути: камера забула адресу станції і знайшла польотники на нових швидкостях")
    # Owner 2026-12-10: «підключаєш будь-який польотник, камера сканує і зберігає»: Betaflight now at 115200, the
    # MAVLink one at 57600; the camera finds both by itself at the next power-on, the station only reads it.
    t.admin.cmd("польотник швидкість 57600")
    t.admin.cmd("betaflight швидкість 115200")
    # Owner's drone 2026-12-10: Waybeam had kept 6 Mbit/s with 5 frames (the old sensor-stuck-at-5 episode) and «Авто»
    # came up at that pair after a power-on (12в checks it never does).
    agent.set_video(DEVICE_ID, None)
    ask_status()  # the agent holds no preset now (number 0): the two values below stay as they are
    encoder("/api/v1/set?video0.fps=5")
    encoder("/api/v1/set?video0.bitrate=6144")
    t.admin.cmd("usb mjpg")
    t.admin.cmd("перезавантажити")
    run_ours_fc_scan(t, host, shell, login)
    run_ours_agent_beside_scanner(t, host, shell, login, agent, telemetry, ask_status, encoder)
    t.admin.cmd("usb card")  # the update below starts the camera again: with the card then
    with shell(host, *login) as session:
        code, _ = session.run("pidof uhagent")
        guard = session.run("pidof uhguard")
        forget = session.run(f"[ -x {camera_guard.FORGET} ] && echo yes")
    t.check("ID лишився", t.admin.state()["cameraId"] == DEVICE_ID)
    t.check(
        "сторож і «забування» на камері ✓",
        guard[0] == 0 and str(guard[1]).strip() != "" and str(forget[1]).strip() == "yes",
        (guard, forget),
    )


def step_ircut(t, c):
    run_ours_ircut(t, c.host, c.shell, c.login)


def step_meet(t, c):
    run_ours_meet(t, c.host, c.shell, c.login)


def step_wireguard(t, c):
    run_wireguard_video(t)


def step_update(t, c):
    run_ours_update(t, c.host, c.devices, c.prep, c.add, c.marks, c.shell, c.login, c.pump)


def step_two_copies(t, c):
    run_ours_two_copies(t, c)


def step_lost(t, c):
    import camera_lost

    host, devices, connections, telemetry, agent, ask_status = (
        c.host,
        c.devices,
        c.connections,
        c.telemetry,
        c.agent,
        c.ask_status,
    )
    log = t.log
    log("13. «Втрачено»")
    agent._ensure()  # after the update the agent runs again
    t.wait(lambda: ask_status() and agent.runs_ours_at(host), 10, 0.3)
    run_ours_usb_after_power_on(t, host, agent, "card", "карту захоплення")
    agent.setEnabled(True)
    lost = camera_lost.CameraLost(devices, connections, None, agent, None, telemetry, run_async=False)
    t.check("камера в архіві як втрачена", lost.markLost(DEVICE_ID) and devices.items[0].get("archived"))
    t.check("керування зупинено, ключ забуто", not agent.enabled and not agent._key)
    t.check("станція не слухає її відео", connections.forgotten == [DEVICE_ID])
    time.sleep(1.0)  # the agent's failsafe (500 ms): «Без сигналу» = nothing more to the flight controller
    before = t.admin.state()["fc"]["frames"]
    time.sleep(1.0)
    t.check("польотнику більше нічого не йде (failsafe)", t.admin.state()["fc"]["frames"] == before)


def step_stock(t, c):
    devices, reflash = c.devices, c.reflash
    log = t.log
    log("13а. «Повернути стандартну прошивку»: захист Uhiles знято, камера знову на офіційній")
    devices.items[0]["archived"] = False  # taken back from the archive first
    boots = t.admin.state()["boots"]
    reflash.restoreStock(DEVICE_ID)
    stock = reflash.stateFor(DEVICE_ID)
    t.check(
        "станція поставила стандартну прошивку й назвала вхід (root, пароль на сторінці камери)",
        stock.get("state") == "done" and stock.get("stock") and "root" in stock.get("text", ""),
        stock,
    )
    back = t.wait(lambda: (lambda s: s["powered"] and s["boots"] > boots and s)(t.admin.state()), timeout=180, every=1)
    t.check(
        "камера повернулась з офіційною прошивкою й чекає першого налаштування",
        bool(back) and back.get("firmware") == "official" and not back.get("claimed"),
        back,
    )
    t.check("ключа станції на камері більше немає", (back or {}).get("authorizedKeys") in (0, None), back)


def step_reset(t, c):
    import flash_mark

    marks = c.marks
    log = t.log
    log("14. Скидання до заводських")
    t.admin.cmd("скинути")
    after = t.admin.state()
    t.check("скидання повертає офіційну прошивку", after["firmware"] == "official")
    t.check(
        "мітки після скидання немає → станція камері не довіряє",
        not after["flashMark"] and marks.trust(flash_mark.parse(after["flashMark"]), [after["mac"]]) == "none",
        after["flashMark"],
    )


def step_hidden_passwords(t, c):
    import camera_setup

    run_hidden_passwords(
        t, c.host, c.passwords, c.shell, lambda h: camera_setup.forget_host(c.known, h), c.Vault, c.devices
    )


def run_hidden_passwords(t, host, passwords, shell, forget, Vault, devices):
    """15. A hidden password of its own for every camera (owner, 2026-12-21): two cameras → two passwords; another PC
    of the account (the cloud's service secrets) logs in with no question; a new one is stored first and put on the
    camera, the other PC follows after its sync."""
    import camera_passwords

    t.log("15. Окремі приховані паролі камер")
    second = "vcam02"
    first_pw, second_pw = passwords.claim_password(DEVICE_ID), passwords.claim_password(second)
    t.check("у кожної камери свій пароль", bool(first_pw) and bool(second_pw) and first_pw != second_pw)
    forget(host)  # the reset gave the camera a new SSH key
    t.check("людина один раз зберегла на камері її пароль", claim_as_person(host, second_pw))
    t.check(
        "вхід паролем цієї камери працює, паролем іншої — ні",
        passwords._try(host, second_pw) == "ok" and passwords._try(host, first_pw) == "refused",
    )
    two = camera_passwords.CameraPasswords(Vault(), devices, None, shell)
    for key, value in passwords.cloud_items([DEVICE_ID, second]).items():
        two.cloud_apply(key, value)
    t.check(
        "другий ПК акаунта знає обидва паролі без питань",
        two.target(DEVICE_ID, create=False) == first_pw and two.target(second, create=False) == second_pw,
    )
    t.check("другий ПК сам входить на камеру", two._try(host, two.target(second, create=False)) == "ok")
    t.check("«Втрачено»: новий пароль цієї камери збережено", passwords.rotate_camera(second))
    new = passwords.target(second)
    t.check("до зміни на землі камера ще з колишнім", new != second_pw and passwords._try(host, second_pw) == "ok")
    since = time.time()
    changed = passwords.ensure_now(second, host)
    states = (passwords._try(host, new), passwords._try(host, second_pw))
    detail = {"ensure_now": changed, "new/old": states}
    if states[0] != "ok":
        names = {new: "<new>", second_pw: "<old>", first_pw: "<first>"}
        seen = []
        for event in t.admin.events():
            if event["at"] >= since:
                text = str(event["text"])
                for secret, name in names.items():
                    text = text.replace(secret, name)
                seen.append((event["kind"], text[:120]))
        detail["events"] = seen[-30:]
    if states[0] != "ok":
        try:  # why: the camera's own answer to the change
            with shell(host, "root", second_pw) as session:
                detail["change"] = session.run(camera_passwords.change_command(new).split(" || ")[0] + "; echo rc=$?")
                detail["tmp"] = session.run("ls -la /tmp /usr/sbin/chpasswd 2>&1 | head -20")
        except Exception as error:  # noqa: BLE001 - only said in the check's detail
            detail["login"] = repr(error)
    t.check("на землі камера отримала новий, старий більше не входить", changed and states == ("ok", "refused"), detail)
    for key, value in passwords.cloud_items([second]).items():
        two.cloud_apply(key, value)
    t.check("другий ПК після синхронізації входить з новим", two._try(host, two.target(second, create=False)) == "ok")
    t.admin.cmd("скинути")  # the steps after the e2e (test day) take the camera in its factory state
    t.check("камера знову в заводському стані", not t.admin.state()["claimed"])


def run_ours_restart_resume(t, host, devices, connections, agent, fc, actions, telemetry, shell_for, vault, Vault):
    """10d0. The station is closed in flight and opened again within the camera guard's 180 s, its agent still running
    (2.1.15 on the owner's drone, 2026-12-11: the key was never kept, no status and no FC data for good). The new
    station process has NO key in Credential Manager: it reads the running agent's session from the camera and goes on
    with the SAME agent — no kill, no start, its pid unchanged."""
    import camera_agent

    t.log("10d0. Станцію відкрили знову за <180 с, агент на камері працює: станція бере того самого агента")
    with shell_for(host) as session:
        _, before = session.run(f"cat {camera_agent.PID_FILE}")
    work = Path(tempfile.mkdtemp(prefix="vcam-e2e-resume-"))
    (work / "camera-agent.json").write_text(json.dumps({"failsafe": "stop", "steering": True}), encoding="utf-8")
    # Credential Manager without the session (as 2.1.15 left it): only the station's own secret the camera's copy of
    # the key is wrapped with.
    fresh = Vault()
    fresh.put(camera_agent.RESUME_SECRET, vault.get(camera_agent.RESUME_SECRET))
    again = camera_agent.CameraAgent(
        devices,
        connections,
        shell_for,
        fc,
        actions,
        telemetry,
        settings_path=work / "camera-agent.json",
        run_async=False,
        vault=fresh,
    )
    again._ensure()  # no key stored: read from the camera

    def answered():
        again._ask_status()
        time.sleep(0.1)
        again._read_answers()
        return bool(again.report) and not again._adopting_until

    t.check("нова станція говорить із тим самим агентом (ключ із камери)", t.wait(answered, 10, 0.3), again.message)
    with shell_for(host) as session:
        _, after = session.run(f"cat {camera_agent.PID_FILE}")
    t.check("агента не перезапускали", before.strip() and before.strip() == after.strip(), (before, after))
    t.check("не «агент не відповідає станції»", again.stuckText == "", again.stuckText)
    with shell_for(host) as session:
        _, session_file = session.run(f"cat {camera_agent.SESSION}")
    t.check(
        "на камері ключа відкритим текстом немає (лише для своєї станції)",
        "wkey=" in session_file and "\nkey=" not in "\n" + session_file,
        session_file.count("\n"),
    )
    # Another station of the group (its own secret): reads only who owns the agent, never stops one that may steer.
    other = camera_agent.CameraAgent(
        devices, connections, shell_for, fc, actions, telemetry, run_async=False, vault=Vault()
    )
    owned = camera_agent.session_record(session_file + "now=1000000\n", 0.0)
    if owned and owned["control"] != "0":
        other._ensure()
        with shell_for(host) as session:
            _, still = session.run(f"cat {camera_agent.PID_FILE}")
        t.check(
            "інша станція групи не чіпає агента (лише читає стан)",
            not other.enabled and other.controlRole in ("", "reader") and still.strip() == before.strip(),
            still,
        )
    other._ensure_timer.stop()
    other._stop_sending()
    # The rest of the run goes on with the first station object: its numbers past the resumed ones (the agent takes
    # only growing numbers); the second one stops talking, nothing on the camera.
    agent._seq = max(agent._seq, again._seq) + 1000
    agent._zone_seq = max(agent._zone_seq, again._zone_seq) + 1000
    again._ensure_timer.stop()
    again._stop_sending()


def run_ours_no_logins(t, devices, connections, agent, ask_status, shell, login, seconds=60):
    """11г. A minute of flight while the agent answers: no SSH logins and no knocks on the SSH port. Owner's camera,
    2026-12-09: one login every 6 s the whole flight (the Starlink dish poll threw its session away each time no dish
    answered at 192.168.100.1); then, with 2.1.1, still ~2 «Exit before auth» a minute (the camera's WireGuard address
    knocked every 30 s and by the hub's rendezvous look while the agent answered over the LAN) and ~1 «Pubkey auth
    succeeded» a minute (a fresh login for every guard note). Here the station's background work runs as in flight:
    the agent's status 2×/s, the dish panel every 3 s, the guard's notes, the connection look every 5 s with a second
    (tunnel) address of the same camera. Each kept session logs in once before the minute; in it: nothing new."""
    import camera_guard
    import camera_journal
    import connection_profiles as cp
    import starlink_runtime
    from connections_runtime import ConnectionsRuntime, tcp_probe

    t.log(f"11г. {seconds} с польоту з агентом: жодних нових SSH-входів і «стуків» у порт 22")
    tunnel_ip = "192.0.2.77"  # the camera's tunnel address: nobody answers there, a knock would still go out

    class Devices:
        items = [
            {
                "id": DEVICE_ID,
                "host": host_of(connections),
                "onboardingState": "ready",
                "openipcIdentity": {"prepared": {"ours": True}},
            }
        ]
        homeItems = items
        streams: list = []

    class Tunnel:
        state = "ready"

        def address_of(self, _device_id):
            return tunnel_ip

        def own_address(self):
            return ""

    knocks = []

    def prober(h, port):
        knocks.append((h, port))
        return None if h == tunnel_ip else tcp_probe(h, port)

    work = Path(tempfile.mkdtemp(prefix="vcam-e2e-knocks-"))
    rt = ConnectionsRuntime(
        Devices(),
        cp.ConnectionStore(work / "connections.json"),
        prober=prober,
        run_async=False,
        listen=False,
        sdp_folder=work / "sdp",
        wireguard=Tunnel(),
    )
    guard = camera_guard.CameraGuard(
        devices, connections, lambda h: shell(h, *login), armed=lambda: False, run_async=False
    )
    fc_bytes = bytearray()
    starlink = starlink_runtime.StarlinkRuntime(devices, connections, lambda h: shell(h, *login), run_async=False)
    agent.fc_start(fc_bytes.extend)
    ask_status()
    t.check("агент відповідає від імені цієї камери", camera_journal.device_agent_alive(DEVICE_ID))
    starlink.setActive(True)  # the flight screen: the dish panel asks at once, then every 3 s
    guard.tick()  # the guard's note: its session is kept from now on
    rt.pauseListening()  # the flight screen is open (Main.qml): only at home a dead address is asked again soon
    rt.refresh()  # the first look: the tunnel address is knocked once (then only every 5 minutes)
    knocks.clear()
    since = time.time()
    end, poll_at, look_at, late = time.monotonic() + seconds, time.monotonic() + 3, time.monotonic() + 5, 0
    while time.monotonic() < end:
        ask_status()
        time.sleep(0.4)
        if time.monotonic() >= poll_at:
            poll_at += 3
            starlink.poll()
            guard.tick()
        if time.monotonic() >= look_at:
            look_at += 5
            rt.refresh()
        if time.monotonic() > end - 10 and not late:
            late = len(fc_bytes)
    # a note goes through the kept session too
    guard.tick()
    starlink.setActive(False)
    agent.fc_stop()
    ask_status()
    events = [e for e in t.admin.events() if e["at"] >= since]
    logins = [e for e in events if e["kind"] == "login"]
    connects = [e for e in events if e["kind"] == "connect"]
    notes = [e for e in events if e["kind"] == "ssh" and camera_guard.NOTE in e["text"]]
    t.check("за хвилину польоту — жодного нового входу SSH (сесії тримаються)", not logins, logins)
    t.check("жодного «стуку» в порт 22 камери (агент відповідає)", not connects and not knocks, (connects, knocks))
    t.check("нотатка сторожа пішла через ту саму сесію", len(notes) >= 1, len(notes))
    t.check("дані польотника весь час ідуть через агента", late > 0 and len(fc_bytes) > late, len(fc_bytes))
    t.check("антени немає — станція так і каже", starlink.reason == "Антена Starlink не відповідає через камеру")
    guard.stop()


def host_of(connections):
    return connections.control_host(DEVICE_ID)


def scan_now(host, shell, login) -> tuple[dict, str]:
    import fc_link

    with shell(host, *login) as session:
        _, text = session.run(fc_link.SCAN_COMMAND)
        _, conf = session.run("cat /etc/uhfc.conf")
    return fc_link.parse_scan(text) or {}, conf


def run_ours_fc_scan(t, host, shell, login):
    """The camera's own flight controller scan at power-on (Uhiles 0.2.14, S00uhfc): both found at their new speeds,
    the saved one taken quickly at the next boot, every change noted on the flash first."""
    import fc_link

    scan, conf = scan_now(host, shell, login)
    seen = {(f["port"], f["baud"], f["protocol"]) for f in scan.get("found") or []}
    t.check(
        "після ввімкнення камера сама знайшла Betaflight на 115200 і MAVLink на 57600",
        {("/dev/ttyS3", 115200, "MSP"), ("/dev/ttyS2", 57600, "MAVLink")} <= seen,
        scan,
    )
    t.check(
        "збережено польотник Betaflight: ttyS3 · 115200 · MSP",
        "port=/dev/ttyS3\nbaud=115200\nprotocol=MSP\n" in conf and scan.get("status") == "found",
        conf,
    )
    link = fc_link.scan_link(scan) or {}
    t.check(
        "станція бере результат камери", link.get("port") == "/dev/ttyS3" and link.get("detail") == "Betaflight", link
    )
    # Back to the usual speeds for the rest; the saved Betaflight is now at another speed: found again by a full scan.
    t.admin.cmd("польотник швидкість 115200")
    t.admin.cmd("betaflight швидкість 57600")
    t.admin.cmd("перезавантажити")
    scan, conf = scan_now(host, shell, login)
    t.check(
        "інша швидкість польотника → камера знайшла його знову і зберегла",
        scan.get("quick") == "0" and "baud=57600" in conf and scan.get("port") == "/dev/ttyS3",
        (scan, conf),
    )
    t.admin.cmd("перезавантажити")
    scan, _ = scan_now(host, shell, login)
    t.check(
        "наступне ввімкнення: збережений польотник узято швидко (<1 с)",
        scan.get("quick") == "1" and int(scan.get("ms") or 9999) < 1000,
        scan,
    )


def takes_check(t, agent, actions, msp_bytes, fly):
    """2.1.12 on the owner's drone: CRSF control worked, yet «Пульт» said «⚠ польотник не бере канали»: the station
    compared channel i with channel i right now, while Betaflight reports its channels after its map (the owner's
    radio is RETA) and the read-back comes late. Betaflight here takes the CRSF input through `map TAER1234`."""
    t.admin.cmd("betaflight карта TAER1234")
    telemetry = agent._telemetry
    known = dict(telemetry.telemetry)

    def fc_rc():
        """MSP_RC through the agent, as the station's telemetry reads it."""
        msp_bytes.clear()
        agent.fc_ask(105)
        fly(0.15, status_every=1000)
        data = bytes(msp_bytes)
        i = data.rfind(bytes((ord("$"), ord("M"), ord(">"), 32, 105)))
        return list(struct.unpack_from("<16H", data, i + 5)) if 0 <= i <= len(data) - 37 else None

    def wiggle(seconds):
        base = list(actions.channels)
        end, k = time.monotonic() + seconds, 0
        while time.monotonic() < end:
            actions.channels[2] = 1000 + (k % 10) * 80  # the throttle stick moves
            k += 1
            got = fc_rc()
            if got:
                telemetry.telemetry = dict(telemetry.telemetry, rcChannels=got)
            agent._ask_status()  # the station looks at the read-back with every status request
        actions.channels[:] = base

    wiggle(3)
    t.check(
        "польотник (карта TAER) бере канали: «польотник приймає канали ✓», попередження немає",
        agent.takes is True and "не бере" not in agent.text,
        (agent.text, telemetry.telemetry.get("rcChannels")),
    )
    t.admin.cmd("crsf вимк")  # the receiver input takes nothing: Betaflight shows its own receiver failsafe
    wiggle(5.5)
    t.check(
        "польотник не бере канали → попередження є (за ≥4 с)",
        agent.takes is False and "польотник не бере канали" in agent.text,
        (agent.text, telemetry.telemetry.get("rcChannels")),
    )
    t.admin.cmd("crsf увімк")
    t.admin.cmd("betaflight карта AETR1234")
    telemetry.telemetry = known


def run_ours_handover(t, host, devices, connections, agent, fc, telemetry, shell_for, fly):
    """12п. Two stations of a group see the drone (owner 2026-12-11, «А»): the second one only reads; the pilot hands the
    drone over and it is taken from the next frame; nobody takes it while the pilot talks; after 20 s of the pilot's
    silence the other station takes it. The SAME agent all along (its pid unchanged), the channels never stop."""
    import camera_agent

    t.log("12п. Дві станції групи: одна керує, друга читає; передача, перехоплення після 20 с тиші")
    _, Vault, _, _, Actions, _ = make_fakes()
    with shell_for(host) as session:
        _, pid = session.run(f"cat {camera_agent.PID_FILE}")
    other = camera_agent.CameraAgent(
        devices, connections, shell_for, fc, Actions(), telemetry, run_async=False, vault=Vault()
    )
    other._station_name = "ПК Б"
    # The drone's data as a station has them: its own MAVLink reader over what the flight controller sends through the
    # agent. «Disarmed» alone, as the rest of this run has it, is no station's telemetry: such a drone is refused.
    import mavlink_runtime
    from pymavlink.dialects.v20 import ardupilotmega as mavlink

    reader = mavlink_runtime.MavlinkWorker("udpin:127.0.0.1:0", 115200)
    parser = mavlink.MAVLink(None)
    parser.robust_parsing = True
    fc_bytes = bytearray()
    known = telemetry.telemetry

    def read_fc():
        for message in parser.parse_buffer(bytes(fc_bytes)) or []:
            reader._handle(message)
        fc_bytes.clear()
        telemetry.telemetry = dict(reader._snapshot(), provider="MAVLink")

    agent._station_name = agent._station_name or "ПК А"

    def tick(*stations, frames=True):
        for st in stations:
            if frames and st.enabled:
                st._send()
            st._ask_status()
        time.sleep(0.06)
        for st in stations:
            st._read_answers()
        read_fc()

    agent.fc_start(fc_bytes.extend)
    t.check(
        "станція читає з польотника «мотори вимкнені» і його канали",
        t.wait(
            lambda: tick(agent)
            or (telemetry.telemetry.get("armed") is False and bool(telemetry.telemetry.get("rcChannels"))),
            10,
            0.1,
        ),
        telemetry.telemetry,
    )
    other._ensure()
    t.check(
        "друга станція поставила свій ключ і читає стан (керує перша)",
        t.wait(lambda: tick(agent, other) or (other.controlRole == "reader" and bool(other.report)), 10, 0.2),
        (other.controlRole, other.message),
    )
    t.check("друга станція не керує й не шле каналів", not other.enabled and other.pilotLabel != "", other.pilotLabel)
    t.check(
        "пілот бачить другу станцію в «Передати керування»",
        t.wait(lambda: tick(agent, other) or bool(agent.stations), 5, 0.2),
        agent.stations,
    )
    frames0 = t.admin.state()["fc"]["frames"]
    agent.offerTo(agent.stations[0]["id"])
    t.check(
        "друга станція бачить «… передає вам дрон — прийняти?»",
        t.wait(lambda: tick(agent, other) or other.offerFrom != "", 5, 0.1),
        other.offerFrom,
    )
    other.acceptOffer()
    t.check(
        "після «Прийняти» керує друга станція",
        t.wait(lambda: tick(agent, other) or other.controlRole == "pilot", 5, 0.05),
        (other.controlRole, other.message),
    )
    t.check(
        "перша станція: «Керування передано…», каналів не шле",
        t.wait(lambda: tick(agent, other) or (agent.controlRole == "reader" and not agent.enabled), 5, 0.1),
        agent.roleNote,
    )
    end = time.monotonic() + 1.5
    while time.monotonic() < end:
        tick(other, agent)
    st = t.admin.state()["fc"]
    t.check("канали до польотника йдуть далі (від нової станції)", st["frames"] > frames0 + 20, st)
    # Nobody takes a drone whose pilot talks: even a forced takeover is refused by the agent itself.
    agent._sock.sendto(
        camera_agent.build_claim(agent._next_seq(), camera_agent.TAKE_KIND, agent._wire()),
        (host, camera_agent.UDP_PORT),
    )
    tick(other, agent)
    t.check("поки пілот на зв’язку, забрати не можна", other.controlRole == "pilot" and not agent.canTakeOver)
    # The new pilot's PC goes silent: the first station takes the drone back after 20 s.
    end = time.monotonic() + camera_agent.TAKEOVER_S + 0.8
    while time.monotonic() < end:
        tick(agent)
    t.check("пілот мовчить ≥20 с: «Забрати керування»", agent.canTakeOver, agent.pilotSilentS)
    agent.takeOver()
    t.check(
        "перша станція забрала керування",
        t.wait(lambda: tick(agent) or agent.controlRole == "pilot", 5, 0.05),
        (agent.controlRole, agent.message),
    )
    tick(other)
    t.check(
        "друга станція, повернувшись, бачить «Керування забрала …» і не керує",
        other.controlRole == "reader" and not other.enabled and other.roleNote.startswith("Керування забрала"),
        other.roleNote,
    )
    with shell_for(host) as session:
        _, after = session.run(f"cat {camera_agent.PID_FILE}")
    t.check("той самий агент увесь час", pid.strip() and pid.strip() == after.strip(), (pid, after))
    agent.fc_stop()
    telemetry.telemetry = known
    stranger_station(t, agent, shell_for, after)
    other._ensure_timer.stop()
    other._stop_sending()
    fly(0.5)


def stranger_station(t, agent, shell_for, pid):
    """Audit 2.1.48 F1, F4, F9 on the camera's own busybox: a third station never stops an agent that flies or may fly,
    neither the parked one its station took back, and sees another station's «armed» beside its own «unknown»."""
    import camera_agent
    import camera_guard
    import camera_outgoing
    from camera_touch import CameraTouch

    me, stranger = agent._me(), "0123456789abcdef"
    with shell_for(agent._host) as session:

        def refused(left=""):
            return camera_agent.guard_said(
                *session.run(camera_agent.agent_guard(stranger, "ПК В", control=False, left=left))
            )

        try:
            t.check("чужа станція не зупиняє агента, що керує", refused() == "foreign" and refused(me) == "foreign")
            read = camera_outgoing.READ_COMMAND
            before = session.run(read)[1]
            code, _ = session.run(camera_outgoing.set_command("udp://192.0.2.9:5600", stranger))
            t.check(
                "чужа станція не забирає відео в тієї, що летить",
                code == camera_outgoing.FOREIGN_CODE and session.run(read)[1] == before,
                (code, before),
            )
            session.run(camera_agent.PARK)
            t.check("залишений на землі агент можна замінити", refused(me) == "", refused(me))
            code, _ = session.run(camera_agent.unpark_command(me))
            t.check("його станція повернулась: знову не можна", code == 0 and refused(me) == "foreign", code)
            session.run(camera_guard.note_command(True, me))
            session.run(camera_guard.note_command(None, stranger))
            touch = CameraTouch(armed=lambda: None, station=lambda: stranger)
            _, old = session.run(f"cat {camera_guard.NOTE}")
            t.check(
                "записка «заармлено» першої станції лишається поруч із «не знаю» другої",
                touch.look(session) == "flying" and "armed=1" in old,
                old,
            )
            session.run(camera_guard.note_command(False, me))
            t.check("після посадки камеру знову можна чіпати", touch.look(session) == "")
            _, now = session.run(f"cat {camera_agent.PID_FILE}")
            t.check("агент той самий", now.strip() == pid.strip(), (pid, now))
        finally:
            session.run(f"rm -f {camera_guard.NOTE} {camera_guard.NOTE}.* {camera_agent.CLAIM}")


def run_ours_crsf(t, host, shell, login, agent, fc, actions, ask_status, fly):
    """12в. The flight controller's receiver is CRSF on a second camera UART (owner 2026-12-10: «на польотнику режим
    crsf, тож камера має автоматично це виявити і посилати сигнал crsf. на камері задіяно 2 порта»): the camera's scan
    finds it by itself, the agent sends the channels there as CRSF RC_CHANNELS_PACKED, and they stop at failsafe."""
    import camera_agent
    import fc_link

    log = t.log
    log("12в. Приймач польотника — CRSF на другому порту камери: канали йдуть по CRSF")
    agent.setEnabled(False)
    t.admin.cmd("crsf увімк")
    # As the owner's camera: its flight controller saved by an older scan (no «rc=» line) → one full scan.
    with shell(host, *login) as session:
        session.run("sed -i '/^rc=/d' /etc/uhfc.conf")
    t.admin.cmd("перезавантажити")
    scan, conf = scan_now(host, shell, login)
    rc = {"port": "/dev/ttyS4", "baud": 420000, "protocol": "CRSF"}
    t.check(
        "камера сама знайшла CRSF-вхід польотника на ttyS4 (420000) і запам’ятала",
        scan.get("rc") == "/dev/ttyS4 420000 CRSF" and "rc=/dev/ttyS4 420000 CRSF" in conf,
        (scan, conf),
    )
    link = fc_link.scan_link(scan) or {}
    t.check(
        "станція: дані польотника — як були, канали — на CRSF-вхід",
        link.get("port") == "/dev/ttyS3" and link.get("protocol") == "MSP" and link.get("rc") == rc,
        link,
    )
    with shell(host, *login) as session:
        _, held = session.run(f"cat {fc_link.UART_BOOT}; pidof uhagent")
    t.check("сканер тримає порти, CRSF-вхід серед них (ttyS4 420000)", "/dev/ttyS4 420000" in held, held)
    lines_before = {k: dict(t.admin.state()[k]) for k in ("crsf", "betaflight")}
    # 2.1.9 on the owner's drone: the station kept ttyS3 MSP from its own older search (no scan read ever), so the
    # agent beside the scanner got no receiver input and the controls went over MSP. The station's real fc_link now
    # reads the camera's scan (read-only) once the agent answers, and the agent is started again with the input.
    fc.link = {"port": "/dev/ttyS3", "baud": link["baud"], "protocol": "MSP"}
    agent._stop_sending()
    agent._next_try = agent._status_at = agent._started_at = 0.0
    agent._ensure()
    t.wait(lambda: bool(ask_status()) and agent._fc_conf == camera_agent.fc_conf(fc.link), 30, 0.5)
    t.check("агент поруч зі сканером, поки без порту каналів", not (agent._fc_conf or {}).get("rc"), agent._fc_conf)
    store = Path(tempfile.mkdtemp(prefix="vcam-fc-")) / "fc-link.json"
    store.write_text(json.dumps({DEVICE_ID: {"found": dict(fc.link, detail="")}}), encoding="utf-8")
    station_fc = fc_link.FcLinkRuntime(
        agent._devices, agent._connections, lambda h: shell(h, *login), store, run_async=False
    )
    station_fc.use_agent(agent)
    station_fc._active = True
    station_fc.refreshScan()
    t.check(
        "станція прочитала пошук камери (лише читання) і знає CRSF-вхід",
        station_fc._link().get("rc") == rc and station_fc._entry().get("scan"),
        station_fc._entry(),
    )
    fc.link = station_fc._link()
    agent._ensure()  # on the ground: the agent goes on with the receiver input in its config
    t.wait(lambda: ask_status() and agent._fc_conf == camera_agent.fc_conf(link), 30, 0.5)
    t.check("агент знає порт каналів ttyS4 (CRSF)", (agent._fc_conf or {}).get("rc") == rc, agent._fc_conf)
    agent.setEnabled(True)
    t.check("керування ввімкнено", agent.enabled, agent.message)
    mavlink_before = t.admin.state()["fc"]["frames"]
    fly(1.5)
    st = t.admin.state()
    t.check(
        "кадри CRSF дійшли до польотника (≈50 за секунду, CRC вірний)",
        st["crsf"]["frames"] > 20 and not st["crsf"]["badCrc"],
        st["crsf"],
    )
    got = st["crsf"]["channels"][: len(actions.channels)]
    t.check(
        "польотник бачить ті самі мікросекунди, що з пульта",
        len(got) == len(actions.channels) and all(abs(a - b) <= 1 for a, b in zip(got, actions.channels)),
        (got, actions.channels),
    )
    t.check("у порт MAVLink канали не йшли", t.admin.state()["fc"]["frames"] == mavlink_before)
    t.check("рядок керування: «через CRSF»", "через CRSF" in agent.text, agent.text)
    t.check("камера: порт каналів на своїй швидкості", not agent._status.get("rcBad"), agent._status)
    msp_bytes = bytearray()
    agent.fc_start(msp_bytes.extend)

    def betaflight_named():
        agent.fc_ask(2)  # MSP_FC_VARIANT
        fly(0.3, status_every=5)
        return b"BTFL" in bytes(msp_bytes)  # MSP_FC_VARIANT's answer: $M> size 2 «BTFL» checksum

    t.check(
        "телеметрія MSP іде далі поруч із CRSF-керуванням", t.wait(betaflight_named, 10, 0.3), bytes(msp_bytes)[:80]
    )
    takes_check(t, agent, actions, msp_bytes, fly)
    agent.fc_stop()
    for name in ("crsf", "betaflight"):
        now = t.admin.state()[name]
        t.check(
            f"порт {name}: агент і станція не міняли швидкість (тримає сканер)",
            now["speedChanges"] == lines_before[name]["speedChanges"]
            and now["switchedUnderStream"] == lines_before[name]["switchedUnderStream"],
            (lines_before[name], now),
        )
    # The station's frames stop: the agent's failsafe (500 ms, «Тримати» its time more), then nothing goes, so the
    # flight controller's own receiver failsafe takes over.
    hold = agent._hold_s if agent.failsafe == "hold" else 0
    time.sleep(0.5 + hold + 0.5)
    before = t.admin.state()["crsf"]["frames"]
    time.sleep(1.0)
    ask_status()
    t.check(
        "зв’язок зник → кадри CRSF зупинились (failsafe приймача на польотнику)",
        t.admin.state()["crsf"]["frames"] == before and agent._status.get("state") == "failsafe",
        (t.admin.state()["crsf"], agent._status.get("state")),
    )
    agent.setEnabled(False)
    t.admin.cmd("crsf вимк")
    fc.link = {"port": "/dev/ttyS2", "baud": 115200, "protocol": "MAVLink"}


def run_ours_agent_beside_scanner(t, host, shell, login, agent, telemetry, ask_status, encoder):
    """12б. After a power-on the image's FC scanner stays (`uhagent --scan-fc --hold`, holding the UARTs). 2.1.5 on the
    owner's drone, 10 of 10 boots: the station's `pidof uhagent` took it for an agent «that may fly the drone» (no
    telemetry without an agent), never started its own, nothing answered /request/idr: no picture ever. Here the
    station after the boot: its session gone, the arm state unknown; its agent must start beside the scanner."""
    import camera_agent

    t.log("12б. Сканер польотника тримає порти після ввімкнення: станція запускає свого агента поруч")
    cmdlines = "for p in $(pidof uhagent); do tr '\\000' ' ' < /proc/$p/cmdline; echo; done"
    with shell(host, *login) as session:
        _, scanner = session.run(cmdlines)
        _, agents = session.run(camera_agent.AGENT_PIDS)
    t.check("сканер польотника лишився й тримає порти (--scan-fc --hold)", "--scan-fc --hold" in scanner, scanner)
    t.check("агента станції після ввімкнення ще немає (сканер — не агент)", not agents.strip(), (agents, scanner))
    agent._stop_sending()
    agent._next_try = agent._status_at = agent._started_at = 0.0
    known = telemetry.telemetry
    telemetry.telemetry = {}  # no agent = no flight controller data: the arm state is not known
    try:
        agent._ensure()
        answered = t.wait(lambda: bool(ask_status()) and agent.runs_ours_at(host), 10, 0.3)
    finally:
        telemetry.telemetry = known
    t.check("станція запустила свого агента, він відповідає", answered, agent.message)
    t.check("повний кадр через агента", encoder("/request/idr") == 200)
    run_ours_usb_after_power_on(t, host, agent, "mjpg", "USB-камеру лише з MJPG")
    with shell(host, *login) as session:
        _, scanner = session.run(cmdlines)
    t.check("сканер не зупинено: порти й далі тримає він", "--scan-fc --hold" in scanner, scanner)
    run_ours_power_on_picture(t, host, shell, login, agent, ask_status, encoder)
    run_ours_corrupt_picture(t, host, shell, login, agent, ask_status)
    # The next steps start from a camera without the station's agent (as after a boot before 2.1.7): an agent that
    # answers on the LAN tells the WireGuard hub the camera is there (10g looks for it through the rendezvous).
    import camera_journal

    agent._stop_sending()
    with shell(host, *login) as session:
        session.run(camera_agent.STOP)
    t.wait(lambda: not camera_journal.device_agent_alive(DEVICE_ID), camera_journal.AGENT_FRESH_S + 3, 0.3)


def run_ours_corrupt_picture(t, host, shell, login, agent, ask_status):
    """12г. Grey «haze» at 0 % loss (owner's drone 2026-12-10, 2.1.14 on a LAN): the decoder lost a reference nobody
    counted and FFmpeg marked every following frame corrupt. The station's real path (rtp_relay decoder_frame → the
    DAMAGE listener → key_frame through the agent): the corrupt frame is hidden, a whole full frame reaches the relay
    within 1 s; the firmer ask (Waybeam's bitrate one step aside and back) leaves the bitrate as it was."""
    import camera_setup
    import key_frame
    import rtp_relay

    t.log("12г. «Димка» без втрат: биті кадри декодера → повний кадр ≤1 с, бітрейт після «сильнішого» запиту той самий")
    t.admin.cmd("кадр на запит")
    t.wait(lambda: bool(ask_status()) and agent.runs_ours_at(host), 10, 0.3)

    # The station's KeyFrameRequester with camera_agent's encoder bridge, driven on this thread (the e2e reads the
    # agent's answers by hand: agent_ask), as camera_agent.encoder_call / encoder_text do from a worker thread.
    def text(h, path):
        wait = agent_ask(agent, h, [path])[0]
        return int(wait["status"] or 0), str(wait["body"] or "")

    def call(h, path):
        return {"state": "applied" if 200 <= text(h, path)[0] < 300 else "failed"}

    requester = key_frame.KeyFrameRequester(call, lambda: host, run_async=False, text=text)
    probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    probe.connect((host, 9))
    own_ip = probe.getsockname()[0]
    probe.close()
    receiver = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    receiver.bind((own_ip, 0))
    receiver.settimeout(0.2)
    gate = rtp_relay.FrameGate("h265")
    gate.refresh_frames = 15
    healed, hidden, asked, damaged_at = None, None, 0.0, None
    try:
        written = camera_setup.configure_push(
            host, own_ip, receiver.getsockname()[1], [login], lambda h, u, p: shell(h, u, p)
        )
        t.check("адресу відео записано", written.get("state") == "configured", written)
        started = time.monotonic()
        while time.monotonic() - started < 12 and healed is None:
            now = time.monotonic()
            if damaged_at is None and gate.wants_key is False and now - started > 2:
                # The player's check: FFmpeg said «corrupt» while nothing was lost on the way.
                damaged_at = now
                hidden, ask = gate.decoder_frame(True, now)
                if ask:
                    requester.damaged(gate.key_wait_s(now))
            elif gate.wants_key and now - asked >= rtp_relay.KEY_ASK_S:
                asked = now
                requester.damaged(gate.key_wait_s(now))  # the DAMAGE listener (a worker thread asks)
            try:
                data, _ = receiver.recvfrom(65536)
            except OSError:
                continue
            if rtp_relay.is_audio(data) or rtp_relay.parse_rtp(data) is None:
                continue
            frame, _ = gate.feed(data, now, now)
            whole_key = frame and any(rtp_relay.starts_keyframe(p[12:], "h265") for p, _ in frame)
            if whole_key and damaged_at is not None:
                healed = time.monotonic() - damaged_at
    finally:
        receiver.close()
    t.check("битий кадр декодера сховано («⏸ втрати»), а не показано", hidden is True, hidden)
    t.check(
        "повний кадр цілим дійшов до станції за ≤1 с після битого кадру", healed is not None and healed <= 1.0, healed
    )
    before = (t.admin.state().get("encoder") or {}).get("video0", {}).get("bitrate")
    firm = requester._nudge(host)
    after = (t.admin.state().get("encoder") or {}).get("video0", {}).get("bitrate")
    t.check(
        "«сильніший» запит: бітрейт Waybeam на крок убік і назад", firm and before == after and before, (before, after)
    )
    t.admin.cmd("кадр на запит вимк")


def run_ours_power_on_picture(t, host, shell, login, agent, ask_status, encoder):
    """12в. A power-on with «Авто» chosen and Waybeam holding 6 Mbit/s · 5 frames (owner's drone 2026-12-10, 13:18: no
    picture for minutes): «Авто» starts at a pair of the bitrate/frames table, the station's target goes to the camera
    as soon as it answers, and a whole full frame reaches the station's relay within 5 s of the camera answering."""
    import camera_outgoing
    import camera_setup
    import key_frame
    import rtp_relay
    import video_presets

    t.log("12в. Перезапуск живлення зі збереженим «Авто» (6 Мбіт/с · 5 к/с у Waybeam): картинка за ≤5 с")
    # Like Uhiles: a full frame only when asked (intra refresh). The station's session to the camera's agent still
    # stands but nothing answers it (owner's drone 2026-12-10, a power cycle in flight: the asks waited for the gone
    # agent and the picture came 9 s after the camera answered): the station's real ask path has to manage without it.
    t.admin.cmd("кадр на запит")
    agent._status_at = time.monotonic() - 10
    requester = key_frame.KeyFrameRequester(agent.encoder_call, lambda: host)
    answered_at = time.monotonic()
    agent.set_video(DEVICE_ID, {"number": 1})
    agent.set_video_report({"lossPct": 0, "jitterMs": 2, "latencyMs": 20, "lost": True})
    probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    probe.connect((host, 9))
    own_ip = probe.getsockname()[0]
    probe.close()
    receiver = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    receiver.bind((own_ip, 0))
    receiver.settimeout(0.2)
    port = receiver.getsockname()[1]
    gate = rtp_relay.FrameGate("h265")
    gate.join(time.monotonic())  # the player opens: a whole full frame is wanted
    whole_key, asked = None, 0.0
    with shell(host, *login) as session:
        _, after = session.run(camera_outgoing.READ_COMMAND)
    # 12а: the camera forgot the station's address at power-off (S01uhforget); the station writes it below.
    t.check("після вмикання outgoing порожній", camera_outgoing.parse(after)["target"] == "", after)
    try:
        written = camera_setup.configure_push(host, own_ip, port, [login], lambda h, u, p: shell(h, u, p))
        t.check("адресу відео записано одразу, як камера відповіла", written.get("state") == "configured", written)
        while time.monotonic() - answered_at < 8 and whole_key is None:
            now = time.monotonic()
            if gate.wants_key and now - asked >= rtp_relay.KEY_ASK_S:
                asked = now
                requester.damaged()  # what the station's DAMAGE listener does (a worker thread asks)
            try:
                data, _ = receiver.recvfrom(65536)
            except OSError:
                continue
            if rtp_relay.is_audio(data) or rtp_relay.parse_rtp(data) is None:
                continue
            frame, _ = gate.feed(data, now, now)
            if frame and any(rtp_relay.starts_keyframe(p[12:], "h265") for p, _ in frame):
                whole_key = time.monotonic() - answered_at
    finally:
        receiver.close()
        t.admin.cmd("кадр на запит вимк")
    t.check(
        "повний кадр цілим дійшов до станції за ≤5 с після відповіді камери (агента ще немає)",
        whole_key is not None and whole_key <= 5.0,
        whole_key,
    )
    state = {}
    for _ in range(12):
        state = ask_status() and (agent.video_state() or {})
        if state.get("number") == 1 and state.get("fps"):
            break
        time.sleep(0.3)
    kbps, fps = state.get("bitrateKbps") or 0, state.get("fps") or 0
    held = (t.admin.state().get("encoder") or {}).get("video0", {})
    most = video_presets.fps_for_kbps(kbps) or 60
    t.check(
        "«Авто» стартувало з пари з таблиці (кадри за бітрейтом), не з 5 к/с, що лишились у Waybeam",
        state.get("number") == 1 and fps >= 30 and fps <= most and held.get("fps") == fps,
        (state, held),
    )
    agent.set_video(DEVICE_ID, None)


def run_ours_ircut(t, host, shell, login):
    """10ж. Night mode on Uhiles (owner, 2026-12-08): there is no majestic to read the IR-cut filter's pins from; the
    camera knows them itself (our firmware's real uhircut, v0.2.8: U-Boot uh_ircut or the board's, SSC30KQ 23/24)."""
    import camera_inspect

    t.log("10ж. Нічний режим на Uhiles: станція бере піни ІЧ-фільтра з самої камери")
    with shell(host, *login) as session:
        facts = camera_inspect.read_facts(session)
        t.check("піни ІЧ-фільтра SSC30KQ з камери: 23 і 24", facts.get("ircutPins") == [23, 24], facts.get("ircutPins"))
        session.run("uhircut set 78,79")
        own = camera_inspect.parse_ircut(session.run(camera_inspect.READ_ONLY_COMMANDS["ircut"])[1])
        session.run("uhircut set")
        back = camera_inspect.parse_ircut(session.run(camera_inspect.READ_ONLY_COMMANDS["ircut"])[1])
    t.check(
        "свої піни для камери зберігаються (U-Boot) і скидаються", own == [78, 79] and back == [23, 24], (own, back)
    )


def run_wireguard_video(t):
    """10г-WG. Video through a REAL WireGuard tunnel (owner's drone, 2026-12-10: «відео так і не з’явилось» with the
    WireGuard type; wg_video.py). The camera and the PC on one LAN, the tunnel over it; the video first by the cable,
    then pointed at the PC's tunnel address live. Our image's Waybeam (unconnected, 1360-byte payloads) reaches the PC
    through the tunnel, whole at the usual MTU and still with a small one; Waybeam's own way (one connected socket)
    loses everything there, as on the owner's drone."""
    from virtual_camera import waybeam, wg_video

    t.log("10г-WG. Відео через справжній тунель WireGuard (камера й ПК в одній мережі, тип перемкнули в польоті)")
    why = wg_video.available()
    if why:
        if os.environ.get("CI"):
            t.check("справжній WireGuard для перевірки є", False, why)
        else:
            t.log(f"   пропущено: {why}")
        return
    image = waybeam.default_config()["outgoing"]
    connected, payload = image["connectedUdp"] is not False, image["maxPayloadSize"]
    budget = wg_video.TUNNEL_MTU - 28  # the largest datagram inside the tunnel without splitting it (IPv4 + UDP)
    try:
        _wireguard_video_checks(t, connected, payload, budget)
    except (RuntimeError, OSError) as error:
        t.check("справжній тунель WireGuard зібрано", False, error)


def _wireguard_video_checks(t, connected, payload, budget):
    from virtual_camera import wg_video

    with wg_video.Bench() as bench:
        t.check("тунель піднявся (рукостискання по кабелю)", bench.handshake())
        got = bench.run(connected, payload)
        t.check("спершу відео йде кабелем", got["lan"] > 20, got)
        t.check(
            f"після перемикання відео йде тунелем (за {got['first'] if got['first'] is None else round(got['first'], 2)} с)",
            got["tunnel"] > 20 and got["first"] is not None and got["first"] <= 1.0,
            got,
        )
        t.check(f"кожен пакет цілий у тунелі (найбільший {got['biggest']} ≤ {budget} Б)", 0 < got["biggest"] <= budget)
        small = bench.run(connected, payload, mtu=1280)
        t.check("малий MTU тунелю (1280): відео все одно доходить", small["tunnel"] > 20, small)
        old = bench.run(True, 1400)
        t.check(
            "старий Waybeam (один «підключений» сокет): у тунелі губиться все — так було на 0.2.12",
            old["lan"] > 20 and old["tunnel"] == 0,
            old,
        )


def run_ours_meet(t, host, shell, login):
    """10g. The group's PC changed network (home Wi-Fi → Starlink): the camera knew only the old address. Through the
    rendezvous (meet.py; a stand-in of tools/meet_worker here) the hub publishes its new place, the camera finds it
    (our firmware's real uhwg), and the hub points at the camera's place while the camera is silent (punching both
    NATs). The «hub» is this test: a handshake happens only while the camera points at its current address."""
    from types import SimpleNamespace

    import camera_prepare
    import meet
    import wireguard_hub as wh
    from virtual_camera.meet import MeetStandIn

    t.log("10g. ПК групи змінив мережу (Wi-Fi → Starlink): камера й станція знаходять одна одну через довідник")
    present = bool(t.admin.state().get("wireguard"))
    t.check("uhwg нашої прошивки на віртуальній камері", present)
    if not present:
        return
    probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    probe.connect((host, 9))
    own_ip = probe.getsockname()[0]
    probe.close()
    stand_in = MeetStandIn("0.0.0.0")
    url = f"http://{own_ip}:{stand_in.url.rsplit(':', 1)[1]}"
    hub_key = "H" * 42 + "A="
    old_id = meet.id_for(hub_key)  # the public id of older stations: published only while a camera holds it
    home, starlink, sim = "198.51.100.7", "203.0.113.50", "100.64.20.3"
    place = {"pc": home, "state": "upnp"}

    class Backend:
        requests: list = []

        def installed(self):
            return True

        def wireguard_present(self):
            return True

        def public_key(self):
            return hub_key

        def apply(self, text):
            self.requests.append(text)
            return True, "ok"

    def reach():
        state = place["state"]
        points = [f"{place['pc']}:{wh.PORT}"] if state == "upnp" else []
        return {"state": state, "ok": state == "upnp", "message": wh.REACH_TEXT[state], "endpoints": points}

    def status():
        with shell(host, *login) as session:
            return wh.parse_status(session.run(wh.STATUS_COMMAND)[1])

    def alive(_ip):
        # the last handshake's time stays after the hub is gone (as in the kernel): alive = pointed at its place now
        now = status()
        _code, at = camera(f"cat {rootfs_hub_at()}")
        return now.get("handshake", -1) >= 0 and now.get("endpoint") == str(at).strip()

    def camera(command):
        with shell(host, *login) as session:
            return session.run(command)

    backend = Backend()
    work = Path(tempfile.mkdtemp(prefix="vcam-e2e-meet-"))
    hub = wh.WireGuardHub(
        peers_path=work / "wg-peers.json",
        backend=backend,
        reach=reach,
        run_async=False,
        timer=False,
        platform="win32",
        meet_url=url,
        alive=alive,
        gather=lambda: ("192.168.1.10", ""),
        vault=make_fakes()[1](),  # a kept token: the hub's secret id (audit 2026-12-18), taken by the real uhwg
    )
    hub_id = hub.meet_id()
    try:
        t.check("id хаба в довіднику секретний (не з публічного ключа)", hub_id != old_id and len(hub_id) == 32, hub_id)
        stand_in.public.update(station=home, **{hub_id: home, old_id: home})
        hub.checkReach()
        camera(f"echo {home}:{wh.PORT} > {rootfs_hub_at()}")
        with shell(host, *login) as session:
            station = SimpleNamespace(_wireguard=hub, _touch=camera_prepare.CameraTouch(armed=lambda: False))
            out = camera_prepare.CameraPreparation._wireguard_step(station, session, DEVICE_ID)
            _, conf = session.run(f"cat {wh.CAMERA_CONFIG}")
            _, camera_key = session.run(wh.PUBKEY_COMMAND)
        stand_in.public[meet.id_for(camera_key.strip())] = sim
        t.check(
            "«Підготовка» записала на камеру довідник і її порт",
            out.get("state") == "ok"
            and f"meet={url}" in conf
            and f"meet_hub={hub_id}" in conf
            and "listen=51848" in conf,
            (out, conf),
        )
        t.check("камера з’єдналася з ПК вдома", alive(""), status())
        camera("uhwg meet-tick 0")
        record = stand_in.records.get(meet.id_for(camera_key.strip())) or {}
        t.check(
            "камера повідомила довіднику свою адресу й порт 51848",
            record.get("ip") == sim and (record.get("rec") or {}).get("port") == 51848,
            record,
        )
        hub.meetTick()
        t.check("станція повідомила довіднику адресу ПК", (stand_in.records.get(hub_id) or {}).get("ip") == home)

        t.log("   ПК переїхав на Starlink (сіра адреса)")
        place.update(pc=starlink, state="cgnat")
        stand_in.public.update(station=starlink, **{hub_id: starlink, old_id: starlink})
        camera(f"echo {starlink}:{wh.PORT} > {rootfs_hub_at()}")
        t.check("камера втратила ПК (знає лише стару адресу)", not alive(""), status())
        hub.meetTick()
        t.check("довідник знає нову адресу ПК", (stand_in.records.get(hub_id) or {}).get("ip") == starlink)
        t.check(
            "хаб шле назустріч камері (її адреса з довідника)",
            f" {sim}:51848" in (backend.requests[-1] if backend.requests else ""),
            backend.requests[-1:],
        )
        t.check(
            "«Зв’язок» пояснює: інтернет ПК не приймає з’єднань",
            hub.meetReason(DEVICE_ID).startswith("Інтернет ПК не приймає з’єднань (Starlink/SIM)"),
            hub.meetReason(DEVICE_ID),
        )
        camera("uhwg meet-tick 1")
        now = status()
        t.check(
            "камера знайшла ПК через довідник і з’єдналася",
            now.get("handshake", -1) >= 0 and now.get("endpoint") == f"{starlink}:{wh.PORT}",
            now,
        )
        hub.meetTick()
        t.check("камера знову на зв’язку: пояснення зникло", hub.meetReason(DEVICE_ID) == "", hub.meetReason(DEVICE_ID))
        run_ours_video_after_move(t, host, shell, login, own_ip, home)
        run_ours_fast_return(t, host, shell, login, hub, stand_in, camera, alive, place, starlink)
        run_ours_cable_moved(t, stand_in, camera, alive, meet.id_for(camera_key.strip()))
        run_ours_stations(t, host, shell, login, url, stand_in, camera, alive, camera_key.strip())
        run_ours_ipv6(t, host, shell, login, own_ip)
    finally:
        camera(
            "[ -s /var/run/uhwg-watch.pid ] && kill $(cat /var/run/uhwg-watch.pid) 2>/dev/null; rm -f /var/run/uhwg-watch.pid; true"
        )
        camera("uhwg clear")
        stand_in.close()


def run_ours_stations(t, host, shell, login, url, stand_in, camera, alive, camera_key):
    """10g-. Plan «акаунти і групи», step 4 (firmware uhwg): the camera keeps one WireGuard peer per station of its
    group beside the hub, has its own pass to the cloud (given by «Підготовка», pinned in the cloud), and drops a
    station removed from its group by itself — only on the ground (FLIGHT SAFETY: armed = nothing changes)."""
    from types import SimpleNamespace

    import camera_guard
    import camera_pass
    import camera_prepare
    import meet

    t.log("10g-. Камера знає кожну станцію напряму; свій пропуск до хмари; видалена станція зникає лише на землі")
    _code, out = camera(camera_pass.HASH_COMMAND)
    if camera_pass.parse_hash(out) is None:
        t.check("uhwg з кількома станціями на віртуальній камері", False, out)
        return
    t.check("«Підготовка» вже дала камері пропуск до хмари", camera_pass.parse_hash(out) not in (None, "none"), out)
    camera("uhwg token clear")  # this part's own store (below): the camera starts with no pass
    current = camera_pass.new_pass()

    class Store:
        def cloud_pass(self, _device_id, create=True):
            return {"current": current, "previous": []}

    cam_id = meet.id_for(camera_key)
    before = os.environ.get("FPV_MEET_URL")
    os.environ["FPV_MEET_URL"] = url
    try:
        with shell(host, *login) as session:
            out = camera_prepare.CameraPreparation._pass_step(
                SimpleNamespace(_passwords=Store(), _armed=lambda: False), session, DEVICE_ID
            )
    finally:
        if before is None:
            os.environ.pop("FPV_MEET_URL", None)
        else:
            os.environ["FPV_MEET_URL"] = before
    held = camera_pass.parse_hash(camera(camera_pass.HASH_COMMAND)[1])
    t.check(
        "«Підготовка» дала камері її пропуск до хмари й закріпила його там",
        out.get("state") == "ok"
        and out.get("cloud")
        and held == camera_pass.pass_hash(current)
        and stand_in.passes.get(cam_id) == held,
        out,
    )

    st1, st2 = "1" * 43 + "=", "2" * 43 + "="
    lines = [camera_pass.peer_line(st1, "10.48.0.2/32"), camera_pass.peer_line(st2, "10.48.0.3/32")]

    def peers():
        return {p["key"] for p in camera_pass.parse_peers(camera(camera_pass.PEER_LIST_COMMAND)[1])}

    try:
        camera(camera_guard.note_command(False, "0123456789abcdef"))
        code, _ = camera(camera_pass.peers_command(lines))
        t.check(
            "камера тримає дві станції групи, а хаб на зв’язку як був",
            code == 0 and peers() == {st1, st2} and alive(""),
            camera("uhwg status")[1],
        )
        camera(camera_guard.note_command(True, "0123456789abcdef"))
        code, _ = camera(camera_pass.peers_command(lines[:1]))
        t.check(
            "дрон заармлений: камера відмовляє міняти станції",
            code == camera_pass.ARMED_EXIT and peers() == {st1, st2},
            code,
        )
        t.check("станцію видалено з групи (хмара)", camera_pass.write_removed(camera_key, current, [st1], base=url))
        camera("uhwg removed-tick")
        t.check("у польоті камера видалену станцію не чіпає", peers() == {st1, st2}, peers())
        camera(camera_guard.note_command(False, "0123456789abcdef"))
        camera("uhwg removed-tick")
        t.check(
            "після посадки камера сама прибрала видалену станцію, решта й хаб на місці",
            peers() == {st2} and alive(""),
            peers(),
        )
    finally:
        camera(f"rm -f {camera_guard.NOTE} {camera_guard.NOTE}.*")
        camera(camera_pass.peers_command([]))


def run_ours_ipv6(t, host, shell, login, own_ip):
    """10g+++. «IPv6» for our firmware (owner, 2026-12-08 «Увімкни ipv6»; firmware #15): the pilot picks it, the camera
    pushes to udp://[PC's IPv6]:port within 10 s, in flight too; the agent and the settings go to the camera's IPv6
    address read from the camera itself. A documentation address on this computer's loopback stands for both public
    addresses (camera and PC on one machine), so the station's «public» check is told to take it."""
    import camera_inspect
    import camera_outgoing
    import camera_setup
    import connection_profiles as cp
    import connections_runtime
    from connections_runtime import ConnectionsRuntime

    v6 = "2001:db8:47::10"
    t.log("   «IPv6» (наша прошивка): камера шле відео на IPv6 ПК за ≤10 с")
    admin = Admin(host)
    answer = admin.cmd(f"ipv6 {v6}")
    receiver6 = receiver = None
    rt = None
    real_global = connections_runtime._ipv6_global
    connections_runtime._ipv6_global = lambda a: str(a).startswith("2001:db8:47:") or real_global(a)
    try:
        if not t.check("камера отримала IPv6-адресу", v6 in answer, answer):
            return
        with shell(host, *login) as session:
            _, out = session.run(camera_inspect.READ_ONLY_COMMANDS["ipv6"])
        # parse_global_ipv6 rightly drops documentation addresses; here only its pattern is checked.
        seen = [a for a in camera_inspect.parse_global_ipv6(out.replace(v6, "2001:4860::10")) if a] and [v6]
        t.check("станція читає IPv6 камери з самої камери (ip -6 addr)", seen == [v6], out)
        receiver = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        receiver.bind((own_ip, 0))
        port = receiver.getsockname()[1]
        receiver6 = socket.socket(socket.AF_INET6, socket.SOCK_DGRAM)
        receiver6.bind((v6, port))

        class Devices:
            items = [
                {
                    "id": DEVICE_ID,
                    "host": host,
                    "onboardingState": "ready",
                    "openipcIdentity": {"prepared": {"ours": True}},
                }
            ]
            homeItems = items
            streams: list = []

        work = Path(tempfile.mkdtemp(prefix="vcam-e2e-ipv6-"))
        store = cp.ConnectionStore(work / "connections.json")
        store.save({DEVICE_ID: {"pushPort": port, "starlink": seen[0] if seen else v6, "starlinkSource": "camera"}})
        rt = ConnectionsRuntime(
            Devices(),
            store,
            run_async=False,
            listen=False,
            camera_setup=lambda h, address, p: camera_setup.configure_push(h, address, p, [login], shell),
            lan_for=lambda _h: own_ip,
            pc_ipv6=lambda: v6,
        )

        def first_rtp(sock, start, limit=10.0):
            sock.settimeout(0.2)
            while time.monotonic() - start < limit:
                try:
                    data, _ = sock.recvfrom(2048)
                except OSError:
                    continue
                if len(data) > 12 and data[0] >> 6 == 2:
                    return time.monotonic() - start
            return None

        rt.refresh()
        rt.select(DEVICE_ID, "local")
        first_rtp(receiver, time.monotonic())
        rt.pauseListening()  # the flight screen
        t.check(
            "тип «IPv6» доступний (IPv6 є і на ПК, і на камері)",
            rt.statuses[DEVICE_ID]["starlink"]["state"] not in ("unconfigured", "unsupported"),
            rt.statuses[DEVICE_ID]["starlink"],
        )
        start = time.monotonic()
        rt.select(DEVICE_ID, "starlink")
        took = first_rtp(receiver6, start)
        with shell(host, *login) as session:
            _, out = session.run(camera_outgoing.READ_COMMAND)
        target = camera_outgoing.parse(out)["target"]
        t.check("«IPv6»: ціль відео = udp://[IPv6 ПК]:порт", target == f"udp://[{v6}]:{port}", target)
        t.check(
            "керування й агент — на IPv6-адресу камери", rt.control_host(DEVICE_ID) == v6, rt.control_host(DEVICE_ID)
        )
        t.check(
            f"перемкнули на «IPv6» у польоті → відео за {took if took is None else round(took, 1)} с (≤10 с)",
            took is not None and took <= 10,
        )
        start = time.monotonic()
        rt.select(DEVICE_ID, "local")
        back = first_rtp(receiver, start)
        t.check(
            f"назад на «локальна мережа» → відео за {back if back is None else round(back, 1)} с (≤10 с)",
            back is not None and back <= 10,
        )
        t.log(
            f"   секунд до відео: IPv6 {took if took is None else round(took, 1)}, назад LAN "
            f"{back if back is None else round(back, 1)}"
        )
    finally:
        connections_runtime._ipv6_global = real_global
        if rt is not None:
            rt.stop()
        for sock in (receiver, receiver6):
            if sock is not None:
                sock.close()
        admin.cmd("ipv6 вимк")


def run_ours_video_after_move(t, host, shell, login, own_ip, public):
    """10g+. The pilot's connection type decides where our camera sends its video (owner, 2026-12-08), and each
    change reaches the camera in under 10 s, in flight too. Real camera, 2026-12-08: after the PC moved, the video
    went to the PC's public address though WireGuard was the way that worked — the public address is the target
    ONLY for «Адреса станції». Here the LAN and the tunnel both reach the virtual camera at its own address, this
    PC's address toward it stands for both of the station's addresses, and «Адреса станції» is a documentation
    address nobody answers at (its video goes nowhere)."""
    import camera_outgoing
    import camera_setup
    import connection_profiles as cp
    from connections_runtime import ConnectionsRuntime

    t.log("   Тип підключення вибирає пілот: камера шле відео туди за ≤10 с (і в польоті)")
    receiver = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    receiver.bind((own_ip, 0))
    port = receiver.getsockname()[1]
    nowhere = "192.0.2.50"

    class Devices:
        items = [
            {"id": DEVICE_ID, "host": host, "onboardingState": "ready", "openipcIdentity": {"prepared": {"ours": True}}}
        ]
        homeItems = items
        streams: list = []

    class Tunnel:
        state = "ready"

        def address_of(self, _device_id):
            return host

        def own_address(self):
            return own_ip

    work = Path(tempfile.mkdtemp(prefix="vcam-e2e-move-"))
    store = cp.ConnectionStore(work / "connections.json")
    store.save({DEVICE_ID: {"static": nowhere, "staticSource": "manual", "pushPort": port}})
    rt = ConnectionsRuntime(
        Devices(),
        store,
        run_async=False,
        listen=False,
        camera_setup=lambda h, address, p: camera_setup.configure_push(h, address, p, [login], shell),
        lan_for=lambda _h: own_ip,
        wireguard=Tunnel(),
    )

    def target():
        with shell(host, *login) as session:
            _, out = session.run(camera_outgoing.READ_COMMAND)
        return camera_outgoing.parse(out)["target"]

    def video_after(start, limit=10.0):
        """Seconds from ``start`` to the first RTP packet, or None within ``limit``."""
        receiver.settimeout(0.2)
        while time.monotonic() - start < limit:
            try:
                data, _ = receiver.recvfrom(2048)
            except OSError:
                continue
            if len(data) > 12 and data[0] >> 6 == 2:
                return time.monotonic() - start
        return None

    def drain():
        receiver.settimeout(0.05)
        try:
            while True:
                receiver.recvfrom(2048)
        except OSError:
            pass

    try:
        rt.refresh()
        rt.select(DEVICE_ID, "cloud")
        t.check(
            "«Через WireGuard»: ціль відео = адреса станції в тунелі, не публічна IP ПК",
            target() == f"udp://{own_ip}:{port}" and nowhere not in target() and public not in target(),
            target(),
        )
        t.check("відео доходить через тунель", video_after(time.monotonic()) is not None)
        rt.pauseListening()  # the flight screen
        times = {}
        for kind, label in (
            ("static", "статична IP"),
            ("local", "локальна мережа"),
            ("static", ""),
            ("cloud", "WireGuard"),
        ):
            start = time.monotonic()
            rt.select(DEVICE_ID, kind)
            if kind == "static":
                t.check(
                    f"«Адреса станції»: камера шле на неї ({time.monotonic() - start:.1f} с)",
                    target() == f"udp://{nowhere}:{port}" and time.monotonic() - start <= 10,
                    target(),
                )
                time.sleep(1)  # the camera restarts its video towards there: nothing more comes here
                drain()
                continue
            took = video_after(start)
            times[label] = took
            t.check(
                f"перемкнули на «{label}» у польоті → відео за {took if took is None else round(took, 1)} с (≤10 с)",
                took is not None and took <= 10,
            )
        t.log("   секунд до відео після зміни типу: " + ", ".join(f"{k} {v:.1f}" for k, v in times.items() if v))
    finally:
        rt.stop()
        receiver.close()


def run_ours_fast_return(t, host, shell, login, hub, stand_in, camera, alive, place, starlink):
    """10g++. The PC changes provider while WireGuard is the chosen way (owner, 2026-12-08: video back in under 10 s).
    uhwg watch runs on the camera as on the real one; the station looks at its network every 2 s (here: the change is
    told to the hub 2 s after it happened, the worst case), publishes the new place, the camera notices its heartbeat
    stopped (3 s), asks the rendezvous every 2 s and points at the new place. The video's target (the station's
    tunnel address) never changes, so the tunnel back = the video back."""
    import meet
    import wireguard_hub as wh

    t.log("   ПК змінив провайдера при «Через WireGuard»: відео має повернутися за ≤10 с")
    hub_id = hub.meet_id()
    new_home = "198.51.100.80"
    place.update(pc=starlink, state="upnp")
    camera(f"echo {starlink}:{wh.PORT} > {rootfs_hub_at()}")
    # as S42uhwg on the camera: uhwg watch in the background
    camera(
        "[ -s /var/run/uhwg-watch.pid ] && kill $(cat /var/run/uhwg-watch.pid) 2>/dev/null; rm -f /var/run/uhwg-watch.pid; true; start-stop-daemon -S -b -q -m -p /var/run/uhwg-watch.pid -x /usr/bin/uhwg -- watch"
    )
    looked = {"net": ("192.168.1.10", "", "gw-a")}
    hub._net_look = lambda: looked["net"]
    hub.netLook()
    ok = t.wait(lambda: alive(""), 15, 0.5)
    time.sleep(3)  # the heartbeat (bytes received every second) is seen by uhwg
    _code, running = camera("kill -0 $(cat /var/run/uhwg-watch.pid) 2>/dev/null && echo running; true")
    t.check("камера на зв’язку з ПК через тунель, uhwg watch працює", ok and str(running).strip() != "", running)
    # The PC moves: another provider, another public address.
    start = time.monotonic()
    place.update(pc=new_home, state="upnp")
    stand_in.public.update(station=new_home, **{hub_id: new_home, meet.id_for(hub.hub_key()): new_home})
    camera(f"echo {new_home}:{wh.PORT} > {rootfs_hub_at()}")
    time.sleep(2)  # the station looks at its network every 2 s
    looked["net"] = ("192.168.5.20", "", "gw-b")
    hub.netLook()
    t.check(
        "станція одразу опублікувала нове місце ПК",
        (stand_in.records.get(hub_id) or {}).get("ip") == new_home,
        stand_in.records.get(hub_id),
    )
    back = t.wait(lambda: alive(""), 12, 0.25)
    took = time.monotonic() - start
    t.check(
        f"камера знайшла ПК після зміни провайдера за {took:.1f} с (≤10 с)", back and took <= 10, camera("uhwg status")
    )
    t.log(f"   секунд від зміни мережі ПК до тунелю (а з ним відео): {took:.1f}")


def run_ours_cable_moved(t, stand_in, camera, alive, camera_id):
    """10g++++. The camera's cable moved from the home router to a Starlink one without a power cycle (the owner's drone,
    2026-12-08: it kept its old address, never published itself, the tunnel never came back). Firmware v0.2.7: uhwg
    watch sees the cable come back, asks DHCP again (rootfs' udhcpc stand-in: this computer's network is never
    touched), and the new address makes the camera publish itself at once. uhwg watch is still running (10g++)."""
    t.log("10g++++. Кабель камери переткнули в інший роутер без перезапуску: нова адреса, камера одразу в довіднику")
    starlink_camera = "100.64.77.9"
    camera(
        "mkdir -p /etc/network/interfaces.d /sys/class/net/eth0; rm -f /var/run/vcam-udhcpc.log /etc/vcam/lease; "
        "echo 'iface eth0 inet dhcp' > /etc/network/interfaces.d/eth0; echo 1 > /sys/class/net/eth0/carrier"
    )
    try:
        time.sleep(2)  # uhwg watch has seen the cable in
        t.check("камера на зв’язку, кабель у домашньому роутері", alive(""), camera("uhwg status"))
        camera("echo 0 > /sys/class/net/eth0/carrier")
        time.sleep(3)
        stand_in.public[camera_id] = starlink_camera
        camera("echo 192.168.100.23 > /etc/vcam/lease; echo 1 > /sys/class/net/eth0/carrier")
        start = time.monotonic()
        asked = t.wait(lambda: "-i eth0" in str(camera("cat /var/run/vcam-udhcpc.log 2>/dev/null; true")[1]), 5, 0.25)
        t.check("кабель знову є: камера попросила нову адресу (DHCP)", asked, camera("cat /var/run/vcam-udhcpc.log"))
        published = t.wait(lambda: (stand_in.records.get(camera_id) or {}).get("ip") == starlink_camera, 8, 0.25)
        took = time.monotonic() - start
        t.check(
            f"камера одразу повідомила довіднику нову адресу ({took:.1f} с, ≤5 с)",
            published and took <= 5,
            stand_in.records.get(camera_id),
        )
        t.check("тунель до ПК живий", t.wait(lambda: alive(""), 10, 0.5), camera("uhwg status"))
    finally:
        camera(
            "rm -rf /etc/network/interfaces.d/eth0 /sys/class/net/eth0/carrier /etc/vcam/lease /var/run/vcam-udhcpc.log "
            "/var/run/uhwg.link /var/run/uhwg.ip; true"
        )


def rootfs_hub_at():
    from virtual_camera import rootfs

    return rootfs.HUB_AT


def run_ours_update(t, host, devices, prep, add, marks, shell, login, pump):
    """10f. «Оновити» (owner, 2026-12-07 «Б»): our firmware on an OLDER version of ours stays on the home screen
    («Є нова прошивка · Оновити», flight waits); one press → one question → the network flash with our pinned image
    (here: the virtual camera's own), the camera's settings KEPT (no -n) → it comes back at ANOTHER address (the record
    still has the old one) → found by its token → «Підготовка» → ready with video and the agent; the record, its name
    and its place on the home screen kept, nothing asked of the person."""
    import camera_agent
    import camera_setup
    import firmware_pin
    import flash_mark

    t.log("10f. Старіша версія нашої прошивки → «Оновити» → камера сама повернулась")
    old = "0.0-virtual"
    with shell(host, *login) as session:
        session.run(
            "v=$(sed 's/^UHYLIANT_VERSION=.*/UHYLIANT_VERSION=" + old + "/' /etc/os-release); "
            'rm -f /etc/os-release; printf "%s\n" "$v" > /etc/os-release'
        )
        _, release = session.run(firmware_pin.RELEASE_COMMAND)
    t.check("на камері старіша версія нашої прошивки", f"UHYLIANT_VERSION={old}" in release, release)
    prep.recheck_soon()
    prep.check()  # the 5-minute check, now
    block = prep.blockFor(DEVICE_ID)
    t.check(
        "картка: «Є нова прошивка … · Оновити», політ чекає",
        block.get("state") == "update" and "Є нова прошивка" in block.get("text", ""),
        (block, prep.states),
    )
    t.check("камера лишилась на головному екрані", devices.items[0].get("onboardingState") == "ready", devices.items[0])
    name = devices.items[0].get("displayName")
    add.update(DEVICE_ID)
    t.check(
        "одне питання перед оновленням",
        add.phase == "confirm" and add.updating and "Оновити прошивку камери" in add.question,
        (add.phase, add.question),
    )
    before = t.admin.state()
    boots, mark_before = before["boots"], before["flashMark"]
    t.check("кроку «Перше налаштування» в оновленні немає", "claim" not in [x["key"] for x in add.steps], add.steps)
    # What the window showed while the camera updated (owner 2026-12-10, option «А»): the running step, the camera's
    # own Ukrainian stage, the grey line under it and the camera's own (English) line, which is never shown.
    shown = []

    def note():
        running = next((x for x in add.steps if x["state"] == "work"), None)
        job = add._reflash.stateFor(DEVICE_ID) or {}
        entry = (
            running["key"] if running else add.phase,
            str(job.get("text") or ""),
            add.detail,
            str(job.get("detail") or "") if add.phase == "flash" else "",
            running is not None and running["bar"] >= 0,
        )
        if not shown or shown[-1] != entry:
            shown.append(entry)

    add.changed.connect(note)
    # Owner's camera 2026-12-10: after «Оновити» it took a new DHCP address and the station's logins were refused (22×,
    # «1 fails»: passwords on a key-only camera), the window searched for minutes. Every refused login is counted here.
    refused = []
    note_refused = camera_setup._note_refused

    def count_refused(mark):
        refused.append(mark[:3])
        note_refused(mark)

    camera_setup._note_refused = count_refused
    add.confirm()
    t.check("камера прийняла оновлення й перезапускається", add.phase in ("reboot", "prepare"), (add.phase, add.text))
    # The router gave the camera another address meanwhile: the record still points at the old one.
    gone = "10.255.255.1"
    devices.items[0]["host"] = gone
    back = t.wait(lambda: (lambda s: s["powered"] and s["boots"] > boots and s)(t.admin.state()), timeout=180, every=1)
    # What a search does when it sees the camera's new build: the record's firmware says so, «prepared» dropped
    # (devices.saveDiscoveredCamera). Right after it the station tried passwords on the owner's camera.
    identity = devices.items[0].setdefault("openipcIdentity", {})
    identity.pop("prepared", None)
    identity["firmware"] = firmware_pin.OWN_NAME + " " + str((back or {}).get("version") or "0.0-new")
    t.check("камера повернулась з нашою прошивкою", bool(back) and back.get("firmware") == "uhyliant", back)
    t.check(
        "налаштування камери не стерто (sysupgrade без -n): мітка й ID на місці",
        bool(back) and back.get("flashMark") == mark_before and back.get("cameraId") == DEVICE_ID,
        back,
    )
    started = time.monotonic()
    pump(lambda: add.phase in ("done", "failed"), 300)
    camera_setup._note_refused = note_refused
    add.changed.disconnect(note)
    t.check(
        f"після перезапуску вікно дійшло до кінця за {round(time.monotonic() - started)} с без жодного відхиленого входу",
        add.phase == "done" and not refused,
        (add.phase, add.text, refused),
    )
    t.check("«✓ Прошивку оновлено»", add.phase == "done" and "Прошивку оновлено" in add.text, (add.phase, add.text))
    keys = [x[0] for x in shown]
    t.check(
        "вікно показувало кроки зі смужкою: передача з %, запис, перезапуск, підготовка",
        any(x[1].startswith("Передаю прошивку на камеру ·") for x in shown)
        and {"send", "write", "reboot", "prepare"} <= set(keys)
        and all(x[4] for x in shown if x[0] in ("send", "write", "reboot")),
        shown,
    )
    t.check(
        "англійських рядків камери у вікні немає",
        all(not x[3] or x[2] != x[3] for x in shown) and not any("SSH" in x[1] for x in shown),
        shown,
    )
    t.check("станція сама знайшла камеру на новій адресі", devices.items[0].get("host") == host, devices.items[0])
    with shell(host, *login) as session:
        _, release = session.run(firmware_pin.RELEASE_COMMAND)
    t.check(
        "ключ станції працює після оновлення; на камері закріплена версія",
        firmware_pin.release_ok(release, virtual=True),
        release,
    )
    prepared = devices.items[0]["openipcIdentity"].get("prepared") or {}
    t.check(
        "підготовлено знову, оновлення більше не пропонується, політ дозволено",
        prepared.get("ours") and prep.updateFor(DEVICE_ID) == {} and prep.blockFor(DEVICE_ID) == {},
        (prepared, prep.blockFor(DEVICE_ID)),
    )
    item = devices.items[0]
    t.check(
        "той самий запис, назва й місце на головному екрані",
        item["id"] == DEVICE_ID and item.get("displayName") == name and item.get("onboardingState") == "ready",
        item,
    )
    mark = flash_mark.parse(t.admin.state()["flashMark"])
    t.check("мітка цієї станції на камері лишилась", marks.trust(mark, [t.admin.state()["mac"]]) == "own", mark)
    t.check("незавершених прошивок немає", marks.pending_for(DEVICE_ID) == {}, marks.pending_for(DEVICE_ID))

    # Video to the station's address and the agent: set again by the station after the update.
    probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    probe.connect((host, 9))
    own_ip = probe.getsockname()[0]
    probe.close()
    receiver = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    receiver.bind((own_ip, 0))
    receiver.settimeout(5)
    result = camera_setup.configure_push(host, own_ip, receiver.getsockname()[1], prep._passwords.logins(host), shell)
    try:
        data, _ = receiver.recvfrom(2048)
        got = result.get("state") == "configured" and len(data) > 12 and data[0] >> 6 == 2
    except OSError as error:
        got, data = False, error
    receiver.close()
    t.check("після оновлення відео знову приходить на станцію", got, (result, f"{data!r:.80}"))
    Devices_, Vault_, Connections, FcLink, Actions, Telemetry = make_fakes()
    agent = camera_agent.CameraAgent(
        devices, Connections(host), lambda h: shell(h, *login), FcLink(), Actions(), Telemetry(), run_async=False
    )
    devices.activeId = DEVICE_ID
    agent._ensure()
    t.check("агент камери знову працює", bool(agent._session) and t.admin.state()["agentRunning"], agent.message)
    # This agent has no Credential Manager, so for the camera it is another station: the next step's one would wait 20 s
    # for its start to end (agent_guard, «starting»).
    with shell(host, *login) as session:
        session.run(f"rm -f {camera_agent.CLAIM}")


def run_ours_two_copies(t, c):
    """10j. «Оновити» with two copies of the firmware (camera_copies): the camera is asked (one restart), the new one is
    written beside the old one and starts on trial, «готово» only once the camera confirmed it; a new one without video
    is given up by the camera itself and the flight stays free; a camera that cannot has today's update, said so."""
    import camera_copies

    def host_for(_device_id):
        return c.devices.items[0].get("host") or c.host

    watch = camera_copies.CopiesWatch(
        lambda device_id, host: c.passwords.with_factory(host),
        c.shell,
        host_for,
        armed=lambda device_id: False,
        station=lambda: "0123456789abcdef",
    )
    said = []
    c.reflash.copies = c.prep.copies = c.add.copies = watch
    watch.changed.connect(c.add._update)
    c.add.changed.connect(lambda: said.append((c.add.phase, c.reflash.stateFor(DEVICE_ID).get("text", ""))))

    def update(*commands):
        for command in commands:
            t.admin.cmd(command)
        said.clear()
        c.prep.recheck_soon()
        c.prep.check()
        offered = c.prep.blockFor(DEVICE_ID)
        c.add.update(DEVICE_ID)
        c.add.confirm()
        c.pump(lambda: c.add.phase in ("done", "failed"), 240)
        return offered

    t.log("10й. Дві копії прошивки: «Оновити», пробний старт, підтвердження")
    boots = t.admin.state()["boots"]
    offered = update("копії так", "копії версія 0.0-virtual")
    t.check("стару версію запропоновано оновити", offered.get("state") == "update", offered)
    now = t.admin.state()
    t.check("«✓ Прошивку оновлено»", c.add.phase == "done", (c.add.phase, c.add.text, now["copies"], said[-12:]))
    t.check(
        "камера має дві копії, нову підтвердила сама; перезапусків два (питання завантажувачу й нова прошивка)",
        now["copies"]["layout"] == "ab" and now["copies"]["state"] == "ok" and now["boots"] == boots + 2,
        (now["copies"], boots, now["boots"]),
    )
    t.check("вікно показало перевірку нової прошивки", "trial" in [x[0] for x in said], said)
    t.check("«ПЗ камери»: є запасна копія", watch.textFor(DEVICE_ID) == "є запасна копія", watch.textFor(DEVICE_ID))
    t.check("політ дозволено", c.prep.blockFor(DEVICE_ID) == {}, c.prep.blockFor(DEVICE_ID))
    t.check("ID і ключ станції лишились", now["cameraId"] == DEVICE_ID and now["authorizedKeys"] == 1, now)

    t.log("10й. Нова прошивка без відео: камера сама повернулась на попередню")
    update("копії версія 0.0-virtual", "копії погана")
    now = t.admin.state()["copies"]
    t.check(
        "вікно каже, що камера працює на попередній прошивці",
        c.add.phase == "failed" and "камера працює на попередній v0.0" in c.add.text and "немає відео" in c.add.text,
        (c.add.phase, c.add.text, now),
    )
    c.prep.recheck_soon()
    c.prep.check()
    block = c.prep.blockFor(DEVICE_ID)
    t.check("політ не заблоковано, оновити можна ще раз", not block.get("state") and block.get("update"), block)
    c.add.close()

    t.log("10й. Камера, що не може мати двох копій: оновлення, як досі")
    update("копії ні", "копії версія 0.0-virtual")
    now = t.admin.state()["copies"]
    t.check("оновлено в єдину копію", c.add.phase == "done" and now["layout"] == "one", (c.add.phase, c.add.text, now))
    t.check("станція сказала, що запасної копії не буде", camera_copies.TEXT["one-copy"] in [x[1] for x in said], said)
    t.admin.cmd("копії вимк")
    c.reflash.copies = c.prep.copies = c.add.copies = None


# The two parts CI runs side by side, each on its own virtual camera (job «virtual-camera-e2e»), so that the longest job of
# a pull request is half as long: «flight» = the video, the flight controller and the controls of one flight; «service» =
# a minute without SSH logins, power off/on, the change of network, «Оновити», «Втрачено», the passwords. A step belongs to exactly one part; only what
# both stand on (the camera found, flashed, prepared, its video and agent) runs in both. By hand: all of them in this order.
PARTS = ("flight", "service")
BOTH = "both"
PLAN = (
    ("factory", BOTH, step_factory),
    ("search", BOTH, step_search),
    ("bring-up", BOTH, step_bring_up),
    ("video-address", BOTH, step_video_address),
    ("sound", "flight", step_sound),
    ("agent", BOTH, step_agent),
    ("resume", "flight", step_resume),
    ("encoder", "flight", step_encoder),
    ("picture", "flight", step_picture),
    ("fc-search", "flight", step_fc_search),
    ("scenarios", "flight", step_scenarios),
    ("fc-data", "flight", step_fc_data),
    ("no-logins", "service", step_no_logins),
    ("controls", "flight", step_controls),
    ("usb-swap", "flight", step_usb_swap),
    ("handover", "flight", step_handover),
    ("crsf", "flight", step_crsf),
    ("power-on", "service", step_power_on),
    ("ircut", "service", step_ircut),
    ("meet", "service", step_meet),
    ("wireguard", "service", step_wireguard),
    ("update", "service", step_update),
    ("two-copies", "service", step_two_copies),
    ("lost", "service", step_lost),
    ("stock", "service", step_stock),
    ("reset", "service", step_reset),
    ("hidden-passwords", "service", step_hidden_passwords),
)


if __name__ == "__main__":
    sys.exit(main())
