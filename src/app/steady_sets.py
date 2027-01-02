"""The camera's frame rate in the stream's own header never starts the decoder anew.

A camera whose frame rate was changed in flight («Авто», a preset) writes the new rate into its H.265 parameter sets at
the end of its GOP, and with intra refresh the picture there is no full one (our firmware, seen on the drone 2027-01-01:
30 s after a change, the sets byte for byte the same but for the rate). FFmpeg takes any changed set for a new stream: the
video card's decoder opens again (~170 ms) without the pictures before, and every following one is «corrupt» until the
station has asked for a full frame. The rate there is a note only: nothing is decoded by it and the station shows the
frames by their RTP time. So while that is the only difference, the decoder keeps getting the sets it already has.
Any other difference goes through as it came, and so does everything here that fails.
"""

from __future__ import annotations

VPS, SPS, PPS = 32, 33, 34
BEFORE_PICTURE = range(32, 41)  # parameter sets, the delimiter, SEI: what may stand before a picture's first piece
HEAD_BYTES = 2048  # the sets stand at a packet's beginning


def leading(data: bytes) -> list[tuple[int, int, int]]:
    """[(type, start, end)] of the whole NAL units that stand before the picture itself (Annex B)."""
    found, at = [], data.find(b"\0\0\1")
    while 0 <= at and at + 3 < len(data):
        start = at + 3
        kind = (data[start] >> 1) & 0x3F
        if kind not in BEFORE_PICTURE:
            break
        at = data.find(b"\0\0\1", start)
        if at < 0:
            break  # cut by HEAD_BYTES, or nothing comes after it
        end = at
        while end > start and data[end - 1] == 0:  # the longer start code and the filler
            end -= 1
        found.append((kind, start, end))
    return found


class SteadySets:
    def __init__(self, stream):
        self._stream = stream
        self._vps = self._sps = self._plain = None  # as the decoder has them; the last one without the rate
        extradata = bytes(stream.codec_context.extradata or b"")
        for kind, start, end in leading(extradata + b"\0\0\1\0"):
            if kind == VPS:
                self._vps = extradata[start:end]
            elif kind == SPS:
                self._sps = extradata[start:end]

    def _without_rate(self, vps, sps):
        """Both sets with the same made-up rate (FFmpeg's own reader and writer of them)."""
        import av
        from av.bitstream import BitStreamFilterContext

        rewrite = BitStreamFilterContext("hevc_metadata=tick_rate=25", self._stream)
        return b"".join(bytes(p) for p in rewrite.filter(av.Packet(b"\0\0\0\1" + vps + b"\0\0\0\1" + sps)))

    def packet(self, packet):
        """The packet for the decoder: the same one, or a copy with the sets the decoder already has."""
        data = bytes(memoryview(packet)[:HEAD_BYTES]) if packet.size else b""
        units = leading(data)
        if not any(kind == SPS for kind, _, _ in units):
            return packet
        pieces, done, vps = [], 0, None
        for kind, start, end in units:
            if kind == VPS:
                vps = (start, end)
            elif kind == SPS:
                new_vps = data[vps[0] : vps[1]] if vps else self._vps
                if self._only_rate(new_vps, data[start:end]):
                    if vps:
                        pieces += [data[done : vps[0]], self._vps]
                        done = vps[1]
                    pieces += [data[done:start], self._sps]
                    done = end
                else:
                    self._vps, self._sps, self._plain = new_vps, data[start:end], None
                vps = None
        if not pieces:
            return packet
        return self._copy(packet, b"".join(pieces) + bytes(memoryview(packet)[done:]))

    def _only_rate(self, vps, sps) -> bool:
        """These sets are not the decoder's and differ from them in the frame rate alone."""
        if (vps, sps) == (self._vps, self._sps) or not (vps and self._vps and self._sps):
            return False
        try:
            self._plain = self._plain or self._without_rate(self._vps, self._sps)
            return bool(self._plain) and self._without_rate(vps, sps) == self._plain
        except Exception:  # noqa: BLE001 - sets FFmpeg cannot read: the decoder gets them as they came
            return False

    @staticmethod
    def _copy(packet, data):
        import av

        new = av.Packet(data)
        if packet.stream is not None:
            new.stream = packet.stream
        new.time_base = packet.time_base
        new.pts, new.dts, new.duration = packet.pts, packet.dts, packet.duration
        new.is_keyframe = packet.is_keyframe
        return new


def steady(packets, stream):
    """The demuxer's packets on their way to the decoder."""
    try:
        sets = SteadySets(stream) if stream.codec_context.name == "hevc" else None
    except Exception:  # noqa: BLE001 - the old way
        sets = None
    for packet in packets:
        if sets is not None:
            try:
                packet = sets.packet(packet)
            except Exception:  # noqa: BLE001 - a doubt gives the decoder what came
                pass
        yield packet
