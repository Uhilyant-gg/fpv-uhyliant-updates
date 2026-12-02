"""Broadcasting the station's video to any server the pilot names.

What goes on air is the pilot's choice:

- `clean`  - the camera's picture only;
- `osd`    - the main stream with the station OSD;
- `screen` - everything as on the flight screen: the main stream, the OSD and every extra video
             window over it.

The station never opens a second connection to the camera for this, so a broadcast adds no
traffic on the drone link. The picture comes from what the station already receives:

- the clean picture from the main player's frames;
- the OSD and full-screen pictures from the flight screen composition.

Everything is encoded, even the clean picture: that is what lets the broadcast go on when the drone
signal is lost (owner decision). Viewers then see a "no signal from the drone" card with the time
since the loss, and the picture comes back by itself when the video returns.

Encoding and publishing go through the bundled ffmpeg (`broadcast_encoder.py`) to RTSP, RTSPS,
RTMP, RTMPS or SRT. The address is a secret (`broadcast_destination.py`). After the pilot starts a
broadcast it keeps going on its own until the pilot stops it: a dropped server is retried every
5 seconds, lost video never stops it, the bitrate goes down when the internet cannot keep up and
back up when it can (`broadcast_bitrate.py`), and Windows is kept from sleeping (`keep_awake.py`).

The station reports only what it observes: connecting, live with the elapsed time, waiting,
retrying, or one plain reason. Nothing here proves that viewers see the broadcast.
"""

from __future__ import annotations

import threading
import time

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot
from PySide6.QtMultimedia import QVideoSink

import app_paths
import broadcast_destination
from broadcast_bitrate import BitrateGovernor, mbit_text
from broadcast_encoder import QUALITY_BITRATES
from keep_awake import KeepAwake
from simulation import NOT_SIMULATED, Simulated

PREFIX = 'video-broadcast/'
OPTIONS = {
    'content': ('clean', 'osd', 'screen'),
    'size': ('screen', '1080', '720', '480'),
    'fps': ('60', '30', '25'),
    'quality': ('high', 'normal', 'low'),
}
DEFAULTS = {'content': 'clean', 'size': '720', 'fps': '30', 'quality': 'normal'}
HEIGHTS = {'screen': 1080, '1080': 1080, '720': 720, '480': 480}
RETRY_SECONDS = 5  # owner decision: retry every 5 s for as long as LIVE is on
# A failure that waiting cannot fix: the pilot has to change something first.
FATAL = {'destination-invalid', 'encoder-missing', 'destination-unsupported'}

TEXT = {
    'no-destination': 'Не задано адресу трансляції. Вкажіть її в «Налаштування станції» → «Трансляція».',
    'no-encoder': 'Для трансляції потрібен кодувальник із комплекту станції. Перевстановіть станцію.',
    'connecting': 'Підключаюся до сервера трансляції…',
    'video-lost': 'Сигнал з дрона втрачено: глядачі бачать заставку «Немає сигналу». Трансляція триває.',
    'live': 'Трансляція йде.',
    'stopped': 'Трансляцію зупинено.',
    'failed': 'Не вдалося почати трансляцію. Перевірте адресу сервера й що він приймає публікацію.',
    'retry': '{reason} Повторю через {seconds} с (спроба {attempt}).',
    'slower': 'Інтернет або комп’ютер не встигає: бітрейт знижено до {rate}.',
    'faster': 'Канал знову тягне: бітрейт піднято до {rate}.',
    'saved': 'Адресу збережено в захищеному сховищі Windows.',
    'saved-session': 'Адресу прийнято лише до перезапуску станції: захищене сховище Windows недоступне.',
    'cleared': 'Адресу видалено.',
    'clear-failed': 'Не вдалося видалити адресу зі сховища Windows. Спробуйте ще раз.',
    'locked': 'Адресу можна змінити, коли трансляцію зупинено.',
}

REASONS = {
    'destination-unreachable': 'Сервер трансляції не відповідає. Перевірте адресу й інтернет.',
    'destination-refused': 'Сервер трансляції відмовив у публікації.',
    'destination-login': 'Сервер не прийняв логін, пароль або ключ трансляції. Перевірте їх в адресі.',
    'destination-path': 'На сервері немає такого шляху або ключа трансляції. Перевірте адресу.',
    'destination-busy': 'На цю адресу вже хтось транслює. Зупиніть іншу трансляцію або змініть адресу.',
    'destination-tls': 'Не вдалося встановити захищене з’єднання з сервером (rtmps/rtsps).',
    'destination-timeout': 'Сервер трансляції не відповів вчасно.',
    'destination-invalid': 'Адреса трансляції неправильна. Перевірте її в налаштуваннях.',
    'destination-failed': 'Сервер трансляції закрив з’єднання.',
    'destination-unsupported': 'Ця збірка станції не вміє передавати на таку адресу. Оновіть станцію.',
    'encoder-missing': 'Не вдалося запустити кодувальник відео. Перевстановіть станцію.',
}

PLACEHOLDER_TITLE = 'НЕМАЄ СИГНАЛУ З ДРОНА'
PLACEHOLDER_NOTE = 'Трансляція продовжиться автоматично'

CONTENT_LABELS = {
    'clean': 'чисте відео камери',
    'osd': 'відео з OSD',
    'screen': 'усе як на екрані',
}


def _duration(seconds: int) -> str:
    seconds = max(0, int(seconds))
    hours, rest = divmod(seconds, 3600)
    if hours:
        return f'{hours}:{rest // 60:02d}:{rest % 60:02d}'
    return f'{rest // 60:02d}:{rest % 60:02d}'


def placeholder_image(width, height, seconds=None):
    """The card viewers see while there is no video from the drone."""
    from PySide6.QtCore import QRect, Qt
    from PySide6.QtGui import QColor, QFont, QGuiApplication, QImage, QPainter

    image = QImage(int(width), int(height), QImage.Format.Format_RGBA8888)
    image.fill(QColor('#10141b'))
    if QGuiApplication.instance() is None:
        return image  # text needs fonts, which only a GUI application has
    painter = QPainter(image)
    font = QFont()
    font.setBold(True)
    font.setPixelSize(max(16, height // 12))
    painter.setFont(font)
    painter.setPen(QColor('#ffcf70'))
    painter.drawText(QRect(0, 0, width, int(height * 0.55)), Qt.AlignHCenter | Qt.AlignBottom, PLACEHOLDER_TITLE)
    font.setBold(False)
    font.setPixelSize(max(12, height // 24))
    painter.setFont(font)
    painter.setPen(QColor('#c9d1dc'))
    note = PLACEHOLDER_NOTE + (f' · {_duration(seconds)}' if seconds is not None else '')
    painter.drawText(QRect(0, int(height * 0.6), width, height // 6), Qt.AlignHCenter | Qt.AlignTop, note)
    painter.end()
    return image


def migrate_options(read):
    """Options from older versions: `custom` with OSD/window switches, a `source` frame rate."""
    content = str(read('content') or '')
    if content == 'custom':
        if str(read('overlays') or '') == '1':
            return {'content': 'screen'}
        return {'content': 'osd' if str(read('osd') or '') == '1' else 'clean'}
    return {}


class BroadcastRuntime(Simulated, QObject):
    changed = Signal()
    streamingChanged = Signal()

    def __init__(
        self,
        settings=None,
        vault=None,
        encoder_factory=None,
        placeholder=placeholder_image,
        encoder_available=None,
        clock=time.monotonic,
        keep_awake=None,
        parent=None,
    ):
        super().__init__(parent)
        self._settings = settings or app_paths.settings()
        self._destination = broadcast_destination.DestinationStore(self._settings, vault)
        self._encoder_factory = encoder_factory or self._default_encoder
        self._placeholder = placeholder
        self._lost_since = None
        self._keep_awake = keep_awake if keep_awake is not None else KeepAwake()
        self._governor = None
        self._encoder_available = encoder_available
        self._clock = clock
        self._video_available = False
        self._wanted = False  # the pilot pressed LIVE and has not stopped it
        self._starting = False
        self._streaming = False
        self._mode = ''  # 'clean' or 'composed' while a transport runs
        self._transport = None
        self._result = None
        self._generation = 0  # each launch and halt starts a new one; stale attempts close themselves
        self._lock = threading.Lock()
        self._attempt = 0
        self._retry_at = None
        self._live_seconds = 0
        self._status = ''
        self._status_level = ''
        self._sink = None
        self._last_sink_frame = 0.0
        for key, value in migrate_options(lambda k: self._settings.value(PREFIX + k, '')).items():
            self._settings.setValue(PREFIX + key, value)
        self._timer = QTimer(self)
        self._timer.setInterval(1000)
        self._timer.timeout.connect(self._tick)

    # --- transports --------------------------------------------------------------------
    @staticmethod
    def _default_encoder(destination, options):
        import broadcast_encoder

        return broadcast_encoder.BroadcastEncoder(
            destination,
            quality=str(options.get('quality', 'normal')),
            target_height=HEIGHTS.get(str(options.get('size')), 720),
            fps=int(options.get('fps', 30)),
            bitrate=options.get('bitrate'),
        )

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
        if key not in OPTIONS or str(value) not in OPTIONS[key] or self._wanted:
            return False
        self._settings.setValue(PREFIX + key, str(value))
        self.changed.emit()
        return True

    @Property(bool, notify=changed)
    def destinationSet(self):
        if (v := self.simulated('destinationSet')) is not NOT_SIMULATED:
            return v
        return bool(self._destination.load())

    @Property(str, notify=changed)
    def destinationMasked(self):
        """The address with its login, password and stream key hidden: safe to show."""
        if (v := self.simulated('destinationMasked')) is not NOT_SIMULATED:
            return v
        return self._destination.masked()

    @Property(bool, notify=changed)
    def destinationPersistent(self):
        return self._destination.persistent

    @Property(str, notify=changed)
    def protocol(self):
        if (v := self.simulated('protocol')) is not NOT_SIMULATED:
            return v
        return broadcast_destination.scheme_of(self._destination.load())

    @Slot(str, result=str)
    def checkDestination(self, url):
        """'' for a usable address, else what is wrong with it, in plain words."""
        return broadcast_destination.problem_text(broadcast_destination.problem(url))

    @Slot(str, result=bool)
    def saveDestination(self, url):
        if self._wanted:
            self._set_status(TEXT['locked'], 'error')
            return False
        url = str(url or '').strip()
        code = broadcast_destination.problem(url)
        if code:
            self._set_status(broadcast_destination.problem_text(code), 'error')
            return False
        kept = self._destination.save(url)
        self._set_status(TEXT['saved'] if kept else TEXT['saved-session'], 'ok' if kept else 'info')
        return True

    @Slot(result=bool)
    def clearDestination(self):
        if self._wanted:
            self._set_status(TEXT['locked'], 'error')
            return False
        if not self._destination.clear():
            self._set_status(TEXT['clear-failed'], 'error')
            return False
        self._set_status(TEXT['cleared'], 'info')
        return True

    @Property(bool, notify=changed)
    def composed(self):
        return self.options['content'] != 'clean'

    @Property(bool, notify=changed)
    def needsFrames(self):
        """The flight screen should compose pictures for the broadcast right now."""
        if (v := self.simulated('needsFrames')) is not NOT_SIMULATED:
            return v
        return self._mode == 'composed' and self._transport is not None and self._video_available

    @Property(bool, notify=changed)
    def withOsd(self):
        return self.options['content'] in ('osd', 'screen')

    @Property(bool, notify=changed)
    def withWindows(self):
        return self.options['content'] == 'screen'

    @Property(int, notify=changed)
    def composeFps(self):
        return int(self.options['fps'])

    @Property(str, notify=changed)
    def contentLabel(self):
        if (v := self.simulated('contentLabel')) is not NOT_SIMULATED:
            return v
        return CONTENT_LABELS[self.options['content']]

    @Property(bool, notify=changed)
    def encoderAvailable(self):
        if self._encoder_available is not None:
            return bool(self._encoder_available)
        import broadcast_encoder

        return broadcast_encoder.find_ffmpeg() != ''

    # --- state ---------------------------------------------------------------------------
    @Property(bool, notify=changed)
    def active(self):
        """The pilot started a broadcast and has not stopped it (it may be waiting or retrying)."""
        if (v := self.simulated('active')) is not NOT_SIMULATED:
            return v
        return self._wanted

    @Property(bool, notify=changed)
    def streaming(self):
        """On air right now."""
        if (v := self.simulated('streaming')) is not NOT_SIMULATED:
            return v
        return self._streaming

    @Property(bool, notify=changed)
    def canStart(self):
        if (v := self.simulated('canStart')) is not NOT_SIMULATED:
            return v
        return not self._wanted and self.destinationSet

    @Property(str, notify=changed)
    def status(self):
        if (v := self.simulated('status')) is not NOT_SIMULATED:
            return v
        return self._status

    @Property(str, notify=changed)
    def statusLevel(self):
        if (v := self.simulated('statusLevel')) is not NOT_SIMULATED:
            return v
        return self._status_level

    @Property(int, notify=changed)
    def liveSeconds(self):
        return self._live_seconds

    @Property(str, notify=changed)
    def elapsedText(self):
        if (v := self.simulated('elapsedText')) is not NOT_SIMULATED:
            return v
        return _duration(self._live_seconds)

    @Slot(bool)
    def setVideoAvailable(self, available):
        """Lost video never stops a broadcast: viewers see the no-signal card until it returns."""
        available = bool(available)
        if available == self._video_available:
            return
        self._video_available = available
        self._lost_since = None if available else self._clock()
        if self._wanted:
            if not available:
                self._set_status(TEXT['video-lost'], 'info')
                self._push_placeholder()
            elif self._streaming:
                self._set_status(TEXT['live'], 'ok')
        self.changed.emit()

    @Slot(str)
    def setSourceUrl(self, url):
        """Kept for older wiring: the broadcast never opens its own connection to the camera."""

    @Slot()
    def refreshSettings(self):
        self.changed.emit()

    # --- pictures ------------------------------------------------------------------------
    @Slot('QVariant')
    def pushImage(self, image):
        """A composed flight-screen picture (OSD, and the windows if chosen)."""
        if self._mode != 'composed' or not self._video_available:
            return False
        return self._push(image)

    @Slot(QVideoSink)
    def setVideoSink(self, sink):
        """The main player's frames: the clean camera picture, no second camera connection."""
        if sink is self._sink:
            return
        if self._sink is not None:
            try:
                self._sink.videoFrameChanged.disconnect(self._sink_frame)
            except (RuntimeError, TypeError):
                pass
        self._sink = sink
        if sink is not None:
            sink.videoFrameChanged.connect(self._sink_frame)

    def _sink_frame(self, frame):
        if self._mode != 'clean' or self._transport is None or not self._video_available:
            return
        now = self._clock()
        # Convert at most as often as the broadcast frame rate: the rest would be thrown away.
        if now - self._last_sink_frame < 0.9 / max(1, self.composeFps):
            return
        self._last_sink_frame = now
        try:
            image = frame.toImage()
        except Exception:
            return
        self._push(image)

    def _push_placeholder(self):
        transport = self._transport
        if transport is None or self._placeholder is None:
            return False
        width, height = getattr(transport, 'size', (0, 0)) or (0, 0)
        if width < 2 or height < 2:
            height = HEIGHTS.get(self.options['size'], 720)
            width = round(height * 16 / 9)
            width -= width % 2
        seconds = int(self._clock() - self._lost_since) if self._lost_since is not None else None
        try:
            image = self._placeholder(width, height, seconds)
        except Exception:
            return False
        return self._push(image)

    def _push(self, image):
        transport = self._transport
        if transport is None:
            return False
        push = getattr(transport, 'push_image', None)
        if push is None:
            return False
        try:
            return bool(push(image))
        except Exception:
            return False

    # --- start and stop ------------------------------------------------------------------
    @staticmethod
    def _choose_mode(options):
        return 'clean' if options['content'] == 'clean' else 'composed'

    @Slot()
    def toggle(self):
        if self._wanted:
            self.stop()
        else:
            self.start()

    @Slot(result=bool)
    def start(self):
        if self._wanted:
            return True
        if not self.destinationSet:
            self._set_status(TEXT['no-destination'], 'error')
            return False
        self._wanted = True
        self._attempt = 0
        self._retry_at = None
        options = self.options
        self._governor = BitrateGovernor(QUALITY_BITRATES[options['quality']], int(options['fps']))
        self._keep_awake.set(True)  # no sleep and no power-saving network while on air
        self._timer.start()
        self.streamingChanged.emit()
        self._launch()  # with no video yet, viewers see the no-signal card until it comes
        return True

    def _launch(self):
        if not self._wanted or self._transport is not None or self._starting:
            return
        url = self._destination.load()
        if not url:
            self._give_up(TEXT['no-destination'])
            return
        options = self.options
        mode = self._choose_mode(options)
        if not self.encoderAvailable:
            self._give_up(TEXT['no-encoder'])
            return
        options = dict(options)
        if self._governor is not None:
            options['bitrate'] = self._governor.current
        factory = lambda: self._encoder_factory(url, options)  # noqa: E731
        self._mode = mode
        self._starting = True
        with self._lock:
            self._result = None
            self._generation += 1
            generation = self._generation
        self._set_status(TEXT['connecting'], 'info')
        threading.Thread(target=self._open, args=(factory, generation), daemon=True).start()

    def _open(self, factory, generation=None):
        """Runs in a worker thread: only reports its result, the timer applies it.

        If the attempt was cancelled meanwhile (stop, a restart), its transport is closed here and
        its result is dropped, so it can never be mistaken for a newer attempt."""
        transport = None
        try:
            transport = factory()
            ok = bool(transport.start())
        except ValueError:
            result = ('error', 'destination-invalid', None)
        except Exception as exc:
            result = ('error', str(getattr(exc, 'code', '') or ''), None)
        else:
            if ok:
                result = ('open', '', transport)
            else:
                try:
                    code = str((transport.snapshot() or {}).get('reasonCode') or '')
                except Exception:
                    code = ''
                result = ('error', code, None)
        with self._lock:
            current = generation is None or generation == self._generation
            if current:
                self._result = result
        if not current and transport is not None:
            try:
                transport.stop()
            except Exception:
                pass

    @Slot(result=bool)
    def stop(self):
        was = self._wanted
        self._wanted = False
        self._retry_at = None
        self._keep_awake.set(False)
        self._halt_transport()
        self._timer.stop()
        self._set_status(TEXT['stopped'], 'info')
        if was:
            self.streamingChanged.emit()
        return True

    def _halt_transport(self):
        transport, self._transport = self._transport, None
        with self._lock:
            pending, self._result = self._result, None
            self._generation += 1  # an attempt still opening is now stale and closes itself
        if pending is not None and pending[2] is not None:
            try:
                pending[2].stop()
            except Exception:
                pass
        self._starting = False
        self._mode = ''
        self._live_seconds = 0
        was_live, self._streaming = self._streaming, False
        if transport is not None:
            try:
                transport.stop()
            except Exception:
                pass
        if was_live:
            self.streamingChanged.emit()
        self.changed.emit()

    def _give_up(self, text):
        self._wanted = False
        self._retry_at = None
        self._keep_awake.set(False)
        self._halt_transport()
        self._timer.stop()
        self._set_status(text, 'error')
        self.streamingChanged.emit()

    def _failed(self, code):
        """A transport failed: give up on what waiting cannot fix, retry the rest."""
        self._halt_transport()
        if not self._wanted:
            return
        if code in FATAL:
            self._give_up(REASONS.get(code, TEXT['failed']))
            return
        pause = RETRY_SECONDS
        self._attempt += 1
        self._retry_at = self._clock() + pause
        reason = REASONS.get(code, TEXT['failed'])
        self._set_status(TEXT['retry'].format(reason=reason, seconds=pause, attempt=self._attempt), 'error')

    @Slot()
    def shutdown(self):
        self.stop()

    # --- once a second -------------------------------------------------------------------
    def _tick(self):
        if not self._wanted:
            return
        with self._lock:
            result, self._result = self._result, None
        if result is not None and self._starting:
            self._starting = False
            if result[0] == 'open':
                self._transport = result[2]
                if self._governor is not None:
                    self._governor.restarted(self._clock())
                if not self._video_available:
                    self._push_placeholder()  # the encoder starts with the first picture
                self.changed.emit()
            else:
                self._mode = ''
                self._failed(result[1])
                return
        if self._transport is None:
            if not self._starting and self._retry_at is not None and self._clock() >= self._retry_at:
                self._retry_at = None
                self._launch()
            return
        try:
            snapshot = self._transport.snapshot() or {}
        except Exception:
            self._failed('')
            return
        state = str(snapshot.get('state') or '')
        if state == 'error':
            self._failed(str(snapshot.get('reasonCode') or ''))
            return
        if state in ('stopped', 'idle'):
            self._failed('destination-failed')
            return
        self._live_seconds = int(snapshot.get('liveSeconds') or 0)
        if not self._video_available:
            self._push_placeholder()  # once a second: the time since the loss moves on
        if state == 'live' and self._adapt_bitrate(snapshot):
            return
        if state == 'live':
            if not self._streaming:
                self._streaming = True
                self._attempt = 0
                self.streamingChanged.emit()
            wanted = TEXT['live'] if self._video_available else TEXT['video-lost']
            if self._status != wanted:
                self._set_status(wanted, 'ok' if self._video_available else 'info')
                return
        self.changed.emit()

    def _adapt_bitrate(self, snapshot):
        """Restart at a lower (or again higher) bitrate when the uplink says so."""
        if self._governor is None:
            return False
        action = self._governor.observe(int(snapshot.get('packets') or 0), self._clock())
        if action is None:
            return False
        self._halt_transport()
        self._launch()
        text = TEXT['slower'] if action == 'down' else TEXT['faster']
        self._set_status(text.format(rate=mbit_text(self._governor.current)), 'info')
        return True

    @Property(str, notify=changed)
    def bitrateText(self):
        """The bitrate on air now; lower than chosen while the uplink is slow."""
        if (v := self.simulated('bitrateText')) is not NOT_SIMULATED:
            return v
        if self._governor is not None and self._wanted:
            return mbit_text(self._governor.current)
        return mbit_text(QUALITY_BITRATES[self.options['quality']])

    def _set_status(self, text, level):
        self._status = text
        self._status_level = level
        self.changed.emit()
