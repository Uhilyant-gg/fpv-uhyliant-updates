from source_text import read_source
from pathlib import Path
import unittest


class DynamicUiLanguagePolicyTests(unittest.TestCase):
    def setUp(self):
        here = Path(__file__).parent
        names = (
            'video.py',
            'msp_runtime.py',
            'camera_presets.py',
            'camera_preset_executor.py',
            'updater_engine.py',
            'pairing.py',
        )
        self.sources = {name: read_source(here / name) for name in names}

    def test_video_user_errors_are_ukrainian(self):
        source = self.sources['video.py']
        for obsolete in (
            'Video profile',
            'runtime підтримує',
            'endpoint metadata',
            'metadata змінилися',
            'RTSP {self._host}',
            'Connection refused',
        ):
            self.assertNotIn(obsolete, source)
        for expected in (
            'Не вдалося підключитися до камери',
            'Формат цього відеопотоку не підтримується',
            'Перевірте адресу камери',
            'Дані відеопотоку змінилися',
        ):
            self.assertIn(expected, source)

    def test_msp_dynamic_error_is_ukrainian(self):
        self.assertIn('MSP: відповідь із помилкою для команди', self.sources['msp_runtime.py'])
        self.assertNotIn('MSP error response for command', self.sources['msp_runtime.py'])

    def test_preset_executor_user_messages_are_ukrainian(self):
        preset = self.sources['camera_preset_executor.py']
        for obsolete in (
            'firmware operation',
            'Execution plan',
            'immutable approval',
            'Approved device',
            'Verified OpenIPC identity',
            'Hardware identity',
            'Post-operation verification failed',
            'preset operation',
            'Camera preset plan',
            'verified hardware identity',
            'Post-preset verified hardware observation unavailable',
        ):
            self.assertNotIn(obsolete, preset)

    def test_camera_preset_dynamic_copy_is_ukrainian(self):
        source = self.sources['camera_presets.py']
        for obsolete in (
            'Preset не',
            'verified device identity',
            'hardware identity unavailable',
            'Camera preset apply plan',
        ):
            self.assertNotIn(obsolete, source)
        self.assertIn('апаратний виконавець не підключений', source)

    def test_updater_status_copy_is_ukrainian(self):
        source = self.sources['updater_engine.py']
        for obsolete in ("'Manifest ", " manifest'", "ready state", " MB'"):
            self.assertNotIn(obsolete, source)
        self.assertIn('маніфест', source)
        self.assertIn(' МБ', source)

    def test_pairing_errors_are_ukrainian_without_changing_trust_state_contract(self):
        source = self.sources['pairing.py']
        for obsolete in (
            'OS-protected secret store unavailable',
            'pairing metadata store unavailable',
            'invalid pairing metadata',
            'invalid trust record',
            'duplicate trust record',
            'confirm rollback failed',
            'trusted metadata references a missing protected secret',
            'revoke rollback failed',
            'reconciliation requires both protected secret and metadata stores',
            'reconciliation incomplete',
        ):
            self.assertNotIn(obsolete, source)
        for contract in ("'state':'pending'", "'state':'trusted'", "'secretRef'", "'pairing/'"):
            self.assertIn(contract, source)
        self.assertIn('узгодження не завершено', source)


if __name__ == '__main__':
    unittest.main()
