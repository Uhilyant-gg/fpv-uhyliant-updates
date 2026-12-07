"""Station look preferences that are not part of a vehicle preset.

- the colour theme: dark is the default (field and night use); light is for bright sun;
- how the main video lies on the flight screen (owner, 2026-12-07): «Вписати» (the whole frame, black bars
  where the shapes differ) or «Заповнити» (no bars, the frame's edges cut off; never stretched);
- whether the main video was on the whole screen (no panel, over the Windows taskbar) when the pilot left it.

Plain local preferences: not secrets, carry no device evidence and survive restarts.
"""

from __future__ import annotations

import json
from pathlib import Path

from PySide6.QtCore import Property, QObject, Signal, Slot

THEMES = ("dark", "light")
DEFAULT_THEME = "dark"
DEFAULTS = {"theme": DEFAULT_THEME, "videoFill": False, "videoFullScreen": False}


def load(path: Path) -> dict:
    """Every saved preference, the default for whatever is missing, unreadable or invalid."""
    out = dict(DEFAULTS)
    try:
        saved = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return out
    if not isinstance(saved, dict):
        return out
    if saved.get("theme") in THEMES:
        out["theme"] = saved["theme"]
    for key in ("videoFill", "videoFullScreen"):
        if isinstance(saved.get(key), bool):
            out[key] = saved[key]
    return out


def load_theme(path: Path) -> str:
    """The saved theme, or the default when the file is missing, unreadable or invalid."""
    return load(path)["theme"]


def save(path: Path, values: dict) -> None:
    if values.get("theme") not in THEMES:
        raise ValueError("ui-theme-invalid")
    data = {key: values.get(key, DEFAULTS[key]) for key in DEFAULTS}
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data), encoding="utf-8")
    tmp.replace(path)


def save_theme(path: Path, theme: str) -> None:
    if theme not in THEMES:
        raise ValueError("ui-theme-invalid")
    save(path, {**load(path), "theme": theme})


class UiPreferences(QObject):
    changed = Signal()

    def __init__(self, path: Path):
        super().__init__()
        self._path = Path(path)
        self._values = load(self._path)

    def _set(self, key: str, value) -> None:
        if self._values.get(key) == value:
            return
        self._values[key] = value
        try:
            save(self._path, self._values)
        except OSError:
            # It still changes for this session; it is only not remembered.
            pass
        self.changed.emit()

    @Property(str, notify=changed)
    def theme(self) -> str:
        return self._values["theme"]

    @Slot(str, result=bool)
    def setTheme(self, theme: str) -> bool:
        if theme not in THEMES:
            return False
        self._set("theme", theme)
        return True

    @Slot()
    def toggleTheme(self) -> None:
        self.setTheme("light" if self.theme == "dark" else "dark")

    @Property(bool, notify=changed)
    def videoFill(self) -> bool:
        """The main video fills its area (edges cut off) instead of fitting into it (black bars)."""
        return self._values["videoFill"]

    @Slot(bool)
    def setVideoFill(self, fill: bool) -> None:
        self._set("videoFill", bool(fill))

    @Property(bool, notify=changed)
    def videoFullScreen(self) -> bool:
        """The main video was on the whole screen: the flight screen opens that way again."""
        return self._values["videoFullScreen"]

    @Slot(bool)
    def setVideoFullScreen(self, full: bool) -> None:
        self._set("videoFullScreen", bool(full))
