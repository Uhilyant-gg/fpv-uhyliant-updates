import hashlib
import json

import pytest
from check_release_pin import problems, published_problems

AGENT = b"\x7fELF agent"
MD5 = hashlib.md5(AGENT).hexdigest()


def pin(version="2.1.25", md5=MD5):
    return {
        "version": version,
        "build": f"v{version}",
        "url": f"https://github.com/x/fw/releases/download/v{version}/uhiles.ssc30kq-nor-split.tgz",
        "agent_md5": md5,
    }


def test_the_same_number_and_the_same_agent_pass():
    assert problems("2.1.25", {"ssc30kq": pin()}, AGENT) == []


def test_another_firmware_number_is_refused():
    found = problems("2.1.25", {"ssc30kq": pin("0.2.23")}, AGENT)
    assert any("must be the same" in p for p in found) and any("v2.1.25" in p for p in found)


def test_another_agent_in_the_image_is_refused():
    assert any("sync_agent" in p for p in problems("2.1.25", {"ssc30kq": pin(md5="0" * 32)}, AGENT))
    assert any("agent_md5" in p for p in problems("2.1.25", {"ssc30kq": pin(md5="")}, AGENT))
    assert any("not built" in p for p in problems("2.1.25", {"ssc30kq": pin()}, None))


# --- the pin against the published image (audit 2.1.48 R4) -----------------------------------------------------------

IMAGE = b"firmware package"
FOLDER = "https://github.com/x/fw/releases/download/v2.1.25/"
NAME = "uhiles.ssc30kq-nor-split.tgz"


def full_pin(**changes):
    return {**pin(), "sha256": hashlib.sha256(IMAGE).hexdigest(), "size": len(IMAGE), **changes}


def release_files(image=IMAGE, **changes):
    manifest = {
        "packages": {NAME: {"size": len(image), "sha256": hashlib.sha256(image).hexdigest()}},
        "agent_md5": MD5,
        **changes,
    }
    return {FOLDER + NAME: image, FOLDER + "manifest.json": json.dumps(manifest).encode()}


def test_the_pin_of_the_published_image_passes():
    assert published_problems({"ssc30kq": full_pin()}, release_files().__getitem__) == []


@pytest.mark.parametrize(
    "changes, word", [({"sha256": "0" * 64}, "sha256"), ({"size": 1}, "size"), ({"agent_md5": "0" * 32}, "agent")]
)
def test_a_pin_that_differs_from_the_published_image_is_refused(changes, word):
    found = published_problems({"ssc30kq": full_pin(**changes)}, release_files().__getitem__)
    assert found and word in " ".join(found)


def test_another_image_behind_the_address_is_refused_even_with_an_old_manifest():
    files = release_files()
    files[FOLDER + NAME] = b"replaced later"
    assert published_problems({"ssc30kq": full_pin()}, files.__getitem__)


def test_a_release_without_its_files_or_with_a_broken_manifest_is_refused():
    def missing(url):
        raise OSError("HTTP Error 404")

    assert "404" in published_problems({"ssc30kq": full_pin()}, missing)[0]
    for bad in (b"not json", b"[]", b"{}"):
        files = release_files()
        files[FOLDER + "manifest.json"] = bad
        assert published_problems({"ssc30kq": full_pin()}, files.__getitem__), bad


def test_a_second_camera_has_its_own_manifest():
    files = release_files()
    files[FOLDER + "manifest.ssc338q.json"] = files.pop(FOLDER + "manifest.json")
    pin = full_pin()
    assert published_problems({"ssc338q": pin}, files.get), "not found under the first camera's name"
    assert published_problems({"ssc338q": dict(pin, manifest="manifest.ssc338q.json")}, files.__getitem__) == []
