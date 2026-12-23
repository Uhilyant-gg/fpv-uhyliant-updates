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
    assert state["message"]["text"] == "Відео запізнюється · сповільніться"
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
    assert state["video"]["word"] == "стоїть" and state["video"]["ms"] is None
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
    assert state["message"]["text"] == "Команди не доходять 1 с · працює failsafe польотника · відео є"
    assert run.sounds == ["red"]


def test_silence_of_the_cameras_answers_is_commands_lost():
    run = Run()
    run.feed(15)
    assert run.feed(0.4, silentS=0.4, agentState="active")["line"] == "ok"  # one answer late: nothing
    state = run.feed(0.4, silentS=0.8, agentState="active")
    assert state["controlsRed"] and state["message"]["text"].startswith("Команди не доходять")


def test_the_failsafe_is_named_only_as_far_as_the_station_knows_it():
    run = Run()
    run.feed(15)
    state = run.feed(1, agentState="hold", holdS=3.0)
    assert "камера тримає останні команди до 3 с, далі failsafe польотника" in state["message"]["text"]
    run = Run()
    run.feed(15)
    state = run.feed(1, lostWhy="пульт не відповідає")
    assert state["message"]["text"] == "Команди не доходять 1 с · пульт не відповідає · відео є"


def test_both_lost_is_one_message():
    run = Run()
    run.feed(15)
    state = run.feed(2, frameAge=2.0, agentState="failsafe", videoMs=None, fps=0)
    assert state["line"] == "bad" and state["videoRed"] and state["controlsRed"]
    assert state["message"]["text"] == "Картинка стоїть 2 с і команди не доходять · працює failsafe польотника"
    assert state["other"] == []
    assert run.sounds == ["red"]


def test_two_independent_causes_show_the_worse_and_keep_the_other():
    run = Run()
    run.feed(15)
    state = run.feed(6, videoMs=130, agentState="failsafe")
    assert state["message"]["text"].startswith("Команди не доходять")
    assert [m["text"] for m in state["other"]] == ["Відео запізнюється · сповільніться"]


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
    assert state["message"]["level"] == "info" and state["message"]["text"].startswith("Камера перезавантажується")
    assert state["video"]["level"] == "busy" and state["video"]["word"] == ""
    assert run.sounds == []
    # Back: the data of the controller and the agent come a little later, still no red for it.
    state = run.feed(1, restarting=True)
    assert state["line"] in ("busy", "ok")


def test_the_first_ten_seconds_have_no_baseline_only_the_ceiling():
    run = Run()
    assert run.feed(8, videoMs=120)["line"] == "ok"  # high, but nothing to compare with yet and under 150
    run = Run()
    assert run.feed(5, videoMs=190)["line"] == "warn"  # over the ceiling from the first seconds


def test_a_link_that_is_slow_by_nature_is_not_yellow_for_it():
    run = Run()
    state = run.feed(30, videoMs=110, rttMs=120)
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
        assert state["message"]["text"] == "Відео з перебоями · не віддаляйтесь"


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
    assert state["message"]["text"] == "Команди запізнюються · не віддаляйтесь"
    assert run.sounds == ["yellow"]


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
    assert "камера тримає останні команди, далі failsafe польотника" in text and " 0 с" not in text
