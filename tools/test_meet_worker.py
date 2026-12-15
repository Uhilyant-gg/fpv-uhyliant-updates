"""The rendezvous worker (tools/meet_worker/worker.js) checked with Node, without Cloudflare (audit 2026-12-15, B5/B10)."""

import shutil
import subprocess
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent / 'meet_worker'


@pytest.mark.skipif(shutil.which('node') is None, reason='Node.js is not installed')
def test_the_worker_keeps_ids_and_gives_turn_only_to_the_owners_hubs():
    done = subprocess.run(
        ['node', str(HERE / 'test_worker.mjs')], capture_output=True, text=True, timeout=60, check=False
    )
    assert done.returncode == 0, done.stdout + done.stderr
    assert 'worker ok' in done.stdout
