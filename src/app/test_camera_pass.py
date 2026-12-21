"""The camera's own pass to the cloud and the stations it knows directly (plan «акаунти і групи», step 4)."""

import io
import json
import urllib.error

import pytest

import camera_pass
import meet

KEY = "C" * 43 + "="
ST1, ST2 = "1" * 43 + "=", "2" * 43 + "="


def test_a_pass_is_long_random_and_safe_in_a_shell():
    a, b = camera_pass.new_pass(), camera_pass.new_pass()
    assert a != b and camera_pass.valid(a) and len(a) >= 43
    assert camera_pass.set_command(a) == f"printf '%s\\n' {a} | /usr/bin/uhwg token set"
    for bad in ("short", "x'; reboot; '" + "a" * 40, None):
        assert not camera_pass.valid(bad)
        with pytest.raises(ValueError):
            camera_pass.set_command(bad)


def test_what_the_camera_says_and_what_is_done():
    current, older = camera_pass.new_pass(), camera_pass.new_pass()
    h = camera_pass.pass_hash
    assert camera_pass.parse_hash("none\n") == "none"
    assert camera_pass.parse_hash(h(current) + "\n") == h(current)
    for old_firmware in ("", "usage: uhwg pubkey|set", "garbage"):
        assert camera_pass.parse_hash(old_firmware) is None
    assert camera_pass.decide(None, current) == "old"
    assert camera_pass.decide("none", current) == "set"
    assert camera_pass.decide(h(current), current, [older]) == "same"
    assert camera_pass.decide(h(older), current, [older]) == "set", "this account's earlier one: rotated"
    assert camera_pass.decide(h("z" * 40), current, [older]) == "other", "someone else's camera: left alone"


def test_the_whole_list_of_stations():
    lines = [
        camera_pass.peer_line(ST1, "10.48.0.2/32", "a1" * 16, "198.51.100.7:51850"),
        camera_pass.peer_line(ST2, "10.48.0.3/32"),
    ]
    assert lines[1] == f"peer={ST2} 10.48.0.3/32 - -"
    command = camera_pass.peers_command(lines)
    assert command.endswith("| /usr/bin/uhwg peer set") and ST1 in command
    assert camera_pass.peers_command([]) == "printf '%s' '' | /usr/bin/uhwg peer set", "an empty list drops them all"
    for args in (
        ("x", "10.48.0.2/32"),
        (ST1, "10.48.0.0/16"),
        (ST1, "10.48.0.2/32", "nothex"),
        (ST1, "10.48.0.2/32", "", "a b:1"),
    ):
        with pytest.raises(ValueError):
            camera_pass.peer_line(*args)
    with pytest.raises(ValueError):
        camera_pass.peers_command([lines[0], lines[0]])
    listed = f"peer={ST1} allowed=10.48.0.2/32 meet={'a1' * 16} endpoint=- handshake=12\njunk\npeer=bad allowed=x\n"
    assert camera_pass.parse_peers(listed) == [
        {"key": ST1, "allowed": "10.48.0.2/32", "meet": "a1" * 16, "endpoint": "", "handshake": 12}
    ]


class Opener:
    def __init__(self, answers):
        self.answers, self.asked = list(answers), []

    def __call__(self, request, timeout=0):
        self.asked.append(
            (request.get_method(), request.full_url, request.get_header("Authorization"), json.loads(request.data))
        )
        status = self.answers.pop(0)
        if status != 200:
            raise urllib.error.HTTPError(request.full_url, status, "no", {}, io.BytesIO(b"{}"))
        return Answer(b'{"ok": true}')


class Answer(io.BytesIO):
    status = 200  # what urlopen's answer carries


def test_the_pass_is_pinned_in_the_cloud_and_a_new_one_needs_the_old():
    current, older = camera_pass.new_pass(), camera_pass.new_pass()
    opener = Opener([200, 403, 200])
    base = "https://meet.example"
    url = f"{base}/v1/cam/{meet.id_for(KEY)}/pass"
    assert camera_pass.register(KEY, current, base=base, opener=opener)
    assert opener.asked[0] == ("PUT", url, "Bearer " + current, {})
    assert not camera_pass.register(KEY, current, base=base, opener=opener)
    assert camera_pass.register(KEY, current, old=older, base=base, opener=opener)
    assert opener.asked[2][3] == {"old": older}
    assert not camera_pass.register(KEY, current, base="", opener=opener), "no cloud in this build: nothing"
    opener = Opener([200])
    assert camera_pass.write_removed(KEY, current, [ST2, ST1, "bad"], base=base, opener=opener)
    assert opener.asked[0][1].endswith("/removed") and opener.asked[0][3] == {"removed": [ST1, ST2]}
