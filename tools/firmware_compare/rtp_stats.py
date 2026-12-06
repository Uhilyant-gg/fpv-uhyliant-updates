"""What a camera's pushed video (RTP over UDP, H.265) looks like at the receiver: loss, jitter, bitrate steadiness,
frames, key frames, the time a requested key frame takes. Pure functions over (arrival seconds, packet bytes).

Also turns the packets back into an H.265 stream (Annex B), with or without a chosen set of packets dropped, so the
same recording can be decoded clean and damaged (compare.py measures how much a lost packet spoils the picture).
"""

from __future__ import annotations

import statistics
import struct

CLOCK = 90000  # RTP clock of video
START = b"\x00\x00\x00\x01"
AP, FU = 48, 49
IRAP = range(16, 22)  # BLA / IDR / CRA: a picture the decoder can start from


def parse(data: bytes) -> dict | None:
    """One RTP packet: seq, timestamp, marker, payload. None when it is not RTP version 2."""
    if len(data) < 12 or data[0] >> 6 != 2:
        return None
    first, second, seq, ts, ssrc = struct.unpack("!BBHII", data[:12])
    offset = 12 + 4 * (first & 0x0F)
    if first & 0x10:
        if len(data) < offset + 4:
            return None
        offset += 4 + 4 * struct.unpack("!H", data[offset + 2 : offset + 4])[0]
    end = len(data)
    if first & 0x20 and end > offset:
        end -= data[-1]
    if end <= offset:
        return None
    return {"seq": seq, "ts": ts, "marker": bool(second & 0x80), "ssrc": ssrc, "payload": data[offset:end]}


def nal_types(payload: bytes) -> list:
    """The H.265 NAL unit types a payload starts (an aggregate gives several; a fragment only on its first part)."""
    if len(payload) < 3:
        return []
    kind = (payload[0] >> 1) & 0x3F
    if kind == FU:
        return [payload[2] & 0x3F] if payload[2] & 0x80 else []
    if kind == AP:
        out, i = [], 2
        while i + 2 <= len(payload):
            size = struct.unpack("!H", payload[i : i + 2])[0]
            if size and i + 2 + size <= len(payload):
                out.append((payload[i + 2] >> 1) & 0x3F)
            i += 2 + size
        return out
    return [kind]


def is_key(payload: bytes) -> bool:
    return any(t in IRAP for t in nal_types(payload))


def _ordered(packets):
    """Parsed packets with arrival time, in sequence order (16-bit wrap handled), duplicates dropped."""
    out, seen, last = [], set(), None
    for arrival, data in packets:
        rtp = parse(data)
        if rtp is None:
            continue
        # Each number next to the one before it (16-bit wrap either way): order of arrival does not matter.
        full = rtp["seq"] if last is None else last + ((rtp["seq"] - last + 0x8000) & 0xFFFF) - 0x8000
        last = full
        if full in seen:
            continue
        seen.add(full)
        rtp.update(full=full, arrival=arrival, size=len(data))
        out.append(rtp)
    out.sort(key=lambda p: p["full"])
    return out


def summary(packets, *, requests=()) -> dict:
    """Figures of one recording. ``requests``: times key frames were asked for (same clock as arrivals)."""
    rtp = _ordered(packets)
    if not rtp:
        return {"packets": 0}
    expected = rtp[-1]["full"] - rtp[0]["full"] + 1
    lost = expected - len(rtp)
    t0 = min(p["arrival"] for p in rtp)
    span = max(p["arrival"] for p in rtp) - t0
    seconds = max(1, int(span))
    per_second = [0] * seconds
    for p in rtp:
        index = min(int(p["arrival"] - t0), seconds - 1)
        per_second[index] += p["size"] * 8
    kbps = [b / 1000 for b in per_second]
    # Interarrival jitter (RFC 3550), in ms.
    jitter, prev = 0.0, None
    for p in sorted(rtp, key=lambda p: p["arrival"]):
        if prev is not None:
            d = (p["arrival"] - prev["arrival"]) - ((p["ts"] - prev["ts"]) & 0xFFFFFFFF) / CLOCK
            if abs(d) < 5:
                jitter += (abs(d) - jitter) / 16
        prev = p
    # Frames by timestamp: size, first arrival, key or not.
    frames = {}
    for p in rtp:
        f = frames.setdefault(p["ts"], {"bytes": 0, "arrival": p["arrival"], "key": False})
        f["bytes"] += p["size"]
        f["arrival"] = min(f["arrival"], p["arrival"])
        f["key"] = f["key"] or is_key(p["payload"])
    sizes = [f["bytes"] for f in frames.values()]
    keys = sorted(f["arrival"] for f in frames.values() if f["key"])
    gaps = [b - a for a, b in zip(keys, keys[1:])]
    answers = []
    for asked in requests:
        after = [k - asked for k in keys if k >= asked]
        answers.append(round(after[0] * 1000) if after else None)
    mean_kbps = statistics.fmean(kbps)
    out = {
        "packets": len(rtp),
        "lost": lost,
        "lossPct": round(100 * lost / expected, 2),
        "seconds": round(span, 1),
        "kbps": round(mean_kbps),
        "kbpsMin": round(min(kbps)),
        "kbpsMax": round(max(kbps)),
        "kbpsCv": round(statistics.pstdev(kbps) / mean_kbps, 3) if mean_kbps else None,
        "jitterMs": round(jitter * 1000, 2),
        "frames": len(frames),
        "fps": round(len(frames) / span, 1) if span else None,
        "frameAvgBytes": round(statistics.fmean(sizes)),
        "framePeakToMean": round(max(sizes) / statistics.fmean(sizes), 2),
        "keyFrames": len(keys),
        "keyEveryS": round(statistics.fmean(gaps), 2) if gaps else None,
    }
    if requests:
        got = [a for a in answers if a is not None]
        out["keyAnswerMs"] = answers
        out["keyAnswerMedianMs"] = round(statistics.median(got)) if got else None
    return out


def frames(packets, drop=frozenset()) -> list:
    """Each picture's H.265 data (Annex B), in sequence order, one entry per RTP timestamp (b"" when nothing of it
    arrived). Packets whose index (in sequence order) is in ``drop`` are left out, and a fragmented NAL unit missing
    any part is left out whole (as a receiver would)."""
    out, order = {}, []
    frag, broken = None, False
    for index, p in enumerate(_ordered(packets)):
        if p["ts"] not in out:
            out[p["ts"]] = bytearray()
            order.append(p["ts"])
        buf = out[p["ts"]]
        payload = p["payload"]
        lost = index in drop
        kind = (payload[0] >> 1) & 0x3F
        if kind == FU:
            fu = payload[2]
            if fu & 0x80:  # start: rebuild the NAL header with the real type
                frag, broken = bytearray(((payload[0] & 0x81) | ((fu & 0x3F) << 1), payload[1])), False
            elif frag is None:
                continue
            broken = broken or lost
            if not lost:
                frag += payload[3:]
            if fu & 0x40:
                if not broken:
                    buf += START + frag
                frag = None
            continue
        if lost:
            continue
        if kind == AP:
            i = 2
            while i + 2 <= len(payload):
                size = struct.unpack("!H", payload[i : i + 2])[0]
                buf += START + payload[i + 2 : i + 2 + size]
                i += 2 + size
        else:
            buf += START + payload
    return [bytes(out[ts]) for ts in order]


def annexb(packets, drop=frozenset()) -> bytes:
    """The whole H.265 stream (Annex B), see frames()."""
    return b"".join(frames(packets, drop))


def drop_pattern(count: int, percent: float, seed: int = 1) -> frozenset:
    """Which packet indexes to drop for a loss of ``percent``: the same for every camera (fixed seed), scattered."""
    import random

    rnd = random.Random(seed)
    return frozenset(i for i in range(count) if rnd.random() * 100 < percent)
