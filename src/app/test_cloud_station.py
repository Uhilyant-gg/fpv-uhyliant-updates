"""cloud_station: which of a camera's addresses travel (the rest of the exchange: test_cloud_runtime)."""

import base64

from cloud_station import StationData
from pairing import SecretStoreUnavailable


def test_the_station_s_own_address_stays_on_its_pc():
    data = StationData(None, None, None, None, None)
    item, ui = {"id": "c", "name": "Ніс"}, {"streams": []}
    own = {"c": {"static": "192.0.2.1", "staticSource": "station", "starlink": "2001:db8::1", "lanIp": "10.0.0.2"}}
    assert data._device_value(item, ui, own)["links"] == {"starlink": "2001:db8::1"}
    typed = {"c": {"static": "192.0.2.2", "staticSource": "manual"}}
    assert data._device_value(item, ui, typed)["links"] == typed["c"]


def test_a_key_store_that_does_not_answer_holds_back_its_own_keys_only():
    """The callsign and the cameras' records that come with them are applied, and the restart they need is asked for."""

    class Broken:
        def get(self, key):
            raise SecretStoreUnavailable("no answer")

        def put(self, key, value):
            raise AssertionError("nothing is written")

    class Account:
        personId, callsign, activeId = "p", "Old", "s"

        def cloud_callsign(self, name):
            self.callsign = name
            return True

    class Passwords:
        def cloud_apply(self, key, value):
            return True

    data = StationData(Account(), None, None, Passwords(), Broken())
    key = base64.b64encode(b"k" * 32).decode()
    camera = "secret:camera-on:c1"
    done, restart = data.apply(
        {"account": {"callsign": "New"}, "secret:ssh-key": key, "secret:ssh-old": key, camera: {}}
    )
    assert done == {"account", camera} and restart
