"""R2 ideas 1 and 8: the video delay in two parts and the advice in «Зв’язок»."""

import link_advice as la


def test_the_delay_is_split_into_the_channel_and_this_pc():
    s = la.delay_split(100, smoothing_ms=40)
    assert (s["channel"], s["pc"], s["total"], s["measured"]) == (50, 100, 150, False)
    assert la.delay_split(None) is None and la.delay_split(-1) is None


def test_a_measured_delay_replaces_the_estimate():
    s = la.delay_split(100, smoothing_ms=40, measured_ms=230)
    assert (s["channel"], s["pc"], s["measured"]) == (50, 180, True)
    assert "цей ПК і камера" in s["words"]


def test_the_bigger_part_is_named():
    assert la.delay_split(400, 0)["words"].startswith("Більша частина — канал")
    assert "з них 40 мс станція згладжує" in la.delay_split(20, 40)["words"], "the most the station smooths"
    assert "згладжує" not in la.delay_split(20, 10)["words"]
    assert la.delay_split(120, 0)["words"].startswith("Канал і цей ПК")


def test_losses_advise_a_lower_preset():
    tips = la.advice("loss", {"lossPct": 2.5})
    assert tips == [
        "Втрачається 2,5% пакетів по дорозі від дрона → знизьте пресет (менший бітрейт) або увімкніть «Авто»."
    ]
    assert la.advice("ok", {"lossPct": 3})[0].startswith("Втрачається 3% пакетів")
    assert la.advice("jitter", {"jitterMs": 35})[0].startswith("Відео приходить нерівно")


def test_outages_by_side():
    drone = [{"side": "дрон"}, {"side": "дрон"}]
    assert any("на боці дрона" in t for t in la.advice(outages=drone))
    assert la.advice(outages=[{"side": "дрон"}]) == [], "one outage is not a pattern"
    dish = [{"side": "тарілка"}] * 2
    assert any("відкрите небо" in t for t in la.advice(outages=dish))
    assert any("інтернет ПК" in t for t in la.advice("pc-offline"))


def test_the_way_of_connecting():
    split = la.delay_split(300)
    assert any("«Локальна»" in t for t in la.advice(kind="cloud", split=split))
    assert any("«Локальна»" in t for t in la.advice(kind="starlink", split=split))
    assert la.advice(kind="local", split=split) == []
    assert any("згладжує" in t for t in la.advice(split=la.delay_split(20, 40)))
    assert la.BIG_SMOOTHING_MS <= __import__("rtp_relay").SMOOTHING_MAX_MS, "reachable"


def test_at_most_three_tips_without_repeats():
    tips = la.advice(
        "pc-offline",
        {"lossPct": 5},
        [{"side": "дрон"}] * 2 + [{"side": "тарілка"}] * 2,
        "cloud",
        la.delay_split(300, 200),
    )
    assert len(tips) == 3 and len(set(tips)) == 3
    assert la.advice() == []


def test_the_timed_share_of_this_pc_replaces_the_estimate():
    s = la.delay_split(100, smoothing_ms=20, decode_ms=110)
    assert (s["pc"], s["pcTimed"], s["measured"]) == (130, True, False)
    assert la.delay_split(100)["pcTimed"] is False
    assert la.delay_split(100, measured_ms=300, decode_ms=110)["pc"] == 250, "a measured delay still wins"


def test_a_busy_processor_is_the_first_tip():
    from link_advice import CpuAverage, advice

    assert advice(cpu=92.4)[0].startswith("Процесор цього ПК завантажений на 92%")
    assert advice(cpu=60) == [] and advice(cpu=None) == []
    values = iter([0, 90, 95, 100, 20, 30])  # the first (priming) reading is left out
    average = CpuAverage(sample=lambda: next(values), keep=4)
    assert average() is None and average() == 92.5, "half of the samples first, then the average"


def test_starved_full_frames_get_a_tip():
    stream = {"keyframeKb": 1.7, "frameKb": 8.7, "keyframeS": 1.0}
    tips = la.camera_advice("ok", stream)
    assert not any("Повний кадр" in t for t in la.advice("ok", stream)), "the camera is not «Зв’язок»'s"
    assert any("Повний кадр (1,7 КБ)" in t and "звичайний (8,7 КБ)" in t and "раз на 1 с" in t for t in tips)
    assert not la.starved_keyframes({"keyframeKb": 30.0, "frameKb": 8.7})
    assert not la.starved_keyframes({"keyframeKb": 0.5, "frameKb": 1.5}), "a nearly still picture"
    assert not la.starved_keyframes({"keyframeKb": None, "frameKb": 8.7})


def test_no_picture_is_the_cameras_full_frames_not_the_pcs_internet():
    """2026-12-07: «чекаю повного кадру» outages were told «перевірте інтернет ПК»."""
    import link_doctor

    side = link_doctor.outage_side("no-picture", "local")
    assert side == "камера"
    tips = la.advice(outages=[{"side": side}, {"side": side}])
    assert not any("інтернет ПК:" in t for t in tips)
    assert not any("камери" in t for t in tips), "«Зв’язок» does not talk about the camera"
    assert any("повні кадри" in t for t in la.camera_advice("no-picture"))
    assert any("інтернет ПК" in t for t in la.advice(outages=[{"side": "станція"}] * 2)), "real PC-side losses keep it"


def test_camera_advice_goes_with_its_cause_and_has_no_technical_word():
    """Bench 2.1.51 (remark 9): the «qpDelta» advice stayed for the whole flight after the video was good again."""
    stream = {"keyframeKb": 1.7, "frameKb": 8.7, "keyframeS": 1.0}
    said = la.camera_advice("no-picture", stream)
    assert len(said) == 2 and not any("qpDelta" in t for t in said), said
    assert la.camera_advice("ok", {"keyframeKb": 9.0, "frameKb": 8.7}) == []
