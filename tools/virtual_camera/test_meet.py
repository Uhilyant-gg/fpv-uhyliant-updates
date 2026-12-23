"""The rendezvous stand-in (virtual_camera/meet.py) keeps the mailbox rules of tools/meet_worker/box.js."""

import base64
import hashlib
import json
import urllib.error
import urllib.request

import pytest

from virtual_camera.meet import MeetStandIn, look_id


def _key(n: int) -> str:
    return base64.b64encode(bytes([n]) * 32).decode()


def _node(n: int) -> str:
    return hashlib.sha256(_key(n).encode()).hexdigest()[:10]


class Device:
    def __init__(self, n: int):
        self.key = _key(n)
        self.secret = f"secret-of-device-{n:04d}"
        self.id = look_id(self.secret, self.key)


@pytest.fixture
def meet():
    stand_in = MeetStandIn()
    yield stand_in
    stand_in.close()


def look(meet, device, secret=None, **body):
    request = urllib.request.Request(
        f"{meet.url}/v1/look/{device.id}",
        data=json.dumps({"key": device.key, **body}).encode(),
        headers={"authorization": "Bearer " + (secret or device.secret)},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=5) as answer:
            return answer.status, json.load(answer)
    except urllib.error.HTTPError as error:
        return error.code, json.load(error)


def test_the_id_comes_from_the_secret_and_the_key(meet):
    a, b = Device(1), Device(2)
    assert look(meet, a)[0] == 200
    assert look(meet, a, secret=b.secret)[0] == 403
    assert look(meet, a, secret="short")[0] == 401
    # The same rule as the station's own (src/app/meet.py hub_id_for).
    text = "uh-meet-hub-2\n" + a.secret + "\n" + a.key
    assert a.id == hashlib.sha256(text.encode()).hexdigest()[:32]


def test_letters_only_between_two_ends_that_want_each_other(meet):
    a, b, stranger = Device(1), Device(2), Device(3)
    meet.public[a.id], meet.public[b.id] = "1.1.1.1", "2.2.2.2"
    look(meet, a, rec={"port": 51847}, want=[b.id])
    assert look(meet, b, rec={"port": 40000}, want=[a.id])[1]["letters"] == []
    letters = look(meet, a, rec={"port": 51847}, want=[b.id])[1]["letters"]
    assert [(one["from"], one["rec"], one["ip"]) for one in letters] == [(b.id, {"port": 40000}, "2.2.2.2")]
    letters = look(meet, b)[1]["letters"]  # «want» not said: as before
    assert [(one["from"], one["ip"]) for one in letters] == [(a.id, "1.1.1.1")]
    assert look(meet, stranger, rec={"port": 1}, want=[a.id, b.id])[1]["letters"] == []
    assert len(look(meet, a)[1]["letters"]) == 1
    assert look(meet, b, want=[])[1]["letters"] == []


def test_who_has_to_go_and_never_everybody(meet):
    camera = Device(9)
    have = sorted([_node(1), _node(2), _node(3)])
    assert "gone" not in look(meet, camera, have=have)[1]  # no group known: nobody
    meet.allowed[camera.id] = [_node(1), _node(2)]
    status, answer = look(meet, camera, have=have, word="0" * 32)
    assert (status, answer["gone"], answer["bound"]) == (200, [_node(3)], True)
    order = [k for k in answer if k in ("bound", "gone")]
    assert order == ["bound", "gone"], "as the real service writes them (box.js); the camera reads either order"
    assert meet.said[camera.id] == have
    assert meet.words[camera.id] == "0" * 32
    meet.allowed[camera.id] = []
    assert "gone" not in look(meet, camera, have=have)[1]
    assert look(meet, camera, have=["x"])[0] == 400
