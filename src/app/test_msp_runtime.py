import math
import struct
import unittest
from msp_runtime import (
    MSP_ALTITUDE,
    MSP_ANALOG,
    MSP_ATTITUDE,
    MSP_BATTERY_STATE,
    MSP_RAW_GPS,
    MSP_STATUS,
    MSP_STATUS_EX,
    MspParser,
    MspRuntime,
    build_request,
    crc8_dvb_s2,
)


def response_v1(command, payload=b''):
    checksum = len(payload) ^ command
    for value in payload:
        checksum ^= value
    return b'$M>' + bytes((len(payload), command)) + payload + bytes((checksum,))


class MspRuntimeTests(unittest.TestCase):
    def test_v1_parser_handles_fragmented_frame(self):
        parser = MspParser()
        frame = response_v1(MSP_ATTITUDE, struct.pack('<hhh', 125, -35, 270))
        self.assertEqual(parser.feed(frame[:4]), [])
        parsed = parser.feed(frame[4:])
        self.assertEqual(len(parsed), 1)
        self.assertEqual(parsed[0].command, MSP_ATTITUDE)

    def test_bad_checksum_is_rejected(self):
        parser = MspParser()
        frame = bytearray(response_v1(MSP_ALTITUDE, struct.pack('<i', 1234)))
        frame[-1] ^= 0xFF
        self.assertEqual(parser.feed(frame), [])
        self.assertEqual(parser.checksum_errors, 1)

    def test_read_only_allowlist_rejects_control_command(self):
        with self.assertRaises(ValueError):
            build_request(200)

    def test_runtime_decodes_received_values_only_and_marks_stale_fields(self):
        now = [10.0]
        runtime = MspRuntime(clock=lambda: now[0])
        runtime.feed(response_v1(MSP_ATTITUDE, struct.pack('<hhh', 125, -35, 270)))
        runtime.feed(response_v1(MSP_RAW_GPS, struct.pack('<BBiihHH', 2, 11, 500000000, 300000000, 123, 450, 900)))
        telemetry = runtime.telemetry
        self.assertTrue(telemetry['connected'])
        self.assertTrue(telemetry['freshness']['roll'])
        self.assertEqual(telemetry['roll'], 12.5)
        self.assertEqual(telemetry['pitch'], -3.5)
        self.assertEqual(telemetry['groundSpeed'], 4.5)
        self.assertEqual((telemetry['latitude'], telemetry['longitude']), (50.0, 30.0))
        self.assertIsNone(telemetry['armed'])
        now[0] += runtime.STALE_SECONDS + 0.1
        stale = runtime.telemetry
        self.assertFalse(stale['connected'])
        self.assertEqual(stale['health'], 'stale')
        self.assertNotIn('roll', stale)
        self.assertFalse(stale['freshness']['roll'])

    def test_status_decodes_arm_flag_and_goes_unknown_when_stale(self):
        now = [10.0]
        runtime = MspRuntime(clock=lambda: now[0])
        runtime.feed(response_v1(MSP_STATUS, struct.pack('<HHHIB', 125, 0, 1, 0x1, 0)))
        self.assertIs(runtime.telemetry['armed'], True)
        runtime.feed(response_v1(MSP_STATUS_EX, struct.pack('<HHHIB', 125, 0, 1, 0x4, 0)))
        self.assertIs(runtime.telemetry['armed'], False)
        now[0] += runtime.STALE_SECONDS + 0.1
        self.assertIsNone(runtime.telemetry['armed'])  # an old answer is not "disarmed"
        self.assertEqual(len(build_request(MSP_STATUS_EX)), 6)

    def test_no_frame_observation_does_not_synthesize_disconnected(self):
        t = MspRuntime(clock=lambda: 10.0).telemetry
        self.assertIsNone(t['connected'])
        self.assertIsNone(t['health'])

    def test_field_freshness_is_independent_of_recent_link_frames(self):
        now = [10.0]
        runtime = MspRuntime(clock=lambda: now[0])
        runtime.feed(response_v1(MSP_ANALOG, struct.pack('<BHHH', 12, 100, 75, 250)))
        for _ in range(4):  # other answers keep the link alive while ANALOG is not answered again
            now[0] += 2.5
            runtime.feed(response_v1(MSP_ATTITUDE, struct.pack('<hhh', 125, -35, 270)))
        telemetry = runtime.telemetry
        self.assertTrue(telemetry['connected'])
        self.assertFalse(telemetry['freshness']['batteryVoltage'])
        self.assertNotIn('batteryVoltage', telemetry)
        self.assertTrue(telemetry['freshness']['roll'])
        self.assertEqual(telemetry['roll'], 12.5)

    def test_a_value_survives_a_late_or_lost_answer_in_the_polling_round(self):
        # Owner's drone 2026-12-10: RAW_GPS is asked once every 2.5 s (10 questions, 250 ms apart); an answer a bit
        # late or lost dropped «gpsFix» at 3 s and «GPS: немає фіксу» flickered amber ↔ «усе працює».
        now = [10.0]
        runtime = MspRuntime(clock=lambda: now[0])
        gps = struct.pack('<BBiihHH', 0, 0, 0, 0, 0, 0, 0)
        for step in range(40):
            now[0] += 0.25
            if step % 10 == 0 and step != 20:  # the round's GPS answer; the one at step 20 was lost
                runtime.feed(response_v1(MSP_RAW_GPS, gps))
            else:
                runtime.feed(response_v1(MSP_ATTITUDE, struct.pack('<hhh', 0, 0, 0)))
            self.assertEqual(runtime.telemetry.get('gpsFix'), 0, f'at step {step}')
            self.assertEqual(runtime.telemetry.get('satellites'), 0)

    def test_armed_still_goes_unknown_after_three_seconds_while_other_answers_come(self):
        now = [10.0]
        runtime = MspRuntime(clock=lambda: now[0])
        runtime.feed(response_v1(MSP_STATUS, struct.pack('<HHHIB', 125, 0, 1, 0x0, 0)))
        self.assertIs(runtime.telemetry['armed'], False)
        for _ in range(4):
            now[0] += 1.0
            runtime.feed(response_v1(MSP_ATTITUDE, struct.pack('<hhh', 0, 0, 0)))
        self.assertIsNone(runtime.telemetry['armed'])

    def test_the_height_over_the_take_off_point_only_with_a_sensor_behind_it(self):
        """Bench 2.1.45, bug 3: Betaflight without a barometer or GPS answers MSP_ALTITUDE with 0: that is no height."""
        for sensors, height in ((0x01, None), (0x03, 12.34), (0x09, 12.34)):  # ACC only; + BARO; + GPS
            runtime = MspRuntime()
            runtime.feed(response_v1(MSP_STATUS, struct.pack('<HHHIB', 125, 0, sensors, 0x1, 0)))
            runtime.feed(response_v1(MSP_ALTITUDE, struct.pack('<i', 1234)))
            self.assertEqual(runtime.telemetry.get('relativeAltitude'), height, sensors)

    def test_the_height_never_takes_turns_with_the_gps_height_over_the_sea(self):
        """Bench 2.1.46: a drone with GPS on the table showed 0 m and its height over the sea in turn."""

        def status(sensors, armed):
            return response_v1(MSP_STATUS, struct.pack('<HHHIB', 125, 0, sensors, int(armed), 0))

        def gps(sea):
            return response_v1(MSP_RAW_GPS, struct.pack('<BBiihHH', 2, 11, 500000000, 300000000, sea, 0, 0))

        def heights(runtime):
            return runtime.telemetry.get('altitude'), runtime.telemetry.get('relativeAltitude')

        for sensors in (0x0B, 0x09):  # BARO + GPS; GPS only
            runtime, seen = MspRuntime(), set()
            runtime.feed(gps(180))
            for armed, over in ((False, 0), (True, 0), (True, 15), (True, 30)):
                runtime.feed(status(sensors, armed))
                for frame in (gps(180 + over), response_v1(MSP_ALTITUDE, struct.pack('<i', over * 100))):
                    runtime.feed(frame)
                    seen.add(heights(runtime)[0])
                self.assertEqual(heights(runtime), (over, over))
            self.assertLessEqual(seen - {None}, {0, 15, 30}, sensors)
        # An older Betaflight with GPS and no barometer answers MSP_ALTITUDE with 0 for ever: from its GPS, over the place
        # it was armed at; connected in the air, that place is not known: no height, never the one over the sea.
        for start, height in ((False, 40), (True, None)):
            runtime = MspRuntime()
            for armed, sea in ((start, 180), (True, 180), (True, 220)):
                runtime.feed(gps(sea))
                runtime.feed(status(0x09, armed))
                runtime.feed(response_v1(MSP_ALTITUDE, struct.pack('<i', 0)))
                runtime.feed(gps(sea))
            self.assertEqual(heights(runtime), (height, height))
        runtime.start_polling(same_controller=False)
        self.assertFalse(runtime._own_height, 'another drone: asked anew')

    def test_the_height_stays_0_on_the_ground_while_the_barometer_drifts(self):
        """Bench 2.1.47, bug 5: 1–2 m on the table before arming; Betaflight and INAV set 0 only when the motors arm."""

        def look(runtime, armed, height, sensors=0x03):
            runtime.feed(response_v1(MSP_STATUS, struct.pack('<HHHIB', 125, 0, sensors, int(armed), 0)))
            runtime.feed(response_v1(MSP_ALTITUDE, struct.pack('<i', round(height * 100))))
            return runtime.telemetry.get('altitude'), runtime.telemetry.get('relativeAltitude')

        for sensors in (0x03, 0x0B):  # barometer; + GPS (a disarmed Betaflight then gives its height over the sea)
            runtime = MspRuntime()
            for height in (0.4, 1.3, 2.1, -1.8, 181.0 if sensors == 0x0B else 3.5):
                self.assertEqual(look(runtime, False, height, sensors), (0, 0), (sensors, height))
            for height in (0.0, 1.4, 30.0, -4.0):
                self.assertEqual(look(runtime, True, height, sensors), (height, height), 'armed: always as it is')
            self.assertEqual(look(runtime, False, 28.5, sensors), (28.5, 28.5), 'disarmed in the air, or on a roof')
            self.assertEqual(look(runtime, False, 1.6, sensors), (0, 0), 'landed where it took off')
            runtime.start_polling(same_controller=False)
            self.assertEqual(look(runtime, False, 6.0, sensors), (0, 0), 'another drone: not flown yet')
        # The arm state not known (a station opened in the air whose status is late): the height is never hidden.
        runtime = MspRuntime()
        look(runtime, True, 12.0)
        runtime._values['armed'] = None
        runtime.feed(response_v1(MSP_ALTITUDE, struct.pack('<i', 150)))
        self.assertEqual(runtime.telemetry.get('altitude'), 1.5)

    def test_the_height_over_the_sea_is_not_shown_after_the_landing(self):
        """Betaflight with GPS (position.c of 4.2–2025.12) answers MSP_ALTITUDE with the height over the sea whenever its
        motors are off, also after a flight; the height asked just before the status that tells the landing too."""

        def feed(runtime, *, sea, height, armed, status_first=True):
            status = response_v1(MSP_STATUS, struct.pack('<HHHIB', 125, 0, 0x0B, int(armed), 0))
            runtime.feed(response_v1(MSP_RAW_GPS, struct.pack('<BBiihHH', 2, 11, 500000000, 300000000, sea, 0, 0)))
            shown = []
            frames = [status, response_v1(MSP_ALTITUDE, struct.pack('<i', round(height * 100)))]
            for frame in frames if status_first else reversed(frames):
                runtime.feed(frame)
                shown.append(runtime.telemetry.get('relativeAltitude'))
            self.assertEqual(shown[-1], runtime.telemetry.get('altitude'))
            return shown

        for connected_in_the_air in (False, True):
            for status_first in (True, False):
                with self.subTest(connected_in_the_air=connected_in_the_air, status_first=status_first):
                    runtime = MspRuntime()
                    if not connected_in_the_air:
                        feed(runtime, sea=181, height=181.0, armed=False)
                        feed(runtime, sea=181, height=0.0, armed=True)
                    else:  # climbing: the two heights are asked a second apart
                        feed(runtime, sea=201, height=30.0, armed=True)
                    self.assertEqual(feed(runtime, sea=211, height=30.0, armed=True)[-1], 30.0)
                    self.assertEqual(feed(runtime, sea=182, height=1.0, armed=True)[-1], 1.0)
                    self.assertEqual(
                        set(feed(runtime, sea=182, height=181.6, armed=False, status_first=status_first)) - {1.0}, {0.0}
                    )
                    self.assertEqual(feed(runtime, sea=182, height=181.9, armed=False), [0.0, 0.0], 'and it stays so')
                    self.assertEqual(feed(runtime, sea=184, height=2.5, armed=True)[-1], 2.5, 'the next flight')
        # Disarmed in the air or on a roof: the real height over the place it took off from, not 0 and not the sea's.
        runtime = MspRuntime()
        feed(runtime, sea=181, height=181.0, armed=False)
        feed(runtime, sea=181, height=0.0, armed=True)
        feed(runtime, sea=211, height=30.0, armed=True)
        self.assertEqual(feed(runtime, sea=209, height=209.0, armed=False)[-1], 28.0)
        # In flight the controller's own height is never changed, whatever the GPS says (a start just over the sea).
        runtime = MspRuntime()
        feed(runtime, sea=8, height=8.0, armed=False)
        feed(runtime, sea=8, height=0.0, armed=True)
        for height in (110.0, 118.0, 126.0):
            self.assertEqual(feed(runtime, sea=118, height=height, armed=True, status_first=False)[-1], height)

    def test_a_start_the_link_did_not_see_is_not_taken_in_the_air(self):
        """The link is lost on the ground, the drone takes off, and the first answer after that is the GPS's: its height in
        the air became the start, and the OSD showed −100 m after the landing."""
        for away in (4.0, 60.0):
            for sensors, in_the_air, landed in ((0x0B, 100.0, 0.0), (0x09, 100.0, 0.0)):
                with self.subTest(away=away, sensors=sensors):
                    now = [100.0]
                    runtime = MspRuntime(clock=lambda now=now: now[0])
                    own = sensors & 0x02  # else a Betaflight without a height of its own: from the GPS

                    def feed(sea, height, armed, runtime=runtime, own=own, sensors=sensors, now=now):
                        now[0] += 0.5
                        place = struct.pack('<BBiihHH', 2, 11, 500000000, 300000000, sea, 0, 0)
                        runtime.feed(response_v1(MSP_RAW_GPS, place))
                        runtime.feed(response_v1(MSP_STATUS, struct.pack('<HHHIB', 125, 0, sensors, int(armed), 0)))
                        runtime.feed(response_v1(MSP_ALTITUDE, struct.pack('<i', round(height * 100) if own else 0)))
                        runtime.feed(response_v1(MSP_RAW_GPS, place))
                        return runtime.telemetry.get('relativeAltitude')

                    for _ in range(3):
                        self.assertEqual(feed(181, 181.0, False), 0)
                    now[0] += away
                    self.assertEqual(feed(281, 100.0, True), in_the_air)
                    self.assertEqual(feed(201, 20.0, True), 20.0)
                    self.assertEqual(feed(181, 181.0, False), landed)
                    self.assertEqual(feed(181, 0.0, True), 0.0, 'the next flight')
                    self.assertEqual(feed(191, 10.0, True), 10.0)

    def _battery_on_the_schedule(self, volts_at, *, armed, seconds):
        """A Betaflight asked as the station asks it: [(time, voltage shown, cell voltage shown)], the longest wait for
        MSP_STATUS."""
        now = [0.0]
        runtime = MspRuntime(clock=lambda: now[0])
        seen, status_at, longest = [], 0.0, 0.0
        for _ in range(int(seconds * 4)):
            now[0] += 0.25
            command, volts = runtime.next_question(), volts_at(now[0])
            payload = struct.pack('<hhh', 0, 0, 0)
            if command == MSP_STATUS:
                payload = struct.pack('<HHHIB', 125, 0, 0x01, int(armed), 0)
                status_at, longest = now[0], max(longest, now[0] - status_at)
            elif command == MSP_ANALOG:
                payload = struct.pack('<BHHHH', 255, 100, 0, 200, round(volts * 100))
            elif command == MSP_BATTERY_STATE:
                payload = struct.pack('<BHBHHBH', 12, 0, 255, 100, 200, 0, round(volts * 100))
            else:
                command = MSP_ATTITUDE
            runtime.feed(response_v1(command, payload))
            t = runtime.telemetry
            seen.append((now[0], t.get('batteryVoltage'), t.get('cellVoltage')))
        return [s for s in seen if s[1] is not None], longest

    def test_a_single_odd_battery_reading_is_not_shown(self):
        """Owner's 12S drone, motors off: 57,44 V for 3 s beside a steady 48,8 V, sinking back by the controller's filter."""
        for peak in (57.44, 44.84):
            for phase in range(28):  # wherever in the round (3.5 s) it falls
                start = 20 + phase / 8

                def volts(t, start=start, peak=peak):
                    return 48.8 + ((peak - 48.8) * math.exp((start - t) / 0.54) if t >= start else 0)

                seen, longest = self._battery_on_the_schedule(volts, armed=False, seconds=32)
                worst = max(seen, key=lambda s: abs(s[1] - 48.8))
                self.assertLess(abs(worst[1] - 48.8), 0.8, (peak, phase, worst))
                self.assertLess(max(abs(cell - 48.8 / 12) for *_, cell in seen if cell), 0.07, (peak, phase))
                self.assertLessEqual(longest, 1.0, 'the arm state is asked as before')

    def test_a_real_change_of_the_battery_voltage_is_shown(self):
        """In flight a fall at its first reading; with the motors off it waits for one more question at most."""

        def first_shown(armed, step, new):
            seen, _ = self._battery_on_the_schedule(lambda t: new if t >= step else 48.0, armed=armed, seconds=32)
            return next(t for t, volts, _ in seen if abs(volts - new) < 0.1) - step

        for phase in range(14):
            step = 20 + phase / 4
            # Two voltage questions stand 0.5 s apart in the round of 3.5 s: the next one is at most 3 s away.
            self.assertLessEqual(first_shown(True, step, 44.0), 3.25, phase)
            for armed, new in ((False, 44.0), (False, 50.4), (True, 50.4), (True, 0.0)):
                self.assertLessEqual(first_shown(armed, step, new), 4.0, (phase, armed, new))
        runtime = MspRuntime()
        for armed, first in ((True, 44.0), (False, 48.0)):
            runtime.start_polling(same_controller=False)
            runtime.feed(response_v1(MSP_STATUS, struct.pack('<HHHIB', 125, 0, 1, int(armed), 0)))
            for volts in (48.0, 44.0):
                runtime.feed(response_v1(MSP_ANALOG, struct.pack('<BHHHH', 255, 100, 0, 200, round(volts * 100))))
            self.assertEqual(runtime.telemetry['batteryVoltage'], first)
        runtime.feed(response_v1(MSP_ANALOG, struct.pack('<BHHHH', 255, 100, 0, 200, 4390)))
        self.assertEqual(runtime.telemetry['batteryVoltage'], 43.9, 'said twice')

    def test_armed_never_goes_unknown_on_a_live_link_with_the_real_schedule(self):
        # Safety (owner 2026-12-11): «armed» drives the controls over IP and the ground-only rules. MSP_STATUS was asked
        # once in 2.5 s and went unknown at 3 s after one late answer; now every other question.
        from msp_runtime import MSP_RC, poll_command

        def answer(command):
            if command == MSP_STATUS:
                return response_v1(MSP_STATUS, struct.pack('<HHHIB', 125, 0, 0x09, 0x0, 0))
            if command == MSP_RAW_GPS:
                return response_v1(MSP_RAW_GPS, struct.pack('<BBiihHH', 0, 0, 0, 0, 0, 0, 0))
            if command == MSP_RC:
                return response_v1(MSP_RC, struct.pack('<4H', 1500, 1500, 1000, 1500))
            return response_v1(MSP_ATTITUDE, struct.pack('<hhh', 0, 0, 0))

        now = [10.0]
        runtime = MspRuntime(clock=lambda: now[0])
        lost = {41, 43, 45, 47}  # four status answers in a row lost
        for index in range(400):
            now[0] += 0.25
            if index not in lost:
                runtime.feed(answer(poll_command(index)))
            if index >= 2:
                t = runtime.telemetry
                self.assertIs(t['armed'], False, f'question {index}')
                if index >= 30:  # every live value answered once by now
                    self.assertEqual(t.get('gpsFix'), 0, f'question {index}')
                    self.assertIsNotNone(t.get('rcChannels'), f'question {index}')

    def test_the_schedule_asks_every_value_and_status_every_other_time(self):
        from msp_runtime import POLL_LIVE, POLL_SLOW, READ_ONLY_COMMANDS, poll_command

        asked = [poll_command(i) for i in range(200)]
        self.assertEqual(asked[0], 1, 'the controller identity first')
        self.assertTrue(all(c == MSP_STATUS for c in asked[1::2]))
        self.assertTrue(set(POLL_LIVE) | set(POLL_SLOW) <= set(asked))
        self.assertTrue(set(asked) <= set(READ_ONLY_COMMANDS), 'only read-only questions')
        for command in POLL_LIVE:  # each live value at most 3.5 s apart (FIELD_STALE_SECONDS 8 s)
            at = [i for i, c in enumerate(asked) if c == command]
            self.assertLessEqual(max(b - a for a, b in zip(at, at[1:])) * 0.25, 3.5)

    def test_the_arm_switch_is_asked_first_at_every_start_and_only_a_few_times(self):
        from msp_runtime import MSP_FC_VARIANT, MSP_MODE_RANGES, POLL_FIRST_TRIES, poll_command

        runtime = MspRuntime()
        runtime.start_polling()
        self.assertEqual([runtime.next_question() for _ in range(2)], [MSP_STATUS, MSP_MODE_RANGES])
        runtime.feed(response_v1(MSP_MODE_RANGES, bytes((0, 0, 32, 48))))
        self.assertEqual([runtime.next_question() for _ in range(2)], [MSP_STATUS, MSP_FC_VARIANT])
        runtime.feed(response_v1(MSP_FC_VARIANT, b'BTFL'))
        self.assertEqual([runtime.next_question() for _ in range(9)], [poll_command(i) for i in range(9)])
        # A controller that never answers them: the usual round goes on after a few questions.
        silent = MspRuntime()
        silent.start_polling()
        asked = [silent.next_question() for _ in range(POLL_FIRST_TRIES + 5)]
        self.assertEqual(asked[POLL_FIRST_TRIES:], [poll_command(i) for i in range(5)])
        self.assertEqual(asked[0:POLL_FIRST_TRIES:2], [MSP_STATUS] * (POLL_FIRST_TRIES // 2))
        self.assertIs(silent.telemetry['fcSwitchesKnown'], False)

    def test_a_controller_without_the_question_says_so_and_another_drone_starts_afresh(self):
        from msp_runtime import MSP_MODE_RANGES

        runtime = MspRuntime()
        frame = bytearray(response_v1(MSP_MODE_RANGES, b''))
        frame[2] = ord('!')
        runtime.feed(bytes(frame))
        self.assertIs(runtime.telemetry['fcSwitchesKnown'], True)
        self.assertNotIn('fcSwitches', runtime.telemetry)
        runtime.feed(response_v1(MSP_MODE_RANGES, bytes((0, 7, 32, 48))))
        self.assertEqual(runtime.telemetry['fcSwitches'][0]['channel'], 11)
        runtime.start_polling()
        self.assertEqual(
            runtime.telemetry['fcSwitches'][0]['channel'], 11, 'the same drone: kept while it is asked again'
        )
        runtime.start_polling(same_controller=False)
        self.assertNotIn('fcSwitches', runtime.telemetry)
        self.assertIs(runtime.telemetry['fcSwitchesKnown'], False)

    def test_msp_fix_numbers_become_fix_types(self):
        # Betaflight: STATE(GPS_FIX) = 2 with its fix; INAV: 0 none, 1 = 2D, 2 = 3D. A real outdoor fix is green (3).
        from msp_runtime import msp_fix_type

        self.assertEqual([msp_fix_type(v) for v in (0, 1, 2, 3)], [0, 2, 3, 3])
        runtime = MspRuntime(clock=lambda: 10.0)
        runtime.feed(response_v1(MSP_RAW_GPS, struct.pack('<BBiihHH', 2, 11, 500000000, 300000000, 123, 0, 0)))
        self.assertEqual(runtime.telemetry['gpsFix'], 3)
        runtime.feed(response_v1(MSP_RAW_GPS, struct.pack('<BBiihHH', 1, 5, 500000000, 300000000, 123, 0, 0)))
        self.assertEqual(runtime.telemetry['gpsFix'], 2)

    def test_v2_request_crc_is_self_consistent(self):
        request = build_request(MSP_ATTITUDE, version=2)
        self.assertEqual(request[:3], b'$X<')
        self.assertEqual(request[-1], crc8_dvb_s2(request[3:-1]))


if __name__ == '__main__':
    unittest.main()


class MspBatteryTests(unittest.TestCase):
    def test_drawn_and_per_cell_voltage(self):
        runtime = MspRuntime(clock=lambda: 5.0)
        runtime.feed(response_v1(MSP_ANALOG, struct.pack('<BHHH', 162, 640, 75, 2050)))
        self.assertEqual(runtime.telemetry['consumedMah'], 640)
        # 4 cells, 1800 mAh, 16.4 V, 700 mAh drawn, 20.5 A, state, 16.40 V
        runtime.feed(response_v1(MSP_BATTERY_STATE, struct.pack('<BHBHHBH', 4, 1800, 164, 700, 2050, 0, 1640)))
        telemetry = runtime.telemetry
        self.assertEqual((telemetry['cellCount'], telemetry['cellVoltage'], telemetry['consumedMah']), (4, 4.1, 700))

    def test_a_12s_pack_over_25_5_volts_is_not_cut(self):
        # The owner's drone: the OSD said 50.2V, the station «25,5 В» (the old one-byte field is full at 25.5 V).
        runtime = MspRuntime(clock=lambda: 5.0)
        runtime.feed(response_v1(MSP_ANALOG, struct.pack('<BHHHH', 255, 1743, 0, 40, 5020)))
        self.assertEqual(runtime.telemetry['batteryVoltage'], 50.2)
        runtime.feed(response_v1(MSP_BATTERY_STATE, struct.pack('<BHBHHBH', 12, 5000, 255, 1743, 40, 0, 5010)))
        telemetry = runtime.telemetry
        self.assertEqual(
            (telemetry['batteryVoltage'], telemetry['cellCount'], telemetry['cellVoltage']), (50.1, 12, 4.17)
        )


def test_a_streaming_osd_does_not_flood_the_screen():
    """The owner's station froze for 6 s at a time under a Betaflight's MSP DisplayPort stream (2026-12-07)."""
    from PySide6.QtCore import QCoreApplication

    from osd_displayport import MSP_DISPLAYPORT

    app = QCoreApplication.instance() or QCoreApplication([])
    runtime = MspRuntime()
    told = []
    runtime.changed.connect(lambda: told.append(1))
    runtime.feed(response_v1(MSP_ATTITUDE, struct.pack('<hhh', 10, 0, 0)))
    for _ in range(300):
        runtime.feed(response_v1(MSP_DISPLAYPORT, bytes((3, 1, 1, 0)) + b'A'))
        runtime.feed(response_v1(MSP_ATTITUDE, struct.pack('<hhh', 10, 0, 0)))
    assert told == [], 'nothing re-evaluated per frame'
    import time

    end = time.monotonic() + 0.5
    while time.monotonic() < end:
        app.processEvents()
    # once for the new values; the 4-a-second freshness check tells only when something goes stale
    assert len(told) == 1 and runtime.telemetry['roll'] == 1.0


class MspScreenThreadTests(unittest.TestCase):
    def test_emit_does_not_wait_for_the_lock_held_by_the_serial_thread(self):
        """Bench run 2.1.38: _emit_changed stood 1.3 s on the screen's thread waiting for the decoder's lock."""
        import threading
        import time

        runtime = MspRuntime()
        taken, release = threading.Event(), threading.Event()

        def hold():
            with runtime._lock:
                taken.set()
                release.wait(5)

        holder = threading.Thread(target=hold)
        holder.start()
        self.assertTrue(taken.wait(2))
        try:
            started = time.monotonic()
            runtime._emit_changed()
            runtime._refresh_freshness()
            self.assertLess(time.monotonic() - started, 0.5)
        finally:
            release.set()
            holder.join()
