"""What the trial station's test mode may press: the list a second time, against every name in the station's QML.

A new control is refused until its name is written in both places, and a renamed one is noticed here.
"""

import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools" / "trial_station"))
import trial_rules as rules  # noqa: E402

QML = {p.name: p.read_text(encoding="utf-8") for p in sorted((ROOT / "src" / "app").glob("*.qml"))}
SOURCE = "\n".join(QML.values())
# Every word in quotes: objectNames are also given through properties (cancelName, headerName, a model's «name»). One
# that is a beginning ("hubTab-" + key) is tried with something behind it.
WORDS = set(re.findall(r"""["']([A-Za-z][\w.:-]{1,79})["']""", SOURCE))
MENU = {"menu-" + action for action in re.findall(r'action: "(\w+)", section', SOURCE)}
# Names with a number behind them, as FlightBar.qml makes them: the rows of the streams and the presets of their list.
NUMBERED = {name + str(n) for name in re.findall(r'objectName: "(flightBar\w+)" \+', SOURCE) for n in range(10)}
NAMES = WORDS | MENU | NUMBERED | {word + "x" for word in WORDS}

PRESSABLE = """
mainMenuToggle menu-whatsnew menu-flights menu-station menu-instructions menu-hotkeys homeUpdateNotes homeAccounts
homeServers homeThemeToggle homeOfflineToggle homeArchive windowScreen windowMaximize cameraSettings
flightBarHardware flightBarLink flightBarLinkOpen flightBarChartsOpen flightBarStarlinkStatus flightBarHotkeys
flightBarHide flightBarScreen sideMap sideOsd flightMapFollow flightMapCourseUp flightMapShowHome flightMapMarks
flightBarLeave setupOsd osdMoveUndo cameraFly wizardLater archiveClose archiveRowToggle cameraSettingsClose hubTab-x hubClose
osdArrangeOnScreen osd-style-x closeController controllerChannelsToggle controllerAllChannels flightLogClose
recordingClose instructionsGuide_x whatsNewClose hotkeysClose osdClose closeHardware hardwareCamera hardwareFcRow
hardwareBroadcast hardwareRebootCancel closeConnection chainLink_x connectionMoreCharts connectionStreamCharts
closeStarlink starlinkFactsToggle starlinkConfirmCancel closeStreamCharts streamSettingsClose closeVideoPresets
flightSummaryClose quitCancel leaveFlightStay
flightBarStream1 flightBarPresetAuto flightBarPresetAuto2 flightBarPreset6 flightBarPreset9
""".split()

# Never, in any window. «x*» = every name of the station that begins so; each line must find at least one.
REFUSED = """
homeUpdateRestart whatsNewUpdate whatsNewRestart updateAction flash* devicesFlash foundAdd foundCameraAdd
devicesManual cameraAdd* cameraUpdate cameraReboot* cameraRestoreStock* cameraArchive* cameraOfflineArchive
cameraSecondForget cameraAgentRestart archiveDelete* archiveRestore* archiveBulkYes archiveCloseAccess
hardwareCameraReboot hardwareRebootYes hardwareGpsIgnore hardwareBroadcastStop configureController controllerForget
controllerAssign_* assignSwap clearSwap controllerClear_* controllerFixConflict* controllerOfferYes agentFailsafe_*
agentHoldField controllerRecheck* takeOverButton confirmTakeOver acceptOffer handOverTo_* account* cloud* server*
invite* transfer* developer* homePasswordsSave homeJoinApprove homeJoinDecline quitAccept windowQuit starlinkAction*
starlinkConfirmGo broadcast* dvrToggle cameraUdpAllow connectionAllowUdp instructionsAllowUdp connection-* cameraLink*
videoPreset* auto* flightBarPresetSettings flightBarPresetHeader flightBarPresetDetails* flightBarStreamPreset* flightLogDelete recordingDelete flightMapMarksClear* osdMoveDone osdMoveNewPreset leaveFlightLeave
""".split()

# A name with one of these words does something: refused, whatever window it is in. The exceptions only open or close.
DOES = re.compile(
    r"arm(?![a-z])|motor|throttle|stick|failsafe|flash|update|restart|reboot|password|delete|remove|forget|archive"
    r"|assign|clear|apply|save|send|record|publish|allow|confirm|accept|yes$",
    re.IGNORECASE,
)
ONLY_VIEWS = {
    "archiveClose",
    "archiveRowToggle",
    "hardwareRebootCancel",
    "homeArchive",
    "homeUpdateNotes",
    "recordingClose",
    "starlinkConfirmCancel",
}


def anywhere(name):
    return any(rules.may_press(where, name) for where in rules.PRESS)


def matching(rule):
    return {n for n in WORDS if n.startswith(rule[:-1])} if rule.endswith("*") else {rule} & WORDS


def test_exactly_these_controls_of_the_station_may_be_pressed():
    assert {name for name in NAMES if anywhere(name)} == set(PRESSABLE)


def test_every_name_on_the_list_is_in_the_station():
    for names in rules.PRESS.values():
        for name in names:
            assert name.rstrip("*") in WORDS | MENU | NUMBERED, f"{name}: no such control any more"


@pytest.mark.parametrize("rule", REFUSED)
def test_what_acts_is_refused_in_every_window(rule):
    found = matching(rule)
    assert found, f"{rule}: no such control any more, take the new name"
    for name in found | {name + "1" for name in found}:
        assert not anywhere(name), name


def test_no_name_that_says_it_acts_is_on_the_list():
    assert {name for name in NAMES if anywhere(name) and DOES.search(name)} == ONLY_VIEWS


def test_a_flight_is_opened_and_left_by_its_two_buttons_only():
    assert [w for w in rules.PRESS if rules.may_press(w, "cameraFly")] == [rules.HOME]
    assert [w for w in rules.PRESS if rules.may_press(w, "flightBarLeave")] == [rules.FLIGHT, rules.SETUP]
    # The question «leave with motors that may run?» and the summary's «connect again» stay a person's.
    assert rules.PRESS["leaveFlightConfirm"] == ("leaveFlightStay",)
    assert rules.PRESS["flightSummaryPopup"] == ("flightSummaryClose",)


def test_a_preset_is_chosen_in_the_list_of_the_flight_bar_only():
    assert [w for w in rules.PRESS if rules.may_press(w, "flightBarStream1")] == [rules.FLIGHT]
    for name in ("flightBarPresetAuto", "flightBarPresetAuto2", "flightBarPreset6", "flightBarPreset9"):
        assert [w for w in rules.PRESS if rules.may_press(w, name)] == ["flightBarPresetMenu"], name
    assert {name for name in NAMES if rules.is_preset(name)} == {
        "flightBarPresetAuto", "flightBarPresetAuto2", *(f"flightBarPreset{key}" for key in "34567890")
    }  # fmt: skip
    for near in (
        "flightbarpreset6",
        "flightBarPreset６",
        "flightBarPreset6\n",
        "flightBarPreset66",
        " flightBarPreset6",
    ):
        assert not rules.is_preset(near) and not rules.may_press("flightBarPresetMenu", near), near


def test_the_place_counts_and_not_only_the_name():
    assert rules.may_press("archiveDialog", "archiveClose")
    for where in (rules.HOME, "stationSettingsPopup", "?", "", None):
        assert not rules.may_press(where, "archiveClose"), where


@pytest.mark.parametrize(
    "name", ["", "hubTab-", "hubTab-*", "hubTab-a b", "hubTab-x\n", "hubTab-" + "x" * 90, None, 5, ["hubClose"]]
)
def test_a_strange_name_is_refused(name):
    assert not rules.may_press("stationSettingsPopup", name)


def test_open_runs_only_constant_text_that_opens_a_window():
    one = re.compile(
        r"(\w+\.(open|start)\(\)|open(StationSettings|Instructions|OsdSettings|Account)\([\w\", ]*\)|flightBarHidden = false)"
    )
    for name, (page, text) in rules.OPEN.items():
        assert page in ("", rules.HOME, rules.FLIGHT), name
        assert one.fullmatch(text), (name, text)
        assert not re.search("flash|cameraAdd|update|fly", text, re.IGNORECASE), name


def test_close_names_only_windows_of_the_station():
    for name in rules.CLOSE:
        assert name in WORDS, name
    assert not {"flashPopup", "cameraAddPopup", "updatePopup", "firstRunWizard", "quitConfirm"} & set(rules.CLOSE)


def test_escape_closes_only_what_close_may_and_the_questions():
    questions = {
        "hardwareRebootDialog",
        "starlinkConfirm",
        "streamSettingsPopup",
        "flightSummaryPopup",
        "flightBarPresetMenu",
    }
    assert set(rules.ESCAPE) == set(rules.CLOSE) | questions | {"quitConfirm", "leaveFlightConfirm"}
    assert not {"offerPopup", "flashPopup", "cameraAddPopup", "updatePopup", "firstRunWizard", ""} & set(rules.ESCAPE)
    for name in rules.ESCAPE:
        assert name in WORDS, name
