import unittest
from first_run_acceptance import evaluate_first_run, run_first_run_acceptance


class FirstRunAcceptanceTests(unittest.TestCase):
    def test_accepts_start_with_devices_and_no_manual_work(self):
        result = evaluate_first_run(
            {"stage": "devices", "devices": [{"id": "cam-1"}], "messages": ["Система готова"]},
            elapsed_ms=4200,
        )
        self.assertEqual("accepted", result.status)
        self.assertEqual("first-run-accepted", result.reasonCode)
        self.assertEqual(1, result.deviceCount)

    def test_accepts_clean_empty_device_list(self):
        result = evaluate_first_run({"stage": "devices", "devices": []}, elapsed_ms=900)
        self.assertEqual("accepted", result.status)
        self.assertEqual(0, result.deviceCount)

    def test_rejects_state_after_ten_second_budget(self):
        result = evaluate_first_run({"stage": "devices"}, elapsed_ms=10001)
        self.assertEqual("rejected", result.status)
        self.assertEqual("understandable-state-timeout", result.reasonCode)
        self.assertEqual("window-visible", result.stage)

    def test_rejects_manual_configuration_or_terminal(self):
        result = evaluate_first_run({"stage": "discovery", "manualConfigRequired": True}, elapsed_ms=100)
        self.assertEqual("manual-configuration-required", result.reasonCode)
        result = evaluate_first_run({"stage": "discovery", "terminalRequired": True}, elapsed_ms=100)
        self.assertEqual("manual-configuration-required", result.reasonCode)

    def test_rejects_raw_technical_message(self):
        result = evaluate_first_run(
            {"stage": "devices", "messages": ["RTSP timeout errno 110"]},
            elapsed_ms=150,
        )
        self.assertEqual("technical-message-exposed", result.reasonCode)
        self.assertTrue(result.technicalMessageExposed)

    def test_runner_uses_injected_clock_and_emits_machine_result(self):
        ticks = iter((10.0, 10.321))
        result = run_first_run_acceptance(
            lambda: {"stage": "operation", "devices": []},
            clock=lambda: next(ticks),
        )
        self.assertEqual("accepted", result["status"])
        self.assertEqual(321, result["elapsedMs"])
        self.assertEqual("operation", result["stage"])


if __name__ == "__main__":
    unittest.main()
