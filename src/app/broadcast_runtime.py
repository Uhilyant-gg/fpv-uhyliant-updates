"""Broadcasting the camera's video to the pilot's own server.

Two ways, chosen by what the pilot wants on air:

- clean camera video: the station republishes the camera's RTSP packets without decoding or
  re-encoding (`rtsp_publish.py`), so the picture is exactly the camera's and the CPU stays low;
- the composed flight picture (station OSD and extra windows): the flight screen hands pictures to
  an ffmpeg process that ships with the station (`broadcast_encoder.py`) and publishes them.

The settings mirror the recording tab, so choosing what to broadcast feels the same as choosing
what to record. The station reports only what it observes: connecting, live with the elapsed time,
stopped, or one plain reason. Nothing here proves a real broadcast.
"""

from __future__ import annotations

import threading

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot

import app_paths

PREFIX = 'video-broadcast/'
OPTIONS = {
    'content': ('clean', 'screen', 'custom'),
    'size': ('screen', '1080', '720', '480'),
    'fps': ('source', '60', '30'),
    'quality': ('high', 'normal', 'low'),
    'osd': ('0', '1'),
    'overlays': ('0', '1'),
}
DEFAULTS = {'content': 'clean', 'size': '720', 'fps': 'source', 'quality': 'normal', 'osd': '1', 'overlays': '1'}
FPS_VALUES = {'source': 30, '60': 60, '30': 30}
HEIGHTS = {'screen': 1080, '1080': 1080, '720': 720, '480': 480}

TEXT = {
    'no-video': 'Немає відео для трансляції. Спочатку підключіть камеру.',
    'no-destination': 'Не задано адресу трансляції. Вкажіть її в «Налаштування станції» → «Трансляція відео».',
    'no-source': 'Станція не має відео камери для трансляції в цьому режимі. Підключіть камеру.',
    'no-codec': 'Станція ще не знає формату відео камери. Зачекайте, поки вона зчитає камеру, або виберіть «як на екрані».',
    'clean-rtsp': 'Чисте відео передається лише на RTSP-сервер. Для SRT або RTMP виберіть «як на екрані».',
    'no-encoder': 'Для трансляції «як на екрані» потрібен кодувальник у комплекті станції. Перевстановіть повну версію.',
    'connecting': 'Підключаюся до сервера трансляції…',
    'waiting': 'Чекаю перший кадр для трансляції…',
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
    'destination-invalid': 'Адреса трансляції неправильна. Перевірте її у налаштуваннях.',
    'destination-failed': 'Сервер трансляції закрив з’єднання. Перевірте його журнал.',
    'destination-unsupported': 'Цей сервер не приймає такий спосіб передачі. Перевірте адресу.',
    'encoder-missing': 'Станція не має кодувальника H.264: у цій версії Windows немає Media Foundation, або не встановлено повну версію станції. Транслюйте чисте відео камери.',
    'unsupported-codec': 'Формат відео камери не підтримується для трансляції.',
}


def _duration(seconds: int) -> str:
    seconds = max(0, int(seconds))
    return f'{seconds // 60:02d}:{seconds % 60:02d}'


class BroadcastRuntime(QObject):
    changed = Signal()
    streamingChanged = Signal()

    def __init__(
        self,
        settings=None,
        passthrough_factory=None,
        composed_factory=None,
        tap_factory=None,
        encoder_available=None,
        parent=None,
    ):
        super().__init__(parent)
        self._settings = settings or app_paths.settings()
        self._passthrough_factory = passthrough_factory or self._default_passthrough
        self._composed_factory = composed_factory or self._default_composed
        self._tap_factory = tap_factory or self._default_tap
        self._encoder_available = encoder_available
        self._push_codec = ''
        self._video_available = False
        self._source_url = ''
        self._streaming = False
        self._starting = False
        self._status = ''
        self._status_level = ''
        self._transport = None
        self._composed = False
        self._result = None
        self._lock = threading.Lock()
        self._live_seconds = 0
        self._timer = QTimer(self)
        self._timer.setInterval(1000)
        self._timer.timeout.connect(self._tick)

    # --- transports --------------------------------------------------------------------
    @staticmethod
    def _default_passthrough(source_url, destination_url):
        import rtsp_publish

        return rtsp_publish.BroadcastTransport(source_url, destination_url)

    @staticmethod
    def _default_composed(destination, options):
        import broadcast_encoder

        fps = FPS_VALUES.get(str(options.get('fps')), 30)
        height = HEIGHTS.get(str(options.get('size')), 720)
        return broadcast_encoder.BroadcastEncoder(
            destination,
            quality=str(options.get('quality', 'normal')),
            target_height=height,
            fps=fps,
        )

    @staticmethod
    def _default_tap(destination, codec):
        import rtp_broadcast

        return rtp_broadcast.RtpTapTransport(destination, codec=codec)

    # --- settings ------------------------------------------------------------------------
    def _value(self, key, default=''):
        return str(self._settings.value(PREFIX + key, default) or '').strip()

    @Property('QVariantMap', notify=changed)
    def options(self):
        out = {}
        for key, allowed in OPTIONS.items():
            value = self._value(key, DEFAULTS[key])
            out[key] = value if value in allowed else DEFAULTS[key]
        return out

    @Slot(str, str, result=bool)
    def setOption(self, key, value):
        if key not in OPTIONS or str(value) not in OPTIONS[key] or self._streaming:
            return False
        self._settings.setValue(PREFIX + key, str(value))
        self.changed.emit()
        return True

    @Property(str, notify=changed)
    def destination(self):
        return self._value('destination')

    @Property(str, notify=changed)
    def protocol(self):
        url = self.destination.lower()
        for scheme in ('rtsps://', 'rtsp://', 'srt://', 'rtmps://', 'rtmp://'):
            if url.startswith(scheme):
                return scheme.split('://')[0]
        return ''

    @Property(bool, notify=changed)
    def composed(self):
        return self.options['content'] != 'clean'

    @Property(bool, notify=changed)
    def needsFrames(self):
        return (self._starting or self._streaming) and self._composed

    @Property(int, notify=changed)
    def composeFps(self):
        return FPS_VALUES.get(self.options['fps'], 30)

    @Property(bool, notify=changed)
    def encoderAvailable(self):
        if self._encoder_available is not None:
            return bool(self._encoder_available)
        import broadcast_encoder

        return broadcast_encoder.find_ffmpeg() != ''

    # --- state ---------------------------------------------------------------------------
    @Property(bool, notify=changed)
    def streaming(self):
        return self._streaming

    @Property(bool, notify=changed)
    def canStart(self):
        if self._streaming or self._starting or not self._video_available:
            return False
        if not self.destination:
            return False
        options = self.options
        if options['content'] == 'clean':
            return bool(self._source_url or self._push_codec) and self.destination.lower().startswith(
                ('rtsp://', 'rtsps://')
            )
        return self.encoderAvailable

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

    @Slot(str)
    def setPushSource(self, codec):
        """The codec of video the camera pushes to this PC ('' when the video is pulled by RTSP)."""
        codec = str(codec or '').strip().lower()
        if codec == self._push_codec:
            return
        self._push_codec = codec
        self.changed.emit()

    @Slot(bytes)
    def pushPacket(self, packet):
        """One RTP packet tapped from the station's relay, for a clean broadcast of pushed video."""
        transport = self._transport
        if transport is None or self._composed:
            return False
        send = getattr(transport, 'send', None)
        if send is None:
            return False
        try:
            return bool(send(packet))
        except Exception:
            return False

    @Slot()
    def refreshSettings(self):
        self.changed.emit()

    # --- the composed picture from the flight screen -------------------------------------
    @Slot('QVariant')
    def pushImage(self, image):
        transport = self._transport
        if transport is None or not self._composed:
            return False
        push = getattr(transport, 'push_image', None)
        if push is None:
            return False
        try:
            return bool(push(image))
        except Exception:
            return False

    # --- start and stop ------------------------------------------------------------------
    def _fail(self, text, level='error'):
        self._starting = False
        self._composed = False
        self._timer.stop()
        self._set_status(text, level)
        return False

    @Slot(result=bool)
    def start(self):
        if self._streaming or self._starting:
            return True
        if not self._video_available:
            return self._fail(TEXT['no-video'])
        if not self.destination:
            return self._fail(TEXT['no-destination'])
        options = self.options
        composed = options['content'] != 'clean'
        if composed:
            factory = lambda: self._composed_factory(self.destination, options)  # noqa: E731
            if not self.encoderAvailable:
                return self._fail(TEXT['no-encoder'])
        else:
            if not self.destination.lower().startswith(('rtsp://', 'rtsps://')):
                return self._fail(TEXT['clean-rtsp'])
            if self._source_url:
                factory = lambda: self._passthrough_factory(self._source_url, self.destination)  # noqa: E731
            elif self._push_codec:
                factory = lambda: self._tap_factory(self.destination, self._push_codec)  # noqa: E731
            else:
                return self._fail(TEXT['no-codec'])
        self._composed = composed
        self._starting = True
        self._result = None
        self._timer.start()
        self._set_status(TEXT['connecting'], 'info')
        threading.Thread(target=self._open, args=(factory,), daemon=True).start()
        return True

    def _open(self, factory):
        """Runs in a worker thread: only reports its result, the timer applies it."""
        try:
            transport = factory()
            ok = bool(transport.start())
        except ValueError:
            with self._lock:
                self._result = ('error', REASONS['destination-invalid'], 'destination-invalid')
            return
        except Exception as exc:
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
        self._composed = False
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

    # --- once a second -------------------------------------------------------------------
    def _tick(self):
        with self._lock:
            result, self._result = self._result, None
        if result is not None:
            self._starting = False
            if result[0] == 'live':
                self._streaming = True
                self._timer.start()
                self._set_status(TEXT['waiting'] if self._composed else TEXT['live'], 'ok')
                self.streamingChanged.emit()
            else:
                self._composed = False
                self._set_status(result[1], 'error')
            return
        transport = self._transport
        if transport is None:
            return
        try:
            snapshot = transport.snapshot()
        except Exception:
            self._stop(TEXT['failed'], 'error')
            return
        state = str(snapshot.get('state') or '')
        self._live_seconds = int(snapshot.get('liveSeconds') or 0)
        if state == 'error':
            code = str(snapshot.get('reasonCode') or '')
            self._stop(REASONS.get(code, TEXT['failed']), 'error')
        elif state in ('stopped', 'idle'):
            self._stop(TEXT['stopped'], 'info')
        elif state == 'live' and self._status == TEXT['waiting']:
            self._set_status(TEXT['live'], 'ok')
        else:
            self.changed.emit()

    def _set_status(self, text, level):
        self._status = text
        self._status_level = level
        self.changed.emit()
