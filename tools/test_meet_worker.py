"""The worker (tools/meet_worker: the rendezvous and the cloud accounts) checked with Node, without Cloudflare."""

import shutil
import subprocess
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent / 'meet_worker'


@pytest.mark.skipif(shutil.which('node') is None, reason='Node.js is not installed')
@pytest.mark.parametrize(
    ('script', 'said'),
    [
        ('test_worker.mjs', 'worker ok'),
        ('test_account_worker.mjs', 'account ok'),
        ('test_licence_worker.mjs', 'licence worker: ok'),
        ('test_group_worker.mjs', 'group worker: ok'),
        ('test_invite_worker.mjs', 'invite worker: ok'),
        ('test_release_worker.mjs', 'release worker: ok'),
        ('test_camera_worker.mjs', 'camera worker: ok'),
        ('test_backup_worker.mjs', 'backup worker: ok'),
        ('test_box_worker.mjs', 'box worker: ok'),
        ('test_address_worker.mjs', 'address worker: ok'),
        ('test_old_storage_worker.mjs', 'old storage worker: ok'),
    ],
)
def test_the_worker(script, said):
    done = subprocess.run(['node', str(HERE / script)], capture_output=True, text=True, timeout=60, check=False)
    assert done.returncode == 0, done.stdout + done.stderr
    assert said in done.stdout
