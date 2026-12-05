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
    # The real 1.14.2 installer, as Windows gives its signer (owner's 2.0.46 test: refused before).
    real = (
        'E=contact@zerotier.com, CN="ZEROTIER, INC.", O="ZEROTIER, INC.", L=Irvine, S=California, C=US, '
        'SERIALNUMBER=5682807, OID.1.3.6.1.4.1.311.60.2.1.2=Delaware, OID.1.3.6.1.4.1.311.60.2.1.3=US, '
        'OID.2.5.4.15=Private Organization'
    )
    assert signed_by_zerotier('x.msi', Run(real))
    assert not signed_by_zerotier('x.msi', Run('CN="ZEROTIER, INC. FAKE", O="ZEROTIER, INC. FAKE", C=US'))
    assert not signed_by_zerotier('x.msi', Run('CN=x, OU="O=ZEROTIER, INC.", O=Evil'))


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


def test_a_zerotier_without_the_controller_is_replaced_by_1_14_2():
    import zerotier_setup as zs

    seen, urls = [], []
    setup = ZeroTierSetup(
        download=lambda url, target: (urls.append(url), target.write_bytes(b'msi')),
        verify=lambda p: True,
        elevate=lambda msi, token, replace=False: (seen.append(replace), 0)[1],
        platform='win32',
        run_async=False,
        token='t',
    )
    setup.fix('no-controller')
    assert setup.state == 'done' and seen == [True], 'the newer one is removed first'
    assert urls == [zs.INSTALLER_URL] and '/RELEASES/1.14.2/' in zs.INSTALLER_URL


def test_the_replace_flag_reaches_the_elevated_step():
    import json

    from zerotier_setup import ELEVATED_SCRIPT, run_elevated

    seen = {}

    def run(args, **kw):
        seen['env'] = kw['env']
        return type('R', (), {'returncode': 0})()

    run_elevated('a.msi', 't', run=run, replace=True)
    passed = json.loads(seen['env']['FPV_ZT_ARGS'])
    assert passed[passed.index('-Replace') + 1] == '1'
    assert "'/x'" in ELEVATED_SCRIPT and "$Replace -eq '1'" in ELEVATED_SCRIPT
