"""«Польотні логи» (owner 2026-12-16): the badge counts the breaks the details count, the video-gone seconds, events
of one second as one line."""

import json

import flight_journal as fj
import flight_log as fl
from test_flight_log import make, recounted


def second(t, lost=False, fps=10, **more):
    return {"t": float(t), "lost": lost, "fps": 0 if lost else fps, "latencyMs": 13, "lossPct": 0.0, **more}


# The owner's flight CDA2F2 2026-12-16 10:45: the video was called lost before the first picture.
SAMPLES = [second(t, fps=0, armed=False) for t in range(9)]
SAMPLES += [second(9, lost=True, armed=False, verdictCode="no-picture", verdictText="")]
SAMPLES += [second(t, armed=False) for t in range(10, 40)]
CAUSE = "Відео приходить, але не показується · чекаю повного кадру"
EVENTS = [
    {"t": 9.0, "time": "10:45:43", "kind": "lost", "text": "Відео зникло"},
    {"t": 9.0, "time": "10:45:43", "kind": "verdictText", "text": f"Причина: {CAUSE}"},
    {"t": 10.0, "time": "10:45:44", "kind": "outage", "text": f"Обрив зв’язку 1 с · бік: камера · {CAUSE}"},
    {"t": 10.0, "time": "10:45:44", "kind": "lost", "text": "Відео повернулося"},
]


def old_flight(root):
    """A flight written by the station before this change: its summary says no outage at all."""
    folder = root / "2026-12-16_10-45-34 CDA2F2"
    folder.mkdir(parents=True)
    (folder / fl.HEADER).write_text(json.dumps({"camera": "CDA2F2", "started": "2026-12-16 10:45:34"}))
    (folder / "summary.json").write_text(json.dumps({"durationS": 40, "outages": 0, "lostS": 0}))
    for name, rows in (("seconds.jsonl", SAMPLES), ("events.jsonl", EVENTS)):
        (folder / name).write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    return folder


def test_the_badge_counts_the_same_breaks_as_the_details(tmp_path):
    rt, _, _ = make(tmp_path, [{}])
    old_flight(tmp_path / "box")
    rt.refresh()
    recounted(rt)
    flight = rt.flights[0]
    details = rt.flightDetails(flight["path"])
    tiles = {t["label"]: t for t in details["tiles"]}
    assert flight["breaks"] == 1
    assert tiles["Обриви"]["value"] == "1"
    assert details["recovery"] == "Зв’язок зникав 1 раз: повернувся за 1 с"
    assert details["card"]["level"] == "warn"
    assert details["card"]["text"] == "1 короткий обрив, найдовший 1 с · причина: камера не встигла дати повний кадр"
    assert any(details["latency"]["lost"]) and len(details["latency"]["values"]) == 40


def test_video_gone_seconds_are_counted(tmp_path):
    summary = fl.summarize(SAMPLES, EVENTS, "2026-12-16 10:45:34", "", 40)
    assert (summary["lostS"], summary["outages"], summary["breaks"]) == (1, 1, 1)
    assert "Без відео: 1 с (зв’язок зникав 1 раз)" in fl.summary_lines(summary)
    assert "Кадри: 10 к/с середнє · 10 к/с найменше" in fl.summary_lines(summary)


def test_events_of_one_second_and_one_break_are_one_line():
    assert fj.plain_events(EVENTS) == [
        {"time": "10:45:43", "text": "відео зникло на 1 с — камера не встигла дати повний кадр", "level": "bad"}
    ]
    more = [
        {"t": 1.0, "time": "10:00:01", "kind": "armed", "text": "Дрон заармлено"},
        {"t": 1.0, "time": "10:00:01", "kind": "preset", "text": "Пресет відео: 540p30"},
        {"t": 1.0, "time": "10:00:01", "kind": "preset", "text": "Пресет відео: 540p30"},
    ]
    assert fj.plain_events(more) == [{"time": "10:00:01", "text": "дрон заармлено; пресет відео: 540p30", "level": ""}]


def test_only_the_recordings_of_this_flight(tmp_path):
    import os
    from datetime import datetime

    for stamp, end in (("10-45-40", "10:50:00"), ("08-00-00", "08:05:00"), ("11-30-00", "11:31:00")):
        path = tmp_path / f"FPV_CDA2F2_2026-12-16_{stamp}.mp4"
        path.write_bytes(b"v")
        at = datetime.fromisoformat(f"2026-12-16 {end}").timestamp()
        os.utime(path, (at, at))
    found = fj.videos(str(tmp_path), "2026-12-16 10:45:34", "2026-12-16 10:56:10")
    assert [v["name"] for v in found] == ["FPV_CDA2F2_2026-12-16_10-45-40.mp4"]
