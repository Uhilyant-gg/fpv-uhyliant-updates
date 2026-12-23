import json, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
from startup_harness import StartupHarness, run_import_probes


class Tests(unittest.TestCase):
    def test_markers_are_append_only_and_latest_is_atomic(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / 'stages.jsonl'
            h = StartupHarness(path, '2.0.x')
            h.mark('one')
            h.mark('two')
            rows = [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines()]
            self.assertEqual(['one', 'two'], [row['stage'] for row in rows])
            self.assertEqual('two', json.loads(h.latest.read_text(encoding='utf-8'))['stage'])

    def test_import_probe_records_boundary_before_failure(self):
        with tempfile.TemporaryDirectory() as root:
            h = StartupHarness(Path(root) / 'stages.jsonl', '2.0.x')
            with patch('startup_harness.PROBES', (('python-runtime', None), ('broken', 'missing_test_module'))):
                with self.assertRaises(ModuleNotFoundError):
                    run_import_probes(h)
            stages = [json.loads(line)['stage'] for line in h.path.read_text(encoding='utf-8').splitlines()]
            self.assertEqual(['probe-start', 'python-runtime-begin', 'python-runtime-complete', 'broken-begin'], stages)


if __name__ == '__main__':
    unittest.main()


class FullDiskTests(unittest.TestCase):
    """Audit 2.1.48, S16 and L13: a full disk or a held file never stops the start; the stages file stays small."""

    def test_a_stage_that_cannot_be_written_does_not_stop_the_start(self):
        with tempfile.TemporaryDirectory() as folder:
            blocker = Path(folder) / 'Дані'
            blocker.write_text('a file where the folder should be')
            harness = StartupHarness(blocker / 'startup-stages.jsonl', '2.1.49')
            self.assertEqual(harness.mark('main-entry')['stage'], 'main-entry')
            good = StartupHarness(Path(folder) / 'ok' / 'startup-stages.jsonl', '2.1.49')
            with patch('startup_harness.os.fsync', side_effect=OSError(28, 'No space left on device')):
                self.assertEqual(good.mark('launch')['stage'], 'launch')

    def test_the_stages_file_is_started_anew_when_it_grew_large(self):
        import startup_harness

        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'startup-stages.jsonl'
            path.write_bytes(b'x' * (startup_harness.STAGES_LIMIT + 1))
            harness = StartupHarness(path, '2.1.49')
            harness.mark('main-entry')
            self.assertLess(path.stat().st_size, 1000)
            self.assertTrue(path.with_suffix('.old.jsonl').exists(), 'the previous part is kept once')
