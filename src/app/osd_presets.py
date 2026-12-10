"""OSD presets: named looks of the station's OSD, chosen by the pilot; each camera keeps its own.

A preset holds everything about the OSD (source, size, transparency, font colour, outline,
which elements are shown and where) and, since 2.0.40, the in-flight warnings' thresholds (owner,
2026-12-03: the «Дрони і пресети» tab was removed; a camera is its drone, so its warnings come back
with its preset). The preset chosen last stays active after a restart, and every change made while
it is active is kept in it, so there is no separate "save".
"""

from __future__ import annotations

import uuid
from pathlib import Path

from PySide6.QtCore import Property, QObject, Signal, Slot

import osd_elements
from station_settings import validate_station_settings
from json_store import read_json, write_json_atomic

MAX_PRESETS = 30
MAX_NAME = 40
FIRST_NAME = "Основний"


def clean_name(name) -> str:
    return " ".join(str(name or "").split())[:MAX_NAME]


def valid_file(data) -> bool:
    """The file's shape the loader can read (a copy or a group server's file is checked with it)."""
    return (
        isinstance(data, dict)
        and isinstance(data.get("presets", []), list)
        and all(isinstance(item, dict) for item in data.get("presets", []))
        and isinstance(data.get("byDevice", {}), dict)
        and isinstance(data.get("active", ""), str)
    )


class OsdPresetsRuntime(QObject):
    changed = Signal()

    def __init__(self, station, path, devices=None):
        super().__init__()
        self._station = station
        self._devices = devices
        self._by_device: dict[str, str] = {}  # the preset the pilot chose for each device
        self._device = ""
        self._path = Path(path)
        self._presets: list[dict] = []
        self._active = ""
        self._message = ""
        self._applying = False
        self._load()
        if not self._presets:
            self._presets = [
                {"id": uuid.uuid4().hex, "name": FIRST_NAME, "osd": self._current(), "alerts": self._current_alerts()}
            ]
            self._active = self._presets[0]["id"]
            self._save()
        elif self._find(self._active) is None:
            self._active = self._presets[0]["id"]
        station.changed.connect(self._follow_station)
        if devices is not None and getattr(devices, "changed", None) is not None:
            devices.changed.connect(self._device_changed)
            self._device_changed()

    # --- storage ---------------------------------------------------------------
    def _current(self) -> dict:
        return dict(self._station.exportSettings()["osd"])

    def _current_alerts(self) -> dict:
        return dict(self._station.exportSettings().get("alerts") or {})

    def _load(self):
        data = read_json(self._path)
        if not isinstance(data, dict):
            return
        presets = data.get("presets")
        # Presets saved before the OSD grid of 2.1.15 lose the old gaps between a stack's lines, once.
        old_grid = not isinstance(data.get("grid"), int) or data.get("grid") < osd_elements.GRID_VERSION
        for item in (presets if isinstance(presets, list) else [])[:MAX_PRESETS]:
            if not isinstance(item, dict):
                continue
            try:
                osd = validate_station_settings({"osd": item["osd"]})["osd"]
                name = clean_name(item["name"])
                pid = str(item["id"])
            except (KeyError, TypeError, ValueError, AttributeError):
                continue
            try:
                alerts = validate_station_settings({"alerts": item["alerts"]})["alerts"]
            except (KeyError, TypeError, ValueError, AttributeError):
                # A preset from before 2.0.40: it takes the warnings the station holds now (those of the
                # old drone preset that was active), so nothing changes for the pilot.
                alerts = self._current_alerts()
            if old_grid:
                osd["elements"] = osd_elements.pack_stacks(osd.get("elements") or {})
            if name and pid:
                self._presets.append({"id": pid, "name": name, "osd": osd, "alerts": alerts})
        active = data.get("active", "")
        self._active = active if isinstance(active, str) else ""
        by_device = data.get("byDevice")
        if isinstance(by_device, dict):
            self._by_device = {str(k): str(v) for k, v in by_device.items() if isinstance(v, str)}
        if old_grid and self._presets:
            self._save()

    def _save(self):
        try:
            write_json_atomic(
                self._path,
                {
                    "active": self._active,
                    "presets": self._presets,
                    "byDevice": self._by_device,
                    "grid": osd_elements.GRID_VERSION,
                },
                ensure_ascii=False,
                indent=1,
            )
        except OSError:
            self._message = "Не вдалося зберегти пресети OSD. Перевірте доступ до папки даних."
            return False
        return True

    def _find(self, pid):
        return next((p for p in self._presets if p["id"] == pid), None)

    def _follow_station(self):
        """Changes made while a preset is active go into it."""
        if self._applying:
            return
        active = self._find(self._active)
        current, alerts = self._current(), self._current_alerts()
        if active is not None and (active["osd"] != current or active.get("alerts") != alerts):
            active["osd"], active["alerts"] = current, alerts
            self._save()
            self.changed.emit()

    def forget(self, device_id):
        """A camera deleted from the archive: its last OSD preset is not remembered any more."""
        if self._by_device.pop(str(device_id), None) is not None:
            self._save()

    def _device_changed(self):
        """Another device opened: its own OSD preset comes back by itself."""
        device = str(getattr(self._devices, "activeId", "") or "")
        if device == self._device:
            return
        self._device = device
        pid = self._by_device.get(device)
        if device and pid and pid != self._active and self._find(pid) is not None:
            self.select(pid)

    # --- what QML sees ---------------------------------------------------------
    @Property("QVariantList", notify=changed)
    def presets(self):
        return [{"id": p["id"], "name": p["name"], "active": p["id"] == self._active} for p in self._presets]

    @Property(str, notify=changed)
    def activeId(self):
        return self._active

    @Property(str, notify=changed)
    def activeName(self):
        active = self._find(self._active)
        return active["name"] if active else ""

    @Property(str, notify=changed)
    def message(self):
        return self._message

    # --- actions ---------------------------------------------------------------
    @Slot(str, result=bool)
    def create(self, name):
        """A new preset from the OSD as it is now; it becomes the active one."""
        name = clean_name(name) or f"Пресет {len(self._presets) + 1}"
        if len(self._presets) >= MAX_PRESETS:
            self._message = f"Можна мати до {MAX_PRESETS} пресетів OSD."
            self.changed.emit()
            return False
        preset = {"id": uuid.uuid4().hex, "name": name, "osd": self._current(), "alerts": self._current_alerts()}
        self._presets.append(preset)
        self._active = preset["id"]
        if self._device:
            self._by_device[self._device] = preset["id"]
        self._message = f"Створено пресет «{name}»."
        self._save()
        self.changed.emit()
        return True

    @Slot(str, result=bool)
    def select(self, pid):
        preset = self._find(pid)
        if preset is None:
            return False
        settings = self._station.exportSettings()
        settings["osd"] = dict(preset["osd"])
        if preset.get("alerts"):
            settings["alerts"] = dict(preset["alerts"])
        self._applying = True
        try:
            ok = self._station.applySettings(settings)
        finally:
            self._applying = False
        if not ok:
            self._message = "Цей пресет не вдалося застосувати."
            self.changed.emit()
            return False
        self._active = pid
        self._message = ""
        if self._device:
            # The chosen preset stays with this device and is applied the next time it opens.
            self._by_device[self._device] = pid
        self._save()
        self.changed.emit()
        return True

    @Slot(str, str, result=bool)
    def rename(self, pid, name):
        preset, name = self._find(pid), clean_name(name)
        if preset is None or not name:
            return False
        preset["name"] = name
        self._save()
        self.changed.emit()
        return True

    @Slot(str, result=bool)
    def duplicate(self, pid):
        preset = self._find(pid)
        if preset is None or len(self._presets) >= MAX_PRESETS:
            return False
        copy = {
            "id": uuid.uuid4().hex,
            "name": clean_name(preset["name"] + " (копія)"),
            "osd": dict(preset["osd"]),
            "alerts": dict(preset.get("alerts") or self._current_alerts()),
        }
        self._presets.insert(self._presets.index(preset) + 1, copy)
        self._save()
        self.changed.emit()
        return True

    @Slot(str, result=bool)
    def remove(self, pid):
        """The last preset cannot go: something has to be active."""
        preset = self._find(pid)
        if preset is None or len(self._presets) <= 1:
            return False
        index = self._presets.index(preset)
        self._presets.remove(preset)
        if pid == self._active:
            self.select(self._presets[max(0, index - 1)]["id"])
        self._save()
        self.changed.emit()
        return True
