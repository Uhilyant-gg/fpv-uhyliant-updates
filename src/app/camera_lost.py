"""«Втрачено» (owner, 2026-12-05): a drone with its camera is lost — one press with a confirmation on the flight
screen, the station does the rest by itself.

1. the controls over IP stop at once (nothing more is sent to the drone);
2. the drone's last known position (MGRS, how many seconds old) is noted;
3. the camera goes to the archive with the reason «втрачено», who pressed, on which PC and when; the other
   stations of the group see the same (the archive info travels with the camera's record);
4. its access is closed: the camera's key comes off the group's WireGuard hub (our firmware), it is taken out of
   the group's ZeroTier network and the station stops
   listening on its video port (the router is not touched, owner 2026-12-05: nothing reaches the station through
   that port any more); the station no longer connects to it (archived cameras are never checked or logged into);
5. a camera taken back from the archive is asked about first (it may have been changed: reflash it).

Nothing here waits on the GUI thread: the network steps run in a thread and are added to the archive card.
"""

from __future__ import annotations

import threading

from PySide6.QtCore import Property, QObject, Signal, Slot

import mgrs

ACCESS_TEXT = {
    "closed": "доступ закрито",
    "failed": "доступ закрити не вдалося — спробуйте ще раз з архіву",
    "no-group": "камера не була в мережі групи",
    "pending": "закриваю доступ…",
}


def position_of(track, telemetry) -> dict:
    """The drone's last known position: the station's own track first, then the flight controller's numbers."""
    try:
        if track is not None and track.hasPosition:
            lat, lon, age = float(track.latitude), float(track.longitude), int(track.lostSeconds or 0)
            return {"lat": round(lat, 6), "lon": round(lon, 6), "mgrs": mgrs.to_mgrs(lat, lon), "ageS": age}
    except (AttributeError, TypeError, ValueError):
        pass
    tel = getattr(telemetry, "telemetry", None) or {}
    try:
        lat, lon = float(tel["latitude"]), float(tel["longitude"])
    except (KeyError, TypeError, ValueError):
        return {}
    if lat == 0 and lon == 0:
        return {}
    return {"lat": round(lat, 6), "lon": round(lon, 6), "mgrs": mgrs.to_mgrs(lat, lon)}


def access_text(info: dict) -> str:
    """One line for the archive card about the camera's access after «Втрачено»."""
    parts = []
    access = info.get("access")
    if access in ACCESS_TEXT:
        parts.append(ACCESS_TEXT[access])
    return " · ".join(parts)


class CameraLost(QObject):
    changed = Signal()
    _closed = Signal(str, str)

    def __init__(
        self,
        devices,
        connections,
        group,
        agent,
        track,
        telemetry,
        run_async=True,
        passwords=None,
        recheck=None,
        wireguard=None,
    ):
        super().__init__()
        self._devices, self._connections, self._group = devices, connections, group
        # The cameras' one password (camera_passwords): a new one at once; the other cameras get it on the ground.
        self._passwords, self._recheck = passwords, recheck
        self._agent, self._track, self._telemetry = agent, track, telemetry
        self._run_async = run_async
        self._wireguard = wireguard  # our firmware: the camera's key comes off the group's WireGuard hub
        self._message = ""
        # «Втрачено» is pressed in «Підсумок польоту» (owner, 2026-12-08), after the flight screen has closed and the
        # track was cleared: the last position seen in the flight is kept here, per camera.
        self._last_seen = {}
        self._closed.connect(self._close_done)
        self.watch(track)

    def watch(self, track):
        """Follow the flight track: its last position is kept for the camera that flew."""
        self._track = track
        changed = getattr(track, "changed", None)
        if changed is not None and hasattr(changed, "connect"):
            changed.connect(self._remember)

    def _remember(self):
        device_id = getattr(self._devices, "activeId", "") or ""
        position = position_of(self._track, None)
        if device_id and position:
            self._last_seen[device_id] = position

    @Property(str, notify=changed)
    def message(self):
        return self._message

    @Slot(str, result=bool)
    def markLost(self, device_id):
        """The pilot confirmed «Втрачено» for this camera."""
        item = next((x for x in self._devices.items if x.get("id") == device_id), None)
        if item is None or item.get("archived"):
            return False
        if self._agent is not None and getattr(self._agent, "_device", "") in ("", device_id):
            self._agent.lost()
        # The track now, else the last one seen in this camera's flight, else the flight controller's numbers.
        position = (
            position_of(self._track, None) or self._last_seen.get(device_id) or position_of(None, self._telemetry)
        )
        details = {"access": "pending"}
        if position:
            details["position"] = position
        if not self._devices.archive(device_id, "lost", details):
            return False
        name = item.get("displayName") or item.get("name") or "камера"
        self._message = f"«{name}» в архіві як втрачена. Закриваю їй доступ…"
        self.changed.emit()
        self._close_access(device_id)
        self._new_password()
        return True

    def _new_password(self):
        """The lost camera knows the cameras' password: a new one now (the group's in a group), then every other
        camera is looked at again (camera_prepare changes it there, never while armed; one that misses it is
        changed when it next answers)."""
        if self._passwords is None:
            return

        def work():
            try:
                in_group = self._group is not None and bool(self._group._main_network())
                ok = self._group.rotate_camera_password() if in_group else self._passwords.new_station_password()
            except Exception:  # noqa: BLE001 - the 5-minute check still changes it once a new one exists
                ok = False
            if ok and self._recheck is not None:
                self._recheck()

        if self._run_async:
            threading.Thread(target=work, name="camera-lost-password", daemon=True).start()
        else:
            work()

    @Slot(str)
    def closeAccess(self, device_id):
        """From the archive card: try closing the access once more."""
        self._devices.update_archive_info(device_id, access="pending")
        self._close_access(device_id)

    def _close_access(self, device_id):
        # The station stops listening for this camera's video at once.
        if self._connections is not None:
            self._connections.forget_push_port(device_id)

        def work():
            wg = "no-group"
            try:
                if self._wireguard is not None and self._wireguard.address_of(device_id):
                    wg = "closed" if self._wireguard.remove(device_id) else "failed"
                elif self._ours(device_id) and hasattr(self._group, "remove_camera_wireguard"):
                    wg = self._group.remove_camera_wireguard(device_id)  # a member: the hub is the server's PC
            except Exception:  # noqa: BLE001 - said on the archive card, tried again from there
                wg = "failed"
            try:
                access = self._group.remove_camera(device_id) if self._group is not None else "no-group"
            except Exception:  # noqa: BLE001 - said on the archive card, tried again from there
                access = "failed"
            # Either way out of the station's networks counts; a failure of either is said and retried.
            if "failed" in (access, wg):
                access = "failed"
            elif "closed" in (access, wg):
                access = "closed"
            self._closed.emit(device_id, access)

        if self._run_async:
            threading.Thread(target=work, name="camera-lost", daemon=True).start()
        else:
            work()

    def _ours(self, device_id) -> bool:
        item = next((x for x in self._devices.items if x.get("id") == device_id), {})
        return bool(((item.get("openipcIdentity") or {}).get("prepared") or {}).get("ours"))

    def _archive(self, device_id):
        item = next((x for x in self._devices.items if x.get("id") == device_id), {})
        return item.get("archiveInfo") or {}

    def _close_done(self, device_id, access):
        self._devices.update_archive_info(device_id, access=access)
        self._message = "Камеру перенесено в архів як втрачену: " + access_text(dict(self._archive(device_id)))
        self.changed.emit()

    @Slot(str, result=str)
    def accessText(self, device_id):
        return access_text(self._archive(device_id))
