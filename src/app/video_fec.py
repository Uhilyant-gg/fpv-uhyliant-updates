"""Spare packets for the video (FEC), the camera agent's step 4 (owner, 2026-12-05: «К1 + В1», every way of
connecting, «Захист від втрат» in each preset: Авто / Увімкнено / Вимкнено).

The camera's agent watches the RTP video majestic sends to the station and, after each frame (a group of RTP
packets with one timestamp, at most MAX_K), sends a few spare packets: Reed–Solomon parity over GF(256) with a
Cauchy matrix, so any lost packets of the frame, up to the number of spares that arrived, are rebuilt here
before the player sees the gap. The video itself is never changed or delayed on the camera: the spares go
beside it, to the same address and port.

Rules the owner asked for (no build-up of delay on losses and a high ping):
* nothing is asked again: the spares come with the video, a ping never delays anything;
* only after a gap the station holds the packets behind it: while spares come each at most WAIT_S after it
  arrived (or after the gap last got smaller: a long frame still coming), without spares at most REORDER_S (owner, 2026-12-05, «А + Г»: a packet that only came late, e.g.
  a frame's last packet overtaking the others, is put back in its place; the player drops late packets, which
  spoiled every frame at 0 % loss); then the gap is skipped (the relay hides the broken frame and asks for a
  key frame);
* no queues: a late packet behind what was released is dropped, a big jump starts again from there.

Format of a spare packet (all big endian): "UF" version(1) index first_seq(u16) count(u8) spares(u8)
ssrc(u32), then the parity symbol. A data packet's symbol is its length (u16) and its bytes, padded with zeros
to the longest in the group. The first byte "U" (version 1 for RTP) keeps a spare from ever looking like RTP.
"""

from __future__ import annotations

import struct

MAGIC = b"UF"
VERSION = 1
HEADER = 12
MAX_K = 48  # data packets in one group: a big key frame is cut into several groups
MAX_M = 16  # spares in one group
Y_BASE = 16  # Cauchy matrix: x_j = j (< MAX_M), y_i = Y_BASE + i, never equal
WAIT_S = 0.015  # the longest a packet waits behind a gap for its frame's spares (≈ one frame)
REORDER_S = 0.010  # without spares: the longest a packet waits behind a gap for a late (reordered) one
ACTIVE_S = 2.0  # spares seen this recently: gaps are held WAIT_S for them, else REORDER_S
KEEP = 1024  # recent data packets kept for rebuilding (by sequence number)
# A jump of the sequence this big: the stream started again, nothing is held for it. Forward only a jump no real loss
# makes (rtp_relay.SEQ_JUMP; 512 packets are 1.4 s of 4 Mbit/s: a plain outage, audit 2.1.48 V4); back sooner: a camera
# that counts from its start again must never be taken for late packets.
JUMP = 3000
JUMP_BACK = 512
MAX_GAPS = 200  # gaps remembered for one window (nobody may be reading the windows)
BURST_RUN = 3  # this many packets lost in a row and more = a break (the spares do not cover it)

# --- GF(256), x^8 + x^4 + x^3 + x^2 + 1 (0x11D) --------------------------------------------------------------
EXP = [0] * 512
LOG = [0] * 256
_x = 1
for _i in range(255):
    EXP[_i] = _x
    LOG[_x] = _i
    _x <<= 1
    if _x & 0x100:
        _x ^= 0x11D
for _i in range(255, 512):
    EXP[_i] = EXP[_i - 255]
del _x, _i


def mul(a: int, b: int) -> int:
    if not a or not b:
        return 0
    return EXP[LOG[a] + LOG[b]]


def inv(a: int) -> int:
    if not a:
        raise ZeroDivisionError("GF(256) inverse of 0")
    return EXP[255 - LOG[a]]


# One translation table per coefficient: bytes.translate multiplies a whole packet at C speed.
_TABLES = [bytes(mul(c, v) for v in range(256)) for c in range(256)]


def coef(j: int, i: int) -> int:
    return inv(j ^ (Y_BASE + i))


def _xor(a: bytes, b: bytes) -> bytes:
    n = len(a)
    return (int.from_bytes(a, "little") ^ int.from_bytes(b, "little")).to_bytes(n, "little")


def _scale(c: int, data: bytes) -> bytes:
    return data.translate(_TABLES[c]) if c != 1 else data


def symbol(packet: bytes, length: int) -> bytes:
    return struct.pack("!H", len(packet)) + packet + bytes(length - 2 - len(packet))


def spares_for(count: int, pct: int) -> int:
    """How many spares a group of ``count`` packets gets at ``pct`` %: at least one when on (the agent's rule)."""
    if pct <= 0 or count <= 0:
        return 0
    return max(1, min(MAX_M, (count * pct + 99) // 100))


def encode(packets: list[bytes], spares: int, first_seq: int | None = None, ssrc: int | None = None) -> list[bytes]:
    """The spare packets of one group (the camera's agent does the same in C; used by tests and the simulation)."""
    if not packets or spares <= 0:
        return []
    if len(packets) > MAX_K or spares > MAX_M:
        raise ValueError("group too big")
    if first_seq is None:
        first_seq = struct.unpack_from("!H", packets[0], 2)[0]
    if ssrc is None:
        ssrc = struct.unpack_from("!I", packets[0], 8)[0]
    length = max(len(p) for p in packets) + 2
    symbols = [symbol(p, length) for p in packets]
    out = []
    for j in range(spares):
        acc = bytes(length)
        for i, s in enumerate(symbols):
            acc = _xor(acc, _scale(coef(j, i), s))
        out.append(MAGIC + bytes([VERSION, j]) + struct.pack("!HBBI", first_seq, len(packets), spares, ssrc) + acc)
    return out


def parse_spare(data: bytes):
    """(index, first_seq, count, spares, ssrc, symbol) of a spare packet, else None."""
    if len(data) < HEADER + 3 or data[:2] != MAGIC or data[2] != VERSION:
        return None
    j = data[3]
    first, count, spares, ssrc = struct.unpack_from("!HBBI", data, 4)
    if not 0 < count <= MAX_K or not 0 < spares <= MAX_M or j >= spares:
        return None
    return j, first, count, spares, ssrc, data[HEADER:]


def _invert(matrix: list[list[int]]) -> list[list[int]]:
    """Gauss–Jordan over GF(256); a square Cauchy submatrix is always invertible."""
    n = len(matrix)
    a = [row[:] + [1 if i == r else 0 for i in range(n)] for r, row in enumerate(matrix)]
    for col in range(n):
        pivot = next(r for r in range(col, n) if a[r][col])
        a[col], a[pivot] = a[pivot], a[col]
        p = inv(a[col][col])
        a[col] = [mul(p, v) for v in a[col]]
        for r in range(n):
            if r != col and a[r][col]:
                f = a[r][col]
                a[r] = [v ^ mul(f, w) for v, w in zip(a[r], a[col])]
    return [row[n:] for row in a]


def rebuild(known: dict[int, bytes], spares: dict[int, bytes], count: int) -> dict[int, bytes]:
    """The lost packets of a group: ``known`` index -> data packet, ``spares`` index -> parity symbol.
    Returns index -> rebuilt packet; empty when too few spares came (or a symbol does not fit)."""
    missing = [i for i in range(count) if i not in known]
    if not missing or len(missing) > len(spares):
        return {}
    length = len(next(iter(spares.values())))
    if any(len(s) != length for s in spares.values()) or any(len(p) + 2 > length for p in known.values()):
        return {}
    rows = sorted(spares)[: len(missing)]
    rhs = []
    for j in rows:
        acc = spares[j]
        for i, packet in known.items():
            acc = _xor(acc, _scale(coef(j, i), symbol(packet, length)))
        rhs.append(acc)
    matrix = _invert([[coef(j, i) for i in missing] for j in rows])
    out = {}
    for k, i in enumerate(missing):
        acc = bytes(length)
        for r in range(len(rows)):
            acc = _xor(acc, _scale(matrix[k][r], rhs[r]))
        size = struct.unpack_from("!H", acc)[0]
        if size < 12 or size + 2 > length:
            return {}
        out[i] = acc[2 : 2 + size]
    return out


def _seq(packet: bytes) -> int:
    return struct.unpack_from("!H", packet, 2)[0]


def _after(a: int, b: int) -> int:
    """How far a is after b on the 16-bit sequence circle (negative = before)."""
    d = (a - b) & 0xFFFF
    return d - 0x10000 if d >= 0x8000 else d


class FecReceiver:
    """Between the network and the player: rebuilds lost packets from the spares and keeps the order, never
    holding a packet longer than WAIT_S (REORDER_S without spares). feed() / spare() / poll() return [(packet, arrival)] to pass on now."""

    def __init__(self, wait_s: float = WAIT_S, reorder_s: float = REORDER_S):
        self.wait_s = wait_s
        self.reorder_s = reorder_s
        self._recent: dict[int, bytes] = {}
        self._order: list[int] = []
        self._groups: dict[tuple[int, int], dict] = {}
        self._held: dict[int, tuple[bytes, float]] = {}
        self._next = None  # the sequence number the player gets next
        # When the gap last got smaller (a packet before the held ones came in order): a long frame whose last
        # packet overtook the others is still arriving, so the wait counts from here, not from the held packet.
        self._progress_at = None
        self._active_until = -1.0
        self._max_seq = None  # the newest that arrived (for the loss pattern)
        self._max_ts = self._max_at = None  # its frame's time and when it came
        self._ssrc = None  # the stream (source id) the data packets seen last belong to
        self._reset_window()

    def _reset_window(self):
        self.counts = {
            "packets": 0,
            "expected": 0,
            "lost": 0,
            "scattered": 0,
            "burst": 0,
            "recovered": 0,
            "unrecovered": 0,
            "spares": 0,
        }
        self._gaps = []  # this window's gaps: [first number, how many, how many never came, in one frame, silence ms]

    def window(self) -> dict:
        """The counters since the last call (normally a second)."""
        out = dict(self.counts)
        # The biggest gap (the flight recorder): the packets of it that never came, 1 = cut out of the inside of one
        # frame, and the silence before the packet after it.
        gap = max(self._gaps, key=lambda g: g[2], default=None)
        run, inside, silence = gap[2:] if gap and gap[2] else (0, None, None)
        out.update(run=run, runInFrame=inside, runGapMs=silence)
        self._reset_window()
        return out

    def active(self, now: float) -> bool:
        return now < self._active_until

    def _hold_s(self, now: float) -> float:
        return self.wait_s if self.active(now) else self.reorder_s

    def next_deadline(self, now: float | None = None) -> float | None:
        if not self._held:
            return None
        hold = self.wait_s if now is None else self._hold_s(now)
        return self._waiting_since() + hold

    def _waiting_since(self) -> float:
        oldest = min(at for _, at in self._held.values())
        return oldest if self._progress_at is None else max(oldest, self._progress_at)

    # --- data packets -----------------------------------------------------------------------------------
    def feed(self, packet: bytes, now: float) -> list[tuple[bytes, float]]:
        out = self._follow_stream(packet)
        return out + self._feed(packet, now)

    def _follow_stream(self, packet: bytes) -> list[tuple[bytes, float]]:
        """The camera started a NEW stream (another source id; its numbers may restart anywhere, also near the old
        ones): what is held and remembered belongs to the old one and must never be mixed into the new (audit 2.1.37,
        A1: held packets waited for a gap that never closes, and a remembered old packet with the same number could
        be taken for a new one when rebuilding). The old held packets still go on, in order, then all is forgotten."""
        ssrc = struct.unpack_from("!I", packet, 8)[0]
        if ssrc == self._ssrc:
            return []
        old = self._ssrc
        self._ssrc = ssrc
        if old is None:
            return []
        out = self._flush()
        self._recent.clear()
        self._order.clear()
        self._groups = {k: g for k, g in self._groups.items() if k[0] == ssrc}  # spares sent ahead stay
        self._next = None
        self._max_seq = None
        self._progress_at = None
        return out

    def _feed(self, packet: bytes, now: float) -> list[tuple[bytes, float]]:
        seq = _seq(packet)
        self._note_arrival(seq, struct.unpack_from("!I", packet, 4)[0], now)
        self._remember(seq, packet)
        out = self._take(seq, packet, now, now)
        out += self._try_groups(seq, now)
        return out + self.poll(now)

    def _note_arrival(self, seq: int, ts: int, now: float):
        c = self.counts
        c["packets"] += 1
        if self._max_seq is None:
            self._max_seq, self._max_ts, self._max_at = seq, ts, now
            c["expected"] += 1
            return
        d = _after(seq, self._max_seq)
        if 0 < d < JUMP:
            c["expected"] += d
            run = d - 1
            if run:
                c["lost"] += run
                c["burst" if run >= BURST_RUN else "scattered"] += run
                silence = (now - self._max_at) * 1000
                self._gaps.append([(self._max_seq + 1) & 0xFFFF, run, run, int(ts == self._max_ts), silence])
                del self._gaps[:-MAX_GAPS]
            self._max_seq, self._max_ts, self._max_at = seq, ts, now
        elif d >= JUMP or d <= -JUMP_BACK:
            self._max_seq, self._max_ts, self._max_at = seq, ts, now
            c["expected"] += 1
        else:  # late (reordered) or a duplicate: it was counted as lost, it was not
            for gap in self._gaps:
                if gap[2] and 0 <= _after(seq, gap[0]) < gap[1]:
                    gap[2] -= 1
            if d < 0 and c["lost"] > 0:
                c["lost"] -= 1
                c["scattered" if c["scattered"] else "burst"] = max(
                    0, c["scattered" if c["scattered"] else "burst"] - 1
                )

    def _remember(self, seq: int, packet: bytes):
        if seq not in self._recent:
            self._order.append(seq)
        self._recent[seq] = packet
        if len(self._order) > KEEP:
            for old in self._order[: len(self._order) - KEEP]:
                self._recent.pop(old, None)
            self._order = self._order[-KEEP:]

    def _take(self, seq, packet, arrival, now) -> list[tuple[bytes, float]]:
        """One packet towards the player, in order."""
        if self._next is None:
            self._next = (seq + 1) & 0xFFFF
            return [(packet, arrival)]
        d = _after(seq, self._next)
        if d == 0:
            self._next = (seq + 1) & 0xFFFF
            if self._held:
                self._progress_at = now
            return [(packet, arrival)] + self._release_run()
        if d < 0:
            if d <= -JUMP_BACK:  # the camera's stream started again
                return self._restart(seq, packet, arrival)
            return []  # already skipped: a late packet never goes back into the picture
        if d >= JUMP:
            return self._restart(seq, packet, arrival)
        self._held[seq] = (packet, arrival)
        return []

    def _restart(self, seq, packet, arrival):
        out = self._flush()
        self._next = (seq + 1) & 0xFFFF
        return out + [(packet, arrival)]

    def _flush(self) -> list[tuple[bytes, float]]:
        out = []
        base = self._next
        for seq in sorted(self._held, key=lambda s: _after(s, base) if base is not None else 0):
            out.append(self._held[seq])
        self._held.clear()
        return out

    def _release_run(self) -> list[tuple[bytes, float]]:
        out = []
        while self._next in self._held:
            out.append(self._held.pop(self._next))
            self._next = (self._next + 1) & 0xFFFF
        return out

    def poll(self, now: float) -> list[tuple[bytes, float]]:
        """Packets that waited WAIT_S (REORDER_S) behind a gap go on now; the gap before them is given up."""
        out = []
        hold = self._hold_s(now)
        while self._held:
            if now < self._waiting_since() + hold - 1e-9:  # the same sum as next_deadline(): no float edge
                break
            first = min(self._held, key=lambda s: _after(s, self._next))
            skipped = _after(first, self._next)
            if skipped > 0:
                self.counts["unrecovered"] += skipped
            self._next = first
            self._progress_at = None
            out += self._release_run()
        return out

    # --- spare packets ----------------------------------------------------------------------------------
    def spare(self, data: bytes, now: float) -> list[tuple[bytes, float]]:
        parsed = parse_spare(data)
        if parsed is None:
            return []
        j, first, count, spares, ssrc, sym = parsed
        self._active_until = now + ACTIVE_S
        self.counts["spares"] += 1
        key = (ssrc, first)
        group = self._groups.get(key)
        if group is None or group["count"] != count:
            group = self._groups[key] = {"count": count, "spares": {}, "done": False, "at": now}
        group["spares"][j] = sym
        if len(self._groups) > 64:
            for old in sorted(self._groups, key=lambda k: self._groups[k]["at"])[:-64]:
                del self._groups[old]
        return self._recover(key, now) + self.poll(now)

    def _try_groups(self, seq, now):
        out = []
        for key, group in list(self._groups.items()):
            if not group["done"] and 0 <= _after(seq, key[1]) < group["count"]:
                out += self._recover(key, now)
        return out

    def _recover(self, key, now) -> list[tuple[bytes, float]]:
        group = self._groups.get(key)
        if group is None or group["done"]:
            return []
        first, count = key[1], group["count"]
        known = {}
        for i in range(count):
            packet = self._recent.get((first + i) & 0xFFFF)
            if packet is not None:
                known[i] = packet
        if len(known) == count:
            group["done"] = True
            return []
        rebuilt = rebuild(known, group["spares"], count)
        if not rebuilt:
            return []
        group["done"] = True
        out = []
        for i, packet in sorted(rebuilt.items()):
            seq = (first + i) & 0xFFFF
            if _seq(packet) != seq:
                continue  # a symbol that does not belong here
            if self._next is None or _after(seq, self._next) >= 0:
                self.counts["recovered"] += 1  # only what still reaches the picture
            self._remember(seq, packet)
            out += self._take(seq, packet, now, now)
        return out


# --- how many spares: «Захист від втрат» of the active preset ---------------------------------------------
MODES = ("auto", "on", "off")
MODE_LABELS = {"auto": "Авто", "on": "Увімкнено", "off": "Вимкнено"}
# Loss % from which the spares are this % of the packets. Owner, 2026-12-05 («Г»): the first level from the
# very first lost packet (a single one spoils the picture until a key frame), the higher ones by the loss.
LEVELS = ((0.0, 12), (1.0, 18), (3.0, 25))
ON_WINDOW_S = 5  # seconds of losses that turn the spares on (at once)
DOWN_AFTER_S = 10  # a lower level only after this many quiet seconds
OFF_AFTER_S = 30  # no losses this long: no spares
EARLY_PCT = LEVELS[1][1]  # the spares while a Starlink dish says it loses pings (before the video does)


def level_for(loss_pct: float) -> int:
    pct = 0
    if loss_pct <= 0:
        return 0
    for limit, level in LEVELS:
        if loss_pct >= limit:
            pct = level
    return pct


class ReservePolicy:
    """Once a second: the spares in % from the losses of the last seconds. «Авто» counts only the scattered
    losses (the spares mend them); «Увімкнено» any loss; «Вимкнено» none. Up at once, down slowly."""

    def __init__(self):
        self._history: list[dict] = []
        self.pct = 0
        self.loss_pct = 0.0  # the loss the level was chosen by (last seconds)
        self._quiet = 0  # seconds the losses asked for less than is set

    def update(self, mode: str, window: dict, early: bool = False) -> int:
        """``early``: a Starlink dish on the video's way reports lost pings now (owner 2026-12-11, proposal 7): the
        spares go to EARLY_PCT at once, before the picture suffers, and come down as after any loss."""
        if mode not in MODES:
            mode = "auto"
        self._history = (self._history + [dict(window)])[-ON_WINDOW_S:]
        if mode == "off":
            self.pct, self._quiet = 0, 0
            return 0
        key = "scattered" if mode == "auto" else "lost"
        expected = sum(w.get("expected", 0) for w in self._history)
        self.loss_pct = 100.0 * sum(w.get(key, 0) for w in self._history) / expected if expected else 0.0
        want = level_for(self.loss_pct)
        if early:
            want = max(want, EARLY_PCT)
        if want >= self.pct:
            self.pct, self._quiet = want, 0
            return self.pct
        self._quiet += 1
        if want > 0:
            if self._quiet >= DOWN_AFTER_S:
                self.pct, self._quiet = want, 0
        elif self._quiet >= OFF_AFTER_S:
            self.pct, self._quiet = 0, 0
        elif self._quiet >= DOWN_AFTER_S and self.pct > LEVELS[0][1]:
            self.pct = LEVELS[0][1]  # the quiet time goes on counting towards «off»
        return self.pct
