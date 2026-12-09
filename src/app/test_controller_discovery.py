import unittest

from controller_discovery import (
    ControllerSourceUnavailable,
    WinMMJoystickSource,
    discover_controllers,
    is_fresh,
    select_controller,
)


class FakeSource:
    def __init__(self, devices=None, error=None):
        self.devices, self.error = devices or [], error

    def poll(self):
        if self.error:
            raise self.error
        return self.devices


RADIO = {"vendorId": 0x1209, "productId": 0x4F54, "name": "EdgeTX Radio", "channels": [1000, 1500, 2000, 1200]}
OTHER = {"vendorId": 0x0483, "productId": 0x5710, "name": "Gamepad", "channels": [0, 1, 2, 3]}


def clock():
    return 100.0


class DiscoveryTests(unittest.TestCase):
    def test_missing_or_failing_source_is_unknown_not_absent(self):
        self.assertFalse(discover_controllers(None, clock)["available"])
        r = discover_controllers(FakeSource(error=ControllerSourceUnavailable("x")), clock)
        self.assertEqual(r["reasonCode"], "controller-source-unavailable")
        r = discover_controllers(FakeSource(error=OSError("boom")), clock)
        self.assertEqual(r["reasonCode"], "controller-source-failed")
        self.assertEqual(select_controller(r)["health"], "unknown")

    def test_observed_controller_has_stable_identity_and_fresh_input(self):
        r = discover_controllers(FakeSource([RADIO]), clock)
        [c] = r["controllers"]
        self.assertEqual(c["id"], "usb-hid:1209:4f54:EdgeTX Radio")
        self.assertTrue(c["connected"])
        self.assertEqual(c["channels"], [1000, 1500, 2000, 1200])
        self.assertEqual(c["observedAt"], 100.0)
        self.assertTrue(is_fresh(c, 100.5))
        self.assertFalse(is_fresh(c, 102.0))
        self.assertFalse(is_fresh({"observedAt": float("nan")}, 100.0))

    def test_invalid_channels_are_not_reported_as_live_input(self):
        r = discover_controllers(FakeSource([{**RADIO, "channels": [1, float("inf")]}]), clock)
        [c] = r["controllers"]
        self.assertFalse(c["connected"])
        self.assertIsNone(c["channels"])
        self.assertEqual(c["reasonCode"], "controller-input-unavailable")

    def test_identical_devices_are_ambiguous_and_never_guessed(self):
        r = discover_controllers(FakeSource([RADIO, dict(RADIO)]), clock)
        self.assertTrue(all(c["id"] is None for c in r["controllers"]))
        s = select_controller(r, ["usb-hid:1209:4f54:EdgeTX Radio"])
        self.assertIsNone(s["controller"])
        self.assertEqual(s["reasonCode"], "controller-identity-ambiguous")

    def test_missing_identity_fields_do_not_produce_an_id(self):
        r = discover_controllers(FakeSource([{**RADIO, "vendorId": True}, {**RADIO, "name": "  "}]), clock)
        self.assertTrue(all(c["reasonCode"] == "controller-identity-unavailable" for c in r["controllers"]))

    def test_selection_prefers_single_saved_match_otherwise_requires_choice(self):
        r = discover_controllers(FakeSource([RADIO, OTHER]), clock)
        self.assertEqual(select_controller(r)["reasonCode"], "controller-selection-required")
        s = select_controller(r, ["usb-hid:1209:4f54:EdgeTX Radio"])
        self.assertEqual(s["reasonCode"], "controller-selected-saved")
        self.assertEqual(s["controller"]["name"], "EdgeTX Radio")

    def test_no_controllers_is_unknown(self):
        s = select_controller(discover_controllers(FakeSource([]), clock))
        self.assertEqual((s["health"], s["reasonCode"]), ("unknown", "controller-not-observed"))

    def test_names_are_sanitized_and_bounded(self):
        r = discover_controllers(FakeSource([{**RADIO, "name": "Radio\x00\n" + "x" * 100}]), clock)
        self.assertEqual(len(r["controllers"][0]["name"]), 64)
        self.assertNotIn("\x00", r["controllers"][0]["id"])


class FakeWinMM:
    def __init__(self):
        self.calls = {"joyGetNumDevs": 0, "joyGetPosEx": 0, "joyGetDevCapsW": 0}
        self.unplugged = {1}

    def joyGetNumDevs(self):
        self.calls["joyGetNumDevs"] += 1
        return 3

    def joyGetPosEx(self, index, ref):
        self.calls["joyGetPosEx"] += 1
        if index in self.unplugged:
            return 167  # JOYERR_UNPLUGGED
        info = ref._obj
        info.dwXpos, info.dwYpos, info.dwZpos, info.dwRpos, info.dwUpos = 1, 2, 3, 4, 5
        return 0

    def joyGetDevCapsW(self, index, ref, size):
        self.calls["joyGetDevCapsW"] += 1
        caps = ref._obj
        caps.wMid, caps.wPid, caps.szPname, caps.wNumAxes = 0x1209, 0x4F54 + index, "Radio", 4
        return 0


class WinMMSourceTests(unittest.TestCase):
    def test_unplugged_slots_are_skipped_and_axes_bounded_by_caps(self):
        devices = WinMMJoystickSource(FakeWinMM(), threaded=False).poll()
        self.assertEqual(len(devices), 2)
        self.assertEqual(devices[0]["channels"], [1, 2, 3, 4])
        self.assertEqual(devices[1]["productId"], 0x4F56)

    def test_no_joystick_means_no_winmm_call_at_all(self):
        """2026-12-09: every joyGetPosEx on an empty slot left ~5 registry keys open (130 000 handles in 30 min)."""
        dll, now = FakeWinMM(), [0.0]
        source = WinMMJoystickSource(dll, present=lambda: frozenset(), clock=lambda: now[0], threaded=False)
        for _ in range(20 * 60):  # one minute at 20×/s
            self.assertEqual(source.poll(), [])
            now[0] += 0.05
        self.assertEqual(dll.calls, {"joyGetNumDevs": 0, "joyGetPosEx": 0, "joyGetDevCapsW": 0})

    def test_slots_and_names_found_once_per_plug_in_then_only_the_found_slot_is_read(self):
        dll, now, present = FakeWinMM(), [0.0], [frozenset({7})]
        source = WinMMJoystickSource(dll, present=lambda: present[0], clock=lambda: now[0], threaded=False)
        for _ in range(100):
            self.assertEqual(len(source.poll()), 2)
            now[0] += 0.05
        self.assertEqual(dll.calls["joyGetNumDevs"], 1)
        self.assertEqual(dll.calls["joyGetDevCapsW"], 2)
        self.assertEqual(
            dll.calls["joyGetPosEx"], 3 + 100 * 2
        )  # the probe's 3 slots once, then the two found ones each time
        present[0] = frozenset()  # unplugged
        now[0] += 2.0
        source.poll()
        before = dict(dll.calls)
        for _ in range(100):
            self.assertEqual(source.poll(), [])
            now[0] += 0.05
        self.assertEqual(dll.calls, before)
        present[0] = frozenset({8})  # plugged in again: found again
        now[0] += 2.0
        self.assertEqual(len(source.poll()), 2)
        self.assertEqual(dll.calls["joyGetNumDevs"], 2)

    def test_unplugged_slot_is_not_probed_again_until_windows_reports_a_change(self):
        dll, now = FakeWinMM(), [0.0]
        source = WinMMJoystickSource(dll, present=lambda: frozenset({7}), clock=lambda: now[0], threaded=False)
        source.poll()
        dll.unplugged = {0, 1, 2}
        for _ in range(200):  # 10 s
            now[0] += 0.05
            source.poll()
        self.assertEqual(dll.calls["joyGetNumDevs"], 1)
        now[0] += 30.0  # Windows still shows a joystick that WinMM does not: looked at again only this seldom
        source.poll()
        self.assertEqual(dll.calls["joyGetNumDevs"], 2)

    def test_threaded_poll_never_calls_winmm_and_gives_fresh_values(self):
        import threading
        import time

        class SlowWinMM(FakeWinMM):
            def __init__(self):
                super().__init__()
                self.threads = set()

            def joyGetPosEx(self, index, ref):
                self.threads.add(threading.get_ident())
                time.sleep(0.01)
                return super().joyGetPosEx(index, ref)

        dll = SlowWinMM()
        source = WinMMJoystickSource(dll, present=lambda: frozenset({7}))
        try:
            deadline = time.monotonic() + 3
            devices = []
            while not devices and time.monotonic() < deadline:
                devices = source.poll()
                time.sleep(0.02)
            self.assertEqual(len(devices), 2)
            started = time.perf_counter()
            source.poll()
            self.assertLess(time.perf_counter() - started, 0.005)
            self.assertNotIn(threading.get_ident(), dll.threads)
        finally:
            source.stop()


if __name__ == "__main__":
    unittest.main()
