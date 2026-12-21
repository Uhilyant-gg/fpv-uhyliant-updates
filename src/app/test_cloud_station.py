"""cloud_station: which of a camera's addresses travel (the rest of the exchange: test_cloud_runtime)."""

from cloud_station import StationData


def test_the_station_s_own_address_stays_on_its_pc():
    data = StationData(None, None, None, None, None)
    item, ui = {"id": "c", "name": "Ніс"}, {"streams": []}
    own = {"c": {"static": "192.0.2.1", "staticSource": "station", "starlink": "2001:db8::1", "lanIp": "10.0.0.2"}}
    assert data._device_value(item, ui, own)["links"] == {"starlink": "2001:db8::1"}
    typed = {"c": {"static": "192.0.2.2", "staticSource": "manual"}}
    assert data._device_value(item, ui, typed)["links"] == typed["c"]
