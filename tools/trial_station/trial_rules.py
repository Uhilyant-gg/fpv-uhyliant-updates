"""What the trial station's test mode may do: the whole list, nothing by default (owner 2026-12-26).

A press is allowed by where the control is (the window it stands in, or the page: «home», «flight», «setup») AND by its
objectName, never by its text. Everything else is refused: the controls, ARM, a flash or an update, the flight
controller's settings, passwords, accounts, the camera's archive, anything that sends or saves for good.

A flight is opened and left by «cameraFly» and «flightBarLeave» (owner 2026-12-31), and only when trial_driver.py knows
more than the name: no radio on this station, the flight controller says «motors off», the button is not an update's.
Offering, accepting and taking over the controls stay refused: the last two send sticks to the drone at once.

The video preset of camera 1 is chosen in the flight bar's list (the check of «Авто» on the bench, 2027-01-02): «Авто 1»,
«Авто 2», the presets 6 and 9, and the one that was set before, to put it back. trial_driver.py adds its conditions.

A new name goes in only after reading its handler in the QML: it may open, close, fold, scroll or switch a view, and
nothing else. One name does a little more, as a person's click does: «cameraSettings» also has this station's agent start
on that camera and tell its state (no controls), and it goes on after the window is closed. ``test_trial_rules.py`` holds the same list a second time, against every objectName of the station.
"""

from __future__ import annotations

import re

HOME, FLIGHT, SETUP = "home", "flight", "setup"  # SETUP: the flight screen without a drone («Налаштування екрана»)

FLY, LEAVE = "cameraFly", "flightBarLeave"  # each with its own conditions in trial_driver.py
STREAM, PRESET_MENU = "flightBarStream1", "flightBarPresetMenu"  # camera 1's row and the list it opens; so have these

_FLIGHT = (
    "flightBarHardware",
    "flightBarLink",
    "flightBarLinkOpen",
    "flightBarChartsOpen",
    "flightBarStarlinkStatus",
    "flightBarHotkeys",
    "flightBarHide",
    "flightBarScreen",
    "sideMap",
    "sideOsd",
    "flightMapFollow",
    "flightMapCourseUp",
    "flightMapShowHome",
    "flightMapMarks",
)
_OSD = ("osdArrangeOnScreen", "osd-style-*")
_CONTROLLER = ("closeController", "controllerChannelsToggle", "controllerAllChannels")

# where -> objectNames; «x-*» = any name that starts with «x-».
PRESS: dict[str, tuple[str, ...]] = {
    HOME: (
        "mainMenuToggle",
        "menu-whatsnew",
        "menu-flights",
        "menu-station",
        "menu-instructions",
        "menu-hotkeys",
        "homeUpdateNotes",
        "homeAccounts",
        "homeServers",
        "homeThemeToggle",
        "homeOfflineToggle",
        "homeArchive",
        "windowScreen",
        "windowMaximize",
        "cameraSettings",
        FLY,
    ),
    FLIGHT: (*_FLIGHT, LEAVE, STREAM),
    PRESET_MENU: ("flightBarPresetAuto", "flightBarPresetAuto2", "flightBarPreset6", "flightBarPreset9"),
    SETUP: (*_FLIGHT, LEAVE, "setupOsd", "osdMoveUndo"),
    "firstRunWizard": ("wizardLater",),
    "accountsPopup": (),
    "serversPopup": (),
    "archiveDialog": ("archiveClose", "archiveRowToggle"),
    "cameraSettingsDialog": ("cameraSettingsClose",),
    "stationSettingsPopup": ("hubTab-*", "hubClose", *_OSD, *_CONTROLLER),
    "flightsPopup": ("hubTab-*", "hubClose", "flightLogClose", "recordingClose"),
    "instructionsPopup": ("instructionsGuide_*",),
    "whatsNewPopup": ("whatsNewClose",),
    "hotkeysPopup": ("hotkeysClose",),
    "osdSettingsPopup": ("osdClose", *_OSD),
    "hardwarePopup": ("closeHardware", "hardwareCamera", "hardwareFcRow", "hardwareBroadcast"),
    "hardwareRebootDialog": ("hardwareRebootCancel",),
    "connectionPopup": ("closeConnection", "chainLink_*", "connectionMoreCharts", "connectionStreamCharts"),
    "controllerSidePopup": _CONTROLLER,
    "starlinkPopup": ("closeStarlink", "starlinkFactsToggle"),
    "starlinkConfirm": ("starlinkConfirmCancel",),
    "streamChartsPopup": ("closeStreamCharts",),
    "streamSettingsPopup": ("streamSettingsClose",),
    "videoPresetsPopup": ("closeVideoPresets",),
    "flightSummaryPopup": ("flightSummaryClose",),
    "quitConfirm": ("quitCancel",),
    "leaveFlightConfirm": ("leaveFlightStay",),
}

# name -> (the page it needs, "" = any; the QML run in Main.qml's own context). Constant text only: nothing a client sent
# ever becomes a part of it. Never flashPopup, cameraAddPopup, updatePopup.
OPEN: dict[str, tuple[str, str]] = {
    "station": ("", 'openStationSettings("")'),
    "station:controller": ("", 'openStationSettings("controller")'),
    "station:osd": ("", 'openStationSettings("osd")'),
    "station:streams": ("", 'openStationSettings("streams")'),
    "station:recording": ("", 'openStationSettings("recording")'),
    "station:broadcast": ("", 'openStationSettings("broadcast")'),
    "station:data": ("", 'openStationSettings("station")'),
    "flights": ("", "flightsPopup.open()"),
    "instructions": ("", 'openInstructions("", 0)'),
    "whatsnew": ("", "whatsNewPopup.open()"),
    "hotkeys": ("", "hotkeysPopup.open()"),
    "osd": ("", "openOsdSettings()"),
    "account": (HOME, 'openAccount("profile")'),
    "server": (HOME, 'openAccount("server")'),
    "devices": (HOME, "devices.open()"),  # looks for cameras in the network, as the station's start does
    "setup": (HOME, "setupScreen.start()"),
    "hardware": (FLIGHT, "hardwarePopup.open()"),
    "connection": (FLIGHT, "connectionPopup.open()"),
    "controller": (FLIGHT, "controllerSidePopup.open()"),
    "charts": (FLIGHT, "streamChartsPopup.open()"),
    "starlink": (FLIGHT, "starlinkPopup.open()"),
    "presets": (FLIGHT, "videoPresetsPopup.open()"),
    "flightbar": (FLIGHT, "flightBarHidden = false"),  # back after «flightBarHide»
}

# Windows «close» may close: the ones above and the two a press opens. Not the wizard, a question or a camera's work.
CLOSE = (
    "stationSettingsPopup",
    "flightsPopup",
    "instructionsPopup",
    "whatsNewPopup",
    "hotkeysPopup",
    "osdSettingsPopup",
    "accountSettingsPopup",
    "serverSettingsPopup",
    "devices",
    "hardwarePopup",
    "connectionPopup",
    "controllerSidePopup",
    "streamChartsPopup",
    "starlinkPopup",
    "videoPresetsPopup",
    "accountsPopup",
    "serversPopup",
    "archiveDialog",
    "cameraSettingsDialog",
)

# Windows Escape may close: the same and the questions where it means «no». Any other on top stops it: Escape on another
# pilot's offer of the drone declines it, on a flash or a camera being added it ends the work.
ESCAPE = (
    *CLOSE,
    "hardwareRebootDialog",
    "starlinkConfirm",
    "streamSettingsPopup",
    "flightSummaryPopup",
    "quitConfirm",
    "leaveFlightConfirm",
    PRESET_MENU,
)


def may_press(where: str, name: str) -> bool:
    if not isinstance(where, str) or not isinstance(name, str) or not re.fullmatch(r"[\w.:-]{1,80}", name):
        return False
    return any(
        name.startswith(rule[:-1]) and name != rule[:-1] if rule.endswith("*") else name == rule
        for rule in PRESS.get(where, ())
    )


def is_preset(name: str) -> bool:
    """A line of the list that chooses a preset: «Авто 1», «Авто 2» or a key 3…9, 0 (not its header or settings)."""
    return re.fullmatch(r"flightBarPreset(Auto2?|[03-9])", name) is not None
