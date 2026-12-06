import hashlib, json, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
from openipc_firmware_acquisition import parse_catalog, resolve, verify_download


class Tests(unittest.TestCase):
    def entry(self, **extra):
        item = {
            'platform': 'ssc30kq',
            'sensor': 'imx335',
            'variant': 'lite',
            'channel': 'nightly',
            'build': 'b1',
            'url': 'official-good',
            'sha256': 'a' * 64,
            'size': 123,
        }
        item.update(extra)
        return item

    def test_catalog_requires_complete_official_metadata(self):
        good = self.entry()
        bad = [
            self.entry(url='insecure'),
            self.entry(url='other-host'),
            self.entry(sha256='bad'),
            self.entry(size=0),
            self.entry(variant=''),
        ]
        with patch('openipc_firmware_acquisition._official_url', side_effect=lambda url: url == 'official-good'):
            self.assertEqual(parse_catalog(json.dumps({'firmwares': [good] + bad})), [good])

    def test_unknown_manifest_shape_fails_closed(self):
        self.assertEqual(parse_catalog(json.dumps({'unexpected': [self.entry()]})), [])

    def test_variant_is_never_inferred(self):
        catalog = [self.entry(variant='lite'), self.entry(variant='ultimate', url='official-ultimate')]
        r = resolve(catalog, 'ssc30kq', 'imx335', 'nightly', 'b1')
        self.assertFalse(r['ready'])
        self.assertEqual(r['variants'], ['lite', 'ultimate'])

    def test_build_is_never_guessed(self):
        catalog = [self.entry(build='b1'), self.entry(build='b2', url='official-b2')]
        r = resolve(catalog, 'ssc30kq', 'imx335', 'nightly', variant='lite')
        self.assertFalse(r['ready'])
        self.assertEqual(r['builds'], ['b1', 'b2'])

    def test_exact_hardware_variant_channel_build_resolves(self):
        item = self.entry()
        r = resolve([item], 'SSC30KQ', 'IMX335', 'nightly', 'b1', 'lite')
        self.assertTrue(r['ready'])
        self.assertEqual(r['artifact'], item)

    def test_download_requires_exact_size_and_sha256(self):
        data = b'firmware'
        sha = hashlib.sha256(data).hexdigest()
        artifact = {'sha256': sha, 'size': len(data)}
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / 'fw.tgz'
            p.write_bytes(data)
            self.assertTrue(verify_download(p, artifact))
            p.write_bytes(data + b'x')
            self.assertFalse(verify_download(p, artifact))


if __name__ == '__main__':
    unittest.main()


def test_fetch_package_takes_the_newest_stable_build_by_number(tmp_path):
    import io

    from openipc_firmware_acquisition import OpenIPCFirmwareAcquisition

    blobs = {}

    def item(channel, build):
        data = f'{channel}-{build}'.encode()
        url = f'https://github.com/OpenIPC/firmware/releases/download/{channel}/{build}.tgz'
        blobs[url] = data
        return {
            'platform': 'hi3516ev300',
            'sensor': 'imx335',
            'variant': 'fpv',
            'channel': channel,
            'build': build,
            'url': url,
            'sha256': hashlib.sha256(data).hexdigest(),
            'size': len(data),
        }

    class Response(io.BytesIO):
        headers = {}

        def geturl(self):
            return 'https://github.com/'

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    acq = OpenIPCFirmwareAcquisition(None, tmp_path, opener=lambda req, timeout=None: Response(blobs[req.full_url]))
    with patch('openipc_firmware_acquisition._official_url', return_value=True):
        acq._catalog = [item('stable', '2.6.9'), item('stable', '2.6.10'), item('nightly', '2.7.1')]
        assert Path(acq.fetch_package('hi3516ev300', 'imx335')).read_bytes() == b'stable-2.6.10'
        acq._catalog = [item('nightly', '2.6.9'), item('nightly', '2.6.10')]  # no stable channel at all
        assert Path(acq.fetch_package('hi3516ev300', 'imx335')).read_bytes() == b'nightly-2.6.10'


def test_the_background_check_never_breaks_a_verified_package(tmp_path):
    from openipc_firmware_acquisition import OpenIPCFirmwareAcquisition

    acq = OpenIPCFirmwareAcquisition(None, tmp_path, opener=None)
    acq._catalog = [{'build': 'old'}]
    acq._generation = 3
    acq._set('verified', selection={'catalogGeneration': 3, 'path': 'x'})
    acq._on_catalog_fetched([{'build': 'new'}], '')
    assert acq.status['state'] == 'verified' and acq.status['selection']['path'] == 'x'
    assert acq._generation == 3 and acq._catalog == [{'build': 'old'}]
    assert acq._rows_catalog == [{'build': 'new'}], "the camera cards still see the new catalog"
    acq._set('ready')
    acq._on_catalog_fetched([{'build': 'newer'}], '')
    assert acq._generation == 4 and acq._catalog == [{'build': 'newer'}]


# --- OpenIPC's real catalog (schema 1, 2026-12): builds → platforms, SHA-256 from GitHub's release API ----------
GH = "https://github.com/OpenIPC/firmware/releases/download/"
REAL = {
    "schema": 1,
    "builds": [
        {
            "id": "nightly-20261201-aaaaaaa",
            "built_at": "2026-12-01T10:00:00Z",
            "platforms": {"ssc30kq_lite": {"nor_split": {"url": GH + "old/a.tgz", "size": 5}}},
        },
        {
            "id": "nightly-20261203-c53672f",
            "built_at": "2026-12-03T18:15:58Z",
            "platforms": {
                "ssc30kq_lite": {"nor_split": {"url": GH + "n/lite.tgz", "size": 7}},
                "ssc30kq_ultimate": {"nor_split": {"url": "https://example.com/u.tgz", "size": 9}},
                "hi3516ev300_lite": {"sd": {"url": GH + "n/sd.tgz", "size": 3}},
            },
        },
    ],
}


def test_the_real_catalog_keeps_the_newest_build_and_any_sensor():
    from openipc_firmware_acquisition import ANY_SENSOR, fill_digests, sensor_matches

    catalog = parse_catalog(json.dumps(REAL))
    assert [(x["platform"], x["variant"], x["build"]) for x in catalog] == [
        ("ssc30kq", "lite", "nightly-20261203-c53672f")
    ], "newest build only, NOR images only, official addresses only"
    assert catalog[0]["sensor"] == ANY_SENSOR and sensor_matches(catalog[0], "imx335")
    release = {"assets": [{"name": "lite.tgz", "size": 7, "digest": "sha256:" + "b" * 64}]}
    assert fill_digests(catalog, release)[0]["sha256"] == "b" * 64
    assert fill_digests(catalog, {"assets": [{"name": "lite.tgz", "size": 8, "digest": "sha256:" + "b" * 64}]}) == []
    assert fill_digests(catalog, {}) == [], "never downloaded without a SHA-256"
    assert resolve(fill_digests(catalog, release), "ssc30kq", "imx335", variant="lite")["ready"]


def test_github_release_storage_is_allowed_only_as_where_a_download_ended():
    from openipc_firmware_acquisition import _official_url

    assert _official_url("https://github.com/OpenIPC/firmware/releases/download/n/a.tgz")
    assert not _official_url("https://github.com/someone/firmware/releases/download/n/a.tgz")
    assert not _official_url("https://release-assets.githubusercontent.com/x")
    assert _official_url("https://release-assets.githubusercontent.com/x", final=True)


def test_fetch_package_takes_lite_when_there_is_no_fpv_build(tmp_path):
    import io

    from openipc_firmware_acquisition import OpenIPCFirmwareAcquisition

    data = b"lite"
    url = "https://github.com/OpenIPC/firmware/releases/download/n/lite.tgz"

    class Response(io.BytesIO):
        headers = {}

        def geturl(self):
            return "https://release-assets.githubusercontent.com/x"

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    acq = OpenIPCFirmwareAcquisition(None, tmp_path, opener=lambda req, timeout=None: Response(data))
    acq._catalog = [
        {
            "platform": "hi3516ev300",
            "sensor": "*",
            "variant": "lite",
            "channel": "nightly",
            "build": "n",
            "url": url,
            "sha256": hashlib.sha256(data).hexdigest(),
            "size": len(data),
        }
    ]
    assert Path(acq.fetch_package("hi3516ev300", "imx335")).read_bytes() == data


def test_a_pinned_chip_gets_only_its_pinned_build_and_a_wrong_file_is_refused(tmp_path):
    # Owner (2026-12-06): the station installs only the checked build, straight from OpenIPC's release, checked
    # against the pinned SHA-256; the newest catalog build is never taken.
    import io

    import firmware_pin
    from openipc_firmware_acquisition import OpenIPCFirmwareAcquisition

    data = b"the pinned build"
    asked = []

    class Response(io.BytesIO):
        headers = {}

        def geturl(self):
            return "https://release-assets.githubusercontent.com/x"

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def opener(req, timeout=None):
        asked.append(req.full_url)
        return Response(data)

    pin = dict(firmware_pin.PINNED["ssc30kq"], sha256=hashlib.sha256(data).hexdigest(), size=len(data))
    acq = OpenIPCFirmwareAcquisition(None, tmp_path, opener=opener)
    acq._catalog = [dict(pin, build="nightly-20270101-aaaaaaa", url=GH + "newer/x.tgz", channel="stable")]
    with patch.dict(firmware_pin.PINNED, {"ssc30kq": pin}):
        assert Path(acq.fetch_package("ssc30kq", "imx335")).read_bytes() == data
    assert asked == [pin["url"]], "the pinned file, never the catalog's newer one"

    wrong = dict(pin, sha256="0" * 64)
    with patch.dict(firmware_pin.PINNED, {"ssc30kq": wrong}):
        try:
            acq.fetch_package("ssc30kq", "imx335")
        except ValueError as exc:
            assert "не збігається з перевіреною версією 2.6.12.05-lite" in str(exc)
        else:
            raise AssertionError("a file with another SHA-256 must be refused")
    assert not list(tmp_path.glob("*.part"))
