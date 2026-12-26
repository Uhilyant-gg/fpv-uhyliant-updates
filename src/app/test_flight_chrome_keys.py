"""The flight screen's top bar and side panel (owner 2026-12-10): keys without clashes, hints with the keys,
one meaning of the tile dots, «Чистий екран» (H) and «Вийти» asking while the drone may be armed."""

import re
from pathlib import Path

HERE = Path(__file__).resolve().parent


def text(name):
    return (HERE / name).read_text(encoding="utf-8")


def flight_keys():
    """Every single-key Shortcut of the flight screen: Main.qml and TargetKeys.qml."""
    found = []
    for name in ("Main.qml", "TargetKeys.qml"):
        for block in re.findall(r"Shortcut \{(.*?)\n\s*\}", text(name), re.S):
            seq = re.search(r'sequence: "([^"]+)"', block)
            if seq and "pages.currentIndex !== 1" not in block:
                found.append(seq.group(1))
    return found


def test_tile_keys_exist_and_never_clash():
    keys = flight_keys()
    for key in ("M", "O", "R", "T", "H", "S", "L", "U", "P"):
        assert keys.count(key) == 1, (key, keys)
    assert "Z" not in keys, "«Зона» removed (owner 2026-12-16)"
    singles = [k for k in keys if len(k) == 1]
    assert len(singles) == len(set(singles)), singles


def test_map_key_is_the_map_and_sound_moved_to_s():
    main = text("Main.qml")
    assert re.search(r'sequence: "M"\s*\n\s*enabled: [^\n]*\n\s*onActivated: streamsSidebar.toggleMap\(\)', main)
    assert re.search(r'sequence: "S"\s*\n\s*enabled: [^\n]*\n\s*onActivated: cameraAudio.toggleMute\(\)', main)
    for key in ("R", "F9"):  # held in flight (test_key_hold); no autoRepeat: a held key would start a new file
        assert re.search(
            rf'sequence: "{key}"\s*\n\s*autoRepeat: false\n\s*enabled: [^\n]*\n\s*onActivated: w.recordKey\(\)', main
        )
    assert "function toggleMap()" in text("StreamsSidebar.qml")


def test_every_tile_hint_names_its_key():
    side = text("StreamsSidebar.qml")
    for part in (
        '"Мапа (M). "',
        '"Супровід об’єкта (T): "',
        '"Звук (S): "',
        '"OSD (O): "',
        '"Імовірна зона приземлення (L): "',
        '" або U"',
        "F11 — на весь екран",
    ):
        assert part in side, part
    assert '"sideOsdArrange"' not in side, "arranging the OSD: key P and the button in its settings, no sidebar copy"


def test_one_meaning_of_the_dots():
    side = text("StreamsSidebar.qml")
    assert "linkMonitor.lost ? root.red" in side, "no video = red"
    assert 'stream.kind === "main" && linkMonitor.rebooting === true) return theme.busy' in side, "own reboot: blue"
    assert 'win.state === "error" ? root.red : root.amber' in side
    assert "function dotWord(" in side and side.count("root.dotWord(dot,") >= 4


def test_clean_screen_hides_both_panels_and_the_edge_shows_them_over_the_video():
    main = text("Main.qml")
    assert 'sequence: "H"' in main and "w.flightBarHidden = !w.flightBarHidden" in main
    # A red message of any kind opens it: the bar's own ones (no commands, the picture stands, ARM) are not in
    # flightMessages (audit 2.1.52, Н1).
    assert "!flightBarHidden || chromePeek || flightMessages.hasBad || flightBar.hasBad" in main
    # The signal line stays when the bar is hidden (owner 2026-12-23): at the top edge, in the line's own colour.
    assert "onOpenCharts: w.toggleSheet(streamChartsPopup)" in main
    line = main[main.index('objectName: "cleanScreenLine"') :][:400]
    assert "visible: !flightBar.visible && flightBar.signalLevel !==" in line and "color: flightBar.signalColor" in line
    assert (
        main.count("visible: w.chromeShown") == 2
        and "visible: w.chromeShown && extraWindows.sources.length > 0" in main
    )
    # The video keeps its place while the panels are shown by the edge.
    assert "anchors.leftMargin: w.flightBarHidden ? 0 : streamsSidebar.width" in main
    assert "anchors.topMargin: w.flightBarHidden ? 0 : flightBar.height" in main
    assert 'objectName: "cleanScreenEdge"' in main and 'objectName: "flightBarShow"' not in main


def test_leave_asks_while_the_drone_may_be_armed():
    main = text("Main.qml")
    body = main.split("function mayBeArmed() {", 1)[1].split("\n    }", 1)[0]
    assert 't.connected === true && t.health !== "stale"' in body and "return t.armed !== false;" in body
    assert "flightAlerts.telemetrySeen === true" in body
    # This station's radio steers it: asked also when the controller has said nothing in this flight (owner 2026-12-24).
    assert "cameraAgent.leaveWarning" in body and body.index("leaveWarning") < body.index("telemetrySeen")
    assert "else if (w.mayBeArmed())\n                        leaveFlightConfirm.open();" in main


def test_rec_shows_its_time_and_no_free_space():
    bar = text("FlightBar.qml")
    assert '"● REC\\n" + dvrRuntime.elapsedText' in bar
    assert "freeSpaceText" not in bar and "flightBarLowSpace" not in bar
