"""Тести 2.1.3: «Вийти» closes the flight bar's side sheets («Обладнання» stayed open on the home screen).
The 5-second «Політ … без проблем» notice is gone (owner 2026-12-11: «Підсумок польоту» after every flight)."""

import re
from pathlib import Path

HERE = Path(__file__).resolve().parent


def test_leaving_the_flight_closes_the_flight_bars_sheets():
    main = (HERE / "Main.qml").read_text(encoding="utf-8")
    body = re.search(r"function disconnectDevice\(\) \{(.*?)\n    \}", main, re.S).group(1)
    assert "closeFlightSheets();" in body
    sheets = re.search(r"function closeFlightSheets\(\) \{(.*?)\n    \}", main, re.S).group(1)
    for sheet in ("hardwarePopup", "connectionPopup", "controllerSidePopup", "videoPresetsPopup", "starlinkPopup"):
        assert sheet in sheets, sheet
        assert re.search(r"id: " + sheet + r"\b", main), sheet


def test_every_finished_flight_opens_the_summary_and_no_notice_is_left():
    main = (HERE / "Main.qml").read_text(encoding="utf-8")
    body = re.search(r"target: blackBox\s+function onFinished\(\) \{(.*?)\}", main, re.S).group(1)
    assert body.strip() == "flightSummaryPopup.open();"
    assert "flightOkNotice" not in main and not (HERE / "FlightOkNotice.qml").exists()
