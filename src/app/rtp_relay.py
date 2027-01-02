"""The station receives the camera's pushed RTP video itself and hands it to the player.

Passing the packets through costs well under a millisecond on the same PC, and in
return the station sees what the player cannot tell: whether packets arrive at all,
how many are lost, how unevenly they come, the real bitrate, and when the camera
restarted its stream (a new source id), so the video can be re-opened at once.

Spare packets (video_fec, owner 2026-12-05): the camera's agent sends them beside the video to the same port;
they never go to the player: the relay rebuilds lost packets from them first. Without spares every packet goes
on at once, as before; with them a packet behind a gap waits at most video_fec.WAIT_S.

Clean picture (owner, 2026-12-05, «А + Г»): the relay hands the player whole frames only. A frame with a gap
nobody could fill (no spare, nothing came late) is never passed on, and neither is anything after it until a
whole key frame: FFmpeg would draw the missing pieces from old pictures (smearing, colour blocks) and show
them, never saying so. The screen keeps the last clean frame meanwhile (a short «⏸ втрати» mark), the station
asks the camera for a key frame at once (DAMAGE listener → key_frame), and after FREEZE_MAX_S without one the
frames go on as before (the decoder's own timeout must never close the video). Holding a frame until its
last packet costs nothing: the decoder cannot start a frame before that either.

Intra refresh (owner, 2026-12-07: the best option for the 1 Hz stutter): our firmware sends no periodic full
frames; a stripe of intra blocks sweeps the picture instead (the «wave», set_refresh: how many frames it takes),
and a full frame comes only when the station asks. The gate then hands the player every frame, broken ones too,
and the screen waits from the broken one until a whole full frame (DisplayHold matches the player's frames to the
hidden ones; FFmpeg is told to hand them out at all, low_latency_player.OUTPUT_CORRUPT), at most FREEZE_MAX_S.
The wave does NOT heal a broken picture (owner's drone, 2026-12-09: the smear stayed 10 minutes and went only at a
preset switch, i.e. at a full frame; x265 offline never healed either), so after any damage the camera is asked for
a full frame at once and every KEY_ASK_S until a whole one came (KEY_ASK_MAX_S at most): one request lost, or its
answer lost on the way, never leaves the picture smeared.

Damage nobody counted (owner's drone 2026-12-10, 2.1.14 on a LAN: a grey washed-out «haze» with smeared blocks for
many seconds at 0 % loss, gone only at a preset change): the decoder had lost a reference frame without any packet
missing on the way to the relay, and FFmpeg drew every following frame over its grey stand-in for it. FFmpeg marks
such frames «corrupt»; the player now tells the relay about every decoded frame (decoder_frame): a corrupt one is
never shown (≤ CORRUPT_HIDE_MAX_S, «⏸ втрати» meanwhile), and the camera is asked for a full frame at once and every
KEY_ASK_S, as after a lost packet (key_frame asks Waybeam more firmly when that brings nothing).

Sound (owner, 2026-12-09: the camera's microphone is mandatory): our firmware's Waybeam sends Opus (RTP type 98) in
the video's own stream; the relay hands those packets to ``on_audio`` (camera_audio) at once and keeps them out of the
video's figures, spares and gate.

The USB camera's second stream (owner, 2026-12-16: its own window instead of a picture-in-picture the camera
composes): our firmware sends its H.265 as RTP type 99 to the NEXT port (the video's + 1, ``THERMAL_PORT_STEP``) from a
socket of its own. The relay listens there too and hands those packets, from the camera's own address only, to
``on_thermal`` (camera_thermal). On the video's own port a type-99 packet is dropped: it was there once (a test camera
2026-12-16) and an older station took it for video — interleaved source ids, false losses, a broken picture.
"""

from __future__ import annotations

import array
import collections
import heapq
import errno
import socket
import struct
import threading
import time

import frame_flush
import stream_sync
import thread_start
import udp_probes
import video_fec

CLOCK_HZ = 90_000  # RTP video clock


def parse_rtp(data: bytes):
    """(sequence, timestamp, source id, payload type) of an RTP v2 packet, else None."""
    if len(data) < 12 or data[0] >> 6 != 2:
        return None
    _, marker_payload, seq, ts, ssrc = struct.unpack("!BBHII", data[:12])
    return seq, ts, ssrc, marker_payload & 0x7F


AUDIO_PT = 98  # Opus from the camera's microphone (our firmware: Waybeam sends it in the video's own stream)


def is_audio(data: bytes) -> bool:
    """An RTP v2 packet of the camera's microphone (type 98), not video."""
    return len(data) > 12 and data[0] >> 6 == 2 and data[1] & 0x7F == AUDIO_PT


THERMAL_PT = 99  # the USB camera's own H.265 (our firmware: on the video's port + THERMAL_PORT_STEP)
THERMAL_PORT_STEP = 1  # push ports go in steps of 2 (connections.BASE_PORT): the odd one after it is free


def is_thermal(data: bytes) -> bool:
    """An RTP v2 packet of the thermal camera's own stream (type 99), not the main video."""
    return len(data) > 12 and data[0] >> 6 == 2 and data[1] & 0x7F == THERMAL_PT


def is_side(data: bytes) -> bool:
    """Sound or the thermal stream: rides the video's port, never part of the main video."""
    return len(data) > 12 and data[0] >> 6 == 2 and data[1] & 0x7F in (AUDIO_PT, THERMAL_PT)


CODEC_NAMES = {"h265": "H.265", "h264": "H.264"}
# The RTP payload type the player's SDP names (push_video.CODECS): the relay hands the video on with exactly this type,
# whatever the camera used, so the SDP and the packets can never disagree (owner's drone, 2026-12-09: the SDP said 98,
# the camera's sound, and FFmpeg dropped every video packet: no picture for minutes).
FORWARD_PAYLOAD = {"h265": 97, "h264": 96}


def starts_keyframe(payload: bytes, codec: str) -> bool:
    """Whether this RTP payload begins a full (key) frame: IRAP for H.265, IDR for H.264."""
    if not payload:
        return False
    if codec == "h264":
        nal = payload[0] & 0x1F
        if nal == 28 and len(payload) > 1:  # FU-A: only its first fragment starts the frame
            return bool(payload[1] & 0x80) and (payload[1] & 0x1F) == 5
        return nal == 5
    if len(payload) < 2:
        return False
    nal = (payload[0] >> 1) & 0x3F
    if nal == 49 and len(payload) > 2:  # fragmentation unit
        return bool(payload[2] & 0x80) and 16 <= (payload[2] & 0x3F) <= 21
    return 16 <= nal <= 21


# The stream's parameter sets (owner's drone, 2026-12-09: no picture for 5 min after the player was opened again while
# the video kept coming): our firmware sends VPS/SPS/PPS only with a full frame, and with intra refresh a full frame
# comes only when asked. A decoder opened in the middle of the stream cannot decode anything without them, so the
# relay keeps the newest ones and the player's SDP carries them (push_video.with_parameter_sets).
PARAMETER_NALS = {"h265": {32: "vps", 33: "sps", 34: "pps"}, "h264": {7: "sps", 8: "pps"}}


def parameter_sets(payload: bytes, codec: str) -> dict:
    """{"vps"/"sps"/"pps": NAL bytes} carried by this RTP payload (a single NAL or an aggregation packet)."""
    names = PARAMETER_NALS.get(codec, PARAMETER_NALS["h265"])
    if not payload:
        return {}
    if codec == "h264":
        nal, header = payload[0] & 0x1F, 1
        aggregate = nal == 24  # STAP-A
    else:
        if len(payload) < 2:
            return {}
        nal, header = (payload[0] >> 1) & 0x3F, 2
        aggregate = nal == 48  # AP
    if not aggregate:
        return {names[nal]: bytes(payload)} if nal in names else {}
    found, at = {}, header
    while at + 2 <= len(payload):
        size = int.from_bytes(payload[at : at + 2], "big")
        unit = payload[at + 2 : at + 2 + size]
        at += 2 + size
        if not unit or len(unit) < size:
            break
        kind = (unit[0] & 0x1F) if codec == "h264" else (unit[0] >> 1) & 0x3F
        if kind in names:
            found[names[kind]] = bytes(unit)
    return found


SEQ_JUMP = video_fec.JUMP  # packets: ≈6 s of 4 Mbit/s video at once is no loss but a stream started again
# The camera's RTP clock against real time («Тести 2.1.2», «Мінімум» 10 к/с: «Відео приходить нерівно» at 54–57 ms
# though the frames came every 100 ms). Waybeam steps its RTP time by the SENSOR's frame (3000 ticks at 30 fps) for
# every frame it sends, so at 10 frames a second its clock runs at a third of real time and RFC 3550's jitter counts the
# missing 67 ms of every frame as unevenness. The rate is measured over the frames (from CLOCK_RATE_FROM_S, anchored
# anew every CLOCK_RATE_SPAN_S) and the jitter follows the camera's real clock; within CLOCK_RATE_SNAP of 1 it is 1.
CLOCK_RATE_FROM_S = 0.5
CLOCK_RATE_SPAN_S = 5.0
CLOCK_RATE_SNAP = 0.1
CLOCK_RATE_FINE_S = 2.0  # measured over this long, the rate is exact enough for the smoother's schedule


# The hole of an outage is not loss (Starlink flights of 2026-12-29: a handover cuts the video for 0.5–9 s, then the link is
# as good as before). Counted as loss it read 60–90 % in the second the video came back, and «Авто» on the camera gave up
# its quick way back for it. Not shorter: one lost frame at 10 a second is 0.2 s of silence already.
OUTAGE_GAP_S = 0.5
# Only after packets came this long without such a hole: when the video begins, and after another hole. A link that breaks
# every few seconds is a bad link: only its first hole is told apart, the rest is loss, so neither the pilot nor «Авто»
# reads 0 % there (review 2026-12-31: 1.1 s on, 0.6 s off = 34 % lost and 0 % said).
OUTAGE_AFTER_S = 1.0
OUTAGE_APART_S = 5.0
# The edges of an outage are not clean: a few packets queued before it, or overtaken, may come first when the link returns
# (what is missing within this time of the return is still the outage's), and one may stray through in the middle (packets
# for no longer than this end no outage). Only so many strays an outage, and only this long after it began: a link that has
# collapsed into short bursts loses packets, and «Авто» must hear of it at once (second review: 0 % for its first 10 s).
OUTAGE_EDGE_S = 0.1
OUTAGE_STRAYS = 2
OUTAGE_STRAY_S = 10.0


class Outages:
    """Tells the hole of an outage from the holes of a lossy link, packet by packet (both cameras' counters)."""

    def __init__(self):
        self._last = self._from = None  # the newest packet; the first one since the last silence
        self._needed = OUTAGE_AFTER_S  # packets must have come this long for a silence to be an outage
        self._began = None  # the last packet before the outage that this packet ends, or has just ended
        self._strays = 0  # bursts that came through in that outage

    def back_from(self, arrival: float) -> bool:
        """Packets missing right before this one were cut off by an outage, not lost."""
        last, self._last = self._last, arrival
        if last is None:
            self._from = arrival
            return False
        if arrival - last >= OUTAGE_GAP_S:
            came = last - self._from
            if came >= self._needed:
                self._began, self._strays = last, 0
            elif self._began is not None:
                self._strays += 1
                if came >= OUTAGE_EDGE_S or self._strays > OUTAGE_STRAYS or arrival - self._began > OUTAGE_STRAY_S:
                    self._began = None
            self._from, self._needed = arrival, OUTAGE_APART_S
        return self._began is not None and arrival - self._from < OUTAGE_EDGE_S


# An exact copy of a packet that came less than this ago is the network's (seen: 5.8-6.1 s). An older one is the source's own:
# a camera that started anew sends the same parameter sets under the same numbers.
COPY_AGE_S = 15.0
# Nothing but copies for this long, one number after another: no network repeats a stream so, the source itself plays the same
# packets again (a file). Longer than a pause of Starlink in which copies come in the places of the lost ones.
REPLAY_S = 2.0
REPLAY_STEP = 64  # numbers and...
REPLAY_GAP_S = 0.3  # ...seconds from one to the next at most


class Copies:
    """Knows a packet that has come already, to the last byte, whatever its age within one round of the numbers.

    Owner's bench 2027-01-02: ten packets were lost and exact copies of ones 5.8 s old came in their places (the camera, the
    router or the PC's Wi-Fi card, not known). Counted as arrived they hid the loss: 0 % on the screen, for «Авто» and for the
    spares while the picture stood for 412 ms; and a number thousands back looks like a stream begun again to everybody
    behind. So a copy goes no further than here. A packet that is only late never came before: it is not one."""

    def __init__(self, numbered: bool = True):
        self._numbered = (
            numbered  # False: packets without a number of their own (the spares), known by their hash alone
        )
        self._marks = self._came = None
        self._replay = None  # (since when, the last number, when it came) while nothing but copies comes
        self.dropped = 0

    def _slot(self, packet: bytes, mark: int) -> int:
        return (packet[2] << 8) | packet[3] if self._numbered else mark & 0xFFFF

    def knows(self, packet: bytes, now: float) -> bool:
        """The same question without taking note of the packet."""
        if self._marks is None or len(packet) < 12:
            return False
        mark = hash(packet)
        slot = self._slot(packet, mark)
        return self._marks[slot] == mark and now - self._came[slot] < COPY_AGE_S

    def again(self, packet: bytes, now: float) -> bool:
        if len(packet) < 12:
            return False
        if self._marks is None:
            self._marks = array.array("q", bytes(8 * 0x10000))  # by number: the hash of the last packet under it...
            self._came = array.array("d", bytes(8 * 0x10000))  # ...and when it came
        mark = hash(packet)
        slot = self._slot(packet, mark)
        if self._marks[slot] == mark and now - self._came[slot] < COPY_AGE_S and not self._played_again(slot, now):
            self.dropped += 1
            return True
        self._marks[slot], self._came[slot], self._replay = mark, now, None
        return False

    def _played_again(self, seq: int, now: float) -> bool:
        if not self._numbered:
            return False
        since, last, at = self._replay or (now, seq, now)
        if (seq - last) & 0xFFFF > REPLAY_STEP or now - at > REPLAY_GAP_S:
            since = now
        self._replay = (since, seq, now)
        if now - since < REPLAY_S:
            return False
        self._marks = array.array("q", bytes(8 * 0x10000))  # all that follows is the stream
        return True


class RtpStats:
    """Counts one window (normally a second) at a time; jitter follows RFC 3550."""

    def __init__(self, codec: str = "h265"):
        self._codec = codec if codec in CODEC_NAMES else "h265"
        self._keyframes: list[float] = []
        self._ssrc = None
        self._max_seq = None
        self._newest_at = None  # when it came
        self._far_back = None  # the packet before this one, when it came from far behind (_began_far_back)
        self._jitter = 0.0
        self._transit = None
        self._last_at = None
        self._outages = Outages()
        # Frame sizes (payload bytes by RTP timestamp): a key frame much smaller than the ordinary ones is the
        # encoder starving it (Waybeam's qpDelta -12): the picture blurs once per key frame.
        self._frame_ts = None
        self._frame_bytes = 0
        self._frame_key = False
        self._key_sizes: list[int] = []
        self.frame_step = None  # RTP ticks from one frame to the next
        self._window_from = None  # when the current window started (the first one counts as a second)
        self._reset_window()
        self._restarted = False
        self._rebase = False
        self._scale = 1.0  # real 90 kHz ticks per camera tick (CLOCK_RATE_*)
        self.clock_rate = 1.0  # the same, kept exact for the smoother
        self._rate_ref = None  # (arrival, timestamp) of the frame the rate is measured from
        self._rate_ts = None

    def _follow_clock(self, ts, arrival):
        """The camera's clock rate from its frames' timestamps and arrivals (see CLOCK_RATE_FROM_S)."""
        if ts == self._rate_ts:
            return
        self._rate_ts = ts
        if self._rate_ref is None:
            self._rate_ref = (arrival, ts)
            return
        ref_at, ref_ts = self._rate_ref
        span, ticks = arrival - ref_at, (ts - ref_ts) & TS_MASK
        if span < CLOCK_RATE_FROM_S:
            return
        if 0 < ticks < CLOCK_HZ * 60 and span < 60:
            rate = span * CLOCK_HZ / ticks
            rate = 1.0 if abs(rate - 1) <= CLOCK_RATE_SNAP else max(0.25, min(8.0, rate))
            if abs(rate - self._scale) > CLOCK_RATE_SNAP * self._scale:
                # Another clock (or the first measure): what was counted with the old one is no unevenness.
                self._scale, self._jitter, self._transit = rate, 0.0, None
                self.clock_rate = rate
            elif span >= CLOCK_RATE_FINE_S:
                self.clock_rate = rate
        if span >= CLOCK_RATE_SPAN_S or not 0 < ticks < CLOCK_HZ * 60:
            self._rate_ref = (arrival, ts)

    def path_changed(self):
        """The video now comes from another address (our camera switched from WireGuard to the LAN, or back): the
        packets lost at that moment are the switch, not the link (owner's camera, 2026-12-08: «втрачається до 15 %»
        right after an update while the camera moved from the tunnel to the LAN). Counted afresh from the next one."""
        self._rebase = True

    def _reset_window(self):
        self._sizes: list[int] = []
        self._packets = 0
        self._bytes = 0
        self._expected = 0
        self._cut = 0  # packets missing in the hole of an outage: told apart, not loss
        self._restarted = False

    def _began_far_back(self, seq, arrival) -> int:
        """Numbers far behind the newest one that go on from there, and nothing newer for OUTAGE_GAP_S: the stream itself is
        there now. So it is when more than half of the 16-bit round went by unheard (the drone handed to another station
        for two minutes and given back: 2 % of loss read 0 % for minutes, review 2027-01-01) or the camera counts from its
        start again. Old packets while newer ones come are only late, however many (review of PR 1081: 66 % of loss that
        never was). One alone says nothing, the next has to follow it. The step between the two, 0 = no."""
        before, self._far_back = self._far_back, None
        behind = 0x8000 <= (seq - self._max_seq) & 0xFFFF <= 0x10000 - video_fec.JUMP_BACK
        if not behind or arrival - self._newest_at < OUTAGE_GAP_S:
            return 0
        step = 0 if before is None else (seq - before) & 0xFFFF
        if 0 < step < video_fec.JUMP_BACK:
            return step
        self._far_back = seq
        if before is None:
            self._expected += 1  # this packet; the next one adds the step from it
        return 0

    def feed(self, data: bytes, arrival: float):
        header = parse_rtp(data)
        if header is None:
            return
        seq, ts, ssrc, _ = header
        self._last_at = arrival
        back = self._outages.back_from(arrival)
        key = starts_keyframe(data[12 + 4 * (data[0] & 0x0F) :], self._codec)
        if key:
            self._keyframes = (self._keyframes + [arrival])[-6:]
        self._count_frame(ts, len(data) - 12 - 4 * (data[0] & 0x0F), key)
        self._packets += 1
        self._bytes += len(data)
        jump = self._max_seq is not None and SEQ_JUMP <= (seq - self._max_seq) & 0xFFFF < 0x8000
        anew = ssrc != self._ssrc or self._rebase or jump
        begun = 0 if anew else self._began_far_back(seq, arrival)
        if anew or begun:
            # A new stream (the encoder started again), a new path or a jump no real loss makes: not counted as loss.
            if self._ssrc is not None:
                self._restarted = True
            self._rebase = False
            self._ssrc = ssrc
            self._keyframes = self._keyframes[-1:] if self._keyframes and self._keyframes[-1] == arrival else []
            self._max_seq, self._newest_at = seq, arrival
            self._transit = None
            self._rate_ref = self._rate_ts = None
            self._far_back = None
            self._expected += begun or 1
            return
        delta = (seq - self._max_seq) & 0xFFFF
        if 0 < delta < 0x8000:  # newer packet; a late duplicate or reordering adds nothing
            self._expected += 1 if back else delta
            self._cut += delta - 1 if back else 0
            self._max_seq, self._newest_at = seq, arrival
        self._follow_clock(ts, arrival)
        transit = arrival * CLOCK_HZ - ts * self._scale
        if self._transit is not None:
            d = abs(transit - self._transit)
            if d < CLOCK_HZ * 10:  # ignore timestamp jumps
                self._jitter += (d - self._jitter) / 16
        self._transit = transit

    def _count_frame(self, ts, size, key):
        if ts != self._frame_ts:
            if self._frame_ts is not None and self._frame_bytes:
                if self._frame_key:
                    self._key_sizes = (self._key_sizes + [self._frame_bytes])[-4:]
                elif len(self._sizes) < 1000:
                    self._sizes.append(self._frame_bytes)
            if self._frame_ts is not None and 0 < (ts - self._frame_ts) & TS_MASK < CLOCK_HZ:
                self.frame_step = (ts - self._frame_ts) & TS_MASK  # one frame in RTP ticks (1500 at 60 fps)
            self._frame_ts, self._frame_bytes, self._frame_key = ts, 0, False
        self._frame_bytes += max(0, size)
        self._frame_key = self._frame_key or key

    def _keyframe_interval(self):
        """Seconds between full frames: how long a re-opened player waits for a picture."""
        if len(self._keyframes) < 2:
            return None
        gaps = [b - a for a, b in zip(self._keyframes, self._keyframes[1:])]
        return round(sum(gaps) / len(gaps), 1)

    def window(self, now: float) -> dict:
        lost = max(0, self._expected - self._packets)
        result = {
            "packets": self._packets,
            "lossPct": round(100.0 * lost / self._expected, 1) if self._expected else 0.0,
            "cutPackets": self._cut,
            "jitterMs": round(self._jitter * 1000 / CLOCK_HZ, 1),
            # Per second of the window really counted: a late reader (the screen busy for a few seconds) must not
            # show several seconds' bytes as one (2.0.62 on our firmware: «26,1 Мбіт/с» at 4 Mbit/s).
            "kbps": round(self._bytes * 8 / 1000 / self._window_seconds(now)),
            "restarted": self._restarted,
            "lastPacketAge": round(now - self._last_at, 2) if self._last_at is not None else None,
            "codec": CODEC_NAMES[self._codec],
            "keyframeS": self._keyframe_interval(),
            "keyframeKb": round(sum(self._key_sizes) / len(self._key_sizes) / 1000, 1) if self._key_sizes else None,
            "frameKb": round(sum(self._sizes) / len(self._sizes) / 1000, 1) if self._sizes else None,
        }
        self._reset_window()
        self._window_from = now
        return result

    def _window_seconds(self, now: float) -> float:
        if self._window_from is None:
            return 1.0
        return max(0.25, now - self._window_from)


HELD_KEEP = 512  # how many hidden frames' timestamps the player can still ask about
# After damage (a broken frame, or a player opened again mid-stream) the camera is asked for a full frame this
# often until a whole one came: the request or the full frame itself may be lost (owner's drone, 2026-12-09: both
# requests fell into the camera's own start-up drops and the picture stayed smeared). Not longer than KEY_ASK_MAX_S
# (a camera that never answers: its own full frames come by then).
KEY_ASK_S = 0.5
KEY_ASK_MAX_S = 30.0
# No whole full frame since the stream began or the player opened (the first picture after «▶ Політ», owner's bench
# 2026-12-16: 2.5–2.8 s): asked this often, the picture is the only thing missing then (≈ one IDR's way there and back).
START_ASK_S = 0.2
JOIN_ASK_S = START_ASK_S
# A player opened again mid-stream (FrameGate.join): the screen waits for the full frame at most this long, then
# the picture goes on (the camera is still asked). One limit for both of the player's questions (_put): the relay's own
# hold and FFmpeg's «corrupt» mark. Up to 2.1.53 the second pause began where the first ended: 6 s, measured 2026-12-25.
JOIN_MAX_S = 3.0
TS_MASK = 0xFFFFFFFF
FREEZE_MAX_S = 1.5  # the longest the picture waits for a clean key frame (the player gives up at 2 s)
# The longest the screen keeps the last clean frame while the decoder hands out only «corrupt» ones (a lost reference
# nobody counted); then its pictures are shown again (never stuck), the camera still being asked.
CORRUPT_HIDE_MAX_S = 3.0
# A held picture is a pause only while packets come: none for this long = the link is lost (RtpRelay.paused).
PAUSE_NEEDS_PACKETS_S = 1.0
FLOW_GAP_S = 0.5  # no packet this long: the flow broke (flowing_s)
# A network error on the relay's socket (the adapter asleep, the network changed; audit 2.1.48 V7) never ends the video:
# it goes on after a moment, and after so many in a row the port is taken anew.
ERROR_PAUSE_S = 0.05
ERRORS_REBIND = 20
# Who wants to know that a frame was hidden (main.py: ask the active camera for a key frame); called with the
# relay, from the relay's thread.
DAMAGE = {"listener": None}


def _note_event(kind, text):
    """The black box: when the video's first packets and its first whole full frame came (the start's timing)."""
    try:
        import flight_recorder

        flight_recorder.event(kind, text)
    except Exception:  # noqa: BLE001 - a note, never a failure of the video
        pass


def _note_first_key(wanted, now):
    waited = "" if wanted is None else f" (чекали {max(0.0, now - wanted):.2f} с)"
    _note_event("video-key", "перший повний кадр дійшов" + waited)


class FrameGate:
    """Whole frames only; after a gap nothing until a whole key frame (at most FREEZE_MAX_S). With intra refresh
    (refresh_frames set) every frame goes on and the broken ones until a whole key frame are only noted. After any
    damage the camera is asked for a key frame until a whole one came (KEY_ASK_S, KEY_ASK_MAX_S)."""

    def __init__(self, codec="h265", clock=time.perf_counter, max_freeze_s=FREEZE_MAX_S):
        self._codec = codec if codec in CODEC_NAMES else "h265"
        self._clock = clock
        self.max_freeze_s = max_freeze_s
        self._frame: list = []  # [(packet, arrival)] of the frame being gathered
        self._ts = None
        self._ssrc = None
        self._bad = False
        self._last_seq = None
        self.frozen_since = None
        self._frozen_counted = None  # up to when the running pause is already in a window's frozenMs
        self.thawed_at = None  # when the last pause ended (the «⏸ втрати» mark stays a moment longer)
        self.refresh_frames = None  # intra refresh: frames one wave takes (None: the camera sends full frames)
        self._join_until = None  # a new decoder waits for a full frame until then (join)
        self._key_wanted = None  # since when a whole key frame is wanted (damage or join); None: none wanted
        self._key_asked = None
        self._held = collections.deque()
        self._held_set = set()
        self._clean = False  # a whole key frame reached the decoder since it opened (join) or the stream began
        # The player asked for this full frame and has not decoded anything yet: the frame may have passed while FFmpeg was
        # still opening (audit 2.1.48 V2), so the camera is asked until player_decodes().
        self._player_waits = False
        self.restarts = 0  # the camera's stream started again this many times (a new source id or a jump)
        # The player's new decoder waits for its first full frame since then (join); None: it had one, or the wait is over.
        self._joined_at = None
        self._packet_at = None  # the stream's last packet
        self._corrupt_since = None  # the decoder hands out only «corrupt» frames since then (decoder_frame)
        self._corrupt_until = 0.0  # and the screen waits for a clean one until then
        self._corrupt_counted = 0.0  # up to when that pause is in counts["frozenMs"]
        self.corrupt_runs = 0  # how many times that began (tests, the flight log)
        self._reset_window()

    def _reset_window(self):
        self.counts = {"hiddenFrames": 0, "freezes": 0, "frozenMs": 0.0}

    @property
    def frozen(self) -> bool:
        return self.frozen_since is not None

    def _frozen_ms(self, now) -> float:
        """Milliseconds of the running pause no window has counted yet. The pause's start (frozen_since) is never
        moved: FREEZE_MAX_S is measured from it (audit 2.1.37: window() moved it every second, so the cap never came)."""
        return (now - (self.frozen_since if self._frozen_counted is None else self._frozen_counted)) * 1000

    def _corrupt_pause(self, now) -> float:
        """Seconds of the corrupt run's pause not counted yet (the screen waits until _corrupt_until)."""
        end = min(now, self._corrupt_until)
        took = max(0.0, end - self._corrupt_counted)
        self._corrupt_counted = max(self._corrupt_counted, end)
        return took

    def corrupt_hidden(self, now) -> bool:
        """The screen keeps the last clean frame because the decoder hands out only corrupt ones (see decoder_frame)."""
        return self._corrupt_since is not None and now <= self._corrupt_until

    def decoder_frame(self, corrupt, now) -> tuple[bool, bool]:
        """The player decoded a frame (FFmpeg's own «corrupt» mark): (hide it, ask the camera for a full frame now).

        A corrupt frame without any gap the gate saw is a reference the decoder lost some other way (owner's drone
        2026-12-10: grey haze at 0 % loss until a preset change): treated as damage, like a lost packet. The first ones
        of a player that joined are no new damage: they wait only for what is left of the join's own limit."""
        joined, self._joined_at = self._joined_at, None
        if not corrupt:
            if self._corrupt_since is not None:
                if self.frozen_since is None:
                    self.counts["frozenMs"] += self._corrupt_pause(now) * 1000
                    self.thawed_at = now
                self._corrupt_since = None
            return False, False
        ask = False
        if self._corrupt_since is None:
            self._corrupt_since = self._corrupt_counted = now
            self._corrupt_until = now + CORRUPT_HIDE_MAX_S if joined is None else joined + JOIN_MAX_S
            self.corrupt_runs += 1
            if self.frozen_since is None and now <= self._corrupt_until:
                self.counts["freezes"] += 1
        if self._key_wanted is None:
            # At once (also when a full frame came and the decoder still hands out corrupt ones); the gate asks
            # again every KEY_ASK_S while it waits.
            self._key_wanted, self._key_asked = now, now
            ask = True
        hide = now <= self._corrupt_until
        if hide:
            self.counts["hiddenFrames"] += 1
        return hide, ask

    def window(self, now) -> dict:
        out = dict(self.counts)
        if self.frozen_since is not None:  # the running pause counts in its own second
            out["frozenMs"] += self._frozen_ms(now)
            self._frozen_counted = now
        elif self._corrupt_since is not None:
            out["frozenMs"] += self._corrupt_pause(now) * 1000
        out["frozenMs"] = round(out["frozenMs"])
        out["frozen"] = self.frozen
        self._reset_window()
        return out

    def feed(self, packet, arrival, now):
        """One packet in the camera's order (after the spares); returns (whole frames' packets, hidden: bool)."""
        header = parse_rtp(packet)
        seq, ts, ssrc, _ = header
        out, hidden = [], False
        joined, before, self._packet_at = self._joined_at, self._packet_at, now
        if joined is not None and (before is None or before <= joined) and now - joined > FLOW_GAP_S:
            # The first video since the join: the camera can answer only from here on. A pause later on, or a full frame
            # that takes long to come, moves nothing: the camera had its chance to answer.
            self._joined_at = now
        step = 0 if self._last_seq is None else _seq_after(seq, self._last_seq)
        if ssrc != self._ssrc or step >= SEQ_JUMP or step <= -video_fec.JUMP_BACK:
            # A new stream: whatever was gathered is dropped, the picture waits for nothing old.
            if self._ssrc is None and self._key_wanted is None and not self._clean:
                # The very first packets: no decoder has had a full frame yet, and our firmware sends one only when
                # asked. Asked from the first packet, not only when the player opens («Тести 2.1.13» item 10: 6 s
                # of video without a picture at the first connection).
                self._key_wanted, self._key_asked = now, None
            if self._ssrc is None:
                _note_event("video-first", "перші пакети відео")
            if self._ssrc is not None:
                # The camera started its stream again (restarted, power cycle in flight; owner's drone 2026-12-10):
                # the decoder needs a full frame of it, asked at once; the player is opened again (link_monitor).
                self.restarts += 1
                self.join(now)
            self._frame, self._ts, self._bad, self._ssrc = [], None, False, ssrc
            self._last_seq = None
        gap = self._last_seq is not None and _seq_after(seq, self._last_seq) != 1
        self._last_seq = seq
        if self._frame and ts != self._ts:
            # The last frame never got its last packet (lost marker): it ends here.
            got, h = self._finish(True if gap else self._bad, now)
            out += got
            hidden = hidden or h
        elif gap:
            self._bad = True
        if not self._frame:
            self._ts, self._bad = ts, gap
        self._frame.append((packet, arrival))
        if packet[1] & 0x80:  # marker: the frame's last packet
            got, h = self._finish(self._bad, now)
            out += got
            hidden = hidden or h
        return out, hidden

    def join(self, now, player=False):
        """A new decoder starts in the middle of the stream (the player opened again). It needs a full frame: the
        camera is asked for one at once and every KEY_ASK_S (feed's «hidden» answer; the first request may come
        before the player listens). With intra refresh the screen waits for it (the wave never cleans a decoder)
        and shows the decoder's pictures only when none came in JOIN_MAX_S: never stuck."""
        self._join_until = now + JOIN_MAX_S
        self._joined_at = now
        self._key_wanted, self._key_asked = now, None
        self._player_waits = self._player_waits or player
        self._clean = False
        self._corrupt_since = None  # a new decoder: its own corrupt frames start their own pause
        if self.refresh_frames and self.frozen_since is None:
            self.frozen_since = now
            self.counts["freezes"] += 1

    def player_decodes(self, now):
        """The player that joined has its first decoded frame: the full frame that passed did reach it."""
        self._player_waits = False
        if self._clean:
            self._key_wanted = self._key_asked = None

    def set_refresh(self, frames, now):
        """The camera's intra refresh became known (camera_refresh asks the agent, often seconds after the player
        opened). The player then lets the decoder hand out «corrupt» frames: while no whole key frame reached it since
        it opened, those are the grey haze of P-frames over nothing («Тести 2.1.13» item 10, ≈1 s at the first
        connection). So the screen waits for the full frame from now, as at a join (≤ JOIN_MAX_S, asked at once); a join
        that still waits keeps its own limit."""
        frames = frames if frames and frames > 0 else None
        was, self.refresh_frames = self.refresh_frames, frames
        if frames and not was and not self._clean:
            if self._join_until is None or now > self._join_until:
                self._join_until = now + JOIN_MAX_S
                self._joined_at = now
            if self._key_wanted is None:
                self._key_wanted = now
            self._key_asked = None
            if self.frozen_since is None:
                self.frozen_since = now
                self.counts["freezes"] += 1
            # The pause ends with the join's limit (_finish_healing measures it from its start), but only what is a pause
            # from now on is counted as one.
            if self._frozen_counted is None:
                self._frozen_counted = self.frozen_since
            self.frozen_since = min(self.frozen_since, self._join_until - JOIN_MAX_S)

    @property
    def joining(self) -> bool:
        return self._join_until is not None

    def key_wait_s(self, now) -> float:
        """How long a whole key frame has been wanted (0 when none is)."""
        return 0.0 if self._key_wanted is None else max(0.0, now - self._key_wanted)

    @property
    def wants_key(self) -> bool:
        """The picture is damaged and the camera is being asked for a whole key frame."""
        return self._key_wanted is not None

    def _ask_for_key(self, key, bad, now) -> bool:
        """True when the camera should be asked (again) for a key frame now."""
        if key and not bad:
            if not self._clean:
                _note_first_key(self._key_wanted, now)
            self._join_until = self._joined_at = None
            self._clean = True
            if self._player_waits and self._key_wanted is not None:
                self._key_asked = now  # it passed; whether the player got it is known in a moment
            else:
                self._key_wanted = self._key_asked = None
            return False
        if self._join_until is not None and now > self._join_until:
            self._join_until = None
            # The limit is over for a decoder that is behind too: its pictures from before it are held no longer.
            self._held.clear()
            self._held_set.clear()
        if bad and self._key_wanted is None:
            self._key_wanted, self._key_asked = now, None
        if self._key_wanted is None:
            return False
        if now - self._key_wanted > KEY_ASK_MAX_S:
            self._key_wanted = self._key_asked = None
            return False
        every = KEY_ASK_S if self._clean else START_ASK_S
        if self._key_asked is None or now - self._key_asked >= every:
            self._key_asked = now
            return True
        return False

    def hides(self, ts) -> bool:
        """The frame with this RTP timestamp went to the decoder only (intra refresh): never on the screen."""
        return ts in self._held_set

    def _hold(self, ts):
        self._held.append(ts)
        self._held_set.add(ts)
        while len(self._held) > HELD_KEEP:
            self._held_set.discard(self._held.popleft())

    def _thaw(self, now):
        self.counts["frozenMs"] += self._frozen_ms(now)
        self.frozen_since, self._frozen_counted, self.thawed_at = None, None, now

    def _finish_healing(self, frame, bad, key, now):
        """Intra refresh: every frame goes on; from a broken one until a whole key frame the screen waits."""
        ask = self._ask_for_key(key, bad, now)
        if bad:
            if self.frozen_since is None:
                self.frozen_since = now
                self.counts["freezes"] += 1
        elif self.frozen:
            if key or (not self.joining and now - self.frozen_since > self.max_freeze_s):
                self._thaw(now)
        if self.frozen:
            self.counts["hiddenFrames"] += 1
            self._hold(parse_rtp(frame[0][0])[1])
        return frame, bad or ask

    def _finish(self, bad, now):
        frame, self._frame, self._bad = self._frame, [], False
        key = any(starts_keyframe(p[12 + 4 * (p[0] & 0x0F) :], self._codec) for p, _ in frame)
        if self.refresh_frames:
            return self._finish_healing(frame, bad, key, now)
        # A new decoder (join) drops everything before a full frame by itself: the frames go on, the camera is asked.
        ask = self._ask_for_key(key, bad, now)
        if not bad and (not self.frozen or key):
            if self.frozen:
                self._thaw(now)
            return frame, ask
        if not bad and now - self.frozen_since > self.max_freeze_s:
            # No key frame came: the frames go on as before (the player must not time out).
            self._thaw(now)
            return frame, ask
        if self.frozen_since is None:
            self.frozen_since = now
            self.counts["freezes"] += 1
        self.counts["hiddenFrames"] += 1
        return [], True


def _seq_after(a: int, b: int) -> int:
    d = (a - b) & 0xFFFF
    return d - 0x10000 if d >= 0x8000 else d


# Smoothing: packets are released on the camera's own clock (RTP timestamps), a little
# later than they arrived, so uneven arrival does not reach the picture. The hold
# follows the measured unevenness and never exceeds this, keeping the whole delay
# from the camera to the screen within the 150 ms target.
SMOOTHING_MAX_MS = 40.0
RESYNC_LATE_S = 0.03


class Smoother:
    """When to hand each packet to the player."""

    def __init__(self, max_ms=SMOOTHING_MAX_MS):
        self.max_ms = max_ms
        self.delay_ms = 0.0
        self._base = None  # (arrival, rtp timestamp, source id)
        self._rate = 1.0  # real 90 kHz ticks per camera tick (RtpStats.clock_rate)
        self._last = None  # (ideal, rtp timestamp) of the newest packet
        self._least_late = None  # of the packets since the last set_rate

    def set_jitter(self, jitter_ms: float):
        self.delay_ms = max(0.0, min(self.max_ms, 2.0 * float(jitter_ms)))

    def set_rate(self, rate: float):
        """Every second. A camera whose clock runs slow (firmware before 99: half of real time at 30 frames of a 60-frame
        sensor) was «late» at every frame: one was held, the next was not, and the picture came twice as uneven as the
        link brought it. A measured rate is never quite exact: the schedule goes on from the newest packet and follows
        the quickest one of the last second."""
        if self._base is not None and self._last is not None and (rate != 1.0 or self._rate != 1.0):
            self._base = (self._last[0] + (self._least_late or 0.0), self._last[1], self._base[2])
        self._rate, self._least_late = rate, None

    def release_at(self, arrival: float, ts: int, ssrc: int) -> float:
        delay = self.delay_ms / 1000
        if self._base is None or self._base[2] != ssrc:
            self._base = (arrival, ts, ssrc)
        base_at, base_ts, _ = self._base
        offset = ((ts - base_ts + 0x80000000) & 0xFFFFFFFF) - 0x80000000
        ideal = base_at + offset * self._rate / CLOCK_HZ
        if arrival < ideal:
            # Earlier than the schedule: the first packet itself was late. The schedule follows the quickest
            # way through, else that first lateness stays as a hidden extra delay for the whole stream.
            self._base = (base_at - (ideal - arrival), base_ts, ssrc)
            ideal = arrival
        if arrival - (ideal + delay) > RESYNC_LATE_S or (ideal + delay) - arrival > delay + RESYNC_LATE_S:
            # The camera's clock and ours drifted apart, or a long gap: start again from here.
            self._base = (arrival, ts, ssrc)
            ideal = arrival
        self._last = (ideal, ts)
        late = arrival - ideal
        self._least_late = late if self._least_late is None else min(self._least_late, late)
        return max(arrival, ideal + delay)


PACER_SLICE_S = 0.05  # the pacer's longest sleep: a stop is seen within this


class _PacedSender:
    """Sends queued packets at their release time on its own thread."""

    def __init__(self, send, clock, sleep=time.sleep):
        self._send = send
        self._clock = clock
        self._sleep = sleep
        self._heap: list = []
        self._order = 0
        self._sending = False
        self._cv = threading.Condition()
        self._stopped = False
        self._thread = threading.Thread(target=self._run, name="rtp-pacer", daemon=True)
        thread_start.start(self._thread)

    def busy(self) -> bool:
        """Packets are still waiting: a new one must queue behind them, never overtake them."""
        with self._cv:
            return bool(self._heap) or self._sending

    def schedule(self, at: float, data: bytes):
        with self._cv:
            self._order += 1
            heapq.heappush(self._heap, (at, self._order, data))
            self._cv.notify()

    def _run(self):
        while True:
            with self._cv:
                while not self._stopped and not self._heap:
                    self._cv.wait()  # nothing queued: woken by schedule() at once, no timeout to round
                if self._stopped:
                    return
                wait = self._heap[0][0] - self._clock()
                if wait <= 0:
                    _, _, data = heapq.heappop(self._heap)
                    self._sending = True
            if wait > 0:
                # Code audit 2.1.26 (D2): a condition's timeout rounds up to Windows' 15.6-ms tick (~+8 ms per smoothed
                # packet); time.sleep is ~1 ms precise. A packet queued meanwhile is never due before this one
                # (RtpRelay._pass_on keeps the camera's order), so nothing is missed while sleeping.
                self._sleep(min(wait, PACER_SLICE_S))
                continue
            try:
                self._send(data)
            except Exception:  # noqa: BLE001 - one packet never ends the pacer
                pass
            finally:
                with self._cv:
                    self._sending = False

    def stop(self):
        with self._cv:
            self._stopped = True
            self._cv.notify()
        thread_start.join(self._thread, 1)


def plain_ip(address) -> str:
    """An IPv4 sender seen on the dual-stack socket as «::ffff:a.b.c.d» is a.b.c.d."""
    address = str(address or "")
    return address[7:] if address.startswith("::ffff:") else address


class SenderLock:
    """Only the camera's video is played (audit 2026-12-15, B3): the port is open to the LAN, Starlink and the group's
    tunnel, and anyone could send a fake or frozen picture into it.

    The first sender of RTP video is the camera; another address is taken only when it is one of the camera's own
    addresses (``expected``), when it carries the camera's own stream (same source id: the camera moved from the tunnel
    to the LAN or back, owner's «fast return»), or when the camera has been silent SWITCH_S (it restarted or changed
    network). Spares, sound and the thermal stream from another address never take the lock."""

    SWITCH_S = 0.3

    def __init__(self, expected=()):
        self.expected = {plain_ip(a) for a in expected if a}
        self.ip = None
        self.ssrc = None
        self.at = 0.0
        self.refused = 0

    def accept(self, ip, data, now) -> bool:
        ip = plain_ip(ip)
        rtp = None if data[:2] == video_fec.MAGIC else parse_rtp(data)
        video = rtp is not None and not is_side(data)
        if ip == self.ip or self.ip is None or now - self.at >= self.SWITCH_S or ip in self.expected:
            ok = True
        else:
            ok = video and rtp[2] == self.ssrc
        if not ok:
            self.refused += 1
            return False
        if video:
            self.ip, self.ssrc, self.at = ip, rtp[2], now
        elif ip == self.ip:
            self.at = now
        return True


class RtpRelay:
    """Listens on the camera's push port and forwards every packet to the player."""

    def __init__(
        self,
        listen_port: int,
        forward_port: int,
        codec: str = "h265",
        clock=time.perf_counter,
        sock=None,
        smoothing=True,
    ):
        self.listen_port = listen_port
        self._given_sock = sock  # already bound (the RTSP client's port): used as it is
        self.forward_port = forward_port
        # Optional: whoever needs the same packets (a broadcast of clean camera video).
        self.on_packet = None
        # Optional: the camera's microphone (Opus, RTP type 98 on the video's port; camera_audio).
        self.on_audio = None
        # Optional: the USB camera's own stream (H.265, RTP type 99 on the next port; camera_thermal). It answers in how
        # many seconds it wants to be called with None if nothing came till then (a packet kept for a late one).
        self.on_thermal = None
        # Optional: every packet from the camera as it came, with its arrival and the main video's codec ("" = unknown; link_recorder, a test day's tool): never waits.
        self.tape = None
        self._side = None  # the socket on the next port (the second stream)
        self._side_thread = None
        self.side_refused = 0  # packets on the next port not from the camera or not its stream
        self._clock = clock
        self._stats = RtpStats(codec)
        self._copies, self._side_copies, self._audio_copies = Copies(), Copies(), Copies()  # numbers of its own each
        self._spare_copies = Copies(numbered=False)
        # Pulled video had no smoothing before the station's own RTSP client: it keeps none (no added delay).
        self._smoother = Smoother() if smoothing else Smoother(max_ms=0.0)
        self._fec = video_fec.FecReceiver()
        self._gate = FrameGate(codec, clock=clock)
        self.errors = 0  # packets whose handling failed (skipped; the video goes on)
        self.resets = 0  # Windows «connection reset» answers on the video socket (ignored; the video goes on)
        self._told = (0, 0, 0)  # refused, failed and copied packets already said by fec_window
        self.sent_ts = None  # FFmpeg's RTP time of the last frame handed to the player whole (frame_flush)
        self._codec = codec if codec in CODEC_NAMES else "h265"
        self._tape_codec = codec if codec in CODEC_NAMES else ""  # for the recording: unknown stays unknown
        # Each frame to the player's decoder at its last packet, not one frame later (frame_flush, 2026-12-17).
        self.flush = frame_flush.FrameFlush(self._codec, "main")
        self.forward_payload = FORWARD_PAYLOAD[self._codec]  # the type the player's SDP must name
        self._sets: dict = {}  # the stream's newest VPS/SPS/PPS (a decoder opened mid-stream needs them)
        self._lock = threading.Lock()
        self._rebinding = threading.Lock()  # the socket changes hands (_rebind against stop)
        self._flow_from = self._flow_last = None  # the packets' flow without a break (flowing_s)
        self._sock = None
        self._out = None
        self._thread = None
        self.senders = SenderLock()  # the camera's own addresses: connections_runtime sets senders.expected

    def _sender(self):
        """The socket the video goes on to the player from, bound now, never on the player's own ports.

        Left unbound, Windows gave it a port at the first forwarded packet, and that was the port free_loopback_port
        had just found and let go: the player's RTP port or its RTCP one (measured: 300 of 300 on the owner's PC).
        FFmpeg then could not take its port («Invalid data found when processing input»), «Не вдалося підключитися
        до пристрою», and every reopen of that flight failed the same way while the video kept coming (owner's drone
        over Starlink 2026-12-11: no picture for minutes; «Вийти» and back = a new port = the picture at once)."""
        taken = []
        try:
            for _ in range(20):
                out = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                out.bind(("127.0.0.1", 0))
                if out.getsockname()[1] not in (self.forward_port, self.forward_port + 1):
                    return out
                taken.append(out)  # kept until another one is found, so Windows hands out the next port
            return None
        finally:
            for sock in taken:
                sock.close()

    def start(self) -> bool:
        self._out = self._out or self._sender()
        if self._out is None:
            return False
        if self._given_sock is not None:
            self._sock, self._given_sock = self._given_sock, None
            frame_flush.register(self.forward_port, self.flush)
            self._thread = threading.Thread(target=self._run, name="rtp-relay", daemon=True)
            thread_start.start(self._thread)
            return True
        # All interfaces on purpose: the camera pushes from the internet to this PC's public
        # address (the router forwards the port here), exactly like the pre-flight listener.
        sock = self._bind()
        if sock is None:
            self._out.close()
            self._out = None
            return False
        self._sock = sock
        frame_flush.register(self.forward_port, self.flush)
        self._thread = threading.Thread(target=self._run, name="rtp-relay", daemon=True)
        thread_start.start(self._thread)
        side = self._bind(self.listen_port + THERMAL_PORT_STEP)
        if side is not None:  # no second stream without it; the video never waits for it
            self._side = side
            self._side_thread = threading.Thread(target=self._run_side, args=(side,), name="rtp-side", daemon=True)
            thread_start.start(self._side_thread)
        return True

    def _bind(self, port=None):
        """IPv4 and IPv6 on one socket (our firmware's «IPv6» way pushes to the PC's IPv6), else IPv4 only.

        The port is asked for alone first: Windows lets another program sit down on 0.0.0.0 or 127.0.0.1 beside a plain
        «::» in flight, and that one then gets the video. Refused = somebody is there already: beside him, as before."""
        alone = getattr(socket, "SO_EXCLUSIVEADDRUSE", None)
        sock = self._bind_as(port, alone) if alone is not None else None
        return sock or self._bind_as(port, None)

    def _bind_as(self, port, alone):
        for family, address in ((socket.AF_INET6, "::"), (socket.AF_INET, "0.0.0.0")):
            try:
                sock = socket.socket(family, socket.SOCK_DGRAM)
            except OSError:
                continue
            try:
                if alone is not None:
                    sock.setsockopt(socket.SOL_SOCKET, alone, 1)
                if family == socket.AF_INET6:
                    sock.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 0)
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4 * 1024 * 1024)
            except OSError:
                pass
            try:
                sock.bind((address, self.listen_port if port is None else port))
                return sock
            except OSError as error:
                sock.close()
                if error.errno in (errno.EADDRINUSE, 10048, 10013):
                    return None  # another one holds the port (never taken over IPv4 beside it)
        return None

    def _rebind(self, sock):
        """The relay's port taken anew after errors in a row (the relay's thread); the old socket while it cannot be."""
        with self._rebinding:
            if self._sock is not sock:
                return sock  # stop() meanwhile: the thread sees it at its next look
            sock.close()
            fresh = self._bind()
            if fresh is None:
                return sock
            self._sock = fresh
            return fresh

    def alive(self) -> bool:
        """The relay's thread still forwards (False: never started or ended, e.g. its socket closed under it)."""
        return thread_start.up(self._thread)

    def punch(self, host, port=9):
        """A tiny packet from the video port (and the second stream's) toward the camera: opens the routers' IPv6
        firewalls for both."""
        for sock in (self._sock, self._side):
            if sock is None or sock.family != socket.AF_INET6:
                continue
            try:
                sock.sendto(b"\0", (host, port))
            except OSError:
                pass

    @property
    def side_port(self):
        """The port the second stream comes to (None: not open)."""
        return self.listen_port + THERMAL_PORT_STEP if self._side is not None else None

    def _run_side(self, sock):
        """The next port: the camera's second stream only (from the address its video comes from, or one of its own)."""
        senders = self.senders
        due = None  # when on_thermal wants its word again, packet or not
        while True:
            data = None
            try:
                sock.settimeout(None if due is None else max(0.001, due - self._clock()))
                data, sender = sock.recvfrom(65536)
            except TimeoutError:
                pass
            except ConnectionResetError:
                continue  # Windows: an ICMP «port unreachable» answer to our own punch, not a closed socket
            except OSError:
                if self._side is not sock:
                    return  # stop()
                self.errors += 1
                time.sleep(ERROR_PAUSE_S)
                continue
            if data is not None:
                if sender is None:
                    return  # Linux: the socket was shut down under us (stop)
                ip = plain_ip(sender[0])
                if not is_thermal(data) or not (ip == senders.ip or ip in senders.expected):
                    self.side_refused += 1
                    if due is None or self._clock() < due:
                        continue
                    data = None  # refused packets never put off what is due
                else:
                    self._tape(data, self._clock())
                    if self._side_copies.again(data, self._clock()):
                        if due is None or self._clock() < due:
                            continue
                        data = None  # nor do copies
            see, due = self.on_thermal, None
            if see is None:
                continue
            try:
                now = self._clock()
                wait = see(data, now)
                due = None if wait is None else now + wait
            except Exception:  # noqa: BLE001 - the second stream never breaks the video
                self.on_thermal = None

    def _run(self):
        sock = self._sock
        out = self._out
        target = ("127.0.0.1", self.forward_port)

        payload = self.forward_payload
        flush = self.flush

        def send(data):
            if data[1] & 0x7F != payload:
                data = bytes((data[0], (data[1] & 0x80) | payload)) + data[2:]
            pieces = flush.out(data)
            # Said BEFORE the packet goes out: the player may decode the frame before this thread runs again, and with
            # the frame before it still named here DisplayHold counted one frame too early for the rest of the stream
            # (main red 2026-12-28, test_video_rejoin). With every packet: a frame whose last one was lost is handed
            # over by the first packet of the next frame (frame_flush).
            self.sent_ts = flush.sent_ts
            for piece in pieces:
                try:
                    out.sendto(piece, target)
                except OSError:
                    pass

        pacer = _PacedSender(send, self._clock)
        last_at = 0.0
        last_sender = None
        fec = self._fec
        failed = 0  # network errors in a row
        try:
            while True:
                deadline = fec.next_deadline(self._clock())
                try:
                    sock.settimeout(None if deadline is None else max(0.001, deadline - self._clock()))
                    data, sender = sock.recvfrom(65536)
                    if data[:5] != b"UHUDP" and not self.senders.accept(sender[0], data, self._clock()):
                        continue  # not the camera (audit B3): never played, never counted
                    if sender[0] != last_sender and not self._copied(data):  # a copy by another way moves no video
                        if last_sender is not None:
                            with self._lock:
                                self._stats.path_changed()
                        last_sender = sender[0]
                        stream_sync.SYNC.camera_host = sender[0]  # its frame times (stream_sync), asked when needed
                except TimeoutError:
                    data = None
                except ConnectionResetError:
                    # Windows (WSAECONNRESET): an ICMP «port unreachable» came back for a packet this socket sent
                    # (punch toward the camera's port 9, «IPv6»). The socket is fine: the video goes on (audit 2.1.37).
                    self.resets += 1
                    continue
                except OSError:
                    if self._sock is not sock:
                        break  # stop()
                    self.errors += 1
                    failed += 1
                    time.sleep(ERROR_PAUSE_S)
                    if failed % ERRORS_REBIND == 0:
                        sock = self._rebind(sock)
                    continue
                except Exception:  # noqa: BLE001 - code audit 2.1.26 (C4): a sender check's error never ends the video
                    self.errors += 1
                    continue
                failed = 0
                now = self._clock()
                if data is not None:
                    self._tape(data, now)
                try:
                    last_at = self._take(data, now, fec, pacer, send, last_at)
                except Exception:  # noqa: BLE001 - code audit 2.1.26 (C4): one bad packet never ends the video
                    self.errors += 1
        finally:
            pacer.stop()
            out.close()

    def _copied(self, data):
        copies = self._spare_copies if data[:2] == video_fec.MAGIC else self._copies
        return copies.knows(data, self._clock())

    def _tape(self, data, now):
        tape = self.tape
        if tape is not None:
            try:
                tape(data, now, self._tape_codec)
            except Exception:  # noqa: BLE001 - a recording never breaks the video
                self.tape = None

    def _take(self, data, now, fec, pacer, send, last_at):
        """One received packet (None: the FEC's wait ran out): rebuilt, gated, passed on; the new last release time."""
        with self._lock:
            if data is None:
                ready = fec.poll(now)
            elif data[:2] == video_fec.MAGIC:
                # An old one rebuilds an old packet, which looks like a stream begun again.
                ready = fec.poll(now) if self._spare_copies.again(data, now) else fec.spare(data, now)
            elif is_audio(data):
                # The microphone's sound in the video's own stream: never in the video's figures or gate.
                hear = self.on_audio
                if hear is not None and not self._audio_copies.again(data, now):
                    try:
                        hear(data, now)
                    except Exception:  # noqa: BLE001 - the sound never breaks the video
                        self.on_audio = None
                return last_at
            elif is_thermal(data):
                # The second stream belongs on the next port: here never the video, never shown (see the top).
                return last_at
            elif parse_rtp(data) is None:
                # The camera's test packet for «Адреса станції» (station_reach) is noted, never played.
                if data[:5] == b"UHUDP":
                    udp_probes.note_probe(data)
                return last_at  # the port is open to the internet: only RTP video goes on to the player
            elif self._copies.again(data, now):
                ready = fec.poll(now)  # never counted, never shown; what waits behind a gap still goes on in time
            else:
                self._note_flow(now)
                ready = fec.feed(data, now)
            passed, hidden = [], False
            for packet, arrival in ready:
                # The figures see every packet that arrived (or was rebuilt), hidden frames too.
                self._stats.feed(packet, arrival)
                self._note_sets(packet)
                got, h = self._gate.feed(packet, arrival, now)
                passed += got
                hidden = hidden or h
        if hidden:
            listener = DAMAGE["listener"]
            if listener is not None:
                try:
                    listener(self)
                except Exception:  # noqa: BLE001 - a key frame request never breaks the video
                    pass
        for packet, arrival in passed:
            last_at = self._pass_on(packet, arrival, now, last_at, pacer, send)
        return last_at

    def _pass_on(self, data, arrival, now, last_at, pacer, send):
        header = parse_rtp(data)
        listener = self.on_packet
        if listener is not None:
            try:
                listener(data)
            except Exception:
                # A broadcast listener must never break the player's video.
                self.on_packet = None
        with self._lock:
            # Never earlier than the packet before it: the order the camera sent is kept.
            at = max(self._smoother.release_at(arrival, header[1], header[2]), last_at)
        if at <= now and not pacer.busy():
            send(data)
        else:
            pacer.schedule(at, data)
        return at

    def _note_sets(self, packet):
        found = parameter_sets(packet[12 + 4 * (packet[0] & 0x0F) :], self._codec)
        if found:
            if found.get("sps") and self._sets.get("sps") not in (None, found["sps"]):
                self._sets = {}  # another resolution/encoder: the old sets do not fit
            self._sets.update(found)

    def parameter_sets(self) -> dict:
        """The stream's newest parameter sets ({"vps"?, "sps", "pps"}: NAL bytes), {} before they came."""
        with self._lock:
            return dict(self._sets)

    def joined(self):
        """The player opens the video again (a new decoder in the middle of the stream): see FrameGate.join."""
        with self._lock:
            self._gate.join(self._clock(), player=True)

    def player_decodes(self):
        """The player opened again shows its first decoded frame (FrameGate.player_decodes)."""
        with self._lock:
            self._gate.player_decodes(self._clock())

    def set_refresh(self, frames):
        """The camera's intra refresh: frames one wave takes (None/0: it sends full frames, the old way)."""
        frames = int(frames) if frames else None
        with self._lock:
            self._gate.set_refresh(frames, self._clock())

    @property
    def refresh_frames(self):
        return self._gate.refresh_frames

    @property
    def stream_restarts(self) -> int:
        """How many times the camera started its stream again (link_monitor re-opens the player at once)."""
        return self._gate.restarts

    def real_ts(self, called: int) -> int:
        """The camera's RTP time of the frame the player's FFmpeg calls ``called`` (frame_flush)."""
        return self.flush.real_ts(called)

    def hides(self, ts) -> bool:
        """This frame (RTP timestamp) went to the decoder only, to heal the picture: the player never shows it."""
        return self._gate.hides(ts)

    @property
    def frame_step(self):
        """RTP ticks from one frame to the next (None before two frames came)."""
        return self._stats.frame_step

    @property
    def frozen(self) -> bool:
        """The screen keeps the last clean frame now (a hidden broken frame, waiting for a key frame)."""
        return self._gate.frozen or self._gate.corrupt_hidden(self._clock())

    def key_wait_s(self) -> float:
        """How long the picture has waited for a whole key frame (key_frame asks Waybeam more firmly after a while)."""
        with self._lock:
            return self._gate.key_wait_s(self._clock())

    def decoder_frame(self, corrupt) -> bool:
        """The main player decoded a frame; FFmpeg says whether it is «corrupt» (drawn over a lost reference). True:
        never show it (the screen keeps the last clean frame). The first such frame asks the camera for a full frame
        at once (DAMAGE listener), then the gate asks every KEY_ASK_S, as after a lost packet. Never raises."""
        with self._lock:
            hide, ask = self._gate.decoder_frame(bool(corrupt), self._clock())
        if ask:
            listener = DAMAGE["listener"]
            if listener is not None:
                try:
                    listener(self)
                except Exception:  # noqa: BLE001 - a key frame request never breaks the video
                    pass
        return hide

    def last_packet_age(self):
        """Seconds since the camera's last packet (None before the first); reads nothing else, resets nothing."""
        with self._lock:
            last = self._stats._last_at
            return None if last is None else self._clock() - last

    def _note_flow(self, now):
        """The camera's video packet came; after FLOW_GAP_S without any the flow counts from here."""
        if self._flow_last is None or now - self._flow_last > FLOW_GAP_S:
            self._flow_from = now
        self._flow_last = now

    def flowing_s(self) -> float:
        """How long the camera's packets come without a break (0: none now). The player waits for its full frame this
        long before it counts as stuck (low_latency_player.keepsWaiting)."""
        now = self._clock()
        if self._flow_last is None or now - self._flow_last > FLOW_GAP_S:
            return 0.0
        return now - self._flow_from

    def paused(self, recent_s: float = 1.0) -> tuple[bool, bool]:
        """(the picture is held now, held now or within recent_s): for the link monitor and the mark.

        Held only while the camera's packets come (PAUSE_NEEDS_PACKETS_S): a gate that waits for a full frame with
        nothing arriving is a lost link, not a pause (bench 2026-12-11: the flight began while the camera restarted,
        the gate waited from the player's join, the link monitor never said «lost» and 65 s without picture were
        reported as two 1-s outages)."""
        gate = self._gate
        now = self._clock()
        age = self.last_packet_age()
        if age is None or age > PAUSE_NEEDS_PACKETS_S:
            return False, False
        recent = gate.thawed_at is not None and now - gate.thawed_at < recent_s
        held = gate.frozen or gate.corrupt_hidden(now)
        return held, held or recent

    def fec_window(self) -> dict:
        """The spares' counters since the last call: what came, what was lost on the way, what was rebuilt.
        «refused» (another sender) and «failed»: packets that did reach this socket and the relay itself dropped; «copies»: old
        packets that came once more, both streams (Copies); «sender»: whose video it is."""
        with self._lock:
            copies = (self._copies, self._side_copies, self._audio_copies, self._spare_copies)
            now, before = (self.senders.refused, self.errors, sum(c.dropped for c in copies)), self._told
            self._told = now
            return {
                **self._fec.window(),
                "refused": now[0] - before[0],
                "failed": now[1] - before[1],
                "copies": now[2] - before[2],
                "sender": self.senders.ip,
            }

    def window(self) -> dict:
        with self._lock:
            now = self._clock()
            result = self._stats.window(now)
            result.update(self._gate.window(now))
            frames, step = self._gate.refresh_frames, self._stats.frame_step
            result["refreshFrames"] = frames
            # How long one wave of the camera's intra refresh takes («Зв’язок»: instead of «повний кадр кожні N с»).
            result["refreshS"] = round(frames * step / CLOCK_HZ, 2) if frames and step else None
            # The hold follows the unevenness measured over the last second.
            self._smoother.set_jitter(result["jitterMs"])
            self._smoother.set_rate(self._stats.clock_rate)
            result["smoothingMs"] = round(self._smoother.delay_ms)
            return result

    def stop(self):
        side, self._side = self._side, None
        if side is not None:
            try:
                side.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            side.close()
            if self._side_thread is not None:
                thread_start.join(self._side_thread, 1)
                self._side_thread = None
        with self._rebinding:
            sock, self._sock = self._sock, None
        if sock is not None:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            sock.close()
        if self._thread is not None:
            thread_start.join(self._thread, 1)
            self._thread = None
        out, self._out = self._out, None
        if out is not None:
            out.close()  # the thread closes it too: closing twice is nothing
        if frame_flush.for_port(self.forward_port) is self.flush:
            frame_flush.register(self.forward_port, None)


class DisplayHold:
    """Which of the player's decoded frames the relay hid (intra refresh healing). FFmpeg numbers a frame by its RTP
    timestamp minus the first one it got; the relay knows the timestamp of the last frame it handed over, which is
    never older than the frame being decoded. So that difference is an upper bound of FFmpeg's first timestamp and its
    smallest value over a few frames is the exact one."""

    def __init__(self):
        self.base = None

    def reset(self):
        self.base = None

    def hidden(self, relay, seconds) -> bool:
        sent = getattr(relay, "sent_ts", None)
        if seconds is None or sent is None or not getattr(relay, "refresh_frames", None):
            return False
        pts = round(seconds * CLOCK_HZ)
        guess = (sent - pts) & TS_MASK
        if self.base is None:
            self.base = guess
        else:
            ahead = _ts_after(guess, self.base)
            if ahead < 0 or ahead > CLOCK_HZ:  # closer to the truth, or a new stream (start again)
                self.base = guess
        ts = (self.base + pts) & TS_MASK
        real = getattr(relay, "real_ts", None)
        if real is not None:
            # Each frame reaches the decoder at its own last packet (frame_flush): the guess is exact, and FFmpeg's
            # time maps back to the camera's.
            return relay.hides(real(ts))
        # Without it FFmpeg's parser hands a frame on only when the next one starts, so the relay has usually sent one
        # frame more than the decoder has: the guess may be one frame late. The frame before it counts too (offline:
        # one broken frame was shown at the end of every pause; now at most one clean frame waits with them).
        step = getattr(relay, "frame_step", None)
        return relay.hides(ts) or bool(step and relay.hides((ts - step) & TS_MASK))


def _ts_after(a: int, b: int) -> int:
    d = (a - b) & TS_MASK
    return d - 0x100000000 if d >= 0x80000000 else d
