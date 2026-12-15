import hashlib

from check_release_pin import problems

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
