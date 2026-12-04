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
            'platform': 'ssc30kq',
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
        assert Path(acq.fetch_package('ssc30kq', 'imx335')).read_bytes() == b'stable-2.6.10'
        acq._catalog = [item('nightly', '2.6.9'), item('nightly', '2.6.10')]  # no stable channel at all
        assert Path(acq.fetch_package('ssc30kq', 'imx335')).read_bytes() == b'nightly-2.6.10'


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
