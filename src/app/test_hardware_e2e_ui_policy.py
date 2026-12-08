from source_text import SourceText, main_qml_text, startup_text
from pathlib import Path
import unittest


class Tests(unittest.TestCase):
    def setUp(self):
        root = Path(__file__).parent
        self.root = root
        self.main = SourceText(main_qml_text(root))
        self.bootstrap = SourceText(startup_text(root))

    def test_update_confirmation_does_not_claim_to_accept_connection_keys(self):
        qml = (self.root / 'FirmwareCenter.qml').read_text(encoding='utf-8')
        self.assertIn('Підтверджую оновлення вибраної камери', qml)
        self.assertIn('confirmDeviceUpdate(checked)', qml)
        self.assertIn('не змушує програму довіряти невідомому пристрою', qml)

    def test_no_report_button_the_station_writes_the_camera_report_itself(self):
        # Owner, 2026-12-05 «менше кнопок»: no «Звіт до й після прошивки» button; the station writes the camera
        # report before / after every flashing by itself into «Польотні логи» → «Звіти».
        hardware = (self.root / 'HardwarePanel.qml').read_text(encoding='utf-8')
        self.assertNotIn('Звіт до й після прошивки', hardware)
        self.assertNotIn('hardwareE2EPopup', self.main)
        self.assertFalse((self.root / 'HardwareE2EPanel.qml').exists())
        self.assertIn('station_reports.watch_firmware_session(fwsession)', self.bootstrap)
        self.assertIn('station_reports.watch_camera_flash(camera_flash)', self.bootstrap)

    def test_runtime_is_registered_and_bound_to_firmware_lifecycle(self):
        self.assertIn('HardwareE2ERuntime(d,diag,credentials,fw,fwsession)', self.bootstrap)
        self.assertIn("('hardwareE2ERuntime',rt.hardware_e2e)", self.bootstrap)


if __name__ == '__main__':
    unittest.main()
