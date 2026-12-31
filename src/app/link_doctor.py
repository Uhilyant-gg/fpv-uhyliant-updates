"""Names the cause when the flight video is lost or degraded, in plain words.

The chain is camera → (Starlink / WireGuard / internet) → the pilot's PC → decoder.
Each link has its own sign, and the first broken one is the cause:
- the pilot's PC has no internet;
- packets arrive but no picture (decoder waits for a full frame);
- the camera answers on the network but sends no video;
- the camera does not answer at all (and through what).
While the video plays, packet loss and uneven arrival are warned about early.
"""

from __future__ import annotations

import socket
import threading
import time

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot
import link_advice
import thread_start
import video_starved

LOSS_WARN_PCT = 3.0
# Fewer packets missing after a silence are no outage worth a word: the camera paused and one packet was lost. The shortest
# outage (rtp_relay.OUTAGE_GAP_S) of the thinnest video, ten packets a second, takes this many.
CUT_WARN_PACKETS = 5
JITTER_WARN_MS = 30.0
INTERNET_EVERY_S = 3.0
PROBE_WHEN_LOST_EVERY_S = 2.0
# Uhiles 0.2.16 starts a dead video service again within seconds (uhwbwatch: 1, 2, 5, then every 10 s); still down
# this long = it does not come back by itself (older image, or the camera's drivers are stuck): the pilot is told so.
SERVICE_DOWN_LONG_S = 20.0
INTERNET_HOSTS = (("1.1.1.1", 443), ("8.8.8.8", 53), ("9.9.9.9", 443))

CAMERA_UNREACHABLE = {
    "starlink": "Камера не відповідає · ймовірно, зник зв’язок Starlink на дроні",
    "cloud": "Камера не відповідає через WireGuard",
    "local": "Камера не відповідає в локальній мережі",
}


# «Локальна мережа» chosen while the camera is elsewhere (owner 2026-12-11: Starlink BYPASS on — the router's LAN and
# Wi-Fi are gone, the camera gets its address straight from Starlink): the pilot is told what to choose instead.
LOCAL_GONE = "Камери немає в локальній мережі ПК (інша мережа або Starlink у режимі «обхід»)"


def with_other_way(verdict: dict, kind: str, other: str) -> dict:
    """The lost video's verdict + what to choose when the camera answers on another type now."""
    if not other:
        return verdict
    text = LOCAL_GONE if kind == "local" else verdict["text"]
    return dict(verdict, text=f"{text} · камера на зв’язку: виберіть «{other}» у ⚙ камери", otherWay=other)


def internet_reachable(hosts=INTERNET_HOSTS, timeout=1.5, connect=socket.create_connection) -> bool:
    for host, port in hosts:
        try:
            connect((host, port), timeout=timeout).close()
            return True
        except OSError:
            continue
    return False


ANSWER_AFTER_S = 0.5  # an answer counts for a lost video when it came at least this long after the loss was noticed

# The station itself restarts the camera (link_monitor.cameraRestarting): no cause to look for and nothing to choose
# (bench 2.1.45, bug 1: «виберіть «Через WireGuard» у ⚙ камери» for the restart the pilot had just ordered).
RESTART_CODE = "camera-restart"
RESTART_VERDICT = {
    "code": RESTART_CODE,
    "level": "lost",
    "text": "Камера перезапускається за командою станції · відео повернеться саме",
}

PICTURE_WAIT_VERDICT = {"code": "picture-wait", "level": "lost", "text": "Зв’язок повертається · чекаю повного кадру"}

LOSS_HOLD_S = 5.0

# Where an outage happened (owner, 2026-12-03: «де обірвався зв’язок»), from the verdict while it lasted.
SIDE_BY_CODE = {
    "pc-offline": "станція",
    # Packets arrive but no whole full frame comes out of them: the camera's full frames (2026-12-07, our firmware:
    # Waybeam's starved key frames), not this PC's internet.
    "no-picture": "камера",
    "camera-silent": "дрон",
    "camera-service": "дрон",
    "video-only": "дрон",
    RESTART_CODE: "станція",
}
SIDE_BY_STARLINK = {
    "перешкода в небі (дерева, будівлі, корпус дрона)": "тарілка",
    "немає супутника в розкладі Starlink": "тарілка",
    "Starlink втратив зв’язок із мережею": "тарілка",
    "Starlink працював — причина між Starlink і ПК (інтернет, WireGuard)": "інтернет / сервер",
}
UNKNOWN_SIDE = "не визначено"


def outage_side(code, kind, starlink_cause="") -> str:
    """Which side the link broke on: дрон, камера, тарілка, інтернет / сервер, станція, мережа, не визначено."""
    if starlink_cause in SIDE_BY_STARLINK:
        return SIDE_BY_STARLINK[starlink_cause]
    # The dishes' own outage lists (firmware 2026.11): «Starlink біля ПК: …» is the PC's dish, any other the drone's.
    if starlink_cause.startswith("Starlink біля ПК"):
        return "тарілка біля ПК"
    if starlink_cause.startswith("Starlink"):
        return "тарілка"
    if code in SIDE_BY_CODE:
        return SIDE_BY_CODE[code]
    if code == "camera-unreachable":
        return {"cloud": "інтернет / сервер", "local": "мережа", "starlink": "тарілка"}.get(kind, UNKNOWN_SIDE)
    return UNKNOWN_SIDE


def diagnose(kind, lost, stream=None, internet=None, camera_reachable=None) -> dict:
    """(code, level, text). ``stream`` is the relay window for pushed video, else None."""
    stream = stream or {}
    if lost:
        if internet is False and kind != "local":
            return {"code": "pc-offline", "level": "lost", "text": "Пропав інтернет на ПК пілота"}
        if stream.get("packets"):
            return {
                "code": "no-picture",
                "level": "lost",
                "text": "Відео приходить, але не показується · чекаю повного кадру",
            }
        if camera_reachable is True:
            return {"code": "camera-silent", "level": "lost", "text": "Камера на зв’язку, але не надсилає відео"}
        if kind == "static":
            return {"code": "no-packets", "level": "lost", "text": "Від камери не надходить жодного пакета відео"}
        if camera_reachable is False and kind in CAMERA_UNREACHABLE:
            return {"code": "camera-unreachable", "level": "lost", "text": CAMERA_UNREACHABLE[kind]}
        return {"code": "checking", "level": "lost", "text": "Визначаю причину…"}
    loss = float(stream.get("lossPct") or 0)
    if loss >= LOSS_WARN_PCT:
        return {
            "code": "loss",
            "level": "warning",
            "text": f"Втрачається {loss:g}% пакетів · канал перевантажений".replace(".", ","),
        }
    if (
        stream.get("cutPackets") or 0
    ) >= CUT_WARN_PACKETS:  # the hole of an outage is no loss (rtp_relay.Outages), but the pilot must know of it
        return {"code": "cut", "level": "warning", "text": "Зв’язок щойно уривався"}
    if float(stream.get("jitterMs") or 0) >= JITTER_WARN_MS:
        return {"code": "jitter", "level": "warning", "text": "Відео приходить нерівно · можливі посмикування"}
    return {"code": "ok", "level": "ok", "text": ""}


class LinkDoctor(QObject):
    changed = Signal()
    retryNeeded = Signal()
    outageRecorded = Signal(str)  # for the flight log: one line per outage
    _internetChecked = Signal(bool)

    def __init__(
        self,
        link_monitor,
        devices,
        connections,
        internet_check=internet_reachable,
        run_async=True,
        clock=time.monotonic,
        tick_ms=1000,
        starlink=None,
        camera=None,
        fc_link=None,
        wall_clock=None,
        video_delay=None,
        decode_probe=None,
        cpu=None,
    ):
        super().__init__()
        self._cpu = cpu if cpu is not None else link_advice.CpuAverage()  # this PC's processor, averaged
        self._video_delay = video_delay  # the measured lens-to-screen delay («Виміряти»), if any
        self._decode_probe = decode_probe  # this PC's own share, timed once by the station
        self._split = None
        self._advice: list[str] = []
        self._camera_advice: list[str] = []
        self._fc_link = fc_link  # the flight controller's data through the camera: proves the path is up
        self._starlink = starlink
        self._camera = camera  # the camera's own health (temperature, load, video service)
        self._lost_at = None
        self._service_down_at = None
        self._outage_start = None  # (monotonic, wall-clock text) while the video is lost
        self._outage_verdict = None  # the most telling verdict while it lasted
        self._packets_stopped = False  # no packet at all at some moment of this loss
        self._loss_held = None  # (verdict, until): the loss warning that just cleared
        self._outages: list[dict] = []
        self._refine_until = None  # the dish's answer may still name the cause of the last one
        self._wall = wall_clock or (lambda: time.strftime("%H:%M:%S"))
        self._monitor = link_monitor
        self._devices = devices
        self._connections = connections
        self._internet_check = internet_check
        self._run_async = run_async
        self._clock = clock
        self._active = False
        self._gone_at = None  # clock() when the video was found lost
        self._came_by = ""  # the connection the video came by before the loss
        self._internet = None
        self._internet_at = None
        self._internet_busy = False
        self._probe_at = None
        self._stream = None
        self._verdict = diagnose("", False)
        self.set_kbps = None  # () -> the bitrate the camera is set to now (video_starved.set_kbps), None: not known
        self._starved = video_starved.StarvedWatch()
        self._internetChecked.connect(self._apply_internet)
        self._timer = QTimer(self)
        self._timer.setInterval(tick_ms)
        self._timer.timeout.connect(self.evaluate)

    @Property(str, notify=changed)
    def code(self):
        return self._verdict["code"]

    @Property(str, notify=changed)
    def level(self):
        return self._verdict["level"]

    @Property(str, notify=changed)
    def text(self):
        return self._verdict["text"]

    @Property(bool, notify=changed)
    def starved(self):
        """The camera sends full frames with almost nothing in them (video_starved)."""
        return self._starved.starved

    def _watch_starved(self, lost, now) -> bool:
        apart = getattr(self._monitor, "videoElsewhere", False)  # the video goes to the pilot's station, not here
        if lost or apart or self._stream is None or getattr(self._monitor, "cameraRestarting", False):
            self._starved.reset()
            return False
        try:
            target = self.set_kbps() if callable(self.set_kbps) else None
        except Exception:  # noqa: BLE001 - the doctor never stops on a preset question
            target = None
        return self._starved.look(now, self._stream.get("kbps"), target, getattr(self._monitor, "fps", 0))

    @Property("QVariantMap", notify=changed)
    def details(self):
        stream = self._stream or {}
        return {
            "internet": self._internet,
            "hasStream": self._stream is not None,
            "lossPct": stream.get("lossPct", 0.0),
            "packets": stream.get("packets", 0),
            "cutPackets": stream.get("cutPackets", 0),  # missing in the hole of an outage (rtp_relay.Outages)
            "jitterMs": stream.get("jitterMs", 0.0),
            "kbps": stream.get("kbps", 0),
            "codec": stream.get("codec", ""),
            "keyframeS": stream.get("keyframeS"),
            # The camera's intra refresh: one wave in seconds (no periodic full frames then), else None.
            "refreshS": stream.get("refreshS"),
            # The full frame's size against an ordinary one (KB): a starved key frame blurs the picture.
            "keyframeKb": stream.get("keyframeKb"),
            "frameKb": stream.get("frameKb"),
            "smoothingMs": stream.get("smoothingMs", 0),
            # Broken frames the relay hid in the last second and how long the picture waited («⏸ втрати»).
            "hiddenFrames": stream.get("hiddenFrames", 0),
            "frozenMs": stream.get("frozenMs", 0),
        }

    @Property("QVariantMap", notify=changed)
    def delaySplit(self):
        """The video delay in two parts: {channel, pc, total, measured, words}; {} while unknown."""
        return dict(self._split or {})

    @Property("QVariantList", notify=changed)
    def advice(self):
        """Short tips «що бачимо → що зробити» for «Зв’язок» (most useful first)."""
        return list(self._advice)

    @Property("QVariantList", notify=changed)
    def cameraAdvice(self):
        """Tips about the camera itself, for «Обладнання»."""
        return list(self._camera_advice)

    @Property("QVariantList", notify=changed)
    def outages(self):
        """This flight's outages, newest last: {time, seconds, side, cause}."""
        return list(self._outages)

    def _track_outage(self, lost, now, kind):
        if lost:
            if self._outage_start is None:
                self._outage_start, self._outage_verdict = (now, self._wall()), None
            if self._verdict["code"] not in ("checking", "ok", PICTURE_WAIT_VERDICT["code"]):
                self._outage_verdict = dict(self._verdict, kind=kind)
            return
        if self._outage_start is not None:
            verdict = self._outage_verdict or {"code": "checking", "text": ""}
            kind = verdict.get("kind", kind)  # the one that broke, not the one it came back by
            entry = {
                "time": self._outage_start[1],
                "seconds": max(1, round(now - self._outage_start[0])),
                "side": outage_side(verdict["code"], kind),
                "cause": verdict.get("text", ""),
                "code": verdict["code"],
                "kind": kind,
            }
            self._outages.append(entry)
            del self._outages[:-50]
            self._outage_start = None
            refine = self._starlink is not None and kind == "starlink" and entry["code"] != RESTART_CODE
            self._refine_until = now + 20 if refine else None
            if self._refine_until is None:
                self.outageRecorded.emit(self._line(entry))
            return
        if self._refine_until is not None:
            cause = getattr(self._starlink, "lastOutageCause", "") or ""
            if cause or now >= self._refine_until:
                last = self._outages[-1]
                if cause:
                    last["side"] = outage_side(last["code"], last["kind"], cause)
                    last["cause"] = cause
                self._refine_until = None
                self.outageRecorded.emit(self._line(last))

    @staticmethod
    def _line(entry):
        if entry["code"] == RESTART_CODE:
            return f"Камера перезапускалась за командою станції: без відео {entry['seconds']} с"
        return f"Обрив зв’язку {entry['seconds']} с · бік: {entry['side']}" + (
            f" · {entry['cause']}" if entry["cause"] else ""
        )

    @Slot(bool)
    def setActive(self, active):
        active = bool(active)
        if active == self._active:
            return
        self._active = active
        self._gone_at, self._came_by = None, ""
        self._outages, self._outage_start, self._refine_until = [], None, None
        self._internet = None
        self._internet_at = None
        self._probe_at = None
        self._stream = None
        self._split, self._advice, self._camera_advice = None, [], []
        self._verdict = diagnose("", False)
        if active:
            self._timer.start()
        else:
            self._timer.stop()
        self.changed.emit()

    def _device_and_kind(self):
        device_id = getattr(self._devices, "activeId", "") or ""
        return device_id, (self._connections.selected.get(device_id, "") if device_id else "")

    def _other_way(self, device_id, kind) -> str:
        """The name of another connection type the camera answers on now ("" for none). Never switched to: the pilot
        chooses (owner 2026-12-08)."""
        statuses = self._connections.statuses.get(device_id, {})
        for other in ("cloud", "starlink", "local"):
            if (
                other != kind
                and not self._goes_there_itself(device_id, other)
                and (statuses.get(other) or {}).get("state") == "available"
                and self._asked_since_lost(device_id, other)
            ):
                label = getattr(self._connections, "labelFor", None)
                return label(device_id, other) if callable(label) else other
        return ""

    def _goes_there_itself(self, device_id, other) -> bool:
        """The station is moving the video now, or «Авто» does it with this connection: nothing for the pilot to choose
        (bench 2.1.52)."""
        c = self._connections
        if callable(getattr(c, "switchingFor", None)) and c.switchingFor(device_id):
            return True
        if not (callable(getattr(c, "autoFor", None)) and c.autoFor(device_id)):
            return False
        prefs = c.linkPrefsFor(device_id) if callable(getattr(c, "linkPrefsFor", None)) else {}
        return (prefs.get("allowed") or {}).get(other, True) is not False

    def _camera_reachable(self, device_id, kind):
        if kind not in CAMERA_UNREACHABLE:
            return None  # with a static IP the camera sends, nobody pings it: packets are the only sign
        entry = self._connections.statuses.get(device_id, {}).get(kind, {})
        state = entry.get("state")
        if state == "available" and self._monitor.lost and not self._asked_since_lost(device_id, kind):
            return None  # it answered before the video went: says nothing about now
        return True if state == "available" else (False if state == "unavailable" else None)

    def _broken_way(self, device_id, kind) -> str:
        """Whose fault this loss is told by: the connection the video came by, until the new one of «Авто» answers. With
        everything cut «Авто» tries the next one, and a loss in the LAN was told as the server's (bench 2.1.53, F4)."""
        auto = getattr(self._connections, "autoFor", None)
        if not self._came_by or kind == self._came_by or not callable(auto) or not auto(device_id):
            return kind  # the pilot's own choice is judged as it is
        return kind if self._camera_reachable(device_id, kind) else self._came_by

    def _fc_data_since_lost(self) -> bool:
        """The flight controller's data came after the video was lost: ``alive`` still counts the ones of 2 s before
        (bench 2.1.53, F4: «дані польотника надходять» in the first second of a full cut)."""
        if not self._fc_link.alive():
            return False
        age = getattr(self._fc_link, "data_age", None)
        return not callable(age) or age() <= self._clock() - self._gone_at - ANSWER_AFTER_S

    def _video_service_down(self) -> bool:
        """What the camera answered after the loss: a «no» of a minute before was taken for the cause (2.1.53, F1)."""
        ask, age = getattr(self._camera, "ask_lost", None), getattr(self._camera, "answer_age", None)
        if callable(ask):
            ask()
        if callable(age) and age() > self._clock() - self._gone_at:
            return False
        return self._camera.video_service_down()

    def _asked_since_lost(self, device_id, kind) -> bool:
        """This connection answered after the video was lost. An older answer says nothing: for 4 s after the drone's power
        was cut the pilot read «камера на зв’язку: виберіть «Через WireGuard»» (bench 2.1.46)."""
        age = getattr(self._connections, "answerAge", None)
        if not callable(age):
            return True
        return self._gone_at is not None and age(device_id, kind) < self._clock() - self._gone_at - ANSWER_AFTER_S

    @Slot()
    def evaluate(self):
        if not self._active:
            return
        now = self._clock()
        device_id, kind = self._device_and_kind()
        self._stream = self._connections.relay_window(device_id) if device_id else None
        if self._stream and self._stream.get("restarted"):
            # The camera restarted its stream: the player must re-open it, at once.
            self.retryNeeded.emit()
        if kind != "local" and (self._internet_at is None or now - self._internet_at >= INTERNET_EVERY_S):
            self._check_internet(now)
        lost = bool(self._monitor.lost)
        self._gone_at = (self._gone_at if self._gone_at is not None else now) if lost else None
        if lost and kind in ("local", "starlink", "cloud"):
            if self._probe_at is None or now - self._probe_at >= PROBE_WHEN_LOST_EVERY_S:
                self._probe_at = now
                self._connections.probeSelected(device_id)
        if lost:
            kind = self._broken_way(device_id, kind)
        else:
            self._came_by = kind
        reachable = self._camera_reachable(device_id, kind) if kind else None
        self._verdict = diagnose(kind, lost, self._stream, self._internet, reachable)
        # A loss warning stays LOSS_HOLD_S after the loss is over (no blinking around the threshold).
        if lost:
            self._loss_held = None
        elif self._verdict["code"] in ("loss", "cut"):
            self._loss_held = (dict(self._verdict), now + LOSS_HOLD_S)
        elif self._loss_held is not None and self._verdict["level"] == "ok" and now <= self._loss_held[1]:
            self._verdict = dict(self._loss_held[0])
        # Packets stopped during this loss: the link broke. The second in which they are back and the first full frame
        # not yet is its end, no fault of the camera (bench 2.1.51: network cuts recorded «бік: камера»).
        if not lost:
            self._packets_stopped = False
        elif self._stream is not None and not self._stream.get("packets"):
            if not self._packets_stopped and (self._outage_verdict or {}).get("code") == "no-picture":
                self._outage_verdict = None
            self._packets_stopped = True
        if self._packets_stopped and self._verdict["code"] == "no-picture":
            self._verdict = dict(PICTURE_WAIT_VERDICT)
        if self._watch_starved(lost, now) and self._verdict["level"] == "ok":
            self._verdict = {"code": "video-starved", "level": "warning", "text": video_starved.TEXT}
        if self._starlink is not None:
            if lost and self._lost_at is None:
                self._lost_at = now
            elif not lost and self._lost_at is not None:
                # Back again: the dish can be asked now what happened while it was gone.
                self._starlink.explainOutage(int(now - self._lost_at))
                self._lost_at = None
            warning = self._starlink.warning()
            if warning and self._verdict["level"] == "ok":
                self._verdict = {"code": "starlink", "level": "warning", "text": warning}
        if (
            lost
            and self._fc_link is not None
            and self._fc_data_since_lost()
            and self._verdict["code"] in ("checking", "no-packets", "camera-unreachable")
        ):
            # The flight controller's data still comes through the camera: the link is up, the video is not.
            self._verdict = {
                "code": "video-only",
                "level": "lost",
                "text": "Зв’язок з камерою є (дані польотника надходять), але відео немає · чекаю відео",
            }
        if lost and getattr(self._monitor, "cameraRestarting", False):
            self._verdict = dict(RESTART_VERDICT)
        if lost and device_id and self._verdict["code"] in ("camera-unreachable", "checking", "no-packets"):
            self._verdict = with_other_way(self._verdict, kind, self._other_way(device_id, kind))
        if self._camera is not None:
            if (
                lost
                and self._verdict["code"] in ("camera-silent", "checking", "no-packets", "video-only")
                and self._video_service_down()
            ):
                if self._service_down_at is None:
                    self._service_down_at = now
                down_s = now - self._service_down_at
                text = (
                    f"Відеосервіс камери не працює вже {int(down_s)} с і сам не повернувся · "
                    "станція перепідключає відео сама"
                    if down_s >= SERVICE_DOWN_LONG_S
                    else "Відеосервіс камери не працює · чекаю, чи камера запустить його знову"
                )
                self._verdict = {"code": "camera-service", "level": "lost", "text": text}
            else:
                self._service_down_at = None
            warning = self._camera.warning()
            if warning and self._verdict["level"] == "ok":
                self._verdict = {"code": "camera-health", "level": "warning", "text": warning}
        self._track_outage(lost, now, kind)
        self._update_advice(device_id, kind, lost)
        self.changed.emit()

    def _update_advice(self, device_id, kind, lost):
        entry = self._connections.statuses.get(device_id, {}).get(kind, {}) if device_id and kind else {}
        latency = entry.get("latencyMs") if entry.get("state") == "available" else None
        stream = self._stream or {}
        measured = getattr(self._video_delay, "resultMs", 0) if self._video_delay is not None else 0
        decode = getattr(self._decode_probe, "resultMs", 0) if self._decode_probe is not None else 0
        self._split = (
            None if lost else link_advice.delay_split(latency, stream.get("smoothingMs", 0), measured or 0, decode or 0)
        )
        self._camera_advice = link_advice.camera_advice(self._verdict["code"], stream)
        self._advice = link_advice.advice(
            self._verdict["code"],
            stream,
            self._outages,
            kind,
            self._split,
            cpu=None if lost else self._cpu(),
        )

    def _check_internet(self, now):
        if self._internet_busy:
            return
        self._internet_busy = True
        self._internet_at = now

        def work():
            try:
                ok = bool(self._internet_check())
            except Exception:
                ok = False
            self._internetChecked.emit(ok)

        if self._run_async:
            thread_start.start(threading.Thread(target=work, name="internet-check", daemon=True))
        else:
            work()

    def _apply_internet(self, ok):
        self._internet_busy = False
        if self._active:
            self._internet = ok
