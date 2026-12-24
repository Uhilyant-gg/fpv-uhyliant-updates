"""This PC's own share of the video delay, timed by the station (decode_probe.py)."""

import json
import socket
import struct
import threading

import decode_probe as dp
import frame_flush
from PySide6.QtCore import QCoreApplication

app = QCoreApplication.instance() or QCoreApplication([])


def nal(kind, size, first=True):
    head = bytes([kind << 1, 1])
    return head + (b"\x80" if first else b"\x00") + bytes(size) + b"\x80"  # ends like a real one (stop bit)


def annexb(nals):
    return b"".join(b"\x00\x00\x00\x01" + n for n in nals)


def test_the_recording_splits_into_frames():
    stream = [nal(32, 10), nal(33, 10), nal(34, 5), nal(19, 3000), nal(1, 200), nal(1, 300)]
    nals = dp.nal_units(annexb(stream))
    assert nals == stream
    frames = dp.access_units(nals)
    assert [len(f) for f in frames] == [4, 1, 1], "headers go with the key frame, each slice is a frame"


def test_a_big_nal_is_cut_into_fragments_with_the_marker_on_the_last():
    big = nal(19, 3000)
    pk = dp.packets([nal(32, 10), big], seq=65535, timestamp=3000)
    assert len(pk) == 1 + 3
    seqs = [struct.unpack("!H", p[2:4])[0] for p in pk]
    assert seqs == [65535, 0, 1, 2]
    assert [p[1] & 0x80 for p in pk] == [0, 0, 0, 0x80]
    assert all(p[1] & 0x7F == dp.PAYLOAD for p in pk)
    fu = [p[12:] for p in pk[1:]]
    assert all((f[0] >> 1) & 0x3F == 49 for f in fu)
    assert [f[2] & 0xC0 for f in fu] == [0x80, 0, 0x40] and all(f[2] & 0x3F == 19 for f in fu)
    assert b"".join(f[3:] for f in fu) == big[2:]


def test_the_shipped_recording():
    frames = dp.access_units(dp.nal_units(dp.CLIP.read_bytes()))
    assert len(frames) == 90 and sorted(dp.flash_frames(90)) == [7, 22, 37, 52, 67, 82]


def test_the_share_is_the_median_without_the_first_square():
    assert dp.pc_share([900, 110, 120, 100]) == 110
    assert dp.pc_share([900, 110]) is None


class Player:
    def __init__(self):
        self.closed = False

    def close(self):
        self.closed = True


def test_squares_are_timed_and_the_result_is_kept_per_version(tmp_path):
    store = tmp_path / "probe.json"
    players = []
    probe = dp.DecodeProbe(
        store, "2.0.43", player_factory=lambda port, folder, cb: players.append(Player()) or players[-1]
    )
    probe._run = lambda: None  # no real sending in the test
    probe._running, probe._expected = True, 3
    probe._player = Player()
    for n, sent, seen in ((7, 1.0, 1.2), (22, 1.5, 1.6), (37, 2.0, 2.11)):
        probe._on_sent(n, sent)
        probe._frame(40.0, sent + 0.01)  # a dark frame is not the square
        probe._frame(250.0, seen)
    assert not probe.running and probe.resultMs == 105
    assert json.loads(store.read_text()) == {"version": "2.0.43", "ms": 105, "method": dp.METHOD}
    again = dp.DecodeProbe(store, "2.0.43")
    assert again.resultMs == 105, "measured once per version"
    assert dp.DecodeProbe(store, "2.0.44").resultMs == 0, "a new station version measures again"


def test_it_waits_while_a_camera_plays(tmp_path):
    runs = []
    probe = dp.DecodeProbe(tmp_path / "p.json", "1", busy=lambda: True)
    probe._run = lambda: runs.append(1)
    probe.maybeRun()
    assert runs == [] and probe._timer.isActive()
    probe._busy = lambda: False
    probe.maybeRun()
    assert runs == [1]


def test_a_numbered_frame_pairs_with_the_nearest_square_not_the_first(tmp_path):
    """The decoder starts at the first key frame: earlier squares are never seen, so the order is not enough."""
    probe = dp.DecodeProbe(tmp_path / "p.json", "1")
    probe._run = lambda: None
    probe._running, probe._expected = True, 3
    probe._player = Player()
    for n, sent in ((7, 1.0), (22, 1.5), (37, 2.0), (52, 2.5)):
        probe._on_sent(n, sent)
    probe._frame(250.0, 1.54, number=23)  # square 22 (numbered one off), square 7 was skipped
    probe._frame(250.0, 2.04, number=100)  # far from every square: not measured
    probe._frame(250.0, 2.04, number=37)
    probe._frame(250.0, 2.54, number=52)
    assert not probe.running and probe.resultMs == 40


def test_a_result_of_the_old_way_is_not_used_again(tmp_path):
    store = tmp_path / "probe.json"
    store.write_text(json.dumps({"version": "2.0.43", "ms": 50}))  # without the frame-end mark: a frame too long
    assert dp.DecodeProbe(store, "2.0.43").resultMs == 0


def test_each_frame_is_sent_with_the_relays_end_mark(tmp_path):
    got = []

    class Listener:
        def __init__(self, port, folder, on_frame):
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.bind(("127.0.0.1", port))
            sock.settimeout(3)

            def read():
                try:
                    while True:
                        got.append(sock.recv(4000))
                except OSError:
                    sock.close()

            self.thread = threading.Thread(target=read, daemon=True)
            self.thread.start()
            assert frame_flush.for_port(port) is not None, "the player finds it, as it does the relay's"
            self.port = port

        def close(self):
            pass

    clip = tmp_path / "clip.h265"
    clip.write_bytes(annexb([nal(19, 100), nal(1, 100), nal(1, 100)]))
    probe = dp.DecodeProbe(tmp_path / "probe.json", "1", player_factory=Listener, clip=clip)
    probe.maybeRun()
    player = probe._player
    player.thread.join(5)
    probe._finish()
    assert [len(p) for p in got if len(p) == 12 + 3] == [15, 15, 15], "one delimiter after each of the 3 frames"
    assert frame_flush.for_port(player.port) is None
