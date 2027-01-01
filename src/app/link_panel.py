"""The flight bar's one judgement of the link (owner's approved design, 2026-12-23): «Керування», «Відео», ONE
message, the thin line under the bar and the sounds. Pure Python: fed with the station's own measurements a few times
a second (link_panel_runtime.py), it sends nothing to the drone.

Red only for (a) no fresh picture and (b) commands not reaching the drone. Yellow = clearly worse than this link's own
normal (learnt in the first seconds) held for a few seconds, or a delay over a fixed ceiling. A colour holds at least
HOLD_S and changes only on a steady change. No setting: the station decides.

``places`` gives each of the two buttons, «Зв’язок» and «Обладнання», its own colour. A standing or missing picture is
red on both at once, whatever its cause, until it is back (owner 2026-12-24: «Обладнання» used to follow once the cause
was known), so nothing changes over during the event. Commands not reaching the drone are red in their cause's place only
(owner 2026-12-23, bench 2.1.50: he switched his radio off and the red went to «Зв’язок»): the PC's radio, the flight
controller and the camera itself are «Обладнання», the path between the PC and the camera is «Зв’язок».

A station that only looks (another one of the group flies the camera and gets its video): no picture is not a fault
there. Red is then only the camera itself not answering this station (``cameraRed``).
"""

from __future__ import annotations

from collections import deque
from statistics import median

TICK_S = 0.2

# (a) No new frame for this long: the picture is not fresh.
FROZEN_S = 0.5
# No picture at all this long after «▶»: «немає» (link_monitor.STARTUP_GRACE_S).
STARTUP_S = 8.0
# (b) The camera's agent itself says «hold» / «failsafe» 0.5 s after the last command (its timeout_ms): red at once.
# Its answers come 2×/s; this long beyond that pace without one (≈1.2 s of silence, two answers missing) is red too.
# The station cannot read the flight controller's own failsafe time (no parameter it asks for says it), so these are
# fixed: under half of the usual 1.5–3 s of Betaflight / ArduPilot.
SILENT_RED_S = 0.7

# A station that only looks: the camera's answers missing this long is a lost link. Nothing is steered from here, so it
# is not in a hurry: one short break of the network is no alarm.
READER_SILENT_S = 3.0

# Yellow.
BASE_S = 10.0  # the link's own normal = the median of its first seconds
ENTER_S = 3.0  # the worse state must hold this long (80 % of the samples)
LEAVE_S = 3.0  # and be gone this long
RED_LEAVE_S = 1.0
# The red of the commands goes sooner when the camera itself confirms them again: its fresh answers say «active» for
# longer than one answer can read fresh (its pace, 0.5 s, and CONFIRM_LATE_S), so at least two of them did
# (bench 2.1.54: the red outlived the return by 1-2 s).
CONFIRM_S = 0.8
CONFIRM_LATE_S = 0.1  # an answer later than its pace by more is not «fresh»
HOLD_S = 2.0  # a colour is shown at least this long
EASE = 0.85  # while yellow the thresholds are a little lower: no flicker on the edge
# The video's delay here is the network's alone, one way (link_advice.delay_split «channel»; owner 2026-12-24). The
# whole to the screen used to be judged, against 150 ms; this PC's share in it was a constant ≈50 ms.
VIDEO_CEILING_MS = 100.0
VIDEO_PC_MS = 50.0  # …which «half of the normal over the normal» still counts, so it turns yellow where it did
CONTROL_CEILING_MS = 200.0  # the round trip of the commands (the red band of the ping on the charts)
DELAY_OVER_MS = 40.0  # over the normal by this…
DELAY_OVER_SHARE = 0.5  # …or by half of it, whichever is more
LOSS_PCT = 3.0  # video packets lost, and 2 points over the normal
LOSS_OVER_PCT = 2.0
CONTROL_LOSS_PCT = 20.0  # control frames lost over ~5 s
FPS_SHARE = 0.5  # under half of the normal frames
FROZEN_MS = 200.0  # the picture waited this long within the last second

TREND_NOW_S = 3.0
TREND_BEFORE_S = 10.0
TREND_LEAST_MS = 15.0
TREND_SHARE = 0.2
LATE_TICK_S = 0.4  # the screen itself stood: what it has not counted yet is not judged
QUIET_AFTER_RED_S = 5.0  # no yellow tone right after a red
LOSS_AFTER_RED_S = 6.0  # the control frames' loss is counted over ~5 s

RANK = {"off": 0, "ok": 1, "busy": 2, "warn": 3, "bad": 4}

TEXT_DELAY = "Відео запізнюється"
TEXT_BREAKS = "Відео з перебоями"
TEXT_COMMANDS_LATE = "Команди запізнюються"
TEXT_COMMANDS_LOST = "Команди губляться"
TEXT_ELSEWHERE = "Лише перегляд · відео йде станції, що керує"
TEXT_UNKNOWN = "камера не відповідає: невідомо, чи доходять команди"

# Why a channel is red → whose it is («controlsCause», «videoCause»; HardwareCheck.qml tells the camera's own fault from
# the path's by it). Commands: camera_agent.command_watch()'s «lostWhy»; anything else (the camera's agent in hold /
# failsafe, its answers late) is the path. Video: what link_doctor found («videoWhy»); until it names the camera itself,
# a standing picture is the path's.
WHY_RADIO = "пульт не відповідає"
CONTROL_CAUSE = {WHY_RADIO: "radio", "польотник не бере команди": "fc", "камера перезапустилась": "camera"}
VIDEO_CAUSE = {"camera-silent": "camera", "camera-service": "camera"}  # the camera answers and sends no video
PLACE = {"radio": "hardware", "fc": "hardware", "camera": "hardware", "link": "link"}


def _message(level, text, detail=""):
    return {"level": level, "text": text, "detail": detail}


class _Channel:
    """One of the two: its colour with the holding, its normal, its trend."""

    def __init__(self):
        self.level, self.since = "off", -1e9
        self.why = ""  # the yellow cause's words
        self.red_start = None
        self.red_end = -1e9
        self.red_seconds = 0
        self.unknown = False  # the camera does not answer: whether the commands arrive cannot be known
        self.cause = "link"  # of the red: «radio», «fc», «camera» or «link» (PLACE); kept until the red is gone
        self._clear_from = self._confirmed_from = None
        self.new_normal()

    def new_normal(self):
        self.base: dict[str, float] = {}
        self._learn: dict[str, list] = {}
        self._learn_from = None
        self.window: deque = deque()  # (t, the words of the worse state, "" = none)
        self.delays: deque = deque()  # (t, ms)

    def off(self, now):
        """Not this station's any more (or not yet): nothing is held, nothing learnt."""
        self.red_start = self._clear_from = self._confirmed_from = None
        self.level, self.since = "off", now
        self.new_normal()

    def learn(self, now, values: dict):
        if self.base:
            return
        if self._learn_from is None:
            self._learn_from = now
        for name, value in values.items():
            if value is not None:
                self._learn.setdefault(name, []).append(float(value))
        if now - self._learn_from >= BASE_S:
            self.base = {name: median(found) for name, found in self._learn.items() if found}

    def judge_yellow(self, now, why):
        """``why``: the words of what is worse now, "" = nothing. Returns "warn" while it counts."""
        self.window.append((now, why))
        while self.window and now - self.window[0][0] > max(ENTER_S, LEAVE_S):
            self.window.popleft()
        recent = [w for t, w in self.window if now - t <= ENTER_S]
        full = now - self.window[0][0] >= ENTER_S - TICK_S * 1.5
        said = [w for w in recent if w]
        if self.level == "warn":
            gone = full and not any(w for t, w in self.window if now - t <= LEAVE_S)
            if said:
                self.why = said[-1]
            return "ok" if gone else "warn"
        if full and len(said) >= 0.8 * len(recent):
            self.why = said[-1]
            return "warn"
        return "ok"

    def set(self, now, wanted):
        """The colour, held: a worse one at once, a better one only after HOLD_S."""
        if wanted == self.level:
            return
        if RANK[wanted] < RANK[self.level] and self.level in ("warn", "bad") and now - self.since < HOLD_S:
            return
        if self.level == "bad":
            self.red_end = now
        self.level, self.since = wanted, now

    def red(self, now, lost, confirmed=False, ageing=False) -> bool:
        """Is it red now; keeps the red a moment after the cause is gone, a shorter one while ``confirmed`` says the
        return itself. ``ageing``: the last answer is later than its pace — time alone does not end the red then (one
        answer reads «not lost» until it is 1.2 s old)."""
        if lost:
            if self.red_start is None:
                self.red_start = now
            self._clear_from = self._confirmed_from = None
            return True
        if self.red_start is None:
            return False
        if self._clear_from is None:
            self._clear_from = now
        if not confirmed:
            self._confirmed_from = None
        elif self._confirmed_from is None:
            self._confirmed_from = now
        sure = self._confirmed_from is not None and now - self._confirmed_from >= CONFIRM_S - TICK_S / 2
        if (sure or (not ageing and now - self._clear_from >= RED_LEAVE_S)) and now - self.since >= HOLD_S:
            self.red_start = self._clear_from = self._confirmed_from = None
            return False
        return True

    def trend(self, now, ms) -> str:
        if ms is not None:
            self.delays.append((now, float(ms)))
        while self.delays and now - self.delays[0][0] > TREND_NOW_S + TREND_BEFORE_S:
            self.delays.popleft()
        last = [v for t, v in self.delays if now - t <= TREND_NOW_S]
        before = [v for t, v in self.delays if now - t > TREND_NOW_S]
        if ms is None or not last or not before:
            return ""
        was, now_ms = median(before), median(last)
        step = max(TREND_LEAST_MS, was * TREND_SHARE)
        return "up" if now_ms - was >= step else ("down" if was - now_ms >= step else "flat")


def _over(value, base, ceiling, ease, extra=0.0) -> bool:
    if value is None:
        return False
    if value > ceiling * ease:
        return True
    return base is not None and value > base + max(DELAY_OVER_MS, (base + extra) * DELAY_OVER_SHARE) * ease


class LinkPanel:
    def __init__(self):
        self.reset()

    def reset(self):
        """A new flight: nothing learnt, nothing red."""
        self.video, self.controls = _Channel(), _Channel()
        self.camera = _Channel()  # a station that only looks: does the camera answer it
        self._started = self._last = None
        self._key = None
        self._commanded = False  # the commands have worked in this flight
        self._line = "off"

    # --- the two channels --------------------------------------------------------------------------------------
    def _video(self, now, s, late):
        ch = self.video
        age, seen = s.get("frameAge"), bool(s.get("seenFrame"))
        frozen = age is not None and age >= FROZEN_S if seen else now - self._started >= STARTUP_S
        if s.get("videoMine") is False and (not seen or age is None or age >= FROZEN_S):
            ch.off(now)
            self._started = now  # the pilot's station has it; when it is meant here, it is waited for as after «▶»
            return {"frozen": False, "word": "", "elsewhere": True}
        if late:
            frozen = ch.red_start is not None
        if s.get("restarting") and (frozen or not seen):
            ch.red_start = None
            ch.set(now, "busy")
            ch.window.clear()
            return {"frozen": False, "word": ""}
        word = "немає" if frozen else ""  # the same word as the controls (owner 2026-12-25); the message says which
        if not seen and not frozen:
            ch.set(now, "off")
            return {"frozen": False, "word": ""}
        ms = None if frozen else s.get("videoMs")
        if not frozen:
            ease = EASE if ch.level == "warn" else 1.0
            fps, loss = s.get("fps"), float(s.get("lossPct") or 0)
            base_fps, base_loss = ch.base.get("fps"), ch.base.get("loss", 0.0)
            why = ""
            if _over(ms, ch.base.get("ms"), VIDEO_CEILING_MS, ease, VIDEO_PC_MS):
                why = TEXT_DELAY
            elif (
                (loss >= LOSS_PCT * ease and loss >= base_loss + LOSS_OVER_PCT * ease)
                or (fps is not None and base_fps and fps < base_fps * FPS_SHARE / ease)
                or float(s.get("frozenMs") or 0) >= FROZEN_MS * ease
            ):
                why = TEXT_BREAKS
            yellow = ch.judge_yellow(now, why)
            ch.learn(now, {"ms": ms, "fps": fps, "loss": loss})
        if ch.red(now, frozen):
            if frozen:
                ch.cause = VIDEO_CAUSE.get(s.get("videoWhy") or "", "link")
                ch.red_seconds = max(1, int(max(age or 0, now - ch.red_start)))
                ch.window.clear()
            ch.set(now, "bad")
        else:
            ch.set(now, yellow)
        return {"frozen": frozen, "word": word, "seen": seen}

    def _controls(self, now, s, late):
        ch = self.controls
        if not s.get("controls"):
            ch.red_start = None
            ch.level, ch.since = "off", now
            ch.window.clear()
            return {"lost": False, "word": ""}
        state = s.get("agentState") or ""
        silent = float(s.get("silentS") or 0)
        lost = bool(s.get("lostWhy")) or state in ("hold", "failsafe") or silent >= SILENT_RED_S
        if late:
            lost = ch.red_start is not None
        if s.get("restarting") and (lost or state != "active"):
            ch.red_start = None
            ch.set(now, "busy")
            ch.window.clear()
            return {"lost": False, "word": ""}
        if state == "active" and not lost:
            self._commanded = True
        if not self._commanded:
            ch.set(now, "off")  # never worked in this flight: nothing is «lost» yet
            return {"lost": False, "word": ""}
        yellow = "ok"
        if not lost:
            ms, loss = s.get("rttMs"), float(s.get("ctrlLossPct") or 0)
            ease = EASE if ch.level == "warn" else 1.0
            why = ""
            if _over(ms, ch.base.get("ms"), CONTROL_CEILING_MS, ease):
                why = TEXT_COMMANDS_LATE
            # The count runs over ~5 s: right after a break it still holds that break, not a new trouble.
            elif loss >= CONTROL_LOSS_PCT * ease and now - ch.red_end >= LOSS_AFTER_RED_S:
                why = TEXT_COMMANDS_LOST
            yellow = ch.judge_yellow(now, why)
            ch.learn(now, {"ms": ms})
        # Not for the flight controller's own refusal: «active» says only that the camera has the commands.
        confirmed = not late and state == "active" and silent <= CONFIRM_LATE_S and ch.cause != "fc"
        if ch.red(now, lost, confirmed, ageing=silent > CONFIRM_LATE_S):
            if lost:
                # Only the way back may be cut, the commands still arriving (bench 2.1.53, F10).
                ch.unknown = silent >= SILENT_RED_S and not s.get("lostWhy")
                ch.cause = CONTROL_CAUSE.get(s.get("lostWhy") or "", "link")
                ch.red_seconds = max(1, int(max(silent, now - ch.red_start)))
                ch.window.clear()
            ch.set(now, "bad")
        else:
            ch.set(now, yellow)
        return {"lost": lost, "word": ("?" if ch.unknown else "немає") if lost else ""}

    def _camera(self, now, s, late):
        ch = self.camera
        if not s.get("reader") or s.get("controls"):
            ch.off(now)
            return False
        silent = float(s.get("silentS") or 0)
        lost = ch.red_start is not None if late else silent >= READER_SILENT_S
        if s.get("restarting") and lost:
            ch.red_start = None
            ch.set(now, "busy")
            return False
        if ch.red(now, lost):
            if lost:
                ch.red_seconds = max(1, int(max(silent, now - ch.red_start)))
            ch.set(now, "bad")
        else:
            ch.set(now, "ok")
        return lost

    # --- the message -------------------------------------------------------------------------------------------
    def _why_lost(self, s) -> str:
        state = s.get("agentState") or ""
        if s.get("lostWhy"):
            return s["lostWhy"]
        if state == "hold":
            held = s.get("holdS")
            up_to = f" до {held:g} с".replace(".", ",") if held else ""
            return f"камера тримає{up_to}, далі фейлсейв дрона"
        return "працює фейлсейв дрона" if state == "failsafe" else ""

    def _messages(self, s, video, controls, silent):
        v, c = self.video, self.controls
        frozen, lost = video["frozen"], controls["lost"]
        # Said in the red line itself: the amber note of it (FlightMessages.qml) stands behind a red one.
        taken = " · дрон може забрати інша станція" if s.get("mayTake") else ""
        picture = f"Картинка стоїть {v.red_seconds} с" if video.get("seen") else f"Відео немає {v.red_seconds} с"
        if frozen and lost and c.unknown:
            return [_message("bad", f"{picture} · {TEXT_UNKNOWN}")]
        if frozen and lost:
            return [_message("bad", f"{picture} і команди не доходять · {self._why_lost(s)}{taken}")]
        out = []
        if self.camera.level == "bad":
            seconds = self.camera.red_seconds
            text = f"Камера не відповідає {seconds} с · відновлюю зв’язок"
            out.append(_message("bad", text if silent else f"Камера не відповідала {seconds} с · знову відповідає"))
        if c.level == "bad":
            if lost:
                there = taken or (" · відео є" if v.level in ("ok", "warn") else "")
                if c.unknown:
                    text = f"Немає відповіді від камери {c.red_seconds} с · невідомо, чи доходять команди{there}"
                elif c.cause == "radio":  # the cause first: it is this PC's own radio, not the link
                    text = f"Пульт не відповідає {c.red_seconds} с · команди не доходять{there}"
                else:
                    text = f"Команди не доходять {c.red_seconds} с · {self._why_lost(s)}{there}"
                out.append(_message("bad", text))
            elif c.unknown:
                out.append(_message("bad", f"Камера не відповідала {c.red_seconds} с · знову відповідає"))
            else:
                out.append(_message("bad", f"Команди не доходили {c.red_seconds} с · знову доходять"))
        if v.level == "bad":
            if frozen:
                alive = " · керування працює" if c.level in ("ok", "warn") else ""
                out.append(_message("bad", picture + alive))
            else:
                out.append(_message("bad", f"Картинка стояла {v.red_seconds} с · знову йде"))
        if "busy" in (v.level, c.level, self.camera.level):
            out.append(_message("info", "Камера перезапускається · відео повернеться саме"))
        if v.level == "warn":
            out.append(_message("warn", v.why))
        if c.level == "warn":
            out.append(_message("warn", c.why))
        if not out and video.get("elsewhere"):
            out.append(_message("info", TEXT_ELSEWHERE))
        elif not out and v.level == "off":
            out.append(_message("info", "Чекаю відео від камери…"))
        return out

    def _part(self, ch, ms, word, trend, ceiling):
        level = ch.level
        if level == "off" and not word:
            return {"level": "off", "ms": None, "word": "", "trend": "", "share": 0.0}
        if word or level == "busy":
            ms, trend = None, ""
        share = 1.0 if word else (0.0 if ms is None else round(min(1.0, max(0.12, ms / (2 * ceiling))), 2))
        return {
            "level": level,
            "ms": None if ms is None else int(round(ms)),
            "word": word,
            "trend": trend,
            "share": share,
        }

    def _places(self) -> dict:
        """The colour of each of the two buttons: a standing picture is red on both, a red of the commands goes to its
        cause's place, the rest is the path's."""
        out = {"link": "off", "hardware": "off"}
        if self.video.level == "bad":
            return {"link": "bad", "hardware": "bad"}
        for ch in (self.video, self.controls, self.camera):
            place = PLACE[ch.cause] if ch.level == "bad" else "link"
            if RANK[ch.level] > RANK[out[place]]:
                out[place] = ch.level
        return out

    def update(self, now: float, s: dict) -> dict:
        """One look: {controls, video, line, message, other, videoRed, controlsRed, cameraRed, videoCause,
        controlsCause, places, sound}."""
        if self._started is None:
            self._started = now
        late = self._last is not None and now - self._last > LATE_TICK_S
        self._last = now
        if s.get("key") != self._key:
            self._key = s.get("key")
            self.video.new_normal()
            self.controls.new_normal()
        silent = self._camera(now, s, late)
        video = self._video(now, s, late)
        controls = self._controls(now, s, late)
        video_ms = None if video["frozen"] else s.get("videoMs")
        control_ms = None if controls["lost"] or not s.get("controls") else s.get("rttMs")
        video_part = self._part(self.video, video_ms, video["word"], self.video.trend(now, video_ms), VIDEO_CEILING_MS)
        control_part = self._part(
            self.controls, control_ms, controls["word"], self.controls.trend(now, control_ms), CONTROL_CEILING_MS
        )
        messages = self._messages(s, video, controls, silent)
        line = max((self.video.level, self.controls.level, self.camera.level), key=RANK.__getitem__)
        sound = ""
        if line == "bad" and self._line != "bad":
            sound = "red"
        elif line == "warn" and self._line in ("ok", "off"):
            if now - max(self.video.red_end, self.controls.red_end, self.camera.red_end) >= QUIET_AFTER_RED_S:
                sound = "yellow"
        self._line = line
        return {
            "controls": control_part,
            "video": video_part,
            "line": line,
            "message": messages[0] if messages else {},
            "other": messages[1:],
            "videoRed": self.video.level == "bad",
            "controlsRed": self.controls.level == "bad",
            "cameraRed": self.camera.level == "bad",
            "videoCause": self.video.cause if self.video.level == "bad" else "",
            "controlsCause": self.controls.cause if self.controls.level == "bad" else "",
            "places": self._places(),
            "sound": sound,
        }
