"""The cloud remembers no fewer of an account's keys from before than a station keeps beside its own: a camera that was
off through that many changes still holds a key its owner has (tools/meet_worker/group.js OLD_KEYS)."""

import re
from pathlib import Path

import key_history
import pytest


def test_the_cloud_remembers_as_many_old_account_keys_as_a_station_keeps():
    text = (Path(__file__).resolve().parents[2] / 'tools' / 'meet_worker' / 'group.js').read_text(encoding='utf-8')
    kept = int(re.search(r'^const OLD_KEYS = (\d+);', text, re.MULTILINE).group(1))
    assert kept >= key_history.KEEP


def test_a_failed_read_never_writes_the_new_key_over_the_kept_ones():
    class Broken:
        def get(self, key):
            raise OSError("the key store did not answer")

        def put(self, key, value):
            raise AssertionError("nothing is written")

    with pytest.raises(OSError):
        key_history.keep_old(Broken(), "k", [b"n" * 32])
