"""Which channel each stick drives, learned from the radio itself (owner, 2026-12-08).

Radios differ: AETR, RETA (the owner's TX16S: 1 = рискання, 2 = тангаж, 3 = газ, 4 = крен), TAER… The owner
wants no choice to make: our script (``radio/uhpult.lua``) also sends the four sticks as they are, and the
station watches which channel follows each stick while the pilot moves them. Movements are compared, not
positions, so reverse, rates, expo and the throttle resting at the bottom do not matter.
"""

from __future__ import annotations

import math

STICKS = ("крен", "тангаж", "газ", "рискання")  # the script's order: ail, ele, thr, rud
AETR = {"крен": 0, "тангаж": 1, "газ": 2, "рискання": 3}
CANDIDATES = 8  # sticks are looked for among the first channels only
MIN_MOVE = 0.6  # a stick must have moved this much (sum of squared steps, −1…1 scale) before it is judged
MIN_CORR = 0.85  # how closely the channel must follow the stick
DECAY = 0.995  # older movements count less, so a changed radio model is learned again


class StickOrder:
    def __init__(self, known: dict | None = None):
        self.mapping: dict[str, int] = {}
        for name, channel in (known or {}).items():
            if name in AETR and isinstance(channel, int) and not isinstance(channel, bool) and 0 <= channel < 64:
                self.mapping[name] = channel
        self._last = None
        self._cov = [[0.0] * CANDIDATES for _ in STICKS]
        self._var_s = [0.0] * len(STICKS)
        self._var_c = [0.0] * CANDIDATES

    def channels(self) -> dict[str, int]:
        """Stick name → channel index: what was learned, AETR for the rest (never two sticks on one channel)."""
        out = dict(self.mapping)
        taken = set(out.values())
        for name, channel in AETR.items():
            if name not in out and channel not in taken:
                out[name] = channel
                taken.add(channel)
        return out

    def feed(self, channels_us, sticks) -> bool:
        """One sample; True when the learned mapping changed."""
        if not sticks or len(sticks) != len(STICKS) or not channels_us:
            return False
        count = min(CANDIDATES, len(channels_us))
        now = ([float(s) for s in sticks], [(float(c) - 1500.0) / 500.0 for c in channels_us[:count]])
        last, self._last = self._last, now
        if last is None or len(last[1]) != count:
            return False
        ds = [a - b for a, b in zip(now[0], last[0])]
        dc = [a - b for a, b in zip(now[1], last[1])]
        if not any(abs(d) > 1e-6 for d in ds):
            return False
        for k in range(len(STICKS)):
            self._var_s[k] = self._var_s[k] * DECAY + ds[k] * ds[k]
            for j in range(count):
                self._cov[k][j] = self._cov[k][j] * DECAY + ds[k] * dc[j]
        for j in range(count):
            self._var_c[j] = self._var_c[j] * DECAY + dc[j] * dc[j]
        return self._judge(count)

    def _judge(self, count) -> bool:
        found = {}
        for k, name in enumerate(STICKS):
            if self._var_s[k] < MIN_MOVE:
                continue
            best, best_corr = None, 0.0
            for j in range(count):
                if self._var_c[j] <= 1e-9:
                    continue
                corr = abs(self._cov[k][j]) / math.sqrt(self._var_s[k] * self._var_c[j])
                if corr > best_corr:
                    best, best_corr = j, corr
            if best is not None and best_corr >= MIN_CORR:
                found[name] = (best, best_corr)
        # One channel, one stick: the closer follower keeps it.
        by_channel: dict[int, tuple[str, float]] = {}
        for name, (channel, corr) in found.items():
            if channel not in by_channel or corr > by_channel[channel][1]:
                by_channel[channel] = (name, corr)
        changed = False
        for channel, (name, _corr) in by_channel.items():
            if self.mapping.get(name) != channel:
                for other, ch in list(self.mapping.items()):
                    if ch == channel and other != name:
                        del self.mapping[other]
                self.mapping[name] = channel
                changed = True
        return changed
