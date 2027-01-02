import itertools
import unittest
import time
from types import SimpleNamespace
from unittest.mock import patch
from PySide6.QtCore import QCoreApplication
from flight_alerts import evaluate_alerts
from flight_time_left import TimeLeftEstimator
from mavlink_runtime import MavlinkRuntime, MavlinkWorker, _bearing_deg
from preflight_check import problems

_app = QCoreApplication.instance() or QCoreApplication([])


class Tests(unittest.TestCase):
    def test_snapshot_marks_stale_fields_while_other_telemetry_remains_current(self):
        worker = MavlinkWorker('udpin:0.0.0.0:14550', 115200)
        now = time.monotonic()
        worker._last_heartbeat = now
        worker._seen.update({'heartbeat': now, 'battery': now - 6, 'gps': now})
        worker._field_seen.update({'batteryVoltage': now - 6, 'gpsFix': now})
        worker._data.update({'batteryVoltage': 12.3, 'gpsFix': 3})
        stale = worker._snapshot()
        self.assertTrue(stale['connected'])
        self.assertFalse(stale['freshness']['batteryVoltage'])
        self.assertIsNone(stale['batteryVoltage'])
        self.assertTrue(stale['freshness']['gpsFix'])
        self.assertEqual(stale['gpsFix'], 3)

    def test_the_link_tells_the_system_number_and_a_controller_that_sends_only_heartbeats(self):
        # Audit 2.1.48, U14: ArduPilot with SYSID_THISMAV != 1; and one whose telemetry rates are 0 («no data yet»).
        import fc_advice

        worker = MavlinkWorker('udpin:0.0.0.0:14550', 115200)
        now = time.monotonic()
        self.assertIsNone(worker._snapshot()['link']['systemId'])
        worker._vehicle, worker._vehicle_since = (3, 1), now - 2
        worker._last_heartbeat = now
        worker._seen['heartbeat'] = now
        link = worker._snapshot()['link']
        self.assertEqual(link['systemId'], 3)
        self.assertFalse(link['onlyHeartbeat'], 'the data are due in the first seconds')
        worker._vehicle_since = now - 20
        quiet = worker._snapshot()
        self.assertTrue(quiet['link']['onlyHeartbeat'])
        self.assertIn('SRn_POSITION', fc_advice.quiet_controller(quiet))
        self.assertIn('номер системи 3', fc_advice.mavlink_control_hint(quiet))
        worker._seen['battery'] = now - 30  # another controller's, before this one
        self.assertTrue(worker._snapshot()['link']['onlyHeartbeat'])
        worker._seen['battery'] = now
        self.assertFalse(worker._snapshot()['link']['onlyHeartbeat'])
        worker.forget_controller()
        self.assertIsNone(worker._snapshot()['link']['systemId'])

    def test_updates_do_not_refresh_other_fields_in_same_group(self):
        worker = MavlinkWorker('udpin:0.0.0.0:14550', 115200)
        with patch('mavlink_runtime.time.monotonic', return_value=10):
            worker._emit('position', groundSpeed=20.0)
        with patch('mavlink_runtime.time.monotonic', return_value=14):
            worker._emit('position', altitude=100.0)
            snapshot = worker._snapshot()
        self.assertIsNone(snapshot['groundSpeed'])
        self.assertFalse(snapshot['freshness']['groundSpeed'])
        self.assertEqual(snapshot['altitude'], 100.0)
        self.assertTrue(snapshot['freshness']['altitude'])

    def test_bearing_points_from_drone_to_home(self):
        home = (50.0, 30.0)
        self.assertAlmostEqual(_bearing_deg((49.99, 30.0), home), 0.0, places=1)  # home is north
        self.assertAlmostEqual(_bearing_deg((50.0, 30.01), home), 270.0, places=1)  # home is west
        self.assertAlmostEqual(_bearing_deg((50.01, 30.0), home), 180.0, places=1)
        self.assertIsNone(_bearing_deg(None, home))
        self.assertIsNone(_bearing_deg(home, home))  # at home: no direction

    def test_home_bearing_follows_position_and_home(self):
        worker = MavlinkWorker('udpin:0.0.0.0:14550', 115200)
        home = SimpleNamespace(get_type=lambda: 'HOME_POSITION', latitude=500000000, longitude=300000000)
        position = SimpleNamespace(
            get_type=lambda: 'GLOBAL_POSITION_INT', lat=499900000, lon=300000000, relative_alt=50000, hdg=9000
        )
        with (
            patch.object(worker, '_account', return_value=True),
            patch('mavlink_runtime.time.monotonic', return_value=10),
        ):
            worker._handle(position)
            self.assertIsNone(worker._snapshot()['homeBearing'])
            worker._handle(home)
            worker._handle(position)
            snapshot = worker._snapshot()
        self.assertAlmostEqual(snapshot['homeBearing'], 0.0, places=1)
        self.assertAlmostEqual(snapshot['homeDistance'], 1112, delta=5)
        self.assertEqual(snapshot['heading'], 90.0)
        self.assertEqual((snapshot['latitude'], snapshot['longitude']), (49.99, 30.0))
        self.assertEqual((snapshot['homeLatitude'], snapshot['homeLongitude']), (50.0, 30.0))

    def test_the_height_stays_0_on_the_ground_while_the_barometer_drifts(self):
        """Bench 2.1.47, bug 5, on ArduPilot and PX4: the take-off point is set when the motors arm."""
        worker = MavlinkWorker('udpin:0.0.0.0:14550', 115200)

        def look(armed, height, late=0.0):
            source = {'get_srcSystem': lambda: 1, 'get_srcComponent': lambda: 1}
            position = SimpleNamespace(
                get_type=lambda: 'GLOBAL_POSITION_INT',
                lat=0,
                lon=0,
                relative_alt=round(height * 1000),
                hdg=9000,
                **source,
            )
            heartbeat = SimpleNamespace(
                get_type=lambda: 'HEARTBEAT', base_mode=128 if armed else 0, custom_mode=0, type=2, autopilot=3,
                system_status=3, mavlink_version=3, **source,
            )  # fmt: skip
            with patch.object(worker, '_account', return_value=True):
                worker._handle(heartbeat)
                worker._last_heartbeat -= late
                worker._handle(position)
            snapshot = worker._snapshot()
            return snapshot['altitude'], snapshot['relativeAltitude']

        for height in (0.6, 2.2, -1.9):
            self.assertEqual(look(False, height), (0, 0))
        self.assertEqual(look(False, 7.0, late=4.0), (7.0, 7.0), 'the arm state is old: never hidden')
        for height in (1.4, 40.0):
            self.assertEqual(look(True, height), (height, height))
        self.assertEqual(look(False, 38.0), (38.0, 38.0))
        self.assertEqual(look(False, 1.2), (0, 0))

    def test_an_ardupilot_names_its_switches_a_px4_never_does(self):
        """Before the first RCn_OPTION: False = «still being read», so a handover says to wait; PX4: not known."""
        for autopilot, known in ((3, False), (12, None)):
            worker = MavlinkWorker('udpin:0.0.0.0:14550', 115200)
            heartbeat = SimpleNamespace(
                get_type=lambda: 'HEARTBEAT', base_mode=0, custom_mode=0, type=2, autopilot=autopilot,
                system_status=3, mavlink_version=3, get_srcSystem=lambda: 1, get_srcComponent=lambda: 1,
            )  # fmt: skip
            with patch.object(worker, '_account', return_value=True):
                worker._handle(heartbeat)
            snapshot = worker._snapshot()
            self.assertIs(snapshot.get('fcSwitchesKnown'), known)
            self.assertIsNone(snapshot.get('fcSwitches'))

    def test_one_height_over_the_take_off_point_not_the_one_over_the_sea(self):
        hud = SimpleNamespace(get_type=lambda: 'VFR_HUD', groundspeed=3.0, heading=90, alt=195.0, climb=0.0)
        position = SimpleNamespace(
            get_type=lambda: 'GLOBAL_POSITION_INT', lat=499900000, lon=300000000, relative_alt=15000, hdg=9000
        )

        def heights(*messages):
            seen = []
            with patch('mavlink_runtime.time.monotonic', return_value=10):
                worker = MavlinkWorker('udpin:0.0.0.0:14550', 115200)
            with patch.object(worker, '_account', return_value=True):
                for at, message in messages:
                    with patch('mavlink_runtime.time.monotonic', return_value=at):
                        worker._handle(message)
                        seen.append(worker._snapshot()['altitude'])
            return seen

        self.assertEqual(heights((10, hud), (11, position), (12, hud), (12.1, position)), [None, 15.0, 15.0, 15.0])
        self.assertEqual(heights((10, hud), (17, hud)), [None, 195.0], 'a controller that tells only this one')

    def test_ardupilot_wind_estimate_for_the_compass(self):
        worker = MavlinkWorker('udpin:0.0.0.0:14550', 115200)
        wind = SimpleNamespace(get_type=lambda: 'WIND', direction=-90.0, speed=6.4, speed_z=0.0)
        with (
            patch.object(worker, '_account', return_value=True),
            patch('mavlink_runtime.time.monotonic', return_value=10),
        ):
            worker._handle(wind)
            snapshot = worker._snapshot()
        self.assertEqual((snapshot['windFromDeg'], snapshot['windSpeed']), (270.0, 6.4))

    def test_battery_message_without_voltage_does_not_refresh_old_voltage(self):
        worker = MavlinkWorker('udpin:0.0.0.0:14550', 115200)
        with patch('mavlink_runtime.time.monotonic', return_value=10):
            worker._emit('battery', batteryVoltage=12.3)
        msg = SimpleNamespace(
            get_type=lambda: 'BATTERY_STATUS', voltages=[65535], current_battery=100, battery_remaining=80
        )
        with (
            patch.object(worker, '_account', return_value=True),
            patch('mavlink_runtime.time.monotonic', return_value=16),
        ):
            worker._handle(msg)
            snapshot = worker._snapshot()
        self.assertIsNone(snapshot['batteryVoltage'])
        self.assertFalse(snapshot['freshness']['batteryVoltage'])
        self.assertTrue(snapshot['freshness']['current'])
        self.assertEqual(snapshot['current'], 1.0)

    def test_a_second_battery_is_not_mixed_with_the_first(self):
        def status(number, mah):
            return SimpleNamespace(
                get_type=lambda: 'BATTERY_STATUS',
                id=number,
                voltages=[4000] * 4,
                current_battery=1000,
                battery_remaining=80 - number,
                current_consumed=mah,
            )

        worker = MavlinkWorker('udpin:0.0.0.0:14550', 115200)
        worker._account = lambda *_: True
        for message in (status(1, 7), status(0, 500), status(1, 8)):
            worker._handle(message)
        self.assertEqual((worker._data['consumedMah'], worker._data['batteryRemaining']), (500, 80))
        worker.forget_controller()
        worker._handle(status(1, 9))
        self.assertEqual(worker._data['consumedMah'], 9, 'a drone whose only battery has another number')

    def test_the_voltage_of_two_batteries_does_not_take_turns(self):
        """PX4 tells the emptiest battery's voltage in SYS_STATUS and every battery's own in BATTERY_STATUS."""

        def system(volts):
            return SimpleNamespace(
                get_type=lambda: 'SYS_STATUS', voltage_battery=volts, current_battery=900, battery_remaining=40
            )

        def battery(number, volts):
            return SimpleNamespace(
                get_type=lambda: 'BATTERY_STATUS',
                id=number,
                voltages=[volts, 65535],
                current_battery=900,
                battery_remaining=40,
                current_consumed=500,
            )

        def shown(autopilot, *messages):
            worker = MavlinkWorker('udpin:0.0.0.0:14550', 115200)
            worker._account = lambda *_: True
            worker._data['autopilotType'] = autopilot
            seen = []
            for message in messages:
                worker._handle(message)
                seen.append(worker._data.get('batteryVoltage'))
            return worker, seen

        flight = (battery(0, 46900), battery(1, 50900), system(50900), battery(0, 46800), system(50900))
        worker, seen = shown('PX4', *flight)
        self.assertEqual(seen, [46.9, 46.9, 46.9, 46.8, 46.8])
        worker._battery_heard[0] = (time.monotonic() - 60, 0.5)
        worker._battery_says['batteryVoltage'] = time.monotonic() - 60
        worker._handle(system(45000))
        self.assertEqual(worker._data['batteryVoltage'], 45, 'its own message has stopped')
        # One battery: both tell of it, the newer one counts, so a falling voltage is never late.
        self.assertEqual(shown('PX4', battery(0, 46900), system(43000))[1], [46.9, 43])
        # ArduPilot's SYS_STATUS is the first battery's: a fall is not late with two batteries either.
        ardupilot = shown('ARDUPILOTMEGA', battery(0, 46900), battery(1, 50900), system(43000))[1]
        self.assertEqual(ardupilot, [46.9, 46.9, 43])

    def test_the_cells_after_the_tenth_are_counted(self):
        """12S with its cells told one by one: 10 in «voltages», the rest in «voltages_ext»; 39 V took turns with 46,8 V."""
        worker = MavlinkWorker('udpin:0.0.0.0:14550', 115200)
        worker._account = lambda *_: True
        for number in (0, 1):
            worker._handle(
                SimpleNamespace(
                    get_type=lambda: 'BATTERY_STATUS',
                    id=number,
                    voltages=[3900] * 10,
                    voltages_ext=[3900, 3900, 0, 0],
                    current_battery=900,
                    battery_remaining=40,
                    current_consumed=500,
                )
            )
        self.assertAlmostEqual(worker._data['batteryVoltage'], 46.8)
        self.assertEqual((worker._data['cellCount'], worker._data['cellVoltage']), (12, 3.9))
        other = worker._other_batteries[1][1]
        self.assertEqual((round(other['batteryVoltage'], 1), other['cellCount']), (46.8, 12))

    def test_sys_status_of_another_battery_does_not_take_turns_with_battery_status(self):
        """PX4 with two batteries (second review of PR 1085): the percent jumped 80 → 40 → 80, with one battery's mAh."""

        def system(percent):
            return SimpleNamespace(
                get_type=lambda: 'SYS_STATUS', voltage_battery=15000, current_battery=900, battery_remaining=percent
            )

        def battery(percent, amps=1000):
            return SimpleNamespace(
                get_type=lambda: 'BATTERY_STATUS',
                id=0,
                voltages=[4000] * 4,
                current_battery=amps,
                battery_remaining=percent,
                current_consumed=500,
            )

        worker = MavlinkWorker('udpin:0.0.0.0:14550', 115200)
        worker._account = lambda *_: True
        seen = []
        for message in (system(40), battery(-1, -1), system(40), battery(80), system(40), battery(79), system(40)):
            worker._handle(message)
            seen.append((worker._data['batteryRemaining'], worker._data['current']))
        self.assertEqual(seen, [(40, 9), (40, 9), (40, 9), (80, 10), (80, 10), (79, 10), (79, 10)])
        worker.forget_controller()
        worker._handle(system(40))
        self.assertEqual(worker._data['batteryRemaining'], 40, 'a drone that sends only this one')

    def battery_drone(self, messages, ground=0):
        """One sample a second of ("sys" or a battery's number, percent, volts a cell[, function[, cells]]); the last snapshot.
        (None, seconds) = nothing comes so long, ("new",) = another connection. The first ``ground`` messages: motors off."""
        worker = MavlinkWorker('udpin:0.0.0.0:14550', 115200)
        worker._account = lambda *_: True
        at = 1000
        for turn, message in enumerate(messages):
            if message[0] == 'new':
                worker.forget_controller()
                continue
            at += message[1] if message[0] is None else 1
            if message[0] is None:
                continue
            who, percent, cell, *function = message
            common = {'battery_remaining': percent, 'current_battery': 1000}
            if who == 'sys':
                msg = SimpleNamespace(get_type=lambda: 'SYS_STATUS', voltage_battery=int(cell * 4000), **common)
            else:
                msg = SimpleNamespace(
                    get_type=lambda: 'BATTERY_STATUS',
                    id=who,
                    voltages=[round(cell * 1000)] * (function[1] if function[1:] else 4),
                    current_consumed=500,
                    battery_function=function[0] if function else 0,
                    **common,
                )
            with patch('mavlink_runtime.time.monotonic', return_value=float(at)):
                worker._last_heartbeat = float(at)
                worker._data['armed'] = turn >= ground
                worker._handle(msg)
                worker._field_seen['armed'] = worker._seen['heartbeat'] = float(at)
                snapshot = worker._snapshot()
        return snapshot

    def battery_alarm(self, messages, ground=0):
        alerts = evaluate_alerts(self.battery_drone(messages, ground), {'cellVoltageMin': 3.5})
        return [a['text'] for a in alerts if a['code'] == 'cell-voltage-low']

    def test_the_alarm_hears_the_weaker_of_two_batteries(self):
        """First review of PR 1091: the second battery's own figures went nowhere, and the alarm was silent."""
        px4 = [('sys', 8, 3.8), (0, 60, 3.8), (1, 8, 3.6)] * 3
        ardupilot = [('sys', 60, 3.8), (0, 60, 3.8), (1, 40, 3.3)] * 3
        for turn in range(3):  # whatever comes last
            self.assertEqual(self.battery_alarm(px4[turn:]), ['Батарея розряджена: 8%'], turn)
            self.assertEqual(self.battery_alarm(ardupilot[turn:]), ['Низька напруга: 3,30 В на банку'], turn)
            self.assertEqual(self.battery_drone(px4[turn:])['batteryRemaining'], 60, 'one battery for the time left')
        self.assertEqual(self.battery_alarm([(0, 60, 3.8), (1, 12, 3.6), (2, 5, 3.6)]), ['Батарея розряджена: 5%'])
        self.assertEqual(self.battery_alarm([(0, 7, 3.6), (1, 12, 3.6)]), ['Батарея розряджена: 7%'])
        self.assertEqual(self.battery_alarm([(0, 60, 3.8), (1, 5, 3.2, 4)]), [], "the payload's own battery")

    def test_a_dying_avionics_battery_is_heard(self):
        """Second review of PR 1091: only the payload's battery (function 4) is left out."""
        drone = self.battery_drone([(0, 60, 3.8), (1, 8, 3.6, 3)] * 3)
        self.assertEqual(self.battery_alarm([(0, 60, 3.8), (1, 8, 3.6, 3)] * 3), ['Батарея розряджена: 8%'])
        self.assertEqual([p['short'] for p in problems({}, drone, {})], ['Батарея: 8 %'])
        self.assertEqual(problems({}, self.battery_drone([(0, 60, 3.8), (1, 8, 3.2, 4)] * 3), {}), [])

    def test_the_preflight_check_hears_the_lowest_cell_of_two_batteries(self):
        drone = self.battery_drone([(0, 90, 3.9), (1, 40, 3.3)] * 3)
        self.assertEqual([p['short'] for p in problems({}, drone, {})], ['Батарея: 3,30 В/банку'])
        # Only a total voltage: the first battery's cells, where that can be.
        drone = self.battery_drone([(0, 90, 3.9), (1, 40, 13.2, 0, 1)] * 3)
        self.assertEqual([p['short'] for p in problems({}, drone, {})], ['Батарея: 3,30 В/банку'])

    def test_a_battery_without_its_own_cells_is_not_judged_by_an_impossible_voltage(self):
        """Second review of PR 1091: a healthy 3S beside a 6S gave «2,05 В на банку» for the whole flight."""
        for volts in (12.3, 0.3):  # a 3S beside a 6S; a battery monitor with nothing on it
            pair = [(0, 90, 3.9, 0, 6), (1, 100, volts, 0, 1)] * 3
            self.assertEqual(self.battery_alarm(pair), [], volts)
            self.assertEqual(problems({}, self.battery_drone(pair), {}), [], volts)
        self.assertEqual(
            self.battery_alarm([(0, 90, 3.9, 0, 6), (1, 7, 12.3, 0, 1)] * 3), ['Батарея розряджена: 7%'], 'its percent'
        )
        low = [(0, 90, 3.9, 0, 6), (1, 40, 19.8, 0, 1)] * 3
        self.assertEqual(self.battery_alarm(low), ['Низька напруга: 3,30 В на банку'], 'an equal pack')
        for volts, text in ((12.3, []), (19.8, ['Низька напруга: 19,8 В (поріг польотника 21,0 В)'])):
            drone = self.battery_drone([(0, 90, 24.0, 0, 1), (1, 40, volts, 0, 1)] * 3) | {'fcLowVolt': 21.0}
            alerts = evaluate_alerts(drone, {'cellVoltageMin': 3.5})
            self.assertEqual(
                [a['text'] for a in alerts if a['code'] == 'cell-voltage-low'], text, "the pack's threshold"
            )

    @staticmethod
    def pair(volts, cells=6):
        """The first battery healthy; the second tells only its total voltage."""
        return [(0, 90, 3.9, 0, cells), (1, 40, volts, 0, 1)] * 3

    def test_a_battery_with_only_its_total_voltage_alarms_to_the_end(self):
        """Third review of PR 1091: silent again as soon as it sank under 3.0 V a cell."""
        told, pack = [], []
        for cell in (3.8, 3.3, 2.9, 2.6, 0.1):  # the last one: its wire came off in flight
            told += self.pair(6 * cell)
            pack += [(0, 90, 24.0, 0, 1), (1, 40, 6 * cell, 0, 1)] * 3
            words = f'{cell:.2f}'.replace('.', ',')
            low, drone = cell < 3.5, self.battery_drone(told)
            self.assertEqual(self.battery_alarm(told), [f'Низька напруга: {words} В на банку'] * low, cell)
            self.assertEqual([p['short'] for p in problems({}, drone, {})], [f'Батарея: {words} В/банку'] * low)
            self.assertEqual([round(b['cellVoltage'] or 0, 2) for b in drone['otherBatteries']], [cell])
            alerts = evaluate_alerts(self.battery_drone(pack) | {'fcLowVolt': 21.0}, {'cellVoltageMin': 3.5})
            self.assertEqual(len([a for a in alerts if a['code'] == 'cell-voltage-low']), low, ('the pack', cell))
        # A link lost in flight does not start the memory anew.
        self.assertEqual(
            self.battery_alarm(self.pair(22.8) + [(None, 60)] + self.pair(17.4)), ['Низька напруга: 2,90 В на банку']
        )

    def test_another_battery_or_connection_starts_the_memory_of_its_voltage_anew(self):
        six, three = self.pair(22.8), self.pair(12.3)
        for between in ([('new',)], [(1, 0, 0.3, 0, 1)], [(None, 20)], []):
            told = six + between + three
            self.assertEqual(self.battery_alarm(told, ground=len(told) - 1), [], between)
            self.assertEqual(problems({}, self.battery_drone(told, ground=len(told) - 1), {}), [], between)

    def test_the_payloads_battery_is_never_the_main_one_beside_another(self):
        payload, flight = (0, 20, 3.6, 4), (1, 70, 3.9)
        for told in ([payload, flight] * 3, [flight, payload] * 3):
            self.assertEqual(self.battery_drone(told)['batteryRemaining'], 70)
        silent = [(0, 70, 3.9), (1, 20, 3.6, 4)] * 3 + [(1, 20, 3.6, 4)] * 8
        self.assertIsNone(self.battery_drone(silent)['batteryRemaining'], 'the flight battery fell silent')
        self.assertEqual(self.battery_drone([payload] * 3)['batteryRemaining'], 20, 'the only one there is')

    def test_batteries_told_seconds_apart_do_not_take_turns(self):
        """A slow link: each battery every 6 or 12 s, SYS_STATUS every second (PX4's is of the emptiest battery)."""
        for every, other_at, px4 in itertools.product((6, 12), (1, 3, 5, 6), (False, True)):
            worker = MavlinkWorker('udpin:0.0.0.0:14550', 115200)
            worker._account = lambda *_: True
            estimator, silent, seen, shown = TimeLeftEstimator(), 0, set(), []
            for t in range(300):
                first, second = 90 - t / 6, 9
                messages = [('sys', second if px4 else first)]
                messages += [(0, first)] * (t % every == 0) + [(1, second)] * ((t - other_at) % every == 0)
                with patch('mavlink_runtime.time.monotonic', return_value=1000.0 + t):
                    for who, percent in messages:
                        common = {'battery_remaining': round(percent), 'current_battery': 2000}
                        msg = SimpleNamespace(voltage_battery=15200, get_type=lambda: 'SYS_STATUS', **common)
                        if who != 'sys':
                            msg = SimpleNamespace(
                                get_type=lambda: 'BATTERY_STATUS',
                                id=who,
                                voltages=[3800] * 4,
                                current_consumed=int(t * 20 / 3.6),
                                **common,
                            )
                        worker._handle(msg)
                    worker._last_heartbeat = 1000.0 + t
                    worker._data.update(armed=True, autopilotType='ARDUPILOTMEGA')
                    worker._field_seen['armed'] = worker._seen['heartbeat'] = 1000.0 + t
                    snapshot = worker._snapshot()
                estimator.feed(snapshot, float(t))
                if t < 30:
                    continue  # how often each comes is not known yet
                seen.add(None if snapshot['batteryRemaining'] is None else snapshot['batteryRemaining'] > 20)
                alarm = [a['text'] for a in evaluate_alerts(snapshot, {'cellVoltageMin': 3.5})]
                silent += 'Батарея розряджена: 9%' not in alarm
                if t >= 100:
                    figure = estimator.estimate(float(t), 0, 0)
                    shown.append(figure['seconds'] / (first * 6) if figure['available'] else None)
            case = (every, other_at, px4)
            self.assertEqual((seen, silent), ({True}, 0), case)
            self.assertTrue(all(ratio is not None and 0.75 < ratio < 1.25 for ratio in shown), (case, shown))

    def test_no_order_of_the_battery_messages_loses_the_alarm(self):
        for weak, order in itertools.product(('sys', 0, 1), itertools.permutations(('sys', 0, 1))):
            messages = [(who, 8 if who == weak else 60, 3.8) for who in order] * 2
            self.assertEqual(self.battery_alarm(messages), ['Батарея розряджена: 8%'], (weak, order))

    def test_battery_status_that_stops_gives_way_to_sys_status(self):
        both = [('sys', 50, 3.8), (0, 50, 3.8)] * 3
        self.assertEqual(self.battery_drone(both + [('sys', 9, 3.6)] * 3)['batteryRemaining'], 50, 'not for 5 s')
        later = self.battery_drone(both + [('sys', 9, 3.6)] * 8)
        self.assertEqual((later['batteryRemaining'], later['current']), (9, 10))
        # The first battery fell silent, the second did not.
        self.assertEqual(self.battery_drone([(0, 60, 3.8)] * 3 + [(1, 40, 3.7)] * 8)['batteryRemaining'], 40)

    def test_battery_status_gives_cells_and_consumed(self):
        worker = MavlinkWorker('udpin:0.0.0.0:14550', 115200)
        msg = SimpleNamespace(
            get_type=lambda: 'BATTERY_STATUS',
            voltages=[4100, 4120, 4080, 4100] + [65535] * 6,
            current_battery=2050,
            battery_remaining=60,
            current_consumed=730,
        )
        with (
            patch.object(worker, '_account', return_value=True),
            patch('mavlink_runtime.time.monotonic', return_value=16),
        ):
            worker._handle(msg)
            snapshot = worker._snapshot()
        self.assertEqual((snapshot['cellCount'], snapshot['cellVoltage'], snapshot['consumedMah']), (4, 4.1, 730))

    def test_runtime_can_defer_worker_until_qt_startup_completes(self):
        with patch.object(MavlinkRuntime, 'start') as start:
            runtime = MavlinkRuntime(auto_start=False)
            start.assert_not_called()
            self.assertIsNone(runtime._worker)

    def test_explicit_start_respects_disabled_setting(self):
        runtime = MavlinkRuntime(auto_start=False)
        runtime._enabled = False
        with patch('mavlink_runtime.MavlinkWorker') as worker:
            runtime.start()
            worker.assert_not_called()

    def test_current_worker_failure_clears_last_live_values(self):
        runtime = MavlinkRuntime(auto_start=False)
        runtime._telemetry = {'connected': True, 'batteryVoltage': 12.3}
        runtime._on_error(runtime._generation, 'failed')
        self.assertFalse(runtime.telemetry['connected'])
        self.assertNotIn('batteryVoltage', runtime.telemetry)

    def test_outdated_worker_failure_does_not_clear_new_connection(self):
        runtime = MavlinkRuntime(auto_start=False)
        runtime._telemetry = {'connected': True, 'batteryVoltage': 12.3}
        runtime._on_error(runtime._generation - 1, 'old failure')
        self.assertTrue(runtime.telemetry['connected'])
        self.assertEqual(runtime.telemetry['batteryVoltage'], 12.3)

    def test_the_listener_takes_telemetry_from_this_pc_only(self):
        """Audit 2026-12-15, B11: an older setting «udpin:0.0.0.0:14550» moves to this PC only."""
        import mavlink_runtime

        class Settings:
            def __init__(self):
                self.values = {'mavlink/endpoint': 'udpin:0.0.0.0:14550'}

            def value(self, key, default=None):
                return self.values.get(key, default)

            def setValue(self, key, value):
                self.values[key] = value

        settings = Settings()
        with patch('mavlink_runtime.app_paths.settings', return_value=settings):
            runtime = MavlinkRuntime(auto_start=False)
        self.assertEqual(runtime.endpoint, 'udpin:127.0.0.1:14550')
        self.assertEqual(settings.values['mavlink/endpoint'], 'udpin:127.0.0.1:14550')
        self.assertEqual(mavlink_runtime.PRESETS['UDP Listen'], mavlink_runtime.DEFAULT_ENDPOINT)
        settings.values['mavlink/endpoint'] = 'udpin:192.168.1.5:14550'
        with patch('mavlink_runtime.app_paths.settings', return_value=settings):
            self.assertEqual(
                MavlinkRuntime(auto_start=False).endpoint, 'udpin:192.168.1.5:14550', 'typed by hand: kept'
            )


if __name__ == '__main__':
    unittest.main()
