from urllib.parse import urlparse
from zerotier_setup import ZeroTierSetup, signed_by_zerotier


class Run:
    def __init__(self, out, code=0):
        self.out, self.code = out, code

    def __call__(self, args, **kw):
        assert kw['env']['FPV_ZT_MSI'].endswith('.msi'), 'the path goes through the environment, not the script'
        return type('R', (), {'stdout': self.out, 'returncode': self.code})()


def test_only_a_valid_zerotier_signature_passes():
    assert signed_by_zerotier('x.msi', Run('CN="ZeroTier, Inc.", O="ZeroTier, Inc.", L=Irvine, C=US'))
    assert not signed_by_zerotier('x.msi', Run('INVALID'))
    assert not signed_by_zerotier('x.msi', Run('CN=Someone Else, O=Evil Corp'))
    assert not signed_by_zerotier('x.msi', Run('O=ZeroTier', code=1))


def make(verify=True, code=0, download=None):
    elevated = []

    def elevate(msi, token):
        elevated.append((msi, token))
        return code

    setup = ZeroTierSetup(
        download=download or (lambda url, target: target.write_bytes(b'msi')),
        verify=lambda p: verify,
        elevate=elevate,
        platform='win32',
        run_async=False,
        token='C:/Users/p/AppData/Local/ZeroTier/authtoken.secret',
    )
    return setup, elevated


def test_installer_runs_only_after_the_signature_check():
    setup, elevated = make(verify=False)
    setup.fix('missing')
    assert setup.state == 'failed' and elevated == []
    setup, elevated = make()
    setup.fix('missing')
    assert setup.state == 'done' and len(elevated) == 1
    msi, token = elevated[0]
    assert str(msi).endswith('.msi') and token.endswith('authtoken.secret')
    url = urlparse(__import__('zerotier_setup').INSTALLER_URL)
    assert url.scheme == 'https' and url.hostname == 'download.zerotier.com'


def test_a_stopped_or_closed_zerotier_is_started_without_the_installer():
    downloads = []
    for service in ('stopped', 'no-access'):
        setup, elevated = make(download=lambda url, target: downloads.append(url))
        setup.fix(service)
        assert setup.state == 'done' and elevated[0][0] is None
    assert downloads == []


def test_the_pilot_is_told_what_went_wrong():
    setup, _ = make(code=-1)
    setup.fix('stopped')
    assert setup.state == 'failed' and '«Так»' in setup.message
    setup, _ = make(code=12)
    setup.fix('missing')
    assert setup.state == 'failed' and 'Перезапустіть' in setup.message
    setup, elevated = make(download=lambda url, target: (_ for _ in ()).throw(OSError()))
    setup.fix('missing')
    assert setup.state == 'failed' and elevated == []


def test_the_elevated_step_gets_the_paths_as_arguments():
    import json

    seen = {}

    def run(args, **kw):
        seen['args'], seen['env'] = args, kw['env']
        return type('R', (), {'returncode': 0})()

    from zerotier_setup import run_elevated

    assert run_elevated('C:/Temp/Zero Tier.msi', 'C:/Users/p q/ZeroTier/authtoken.secret', run=run) == 0
    passed = json.loads(seen['env']['FPV_ZT_ARGS'])
    assert '"C:/Temp/Zero Tier.msi"' in passed and '"C:/Users/p q/ZeroTier/authtoken.secret"' in passed
    assert 'RunAs' in seen['args'][-1] and 'Zero Tier' not in seen['args'][-1]


def test_not_on_windows_the_site_is_offered():
    setup = ZeroTierSetup(platform='linux', run_async=False)
    assert not setup.canInstall
    setup.install()
    assert setup.state == 'failed'


def test_the_download_says_who_it_is(monkeypatch, tmp_path):
    # ZeroTier's server answers 403 to Python's default User-Agent.
    import io
    import urllib.request

    import zerotier_setup

    seen = {}

    def urlopen(request, timeout):
        seen['agent'] = request.get_header('User-agent')
        return io.BytesIO(b'msi')

    monkeypatch.setattr(urllib.request, 'urlopen', urlopen)
    zerotier_setup.ZeroTierSetup._http_download(zerotier_setup.INSTALLER_URL, tmp_path / 'z.msi')
    assert seen['agent'].startswith('FPV-Uhyliant/') and (tmp_path / 'z.msi').read_bytes() == b'msi'
