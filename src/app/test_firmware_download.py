"""firmware_download: only the pinned Uhiles image, only from our firmware repository's release, checked by SHA-256."""

import hashlib

import pytest

import firmware_download as fd
import firmware_pin

IMAGE = b"uhiles image " * 100
URL = "https://github.com" + firmware_pin.OWN_RELEASES + "v9.9.9/uhiles.ssc30kq-nor-split.tgz"


@pytest.fixture
def pinned(monkeypatch):
    pin = {"version": "9.9.9-x", "variant": "uhyliant", "url": URL, "size": len(IMAGE)}
    pin["sha256"] = hashlib.sha256(IMAGE).hexdigest()
    monkeypatch.setitem(firmware_pin.OWN, "ssc30kq", pin)
    return pin


class Response:
    def __init__(self, data, url="https://release-assets.githubusercontent.com/x"):
        self.data, self.url, self.headers = data, url, {"Content-Length": str(len(data))}

    def geturl(self):
        return self.url

    def read(self, limit):
        return self.data[:limit]

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_only_our_release_and_githubs_storage_after_redirects():
    assert fd.allowed_url(URL)
    assert not fd.allowed_url("https://github.com/OpenIPC/firmware/releases/download/latest/x.tgz"), "official"
    assert not fd.allowed_url("http://github.com" + firmware_pin.OWN_RELEASES + "x"), "https only"
    assert not fd.allowed_url("https://release-assets.githubusercontent.com/x"), "storage only after a redirect"
    assert fd.allowed_url("https://release-assets.githubusercontent.com/x", final=True)


def test_the_pinned_image_is_downloaded_checked_and_cached(tmp_path, pinned):
    calls = []

    def opener(request, timeout):
        calls.append(request.full_url)
        return Response(IMAGE)

    download = fd.FirmwareDownload(tmp_path, opener=opener)
    path = download.fetch_own("ssc30kq")
    assert open(path, "rb").read() == IMAGE and calls == [URL]
    assert download.fetch_own("ssc30kq") == path and len(calls) == 1, "from the cache the second time"


def test_another_file_or_host_is_refused(tmp_path, pinned):
    with pytest.raises(ValueError, match="SHA-256"):
        fd.FirmwareDownload(tmp_path, opener=lambda r, timeout: Response(b"x" * len(IMAGE))).fetch_own("ssc30kq")
    with pytest.raises(ValueError, match="не на сервер"):
        fd.FirmwareDownload(tmp_path, opener=lambda r, timeout: Response(IMAGE, "https://evil.example/x")).fetch_own(
            "ssc30kq"
        )
    assert not list(tmp_path.glob("*.tgz")) and not list(tmp_path.glob("*.part"))
    with pytest.raises(ValueError, match="ще немає"):
        fd.FirmwareDownload(tmp_path).fetch_own("gk7205v300")


def test_offline_without_a_cached_file_says_it_plainly(tmp_path, pinned):
    def no_internet(request, timeout):
        raise OSError("getaddrinfo failed")

    with pytest.raises(ValueError, match="Немає файлу прошивки .* підключіться до інтернету"):
        fd.FirmwareDownload(tmp_path, opener=no_internet).fetch_own("ssc30kq")


def _write(tmp_path, data):
    path = tmp_path / "fw.tgz"
    path.write_bytes(data)
    return path


def test_verify_download_rejects_everything_but_the_exact_pin(tmp_path, pinned):
    good = _write(tmp_path, IMAGE)
    assert fd.verify_download(good, pinned)
    assert not fd.verify_download(_write(tmp_path, IMAGE[:-1]), pinned), "truncated"
    assert not fd.verify_download(_write(tmp_path, IMAGE + b"x"), pinned), "oversize"
    assert not fd.verify_download(_write(tmp_path, b"y" * len(IMAGE)), pinned), "same size, other content"
    assert not fd.verify_download(tmp_path / "missing.tgz", pinned)
    for bad in (
        None,
        [],
        "x",
        {},
        dict(pinned, sha256="zz"),
        dict(pinned, sha256=""),
        dict(pinned, size=0),
        dict(pinned, size="big"),
        dict(pinned, size=fd.MAX_FIRMWARE_BYTES + 1),
    ):
        assert not fd.verify_download(good, bad), bad


def test_verified_bytes_are_the_checked_bytes(tmp_path, pinned):
    """B6: the content that is flashed is the content that was hashed (read once)."""
    assert fd.verified_bytes(_write(tmp_path, IMAGE), pinned) == IMAGE
    with pytest.raises(ValueError):
        fd.verified_bytes(_write(tmp_path, b"z" * len(IMAGE)), pinned)
    with pytest.raises(ValueError):
        fd.verified_bytes(tmp_path / "missing.tgz", pinned)
    data = fd.FirmwareDownload(tmp_path, opener=lambda r, timeout: Response(IMAGE)).fetch_own_bytes("ssc30kq")
    assert data == IMAGE


def test_prefetch_caches_the_pinned_image_and_drops_older_ones(tmp_path, pinned):
    old = tmp_path / ("uhiles-" + "0" * 16 + ".tgz")
    old.write_bytes(b"older pin")
    download = fd.FirmwareDownload(tmp_path, opener=lambda request, timeout: Response(IMAGE))
    download.prefetch(delay=0).join(5)
    cached = tmp_path / ("uhiles-" + pinned["sha256"][:16] + ".tgz")
    assert cached.read_bytes() == IMAGE and not old.exists()


def test_prefetch_offline_changes_nothing_and_never_raises(tmp_path, pinned):
    def offline(request, timeout):
        raise OSError("no network")

    old = tmp_path / ("uhiles-" + "0" * 16 + ".tgz")
    old.write_bytes(b"kept: no new image arrived")
    fd.FirmwareDownload(tmp_path, opener=offline).prefetch(delay=0).join(5)
    assert old.exists() and not list(tmp_path.glob("uhiles-" + pinned["sha256"][:16] + "*"))


STOCK_IMAGE = b"openipc stock " * 50
MIRROR = "https://github.com/Uhilyant-gg/fpv-uhyliant-releases/releases/download/stock-x/openipc.tgz"
OPENIPC = "https://github.com" + firmware_pin.STOCK_RELEASES + "nightly-x/openipc.tgz"


@pytest.fixture
def stock_pinned(monkeypatch):
    pin = {"version": "2.6.x", "variant": "lite", "mirror": MIRROR, "url": OPENIPC, "size": len(STOCK_IMAGE)}
    pin["sha256"] = hashlib.sha256(STOCK_IMAGE).hexdigest()
    monkeypatch.setitem(firmware_pin.STOCK, "ssc30kq", pin)
    return pin


def test_stock_firmware_comes_from_our_mirror_first(tmp_path, stock_pinned):
    calls = []

    def opener(request, timeout):
        calls.append(request.full_url)
        return Response(STOCK_IMAGE)

    assert fd.FirmwareDownload(tmp_path, opener=opener).fetch_stock_bytes("ssc30kq") == STOCK_IMAGE
    assert calls == [MIRROR], "OpenIPC's site is not asked when our copy is fine"


@pytest.mark.parametrize("mirror_fails", ["offline", "wrong file", "wrong host"])
def test_stock_firmware_falls_back_to_openipc_with_the_same_check(tmp_path, stock_pinned, mirror_fails):
    calls = []

    def opener(request, timeout):
        calls.append(request.full_url)
        if request.full_url == MIRROR:
            if mirror_fails == "offline":
                raise OSError("404")
            if mirror_fails == "wrong host":
                return Response(STOCK_IMAGE, "https://evil.example/x")
            return Response(b"x" * len(STOCK_IMAGE))
        return Response(STOCK_IMAGE)

    assert fd.FirmwareDownload(tmp_path, opener=opener).fetch_stock_bytes("ssc30kq") == STOCK_IMAGE
    assert calls == [MIRROR, OPENIPC]


def test_stock_firmware_wrong_everywhere_or_offline_is_refused(tmp_path, stock_pinned):
    with pytest.raises(ValueError, match="SHA-256"):
        fd.FirmwareDownload(tmp_path, opener=lambda r, timeout: Response(b"y" * len(STOCK_IMAGE))).fetch_stock_bytes(
            "ssc30kq"
        )

    def offline(request, timeout):
        raise OSError("no network")

    with pytest.raises(ValueError, match="підключіться до інтернету"):
        fd.FirmwareDownload(tmp_path, opener=offline).fetch_stock_bytes("ssc30kq")
    assert not list(tmp_path.glob("*.tgz")) and not list(tmp_path.glob("*.part"))


def test_the_stock_mirror_is_only_for_stock_builds():
    assert fd.allowed_url(MIRROR, stock=True) and fd.allowed_url(OPENIPC, stock=True)
    assert not fd.allowed_url(MIRROR), "Uhiles is never taken from the stock mirror"
    other = "https://github.com/Uhilyant-gg/fpv-uhyliant-releases/releases/download/v2.1.43/x.zip"
    assert not fd.allowed_url(other, stock=True), "only the stock-* releases of our releases repository"
