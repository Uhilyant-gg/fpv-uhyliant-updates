import sqlite3, tempfile, unittest
from contextlib import closing
from pathlib import Path
import devices as devices_module


class Tests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        devices_module.DATA = root
        devices_module.DB = root / 'devices.sqlite3'
        devices_module.LEGACY_DB = root / 'devices.json'
        self.orig = devices_module.interfaces
        devices_module.interfaces = lambda: []

    def tearDown(self):
        devices_module.interfaces = self.orig
        self.temp.cleanup()

    def test_snapshot_and_transactional_restore(self):
        d = devices_module.Devices()
        events = []
        d.deviceAdded.connect(lambda: events.append('added'))
        d.deviceRemoved.connect(lambda: events.append('removed'))
        d.deviceListRestored.connect(lambda: events.append('restored'))
        did = d.addDevice('Camera', 'Camera', '192.168.1.40', 80, 'Network', '')
        self.assertEqual(events, ['added'])
        d.setActive(did)
        snap = d.exportSnapshot()
        self.assertTrue(d.validateSnapshot(snap))
        d.removeDevice(did)
        self.assertEqual(d.count, 1, 'never while it is flown')
        d.clearActive()
        d.removeDevice(did)
        self.assertEqual(d.count, 0)
        self.assertEqual(events, ['added', 'removed'])
        self.assertTrue(d.restoreSnapshot(snap))
        self.assertEqual(d.count, 1)
        self.assertEqual(d.activeName, 'Camera')
        self.assertEqual(d.activeId, did)
        self.assertEqual(events, ['added', 'removed', 'restored'])

    def test_each_camera_has_a_fixed_id_and_an_optional_name(self):
        from devices_routeaware import RouteAwareDevices

        d = RouteAwareDevices()
        named = d.addDevice('Орел', 'Camera', '192.168.1.40', 80, 'Network', '')
        nameless = d.saveDiscoveredCamera('OpenIPC 192.168.1.41', '192.168.1.41', {}, [], 'ready')
        items = {x['id']: x for x in d.items}
        self.assertEqual(items[named]['displayName'], 'Орел')
        code = items[nameless]['code']
        self.assertEqual(code, nameless[:6].upper())
        self.assertEqual(len(code), 6)
        self.assertEqual(items[nameless]['name'], '', 'a name the station made up is not a name')
        self.assertEqual(items[nameless]['displayName'], code, 'without a name the ID is shown')
        self.assertNotEqual(items[named]['code'], code)
        # The pilot names it; finding the camera again keeps the pilot's name and the ID.
        self.assertTrue(d.updateDevice(nameless, 'Сокіл', '192.168.1.41', 80, ''))
        d.saveDiscoveredCamera('OpenIPC 192.168.1.41', '192.168.1.41', {}, [], 'ready', nameless)
        items = {x['id']: x for x in d.items}
        self.assertEqual(items[nameless]['displayName'], 'Сокіл')
        self.assertEqual(items[nameless]['code'], code)
        # The name can be taken away again: the ID comes back.
        self.assertTrue(d.updateDevice(nameless, '', '192.168.1.41', 80, ''))
        self.assertEqual({x['id']: x for x in d.items}[nameless]['displayName'], code)
        self.assertTrue(d.validateSnapshot(d.exportSnapshot()), 'a backup with a nameless camera restores')

    def test_new_ids_never_share_a_short_id(self):
        d = devices_module.Devices()
        first = d.addDevice('', 'Camera', '192.168.1.40', 80, 'Network', '')
        ids = iter([first[:6] + 'f' * 26, 'abcdef' + '0' * 26])

        class Fake:
            def __init__(self, hex_):
                self.hex = hex_

        orig = devices_module.uuid.uuid4
        devices_module.uuid.uuid4 = lambda: Fake(next(ids))
        try:
            second = d.addDevice('', 'Camera', '192.168.1.41', 80, 'Network', '')
        finally:
            devices_module.uuid.uuid4 = orig
        self.assertEqual(second[:6], 'abcdef', 'the id whose short ID was taken is skipped')

    def test_made_up_names_of_older_cameras_become_ids(self):
        d = devices_module.Devices()
        did = d.addDevice('OpenIPC 192.168.1.40', 'Camera', '192.168.1.40', 80, 'Network', '')
        d2 = devices_module.Devices()
        item = next(x for x in d2.items if x['id'] == did)
        self.assertEqual(item['displayName'], did[:6].upper())

    def test_invalid_snapshot_leaves_live_state_unchanged(self):
        d = devices_module.Devices()
        d.addDevice('Camera', 'Camera', '192.168.1.40', 80, 'Network', '')
        before = d.exportSnapshot()
        bad = dict(before)
        bad['activeDeviceId'] = 'missing'
        self.assertFalse(d.restoreSnapshot(bad))
        self.assertEqual(d.exportSnapshot(), before)

    def test_failed_transaction_rolls_back(self):
        d = devices_module.Devices()
        d.addDevice('Camera', 'Camera', '192.168.1.40', 80, 'Network', '')
        before = d.exportSnapshot()
        bad = {k: (list(v) if isinstance(v, list) else v) for k, v in before.items()}
        bad['devices'] = [dict(bad['devices'][0])]
        bad['devices'][0]['port'] = 'not-int'
        self.assertTrue(d.validateSnapshot(bad))
        self.assertFalse(d.restoreSnapshot(bad))
        self.assertEqual(d.exportSnapshot(), before)

    def test_observation_is_persisted_but_reset_by_snapshot_restore(self):
        d = devices_module.Devices()
        did = d.addDevice('Camera', 'OpenIPC', '192.168.1.40', 80, 'Network', '')
        d._save_identity(did, {'verified': True, 'firmware': 'v1'})
        d._load()
        self.assertEqual(d.items[0]['versionLabel'], 'v1')
        self.assertEqual(d.items[0]['lastObservedAt'], 0)
        self.assertTrue(d.markObserved('192.168.1.40'))
        self.assertGreater(d.items[0]['lastObservedAt'], 0)
        snapshot = d.exportSnapshot()
        self.assertNotIn('lastObservedAt', snapshot['devices'][0])
        self.assertTrue(d.restoreSnapshot(snapshot))
        self.assertEqual(d.items[0]['lastObservedAt'], 0)

    def test_last_seen_is_kept_with_its_address_and_written_at_most_once_a_minute(self):
        d = devices_module.Devices()
        did = d.addDevice('Camera', 'OpenIPC', '192.168.1.40', 80, 'Network', '')
        d._load()
        self.assertEqual(d.lastSeenText(did), 'Не в мережі · ще не бачили')
        self.assertTrue(d.noteSeen(did, '10.0.0.5', now=1_000_000))
        self.assertTrue(d.noteSeen(did, '', now=1_000_030), 'the push says nothing about the address')
        self.assertEqual(d.items[0]['lastObservedAt'], 0, 'the record is not touched: no rebuilt home cards')
        self.assertTrue(d.lastSeenText(did).endswith(' за адресою 10.0.0.5'))
        self.assertEqual(d._seen[did], (1_000_030, '10.0.0.5'))
        d.flushSeen()  # written in its own thread (Тести 2.1.3: not on the screen's)
        d._load()
        self.assertEqual((d.items[0]['lastObservedAt'], d.items[0]['lastSeenAddress']), (1_000_000, '10.0.0.5'))
        d.noteSeen(did, '10.0.0.5', now=1_000_100)
        d.flushSeen()
        d._load()
        self.assertEqual(d.items[0]['lastObservedAt'], 1_000_100)
        self.assertFalse(d.noteSeen('nope', '1.2.3.4'))
        self.assertTrue(d.markObserved('192.168.1.40'))
        self.assertEqual(d.items[0]['lastSeenAddress'], '192.168.1.40')

    def test_seen_text_says_the_date_only_when_not_today(self):
        import time

        now = time.mktime((2026, 12, 5, 18, 0, 0, 0, 0, -1))
        today = time.mktime((2026, 12, 5, 14, 32, 0, 0, 0, -1))
        earlier = time.mktime((2026, 12, 3, 9, 5, 0, 0, 0, -1))
        last_year = time.mktime((2025, 12, 3, 9, 5, 0, 0, 0, -1))
        seen = devices_module.seen_text
        self.assertEqual(
            seen(today, '192.168.1.10', now), 'Не в мережі · востаннє бачили 14:32 за адресою 192.168.1.10'
        )
        self.assertEqual(seen(earlier, '', now), 'Не в мережі · востаннє бачили 03.12 09:05')
        self.assertEqual(seen(last_year, 'a', now), 'Не в мережі · востаннє бачили 03.12.2025 09:05 за адресою a')
        self.assertEqual(seen(0, 'a', now), 'Не в мережі · ще не бачили')

    def test_forget_device_deletes_a_home_camera_completely(self):
        d = devices_module.Devices()
        forgotten = []
        d.deviceForgotten.connect(forgotten.append)
        did = d.addDevice('Camera', 'OpenIPC', '192.168.1.40', 80, 'Network', '')
        other = d.addDevice('Other', 'OpenIPC', '192.168.1.41', 80, 'Network', '')
        d.archiveDevice(other)
        self.assertFalse(d.forgetDevice(other), 'an archived camera is deleted from the archive')
        self.assertFalse(d.forgetDevice('nope'))
        self.assertTrue(d.forgetDevice(did))
        self.assertEqual(forgotten, [did])
        self.assertEqual([x['id'] for x in d.items], [other])

    def test_existing_database_adds_observation_column_without_losing_devices(self):
        with closing(sqlite3.connect(devices_module.DB)) as db:
            with db:
                db.execute(
                    'CREATE TABLE devices(id TEXT PRIMARY KEY,name TEXT NOT NULL,type TEXT NOT NULL,host TEXT NOT NULL,port INTEGER NOT NULL,connection TEXT NOT NULL,notes TEXT NOT NULL,active INTEGER NOT NULL DEFAULT 0,identity_json TEXT NOT NULL DEFAULT "{}")'
                )
                db.execute(
                    "INSERT INTO devices(id,name,type,host,port,connection,notes,active,identity_json) VALUES('saved','Camera','OpenIPC','192.168.1.40',80,'Network','',0,'{}')"
                )
        d = devices_module.Devices()
        self.assertEqual(d.count, 1)
        self.assertEqual(d.items[0]['id'], 'saved')
        self.assertEqual(d.items[0]['lastObservedAt'], 0)

    def test_connection_closes_after_commit_and_rollback(self):
        d = devices_module.Devices()
        with d._connect() as db:
            db.execute(
                "INSERT INTO devices(id,name,type,host,port,connection,notes) VALUES('one','Camera','OpenIPC','192.168.1.40',80,'Network','')"
            )
        with self.assertRaises(sqlite3.ProgrammingError):
            db.execute('SELECT 1')
        with self.assertRaisesRegex(ValueError, 'rollback'):
            with d._connect() as failed:
                failed.execute("DELETE FROM devices WHERE id='one'")
                raise ValueError('rollback')
        with self.assertRaises(sqlite3.ProgrammingError):
            failed.execute('SELECT 1')
        d._load()
        self.assertEqual(d.count, 1)


if __name__ == '__main__':
    unittest.main()


class FillIdentityTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        devices_module.DATA = root
        devices_module.DB = root / 'devices.sqlite3'
        devices_module.LEGACY_DB = root / 'devices.json'
        self.orig = devices_module.interfaces
        devices_module.interfaces = lambda: []

    def tearDown(self):
        devices_module.interfaces = self.orig
        self.temp.cleanup()

    def test_chip_and_sensor_read_from_the_camera_fill_only_the_gaps(self):
        d = devices_module.Devices()
        did = d.saveDiscoveredCamera('Cam', '192.168.1.10', {'verified': True, 'sensor': 'imx335'}, [], 'ready')
        self.assertTrue(d.fillIdentity(did, {'platform': 'gk7205v300', 'sensor': 'imx307', 'evil': 'x'}))
        identity = d.items[0]['openipcIdentity']
        self.assertEqual((identity['platform'], identity['sensor']), ('gk7205v300', 'imx335'))
        self.assertNotIn('evil', identity)
        self.assertFalse(d.fillIdentity(did, {'platform': 'other'}), 'nothing to fill: nothing written')
        self.assertFalse(d.fillIdentity('nope', {'platform': 'x'}))

    def test_the_record_says_the_firmware_the_camera_runs_now(self):
        """Bench 2.1.45: the restart report of a 2.1.45 camera said 2.1.28, what the last search saw months before."""
        d = devices_module.Devices()
        found = {'verified': True, 'firmware': 'Uhiles 2.1.28', 'version': '2.1.28'}
        did = d.saveDiscoveredCamera('Cam', '192.168.1.10', found, [], 'ready')
        heard = []
        d.changed.connect(lambda: heard.append(1))
        self.assertTrue(d.note_firmware(did, 'Uhiles 2.1.45'))
        self.assertEqual(d.items[0]['openipcIdentity']['firmware'], 'Uhiles 2.1.45')
        said = d.exportSnapshot()['openipcIdentities'][0]
        self.assertEqual(said['firmware'], 'Uhiles 2.1.45')
        self.assertNotIn('firmwareNow', said)
        self.assertEqual(devices_module.Devices().items[0]['openipcIdentity']['firmware'], 'Uhiles 2.1.45', 'kept')
        self.assertFalse(d.note_firmware(did, 'Uhiles 2.1.45'), 'the same: nothing written')
        self.assertFalse(d.note_firmware(did, ''))
        self.assertFalse(d.note_firmware('nope', 'x'))
        self.assertEqual(len(heard), 1)
        # A search compares with what a search saw: a camera found with a new build is still prepared again.
        with d._connect() as db:
            self.assertEqual(d._identity(db, did)['firmware'], 'Uhiles 2.1.28')
