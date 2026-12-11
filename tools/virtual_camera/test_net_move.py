"""The link back within seconds after the PC or the camera changed network (net_move.py; Linux, root; CI job
virtual-camera-e2e). Owner 2026-12-11: «максимально швидке з’єднання між камерою і ПК після зміни IP»: video back
≤5 s after the new network is there, the relay (both ends behind carrier NAT, no IPv6) no later than ~10 s + the
time it takes to see the camera is gone."""

import pytest

from virtual_camera import net_move

WHY = net_move.available()


@pytest.mark.skipif(bool(WHY), reason=WHY or "")
def test_the_tunnel_comes_back_within_seconds_after_a_network_change(tmp_path):
    uhwg = net_move.pinned_uhwg(tmp_path)
    result = net_move.run(list(net_move.SCENARIOS), uhwg)
    print(result)
    for key, value in result.items():
        assert value.get("firstS") is not None, (key, value)
        limit = 20 if key == "relay" else 5
        assert value.get("backS") is not None and value["backS"] <= limit, (key, value)
    assert result["relay"]["camEndpoint"].startswith(net_move.TURN_IP), "the relay carries it"
