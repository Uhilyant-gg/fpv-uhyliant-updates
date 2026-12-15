"""Both ends behind a symmetric NAT: no direct WireGuard path, but the station's relay bridge through a real TURN
server (coturn) carries the tunnel (relay_nat.py; CI: `sudo python -m pytest virtual_camera/test_relay_nat.py`)."""

import pytest

from virtual_camera import relay_nat


@pytest.mark.skipif(bool(relay_nat.available()), reason=relay_nat.available() or "ok")
def test_cgnat_on_both_ends_flies_through_the_relay():
    result = relay_nat.run()
    print(result)
    assert result.get("direct") is None, "the symmetric NATs must block the direct path (else nothing is proven)"
    assert result.get("relay"), result
    assert result.get("handshakeS") is not None and result["handshakeS"] <= 10, result
    assert result["cameraEndpoint"] == result["relay"]  # the camera's WireGuard sends to R like to any hub address
    assert result["video"]["lossPct"] <= 1.0 and result["video"]["sent"] >= 1500, result  # ≈4 Mbit/s camera → PC
    assert result["control"]["lossPct"] <= 1.0, result  # 50 Hz PC → camera
    assert result["pingMs"] is not None and result["pingMs"] < 50, result
