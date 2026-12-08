"""The station's own modules against the virtual camera, end to end (no station window, no hardware):

search → «Додавання камери» (owner, 2026-12-05, option «А»): the camera has the official OpenIPC firmware's
behaviour (2026-12+: no factory password; «Перше налаштування камери»: a person — here this script — saves the
station's password on its page) → the window checks the camera (not flashed by this station: nothing installed, ONE
question), «Так, прошити» → the camera's own test firmware (virtual_camera_link,
never offered for real hardware) over the network (a token in U-Boot first; sysupgrade -n: the camera comes back
wiped and waits for its first setup again, the token proves it is the same camera) → preparation (the
station's signed mark, own password, agent, guard, «forget», id) → video → on the home screen → a preset (web API
and SSH) →
no broken frame on the screen at 2 % video loss →
the agent's status → the flight controller found on the camera's UART → controls over IP (also with loss on the
control path) → «Втрачено» → power off/on (the camera forgets the station's address) → factory reset → the same with
OUR own firmware (run_ours: keys only, Waybeam's push, the agent's bridge).

    python tools/virtual_camera/e2e.py --host 172.20.131.76      (the camera already runs: start.ps1 / sudo)

The camera is reset to the factory state first. Needs the station's dependencies (PySide6, paramiko) and the
camera agent's ARM build (python tools/build_agent.py), which the station installs on the camera.
"""

from __future__ import annotations

import argparse
import json
import socket
import struct
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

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

        def note_camera_identity(self, did, mac="", macs=(), prepared=None):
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

    def check(self, name, ok, detail=""):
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


def clean_picture(t, host, logins, api, loss, seconds=8.0):
    """The station's own flight video path (RTSP over UDP → relay → FFmpeg) with loss on the way (owner,
    2026-12-05, «А + Г»): (frames shown, of them not one of the clip's clean frames, key frames asked, of them
    a flat white middle — the decode probe's timing square that once flashed on the simulator's screen)."""
    import hashlib
    import threading

    import av
    import low_latency_player
    import rtp_relay

    def digest(frame):
        plane = frame.planes[0]
        return hashlib.sha1(bytes(plane)[: plane.line_size * frame.height]).hexdigest()

    with av.open(str(CLIP), format="hevc") as container:
        clean = {digest(f) for f in container.decode(video=0)}
    asked = []

    def damaged(relay):
        if not asked or time.monotonic() - asked[-1] >= 0.4:
            asked.append(time.monotonic())
            threading.Thread(target=api.call, args=(host, logins, "/request/idr"), daemon=True).start()

    user, password = logins[0] if logins else ("root", "12345")
    t.admin.cmd(f"відео втрати {loss}")
    rtp_relay.DAMAGE["listener"] = damaged
    pulled = low_latency_player.open_pulled(
        f"rtsp://{user}:{password}@{host}:554/stream=0", dict(low_latency_player.DEMUX_OPTIONS)
    )
    shown = broken = white = 0
    try:
        if pulled is None:
            return 0, 0, 0, 0
        stream = pulled.streams.video[0]
        stream.codec_context.thread_type = "NONE"
        end = time.monotonic() + seconds
        for packet in pulled.demux(stream):
            for frame in packet.decode():
                shown += 1
                broken += digest(frame) not in clean
                white += flat_white_middle(frame)
            # A slow CI machine: at least 20 frames looked at (up to 3× the time), not just the seconds.
            if time.monotonic() > end and (shown >= 20 or time.monotonic() > end + 2 * seconds):
                break
    finally:
        rtp_relay.DAMAGE["listener"] = None
        if pulled is not None:
            pulled.close()
        t.admin.cmd("відео втрати 0")
    return shown, broken, len(asked), white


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


def rtp_packets(host, seconds=2.0, path="/stream=0") -> int:
    """A plain RTSP viewer over TCP: how many RTP packets arrive in ``seconds``."""
    s = socket.create_connection((host, 554), timeout=5)
    url = f"rtsp://{host}:554{path}"

    def ask(method, cseq, extra=""):
        s.sendall(f"{method} {url} RTSP/1.0\r\nCSeq: {cseq}\r\n{extra}\r\n".encode())
        data = b""
        while b"\r\n\r\n" not in data:
            data += s.recv(4096)
        head, _, rest = data.partition(b"\r\n\r\n")
        length = 0
        for line in head.split(b"\r\n"):
            if line.lower().startswith(b"content-length:"):
                length = int(line.split(b":")[1])
        while len(rest) < length:
            rest += s.recv(4096)
        return head.decode(), rest[length:]

    ask("DESCRIBE", 1, "Accept: application/sdp\r\n")
    head, _ = ask("SETUP", 2, "Transport: RTP/AVP/TCP;unicast;interleaved=0-1\r\n")
    session = next(
        line.split(":", 1)[1].strip().split(";")[0] for line in head.split("\r\n") if line.startswith("Session")
    )
    _, buffer = ask("PLAY", 3, f"Session: {session}\r\n")
    count, end = 0, time.monotonic() + seconds
    s.settimeout(0.5)
    while time.monotonic() < end:
        try:
            chunk = s.recv(65536)
        except socket.timeout:
            continue
        if not chunk:
            break
        buffer += chunk
        while len(buffer) >= 4 and buffer[:1] == b"$":
            size = struct.unpack("!H", buffer[2:4])[0]
            if len(buffer) < 4 + size:
                break
            buffer = buffer[4 + size :]
            count += 1
    s.close()
    return count


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Станція проти віртуальної камери, від пошуку до «Втрачено»")
    parser.add_argument("--host", required=True, help="адреса віртуальної камери")
    args = parser.parse_args(argv)
    return 0 if run(args.host) else 1


def run(host, log=print) -> bool:
    sys.path.insert(0, str(APP))
    from PySide6.QtCore import QCoreApplication

    QCoreApplication.instance() or QCoreApplication([])

    import camera_add
    import camera_agent
    import camera_guard
    import camera_identity
    import camera_lost
    import camera_passwords
    import camera_prepare
    import camera_reflash
    import camera_refind
    import camera_setup
    import flash_mark
    import fc_link
    import route_discovery
    import video_presets
    import virtual_camera_link

    t = Run(host, log)
    if not camera_agent.BINARY.is_file():
        log(f"Немає ARM-збірки агента ({camera_agent.BINARY}): python tools/build_agent.py")
        return False
    Devices, Vault, Connections, FcLink, Actions, Telemetry = make_fakes()

    log("0. Камера в заводському стані (офіційна прошивка OpenIPC 2026-12: без заводського пароля)")
    t.admin.cmd("відео втрати 0 затримка 0 тремтіння 0")
    t.admin.cmd("керування втрати 0 затримка 0 тремтіння 0")
    t.admin.cmd("скинути")
    state = t.admin.state()
    t.check("без пароля (чекає першого налаштування), без ID", not state["claimed"] and not state["cameraId"], state)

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

    work = Path(tempfile.mkdtemp(prefix="vcam-e2e-"))
    known = work / "known_hosts"

    def shell(h, user, password):
        return camera_setup.CameraShell(h, user, password, known, timeout=20)

    devices = Devices(host)
    vault = Vault()
    passwords = camera_passwords.CameraPasswords(vault, devices, None, shell)

    log("2. «Додати»: вікно «Додавання камери» перевіряє камеру, яку станція не прошивала")
    marks = flash_mark.FlashRegistry(vault, work / "flash-marks.json")

    def forget(h):
        return camera_setup.forget_host(known, h)

    prep = camera_prepare.CameraPreparation(
        devices,
        passwords,
        shell,
        run_async=False,
        timer=False,
        marks=marks,
        forget_host=forget,
        setup_check=route_discovery.setup_pending,
        # Only the station's pinned build is accepted; the virtual camera's own build only from a virtual camera.
        is_virtual=lambda h: virtual_camera_link.fetch_state(h) is not None,
    )
    prep.check()
    t.check("знайдена камера сама не готується", not t.admin.state()["cameraId"] and prep.states == {}, prep.states)
    reflash = camera_reflash.CameraReflash(
        devices,
        passwords,
        shell,
        None,  # never the official catalog here: the virtual camera's own test firmware
        marks,
        forget_host=forget,
        prepare_again=prep.again,
        test_package=lambda h, ours=False: virtual_camera_link.test_package(h, work, ours=ours),
        run_async=False,
    )

    def refind(device_id, token, cancel):
        def logins(h):
            return list(passwords.own(device_id)) + list(passwords.with_factory(h))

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

    offer = virtual_camera_link.fetch_state(host).get("testFirmware") or {}
    t.check("віртуальна камера пропонує тестову прошивку", len(offer.get("sha256", "")) == 64, offer)
    add.start(DEVICE_ID)
    pump(lambda: add.phase != "check", 60)
    first = add.claimPassword
    t.check(
        "«Перше налаштування камери»: пароль станції, людина задає його на сторінці камери",
        add.phase == "claim" and len(first) == 20 and add.pageHost == host,
        (add.phase, add.text),
    )
    pump(lambda: add.phase != "claim", 4)
    t.check("станція сама сторінку не заповнює", add.phase == "claim" and not t.admin.state()["claimed"])
    t.check("людина зберегла пароль на сторінці камери", claim_as_person(host, first))
    pump(lambda: add.phase not in ("claim", "check"), 60)
    state = t.admin.state()
    t.check(
        "одне питання: «Якою прошивкою прошити камеру?»", add.asking and "Якою прошивкою" in add.question, add.phase
    )
    t.check(
        "до відповіді нічого не встановлено, камери немає на головному екрані",
        not state["cameraId"] and devices.items[0]["onboardingState"] == "found",
        (state, devices.items[0]["onboardingState"]),
    )

    log("2b. «Офіційна OpenIPC»: тестова прошивка камери, sysupgrade --archive -n")
    boots = state["boots"]
    add.confirm("official")
    t.check("камера прийняла прошивку й перезапускається", add.phase in ("reboot", "prepare"), (add.phase, add.text))
    t.check(
        "під час прошивки й підготовки камери ще немає на головному екрані",
        devices.items[0]["onboardingState"] == "adding",  # devices.homeItems shows only «ready»
    )
    back = t.wait(lambda: (lambda s: s["powered"] and s["boots"] > boots and s)(t.admin.state()), timeout=180, every=1)
    t.check(
        "камеру прошито з нуля (новий SSH-ключ, MAC той самий)",
        bool(back) and back["flashes"] >= 1 and back["mac"] == state["mac"],
        back,
    )

    log("2c. Після прошивки камера знову чекає першого налаштування; токен з U-Boot доводить, що це вона")
    pump(lambda: add.phase in ("claim", "done", "failed"), 120)
    second = add.claimPassword
    token = (marks.pending_for(DEVICE_ID) or {}).get("token", "")
    after = t.admin.state()
    t.check(
        "токен прошивки лишився в U-Boot камери",
        len(token) == 16 and after.get("flashToken") == token,
        (token, after.get("flashToken")),
    )
    t.check(
        "знову «Перше налаштування камери» (пароль станції той самий: камера його ще не прийняла)",
        add.phase == "claim" and second == first,
        (add.phase, add.text),
    )
    t.check("людина зберегла новий пароль", claim_as_person(host, second))

    log("2d. Вікно саме готує камеру й перевіряє відео")
    t.wait(lambda: rtp_packets(host, 0.5) > 0, timeout=30, every=1)
    pump(lambda: add.phase in ("done", "failed"), 240)
    t.check(
        "«✓ Камера на головному екрані»: усі кроки ✓",
        add.phase == "done" and all(x["state"] == "ok" for x in add.steps),
        (add.phase, add.text, add.steps),
    )
    t.check("камера на головному екрані", devices.items[0]["onboardingState"] == "ready")
    prepared = devices.items[0]["openipcIdentity"].get("prepared") or {}
    mark = flash_mark.parse(t.admin.state()["flashMark"])
    t.check(
        "на камері підписана мітка цієї станції",
        marks.trust(mark, [state["mac"]]) == "own" and (prepared.get("flash") or {}).get("trust") == "own",
        (mark, prepared.get("flash")),
    )
    t.check(
        "підготовлено: пароль, агент, сторож, ID, відео",
        prepared.get("password") == "own" and prepared.get("agent") and prepared.get("guard") and prepared.get("video"),
        prepared or prep.states,
    )
    import firmware_pin

    t.check(
        "прошивка звірена з перевіреною версією станції",
        prepared.get("fw") == firmware_pin.TAG,
        prepared.get("fw"),
    )
    state = t.admin.state()
    own = passwords.own(DEVICE_ID)
    t.check(
        "на камері власний пароль станції",
        bool(own) and state["claimed"] and own[0][1] == second and passwords._try(host, own[0][1]) == "ok",
    )
    t.check("ID станції записано на камеру", state["cameraId"] == DEVICE_ID and prepared.get("id"), state["cameraId"])
    t.check("MAC камери запам’ятовано", devices.items[0]["openipcIdentity"].get("mac") == state["mac"])
    t.check("сторож і «забування» встановлено", all(state["files"].values()), state["files"])
    t.check("FPV-налаштування: жодне не відмовлено", (prepared.get("fpv") or {}).get("ok"), prepared.get("fpv"))
    missing = (prepared.get("fpv") or {}).get("missing") or []
    t.check(
        "порожній majestic.yaml: FPV-ключі знайдено у самого majestic",
        not {".video0.size", ".fpv.enabled", ".isp.slowShutter", ".onvif.enabled"} & set(missing),
        missing,
    )
    login = own[0]
    with shell(host, *login) as session:
        import camera_inspect
        import majestic_config

        _, size = session.run("cli -g .video0.size")
        _, fpv = session.run("cli -g .fpv.enabled")
        _, slow = session.run("cli -g .isp.slowShutter")
        _, watchdog = session.run("cli -g .watchdog.enabled; echo rc=$?")
        t.check(
            "FPV-налаштування на камері (720p, fpv, без повільного затвора)",
            (size, fpv, slow) == ("1280x720", "true", "disabled"),
            (size, fpv, slow),
        )
        t.check("типове значення не записано у файл (як majestic)", watchdog.strip() == "rc=1", watchdog)
        # majestic reloads after `killall -1` on its own time: its running settings follow a moment later.
        deadline = time.monotonic() + 10
        while True:
            running = majestic_config.effective(session, max_age=0)
            if majestic_config.value(running, ".video0.size") == "1280x720" or time.monotonic() > deadline:
                break
            time.sleep(0.5)
        t.check(
            "majestic на самій камері віддає налаштування без входу",
            majestic_config.value(running, ".video0.size") == "1280x720"
            and majestic_config.value(running, ".watchdog.enabled") == "true",
            running.get("video0"),
        )
        facts = camera_inspect.read_facts(session)
        t.check(
            "чип з U-Boot (ipcinfo каже лише «ssc33x»), відео з majestic",
            facts.get("platform") == "ssc30kq" and (facts.get("video") or {}).get("codec") == "h265",
            (facts.get("platform"), facts.get("video")),
        )
        code, _ = session.run("pidof uhguard")
        t.check("сторож працює", code == 0)
        code, out = session.run(camera_identity.READ_COMMAND)
        t.check("ID читається назад", camera_identity.parse_read(out)["cameraId"] == DEVICE_ID, out)
    t.check("чужий пароль не підходить", passwords._try(host, "12345") == "refused")
    t.check("перевірка власного пароля: ok", passwords.own_state(DEVICE_ID, host) == "ok")

    log("3. Пресет")
    preset = {"name": "Тест", "size": "1280x720", "fps": 60, "bitrateKbps": 3000, "gopS": 1}
    api = video_presets.CameraApi()
    result = api.apply(host, passwords.http_logins(host), video_presets.api_changes(preset))
    t.check("веб-API majestic прийняв пресет", result.get("state") == "applied", result)
    with shell(host, *login) as session:
        _, bitrate = session.run("cli -g .video0.bitrate")
        _, size = session.run("cli -g .video0.size")
    t.check("налаштування збережено на камері", bitrate == "3000" and size == "1280x720", (bitrate, size))
    preset2 = dict(preset, bitrateKbps=2500)
    lines = video_presets.commands(preset2) + video_presets.read_commands()
    result = video_presets.run_on_camera(host, passwords.logins(host), shell, lines)
    t.check(
        "старий шлях (SSH + killall -1 majestic)",
        result.get("state") == "applied" and result.get("read", {}).get("bitrateKbps") == 2500,
        result,
    )
    bad = api.apply(host, passwords.http_logins(host), {"video0": {"bitrate": 999999}})
    t.check("неправильне значення камера не бере", bad.get("state") == "failed", bad)
    clean = rtp_packets(host, seconds=6)
    t.check("RTSP віддає відео", clean > 50, clean)
    t.admin.cmd("відео втрати 30")
    lossy = rtp_packets(host, seconds=6)
    t.admin.cmd("відео втрати 0")
    t.check("втрати на відео працюють (≈30 % менше пакетів)", 0.5 * clean < lossy < 0.85 * clean, (clean, lossy))
    shown, broken, asked, white = clean_picture(t, host, passwords.http_logins(host), api, loss=2)
    t.check("у відео камери немає білого прямокутника посередині", shown > 10 and white == 0, (shown, white))
    t.check("при 2 % втрат на екран не потрапив жоден битий кадр", shown > 10 and broken == 0, (shown, broken))
    t.check("після схованого кадру станція просить у камери повний кадр", asked > 0, asked)

    log("3а. Відео на «Адресу станції» (outgoing)")
    probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    probe.connect((host, 9))
    own_ip = probe.getsockname()[0]
    probe.close()
    receiver = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    receiver.bind((own_ip, 0))
    receiver.settimeout(3)
    port = receiver.getsockname()[1]
    result = camera_setup.configure_push(host, own_ip, port, passwords.logins(host), shell)
    t.check("станція налаштувала надсилання відео", result.get("state") == "configured", result)
    try:
        data, _ = receiver.recvfrom(2048)
        got = len(data) > 12 and data[0] >> 6 == 2 and data[1] & 0x7F == 97
    except OSError as error:
        got, data = False, error
    t.check("RTP H.265 приходить на адресу станції", got, f"{own_ip}:{port} {data!r:.80}")
    receiver.close()

    log("4. Агент: стан камери")
    connections = Connections(host)
    fc = FcLink()
    actions = Actions()
    telemetry = Telemetry()

    def agent_shell(h):
        return shell(h, *passwords.own(DEVICE_ID)[0])

    agent = camera_agent.CameraAgent(devices, connections, agent_shell, fc, actions, telemetry, run_async=False)
    devices.activeId = DEVICE_ID
    agent._ensure()
    t.check("станція запустила агента на камері", agent._session and t.admin.state()["agentRunning"], agent.message)

    def ask_status():
        agent._ask_status()
        time.sleep(0.1)
        agent._read_answers()
        return agent.report

    report = t.wait(ask_status, 10, 0.3)
    t.check(
        "агент відповідає: температура, навантаження",
        report.get("tempC") == 48.5 and report.get("load") is not None,
        report,
    )
    t.check(
        "агент читає /metrics (бітрейт)", report.get("metricsOk") and report.get("sent", {}).get("0", 0) > 0, report
    )

    log("5. Польотник на UART камери")
    with shell(host, *login) as session:
        found_fc = fc_link.detect(session, ports=["/dev/ttyS2"], bauds=(115200,))
    t.check(
        "станція знайшла польотник (MAVLink, ArduPilot)",
        bool(found_fc) and found_fc.get("protocol") == "MAVLink" and found_fc.get("detail") == "ArduPilot",
        found_fc,
    )
    log("5б. Пошук польотника на всіх швидкостях без зміни швидкості під потоком")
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

    def telemetry_now():
        """What the flight controller sends now, read through the camera's UART as the station reads it."""
        from pymavlink.dialects.v20 import ardupilotmega as mavlink

        with shell(host, *login) as session:
            _, text = session.run(fc_link.sample_command("/dev/ttyS2", 115200))
        parser = mavlink.MAVLink(None)
        parser.robust_parsing = True
        return {m.get_type(): m for m in parser.parse_buffer(fc_link.parse_hex(text)) or []}

    log("5а. Сценарії (панель «Сценарії» на польотному екрані)")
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

    log("5в. Дані польотника через агента (без SSH `cat` на камері)")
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

    log("6. Керування по IP")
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

    log("7. «Втрачено»")
    lost = camera_lost.CameraLost(devices, connections, None, agent, None, telemetry, run_async=False)
    t.check("камера в архіві як втрачена", lost.markLost(DEVICE_ID) and devices.items[0].get("archived"))
    t.check("керування зупинено, ключ забуто", not agent.enabled and not agent._key)
    t.check("станція не слухає її відео", connections.forgotten == [DEVICE_ID])
    time.sleep(1.0)  # the agent's failsafe (500 ms): «Без сигналу» = nothing more to the flight controller
    before = t.admin.state()["fc"]["frames"]
    time.sleep(1.0)
    t.check("польотнику більше нічого не йде (failsafe)", t.admin.state()["fc"]["frames"] == before)

    log("8. Живлення: вимкнути й увімкнути")
    import camera_outgoing

    with shell(host, *login) as session:
        session.run(camera_outgoing.set_command("udp://10.9.8.7:5600"))
        _, before = session.run(camera_outgoing.READ_COMMAND)
    t.admin.cmd("перезавантажити")
    with shell(host, *login) as session:
        _, after = session.run(camera_outgoing.READ_COMMAND)
        code, _ = session.run("pidof uhagent")
    t.check(
        "після вмикання камера забула адресу станції (outgoing.servers)",
        camera_outgoing.parse(before)["target"] == "udp://10.9.8.7:5600"
        and camera_outgoing.parse(after)["servers"] == [],
        (before, after),
    )
    t.check("агента після вмикання немає (ключ лише в RAM)", code != 0)
    t.check(
        "ID і пароль лишилися",
        t.admin.state()["cameraId"] == DEVICE_ID and passwords.own_state(DEVICE_ID, host) == "ok",
    )
    with shell(host, *login) as session:
        answers = {k: session.run(c) for k, c in camera_guard.CHECK_COMMANDS.items()}
    lines = {line["name"]: line for line in camera_guard.check_report(answers)}
    t.check(
        "«Перевірити камеру»: сторож і «забування» ✓",
        lines["Сторож камери"]["ok"] and lines["Забування після вимкнення"]["ok"],
        lines,
    )

    log("9. Скидання до заводських")
    t.admin.cmd("скинути")
    t.check("власний пароль більше не підходить → підготувати знову", passwords.own_state(DEVICE_ID, host) == "refused")
    # The record is archived by «Втрачено» above (never prepared again): the mark itself is checked here.
    after = t.admin.state()
    t.check(
        "мітки після скидання немає → станція камері не довіряє",
        not after["flashMark"] and marks.trust(flash_mark.parse(after["flashMark"]), [after["mac"]]) == "none",
        after["flashMark"],
    )
    run_ours(t, host)
    log(f"\nПройдено: {t.passed}, не пройдено: {len(t.failed)}")
    for name in t.failed:
        log(f"  ✗ {name}")
    return not t.failed


def run_ours_picture(t, host, devices, connections, agent, shell, login):
    """10d++. «Картинка» (owner, 2026-12-09): the station's CameraPicture through the real agent: what the camera has,
    live changes, kept on the camera, and the saved look sent again to a camera that lost it."""
    import threading

    import camera_picture

    log = t.log
    log("10d++. Картинка: яскравість, контраст, насиченість, витримка, мерехтіння, 3DNR, WDR")

    class Bridge:
        """camera_agent.encoder_json, but read on this thread (the e2e drives the agent by hand)."""

        def runs_ours_at(self, h):
            return agent.runs_ours_at(h)

        def encoder_json(self, h, path):
            wait = {"event": threading.Event(), "status": 0, "body": "", "host": h, "at": time.monotonic()}
            agent._send_encoder(path, wait)
            end = time.monotonic() + 3
            while not wait["event"].is_set() and time.monotonic() < end:
                time.sleep(0.05)
                agent._read_answers()
            if not wait["status"]:
                return None
            try:
                data = json.loads(wait["body"] or "{}")
            except ValueError:
                return {"httpStatus": wait["status"]}
            data["httpStatus"] = wait["status"]
            return data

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
    for key, value in (("brightness", 62), ("saturation", 150), ("nr3d", 0), ("flicker", "60"), ("shutter", 2000)):
        pic.set(DEVICE_ID, key, value)
    st = pic.stateFor(DEVICE_ID)
    t.check("зміни застосовано без помилок", st.get("message") == "" and not st.get("busy"), st)
    with shell(host, *login) as session:
        _, files = session.run("cat /etc/uhpicture.conf /etc/uhflicker.conf")
    t.check(
        "камера зберегла картинку (uhpicture.conf, uhflicker.conf)",
        "brightness=62" in files and "saturation=48" in files and "nr3d=0" in files and "hz=60" in files,
        files,
    )
    t.check(
        "найдовша витримка 1/500 у Waybeam",
        shutter() == 2000,
    )
    # Someone put the camera back on its own look: the station sends its saved choices again when it comes back.
    for path in ("/api/v1/picture?brightness=auto", "/api/v1/picture?nr3d=auto", "/api/v1/flicker?hz=50"):
        ask(path)
    pic.unwatch()
    again = camera_picture.CameraPicture(devices, connections, Bridge(), store_path=store, run_async=False, poll_ms=0)
    again.tick()
    st = ask(camera_picture.PICTURE)
    t.check(
        "збережену картинку повернуто на камеру",
        st.get("brightness") == {"v": 62, "max": 100, "auto": False}
        and (st.get("nr3d") or {}).get("on") is False
        and hz() == "60",
        st,
    )
    again.resetAll(DEVICE_ID)
    st = ask(camera_picture.PICTURE)
    t.check(
        "«Як у камери»: усе знову авто, 50 Гц, витримка камери",
        all((st.get(k) or {}).get("auto") for k in ("brightness", "contrast", "saturation", "nr3d", "wdr"))
        and hz() == "50"
        and shutter() == 0,
        st,
    )


def run_ours(t, host):
    """10. OUR own firmware (own_firmware) on the same camera: chosen «Uhiles (тестова)» in «Додавання камери» →
    the station writes its SSH key and the camera's id into U-Boot, flashes the camera's image of ours → the camera
    comes back with keys only (no password, no web page, no RTSP) → prepared as ours → the station's address lands
    in waybeam.json → video arrives; the agent bridges Waybeam's local API."""
    import threading

    from PySide6.QtCore import QCoreApplication

    import camera_add
    import camera_agent
    import camera_outgoing
    import camera_passwords
    import camera_prepare
    import camera_reflash
    import camera_refind
    import camera_refresh
    import camera_setup
    import firmware_pin
    import flash_mark
    import route_discovery
    import station_ssh_key
    import virtual_camera_link

    log = t.log
    Devices, Vault, Connections, FcLink, Actions, Telemetry = make_fakes()
    log("10. Наша прошивка: камера знову в заводському стані (офіційна)")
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
        def logins(h):
            return list(passwords.own(device_id)) + list(passwords.with_factory(h))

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
    t.check("питання «Якою прошивкою прошити камеру?»", add.asking and "Якою прошивкою" in add.question, add.phase)
    boots = t.admin.state()["boots"]
    add.confirm("uhyliant")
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

    log("10c. Відео на «Адресу станції» (waybeam.json)")
    probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    probe.connect((host, 9))
    own_ip = probe.getsockname()[0]
    probe.close()
    receiver = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    receiver.bind((own_ip, 0))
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

    log("10d. Агент: міст до Waybeam")
    connections = Connections(host)
    agent = camera_agent.CameraAgent(
        devices, connections, lambda h: shell(h, *login), FcLink(), Actions(), Telemetry(), run_async=False
    )
    devices.activeId = DEVICE_ID
    agent._ensure()
    t.check("станція запустила агента", agent._session and t.admin.state()["agentRunning"], agent.message)

    def bridged():
        agent._ask_status()
        time.sleep(0.1)
        agent._read_answers()
        return agent.runs_ours_at(host)

    t.check("агент відповідає й має міст до енкодера", t.wait(bridged, 10, 0.3))

    def encoder(path):
        wait = {"event": threading.Event(), "status": 0, "host": host, "at": time.monotonic()}
        agent._send_encoder(path, wait)
        end = time.monotonic() + 3
        while not wait["event"].is_set() and time.monotonic() < end:
            time.sleep(0.05)
            agent._read_answers()
        return wait["status"]

    t.check("бітрейт через агента: Waybeam прийняв", encoder("/api/v1/set?video0.bitrate=3000") == 200)
    t.check(
        "Waybeam працює з новим бітрейтом",
        (t.admin.state().get("encoder") or {}).get("video0", {}).get("bitrate") == 3000,
    )
    t.check("неправильне значення Waybeam не бере", encoder("/api/v1/set?video0.bitrate=999999") == 409)
    receiver.close()

    log("10d+. Intra refresh замість повних кадрів щосекунди (власник, 2026-12-07)")
    video0 = (t.admin.state().get("encoder") or {}).get("video0", {})
    t.check(
        "станція поставила режим «uhyliant» і qpDelta 0 (у waybeam.json, разом з адресою)",
        video0.get("resilience") == "uhyliant" and video0.get("qpDelta") == 0,
        video0,
    )
    wait = {"event": threading.Event(), "status": 0, "body": "", "host": host, "at": time.monotonic()}
    agent._send_encoder(camera_refresh.PATH, wait)
    end = time.monotonic() + 3
    while not wait["event"].is_set() and time.monotonic() < end:
        time.sleep(0.05)
        agent._read_answers()
    try:
        wave = camera_refresh.wave_frames(json.loads(wait["body"] or "{}"))
    except ValueError:
        wave = None
    t.check("станція знає хвилю камери: 23 кадри на 720p (≈0,4 с)", wave == 23, wait)
    run_ours_picture(t, host, devices, connections, agent, shell, login)

    log("10e. Вимкнути й увімкнути: камера забула адресу станції")
    t.admin.cmd("перезавантажити")
    with shell(host, *login) as session:
        _, after = session.run(camera_outgoing.READ_COMMAND)
    t.check("після вмикання outgoing порожній", camera_outgoing.parse(after)["target"] == "", after)
    run_ours_ircut(t, host, shell, login)
    run_ours_meet(t, host, shell, login)
    run_ours_update(t, host, devices, prep, add, marks, shell, login, forget, pump)
    t.admin.cmd("скинути")
    t.check("скидання повертає офіційну прошивку", t.admin.state()["firmware"] == "official")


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
    hub_id = meet.id_for(hub_key)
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
    )
    try:
        stand_in.public.update(station=home, **{hub_id: home})
        hub.checkReach()
        camera(f"echo {home}:{wh.PORT} > {rootfs_hub_at()}")
        with shell(host, *login) as session:
            out = camera_prepare.CameraPreparation._wireguard_step(SimpleNamespace(_wireguard=hub), session, DEVICE_ID)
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
        stand_in.public.update(station=starlink, **{hub_id: starlink})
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
            "«Зв’язок» пояснює: ПК за сірою адресою",
            hub.meetReason(DEVICE_ID).startswith("ПК за сірою адресою (Starlink/SIM)"),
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
        run_ours_ipv6(t, host, shell, login, own_ip)
    finally:
        camera(
            "[ -s /var/run/uhwg-watch.pid ] && kill $(cat /var/run/uhwg-watch.pid) 2>/dev/null; rm -f /var/run/uhwg-watch.pid; true"
        )
        camera("uhwg clear")
        stand_in.close()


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
    hub_id = meet.id_for(hub.hub_key())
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
    stand_in.public.update(station=new_home, **{hub_id: new_home})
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


def run_ours_update(t, host, devices, prep, add, marks, shell, login, forget, pump):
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
    shown = []  # what the window said while the camera updated (owner, 2026-12-08: «реальні дії камери»)

    def note():
        if add.text and (not shown or shown[-1][0] != add.text):
            shown.append((add.text, add.percent, add.detail))

    add.changed.connect(note)
    add.confirm()
    t.check("камера прийняла оновлення й перезапускається", add.phase in ("reboot", "prepare"), (add.phase, add.text))
    # The router gave the camera another address meanwhile: the record still points at the old one.
    gone = "10.255.255.1"
    devices.items[0]["host"] = gone
    back = t.wait(lambda: (lambda s: s["powered"] and s["boots"] > boots and s)(t.admin.state()), timeout=180, every=1)
    t.check("камера повернулась з нашою прошивкою", bool(back) and back.get("firmware") == "uhyliant", back)
    t.check(
        "налаштування камери не стерто (sysupgrade без -n): мітка й ID на місці",
        bool(back) and back.get("flashMark") == mark_before and back.get("cameraId") == DEVICE_ID,
        back,
    )
    pump(lambda: add.phase in ("done", "failed"), 300)
    add.changed.disconnect(note)
    t.check("«✓ Прошивку оновлено»", add.phase == "done" and "Прошивку оновлено" in add.text, (add.phase, add.text))
    texts = [x[0] for x in shown]
    t.check(
        "вікно показувало реальні дії камери: передача з %, запис, перезапуск, перевірка",
        any(x.startswith("Передаю прошивку на камеру ·") for x in texts)
        and any(x[0].startswith("Записую прошивку") or x[1] >= 0 for x in shown if not x[0].startswith("Передаю"))
        and any("перезапускається" in x for x in texts)
        and any(x.startswith("Перевіряю прошивку") for x in texts),
        texts,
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


if __name__ == "__main__":
    sys.exit(main())
