"""The WireGuard bench's cable and its answer to «why did nothing come» (wg_video.py). CI 2026-12-24: the tunnel shook
hands, then not one packet came, not even by the cable, and the job said only «0». The bench itself runs in test_e2e."""

import os
import subprocess
import sys

import pytest

from virtual_camera import wg_video


def test_each_end_of_the_cable_has_its_own_address_from_the_start():
    args = wg_video.cable("a", "b", 3, "nsA", "nsB")
    first, second = args[: args.index("peer")], args[args.index("peer") :]
    assert first == ["link", "add", "a", "address", wg_video.mac(6), "netns", "nsA", "type", "veth"]
    assert second == ["peer", "name", "b", "address", wg_video.mac(7), "netns", "nsB"]
    assert all(int(wg_video.mac(n)[:2], 16) & 3 == 2 for n in range(8)), "a private address of one station"


def test_no_bench_makes_a_cable_without_addresses():
    folder = os.path.dirname(wg_video.__file__)
    for name in ("wg_video.py", "net_move.py", "net_priority.py", "relay_nat.py"):
        with open(os.path.join(folder, name), encoding="utf-8") as file:
            assert '"veth", "peer"' not in file.read().replace('"type", "veth", "peer", "name", b, *second', ""), name


def test_the_reasons_go_on_when_one_question_fails():
    def ask(*args):
        if args[0] == "wg":
            raise RuntimeError("wg show: denied")
        return "one\n  two\n"

    said = wg_video.reasons((("ip", "neigh"), ("wg", "show"), ("ip", "route")), ask)
    assert said.count("one\n  two") == 2 and "не прочитано: wg show: denied" in said


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux")
def test_the_kernel_marks_the_address_as_set_so_udev_leaves_it_alone():
    script = (
        "ip "
        + " ".join(wg_video.cable("uhtest0", "uhtest1", 1))
        + (
            " && mount -t sysfs none /sys && cat /sys/class/net/uhtest0/addr_assign_type /sys/class/net/uhtest1/addr_assign_type"
            " /sys/class/net/uhtest0/address"
        )
    )
    # In a namespace of its own: nothing of this computer is touched.
    done = subprocess.run(["unshare", "-Urnm", "sh", "-c", script], capture_output=True, text=True)
    if "unshare" in done.stderr or "not permitted" in done.stderr:
        pytest.skip(f"namespaces are not allowed here: {done.stderr.strip()}")
    assert done.stdout.split() == ["3", "3", wg_video.mac(2)], (done.stdout, done.stderr)  # 3 = NET_ADDR_SET
