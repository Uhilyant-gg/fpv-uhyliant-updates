"""The last minute of the link for «Зв’язок» and the early warning «зв’язок погіршується» (owner, 2026-12-10).

Once a second (never faster: the window's three small graphs repaint at most 1×/s) the station notes the video's
packet loss, its delay to the screen, the bitrate and the unevenness (jitter) — the same figures link_doctor and the
chain show. From them:

- ``graph``: 60 s per value with its level by the chain's own thresholds (green / amber / red) and the clock time it
  last got worse, so the pilot sees at a glance «з 21:11:05 гірше»;
- ``worsening``: loss, delay or jitter clearly rising over the last ~10 s while the video still plays — amber on the
  flight bar's «Зв’язок» and the window's top line before an outage. One spike (or two) never raises it: the rise must
  hold in at least 3 of the last 4 seconds and the last 4 s must stand clearly above the first 4.
"""

from __future__ import annotations

import time
from statistics import median

from PySide6.QtCore import Property, QObject, QTimer, Signal

import camera_temp
import flight_recorder

SAMPLE_S = 1.0  # one sample a second: the graph model changes ≤1×/s (≤10 Hz is the limit)
KEEP = 60
LONG_KEEP = 300  # the window's «Останні 5 хвилин»: the delay and the lost seconds, once a second
# The windows' charts (approved design 2026-12-15): the last 15 minutes in 5-second points (180 points), so QML gets a
# short list once a second, never 900 raw samples.
HISTORY_S = 900
HISTORY_STEP_S = 5
# The chain's thresholds (ConnectionCheck.qml): loss ≥3 % amber, ≥10 % red; the video's delay = the network's alone, one
# way (owner 2026-12-24): >100 ms amber, >250 red (150 / 300 to the screen less this PC's ≈50).
# «ping» = the network's round trip to the camera alone (owner 2026-12-11: «на верхній панелі тільки пінг мережі»):
# >100 ms amber, >200 red.
BANDS = {"loss": (3.0, 10.0), "delay": (100.0, 250.0), "jitter": (30.0, 60.0), "ping": (100.0, 200.0)}
# The trend: the last RECENT seconds against the first RECENT of a WINDOW-second stretch.
WINDOW = 10
RECENT = 4
# name: (how much it must rise, the least it must reach) — loss in percentage points, delay/jitter in ms.
RISE = {"loss": (1.5, 1.5), "delay": (40.0, 50.0), "jitter": (12.0, 20.0)}
HOLD_S = 5.0  # once said, kept this long after the rise stops: no flicker of the amber chip
WORDS = {"loss": "втрати ростуть", "delay": "затримка росте", "jitter": "відео йде дедалі нерівніше"}
UNITS = {"loss": " %", "delay": " мс", "jitter": " мс"}
# «Затримка зараз» on the flight bar (owner 2026-12-10): the newest second clearly above the minute's own normal (its
# median) — by the trend's rise and by half the normal (a slow link's +40 ms is noise) — is lit at once.
SPIKE_LEAST = 4  # known seconds before it the minute must have to know its normal


def spike(values) -> dict:
    """{now, normal, spike} of a delay series: ``normal`` = the median of the known seconds before the newest."""
    known = [v for v in list(values)[:-1] if v is not None]
    now = list(values)[-1] if values else None
    if now is None or len(known) < SPIKE_LEAST:
        return {"now": now, "normal": median(known) if known else None, "spike": False}
    normal = median(known)
    return {"now": now, "normal": normal, "spike": now - normal >= max(RISE["delay"][0], normal * 0.5)}


# The second camera's own lines (owner 2026-12-16: camera 2 = the USB camera's own stream on the video's port + 1): the
# same names with «2», judged by the same thresholds.
SECOND = {"loss2": "loss", "delay2": "delay", "ping2": "ping", "kbps2": "kbps"}
# Kept for the 15-minute charts only (the «Графіки потоків» window, owner 2026-12-16): frames per camera, the preset's
# target bitrate per camera, the ping to the drone and to the group server, the camera's temperature.
EXTRA = ("fps", "fps2", "target", "target2", "ping", "server", "temp")


def _number(value):
    """A number, or None (absent, not a number, not finite)."""
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number == number and abs(number) != float("inf") else None


def _call(obj, name, *args):
    """obj.name(*args), or a property's value; None when there is no such object or it fails."""
    if obj is None:
        return None
    try:
        found = getattr(obj, name)
        value = found(*args) if callable(found) else found
    except Exception:  # noqa: BLE001 — a chart point is never worth a crash
        return None
    return value.toVariant() if hasattr(value, "toVariant") else value


def _target(presets):
    """Camera 1's preset target (kbit/s): the fixed preset's, else what «Авто» set on the camera now."""
    want = _call(presets, "wantFor", 0) or {}
    now = _call(presets, "nowFor", 0) or {}
    return _number(want.get("bitrateKbps")) or _number(now.get("bitrateKbps"))


def second_extra(jitter_main, jitter_second) -> float:
    """How much later the second stream reaches the screen than the main one (ms): the same path and the same
    camera, so only its own unevenness beyond the main video's — the player waits that much more for it."""
    return max(0.0, float(jitter_second or 0) - float(jitter_main or 0))


def level_of(name: str, value) -> str:
    """'ok' / 'warn' / 'bad' by the chain's thresholds; '' when the value is unknown or has no thresholds."""
    name = SECOND.get(name, name)
    if value is None or name not in BANDS:
        return ""
    warn, bad = BANDS[name]
    if name == "loss":
        return "bad" if value >= bad else ("warn" if value >= warn else "ok")
    return "bad" if value > bad else ("warn" if value > warn else "ok")


def _num(value) -> str:
    text = f"{value:.1f}" if abs(value) < 10 and value != int(value) else f"{round(value)}"
    return text.replace(".", ",")


def _rising(values, rise, least) -> dict | None:
    """{from, to} when the series clearly rose over its last WINDOW samples, else None.

    Needs WINDOW known samples; a single spike (or two) never counts: the last RECENT samples' median must stand
    ``rise`` above the first RECENT's, reach ``least``, and at least RECENT-1 of them plus the newest must stay above
    the halfway mark."""
    tail = list(values)[-WINDOW:]
    if len(tail) < WINDOW or any(v is None for v in tail):
        return None
    first, last = median(tail[:RECENT]), median(tail[-RECENT:])
    halfway = first + rise / 2
    if last - first < rise or last < least:
        return None
    if sum(v >= halfway for v in tail[-RECENT:]) < RECENT - 1 or tail[-1] < halfway:
        return None
    return {"from": first, "to": last}


def worsening(history: dict) -> dict | None:
    """The first value rising (loss before delay before jitter): {name, from, to, text}, or None."""
    for name in ("loss", "delay", "jitter"):
        found = _rising(history.get(name) or [], *RISE[name])
        if found:
            unit = UNITS[name]
            return {
                "name": name,
                **found,
                "text": f"{WORDS[name]} {_num(found['from'])} → {_num(found['to'])}{unit}",
            }
    return None


def worse_at(values, times) -> str:
    """The clock time the value last stepped up a level (ok → amber/red, amber → red), '' when it never did."""
    rank = {"ok": 0, "warn": 1, "bad": 2}
    seen = ""
    previous = None
    for value, at in zip(values, times):
        level = rank.get(value, None) if isinstance(value, str) else None
        if level is None:
            continue
        if previous is not None and level > previous:
            seen = at
        previous = level
    return seen


def bucketed(samples: dict, step: int, total: int | None = None) -> dict:
    """Once-a-second samples folded into points of `step` seconds, the newest point last (it may be partial). `total`:
    how many samples were ever taken, so a point always covers the same seconds and the chart does not shimmer."""
    lost = samples.get("lost", [])
    n = len(lost)
    total = n if total is None else total
    names = [k for k in ("delay", "loss", "kbps", "delay2", "loss2", "kbps2", *EXTRA) if k in samples]
    out = {"lost": [], "step": step, "span": HISTORY_S} | {k: [] for k in names}
    a = 0
    while a < n:
        b = min(n, a + step - (total - n + a) % step)
        out["lost"].append(any(lost[a:b]))
        for name in names:
            part = [v for v in samples.get(name, [])[a:b] if v is not None]
            out[name].append(round(sum(part) / len(part), 2) if part else None)
        a = b
    return out


class LinkWatch(QObject):
    changed = Signal()

    def __init__(
        self,
        link_doctor,
        link_monitor,
        devices,
        connections,
        clock=time.monotonic,
        wall_clock=None,
        timer=True,
        record=flight_recorder.event,
    ):
        super().__init__()
        self._doctor = link_doctor
        self._monitor = link_monitor
        self._devices = devices
        self._connections = connections
        self._clock = clock
        self._wall = wall_clock or (lambda: time.strftime("%H:%M:%S"))
        self._record = record
        self._last_at = None
        self.second = None  # camera_thermal.ThermalRuntime: camera 2's own stream (its lines), None = none
        # For the «Графіки потоків» charts (None = that chart has no data): video_presets / second_presets runtimes,
        # the group server (its ping), the camera's features (its temperature).
        self.presets = None
        self.second_presets = None
        self.group = None
        self.camera = None
        self._series: dict[str, list] = {}
        self._clear()
        self._trend = None
        self._trend_until = -1e18
        self._timer = QTimer(self)
        self._timer.setInterval(int(SAMPLE_S * 1000))
        self._timer.timeout.connect(self.sample)
        if timer:
            self._timer.start()

    def _clear(self):
        self._series = {k: [] for k in ("loss", "delay", "ping", "kbps", "jitter", "lost", "at", *SECOND)}
        self._long = {k: [] for k in ("delay", "lost", "at")}
        self._hist = {k: [] for k in ("delay", "loss", "kbps", "lost", "delay2", "loss2", "kbps2", *EXTRA)}
        self._hist_total = 0
        self._hist_cache = None

    # --- QML ---------------------------------------------------------------------------------------------------
    @Property("QVariantMap", notify=changed)
    def graph(self):
        """{loss|delay|ping|kbps (and loss2|delay2|ping2|kbps2, camera 2's own): {values, levels, now, level, worseAt},
        lost: [bool], at: [HH:MM:SS]} for the last 60 s."""
        s = self._series
        out = {"lost": list(s["lost"]), "at": list(s["at"])}
        for name in ("loss", "delay", "ping", "kbps", *SECOND):
            values = list(s[name])
            levels = [level_of(name, v) for v in values]
            now = next((v for v in reversed(values) if v is not None), None)
            out[name] = {
                "values": values,
                "levels": levels,
                "now": now,
                "level": level_of(name, now) if now is not None else "",
                "worseAt": worse_at(levels, s["at"]),
                "bands": list(BANDS.get(SECOND.get(name, name), ())),
            }
        for name in ("delay", "ping", "delay2", "ping2"):
            jump = spike(s[name])
            out[name].update(normal=jump["normal"], spike=jump["spike"])
        return out

    @Property("QVariantMap", notify=changed)
    def longGraph(self):
        """{delay: [ms|None], lost: [bool], at: [HH:MM:SS], bands} for the last 5 minutes, one sample a second."""
        long = self._long
        return {
            "delay": list(long["delay"]),
            "lost": list(long["lost"]),
            "at": list(long["at"]),
            "bands": list(BANDS["delay"]),
        }

    @Property("QVariantMap", notify=changed)
    def history(self):
        """{delay: [ms|None], loss: [%|None], lost: [bool], step, span} for the last 15 minutes, a point per 5 s (the
        delay and the loss averaged, a point is «lost» when the link was lost any second of it)."""
        if self._hist_cache is None:
            self._hist_cache = bucketed(self._hist, HISTORY_STEP_S, self._hist_total)
        return self._hist_cache

    @Property(int, constant=True)
    def tempLimit(self):
        """The camera eases its video from this temperature (°C): the dashed line of the temperature chart."""
        return camera_temp.EASE_C

    @Property(bool, notify=changed)
    def worsening(self):
        return self._trend is not None

    @Property(str, notify=changed)
    def trendText(self):
        return self._trend["text"] if self._trend else ""

    # --- sampling ----------------------------------------------------------------------------------------------
    def _delay(self, device_id):
        split = getattr(self._doctor, "delaySplit", None) or {}
        if split.get("channel") is not None:
            return float(split["channel"])
        ping = self._ping(device_id)
        return None if ping is None else float(round(ping / 2))

    def _ping(self, device_id):
        """The network's round trip to the active camera over the chosen link (ms), None when unknown."""
        kind = (self._connections.selected or {}).get(device_id, "") if device_id else ""
        entry = (self._connections.statuses or {}).get(device_id, {}).get(kind, {}) if kind else {}
        latency = entry.get("latencyMs") if entry.get("state") == "available" else None
        return float(latency) if latency is not None else None

    def sample(self):
        """Once a second; extra calls within the second change nothing (no repaint storm)."""
        now = self._clock()
        if self._last_at is not None and now - self._last_at < SAMPLE_S * 0.9:
            return False
        self._last_at = now
        device_id = getattr(self._devices, "activeId", "") or ""
        if not device_id:
            if any(self._series.values()) or self._trend:
                self._clear()
                self._trend = None
                self.changed.emit()
            return True
        lost = bool(getattr(self._monitor, "lost", False))
        details = getattr(self._doctor, "details", None) or {}
        stream = bool(details.get("hasStream")) and not lost
        values = {
            "loss": float(details.get("lossPct") or 0) if stream else None,
            "jitter": float(details.get("jitterMs") or 0) if stream else None,
            "kbps": float(details.get("kbps") or 0) if stream else None,
            "delay": None if lost else self._delay(device_id),
            "ping": None if lost else self._ping(device_id),
            "lost": lost,
            "at": self._wall(),
        }
        values.update(self._second_values(values, lost))
        extra = self._extra_values(stream, lost)
        for name, value in values.items():
            series = self._series[name]
            series.append(value)
            del series[:-KEEP]
            if name in self._long:
                self._long[name].append(value)
                del self._long[name][:-LONG_KEEP]
            if name in self._hist and name not in extra:
                self._hist[name].append(value)
                del self._hist[name][:-HISTORY_S]
        for name, value in extra.items():
            self._hist[name].append(value)
            del self._hist[name][:-HISTORY_S]
        self._hist_total += 1
        self._hist_cache = None
        self._update_trend(now, lost)
        self.changed.emit()
        return True

    def _second_values(self, main: dict, lost: bool) -> dict:
        """Camera 2's own figures this second; None each while its stream does not come (a gap in its lines)."""
        second = self.second
        if lost or second is None or not getattr(second, "live", False):
            return dict.fromkeys(SECOND)
        extra = second_extra(main["jitter"], getattr(second, "jitterMs", 0.0))
        return {
            "loss2": float(getattr(second, "lossPct", 0.0) or 0.0),
            "kbps2": float(getattr(second, "kbps", 0) or 0),
            "delay2": None if main["delay"] is None else round(main["delay"] + extra, 1),
            "ping2": None if main["ping"] is None else round(main["ping"] + extra, 1),
        }

    def _extra_values(self, stream: bool, lost: bool) -> dict:
        """This second's figures for the «Графіки потоків» charts only; None each where there is none."""
        second = self.second
        second_live = not lost and second is not None and getattr(second, "live", False)
        out = dict.fromkeys(EXTRA)
        out["ping"] = None if lost else self._ping(getattr(self._devices, "activeId", "") or "")
        if stream:
            out["fps"] = _number(getattr(self._monitor, "fps", None))
            out["target"] = _target(self.presets)
        if second_live:
            out["fps2"] = _number(getattr(second, "fps", None))
            now = _call(self.second_presets, "now") or {}
            out["target2"] = _number(now.get("bitrateKbps")) if not now.get("paused") else None
        server = _number(getattr(self.group, "serverPingMs", None)) if self.group is not None else None
        out["server"] = server if server is not None and server >= 0 else None
        if not lost and self.camera is not None:
            health = ((getattr(self.camera, "features", None) or {}).get("health")) or {}
            out["temp"] = _number(health.get("tempC"))
        return out

    def _update_trend(self, now, lost):
        found = None if lost else worsening(self._series)
        if found:
            if self._trend is None:
                self._record("link-worsening", "зв’язок погіршується: " + found["text"], name=found["name"])
            self._trend, self._trend_until = found, now + HOLD_S
        elif self._trend is not None and (lost or now >= self._trend_until):
            self._trend = None
