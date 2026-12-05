"""«Втрачено» (owner, 2026-12-05): a drone with its camera is lost — one press with a confirmation on the flight
screen, the station does the rest by itself.

1. the controls over IP stop at once (nothing more is sent to the drone);
2. the drone's last known position (MGRS, how many seconds old) is noted;
3. the camera goes to the archive with the reason «втрачено», who pressed, on which PC and when; the other
   stations of the group see the same (the archive info travels with the camera's record);
4. its access is closed: the camera is taken out of the group's ZeroTier network and its video port on the
   router is closed; the station no longer connects to it (archived cameras are never checked or logged into);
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
    if info.get("routerPort"):
        parts.append(
            "порт відео на роутері закрито"
            if info.get("router") == "closed"
            else "порт відео " + str(info["routerPort"]) + " закрийте на роутері вручну"
        )
    return " · ".join(parts)


class CameraLost(QObject):
    changed = Signal()
    _closed = Signal(str, str, int, str)

    def __init__(self, devices, connections, group, agent, track, telemetry, upnp=None, run_async=True):
        super().__init__()
        self._devices, self._connections, self._group = devices, connections, group
        self._agent, self._track, self._telemetry = agent, track, telemetry
        self._upnp = upnp
        self._run_async = run_async
        self._message = ""
        self._closed.connect(self._close_done)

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
        position = position_of(self._track, self._telemetry)
        details = {"access": "pending"}
        if position:
            details["position"] = position
        if not self._devices.archive(device_id, "lost", details):
            return False
        name = item.get("displayName") or item.get("name") or "камера"
        self._message = f"«{name}» в архіві як втрачена. Закриваю їй доступ…"
        self.changed.emit()
        self._close_access(device_id)
        return True

    @Slot(str)
    def closeAccess(self, device_id):
        """From the archive card: try closing the access once more."""
        self._devices.update_archive_info(device_id, access="pending")
        self._close_access(device_id)

    def _close_access(self, device_id):
        port = self._connections.forget_push_port(device_id) if self._connections is not None else 0
        if not port:
            port = int((self._archive(device_id) or {}).get("routerPort") or 0)

        def work():
            try:
                access = self._group.remove_camera(device_id) if self._group is not None else "no-group"
            except Exception:  # noqa: BLE001 - said on the archive card, tried again from there
                access = "failed"
            router = ""
            if port:
                try:
                    upnp = self._upnp
                    if upnp is None:
                        import push_video

                        upnp = push_video.Upnp()
                    router = "closed" if upnp.remove_udp(port) else "manual"
                except Exception:  # noqa: BLE001 - no router answer: the pilot closes it by hand
                    router = "manual"
            self._closed.emit(device_id, access, port, router)

        if self._run_async:
            threading.Thread(target=work, name="camera-lost", daemon=True).start()
        else:
            work()

    def _archive(self, device_id):
        item = next((x for x in self._devices.items if x.get("id") == device_id), {})
        return item.get("archiveInfo") or {}

    def _close_done(self, device_id, access, port, router):
        values = {"access": access}
        if port:
            values.update(routerPort=port, router=router)
        self._devices.update_archive_info(device_id, **values)
        self._message = "Камеру перенесено в архів як втрачену: " + access_text(dict(self._archive(device_id)))
        self.changed.emit()

    @Slot(str, result=str)
    def accessText(self, device_id):
        return access_text(self._archive(device_id))
