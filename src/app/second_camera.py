"""«Камеру 2 не видно» (owner 2026-12-22): a drone that had a USB camera beside its main one and does not see it any more.

On the bench camera 2 went away without a word: the camera's kernel saw no USB device, the station simply listed no
«Камера 2», and nobody knew since when. The station now remembers for each drone that a camera 2 was there (any USB
video device: a grabber, a thermal core, a USB camera) and says in one calm line that it is gone. It guesses no reason,
closes nothing, and is never red: the main video flies the drone.

Both looks are ones the station makes anyway, so it costs the camera nothing: on the home screen the read of the camera's
facts (camera_inspect, the login already open), in flight the question about camera 2 (camera_pip). «Прибрати» = there is
no camera 2 any more: forgotten; plugged in again it is remembered again."""

from __future__ import annotations

import time
from pathlib import Path

from PySide6.QtCore import Property, QObject, Signal, Slot

import flight_recorder
import json_store

TEXT_GONE = "Камеру 2 не видно: дрон не бачить її USB-плату"
TEXT_SEEN = "Камеру 2 видно"
TEXT_OTHER = "Камера 2 тепер інший USB-пристрій"
SURE_S = 8.0  # not seen for this long, in two looks at least: one odd answer is no loss
BOOT_S = 40.0  # a camera that started a moment ago may not have its USB devices up yet
MJPG_EVERY_S = 30.0  # an MJPG-only camera 2: its figures into the flight's black box this often, and at every change


class SecondCamera(QObject):
    changed = Signal()
    noted = Signal(str, "QVariantMap")  # a line for the station's journal, its details

    def __init__(self, devices, store_path=None, clock=time.monotonic, wall=time.time):
        super().__init__()
        self._devices = devices
        self._path = Path(store_path) if store_path else None
        self._clock, self._wall = clock, wall
        # camera id -> {"name": the USB device's, "id": its "vvvv:pppp" once known, "seen": since when, "gone": since when
        # (0 = it is there), "firmware"}
        self._known = {
            k: v
            for k, v in (json_store.read_json_dict(self._path) if self._path else {}).items()
            if isinstance(v, dict) and isinstance(v.get("seen"), int) and isinstance(v.get("gone"), int)
        }
        self._absent: dict[str, float] = {}  # camera id -> the first look in a row that did not see it
        self._flight = None  # the recording that was told how things stand
        self._mjpg_told = None  # (the recording, what holds the frames, paused) and when: _tell_mjpg
        self._mjpg_at = 0.0

    # --- the looks ----------------------------------------------------------------------------
    @Slot(str, "QVariantMap")
    def look(self, camera, found):
        """found: {"usb": [names of the USB video devices], "uptimeS": …}, from either look; no "usb" = not known."""
        names, dev = found.get("usb"), str(found.get("id") or "")
        if not camera or names is None:
            return
        known = self._known.get(camera)
        if names:
            self._absent.pop(camera, None)
            if known is None or known["gone"]:
                self._write(camera, name=str(names[0])[:60], id=dev, seen=int(self._wall()), gone=0)
                self._tell(camera, TEXT_SEEN)
            elif dev and dev != known.get("id"):
                # a capture card swapped for a USB camera or back: the line is about the one that is there now
                other = bool(known.get("id"))
                seen = int(self._wall()) if other else known["seen"]
                self._write(camera, name=str(names[0])[:60], id=dev, seen=seen)
                if other:
                    self._tell(camera, TEXT_OTHER)
        elif known is not None and not known["gone"]:
            uptime = found.get("uptimeS")
            if uptime is not None and uptime < BOOT_S:
                return
            since = self._absent.setdefault(camera, self._clock())
            if self._clock() - since >= SURE_S:
                self._write(camera, gone=int(self._wall() - (self._clock() - since)))
                self._tell(camera, TEXT_GONE)
        self._tell_flight(camera)

    @Slot(str, object)
    def look_pip(self, camera, state):
        """camera_pip: what the camera answered about its USB camera."""
        usb = (state or {}).get("usb")
        if isinstance(usb, dict) and "present" in usb:
            names = [str(usb.get("name") or usb.get("id") or "USB")] if usb["present"] else []
            self.look(camera, {"usb": names, "id": usb.get("id") or ""})
        self._tell_mjpg(camera, state or {})

    def _tell_mjpg(self, camera, state):
        """A USB camera with no raw picture: what it offers, and how many of its pictures the camera's processor carries
        (owner 2026-12-22) — read from the flight's black box instead of from the drone."""
        flight = flight_recorder.current()
        offers, mjpg = state.get("offers"), state.get("mjpg")
        if flight is None or not (offers or mjpg) or camera != getattr(self._devices, "activeId", ""):
            return
        mjpg = mjpg if isinstance(mjpg, dict) else {}
        told = (flight, mjpg.get("why"), mjpg.get("fps") == 0)
        if told == self._mjpg_told and self._clock() - self._mjpg_at < MJPG_EVERY_S:
            return
        self._mjpg_told, self._mjpg_at = told, self._clock()
        flight_recorder.event("camera2-mjpg", "Камера 2 дає лише MJPG", offers=offers or {}, mjpg=mjpg)

    def _write(self, camera, **values):
        row = dict(self._known.get(camera) or {}, **values)
        self._known[camera] = dict(row, firmware=self._firmware(camera))
        self._store()
        self.changed.emit()

    def _store(self):
        if self._path is None:
            return
        try:
            json_store.write_json_atomic(self._path, self._known, indent=1)
        except OSError:
            pass  # written with the next change

    def _item(self, camera) -> dict:
        return next((x for x in self._devices.items if x.get("id") == camera), {})

    def _firmware(self, camera) -> str:
        identity = self._item(camera).get("openipcIdentity") or {}
        return str(identity.get("firmwareNow") or identity.get("firmware") or "")

    def _details(self, camera) -> dict:
        row = self._known[camera]
        return {
            "device": row.get("name", ""),
            "firmware": row.get("firmware", ""),
            "seenAt": row["seen"],
            "goneAt": row["gone"],
        }

    def _tell(self, camera, text):
        name = self._item(camera).get("displayName") or camera
        self.noted.emit(f"{name}: {text[0].lower()}{text[1:]}", self._details(camera))
        if flight_recorder.recording() and camera == getattr(self._devices, "activeId", ""):
            self._flight = flight_recorder.current()
            flight_recorder.event("camera2", text, **self._details(camera))

    def _tell_flight(self, camera):
        """Each flight's black box says once how camera 2 stands, not only when that changes."""
        flight = flight_recorder.current()
        if flight is None or flight is self._flight or camera != getattr(self._devices, "activeId", ""):
            return
        self._flight = flight
        if camera in self._known:
            text = TEXT_GONE if self._known[camera]["gone"] else TEXT_SEEN
            flight_recorder.event("camera2", text, **self._details(camera))

    # --- what the pilot sees --------------------------------------------------------------------
    @Property("QVariantMap", notify=changed)
    def missing(self):
        """{camera id: the line} for the cameras whose camera 2 is not seen any more."""
        return {k: TEXT_GONE for k, v in self._known.items() if v["gone"]}

    def had(self, camera) -> bool:
        """This drone had a camera 2 that its own firmware described (its USB id is known): the flight bar says when it
        is not there (camera_pip). Not after «Не нагадувати»."""
        return bool((self._known.get(camera) or {}).get("id"))

    @Slot(str)
    def forget(self, camera):
        """«Прибрати» (there is no camera 2 any more), or the camera itself was deleted."""
        self._absent.pop(camera, None)
        if self._known.pop(camera, None) is not None:
            self._store()
            self.changed.emit()
