"""Broadcasting clean camera video when the camera pushes it ("Static IP" / Starlink).

In that mode there is no RTSP address on the camera to pull: the camera sends RTP to the pilot's PC
and the station relays those packets to its player. The broadcast taps the same packets and
publishes them to the pilot's RTSP server, so what goes on air is still the camera's own picture,
without decoding or re-encoding, and the station works with any camera connection.

There is no SDP from the camera here, so the station builds its own from the stream itself: the
first packets are read for the RTP payload type and the codec's parameter sets (H.264 SPS/PPS,
H.265 VPS/SPS/PPS). Those go into the ANNOUNCE, because a media server and its readers need them
before they can decode anything; the packets are held meanwhile and published as soon as the
description is complete (or after a short wait, if a camera never repeats them).
"""

from __future__ import annotations

import base64
import threading
import time

import rtsp_publish
from push_video import rtp_payload_type

CODECS = {'h264': 'h264', 'avc': 'h264', 'h265': 'h265', 'hevc': 'h265'}
MAX_BUFFERED = 300
OPEN_WAIT_S = 2.0

H264_SPS, H264_PPS = 7, 8
H265_VPS, H265_SPS, H265_PPS = 32, 33, 34


def _rtp_payload(packet):
    """The RTP payload of one packet, or None when it is not RTP version 2."""
    if len(packet) < 12 or packet[0] >> 6 != 2:
        return None
    offset = 12 + (packet[0] & 0x0F) * 4
    if packet[0] & 0x10:
        if len(packet) < offset + 4:
            return None
        offset += 4 + int.from_bytes(packet[offset + 2 : offset + 4], 'big')
    if len(packet) <= offset:
        return None
    return packet[offset:]


class _Sets:
    """The parameter sets a reader needs before it can decode: H.264 SPS/PPS or H.265 VPS/SPS/PPS."""

    def __init__(self, codec):
        self.codec = codec
        self.found = {}
        self._fragment = None

    def required(self):
        return (H264_SPS, H264_PPS) if self.codec == 'h264' else (H265_VPS, H265_SPS, H265_PPS)

    def ready(self):
        return all(kind in self.found for kind in self.required())

    def feed(self, packet):
        payload = _rtp_payload(packet)
        if not payload:
            return
        if self.codec == 'h264':
            self._feed_h264(payload)
        else:
            self._feed_h265(payload)

    def _store(self, kind, nal):
        if kind in self.required() and kind not in self.found:
            self.found[kind] = bytes(nal)

    def _feed_h264(self, payload):
        nal_type = payload[0] & 0x1F
        if nal_type in (H264_SPS, H264_PPS):
            self._store(nal_type, payload)
        elif nal_type == 24:  # STAP-A
            index = 1
            while index + 2 <= len(payload):
                size = int.from_bytes(payload[index : index + 2], 'big')
                nal = payload[index + 2 : index + 2 + size]
                index += 2 + size
                if nal:
                    self._store(nal[0] & 0x1F, nal)
        elif nal_type == 28:  # FU-A: a parameter set is small, so only a start of one matters
            if len(payload) < 2:
                return
            header = payload[1]
            kind = header & 0x1F
            if header & 0x80:  # start of a fragmented NAL
                self._fragment = [kind, bytearray([(payload[0] & 0xE0) | kind])]
                self._fragment[1] += payload[2:]
            elif self._fragment is not None and self._fragment[0] == kind:
                self._fragment[1] += payload[2:]
            if header & 0x40 and self._fragment is not None:  # end
                kind, nal = self._fragment
                self._fragment = None
                self._store(kind, nal)

    def _feed_h265(self, payload):
        if len(payload) < 2:
            return
        nal_type = (payload[0] >> 1) & 0x3F
        if nal_type in (H265_VPS, H265_SPS, H265_PPS):
            self._store(nal_type, payload)
        elif nal_type == 48:  # aggregation packet
            index = 2
            while index + 2 <= len(payload):
                size = int.from_bytes(payload[index : index + 2], 'big')
                nal = payload[index + 2 : index + 2 + size]
                index += 2 + size
                if len(nal) >= 2:
                    self._store((nal[0] >> 1) & 0x3F, nal)
        elif nal_type == 49 and len(payload) >= 3:  # fragmentation unit
            header = payload[2]
            kind = header & 0x3F
            if header & 0x80:
                self._fragment = [kind, bytearray(payload[:2:])]
                self._fragment[1][0] = (payload[0] & 0x81) | (kind << 1)
                self._fragment[1] += payload[3:]
            elif self._fragment is not None and self._fragment[0] == kind:
                self._fragment[1] += payload[3:]
            if header & 0x40 and self._fragment is not None:
                kind, nal = self._fragment
                self._fragment = None
                self._store(kind, nal)

    def fmtp(self):
        if self.codec == 'h264':
            sps, pps = self.found.get(H264_SPS), self.found.get(H264_PPS)
            if sps and pps:
                return {
                    'packetization-mode': '1',
                    'sprop-parameter-sets': base64.b64encode(sps).decode() + ',' + base64.b64encode(pps).decode(),
                }
            return {'packetization-mode': '1'}
        names = {H265_VPS: 'sprop-vps', H265_SPS: 'sprop-sps', H265_PPS: 'sprop-pps'}
        values = {
            name: base64.b64encode(self.found[kind]).decode() for kind, name in names.items() if kind in self.found
        }
        return values


class RtpTapTransport:
    """One RTSP publisher fed with the RTP packets of the station's relay."""

    def __init__(
        self,
        destination,
        codec='h265',
        timeout=5.0,
        clock=time.monotonic,
        publisher_factory=None,
    ):
        self.destination = str(destination or '').strip()
        if not self.destination.lower().startswith(('rtsp://', 'rtsps://')):
            raise ValueError('destination-invalid')
        self.codec = CODECS.get(str(codec or '').strip().lower(), '')
        self._timeout = timeout
        self._clock = clock
        self._factory = publisher_factory or self._default_publisher
        self._publisher = None
        self._state = 'connecting'
        self._reason = ''
        self._payload_type = 0
        self._opening = False
        self._buffer = []
        self._sets = _Sets(self.codec or 'h264')
        self._first_at = None
        self._started = None
        self._packets = 0
        self._sent_bytes = 0
        self._lock = threading.Lock()

    @staticmethod
    def _default_publisher(url, info):
        return rtsp_publish.RtspPublisher(url, info)

    def start(self):
        if not self.codec:
            self._state, self._reason = 'error', 'unsupported-codec'
            return False
        self._state, self._reason = 'connecting', ''
        return True

    def send(self, packet):
        """One RTP packet from the relay; False when it is not video we can publish."""
        if self._state not in ('connecting', 'live') or not packet:
            return False
        payload_type = rtp_payload_type(packet)
        if payload_type is None:
            return False
        with self._lock:
            if self._publisher is not None:
                if payload_type != self._payload_type:
                    return False
                publisher = self._publisher
            else:
                if self._opening and payload_type != self._payload_type:
                    return False
                if not self._opening:
                    self._payload_type = payload_type
                    if self._first_at is None:
                        self._first_at = self._clock()
                if len(self._buffer) < MAX_BUFFERED:
                    self._buffer.append(packet)
                    self._sets.feed(packet)
                ready = self._sets.ready() or (
                    self._first_at is not None and self._clock() - self._first_at >= OPEN_WAIT_S
                )
                if ready and not self._opening:
                    self._opening = True
                    threading.Thread(target=self._open, args=(payload_type, self._sets.fmtp()), daemon=True).start()
                return True
        if payload_type != self._payload_type:
            return False
        return self._write(publisher, packet)

    def _open(self, payload_type, fmtp):
        info = {'codec': self.codec, 'payloadType': payload_type, 'clockRate': 90000, 'fmtp': fmtp, 'control': ''}
        try:
            publisher = self._factory(self.destination, info)
            opened = bool(publisher.open())
        except Exception as exc:
            self._fail(str(getattr(exc, 'code', '') or 'destination-failed'))
            return
        if not opened:
            self._fail('destination-refused')
            return
        # The buffered packets go first, in order: packets that arrive meanwhile join the buffer, and only
        # once it is empty do new packets go straight to the publisher (they overtook the buffer before).
        while True:
            with self._lock:
                buffered, self._buffer = self._buffer, []
                if not buffered:
                    self._publisher = publisher
                    self._payload_type = payload_type
                    self._state = 'live'
                    self._started = self._clock()
                    return
            for packet in buffered:
                if not self._write(publisher, packet):
                    return

    def _write(self, publisher, packet):
        try:
            publisher.send(packet)
        except Exception as exc:
            self._fail(str(getattr(exc, 'code', '') or 'destination-failed'))
            return False
        with self._lock:
            self._packets += 1
            self._sent_bytes += len(packet)
        return True

    def _fail(self, code):
        with self._lock:
            self._state, self._reason = 'error', code or 'destination-failed'
            self._buffer = []

    def snapshot(self):
        with self._lock:
            state, reason = self._state, self._reason
            packets, sent = self._packets, self._sent_bytes
            live_seconds = int(self._clock() - self._started) if self._started is not None else 0
        bitrate = int(sent * 8 / live_seconds / 1000) if live_seconds else 0
        return {
            'state': state,
            'reasonCode': reason,
            'packets': packets,
            'bytes': sent,
            'bitrateKbps': bitrate,
            'startedAt': self._started,
            'liveSeconds': live_seconds,
        }

    def stop(self):
        publisher, self._publisher = self._publisher, None
        with self._lock:
            self._state, self._buffer = 'stopped', []
        if publisher is not None:
            try:
                publisher.close()
            except Exception:
                pass
