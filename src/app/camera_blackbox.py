"""«Камера зникла» (owner, 2026-12-07, «А + Б»): the station watches the cameras whose agent answers; one that goes
silent for camera_journal.SILENT_S and does not even take a TCP connection gets a report in «Польотні логи» →
«Звіти» with the station's last actions on it (camera_journal), completed when it answers again.

A camera whose agent never answered (its start failed, 2.1.2 on the owner's drone 2026-12-09 22:54: the camera hung
while the agent was being started and the summary said nothing) restarts unseen by that watch: its boot time
(camera_pace, from the agent's status or a login's uptime look) moving on by more than RESTART_SLACK_S tells it, and
«Підсумок польоту» gets the same «back» event (restarted, the reason from the camera's last-boot log).

Every such restart is also a report in «Звіти» («Камера перезапустилась», the reason from the camera's last-boot log;
«Тести 2.1.13» item 2: Uhiles 0.2.20 restarted itself after 3 min without the station and «Звіти» said nothing). The
boot time of each camera is kept on disk (wall clock), so a restart that happened while the station was closed is
told at the next start too."""

from __future__ import annotations

import re
import threading
import time
from pathlib import Path

from json_store import read_json, write_json_atomic

import camera_pace
from PySide6.QtCore import QObject, QTimer, Signal

from camera_journal import (
    GIVE_UP_S,
    LASTBOOT,
    LOG_BYTES,
    PROBE_EVERY_S,
    SILENT_S,
    agent_heard_all,
    back_after_restart,
    knock,
    last_heard,
    last_state,
    note,
    parse_lastboot,
    recent,
    restarted_by_station,
    restarting,
)

HELD_S = 15.0  # why a camera restarted is not read from one another station flies; to hear who flies takes seconds
ELSEWHERE = "нею керує інша станція"
RESTART_SLACK_S = 10.0  # a boot time later than the one known by more than this = the camera restarted
KEEP_BOOTS = 50  # cameras whose boot time is kept on disk
PLANNED_KEY = "_planned"  # in the boots file: wall-clock boots of planned restarts already told (any address)
KEEP_PLANNED = 20

# A boot the camera's own last-boot log says was planned: a reboot command, a firmware update, the guard's restart
# after 3 min without the station. The report and the flight's «back» event both use it (bench 2.1.36 row 16: the
# report said «перезавантаження командою», the event said unexpected and the summary went red).
PLANNED = ("guard", "update", "reboot")


def planned(found: dict) -> bool:
    """Was this restart planned (by the station or the camera itself)? ``found``: expected (the station knew it was
    restarting the camera), lastBoot (the camera's last-boot log)."""
    reason = str((found.get("lastBoot") or {}).get("reason") or "")
    return bool(found.get("expected")) or reason in PLANNED


REASONS = {
    "watchdog": "сторожовий таймер (камера зависла і перезапустилася сама)",
    "reboot": "перезапуск командою",
    "power-on": "увімкнення живлення (живлення зникало)",
    # Uhiles 0.2.19+ (S03uhlastboot): who restarted it on purpose, noted on the camera before the restart.
    "guard": "камера перезапустилась сама: станції не було 3 хв (так задумано)",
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
        parts.append("керування з пульта увімкнено")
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

    def __init__(
        self, reports, shell_for, knock=knock, run_async=True, clock=time.monotonic, boots_file=None, wall=time.time
    ):
        super().__init__()
        self._boots_file = Path(boots_file) if boots_file else None
        self._wall = wall
        self._saved_boots = self._load_boots()  # host -> wall-clock boot time seen in an earlier run (or this one)
        # Planned restarts (the station's own reboot, an update) already told, by wall-clock boot: the same boot seen
        # later at another address of the camera (its WireGuard one, after the station itself restarted) is not a
        # new restart (bench 2026-12-18: «перезапустилась, поки станцію було закрито», problem, 11 h later).
        self._planned = self._load_planned()
        self._reports = reports
        self._shell_for = shell_for
        self._knock = knock
        self._run_async = run_async
        self._clock = clock
        self._opened = camera_pace.clock()  # this run of the station began: an older boot was while it was closed
        self._watch: dict[str, dict] = {}  # host -> {"agent": last agent answer seen, "busy": bool, lost...}
        self._boots: dict[str, float] = {}  # host -> its boot time (camera_pace clock) last looked at
        self._restarting: set[str] = set()  # addresses the station itself is updating or rebooting now
        self.leave_alone = lambda host: False  # another station flies that camera, or it is being asked: no login
        self._held: list[tuple] = []  # restarts told when that is known: (since, host, boot, before, unwatched)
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
        expected, over = restarting(clock=self._clock)
        self._restarting = expected
        for host in over:
            # Back after the station's own restart (maybe at another of its addresses): an address still silent is
            # watched again when its agent answers there. Never back (given up): still armed, the loss is told now.
            w = self._watch.get(host)
            if w is not None and any(last_heard(h) > last_heard(host) + SILENT_S for h in over):
                w["armed"] = False
        for host, w in self._watch.items():
            if w["busy"]:
                continue
            lost = w["lost"]
            if lost is None:
                if host not in expected and w["armed"] and now - last_heard(host) >= SILENT_S:
                    self._probe(host)
            elif last_heard(host) > lost["at"]:
                self._back(host)
            elif now - lost["probed"] >= PROBE_EVERY_S:
                if now - lost["at"] > GIVE_UP_S:
                    self._give_up(host)
                else:
                    lost["probed"] = now
                    self._probe(host)
        held, self._held = self._held, []
        for since, host, boot, before, unwatched in held:
            self._restarted(host, boot, before, unwatched, since)
        self._look_at_boots()

    # --- the boot times kept on disk -----------------------------------------------------------------------------
    def _load_boots(self) -> dict[str, float]:
        if self._boots_file is None:
            return {}
        data = read_json(self._boots_file)
        if not isinstance(data, dict):
            return {}
        return {str(k): float(v) for k, v in data.items() if isinstance(v, (int, float))}

    def _load_planned(self) -> list[float]:
        data = read_json(self._boots_file) if self._boots_file is not None else None
        planned = data.get(PLANNED_KEY) if isinstance(data, dict) else None
        return [float(v) for v in planned if isinstance(v, (int, float))] if isinstance(planned, list) else []

    def _note_planned(self, boot) -> None:
        if boot is None:
            return
        self._planned = (self._planned + [self._wall_boot(boot)])[-KEEP_PLANNED:]
        self._write_boots()

    def _was_planned(self, boot: float) -> bool:
        wall = self._wall_boot(boot)
        return any(abs(wall - b) < RESTART_SLACK_S for b in self._planned)

    def _wall_boot(self, boot: float) -> float:
        return self._wall() - (camera_pace.clock() - boot)

    def _save_boot(self, host: str, boot: float) -> None:
        self._saved_boots[host] = self._wall_boot(boot)
        self._write_boots()

    def _write_boots(self) -> None:
        if self._boots_file is None:
            return
        newest = dict(sorted(self._saved_boots.items(), key=lambda kv: kv[1])[-KEEP_BOOTS:])
        if self._planned:
            newest[PLANNED_KEY] = list(self._planned)
        try:
            write_json_atomic(self._boots_file, newest)
        except OSError:
            pass  # the next start may miss one restart: never a reason to stop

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
            if known is None:
                saved = self._saved_boots.get(host)
                self._save_boot(host, boot)
                # Restarted while the station was closed (or before it heard this camera): told once, never a flight's.
                if saved is not None and self._wall_boot(boot) - saved >= RESTART_SLACK_S:
                    if not self._already_told(boot) and not self._was_planned(boot):
                        self._remember_told(boot)
                        self._restarted(host, boot, 0.0, unwatched=True)
                continue
            if boot - known < RESTART_SLACK_S:
                continue
            self._save_boot(host, boot)
            if w is not None and w["lost"] is not None:
                continue  # «Камера зникла» is on: its «back» tells the restart
            if self._already_told(boot) or self._was_planned(boot):
                continue
            self._remember_told(boot)
            self._restarted(host, boot, known)

    def _ordered(self, host, down: float, before: float) -> bool:
        """Did a command of the station bring the camera down at ``down`` (its new boot, or its last answer)? One order
        explains one restart, the first after it (bench 2.1.47, bug 4: the camera came back from it, hung 16 s later and
        was told as «Очікувано»). before: the boot known until now."""
        used = max((t for t in (back_after_restart(host), before) if t < down), default=0.0)
        return any(
            re.search(r"\b(reboot|sysupgrade|poweroff)\b", a["action"]) and a["at"] > max(used, down - 120)
            for a in recent(host)
        )

    def _may_read(self, host, since) -> bool | None:
        """May this station log in to read why? None: not known yet, asked again at the next tick."""
        try:
            if not self.leave_alone(host):
                return True
        except Exception:  # noqa: BLE001 - not known: read as ever
            return True
        return None if self._clock() - since < HELD_S else False

    def _restarted(self, host, boot, before, unwatched=False, since=None):
        """before: the boot known until now."""
        since = self._clock() if since is None else since
        may = self._may_read(host, since)
        if may is None:
            self._held.append((since, host, boot, before, unwatched))
            return
        uptime = max(0, round(camera_pace.clock() - boot))  # camera_pace's clock: the boot times are on it
        expected = (
            host in self._restarting
            or restarted_by_station(host, clock=self._clock, boot=boot)
            or self._ordered(host, boot, before)
        )

        def work():
            found = {"uptimeS": uptime, "expected": expected, "unwatched": unwatched, "boot": boot}
            found["closed"] = unwatched and boot < self._opened
            if not may:
                found["readError"] = ELSEWHERE
                self._restart_found.emit(host, found)
                return
            try:
                with self._shell_for(host) as shell:
                    _code, text = shell.run(f"cat {LASTBOOT} 2>/dev/null | head -c {LOG_BYTES}")
                    found["lastBoot"] = parse_lastboot(text) if str(text).strip() else {}
            except Exception as error:  # noqa: BLE001 - told without the reason
                found["readError"] = type(error).__name__
            self._restart_found.emit(host, found)

        self._run(work)

    def _tell_restart(self, host, found):
        if found.get("boot") is not None:
            # As of now: the login that read why it restarted took seconds (6 s on a camera just booting, bench 2.1.46),
            # and with the older uptime a boot from before «▶» looked like one in the flight.
            found["uptimeS"] = max(0, round(camera_pace.clock() - found["boot"]))
        boot = found.get("lastBoot") or {}
        reason = str(boot.get("reason") or "")
        text = f"камера перезапустилась (uptime {found.get('uptimeS')} с)"
        if reason in REASONS:
            text += f" — {REASONS[reason]}"
        note(host, "камера перезапустилась без «Камера зникла»", text[:120], answered=True)
        if planned(found):
            self._note_planned(found.get("boot"))
        self._report_restart(host, found, reason)
        if found.get("unwatched"):
            return  # before this run of the station: no flight of its own to tell
        self.cameraEvent.emit(
            "back",
            {
                "host": host,
                "restarted": True,
                "reason": reason,
                "uptimeS": found.get("uptimeS"),
                "unseen": True,
                "expected": planned(found),
            },
        )

    def _report_restart(self, host, found, reason):
        """«Звіти» → «Камера перезапустилась»: when, why (the camera's own last-boot log) and whether it was expected."""
        boot = found.get("lastBoot") or {}
        uptime = found.get("uptimeS")
        when = ""
        if isinstance(uptime, (int, float)):
            when = " о " + time.strftime("%H:%M:%S", time.localtime(self._wall() - uptime))
        summary = f"{host}: камера перезапустилась{when}"
        if found.get("closed"):
            summary += ", поки станцію було закрито"
        if reason in REASONS:
            summary += f" — {REASONS[reason]}"
        elif reason:
            summary += f" — причина: {reason}"
        elif found.get("readError"):
            summary += f" — причину прочитати не вдалося ({found['readError']})"
        elif not boot:
            summary += " — журналу до перезапуску на камері немає: ця прошивка його ще не зберігає"
        if boot.get("crash") == "1":
            summary += " · є запис збою ядра"
        # Planned by the camera (guard/update) or the station (a reboot command), or a power-on while nobody watched:
        # written down, but not a problem.
        expected = planned(found)
        expected = expected or (bool(found.get("unwatched")) and reason == "power-on")
        if found.get("expected"):
            summary = "Очікувано (станція перезапускала камеру) · " + summary
        extra = {
            "camera": {"host": host},
            "uptimeS": uptime,
            "reason": reason,
            "unwatched": bool(found.get("unwatched")),
            "expected": expected,
            "lastBoot": boot,
            "lastActions": [
                {"action": a["action"], "result": a["result"], "count": a["count"]} for a in recent(host)[-20:]
            ],
        }
        if found.get("readError"):
            extra["readError"] = found["readError"]
        self._reports.write("camera-restart", summary, extra, problem=not expected)

    def _after_probe(self, host, answered):
        w = self._watch.get(host)
        if w is None:
            return
        w["busy"] = False
        if w["lost"] is not None:
            if answered:
                self._back(host)
            return
        if not answered and host in self._restarting:
            return  # the station's own update or reboot began while the knock was on its way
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
        summary = f"{host}: камера не відповідає" + (
            f" · остання дія станції за {max(0.0, last['secondsBeforeLoss']):g} с до того: {last['action'][:80]}"
            if last
            else ""
        )
        expected = self._ordered(host, heard_at, self._boots.get(host, 0.0))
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
        may = self._may_read(host, lost.setdefault("returned", self._clock()))
        if may is None:
            return  # asked again at the next tick
        lost["reading"] = True
        gap = round(lost["returned"] - lost["at"], 1)
        held = self._clock() - lost["returned"]  # waited to hear who flies: the camera has been up that much longer
        w["busy"] = True

        def work():
            found = {"gapSeconds": gap}
            if not may:
                found["readError"] = ELSEWHERE
                self._came_back.emit(host, found)
                return
            try:
                with self._shell_for(host) as shell:
                    _code, up = shell.run("cut -d' ' -f1 /proc/uptime")
                    try:
                        found["uptimeS"] = round(float(str(up).split()[0]))
                        camera_pace.note_uptime(host, found["uptimeS"])
                    except (ValueError, IndexError):
                        pass
                    restarted = found.get("uptimeS") is not None and found["uptimeS"] < gap + held + 5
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
        if found.get("restarted"):
            told["expected"] = told["expected"] or planned(found)
        boot = camera_pace.booted_all().get(host)
        if boot is not None:  # this restart is told here: never again by its boot time
            self._boots[host] = boot
            self._save_boot(host, boot)
            if found.get("restarted"):
                self._remember_told(boot)
                if planned(found) or lost["extra"].get("expected"):
                    self._note_planned(boot)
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
