import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import launcher
from launcher import valid_pending


class Tests(unittest.TestCase):
    def pending(self):
        return {'current': '2.0.12', 'pendingStartup': True, 'packageSha256': 'a' * 64, 'updatedAt': 1}

    def test_pending_state_requires_complete_exact_schema(self):
        state = self.pending()
        self.assertTrue(valid_pending(state))
        for key in tuple(state):
            bad = self.pending()
            bad.pop(key)
            self.assertFalse(valid_pending(bad))
        bad = self.pending()
        bad['extra'] = True
        self.assertFalse(valid_pending(bad))

    def test_pending_state_requires_true_pending_flag_version_digest_and_timestamp(self):
        bad = self.pending()
        bad['pendingStartup'] = False
        self.assertFalse(valid_pending(bad))
        bad = self.pending()
        bad['current'] = ''
        self.assertFalse(valid_pending(bad))
        bad = self.pending()
        bad['packageSha256'] = 'bad'
        self.assertFalse(valid_pending(bad))
        bad = self.pending()
        bad['updatedAt'] = 0
        self.assertFalse(valid_pending(bad))
        bad = self.pending()
        bad['updatedAt'] = '1'
        self.assertFalse(valid_pending(bad))


HANG = 'import time\ntime.sleep(600)\n'
DIE = 'raise SystemExit(3)\n'
# What a healthy station does: a start stage, then the answer to the launcher with its token and version.
START = (
    'import json, sys, time\n'
    'from pathlib import Path\n'
    'data, token, version = Path(sys.argv[1]), sys.argv[2], sys.argv[3]\n'
    "(data / 'startup-stages.jsonl').write_text('x', encoding='utf-8')\n"
    "(data / 'startup-ok.json').write_text(json.dumps({'status': 'ok', 'token': token, 'version': version}))\n"
)


class Install:
    """A made-up installed station in a temp folder (a Cyrillic one): app/current, the rollback copy, the state."""

    def __init__(self, case, new='2.1.49', old='2.1.48'):
        self.tmp = tempfile.TemporaryDirectory(prefix='станція-')
        case.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.app, self.data = root / 'app', root / 'data'
        self.current, self.previous = self.app / 'current', self.app / 'rollback' / 'previous'
        self.state = self.app / 'launcher-state.json'
        self.data.mkdir()
        self.new, self.old = new, old
        self.calls = []
        names = {
            'R': root,
            'A': self.app,
            'C': self.current,
            'B': self.previous,
            'S': self.state,
            'D': self.data,
            'OK': self.data / 'startup-ok.json',
            'LOG': self.data / 'updater.log',
            'STAGES': self.data / 'startup-stages.jsonl',
            'QUIET_S': 1.5,
            'TOTAL_S': 6.0,
            'RENAME_WAIT_S': 0.05,
            'message': lambda text: self.calls.append(('message', text)),
        }
        for name, value in names.items():
            patch = mock.patch.object(launcher, name, value)
            patch.start()
            case.addCleanup(patch.stop)
        patch = mock.patch.object(launcher, 'station_args', self.args)
        patch.start()
        case.addCleanup(patch.stop)
        patch = mock.patch.object(launcher.subprocess, 'call', self.call)
        patch.start()
        case.addCleanup(patch.stop)

    def folder(self, path, version, script=HANG):
        path.mkdir(parents=True)
        (path / 'FPV-Uhyliant.exe').write_text(version, encoding='utf-8')
        (path / 'station.py').write_text(script, encoding='utf-8')

    def version(self):
        return (self.current / 'FPV-Uhyliant.exe').read_text(encoding='utf-8')

    def args(self, token=None):
        return [sys.executable, 'station.py', str(self.data), token or '', self.version()]

    def call(self, args, cwd=None):  # the station that runs after a rollback: only noted
        self.calls.append(('run', self.version()))
        return 0

    def pending(self, **more):
        state = {'current': self.new, 'pendingStartup': True, 'packageSha256': 'a' * 64, 'updatedAt': 1}
        state.update(more)
        self.app.mkdir(exist_ok=True)
        self.state.write_text(json.dumps(state), encoding='utf-8')

    def saved(self):
        return json.loads(self.state.read_text(encoding='utf-8'))


class RollbackTests(unittest.TestCase):
    def test_a_new_version_that_hangs_at_its_first_start_is_rolled_back(self):
        # Audit 2.1.48, S1: the folder of a program that was only told to end cannot be renamed on Windows.
        box = Install(self)
        box.folder(box.current, box.new, HANG)
        box.folder(box.previous, box.old)
        box.pending()
        self.assertEqual(launcher.main(), 0)
        self.assertEqual(box.version(), box.old)
        self.assertEqual(box.calls, [('run', box.old)])
        self.assertFalse(box.previous.exists())
        self.assertEqual(box.saved()['failedVersion'], box.new)
        self.assertFalse(box.saved()['pendingStartup'])
        self.assertNotIn('rollbackWanted', box.saved())

    def test_a_new_version_that_dies_at_its_first_start_is_rolled_back(self):
        box = Install(self)
        box.folder(box.current, box.new, DIE)
        box.folder(box.previous, box.old)
        box.pending()
        self.assertEqual(launcher.main(), 0)
        self.assertEqual(box.version(), box.old)
        self.assertEqual(box.saved()['failedVersion'], box.new)

    def test_a_new_version_that_starts_is_kept(self):
        box = Install(self)
        box.folder(box.current, box.new, START)
        box.folder(box.previous, box.old)
        box.pending()
        self.assertEqual(launcher.main(), 0)
        self.assertEqual(box.version(), box.new)
        self.assertEqual(box.calls, [])
        self.assertEqual(box.saved()['lastGood'], box.new)
        self.assertFalse(box.saved()['pendingStartup'])

    def test_a_slow_start_that_still_advances_is_not_rolled_back(self):
        # The first start compiles every screen again: longer than the quiet limit in all, but stages keep coming.
        slow = (
            'import json, sys, time\n'
            'from pathlib import Path\n'
            'data, token, version = Path(sys.argv[1]), sys.argv[2], sys.argv[3]\n'
            'for i in range(6):\n'
            "    (data / 'startup-stages.jsonl').write_text('x' * (i + 1), encoding='utf-8')\n"
            '    time.sleep(0.5)\n'
            "(data / 'startup-ok.json').write_text(json.dumps({'status': 'ok', 'token': token, 'version': version}))\n"
        )
        box = Install(self)
        box.folder(box.current, box.new, slow)
        box.folder(box.previous, box.old)
        box.pending()
        self.assertEqual(launcher.main(), 0)
        self.assertEqual(box.version(), box.new)
        self.assertEqual(box.calls, [])

    def test_a_power_cut_between_the_renames_of_an_update_puts_the_old_version_back(self):
        # L7: app/current is gone, the previous version sits in the rollback folder. Not «the new version failed».
        for state in ('pending', 'none'):
            with self.subTest(state=state):
                box = Install(self)
                box.folder(box.previous, box.old, START)
                box.app.mkdir(exist_ok=True)
                if state == 'pending':
                    box.pending()
                self.assertEqual(launcher.main(), 0)
                self.assertEqual(box.version(), box.old)
                if state == 'pending':
                    self.assertFalse(box.saved()['pendingStartup'])
                    self.assertNotIn('failedVersion', box.saved())

    def test_a_power_cut_during_a_rollback_ends_in_the_old_version_at_the_next_start(self):
        # After «rollback wanted» was written: the next start goes straight to the rollback, whatever was done.
        box = Install(self)
        box.folder(box.current, box.new, HANG)
        box.folder(box.previous, box.old)
        box.pending(rollbackWanted=True)
        self.assertEqual(launcher.main(), 0)
        self.assertEqual(box.version(), box.old)
        self.assertEqual(box.calls, [('run', box.old)])
        self.assertEqual(box.saved()['failedVersion'], box.new)
        # ... also when the failed version was already moved away and only the second rename was left
        box = Install(self)
        box.folder(box.previous, box.old, START)
        box.pending(rollbackWanted=True)
        self.assertEqual(launcher.main(), 0)
        self.assertEqual(box.version(), box.old)
        self.assertEqual(box.saved()['failedVersion'], box.new)
        # ... and when both renames were done but the state was not written: the old version runs, nothing loops
        box = Install(self)
        box.folder(box.current, box.old)
        box.pending(rollbackWanted=True)
        self.assertEqual(launcher.main(), 0)
        self.assertEqual(box.calls, [('run', box.old)])
        self.assertFalse(box.saved()['pendingStartup'])

    def test_an_update_cut_off_before_its_files_were_in_place_keeps_the_running_version(self):
        # The helper writes «pending» before the renames; a power cut right after leaves the old version in place.
        box = Install(self)
        box.folder(box.current, box.old, START)
        box.pending()
        self.assertEqual(launcher.main(), 0)
        self.assertEqual(box.version(), box.old)
        self.assertEqual(box.calls, [])
        self.assertEqual(box.saved()['current'], box.old)
        self.assertFalse(box.saved()['pendingStartup'])
        self.assertNotIn('failedVersion', box.saved())

    def test_a_folder_that_stays_in_use_is_said_once_and_tried_again_at_the_next_start(self):
        box = Install(self)
        box.folder(box.current, box.new, DIE)
        box.folder(box.previous, box.old)
        box.pending()
        with mock.patch.object(launcher.os, 'replace', side_effect=PermissionError(13, 'in use')):
            with mock.patch.object(launcher, 'save_state', lambda st: box.state.write_text(json.dumps(st))):
                self.assertEqual(launcher.main(), 1)
        self.assertEqual([c[0] for c in box.calls], ['message'])
        self.assertTrue(box.saved()['rollbackWanted'])
        self.assertEqual(launcher.main(), 0)  # the folder is free now
        self.assertEqual(box.version(), box.old)
        self.assertEqual(box.calls[-1], ('run', box.old))

    def test_a_log_that_cannot_be_written_never_stops_the_start(self):
        # S16: a full disk or a locked updater.log.
        box = Install(self)
        (box.data / 'updater.log').mkdir()
        launcher.note('x')

    def test_the_rename_waits_for_a_program_that_has_just_ended(self):
        box = Install(self)
        box.folder(box.current, box.new, HANG)
        p = subprocess.Popen([sys.executable, 'station.py'], cwd=box.current)
        try:
            launcher.end_process(p)
            self.assertIsNotNone(p.poll())
            launcher.rename(box.current, box.app / 'moved')
        finally:
            if p.poll() is None:
                p.kill()
        self.assertTrue((box.app / 'moved' / 'station.py').is_file())


if __name__ == '__main__':
    unittest.main()
