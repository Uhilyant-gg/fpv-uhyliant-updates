"""This station's own end of the direct tunnels (direct_tunnels): its cameras, the request lines, the mailbox look."""

import base64
import hashlib
import json

import pytest

import direct_address
import direct_tunnels as dt
import meet


def key(n: int) -> str:
    return base64.b64encode(bytes([n]) * 32).decode()


OWN = key(200)
BOX1, BOX2 = "1" * 32, "2" * 32


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


class Token:
    kept = True

    def get(self):
        return "secret-of-this-station"


class Cloud:
    """The mailbox: answers a look with the letters set by the test."""

    def __init__(self):
        self.asked = []
        self.letters = {}
        self.status = 200

    def look(self, box_id, secret, body):
        self.asked.append((box_id, secret, json.loads(json.dumps(body))))
        if self.status != 200:
            return self.status, None
        letters = [dict(v, **{"from": k}) for k, v in self.letters.items() if k in body.get("want", [])]
        return 200, {"ip": "203.0.113.9", "letters": letters}


def letter(ip="198.51.100.7", port=51848, v6=(), lan=()):
    rec = {"v": 1, "port": port}
    if v6:
        rec["v6"] = list(v6)
    if lan:
        rec["lan"] = list(lan)
    return {"rec": rec, "ip": ip, "at": 1}


def direct(tmp_path, cloud=None, heard=None, knock=None, gather=None, port=51847):
    clock = Clock()
    answers = set()
    one = dt.Direct(
        dt.Book(tmp_path / "direct-tunnels.json"),
        cloud if cloud is not None else Cloud(),
        Token(),
        lambda: OWN,
        gather or (lambda: ("192.168.1.20", "")),
        heard or (lambda camera_id, ip: camera_id in answers),
        knock or (lambda ip: False),
        lambda: port,
        clock,
    )
    return one, clock, answers


# --- the pace ---------------------------------------------------------------------------------------------------------
def test_the_pace_is_by_state_and_never_by_the_number_of_cameras():
    assert [dt.look_every(age, False) for age in (0, 59, 60, 299, 300, 3599, 3600, 99999)] == [
        3,
        3,
        10,
        10,
        30,
        30,
        60,
        60,
    ]
    assert dt.look_every(5, True) == 60, "every camera answers: once a minute, so the cameras still find this PC"


# --- the book ---------------------------------------------------------------------------------------------------------
def test_a_cameras_direct_address_comes_from_its_key_and_is_kept(tmp_path):
    book = dt.Book(tmp_path / "b.json")
    address = book.put("cam-1", key(1), BOX1)
    assert address == direct_address.address(key(1), "camera") and direct_address.kind_of(address) == "camera"
    assert (
        book.put("cam-1", key(1)) == address and book.items()["cam-1"]["box"] == BOX1
    ), "not looked at: the note stays"
    again = dt.Book(tmp_path / "b.json")
    assert again.items() == {"cam-1": {"key": key(1), "ip": address, "n": 0, "box": BOX1}}
    assert again.address_of("cam-1") == address and again.address_of("cam-9") == ""
    assert again.remove("cam-1") and not again.remove("cam-1") and dt.Book(tmp_path / "b.json").items() == {}


def test_a_camera_flashed_anew_has_another_key_another_address_and_no_box(tmp_path):
    book = dt.Book(tmp_path / "b.json")
    first = book.put("cam-1", key(1), BOX1)
    second = book.put("cam-1", key(2))
    assert second != first and book.items()["cam-1"] == {"key": key(2), "ip": second, "n": 0, "box": ""}


def test_the_clouds_counter_moves_a_clashing_camera(tmp_path):
    book = dt.Book(tmp_path / "b.json")
    first = book.put("cam-1", key(1))
    moved = book.put("cam-1", key(1), n=1)
    assert moved == direct_address.address(key(1), "camera", 1) != first
    assert book.put("cam-1", key(1)) == moved, "the counter stays until the cloud says another"


def test_the_book_refuses_what_would_break_the_tunnel(tmp_path, monkeypatch):
    book = dt.Book(tmp_path / "b.json")
    book.put("cam-1", key(1))
    for bad in ("", "short", key(1)[:-1] + "!"):
        with pytest.raises(ValueError):
            book.put("cam-2", bad)
    with pytest.raises(ValueError, match="another camera"):
        book.put("cam-2", key(1))
    with pytest.raises(ValueError):
        book.put("cam-2", key(2), n=65)
    # Two cameras with the same address (about one chance in 60 000 for ten cameras): without the cloud's word the
    # second gets no direct tunnel and is flown as before; the first keeps its own.
    same = book.address_of("cam-1")
    monkeypatch.setattr(direct_address, "address", lambda k, kind, n=0: same)
    with pytest.raises(ValueError, match="taken"):
        book.put("cam-2", key(2))
    assert list(book.items()) == ["cam-1"]


def test_the_book_ignores_anything_odd_in_its_file(tmp_path):
    path = tmp_path / "b.json"
    good = direct_address.address(key(1), "camera")
    path.write_text(
        json.dumps(
            {
                "cameras": {
                    "ok": {"key": key(1), "ip": "10.99.0.1", "n": 0, "box": "not an id"},
                    "bad-key": {"key": "x", "ip": good},
                    "bad-n": {"key": key(2), "n": 900},
                    "list": [1, 2],
                }
            }
        )
    )
    assert dt.Book(path).items() == {"ok": {"key": key(1), "ip": good, "n": 0, "box": ""}}, "the address is worked out"
    path.write_text("[]")
    assert dt.Book(path).items() == {}


# --- the request lines ------------------------------------------------------------------------------------------------
def test_the_request_names_this_station_and_each_camera():
    own = direct_address.address(OWN, "station")
    cameras = {
        "a": {"key": key(1), "ip": direct_address.address(key(1), "camera")},
        "b": {"key": key(2), "ip": direct_address.address(key(2), "camera")},
    }
    text = dt.request_lines(own, cameras, {"a": "198.51.100.7:51848", "b": "not an address; rm -rf"})
    assert (
        text == f"self {own}\ncam {key(1)} {cameras['a']['ip']} 198.51.100.7:51848\ncam {key(2)} {cameras['b']['ip']}\n"
    )
    # a camera that is the hub's own peer on this PC already: one key is one WireGuard peer
    assert dt.request_lines(own, cameras, skip_keys={key(1)}) == f"self {own}\ncam {key(2)} {cameras['b']['ip']}\n"
    assert dt.request_lines("", cameras) == "" and dt.request_lines("10.47.0.1", cameras) == ""
    assert dt.request_lines(cameras["a"]["ip"], cameras) == "", "a camera's address is not a station's"


# --- where a camera's letter says it is -------------------------------------------------------------------------------
def test_a_camera_is_tried_at_home_first_then_ipv6_then_its_public_address():
    one = letter("198.51.100.7", 51848, v6=["2001:db8::7"], lan=["192.168.1.50", "10.9.9.9"])
    home = "198.51.100.7"  # this PC wrote to the cloud from the camera's own public address: one router
    assert dt.endpoints_of(one, True, "192.168.1.20", home) == [
        "192.168.1.50:51848",
        "[2001:db8::7]:51848",
        "198.51.100.7:51848",
    ]
    assert dt.endpoints_of(one, False, "192.168.1.20", home) == ["192.168.1.50:51848", "198.51.100.7:51848"]
    assert dt.endpoints_of(one, False, "172.16.0.5", home) == ["198.51.100.7:51848"], "not this PC's network: not tried"
    assert dt.endpoints_of(one, False, "", home) == ["198.51.100.7:51848"]


def test_the_same_home_addresses_behind_another_router_are_not_the_cameras(tmp_path):
    """Every home router gives 192.168.1.x: the drone behind Starlink has such an address too. It is at home only when
    it wrote to the cloud from this PC's own public address."""
    one = letter("198.51.100.7", 51848, v6=["2001:db8::7"], lan=["192.168.1.50"])
    assert dt.endpoints_of(one, True, "192.168.1.20", "203.0.113.9") == ["[2001:db8::7]:51848", "198.51.100.7:51848"]
    # it cannot be told (one of them wrote over IPv6): tried, but last
    assert dt.endpoints_of(one, True, "192.168.1.20", "") == [
        "[2001:db8::7]:51848",
        "198.51.100.7:51848",
        "192.168.1.50:51848",
    ]
    over6 = dict(one, ip="2001:db8::7")
    assert dt.endpoints_of(over6, True, "192.168.1.20", "203.0.113.9")[-1] == "192.168.1.50:51848"
    # the look itself uses what the cloud says of this PC
    cloud = Cloud()
    here, _, _ = direct(tmp_path, cloud)
    here.book.put("cam-1", key(1), BOX1)
    cloud.letters = {BOX1: letter("198.51.100.8", lan=["192.168.1.60"])}
    here.tick()
    assert here.hints["cam-1"] == "198.51.100.8:51848", "the cloud saw this PC at 203.0.113.9: another router"


def test_many_cameras_that_are_away_cost_one_knock_not_one_each(tmp_path):
    import threading
    import time

    together, lock, now = [], threading.Lock(), [0]

    def knock(ip):
        with lock:
            now[0] += 1
            together.append(now[0])
        time.sleep(0.3)
        with lock:
            now[0] -= 1
        return False

    one, _, _ = direct(tmp_path, knock=knock)
    for n in range(1, 9):
        one.book.put(f"cam-{n}", key(n), f"{n:032x}")
    started = time.monotonic()
    one.tick()
    assert time.monotonic() - started < 1.5, "eight knocks of 0.3 s one after another would be 2.4 s"
    assert max(together) > 1 and len(one.silent) == 8
    # this PC moved: the answers known are kept, nobody is knocked at again before its time
    asked = len(together)
    one.hurry()
    one.tick()
    assert len(together) == asked


def test_a_letter_that_is_not_plain_gives_nothing():
    for bad in (
        None,
        {},
        {"rec": []},
        {"rec": {"port": "51848"}, "ip": "1.2.3.4"},
        {"rec": {"port": 0}, "ip": "1.2.3.4"},
    ):
        assert dt.endpoints_of(bad, True, "192.168.1.20") == []
    odd = {"rec": {"port": 51848, "lan": ["192.168.1.50; reboot", 7, "192.168.1.51"]}, "ip": "bad"}
    assert dt.endpoints_of(odd, True, "192.168.1.20") == ["192.168.1.51:51848"]


# --- the look ---------------------------------------------------------------------------------------------------------
def test_no_camera_means_no_look_at_all(tmp_path):
    cloud = Cloud()
    one, clock, _ = direct(tmp_path, cloud)
    assert not one.due() and one.tick() is False and cloud.asked == []
    assert one.lines() == f"self {direct_address.address(OWN, 'station')}\n"


def test_one_look_leaves_this_stations_record_and_reads_every_cameras(tmp_path):
    cloud = Cloud()
    one, clock, _ = direct(tmp_path, cloud, gather=lambda: ("192.168.1.20", "2001:db8::20"), port=51849)
    one.book.put("cam-1", key(1), BOX1)
    one.book.put("cam-2", key(2), BOX2)
    one.book.put("cam-3", key(3))  # prepared by an older station: its box is not known
    # camera 2 is at home: the cloud saw it at this PC's own public address
    cloud.letters = {BOX1: letter("198.51.100.7"), BOX2: letter("203.0.113.9", lan=["192.168.1.60"])}
    assert one.due() and one.tick() is True
    (box, secret, body) = cloud.asked[0]
    # the id is the cloud's own rule (tools/meet_worker/box.js idFor): it proves itself
    rule = hashlib.sha256(("uh-meet-hub-2\n" + "secret-of-this-station" + "\n" + OWN).encode()).hexdigest()[:32]
    assert box == rule == one.box_id() and secret == "secret-of-this-station"
    assert body == {
        "key": OWN,
        "rec": {"v": 1, "port": 51849, "in": 51847, "v6": ["2001:db8::20"], "lan": ["192.168.1.20"]},
        "want": [BOX1, BOX2],
    }, "the port the router really gave; one call for all the cameras"
    assert one.hints == {"cam-1": "198.51.100.7:51848", "cam-2": "192.168.1.60:51848"}
    assert one.notes == {"cam-1": "found", "cam-2": "found", "cam-3": "no-box"} and one.state == "ok"
    assert one.public_ip == "203.0.113.9"
    own = direct_address.address(OWN, "station")
    assert one.lines().splitlines()[:2] == [
        f"self {own}",
        f"cam {key(1)} {one.book.address_of('cam-1')} 198.51.100.7:51848",
    ]


def test_a_silent_camera_gets_its_next_address_and_a_new_letter_starts_over(tmp_path):
    cloud = Cloud()
    one, clock, _ = direct(tmp_path, cloud, gather=lambda: ("192.168.1.20", "2001:db8::20"))
    one.book.put("cam-1", key(1), BOX1)
    cloud.letters = {BOX1: letter("198.51.100.7", v6=["2001:db8::7"])}
    assert one.tick() is True and one.hints["cam-1"] == "[2001:db8::7]:51848"
    clock.t += 3
    assert one.tick() is False and one.hints["cam-1"] == "[2001:db8::7]:51848", "a handshake needs 5 s: not yet"
    clock.t += 3
    assert one.tick() is True and one.hints["cam-1"] == "198.51.100.7:51848"
    clock.t += 6
    assert one.tick() is True and one.hints["cam-1"] == "[2001:db8::7]:51848", "round again"
    cloud.letters = {BOX1: letter("198.51.100.99")}  # the camera moved
    clock.t += 1
    assert one.tick() is True and one.hints["cam-1"] == "198.51.100.99:51848", "its new address at once"


def test_a_camera_that_answers_is_never_touched(tmp_path):
    cloud = Cloud()
    one, clock, answers = direct(tmp_path, cloud)
    one.book.put("cam-1", key(1), BOX1)
    cloud.letters = {BOX1: letter("198.51.100.7")}
    assert one.tick() is True and "cam-1" in one.silent
    answers.add("cam-1")
    clock.t += 3
    assert one.tick() is False, "WireGuard follows a camera that answers by itself: nothing is told again"
    assert one.hints == {} and one.notes == {} and one.silent == set()
    assert one.lines().splitlines()[1] == f"cam {key(1)} {one.book.address_of('cam-1')}", "no endpoint in its line"
    assert len(cloud.asked) == 2, "the look still goes out: the camera finds this PC by it"


def test_the_pace_is_fast_after_a_loss_and_calm_while_all_answer(tmp_path):
    cloud = Cloud()
    one, clock, answers = direct(tmp_path, cloud)
    one.book.put("cam-1", key(1), BOX1)
    answers.add("cam-1")
    assert one.due() and one.tick() is False
    clock.t += 59
    assert not one.due()
    clock.t += 1
    assert one.due() and one.tick() is False
    clock.t += 500
    answers.clear()  # the camera went silent after ten minutes of answering
    one.tick()
    clock.t += 3
    assert one.due(), "the fast pace starts at the loss, not at the station's start"
    one.tick()
    clock.t += 2
    assert not one.due()
    clock.t += 400
    one.tick()
    clock.t += 10
    assert not one.due(), "after five minutes: every 30 s"
    one.hurry()  # this PC moved, or «Перепідключити тунель»
    assert one.due()


def test_a_silent_camera_is_knocked_on_rarely(tmp_path):
    knocks = []
    cloud = Cloud()
    one, clock, _ = direct(tmp_path, cloud, knock=lambda ip: knocks.append(ip) or False)
    address = one.book.put("cam-1", key(1), BOX1)
    for _ in range(20):  # the first minute: every 3 s a look, a knock every 6 s at most
        one.tick()
        clock.t += 3
    assert knocks == [address] * 10
    del knocks[:]
    for _ in range(12):  # later: at most once a minute
        clock.t += 30
        one.tick()
    assert len(knocks) == 6


def test_a_camera_that_answers_a_knock_counts_as_there(tmp_path):
    cloud = Cloud()
    one, clock, _ = direct(tmp_path, cloud, knock=lambda ip: True)
    one.book.put("cam-1", key(1), BOX1)
    cloud.letters = {BOX1: letter("198.51.100.7")}
    assert one.tick() is False and one.silent == set() and one.hints == {}


def test_a_cloud_that_is_away_or_refuses_changes_nothing(tmp_path):
    cloud = Cloud()
    one, clock, _ = direct(tmp_path, cloud)
    one.book.put("cam-1", key(1), BOX1)
    cloud.letters = {BOX1: letter("198.51.100.7")}
    one.tick()
    cloud.status = 0
    clock.t += 6
    assert one.tick() is False and one.state == "unreachable" and one.notes["cam-1"] == "unreachable"
    assert one.hints == {"cam-1": "198.51.100.7:51848"}, "the last known address stays in the tunnel"
    cloud.status = 403
    clock.t += 6
    assert one.tick() is False and one.state == "refused"


def test_no_letter_says_the_camera_has_not_written_yet(tmp_path):
    cloud = Cloud()
    one, clock, _ = direct(tmp_path, cloud)
    one.book.put("cam-1", key(1), BOX1)
    cloud.letters = {"3" * 32: letter("198.51.100.66")}  # somebody else's letter is never this camera's
    assert one.tick() is False and one.notes == {"cam-1": "unknown"} and one.hints == {}


def test_a_removed_camera_leaves_nothing_behind(tmp_path):
    cloud = Cloud()
    one, clock, _ = direct(tmp_path, cloud)
    one.book.put("cam-1", key(1), BOX1)
    cloud.letters = {BOX1: letter("198.51.100.7")}
    one.tick()
    assert one.remove("cam-1") and not one.remove("cam-1")
    assert one.hints == {} and one.notes == {} and one.silent == set() and not one.due()
    assert one.lines() == f"self {direct_address.address(OWN, 'station')}\n"


def test_the_cloud_client_asks_the_mailbox(monkeypatch):
    calls = []
    client = meet.Client("https://meet.example")
    monkeypatch.setattr(
        client, "_call", lambda *a, **kw: calls.append((a, kw)) or (200, {"ip": "1.2.3.4", "letters": []})
    )
    assert client.look(BOX1, "s", {"key": OWN}) == (200, {"ip": "1.2.3.4", "letters": []})
    assert calls == [(("POST", f"/v1/look/{BOX1}", {"key": OWN}, "s"), {"limit": 65536})]
    assert client.look("not-an-id", "s", {}) == (404, None) and len(calls) == 1
    monkeypatch.setattr(client, "_call", lambda *a, **kw: (403, {}))
    assert client.look(BOX1, "s", {}) == (403, None)


def test_the_host_of_a_camera_is_picked_by_one_rule():
    pick = dt.pick
    assert pick("", False, False, False, False, False) == ""
    assert (
        pick("", True, False, False, False, True) == "direct"
        and pick("direct", False, False, True, False, True) == "hub"
    )
    # on the ground: direct whenever it answers
    assert (
        pick("hub", True, True, True, True, False) == "direct"
        and pick("direct", True, False, True, False, False) == "hub"
    )
    # in flight: only away from a silent host to one that answers
    assert pick("direct", True, False, True, False, True) == "direct"
    assert pick("direct", True, False, True, True, True) == "hub"
    assert pick("hub", True, True, True, True, True) == "hub" and pick("hub", True, True, True, False, True) == "direct"
    assert pick("", True, True, True, True, True) == "direct", "nothing chosen yet: as on the ground"


def test_without_its_secret_a_station_has_no_mailbox_and_does_not_look():
    class Unread:
        kept = False

        def get(self):
            return ""

    class Never:
        def look(self, *a):
            raise AssertionError("no look without the secret")

    book = type("Book", (), {"items": lambda self: {n: {"ip": n, "box": BOX1} for n in ("near", "away")}})()
    tunnels = dt.Direct(
        book, Never(), Unread(), lambda: OWN, None, lambda cam, ip: False, lambda ip: ip == "near", lambda: 1
    )
    assert tunnels.box_id() == "" and tunnels.secret() == ""
    assert tunnels.tick() is False
    assert tunnels.looked() and tunnels.silent == {"away"}, "a camera that answers directly is still found"
