"""★3 (owner, 2026-12-05): a camera with a new address on the local network is found by its MAC."""

from PySide6.QtCore import QObject, Signal

import camera_follow as cf

MAC = "aa:bb:cc:00:11:22"


def test_find_reads_the_neighbour_table_first():
    swept = []
    found = cf.find({MAC}, "192.168.1.10", neighbours=lambda: {"192.168.1.57": MAC}, sweep_fn=swept.append)
    assert found == "192.168.1.57" and swept == []


def test_find_knocks_on_the_subnet_when_the_table_does_not_know():
    table = {}
    swept = []

    def sweep(old):
        swept.append(old)
        table["192.168.1.80"] = MAC

    assert cf.find({MAC}, "192.168.1.10", neighbours=lambda: dict(table), sweep_fn=sweep) == "192.168.1.80"
    assert swept == ["192.168.1.10"]
    assert cf.find({"ff:ff:ff:00:00:01"}, "192.168.1.10", neighbours=lambda: dict(table), sweep_fn=lambda o: None) == ""


def test_the_old_address_is_not_the_new_one():
    assert cf.find({MAC}, "192.168.1.10", neighbours=lambda: {"192.168.1.10": MAC}, sweep_fn=lambda o: None) == ""


def test_sweep_knocks_the_private_slash_24_only():
    knocked = []
    cf.sweep("192.168.7.10", knock_fn=knocked.append, workers=4, networks=["192.168.7.0/24"])
    assert len(knocked) == 253 and "192.168.7.10" not in knocked and "192.168.7.1" in knocked
    knocked.clear()
    cf.sweep("93.170.12.5", knock_fn=knocked.append)
    cf.sweep("not an ip", knock_fn=knocked.append)
    assert knocked == []


class Clock:
    now = 1000.0

    def __call__(self):
        return self.now


class Devices(QObject):
    changed = Signal()

    def __init__(self):
        super().__init__()
        self.activeId = "c1"
        self.items = [
            {"id": "c1", "host": "192.168.1.10", "openipcIdentity": {"mac": MAC, "macs": [MAC]}},
            {"id": "c2", "host": "192.168.1.57", "openipcIdentity": {"mac": "aa:bb:cc:00:00:99"}},
        ]
        self.taken = []

    def take_host(self, did, host, other):
        self.taken.append((did, host, other))
        return True


class Connections:
    def __init__(self):
        self.selected = {}
        self.statuses = {"c1": {"local": {"state": "available"}}}
        self.probed = []

    def probeSelected(self, did):
        self.probed.append(did)


def follow(finder):
    clock = Clock()
    devices, connections = Devices(), Connections()
    runtime = cf.CameraFollow(
        devices, connections, finder=finder, clock=clock, run_async=False, wall_clock=lambda: "20:41"
    )
    return runtime, devices, connections, clock


def test_a_silent_camera_is_looked_for_and_takes_its_new_address():
    asked = []
    runtime, devices, connections, clock = follow(
        lambda macs, old, do_sweep: asked.append((macs, old, do_sweep)) or "192.168.1.57"
    )
    runtime.check()
    assert asked == [], "it answers"
    connections.statuses["c1"]["local"]["state"] = "unavailable"
    runtime.check()
    clock.now += 4
    runtime.check()
    assert asked == [], "not before 5 s"
    clock.now += 2
    runtime.check()
    assert asked == [({MAC}, "192.168.1.10", True)]
    # The address another record held: the two swap, as after a search (devices.take_host).
    assert devices.taken == [("c1", "192.168.1.57", "c2")] and connections.probed == ["c1"]
    assert runtime.notes["c1"] == {
        "state": "done",
        "text": "о 20:41 камера отримала нову адресу 192.168.1.57: відео продовжується",
    }
    clock.now += 601
    connections.statuses["c1"]["local"]["state"] = "available"
    runtime.check()
    assert runtime.notes == {}


def test_not_found_is_said_and_tried_again_without_knocking_every_time():
    asked = []
    runtime, devices, connections, clock = follow(lambda macs, old, do_sweep: asked.append(do_sweep) or "")
    connections.statuses["c1"]["local"]["state"] = "unavailable"
    runtime.check()
    clock.now += 6
    runtime.check()
    assert runtime.notes["c1"]["state"] == "failed" and "в мережі ПК її не видно" in runtime.notes["c1"]["text"]
    for _ in range(3):
        clock.now += 10
        runtime.check()
    assert asked == [True, False, False, True], "the subnet is knocked on at most every 30 s"
    assert devices.taken == []
    connections.statuses["c1"]["local"]["state"] = "available"
    runtime.check()
    assert runtime.notes == {}, "back at its address: nothing to say"


def test_only_the_local_way_and_a_known_mac():
    asked = []
    runtime, devices, connections, clock = follow(lambda macs, old, do_sweep: asked.append(1) or "")
    connections.statuses["c1"]["local"]["state"] = "unavailable"
    connections.selected = {"c1": "cloud"}
    runtime.check()
    clock.now += 6
    runtime.check()
    connections.selected = {}
    devices.items[0]["openipcIdentity"] = {}
    clock.now += 6
    runtime.check()
    assert asked == []


def test_sweep_covers_the_rest_of_a_larger_network_of_this_pc():
    # Audit 2.1.48, U5: on a /22 the camera that came back in another /24 was never knocked on.
    knocked = []
    cf.sweep("10.1.2.10", knock_fn=knocked.append, workers=1, networks=["192.168.1.0/24", "10.1.0.0/22"])
    assert len(knocked) == 1022 - 1 and "10.1.2.10" not in knocked and len(set(knocked)) == len(knocked)
    assert {"10.1.0.1", "10.1.1.77", "10.1.3.254"} <= set(knocked)
    assert all(h.startswith("10.1.2.") for h in knocked[:253])  # its own /24 first
    knocked.clear()
    cf.sweep("10.1.2.10", knock_fn=knocked.append, workers=4, networks=[])  # the mask is not known: the /24 only
    assert len(knocked) == 253
