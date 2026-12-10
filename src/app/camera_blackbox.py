"""«Камера зникла» (owner, 2026-12-07, «А + Б»): the station watches the cameras whose agent answers; one that goes
silent for camera_journal.SILENT_S and does not even take a TCP connection gets a report in «Польотні логи» →
«Звіти» with the station's last actions on it (camera_journal), completed when it answers again.

A camera whose agent never answered (its start failed, 2.1.2 on the owner's drone 2026-12-09 22:54: the camera hung
while the agent was being started and the summary said nothing) restarts unseen by that watch: its boot time
(camera_pace, from the agent's status or a login's uptime look) moving on by more than RESTART_SLACK_S tells it, and
«Підсумок польоту» gets the same «back» event (restarted, the reason from the camera's last-boot log)."""

from __future__ import annotations

import re
import threading
import time

import camera_pace
from PySide6.QtCore import QObject, QTimer, Signal

from camera_journal import (
    GIVE_UP_S,
    LASTBOOT,
    LOG_BYTES,
    PROBE_EVERY_S,
    SILENT_S,
    agent_heard_all,
    knock,
    last_heard,
    last_state,
    note,
    parse_lastboot,
    recent,
)

RESTART_SLACK_S = 10.0  # a boot time later than the one known by more than this = the camera restarted

REASONS = {
    "watchdog": "сторожовий таймер (камера зависла і перезапустилася сама)",
    "reboot": "перезавантаження командою",
    "power-on": "увімкнення живлення (живлення зникало)",
    # Uhiles 0.2.19+ (S03uhlastboot): who restarted it on purpose, noted on the camera before the restart.
    "guard": "камера перезапустилась сама: станції не було 15 хв (так задумано)",
    "netwatch": "мережа камери не працювала, сторож мережі перезапустив камеру",
    "update": "оновлення прошивки",
}


def state_text(state: dict) -> str:
    parts = []
    if state.get("tempC") is not None:
        parts.append(f"температура {state['tempC']} °C")
    if state.get("cpuBusy") is not None:
        parts.append(f"процесор {state['cpuBusy']} %")
    if state.get("uptimeS") is not None:
        parts.append(f"працювала {state['uptimeS']} с")
    sent = state.get("sent") if isinstance(state.get("sent"), dict) else {}
    if sent:
        parts.append("відео " + " + ".join(f"{round(float(v))} кбіт/с" for v in sent.values()))
    if state.get("control"):
        parts.append("керування по IP увімкнено")
    return " · ".join(parts)


class CameraBlackBox(QObject):
    """Watches the cameras whose agent answers; writes «Камера зникла» when one goes silent and does not even take a
    TCP connection, and completes that report when the camera answers again."""

    # For «Підсумок польоту» (flight_log.noteCamera): ("lost", {host}) and ("back", {host, gapSeconds, restarted,
    # reason, uptimeS}); the flight's summary tells «камера зависла і перезапустилась сама» from them.
    cameraEvent = Signal(str, "QVariantMap")
    _probed = Signal(str, bool)
    _came_back = Signal(str, object)
    _restart_found = Signal(str, object)

    def __init__(self, reports, shell_for, knock=knock, run_async=True, clock=time.monotonic):
        super().__init__()
        self._reports = reports
        self._shell_for = shell_for
        self._knock = knock
        self._run_async = run_async
        self._clock = clock
        self._watch: dict[str, dict] = {}  # host -> {"agent": last agent answer seen, "busy": bool, lost...}
        self._boots: dict[str, float] = {}  # host -> its boot time (camera_pace clock) last looked at
        self._told: list[float] = []  # boot times already told (one camera has a LAN and a WireGuard address)
        self._restart_found.connect(self._tell_restart)
        self._probed.connect(self._after_probe)
        self._came_back.connect(self._finish)
        self._timer = QTimer(self)
        self._timer.setInterval(1000)
        self._timer.timeout.connect(self.tick)

    def start(self):
        self._timer.start()

    def _run(self, work):
        if self._run_async:
            threading.Thread(target=work, daemon=True, name="camera-black-box").start()
        else:
            work()

    def _probe(self, host):
        self._watch[host]["busy"] = True
        self._run(lambda: self._probed.emit(host, bool(self._knock(host))))

    def tick(self):
        now = self._clock()
        agents = agent_heard_all()
        for host, at in agents.items():
            w = self._watch.setdefault(host, {"agent": 0.0, "armed": False, "busy": False, "lost": None})
            if at > w["agent"]:
                w["agent"], w["armed"] = at, True
        for host, w in self._watch.items():
            if w["busy"]:
                continue
            lost = w["lost"]
            if lost is None:
                if w["armed"] and now - last_heard(host) >= SILENT_S:
                    self._probe(host)
            elif last_heard(host) > lost["at"]:
                self._back(host)
            elif now - lost["probed"] >= PROBE_EVERY_S:
                if now - lost["at"] > GIVE_UP_S:
                    self._give_up(host)
                else:
                    lost["probed"] = now
                    self._probe(host)
        self._look_at_boots()

    # --- a restart no agent told ---------------------------------------------------------------------------------
    def _already_told(self, boot: float) -> bool:
        return any(abs(boot - told) < RESTART_SLACK_S for told in self._told)

    def _remember_told(self, boot):
        if boot is not None:
            self._told = [b for b in self._told if camera_pace.clock() - b < GIVE_UP_S] + [boot]

    def _look_at_boots(self):
        for host, boot in camera_pace.booted_all().items():
            known = self._boots.get(host)
            w = self._watch.get(host)
            if w is not None and w["busy"] and w["lost"] is None:
                continue  # a knock is on its way: looked at after it
            self._boots[host] = boot
            if known is None or boot - known < RESTART_SLACK_S:
                continue
            if w is not None and w["lost"] is not None:
                continue  # «Камера зникла» is on: its «back» tells the restart
            if self._already_told(boot):
                continue
            self._remember_told(boot)
            self._restarted(host, boot)

    def _restarted(self, host, boot):
        uptime = max(0, round(camera_pace.clock() - boot))  # camera_pace's clock: the boot times are on it
        expected = any(
            re.search(r"\b(reboot|sysupgrade|poweroff)\b", a["action"]) and a["at"] >= boot - 120 for a in recent(host)
        )

        def work():
            found = {"uptimeS": uptime, "expected": expected}
            try:
                with self._shell_for(host) as shell:
                    _code, text = shell.run(f"cat {LASTBOOT} 2>/dev/null | head -c {LOG_BYTES}")
                    found["lastBoot"] = parse_lastboot(text) if str(text).strip() else {}
            except Exception as error:  # noqa: BLE001 - told without the reason
                found["readError"] = type(error).__name__
            self._restart_found.emit(host, found)

        self._run(work)

    def _tell_restart(self, host, found):
        reason = str((found.get("lastBoot") or {}).get("reason") or "")
        text = f"камера перезапустилась (uptime {found.get('uptimeS')} с)"
        if reason in REASONS:
            text += f" — {REASONS[reason]}"
        note(host, "камера перезапустилась без «Камера зникла»", text[:120], answered=True)
        self.cameraEvent.emit(
            "back",
            {
                "host": host,
                "restarted": True,
                "reason": reason,
                "uptimeS": found.get("uptimeS"),
                "unseen": True,
                "expected": bool(found.get("expected")),
            },
        )

    def _after_probe(self, host, answered):
        w = self._watch.get(host)
        if w is None:
            return
        w["busy"] = False
        if w["lost"] is not None:
            if answered:
                self._back(host)
            return
        if answered:
            # Only the agent went quiet (stopped, restarted, another camera picked): watched again when it answers.
            w["armed"] = False
            note(host, "агент мовчить, камера відповідає (SSH-порт)", "", answered=True)
            return
        self._lost(host)

    # --- the report ----------------------------------------------------------------------------------------------
    def _lost(self, host):
        now = self._clock()
        heard_at = last_heard(host) or now
        actions = recent(host)
        state = last_state(host)
        state.pop("at", None)
        rows = [
            {
                "action": a["action"],
                "result": a["result"],
                "count": a["count"],
                "secondsBeforeLoss": round(heard_at - a["at"], 1),
                "time": time.strftime("%H:%M:%S", time.localtime(a["wall"])),
            }
            for a in actions
        ]
        last = rows[-1] if rows else None
        summary = f"{host}: камера не відповідає (ні агент, ні SSH)" + (
            f" · остання дія станції за {max(0.0, last['secondsBeforeLoss']):g} с до того: {last['action'][:80]}"
            if last
            else ""
        )
        expected = any(
            re.search(r"\b(reboot|sysupgrade|poweroff)\b", a["action"]) and heard_at - a["at"] < 120 for a in actions
        )
        extra = {
            "camera": {"host": host},
            "silentSeconds": round(now - heard_at, 1),
            "lastActions": rows,
            "lastState": dict(state, text=state_text(state)) if state else {},
            "expected": expected,
        }
        if expected:
            summary = "Очікувано (станція перезапускала камеру) · " + summary
        path = self._reports.write("camera-lost", summary, extra, problem=not expected)
        self._watch[host].update(
            armed=False, lost={"at": heard_at, "probed": now, "path": path, "summary": summary, "extra": extra}
        )
        note(host, "камера зникла", "звіт записано")
        self.cameraEvent.emit("lost", {"host": host, "expected": expected})

    def _back(self, host):
        w = self._watch[host]
        lost = w["lost"]
        if lost is None or lost.get("reading"):
            return
        lost["reading"] = True
        gap = round(self._clock() - lost["at"], 1)
        w["busy"] = True

        def work():
            found = {"gapSeconds": gap}
            try:
                with self._shell_for(host) as shell:
                    _code, up = shell.run("cut -d' ' -f1 /proc/uptime")
                    try:
                        found["uptimeS"] = round(float(str(up).split()[0]))
                        camera_pace.note_uptime(host, found["uptimeS"])
                    except (ValueError, IndexError):
                        pass
                    restarted = found.get("uptimeS") is not None and found["uptimeS"] < gap + 5
                    found["restarted"] = restarted
                    if restarted:
                        _code, text = shell.run(f"cat {LASTBOOT} 2>/dev/null | head -c {LOG_BYTES}")
                        found["lastBoot"] = parse_lastboot(text) if str(text).strip() else {}
                    else:
                        _code, text = shell.run(f"logread 2>/dev/null | tail -n 120 | tail -c {LOG_BYTES}")
                        found["log"] = str(text or "")
            except Exception as error:  # noqa: BLE001 - the report says what could not be read
                found["readError"] = type(error).__name__
            self._came_back.emit(host, found)

        self._run(work)

    def _finish(self, host, found):
        w = self._watch.get(host)
        if w is None or w["lost"] is None:
            return
        lost, w["lost"], w["busy"], w["armed"] = w["lost"], None, False, False
        gap = found.get("gapSeconds")
        uptime = found.get("uptimeS")
        if uptime is None:
            back = f"повернулась через {gap:g} с (uptime прочитати не вдалося)"
        elif found.get("restarted"):
            back = f"повернулась через {gap:g} с, uptime {uptime} с — камера перезапускалася"
            boot = found.get("lastBoot") or {}
            if boot.get("reason") in REASONS:
                back += f" ({REASONS[boot['reason']]})"
            elif not boot:
                back += " (журналу до перезапуску на камері немає: ця прошивка його ще не зберігає)"
            if boot.get("crash") == "1":
                back += " · є запис збою ядра"
        else:
            back = f"повернулась через {gap:g} с, uptime {uptime} с — без перезапуску (зникав лише зв’язок)"
        note(host, "камера повернулася", back[:120], answered=True)
        told = {"host": host, "gapSeconds": gap, "expected": bool(lost["extra"].get("expected"))}
        boot = camera_pace.booted_all().get(host)
        if boot is not None:  # this restart is told here: never again by its boot time
            self._boots[host] = boot
            if found.get("restarted"):
                self._remember_told(boot)
        if uptime is not None:
            told.update(restarted=bool(found.get("restarted")), uptimeS=uptime)
            told["reason"] = str((found.get("lastBoot") or {}).get("reason") or "")
        self.cameraEvent.emit("back", told)
        self._reports.update(lost["path"], lost["summary"] + " · " + back, dict(lost["extra"], returned=dict(found)))

    def _give_up(self, host):
        w = self._watch[host]
        lost, w["lost"], w["armed"] = w["lost"], None, False
        self._reports.update(
            lost["path"],
            lost["summary"] + " · не повернулась за годину",
            dict(lost["extra"], returned={"gapSeconds": None, "gaveUpAfterS": GIVE_UP_S}),
        )
