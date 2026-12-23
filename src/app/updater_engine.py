import base64, hashlib, json, os, re, subprocess, threading, time, urllib.parse, urllib.request
from pathlib import Path
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from PySide6.QtCore import QCoreApplication, QObject, Property, QThread, QTimer, Signal, Slot
from version import VERSION
from updater_install import helper_args, install_decision, stage_ready_package
from json_store import write_json_atomic

KEY_ID = 'fpv-uhyliant-production-v1'
HERE = Path(__file__).resolve().parent
PUB = HERE / 'security/production-v1-public.pem'
DATA = Path(os.environ.get('LOCALAPPDATA', Path.home())) / 'FPV-Uhyliant'
UP = DATA / 'updates'
HOST_RE = re.compile(r'[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+')
VERSION_RE = re.compile(r'^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(?:-[0-9A-Za-z.-]+)?$')


def _manifest_url():
    scheme = ''.join(map(chr, [104, 116, 116, 112, 115, 58, 47, 47]))
    host = ''.join(
        map(chr, [117, 104, 105, 108, 121, 97, 110, 116, 45, 103, 103, 46, 103, 105, 116, 104, 117, 98, 46, 105, 111])
    )
    return scheme + host + '/fpv-uhyliant-updates/test/release.json'


DEFAULT = _manifest_url()
# The same signed manifest straight from the repository: used too, so a stale web page (as when
# the Pages deployment stopped) never hides a release. The newest correctly signed one wins.
MIRROR = 'https://raw.githubusercontent.com/Uhilyant-gg/fpv-uhyliant-updates/main/test/release.json'
# The public releases repository (only signed, finished files; no source). The station reads it first,
# so once it carries a release the download comes from there; the old source repository stays as a
# fall-back until it is made private. The signature is what is trusted, not where the file is served.
PUBLIC_DEFAULT = 'https://uhilyant-gg.github.io/fpv-uhyliant-releases/test/release.json'
PUBLIC_MIRROR = 'https://raw.githubusercontent.com/Uhilyant-gg/fpv-uhyliant-releases/main/test/release.json'
SOURCES = (PUBLIC_DEFAULT, DEFAULT, PUBLIC_MIRROR, MIRROR)
# Two channels (project audit 2.1.37, 2026-12-19). «stable» = builds the owner has tested and promoted
# (.github/workflows/release-channel.yml); every station follows it. «test» = every new build; only a station where
# «Отримувати тестові версії» is on. Until the first stable build is published a station has nothing but the test
# channel, so it keeps following it (as every station did before) and moves to stable by itself once one appears.
STABLE, TEST = 'stable', 'test'
# The stable manifest lives only in the public releases repository (the release never commits to the source one).
STABLE_SOURCES = tuple(u.replace('/test/release.json', '/stable/release.json') for u in (PUBLIC_DEFAULT, PUBLIC_MIRROR))


def fresh_url(url, now=None):
    """The same address with a changing query: GitHub's caches keep a release file up to 10 minutes,
    so without it a new version was seen only after a restart."""
    stamp = int(time.time() if now is None else now)
    return url + ('&' if '?' in url else '?') + 't=' + str(stamp)


# Short network waits: a check or download that hangs must not hold the station's exit for long
# (a thread still running when the program ends would abort it).
FETCH_TIMEOUT = 8
DOWNLOAD_TIMEOUT = 20
MAX_PACKAGE_BYTES = 2 * 1024**3


def is_newer(version):
    """True when version is a valid version above the one running now."""
    try:
        return vt(version) > vt(VERSION)
    except Exception:
        return False


def fetch_manifest(url, timeout=FETCH_TIMEOUT):
    https_url(url, 'маніфесту')
    request = urllib.request.Request(fresh_url(url), headers={'Cache-Control': 'no-cache'})
    with urllib.request.urlopen(request, timeout=timeout) as r:
        return json.loads(r.read(2097152).decode('utf-8'))


def valid_manifests(urls, channel=None, fetch=fetch_manifest, check=None, stop=None):
    """(every correctly signed manifest among the sources, the first error). With a channel, only manifests signed
    for that channel count: a test build served at the stable address is never taken."""
    check = check or verify
    found, first_error = [], None
    for url in urls:
        if stop is not None and stop():
            raise RuntimeError('Перевірку скасовано')
        try:
            o = fetch(url)
            check(o)
            if channel is not None and o.get('channel') != channel:
                raise RuntimeError('Маніфест має некоректний формат')
        except Exception as e:  # one dead or stale source must not stop the others
            first_error = first_error or e
            continue
        found.append(o)
    return found, first_error


def newest_manifest(urls, fetch=fetch_manifest, check=None, stop=None):
    """The newest manifest with a valid signature among the sources; the first error if none.
    stop(): True when the station is closing; the remaining sources are skipped."""
    found, first_error = valid_manifests(urls, None, fetch, check, stop)
    if not found:
        raise first_error or RuntimeError('Маніфест має некоректний формат')
    return pick(found)


def withdrawn_versions(manifests, known=()):
    """Versions the owner pulled back: the signed «withdrawn» lists of every manifest seen, plus those remembered."""
    out = set()
    listed = [o.get('withdrawn') for o in manifests]
    for item in list(known) + [v for one in listed if isinstance(one, list) for v in one]:
        if isinstance(item, str) and VERSION_RE.fullmatch(item):
            out.add(item)
    return out


def pick(manifests, skip=()):
    """The newest manifest whose version is not in skip (the first source wins a tie); None when there is none."""
    best = None
    for o in manifests:
        if o['version'] in skip:
            continue
        if best is None or vt(o['version']) > vt(best['version']):
            best = o
    return best


def must_install(manifest):
    """The signed manifest says this station may not fly until it updates."""
    try:
        return bool(manifest.get('minVersion')) and vt(VERSION) < vt(manifest['minVersion'])
    except Exception:
        return False


def channel_offer(channel, stable_seen=False, failed='', known=(), fetch=fetch_manifest, check=None, stop=None):
    """What this station is offered now: {'offer': manifest or None, 'withdrawn': [...], 'channel', 'stableSeen',
    'skipped': the version left out because it did not start on this PC}.

    Never a withdrawn version, and not the one this PC rolled back from (until a newer one appears) - unless the
    station may not fly without it. Raises the first error when no source gave a correctly signed manifest."""
    found, error, used = [], None, channel
    if channel != TEST:
        used = STABLE
        found, error = valid_manifests(STABLE_SOURCES, STABLE, fetch, check, stop)
        stable_seen = stable_seen or bool(found)
    if channel == TEST or not stable_seen:
        used = TEST
        found, test_error = valid_manifests(SOURCES, TEST, fetch, check, stop)
        error = test_error or error
    if not found:
        raise error or RuntimeError('Маніфест має некоректний формат')
    withdrawn = withdrawn_versions(found, known)
    best, skipped = pick(found, withdrawn), ''
    if best is not None and failed and best['version'] == failed and not must_install(best):
        best, skipped = pick(found, withdrawn | {failed}), failed
    return {
        'offer': best,
        'withdrawn': sorted(withdrawn, key=vt),
        'channel': used,
        'stableSeen': bool(stable_seen),
        'skipped': skipped,
    }


def failed_version(root):
    """The version that did not start on this PC and was rolled back (the launcher writes it), '' when none."""
    if root is None:
        return ''
    try:
        state = json.loads((Path(root) / 'app' / 'launcher-state.json').read_text(encoding='utf-8'))
        version = state.get('failedVersion') if isinstance(state, dict) else ''
        vt(version)
        return version
    except Exception:
        return ''


def canon(o):
    d = dict(o)
    d.pop('signature', None)
    return json.dumps(d, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()


def vt(v):
    if not isinstance(v, str) or not VERSION_RE.fullmatch(v):
        raise RuntimeError('Версія оновлення має некоректний формат')
    return tuple(int(x) for x in v.split('-', 1)[0].split('.'))


def https_url(v, label):
    u = urllib.parse.urlparse(v)
    if u.scheme != 'https' or not u.hostname or u.username or u.password:
        raise RuntimeError(f'Некоректний HTTPS URL для {label}')
    if not HOST_RE.fullmatch(u.hostname):
        raise RuntimeError(f'Некоректний HTTPS URL для {label}')


def verify(o):
    if not isinstance(o, dict):
        raise RuntimeError('Маніфест має некоректний формат')
    s = o.get('signature') or {}
    pkg = o.get('package')
    if s.get('algorithm') != 'Ed25519' or s.get('keyId') != KEY_ID:
        raise RuntimeError('Недовірений підпис маніфесту')
    if not isinstance(pkg, dict):
        raise RuntimeError('Маніфест не містить опис пакета')
    vt(o.get('version'))
    https_url(pkg.get('url', ''), 'пакета')
    if not isinstance(pkg.get('file'), str) or not pkg['file'] or Path(pkg['file']).name != pkg['file']:
        raise RuntimeError('Некоректне ім’я файла пакета')
    if not isinstance(pkg.get('sha256'), str) or not re.fullmatch(r'[0-9a-fA-F]{64}', pkg['sha256']):
        raise RuntimeError('Некоректний SHA-256 пакета')
    if 'size' in pkg and (isinstance(pkg['size'], bool) or not isinstance(pkg['size'], int) or pkg['size'] <= 0):
        raise RuntimeError('Некоректний розмір пакета')
    try:
        serialization.load_pem_public_key(PUB.read_bytes()).verify(
            base64.b64decode(s['value'], validate=True), canon(o)
        )
    except (InvalidSignature, ValueError, TypeError, KeyError, OSError) as e:
        raise RuntimeError('Підпис маніфесту не пройшов перевірку') from e


def sha(p):
    h = hashlib.sha256()
    with p.open('rb') as f:
        for b in iter(lambda: f.read(1048576), b''):
            h.update(b)
    return h.hexdigest()


def load_ready(expected_manifest=None):
    try:
        r = json.loads((UP / 'ready.json').read_text(encoding='utf-8'))
    except (OSError, ValueError, TypeError) as e:
        raise RuntimeError('Некоректний стан завантаженого оновлення') from e
    if (
        not isinstance(r, dict)
        or set(r) != {'version', 'package', 'sha256'}
        or not all(isinstance(r.get(k), str) for k in ('version', 'package', 'sha256'))
    ):
        raise RuntimeError('Некоректний стан завантаженого оновлення')
    vt(r['version'])
    package = Path(r['package']).resolve()
    updates = UP.resolve()
    try:
        package.relative_to(updates)
    except ValueError as e:
        raise RuntimeError('Пакет оновлення знаходиться поза каталогом оновлень') from e
    if package.parent != updates:
        raise RuntimeError('Пакет оновлення має бути безпосередньо в каталозі оновлень')
    if not re.fullmatch(r'[0-9a-f]{64}', r['sha256'].lower()):
        raise RuntimeError('Некоректний SHA-256 у стані готовності')
    if not package.is_file() or sha(package).lower() != r['sha256'].lower():
        raise RuntimeError('Завантажений пакет змінився після перевірки')
    if expected_manifest:
        pkg = expected_manifest.get('package') or {}
        expected = str(pkg.get('sha256', '')).lower()
        if (
            r['version'] != expected_manifest.get('version')
            or package.name != pkg.get('file')
            or r['sha256'].lower() != expected
        ):
            raise RuntimeError('Завантажений пакет не відповідає перевіреному маніфесту')
    return {'version': r['version'], 'package': str(package), 'sha256': r['sha256'].lower()}


def validate_install_root(root):
    if root is None:
        return None
    r = Path(root).resolve()
    helper = r / 'FPV-Uhyliant-Update.exe'
    current = r / 'app' / 'current' / 'FPV-Uhyliant.exe'
    # The launcher is not required: one an antivirus took away is put back from the package (refresh_update_helper).
    return r if helper.is_file() and current.is_file() else None


UPDATE_VALIDATION_MESSAGES = {
    'Версія оновлення має некоректний формат': 'Оновлення містить некоректну версію. Його перевірку зупинено.',
    'Некоректний HTTPS URL для маніфесту': 'Не вдалося перевірити захищене посилання на оновлення.',
    'Некоректний HTTPS URL для пакета': 'Не вдалося перевірити захищене посилання на оновлення.',
    'Маніфест має некоректний формат': 'Не вдалося прочитати інформацію про оновлення. Спробуйте ще раз пізніше.',
    'Недовірений підпис маніфесту': 'Не вдалося підтвердити джерело оновлення. Завантаження зупинено.',
    'Маніфест не містить опис пакета': 'В інформації про оновлення бракує потрібних даних. Спробуйте пізніше.',
    'Некоректне ім’я файла пакета': 'Назва файла оновлення не пройшла перевірку. Завантаження зупинено.',
    'Некоректний SHA-256 пакета': 'Файл оновлення не пройшов перевірку цілісності. Завантаження зупинено.',
    'Підпис маніфесту не пройшов перевірку': 'Не вдалося підтвердити джерело оновлення. Завантаження зупинено.',
    'Некоректний стан завантаженого оновлення': 'Дані завантаженого оновлення пошкоджені. Завантажте його ще раз.',
    'Пакет оновлення знаходиться поза каталогом оновлень': 'Файл оновлення знаходиться у непідтримуваній папці. Встановлення зупинено.',
    'Пакет оновлення має бути безпосередньо в каталозі оновлень': 'Файл оновлення знаходиться у непідтримуваній папці. Встановлення зупинено.',
    'Некоректний SHA-256 у стані готовності': 'Файл оновлення не пройшов перевірку цілісності. Встановлення зупинено.',
    'Завантажений пакет змінився після перевірки': 'Файл оновлення змінився після перевірки. Завантажте його ще раз.',
    'Завантажений пакет не відповідає перевіреному маніфесту': 'Файл не відповідає перевіреній версії оновлення. Завантажте його ще раз.',
    'Версія оновлення не новіша за встановлену': 'Ця версія вже встановлена або старіша за встановлену.',
    'Версію оновлення відкликано': 'Цю версію відкликано. Станція чекає на наступну.',
    'SHA-256 пакета не збігається': 'Файл оновлення не пройшов перевірку цілісності. Завантажте його ще раз.',
    'Некоректний стан пакета для staging': 'Не вдалося підготувати оновлення до встановлення. Спробуйте ще раз.',
    'Пакет не пройшов перевірку перед staging': 'Файл оновлення не пройшов перевірку цілісності. Встановлення зупинено.',
    'Пакет змінився під час staging': 'Файл оновлення змінився під час підготовки. Завантажте його ще раз.',
    'Некоректний стан пакета для запуску updater': 'Не вдалося підготувати оновлення до встановлення. Спробуйте ще раз.',
    'Некоректний PID для запуску updater': 'Не вдалося підготувати оновлення до встановлення. Спробуйте ще раз.',
}


def human_update_error(action, error):
    if isinstance(error, RuntimeError):
        return UPDATE_VALIDATION_MESSAGES.get(
            str(error), 'Не вдалося безпечно перевірити оновлення. Операцію зупинено.'
        )
    if isinstance(error, (urllib.error.URLError, TimeoutError, ConnectionError)):
        return (
            'Не вдалося перевірити оновлення. Перевірте мережу і спробуйте ще раз.'
            if action == 'check'
            else 'Не вдалося завантажити оновлення. Перевірте мережу і спробуйте ще раз.'
        )
    if isinstance(error, OSError):
        return 'Не вдалося зберегти оновлення. Перевірте доступ до диска і вільне місце.'
    return 'Не вдалося завершити операцію оновлення. Перевірте мережу і спробуйте ще раз.'


# Old downloaded packages (project audit 2.1.37, theme Г): every update leaves its package behind (hundreds of MB).
# Kept: the package that is ready to install, the one of the installed version (a rollback may need it) and the newest
# KEEP_OLD_PACKAGES others not older than KEEP_PACKAGE_DAYS; everything else, and an abandoned «.part», goes.
KEEP_OLD_PACKAGES = 1
KEEP_PACKAGE_DAYS = 30
PRUNE_MIN_AGE_S = 3600  # a file touched in the last hour may be in use (a download, the helper): never removed


def prune_updates(folder, keep=(), version=None, now=None):
    """Delete old update packages in ``folder``; returns the removed file names. Never raises."""
    removed = []
    try:
        base = Path(folder)
        stamp = time.time() if now is None else now
        version = VERSION if version is None else version
        protected = {Path(k).name for k in keep}
        old = []
        for p in base.iterdir():
            try:
                if not p.is_file() or p.name == 'ready.json' or p.name in protected:
                    continue
                age = stamp - p.stat().st_mtime
                if age < PRUNE_MIN_AGE_S:
                    continue
                if p.name.endswith('.part'):
                    p.unlink()
                    removed.append(p.name)
                elif version and version in p.name:
                    continue
                else:
                    old.append((p.stat().st_mtime, p))
            except OSError:
                continue
        old.sort(key=lambda item: item[0], reverse=True)
        for rank, (mtime, p) in enumerate(old):
            if rank < KEEP_OLD_PACKAGES and stamp - mtime < KEEP_PACKAGE_DAYS * 86400:
                continue
            try:
                p.unlink()
                removed.append(p.name)
            except OSError:
                continue
    except OSError:
        pass
    return removed


def prune_all(root=None):
    ready = ''
    try:
        ready = json.loads((UP / 'ready.json').read_text(encoding='utf-8')).get('package') or ''
    except (OSError, ValueError, TypeError, AttributeError):
        pass
    keep = [ready] if ready else []
    prune_updates(UP, keep)
    if root is not None:
        prune_updates(Path(root) / 'updates', keep)


def ready_on_disk(path, pkg):
    """True when the package of the signed manifest is already downloaded and unchanged (size, then SHA-256)."""
    try:
        if not path.is_file() or ('size' in pkg and path.stat().st_size != pkg['size']):
            return False
        return sha(path).lower() == pkg['sha256'].lower()
    except OSError:
        return False


class W(QThread):
    done = Signal(bool, object)
    progress = Signal(int, str)

    def __init__(self, a, p):
        super().__init__()
        self.a = a
        self.p = p

    def run(self):
        try:
            if self.a == 'check':
                p = self.p
                o = channel_offer(
                    p['channel'], p['stableSeen'], p['failed'], p['withdrawn'], stop=self.isInterruptionRequested
                )
                self.done.emit(True, o)
                return
            o = self.p['m']
            verify(o)
            if o.get('version') in self.p.get('withdrawn', ()):
                raise RuntimeError('Версію оновлення відкликано')
            if not is_newer(o.get('version')):
                raise RuntimeError('Версія оновлення не новіша за встановлену')
            pkg = o['package']
            UP.mkdir(parents=True, exist_ok=True)
            t = UP / pkg['file']
            part = t.with_suffix(t.suffix + '.part')
            part.unlink(missing_ok=True)
            if ready_on_disk(t, pkg):
                # Already here and whole (audit 2.1.48, S15): an update that was not installed yet (the pilot did not
                # restart, or the files were in use) is not downloaded again at every start.
                ready = {'version': o['version'], 'package': str(t), 'sha256': pkg['sha256'].lower()}
                write_json_atomic(UP / 'ready.json', ready)
                self.done.emit(True, ready)
                return
            try:
                with urllib.request.urlopen(pkg['url'], timeout=DOWNLOAD_TIMEOUT) as r, part.open('wb') as f:
                    total = int(r.headers.get('Content-Length') or 0)
                    # Limit: the size signed in the manifest when present, else a hard ceiling (no endless stream).
                    limit = int(pkg.get('size') or MAX_PACKAGE_BYTES)
                    if total > limit:
                        raise RuntimeError('Пакет більший, ніж має бути: завантаження зупинено')
                    n = 0
                    while True:
                        if self.isInterruptionRequested():
                            raise RuntimeError('Завантаження скасовано')
                        b = r.read(524288)
                        if not b:
                            break
                        if n + len(b) > limit:
                            raise RuntimeError('Пакет більший, ніж має бути: завантаження зупинено')
                        if self.isInterruptionRequested():
                            raise RuntimeError('Завантаження скасовано')
                        f.write(b)
                        n += len(b)
                        self.progress.emit(int(n * 100 / total) if total else 0, f'{n // 1048576} МБ')
                digest = sha(part).lower()
                if digest != pkg['sha256'].lower():
                    raise RuntimeError('SHA-256 пакета не збігається')
                os.replace(part, t)
            except Exception:
                part.unlink(missing_ok=True)
                raise
            ready = {'version': o['version'], 'package': str(t), 'sha256': digest}
            write_json_atomic(UP / 'ready.json', ready)
            self.done.emit(True, ready)
        except Exception as e:
            self.done.emit(False, human_update_error(self.a, e))


def refresh_update_helper(root):
    """Put the update helper and the launcher shipped inside this version next to the installed program.

    The installer puts them beside app/current; an update replaces only app/current, so without this the tools
    of the first installed version would run forever. Each package carries both (exe + its folder); the running
    version copies them out: the helper is not running now; a running launcher is renamed aside (the next
    update finishes it). A launcher an antivirus took away comes back (owner, 2026-12-06).
    """
    if root is None:
        return False
    import tool_refresh

    helper = tool_refresh.refresh_tool(root, tool_refresh.HELPER, VERSION)
    launcher = tool_refresh.refresh_tool(root, tool_refresh.LAUNCHER, VERSION)
    return helper or launcher


def exit_for_update(delay=8.0, sleep=time.sleep, end=os._exit):
    """The update helper waits for this process to end. A normal quit is asked first; if
    something hangs while closing (a stream, a device, a thread), the process ends anyway."""

    def work():
        sleep(delay)
        end(0)

    thread = threading.Thread(target=work, name='exit-for-update', daemon=True)
    thread.start()
    return thread


class Updater(QObject):
    changed = Signal()
    progressChanged = Signal()

    def __init__(self, root=None, guard=None, network=True, settings=None):
        super().__init__()
        self.network = network
        self.root = validate_install_root(root)
        refresh_update_helper(self.root)
        self.guard = guard or (lambda: (True, ''))
        self.url = DEFAULT
        self.state = 'idle'
        self.status = 'Готово'
        self.available = ''
        self.notes = []
        self.p = 0
        self.m = {}
        self.w = None
        # The lowest version allowed to fly, from the last signed manifest; kept, so it holds offline too.
        self.settings = settings
        self.min_version = self._stored_min()
        # Withdrawn versions from the signed manifests: remembered, so a stale copy of a bad release is refused too.
        self.withdrawn = self._stored_withdrawn()
        self.skipped = ''
        # A new version downloads by itself (owner 2026-12-10: no «Завантажити»), never in flight: the screen says
        # when a flight starts and ends (setFlying); the pilot only presses «Перезапустити й оновити».
        self._flying = False

    @Property(str, constant=True)
    def currentVersion(self):
        return VERSION

    def _stored_min(self):
        if self.settings is None:
            return ''
        value = str(self.settings.value('update/minVersion', '') or '')
        try:
            vt(value)
            return value
        except Exception:
            return ''

    def _setting(self, key, default=''):
        return default if self.settings is None else self.settings.value(key, default)

    def _store(self, key, value):
        if self.settings is not None:
            self.settings.setValue(key, value)

    def _stored_withdrawn(self):
        try:
            return sorted(
                withdrawn_versions([], json.loads(str(self._setting('update/withdrawn', '') or '[]'))), key=vt
            )
        except Exception:
            return []

    @Property(bool, notify=changed)
    def testChannel(self):
        """«Отримувати тестові версії»: this station also takes builds not yet promoted to stable."""
        return str(self._setting('update/channel', '') or '') == TEST

    @Slot(bool)
    def setTestChannel(self, on):
        if bool(on) == self.testChannel:
            return
        self._store('update/channel', TEST if on else STABLE)
        self.changed.emit()
        self.check()

    @Property(str, notify=changed)
    def skippedVersion(self):
        """The version this PC rolled back from and is not offered again (until a newer one appears)."""
        return self.skipped

    @Property(bool, notify=changed)
    def updateRequired(self):
        """This version may not fly: the signed manifest says stations below minVersion must update."""
        try:
            return bool(self.min_version) and vt(VERSION) < vt(self.min_version)
        except Exception:
            return False

    @Property(str, notify=changed)
    def requiredVersion(self):
        return self.min_version if self.updateRequired else ''

    @Property(str, notify=changed)
    def updateState(self):
        return self.state

    @Property(str, notify=changed)
    def updateStatus(self):
        return self.status

    @Property(str, notify=changed)
    def availableVersion(self):
        return self.available

    @Property('QStringList', notify=changed)
    def releaseNotes(self):
        return self.notes

    @Property(int, notify=progressChanged)
    def progress(self):
        return self.p

    @Property(bool, notify=changed)
    def busy(self):
        return self.w is not None and self.w.isRunning()

    @Property(bool, notify=changed)
    def installReady(self):
        return self.state == 'ready' and self.root is not None

    @Slot()
    def check(self):
        if not self.network:
            self.state = 'idle'
            self.status = 'Перевірку оновлень вимкнено в цьому режимі'
            self.changed.emit()
            return
        self._start(
            'check',
            {
                'channel': TEST if self.testChannel else STABLE,
                'stableSeen': str(self._setting('update/stableSeen', '') or '') == '1',
                'failed': failed_version(self.root),
                'withdrawn': list(self.withdrawn),
            },
            'Перевірка підписаного маніфесту',
        )

    def shutdown(self, timeout_ms=3000):
        """Stop a running check/download before the application exits.

        A QThread destroyed while still running aborts the whole process, so the
        worker is asked to stop and given a bounded time to finish.
        """
        w = self.w
        if w is None or not w.isRunning():
            return True
        w.requestInterruption()
        return w.wait(timeout_ms)

    def stopped(self):
        """False while a check/download is still running (blocked in the network): the station then
        ends its process directly instead of letting Python destroy a running QThread (a crash)."""
        return self.w is None or not self.w.isRunning()

    @Slot(bool)
    def setFlying(self, on):
        self._flying = bool(on)
        w = self.w
        if self._flying and w is not None and w.a == 'download' and w.isRunning():
            # The flight starts while a package comes down: stop it (the station must not compete with the video
            # for the network and the CPU); it starts again by itself after the flight (_done, _auto_download).
            w.paused_for_flight = True
            w.requestInterruption()
        self._auto_download()

    def _auto_download(self):
        if self.state == 'available' and not self._flying and not self.busy and self.network:
            self.download()

    @Slot()
    def download(self):
        # Only a version above the installed one: never the same or an older one again (a retry
        # after an error used to reinstall whatever the last check had seen).
        if self.m and is_newer(self.m.get('version')) and self.m.get('version') not in self.withdrawn:
            self._start('download', {'m': self.m, 'withdrawn': list(self.withdrawn)}, 'Завантаження пакета')

    @Slot()
    def install(self):
        ok, why = self.guard()
        decision = install_decision(self.busy, ok, self.installReady)
        if decision == 'busy':
            self.status = 'Дочекайтеся завершення поточної операції'
            self.changed.emit()
            return
        if decision == 'blocked':
            self.state = 'blocked'
            self.status = why
            self.changed.emit()
            return
        if decision == 'unavailable':
            self.state = 'error'
            self.status = (
                'Компонент оновлення недоступний: запустіть встановлену програму через FPV-Uhyliant-Launcher.exe'
            )
            self.changed.emit()
            return
        try:
            ready = load_ready(self.m)
            if not is_newer(ready['version']):
                raise RuntimeError('Версія оновлення не новіша за встановлену')
            if ready['version'] in self.withdrawn:
                raise RuntimeError('Версію оновлення відкликано')
            r = stage_ready_package(self.root, ready)
            args = helper_args(self.root / 'FPV-Uhyliant-Update.exe', self.root, r, os.getpid())
            subprocess.Popen(args, cwd=self.root, creationflags=getattr(subprocess, 'DETACHED_PROCESS', 0))
        except RuntimeError as e:
            self.state = 'error'
            self.status = human_update_error('install', e)
            self.changed.emit()
            return
        except (OSError, ValueError) as e:
            self.state = 'error'
            self.status = human_update_error('install', e)
            self.changed.emit()
            return
        self.state = 'installing'
        self.status = 'Встановлення оновлення розпочато'
        self.changed.emit()
        QTimer.singleShot(300, QCoreApplication.quit)
        exit_for_update()

    def _start(self, a, p, s):
        if self.busy:
            self.status = 'Операція оновлення вже виконується'
            self.changed.emit()
            return
        self.state = a
        self.status = s
        self.p = 0
        self.changed.emit()
        self.progressChanged.emit()
        w = W(a, p)
        self.w = w
        w.progress.connect(self._prog)
        w.done.connect(lambda ok, d, current=w: self._done(a, current, ok, d))
        w.finished.connect(lambda current=w: self._finished(current))
        w.start()

    def _prog(self, p, s):
        self.p = p
        self.status = s
        self.progressChanged.emit()
        self.changed.emit()

    def _done(self, a, w, ok, d):
        if w is not self.w:
            return
        if not ok and a == 'download' and getattr(w, 'paused_for_flight', False):
            self.state = 'available'
            self.status = 'Завантаження оновлення відкладено до кінця польоту'
            self.p = 0
            self.progressChanged.emit()
        elif not ok:
            self.state = 'error'
            self.status = str(d)
        elif a == 'check':
            if 'offer' in d:  # channel_offer: what the channel holds for this station
                self.withdrawn = list(d.get('withdrawn') or [])
                self.skipped = d.get('skipped') or ''
                self._store('update/withdrawn', json.dumps(self.withdrawn))
                if d.get('stableSeen'):
                    self._store('update/stableSeen', '1')
                d = d['offer'] or {}
            newer = is_newer(d.get('version'))
            self.m = d if newer else {}
            self.available = d['version'] if newer else ''
            self.skipped = self.skipped if not newer else ''
            self.notes = d.get('releaseNotes', []) if newer else []
            minimum = d.get('minVersion') or ''
            try:
                vt(minimum) if minimum else None
            except Exception:
                minimum = ''
            self.min_version = minimum
            if self.settings is not None:
                self.settings.setValue('update/minVersion', minimum)
            self.state = 'available' if newer else 'current'
            self.status = 'Оновлення доступне' if self.state == 'available' else 'Версія актуальна'
        else:
            self.state = 'ready'
            self.status = 'Пакет перевірено і готовий до встановлення'
            prune_all(self.root)
        self.changed.emit()

    def _finished(self, w):
        if w is self.w:
            self.w = None
        w.deleteLater()
        self.changed.emit()
        self._auto_download()
