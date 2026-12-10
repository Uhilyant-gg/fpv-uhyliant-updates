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

    # The station reads the public releases repository first; the old source repository is a fall-back.
    assert ue.SOURCES[0] == ue.PUBLIC_DEFAULT and ue.DEFAULT in ue.SOURCES
    manifests = {
        ue.PUBLIC_DEFAULT: {"version": "2.0.31", "package": {"url": "https://public/pkg.zip"}},
        ue.DEFAULT: {"version": "2.0.31", "package": {"url": "https://old/pkg.zip"}},
    }
    best = ue.newest_manifest(
        list(ue.SOURCES),
        fetch=lambda u: dict(manifests[u]) if u in manifests else (_ for _ in ()).throw(OSError("404")),
        check=lambda o: None,
    )
    assert best["package"]["url"] == "https://public/pkg.zip", "same version: the public copy wins"

    # Before the public repo carries a release it 404s; the station still updates from the old source.
    only_old = {ue.DEFAULT: {"version": "2.0.31", "package": {"url": "https://old/pkg.zip"}}}
    best = ue.newest_manifest(
        list(ue.SOURCES),
        fetch=lambda u: dict(only_old[u]) if u in only_old else (_ for _ in ()).throw(OSError("404")),
        check=lambda o: None,
    )
    assert best["package"]["url"] == "https://old/pkg.zip"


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
