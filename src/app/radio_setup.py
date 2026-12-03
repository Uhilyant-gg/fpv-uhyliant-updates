"""Our Lua script onto the radio by itself (owner, 2026-12-03): the radio connected by USB as a drive
("USB Storage (SD)") shows its SD card; the station finds it (EdgeTX's folders) and copies
``radio/uhpult.lua`` into SCRIPTS/FUNCTIONS. «Зберегти скрипт» saves a copy anywhere for doing it by hand.

What the pilot still does on the radio (the station cannot change the radio's settings): USB-VCP = LUA,
a global function «Lua Script → uhpult», and USB as "USB Serial (VCP)". The instructions say how.
"""

from __future__ import annotations

import shutil
from pathlib import Path

from PySide6.QtCore import Property, QObject, QTimer, QUrl, Signal, Slot

SCRIPT = Path(__file__).resolve().parent / "radio" / "uhpult.lua"
TARGET = Path("SCRIPTS") / "FUNCTIONS" / "uhpult.lua"
SCAN_MS = 2000


def is_radio_card(root: Path) -> bool:
    """An EdgeTX SD card: its version file, or its RADIO and MODELS folders side by side."""
    try:
        if (root / "edgetx.sdcard.version").is_file():
            return True
        return (root / "RADIO").is_dir() and (root / "MODELS").is_dir()
    except OSError:
        return False


def drives() -> list[Path]:
    """Removable drives and mounted volumes the station can see."""
    try:
        import psutil

        return [Path(p.mountpoint) for p in psutil.disk_partitions(all=False)]
    except Exception:  # noqa: BLE001
        return []


def install(root: Path, script: Path = SCRIPT) -> Path:
    target = root / TARGET
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(script, target)
    return target


def installed(root: Path, script: Path = SCRIPT) -> bool:
    try:
        return (root / TARGET).read_bytes() == script.read_bytes()
    except OSError:
        return False


class RadioSetup(QObject):
    changed = Signal()

    def __init__(self, find=drives, script: Path = SCRIPT):
        super().__init__()
        self._find = find
        self._script = script
        self._card = None
        self._message = ""
        self._watch = 0
        self._timer = QTimer(self)
        self._timer.setInterval(SCAN_MS)
        self._timer.timeout.connect(self.scan)

    @Property(str, notify=changed)
    def card(self):
        """Where the radio's SD card is ("" = not connected as a drive)."""
        return str(self._card) if self._card else ""

    @Property(bool, notify=changed)
    def installed(self):
        return bool(self._card) and installed(self._card, self._script)

    @Property(str, notify=changed)
    def message(self):
        return self._message

    @Slot(bool)
    def setWatching(self, on):
        """The instructions are open: look for the radio's card every 2 s."""
        self._watch = max(0, self._watch + (1 if on else -1))
        if self._watch:
            self.scan()
            self._timer.start()
        else:
            self._timer.stop()

    @Slot()
    def scan(self):
        card = next((d for d in self._find() if is_radio_card(d)), None)
        if card != self._card:
            self._card = card
            if card and not installed(card, self._script):
                self.install()  # the pilot connected the radio as a drive for this: do it
                return
            self.changed.emit()

    @Slot()
    def install(self):
        if not self._card:
            self._message = "Пульт не видно як флешку. Підключіть його по USB і виберіть на пульті «USB Storage (SD)»."
        else:
            try:
                install(self._card, self._script)
                self._message = f"Скрипт записано на пульт ({self._card}). Тепер відключіть USB і зробіть кроки 2–5."
            except OSError:
                self._message = "Не вдалося записати на пульт: перевірте, що картка не захищена від запису."
        self.changed.emit()

    @Slot(QUrl)
    def saveScript(self, url):
        path = Path(url.toLocalFile()) if isinstance(url, QUrl) else Path(str(url))
        try:
            shutil.copyfile(self._script, path)
            self._message = f"Скрипт збережено: {path}"
        except OSError:
            self._message = "Не вдалося зберегти скрипт у цю папку."
        self.changed.emit()
