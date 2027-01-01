import tempfile, threading, time, unittest
from pathlib import Path
from unittest.mock import patch
from PySide6.QtCore import QCoreApplication, QObject, Signal
import devices as devices_module
import devices_routeaware as module


class ErrorState(QObject):
    discoveryChanged = Signal()
    manualChanged = Signal()

    def __init__(self):
        super().__init__()
        self._items = []
        self._discovered = []
        self._scanning = True
        self._worker = object()
        self._stage = ""
        self._status = ""
        self._pd = 0
        self._pt = 0
        self._found = 0
        self._manual_busy = True
        self._manual_result = {}
        self._manual_error = ""
        self._manual_status = "checking"
        self._manual_message = ""
        self._manual_worker = object()
        self._manual_requested_host = "192.168.1.50"

    def _let_go(self, worker):
        pass

    def _remember_host(self, *args):
        pass

    def _set_manual(self, *args):
        module.Devices._set_manual(self, *args)

    @property
    def manualError(self):
        return self._manual_error

    @property
    def scanStatus(self):
        return self._status


class Tests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        devices_module.DATA = root
        devices_module.DB = root / 'devices.sqlite3'
        self.orig = devices_module.interfaces
        devices_module.interfaces = lambda: []

    def tearDown(self):
        devices_module.interfaces = self.orig
        self.temp.cleanup()

    def test_rows_do_not_blink_and_a_silent_camera_is_said(self):
        station = module.Devices()
        found = dict(self.verified(), host='192.168.1.50')
        station._on_done([dict(found)], False, '')
        (row,) = station.foundRows
        self.assertEqual(row['where'], 'Домашня мережа 192.168.1.50')
        told = []
        station.foundRowsChanged.connect(lambda: told.append(1))
        with patch.object(module, 'DiscoveryWorker'):
            station.discoverOpenIPC()
        station._on_progress('Пошук камер', 5, 254, 0)
        self.assertEqual((station.foundRows, told), ([row], []), 'the next search changes nothing by itself')
        station._before[0]['mac'] = '02:00:00:00:00:05'
        station._discovered = [dict(found)]
        self.assertEqual(station._candidate('192.168.1.50')['mac'], '02:00:00:00:00:05', 'its MAC comes at the end')
        station._discovered = []
        self.assertTrue(station._candidate('192.168.1.50'), 'its button works meanwhile')
        station._on_done([], True, '')
        self.assertNotIn('не відповіла', station.foundRows[0]['where'], 'a search cut short did not look everywhere')
        station._on_done([], False, '')
        self.assertIn('не відповіла', station.foundRows[0]['where'])
        station._on_done([dict(found)], False, '')
        self.assertEqual(station.foundRows[0]['where'], row['where'])

    def verified(self):
        return {
            'host': '192.168.1.50',
            'camera': True,
            'openipc': True,
            'identityVerified': True,
            'identity': {
                'verified': True,
                'platform': 'ssc30kq',
                'soc': 'ssc338q',
                'sensor': 'imx335',
                'firmware': 'v1',
                'majestic': '',
                'evidence': ['observed'],
            },
            'evidence': ['observed'],
            'streams': [],
        }

    def test_known_hosts_include_saved_and_last_seen(self):
        d = module.Devices()
        d.addDevice('Camera', 'OpenIPC', '192.168.1.40', 80, 'Network', '')
        d._remember_host('192.168.1.50', True)
        self.assertIn('192.168.1.40', d._known_hosts())
        self.assertIn('192.168.1.50', d._known_hosts())

    def test_discovery_properties_have_safe_qt_notify_metadata(self):
        with (
            patch.object(module.LegacyDevices, '_init', lambda self: None),
            patch.object(module.LegacyDevices, '_load', lambda self: None),
            patch.object(module.Devices, '_init_discovery_history', lambda self: None),
        ):
            d = module.Devices()
        meta = module.Devices.staticMetaObject
        properties = [meta.property(i) for i in range(meta.propertyCount())]
        for prop in properties:
            self.assertTrue(prop.name() and prop.typeName())
            if prop.hasNotifySignal():
                self.assertTrue(prop.notifySignal().methodSignature())
        d._stage = 'Пошук камер'
        d._pd = 1
        d._pt = 2
        d._found = 0
        notifications = []
        d.scanStateChanged.connect(lambda: notifications.append(True))
        d.discoveryChanged.emit()
        self.assertEqual(d.scanDone, 1)
        self.assertEqual(notifications, [True])

    def test_manual_completion_clears_busy_and_exposes_verified_state(self):
        d = module.Devices()
        d._manual_busy = True
        d._manual_requested_host = '192.168.1.50'
        d._on_manual_done(self.verified(), '')
        self.assertFalse(d.manualBusy)
        self.assertEqual(d.manualStatus, 'verified')
        self.assertEqual(d.manualMessage, 'OpenIPC підтверджено')
        self.assertEqual(d.manualResult['identity']['sensor'], 'imx335')

    def test_successful_manual_observation_updates_only_matching_saved_device(self):
        d = module.Devices()
        d.addDevice('Camera', 'OpenIPC', '192.168.1.50', 80, 'Network', '')
        d._manual_busy = True
        d._manual_requested_host = '192.168.1.50'
        d._on_manual_done(self.verified(), '')
        self.assertGreater(d.items[0]['lastObservedAt'], 0)

    def test_manual_auth_candidate_has_explicit_state(self):
        d = module.Devices()
        d._manual_busy = True
        d._manual_requested_host = '192.168.1.50'
        d._on_manual_done(
            {'host': '192.168.1.50', 'camera': True, 'openipc': False, 'identityVerified': False, 'authRequired': True},
            '',
        )
        self.assertFalse(d.manualBusy)
        self.assertEqual(d.manualStatus, 'auth-required')
        self.assertIn('логін', d.manualMessage)

    def test_manual_no_camera_has_visible_error_state(self):
        d = module.Devices()
        d._manual_busy = True
        d._manual_requested_host = '192.168.1.50'
        d._on_manual_done({}, '')
        self.assertFalse(d.manualBusy)
        self.assertEqual(d.manualStatus, 'error')
        self.assertTrue(d.manualError)

    def test_manual_probe_exception_shows_recovery_guidance_not_raw_error(self):
        d = ErrorState()
        module.Devices._on_manual_done(d, {}, 'Connection refused: socket error')
        self.assertIn('Перевірте', d.manualError)
        self.assertNotIn('Connection refused', d.manualError)
        self.assertNotIn('socket error', d.manualError)

    def test_discovery_exception_shows_recovery_guidance_not_raw_error(self):
        d = ErrorState()
        module.Devices._on_done(d, [], False, 'Unknown exception: timeout')
        self.assertIn('Перевірте мережу', d.scanStatus)
        self.assertNotIn('Unknown exception', d.scanStatus)
        self.assertNotIn('timeout', d.scanStatus)

    def test_a_search_is_held_until_its_thread_has_really_ended(self):
        # Its result came while the thread was still leaving: Python destroyed a running QThread and the whole station
        # ended («QThread: Destroyed while thread is still running», reproduced 2026-12-28).
        app = QCoreApplication.instance() or QCoreApplication([])
        made = []  # held by the test too: without the repair the lost search would take the test run down

        def until(ready):
            end = time.monotonic() + 10
            while not ready() and time.monotonic() < end:
                app.processEvents()
                time.sleep(0.002)
            self.assertTrue(ready())

        for name, field, ask, result in (
            ("DiscoveryWorker", "_worker", lambda d: d.discoverOpenIPC(), ([], False, "")),
            ("ManualWorker", "_manual_worker", lambda d: d.inspectManualIp("192.168.1.50"), ({}, "x")),
        ):
            leave = threading.Event()

            def run(self, leave=leave, result=result):
                self.done.emit(*result)
                leave.wait(10)

            slow = type("Slow", (getattr(module, name),), {"run": run})
            d = module.Devices()

            def make(*args, slow=slow, **kwargs):
                made.append(slow(*args, **kwargs))
                return made[-1]

            with patch.object(module, name, make):
                ask(d)
            until(lambda d=d, field=field: getattr(d, field) is None)
            self.assertFalse(d.searchesStopped())
            leave.set()
            until(lambda d=d: not d._leaving)
            self.assertTrue(d.searchesStopped())
            made[-1].wait(5000)

    def test_a_large_network_is_searched_in_two_parts_and_says_what_it_covered(self):
        # Audit 2.1.48, U5: this PC's /24 in full, then only the live addresses of the rest; what was left is said.
        asked, events = [], []
        plan = {"targets": ["192.168.5.9"], "wide": ["192.168.6.1", "192.168.6.2", "192.168.7.3"], "skipped": 500}

        def discover(targets, cancel, progress=None, on_found=None):
            asked.append(list(targets))
            return [{"host": h, "camera": True, "openipc": True} for h in targets if h != "192.168.6.2"]

        worker = module.DiscoveryWorker([], plan=lambda: plan)
        worker.done.connect(lambda items, cancelled, error: events.append((items, cancelled, error)))
        with (
            patch.object(module, "discover_targets", discover),
            patch.object(module, "alive_hosts", lambda wide, cancel, progress=None: ["192.168.6.2", "192.168.7.3"]),
        ):
            worker.run()
        self.assertEqual(asked, [["192.168.5.9"], ["192.168.6.2", "192.168.7.3"]])
        items, cancelled, error = events[0]
        self.assertEqual([i["host"] for i in items], ["192.168.5.9", "192.168.7.3"])
        self.assertEqual((cancelled, error), (False, ""))
        self.assertIn("ще 500", worker.note)
        d = ErrorState()
        d._worker = worker
        module.Devices._on_done(d, [], False, "")
        self.assertIn("впишіть її адресу вручну", d._scan_note)

    def test_this_pcs_networks_come_with_their_real_mask(self):
        import pc_adapters

        adapters = [
            pc_adapters.Adapter("Ethernet", True, 1000, (("10.1.2.3", "255.255.252.0"),)),
            pc_adapters.Adapter("Старий", False, 0, (("192.168.9.9", "255.255.255.0"),)),
        ]
        with patch.object(pc_adapters, "read", lambda: adapters):
            self.assertEqual(self.orig(), [{"name": "10.1.2.3", "address": "10.1.2.3", "network": "10.1.0.0/22"}])

    def test_manual_result_for_unrequested_host_fails_closed(self):
        d = module.Devices()
        d._manual_busy = True
        d._manual_requested_host = '192.168.1.40'
        d._on_manual_done(self.verified(), '')
        self.assertFalse(d.manualBusy)
        self.assertEqual(d.manualStatus, 'error')
        self.assertEqual(d.manualResult, {})
        self.assertIn('поточній адресі', d.manualError)

    def test_verified_manual_candidate_waits_for_the_add_window(self):
        # «Додавання камери» (owner, 2026-12-05): saved as «found», never straight on the home screen.
        d = module.Devices()
        d._manual_result = self.verified()
        did = d.addDiscovered('192.168.1.50', 'Camera', True)
        self.assertTrue(did)
        self.assertEqual(d.count, 1)
        self.assertEqual(d.manualStatus, 'found')
        saved = d.items[0]
        self.assertTrue(saved['openipcIdentity']['verified'])
        self.assertEqual(saved['openipcIdentity']['sensor'], 'imx335')
        self.assertEqual(saved['onboardingState'], 'found')
        self.assertEqual(d.homeItems, [])

    def test_scan_saves_a_new_camera_as_found_without_showing_it_on_home(self):
        d = module.Devices()
        d._on_done([self.verified()], False, '')
        self.assertEqual(d.count, 1)
        self.assertEqual(d.items[0]['onboardingState'], 'found')
        self.assertEqual(d.homeItems, [])

    def test_missing_firmware_of_a_new_camera_is_left_to_the_add_window(self):
        d = module.Devices()
        candidate = self.verified()
        candidate['identity']['firmware'] = ''
        requested = []
        d.firmwarePreparationRequested.connect(requested.append)
        d._on_done([candidate], False, '')
        self.assertEqual(d.items[0]['onboardingState'], 'found')
        self.assertEqual(requested, [])

    def test_scan_never_puts_a_new_camera_on_home_even_with_verified_video(self):
        d = module.Devices()
        candidate = self.verified()
        candidate['streams'] = [{'name': 'Основний', 'port': 554, 'path': '/', 'protocol': 'rtsp'}]
        d._on_done([candidate], False, '')
        self.assertEqual(d.homeItems, [])
        self.assertEqual(d.items[0]['onboardingState'], 'found')
        self.assertEqual(len(d.streams), 1)

    def test_an_added_camera_found_again_stays_on_home(self):
        d = module.Devices()
        candidate = self.verified()
        candidate['streams'] = [{'name': 'Основний', 'port': 554, 'path': '/', 'protocol': 'rtsp'}]
        d._on_done([candidate], False, '')
        did = d.items[0]['id']
        d.mark_prepared(did, {'v': 1})
        self.assertEqual([x['id'] for x in d.homeItems], [did])
        d._on_done([candidate], False, '')
        self.assertEqual([x['id'] for x in d.homeItems], [did])
        self.assertTrue(d.set_onboarding(did, 'found'))  # lost the station's trust
        d._on_done([candidate], False, '')
        self.assertEqual(d.homeItems, [])
        self.assertEqual(d.items[0]['onboardingState'], 'found')

    def ours_found(self, host, camera_id):
        candidate = self.verified()
        candidate.update(host=host, ours=True, cameraId=camera_id, mac='02:37:f2:00:00:01')
        candidate['identity'].update(soc='ssc30kq', firmware='Uhiles 0.2.6')
        return candidate

    def test_our_camera_found_by_its_id_at_a_new_address_follows_and_another_device_never_takes_it(self):
        # Owner's camera, 2026-12-08: the camera got a new DHCP address; the official OpenIPC device at the old one,
        # with the camera's MAC left in the PC's table, took the record (host, identity) and the camera then left
        # the home screen. Now an official device never takes a record of our firmware by an old MAC or address,
        # and our camera, known by its id (the station's key login), takes its record to its new address.
        d = module.Devices()
        d._on_done([self.ours_found('192.168.1.10', '')], False, '')
        did = d.items[0]['id']
        d.set_onboarding(did, 'ready')
        d.mark_prepared(did, {'v': 3, 'ours': True})
        d.note_camera_identity(did, '02:37:f2:00:00:01', ['02:37:f2:00:00:01'])
        other = self.verified()
        other.update(host='192.168.1.2', mac='02:37:f2:00:00:01')
        other['streams'] = [{'name': 'Основний', 'port': 554, 'path': '/', 'protocol': 'rtsp'}]
        d._on_done([other], False, '')
        mine = next(x for x in d.items if x['id'] == did)
        self.assertEqual((mine['host'], mine['onboardingState']), ('192.168.1.10', 'ready'))
        self.assertEqual(mine['openipcIdentity']['firmware'], 'Uhiles 0.2.6')
        d._on_done([self.ours_found('192.168.1.23', did)], False, '')
        mine = next(x for x in d.items if x['id'] == did)
        self.assertEqual((mine['host'], mine['onboardingState']), ('192.168.1.23', 'ready'))
        self.assertEqual(mine['openipcIdentity']['prepared'], {'v': 3, 'ours': True}, 'nothing else changed')
        self.assertEqual([x['id'] for x in d.homeItems], [did])

    def test_manual_ip_of_our_camera_finds_its_record_by_id(self):
        d = module.Devices()
        d._on_done([self.ours_found('192.168.1.10', '')], False, '')
        did = d.items[0]['id']
        d.set_onboarding(did, 'ready')
        d.mark_prepared(did, {'v': 3, 'ours': True})
        d._manual_busy = True
        d._manual_requested_host = '192.168.1.23'
        d._on_manual_done(self.ours_found('192.168.1.23', did), '')
        self.assertEqual(d.manualStatus, 'verified')
        self.assertEqual(d.addDiscovered('192.168.1.23', '', True), did)
        self.assertEqual(d.manualStatus, 'added')
        self.assertEqual(d.items[0]['host'], '192.168.1.23')

    def test_scan_does_not_stage_unsupported_sensor(self):
        d = module.Devices()
        candidate = self.verified()
        candidate['identity']['sensor'] = 'unknown'
        d._on_done([candidate], False, '')
        self.assertEqual(d.count, 0)

    def test_discovery_does_not_overwrite_an_unrelated_device_at_same_host(self):
        d = module.Devices()
        d.addDevice('Controller', 'Controller', '192.168.1.50', 80, 'Network', '')
        d._on_done([self.verified()], False, '')
        self.assertEqual(d.count, 2)
        self.assertTrue(any(device['name'] == 'Controller' and device['type'] == 'Controller' for device in d.items))
        self.assertTrue(any(device['type'] == 'OpenIPC' for device in d.items))

    def test_device_update_emits_change_event_only_for_existing_device(self):
        d = module.Devices()
        did = d.addDevice('Camera', 'OpenIPC', '192.168.1.40', 80, 'Network', '')
        d.markObserved('192.168.1.40')
        events = []
        d.deviceUpdated.connect(lambda: events.append(True))
        self.assertTrue(d.updateDevice(did, 'Updated camera', '192.168.1.41', 8080, 'Updated notes'))
        self.assertEqual(events, [True])
        self.assertEqual(d.items[0]['name'], 'Updated camera')
        self.assertEqual(d.items[0]['lastObservedAt'], 0)
        self.assertFalse(d.updateDevice('missing', 'Unknown', '192.168.1.42', 80, ''))
        self.assertEqual(events, [True])

    def test_duplicate_add_is_idempotent_and_visible(self):
        d = module.Devices()
        d._manual_result = self.verified()
        first = d.addDiscovered('192.168.1.50', 'Camera', True)
        second = d.addDiscovered('192.168.1.50', 'Camera', True)
        self.assertEqual(second, first)
        self.assertEqual(d.count, 1)
        self.assertEqual(d.manualStatus, 'found')

    def test_unverified_candidate_fails_closed_with_visible_error(self):
        d = module.Devices()
        d._manual_result = {
            'host': '192.168.1.50',
            'camera': True,
            'openipc': True,
            'identityVerified': False,
            'identity': {'verified': False},
            'evidence': [],
        }
        self.assertEqual(d.addDiscovered('192.168.1.50', 'Camera', True), '')
        self.assertEqual(d.count, 0)
        self.assertEqual(d.manualStatus, 'error')
        self.assertTrue(d.manualError)

    @patch('devices_routeaware.fingerprint')
    def test_authenticated_add_passes_secret_only_to_probe(self, probe):
        d = module.Devices()
        probe.return_value = self.verified()
        did = d.authenticateAndAdd('192.168.1.50', 'Camera', 'root', 'session-secret')
        self.assertTrue(did)
        self.assertEqual(probe.call_args.args[2:4], ('root', 'session-secret'))
        self.assertNotIn('session-secret', repr(d.manualResult))
        self.assertNotIn('session-secret', repr(d.items))
        self.assertEqual(d.manualStatus, 'found')


if __name__ == '__main__':
    unittest.main()
