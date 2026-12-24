"""The station fixes what it can by itself and says so (owner 2026-12-10, «Обладнання» point 4): «✓ виправлено: …».

Three safe fixes, each one the station already knows how to do:
- the camera's agent does not answer → started again at once (CameraAgent.ensureNow = its own _ensure: an agent that
  may be steering the drone is never killed);
- «Підготовка камери» failed → tried again (camera_prepare.again), at most PREPARE_TRIES times, PREPARE_GAP_S apart;
- no flight controller data → the camera's own scan read again (fc_link.refreshScan: after a camera restart it found
  the controller by itself).

NEVER: a camera reboot, anything sent to the drone, or anything at all while the drone is known armed. Every fix
(started and done) is a flight recorder event «autofix».
"""

from __future__ import annotations

import time

from PySide6.QtCore import Property, QObject, QTimer, Signal

import flight_recorder

TICK_MS = 2000
SHOW_S = 60.0  # «✓ виправлено» stays this long
PREPARE_GAP_S = 60.0
PREPARE_TRIES = 3
PREPARE_RETRY = ("failed", "no-video")  # «no-access» (password refused) and «update» are not fixed by trying again
FC_WAIT_S = 120.0  # a scan read that did not bring the controller back within this is forgotten

AGENT_DONE = "прошивка камери знову відповідає"
PREPARE_DONE = "камеру підготовлено ще раз"
FC_DONE = "польотник знайдено (камера знайшла його сама після перезапуску)"


class HardwareAutoFix(QObject):
    changed = Signal()

    def __init__(
        self,
        devices,
        agent,
        prepare,
        fc_link,
        armed=lambda: None,
        event=flight_recorder.event,
        clock=time.monotonic,
        timer=True,
    ):
        super().__init__()
        self._devices, self._agent, self._prepare, self._fc = devices, agent, prepare, fc_link
        self._armed, self._event, self._clock = armed, event, clock
        self._pending: dict[str, float] = {}  # "agent" / "prepare" / "fc" -> when the fix was started
        self._tries: dict[str, list] = {}  # device -> [count, last]
        self._fc_seen: dict[str, bool] = {}  # device -> its controller's data came once
        self._done: list[dict] = []  # [{key, text, at}]
        self._timer = QTimer(self)
        self._timer.setInterval(TICK_MS)
        self._timer.timeout.connect(self.tick)
        if timer:
            self._timer.start()

    # The fixes shown in «Обладнання».
    @Property(str, notify=changed)
    def note(self):
        """The newest «✓ виправлено: …» of the last SHOW_S, "" when none."""
        now = self._clock()
        recent = [d for d in self._done if now - d["at"] <= SHOW_S]
        return "✓ виправлено: " + recent[-1]["text"] if recent else ""

    @Property(str, notify=changed)
    def working(self):
        """What the station is fixing right now, "" when nothing."""
        words = {"agent": "запускаю прошивку камери знову", "prepare": "готую камеру ще раз", "fc": "шукаю польотника"}
        return " · ".join(words[k] for k in ("agent", "prepare", "fc") if k in self._pending)

    def _note(self, key, text, started=True):
        self._event("autofix", ("виправляю: " if started else "✓ виправлено: ") + text, key=key)

    def _finish(self, key, text):
        self._pending.pop(key, None)
        self._done.append({"key": key, "text": text, "at": self._clock()})
        del self._done[:-5]
        self._note(key, text, started=False)

    def tick(self):
        before = (self.note, self.working)
        try:
            self._tick()
        except Exception:  # noqa: BLE001 - a fix that could not be judged now is looked at again next tick
            pass
        if (self.note, self.working) != before:
            self.changed.emit()

    def _tick(self):
        device = getattr(self._devices, "activeId", "") or ""
        if self._armed() is True:
            return  # never anything while the drone is known armed (the pending ones are judged when it lands)
        if not device:
            self._pending.clear()
            return
        now = self._clock()
        self._agent_fix()
        self._prepare_fix(device, now)
        self._fc_fix(device, now)

    def _agent_fix(self):
        text = str(getattr(self._agent, "agentText", "") or "")
        if text.startswith("працює"):
            if "agent" in self._pending:
                self._finish("agent", AGENT_DONE)
        elif text.startswith("не відповідає") and "agent" not in self._pending:
            self._pending["agent"] = self._clock()
            self._note("agent", "прошивка камери не відповідає — запускаю знову")
            self._agent.ensureNow()

    def _prepare_fix(self, device, now):
        state = (self._prepare.states or {}).get(device, "")
        if "prepare" in self._pending and (self._prepare.preparedFor(device) or {}).get("v") and not state:
            self._tries.pop(device, None)
            self._finish("prepare", PREPARE_DONE)
            return
        if state not in PREPARE_RETRY:
            return
        count, last = self._tries.get(device, [0, -1e9])
        if count >= PREPARE_TRIES or now - last < PREPARE_GAP_S:
            return
        self._tries[device] = [count + 1, now]
        self._pending["prepare"] = now
        self._note("prepare", f"підготовка камери не вдалася — пробую ще раз ({count + 1} з {PREPARE_TRIES})")
        self._prepare.again(device)

    def _fc_fix(self, device, now):
        streaming = bool(getattr(self._fc, "streaming", False))
        if streaming:
            self._fc_seen[device] = True
            if "fc" in self._pending:
                self._finish("fc", FC_DONE)
            return
        started = self._pending.get("fc")
        if started is not None:
            if now - started > FC_WAIT_S:
                self._pending.pop("fc", None)
            return
        if not self._fc_seen.get(device):
            return  # never seen on this camera: the station's own search is busy with it, not a fix
        if not str(getattr(self._agent, "agentText", "") or "").startswith("працює"):
            return  # the camera is starting: its scan is read once the agent answers
        self._pending["fc"] = now
        self._note("fc", "дані польотника пропали — читаю, що знайшла камера")
        self._fc.refreshScan()
