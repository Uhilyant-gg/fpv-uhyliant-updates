"""Station look preferences that are not part of a vehicle preset: the colour theme.

Dark is the default (field and night use); light is for bright sun. The choice is a plain
local preference: it is not a secret, carries no device evidence and survives restarts.
"""

from __future__ import annotations

import json
from pathlib import Path

from PySide6.QtCore import Property, QObject, Signal, Slot

THEMES = ("dark", "light")
DEFAULT_THEME = "dark"


def load_theme(path: Path) -> str:
    """The saved theme, or the default when the file is missing, unreadable or invalid."""
    try:
        value = json.loads(path.read_text(encoding="utf-8")).get("theme")
    except (OSError, ValueError, AttributeError):
        return DEFAULT_THEME
    return value if value in THEMES else DEFAULT_THEME


def save_theme(path: Path, theme: str) -> None:
    if theme not in THEMES:
        raise ValueError("ui-theme-invalid")
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps({"theme": theme}), encoding="utf-8")
    tmp.replace(path)


class UiPreferences(QObject):
    changed = Signal()

    def __init__(self, path: Path):
        super().__init__()
        self._path = Path(path)
        self._theme = load_theme(self._path)

    @Property(str, notify=changed)
    def theme(self) -> str:
        return self._theme

    @Slot(str, result=bool)
    def setTheme(self, theme: str) -> bool:
        if theme not in THEMES:
            return False
        if theme == self._theme:
            return True
        self._theme = theme
        try:
            save_theme(self._path, theme)
        except OSError:
            # The look still changes for this session; it is only not remembered.
            pass
        self.changed.emit()
        return True

    @Slot()
    def toggleTheme(self) -> None:
        self.setTheme("light" if self._theme == "dark" else "dark")
