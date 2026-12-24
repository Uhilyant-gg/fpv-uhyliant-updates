"""«Захист від втрат» at work (owner, 2026-12-05): once a second the station looks at what arrived of the
main video (the relay's counters: lost on the way, scattered or a break, rebuilt from the spares), decides the
spares in % (video_fec.ReservePolicy, by the active preset's «Авто» / «Увімкнено» / «Вимкнено»), tells the
camera's agent; the agent takes the spares' share out of the preset's bitrate itself, so the total stays the pilot's.

«Зв’язок» → line «Захист від втрат» shows it in words.
"""

from __future__ import annotations

import time

from PySide6.QtCore import Property, QObject, QTimer, Signal

import video_fec

TICK_MS = 1000
SHOW_WINDOW = 30  # seconds the line's figures cover


class VideoFec(QObject):
    changed = Signal()

    def __init__(self, devices, connections, agent, presets, clock=time.monotonic, starlink=None):
        super().__init__()
        self._starlink = starlink  # the dishes' own word on lost pings (proposal 7); None: not used
        self._devices, self._connections, self._agent, self._presets = devices, connections, agent, presets
        self._clock = clock
        self._policy = video_fec.ReservePolicy()
        self._device = ""
        self._history: list[dict] = []  # the relay's counters, a second each
        self._camera_last = None  # (data, spares) the agent had counted at the last tick
        self._ratio = None  # spares / all packets the camera sent over the last tick
        self._state = {"state": "idle", "text": ""}
        self._timer = QTimer(self)
        self._timer.setInterval(TICK_MS)
        self._timer.timeout.connect(self.tick)

    def start(self):
        self._timer.start()

    # --- once a second ------------------------------------------------------------------------------------
    def tick(self):
        device = getattr(self._devices, "activeId", "") or ""
        if device != self._device:
            self._device = device
            self._policy = video_fec.ReservePolicy()
            self._history, self._camera_last, self._ratio = [], None, None
        relay = self._connections.relay_for(device) if device and hasattr(self._connections, "relay_for") else None
        window = relay.fec_window() if relay is not None and hasattr(relay, "fec_window") else {}
        mode = getattr(self._presets, "fecMode", "auto") or "auto"
        early = self._early(device)
        pct = self._policy.update(mode, window, early=bool(early)) if relay is not None else 0
        self._history = (self._history + [window])[-SHOW_WINDOW:]
        setter = getattr(self._agent, "set_fec", None)
        if callable(setter):
            setter(pct)
        camera = self._agent.fec_state() if hasattr(self._agent, "fec_state") else None
        self._measure(camera)
        # Their share comes out of the pilot's bitrate on the camera itself (its agent knows what it really sends).
        state = self._describe(mode, pct, relay, camera)
        if early and pct and mode != "off" and state.get("state") == "ready":
            state = {**state, "text": state["text"] + f" · заздалегідь: {early}"}
        self._show(state)

    def _early(self, device) -> str:
        """What a Starlink dish says about lost pings now ("" none). Not on a LAN: the video crosses no dish there."""
        if self._starlink is None or not device:
            return ""
        kind = (getattr(self._connections, "selected", {}) or {}).get(device, "")
        if kind == "local":
            return ""
        warning = getattr(self._starlink, "loss_warning", None)
        return warning() if callable(warning) else ""

    def _measure(self, camera):
        """The spares' real share from the camera's own counts (a frame of few packets gets relatively more)."""
        if not camera:
            self._camera_last = None
            return
        now = (int(camera.get("data") or 0), int(camera.get("spares") or 0))
        last, self._camera_last = self._camera_last, now
        if last is None or now[0] < last[0] or now[1] < last[1]:
            return
        data, spares = now[0] - last[0], now[1] - last[1]
        if data + spares >= 50:
            self._ratio = spares / (data + spares)

    def _describe(self, mode, pct, relay, camera) -> dict:
        totals = {k: sum(w.get(k, 0) for w in self._history) for k in ("expected", "lost", "scattered", "burst")}
        recovered = sum(w.get("recovered", 0) for w in self._history)
        unrecovered = sum(w.get("unrecovered", 0) for w in self._history)
        parts = []
        if totals["lost"]:
            share = round(100 * totals["scattered"] / totals["lost"])
            parts.append(f"втрати: поодинокі {share} %, обриви {100 - share} %")
        if recovered:
            parts.append(f"відновлено {recovered} пак.")
        if unrecovered and pct:
            parts.append(f"не відновлено {unrecovered}")
        tail = (" · " + " · ".join(parts)) if parts else ""
        label = video_fec.MODE_LABELS.get(mode, "Авто")
        if mode == "off":
            return {"state": "off", "text": "вимкнено в пресеті" + tail}
        if relay is None:
            return {"state": "idle", "text": f"{label} · чекаю відео по UDP (по TCP запас не потрібен)"}
        if not pct:
            if totals["burst"] and not totals["scattered"]:
                return {
                    "state": "ok",
                    "text": f"{label} · лише обриви: запас їх не врятує, станція просить повний кадр",
                }
            return {
                "state": "ok",
                "text": f"{label} · запас не потрібен: втрат немає"
                if not totals["lost"]
                else f"{label} · запас не потрібен" + tail,
            }
        if not camera:
            return {"state": "attention", "text": f"{label} · прошивка камери не відповідає: запасу немає" + tail}
        if not camera.get("watching"):
            return {
                "state": "attention",
                "text": f"{label} · камера не може додати запас (немає доступу до мережі в її системі)",
            }
        share = round(100 * self._ratio) if self._ratio is not None else pct
        return {"state": "ready", "text": f"{label} · запас {share} % бітрейту" + tail}

    def _show(self, state):
        if state != self._state:
            self._state = state
            self.changed.emit()

    def last_window(self) -> dict:
        """The spares' counters of the last second (the flight recorder): expected, lost, recovered, unrecovered…"""
        return dict(self._history[-1]) if self._history else {}

    @Property("QVariantMap", notify=changed)
    def status(self):
        """{state: idle|off|ok|ready|attention, text} for «Зв’язок» → «Захист від втрат»."""
        return dict(self._state)
