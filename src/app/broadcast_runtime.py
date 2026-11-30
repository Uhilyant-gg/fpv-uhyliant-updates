from __future__ import annotations

from PySide6.QtCore import QObject, Property, QSettings, Signal, Slot

import app_paths


class BroadcastRuntime(QObject):
    """Pilot-controlled broadcast state, independent from DVR recording.

    This slice deliberately does not claim transport success. It validates the
    persisted destination and exposes a truthful runtime state for the flight UI.
    A transport/encoder can be injected later without changing the UX contract.
    """

    changed = Signal()
    streamingChanged = Signal()

    def __init__(self, settings=None):
        super().__init__()
        self._settings = settings or app_paths.settings()
        self._video_available = False
        self._streaming = False
        self._status = ""
        self._status_level = ""

    def _value(self, key, default=""):
        return str(self._settings.value("video-broadcast/" + key, default) or "").strip()

    @Property(bool, notify=changed)
    def streaming(self):
        return self._streaming

    @Property(bool, notify=changed)
    def canStart(self):
        return self._video_available and bool(self._value("destination")) and not self._streaming

    @Property(str, notify=changed)
    def status(self):
        return self._status

    @Property(str, notify=changed)
    def statusLevel(self):
        return self._status_level

    @Property(str, notify=changed)
    def destination(self):
        return self._value("destination")

    @Slot(bool)
    def setVideoAvailable(self, available):
        available = bool(available)
        if available != self._video_available:
            self._video_available = available
            if not available and self._streaming:
                self.stop("Відео зникло. Трансляцію зупинено.")
            self.changed.emit()

    @Slot()
    def refreshSettings(self):
        self.changed.emit()

    @Slot(result=bool)
    def toggle(self):
        return self.stop() if self._streaming else self.start()

    @Slot(result=bool)
    def start(self):
        if self._streaming:
            return True
        if not self._video_available:
            self._set_status("Немає відео для трансляції. Спочатку підключіть камеру.", "error")
            return False
        if not self.destination:
            self._set_status("Не задано адресу трансляції. Відкрийте налаштування «Трансляція відео».", "error")
            return False
        self._set_status("Передавання ще не підключено до транспортного модуля.", "error")
        return False

    @Slot(str, result=bool)
    def stop(self, message=""):
        if not self._streaming:
            if message:
                self._set_status(message, "info")
            return True
        self._streaming = False
        self.streamingChanged.emit()
        self._set_status(message or "Трансляцію зупинено.", "info")
        return True

    @Slot()
    def shutdown(self):
        self.stop()

    def _set_status(self, text, level):
        self._status = text
        self._status_level = level
        self.changed.emit()
