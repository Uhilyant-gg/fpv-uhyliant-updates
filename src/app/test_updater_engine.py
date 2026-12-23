import hashlib, json, tempfile, unittest
from pathlib import Path
import updater_engine


class Tests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.original = updater_engine.UP
        self.original_version = updater_engine.VERSION
        updater_engine.UP = self.root
        updater_engine.VERSION = '2.0.10'  # the package in these tests (2.0.11) is newer
        self.payload = self.root / 'package.zip'
        self.payload.write_bytes(b'payload')
        self.digest = hashlib.sha256(b'payload').hexdigest()
        self.manifest = {'version': '2.0.11', 'package': {'file': 'package.zip', 'sha256': self.digest}}
        (self.root / 'ready.json').write_text(
            json.dumps({'version': '2.0.11', 'package': str(self.payload), 'sha256': self.digest}), encoding='utf-8'
        )

    def tearDown(self):
        updater_engine.UP = self.original
        updater_engine.VERSION = self.original_version
        self.temp.cleanup()

    def installed_root(self):
        root = self.root / 'install'
        (root / 'app' / 'current').mkdir(parents=True)
        for path in (
            root / 'FPV-Uhyliant-Update.exe',
            root / 'FPV-Uhyliant-Launcher.exe',
            root / 'app' / 'current' / 'FPV-Uhyliant.exe',
        ):
            path.write_bytes(b'installed')
        return root

    def test_ready_state_binds_version_file_and_digest(self):
        self.assertEqual(updater_engine.load_ready(self.manifest)['sha256'], self.digest)

    def test_rejects_changed_package_after_download(self):
        self.payload.write_bytes(b'tampered')
        self.assertRaises(RuntimeError, updater_engine.load_ready, self.manifest)

    def test_rejects_manifest_version_or_digest_mismatch(self):
        bad = dict(self.manifest)
        bad['version'] = '2.0.12'
        self.assertRaises(RuntimeError, updater_engine.load_ready, bad)
        bad = {'version': '2.0.11', 'package': {'file': 'package.zip', 'sha256': '0' * 64}}
        self.assertRaises(RuntimeError, updater_engine.load_ready, bad)

    def test_rejects_extra_ready_fields(self):
        (self.root / 'ready.json').write_text(
            json.dumps({'version': '2.0.11', 'package': str(self.payload), 'sha256': self.digest, 'trusted': True})
        )
        self.assertRaises(RuntimeError, updater_engine.load_ready, self.manifest)

    def test_rejects_ready_package_outside_updates_directory(self):
        outside = self.root.parent / (self.root.name + '-outside.zip')
        outside.write_bytes(b'payload')
        try:
            (self.root / 'ready.json').write_text(
                json.dumps({'version': '2.0.11', 'package': str(outside), 'sha256': self.digest}), encoding='utf-8'
            )
            self.assertRaises(RuntimeError, updater_engine.load_ready, self.manifest)
        finally:
            outside.unlink(missing_ok=True)

    def test_rejects_ready_package_in_nested_updates_directory(self):
        nested = self.root / 'nested'
        nested.mkdir()
        package = nested / 'package.zip'
        package.write_bytes(b'payload')
        (self.root / 'ready.json').write_text(
            json.dumps({'version': '2.0.11', 'package': str(package), 'sha256': self.digest}), encoding='utf-8'
        )
        self.assertRaises(RuntimeError, updater_engine.load_ready, self.manifest)

    def test_install_root_requires_full_installed_layout(self):
        install = self.root / 'install'
        install.mkdir()
        self.assertIsNone(updater_engine.validate_install_root(install))
        (install / 'FPV-Uhyliant-Update.exe').write_bytes(b'')
        (install / 'FPV-Uhyliant-Launcher.exe').write_bytes(b'')
        (install / 'app' / 'current').mkdir(parents=True)
        (install / 'app' / 'current' / 'FPV-Uhyliant.exe').write_bytes(b'')
        self.assertEqual(updater_engine.validate_install_root(install), install.resolve())

    def test_update_errors_hide_transport_and_filesystem_details(self):
        import urllib.error

        for action, message in (
            ('check', 'Не вдалося перевірити оновлення'),
            ('download', 'Не вдалося завантажити оновлення'),
        ):
            text = updater_engine.human_update_error(
                action, urllib.error.URLError('socket error at https://example.invalid')
            )
            self.assertIn(message, text)
            self.assertNotIn('socket error', text)
            self.assertNotIn('https://', text)
        self.assertIn(
            'доступ до диска', updater_engine.human_update_error('download', OSError('C:\\\\private\\\\updates'))
        )

    def test_update_validation_errors_do_not_echo_external_or_raw_details(self):
        with self.assertRaises(RuntimeError) as caught:
            updater_engine.vt('https://private.invalid/version')
        message = updater_engine.human_update_error('check', caught.exception)
        self.assertIn('некоректну версію', message)
        self.assertNotIn('private.invalid', message)
        raw = updater_engine.human_update_error('check', RuntimeError('socket error at C:\\private\\updates'))
        self.assertIn('Операцію зупинено', raw)
        self.assertNotIn('socket error', raw)
        self.assertNotIn('private', raw)

    def test_install_validation_failure_hides_exception_details(self):
        from unittest.mock import patch

        updater = updater_engine.Updater(self.installed_root(), guard=lambda: (True, ''))
        updater.state = 'ready'
        with (
            patch(
                'updater_engine.load_ready',
                return_value={'version': '2.0.11', 'package': 'package.zip', 'sha256': self.digest},
            ),
            patch(
                'updater_engine.stage_ready_package', side_effect=RuntimeError('socket error at C:\\private\\updates')
            ),
        ):
            updater.install()
        self.assertEqual(updater.updateState, 'error')
        self.assertIn('Операцію зупинено', updater.updateStatus)
        self.assertNotIn('socket error', updater.updateStatus)
        self.assertNotIn('private', updater.updateStatus)

    def test_successful_install_handoff_is_reported_as_installing(self):
        from unittest.mock import patch

        ready = {'version': '2.0.11', 'package': 'package.zip', 'sha256': self.digest}
        updater = updater_engine.Updater(self.installed_root(), guard=lambda: (True, ''))
        updater.state = 'ready'
        with (
            patch('updater_engine.load_ready', return_value=ready),
            patch('updater_engine.stage_ready_package', return_value=ready),
            patch('updater_engine.subprocess.Popen'),
            patch('updater_engine.QTimer.singleShot'),
            patch('updater_engine.exit_for_update') as exit_for_update,
        ):
            updater.install()
        self.assertEqual(updater.updateState, 'installing')
        exit_for_update.assert_called_once_with()
        self.assertIn('розпочато', updater.updateStatus)


if __name__ == '__main__':
    unittest.main()


def test_the_newest_signed_manifest_wins_and_a_dead_source_does_not_stop_the_check():
    import updater_engine as ue

    sources = {
        "https://pages/test/release.json": {"version": "2.0.10"},
        "https://raw/test/release.json": {"version": "2.0.20"},
        "https://dead/test/release.json": None,
    }

    def fetch(url):
        if sources[url] is None:
            raise OSError("offline")
        return dict(sources[url])

    def check(o):
        if o.get("version") == "9.9.9":
            raise RuntimeError("Підпис маніфесту не пройшов перевірку")

    best = ue.newest_manifest(list(sources), fetch=fetch, check=check)
    assert best["version"] == "2.0.20"
    sources["https://raw/test/release.json"] = {"version": "9.9.9"}  # badly signed: never chosen
    assert ue.newest_manifest(list(sources), fetch=fetch, check=check)["version"] == "2.0.10"
    try:
        ue.newest_manifest(["https://dead/test/release.json"], fetch=fetch, check=check)
    except OSError:
        pass
    else:
        raise AssertionError("no source at all is an error")


class ExitForUpdateTests(unittest.TestCase):
    def test_the_process_ends_even_if_closing_hangs(self):
        slept, ended = [], []
        updater_engine.exit_for_update(delay=8.0, sleep=slept.append, end=ended.append).join(2)
        self.assertEqual(slept, [8.0])
        self.assertEqual(ended, [0])


def test_the_manifest_address_changes_each_time_so_caches_do_not_hide_a_release():
    url = 'https://example.github.io/x/release.json'
    assert updater_engine.fresh_url(url, now=100) == url + '?t=100'
    assert updater_engine.fresh_url(url + '?a=1', now=5) == url + '?a=1&t=5'


def test_the_public_releases_source_is_preferred_on_a_version_tie():
    import updater_engine as ue

    # The station reads the page of the public releases repository first, then the same file from its repository.
    assert ue.SOURCES == (ue.PUBLIC_DEFAULT, ue.PUBLIC_MIRROR)
    manifests = {
        ue.PUBLIC_DEFAULT: {"version": "2.0.31", "package": {"url": "https://public/pkg.zip"}},
        ue.PUBLIC_MIRROR: {"version": "2.0.31", "package": {"url": "https://mirror/pkg.zip"}},
    }
    best = ue.newest_manifest(
        list(ue.SOURCES),
        fetch=lambda u: dict(manifests[u]),
        check=lambda o: None,
    )
    assert best["package"]["url"] == "https://public/pkg.zip", "same version: the page wins"


def test_updates_come_only_from_the_releases_repository():
    import updater_engine as ue

    # The source repository no longer publishes a manifest (its old page still serves a stale one): never asked.
    asked = []

    def fetch(url):
        asked.append(url)
        raise OSError("404")

    try:
        ue.channel_offer(ue.TEST, fetch=fetch, check=lambda o: None)
    except Exception:
        pass
    assert asked and all("/fpv-uhyliant-releases/" in u for u in asked), asked
    assert all("/fpv-uhyliant-releases/" in u for u in ue.SOURCES + ue.STABLE_SOURCES)
    assert "fpv-uhyliant-updates" not in Path(ue.__file__).read_text(encoding="utf-8")
    assert not hasattr(ue, "DEFAULT") and not hasattr(ue, "MIRROR")


class Settings:
    def __init__(self):
        self.values = {}

    def value(self, key, default=None):
        return self.values.get(key, default)

    def setValue(self, key, value):
        self.values[key] = value


def test_an_older_station_must_update_before_flying_and_remembers_it_offline():
    from version import VERSION

    major, minor, patch = (int(x) for x in VERSION.split('-')[0].split('.'))
    newer = f'{major}.{minor}.{patch + 1}'
    settings = Settings()
    up = updater_engine.Updater(None, network=False, settings=settings)
    assert not up.updateRequired
    up.w = 'worker'
    up._done('check', 'worker', True, {'version': newer, 'minVersion': newer, 'releaseNotes': []})
    assert up.updateRequired and up.requiredVersion == newer
    again = updater_engine.Updater(None, network=False, settings=settings)
    assert again.updateRequired, "known without the internet"
    up._done('check', 'worker', True, {'version': newer, 'minVersion': VERSION, 'releaseNotes': []})
    assert not up.updateRequired, "this version is the minimum: it may fly"
    up._done('check', 'worker', True, {'version': newer, 'minVersion': 'bad', 'releaseNotes': []})
    assert not up.updateRequired


def test_only_a_newer_version_is_offered_downloaded_or_installed(monkeypatch):
    from version import VERSION

    major, minor, patch = (int(x) for x in VERSION.split('-')[0].split('.'))
    newer = f'{major}.{minor}.{patch + 1}'
    up = updater_engine.Updater(None, network=False)
    started = []
    monkeypatch.setattr(up, '_start', lambda *a: started.append(a))
    up.w = 'worker'
    up._done('check', 'worker', True, {'version': VERSION, 'releaseNotes': ['x']})
    assert up.updateState == 'current' and up.availableVersion == '' and up.m == {} and up.releaseNotes == []
    up.download()
    assert started == [], 'the same version is never downloaded again'
    up.m = {'version': VERSION}  # as an older build kept it after a check
    up.download()
    assert started == []
    up._done('check', 'worker', True, {'version': newer, 'releaseNotes': []})
    assert up.updateState == 'available' and up.availableVersion == newer
    up._done('download', 'worker', False, 'Не вдалося завантажити оновлення.')
    assert up.updateState == 'error' and up.availableVersion == newer, 'a retry downloads the newer one'
    up.download()
    assert len(started) == 1 and started[0][1]['m']['version'] == newer


def test_installing_a_ready_package_that_is_not_newer_is_refused(monkeypatch, tmp_path):
    from version import VERSION

    root = tmp_path / 'install'
    (root / 'app' / 'current').mkdir(parents=True)
    for path in (
        root / 'FPV-Uhyliant-Update.exe',
        root / 'FPV-Uhyliant-Launcher.exe',
        root / 'app/current/FPV-Uhyliant.exe',
    ):
        path.write_bytes(b'x')
    up = updater_engine.Updater(root, guard=lambda: (True, ''))
    up.state = 'ready'
    staged = []
    monkeypatch.setattr(
        updater_engine, 'load_ready', lambda m: {'version': VERSION, 'package': 'p', 'sha256': '0' * 64}
    )
    monkeypatch.setattr(updater_engine, 'stage_ready_package', lambda *a: staged.append(a))
    up.install()
    assert up.updateState == 'error' and staged == []


def test_a_check_stops_between_sources_when_the_station_closes():
    seen = []

    def fetch(url):
        seen.append(url)
        raise OSError('dead')

    try:
        updater_engine.newest_manifest(['https://a/x', 'https://b/x'], fetch=fetch, stop=lambda: bool(seen))
    except RuntimeError:
        pass
    assert seen == ['https://a/x']
    assert updater_engine.FETCH_TIMEOUT <= 10 and updater_engine.DOWNLOAD_TIMEOUT <= 30


def test_a_new_version_downloads_by_itself_but_never_in_flight(monkeypatch):
    """Owner 2026-12-10: no «Завантажити»: a newer version is downloaded by itself, never while flying."""
    from version import VERSION

    major, minor, patch = (int(x) for x in VERSION.split('-')[0].split('.'))
    newer = f'{major}.{minor}.{patch + 1}'
    up = updater_engine.Updater(None, network=True)
    started = []
    monkeypatch.setattr(up, '_start', lambda *a: started.append(a[0]))
    up.setFlying(True)
    up.w = 'worker'
    up._done('check', 'worker', True, {'version': newer, 'releaseNotes': []})
    up.w = None
    up._auto_download()
    assert up.updateState == 'available' and started == [], 'in flight: waits'
    up.setFlying(False)
    assert started == ['download'], 'the flight ended: downloads by itself'


# --- channels, withdrawn versions, the version this PC rolled back from (project audit 2.1.37) -----------------------


def _served(by_url):
    def fetch(url):
        if url not in by_url:
            raise OSError('404')
        return dict(by_url[url])

    return fetch


def _m(version, channel, **extra):
    return {'version': version, 'channel': channel, 'package': {'url': 'https://x/' + version}, **extra}


def _offer(by_url, channel='stable', **kw):
    return updater_engine.channel_offer(channel, fetch=_served(by_url), check=lambda o: None, **kw)


def test_a_station_follows_stable_and_only_a_test_station_gets_test_builds():
    ue = updater_engine
    stable, test = ue.STABLE_SOURCES[0], ue.SOURCES[0]
    assert '/stable/release.json' in stable and all('/test/' not in u for u in ue.STABLE_SOURCES)
    both = {stable: _m('2.1.37', 'stable'), test: _m('2.1.40', 'test')}
    got = _offer(both)
    assert got['offer']['version'] == '2.1.37' and got['channel'] == 'stable' and got['stableSeen']
    assert _offer(both, channel='test')['offer']['version'] == '2.1.40'
    # A test build served at the stable address is not a stable build.
    wrong = {stable: _m('2.1.40', 'test')}
    try:
        _offer(wrong, stable_seen=True)
    except RuntimeError:
        pass
    else:
        raise AssertionError('a test manifest was taken for a stable one')


def test_until_the_first_stable_build_exists_stations_keep_updating_from_test():
    ue = updater_engine
    only_test = {ue.SOURCES[0]: _m('2.1.40', 'test')}
    got = _offer(only_test)
    assert got['offer']['version'] == '2.1.40' and got['channel'] == 'test' and not got['stableSeen']
    # Once a stable build was seen, a dead stable address never sends the station back to test builds.
    try:
        _offer(only_test, stable_seen=True)
    except OSError:
        pass
    else:
        raise AssertionError('fell back to the test channel after stable existed')


def test_a_withdrawn_version_is_never_offered_and_the_newest_good_one_is():
    ue = updater_engine
    fresh, stale = ue.STABLE_SOURCES[0], ue.STABLE_SOURCES[1]
    # One source already says 2.1.38 is withdrawn; the other still serves the old 2.1.38 manifest.
    served = {fresh: _m('2.1.37', 'stable', withdrawn=['2.1.38', 'junk', 5]), stale: _m('2.1.38', 'stable')}
    got = _offer(served)
    assert got['offer']['version'] == '2.1.37' and got['withdrawn'] == ['2.1.38']
    # Only the stale source answers: the remembered list still refuses it.
    got = _offer({stale: _m('2.1.38', 'stable')}, known=['2.1.38'])
    assert got['offer'] is None and got['withdrawn'] == ['2.1.38']


def test_the_version_this_pc_rolled_back_from_is_skipped_until_a_newer_one(monkeypatch, tmp_path):
    ue = updater_engine
    monkeypatch.setattr(ue, 'VERSION', '2.1.37')
    url = ue.STABLE_SOURCES[0]
    got = _offer({url: _m('2.1.38', 'stable')}, failed='2.1.38')
    assert got['offer'] is None and got['skipped'] == '2.1.38'
    got = _offer({url: _m('2.1.39', 'stable')}, failed='2.1.38')
    assert got['offer']['version'] == '2.1.39' and got['skipped'] == ''
    # A station that may not fly without it is still offered it (otherwise it would stay grounded).
    got = _offer({url: _m('2.1.38', 'stable', minVersion='2.1.38')}, failed='2.1.38')
    assert got['offer']['version'] == '2.1.38'
    # The launcher's record is what is read.
    assert ue.failed_version(None) == '' and ue.failed_version(tmp_path) == ''
    (tmp_path / 'app').mkdir()
    state = {'current': '2.1.37', 'failedVersion': '2.1.38', 'pendingStartup': False}
    (tmp_path / 'app' / 'launcher-state.json').write_text(json.dumps(state), encoding='utf-8')
    assert ue.failed_version(tmp_path) == '2.1.38'
    (tmp_path / 'app' / 'launcher-state.json').write_text('{"failedVersion": "../x"}', encoding='utf-8')
    assert ue.failed_version(tmp_path) == ''


def test_the_station_remembers_withdrawn_versions_and_refuses_to_download_them(monkeypatch):
    from version import VERSION

    major, minor, patch = (int(x) for x in VERSION.split('-')[0].split('.'))
    bad, good = f'{major}.{minor}.{patch + 2}', f'{major}.{minor}.{patch + 1}'
    settings = Settings()
    up = updater_engine.Updater(None, network=False, settings=settings)
    started = []
    monkeypatch.setattr(up, '_start', lambda a, p, s: started.append((a, p)))
    up.w = 'worker'
    offer = {'offer': None, 'withdrawn': [bad], 'channel': 'stable', 'stableSeen': True, 'skipped': good}
    up._done('check', 'worker', True, offer)
    assert up.updateState == 'current' and up.availableVersion == '' and up.skippedVersion == good
    assert settings.values['update/stableSeen'] == '1'
    again = updater_engine.Updater(None, network=False, settings=settings)
    assert again.withdrawn == [bad], 'kept for the next start'
    again.m = {'version': bad}
    monkeypatch.setattr(again, '_start', lambda a, p, s: started.append((a, p)))
    again.download()
    assert started == [], 'a withdrawn version is not downloaded'
    again.m = {'version': good}
    again.download()
    assert [a for a, _ in started] == ['download']


def test_test_versions_are_a_switch_of_this_station(monkeypatch):
    settings = Settings()
    up = updater_engine.Updater(None, network=True, settings=settings)
    started = []
    monkeypatch.setattr(up, '_start', lambda a, p, s: started.append((a, p)))
    assert not up.testChannel
    up.check()
    assert started[-1][1]['channel'] == 'stable'
    up.setTestChannel(True)
    assert up.testChannel and started[-1][1]['channel'] == 'test', 'checked again at once'
    assert updater_engine.Updater(None, network=False, settings=settings).testChannel


def test_a_flight_start_stops_a_running_download_and_it_resumes_after(monkeypatch):
    """Project audit 2.1.37 (Г): the station never competes with the video; the package comes again after the flight."""
    from version import VERSION

    major, minor, patch = (int(x) for x in VERSION.split('-')[0].split('.'))
    up = updater_engine.Updater(None, network=True)
    up.m = {'version': f'{major}.{minor}.{patch + 1}'}
    up.state = 'download'
    asked = []

    class Running:
        a = 'download'

        def isRunning(self):
            return True

        def requestInterruption(self):
            asked.append(1)

    worker = Running()
    up.w = worker
    up.setFlying(True)
    assert asked == [1] and worker.paused_for_flight
    up._done('download', worker, False, 'Не вдалося безпечно перевірити оновлення.')
    assert up.updateState == 'available' and 'польоту' in up.updateStatus
    started = []
    monkeypatch.setattr(up, '_start', lambda *a: started.append(a[0]))
    up.w = None
    up.setFlying(False)
    assert started == ['download']


def test_a_flight_start_leaves_a_check_alone():
    up = updater_engine.Updater(None, network=True)
    asked = []

    class Check:
        a = 'check'

        def isRunning(self):
            return True

        def requestInterruption(self):
            asked.append(1)

    up.w = Check()
    up.setFlying(True)
    assert asked == []
    up.w = None


def test_old_packages_are_pruned_but_the_ready_and_the_installed_one_stay(tmp_path):
    import os

    now = 10_000_000.0
    day = 86400

    def make(name, age):
        p = tmp_path / name
        p.write_bytes(b'x')
        os.utime(p, (now - age, now - age))
        return p

    make('ready.json', 90 * day)
    make('pkg-2.1.40.zip', 2 * 3600)  # the ready one
    make('pkg-2.1.37.zip', 60 * day)  # the installed version: stays
    make('pkg-2.1.36.zip', 3 * day)  # newest of the others: stays
    make('pkg-2.1.35.zip', 4 * day)  # older: goes
    make('pkg-2.1.30.zip', 80 * day)  # goes
    make('pkg-2.1.41.zip.part', 5 * 3600)  # abandoned: goes
    make('pkg-2.1.42.zip.part', 60)  # maybe downloading now: stays
    removed = updater_engine.prune_updates(tmp_path, keep=[str(tmp_path / 'pkg-2.1.40.zip')], version='2.1.37', now=now)
    assert sorted(removed) == ['pkg-2.1.30.zip', 'pkg-2.1.35.zip', 'pkg-2.1.41.zip.part']
    assert sorted(p.name for p in tmp_path.iterdir()) == [
        'pkg-2.1.36.zip',
        'pkg-2.1.37.zip',
        'pkg-2.1.40.zip',
        'pkg-2.1.42.zip.part',
        'ready.json',
    ]
    assert updater_engine.prune_updates(tmp_path / 'missing', now=now) == []


def test_a_package_that_is_already_downloaded_is_not_downloaded_again(monkeypatch, tmp_path):
    """Audit 2.1.48, S15: a ready update came down again at every start (mobile or Starlink traffic)."""
    import hashlib
    from version import VERSION

    major, minor, patch = (int(x) for x in VERSION.split('-')[0].split('.'))
    newer = f'{major}.{minor}.{patch + 1}'
    monkeypatch.setattr(updater_engine, 'UP', tmp_path)
    monkeypatch.setattr(updater_engine, 'verify', lambda o: None)
    body = b'package' * 100
    (tmp_path / 'station.zip').write_bytes(body)
    pkg = {'url': 'https://x/station.zip', 'file': 'station.zip', 'sha256': hashlib.sha256(body).hexdigest().upper()}
    pkg['size'] = len(body)
    asked = []

    def urlopen(*a, **k):
        asked.append(a)
        raise OSError('no network')

    monkeypatch.setattr(updater_engine.urllib.request, 'urlopen', urlopen)
    got = []
    w = updater_engine.W('download', {'m': {'version': newer, 'package': pkg}})
    w.done.connect(lambda ok, d: got.append((ok, d)))
    w.run()
    assert asked == [], 'nothing is fetched'
    assert got == [
        (True, {'version': newer, 'package': str(tmp_path / 'station.zip'), 'sha256': pkg['sha256'].lower()})
    ]
    assert updater_engine.load_ready({'version': newer, 'package': pkg})['version'] == newer
    # a changed or cut file is fetched again
    (tmp_path / 'station.zip').write_bytes(body[:-1] + b'!')
    got.clear()
    w.run()
    assert len(asked) == 1 and got[0][0] is False
