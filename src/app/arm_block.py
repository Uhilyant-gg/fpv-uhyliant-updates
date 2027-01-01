"""«Заборона арму» (owner, 2026-12-08: «просто при критичних помилках заборона арму і червоний значок біля обладнання»).

While the flight screen is open the station knows a CRITICAL problem: the link «bad»,
Starlink updating or rebooting (preflight_check, level "problem"), the camera held by «Підготовка» (e.g. «Оновити»
pending) or the video lost. Then ``reason`` says it: the flight bar's «Обладнання» is red with «ARM заборонено: …», and
with «Керування дроном через станцію» on, camera_agent keeps the arm switch off in the frames it sends. The switch is the
one the flight controller itself arms with (fc_switches: its channel and arming range, audit 2.1.26 A3); while it is not
known nothing is held, and «Обладнання» says so. The station never disarms a drone that is already armed (it only shows
red) and never sends an arm value. A non-critical problem (a low battery — owner 2026-12-21, GPS without a fix) is only
amber, nothing is blocked.

The drone's Starlink dish (owner 2026-12-16: «оновлення старлінк та потреба перезапуску забороняють арм») is read
straight from its update gate (starlink_safety) every tick, not only through the check at «Почати політ»: an update that
starts later, or a dish asking for a reboot, blocks arming the same way, and the block lifts by itself once the dish is
back and stable. Like every other reason it only holds the switch of a drone KNOWN disarmed (ArmHold).
"""

from __future__ import annotations

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot
from fc_switches import ARDU_ARM_US
from number_utils import number_or_none as _number
from preflight_check import problems as _preflight_problems

THROTTLE_LOW_US = 1050  # INAV calls the throttle raised from min_check on (1100 unless set lower; Betaflight 1050)
ARM_LOW = 1000  # where a held switch goes when that is outside its arming range (the usual case)
EVERY_MS = 500
RESTARTING = "камера перезапускається"
ARRIVING = "відео ще відкривається"  # a station that has just taken the drone over: no frame yet
ELSEWHERE = "йде станції, що керує"
# ArduPilot's rudder arming (ARMING_RUDDER ≥ 1) needs the yaw stick over 4000 of 4500 (≈1945 µs on 1000…2000 with its
# dead zone) for 2 s. While «Заборона арму» holds a drone KNOWN disarmed, the yaw goes out no further than this: 60 % of
# its travel, far from the gesture whatever the radio's end points; a disarmed drone does nothing with its yaw.
RUDDER_HOLD_US = 300  # from the centre (1500 µs)
RUDDER_CENTRE = 1500


# What the pilot reads during a ban when the station may not hold the ARM switch (never «станція тримає ARM» then).
HOLDS_NOTHING = "Польотник не сказав, який тумблер вмикає ARM: станція його не втримає. Не вмикайте ARM."
HOLDS_PREARM = (
    "Польотник назвав лише тумблер PREARM: станція тримає його вимкненим, тільки якщо він був вимкнений до заборони. "
    "Не вмикайте ARM."
)


def hold_note(switches) -> str:
    """ "" = the ARM switch «Заборона арму» holds is known. ``switches``: the ones the hold itself goes by, so the words stay
    when the controller's data are gone too (a ban and stale data come together)."""
    if arm_switches(main_entries(switches)):
        return ""
    return HOLDS_PREARM if arm_switches(switches) else HOLDS_NOTHING


def arm_switches(switches) -> list[tuple[int, list[tuple[int, int]]]]:
    """[(channel, [(from µs, to µs), …])] of the flight controller's ARM switches (fc_switches' "arm" entries with
    their ranges); [] when none is known."""
    out = []
    for item in switches or []:
        try:
            if item.get("kind") != "arm":
                continue
            ranges = [(int(lo), int(hi)) for lo, hi in item.get("armUs") or [] if int(lo) < int(hi)]
            if ranges:
                out.append((int(item["channel"]), ranges))
        except (AttributeError, KeyError, TypeError, ValueError):
            continue
    return out


def main_entries(switches) -> list[dict]:
    """The controller's switches without one that is only PREARM (Betaflight, INAV): that one is let go in flight."""

    def only_prearm(item):
        names = str(item.get("name") or "").split(", ")
        return "PREARM" in names and not any(n.startswith("ARM") for n in names)

    return [s for s in switches or [] if isinstance(s, dict) and not only_prearm(s)]


def _in(value, ranges) -> bool:
    return any(lo <= value < hi for lo, hi in ranges)


def arm_on(channels, switches) -> bool | None:
    """Do these channels put an ARM switch of the controller in its arming range? None: no ARM switch known (or the
    channels do not reach it)."""
    targets = arm_switches(switches)
    channels = list(channels or [])
    seen = [(ch, r) for ch, r in targets if 0 <= ch < len(channels)]
    if not seen:
        return None
    return any(_in(channels[ch], r) for ch, r in seen)


def may_arm(channels, switches) -> bool | None:
    """``arm_on`` for a frame that may arm the drone. A Betaflight whose list names PREARM and no ARM (ARM linked to another
    mode): it cannot arm with PREARM off, so that frame is sure to arm nothing; with PREARM on ARM may come at any moment."""
    main = main_entries(switches)
    if arm_switches(main):
        return arm_on(channels, main)
    return False if arm_on(channels, switches) is False else None


def hold_value(ranges) -> int | None:
    """A value outside every arming range: 1000 µs as a rule, else the other end, else any gap (None: none)."""
    for value in [ARM_LOW, 2000] + list(range(900, 2101, 25)):
        if not _in(value, ranges):
            return value
    return None


def checklist(
    problems,
    prepare_block=None,
    video_lost=False,
    telemetry=None,
    camera_temp=None,
    gps=None,
    restarting=False,
    video_wait="",
) -> list[dict]:
    """«Готовність до зльоту» (owner 2026-12-10, point 5): video, control, the flight controller, the battery, GPS and
    the camera's temperature, each {key, label, level, text}; level "ok" / "warn" / "bad" / "unknown". The SAME facts as
    ``critical`` (one truth): an item is "bad" exactly when ``critical`` names a reason (test_hardware_overview), so the
    ticks never disagree with «ARM заборонено»; the one exception is the camera the station itself restarts (grey: it is
    back by itself) and a new pilot's first picture. The rest is only amber or grey, never blocking."""
    problems = [dict(p or {}) for p in problems or []]
    block = dict(prepare_block or {})
    t = dict(telemetry or {})

    def problem(labels, level="problem"):
        return next((p for p in problems if p.get("level") == level and p.get("label") in labels), None)

    items = []
    if block.get("state"):
        items.append(("video", "Відео", "bad", "камера: " + str(block.get("text") or "ще не готова")))
    elif video_lost and restarting:
        items.append(("video", "Відео", "unknown", RESTARTING))
    elif video_lost:
        items.append(("video", "Відео", "bad", "відео втрачено"))
    elif video_wait:
        items.append(("video", "Відео", "unknown", ELSEWHERE if video_wait == "elsewhere" else ARRIVING))
    else:
        items.append(("video", "Відео", "ok", "є"))
    link = next(
        (p for p in problems if p.get("level") == "problem" and p.get("group") not in ("hardware", "starlink")), None
    )
    if link is not None:
        items.append(("control", "Зв’язок", "bad", f"{link.get('label', '')}: {link.get('text', '')}".strip(": ")))
    else:
        items.append(("control", "Зв’язок", "ok", "добрий"))
    dish = next((p for p in problems if p.get("level") == "problem" and p.get("group") == "starlink"), None)
    if dish is not None:
        # The dish's update ban is its own row (not «Зв’язок»: the link station↔camera is fine), but it still blocks ARM.
        items.append(("starlink", "Starlink", "bad", str(dish.get("text") or "антена оновлюється")))
    fc_live = t.get("connected") is True and t.get("health") != "stale"
    items.append(("fc", "Польотник", "ok" if fc_live else "warn", "дані надходять" if fc_live else "не видно"))
    if fc_live and arm_switches(t.get("fcSwitches")) and not arm_switches(main_entries(t.get("fcSwitches"))):
        # ARM linked to another mode: the hold keeps PREARM off instead, and cannot begin with PREARM already up (may_arm).
        text = "польотник називає лише PREARM: станція не дасть армити, тільки якщо PREARM уже вимкнений"
        items.append(("armguard", "Тумблер ARM", "warn", text))
    elif fc_live and not arm_switches(t.get("fcSwitches")):
        # audit 2.1.26 A3: the switch «Заборона арму» holds is the controller's own; not known = nothing held.
        items.append(("armguard", "Тумблер ARM", "unknown", "не знайдено в польотнику: станція не втримає ARM"))
    rudder = _number(t.get("armingRudder"))
    if fc_live and rudder is not None and rudder >= 1:
        # audit 2.1.37: ArduPilot's ARMING_RUDDER arms by the rudder stick (full right, throttle down). With the
        # station's control on, «Заборона арму» holds that stick too (ArmHold, rudderArm); from the pilot's own radio
        # nothing can be held.
        items.append(
            (
                "armrudder",
                "ARM стіком",
                "warn",
                "ARMING_RUDDER: польотник армиться стіком; під час «ARM заборонено» станція не дає стіку дійти до "
                "арму, лише коли керування йде через станцію",
            )
        )
    battery = next((p for p in problems if p.get("label") == "Батарея"), None)
    cell, left = _number(t.get("cellVoltage")), _number(t.get("batteryRemaining"))
    if battery is not None:
        items.append(("battery", "Батарея", "warn", str(battery.get("text") or "низька")))
    elif fc_live and cell is not None and cell > 0:
        items.append(("battery", "Батарея", "ok", f"{cell:.2f} В/банку".replace(".", ",")))
    elif fc_live and left is not None and left >= 0:
        items.append(("battery", "Батарея", "ok", f"{round(left)} %"))
    else:
        items.append(("battery", "Батарея", "unknown", "польотник не надсилає"))
    # gps: gps_source's state (its one verdict, owner 2026-12-10: no module / no fix on the ground = grey, amber only
    # when a fix is lost or the drone flies without one); an old (quiet, text, source) tuple is still taken.
    if isinstance(gps, dict) and gps.get("gpsLevel"):
        level = {"ok": "ok", "warn": "warn"}.get(gps["gpsLevel"], "unknown")
        items.append(("gps", "GPS", level, str(gps.get("gpsBrief") or gps.get("gpsValue") or "").removeprefix("GPS: ")))
    else:
        gps_quiet, gps_text, gps_from = tuple(gps or (False, "", ""))[:3]
        found = problem(("GPS",), level="attention")
        fix = _number(t.get("gpsFix"))
        if gps_quiet and not (fix is not None and fix >= 2 and fc_live):
            items.append(("gps", "GPS", "ok" if gps_from == "starlink" else "unknown", gps_text or "не потрібен"))
        elif found is not None:
            items.append(("gps", "GPS", "warn", str(found.get("short") or "немає фіксу").removeprefix("GPS: ")))
        elif fc_live and fix is not None and fix >= 3:
            items.append(("gps", "GPS", "ok", "3D-фікс"))
        else:
            items.append(("gps", "GPS", "unknown", "польотник не надсилає" if fix is None else "немає фіксу"))
    temp = _number(camera_temp)
    if temp is None:
        items.append(("temp", "Камера", "unknown", "температура ще невідома"))
    else:
        text = f"{round(temp)} °C"
        items.append(("temp", "Камера", "warn" if temp >= 80 else "ok", text + (" · гаряча" if temp >= 80 else "")))
    return [{"key": k, "label": label, "level": level, "text": text} for k, label, level, text in items]


def with_starlink(problems, starlink) -> list[dict]:
    """The problems with the dish's CURRENT update ban instead of the one seen at «Почати політ» (that one may be old,
    or the update may have started since)."""
    out = [dict(p or {}) for p in problems or [] if (p or {}).get("label") != "Starlink"]
    return out + _preflight_problems({}, {}, dict(starlink or {}))


def critical_zone(problems, prepare_block=None, video_lost=False, restarting=False, video_wait="") -> tuple[str, str]:
    """(the first critical reason, its zone): zone "starlink" when ONLY the dish's update ban blocks (the flight bar then
    leaves «Зв’язок» and «Обладнання» as they are: the ban is told in the message line and the «Starlink» window),
    "restart" when the video is gone because the station itself restarts the camera (``restarting``: held as before, but
    told calmly, bench 2.1.44), "arriving" while a new pilot waits for the first picture, else "other"; ("", "") when nothing blocks. The dish's reason comes last, any other one is named first."""
    dish = ""
    for p in problems or []:
        if (p or {}).get("level") == "problem":
            text = f"{p.get('label', '')}: {p.get('text', '')}".strip(": ")
            if p.get("group") == "starlink":
                dish = dish or text
            else:
                return text, "other"
    block = dict(prepare_block or {})
    if block.get("state"):
        return "камера: " + str(block.get("text") or "ще не готова"), "other"
    if video_lost:
        return (RESTARTING, "restart") if restarting else ("відео втрачено", "other")
    if video_wait == "arriving":
        return ARRIVING, "arriving"
    return (dish, "starlink") if dish else ("", "")


def critical(problems, prepare_block=None, video_lost=False) -> str:
    """The first critical reason, "" when none."""
    return critical_zone(problems, prepare_block, video_lost)[0]


class ArmBlock(QObject):
    changed = Signal()

    def __init__(
        self,
        problems=lambda: [],
        prepare_block=lambda: {},
        video_lost=lambda: False,
        telemetry=lambda: {},
        camera_temp=lambda: None,
        gps=lambda: (False, "", ""),
        starlink=None,
        restarting=lambda: False,
        video_wait=lambda: "",
        switches=lambda: None,
    ):
        super().__init__()
        self._switches = switches  # camera_agent.named_switches: this camera's, the last named while its data are gone
        self._starlink = starlink  # the drone dish's update ban (starlink_runtime.safety); None: only the preflight's
        self._problems, self._prepare_block, self._video_lost = problems, prepare_block, video_lost
        self._telemetry, self._camera_temp = telemetry, camera_temp
        self._gps = gps
        self._restarting = restarting  # the station itself restarts the flown camera (camera_journal)
        self._video_wait = video_wait  # link_monitor.video_wait: "elsewhere" / "arriving" / ""
        self._wait = self._hold_note = ""
        self._active = False
        self._reason = ""
        self._zone = ""
        self._checklist: list[dict] = []
        self._timer = QTimer(self)
        self._timer.setInterval(EVERY_MS)
        self._timer.timeout.connect(self.update)

    @Property(str, notify=changed)
    def reason(self):
        return self._reason

    @Property(str, notify=changed)
    def zone(self):
        """ "starlink": only the dish's update ban blocks; "restart": the camera the station restarts;
        "arriving": a new pilot's first picture; "other":
        anything else; "" when nothing blocks."""
        return self._zone

    @Property(str, notify=changed)
    def holdNote(self):
        """Why the station may not hold the ARM switch during a ban ("" = it does): said instead of «станція тримає»."""
        return self._hold_note

    @Slot(bool)
    def setActive(self, on):
        """Only while the flight screen is open (the station sends the drone's controls only then)."""
        self._active = bool(on)
        if self._active:
            self._timer.start()
        else:
            self._timer.stop()
        self.update()

    @Property("QVariantList", notify=changed)
    def checklist(self):
        """«Готовність до зльоту»: [] off the flight screen (nothing judged then)."""
        return list(self._checklist)

    def current(self) -> str:
        return self._reason

    def hold_reason(self) -> str:
        """For ArmHold. A station that only looks is told no «ARM заборонено» (it sends nothing), but the hold is ready:
        from its first frame as the pilot the switch is held until a picture came."""
        return self._reason or (ELSEWHERE if self._wait else "")

    @Slot()
    def update(self):
        reason, zone, items, wait, note = "", "", [], "", ""
        if self._active:
            try:
                note = hold_note(self._switches())
                problems, block, lost = self._problems(), self._prepare_block(), bool(self._video_lost())
                if self._starlink is not None:
                    problems = with_starlink(problems, self._starlink())
                restart = lost and bool(self._restarting())
                wait = self._video_wait()
                reason, zone = critical_zone(problems, block, lost, restart, wait)
                items = checklist(
                    problems, block, lost, self._telemetry(), self._camera_temp(), self._gps(), restart, wait
                )
            except Exception:  # noqa: BLE001 - nothing known = nothing blocked
                reason, zone, items, wait, note = "", "", [], "", ""
        self._wait = wait
        if (reason, zone, items, note) != (self._reason, self._zone, self._checklist, self._hold_note):
            self._reason, self._zone, self._checklist, self._hold_note = reason, zone, items, note
            self.changed.emit()


class ArmHold:
    """What camera_agent sends on the controller's ARM switch(es). While ``reason()`` says a critical problem and the
    drone is KNOWN disarmed, the switch goes out off (outside its arming range). Once held, it stays off until the
    pilot's own switch was seen off again: lifting the block while the switch is on would arm the drone by itself. A
    hold also goes on while the arm state turns unknown (audit 2.1.26 A2: telemetry goes stale exactly when the link is
    bad or the video lost; releasing then would send the real «on»). An armed drone is never touched, and a drone not
    known disarmed is never newly held, nor one that may have armed since it said «disarmed» (``may_start`` False, audit
    2.1.48 F3: the answers stopped right at take-off, the last one was still «disarmed»).
    No ARM switch known (fc_switches): nothing is held (``unknown``)."""

    def __init__(self, reason=lambda: ""):
        self._reason = reason
        self._targets: list = []
        self._rudder: dict | None = None  # ArduPilot ARMING_RUDDER: {channel, reversed} of the yaw that arms
        self.holding = False
        self._still_up = False  # the last frame: no reason any more, and the pilot's own switch is up
        self._main: list = []  # the targets without a switch that is only PREARM
        self.only_prearm = False  # the last frame: PREARM alone keeps the hold, ARM itself is not up

    @property
    def unknown(self) -> bool:
        return not self._targets

    @property
    def stuck(self) -> bool:
        """Held with no reason left: only the pilot's own switch going off ends it. Known from the first frame after the
        reason is gone; before it «holding» is only not cleared yet (bench 2.1.53, F3: said with the switch down)."""
        return self.holding and self._still_up and not self._reason()

    def forget(self):
        """The controls ended (left, handed over): the hold was about them."""
        self.holding = self._still_up = False

    def apply(self, channels, armed, switches=None, rudder=None, may_start=True):
        """``rudder``: telemetry's rudderArm (None = not given now: the last one stands; {} = rudder arming off)."""
        channels = list(channels)
        if switches is not None:
            self._targets = arm_switches(switches)  # kept while the controller's setup is not re-read
            self._main = arm_switches(main_entries(switches))
        if rudder is not None:
            self._rudder = dict(rudder) or None
        targets = [(ch, r) for ch, r in self._targets if 0 <= ch < len(channels)]
        yaw = _rudder_channel(self._rudder, len(channels))
        if (not targets and yaw is None) or armed is True or (armed is not False and not self.holding):
            self.holding = self._still_up = False
            return channels
        up = any(_in(channels[ch], r) for ch, r in targets)
        self.only_prearm = up and not any(_in(channels[ch], r) for ch, r in self._main if 0 <= ch < len(channels))
        if yaw is not None:
            up = up or _rudder_out(channels[yaw[0]], yaw[1])
        reason = bool(self._reason())
        self._still_up = up and not reason
        if (reason and (self.holding or may_start)) or (self.holding and up):
            self.holding = True
            for ch, ranges in targets:
                value = hold_value(ranges)
                if value is not None:
                    channels[ch] = value
            if yaw is not None:
                ch, rev = yaw
                limit = RUDDER_CENTRE - RUDDER_HOLD_US if rev else RUDDER_CENTRE + RUDDER_HOLD_US
                channels[ch] = max(channels[ch], limit) if rev else min(channels[ch], limit)
        else:
            self.holding = False
        return channels


def _rudder_channel(rudder, count) -> tuple[int, bool] | None:
    """(yaw index, reversed) of an ArduPilot that arms by the rudder stick, when the frames reach that channel."""
    try:
        ch = int((rudder or {})["channel"])
    except (KeyError, TypeError, ValueError):
        return None
    return (ch, bool(rudder.get("reversed"))) if 0 <= ch < count else None


def rudder_arms(channels, rudder) -> bool:
    """These channels hold the yaw stick where an ArduPilot with ``rudder`` (telemetry's rudderArm) may arm."""
    yaw = _rudder_channel(rudder, len(channels))
    return yaw is not None and _rudder_out(channels[yaw[0]], yaw[1])


def _rudder_out(value, reversed_) -> bool:
    """The yaw stick past what a hold lets out, on the arming side."""
    return value < RUDDER_CENTRE - RUDDER_HOLD_US if reversed_ else value > RUDDER_CENTRE + RUDDER_HOLD_US


THROTTLE = 2  # AETR: channel 3 is the throttle, while the radio's own order is not learned (stick_order)
# MSP_RC names the sticks in the controller's own order (roll, pitch, YAW, THROTTLE) whatever its channel map is; MAVLink
# RC_CHANNELS gives them raw, in the radio's order. The AUX channels keep their place in both.
MSP_THROTTLE = 3


def drone_throttle(protocol, mine) -> int:
    """Where the throttle is in the controller's read-back (rcChannels); ``mine``: the radio's own throttle channel."""
    return MSP_THROTTLE if str(protocol or "").upper() == "MSP" else mine


REAL_US = 800  # a channel below it is no switch's place: 0 = nothing came
MATCH_US = 100  # «the same»: within ~10 % of the 1000…2000 µs travel
ARM_IS_OFF = (
    "Тумблер ARM (канал {}) на вашому пульті вимкнено, а мотори увімкнені: увімкніть ARM, інакше дрон вимкне мотори в "
    "повітрі."
)
ARM_TIP = "Якщо дрон летить, ваш ARM має бути увімкнений, інакше дрон упаде."
MODE_STEPS_US = (
    1231,
    1361,
    1491,
    1621,
    1750,
)  # ArduPilot's six places of the mode switch (RC_Channel::read_6pos_switch)


class Ask(str):
    """No refusal: what the station cannot know, told to the person, who takes the drone by one more press (camera_agent)."""


NAMED_AT_ONCE = 3  # switches named in one hint (the window is small)
# «Disarmed» older than the channels by more than this is not the ground any more: the drone may have taken off since
# (Betaflight / INAV are asked every 0.5 s, ArduPilot says it once a second).
ARMED_BEHIND_S = 1.5


def armed_now(armed, armed_at, channels_at):
    """The arm state for a handover: a «disarmed» that stopped coming while the channels go on is not known (None)."""
    if armed is False and armed_at is not None and channels_at is not None and channels_at - armed_at > ARMED_BEHIND_S:
        return None
    return armed


def _switches_apart(mine, flying, targets) -> str:
    """«ANGLE» (канал 6): у дрона 1900, у вас 1000; … of the ``targets`` ((channel, name), …) that differ ("" = none)."""
    apart = [
        f"«{name}» (канал {ch + 1}): у дрона {flying[ch]:.0f}, у вас {mine[ch]:.0f}"
        for ch, name in targets
        if 0 <= ch < min(len(mine), len(flying)) and abs(mine[ch] - flying[ch]) > MATCH_US
    ]
    more = f"; ще {len(apart) - NAMED_AT_ONCE}" if len(apart) > NAMED_AT_ONCE else ""
    return "; ".join(apart[:NAMED_AT_ONCE]) + more


def _no_such_place(mine, flying, channels) -> bool:
    """One of the ``channels`` that differ reads back where a two-position switch never stands: the middle (Betaflight's and
    INAV's own 1500 with no radio) or 0 (an ArduPilot nobody gave channels to)."""
    return any(
        ch < len(flying)
        and abs(mine[ch] - flying[ch]) > MATCH_US
        and (flying[ch] < REAL_US or 1300 < flying[ch] < 1700)
        for ch in channels
    )


def _unnamed_arm(mine, flying, switches, whole, take) -> str:
    """On the known ground, the controller's switches not all named: an AUX of this radio that may be the ARM switch
    stands otherwise than the drone's ("" = none). A whole list without a sure ARM (``listed``) is a Betaflight / INAV's:
    ARM may follow any of its modes, at either end. A part of a list is always ArduPilot's (its options come one by one),
    where a switch below ARDU_ARM_US arms nothing: only those raised here or on the drone count."""
    listed = whole and switches is not None  # the whole list, and ARM may still follow a switch that is named in it
    named = {int(s.get("channel", -1)) for s in switches or [] if isinstance(s, dict)}
    if listed:
        named = {ch for ch, _ in arm_switches(main_entries(switches))}
    aux = [ch for ch in range(4, len(mine)) if ch not in named]
    if switches is not None and not whole:
        shown = list(flying or [])
        aux = [ch for ch in aux if max(mine[ch], shown[ch] if ch < len(shown) else 0) >= ARDU_ARM_US[0]]
    if flying is None and aux and whole:
        # Never named: any AUX may be ARM, on at either end of its travel, and a radio sends the unused ones too (1500).
        return (
            "Дрон не каже, який тумблер вмикає мотори (ARM), і не показує своїх каналів. Зачекайте кілька секунд; "
            "якщо напис не зникне, передати цей дрон на землі не можна."
        )
    if flying is None and not aux:
        return ""
    if flying is None and switches is not None:  # a low switch arms nothing there: the pilot's own way out
        names = ", ".join(str(ch + 1) for ch in aux)
        return (
            "Дрон ще не назвав, що вмикають ваші тумблери "
            f"на каналах {names}: вимкніть їх (має бути менше {ARDU_ARM_US[0]}). Або зачекайте даних."
        )
    if flying is None:
        return (
            "Немає даних польотника про канали дрона й про тумблер ARM. Зачекайте даних. Якщо напис не зникне за "
            "хвилину, польотник їх не дає: передати цей дрон на землі не можна."
        )
    apart = _switches_apart(mine, flying, [(ch, "AUX") for ch in aux])
    if not apart:
        if not whole and any(ch >= len(flying) and mine[ch] >= ARDU_ARM_US[0] for ch in aux):
            return "Станція ще читає з дрона, який тумблер вмикає мотори (ARM). Зачекайте."  # a channel not read back
        return ""
    stuck = _no_such_place(mine, flying, aux)
    if listed:
        more = " Якщо ваш тумблер так не стає, призначте в польотнику окремий тумблер для ARM." if stuck else ""
        return (
            "ARM у польотнику не має власного тумблера або прив’язаний ще й до іншого режиму. "
            f"Поставте тумблери, як у дрона: {apart}.{more}"
        )
    more = " Якщо ваш тумблер так не стає, передати цей дрон на землі не можна." if stuck else ""
    if whole:
        return f"Дрон не каже, який тумблер вмикає мотори (ARM). Поставте тумблери, як у дрона: {apart}.{more}"
    again = "" if take else " Не встигли — хай пілот передасть ще раз."
    return (
        f"Станція ще читає з дрона, який тумблер вмикає мотори (ARM): зачекайте.{again} "
        f"Або поставте тумблери, як у дрона: {apart}.{more}"
    )


def _place(value) -> int:
    """An ArduPilot switch: 0 low, 1 middle, 2 high; -1 = no such channel (RC_Channel::read_3pos_switch)."""
    return -1 if value < REAL_US else 0 if value < ARDU_ARM_US[0] else 1 if value <= 1800 else 2


def _ground_switch(mine, flying, switches) -> str:
    """ArduPilot, motors off: a function on a switch may act without ARM (ICE start, turtle, parachute, a relay that feeds the
    ignition), and the new radio's first frame flips it. One the drone shows raised must stand in the same place, any other
    must be low, which every switch can be; 0 = no radio since the controller's start, so no switch turned anything on."""
    for item in switches or []:
        ch = int(item.get("channel", -1))
        if not item.get("ground") or item.get("kind") == "arm" or not 0 <= ch < len(mine):
            continue
        new, old = _place(mine[ch]), _place(flying[ch]) if ch < len(flying or []) else -1
        name = f"Тумблер «{item.get('name')}» (канал {ch + 1})"
        if old > 0 and new != old:
            return (
                f"{name} діє і з вимкненими моторами: поставте його, як у дрона "
                f"(у дрона {flying[ch]:.0f}, у вас {mine[ch]:.0f})."
            )
        if new > 0 and new != old:
            return (
                f"{name} спрацює, щойно ви візьмете дрон: вимкніть його "
                f"(має бути менше {ARDU_ARM_US[0]}, у вас {mine[ch]:.0f})."
            )
    return ""


def _low_since_armed(since, targets) -> bool:
    """This station saw the motors start and all the ``targets`` (ARM switches) low from before that until now."""
    low, high = (list((since or {}).get(k) or []) for k in ("low", "high"))
    return all(
        ch < min(len(low), len(high)) and low[ch] >= REAL_US and high[ch] < min(lo for lo, _ in ranges)
        for ch, ranges in targets
    )


def stands(flying, last, count) -> list[float]:
    """What an ArduPilot / PX4 holds on each of ``count`` channels. ArduPilot's switch ignores a value outside 800…2200 and keeps
    its last place (RC_Channel::read_3pos_switch, read_6pos_switch → read_aux returns before debounce_completed), so what the
    last pilot sent over IP still counts after it has ended and the channel reads 0: ``last`` (rcHeld), the last real value
    this station saw. 0 = never seen."""
    rows = [list(flying or []), list(last or [])]
    return [next((v[ch] for v in rows if ch < len(v) and REAL_US < v[ch] < 2200), 0.0) for ch in range(count)]


def _numbers(channels) -> str:
    """Channels (0-based) as the person counts them: «канал 5», «канали 5, 7–16»; "" = none."""
    runs: list[list[int]] = []
    for ch in sorted(channels):
        if runs and ch == runs[-1][1] + 1:
            runs[-1][1] = ch
        else:
            runs.append([ch, ch])
    text = ", ".join(f"{a + 1}" if a == b else f"{a + 1}–{b + 1}" for a, b in runs)
    return text and f"канал{'' if text.isdigit() else 'и'} {text}"


def _unnamed_air(mine, seen, switches, whole, kept, arm_named, since):
    """Motors on or not known: the AUX channels the controller has not named. → (those to stand as the drone's, a question).
    Nobody knows what the first value on a channel never seen starts. ARM not named: one of those read low may be it, and the
    low value a receiver's own; then a low ARM stops the motors in the air. Only who saw them low since before the motors
    started (``since``) knows it is not so. A raised one there may be that ARM, so it is no refusal either."""
    named = {int(s.get("channel", -1)) for s in switches or [] if isinstance(s, dict)}
    aux = [ch for ch in range(4, len(mine)) if ch not in named and mine[ch] >= REAL_US]
    read = [ch for ch in aux if ch < len(seen) and seen[ch] >= REAL_US]
    low = [ch for ch in read if seen[ch] < ARDU_ARM_US[0]]
    arm_here = not arm_named and not arm_switches(switches)
    doubt = arm_here and bool(low) and not _low_since_armed(since, [(ch, [ARDU_ARM_US]) for ch in low])
    if whole and kept:
        doubt = False  # PX4 acts on a change only (ManualControl.cpp)
    free = low if doubt else []
    if not whole and not kept:
        doubt, free = True, read  # a Betaflight / INAV names them, or refuses, within seconds
    ask = [ch for ch in aux if ch not in read and kept]
    ask += [ch for ch in free if abs(mine[ch] - seen[ch]) > MATCH_US]
    compare = [(ch, "AUX") for ch in read if ch not in free]
    if not ask and not doubt:
        return compare, ""
    up = _numbers(ch for ch in aux if _place(mine[ch]) > 0)
    lead = "Дрон не каже" if whole else "Станція ще не знає (зачекайте)"
    what = "ARM" if arm_here else "перемикач режимів польоту"
    return compare, (
        f"{lead}, для чого {_numbers(ask or aux)}: там може бути {what}. "
        f"У вас увімкнено: {up or 'жодного'}." + (f" {ARM_TIP}" if arm_here else "")
    )


def _first_time(mine, item):
    """A switch of an ArduPilot this station never saw with a value: the first one it gets always acts
    (RC_Channel: switch_state starts at -1). → (refusal, question), both "" = this place does nothing bad in flight
    (fc_switches.FIRST_IN_FLIGHT)."""
    ch, first = item["channel"], item.get("first")
    place, name = _place(mine[ch]), f"«{item.get('name')}» (канал {ch + 1})"
    if first == "mode":
        step = 1 + sum(mine[ch] >= us for us in MODE_STEPS_US)
        return "", f"{name}: станція не знає, який режим зараз. Дрон увімкне режим №{step} із 6, як стоїть ваш тумблер."
    if first == "low" and place > 0:
        return f"Тумблер {name} спрацює, щойно ви візьмете дрон: опустіть його (має бути менше {ARDU_ARM_US[0]}).", ""
    if first == "high" and place < 2:
        return f"Тумблер {name} унизу небезпечний у польоті: підніміть його (має бути більше 1800).", ""
    if first in ("low", "high") or (first == "middle" and place == 1):
        return "", ""
    at = ("внизу", "посередині", "вгорі")[place]
    return "", f"{name}: станція не знає, як цей тумблер стоїть у дрона. Спрацює так, як у вас: зараз він {at}."


def _air_why(
    mine, flying, last, switches, armed, take, silent, throttle, drone_throttle, whole, kept, arm_named, since, held
):
    """handover_why with the motors on or not known. Every refusal names the place of a switch that ends it; what no place
    of a switch can answer is a question (Ask), never «after landing»: a drone in the air nobody may take is the worst."""
    seen = stands(flying, last, len(mine)) if kept else list(flying or [])
    ask = []
    arms = [(ch, r) for ch, r in arm_switches(switches) if ch < len(mine)]
    main = [(ch, r) for ch, r in arm_switches(main_entries(switches)) if ch < len(mine)]
    up = [ch for ch, r in main if _in(mine[ch], r)]
    read_on = [ch for ch, r in main if ch < len(seen) and _in(seen[ch], r)]
    # ARM read low with the motors on. Armed by the stick, seen from the start: the new switch must be low too, a raised one is
    # a switch-on the moment the motors stop. Else it may be a receiver's own low value: a low switch stops the motors in the
    # air, a raised one does nothing on an armed drone (AP_Arming::arm returns at once).
    by_stick = kept and armed is True and _low_since_armed(since, main)
    apart = bool(main) and not read_on and not by_stick
    if apart and armed is None:
        then = "увімкнено: якщо дрон стоїть, мотори запустяться" if up else "вимкнено: якщо дрон летить, він упаде"
        ask.append(f"Немає даних польотника: не видно, чи увімкнені мотори. Ваш ARM (канал {main[0][0] + 1}) {then}.")
    else:
        unseen = [ch for ch, _ in main if kept and seen[ch] < REAL_US]
        must = [ch for ch, _ in main if kept or not up] if apart else unseen
        for ch in must:
            if ch not in up:
                return ARM_IS_OFF.format(ch + 1)
        if apart and any(s.get("stop") and seen[s["channel"]] >= REAL_US for s in switches if s["channel"] in must):
            ask.append("У дрона може бути ввімкнено стоп моторів: якщо дрон стоїть, від вашого ARM мотори запустяться.")
        arms = [] if apart else [(ch, r) for ch, r in arms if ch < len(seen) and ch not in unseen]
        for ch, ranges in arms:
            on, should = _in(mine[ch], ranges), _in(seen[ch], ranges)
            if on and not should:
                return f"Тумблер на каналі {ch + 1} на вашому пульті увімкнено, а у дрона ні: вимкніть його."
            if should and not on:
                return ARM_IS_OFF.format(ch + 1)
    entries = [s for s in switches or [] if isinstance(s, dict)]
    if whole and entries and not arm_named:
        # ARM may follow any mode, also one that is no flight mode: every AUX but the ARM switch looked at above.
        names = {int(s.get("channel", -1)): str(s.get("name") or "AUX") for s in entries}
        modes = [(ch, names.get(ch, "AUX")) for ch in range(4, len(mine)) if ch not in {c for c, _ in main}]
    else:
        modes = [(int(s.get("channel", -1)), str(s.get("name") or "режим")) for s in entries if s.get("kind") == "mode"]
    # A flight mode on the ARM switch itself: «on» has more than one place. ARM read low: nothing to compare with.
    taken = {ch for ch, _ in modes}
    shared = [s for s in entries if s.get("modeToo") and s["channel"] not in taken and s["channel"] < len(mine)]
    off = {ch for ch, _ in main} - set(read_on)
    modes += [(s["channel"], str(s.get("name") or "ARM")) for s in shared if s["channel"] not in off]
    unnamed = ""
    if not whole or not (entries or arm_named):
        more, unnamed = _unnamed_air(mine, seen, switches, whole, kept, arm_named, since if armed is True else None)
        modes += more
    known = [(ch, name) for ch, name in modes if 0 <= ch < min(len(mine), len(seen)) and seen[ch] >= REAL_US]
    differ = _switches_apart(mine, seen, known)
    if differ:
        return f"Тумблери стоять не так, як у дрона: {differ}. Перемикайте, доки цей напис не зникне."
    if kept:
        new = [s for s in entries if s.get("kind") == "mode" and s["channel"] < len(mine) and not seen[s["channel"]]]
        new += [{**s, "first": "mode"} for s in shared if apart or not seen[s["channel"]]]
        for item in new:
            if mine[item["channel"]] >= REAL_US:  # else this radio gives nothing there either: nothing changes
                why, question = _first_time(mine, item)
                if why:
                    return why
                ask += [question] if question else []
    if (held or not take) and not silent and throttle < len(mine) and drone_throttle < len(seen):
        if seen[drone_throttle] < REAL_US:
            ask.append("Станція не бачить, який газ у дрона: поставте свій, як у пілота.")
        elif abs(mine[throttle] - seen[drone_throttle]) > MATCH_US:
            more = "більше" if mine[throttle] > seen[drone_throttle] else "менше"
            then = "забирайте керування" if take else "«Прийняти»"
            return f"Газ на вашому пульті {more}, ніж у дрона: виставте його так само (±10 %), тоді {then}."
    if silent:
        tip = "" if unnamed or main else f" {ARM_TIP}"
        ask.insert(0, f"Немає даних польотника про канали дрона. Зачекайте даних.{tip}")
    ask += [unnamed] if unnamed else []
    return Ask(" ".join(ask) + " Усе одно взяти дрон — натисніть ще раз.") if ask else ""


def handover_why(
    mine,
    flying,
    switches,
    armed,
    take=False,
    throttle=THROTTLE,
    drone_throttle=None,
    whole=True,
    kept=False,
    arm_named=None,
    since=None,
    held=False,
    received=None,
    last=None,
) -> str:
    """Why this station's radio must not take the drone now ("" = it may). Audit 2.1.26 A1: the new pilot's ARM switch,
    flight-mode switches and throttle must be where the drone flies on, else the first frame disarms it in the air (ARM
    off), changes its mode or jumps the throttle. ``flying``: the channels the flight controller takes now (its RC
    read-back, rcChannels), ``armed``: its arm state (None = not known: treated as maybe flying). ``take``: «Забрати
    керування» after the pilot fell silent — the drone is in its failsafe then (throttle there is the failsafe's), so
    the throttle is not compared, unless the agent still gives the drone the old pilot's channels (``held``: «Тримати»
    may be longer than the silence): then it would jump. On a drone KNOWN disarmed only the ARM switch counts, and it
    must be off: a flight mode does nothing while the motors are off, and with no pilot's radio the read-back is nobody's switch but the
    controller's own value (Betaflight / INAV: 1500 on every AUX, ArduPilot: 0), which a two-position switch never meets
    (two PCs, 2026-12-31). ``whole``: the controller named all its switches (fcSwitchesKnown); until then, or when it
    never names them, any AUX not named may be ARM: _unnamed_arm, in the
    air _unnamed_air. ``arm_named`` (fcArmNamed): every switch that arms is in the list; a whole list alone does not say so
    (Betaflight's linked ARM). ``throttle`` / ``drone_throttle``: the throttle's channel on this radio and in the
    controller's read-back (drone_throttle()). ``kept``: an ArduPilot, ``since``: its rcSinceArmed.
    ``received``: how many channels its own receiver gives (rcReceived): on the ground only those are its switches, what the
    last pilot sent over IP is not; in the air every channel of this radio counts (stands(), ``last``: its rcHeld), and the
    answer may be an Ask: taken by one more press. The answers
    as one table: docs/notes/control-fc.md, «WHO MAY TAKE THE DRONE», every row is played in test_handover_table.py."""
    drone_throttle = throttle if drone_throttle is None else drone_throttle
    mine = [float(v) for v in list(mine or [])]
    silent = flying is None or not any(
        [*flying, *(last or [])]
    )  # [] = it says «nothing comes there»: the last ones stay
    flying = [float(v) for v in list(flying or [])] or None
    if not mine:
        return "Пульт не дає каналів: увімкніть його й перевірте підключення."
    arms = [(ch, r) for ch, r in arm_switches(switches) if ch < len(mine)]
    if arm_named is None:
        arm_named = bool(arm_switches(main_entries(switches))) and whole
    if armed is not False:
        rest = (silent, throttle, drone_throttle, whole, kept, arm_named, since, held)
        return _air_why(mine, flying, last, switches, armed, take, *rest)
    if received is not None and flying:
        flying = flying[:received] or None
    for (
        ch,
        ranges,
    ) in arms:  # low, whatever is read back: after a lost link Betaflight keeps the last pilot's ARM switch there
        if _in(mine[ch], ranges):
            return f"Тумблер ARM (канал {ch + 1}) на вашому пульті увімкнено, а мотори вимкнені: вимкніть його."
    why = _ground_switch(mine, flying, switches)
    if not why and not arm_named:
        why = _unnamed_arm(mine, flying, switches, whole, take)
    if not why and not kept and throttle < len(mine) and mine[throttle] >= THROTTLE_LOW_US:
        # INAV's fixed_wing_auto_arm (with MOTORSTOP) arms by the throttle alone, no switch needed; not read, so asked of all.
        why = f"Опустіть газ на пульті (у вас {mine[throttle]:.0f}): деякі дрони вмикають мотори самим газом."
    return why
