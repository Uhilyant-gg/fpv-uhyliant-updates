"""Spare packets for the video: the math, the station's receiver (order kept, nothing waits longer than WAIT_S,
no build-up on losses and a long ping), the policy and the runtime."""

import random
import struct

import pytest

import video_fec as vf


def rtp(seq, ts, marker=False, size=None, ssrc=0x1234):
    size = random.randint(60, 1300) if size is None else size
    head = struct.pack("!BBHII", 0x80, (0x80 if marker else 0) | 97, seq & 0xFFFF, ts, ssrc)
    return head + bytes(random.getrandbits(8) for _ in range(size))


def seq_of(packet):
    return struct.unpack_from("!H", packet, 2)[0]


def test_gf256_is_a_field():
    for a in range(1, 256):
        assert vf.mul(a, vf.inv(a)) == 1
    assert vf.mul(0, 7) == 0 and vf.mul(1, 7) == 7


@pytest.mark.parametrize("count,spares", [(1, 1), (6, 2), (10, 3), (48, 12)])
def test_any_lost_packets_up_to_the_spares_are_rebuilt(count, spares):
    random.seed(count)
    packets = [rtp(65530 + i, 90, marker=i == count - 1) for i in range(count)]
    parity = vf.encode(packets, spares)
    assert len(parity) == spares and all(p[:2] == b"UF" for p in parity)
    for _ in range(20):
        lost = random.sample(range(count), min(spares, count))
        known = {i: p for i, p in enumerate(packets) if i not in lost}
        got = {}
        for s in random.sample(parity, len(lost)):  # any of the spares will do
            j, first, n, m, ssrc, sym = vf.parse_spare(s)
            assert (first, n, m, ssrc) == (65530, count, spares, 0x1234)
            got[j] = sym
        rebuilt = vf.rebuild(known, got, count)
        assert all(rebuilt[i] == packets[i] for i in lost)


def test_too_many_lost_rebuilds_nothing_and_a_spare_never_looks_like_rtp():
    packets = [rtp(i, 0) for i in range(6)]
    parity = vf.encode(packets, 1)
    known = {i: p for i, p in enumerate(packets) if i not in (1, 2)}
    assert vf.rebuild(known, {0: vf.parse_spare(parity[0])[5]}, 6) == {}
    assert parity[0][0] >> 6 != 2, "the player's RTP check never takes a spare"
    assert vf.parse_spare(b"UF\x01\x05" + bytes(20)) is None, "index beyond the spares"


def test_spares_per_group_follow_the_percent():
    assert vf.spares_for(6, 0) == 0
    assert vf.spares_for(6, 12) == 1 and vf.spares_for(6, 25) == 2 and vf.spares_for(48, 25) == 12
    assert vf.spares_for(100, 50) == vf.MAX_M


def stream(frames=40, per_frame=6, size=500):
    out, seq = [], 1000
    for f in range(frames):
        group = []
        for k in range(per_frame):
            group.append(rtp(seq, f * 3000, marker=k == per_frame - 1, size=size))
            seq += 1
        out.append(group)
    return out


def test_without_spares_a_late_packet_is_put_back_in_place_and_a_gap_waits_only_reorder_s():
    """Owner, 2026-12-05 («А + Г»): a frame's last packet often overtakes the others; the player drops late
    packets, so the station puts them back in order. A real gap holds what is behind it only REORDER_S."""
    r = vf.FecReceiver()
    frames = stream(3)
    first = frames[0]
    out = r.feed(first[0], 0.0)
    out += r.feed(first[5], 0.0005)  # the marker packet overtakes 1..4
    assert [seq_of(p) for p, _ in out] == [seq_of(first[0])], "held behind the gap"
    for p in first[1:5]:
        out += r.feed(p, 0.001)
    assert [p for p, _ in out] == first, "in the camera's order, nothing waited for the deadline"
    second = frames[1]
    for i, p in enumerate(second):
        if i != 2:
            out += r.feed(p, 0.050)
    assert [seq_of(p) for p, _ in out[6:]] == [seq_of(p) for p in second[:2]]
    deadline = r.next_deadline(0.050)
    assert deadline == pytest.approx(0.050 + vf.REORDER_S)
    released = r.poll(deadline)
    assert [seq_of(p) for p, _ in released] == [seq_of(p) for p in second[3:]], "the gap given up"
    counts = r.window()
    assert counts["lost"] == 1 and counts["unrecovered"] == 1 and counts["recovered"] == 0
    assert r.feed(second[2], deadline + 0.001) == [], "too late: never back into the picture"


def test_a_gap_is_held_only_until_its_spares_come_then_everything_in_order():
    r = vf.FecReceiver()
    frames = stream(2)
    for p in frames[0]:
        r.feed(p, 0.0)
    for s in vf.encode(frames[0], 2):
        r.spare(s, 0.001)  # spares seen: from now a gap waits for them
    second = frames[1]
    out = []
    t = 0.010
    for i, p in enumerate(second):
        if i == 2:
            continue  # lost
        out += r.feed(p, t)
        t += 0.001
    assert [seq_of(p) for p, _ in out] == [seq_of(second[0]), seq_of(second[1])], "behind the gap: held"
    for s in vf.encode(second, 2):
        out += r.spare(s, t)
    assert [p for p, _ in out] == second, "rebuilt and in order"
    assert r.window()["recovered"] == 1


def test_nothing_waits_longer_than_wait_s_when_the_spares_do_not_mend_it():
    r = vf.FecReceiver()
    frames = stream(3)
    for p in frames[0]:
        r.feed(p, 0.0)
    for s in vf.encode(frames[0], 1):
        r.spare(s, 0.0)
    second = frames[1]
    for i, p in enumerate(second):
        if i not in (1, 2):  # two lost, one spare: cannot be mended
            assert r.feed(p, 0.010 + i * 0.001) == ([] if i > 2 else [(p, 0.010)])
    r.spare(vf.encode(second, 1)[0], 0.016)
    deadline = r.next_deadline()
    assert deadline == pytest.approx(0.013 + vf.WAIT_S)
    assert r.poll(deadline - 0.001) == []
    released = r.poll(deadline)
    assert [seq_of(p) for p, _ in released] == [seq_of(p) for p in second[3:]]
    assert r.window()["unrecovered"] == 2
    late = r.feed(second[1], deadline + 0.001)
    assert late == [], "a late packet never goes back into the picture"


def test_no_build_up_over_minutes_of_losses_and_a_long_ping():
    """30 fps, 6 packets a frame, 5 % random loss and 10 % burst windows, 600 ms ping, spares 25 %: every
    packet reaches the player within WAIT_S of its arrival, and the order is kept."""
    random.seed(7)
    r = vf.FecReceiver()
    ping = 0.600
    worst = 0.0
    released_seqs = []
    t = 0.0
    seq = 0
    for f in range(30 * 120):  # two minutes
        group = []
        for k in range(6):
            group.append(rtp(seq, f * 3000, marker=k == 5, size=200))
            seq += 1
        burst = (f // 30) % 10 == 3 and random.random() < 0.5
        arrivals = []
        for k, p in enumerate(group):
            if random.random() < (0.5 if burst else 0.05):
                continue
            arrivals.append((t + ping + k * 0.002 + random.uniform(0, 0.004), "data", p))
        for s in vf.encode(group, vf.spares_for(6, 25)):
            if random.random() >= 0.05:
                arrivals.append((t + ping + 0.013 + random.uniform(0, 0.004), "spare", s))
        arrivals.sort(key=lambda a: a[0])
        for at, kind, data in arrivals:
            got = []
            # The relay's own timer: it wakes at the deadline even when nothing arrives.
            while r.next_deadline() is not None and r.next_deadline() <= at:
                when = r.next_deadline()
                got += [(p, a, when) for p, a in r.poll(when)]
            got += [(p, a, at) for p, a in (r.feed(data, at) if kind == "data" else r.spare(data, at))]
            for packet, arrived, sent in got:
                worst = max(worst, sent - arrived)
                released_seqs.append(seq_of(packet))
        t += 1 / 30
    assert worst <= vf.WAIT_S + 0.005, f"a packet waited {worst * 1000:.0f} ms"
    after = released_seqs
    assert all(b > a for a, b in zip(after, after[1:])), "order kept, nothing twice"
    counts = r.window()
    assert counts["recovered"] > 0.8 * counts["scattered"], counts


def test_a_restarted_camera_stream_is_taken_at_once():
    r = vf.FecReceiver()
    first = stream(1)[0]
    for p in first:
        r.feed(p, 0.0)
    for s in vf.encode(first, 1):
        r.spare(s, 0.0)
    fresh = rtp(9, 0)
    assert r.feed(fresh, 0.01) == [(fresh, 0.01)], "a new start of the sequence is not a gap to wait for"


def test_a_new_stream_close_to_the_old_numbers_forgets_the_old_one():
    # Audit 2.1.37 (A1): a new source id whose numbers start near the old ones is no gap to wait for, and what the old
    # stream left (held packets, remembered packets, spares) is never mixed into the new.
    r = vf.FecReceiver()
    old = stream(1)[0]
    r.feed(old[0], 0.0)
    r.feed(old[2], 0.0)  # old[1] missing: old[2] is held behind the gap
    assert r._held
    spare = vf.encode(old, 1)[0]
    r.spare(spare, 0.0)
    fresh = rtp(1003, 0, ssrc=0x9999)  # right after the old numbers: not a «jump», only another stream
    out = r.feed(fresh, 0.01)
    assert out[-1] == (fresh, 0.01), "the new stream goes on at once, not held for the old gap"
    assert [a for _, a in out[:-1]] == [0.0], "the old held packet still goes on first"
    assert not r._held and set(r._recent) == {1003} and not r._groups
    nxt = rtp(1004, 90, ssrc=0x9999)
    assert r.feed(nxt, 0.02) == [(nxt, 0.02)]


def test_the_window_says_what_the_longest_loss_looked_like():
    # Trial 2.1.54-rc4, fault J: the record said how many packets were lost, not how, so the place stayed unknown.
    r = vf.FecReceiver()
    r.feed(rtp(10, 100), 1.000)
    r.feed(rtp(11, 200), 1.100)
    r.feed(rtp(24, 200), 1.104)  # 12 packets out of the middle of one frame, nearly no silence
    r.feed(rtp(26, 300), 1.300)  # a shorter loss later never replaces the longest
    w = r.window()
    assert (w["lost"], w["run"], w["runInFrame"]) == (13, 12, 1)
    assert w["runGapMs"] == pytest.approx(4)
    r.feed(rtp(30, 600), 1.900)  # whole frames gone, with a silence: the link itself was away
    w = r.window()
    assert (w["run"], w["runInFrame"]) == (3, 0) and w["runGapMs"] == pytest.approx(600)
    r.feed(rtp(31, 700), 2.0)
    w = r.window()
    assert (w["run"], w["runInFrame"], w["runGapMs"]) == (0, None, None), "a clean second says nothing"
    r.feed(rtp(33, 800), 2.1)
    r.feed(rtp(32, 800), 2.101)
    w = r.window()
    assert (w["lost"], w["run"], w["runInFrame"], w["runGapMs"]) == (0, 0, None, None), "only late: no loss"
    r.feed(rtp(40, 900), 2.2)  # six packets overtaken by this one…
    for seq in range(34, 40):
        r.feed(rtp(seq, 900), 2.201)
    r.feed(rtp(42, 900), 2.21)  # …and one really lost
    w = r.window()
    assert (w["lost"], w["run"], w["runInFrame"]) == (1, 1, 1), "packets that came late are no part of a loss"
    for seq in range(100, 2100, 2):
        r.feed(rtp(seq, 900), 3.0)
    assert len(r._gaps) <= vf.MAX_GAPS, "a window nobody reads never grows"
    assert w["runGapMs"] == pytest.approx(10)


def window(expected=1000, scattered=0, burst=0):
    return {"expected": expected, "lost": scattered + burst, "scattered": scattered, "burst": burst}


def test_the_policy_turns_on_at_once_comes_down_slowly_and_off_after_quiet():
    p = vf.ReservePolicy()
    assert p.update("auto", window()) == 0
    assert p.update("auto", window(scattered=30)) == 18, "0.6 % over 5 s → 18 %"
    assert p.update("auto", window(scattered=200)) == 25
    levels = [p.update("auto", window()) for _ in range(vf.ON_WINDOW_S + vf.OFF_AFTER_S + 5)]
    quiet_from = levels.index(25) if 25 in levels else 0
    assert levels[: vf.ON_WINDOW_S + vf.DOWN_AFTER_S - 2] == [25] * (vf.ON_WINDOW_S + vf.DOWN_AFTER_S - 2), "slowly"
    assert 12 in levels and levels[-1] == 0, "a step down, then off after the quiet time"
    assert levels.index(0) - levels.index(12) == vf.OFF_AFTER_S - vf.DOWN_AFTER_S
    assert quiet_from == 0


def test_the_first_lost_packet_turns_the_spares_on():
    p = vf.ReservePolicy()
    assert p.update("auto", window(expected=3000)) == 0
    assert p.update("auto", window(expected=3000, scattered=1)) == 12, "one packet in 3000 is enough (owner «Г»)"


def test_the_policy_by_mode():
    assert vf.ReservePolicy().update("auto", window(burst=100)) == 0, "«Авто»: a break is not mended by spares"
    assert vf.ReservePolicy().update("on", window(burst=100)) == 25, "«Увімкнено»: any loss"
    assert vf.ReservePolicy().update("off", window(scattered=100)) == 0


class FakeRelay:
    def __init__(self):
        self.windows = []

    def fec_window(self):
        return self.windows.pop(0) if self.windows else {"expected": 900, "lost": 0, "scattered": 0, "burst": 0}


class FakeAgent:
    def __init__(self):
        self.pct = None
        self.state = None

    def set_fec(self, pct):
        self.pct = pct

    def fec_state(self):
        return self.state


class FakePresets:
    def __init__(self):
        self.fecMode = "auto"


def make_runtime():
    from PySide6.QtCore import QCoreApplication

    import video_fec_runtime as vfr

    QCoreApplication.instance() or QCoreApplication([])

    class Devices:
        activeId = "cam1"

    class Connections:
        def __init__(self):
            self.relay = FakeRelay()

        def relay_for(self, device):
            return self.relay

    connections, agent, presets = Connections(), FakeAgent(), FakePresets()
    return vfr.VideoFec(Devices(), connections, agent, presets), connections, agent, presets


def test_the_runtime_asks_the_camera_for_spares_and_says_their_real_share():
    # Their share comes out of the preset's bitrate on the camera itself (its agent, presets on the camera 2026-12-09).
    rt, connections, agent, presets = make_runtime()
    rt.tick()
    assert agent.pct == 0
    assert rt.status["text"] == "Авто · запас не потрібен: втрат немає" and rt.status["state"] == "ok"
    connections.relay.windows = [{"expected": 900, "lost": 9, "scattered": 9, "burst": 0, "recovered": 0}]
    rt.tick()
    assert agent.pct == 12, "0.5 % scattered → 12 %"
    assert "прошивка камери не відповідає" in rt.status["text"]
    agent.state = {"pct": 12, "watching": True, "data": 1000, "spares": 0}
    rt.tick()
    agent.state = {"pct": 12, "watching": True, "data": 1800, "spares": 200}
    connections.relay.windows = [{"expected": 900, "lost": 3, "scattered": 3, "recovered": 3}]
    rt.tick()
    assert rt.status["state"] == "ready" and "запас 20 % бітрейту" in rt.status["text"]
    assert "відновлено 3 пак." in rt.status["text"] and "поодинокі 100 %" in rt.status["text"]


def test_the_runtime_says_when_the_camera_cannot_and_when_the_preset_turned_it_off():
    rt, connections, agent, presets = make_runtime()
    connections.relay.windows = [{"expected": 900, "lost": 9, "scattered": 9}]
    agent.state = {"pct": 18, "watching": False, "data": 0, "spares": 0}
    rt.tick()
    assert rt.status["state"] == "attention" and "камера не може додати запас" in rt.status["text"]
    presets.fecMode = "off"
    rt.tick()
    assert agent.pct == 0 and rt.status["state"] == "off" and rt.status["text"].startswith("вимкнено в пресеті")
    connections.relay = None
    connections.relay_for = lambda device: None
    presets.fecMode = "auto"
    rt.tick()
    assert agent.pct == 0 and "чекаю відео по UDP" in rt.status["text"]


def test_six_hundred_lost_packets_are_loss_not_a_restarted_stream():
    """Audit 2.1.48 V4: the same limit everywhere (rtp_relay.SEQ_JUMP); a count far back is a new stream at once."""
    import rtp_relay

    assert vf.JUMP == rtp_relay.SEQ_JUMP
    r = vf.FecReceiver()
    r.feed(rtp(4000, 0), 0.0)
    late = rtp(4601, 135000)
    got = r.feed(late, 1.5) + r.poll(1.5 + 1.0)
    assert [seq_of(p) for p, _ in got] == [4601]
    assert r.window()["lost"] == 600
    back = rtp(3000, 0)
    assert r.feed(back, 2.6) == [(back, 2.6)], "never thrown away as «late»"
