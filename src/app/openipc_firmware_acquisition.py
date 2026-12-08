"""Fail-closed OpenIPC firmware catalog, selection binding and verified download boundary."""

import hashlib, json, os, re, tempfile, threading, urllib.error, urllib.request
from copy import deepcopy
from pathlib import Path
from urllib.parse import urlparse
from PySide6.QtCore import QObject, Property, Signal, Slot

import firmware_pin
from firmware_updates import device_rows

OFFICIAL_MANIFEST_URL = ''.join(('https://', 'openipc.github.io', '/firmware/manifest.json'))
OFFICIAL_DOWNLOAD_HOSTS = ('openipc.org', 'openipc.github.io')
# OpenIPC's real catalog (schema 1, 2026-12) points at its GitHub releases; GitHub sends the file itself from its
# release storage. The SHA-256 of each file comes from GitHub's release API (OpenIPC/firmware only).
GITHUB_RELEASES = '/OpenIPC/firmware/releases/download/'
GITHUB_ASSET_HOSTS = ('release-assets.githubusercontent.com', 'objects.githubusercontent.com')
RELEASE_API = 'https://api.github.com/repos/OpenIPC/firmware/releases/tags/'
ANY_SENSOR = '*'  # OpenIPC builds one image per chip: the sensor is found by the camera itself
# The flash layout the station knows per image kind (nor_layout): NOR only.
IMAGE_KINDS = ('nor', 'nor_split')
MAX_MANIFEST_BYTES = 4 * 1024 * 1024
MAX_FIRMWARE_BYTES = 64 * 1024 * 1024
NETWORK_TIMEOUT = 15


def _text(value):
    return str(value).strip() if isinstance(value, (str, int)) else ''


def _sha(value):
    value = _text(value).lower()
    return value if len(value) == 64 and all(c in '0123456789abcdef' for c in value) else ''


def _official_url(value, final=False):
    """An address on OpenIPC's own hosts or OpenIPC/firmware's GitHub releases; final: where a download ended
    after redirects (GitHub's release storage is allowed there, the file's SHA-256 is checked anyway)."""
    try:
        p = urlparse(_text(value))
        if p.scheme != 'https' or p.username or p.password or not p.path:
            return False
        if p.hostname in OFFICIAL_DOWNLOAD_HOSTS:
            return True
        if p.hostname == 'github.com' and p.path.startswith((GITHUB_RELEASES, firmware_pin.OWN_RELEASES)):
            return True
        if p.hostname == 'api.github.com' and p.path.startswith('/repos/OpenIPC/firmware/releases/'):
            return True
        return final and p.hostname in GITHUB_ASSET_HOSTS
    except ValueError:
        return False


def sensor_matches(item, sensor):
    return item.get('sensor') in (_text(sensor).lower(), ANY_SENSOR)


def _entries(payload):
    if isinstance(payload, list):
        return payload
    if not isinstance(payload, dict):
        return []
    for key in ('firmwares', 'builds', 'images', 'artifacts'):
        if isinstance(payload.get(key), list):
            return payload[key]
    return []


def _field(item, *names):
    for name in names:
        value = item.get(name) if isinstance(item, dict) else None
        if value not in (None, ''):
            return value
    return ''


def parse_catalog(raw):
    if isinstance(raw, str):
        raw = raw.encode('utf-8')
    if not isinstance(raw, (bytes, bytearray)) or not raw or len(raw) > MAX_MANIFEST_BYTES:
        return []
    try:
        payload = json.loads(bytes(raw).decode('utf-8'))
    except (UnicodeError, json.JSONDecodeError):
        return []
    if isinstance(payload, dict) and payload.get('schema') == 1 and isinstance(payload.get('builds'), list):
        return _parse_schema1(payload)
    result = []
    for item in _entries(payload):
        if not isinstance(item, dict):
            continue
        platform = _text(_field(item, 'platform', 'soc', 'chip')).lower()
        sensor = _text(_field(item, 'sensor')).lower()
        variant = _text(_field(item, 'variant', 'flavor')).lower()
        channel = _text(_field(item, 'channel'))
        build = _text(_field(item, 'build', 'version', 'release'))
        url = _text(_field(item, 'url', 'download', 'download_url'))
        sha = _sha(_field(item, 'sha256', 'sha'))
        try:
            size = int(_field(item, 'size', 'bytes') or 0)
        except (TypeError, ValueError):
            size = 0
        if (
            platform
            and sensor
            and variant
            and channel
            and build
            and _official_url(url)
            and sha
            and 0 < size <= MAX_FIRMWARE_BYTES
        ):
            result.append(
                {
                    'platform': platform,
                    'sensor': sensor,
                    'variant': variant,
                    'channel': channel,
                    'build': build,
                    'url': url,
                    'sha256': sha,
                    'size': size,
                }
            )
    return result


def _parse_schema1(payload):
    """OpenIPC's real catalog: builds (newest first), each with platforms «<chip>_<variant>» → image kind → url,
    size. Only the newest build is kept (one choice per chip and variant); the SHA-256 is not in it and comes from
    GitHub's release API (fill_digests) — an entry without one is never downloaded."""
    builds = [b for b in payload['builds'] if isinstance(b, dict) and isinstance(b.get('platforms'), dict)]
    if not builds:
        return []
    build = max(builds, key=lambda b: _text(b.get('built_at')))
    build_id = _text(build.get('id'))
    channel = 'nightly' if build_id.startswith('nightly') else 'stable'
    result = []
    for key, images in build['platforms'].items():
        chip, sep, variant = _text(key).lower().partition('_')
        if not sep or not chip or not variant or not isinstance(images, dict):
            continue
        for kind in IMAGE_KINDS:
            image = images.get(kind)
            if not isinstance(image, dict):
                continue
            url = _text(image.get('url'))
            try:
                size = int(image.get('size') or 0)
            except (TypeError, ValueError):
                size = 0
            if build_id and _official_url(url) and 0 < size <= MAX_FIRMWARE_BYTES:
                result.append(
                    {
                        'platform': chip,
                        'sensor': ANY_SENSOR,
                        'variant': variant,
                        'channel': channel,
                        'build': build_id,
                        'url': url,
                        'sha256': '',
                        'size': size,
                    }
                )
                break
    return result


def fill_digests(catalog, release):
    """The SHA-256 of each GitHub-hosted entry from GitHub's release answer (assets: name, size, digest
    «sha256:…»); entries GitHub does not vouch for (no digest, other size) are dropped."""
    assets = {}
    for asset in (release or {}).get('assets') or []:
        if isinstance(asset, dict):
            assets[_text(asset.get('name'))] = asset
    out = []
    for item in catalog:
        if _sha(item.get('sha256')):
            out.append(item)
            continue
        asset = assets.get(_text(item.get('url')).rsplit('/', 1)[-1]) or {}
        digest = _text(asset.get('digest'))
        sha = _sha(digest.partition('sha256:')[2]) if digest.startswith('sha256:') else ''
        if sha and asset.get('size') == item.get('size'):
            out.append(dict(item, sha256=sha))
    return out


STABLE_CHANNELS = ('stable', 'release')


def _build_key(build):
    """A build's version / date as numbers for comparison: "2.6.10" > "2.6.9", "2025-01-02" > "2024-12-31"."""
    text = _text(build)
    return (tuple(int(n) for n in re.findall(r'\d+', text)), text)


def resolve(catalog, platform, sensor, channel='', build='', variant=''):
    platform = _text(platform).lower()
    sensor = _text(sensor).lower()
    channel = _text(channel)
    build = _text(build)
    variant = _text(variant).lower()
    if not platform or not sensor:
        return {'ready': False, 'reason': 'Платформу або сенсор не підтверджено'}
    matches = [x for x in catalog if x.get('platform') == platform and sensor_matches(x, sensor)]
    if channel:
        matches = [x for x in matches if x.get('channel') == channel]
    if build:
        matches = [x for x in matches if x.get('build') == build]
    if variant:
        matches = [x for x in matches if x.get('variant') == variant]
    variants = sorted({x.get('variant', '') for x in matches if x.get('variant')})
    if not variant and len(variants) > 1:
        return {'ready': False, 'reason': 'Варіант прошивки потрібно вибрати явно', 'variants': variants}
    builds = sorted({x.get('build', '') for x in matches if x.get('build')})
    if not build and len(builds) > 1:
        return {'ready': False, 'reason': 'Збірку прошивки потрібно вибрати явно', 'builds': builds}
    if len(matches) != 1:
        return {'ready': False, 'reason': 'Не знайдено однозначно сумісний образ'}
    return {'ready': True, 'artifact': dict(matches[0])}


def verify_download(path, artifact):
    if not isinstance(artifact, dict):
        return False
    expected = _sha(artifact.get('sha256'))
    try:
        expected_size = int(artifact.get('size'))
    except (TypeError, ValueError):
        return False
    if not expected or expected_size <= 0 or expected_size > MAX_FIRMWARE_BYTES:
        return False
    p = Path(path)
    h = hashlib.sha256()
    size = 0
    try:
        with p.open('rb') as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b''):
                size += len(chunk)
                if size > expected_size:
                    return False
                h.update(chunk)
    except OSError:
        return False
    return size == expected_size and h.hexdigest() == expected


def _read_response(response, limit):
    final = response.geturl()
    if not _official_url(final, final=True):
        raise ValueError('redirected outside official OpenIPC hosts')
    declared = response.headers.get('Content-Length')
    if declared:
        try:
            declared_size = int(declared)
        except ValueError as exc:
            raise ValueError('invalid response size') from exc
        if declared_size < 0 or declared_size > limit:
            raise ValueError('response is too large')
    data = response.read(limit + 1)
    if len(data) > limit:
        raise ValueError('response is too large')
    return data


def human_firmware_error(error, stage):
    message = str(error)
    safe_messages = {
        'Каталог OpenIPC не містить придатних образів': 'Не вдалося знайти придатні версії прошивки в каталозі. Спробуйте ще раз пізніше.',
        'redirected outside official OpenIPC hosts': 'Посилання на завантаження не належить офіційному джерелу. Завантаження зупинено.',
        'SHA-256 або розмір завантаження не збігається': 'Перевірка цілісності прошивки не пройдена. Завантажте її ще раз.',
        'Ідентичність пристрою або каталог змінилися під час завантаження': 'Список пристроїв змінився під час завантаження. Перевірте сумісність ще раз.',
        'Центр прошивки відхилив завантажений образ': 'Не вдалося безпечно перевірити завантажену прошивку. Завантажте її ще раз.',
    }
    if message in safe_messages:
        return safe_messages[message]
    if message == 'invalid response size':
        return (
            'Не вдалося перевірити розмір каталогу прошивок.'
            if stage == 'catalog'
            else 'Не вдалося перевірити розмір завантаження. Завантаження зупинено.'
        )
    if message == 'response is too large':
        return (
            'Каталог прошивок перевищує дозволений розмір. Спробуйте ще раз пізніше.'
            if stage == 'catalog'
            else 'Файл перевищує дозволений розмір. Завантаження зупинено.'
        )
    if isinstance(error, (urllib.error.URLError, TimeoutError, ConnectionError)):
        return 'Не вдалося завантажити дані прошивки. Перевірте мережу та спробуйте ще раз.'
    if isinstance(error, OSError):
        if stage == 'catalog':
            return 'Не вдалося перевірити каталог прошивок. Перевірте з’єднання та спробуйте ще раз.'
        return 'Не вдалося зберегти файл прошивки. Перевірте вільне місце й доступ до папки та спробуйте ще раз.'
    if stage == 'catalog':
        return 'Не вдалося перевірити каталог прошивок. Спробуйте ще раз.'
    return 'Не вдалося перевірити завантажену прошивку. Повторіть завантаження.'


class OpenIPCFirmwareAcquisition(QObject):
    changed = Signal()
    _catalogFetched = Signal(object, str)  # from the background check to the GUI thread

    def __init__(self, firmware_center, cache_dir, opener=None):
        super().__init__()
        self.center = firmware_center
        self.cache = Path(cache_dir)
        self.opener = opener or urllib.request.urlopen
        self._catalog = []
        self._generation = 0
        self._status = {'state': 'idle', 'reason': '', 'count': 0, 'selection': {}}
        self._checking = False
        self._rows_catalog = []  # the background check's catalog, for the camera cards only
        self.newer = {}  # chip → a build in OpenIPC's catalog other than the pinned one (noted, never installed)
        self._catalogFetched.connect(self._on_catalog_fetched)

    def _get_json(self, url, accept='application/json'):
        request = urllib.request.Request(
            url, headers={'Accept': accept, 'User-Agent': 'FPV-Uhyliant/firmware-acquisition'}
        )
        with self.opener(request, timeout=NETWORK_TIMEOUT) as response:
            return _read_response(response, MAX_MANIFEST_BYTES)

    def _load_catalog(self):
        """The official catalog with every entry's SHA-256 (from GitHub's release API when the catalog has none)."""
        catalog = parse_catalog(self._get_json(OFFICIAL_MANIFEST_URL))
        missing = sorted({x['build'] for x in catalog if not _sha(x.get('sha256'))})
        for build in missing:
            try:
                release = json.loads(self._get_json(RELEASE_API + build, 'application/vnd.github+json'))
            except (OSError, urllib.error.URLError, ValueError, TypeError):
                release = {}
            done = fill_digests([x for x in catalog if x['build'] == build], release)
            catalog = [x for x in catalog if x['build'] != build] + done
        # A pinned chip gets only its pinned build (owner, 2026-12-06); a newer one in the catalog is only noted.
        catalog, self.newer = firmware_pin.apply(catalog)
        return catalog

    @Property('QVariantMap', notify=changed)
    def status(self):
        return deepcopy(self._status)

    @Property('QVariantList', notify=changed)
    def catalog(self):
        return deepcopy(self._catalog)

    @Property('QStringList', notify=changed)
    def channels(self):
        return sorted({x['channel'] for x in self._catalog})

    @Slot(str, str, str, result='QStringList')
    def variants(self, platform, sensor, channel):
        return sorted(
            {
                x['variant']
                for x in self._catalog
                if x['platform'] == _text(platform).lower()
                and sensor_matches(x, sensor)
                and (not channel or x['channel'] == channel)
            }
        )

    @Slot(str, str, str, str, result='QStringList')
    def builds(self, platform, sensor, channel, variant):
        return sorted(
            {
                x['build']
                for x in self._catalog
                if x['platform'] == _text(platform).lower()
                and sensor_matches(x, sensor)
                and (not channel or x['channel'] == channel)
                and (not variant or x['variant'] == _text(variant).lower())
            }
        )

    def _set(self, state, reason='', selection=None, **extra):
        if selection is None:
            selection = {}
        self._status = {
            'state': state,
            'reason': reason,
            'count': len(self._catalog),
            'selection': deepcopy(selection),
            **extra,
        }
        self.changed.emit()

    def _device_snapshot(self, device_id):
        device = next((d for d in self.center.devices.items if d.get('id') == device_id), None)
        identity = (device or {}).get('openipcIdentity') or {}
        if not device or identity.get('verified') is not True:
            return None
        platform = _text(identity.get('platform')).lower()
        sensor = _text(identity.get('sensor')).lower()
        host = _text(device.get('host'))
        if not platform or not sensor or not host:
            return None
        return {'deviceId': device_id, 'host': host, 'platform': platform, 'sensor': sensor}

    def _selection_current(self, selection):
        return (
            isinstance(selection, dict)
            and selection.get('catalogGeneration') == self._generation
            and self._device_snapshot(selection.get('deviceId', '')) == selection.get('device')
            and selection.get('artifact') in self._catalog
        )

    @Slot(result=bool)
    def refresh(self):
        self._generation += 1
        self._catalog = []
        self._set('loading')
        try:
            catalog = self._load_catalog()
            if not catalog:
                raise ValueError('Каталог OpenIPC не містить придатних образів')
        except (OSError, urllib.error.URLError, ValueError, TypeError) as exc:
            self._set('error', human_firmware_error(exc, 'catalog'))
            return False
        self._catalog = self._rows_catalog = catalog
        self._set('ready')
        return True

    @Slot(result='QVariantList')
    def deviceRows(self):
        """Every camera with its firmware and whether it needs an update (owner, 2.0.44 tests)."""
        devices = getattr(getattr(self.center, 'devices', None), 'items', None) or []
        catalog = self._rows_catalog or self._catalog
        return device_rows(devices, catalog, bool(catalog))

    @Slot()
    def checkUpdates(self):
        """Reads the official catalog in the background, never on the GUI thread; the rows follow."""
        if self._checking or self._status.get('state') in ('loading', 'downloading'):
            return
        self._checking = True

        def work():
            try:
                catalog = self._load_catalog()
                if not catalog:
                    raise ValueError('Каталог OpenIPC не містить придатних образів')
                self._catalogFetched.emit(catalog, '')
            except (OSError, urllib.error.URLError, ValueError, TypeError) as exc:
                self._catalogFetched.emit(None, human_firmware_error(exc, 'catalog'))

        threading.Thread(target=work, name='firmware-catalog', daemon=True).start()

    def _on_catalog_fetched(self, catalog, reason):
        self._checking = False
        idle = self._status.get('state') in ('idle', 'error', 'ready') and not self._status.get('selection')
        if catalog is None:
            if idle and not self._catalog and not self._rows_catalog:
                self._set('error', reason)
            return
        self._rows_catalog = catalog
        if not idle:
            # A selection, a download or a verified package owns the catalog now: only the cards follow.
            self.changed.emit()
            return
        self._generation += 1
        self._catalog = catalog
        self._set('ready')

    @Slot(str, str, str, str, result='QVariantMap')
    def selectForDevice(self, device_id, channel, build, variant):
        device = self._device_snapshot(device_id)
        if not device:
            result = {'ready': False, 'reason': 'Пристрій або підтверджену апаратну ідентичність втрачено'}
            self._status = {**self._status, 'selection': result}
            self.changed.emit()
            return result
        result = resolve(self._catalog, device['platform'], device['sensor'], channel, build, variant)
        if result.get('ready'):
            result = {
                **result,
                'deviceId': device_id,
                'device': device,
                'catalogGeneration': self._generation,
                'source': 'official-openipc-catalog',
            }
        self._status = {**self._status, 'selection': deepcopy(result)}
        self.changed.emit()
        return result

    @Slot(str, result='QVariantMap')
    def selectRecommendedForDevice(self, device_id):
        device = self._device_snapshot(device_id)
        if not device:
            result = {'ready': False, 'reason': 'Спочатку виберіть підтверджену OpenIPC-камеру'}
            self._status = {**self._status, 'selection': result}
            self.changed.emit()
            return result
        result = resolve(self._catalog, device['platform'], device['sensor'])
        if result.get('ready'):
            result = {
                **result,
                'deviceId': device_id,
                'device': device,
                'catalogGeneration': self._generation,
                'source': 'official-openipc-catalog',
                'recommended': True,
            }
        self._status = {**self._status, 'selection': deepcopy(result)}
        self.changed.emit()
        return result

    @Slot(str, result=bool)
    def prepareRecommended(self, device_id):
        if not self.refresh():
            return False
        selection = self.selectRecommendedForDevice(device_id)
        if not selection.get('ready'):
            return False
        return self.downloadSelected(device_id)

    @Slot(str, result=bool)
    def downloadSelected(self, device_id):
        selection = deepcopy(self._status.get('selection') or {})
        if selection.get('deviceId') != device_id or not self._selection_current(selection):
            self._set('stale', 'Вибір прошивки застарів; повторіть перевірку сумісності', selection=selection)
            return False
        artifact = selection['artifact']
        expected = _sha(artifact.get('sha256'))
        try:
            size = int(artifact.get('size'))
        except (TypeError, ValueError):
            size = 0
        if not _official_url(artifact.get('url')) or not expected or size <= 0 or size > MAX_FIRMWARE_BYTES:
            self._set('error', 'Невалідні метадані прошивки', selection=selection)
            return False
        self._set('downloading', selection=selection)
        try:
            self.cache.mkdir(parents=True, exist_ok=True)
        except OSError:
            self._set(
                'error',
                'Не вдалося підготувати місце для завантаження. Перевірте вільне місце й доступ до папки.',
                selection=selection,
            )
            return False
        target = self.cache / ('openipc-' + expected[:16] + '.tgz')
        if target.is_file() and verify_download(target, artifact):
            if self._selection_current(selection) and self.center.verifyImage(str(target), expected):
                selection['path'] = str(target)
                self._set('verified', selection=selection)
                return True
            self._set('stale', 'Ідентичність пристрою змінилася під час перевірки кешу', selection=selection)
            return False
        try:
            target.unlink(missing_ok=True)
        except OSError:
            pass
        try:
            fd, tmp = tempfile.mkstemp(prefix='openipc-', suffix='.part', dir=self.cache)
            os.close(fd)
        except OSError:
            self._set(
                'error',
                'Не вдалося підготувати місце для завантаження. Перевірте вільне місце й доступ до папки.',
                selection=selection,
            )
            return False
        try:
            request = urllib.request.Request(
                artifact['url'],
                headers={'Accept': 'application/octet-stream', 'User-Agent': 'FPV-Uhyliant/firmware-acquisition'},
            )
            with self.opener(request, timeout=NETWORK_TIMEOUT) as response:
                data = _read_response(response, size)
            Path(tmp).write_bytes(data)
            if not verify_download(tmp, artifact):
                raise ValueError('SHA-256 або розмір завантаження не збігається')
            if not self._selection_current(selection):
                raise ValueError('Ідентичність пристрою або каталог змінилися під час завантаження')
            os.replace(tmp, target)
            if not self.center.verifyImage(str(target), expected):
                raise ValueError('Центр прошивки відхилив завантажений образ')
        except (OSError, urllib.error.URLError, ValueError, TypeError) as exc:
            try:
                Path(tmp).unlink(missing_ok=True)
            except OSError:
                pass
            self._set('error', human_firmware_error(exc, 'download'), selection=selection)
            return False
        selection['path'] = str(target)
        self._set('verified', selection=selection)
        return True

    def fetch_package(self, platform, sensor, variant=('fpv', 'lite')):
        """The verified official package for a camera that is not on the network yet (flashing over the UART
        or with a programmer, owner 2026-12-04) or flashed from scratch over the network: the chip's pinned build
        (firmware_pin, owner 2026-12-06) straight from OpenIPC's release, checked against the pinned SHA-256; a chip
        without a pin takes the newest build of the catalog. Returns the path; raises ValueError with a plain reason."""
        pin = firmware_pin.pinned(platform)
        if pin is not None:
            return self._download_package(pin, pinned=True)
        if not self._catalog and not self.refresh():
            raise ValueError(self._status.get('reason') or 'Каталог OpenIPC недоступний')
        # OpenIPC's FPV build when the catalog has one, else «lite» (fits the camera's flash; the real catalog of
        # 2026-12 has lite / ultimate / neo only).
        wanted = (variant,) if isinstance(variant, str) else tuple(variant)
        matches = []
        for name in wanted:
            matches = [
                x
                for x in self._catalog
                if x.get('platform') == _text(platform).lower()
                and sensor_matches(x, sensor)
                and x.get('variant') == name
            ]
            if matches:
                break
        if not matches:
            raise ValueError(f'В офіційному каталозі OpenIPC немає прошивки {"/".join(wanted)} для {platform}/{sensor}')
        # The stable channel when the catalog has one (never a nightly over it), then the newest build
        # compared by its numbers ("2.6.10" < "2.6.9" as text, not as a version).
        stable = [x for x in matches if _text(x.get('channel')).lower() in STABLE_CHANNELS]
        artifact = max(stable or matches, key=lambda x: _build_key(x.get('build', '')))
        return self._download_package(artifact)

    def fetch_own(self, platform):
        """Our own pinned image (firmware_pin.OWN, fpv-uhyliant-firmware's Releases), checked by its SHA-256."""
        pin = firmware_pin.own(platform)
        if pin is None:
            raise ValueError(f'Прошивки Uhiles для {platform} ще немає')
        return self._download_package(pin, pinned=True)

    def _download_package(self, artifact, pinned=False):
        expected = _sha(artifact.get('sha256'))
        try:
            size = int(artifact.get('size'))
        except (TypeError, ValueError):
            size = 0
        if not _official_url(artifact.get('url')) or not expected or size <= 0 or size > MAX_FIRMWARE_BYTES:
            raise ValueError('Невалідні метадані прошивки')
        self.cache.mkdir(parents=True, exist_ok=True)
        target = self.cache / ('openipc-' + expected[:16] + '.tgz')
        if target.is_file() and verify_download(target, artifact):
            return str(target)
        request = urllib.request.Request(
            artifact['url'],
            headers={'Accept': 'application/octet-stream', 'User-Agent': 'FPV-Uhyliant/firmware-acquisition'},
        )
        with self.opener(request, timeout=NETWORK_TIMEOUT) as response:
            data = _read_response(response, size)
        fd, tmp = tempfile.mkstemp(prefix='openipc-', suffix='.part', dir=self.cache)
        os.close(fd)
        try:
            Path(tmp).write_bytes(data)
            if not verify_download(tmp, artifact):
                if pinned:
                    raise ValueError(
                        'Файл прошивки з сервера OpenIPC не збігається з перевіреною версією '
                        + firmware_pin.label(artifact)
                        + ' (SHA-256): прошивку не встановлено'
                    )
                raise ValueError('SHA-256 або розмір завантаження не збігається')
            os.replace(tmp, target)
        finally:
            Path(tmp).unlink(missing_ok=True)
        return str(target)

    @Slot()
    def reset(self):
        self._generation += 1
        self._catalog = []
        self._set('idle')
