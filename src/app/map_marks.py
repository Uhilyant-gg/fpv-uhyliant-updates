"""Points the pilot marks on the map, by MGRS coordinates or by a right click.

Kept in a small JSON file, so they are there in the next flight. Each point has a short
name (1, 2, 3, ... unless the pilot gives one), its latitude/longitude and its MGRS text.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from PySide6.QtCore import Property, QObject, Signal, Slot

import mgrs


def _write_atomic(path: Path, text: str) -> None:
    """Whole file or the old one: a power cut never leaves half a JSON file behind."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


MAX_MARKS = 50


class MapMarksRuntime(QObject):
    changed = Signal()

    def __init__(self, store_path: Path):
        super().__init__()
        self._path = Path(store_path)
        self._marks = self._load()
        self._message = ""
        # What the last removal took, for «Скасувати»: [(index, mark), ...] in index order.
        self._undo: list[tuple[int, dict]] = []
        self._undo_text = ""

    def _load(self) -> list[dict]:
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        marks = []
        for item in data if isinstance(data, list) else []:
            try:
                lat, lon = float(item["lat"]), float(item["lon"])
            except (KeyError, TypeError, ValueError):
                continue
            if -80 <= lat <= 84 and -180 <= lon <= 180:
                marks.append(
                    {"name": str(item.get("name", ""))[:20], "lat": lat, "lon": lon, "mgrs": mgrs.to_mgrs(lat, lon)}
                )
        return marks[:MAX_MARKS]

    def _save(self):
        try:
            _write_atomic(
                self._path,
                json.dumps([{k: m[k] for k in ("name", "lat", "lon")} for m in self._marks], ensure_ascii=False),
            )
        except OSError:
            pass

    @Property("QVariantList", notify=changed)
    def marks(self):
        return [dict(m, index=i) for i, m in enumerate(self._marks)]

    @Property(str, notify=changed)
    def message(self):
        return self._message

    @Property(str, notify=changed)
    def undoText(self):
        """«Точку 3 видалено» while the last removal can still be undone, else empty."""
        return self._undo_text if self._undo else ""

    @Slot(str)
    def copyText(self, text):
        """Coordinates to the clipboard (a click on them on the map)."""
        from PySide6.QtGui import QGuiApplication

        QGuiApplication.clipboard().setText(str(text))

    @Slot(float, float, result=str)
    def decimalOf(self, lat, lon):
        """Latitude and longitude as Google Maps and messengers take them."""
        return f"{lat:.6f}, {lon:.6f}"

    @Slot(float, float, result=str)
    def mgrsOf(self, lat, lon):
        try:
            return mgrs.to_mgrs(lat, lon)
        except ValueError:
            return ""

    def _next_name(self):
        used = {m["name"] for m in self._marks}
        n = 1
        while str(n) in used:
            n += 1
        return str(n)

    def _add(self, lat, lon, name):
        if len(self._marks) >= MAX_MARKS:
            self._message = f"Можна мати до {MAX_MARKS} точок: видаліть зайві."
            self.changed.emit()
            return False
        # A new point may take a removed one's name: the removal can no longer be undone.
        self._undo, self._undo_text = [], ""
        name = (str(name or "").strip()[:20]) or self._next_name()
        self._marks.append({"name": name, "lat": lat, "lon": lon, "mgrs": mgrs.to_mgrs(lat, lon)})
        self._message = f"Точку {name} додано"
        self._save()
        self.changed.emit()
        return True

    @Slot(str, str, result=bool)
    def addMgrs(self, text, name=""):
        """A point from MGRS text the pilot typed or pasted."""
        try:
            lat, lon = mgrs.from_mgrs(text)
        except ValueError:
            self._message = "Не схоже на координати MGRS. Приклад: 36U UA 24182 91607"
            self.changed.emit()
            return False
        return self._add(lat, lon, name)

    @Slot(float, float, result=bool)
    def addAt(self, lat, lon):
        try:
            mgrs.to_mgrs(lat, lon)
        except ValueError:
            return False
        return self._add(lat, lon, "")

    @Slot(int)
    def remove(self, index):
        if 0 <= index < len(self._marks):
            mark = self._marks.pop(index)
            self._undo, self._undo_text = [(index, mark)], f"Точку {mark['name']} видалено"
            self._message = ""
            self._save()
            self.changed.emit()

    @Slot()
    def clear(self):
        """Every point off the map (the pilot confirmed it); «Скасувати» brings them back."""
        if not self._marks:
            return
        count = len(self._marks)
        self._undo = list(enumerate(self._marks))
        self._undo_text = f"Прибрано точок: {count}"
        self._marks = []
        self._message = ""
        self._save()
        self.changed.emit()

    @Slot()
    def undoRemove(self):
        """The last removal undone: the points back where they were, with their names."""
        if not self._undo:
            return
        for index, mark in self._undo:
            self._marks.insert(min(index, len(self._marks)), mark)
        del self._marks[MAX_MARKS:]
        self._undo, self._undo_text = [], ""
        self._save()
        self.changed.emit()

    @Slot()
    def dropUndo(self):
        """The «Скасувати» moment is over."""
        if self._undo:
            self._undo, self._undo_text = [], ""
            self.changed.emit()
