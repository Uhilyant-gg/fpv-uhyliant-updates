import socket, threading, time

from connection_profiles import url_host
from datetime import datetime, timezone
from PySide6.QtCore import QObject, Property, Signal, Slot


def _start_thread(work):
    threading.Thread(target=work, name='video-endpoint-check', daemon=True).start()


class VideoRuntime(QObject):
    changed = Signal()
    notice = Signal(str)
    # The camera's video port did not answer the background check after prepare().
    endpointFailed = Signal()
    # (token, reachable, ms) from the worker thread; delivered on the GUI thread (queued).
    _endpointChecked = Signal(int, bool, int)

    def __init__(self, devices):
        super().__init__()
        self.devices = devices
        self._state = 'stopped'
        self._error = ''
        self._stream_id = ''
        self._url = ''
        self._host = ''
        self._port = 0
        self._attempts = 0
        self._last_event = ''
        self._stream = {}
        self._profile = {}
        self._device = {}
        self._check_ms = None
        # Optional: picks the address by the connection type the pilot selected.
        self.host_resolver = None
        # Optional: URL of video the camera pushes to this PC ("Static IP"), else "".
        self.push_resolver = None
        self._push = False
        # The TCP check of the camera's port never runs on the GUI thread (it waited up to
        # 1.5 s and froze the screen during outages). Tests swap this for a direct call.
        self._run_probe = _start_thread
        self._probe_token = 0
        self._endpointChecked.connect(self._endpoint_checked)

    @Property(str, notify=changed)
    def state(self):
        return self._state

    @Property(str, notify=changed)
    def error(self):
        return self._error

    @Property(str, notify=changed)
    def streamId(self):
        return self._stream_id

    @Property(str, notify=changed)
    def url(self):
        return self._url

    @Property(bool, notify=changed)
    def running(self):
        return self._state in ('ready', 'playing')

    @Property(int, notify=changed)
    def attempts(self):
        return self._attempts

    @Property(str, notify=changed)
    def lastEvent(self):
        return self._last_event

    @Property('QVariantMap', notify=changed)
    def diagnostics(self):
        p = self._profile if self._stream_id else {}
        s = self._stream if self._stream_id else {}
        return {
            'state': self._state,
            'error': self._error or None,
            'streamId': self._stream_id or None,
            'streamName': s.get('name'),
            'kind': s.get('kind'),
            'protocol': s.get('protocol'),
            'host': self._host or None,
            'port': self._port or None,
            'path': s.get('path'),
            'codec': p.get('codec'),
            'width': p.get('width'),
            'height': p.get('height'),
            'fps': p.get('fps'),
            'latencyMode': p.get('latency_mode'),
            'endpointCheckMs': self._check_ms,
            'attempts': self._attempts,
            'lastEvent': self._last_event or None,
        }

    def _set(self, state, error=''):
        self._state = state
        self._error = error
        self._last_event = datetime.now(timezone.utc).isoformat()
        self.changed.emit()

    def _clear_selection(self):
        self._probe_token += 1
        self._push = False
        self._stream_id = ''
        self._url = ''
        self._host = ''
        self._port = 0
        self._attempts = 0
        self._stream = {}
        self._profile = {}
        self._device = {}
        self._check_ms = None

    def _canonical_stream(self, stream):
        value = dict(stream)
        path = str(value.get('path', '')).strip()
        value['path'] = path if not path or path.startswith('/') else '/' + path
        return value

    def _current_source(self, stream_id):
        stream = next((s for s in self.devices.activeStreams if s.get('id') == stream_id and s.get('enabled')), None)
        if not stream:
            return None, None, None
        device = next((d for d in self.devices.items if d.get('id') == stream.get('device_id')), None)
        if not device:
            return stream, None, None
        profile = (
            next((p for p in self.devices.videoProfiles if p.get('id') == stream.get('video_profile_id')), None)
            if stream.get('video_profile_id')
            else {}
        )
        return stream, device, profile

    def _source_unchanged(self):
        if not self._stream_id:
            return False
        stream, device, profile = self._current_source(self._stream_id)
        return (
            stream is not None
            and device is not None
            and profile is not None
            and self._canonical_stream(stream) == self._stream
            and dict(device) == self._device
            and dict(profile) == self._profile
        )

    # What changes when the station finds the camera at a new address (★3, camera_follow): not a new source.
    _FOLLOWED = ('host', 'lastObservedAt', 'lastSeenAddress')

    def _follow_new_host(self):
        """The same camera at a new address (its DHCP lease changed): the video goes on there, not «оберіть ще раз»."""
        if not self._stream_id:
            return False
        stream, device, profile = self._current_source(self._stream_id)
        if stream is None or device is None or profile is None:
            return False
        if self._canonical_stream(stream) != self._stream or dict(profile) != self._profile:
            return False
        if self._push:
            # Pushed video (every Uhiles camera): it comes through the station's own relay on the push port, whatever
            # the camera's record says (owner's drone 2026-12-10: the record changed while the camera restarted,
            # the source was dropped and the player was never opened again: black for minutes with the video there).
            if device.get('id') != self._device.get('id'):
                return False
            self._device = dict(device)
            return True
        same = lambda d: {k: v for k, v in dict(d).items() if k not in self._FOLLOWED}  # noqa: E731
        if same(device) != same(self._device):
            return False
        host = str(self.host_resolver(device) if self.host_resolver else device.get('host', '')).strip()
        if not host:
            return False
        self._device = dict(device)
        if host != self._host:
            self._host = host
            self._url = f'rtsp://{url_host(host)}:{self._port}{self._stream.get("path", "")}'
            self.changed.emit()
        return True

    def invalidateIfSourceChanged(self):
        if self._stream_id and not self._source_unchanged() and not self._follow_new_host():
            self._clear_selection()
            self._set(
                'error', 'Налаштування відеопотоку змінилися або пристрій більше не активний. Оберіть потік ще раз.'
            )
            return True
        return False

    def _check_endpoint(self):
        """Check the camera's port in the background; the answer comes via _endpoint_checked."""
        self._probe_token += 1
        token, host, port = self._probe_token, self._host, self._port
        signal = self._endpointChecked

        def work():
            start = time.perf_counter()
            try:
                with socket.create_connection((host, port), timeout=1.5):
                    ok = True
            except OSError:
                ok = False
            try:
                signal.emit(token, ok, round((time.perf_counter() - start) * 1000))
            except RuntimeError:  # the runtime is gone (app closing)
                pass

        self._run_probe(work)
        return True

    def _endpoint_checked(self, token, ok, ms):
        if token != self._probe_token or not self._stream_id:
            return  # a newer selection or a stop since the check started
        self._check_ms = ms
        if ok or self._state != 'ready':
            # Reachable, or the player has already moved on (playing / its own error).
            self.changed.emit()
            return
        self._set('error', 'Не вдалося підключитися до камери. Перевірте її живлення та мережеве з’єднання.')
        self.endpointFailed.emit()

    @Slot(str, result=bool)
    def prepare(self, stream_id):
        stream, device, profile = self._current_source(stream_id)
        if not stream:
            self._clear_selection()
            self._set('error', 'Відеопотік не знайдено, вимкнений або не належить активному пристрою')
            return False
        if not device:
            self._clear_selection()
            self._set('error', 'Камеру для відеопотоку не знайдено')
            return False
        if profile is None:
            self._clear_selection()
            self._set('error', 'Відеопрофіль для потоку більше не існує')
            return False
        if str(stream.get('protocol', '')).lower() != 'rtsp':
            self._clear_selection()
            self._set('error', 'Формат цього відеопотоку не підтримується.')
            return False
        try:
            port = int(stream.get('port'))
        except (TypeError, ValueError):
            port = 0
        push_url = self.push_resolver(device) if self.push_resolver else ''
        if push_url:
            # The camera sends the video here; there is no endpoint on the camera to check.
            self._stream = self._canonical_stream(stream)
            self._device = dict(device)
            self._profile = dict(profile)
            self._host = 'push'
            self._port = 1
            self._stream_id = stream_id
            self._url = push_url
            self._push = True
            self._attempts = 1
            self._set('ready')
            return True
        self._push = False
        host = str(self.host_resolver(device) if self.host_resolver else device.get('host', '')).strip()
        canonical = self._canonical_stream(stream)
        path = canonical.get('path', '')
        if not host or port < 1 or port > 65535 or not path:
            self._clear_selection()
            self._set(
                'error', 'Не вдалося перевірити налаштування відеопотоку. Перевірте адресу камери та параметри потоку.'
            )
            return False
        self._stream = canonical
        self._device = dict(device)
        self._profile = dict(profile)
        self._host = host
        self._port = port
        self._stream_id = stream_id
        self._url = f'rtsp://{url_host(self._host)}:{self._port}{path}'
        self._attempts = 1
        self._set('ready')
        self._check_endpoint()
        # True unless the check already answered "unreachable" (a direct runner in tests).
        return self._state == 'ready'

    @Slot(result=bool)
    def reconnect(self):
        if not self._url or not self._host or not self._port:
            self._set('error', 'Немає відеопотоку для повторного підключення. Оберіть потік ще раз.')
            return False
        if not self._source_unchanged() and not self._follow_new_host():
            self._clear_selection()
            self._set('error', 'Дані відеопотоку змінилися. Оберіть його ще раз.')
            return False
        # No TCP check here: it is called every 1-2 s while the video is lost and a blocking
        # check froze the GUI; the player reports an unreachable camera by itself.
        self._probe_token += 1
        self._attempts += 1
        self._set('reconnecting')
        self._set('ready')
        return True

    @Slot()
    def markPlaying(self):
        if (
            self._url
            and (self._source_unchanged() or self._follow_new_host())
            and self._state in ('ready', 'reconnecting', 'error')
        ):
            self._set('playing')
        elif self._stream_id and not self._source_unchanged():
            self.invalidateIfSourceChanged()

    @Slot(str)
    def playbackError(self, message):
        if self._stream_id and self._source_unchanged():
            self._set('error', 'Відтворення відео перервано. Перевірте з’єднання з камерою.')
        elif self._stream_id:
            self.invalidateIfSourceChanged()

    @Slot(str)
    def markStalled(self, message=''):
        if self._stream_id and self._source_unchanged():
            safe_messages = {
                'Основний відеопотік несподівано зупинився.',
                'Додатковий відеопотік несподівано зупинився.',
                'Не вдалося автоматично відновити основний відеопотік.',
                'Не вдалося автоматично відновити додатковий відеопотік.',
            }
            self._set(
                'stalled', message if message in safe_messages else 'Відеопотік зупинився або більше не передає кадри.'
            )
        elif self._stream_id:
            self.invalidateIfSourceChanged()

    @Slot()
    def stop(self):
        stopped = self._state == 'stopped' and not self._stream_id and not self._url
        self._clear_selection()  # also a check of the camera's port still under way
        # Opening and leaving a flight stop it two or three times in a row: the screen hears of it once.
        if not stopped:
            self._set('stopped')


class VideoWorkspaceRuntime(QObject):
    changed = Signal()

    def __init__(self, devices):
        super().__init__()
        self.devices = devices
        self.primary = VideoRuntime(devices)
        self.secondary = VideoRuntime(devices)
        self._pip = False
        self.secondary.endpointFailed.connect(self._secondary_unreachable)
        for name in ('streamsChanged', 'changed', 'profilesChanged'):
            signal = getattr(devices, name, None)
            if signal is not None:
                signal.connect(self.reconcile)

    def _secondary_unreachable(self):
        if self._pip:
            self._pip = False
            self.changed.emit()

    @Property(bool, notify=changed)
    def pipEnabled(self):
        return self._pip

    @Slot()
    def reconcile(self):
        self.primary.invalidateIfSourceChanged()
        secondary_invalid = self.secondary.invalidateIfSourceChanged()
        if secondary_invalid and self._pip:
            self._pip = False
            self.changed.emit()

    @Slot(str, result=bool)
    def preparePrimary(self, stream_id):
        self.reconcile()
        if stream_id and stream_id == self.secondary.streamId:
            self.secondary.stop()
        return self.primary.prepare(stream_id)

    @Slot(str, result=bool)
    def prepareSecondary(self, stream_id):
        self.reconcile()
        if not self._pip or not stream_id or stream_id == self.primary.streamId:
            return False
        if not self.secondary.prepare(stream_id):
            self._pip = False
            self.changed.emit()
            return False
        return True

    @Slot(bool)
    def setPipEnabled(self, enabled):
        enabled = bool(enabled)
        if self._pip == enabled:
            return
        self._pip = enabled
        if not enabled:
            self.secondary.stop()
        self.changed.emit()

    @Slot()
    def stopAll(self):
        self._pip = False
        self.primary.stop()
        self.secondary.stop()
        self.changed.emit()
