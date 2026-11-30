"""Broadcasting the camera's video to the pilot's own RTSP server.

The station takes the camera's stream over RTSP and republishes the same packets (no decoding,
no re-encoding), so a broadcast costs little CPU and does not change what the pilot sees. Only
the camera's own picture goes on air: the station OSD and the extra windows stay local, and the
settings screen says so plainly.

The station reports only what it observes: connecting, live, stopped, or one plain reason. The
transport lives in `rtsp_publish` and is injected, so the interface stays testable without sockets.
"""

from __future__ import annotations

import threading

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot

import app_paths

TEXT = {
    'no-video': 'Немає відео для трансляції. Спочатку підключіть камеру.',
    'no-destination': 'Не задано адресу трансляції. Вкажіть її в «Налаштування станції» → «Трансляція відео».',
    'no-source': 'Станція бере відео не по RTSP (режим статичної IP). У цьому режимі трансляція ще не підтримується.',
    'not-rtsp': 'SRT ще не підтримується. Виберіть RTSP.',
    'connecting': 'Підключаюся до сервера трансляції…',
    'live': 'Трансляція йде.',
    'stopped': 'Трансляцію зупинено.',
    'video-lost': 'Відео зникло. Трансляцію зупинено.',
    'failed': 'Не вдалося почати трансляцію. Перевірте адресу сервера й що він приймає публікацію.',
}

REASONS = {
    'camera-unreachable': 'Камера не відповідає для трансляції. Перевірте її живлення та зв’язок.',
    'camera-refused': 'Камера не дозволила взяти відео для трансляції.',
    'camera-timeout': 'Камера не відповіла вчасно. Спробуйте ще раз.',
    'sdp-invalid': 'Камера не повідомила формат відео. Перевірте відеопресет камери.',
    'destination-unreachable': 'Сервер трансляції не відповідає. Перевірте адресу й інтернет.',
    'destination-refused': 'Сервер трансляції відмовив. Перевірте, що він приймає публікацію.',
    'destination-timeout': 'Сервер трансляції не відповів вчасно. Спробуйте ще раз.',
    'unsupported-codec': 'Формат відео камери не підтримується для трансляції.',
}


def _duration(seconds: int) -> str:
    seconds = max(0, int(seconds))
    return f'{seconds // 60:02d}:{seconds % 60:02d}'


class BroadcastRuntime(QObject):
    changed = Signal()
    streamingChanged = Signal()

    def __init__(self, settings=None, transport_factory=None, parent=None):
        super().__init__(parent)
        self._settings = settings or app_paths.settings()
        self._factory = transport_factory or self._default_factory
        self._video_available = False
        self._source_url = ''
        self._streaming = False
        self._starting = False
        self._status = ''
        self._status_level = ''
        self._transport = None
        self._result = None
        self._lock = threading.Lock()
        self._live_seconds = 0
        self._timer = QTimer(self)
        self._timer.setInterval(1000)
        self._timer.timeout.connect(self._tick)

    # --- where the video comes from and where it goes --------------------------------
    @staticmethod
    def _default_factory(source_url, destination_url):
        import rtsp_publish

        return rtsp_publish.BroadcastTransport(source_url, destination_url)

    def _value(self, key, default=''):
        return str(self._settings.value('video-broadcast/' + key, default) or '').strip()

    @Property(str, notify=changed)
    def destination(self):
        return self._value('destination')

    @Property(str, notify=changed)
    def protocol(self):
        return (self._value('protocol', 'rtsp') or 'rtsp').lower()

    @Property(bool, notify=changed)
    def streaming(self):
        return self._streaming

    @Property(bool, notify=changed)
    def canStart(self):
        return (
            not self._streaming
            and not self._starting
            and self._video_available
            and bool(self._source_url)
            and bool(self.destination)
            and self.protocol == 'rtsp'
        )

    @Property(str, notify=changed)
    def status(self):
        return self._status

    @Property(str, notify=changed)
    def statusLevel(self):
        return self._status_level

    @Property(int, notify=changed)
    def liveSeconds(self):
        return self._live_seconds

    @Property(str, notify=changed)
    def elapsedText(self):
        return _duration(self._live_seconds)

    # --- what the video runtime tells the station -------------------------------------
    @Slot(bool)
    def setVideoAvailable(self, available):
        available = bool(available)
        if available == self._video_available:
            return
        self._video_available = available
        if not available and (self._streaming or self._starting):
            self.stop(TEXT['video-lost'])
            return
        self.changed.emit()

    @Slot(str)
    def setSourceUrl(self, url):
        url = str(url or '').strip()
        if url == self._source_url:
            return
        self._source_url = url
        self.changed.emit()

    @Slot()
    def refreshSettings(self):
        self.changed.emit()

    # --- start and stop ----------------------------------------------------------------
    @Slot(result=bool)
    def toggle(self):
        return self.stop() if self._streaming else self.start()

    def _fail(self, text, level='error'):
        self._starting = False
        self._set_status(text, level)
        return False

    @Slot(result=bool)
    def start(self):
        if self._streaming or self._starting:
            return True
        if not self._video_available:
            return self._fail(TEXT['no-video'])
        if not self._source_url:
            return self._fail(TEXT['no-source'])
        if not self.destination:
            return self._fail(TEXT['no-destination'])
        if self.protocol != 'rtsp':
            return self._fail(TEXT['not-rtsp'])
        self._starting = True
        self._result = None
        self._timer.start()
        self._set_status(TEXT['connecting'], 'info')
        threading.Thread(target=self._open, args=(self._source_url, self.destination), daemon=True).start()
        return True

    def _open(self, source_url, destination_url):
        """Runs in a worker thread: only reports its result, the timer applies it."""
        try:
            transport = self._factory(source_url, destination_url)
            ok = bool(transport.start())
        except Exception as exc:  # the transport speaks in codes, never in tracebacks
            code = str(getattr(exc, 'code', '') or '')
            with self._lock:
                self._result = ('error', REASONS.get(code, TEXT['failed']), code)
            return
        with self._lock:
            if ok:
                self._transport = transport
                self._result = ('live', '', '')
            else:
                try:
                    code = str((transport.snapshot() or {}).get('reasonCode') or '')
                except Exception:
                    code = ''
                self._result = ('error', REASONS.get(code, TEXT['failed']), code)

    @Slot(str, result=bool)
    def stop(self, message=''):
        return self._stop(message, 'info')

    def _stop(self, message='', level='info'):
        transport, self._transport = self._transport, None
        with self._lock:
            self._result = None
        was_live = self._streaming
        self._starting = False
        self._streaming = False
        self._live_seconds = 0
        self._timer.stop()
        if transport is not None:
            try:
                transport.stop()
            except Exception:
                pass
        self._set_status(message or TEXT['stopped'], level)
        if was_live:
            self.streamingChanged.emit()
        return True

    @Slot()
    def shutdown(self):
        self.stop()

    # --- what QML sees once a second ------------------------------------------------------
    def _tick(self):
        with self._lock:
            result, self._result = self._result, None
        if result is not None:
            self._starting = False
            if result[0] == 'live':
                self._streaming = True
                self._timer.start()
                self._set_status(TEXT['live'], 'ok')
                self.streamingChanged.emit()
            else:
                self._set_status(result[1], 'error')
            return
        transport = self._transport
        if transport is None:
            return
        try:
            snapshot = transport.snapshot()
        except Exception:
            self.stop(TEXT['failed'])
            return
        state = str(snapshot.get('state') or '')
        self._live_seconds = int(snapshot.get('liveSeconds') or 0)
        if state == 'error':
            code = str(snapshot.get('reasonCode') or '')
            self._stop(REASONS.get(code, TEXT['failed']), 'error')
        elif state in ('stopped', 'idle'):
            self._stop(TEXT['stopped'], 'info')
        else:
            self.changed.emit()

    def _set_status(self, text, level):
        self._status = text
        self._status_level = level
        self.changed.emit()
