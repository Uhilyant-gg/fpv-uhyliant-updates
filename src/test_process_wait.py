import os
import subprocess
import sys
import unittest

from process_wait import alive, terminate, wait_exit


class Tests(unittest.TestCase):
    def test_this_process_is_alive_and_a_finished_one_is_not(self):
        self.assertTrue(alive(os.getpid()))
        p = subprocess.Popen([sys.executable, '-c', 'pass'])
        p.wait()
        self.assertTrue(wait_exit(p.pid, timeout=2.0, step=0.05))

    def test_nonsense_pids_are_not_alive(self):
        self.assertFalse(alive(0))
        self.assertFalse(alive(-5))

    def test_waits_until_the_process_is_gone(self):
        states = iter([True, True, False])
        slept = []
        self.assertTrue(wait_exit(1, is_alive=lambda pid: next(states), sleep=slept.append, step=0.25))
        self.assertEqual(slept, [0.25, 0.25])

    def test_gives_up_after_the_timeout(self):
        self.assertFalse(wait_exit(1, timeout=1.0, step=0.25, is_alive=lambda pid: True, sleep=lambda s: None))

    def test_a_hanging_process_is_ended(self):
        p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])
        try:
            self.assertTrue(alive(p.pid))
            self.assertTrue(terminate(p.pid))
            p.wait(5)
        finally:
            if p.poll() is None:
                p.kill()
        self.assertFalse(terminate(os.getpid()), 'never itself')
        self.assertFalse(terminate(0))

    def test_helper_ends_a_hanging_program_and_shows_no_traceback(self):
        from pathlib import Path

        text = (Path(__file__).parent / 'update_helper.py').read_text(encoding='utf-8')
        self.assertIn('terminate(x.wait_pid)', text)
        last = text.rsplit('except Exception as e:', 1)[1]
        self.assertNotIn('raise', last, 'a failure ends quietly with the reason in updater.log')
        self.assertIn('sys.exit(1)', last)

    def test_helper_no_longer_probes_with_kill(self):
        from pathlib import Path

        text = (Path(__file__).parent / 'update_helper.py').read_text(encoding='utf-8')
        self.assertNotIn('os.kill', text, 'on Windows os.kill(pid, 0) terminates the process')
        self.assertIn('wait_exit(x.wait_pid', text)


if __name__ == '__main__':
    unittest.main()
