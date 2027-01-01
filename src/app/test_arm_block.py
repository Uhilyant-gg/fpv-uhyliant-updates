"""«Заборона арму» (owner, 2026-12-08): critical problems block arming; never a disarm in the air."""

from PySide6.QtCore import QCoreApplication

import arm_block as ab
from test_camera_agent import make

APP = QCoreApplication.instance() or QCoreApplication([])


def test_only_critical_problems_block():
    gps = {"label": "GPS", "text": "немає фіксу", "group": "hardware", "level": "attention"}
    battery = {"label": "Батарея", "text": "3,40 В на банку", "group": "hardware", "level": "problem"}
    assert ab.critical([gps]) == "", "GPS without a fix is only amber"
    assert ab.critical([gps, battery]) == "Батарея: 3,40 В на банку"
    assert ab.critical([], {"state": "update", "text": "Є нова прошивка · Оновити"}).startswith("камера: Є нова")
    assert ab.critical([], {}, video_lost=True) == "відео втрачено"
    assert ab.critical([], {}) == ""


def test_the_dish_ban_alone_is_zone_starlink_and_any_other_reason_wins():
    dish = {"label": "Starlink", "text": "оновлення 25%", "group": "starlink", "level": "problem"}
    battery = {"label": "Батарея", "text": "3,40 В на банку", "group": "hardware", "level": "problem"}
    assert ab.critical_zone([dish]) == ("Starlink: оновлення 25%", "starlink")
    assert ab.critical_zone([dish, battery]) == ("Батарея: 3,40 В на банку", "other"), "another reason is named first"
    assert ab.critical_zone([dish], {}, True) == ("відео втрачено", "other")
    assert ab.critical_zone([]) == ("", "")
    block = ab.ArmBlock(problems=lambda: [dish])
    block.setActive(True)
    assert block.reason.startswith("Starlink") and block.zone == "starlink", "ARM stays forbidden"
    link = [i for i in block.checklist if i["key"] == "control"][0]
    assert link["level"] == "ok", "the link station↔camera is fine during an update"


def test_the_reason_is_known_only_on_the_flight_screen():
    problems = [{"label": "Зв’язок", "text": "поганий", "level": "problem"}]
    block = ab.ArmBlock(problems=lambda: problems)
    assert block.reason == ""
    block.setActive(True)
    assert block.reason == "Зв’язок: поганий"
    problems.clear()
    block.update()
    assert block.reason == ""
    problems.append({"label": "Starlink", "text": "оновлюється", "level": "problem"})
    block.setActive(False)
    assert block.reason == ""


ARM5 = [{"channel": 4, "name": "ARM", "kind": "arm", "block": True, "armUs": [[1700, 2100]]}]


def test_a_hold_never_starts_when_the_drone_may_have_armed_meanwhile():
    """Audit 2.1.48 F3: the last «disarmed» is older than the ARM that went out: a low now would stop the motors."""
    hold = ab.ArmHold(lambda: "відео втрачено")
    up = [1500, 1500, 1000, 1500, 2000]
    assert hold.apply(up, False, ARM5, may_start=False) == up and not hold.holding
    assert hold.apply(up, False, ARM5)[4] == ab.ARM_LOW
    assert hold.apply(up, False, ARM5, may_start=False)[4] == ab.ARM_LOW, "begun on the ground: it goes on"


def test_hold_keeps_the_switch_low_until_the_pilot_lowers_it_and_never_touches_an_armed_drone():
    reason = {"now": "відео втрачено"}
    hold = ab.ArmHold(lambda: reason["now"])
    up = [1500, 1500, 1000, 1500, 2000]
    assert hold.apply(up, False, ARM5)[4] == ab.ARM_LOW and hold.holding
    assert hold.apply(up, True) == up, "an armed drone is never disarmed by the station"
    assert hold.apply(up, False)[4] == ab.ARM_LOW
    reason["now"] = ""
    assert hold.apply(up, False)[4] == ab.ARM_LOW, "the block lifted with the switch up: it would arm by itself"
    down = up[:4] + [1000]
    assert hold.apply(down, False) == down and not hold.holding
    assert hold.apply(up, False) == up, "the pilot arms again on purpose"
    fresh = ab.ArmHold(lambda: "відео втрачено")
    assert fresh.apply(up, None, ARM5) == up, "not known disarmed and not held: never newly touched"


def test_still_held_is_told_only_when_the_switch_is_really_up():
    """Bench 2.1.53, F3: «тумблер ARM лишився увімкненим» in the second the link came back, with the switch down: the
    question came before the next frame, when «holding» was not cleared yet."""
    reason = {"now": "відео втрачено"}
    hold = ab.ArmHold(lambda: reason["now"])
    up = [1500, 1500, 1000, 1500, 2000]
    down = up[:4] + [1000]
    hold.apply(down, False, ARM5)
    reason["now"] = ""
    assert hold.holding and not hold.stuck, "no frame since: not known"
    hold.apply(down, False)
    assert not hold.stuck
    reason["now"] = "відео втрачено"
    hold.apply(up, False)
    reason["now"] = ""
    assert not hold.stuck
    assert hold.apply(up, False)[4] == ab.ARM_LOW and hold.stuck, "up after the reason is gone: told"
    reason["now"] = "відео втрачено"
    assert not hold.stuck
    hold.apply(up, False)
    reason["now"] = ""
    assert not hold.stuck, "a new ban: judged anew"
    hold.apply(up, True)
    assert not hold.stuck and not hold.holding


def test_a_hold_kept_by_prearm_alone_names_that_switch():
    reason = {"now": "відео втрачено"}
    hold = ab.ArmHold(lambda: reason["now"])
    prearm = {"channel": 5, "name": "PREARM", "kind": "arm", "block": True, "armUs": [[1700, 2100]]}
    both, alone = [1500, 1500, 1000, 1500, 2000, 1900], [1500, 1500, 1000, 1500, 1000, 1900]
    hold.apply(both, False, ARM5 + [prearm])
    reason["now"] = ""
    hold.apply(both, False)
    assert hold.stuck and not hold.only_prearm
    assert hold.apply(alone, False)[5] == ab.ARM_LOW and hold.stuck and hold.only_prearm
    assert hold.apply(both, False)[4] == ab.ARM_LOW and not hold.only_prearm, "nothing arms by itself"
    down = alone[:5] + [1000]
    assert hold.apply(down, False) == down and not hold.stuck


def test_a_hold_goes_on_when_the_arm_state_turns_unknown():
    """Audit 2.1.26 A2: the telemetry goes stale exactly when the link is bad or the video lost (the block's reasons):
    armed → None must not release a held switch, or the real «on» goes out and may arm the drone without video."""
    reason = {"now": "Зв’язок: поганий"}
    hold = ab.ArmHold(lambda: reason["now"])
    up = [1500, 1500, 1000, 1500, 2000]
    assert hold.apply(up, False, ARM5)[4] == ab.ARM_LOW
    for _ in range(3):
        assert hold.apply(up, None, None)[4] == ab.ARM_LOW and hold.holding, "unknown: still held"
    reason["now"] = ""
    assert hold.apply(up, None)[4] == ab.ARM_LOW, "the block lifted, the switch still up: held"
    down = up[:4] + [1000]
    assert hold.apply(down, None) == down and not hold.holding, "the pilot lowered it: released"
    assert hold.apply(up, None) == up, "and not held again while unknown"


def test_the_hold_takes_the_controllers_own_arm_switch():
    """Audit 2.1.26 A3: ARM on AUX3 (channel 7): that one is held, channel 5 (a mode here) is left alone; nothing known =
    nothing held (and «Обладнання» says so); an arming range at the bottom is held at the top."""
    hold = ab.ArmHold(lambda: "батарея")
    aux3 = [{"channel": 6, "name": "ARM", "kind": "arm", "block": True, "armUs": [[1300, 2100]]}]
    channels = [1500, 1500, 1000, 1500, 1800, 1500, 1900, 1000]
    out = hold.apply(channels, False, aux3)
    assert out[6] == ab.ARM_LOW and out[4] == 1800, "channel 5 is a mode here: never forced"
    unknown = ab.ArmHold(lambda: "батарея")
    assert unknown.apply(channels, False, []) == channels and unknown.unknown and not unknown.holding
    assert unknown.apply(channels, False, None) == channels
    low_arms = [{"channel": 4, "name": "ARM", "kind": "arm", "block": True, "armUs": [[900, 1300]]}]
    held = ab.ArmHold(lambda: "батарея").apply([1500] * 4 + [1000], False, low_arms)
    assert held[4] == 2000, "this controller arms at the bottom: held at the top, never at 1000"
    assert ab.hold_value([(900, 2125)]) is None, "always armed: no value to hold"
    assert ab.arm_on([1000] * 7, aux3) is False and ab.arm_on([1000] * 6 + [1400], aux3) is True
    assert ab.arm_on([1500] * 5, aux3) is None and ab.arm_on([1500] * 8, None) is None


def test_the_readiness_list_says_when_the_arm_switch_is_not_known():
    live = {"connected": True, "health": "ok"}
    keys = [i["key"] for i in ab.checklist([], telemetry=live)]
    assert "armguard" in keys, "the controller answers but no ARM switch is known: nothing can be held"
    item = next(i for i in ab.checklist([], telemetry=live) if i["key"] == "armguard")
    assert item["level"] == "unknown" and "не втримає" in item["text"]
    assert "armguard" not in [i["key"] for i in ab.checklist([], telemetry={**live, "fcSwitches": ARM5})]
    prearm = {**ARM5[0], "name": "PREARM"}
    assert "PREARM" in ab.hold_note([prearm]) and ab.hold_note(None) == ab.hold_note([]) == ab.HOLDS_NOTHING
    assert ab.hold_note(ARM5) == ab.hold_note(ARM5 + [prearm]) == ""
    item = next(i for i in ab.checklist([], telemetry={**live, "fcSwitches": [prearm]}) if i["key"] == "armguard")
    assert item["level"] == "warn" and "PREARM" in item["text"], "ARM linked to another mode: never silent"
    assert "armguard" not in [i["key"] for i in ab.checklist([], telemetry={**live, "fcSwitches": ARM5 + [prearm]})]
    assert "armguard" not in [i["key"] for i in ab.checklist([], telemetry={})], "no controller: «Польотник» says it"


def test_the_agent_sends_the_switch_low_while_blocked(tmp_path):
    agent, shell, sock, telemetry, actions = make(tmp_path)
    telemetry.telemetry = {"armed": False, "fcSwitches": ARM5}
    agent.setEnabled(True)
    reason = {"now": "Батарея: замало"}
    agent.arm_hold = ab.ArmHold(lambda: reason["now"])
    actions.channels = [1500, 1500, 1000, 1500, 2000]
    agent._send()
    assert agent._sent[4] == ab.ARM_LOW and agent._sent[:4] == [1500, 1500, 1000, 1500]
    telemetry.telemetry = {"armed": None}
    agent._send()
    assert agent._sent[4] == ab.ARM_LOW, "the telemetry went stale: the hold goes on (A2)"
    telemetry.telemetry = {"armed": True}
    agent._send()
    assert agent._sent[4] == 2000, "in the air the station only shows red"


def test_handover_compares_the_new_radio_with_the_drone():
    """Audit 2.1.26 A1: ARM off on the new radio while the drone flies armed = a disarm in the air; a mode switch or
    the throttle elsewhere = a jump. Refused with what to set; «Забрати» after silence skips the throttle (failsafe)."""
    switches = ARM5 + [{"channel": 5, "name": "ANGLE", "kind": "mode", "block": True}]
    flying = [1500, 1500, 1400, 1500, 1900, 1300, 1500, 1500]
    same = list(flying)
    assert ab.handover_why(same, flying, switches, True) == ""
    arm_off = same[:4] + [1000] + same[5:]
    assert "(канал 5): у дрона вгорі (1900), у вас внизу (1000)" in ab.handover_why(arm_off, flying, switches, True)
    mode = same[:5] + [1800] + same[6:]
    assert "ANGLE" in ab.handover_why(mode, flying, switches, True)
    throttle = same[:2] + [1000] + same[3:]
    assert "Газ" in ab.handover_why(throttle, flying, switches, True)
    assert ab.handover_why(throttle, flying, switches, True, take=True) == "", "take: the failsafe's throttle differs"
    held = ab.handover_why(throttle, flying, switches, True, take=True, held=True)
    assert "Газ" in held, "the agent still gives the drone the old pilot's throttle"
    assert ab.handover_why(same[:2] + [1480] + same[3:], flying, switches, True) == "", "within 10 %"
    assert "даних" in ab.handover_why(same, None, switches, None), "nothing known: not blind"
    assert "даних" in ab.handover_why(same, None, switches, True)
    ground = [1500, 1500, 1000, 1500, 1000]
    assert ab.handover_why(ground[:4] + [2000], None, ARM5, False).startswith("Тумблер ARM"), "would arm on the ground"
    assert ab.handover_why(ground, None, ARM5, False) == ""
    for up in (988, 2012):
        assert "Зачекайте" in ab.handover_why(ground[:4] + [up], None, None, False), "ARM not known, nothing read: wait"
    aux = flying[:6] + [1900] + flying[7:]
    assert "AUX" in ab.handover_why(aux, flying, None, True), "switches unknown: every AUX compared"


ANGLE6 = ARM5 + [{"channel": 5, "name": "ANGLE", "kind": "mode", "block": True}]
# What a controller reads back when nobody gives it channels: Betaflight / INAV start every AUX at 1500 with ARM off,
# ArduPilot says 0; after a lost link Betaflight keeps the last pilot's switches (ARM up too).
NOBODY = {
    "Betaflight / INAV": [1500, 1500, 1500, 885, 1675, 1500, 1500, 1500],
    "ArduPilot": [0] * 8,
    "Betaflight after a lost link": [1500, 1500, 1500, 1000, 1900, 1900, 1500, 1500],
}


def test_modes_are_not_compared_on_a_drone_known_disarmed():
    """Two PCs, 2026-12-31: the pilot's station had no radio, the controller's channel 6 stood at its own 1500, which a
    two-position switch never meets: the drone could not be handed over on the ground."""
    for who, flying in NOBODY.items():
        for mode in (988, 1500, 2012):
            for take in (False, True):
                mine = [1500, 1500, 988, 1500, 988, mode, 1500, 1500]
                assert ab.handover_why(mine, flying, ANGLE6, False, take) == "", (who, mode)
                up = mine[:4] + [2012] + mine[5:]
                why = ab.handover_why(up, flying, ANGLE6, False, take)
                assert "вимкніть його" in why, (who, "ARM up with the motors off: always refused")


def test_in_the_air_or_unknown_the_modes_are_compared_as_before():
    flying = [1500, 1500, 1500, 1500, 1900, 1900, 1500, 1500]
    other = flying[:5] + [988] + flying[6:]
    for armed in (True, None):
        for take in (False, True):
            why = ab.handover_why(other, flying, ANGLE6, armed, take)
            values = ("", "") if take else (" (1900)", " (988)")  # «Забрати» asks: it is no ARM
            assert "«ANGLE» (канал 6): у дрона вгорі{}, у вас внизу{}".format(*values) in why and "пілот" not in why
            assert isinstance(why, ab.Ask) is take


def test_a_drone_that_may_fly_is_never_told_to_switch_arm_off():
    """The pilot lost in flight: the motors run on, the read-back may show the failsafe's own low ARM channel."""
    flying = [1500, 1500, 1000, 1500, 988, 1900, 1500, 1500]
    up, down = [1500, 1500, 1000, 1500, 2012, 1900, 1500, 1500], [1500, 1500, 1000, 1500, 988, 1900, 1500, 1500]
    for take in (False, True):
        for mine in (up, down):
            for armed in (True, None):
                why = ab.handover_why(mine, flying, ANGLE6, armed, take)
                assert isinstance(why, ab.Ask) is take, "not known: the person decides, or the pilot flies on"
                assert "мотори запустяться" in why and "він упаде" in why and "вимкніть" not in why
                assert ("не видно, чи увімкнені мотори" in why) is (armed is None)


def test_a_prearm_switch_let_go_in_flight_is_not_the_arm_switch():
    prearm = {"channel": 5, "name": "PREARM", "kind": "arm", "block": True, "armUs": [[1700, 2100]]}
    second = {**prearm, "name": "ARM"}
    flying = [1500, 1500, 1000, 1500, 1900, 1000]
    for switches in (ARM5 + [prearm], ARM5 + [second]):
        for armed in (True, None):
            assert ab.handover_why(flying, flying, switches, armed) == "", "as the drone flies on: one of them on"
            why = ab.handover_why(flying[:4] + [1000, 1000], flying, switches, armed)
            assert "(канал 5): у дрона вгорі" in why and not isinstance(why, ab.Ask)
    failsafe = flying[:4] + [1000, 1000]
    held = flying[:4] + [1000, 1900]
    for mine in (held, flying):  # the drone's ARM reads low, also when its PREARM alone is on
        for read in (failsafe, held):
            assert "вимкніть" not in ab.handover_why(mine, read, ARM5 + [prearm], True)
    assert isinstance(ab.handover_why(flying, held, ARM5 + [second | {"channel": 6}], True, True), ab.Ask)
    assert "вимкніть" in ab.handover_why(held, failsafe, ARM5 + [prearm], False), "on the ground neither may be on"


def test_every_wrong_switch_is_named_at_once():
    """An offer lives 15 s: no time to learn of the switches one by one."""
    modes = [{"channel": c, "name": f"M{c}", "kind": "mode", "block": True} for c in (5, 6, 7, 8, 9)]
    flying = [1500] * 4 + [1900] + [1000] * 5
    why = ab.handover_why([1500] * 4 + [1900] + [2000] * 5, flying, ARM5 + modes, True)
    assert "«M5» (канал 6)" in why and "«M7» (канал 8)" in why and "ще 2" in why


def test_on_the_ground_an_arm_switch_not_known_yet_is_not_guessed():
    """Any AUX may be the ARM switch: they are compared until the controller has named it."""
    flying = [1500] * 8
    mine = [1500, 1500, 988, 1500, 2012, 1500, 1500, 1500]
    part = [{"channel": 7, "name": "режими польоту", "kind": "mode", "block": True}]
    for switches, whole in ((None, False), (None, True), (part, False)):
        why = ab.handover_why(mine, flying, switches, False, whole=whole)
        assert "ARM" in why and "канал 5" in why, (switches, whole)
        assert ab.handover_why(flying[:2] + [988] + flying[3:], flying, switches, False, whole=whole) == ""
    assert (
        ab.handover_why(mine, flying, part, False, whole=True, arm_named=True) == ""
    ), "an ArduPilot armed by the stick"
    assert "канал 5" in ab.handover_why(mine, flying, part, False, whole=True), "a whole list is no word on ARM"
    late = ab.handover_why(mine, flying, None, False, whole=False)
    assert "ще раз" in late and "ще раз" not in ab.handover_why(mine, flying, None, False, take=True, whole=False)
    never = ab.handover_why(mine, flying, None, False, whole=True)
    assert "не каже" in never and "зачекайте" not in never.lower(), "a controller that never names them: no waiting"


def test_a_raised_switch_the_drone_does_not_read_back_waits():
    mine = [1500, 1500, 988, 1500] + [988] * 5 + [2012]
    for switches in (None, []):
        assert "Зачекайте" in ab.handover_why(mine, [988] * 8, switches, False, whole=False)
        assert ab.handover_why(mine[:9] + [988], [988] * 8, switches, False, whole=False) == ""


def test_a_part_of_ardupilots_list_may_miss_a_second_arm_switch():
    """Its options come one by one: an ARM switch is named, another AUX may be one too. A low switch arms nothing there."""
    for flying in ([0] * 8, None):
        low = [1500, 1500, 988, 1500, 988, 988, 988, 988]
        assert ab.handover_why(low, flying, ARM5, False, whole=False) == ""
        assert ab.handover_why(low[:7] + [2012], flying, ARM5, False, whole=False) != ""
        assert ab.handover_why(low[:7] + [2012], flying, ARM5, False, whole=True) == "", "all named: only ARM counts"


ARDU_MODE = {"channel": 4, "name": "режими польоту", "kind": "mode", "block": True}


def test_a_part_of_the_list_in_the_air_compares_every_aux_not_named():
    """Audit of the controls, S3: the mode channel is named, the ARM switch not yet: this radio's is off, and its first
    frames would stop the motors in the air."""
    flying = [1500, 1500, 1500, 1500, 1300, 1500, 1500, 1900]
    off = flying[:7] + [1000]
    for armed in (True, None):
        for take in (False, True):
            for part in ([ARDU_MODE], [], None):
                why = ab.handover_why(off, flying, part, armed, take, whole=False, kept=True)
                assert (
                    "канал 8" in why and "у дрона вгорі (1900), у вас внизу (1000)" in why
                ), "the channel and the value to set"
                assert "вимкніть" not in why and not isinstance(why, ab.Ask)
                why = ab.handover_why(flying, flying, part, armed, take, whole=False, kept=True)
                assert isinstance(why, ab.Ask) if take else why == "", "never whole: it may be set"
        assert (
            ab.handover_why(off, flying, [ARDU_MODE], armed, arm_named=True) == ""
        ), "all named: that AUX does nothing"
    mode = ab.handover_why(flying[:4] + [1900] + flying[5:], flying, [ARDU_MODE], True, whole=False, kept=True)
    assert "режими польоту" in mode


def test_a_part_of_the_list_in_the_air_never_says_switch_arm_off():
    """Armed by the stick: the drone's ARM channel is low. The new pilot's raised switch may be ARM: it is not told off."""
    flying = [1500, 1500, 1500, 1500, 1300, 1500, 1500, 1000]
    for armed in (True, None):
        why = ab.handover_why(flying[:7] + [1900], flying, [ARDU_MODE], armed, True, whole=False, kept=True)
        assert "вимкніть" not in why and "(канал 8): у дрона внизу (1000)" in why
    named = [ARDU_MODE, {"channel": 7, "name": "ARM", "kind": "arm", "block": True, "armUs": [[1200, 2201]]}]
    assert isinstance(ab.handover_why(flying, flying, named, True, True, whole=False, kept=True), ab.Ask)


def test_a_channel_the_drone_was_never_given():
    """The last pilot's radio gave fewer channels: ArduPilot says 0 there, which no switch can be set to. Until its name is
    here it may be ARM or RTL, and the first frame would act on it (second review of PR 1085): asked. Once the list is whole
    it does not refuse. A channel the message does not tell is the same: not known, never fine."""
    mine = [1500, 1500, 1500, 1500, 1300, 1500, 1500, 1900, 1000, 2000]
    zeros = mine[:8] + [0, 0]
    why = ab.handover_why(mine, zeros, [ARDU_MODE], True, True, whole=False, kept=True)
    assert isinstance(why, ab.Ask) and "канал 9 (для чого — невідомо): у дрона невідомо, у вас внизу" in why
    assert ab.handover_why(mine, zeros, [ARDU_MODE], True, arm_named=True, kept=True) == ""
    assert ab.handover_why(mine, mine[:8], [ARDU_MODE], True, True, whole=False, kept=True) == why
    rtl = [ARDU_MODE, {"channel": 9, "name": "RTL", "kind": "mode"}]
    for take in (False, True):
        why = ab.handover_why(mine, mine[:8], rtl, True, take, arm_named=True, kept=True)
        assert "«RTL» (канал 10): у дрона невідомо, у вас вгорі" in why and isinstance(why, ab.Ask) is take
    last = mine[:9] + [1000]  # the last pilot's value, now gone, is where the drone's switch stands
    why = ab.handover_why(mine, mine[:8], rtl, True, arm_named=True, kept=True, last=last)
    assert "«RTL» (канал 10): у дрона внизу (1000), у вас вгорі (2000)" in why
    assert ab.handover_why(last, zeros, rtl, True, arm_named=True, kept=True, last=last) == ""
    assert ab.handover_why(mine, mine[:8], [ARDU_MODE], True, arm_named=True, kept=True) == ""


def test_a_hold_is_forgotten_with_the_controls():
    """Audit of the controls, M1: held on the ground, the drone handed over, taken back in the air with no arm state."""
    up, reason = [1500, 1500, 1000, 1500, 1900], ["відео втрачено"]
    hold = ab.ArmHold(lambda: reason[0])
    assert hold.apply(up, False, ARM5)[4] == ab.ARM_LOW
    assert hold.apply(up, None, ARM5)[4] == ab.ARM_LOW, "the controls go on: so does the hold"
    hold.forget()
    assert not hold.holding and not hold.stuck
    assert hold.apply(up, None, ARM5)[4] == 1900
    assert hold.apply(up, False, ARM5)[4] == ab.ARM_LOW, "known on the ground: held anew"


def test_the_readiness_list_warns_when_ardupilot_arms_by_the_rudder_stick():
    """Audit 2.1.37: ARMING_RUDDER 1/2 arms with the stick; «Заборона арму» holds only the switch, so it is named."""
    live = {"connected": True, "health": "ok", "fcSwitches": ARM5}
    assert "armrudder" not in [i["key"] for i in ab.checklist([], telemetry=live)], "not read yet: nothing said"
    assert "armrudder" not in [i["key"] for i in ab.checklist([], telemetry={**live, "armingRudder": 0})]
    for value in (1, 2):
        item = next(i for i in ab.checklist([], telemetry={**live, "armingRudder": value}) if i["key"] == "armrudder")
        assert item["level"] == "warn" and "ARMING_RUDDER" in item["text"]
    assert "armrudder" not in [i["key"] for i in ab.checklist([], telemetry={"armingRudder": 1})], "no controller"


def test_the_hold_keeps_the_rudder_stick_from_arming_an_ardupilot():
    """Audit 2.1.37 Є: ARMING_RUDDER arms with the yaw stick full right (throttle down, 2 s). While «Заборона арму»
    holds a drone known disarmed, the yaw goes out no further than 60 % of its travel, on the arming side only; an armed
    drone (and its disarm by yaw left) is never touched."""
    reason = {"now": "відео втрачено"}
    hold = ab.ArmHold(lambda: reason["now"])
    sticks = [1500, 1500, 1000, 2000]  # yaw (channel 4) full right, throttle down: the arming gesture
    rudder = {"channel": 3, "reversed": False}
    out = hold.apply(sticks, False, None, rudder)
    assert out[3] == 1800 and hold.holding, "no ARM switch known: the stick is still held"
    assert hold.apply([1500, 1500, 1000, 1000], False)[3] == 1000, "yaw left (disarm side) as it is"
    assert hold.apply(sticks, True)[3] == 2000, "an armed drone is never touched"
    reason["now"] = ""
    assert hold.apply(sticks, False)[3] == 2000, "the armed frame ended the hold; nothing to hold now"
    reversed_hold = ab.ArmHold(lambda: "батарея")
    out = reversed_hold.apply([1500, 1500, 1000, 1000], False, None, {"channel": 3, "reversed": True})
    assert out[3] == 1200, "RC4_REVERSED: the arming side is the low end"
    off = ab.ArmHold(lambda: "батарея")
    assert off.apply(sticks, False, None, {})[3] == 2000 and not off.holding, "ARMING_RUDDER 0: nothing held"


def test_after_the_block_the_rudder_stays_held_until_the_stick_comes_back():
    reason = {"now": "відео втрачено"}
    hold = ab.ArmHold(lambda: reason["now"])
    rudder = {"channel": 3, "reversed": False}
    hold.apply([1500, 1500, 1000, 2000], False, None, rudder)
    reason["now"] = ""
    assert hold.apply([1500, 1500, 1000, 2000], False)[3] == 1800, "lifted with the stick still right: held on"
    assert hold.apply([1500, 1500, 1000, 1500], False)[3] == 1500 and not hold.holding
    assert hold.apply([1500, 1500, 1000, 2000], False)[3] == 2000, "the pilot's own gesture after that arms"


def test_an_ordered_camera_restart_holds_arm_calmly_and_then_the_real_alarm():
    # Bench 2.1.44, bug 3: «Відео втрачено» in red for the restart the pilot asked for.
    assert ab.critical_zone([], {}, True, restarting=True) == ("камера перезапускається", "restart")
    assert ab.critical_zone([], {}, False, restarting=True) == ("", ""), "the video is there: nothing blocks"
    battery = {"label": "Батарея", "text": "3,40 В на банку", "group": "hardware", "level": "problem"}
    assert ab.critical_zone([battery], {}, True, restarting=True)[1] == "other", "a real problem is named first"
    dish = {"label": "Starlink", "text": "оновлення 25%", "group": "starlink", "level": "problem"}
    assert ab.critical_zone([dish], {}, True, restarting=True) == ("камера перезапускається", "restart")
    now = {"restarting": True}
    block = ab.ArmBlock(video_lost=lambda: True, restarting=lambda: now["restarting"])
    block.setActive(True)
    video = [i for i in block.checklist if i["key"] == "video"][0]
    assert block.zone == "restart" and (video["level"], video["text"]) == ("unknown", "камера перезапускається")
    now["restarting"] = False
    block.update()
    assert (block.reason, block.zone) == ("відео втрачено", "other")
    assert [i for i in block.checklist if i["key"] == "video"][0]["level"] == "bad"
