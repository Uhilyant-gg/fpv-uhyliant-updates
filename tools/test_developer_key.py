from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

import developer_key  # noqa: E402

PHRASE = "correct horse battery"


def test_create_writes_an_encrypted_key_that_opens_only_with_the_phrase(tmp_path):
    key_path, public = developer_key.create(tmp_path / "usb", PHRASE, now=0)
    data = key_path.read_bytes()
    assert data.startswith(b"-----BEGIN OPENSSH PRIVATE KEY-----")
    assert b"bcrypt" in __import__("base64").b64decode(b"".join(data.splitlines()[1:-1]))
    assert public.startswith("ssh-ed25519 ") and public.endswith(" uhyliant-developer-19700101")
    assert (tmp_path / "usb" / "uhyliant-developer.key.pub").read_text().strip() == public
    assert developer_key.check(key_path, PHRASE) == " ".join(public.split()[:2])
    with pytest.raises(ValueError):
        developer_key.check(key_path, "wrong phrase here")
    assert developer_key.fingerprint(public).startswith("SHA256:")


def test_create_refuses_a_short_phrase_an_existing_key_and_a_repository(tmp_path):
    with pytest.raises(ValueError):
        developer_key.create(tmp_path, "short")
    developer_key.create(tmp_path, PHRASE)
    with pytest.raises(ValueError):
        developer_key.create(tmp_path, PHRASE)
    (tmp_path / "repo" / ".git").mkdir(parents=True)
    with pytest.raises(ValueError):
        developer_key.create(tmp_path / "repo" / "keys", PHRASE)
    assert not (tmp_path / "repo" / "keys").exists()
