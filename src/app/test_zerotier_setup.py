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


def test_installer_runs_only_after_the_signature_check():
    launched = []
    setup = ZeroTierSetup(
        download=lambda url, target: target.write_bytes(b'msi'),
        verify=lambda p: False,
        launch=launched.append,
        platform='win32',
        run_async=False,
    )
    setup.install()
    assert setup.state == 'failed' and launched == []
    setup = ZeroTierSetup(
        download=lambda url, target: target.write_bytes(b'msi'),
        verify=lambda p: True,
        launch=launched.append,
        platform='win32',
        run_async=False,
    )
    setup.install()
    assert setup.state == 'installing' and len(launched) == 1
    url = urlparse(__import__('zerotier_setup').INSTALLER_URL)
    assert url.scheme == 'https' and url.hostname == 'download.zerotier.com'


def test_not_on_windows_the_site_is_offered():
    setup = ZeroTierSetup(platform='linux', run_async=False)
    assert not setup.canInstall
    setup.install()
    assert setup.state == 'failed'
