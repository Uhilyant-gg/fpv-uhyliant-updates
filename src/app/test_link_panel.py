"""The flight bar's one judgement of the link (owner's approved design 2026-12-23): controls, video, one message, the
line under the bar and the sounds."""

from link_panel import LinkPanel, TICK_S


def good(**more):
    sample = {
        "frameAge": 0.03,
        "seenFrame": True,
        "videoMs": 40,
        "fps": 30,
        "lossPct": 0.0,
        "frozenMs": 0,
        "controls": True,
        "lostWhy": "",
        "silentS": 0.0,
        "agentState": "active",
        "rttMs": 8,
        "ctrlLossPct": 0,
        "restarting": False,
        "key": ("local", "Авто 1"),
    }
    sample.update(more)
    return sample


class Run:
    """The model fed at its own pace; ``sounds`` = every sound it asked for."""

    def __init__(self):
        self.panel, self.now, self.sounds, self.state = LinkPanel(), 100.0, [], {}

    def feed(self, seconds, **more):
        for _ in range(round(seconds / TICK_S)):
            self.now += TICK_S
            self.state = self.panel.update(self.now, good(**more))
            if self.state["sound"]:
                self.sounds.append(self.state["sound"])
        return self.state


def test_all_good_is_green_and_calm():
    run = Run()
    state = run.feed(20)
    assert state["line"] == "ok"
    assert state["message"] == {}
    assert state["video"] == {"level": "ok", "ms": 40, "word": "", "trend": "flat", "share": state["video"]["share"]}
    assert state["controls"]["level"] == "ok" and state["controls"]["ms"] == 8
    assert run.sounds == []


def test_video_delay_over_this_links_normal_turns_yellow_after_a_few_seconds():
    run = Run()
    run.feed(15)
    assert run.feed(2, videoMs=110)["line"] == "ok"  # not yet: it must hold
    state = run.feed(3, videoMs=110)
    assert state["line"] == "warn" and state["video"]["level"] == "warn" and state["controls"]["level"] == "ok"
    assert state["message"]["level"] == "warn"
    assert state["message"]["text"] == "Відео запізнюється"
    assert state["video"]["trend"] == "up"
    assert run.sounds == ["yellow"]
    run.feed(30, videoMs=110)
    assert run.sounds == ["yellow"]  # never repeated while the state holds
    assert run.feed(6)["line"] == "ok"


def test_frozen_picture_with_the_controls_alive_is_red_in_half_a_second():
    run = Run()
    run.feed(15)
    assert run.feed(0.4, frameAge=0.4)["line"] == "ok"
    state = run.feed(1.6, frameAge=2.0, fps=0, videoMs=None)
    assert state["line"] == "bad" and state["videoRed"] and not state["controlsRed"]
    assert state["video"]["word"] == "немає" and state["video"]["ms"] is None
    assert state["controls"]["level"] == "ok"
    assert state["message"] == {
        "level": "bad",
        "text": "Картинка стоїть 2 с · керування працює",
        "detail": "",
    }
    assert run.sounds == ["red"]


def test_no_picture_at_all_says_nemaie_after_the_start_grace():
    run = Run()
    state = run.feed(5, seenFrame=False, frameAge=None, videoMs=None)
    assert state["line"] != "bad" and state["video"]["word"] == ""  # still opening
    state = run.feed(5, seenFrame=False, frameAge=None, videoMs=None)
    assert state["line"] == "bad" and state["video"]["word"] == "немає"
    assert state["message"]["text"].startswith("Відео немає")


def test_commands_lost_with_the_video_alive():
    run = Run()
    run.feed(15)
    state = run.feed(1, agentState="failsafe")
    assert state["line"] == "bad" and state["controlsRed"] and not state["videoRed"]
    assert state["controls"]["word"] == "немає" and state["video"]["level"] == "ok"
    assert state["message"]["text"] == "Команди не доходять 1 с · працює фейлсейв дрона · відео є"
    assert run.sounds == ["red"]


def test_silence_of_the_cameras_answers_is_red_and_claims_nothing():
    """Bench 2.1.53, F10: only the way back cut, the commands arrived: not known, so neither is said."""
    run = Run()
    run.feed(15)
    assert run.feed(0.4, silentS=0.4, agentState="active")["line"] == "ok"  # one answer late: nothing
    state = run.feed(0.4, silentS=0.8, agentState="active")
    assert state["controlsRed"] and state["controls"]["word"] == "?"
    assert state["message"]["text"] == "Немає відповіді від камери 1 с · невідомо, чи доходять команди · відео є"
    state = run.feed(2, silentS=3, frameAge=2.0, videoMs=None, fps=0)
    assert state["message"]["text"].startswith("Картинка стоїть")
    assert state["message"]["text"].endswith("камера не відповідає: невідомо, чи доходять команди")
    state = run.feed(0.4)
    texts = [m["text"] for m in [state["message"], *state["other"]]]
    assert any(t.startswith("Камера не відповідала") and t.endswith("знову відповідає") for t in texts), texts


def test_the_failsafe_is_named_only_as_far_as_the_station_knows_it():
    run = Run()
    run.feed(15)
    state = run.feed(1, agentState="hold", holdS=3.0)
    assert "камера тримає до 3 с, далі фейлсейв дрона" in state["message"]["text"]
    run = Run()
    run.feed(15)
    state = run.feed(1, lostWhy="пульт не відповідає")
    assert state["message"]["text"] == "Пульт не відповідає 1 с · команди не доходять · відео є"
    state = run.feed(1, lostWhy="пульт не відповідає", mayTake=True)  # M2: the red line hides the amber note of it
    assert state["message"]["text"].endswith("команди не доходять · дрон може забрати інша станція")
    state = run.feed(3, frameAge=3.0, lostWhy="пульт не відповідає", mayTake=True, videoMs=None, fps=0)
    assert state["message"]["text"].endswith("дрон може забрати інша станція")


def test_both_lost_is_one_message():
    run = Run()
    run.feed(15)
    state = run.feed(2, frameAge=2.0, agentState="failsafe", videoMs=None, fps=0)
    assert state["line"] == "bad" and state["videoRed"] and state["controlsRed"]
    assert state["message"]["text"] == "Картинка стоїть 2 с і команди не доходять · працює фейлсейв дрона"
    assert state["other"] == []
    assert run.sounds == ["red"]


def test_two_independent_causes_show_the_worse_and_keep_the_other():
    run = Run()
    run.feed(15)
    state = run.feed(6, videoMs=130, agentState="failsafe")
    assert state["message"]["text"].startswith("Команди не доходять")
    assert [m["text"] for m in state["other"]] == ["Відео запізнюється"]


def test_controls_not_through_the_station_are_grey_never_red():
    run = Run()
    state = run.feed(20, controls=False, agentState="", rttMs=None, silentS=9.0)
    assert state["controls"] == {"level": "off", "ms": None, "word": "", "trend": "", "share": 0.0}
    assert state["line"] == "ok"
    state = run.feed(2, controls=False, frameAge=2.0, videoMs=None)
    assert state["message"]["text"] == "Картинка стоїть 2 с"  # nothing said about controls the station does not have


def test_controls_that_never_worked_in_this_flight_are_not_called_lost():
    run = Run()
    assert run.feed(5, agentState="idle", rttMs=None)["controlsRed"] is False


def test_the_controller_that_does_not_take_the_channels_is_commands_lost():
    run = Run()
    run.feed(15)
    state = run.feed(1, lostWhy="польотник не бере команди")
    assert state["controlsRed"]


def test_the_stations_own_camera_restart_is_calm_blue():
    run = Run()
    run.feed(15)
    state = run.feed(5, restarting=True, frameAge=5.0, videoMs=None, fps=0, silentS=5.0, agentState="")
    assert state["line"] == "busy" and not state["videoRed"] and not state["controlsRed"]
    assert state["message"]["level"] == "info" and state["message"]["text"].startswith("Камера перезапускається")
    assert state["video"]["level"] == "busy" and state["video"]["word"] == ""
    assert run.sounds == []
    # Back: the data of the controller and the agent come a little later, still no red for it.
    state = run.feed(1, restarting=True)
    assert state["line"] in ("busy", "ok")


def test_the_first_ten_seconds_have_no_baseline_only_the_ceiling():
    run = Run()
    assert run.feed(8, videoMs=90)["line"] == "ok"  # high, but nothing to compare with yet and under 100
    run = Run()
    assert run.feed(5, videoMs=120)["line"] == "warn"  # over the ceiling from the first seconds


def test_a_link_that_is_slow_by_nature_is_not_yellow_for_it():
    run = Run()
    state = run.feed(30, videoMs=60, rttMs=120)
    assert state["line"] == "ok"


def test_flicker_around_a_threshold_changes_nothing():
    run = Run()
    run.feed(15)
    for _ in range(40):
        run.feed(0.4, videoMs=95)
        run.feed(0.4, videoMs=40)
    assert run.state["line"] == "ok" and run.sounds == []


def test_a_colour_holds_at_least_two_seconds():
    run = Run()
    run.feed(15)
    run.feed(0.8, frameAge=0.8, videoMs=None)
    assert run.state["line"] == "bad"
    state = run.feed(1.0)  # the picture is back at once
    assert state["line"] == "bad" and state["message"]["text"].startswith("Картинка стояла")
    assert state["video"]["word"] == "" and state["video"]["ms"] == 40
    assert run.feed(1.4)["line"] == "ok"


def test_frames_dropping_and_loss_are_video_worse():
    for more in ({"fps": 10}, {"lossPct": 8.0}, {"frozenMs": 300}):
        run = Run()
        run.feed(15)
        state = run.feed(5, **more)
        assert state["video"]["level"] == "warn", more
        assert state["message"]["text"] == "Відео з перебоями"


def test_a_new_preset_starts_a_new_normal():
    run = Run()
    run.feed(15, fps=60)
    state = run.feed(8, fps=25, key=("local", "25 к/с"))
    assert state["line"] == "ok"


def test_controls_slower_than_their_normal_are_yellow():
    run = Run()
    run.feed(15)
    state = run.feed(5, rttMs=90)
    assert state["controls"]["level"] == "warn" and state["line"] == "warn"
    assert state["message"]["text"] == "Команди запізнюються"
    assert run.sounds == ["yellow"]


def test_commands_a_second_late_are_told_and_stay_told():
    """Audit 2026-12-31, M3: every command a steady second late, also from the first moment on (the link's «normal»)."""
    for calm in (0, 15):
        run = Run()
        run.feed(calm)
        for _ in range(60):
            state = run.feed(1, rttMs=1000)
            if _ >= 5:
                assert state["controls"]["level"] == "warn"
                assert state["message"]["text"] == "Команди запізнюються" and state["message"]["level"] == "warn"
        assert run.sounds == ["yellow"], "said once, no flicker"


def test_a_short_rise_of_the_commands_delay_is_no_alarm():
    run = Run()
    run.feed(15)
    for _ in range(10):
        assert run.feed(2, rttMs=1000)["controls"]["level"] == "ok"
        assert run.feed(6)["controls"]["level"] == "ok"
    assert run.sounds == []


def test_yellow_after_red_makes_no_sound():
    run = Run()
    run.feed(15)
    run.feed(1, frameAge=1.0, videoMs=None)
    run.feed(8, videoMs=130)
    assert run.state["line"] == "warn" and run.sounds == ["red"]


def test_a_late_tick_of_the_screen_is_not_a_frozen_picture():
    run = Run()
    run.feed(15)
    run.now += 1.5  # the interface stood: the queued frames are not counted yet
    state = run.panel.update(run.now, good(frameAge=1.5))
    assert state["line"] == "ok"
    assert run.feed(0.8, frameAge=2.3, videoMs=None)["line"] == "bad"  # still nothing: now it is real


def test_reset_forgets_the_flight():
    run = Run()
    run.feed(15)
    run.feed(2, frameAge=2.0, videoMs=None)
    run.panel.reset()
    assert run.feed(1)["line"] == "ok"


def test_the_loss_left_over_from_a_break_is_the_same_cause_not_a_yellow_after_it():
    # Owner's recordings of 2026-12-23: a 2 s «hold», then ~20 % «lost» frames for the next 4 s (a 5 s count).
    run = Run()
    run.feed(15)
    run.feed(2, agentState="hold", holdS=3.0)
    state = run.feed(5, ctrlLossPct=25)
    assert state["line"] == "ok" and state["message"] == {}
    assert run.feed(6, ctrlLossPct=25)["line"] == "warn"  # it goes on long after: now it is its own trouble


def test_an_unknown_hold_time_is_not_said_as_zero():
    run = Run()
    run.feed(15)
    text = run.feed(1, agentState="hold")["message"]["text"]
    assert "камера тримає, далі фейлсейв дрона" in text and " 0 с" not in text


# --- the cause decides the place of the red (owner 2026-12-23, bench 2.1.50: his radio off was red on «Зв’язок») --------
def test_the_radio_of_this_pc_not_answering_is_red_on_hardware_and_the_link_keeps_its_colour():
    run = Run()
    run.feed(15)
    state = run.feed(4, lostWhy="пульт не відповідає")
    assert state["controlsRed"] and state["controlsCause"] == "radio" and state["line"] == "bad"
    assert state["places"] == {"link": "ok", "hardware": "bad"}  # one red place; the path itself is fine
    assert state["message"] == {
        "level": "bad",
        "text": "Пульт не відповідає 3 с · команди не доходять · відео є",
        "detail": "",
    }
    assert state["other"] == []  # one message
    state = run.feed(0.4)  # the radio is back: the red's last moment stays where it was
    assert state["message"]["text"].endswith("знову доходять") and state["places"]["hardware"] == "bad"
    state = run.feed(4)
    assert state["places"] == {"link": "ok", "hardware": "off"} and state["controlsCause"] == ""


def test_every_red_cause_has_its_place():
    def place(seconds=2, **sample):
        run = Run()
        run.feed(15)
        state = run.feed(seconds, **sample)
        assert state["line"] == "bad", sample
        return state["places"], state["controlsCause"], state["videoCause"]

    # the hardware: the PC's radio, the flight controller, the camera itself
    assert place(lostWhy="пульт не відповідає") == ({"link": "ok", "hardware": "bad"}, "radio", "")
    assert place(lostWhy="польотник не бере команди") == ({"link": "ok", "hardware": "bad"}, "fc", "")
    assert place(lostWhy="камера перезапустилась") == ({"link": "ok", "hardware": "bad"}, "camera", "")
    # the path between the PC and the camera
    assert place(agentState="hold", holdS=3.0) == ({"link": "bad", "hardware": "off"}, "link", "")
    assert place(agentState="failsafe") == ({"link": "bad", "hardware": "off"}, "link", "")
    assert place(silentS=2.0) == ({"link": "bad", "hardware": "off"}, "link", "")


# A standing or missing picture (owner 2026-12-24, after 2.1.50): «Зв’язок» and «Обладнання» go red together, at once,
# whatever its cause turns out to be, and stay so until the picture is back: nothing changes over during the event.
BOTH = {"link": "bad", "hardware": "bad"}
STILL = dict(frameAge=2.0, videoMs=None, fps=0)


def test_a_standing_picture_is_red_on_both_at_once():
    for why in ("", "checking", "no-packets", "camera-unreachable", "pc-offline", "camera-silent", "camera-service"):
        run = Run()
        run.feed(15)
        state = run.feed(TICK_S, videoWhy=why, frameAge=0.6, videoMs=None, fps=0)  # the first red look
        assert state["places"] == BOTH, why
        assert state["other"] == [] and state["message"]["text"] == "Картинка стоїть 1 с · керування працює"


def test_a_missing_picture_is_red_on_both():
    run = Run()
    assert run.feed(9, seenFrame=False, frameAge=None, videoMs=None, fps=0)["places"] == BOTH


def test_the_colours_do_not_change_over_when_the_cause_becomes_known():
    run = Run()
    run.feed(15)
    for why in ("", "checking", "camera-silent", "camera-unreachable"):
        assert run.feed(3, videoWhy=why, **STILL)["places"] == BOTH, why
    state = run.feed(0.4)  # the picture is back: the red's last moment, still on both
    assert state["message"]["text"].endswith("знову йде") and state["places"] == BOTH
    assert run.feed(4)["places"] == {"link": "ok", "hardware": "off"}


def test_a_standing_picture_with_the_radio_silent_too_is_red_on_both_still():
    run = Run()
    run.feed(15)
    state = run.feed(2, lostWhy="пульт не відповідає", **STILL)
    assert state["places"] == BOTH and state["other"] == []


def test_yellow_is_always_the_links_and_two_causes_keep_their_own_places():
    run = Run()
    run.feed(15)
    state = run.feed(5, videoMs=400)
    assert state["line"] == "warn" and state["places"] == {"link": "warn", "hardware": "off"}
    state = run.feed(2, videoMs=400, lostWhy="пульт не відповідає")  # the radio goes too
    assert state["places"] == {"link": "warn", "hardware": "bad"} and state["line"] == "bad"
    assert [m["level"] for m in [state["message"], *state["other"]]] == ["bad", "warn"]


def test_the_stations_own_camera_restart_is_no_red_place():
    run = Run()
    run.feed(15)
    state = run.feed(3, restarting=True, frameAge=3.0, agentState="", silentS=3.0, videoMs=None)
    assert state["places"] == {"link": "busy", "hardware": "off"} and state["line"] == "busy"


def test_the_networks_delay_turns_yellow_where_the_whole_delay_did():
    # Owner 2026-12-24: the number is the network's alone, one way. Before, ≈50 ms of this PC's share was in it.
    for normal in (3, 30, 60):
        for now_ms in (normal + 35, normal + 45, normal + 75, 95, 105):
            run = Run()
            run.feed(15, videoMs=normal)
            got = run.feed(6, videoMs=now_ms)["video"]["level"]
            total, base = now_ms + 50, normal + 50
            was = total > 150 or total > base + max(40, base * 0.5)
            assert got == ("warn" if was else "ok"), (normal, now_ms)


def _red_seconds_after(run, limit=3.0, **back):
    """How long the red stays once the samples say the controls are back."""
    stayed = 0.0
    while run.feed(TICK_S, **back)["controlsRed"] and stayed < limit:
        stayed += TICK_S
    return stayed


def test_the_red_of_the_commands_goes_once_the_camera_confirms_them_again():
    """Bench 2.1.54 (testing note, fault 9): the red line outlived the return of the controls by 1-2 s."""
    for lost in (
        dict(agentState="failsafe"),
        dict(silentS=4.0),
        dict(lostWhy="пульт не відповідає", agentState="hold"),
    ):
        run = Run()
        run.feed(15)
        run.feed(5, **lost)
        stayed = _red_seconds_after(run)
        # «active» in fresh answers over a whole answer's pace (2×/s): two of them, not one.
        assert 0.6 <= stayed <= 0.81, (lost, stayed)
        assert run.state["message"] == {} and run.state["line"] == "ok"


def test_the_red_of_the_commands_stays_as_long_as_before_without_that_confirmation():
    def stayed(lost, **back):
        run = Run()
        run.feed(15)
        run.feed(5, **lost)
        return _red_seconds_after(run, **back)

    assert stayed(dict(silentS=4.0), silentS=0.3) >= 0.99  # the answers still come late
    assert stayed(dict(agentState="failsafe"), agentState="idle") >= 0.99  # the camera does not say «active»
    # The flight controller did not take the channels: «active» of the camera says nothing of that.
    assert stayed(dict(lostWhy="польотник не бере команди")) >= 0.99
    # One fresh «active» between two bad looks does not end it, and the red is the same one: one sound.
    run = Run()
    run.feed(15)
    run.feed(5, agentState="failsafe")
    for _ in range(5):
        assert run.feed(0.4)["controlsRed"]
        assert run.feed(0.4, agentState="hold")["controlsRed"]
    assert run.sounds == ["red"]


def test_one_answer_of_the_camera_does_not_end_the_red_of_the_commands():
    """One «active» answer reads fresh for its whole pace and a bit more: STATUS_MS 0.5 s + CONFIRM_LATE_S."""
    run = Run()
    run.feed(15)
    run.feed(5, silentS=4.0)
    for silent in (0.0, 0.0, 0.0, 0.1):  # that one answer, 0 – 0.6 s old; nothing after it
        assert run.feed(TICK_S, silentS=silent)["controlsRed"], silent


def test_one_ageing_answer_never_ends_the_red_at_any_tick_phase():
    """One answer, then silence: late beyond its pace after 0.5 s, «lost» again only 0.7 s later."""
    for phase in (0.0, 0.05, 0.1, 0.15):
        run = Run()
        run.feed(15)
        run.feed(5, silentS=4.0)
        age = phase
        while age <= 2.0:
            state = run.feed(TICK_S, silentS=round(max(0.0, age - 0.5), 2))
            assert state["controlsRed"], (phase, round(age, 2))
            age += TICK_S
        assert run.sounds == ["red"], (phase, run.sounds)


def test_a_short_break_of_the_commands_is_still_shown_for_two_seconds():
    run = Run()
    run.feed(15)
    run.feed(0.4, agentState="hold")
    assert _red_seconds_after(run) >= 1.4
