import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from update_switch import InUse, switch_current

PENDING = {'current': '2.1.49', 'pendingStartup': True, 'packageSha256': 'a' * 64, 'updatedAt': 1}


class SwitchTests(unittest.TestCase):
    def box(self):
        tmp = tempfile.TemporaryDirectory(prefix='станція-')
        self.addCleanup(tmp.cleanup)
        app = Path(tmp.name) / 'app'
        cur, old, new = app / 'current', app / 'rollback' / 'previous', app / 'staging' / '2.1.49'
        for folder, text in ((cur, 'old'), (new, 'new')):
            folder.mkdir(parents=True)
            (folder / 'FPV-Uhyliant.exe').write_text(text, encoding='utf-8')
        old.parent.mkdir(parents=True)
        state = app / 'launcher-state.json'
        state.write_text(json.dumps({'current': '2.1.48', 'pendingStartup': False}), encoding='utf-8')
        return cur, old, new, state

    def test_the_new_files_take_the_place_and_the_old_ones_are_kept(self):
        cur, old, new, state = self.box()
        switch_current(cur, old, new, state, PENDING)
        self.assertEqual((cur / 'FPV-Uhyliant.exe').read_text(encoding='utf-8'), 'new')
        self.assertEqual((old / 'FPV-Uhyliant.exe').read_text(encoding='utf-8'), 'old')
        self.assertEqual(json.loads(state.read_text(encoding='utf-8')), PENDING)

    def test_pending_is_on_the_disk_before_the_first_rename(self):
        # A power cut after the renames and before the state was written left a new version nobody checked.
        cur, old, new, state = self.box()
        seen = []

        def replace(src, dst):
            seen.append(json.loads(state.read_text(encoding='utf-8')).get('pendingStartup'))
            os.replace(src, dst)

        switch_current(cur, old, new, state, PENDING, replace=replace)
        self.assertEqual(seen, [True, True])

    def test_a_folder_that_frees_up_after_a_moment_is_switched(self):
        cur, old, new, state = self.box()
        fails = [PermissionError(13, 'in use')] * 3

        def replace(src, dst):
            if fails:
                raise fails.pop()
            os.replace(src, dst)

        switch_current(cur, old, new, state, PENDING, wait=0, replace=replace)
        self.assertEqual((cur / 'FPV-Uhyliant.exe').read_text(encoding='utf-8'), 'new')

    def test_a_folder_in_use_leaves_everything_as_it_was(self):
        # S14: a program opened from the station still runs in app/current (Windows only holds a folder like that).
        cur, old, new, state = self.box()
        child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'], cwd=cur)
        try:
            if os.name == 'nt':
                with self.assertRaises(InUse):
                    switch_current(cur, old, new, state, PENDING, tries=3, wait=0.05)
            else:
                with self.assertRaises(InUse):
                    switch_current(
                        cur,
                        old,
                        new,
                        state,
                        PENDING,
                        tries=3,
                        wait=0,
                        replace=lambda s, d: (_ for _ in ()).throw(OSError()),
                    )
        finally:
            child.kill()
            child.wait(10)
        self.assertEqual((cur / 'FPV-Uhyliant.exe').read_text(encoding='utf-8'), 'old')
        self.assertFalse(old.exists())
        self.assertEqual(json.loads(state.read_text(encoding='utf-8')), {'current': '2.1.48', 'pendingStartup': False})

    def test_new_files_that_cannot_be_moved_put_the_old_version_back(self):
        cur, old, new, state = self.box()

        def replace(src, dst):
            if Path(src) == new:
                raise PermissionError(13, 'in use')
            os.replace(src, dst)

        with self.assertRaises(InUse):
            switch_current(cur, old, new, state, PENDING, tries=2, wait=0, replace=replace)
        self.assertEqual((cur / 'FPV-Uhyliant.exe').read_text(encoding='utf-8'), 'old')
        self.assertFalse(json.loads(state.read_text(encoding='utf-8'))['pendingStartup'])


if __name__ == '__main__':
    unittest.main()
