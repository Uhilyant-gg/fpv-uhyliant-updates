"""Where the station broadcasts to: one address, checked, shown masked and kept as a secret.

A broadcast address often carries a secret: a login and password (`rtsp://user:pass@host/path`),
a stream key at the end of the path (`rtmp://a.rtmp.youtube.com/live2/<key>`) or an SRT passphrase
in the query. So the full address lives only in Windows Credential Manager; the plain settings keep
nothing but a masked version for the screen. When the secret store is unavailable (not Windows),
the address is kept in memory for this session only, and the station says so.

The address is handed to the bundled ffmpeg on its command line, which other programs of the same
Windows user can read; that is the same trust boundary as the Credential Manager entry itself.
It is never logged, shown, or put into an error text.
"""

from __future__ import annotations

import urllib.parse

SECRET_KEY = 'broadcast/destination'
LEGACY_SETTING = 'video-broadcast/destination'
MASK_SETTING = 'video-broadcast/destination-masked'
SCHEMES = ('rtsp', 'rtsps', 'rtmp', 'rtmps', 'srt')
DEFAULT_PORTS = {'rtsp': 554, 'rtsps': 322, 'rtmp': 1935, 'rtmps': 443}
MAX_LENGTH = 2000
DOT = '•••'

PROBLEMS = {
    'empty': 'Вставте адресу сервера трансляції.',
    'scheme': 'Адреса має починатися з rtsp://, rtsps://, rtmp://, rtmps:// або srt://.',
    'host': 'В адресі немає сервера. Приклад: rtmp://a.rtmp.youtube.com/live2/ключ.',
    'port': 'Неправильний порт в адресі.',
    'srt-port': 'Для SRT вкажіть порт сервера, наприклад srt://сервер:8890?streamid=…',
    'spaces': 'В адресі є пробіли. Скопіюйте її ще раз повністю.',
    'long': 'Адреса задовга.',
}


def _split(url):
    """urlsplit that never raises (it does for addresses like 'rtsp://[')."""
    try:
        return urllib.parse.urlsplit(str(url or '').strip())
    except ValueError:
        return None


def scheme_of(url) -> str:
    text = str(url or '').strip()
    head, sep, _ = text.partition('://')
    head = head.lower()
    return head if sep and head in SCHEMES else ''


def problem(url) -> str:
    """'' when the address can be used, else a code from PROBLEMS."""
    text = str(url or '').strip()
    if not text:
        return 'empty'
    if len(text) > MAX_LENGTH:
        return 'long'
    if any(ch.isspace() for ch in text):
        return 'spaces'
    scheme = scheme_of(text)
    if not scheme:
        return 'scheme'
    parts = _split(text)
    if parts is None or not parts.hostname:
        return 'host'
    try:
        port = parts.port
    except ValueError:
        return 'port'
    if port is not None and not 1 <= port <= 65535:
        return 'port'
    if scheme == 'srt' and port is None:
        return 'srt-port'
    return ''


def problem_text(code: str) -> str:
    return PROBLEMS.get(code, '')


def has_credentials(url) -> bool:
    parts = _split(url)
    return bool(parts is not None and (parts.username or parts.password))


def masked(url) -> str:
    """The address with every secret hidden: login/password, an RTMP stream key, SRT options."""
    text = str(url or '').strip()
    scheme = scheme_of(text)
    if not scheme:
        return ''
    parts = _split(text)
    if parts is None:
        return f'{scheme}://{DOT}'
    host = parts.hostname or ''
    if ':' in host:
        host = f'[{host}]'
    try:
        port = parts.port
    except ValueError:
        port = None
    netloc = host + (f':{port}' if port else '')
    if parts.username or parts.password:
        netloc = f'{parts.username or ""}:{DOT}@{netloc}' if parts.password else f'{DOT}@{netloc}'
    path = parts.path or ''
    if scheme in ('rtmp', 'rtmps'):
        # The last part of an RTMP path is the stream key.
        segments = [s for s in path.split('/') if s]
        if len(segments) >= 2:
            path = '/' + '/'.join(segments[:-1]) + '/' + DOT
        elif segments:
            path = '/' + DOT
    query = f'?{DOT}' if parts.query else ''
    return f'{scheme}://{netloc}{path}{query}'


def can_republish_packets(url) -> bool:
    """Whether the station's own RTSP publisher (no TLS, no login) can take the camera's packets."""
    return scheme_of(url) == 'rtsp' and not has_credentials(url)


class DestinationStore:
    """The one broadcast address: Credential Manager when available, else memory for this session."""

    def __init__(self, settings, vault=None):
        self._settings = settings
        self._vault = vault
        self._memory = ''
        self.persistent = bool(vault is not None and getattr(vault, 'available', False))
        self._migrate()

    def _migrate(self):
        """Older versions kept the whole address in plain settings: move it to the vault."""
        legacy = str(self._settings.value(LEGACY_SETTING, '') or '').strip()
        if not legacy:
            return
        if not problem(legacy):
            self.save(legacy)
        self._remove(LEGACY_SETTING)

    def _remove(self, key):
        remove = getattr(self._settings, 'remove', None)
        if remove is not None:
            remove(key)
        else:
            self._settings.setValue(key, '')

    def load(self) -> str:
        if self._memory:
            return self._memory
        if not self.persistent:
            return ''
        try:
            raw = self._vault.get(SECRET_KEY)
        except Exception:
            return ''
        self._memory = bytes(raw).decode('utf-8', errors='replace') if raw else ''
        return self._memory

    def save(self, url) -> bool:
        """Keep the address; True when it survives a restart (stored in the vault)."""
        url = str(url or '').strip()
        self._memory = url
        self._settings.setValue(MASK_SETTING, masked(url))
        if not self.persistent:
            return False
        try:
            self._vault.put(SECRET_KEY, url.encode('utf-8'))
            return True
        except Exception:
            return False

    def clear(self) -> bool:
        """Forget the address; False (and nothing forgotten) when the vault refused to delete it."""
        if self.persistent:
            try:
                self._vault.delete(SECRET_KEY)
                still = self._vault.get(SECRET_KEY)
            except Exception:
                return False
            if still:
                return False
        self._memory = ''
        self._remove(MASK_SETTING)
        return True

    def masked(self) -> str:
        url = self.load()
        if url:
            return masked(url)
        return str(self._settings.value(MASK_SETTING, '') or '') if self.persistent else ''
