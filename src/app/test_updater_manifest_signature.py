"""The update manifest's trust check (updater_engine.verify): only a manifest signed with the station's own key and
describing a well-formed package is accepted. Audit 2.1.37: nothing tested it (the other tests replace it)."""

import base64
import copy

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

import updater_engine


def _sign(manifest, key, key_id=None):
    signed = copy.deepcopy(manifest)
    signed["signature"] = {
        "algorithm": "Ed25519",
        "keyId": key_id or updater_engine.KEY_ID,
        "value": base64.b64encode(key.sign(updater_engine.canon(manifest))).decode(),
    }
    return signed


@pytest.fixture
def key(tmp_path, monkeypatch):
    """A throw-away key pair; its public half stands in for the station's pinned key."""
    private = Ed25519PrivateKey.generate()
    public = tmp_path / "public.pem"
    public.write_bytes(
        private.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
    )
    monkeypatch.setattr(updater_engine, "PUB", public)
    return private


def _manifest():
    return {
        "product": "FPV-Uhyliant",
        "version": "9.9.9",
        "package": {
            "url": "https://example.github.io/releases/package.zip",
            "file": "package.zip",
            "sha256": "ab" * 32,
            "size": 1234,
        },
    }


def test_a_manifest_signed_with_the_pinned_key_is_accepted(key):
    updater_engine.verify(_sign(_manifest(), key))


def test_the_real_pinned_key_refuses_a_manifest_signed_by_anyone_else():
    with pytest.raises(RuntimeError, match="Підпис"):
        updater_engine.verify(_sign(_manifest(), Ed25519PrivateKey.generate()))


def test_another_key_or_a_changed_manifest_is_refused(key):
    with pytest.raises(RuntimeError, match="Підпис"):
        updater_engine.verify(_sign(_manifest(), Ed25519PrivateKey.generate()))
    for change in (
        lambda m: m.__setitem__("version", "9.9.10"),
        lambda m: m["package"].__setitem__("sha256", "cd" * 32),
        lambda m: m["package"].__setitem__("url", "https://evil.example.com/package.zip"),
        lambda m: m["package"].__setitem__("size", 4321),
        lambda m: m.__setitem__("extra", 1),
    ):
        signed = _sign(_manifest(), key)
        change(signed)
        with pytest.raises(RuntimeError, match="Підпис"):
            updater_engine.verify(signed)


def test_a_damaged_or_missing_signature_is_refused(key):
    signed = _sign(_manifest(), key)
    raw = bytearray(base64.b64decode(signed["signature"]["value"]))
    raw[0] ^= 1
    signed["signature"]["value"] = base64.b64encode(bytes(raw)).decode()
    with pytest.raises(RuntimeError, match="Підпис"):
        updater_engine.verify(signed)
    for value in ("", "not base64!", None, 7):
        signed = _sign(_manifest(), key)
        signed["signature"]["value"] = value
        with pytest.raises(RuntimeError):
            updater_engine.verify(signed)
    unsigned = _manifest()
    with pytest.raises(RuntimeError, match="Недовірений"):
        updater_engine.verify(unsigned)


def test_another_key_id_or_algorithm_is_refused_before_the_signature_is_looked_at(key):
    with pytest.raises(RuntimeError, match="Недовірений"):
        updater_engine.verify(_sign(_manifest(), key, key_id="someone-else-v1"))
    signed = _sign(_manifest(), key)
    signed["signature"]["algorithm"] = "RSA"
    with pytest.raises(RuntimeError, match="Недовірений"):
        updater_engine.verify(signed)


@pytest.mark.parametrize(
    "change",
    [
        lambda m: m.__setitem__("version", "9.9"),
        lambda m: m.__setitem__("version", 999),
        lambda m: m.__setitem__("package", "package.zip"),
        lambda m: m["package"].__setitem__("url", "http://example.github.io/package.zip"),
        lambda m: m["package"].__setitem__("url", "https://user:pass@example.github.io/package.zip"),
        lambda m: m["package"].__setitem__("file", "../package.zip"),
        lambda m: m["package"].__setitem__("file", "folder/package.zip"),
        lambda m: m["package"].__setitem__("file", ""),
        lambda m: m["package"].__setitem__("sha256", "ab" * 31),
        lambda m: m["package"].__setitem__("sha256", "zz" * 32),
        lambda m: m["package"].__setitem__("size", 0),
        lambda m: m["package"].__setitem__("size", True),
        lambda m: m["package"].__setitem__("size", "1234"),
    ],
)
def test_a_correctly_signed_manifest_with_a_malformed_package_is_still_refused(key, change):
    manifest = _manifest()
    change(manifest)
    with pytest.raises(RuntimeError):
        updater_engine.verify(_sign(manifest, key))


@pytest.mark.parametrize("junk", [None, [], "manifest", 7])
def test_anything_that_is_not_a_manifest_is_refused(key, junk):
    with pytest.raises(RuntimeError):
        updater_engine.verify(junk)


def test_the_newest_correctly_signed_source_wins_and_a_forged_newer_one_is_skipped(key):
    old, new, forged = _manifest(), _manifest(), _manifest()
    new["version"], forged["version"] = "9.9.10", "9.9.99"
    sources = {
        "a": _sign(old, key),
        "b": _sign(forged, Ed25519PrivateKey.generate()),
        "c": _sign(new, key),
    }
    best = updater_engine.newest_manifest(list(sources), fetch=sources.__getitem__)
    assert best["version"] == "9.9.10"
