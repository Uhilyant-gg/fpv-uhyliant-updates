from pathlib import Path
import re
import unittest

from source_text import SourceText, main_qml_text, startup_text


class QmlUiPolicyAuditTests(unittest.TestCase):
    def setUp(self):
        # "_…_scene.qml" is the scene another test writes here for a moment while it runs beside this one
        self.qml = {path.name: path.read_text(encoding="utf-8") for path in Path(__file__).parent.glob("[!_]*.qml")}
        self.main = main_qml_text()

    def visible_literals(self, source):
        return "\n".join(re.findall(r'(?:text|placeholderText|title)\s*:\s*"([^"]*)"', source))

    def test_all_expected_qml_surfaces_are_audited(self):
        self.assertEqual(
            set(self.qml),
            {
                "AccountPanel.qml",
                "CloseButton.qml",
                "CloudBlock.qml",
                "LicenceLine.qml",
                "DeveloperPanel.qml",
                "CloudSignIn.qml",
                "AudioPanel.qml",
                "CenterPopup.qml",
                "SideSheet.qml",
                "ServerPanel.qml",
                "DataTransferPanel.qml",
                "ArchiveDialog.qml",
                "PrimaryButton.qml",
                "ProblemCard.qml",
                "Theme.qml",
                "StillTimer.qml",
                "BroadcastSettingsPanel.qml",
                "CameraSettingsDialog.qml",
                "CameraLinkDetails.qml",
                "ControllerPanel.qml",
                "ControlHandover.qml",
                "ViewersButton.qml",
                "ReadOnlyNotice.qml",
                "ResizeHandles.qml",
                "WindowEdge.qml",
                "DevicesPanel.qml",
                "CameraAddDialog.qml",
                "ExtraVideoWindow.qml",
                "DetachedWindowControls.qml",
                "MainVideoTools.qml",
                "FlightBar.qml",
                "HotkeyList.qml",
                "HotkeysPanel.qml",
                "FlightLogPanel.qml",
                "FlightMap.qml",
                "SidebarIcon.qml",
                "FirstRunWizard.qml",
                "HardwarePanel.qml",
                "HardwareCheck.qml",
                "ConnectionCheck.qml",
                "CameraFlashPanel.qml",
                "StarlinkPanel.qml",
                "StarlinkControls.qml",
                "HomePanel.qml",
                "InviteCodeRow.qml",
                "HoverHint.qml",
                "InstructionDiagram.qml",
                "InstructionsPanel.qml",
                "LandingAreaMarker.qml",
                "Main.qml",
                "PrimaryVideoWindow.qml",
                "SecondaryVideoWindow.qml",
                "FlightMessages.qml",
                "MessageLine.qml",
                "FlightLogsPopup.qml",
                "QuitConfirm.qml",
                "LostConfirmDialog.qml",
                "AskPopup.qml",
                "FlightSummaryPopup.qml",
                "HardwareSheet.qml",
                "VideoDelayPopup.qml",
                "ConnectionSheet.qml",
                "StreamChartsSheet.qml",
                "StreamChartsPanel.qml",
                "DevicesPopup.qml",
                "StationSettingsPopup.qml",
                "SettingCard.qml",
                "SettingRow.qml",
                "FlashPopup.qml",
                "CameraAddPopup.qml",
                "InstructionsPopup.qml",
                "WhatsNewPopup.qml",
                # The approved window design's shared pieces (2026-12-15, docs/design/windows-concept).
                "Icon.qml",
                "WindowHeader.qml",
                "VerdictCard.qml",
                "MetricTiles.qml",
                "UnifiedChart.qml",
                "ListRow.qml",
                "KeyValueGrid.qml",
                "PlainText.qml",
                "EventsList.qml",
                "FoldSection.qml",
                "ChipSwitcher.qml",
                "WindowButton.qml",
                "WinCheckBox.qml",
                "HotkeysPopup.qml",
                "AccountSettingsPopup.qml",
                "ServerSettingsPopup.qml",
                "OsdSettingsPopup.qml",
                "VideoPresetsPopup.qml",
                "ControllerSidePopup.qml",
                "StarlinkPopup.qml",
                "UpdatePopup.qml",
                "BackupFailurePopup.qml",
                "MarkPainter.qml",
                "OsdLogo.qml",
                "RecordComposite.qml",
                "OsdOverlay.qml",
                "OsdIconStyle.qml",
                "OsdSettingsPanel.qml",
                "StreamSettingsPanel.qml",
                "CameraPictureBox.qml",
                "UsbCameraBox.qml",
                "UsbPictureBox.qml",
                "StreamsSidebar.qml",
                "PictureEffect.qml",
                "VideoZoom.qml",
                "TargetFrame.qml",
                "TargetZoom.qml",
                "TargetMark.qml",
                "TargetKeys.qml",
                "FlightCatcher.qml",
                "RecordingPanel.qml",
                "RecordingSettingsPanel.qml",
                "TabbedHub.qml",
                "GroupReach.qml",
                "ConnectionPanel.qml",
                "UpdatePanel.qml",
                "VideoPresetsPanel.qml",
                "WhatsNewPanel.qml",
            },
        )

    def test_visible_ui_does_not_restore_known_english_copy(self):
        obsolete = (
            "SERVICE MODE",
            "VIDEO WORKSPACE",
            "Primary",
            "Secondary",
            "Swap",
            "Firmware",
            "Telemetry:",
            "Network:",
            "IDENTITY",
            "System / Component",
            "Vehicle",
            "System state",
            "LINK DIAGNOSTICS",
            "Health",
            "Message rate",
            "Last packet",
            "Estimated lost",
            "Bad data",
            "Comm errors",
            "Controller load",
            "not broadcast",
            "Manifest",
            "Expected SHA-256",
            "Camera preset",
            "video profile",
            "hardware apply",
        )
        for name, source in self.qml.items():
            visible = self.visible_literals(source)
            for phrase in obsolete:
                with self.subTest(file=name, phrase=phrase):
                    self.assertNotIn(phrase, visible)

    def test_osd_distinguishes_stale_fields_from_unavailable_values(self):
        source = self.qml["OsdOverlay.qml"]
        self.assertIn("telemetry.freshness", source)
        self.assertIn('"застаріло"', source)
        self.assertIn("optionalTelemetryText", source)

    def test_osd_settings_preview_only_shows_arranging_is_on_the_flight_screen(self):
        # Owner decision: the OSD is arranged only on the flight screen; the settings open it there. Since
        # 2026-12-10 the window has a live preview of the real OSD (not draggable: editing stays false).
        source = self.qml["OsdSettingsPanel.qml"]
        self.assertIn('objectName: "osdPreviewOverlay"', source)
        self.assertIn("editing: false", source)
        self.assertNotIn("Формат перевірки", source)
        self.assertIn('objectName: "osdArrangeOnScreen"', source)
        self.assertIn("onArrangeOnScreen:", self.main)

    def test_osd_controls_explain_camera_pixels_cannot_be_removed(self):
        copy = self.visible_literals(self.main) + "\n" + self.visible_literals(self.qml["OsdSettingsPanel.qml"])
        self.assertIn("вбудоване в зображення", copy)
        self.assertIn("прибрати його тут неможливо", copy)
        self.assertIn("Налаштування OSD", copy)
        self.assertNotIn("Вимкнути OSD камери", copy)

    def test_osd_layout_can_be_arranged_even_when_armed(self):
        # Owner decision: moving OSD elements is not blocked while the drone is armed.
        main = re.sub(r"\s+", "", self.main)
        panel = self.qml["OsdSettingsPanel.qml"]
        self.assertNotIn("editingAllowed", main)
        self.assertNotIn("editingAllowed", panel)
        self.assertIn("root.arrangeOnScreen()", panel)
        self.assertIn("w.startOsdMove()", main)

    def test_shared_hover_hint_contract_is_five_seconds(self):
        hint = self.qml["HoverHint.qml"]
        self.assertIn("property int delay:5000", hint)
        self.assertIn("showTimer.restart()", hint)
        self.assertIn("tip.close()", hint)


def test_no_dialog_shows_english_buttons():
    """Audit E13 / item 26: a Dialog's standard buttons read «Yes», «No», «Cancel»: every question has its own."""
    for path in Path(__file__).parent.glob("[!_]*.qml"):
        text = path.read_text(encoding="utf-8")
        assert "standardButtons" not in text, path.name
        assert "Dialog.Yes" not in text and "Dialog.Cancel" not in text, path.name


if __name__ == "__main__":
    unittest.main()


def test_window_and_map_buttons_show_only_under_the_mouse():
    source = (Path(__file__).parent / "ExtraVideoWindow.qml").read_text(encoding="utf-8")
    flight_map = (Path(__file__).parent / "FlightMap.qml").read_text(encoding="utf-8")
    # Owner (2026-12-02): on a map too the buttons, strip, corner and the map's own buttons hide.
    assert "visible: tools.running" in source
    assert "marks: tools.running || pressed" in source, "the resize corners too"
    assert "(tools.running || handleArea.pressed)" in source
    assert "FlightMap { controlsShown: tools.running" in source
    assert "visible: root.controlsShown || root.marksOpen" in flight_map
    assert "anchors.leftMargin: 24" in flight_map, "the drone's coordinates clear of the resize corner"
    assert "hover.hovered ||" not in source, "the timer decides: Qt can keep hovered on"
    # The buttons hide the moment the mouse leaves (owner, 2026-12-02), not seconds later.
    assert "onHoveredChanged: if (hovered) tools.restart(); else tools.stop()" in source
    # What is inside a window moves with its frame, also while it is dragged.
    assert "readonly property rect windowRect: Qt.rect(frame.x, frame.y, frame.width, frame.height)" in source
    assert "x: big ? 0 : frame.x" in source
    assert 'visible: root.isMap && !root.shownAsMain && !root.fullscreen && (' in source


def test_osd_arranging_bar_is_compact_with_the_preset_list_and_the_osd_covers_the_whole_video():
    main = SourceText(main_qml_text())
    bar = main.split('objectName: "osdMoveBar"', 1)[1].split('objectName: "dvrNotice"', 1)[0]
    assert 'objectName: "osdMovePreset"' in bar and "osdPresets.select(" in bar
    assert "height: 36" in bar and 'objectName: "osdMoveNewPreset"' in bar and "osdPresets.create(" in bar
    for gone in ('"osdMoveReset"', '"osdMoveCancel"', "Перетягніть"):
        assert gone not in bar, gone
    osd = main.split('objectName: "flightOsdOverlay"', 1)[1].split("editing: w.osdMoving", 1)[0]
    assert "streamsSidebar" not in osd and "anchors.margins" not in osd


def test_the_station_opens_on_the_whole_screen_and_remembers_a_window():
    here = Path(__file__).parent
    main = SourceText(main_qml_text(here))
    assert (
        "property bool fullScreen:true" in main
        and "readonly property bool startFullScreen:windowPrefs.fullScreen" in main
    )
    assert "else w.showFullScreen()}" in main, "□ from a window goes back to the whole screen"
    py = startup_text(here)
    assert "window_memory.restore(root, window_ini)" in py, "the window as the pilot left it (window_memory)"
    memory = (here / "window_memory.py").read_text(encoding="utf-8")
    assert "window.showFullScreen()" in memory and "mode = FULL if" in memory, "nothing saved: the whole screen"


def test_every_video_stream_has_the_same_camera_icon():
    """Owner decision (2026-12-02): thermal included, every video shows the camera icon, in the
    sidebar and on the extra video windows alike; only the map and the sound have their own (the zone tile is gone)."""
    here = Path(__file__).resolve().parent
    sidebar = (here / 'StreamsSidebar.qml').read_text(encoding='utf-8')
    window = (here / 'ExtraVideoWindow.qml').read_text(encoding='utf-8')
    assert 'return kind === "map" || kind === "sound" ? kind : "main"' in sidebar
    assert 'kind: root.isMap ? root.win.streamKind : "main"' in window


def test_stream_picture_settings_replace_turn_and_mirror():
    """Owner (2026-12-02): fit/fill is one button by the window's number; the stream's ⚙ has the picture and nothing
    else — since 2026-12-10 the camera's own + this PC's «Антитуман» (the rest of «Лише на цьому ПК» removed)."""
    here = Path(__file__).parent
    panel = (here / "StreamSettingsPanel.qml").read_text(encoding="utf-8")
    window = (here / "ExtraVideoWindow.qml").read_text(encoding="utf-8")
    main = SourceText(main_qml_text(here))
    assert "CameraPictureBox {" in panel
    for gone in ('text: "Лише на цьому ПК"', "resetPicture", 'key: "gamma"', 'key: "sharpness"', 'key: "brightness"'):
        assert gone not in panel, gone
    assert 'objectName: "pictureAntifog"' in panel, "owner: «потрібно щоб був антитуман»"
    effect = (here / "PictureEffect.qml").read_text(encoding="utf-8")
    shader = (here / "shaders" / "picture.frag").read_text(encoding="utf-8")
    for gone in ("brightness", "contrast", "saturation", "gamma", "sharpness", "blocks", "grain", "soft"):
        assert f"float {gone}" not in shader and f"property real {gone}" not in effect
    assert "float antifog" in shader and "property real antifog" in effect
    for text in (window, str(main), (here / "PrimaryVideoWindow.qml").read_text(encoding="utf-8")):
        assert ".adjusted" not in text
    for gone in ("streamRotate", "streamMirror", "streamFit", "streamFill", "streamPresets", "stabil"):
        assert gone not in panel, gone
    assert "orientation:" not in window and "xScale" not in window
    assert 'objectName: "extraFit" + root.slot' in window
    assert (
        window.count("layer.effect: PictureEffect") == 3
    ), "the window, its second-display copy and the set-up picture"
    assert main.count("layer.effect: PictureEffect") == 3, "+ the set-up picture"
    composite = (here / "RecordComposite.qml").read_text(encoding="utf-8")
    assert composite.count("layer.effect: PictureEffect") == 2, "the main video and the swapped one, as on the screen"
    assert (here / "shaders" / "picture.frag.qsb").is_file()


def test_every_window_opens_in_its_own_windows_window():
    """Owner (2026-12-02): ⧉ on every window (video and map), also with one display."""
    source = (Path(__file__).parent / "ExtraVideoWindow.qml").read_text(encoding="utf-8")
    assert 'objectName: "extraDetach" + root.slot; visible: !root.fullscreen;' in source
    assert "canDetach" not in source
    assert "parent: root.detached ? detachedWindow.contentItem" in source, "the map goes into the window too"
    assert "onClosing: extraWindows.setDetached(root.slot, false)" in source


def test_the_horizon_is_not_cut_by_a_box():
    """Owner (2026-12-02): at a steep pitch the horizon and the ladder hid behind an invisible wall."""
    osd = (Path(__file__).parent / "OsdOverlay.qml").read_text(encoding="utf-8")
    # 2.1.14: the horizon covers the whole overlay (only the screen's edges cut it); the line is drawn once and moved
    # on the GPU with the drone; the ladder's window stays on the picture's centre, so at any pitch the rungs around
    # where the camera looks are seen.
    assert 'objectName: "osd-horizon"' in osd and "width: root.width; height: root.height" in osd
    assert "markPainter.horizonMoving(ctx" in osd and "markPainter.horizonFixed(ctx" in osd
    assert "readonly property real reach: 24 * horizon.ppd" in osd
    painter = (Path(__file__).parent / "MarkPainter.qml").read_text(encoding="utf-8")
    assert "clip()" not in painter, "only the screen's edges cut it, never the centre box"
    assert "for (var deg = -80; deg <= 80; deg += 5)" in painter


def test_the_frame_follows_the_tracked_ground_and_says_when_it_lost_it():
    """Owner (2026-12-07): «зона має слідкувати за точкою, на якій був клік» (2026-12-16: правою кнопкою)."""
    zone = (Path(__file__).parent / "camera_zone.py").read_text(encoding="utf-8")
    assert (
        "x, y = _clamp(float(tr.x), 0.0, 1.0), _clamp(float(tr.y), 0.0, 1.0)" in zone
    ), "the frame follows the tracker"
    player = (Path(__file__).parent / "low_latency_player.py").read_text(encoding="utf-8")
    # Every player keeps its own last moments for a click (2026-12-29); the tracker itself gets the followed view only.
    assert "if self._primary:" in player, "the main video's own work"
    assert "zone_tracker.offer(frame, self, self._get_tracked())" in player, "the tracker is fed by the followed view"
    tracker = (Path(__file__).parent / "zone_tracker.py").read_text(encoding="utf-8")
    assert "if not (tracked and self._active):" in tracker, "a view that is not followed only keeps its last moments"


def test_the_main_video_marks_the_held_target():
    """Owner (2026-12-07): four corner marks on the main video, pinned to the target; no words beside them (2026-12-17)."""
    here = Path(__file__).parent
    marks = (here / "TargetFrame.qml").read_text(encoding="utf-8")
    assert "TargetMark {" in marks and "v.contentRect" in marks, "fit or fill: the frame as the video output lays it"
    mark = (here / "TargetMark.qml").read_text(encoding="utf-8")
    assert 'root.shape === "corners" ? 4 : 0' in mark, "four corner marks by default (owner 2026-12-11: or his shape)"
    assert "zoom.factor" in marks, "the main video's own wheel zoom moves them too"
    assert "root.lost ? root.lostColour" in marks
    main = main_qml_text(here)
    assert 'objectName: "mainTargetFrame"' in main
    assert 'objectName: "detachedTargetFrame"' in (here / "PrimaryVideoWindow.qml").read_text(encoding="utf-8")
    assert "zoneModel.hasTarget === true" in marks and "zoneModel.word" not in marks, "only a held target, no words"
    for gone in ("ZoneBrackets.qml", "ZoneNotice.qml", "CameraZoneFrame.qml", "ZoneKeys.qml", "zone_autozoom.py"):
        assert not (here / gone).exists(), f"«Зона» removed (owner 2026-12-16): {gone}"
    for name in ("Main.qml", "PrimaryVideoWindow.qml", "StreamsSidebar.qml", "ControllerPanel.qml"):
        text = (here / name).read_text(encoding="utf-8")
        for gone in ("ZoneBrackets", "ZoneNotice", "CameraZoneFrame", "setZoneWanted", "targetZone", "zoneZoom"):
            assert gone not in text, (name, gone)
