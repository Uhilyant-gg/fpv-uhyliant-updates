"""«Авто» in «Зв’язок»: the station picks the camera's video path (LAN / WireGuard / Адреса станції / IPv6) by itself.

Pure logic, no Qt and no IO (ConnectionsRuntime runs it every AUTO_TICK_MS on the GUI thread, so nothing here may
block): which kind to switch to and when (hysteresis, so it never flaps), the switch's own watch (did the video come
on the new path, and how long it stopped), and the short texts of «Зв’язок»'s path events.

Rules (owner directive «максимальна автоматизація»):

- Nothing chosen: the best available kind at once.
- The current kind is lost (not available, or its video stopped after it had come) for LOST_S / VIDEO_LOST_S: the best
  other available kind (fail-over).
- Another kind is clearly better (≥ BETTER_RATIO faster AND ≥ BETTER_MS less) steadily for BETTER_STEADY_S: switch.
- Never while a switch is in progress; a kind whose switch brought no video in SWITCH_TIMEOUT_S rests COOLDOWN_S; a
  «better» switch that failed goes back to the kind before it.
- A manual chip click turns «Авто» off (ConnectionsRuntime.select).
"""

from __future__ import annotations

from pathlib import Path

from json_store import read_json, write_json_atomic

AUTO_TICK_MS = 500
LOST_S = 4.0
VIDEO_LOST_S = 5.0
BETTER_RATIO = 0.7  # the other kind's delay ≤ 70 % of the current one (≥ 30 % lower)
BETTER_MS = 15
BETTER_STEADY_S = 20.0
SWITCH_TIMEOUT_S = 12.0  # the camera's write over SSH takes a few seconds; owner: ≤ 10 s to video after a change
COOLDOWN_S = 60.0
SMOOTH_GAP_S = 1.0  # a stop shorter than this is «без зупинки» (sampled every AUTO_TICK_MS)
FRESH_S = 1.0  # the newest packet is at most this old: the video goes now
EVENTS_KEEP = 30
# Equal delay (or none measured): the shorter way first.
ORDER = ("local", "starlink", "cloud", "static")
SHORT = {"local": "LAN", "cloud": "WireGuard", "static": "Адреса станції", "starlink": "IPv6"}


def short(kind) -> str:
    return SHORT.get(kind, str(kind or "—"))


def _rank(kind, entry):
    latency = entry.get("latencyMs")
    order = ORDER.index(kind) if kind in ORDER else len(ORDER)
    return (latency if isinstance(latency, (int, float)) else 1e9, order)


def best(candidates: dict) -> str:
    """The fastest kind of {kind: status entry}; "" when there is none."""
    if not candidates:
        return ""
    return min(candidates, key=lambda k: _rank(k, candidates[k]))


class AutoState:
    """One camera's «Авто» memory between ticks."""

    def __init__(self):
        self.kind = ""  # the kind the memory below is about
        self.lost_since = None
        self.better = None  # (kind, since)
        self.cooldown: dict[str, float] = {}  # kind -> until
        self.had_video = False  # the video came on the current kind (so its stop is a loss, not a camera still off)

    def follow(self, current):
        if current != self.kind:
            self.kind, self.lost_since, self.better, self.had_video = current, None, None, False

    def rest(self, kind, now):
        self.cooldown[kind] = now + COOLDOWN_S

    def resting(self, kind, now) -> float:
        """Seconds the kind still rests (0 = may be used)."""
        return max(0.0, self.cooldown.get(kind, -1e9) - now)

    def decide(self, now, current, statuses, video_lost=False):
        """(kind, reason) to switch to now, or None. reason: first | lost | better."""
        self.follow(current)
        candidates = {
            k: v
            for k, v in (statuses or {}).items()
            if (v or {}).get("state") == "available" and not self.resting(k, now)
        }
        if not current:
            kind = best(candidates)
            return (kind, "first") if kind else None
        if current not in candidates or video_lost:
            self.better = None
            if self.lost_since is None:
                self.lost_since = now
            others = {k: v for k, v in candidates.items() if k != current}
            # video_lost already means VIDEO_LOST_S without a packet: no second wait.
            wait = 0.0 if video_lost and current in candidates else LOST_S
            if others and now - self.lost_since >= wait:
                return best(others), "lost"
            return None
        self.lost_since = None
        latency = candidates[current].get("latencyMs")
        if not isinstance(latency, (int, float)):
            self.better = None
            return None
        faster = {
            k: v
            for k, v in candidates.items()
            if k != current
            and isinstance(v.get("latencyMs"), (int, float))
            and v["latencyMs"] <= latency * BETTER_RATIO
            and latency - v["latencyMs"] >= BETTER_MS
        }
        if not faster:
            self.better = None
            return None
        kind = best(faster)
        if self.better is None or self.better[0] != kind:
            self.better = (kind, now)
            return None
        if now - self.better[1] >= BETTER_STEADY_S:
            self.better = None
            return kind, "better"
        return None


class Switch:
    """A change of the video path being watched: done when the newest packet came after the camera was re-pointed."""

    def __init__(self, old, new, by, reason, started, target, configured, age):
        self.old, self.new, self.by, self.reason = old, new, by, reason
        self.started = started
        self.target = target
        # The camera already sends to this target (nothing to write): any fresh packet is the new path's.
        self.already = bool(target) and configured == target
        self.gap = age if age is not None else None  # the longest wait for a packet seen (s)
        self.no_video_before = age is None

    def sample(self, age):
        if age is not None and (self.gap is None or age > self.gap):
            self.gap = age

    def done(self, now, age, configured, written_at) -> bool:
        """The camera sends to the new target and a packet came since it was told so."""
        if age is None or age > FRESH_S or not self.target or configured != self.target:
            return False
        since = self.started if self.already else written_at
        if since is None:
            return False
        return now - age > since  # a packet that came after the camera was told (never the old way's last one)

    def expired(self, now) -> bool:
        return now - self.started > SWITCH_TIMEOUT_S

    def stopped_s(self, now) -> float:
        if self.no_video_before:
            return now - self.started
        return self.gap or 0.0

    def prefix(self) -> str:
        return "Авто: " if self.by == "auto" else "Вручну: "

    def done_text(self, now) -> str:
        stop = self.stopped_s(now)
        how = "без зупинки" if stop < SMOOTH_GAP_S else f"відео зупинялось {max(1, round(stop))} с"
        lost = " (зник)" if self.reason == "lost" else ""
        return f"{self.prefix()}{short(self.old)}{lost} → {short(self.new)} {how}"

    def failed_text(self, back: bool) -> str:
        tail = f", повертаю {short(self.old)}" if back else ""
        return f"{self.prefix()}{short(self.old)} → {short(self.new)}: відео не пішло{tail}"


class AutoStore:
    """Cameras with «Авто» OFF ({device id: false}), next to connections.json; the rest are «Авто» (the default)."""

    def __init__(self, path=None):
        self.path = Path(path) if path else None
        raw = read_json(self.path, {}) if self.path else {}
        self._off = {str(k) for k, v in (raw.items() if isinstance(raw, dict) else []) if v is False}

    @classmethod
    def beside(cls, store):
        path = getattr(store, "path", None)
        if not path:
            return cls(None)
        path = Path(path)
        return cls(path.with_name(path.stem + "-auto.json"))

    def on(self, device_id) -> bool:
        return device_id not in self._off

    def set(self, device_id, on) -> bool:
        """True when it changed."""
        if on == self.on(device_id):
            return False
        if on:
            self._off.discard(device_id)
        else:
            self._off.add(device_id)
        self._save()
        return True

    def forget(self, device_id):
        if device_id in self._off:
            self._off.discard(device_id)
            self._save()

    def _save(self):
        if self.path is None:
            return
        try:
            write_json_atomic(self.path, {d: False for d in sorted(self._off)})
        except OSError:
            pass  # kept for this run only
