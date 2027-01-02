"""An ArduPilot whose telemetry rates are 0 (SRn_*) is asked by the camera for the data the station needs: the real agent
on pseudo-terminals. All the cases run at once (each only waits), each test then looks at its own."""

import os
import socket
import statistics
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

import camera_agent as ca
from udp_ports import free_udp_port, wait_listening

KEY = bytes(range(16))
SOURCE = Path(__file__).resolve().parents[2] / "src" / "agent" / "uhagent.c"
STREAMS = {1, 24, 30, 33, 65, 74, 147}  # the messages the station's data come from
OWN, FOREIGN = (7, 1), (9, 1)


def beat(autopilot=3):
    from pymavlink.dialects.v20 import ardupilotmega as mavlink

    return mavlink.MAVLink_heartbeat_message(2, autopilot, 0, 0, 4, 3)


def data(*ids):
    """One empty message of each kind (only that it came matters)."""
    from pymavlink.dialects.v20 import ardupilotmega as mavlink

    kinds = [mavlink.mavlink_map[i] for i in ids]
    return [
        k(*([0] * len(k.fieldnames) if i != 147 else [0, 0, 0, 0, [0] * 10, 0, 0, 0, 0])) for i, k in zip(ids, kinds)
    ]


def cases():
    """name -> how it is set up; sends: (from second, to second, sender, messages), twice a second."""
    own = (0, 99, OWN, [beat()])
    return {
        "silent": dict(sends=[own], seconds=14),
        "slow line": dict(sends=[own], seconds=14, baud=19200),
        "one comes, one stops": dict(sends=[own, (0, 99, OWN, data(30)), (0, 4, OWN, data(74))], seconds=14),
        # Two of them missing: the tries are at 5, 15 and 25 s, a fourth would be at 35.
        "no answer": dict(sends=[own, (0, 99, OWN, data(*(STREAMS - {1, 33})))], seconds=39),
        "PX4": dict(sends=[(0, 99, OWN, [beat(12)])], seconds=10),
        "no autopilot": dict(sends=[(0, 99, OWN, [beat(8)])], seconds=10),
        "not read": dict(sends=[own], seconds=10, want=False),
        "foreign first": dict(sends=[(0, 99, FOREIGN, [beat()]), (1, 99, OWN, [beat()])], seconds=10),
        "foreign later": dict(sends=[own, (2, 3, FOREIGN, [beat()])], seconds=10),
        "a companion too": dict(sends=[own, (0, 99, (7, 191), [beat(8)])], seconds=10),
        "with the channels": dict(sends=[own], seconds=13, baud=57600, steer=True),
    }


@pytest.fixture(scope="module")
def heard(tmp_path_factory, agent_cc):
    """case -> what the agent wrote to the controller: [(second, message)]."""
    import test_camera_agent  # noqa: F401 - it brings Qt: never first in one of the threads below (crash at the exit)

    binary = tmp_path_factory.mktemp("agent") / "uhagent"
    subprocess.run([agent_cc, "-Wall", "-Werror", "-O2", "-pthread", "-o", str(binary), str(SOURCE)], check=True)
    found = cases()
    with ThreadPoolExecutor(len(found)) as pool:
        running = {n: pool.submit(play, tmp_path_factory.mktemp("case"), binary, **c) for n, c in found.items()}
        return {n: f.result() for n, f in running.items()}


def play(folder, binary, sends, seconds, baud=115200, want=True, steer=False):
    import termios

    from pymavlink.dialects.v20 import ardupilotmega as mavlink

    from test_camera_agent import open_pty

    master, slave, path = open_pty(getattr(termios, f"B{baud}"))
    addr = ("127.0.0.1", free_udp_port())
    conf = ca.config_text({"port": path, "baud": baud, "protocol": "MAVLink"}, KEY, "stop", [], control=steer)
    (folder / "conf").write_text(conf.replace(f"udp={ca.UDP_PORT}", f"udp={addr[1]}"), encoding="utf-8")
    proc = subprocess.Popen([str(binary), str(folder / "conf")], stderr=subprocess.DEVNULL)
    wait_listening(addr[1], proc)
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    senders = {who: mavlink.MAVLink(None, srcSystem=who[0], srcComponent=who[1]) for _a, _b, who, _m in sends}
    parser, got, began, done = mavlink.MAVLink(None), [], time.monotonic(), threading.Event()
    parser.robust_parsing = True  # anything not a whole frame is heard as BAD_DATA

    def read():
        while not done.is_set():
            try:
                raw = os.read(master, 4096)
            except BlockingIOError:
                time.sleep(0.002)
                continue
            got.extend((time.monotonic() - began, m) for m in parser.parse_buffer(raw) or [])

    reader = threading.Thread(target=read, daemon=True)
    reader.start()
    try:
        tick, step, asked = 0, 0.02 if steer else 0.5, -1
        while (at := tick * step) < seconds:
            if int(at * 2) != asked:
                asked = int(at * 2)
                sock.sendto(ca.build_status_request(2 * tick + 1, 0, KEY, fc_data=want), addr)
                out = b"".join(m.pack(senders[who]) for a, b, who, ms in sends if a <= at < b for m in ms)
                os.write(master, out)
            if steer:
                sock.sendto(ca.build_frame(2 * tick + 2, [1500, 1500, 1000, 1500] + [1000] * 12, KEY), addr)
            tick += 1
            time.sleep(max(0.0, began + tick * step - time.monotonic()))
        return got
    finally:
        done.set()
        reader.join()
        proc.kill()
        proc.wait()
        sock.close()
        os.close(master)
        os.close(slave)


def asks(got):
    """Only requests for a message's rate were written."""
    assert all(m.get_type() == "COMMAND_LONG" and m.command == 511 for _at, m in got), got
    return [int(m.param1) for _at, m in got]


@pytest.mark.parametrize("case", ["silent", "slow line", "a companion too"])
def test_an_ardupilot_that_sends_only_heartbeats_is_asked_for_its_data(heard, case):
    """Each message the station needs, one a second, by MAV_CMD_SET_MESSAGE_INTERVAL: kept in the controller's memory until
    it is switched off, no parameter is written. A companion computer's heartbeats (no autopilot) change nothing."""
    got = heard[case]
    ids = asks(got)
    if case == "a companion too":
        assert len(ids) >= 3 and set(ids) <= STREAMS
    else:
        assert sorted(ids) == sorted(STREAMS), "each once in this time"
    assert got[0][0] > 4.0, "first it is waited for"
    assert all(b - a > 0.4 for (a, _m), (b, _n) in zip(got, got[1:])), "never a burst on the line"
    for _at, m in got:
        assert (m.target_system, m.target_component) == OWN and m.param2 >= 100000
        assert case != "slow line" or m.param2 >= 1000000, "a slow line: once a second"
        assert not any((m.param3, m.param4, m.param5, m.param6, m.param7, m.confirmation))


def test_only_the_messages_an_ardupilot_does_not_send_are_asked_for(heard):
    """What comes already (its own rates, or those a pilot's ground station set) keeps its rate; what stopped in the middle
    (the controller restarted) is asked for."""
    got = heard["one comes, one stops"]
    assert set(asks(got)) == STREAMS - {30}
    assert min(at for at, m in got if m.param1 == 74) > 8.0


def test_an_answer_that_never_comes_is_asked_for_three_times_only(heard):
    assert sorted(asks(heard["no answer"])) == [1, 1, 1, 33, 33, 33]


@pytest.mark.parametrize("case", ["PX4", "no autopilot", "not read"])
def test_another_controller_or_one_nobody_reads_is_not_asked(heard, case):
    assert heard[case] == []


@pytest.mark.parametrize("case", ["foreign first", "foreign later"])
def test_with_another_aircraft_on_the_port_nobody_is_asked(heard, case):
    """The controller passes on what its telemetry radio hears: nothing is written to a foreign aircraft (review of PR 1099)."""
    assert heard[case] == []


def test_the_channels_on_the_same_port_go_on_as_without_the_requests(heard):
    """57600, 50 frames a second and the requests between them: the same number of channel frames, all whole, no gap.
    A CI machine may stand still for half a second (seen in PR 1098: 32 frames of 350 gone at once), so the middle
    half second and the best three requests are compared with the seconds before the first request, never the sum."""
    got = heard["with the channels"]
    assert {m.get_type() for _at, m in got} == {"RC_CHANNELS_OVERRIDE", "COMMAND_LONG"}, "every frame whole"
    asked = [at for at, m in got if m.get_type() == "COMMAND_LONG"]
    assert len(asked) == len(STREAMS)
    sticks = [at for at, m in got if m.get_type() == "RC_CHANNELS_OVERRIDE"]

    def rates(begins, length):
        return [sum(b <= at < b + length for at in sticks) / length for b in begins]

    before = statistics.median(rates([1 + i / 2 for i in range(6)], 0.5))
    during = statistics.median(rates([asked[0] + i / 2 for i in range(13)], 0.5))
    beside = sorted(rates([at - 0.1 for at in asked], 0.2))[-3]  # one standstill may cover four of the seven
    assert before > 40
    assert during >= 0.95 * before, "the seconds of the requests carry as many channel frames"
    assert beside >= 0.89 * before, "and so does the moment of each request (one frame of ten may fall over its edge)"
    around = [min(s for s in sticks if s > at) - max(s for s in sticks if s <= at) for at in asked]
    assert statistics.median(around) < 0.03, f"a request puts no channel frame off: {around}"
