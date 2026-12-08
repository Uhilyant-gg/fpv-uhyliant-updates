from pathlib import Path
import re
import unittest

from source_text import main_qml_text


class UiLanguagePolicyTests(unittest.TestCase):
    def setUp(self):
        here = Path(__file__).parent
        self.sources = {
            name: (here / name).read_text(encoding="utf-8")
            for name in (
                "ReportsPanel.qml",
                "DataTransferPanel.qml",
                "FirmwareCenter.qml",
                "UpdatePanel.qml",
                "DevicesPanel.qml",
                "Main.qml",
                "ConnectionPanel.qml",
            )
        }
        self.sources["Main.qml"] = main_qml_text(here)  # the main window with the parts moved out of it

    def visible(self, source):
        return "\n".join(re.findall(r'(?:text|placeholderText|title)\s*:\s*"([^"]*)"', source))

    def hover_hint_count(self, source):
        return len(re.findall(r"\bHoverHint\s*\{", source))

    def test_firmware_surface_is_ukrainian(self):
        source = self.sources["FirmwareCenter.qml"]
        visible = self.visible(source)
        for text in ("Прошивка камери", "Перевірити оновлення", "Оновити камеру"):
            self.assertIn(text, visible)
        self.assertIn('advanced?"Сховати додатково":"Додатково"', source)
        for obsolete in (
            "FIRMWARE CENTER",
            "IMAGE VERIFIED",
            "PRE-CHECK APPROVED",
            "EXECUTION PLAN READY",
            "Expected SHA-256",
            "Flash layout verified",
            "Recovery path verified",
        ):
            self.assertNotIn(obsolete, visible)

    def test_devices_surface_core_copy_is_ukrainian(self):
        visible = self.visible(self.sources["DevicesPanel.qml"])
        for obsolete in (
            "OPENIPC IDENTITY",
            "Platform / SoC",
            "Sensor:",
            "Firmware:",
            "Evidence:",
            "Hostname:",
            "Camera preset",
            "video profile",
            "hardware apply",
        ):
            self.assertNotIn(obsolete, visible)

    def test_no_report_buttons_the_station_writes_reports_itself(self):
        # Owner, 2026-12-05 «менше кнопок»: no «Звіт…» buttons; «Польотні логи» → «Звіти» is filled by the station.
        source = self.sources["ConnectionPanel.qml"]
        self.assertNotIn("diagnosticsRuntime.export()", source)
        self.assertNotIn('"Зберегти"', source)
        self.assertIn("Станція робить їх сама", self.sources["Main.qml"])
        self.assertIn("stationReports.items", self.sources["ReportsPanel.qml"])
        self.assertNotIn('label: "Діагностика"', self.sources["Main.qml"])

    def test_backup_surface_explains_encryption_and_requires_confirmed_restore(self):
        source = self.sources["DataTransferPanel.qml"]
        visible = self.visible(source)
        for expected in ("Перенесення даних", "Зберегти у файл", "Перенести з файлу", "Перенести"):
            self.assertIn(expected, visible)
        # Nothing changes before the pilot sees what the copy holds and confirms it.
        self.assertIn("Поточні дані буде замінено", source)
        self.assertIn("dataTransfer.restore()", source)
        self.assertNotIn("echoMode: TextInput.Password; placeholderText: \"Повторіть", source)

    def test_main_surface_core_copy_is_ukrainian(self):
        visible = self.visible(self.sources["Main.qml"])
        for expected in ("Налаштування станції",):
            self.assertIn(expected, visible)
        for obsolete in (
            "SERVICE MODE",
            "VIDEO WORKSPACE",
            "Primary",
            "Secondary",
            "Swap",
            "Firmware",
            "Telemetry: ",
            "Network: ",
        ):
            self.assertNotIn(obsolete, visible)

    def test_update_surface_has_delayed_help(self):
        # One button since 2026-12-04 (owner, after the UI audit): it explains itself.
        self.assertGreaterEqual(self.hover_hint_count(self.sources["UpdatePanel.qml"]), 1)

    def test_firmware_surface_keeps_explanatory_copy(self):
        visible = self.visible(self.sources["FirmwareCenter.qml"])
        for expected in (
            "Безпечне автоматичне оновлення OpenIPC-камери",
            "Дані потрібні лише для цього сеансу й не зберігаються.",
            "Це окремий експертний сценарій, не рекомендоване автоматичне оновлення.",
        ):
            self.assertIn(expected, visible)

    def test_devices_have_delayed_help(self):
        self.assertGreaterEqual(self.hover_hint_count(self.sources["DevicesPanel.qml"]), 8)


if __name__ == "__main__":
    unittest.main()
