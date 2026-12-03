"""The tapped RTP broadcast: publishing pushed camera packets without decoding."""

import base64
import time

import rtp_broadcast as rb

SPS = bytes([0x67, 0x42, 0xC0, 0x1F])
PPS = bytes([0x68, 0xCE, 0x38, 0x80])
VPS = bytes([0x40, 0x01, 0x0C])
SPS_HEVC = bytes([0x42, 0x01, 0x01])
PPS_HEVC = bytes([0x44, 0x01, 0xC0])


def header(payload_type=96, marker=False):
    return bytes([0x80, payload_type | (0x80 if marker else 0x00), 0x12, 0x34, 0, 0, 0, 1, 0x11, 0x22, 0x33, 0x44])


def packet(payload_type=96, payload=b'frame-bytes'):
    return header(payload_type) + payload


def h264_sets(payload_type=96):
    body = bytes([24]) + len(SPS).to_bytes(2, 'big') + SPS + len(PPS).to_bytes(2, 'big') + PPS
    return header(payload_type) + body


def h265_sets(payload_type=97):
    body = bytes([48 << 1, 0x01]) + b''.join(len(nal).to_bytes(2, 'big') + nal for nal in (VPS, SPS_HEVC, PPS_HEVC))
    return header(payload_type) + body


class FakePublisher:
    def __init__(self, info, ok=True, error=None):
        self.info = info
        self.ok = ok
        self.error = error
        self.opened = False
        self.closed = False
        self.sent = []

    def open(self):
        self.opened = True
        if self.error is not None:
            raise self.error
        return self.ok

    def send(self, data):
        self.sent.append(data)

    def close(self):
        self.closed = True


def tap(publisher, codec='h264', destination='rtsp://example.test/live'):
    created = []

    def factory(url, info):
        created.append((url, info))
        return publisher

    instance = rb.RtpTapTransport(destination, codec=codec, publisher_factory=factory)
    instance.created = created
    return instance


def wait_live(instance, timeout=1.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if instance.snapshot()['state'] == 'live':
            return True
        time.sleep(0.01)
    return False


def test_start_needs_a_known_codec():
    instance = tap(FakePublisher({}), codec='')
    assert instance.start() is False
    assert instance.snapshot()['state'] == 'error'
    assert instance.snapshot()['reasonCode'] == 'unsupported-codec'


def test_unknown_codec_names_are_understood():
    assert rb.RtpTapTransport('rtsp://x/live', codec='HEVC').codec == 'h265'
    assert rb.RtpTapTransport('rtsp://x/live', codec='avc').codec == 'h264'
    assert rb.RtpTapTransport('rtsp://x/live', codec='mystery').codec == ''


def test_only_rtsp_destinations_are_accepted():
    for destination in ('srt://host:9000', 'http://host/live', ''):
        try:
            rb.RtpTapTransport(destination, codec='h265')
        except ValueError as exc:
            assert str(exc) == 'destination-invalid'
        else:
            raise AssertionError(destination)


def test_the_parameter_sets_open_the_publisher_with_their_payload_type():
    publisher = FakePublisher({})
    instance = tap(publisher)
    assert instance.start() is True
    assert instance.send(h264_sets(96)) is True
    assert wait_live(instance)
    url, info = instance.created[0]
    assert url == 'rtsp://example.test/live'
    assert info['codec'] == 'h264' and info['payloadType'] == 96
    assert info['fmtp']['packetization-mode'] == '1'
    assert info['fmtp']['sprop-parameter-sets'] == base64.b64encode(SPS).decode() + ',' + base64.b64encode(PPS).decode()
    assert publisher.sent == [h264_sets(96)], 'the packets that described the stream are published too'


def test_h265_announces_its_own_parameter_sets():
    publisher = FakePublisher({})
    instance = tap(publisher, codec='h265')
    instance.start()
    instance.send(h265_sets(97))
    assert wait_live(instance)
    info = instance.created[0][1]
    assert info['payloadType'] == 97
    assert info['fmtp'] == {
        'sprop-vps': base64.b64encode(VPS).decode(),
        'sprop-sps': base64.b64encode(SPS_HEVC).decode(),
        'sprop-pps': base64.b64encode(PPS_HEVC).decode(),
    }


def test_an_h264_stream_without_parameter_sets_is_opened_after_a_short_wait():
    publisher = FakePublisher({})
    instance = tap(publisher)
    instance.start()
    assert instance.send(packet(96)) is True
    deadline = time.monotonic() + 3.0
    while time.monotonic() < deadline and instance.snapshot()['state'] != 'live':
        time.sleep(0.05)
        instance.send(packet(96))
    assert instance.snapshot()['state'] == 'live'
    assert publisher.opened is True


def test_packets_of_another_payload_type_are_ignored():
    publisher = FakePublisher({})
    instance = tap(publisher)
    instance.start()
    instance.send(h264_sets(96))
    assert wait_live(instance)
    assert instance.send(packet(97)) is False
    assert publisher.sent == [h264_sets(96)]


def test_non_rtp_traffic_is_ignored():
    publisher = FakePublisher({})
    instance = tap(publisher)
    instance.start()
    assert instance.send(b'not rtp at all') is False
    assert instance.send(b'') is False
    assert instance.created == []


def test_a_refused_publish_is_reported_plainly():
    instance = tap(FakePublisher({}, ok=False))
    instance.start()
    instance.send(h264_sets(96))
    deadline = time.monotonic() + 1.0
    while time.monotonic() < deadline and instance.snapshot()['state'] != 'error':
        time.sleep(0.01)
    assert instance.snapshot()['reasonCode'] == 'destination-refused'


def test_a_transport_error_keeps_its_code():
    error = RuntimeError('transport failed')
    error.code = 'destination-unreachable'
    instance = tap(FakePublisher({}, error=error))
    instance.start()
    instance.send(h264_sets(96))
    deadline = time.monotonic() + 1.0
    while time.monotonic() < deadline and instance.snapshot()['state'] != 'error':
        time.sleep(0.01)
    assert instance.snapshot()['reasonCode'] == 'destination-unreachable'


def test_stop_closes_the_publisher_and_refuses_more_packets():
    publisher = FakePublisher({})
    instance = tap(publisher)
    instance.start()
    instance.send(h264_sets(96))
    assert wait_live(instance)
    instance.stop()
    assert publisher.closed is True
    assert instance.snapshot()['state'] == 'stopped'
    assert instance.send(packet(96)) is False


def test_counters_grow_only_with_published_packets():
    publisher = FakePublisher({})
    instance = tap(publisher)
    instance.start()
    assert instance.snapshot()['packets'] == 0 and instance.snapshot()['bitrateKbps'] == 0
    instance.send(h264_sets(96))
    assert wait_live(instance)
    instance.send(packet(96, b'x' * 1000))
    assert instance.snapshot()['packets'] == 2
    assert instance.snapshot()['bytes'] >= 1000


def test_buffered_packets_go_out_first_and_in_order():
    """A packet arriving while the buffer is being written must not overtake it (it did: CI run 47116181454)."""
    import threading

    started, release = threading.Event(), threading.Event()

    class SlowPublisher(FakePublisher):
        def send(self, data):
            if not self.sent:
                started.set()
                release.wait(2)
            super().send(data)

    publisher = SlowPublisher({})
    instance = tap(publisher)
    instance.start()
    first = h264_sets(96)
    instance.send(first)
    assert started.wait(2), 'the buffered packet is being written'
    assert instance.snapshot()['state'] != 'live', 'not live before the buffer is out'
    late = packet(96, b'late')
    instance.send(late)
    release.set()
    assert wait_live(instance)
    assert publisher.sent == [first, late]
    assert instance.snapshot()['packets'] == 2
