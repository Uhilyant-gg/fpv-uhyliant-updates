import unittest
from snapshot_validation import validate_snapshot


def base():
    return {
        'devices': [
            {
                'id': 'cam',
                'name': 'Camera',
                'type': 'Camera',
                'host': '192.168.1.40',
                'port': 80,
                'connection': 'Network',
                'notes': '',
            }
        ],
        'streams': [
            {
                'id': 'main',
                'device_id': 'cam',
                'name': 'Main',
                'kind': 'main',
                'protocol': 'rtsp',
                'port': 554,
                'path': '/stream=0',
                'video_profile_id': 'balanced',
                'enabled': True,
            }
        ],
        'videoProfiles': [
            {
                'id': 'balanced',
                'name': 'Balanced',
                'codec': 'h264',
                'width': None,
                'height': None,
                'fps': 30,
                'bitrate_kbps': None,
                'latency_mode': 'balanced',
                'notes': '',
            }
        ],
        'openipcIdentities': [
            {
                'device_id': 'cam',
                'verified': True,
                'platform': 'ssc30kq',
                'soc': '',
                'sensor': 'imx335',
                'firmware': '',
                'majestic': '',
                'evidence': ['Majestic'],
            }
        ],
        'activeDeviceId': 'cam',
    }


class Tests(unittest.TestCase):
    def test_valid_snapshot(self):
        self.assertTrue(validate_snapshot(base()))

    def test_rejects_unknown_fields(self):
        v = base()
        v['devices'][0]['secret'] = 'x'
        self.assertFalse(validate_snapshot(v))

    def test_rejects_duplicate_device_host_port(self):
        v = base()
        v['devices'].append({**v['devices'][0], 'id': 'cam2'})
        self.assertFalse(validate_snapshot(v))

    def test_rejects_dangling_profile(self):
        v = base()
        v['streams'][0]['video_profile_id'] = 'missing'
        self.assertFalse(validate_snapshot(v))

    def test_rejects_wrong_numeric_types(self):
        v = base()
        v['devices'][0]['port'] = '80'
        self.assertFalse(validate_snapshot(v))

    def test_rejects_unverified_identity(self):
        v = base()
        v['openipcIdentities'][0]['verified'] = False
        self.assertFalse(validate_snapshot(v))

    def test_accepts_what_the_station_itself_notes_on_a_camera(self):
        v = base()
        v['openipcIdentities'][0].update(
            onboardingState='ready',
            prepared={'v': 1, 'password': True, 'id': True},
            mac='aa:bb:cc:dd:ee:ff',
            macs=['aa:bb:cc:dd:ee:ff', '11:22:33:44:55:66'],
            archive={'by': 'Pilot', 'pc': 'PC', 'reason': 'lost', 'at': 1},
            archiveHistory=[{'by': 'Pilot', 'reason': '', 'restoredAt': 2}],
            groupAddedBy='Other pilot',
            build='2026-11-01',
        )
        self.assertTrue(validate_snapshot(v))

    def test_known_extra_identity_keys_must_have_their_type(self):
        for key, bad in (
            ('prepared', 'yes'),
            ('macs', 'aa:bb'),
            ('macs', [1]),
            ('mac', 5),
            ('archive', []),
            ('archiveHistory', ['x']),
            ('onboardingState', None),
            ('groupAddedBy', {}),
        ):
            v = base()
            v['openipcIdentities'][0][key] = bad
            self.assertFalse(validate_snapshot(v), key)

    def test_unknown_identity_keys_only_as_plain_small_json(self):
        v = base()
        v['openipcIdentities'][0]['newNote'] = {'a': [1, 2.5, None, True]}
        self.assertTrue(validate_snapshot(v))
        for key, bad in (('bad key', 1), ('x', object()), ('big', 'x' * 20000), ('', 1)):
            v = base()
            v['openipcIdentities'][0][key] = bad
            self.assertFalse(validate_snapshot(v), key)

    def test_an_archived_camera_may_keep_the_address_of_the_one_there_now(self):
        v = base()
        v['devices'].append({**v['devices'][0], 'id': 'old'})
        self.assertFalse(validate_snapshot(v))
        v['archivedDeviceIds'] = ['old']
        self.assertTrue(validate_snapshot(v))


if __name__ == '__main__':
    unittest.main()
