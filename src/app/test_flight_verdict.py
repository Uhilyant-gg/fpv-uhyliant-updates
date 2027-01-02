"""«Підсумок польоту»: the coloured verdict and one line per real cause (owner, 2026-12-08)."""

import flight_verdict as fv

STARTED = "2026-12-08 21:00:00"


def flight(seconds=480, armed=True, **at):
    """Seconds of a flight with good video; ``at`` = {second: extra fields}."""
    samples = [{"t": i, "fps": 30, "lost": False, "armed": armed} for i in range(seconds)]
    for i, extra in at.items():
        samples[int(i)] = dict(samples[int(i)], **extra)
    return samples


def lost(samples, start, seconds, **extra):
    for i in range(start, start + seconds):
        samples[i] = dict(samples[i], lost=True, fps=0, **extra)
    return samples


def test_a_clean_flight_is_green_with_no_cause():
    verdict = fv.build(flight(), [], STARTED, 480)
    assert (verdict["level"], verdict["title"], verdict["causes"]) == ("ok", "Політ без проблем", [])


def test_a_watchdog_restart_of_the_camera_is_red_with_its_time_and_seconds_without_video():
    samples = lost(flight(), 660 - 600, 25, verdictCode="camera-unreachable")
    events = [
        {"t": 70, "time": "21:01:10", "kind": "camera-lost", "data": {"host": "10.0.0.5"}},
        {
            "t": 90,
            "time": "21:01:30",
            "kind": "camera-back",
            "data": {"host": "10.0.0.5", "restarted": True, "reason": "watchdog"},
        },
    ]
    verdict = fv.build(samples, events, STARTED, 480)
    assert verdict["level"] == "bad" and verdict["title"] == "Серйозні збої"
    assert [c["text"] for c in verdict["causes"]] == ["21:01 — камера зависла і перезапустилась сама (без відео 25 с)"]
    assert verdict["noVideoS"] == 25


def test_the_camera_s_own_planned_restart_is_named_not_a_power_cut():
    """2026-12-10: uhguard restarted the camera 15 min after the station was closed; Uhiles 0.2.16 called it «power-on»."""
    samples = lost(flight(), 660 - 600, 25, verdictCode="camera-unreachable")
    events = [
        {"t": 70, "time": "21:01:10", "kind": "camera-lost", "data": {"host": "10.0.0.5"}},
        {
            "t": 90,
            "time": "21:01:30",
            "kind": "camera-back",
            "data": {"host": "10.0.0.5", "restarted": True, "reason": "guard"},
        },
    ]
    texts = [c["text"] for c in fv.build(samples, events, STARTED, 480)["causes"]]
    assert texts == ["21:01 — камера перезапустилась сама: станції не було 3 хв (без відео 25 с)"]


def test_a_camera_restarted_by_the_station_is_no_failure():
    samples = flight()
    events = [{"t": 70, "kind": "camera-lost", "data": {"host": "h", "expected": True}}]
    assert fv.build(samples, events, STARTED, 480)["level"] == "ok"


def test_short_outages_with_the_same_cause_merge_into_one_amber_line():
    samples = lost(lost(flight(), 30, 2, verdictCode="no-picture"), 90, 2, verdictCode="no-picture")
    verdict = fv.build(samples, [], STARTED, 480)
    assert verdict["level"] == "warn" and verdict["title"] == "Були збої"
    assert [c["text"] for c in verdict["causes"]] == [
        "21:00 — відео приходило, але камера не давала повного кадру (2 рази, без відео усього 4 с)"
    ]


def test_more_than_five_seconds_without_video_in_total_is_red():
    samples = flight()
    for start in (30, 90, 150):
        lost(samples, start, 2, verdictCode="pc-offline")
    verdict = fv.build(samples, [], STARTED, 480)
    assert verdict["level"] == "bad" and verdict["noVideoS"] == 6
    assert verdict["causes"][0]["text"].endswith("на ПК пілота пропав інтернет (3 рази, без відео усього 6 с)")


def test_one_long_outage_is_red_and_old_samples_are_read_by_their_text():
    samples = lost(flight(), 100, 8, verdictText="Камера не відповідає в локальній мережі")
    verdict = fv.build(samples, [], STARTED, 480)
    assert verdict["level"] == "bad"
    assert verdict["causes"][0]["text"] == "21:01 — камера не відповідала в локальній мережі (без відео 8 с)"


def test_packet_loss_is_a_cause_only_when_the_picture_really_stopped():
    repaired = flight(**{str(i): {"lossPct": 14.3, "verdictCode": "loss"} for i in range(40, 60)})
    assert fv.build(repaired, [], STARTED, 480)["level"] == "ok", "loss the spares repaired is no problem"
    spoiled = flight(**{str(i): {"lossPct": 14.3, "frozenMs": 300, "hiddenFrames": 1} for i in range(40, 45)})
    verdict = fv.build(spoiled, [], STARTED, 480)
    assert verdict["level"] == "warn"
    assert (
        verdict["causes"][0]["text"] == "21:00 — канал не встигав, картинка зупинялась (втрати до 14,3 %, пауз 1,5 с)"
    )


def test_a_pause_with_no_packet_lost_is_not_blamed_on_the_link():
    paused = flight(**{"47": {"lossPct": 0.0, "frozenMs": 250, "hiddenFrames": 6}})
    verdict = fv.build(paused, [], STARTED, 480)
    assert verdict["level"] == "warn"
    assert "канал не встигав" not in verdict["causes"][0]["text"]
    assert "втрат у мережі не було" in verdict["causes"][0]["text"]


def test_a_short_break_of_the_link_is_named_and_not_blamed_on_the_camera():
    """Its packets are in cutPackets, lossPct stays 0 (rtp_relay.Outages): the summary said «втрат у мережі не було»."""
    broke = flight(**{"47": {"lossPct": 0.0, "cutPackets": 126, "frozenMs": 250, "hiddenFrames": 6}})
    verdict = fv.build(broke, [], STARTED, 480)
    assert verdict["level"] == "warn"
    assert verdict["causes"][0]["text"] == "21:00 — зв’язок коротко обривався, картинка зупинялась (пауз 0,2 с)"
    after = {"48": {"lossPct": 0.0, "frozenMs": 250, "hiddenFrames": 6}}  # the picture stood in the second after it
    first = {"47": {"lossPct": 0.0, "cutPackets": 126, "frozenMs": 0, "hiddenFrames": 1}}
    assert "зв’язок коротко обривався" in fv.build(flight(**first, **after), [], STARTED, 480)["causes"][0]["text"]
    lossy = flight(**{"47": {"lossPct": 9.0, "cutPackets": 126, "frozenMs": 250, "hiddenFrames": 6}})
    assert "канал не встигав" in fv.build(lossy, [], STARTED, 480)["causes"][0]["text"]


def test_the_video_gone_after_landing_is_not_counted():
    landed = lost(flight(armed=False), 470, 10)
    assert fv.build(landed, [], STARTED, 480)["level"] == "ok"
    no_fc = [{k: v for k, v in s.items() if k != "armed"} for s in lost(flight(), 470, 10)]
    verdict = fv.build(no_fc, [], STARTED, 480)
    assert verdict["level"] == "warn" and "наприкінці" in verdict["causes"][0]["text"]
    in_air = lost(flight(), 470, 10, verdictCode="camera-silent")
    assert fv.build(in_air, [], STARTED, 480)["level"] == "bad"


def test_the_video_starting_is_no_outage_but_never_coming_is_red():
    starting = lost(flight(), 0, 4)
    assert fv.build(starting, [], STARTED, 480)["level"] == "ok"
    never = [{"t": i, "fps": 0, "lost": True} for i in range(30)]
    verdict = fv.build(never, [], STARTED, 30)
    assert verdict["level"] == "bad" and verdict["causes"][0]["text"] == "21:00 — відео так і не з’явилось"


def test_flight_alerts_and_preflight_problems_are_causes():
    events = [
        {
            "t": 200,
            "time": "21:03:20",
            "kind": "alert",
            "data": {"code": "camera-hot", "text": "Камера гаряча: 84 °C · стежте"},
        },
        {
            "t": 260,
            "time": "21:04:20",
            "kind": "alert",
            "data": {"code": "camera-hot", "text": "Камера гаряча: 85 °C · стежте"},
        },
        {
            "t": 300,
            "time": "21:05:00",
            "kind": "alert",
            "data": {"code": "far-from-home", "text": "Далеко від дому: 2 км"},
        },
        {"t": 1, "time": "21:00:01", "kind": "preflight", "data": {"label": "Батарея", "text": "3,4 В на банку"}},
    ]
    verdict = fv.build(flight(), events, STARTED, 480)
    assert verdict["level"] == "warn"
    assert [c["text"] for c in verdict["causes"]] == [
        "21:00 — перед польотом: Батарея — 3,4 В на банку",
        "21:03 — камера гаряча: 84 °C (2 рази)",
    ]
    failsafe = [{"t": 9, "time": "21:00:09", "kind": "alert", "data": {"code": "failsafe", "text": "Failsafe"}}]
    assert fv.build(flight(), failsafe, STARTED, 480)["level"] == "bad"


def test_the_tiles_are_four_numbers_in_a_row():
    tiles = fv.tiles({"durationS": 481, "lostS": 89, "outages": 2, "fpsAvg": 29.7, "fpsMin": 7, "latencyMaxMs": 16})
    assert [(t["label"], t["value"]) for t in tiles] == [
        ("Тривалість", "8 хв 1 с"),
        ("Без відео", "1 хв 29 с"),
        ("Кадри", "29,7 к/с"),
        ("Затримка", "16 мс"),
    ]
    assert tiles[1]["hint"] == "зв’язок зникав 2 рази"
    assert fv.lower_first("GPS втрачено") == "GPS втрачено" and fv.lower_first("Starlink: x") == "Starlink: x"
    assert fv.lower_first("Камера гаряча") == "камера гаряча"
    assert fv.times_word(1) == "1 раз" and fv.times_word(5) == "5 разів" and fv.times_word(12) == "12 разів"


def test_a_camera_that_vanished_at_the_end_is_red_even_when_disarmed():
    # 2026-12-09 13:59: the camera hung 6 min before the exit, drone disarmed: the summary said nothing.
    samples = lost(flight(armed=False), 300, 180, verdictCode="camera-unreachable")
    events = [{"t": 310, "time": "21:05:10", "kind": "camera-lost", "data": {"host": "10.47.1.0"}}]
    verdict = fv.build(samples, events, STARTED, 480)
    assert verdict["level"] == "bad" and verdict["noVideoS"] == 180
    assert [c["text"] for c in verdict["causes"]] == [
        "21:05 — камера перестала відповідати (зависла або вимкнулась) і до кінця польоту не повернулась"
        " (без відео 3 хв)"
    ]


def test_an_outage_while_the_station_froze_is_the_stations_not_the_cameras():
    # 2026-12-09 17:49: the station's screen stood 2,4 s, the video «lost» 1 s, blamed on the camera.
    samples = lost(flight(**{"119": {"guiLagMs": 2384}}), 120, 1, verdictCode="no-picture")
    verdict = fv.build(samples, [], STARTED, 480)
    assert [c["text"] for c in verdict["causes"]] == [
        "21:02 — станція на ПК підвисла на 2,4 с, відео на екрані зупинялось (без відео 1 с)"
    ]
    assert verdict["level"] == "warn"


def test_a_late_one_second_sample_shows_the_freeze_in_old_flights():
    samples = lost(flight(), 120, 1, verdictCode="no-picture")
    for s in samples[121:]:
        s["t"] += 2.2  # the 1-s timer came 2,2 s late: the screen thread stood still
    verdict = fv.build(samples, [], STARTED, 480)
    assert "станція на ПК підвисла на 2,2 с" in verdict["causes"][0]["text"]


def test_a_short_stall_or_a_long_outage_keeps_the_doctors_cause():
    short = lost(flight(**{"119": {"guiLagMs": 600}}), 120, 1, verdictCode="no-picture")
    assert "камера не давала повного кадру" in fv.build(short, [], STARTED, 480)["causes"][0]["text"]
    long = lost(flight(**{"119": {"guiLagMs": 1500}}), 120, 60, verdictCode="no-picture")
    assert "камера не давала повного кадру" in fv.build(long, [], STARTED, 480)["causes"][0]["text"]


def test_a_restart_with_no_camera_gone_in_this_flight_is_a_cause():
    # 2026-12-09 22:53: the station's own «Перезапустити» just before «Почати політ» (back at 22:53:58, expected),
    # then the camera hung at 22:54 while the agent was being started: no agent answered, only its uptime told the
    # watchdog restart. The summary said nothing of it.
    never = [{"t": i, "fps": 0, "lost": True} for i in range(150)]
    events = [
        {"t": 14, "kind": "camera-back", "data": {"host": "10.47.1.0", "restarted": True, "expected": True}},
        {"t": 50, "kind": "camera-back", "data": {"host": "10.47.1.0", "restarted": True, "reason": "watchdog"}},
        {"t": 90, "kind": "camera-back", "data": {"host": "10.47.1.0", "restarted": False}},  # only the link
        {"t": 120, "kind": "camera-back", "data": {"host": "10.47.1.0", "restarted": True, "reason": "power-on"}},
    ]
    verdict = fv.build(never, events, STARTED, 150)
    assert [c["text"] for c in verdict["causes"]] == [
        "21:00 — відео так і не з’явилось",
        "21:00 — камера зависла і перезапустилась сама",
        "21:02 — у камери зникало живлення, вона перезапустилась",
    ]


def test_a_restart_after_its_camera_gone_is_one_cause_not_two():
    samples = lost(flight(), 60, 25, verdictCode="camera-unreachable")
    events = [
        {"t": 62, "kind": "camera-lost", "data": {"host": "10.0.0.5"}},
        {"t": 85, "kind": "camera-back", "data": {"host": "10.0.0.5", "restarted": True, "reason": "watchdog"}},
    ]
    assert [c["text"] for c in fv.build(samples, events, STARTED, 480)["causes"]] == [
        "21:01 — камера зависла і перезапустилась сама (без відео 25 с)"
    ]
    # An outage the station saw while the camera restarted with no «Камера зникла» (no agent): the camera's cause.
    events = [{"t": 84, "kind": "camera-back", "data": {"host": "10.0.0.5", "restarted": True, "reason": "watchdog"}}]
    assert [c["text"] for c in fv.build(samples, events, STARTED, 480)["causes"]] == [
        "21:01 — камера зависла і перезапустилась сама (без відео 25 с)"
    ]


def _power_on(t, host, uptime, **data):
    data = {"host": host, "restarted": True, "reason": "power-on", "uptimeS": uptime, "expected": False, **data}
    return {"t": t, "kind": "camera-back", "data": data}


def test_a_power_on_before_the_flight_is_no_failure_of_it():
    """Bench 2.1.46, 19:28:57: the battery was put in 14 s before «▶»; the summary was red with «зникало живлення (2
    рази)», once for the tunnel's address and once for the local one."""
    events = [
        _power_on(1.8, "10.47.1.1", 16, gapSeconds=441.5),
        _power_on(3.8, "192.168.1.127", 12, unseen=True),
    ]
    verdict = fv.build(flight(), events, STARTED, 480)
    assert verdict["causes"] == [] and verdict["level"] == "ok"
    # The camera was silent as the flight began and came back in it: the same.
    assert fv.build(flight(), [_power_on(9, "10.47.1.1", 10)], STARTED, 480)["level"] == "ok"


def test_one_restart_in_flight_is_told_once_for_both_addresses():
    samples = lost(flight(), 60, 25, verdictCode="camera-unreachable")
    events = [
        {"t": 62, "kind": "camera-lost", "data": {"host": "10.47.1.1"}},
        {"t": 63, "kind": "camera-lost", "data": {"host": "192.168.1.127"}},
        _power_on(84, "10.47.1.1", 15),
        _power_on(88, "192.168.1.127", 18),
    ]
    one = ["21:01 — у камери зникало живлення, вона перезапустилась (без відео 25 с)"]
    verdict = fv.build(samples, events, STARTED, 480)
    assert [c["text"] for c in verdict["causes"]] == one and verdict["level"] == "bad", "in flight it is a failure"
    unseen = [events[0], events[2], _power_on(90, "192.168.1.127", 20, unseen=True)]
    assert [c["text"] for c in fv.build(samples, unseen, STARTED, 480)["causes"]] == one
    # Two restarts are two: another boot of the same camera, whatever address tells it.
    again = events + [_power_on(200, "192.168.1.127", 15, unseen=True)]
    texts = [c["text"] for c in fv.build(samples, again, STARTED, 480)["causes"]]
    assert len(texts) == 1 and "(2 рази" in texts[0], texts


def test_a_camera_gone_at_both_addresses_is_gone_once():
    samples = lost(flight(), 440, 40, verdictCode="camera-unreachable")
    events = [
        {"t": 450, "kind": "camera-lost", "data": {"host": "10.47.1.1"}},
        {"t": 452, "kind": "camera-lost", "data": {"host": "192.168.1.127"}},
    ]
    texts = [c["text"] for c in fv.build(samples, events, STARTED, 480)["causes"]]
    assert len(texts) == 1 and "рази" not in texts[0], texts


def test_a_flight_without_any_video_is_its_whole_length_without_video():
    # 2026-12-09: «Без відео 0 с» while the video never came in 2 min 32 s.
    never = [{"t": i, "fps": 0, "lost": True} for i in range(152)]
    verdict = fv.build(never, [], STARTED, 152)
    assert verdict["noVideoS"] == 152 and verdict["videoNever"] is True
    tiles = fv.tiles({"durationS": 152, "lostS": verdict["noVideoS"], "videoNever": True, "outages": 0})
    assert (tiles[1]["value"], tiles[1]["hint"]) == ("2 хв 32 с", "відео не було весь політ")
    assert fv.build(flight(), [], STARTED, 480)["videoNever"] is False


def _link(t, lost=False, fc=True, ctrl="active"):
    return {"t": t, "fps": 0 if lost else 30, "lost": lost, "fcOk": fc, "ctrl": ctrl}


def test_every_outage_says_how_fast_video_telemetry_and_control_came_back():
    # Owner 2026-12-11: «зв’язок зникав 2 рази: повернувся за 3 с і 5 с», from the black box's 1-s samples.
    samples = [_link(t) for t in range(10)]
    samples += [_link(t, lost=True, fc=False, ctrl="silent") for t in range(10, 13)] + [_link(13, fc=False)]
    samples += [_link(t) for t in range(14, 30)]
    samples += [_link(t, lost=True, ctrl="silent") for t in range(30, 35)] + [_link(t) for t in range(35, 40)]
    back = fv.build(samples, [], STARTED, 40)["recovery"]
    assert back["text"] == "Зв’язок зникав 2 рази: повернувся за 4 с і 5 с"
    assert back["lines"] == [
        "21:00 — відео — за 3 с, дані польотника — за 4 с, керування — за 3 с",
        "21:00 — відео — за 5 с, керування — за 5 с",
    ]


def test_parts_never_seen_working_and_controls_off_are_no_outage():
    # No flight controller found (fcOk never true), the controls never on: only the video counts.
    samples = [{**_link(t, fc=False, ctrl="off")} for t in range(5)]
    samples += [{**_link(t, lost=True, fc=False, ctrl="off")} for t in range(5, 7)]
    samples += [{**_link(t, fc=False, ctrl="off")} for t in range(7, 12)]
    back = fv.recovery(samples, STARTED)
    assert back["outages"] == [{"start": 5, "seconds": 2, "back": {"video": 2}}]
    # Gone until the end: «не повернувся», each part that stayed gone said so.
    samples = [_link(t) for t in range(5)] + [_link(t, ctrl="silent") for t in range(5, 9)]
    back = fv.recovery(samples, STARTED)
    assert back["text"] == "Зв’язок зникав 1 раз: не повернувся"
    assert back["lines"] == ["21:00 — керування — не повернулось"]
    assert fv.recovery([_link(t) for t in range(30)], STARTED)["text"] == ""


def test_a_flight_only_looked_at_is_no_video_failure():
    """Owner 2026-12-11: another station of the group flew the drone and got its video; this station only looked. Its
    seconds without video are no outage; the flight's own alerts still count."""
    samples = [{"t": i, "fps": 0, "lost": True, "armed": True, "reader": True} for i in range(300)]
    verdict = fv.build(samples, [], STARTED, 300)
    assert (verdict["level"], verdict["title"], verdict["causes"]) == ("ok", fv.READ_ONLY_TITLE, [])
    assert verdict["noVideoS"] == 0 and not verdict["videoNever"] and verdict["readOnlyS"] == 300
    tiles = fv.tiles({"durationS": 300, "lostS": 0, "readOnlyS": 300})
    assert tiles[1]["hint"] == "лише перегляд: відео йшло станції, що керувала"
    alert = [{"t": 30, "time": "21:00:30", "kind": "alert", "data": {"code": "battery-low", "text": "Батарея низька"}}]
    verdict = fv.build(samples, alert, STARTED, 300)
    assert verdict["level"] != "ok" and verdict["title"].startswith(fv.READ_ONLY_TITLE + " · ")


def test_after_a_handover_only_the_seconds_flown_here_count_for_the_video():
    samples = lost(flight(120), 100, 20)  # the last 20 s: the drone handed over, no video here any more
    for i in range(100, 120):
        samples[i]["reader"] = True
    verdict = fv.build(samples, [], STARTED, 120)
    assert verdict["level"] == "ok" and verdict["title"] == "Політ без проблем" and verdict["readOnlyS"] == 20
    samples = lost(flight(120), 10, 8)  # a real outage while this station flew
    for i in range(100, 120):
        samples[i] = dict(samples[i], reader=True, lost=True, fps=0)
    verdict = fv.build(samples, [], STARTED, 120)
    assert verdict["level"] == "bad" and verdict["noVideoS"] == 8


def test_starlink_outages_the_dishes_reported_are_causes_at_their_own_time():
    # Owner 2026-12-11, proposal 2: «21:26 — Starlink: втрати на прийомі 22 с».
    def dish(t, ago, side, text, seconds):
        data = {"sideText": side, "text": text, "agoS": ago, "seconds": seconds, "kind": "loss"}
        return {"t": t, "time": "", "kind": "starlink", "data": data}

    events = [
        dish(130, 10, "Starlink на дроні", "великі втрати на прийомі", 22.0),
        dish(330, 8, "Starlink на дроні", "великі втрати на прийомі", 6.0),
        dish(400, 5, "Starlink біля ПК", "мережа Starlink не відповідає", 0.8),
    ]
    verdict = fv.build(flight(), events, STARTED, 480)
    assert verdict["level"] == "warn"
    assert [c["text"] for c in verdict["causes"]] == [
        "21:02 — Starlink на дроні: великі втрати на прийомі (2 рази, тривало усього 28 с)",
        "21:06 — Starlink біля ПК: мережа Starlink не відповідає (тривало 0,8 с)",
    ]


def test_the_dish_does_not_matter_to_a_flight_over_the_local_network():
    """Bench 2.1.46, 18:27:51: «Були збої» only because of 5.9 s of Starlink loss; the video came over the LAN."""
    data = {"sideText": "Starlink", "text": "великі втрати на прийомі", "agoS": 6, "seconds": 5.9, "kind": "loss"}
    events = [{"t": 130, "time": "", "kind": "starlink", "data": data}]
    lan = [dict(s, link="local") for s in flight()]
    verdict = fv.build(lan, events, STARTED, 480)
    assert verdict["level"] == "ok"
    assert "воно йшло локальною мережею (тривало 5,9 с)" in verdict["causes"][0]["text"], "still told, in grey"
    for other in (flight(), [dict(s, link="cloud") for s in flight()], lost(lan, 126, 3)):
        assert fv.build(other, events, STARTED, 480)["level"] != "ok"


def test_a_video_outage_blamed_on_the_dish_next_to_the_pc():
    samples = lost(flight(), 100, 3, verdictCode="camera-unreachable")
    events = [
        {
            "t": 105,
            "time": "",
            "kind": "outage",
            "text": "Обрив зв’язку 3 с · бік: тарілка біля ПК · Starlink біля ПК: немає прийому від супутника",
        }
    ]
    verdict = fv.build(samples, events, STARTED, 480)
    assert verdict["causes"][0]["text"].startswith("21:01 — Starlink біля ПК: немає прийому від супутника")


def test_camera_2_without_a_picture_in_its_window_is_told_amber():
    """Bench 2.1.33 (07:53): camera 2's packets came (25 fps, ~420 kbit/s) but its window showed no frame all flight,
    and the summary said «Політ без проблем»."""
    samples = flight(98)
    for i in range(98):
        samples[i] = dict(samples[i], thermal="live", thermalFps=25.0, thermalShownFps=0 if i >= 5 else 25)
    verdict = fv.build(samples, [], STARTED, 98)
    assert verdict["level"] == "warn" and verdict["noVideoS"] == 0, "the main video was fine: never red"
    assert [c["text"] for c in verdict["causes"]] == ["21:00 — камера 2 (USB) без картинки (тривало 1 хв 33 с)"]


def test_camera_2_that_stopped_after_it_had_worked_is_one_calm_line():
    """Bench 2.1.49: the thermal camera died (its stream was stopped), the camera offered no second stream any more (no
    «thermal» state in the samples), the window stood dimmed with the reason, and the summary said «Політ без проблем»."""
    watch = fv.Camera2Watch()
    fault = (
        "не надсилає: USB-пристрій ще не дає картинки: камера чекає на неї; якщо довго — перезапустіть його живлення"
    )
    samples = flight(120)
    for i in range(120):
        if i < 30:
            assert not watch.look("cam", True, 25, "")
            samples[i] = dict(samples[i], thermal="live", thermalFps=25.0, thermalShownFps=25)
        elif watch.look("cam", True, 0, fault):
            samples[i] = dict(samples[i], thermalStopped=True)
    verdict = fv.build(samples, [], STARTED, 120)
    assert verdict["level"] == "warn" and verdict["noVideoS"] == 0, "calm: amber, never red; the main video was fine"
    assert verdict["title"] != "Політ без проблем"
    assert [c["text"] for c in verdict["causes"]] == ["21:00 — камера 2 (USB) без картинки (тривало 1 хв 30 с)"]


def test_camera_2_that_stopped_answering_is_one_line_not_two():
    """Review 2026-12-23, S7: a deaf USB camera sets both marks for the same seconds («usbStuck» from the camera's word,
    «thermalStopped» from the window): one cause, one amber line."""
    samples = flight(120)
    for i in range(120):
        if i < 30:
            samples[i] = dict(samples[i], thermal="live", thermalFps=25.0, thermalShownFps=25)
        else:
            samples[i] = dict(samples[i], thermalStopped=True, usbStuck=True)
    verdict = fv.build(samples, [], STARTED, 120)
    assert verdict["level"] == "warn" and verdict["noVideoS"] == 0
    assert len(verdict["causes"]) == 1 and fv.USB_STUCK in verdict["causes"][0]["text"], verdict["causes"]


def test_camera_2_watch_blames_only_a_camera_that_had_worked_and_whose_window_is_open():
    fault = "не надсилає: цей USB-пристрій не підтримується"
    watch = fv.Camera2Watch()
    assert not watch.look("cam", True, 0, fault), "never gave a picture: its window says why, the flight is not blamed"
    assert not watch.look("cam", True, 25, "")
    assert not watch.look("cam", True, 0, ""), "no fault told (starting, held for the link): the other lines judge it"
    assert not watch.look("cam", False, 0, fault), "its window is closed: nothing asked"
    assert watch.look("cam", True, 0, fault)
    assert watch.look("cam", True, 0, fault), "remembered for the next flight of this station too"
    assert not watch.look("other", True, 0, fault), "another camera: its own story"
    assert not watch.look("cam", True, 12, ""), "it is back"


def test_camera_2_opening_paused_or_closed_is_no_cause():
    samples = flight(60)
    for i in range(60):
        extra = {"thermal": "live", "thermalShownFps": 25}
        if i < 2:
            extra["thermalShownFps"] = 0  # the window opening: shorter than CAMERA2_MIN_S
        elif 10 <= i < 30:
            extra = {"thermal": "paused", "thermalShownFps": 0}  # the camera holds it for the link
        elif i >= 40:
            extra = {"thermal": "lost"}  # its window closed: nothing shown, nothing asked
        samples[i] = dict(samples[i], **extra)
    assert fv.build(samples, [], STARTED, 60)["causes"] == []


def test_a_drone_without_camera_2_never_gets_its_cause():
    """Universality: most drones have no camera 2 (no «thermal» fields at all), and a camera 2 whose window is closed
    (no «thermalShownFps») is never blamed."""
    assert fv.build(flight(60), [], STARTED, 60)["causes"] == []
    samples = [dict(s, thermal="lost") for s in flight(60)]
    assert fv.build(samples, [], STARTED, 60)["causes"] == []


def _bench_2136_reboot(camera2_back_at=None):
    """Bench 2.1.36 row 16: «Перезапустити камеру» in flight at 21:00:26; the main video back 29 s later; the
    camera's boot read 48.7 s in (uptime 10 s); camera 2 lost, its stream and window gone, back at ``camera2_back_at``."""
    samples = flight(400)
    for i in range(400):
        samples[i] = dict(samples[i], thermal="live", thermalShownFps=25)
    samples = lost(samples, 26, 29, verdictCode="camera-unreachable")
    end = camera2_back_at or 400
    for i in range(26, end):
        samples[i] = (
            dict(samples[i], thermal="lost", thermalShownFps=0)
            if i < 32
            else {k: v for k, v in samples[i].items() if not k.startswith("thermal")}
        )
    events = [
        {
            "t": 31,
            "kind": "alert",
            "data": {"code": "telemetry-lost", "level": "critical", "text": "Дані польотника втрачено"},
        },
        {
            "t": 48.7,
            "kind": "camera-back",
            "data": {
                "host": "h",
                "restarted": True,
                "reason": "reboot",
                "uptimeS": 10,
                "unseen": True,
                "expected": True,
            },
        },
    ]
    return samples, events


def test_the_stations_own_camera_reboot_is_said_in_one_line_never_a_failure():
    samples, events = _bench_2136_reboot(camera2_back_at=70)
    verdict = fv.build(samples, events, STARTED, 400)
    assert verdict["level"] == "ok" and verdict["title"] == "Політ без проблем"
    assert [c["text"] for c in verdict["causes"]] == [
        "21:00 — камеру перезапустила станція (так задумано) (без відео 29 с)"
    ]
    assert verdict["noVideoS"] == 29 and verdict["recovery"]["outages"] == []


def test_camera_2_gone_long_after_the_reboot_is_told_with_its_real_length():
    # The summary said «тривало 6 с» while camera 2 was gone 326 s: its stream and window were removed in the gap.
    samples, events = _bench_2136_reboot(camera2_back_at=352)
    verdict = fv.build(samples, events, STARTED, 400)
    assert verdict["level"] == "warn"
    assert "21:00 — камера 2 (USB) без картинки (тривало 5 хв 26 с)" in [c["text"] for c in verdict["causes"]]


def test_camera_2_gone_without_a_reboot_counts_until_it_is_back():
    samples = flight(100)
    for i in range(100):
        samples[i] = dict(samples[i], thermal="live", thermalShownFps=25)
    for i in range(10, 13):
        samples[i] = dict(samples[i], thermal="lost", thermalShownFps=0)
    for i in range(13, 60):
        samples[i] = {k: v for k, v in samples[i].items() if not k.startswith("thermal")}
    texts = [c["text"] for c in fv.build(samples, [], STARTED, 100)["causes"]]
    assert texts == ["21:00 — камера 2 (USB) без картинки (тривало 50 с)"]


def test_an_unplanned_restart_is_still_red_and_a_reboot_that_never_ends_is_a_failure():
    samples, events = _bench_2136_reboot(camera2_back_at=70)
    events[1]["data"] = dict(events[1]["data"], reason="watchdog", expected=False)
    assert fv.build(samples, events, STARTED, 400)["level"] == "bad"
    samples, events = _bench_2136_reboot(camera2_back_at=70)
    samples = lost(samples, 55, 120)  # the main video never came back in time after the station's reboot
    assert fv.build(samples, events, STARTED, 400)["level"] == "bad"


def test_a_camera_lost_then_back_from_a_planned_restart_is_no_failure():
    samples = lost(flight(), 60, 25, verdictCode="camera-unreachable")
    events = [
        {"t": 70, "kind": "camera-lost", "data": {"host": "h", "expected": False}},
        {
            "t": 90,
            "kind": "camera-back",
            "data": {"host": "h", "restarted": True, "reason": "reboot", "uptimeS": 20, "expected": True},
        },
    ]
    verdict = fv.build(samples, events, STARTED, 480)
    assert verdict["level"] == "ok"


def alert(t, code, text, **data):
    return {"t": t, "time": "21:03:20", "kind": "alert", "text": text, "data": {"code": code, "text": text, **data}}


def test_only_a_disarm_in_the_air_is_a_trouble():
    """Bench 2.1.45, bug 3: every landing was «мотори вимкнулись у повітрі» and made the summary yellow."""
    landed = fv.build(flight(), [alert(200, "disarmed", "Мотори вимкнено")], STARTED, 480)
    assert (landed["level"], landed["title"]) == ("ok", "Політ без проблем")
    assert [c["text"] for c in landed["causes"]] == ["21:03 — мотори вимкнено"]
    text = "Мотори вимкнено у повітрі · висота 30 м"
    air = fv.build(flight(), [alert(200, "disarmed-air", text)], STARTED, 480)
    assert air["level"] == "warn" and air["causes"][0]["text"] == "21:03 — мотори вимкнено у повітрі · висота 30 м"


def with_camera2(samples, gone_from=None, shown=25):
    for i in range(5, len(samples)):
        gone = gone_from is not None and i >= gone_from
        samples[i] = dict(samples[i], thermal="lost" if gone else "live", thermalShownFps=0 if gone else shown)
    return samples


def test_the_battery_unplugged_after_the_landing_is_told_with_its_time_and_is_no_failure():
    """Bench 2.1.45, bug 4: 2 min 26 s without the main video were «Без відео 0 с», and camera 2, gone with it, made the
    summary yellow. One rule for both cameras."""
    for camera2 in (False, True):
        samples = lost(flight(armed=False), 334, 146, verdictCode="camera-unreachable")
        if camera2:
            with_camera2(samples, gone_from=332)
        gone = [alert(337, "telemetry-lost", "Дані польотника втрачено")]  # the controller has no power either
        verdict = fv.build(samples, gone, STARTED, 480)
        assert (verdict["level"], verdict["title"]) == ("ok", "Політ без проблем"), verdict["causes"]
        assert verdict["noVideoS"] == 146 and verdict["outages"] == 0
        assert [c["text"] for c in verdict["causes"]] == [
            "21:05 — відео зникло до кінця польоту: дрон стояв роззброєний, схоже, вимкнули живлення (без відео 2 хв 26 с)"
        ]
        summary = {"durationS": 480, "lostS": 146, "outages": 0, "endLostS": 146, "fpsAvg": 30, "fpsMin": 30}
        tile = fv.tiles(summary)[1]
        assert tile["value"] == "2 хв 26 с" and tile["hint"] == "наприкінці польоту"


def powered_off(start=334, total=480, armed=False, silent_from=None):
    """The seconds as the recorder writes them: 3 s after the power went nobody knows the arm state any more."""
    samples = lost(flight(armed=armed), start, total - start, verdictCode="camera-unreachable")
    for i in range(start + 3 if silent_from is None else silent_from, total):
        samples[i] = dict(samples[i], armed=None, fcOk=False)
    return samples


def test_the_battery_unplugged_long_enough_for_the_station_to_miss_the_camera_is_no_failure_either():
    """Bench 2.1.46, row 4 (18:29:38): «Камера не відповідає» comes ~11 s after the cut and made it «Серйозні збої»."""
    events = [
        alert(337, "telemetry-lost", "Дані польотника втрачено"),
        {"t": 345, "kind": "camera-lost", "data": {"host": "h"}},
    ]
    for camera2 in (False, True):
        samples = powered_off()
        if camera2:
            with_camera2(samples, gone_from=332)
        verdict = fv.build(samples, events, STARTED, 480)
        assert (verdict["level"], verdict["noVideoS"], verdict["endLostS"]) == ("ok", 146, 146), verdict["causes"]
        assert len(verdict["causes"]) == 1 and "вимкнули живлення (без відео 2 хв 26 с)" in verdict["causes"][0]["text"]
        assert fv.breaks(samples, events) == [] and verdict["recovery"]["text"] == ""


def test_a_camera_that_dies_armed_or_with_the_arm_state_unknown_stays_red():
    events = [{"t": 345, "kind": "camera-lost", "data": {"host": "h"}}]
    for samples in (powered_off(armed=True), powered_off(silent_from=300)):
        verdict = fv.build(samples, events, STARTED, 480)
        assert verdict["level"] == "bad" and "камера перестала відповідати" in verdict["causes"][0]["text"]
        assert len(fv.breaks(samples, events)) == 1


def test_the_battery_changed_on_the_ground_is_no_failure():
    samples = powered_off(200, 260) + flight(armed=False)[260:]
    back = {"host": "h", "restarted": True, "reason": "power-on", "uptimeS": 20, "expected": False}
    events = [
        {"t": 211, "kind": "camera-lost", "data": {"host": "h"}},
        alert(203, "telemetry-lost", "Дані польотника втрачено"),
        {"t": 262, "kind": "camera-back", "data": back},
    ]
    verdict = fv.build(samples, events, STARTED, 480)
    assert (verdict["level"], verdict["noVideoS"]) == ("ok", 60), verdict["causes"]
    assert [c["text"] for c in verdict["causes"]] == ["21:03 — " + fv.POWERED_OFF_ON_GROUND + " (без відео 1 хв)"]
    hung = [dict(e, data=dict(e["data"], reason="watchdog")) if e["kind"] == "camera-back" else e for e in events]
    assert fv.build(samples, hung, STARTED, 480)["level"] == "bad", "a camera that hung is a failure on the ground too"
    flying = powered_off(200, 260, armed=True) + flight()[260:]
    assert fv.build(flying, events, STARTED, 480)["level"] == "bad"


def test_a_camera_2_that_died_alone_or_long_before_is_still_told():
    alone = with_camera2(flight(armed=False), gone_from=334)
    verdict = fv.build(alone, [], STARTED, 480)
    assert (
        verdict["level"] == "warn" and "камера 2 (USB) без картинки (тривало 2 хв 26 с)" in verdict["causes"][0]["text"]
    )
    before = with_camera2(lost(flight(armed=False), 334, 146), gone_from=234)
    verdict = fv.build(before, [], STARTED, 480)
    assert verdict["level"] == "warn"
    assert "камера 2 (USB) без картинки (тривало 1 хв 40 с)" in verdict["causes"][0]["text"], "until all went off"


def test_the_video_gone_at_the_end_with_the_arm_state_unknown_keeps_its_time():
    samples = [{k: v for k, v in s.items() if k != "armed"} for s in lost(flight(), 400, 80)]
    verdict = fv.build(samples, [], STARTED, 480)
    assert verdict["level"] == "warn" and verdict["noVideoS"] == 80, "amber, never red, and not «0 с»"
    in_air = with_camera2(lost(flight(), 400, 80, verdictCode="camera-silent"), gone_from=400)
    verdict = fv.build(in_air, [], STARTED, 480)
    assert verdict["level"] == "bad" and verdict["noVideoS"] == 80


def test_a_pause_nobody_can_see_does_not_make_a_clean_flight_yellow():
    """Bench 2.1.45, bug 8: 3 of the last 6 summaries: «картинка зупинялась, хоча втрат у мережі не було (пауз 0 с)»."""
    for hidden, frozen in ((4, 18), (4, 28), (3, 40)):
        unseen = flight(**{"47": {"lossPct": 0.0, "frozenMs": frozen, "hiddenFrames": hidden}})
        assert fv.build(unseen, [], STARTED, 480)["causes"] == [], (hidden, frozen)
    two = flight(
        **{"47": {"lossPct": 0.0, "frozenMs": 7, "hiddenFrames": 2}, "50": {"frozenMs": 18, "hiddenFrames": 2}}
    )
    assert fv.build(two, [], STARTED, 480)["level"] == "ok"
    # Bench 2.1.47, bug 7: one pause of 55 ms at 25 fps («пауз 0,1 с») in a minute of clean video, yellow again.
    for hidden, frozen, loss in ((4, 55, 0.0), (4, 115, 2.0), (6, 149, 0.0)):
        blink = flight(**{"35": {"lossPct": loss, "frozenMs": frozen, "hiddenFrames": hidden}})
        assert fv.build(blink, [], STARTED, 480)["level"] == "ok", (hidden, frozen)
    seen = flight(**{"47": {"lossPct": 2.0, "frozenMs": 220, "hiddenFrames": 4}})
    assert fv.build(seen, [], STARTED, 480)["level"] == "warn"
    # Many short ones in a row do disturb: half a second in all.
    row = flight(**{str(t): {"lossPct": 2.0, "frozenMs": 110, "hiddenFrames": 4} for t in range(47, 52)})
    assert fv.build(row, [], STARTED, 480)["level"] == "warn"


def test_the_picture_settling_after_the_stations_own_restart_is_part_of_it():
    """Bench 2.1.45, bug 1: «Були збої» next to «камеру перезапустила станція (так задумано)»."""
    samples = lost(flight(), 100, 30, verdictCode="camera-restart")
    samples[131] = dict(samples[131], lossPct=4.0, frozenMs=400, hiddenFrames=9)
    back = {"host": "h", "restarted": True, "expected": True, "uptimeS": 20}
    events = [
        {"t": 101, "kind": "camera-lost", "data": {"host": "h", "expected": True}},
        {"t": 131, "kind": "camera-back", "data": back},
    ]
    verdict = fv.build(samples, events, STARTED, 480)
    assert verdict["level"] == "ok", verdict["causes"]
    assert [c["text"] for c in verdict["causes"]] == [
        "21:01 — камеру перезапустила станція (так задумано) (без відео 30 с)"
    ]
    samples[330] = dict(samples[330], lossPct=4.0, frozenMs=400, hiddenFrames=9)
    assert fv.build(samples, events, STARTED, 480)["level"] == "warn", "a real pause later still counts"


def test_the_tile_counts_the_breaks_as_the_line_under_it_does():
    """Bench 2.1.50: «5 обривів» on the tile and «Зв’язок зникав 4 рази» under it for one flight (one of the five
    stretches without a picture was the station's own restart of the camera)."""
    summary = {"durationS": 3000, "lostS": 80, "outages": 5, "breaks": 4}
    assert fv.tiles(summary)[1]["hint"] == "зв’язок зникав 4 рази"
    assert fv.tiles(dict(summary, breaks=0))[1]["hint"] == "", "only planned stretches: nothing «зникало»"
    assert fv.tiles({"durationS": 60, "lostS": 0, "outages": 0, "breaks": 0})[1]["hint"] == ""


def test_a_break_after_the_video_came_back_from_a_restart_is_no_planned_one():
    """Bench 2.1.50 (remark 10): the video program killed 80 s after a restart was «так задумано»."""
    samples = lost(flight(), 100, 25, verdictCode="camera-restart")
    samples = lost(samples, 185, 15, verdictCode="video-only")
    back = {"host": "h", "restarted": True, "expected": True, "uptimeS": 20}
    events = [
        {"t": 101, "kind": "camera-lost", "data": {"host": "h", "expected": True}},
        {"t": 131, "kind": "camera-back", "data": back},
    ]
    texts = [c["text"] for c in fv.build(samples, events, STARTED, 480)["causes"]]
    assert len(texts) == 2 and "без відео 25 с" in texts[0] and "15 с" in texts[1], texts
    assert "так задумано" not in texts[1], texts
    assert [o["start"] for o in fv.breaks(samples, events)] == [185], fv.breaks(samples, events)


def test_a_second_blink_right_after_the_restart_is_still_part_of_it():
    samples = lost(flight(), 100, 25, verdictCode="camera-restart")
    samples = lost(samples, 130, 4, verdictCode="video-only")
    back = {"host": "h", "restarted": True, "expected": True, "uptimeS": 20}
    events = [{"t": 131, "kind": "camera-back", "data": back}]
    verdict = fv.build(samples, events, STARTED, 480)
    assert verdict["level"] == "ok", verdict["causes"]


def test_a_sleeping_pc_is_named_and_is_no_freeze_of_the_station():
    """Audit 2026-12-31, 8: the lid closed for 1200 s gave «Політ без проблем», or «станція на ПК підвисла на 1200 с»."""
    for lag in ({}, {"guiLagMs": 1_200_000}):
        for gone in (0, 5):
            samples = flight(200)
            for s in samples[100:]:
                s["t"] += 1200
            samples[100].update(lag)
            lost(samples, 100, gone, verdictCode="pc-offline")
            verdict = fv.build(samples, [], STARTED, 200)
            texts = [c["text"] for c in verdict["causes"]]
            assert len(texts) == 1 and verdict["level"] != "ok", texts
            assert texts[0].startswith("21:01 — ПК спав або станція стояла: 20 хв без запису"), texts
            assert verdict["noVideoS"] == gone
            assert ("без відео 5 с" in texts[0]) is bool(gone)


def test_a_sleep_in_the_middle_of_an_outage_is_not_its_length():
    samples = flight(200)
    lost(samples, 95, 10, verdictCode="pc-offline")
    for s in samples[100:]:
        s["t"] += 1200
    verdict = fv.build(samples, [], STARTED, 200)
    assert verdict["noVideoS"] == 10
    assert [(o["seconds"], o["back"]["video"]) for o in verdict["recovery"]["outages"]] == [(10, 10)]


def test_seconds_that_came_rarely_are_counted_by_their_time():
    """Audit 2026-12-31, 10: a busy PC wrote one second of three; «Без відео 10 с» stood beside a break of 28 s."""
    samples = [{"t": i * 3, "fps": 30, "lost": 20 <= i < 30, "armed": True} for i in range(100)]
    verdict = fv.build(samples, [], STARTED, 300)
    assert verdict["noVideoS"] == 30
    assert [o["seconds"] for o in verdict["recovery"]["outages"]] == [30]
    assert verdict["recovery"]["outages"][0]["back"] == {"video": 30}


def test_a_pause_of_the_picture_beside_a_break_is_part_of_it():
    """O34: the picture's pause at the edges of an outage was told again as «хоча втрат у мережі не було»."""
    samples = lost(flight(), 100, 4, verdictCode="no-packets")
    for i in (99, 104):
        samples[i].update(frozenMs=900, lossPct=0)
    texts = [c["text"] for c in fv.build(samples, [], STARTED, 480)["causes"]]
    assert texts == ["21:01 — від камери не приходило відео (без відео 4 с)"]
    samples[200].update(frozenMs=900, lossPct=0)  # one of its own is told as before
    texts = [c["text"] for c in fv.build(samples, [], STARTED, 480)["causes"]]
    assert len(texts) == 2 and "хоча втрат у мережі не було (пауз 0,9 с)" in texts[1]


def test_the_part_another_station_flew_is_named():
    """Audit 2026-12-31, 11: half a flight by another pilot was «Політ без проблем» without a word of it."""
    samples = flight(300)
    for s in samples[100:250]:
        s["reader"] = True
    verdict = fv.build(samples, [], STARTED, 300)
    assert verdict["level"] == "ok"
    assert [c["text"] for c in verdict["causes"]] == ["21:01 — дроном керувала інша станція (тривало 2 хв 30 с)"]


def test_a_long_stutter_that_ends_in_an_outage_is_told():
    """Review of PR 1094: 300 s of pauses were dropped whole for one lost second at their end."""
    samples = lost(flight(), 400, 1, verdictCode="no-packets")
    for i in range(100, 400):
        samples[i].update(frozenMs=500, lossPct=0)
    texts = [c["text"] for c in fv.build(samples, [], STARTED, 480)["causes"]]
    assert any("хоча втрат у мережі не було (пауз 2 хв 30 с)" in text for text in texts), texts
    assert any("без відео 1 с" in text for text in texts), texts


def test_a_stutter_cut_by_an_outage_every_few_seconds_is_told_and_an_outage_s_own_edge_is_not():
    """Second review of PR 1094: every second of a 5 minute stutter was some outage's edge."""
    samples = flight()
    for i in range(100, 400):
        samples[i].update(frozenMs=500, lossPct=0)
    for i in range(100, 400, 5):
        lost(samples, i, 1, verdictCode="no-packets")
    texts = [c["text"] for c in fv.build(samples, [], STARTED, 480)["causes"]]
    assert any("хоча втрат у мережі не було (пауз 2 хв)" in text for text in texts), texts
    samples = flight()
    for i in range(100, 400, 10):  # the picture stops a second before and two after: nothing of its own
        lost(samples, i, 1, verdictCode="no-packets")
        for beside in (i - 1, i + 1, i + 2):
            samples[beside].update(frozenMs=500, lossPct=0)
    texts = [c["text"] for c in fv.build(samples, [], STARTED, 480)["causes"]]
    assert not any("картинка зупинялась" in text for text in texts), texts


def test_many_breaks_with_many_events_are_not_read_again_for_each_other(monkeypatch):
    """Second review of PR 1094: 44 breaks with 2843 events took 18 s, all of them sorted anew for every lost camera."""
    samples, events = flight(), []
    for s in samples:
        s["armed"] = False
    for i in range(20, 420, 10):
        lost(samples, i, 2, verdictCode="no-packets")
        host = {"host": "10.0.0.1"}
        events.append({"t": i, "time": "", "kind": "camera-lost", "text": "", "data": host})
        back = {**host, "restarted": True, "reason": "watchdog", "uptimeS": 1}
        events.append({"t": i + 2, "time": "", "kind": "camera-back", "text": "", "data": back})
    events += [{"t": i % 480, "time": "", "kind": "note", "text": "x"} for i in range(3000)]
    asked, looked, steps, number, camera_events = [0], [0], [0], fv._number, fv._camera_events

    def count(box, real):
        def counted(*args):
            box[0] += 1
            return real(*args)

        return counted

    monkeypatch.setattr(fv, "_number", count(asked, number))
    monkeypatch.setattr(fv, "_camera_events", count(looked, camera_events))
    fv.build(samples, events, STARTED, 480, count(steps, lambda: None))
    assert looked == [1] and asked[0] < 20 * (len(samples) + len(events)), (looked, asked)
    assert steps[0] > 40 * 3, "who counts for nobody can stop at any of the breaks"
