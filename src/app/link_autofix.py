"""«Зв’язок» fixes what the station can by itself, then says «✓ виправлено: …» (owner, 2026-12-10, point 2).

What already existed, now started by the station and named in the window:

- Windows firewall blocking the video's UDP (udp_check's real test on the ground → video_firewall): the station asks
  Windows for the rule itself, ONCE a run and only on the ground (never over the flight). Adding a firewall rule
  always needs the administrator's «Так»: the window says so once.
- «Адреса станції» without the router's port (station_reach: UPnP / PCP / NAT-PMP): while that camera's video is
  lost the router is asked again (≤ once a minute), instead of waiting for the 10-minute look; a port opened is said.
- WireGuard down (the camera over «WireGuard» lost): the hub looks for the camera again through the rendezvous and a
  member station joins its group's hub again (≤ every 30 s); the video back after that is said.
- This PC changed network (wireguard_hub.networkChanged → connections_runtime re-points the camera; camera_follow
  finds a camera at a new address): only said, the work was already automatic.

Never: switching the connection type (that is «Авто» in connections_runtime / link_auto), touching the router for «Втрачено». Each fix and each
attempt is a recorder event (flight_recorder: «autofix-…»).
"""

from __future__ import annotations

import time

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot

import flight_recorder

TICK_MS = 2000
KEEP = 10
ROUTER_EVERY_S = 60.0
WIREGUARD_EVERY_S = 30.0
NETWORK_WAIT_S = 60.0  # the camera re-pointed after this PC moved: said when the video comes back within this

ADMIN_TEXT = (
    "Щоб пропустити відео по UDP, Windows потрібен дозвіл адміністратора: станція попросила його сама — "
    "натисніть «Так» у вікні Windows (один раз)."
)
ADMIN_FLYING_TEXT = (
    "Брандмауер Windows не пропускає відео по UDP. Дозвіл адміністратора станція попросить сама після польоту "
    "(або натисніть «Дозволити UDP»)."
)


class LinkAutoFix(QObject):
    changed = Signal()

    def __init__(
        self,
        devices,
        connections,
        link_monitor,
        firewall=None,
        reach=None,
        hub=None,
        follow=None,
        flying=lambda: False,
        clock=time.monotonic,
        wall_clock=None,
        record=flight_recorder.event,
        timer=True,
    ):
        super().__init__()
        self._devices = devices
        self._connections = connections
        self._monitor = link_monitor
        self._firewall = firewall
        self._reach = reach
        self._hub = hub
        self._follow = follow
        self._flying = flying
        self._clock = clock
        self._wall = wall_clock or (lambda: time.strftime("%H:%M:%S"))
        self._record = record
        self._fixes: list[dict] = []
        self._notice = ""
        self._asked_firewall = False
        self._firewall_waiting = False
        self._router_at = -1e18
        self._router_state = ""
        self._wg_at = -1e18
        self._wg_tried = False
        self._moved_at = None
        self._follow_seen: dict[str, str] = {}
        if hub is not None and hasattr(hub, "networkChanged"):
            hub.networkChanged.connect(self.pcMoved)
        self._timer = QTimer(self)
        self._timer.setInterval(TICK_MS)
        self._timer.timeout.connect(self.tick)
        if timer:
            self._timer.start()

    # --- QML ---------------------------------------------------------------------------------------------------
    @Property("QVariantList", notify=changed)
    def fixes(self):
        """What the station fixed by itself, newest last: {time, text}."""
        return [dict(f) for f in self._fixes]

    @Property(str, notify=changed)
    def notice(self):
        """Said once: what only the pilot can give (the administrator's «Так»), '' when nothing."""
        return self._notice

    # --- the station -------------------------------------------------------------------------------------------
    def _fixed(self, kind, text, **data):
        self._fixes.append({"time": self._wall(), "text": text, "kind": kind})
        del self._fixes[:-KEEP]
        self._record("autofix-" + kind, "✓ виправлено: " + text, **data)
        self.changed.emit()

    def _tried(self, kind, text, **data):
        self._record("autofix-" + kind + "-try", text, **data)

    @Slot()
    def pcMoved(self):
        """This PC changed network: the camera is being re-pointed (connections_runtime); said when video is back."""
        self._moved_at = self._clock()
        self._tried("network", "мережа ПК змінилась: камеру переспрямовую на нову адресу")

    @Slot()
    def tick(self):
        device_id = getattr(self._devices, "activeId", "") or ""
        kind = (self._connections.selected or {}).get(device_id, "") if device_id else ""
        lost = bool(getattr(self._monitor, "lost", False))
        playing = not lost and int(getattr(self._monitor, "fps", 0) or 0) > 0
        self._firewall_step()
        if device_id:
            self._router_step(device_id, kind, lost)
            self._wireguard_step(kind, lost, playing)
            self._network_step(playing)
            self._follow_step(device_id)

    def _firewall_step(self):
        fw = self._firewall
        if fw is None:
            return
        state = getattr(fw, "state", "")
        if self._firewall_waiting and state == "ok":
            self._firewall_waiting = False
            if self._notice:
                self._notice = ""
            self._fixed("firewall", "брандмауер Windows тепер пропускає відео по UDP")
            return
        if self._firewall_waiting and state == "declined":
            self._firewall_waiting = False
        # Only a real block (the camera's test packet did not arrive): a rule merely missing is not proof enough to
        # bring up a Windows prompt.
        if state not in ("blocked", "blocked-again"):
            return
        if self._flying():
            if not self._notice:
                self._notice = ADMIN_FLYING_TEXT
                self.changed.emit()
            return
        if self._asked_firewall or state == "blocked-again":
            return  # asked once this run; «blocked-again» = another firewall/antivirus: Windows' rule cannot help
        self._asked_firewall = True
        self._firewall_waiting = True
        self._notice = ADMIN_TEXT
        self._tried("firewall", "прошу Windows дозволити відео по UDP")
        fw.allow()
        self.changed.emit()

    def _router_step(self, device_id, kind, lost):
        reach = self._reach
        if reach is None or kind != "static":
            return
        net = getattr(reach, "network", None) or {}
        state = net.get("state", "")
        if state == "open" and self._router_state and self._router_state != "open":
            self._fixed("router", "роутер відкрив порт для відео (" + (net.get("short") or "UPnP") + ")")
        self._router_state = state or self._router_state
        now = self._clock()
        if lost and state not in ("public", "open") and now - self._router_at >= ROUTER_EVERY_S:
            self._router_at = now
            self._tried("router", "відео по «Адреса станції» немає: прошу роутер відкрити порт ще раз")
            recheck = getattr(reach, "recheck", None)
            if recheck is not None:
                recheck()

    def _wireguard_step(self, kind, lost, playing):
        hub = self._hub
        if hub is None or kind != "cloud":
            self._wg_tried = False
            return
        if playing and self._wg_tried:
            self._wg_tried = False
            self._fixed("wireguard", "WireGuard перепідключено, відео повернулось")
            return
        now = self._clock()
        if lost and now - self._wg_at >= WIREGUARD_EVERY_S:
            self._wg_at = now
            self._wg_tried = True
            self._tried("wireguard", "камера через WireGuard не відповідає: перепідключаю")
            for name in ("checkReach", "meetTick"):
                call = getattr(hub, name, None)
                if call is not None:
                    call()

    def _network_step(self, playing):
        if self._moved_at is None:
            return
        if self._clock() - self._moved_at > NETWORK_WAIT_S:
            self._moved_at = None
            return
        if playing:
            self._moved_at = None
            self._fixed("network", "мережа ПК змінилась — камеру переспрямовано, відео йде")

    def _follow_step(self, device_id):
        follow = self._follow
        if follow is None:
            return
        note = (getattr(follow, "notes", None) or {}).get(device_id) or {}
        text = note.get("text", "")
        if note.get("state") == "done" and self._follow_seen.get(device_id) != text:
            self._follow_seen[device_id] = text
            self._fixed("camera-moved", text)
