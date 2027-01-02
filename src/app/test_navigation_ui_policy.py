import re
from pathlib import Path

from source_text import SourceText, compact, main_qml_text
import unittest


class NavigationUiPolicyTests(unittest.TestCase):
    def setUp(self):
        here = Path(__file__).parent
        self.main = SourceText(main_qml_text(here))
        self.home = (here / 'HomePanel.qml').read_text(encoding='utf-8')
        self.devices = (here / 'DevicesPanel.qml').read_text(encoding='utf-8')
        self.update = (here / 'UpdatePanel.qml').read_text(encoding='utf-8')
        self.hint = (here / 'HoverHint.qml').read_text(encoding='utf-8')

    def test_a_camera_card_says_only_what_its_settings_window_covers(self):
        """Owner, 2026-12-16: «на картці не писати проблеми, які не налаштовуються чи не діагностуються в налаштуваннях
        картки». A new message under a camera's name must be listed here, and be in the camera's ⚙ too."""
        slot = self.home[self.home.index('objectName: "cameraStatusSlot"') : self.home.index("id: chip")]
        names = set(re.findall(r'objectName: "(camera\w+)"', slot)) - {"cameraStatusSlot"}
        self.assertEqual(
            names,
            {
                "cameraCodeLine",  # «ID · Uhiles 2.1.27»
                "cameraFlyingBy",  # group lock: not a problem; the ⚙ is locked by it too
                "cameraPrepareState",  # this camera's preparation / update
                "cameraRestarting",  # the restart ordered here or in the ⚙, which says it too (cameraOfflineState)
                "cameraUdpBlocked",  # this camera's video path (firewall)
                "cameraUdpAllow",
            },
        )
        for elsewhere in ("Польотник", "Starlink", "Інтернет", "Пульт"):
            self.assertNotIn(f'text: "⚠ {elsewhere}', slot)
        dialog = (Path(__file__).parent / "CameraSettingsDialog.qml").read_text(encoding="utf-8")
        for name in ("cameraPrepareProblem", "cameraUdpBlockedSettings", "cameraFcLine"):
            self.assertIn(f'objectName: "{name}"', dialog)

    def test_home_has_single_camera_management_entry(self):
        self.assertIn('objectName: "homeAddCamera"', self.home)
        self.assertNotIn('action: "devices"', self.home, 'cameras live on the home screen, not in the menu')
        self.assertNotIn('Швидке підключення', self.home)
        self.assertNotIn('Popup{id:quick', self.home)

    def test_home_keeps_secondary_app_entry_points_compact(self):
        for label in (
            '"Що нового"',
            '"Польотні логи"',
            '"Налаштування станції"',
        ):
            self.assertIn(label, self.home)
        for removed in ('label: "Політ"', 'label: "Пристрої"'):
            self.assertNotIn(removed, self.home)
        # Owner (2.0.44 tests, option 1): no «Сервіс» in the menu: the firmware update is the camera card's
        # «Оновити», flashing without a network is in «+ Додати пристрій». No «Діагностика» tab (2.0.46 tests):
        # the old diagnostics entry points open «Зв’язок», where the file for the developer is.
        self.assertNotIn('action: "service"', self.home)
        self.assertNotIn('diagnosticsPage', self.main)
        self.assertIn('return}connectionPopup.open()}', self.main)
        self.assertIn('onFlashRequested:{devices.close();flashPopup.open()}', self.main)
        # Owner (2026-12-16): no «Налаштування польотного екрана» in the menu; it opens from «Налаштування станції».
        self.assertNotIn('Налаштування польотного екрана', self.home)
        self.assertNotIn('flightscreen', self.home)
        self.assertNotIn('симуляц', self.home.lower())
        self.assertIn('НАЗЕМНА СТАНЦІЯ', self.home)
        # Owner 2026-12-10: a new version downloads by itself (never in flight); one button + «Що нового».
        header = self.home.split('НАЗЕМНА СТАНЦІЯ', 1)[1].split('МОЇ ПРИСТРОЇ', 1)[0]
        self.assertIn('"⟳  Перезапустити й оновити"', header, 'the restart sits next to the build version')
        self.assertIn('objectName: "homeUpdateNotes"', header)
        self.assertNotIn('objectName: "homeUpdate"', header)
        self.assertNotIn('updater.download()', self.home)
        self.assertNotIn('key:"update"', self.main)
        self.assertIn('visible: updater.updateState === "ready"', self.home)
        self.assertNotIn('Button{text:"Оновлення"', self.home)
        self.assertIn('Shortcut{sequence:"Ctrl+Shift+D";onActivated:w.openService("")}', self.main)
        self.assertNotIn('{key:"timeline"', self.main, 'events were removed by the owner')

    def test_home_checks_for_updates_and_routes_contextual_action_to_guarded_ui(self):
        self.assertIn('Component.onCompleted: updater.check()', self.home)
        self.assertIn('onClicked: root.openUpdate()', self.home)
        self.assertIn('interval: 10 * 60 * 1000', self.home, 'new versions appear without restarting the station')
        self.assertIn(
            'updater.updateState === "idle" || updater.updateState === "error")) updater.check()',
            self.home,
            'a failed look or a failed download is tried again',
        )
        self.assertIn('onClicked: updater.install()', self.home, 'the restart question sits next to the version')
        self.assertIn('updater.progress', self.home)

    def test_home_exposes_encrypted_backup_and_restore(self):
        self.assertIn('signal openBackup()', self.home)
        self.assertIn(
            'if(key==="backup"){openHub(stationSettingsPopup,stationSettingsPopup.content,"station");return}', self.main
        )
        self.assertIn('{key:"station",label:"Перенесення даних"', self.main, 'the copy lives in the station settings')
        self.assertIn('DataTransferPanel{onCloseRequested:stationSettingsPopup.close()}', self.main)

    def test_saved_camera_rows_are_direct_fpv_entry(self):
        self.assertIn('devicesModel.homeItems.filter', self.home)
        self.assertIn('devicesModel.items.length', self.home)
        self.assertIn('item.onboardingState!=="ready"', self.main)
        self.assertIn('streams = devicesModel.streams', self.home)  # read once: each element read it whole
        self.assertIn('streams.some(', self.home)
        self.assertIn('enabled === true', self.home)
        self.assertIn('root.requestFlight(cameraCell.cameraId)', self.home)
        self.assertIn('connectDevice(deviceId)', self.home)  # «Політ» starts the flight directly, no window

    def test_devices_window_keeps_only_search_and_found_devices(self):
        # Owner, 2026-12-05 (option «А»): saved devices live only on the home screen (▶ / ⚙ on a card).
        for gone in (
            'signal activateDevice',
            'savedCard',
            'savedDetails',
            'Зробити активною',
            'МОЇ ПРИСТРОЇ',
            'НОВІ ПРИСТРОЇ',
        ):
            self.assertNotIn(gone, self.devices)
        self.assertNotIn('onActivateDevice', self.main)

    def test_update_ui_uses_existing_guarded_updater_only(self):
        # Owner 2026-12-10: the station looks and downloads by itself; the panel only restarts into the new version.
        self.assertIn('updater.install()', self.update)
        self.assertNotIn('updater.download()', self.update)

    def test_navigation_stop_clears_media_sources(self):
        self.assertIn('player.source=""', self.main)
        self.assertIn('secondaryPlayer.source=""', self.main)

    def test_hover_help_delay_is_five_seconds(self):
        self.assertIn('property int delay:5000', self.hint)
        self.assertIn('showTimer.restart()', self.hint)

    def test_main_menu_is_a_single_translucent_drawer(self):
        self.assertIn('objectName: "mainMenuToggle"', self.home)
        self.assertIn('objectName: "mainMenuDrawer"', self.home)
        self.assertIn('color: theme.surface', self.home)
        actions = re.findall(r'action: "([a-z]+)", section', self.home)
        self.assertEqual(actions, ['whatsnew', 'flights', 'station', 'instructions', 'hotkeys'])

    def test_device_archive_sits_right_of_add_camera(self):
        row = self.home.split('objectName: "homeAddCamera"', 1)[1].split('Flickable {', 1)[0]
        self.assertIn('objectName: "homeArchive"', row)
        self.assertIn('kind: "archive"', row)
        self.assertIn('onClicked: archiveDialog.open()', row)
        self.assertNotIn('action: "archive"', self.home, 'not in the menu any more')

    def test_cameras_show_their_name_or_their_fixed_id(self):
        here = Path(__file__).parent
        settings = (here / 'CameraSettingsDialog.qml').read_text(encoding='utf-8')
        self.assertIn('objectName: "cameraNameLine"; text: cameraCell.modelData.displayName;', self.home)
        self.assertIn('objectName: "cameraCodeLine"', self.home)
        self.assertIn('objectName: "cameraCode"', settings)
        self.assertIn('не змінюється', settings)
        self.assertNotIn('Вкажіть назву камери', settings, 'the name is optional')

    def test_servers_button_lists_servers_with_settings_and_add(self):
        header = self.home.split('НАЗЕМНА СТАНЦІЯ', 1)[1].split('МОЇ ПРИСТРОЇ', 1)[0]
        self.assertIn('objectName: "homeServers"', header, 'on the top panel')
        servers = header.split('objectName: "homeServers"', 1)[1]
        for name in ('serversPopup', 'serverRow', 'serverSettings', 'serverAdd'):
            self.assertIn(name, servers)
        self.assertIn('model: account.servers', servers)
        self.assertLess(servers.index('serverRow'), servers.index('serverAdd'), 'add a server under the list')
        self.assertIn('onAddServer:firstRunWizard.beginServer()', self.main)
        self.assertIn('onOpenServerSettings:w.openAccount("server")', self.main)
        self.assertIn('account.switchTo(serverSwitch.target.id)', self.home, 'switching asks first')
        self.assertIn('enabled: !account.inFlight', servers, 'never switched in flight')
        # Owner (2026-12-06, «А»): a server the station is not on is deleted from the list, without moving to it.
        self.assertIn('objectName: "serverRemove"', servers)
        self.assertIn('visible: !serverRow.modelData.active', servers)
        self.assertIn('groupServer.removeServer(serverRemove.target.id)', self.home)
        self.assertEqual(self.main.count('onMoveToScreenRequested:w.moveToNextScreen()'), 2, 'home and flight bar')
        self.assertIn('onAboutToShow: groupServer.probeServers()', servers)
        self.assertIn('objectName: "serverState"', servers)
        self.assertIn('objectName: "serverInviteCopy"', servers)
        self.assertIn('account.setInFlight(connected)', self.main)
        panel = (Path(__file__).parent / 'ServerPanel.qml').read_text(encoding='utf-8')
        self.assertIn('groupServer.leaveServer()', panel)
        self.assertIn('objectName: "accountLeaveConfirm"', panel, 'leaving asks first')
        profile = (Path(__file__).parent / 'AccountPanel.qml').read_text(encoding='utf-8')
        self.assertNotIn('leaveAllServers', profile, 'servers are left one by one, in their own settings')
        self.assertIn('objectName: "accountPasswordChange"', profile, 'the password fields only when changing it')
        self.assertIn('account.removePerson(account.personId, removePassword.text)', profile)

    def test_accounts_button_lists_accounts_with_password_settings_and_add(self):
        header = self.home.split('НАЗЕМНА СТАНЦІЯ', 1)[1].split('МОЇ ПРИСТРОЇ', 1)[0]
        self.assertIn('objectName: "homeAccounts"', header, 'on the top panel, next to the servers')
        accounts = header.split('objectName: "homeAccounts"', 1)[1].split('objectName: "homeServers"', 1)[0]
        for name in ('accountsPopup', 'accountRow', 'accountSettings', 'accountAdd'):
            self.assertIn(name, accounts)
        self.assertLess(accounts.index('accountRow'), accounts.index('accountAdd'), 'add an account under the list')
        self.assertIn('account.switchAccount(target.id, switchPassword.text)', self.home, 'switching asks the password')
        self.assertIn('onAddAccount:firstRunWizard.begin(true)', self.main)
        self.assertNotIn('action: "account"', self.home, 'the menu item gave way to the accounts button')
        # Two separate windows, no tabs: the account and the current server.
        self.assertIn('Popup{id:accountSettingsPopup;', self.main)
        self.assertIn('Popup{id:serverSettingsPopup;', self.main)
        self.assertNotIn('id:accountPopup', self.main)

    def test_password_reminder_only_asks_for_a_copy(self):
        # Owner (2026-12-21): the cameras' passwords are hidden, one per camera: nobody sets one by hand.
        banner = self.home.split('objectName: "homePasswordsUnsaved"', 1)[1].split('Rectangle {', 1)[0]
        self.assertIn('objectName: "homePasswordsSave"', banner)
        self.assertNotIn('homePasswordsSetOwn', banner)
        # Audit E4: in the cloud the passwords sync by themselves.
        self.assertIn('cloudAccount.state', banner)
        panel = (Path(__file__).parent / 'AccountPanel.qml').read_text(encoding='utf-8')
        self.assertNotIn('setOwnPassword', panel)
        self.assertNotIn('accountCameraPasswordField', panel)

    def test_one_station_name_and_a_server_pill_that_fits(self):
        # Audit E12 / E10.
        app_dir = Path(__file__).parent
        for path in app_dir.glob('*.qml'):
            self.assertNotIn('ФПВ УХИЛЯНТ', path.read_text(encoding='utf-8'), path.name)
        self.assertIn('objectName: "homeStationName"; text: "FPV Uhyliant"', self.home)
        self.assertIn('current.mode === "local" ? "Локально"', self.home)

    def test_controller_has_no_second_all_channels_button(self):
        # Audit E8: the fold under the bars is the one way to every channel.
        panel = (Path(__file__).parent / 'ControllerPanel.qml').read_text(encoding='utf-8')
        self.assertNotIn('controllerShowChannels', panel)
        self.assertIn('id: more', panel)

    def test_home_screen_has_compact_window_buttons(self):
        header = self.home.split('НАЗЕМНА СТАНЦІЯ', 1)[1].split('МОЇ ПРИСТРОЇ', 1)[0]
        self.assertIn('objectName: "windowButtons"', header, 'on the home screen itself, not in the menu')
        buttons = header.split('objectName: "windowButtons"', 1)[1]
        for name in ('windowMinimize', 'windowMaximize', 'windowScreen', 'windowQuit'):
            self.assertIn(name, buttons)
        self.assertIn('show: root.screenCount > 1', buttons, 'the display button only with a second display')
        self.assertIn('SidebarIcon {', buttons, 'pictures, not names')
        self.assertIn('onQuitRequested:w.askQuit()', self.main, 'leaving asks first')
        self.assertIn('function moveToNextScreen()', self.main)
        self.assertIn('function toggleMaximized()', self.main)

    def test_each_folder_is_set_where_its_records_are(self):
        here = Path(__file__).parent
        log = (here / 'FlightLogPanel.qml').read_text(encoding='utf-8')
        video = (here / 'RecordingPanel.qml').read_text(encoding='utf-8')
        self.assertIn('objectName: "chooseBlackBoxFolder"', log, 'the flight log folder is set in the flight log')
        self.assertNotIn('blackBox', video, 'the video tab is about video only')
        settings = (here / 'RecordingSettingsPanel.qml').read_text(encoding='utf-8')
        self.assertNotIn('dvrRuntime.setFolder', video, 'owner, 2026-12-03: set in «Налаштування станції»')
        self.assertIn('dvrRuntime.setFolder', settings)

    def test_station_settings_have_osd_and_streams_instead_of_the_flight_screen(self):
        popup = (Path(__file__).parent / 'StationSettingsPopup.qml').read_text(encoding='utf-8')
        self.assertNotIn('Польотний екран', popup, 'owner, 2026-12-16')
        self.assertNotIn('openFlightScreenSettings', popup + self.main)
        order = ['"controller"', '"osd"', '"streams"', '"recording"', '"broadcast"', '"station"']
        at = [popup.index('key: ' + key) for key in order]
        self.assertEqual(at, sorted(at))
        self.assertIn('OsdSettingsPanel {', popup)
        self.assertIn('VideoPresetsPanel {', popup)
        self.assertIn('setupScreen.start();w.startOsdMove()', self.main, 'arranging without a drone')
        self.assertIn('currentIndex:!connected&&!setupMode?0', self.main)
        for gone in (
            'НАЛАШТУВАННЯ ЕКРАНА',
            'setupBanner',
            'setupTab',
            'setupHide',
            'showWarning',
            'Показати попередження',
        ):
            self.assertNotIn(gone, self.main, 'no panel over the video (owner, 2026-12-05, option «А»)')
        self.assertIn('objectName: "setupNote"', self.main, 'a small note in a corner: not a real flight')
        self.assertIn('Налаштування екрана — дрона немає', self.main)
        bar = (Path(__file__).parent / 'FlightBar.qml').read_text(encoding='utf-8')
        self.assertIn('objectName: "setupOsd"', bar, 'OSD settings on the flight bar')
        self.assertIn('objectName: "flightBarLeave"', bar)
        self.assertIn('onOpenOsdSettings: w.openOsdSettings()', self.main)
        for gone in ('setupPause', 'setupTour', 'setupDemoVideo', 'СИМУЛЯЦІЯ'):
            self.assertNotIn(gone, self.main, 'no fake flight (owner, 2026-12-05)')
        self.assertIn('source: "setup-field.jpg"', self.main)
        self.assertIn('property var t:setupMode?setupScreen.telemetry:telemetryRuntime.fields', self.main)

    def test_home_is_my_cameras_with_one_action_per_card(self):
        self.assertEqual(self.home.count('PrimaryButton {'), 1, 'one "what to do now" button: Політ on each card')
        self.assertNotIn('homeReadiness', self.home, 'the readiness block was removed by the owner')
        self.assertNotIn('Чи все готово?', self.home)
        self.assertNotIn('homePreflight', self.home, 'Політ opens the preflight check by itself')
        self.assertIn('"▶  Політ"', self.home)
        self.assertNotIn('cameraPreflight', self.home, 'no ☑ on the card (owner 2026-12-15)')
        self.assertIn('Додати пристрій', self.home)
        self.assertIn('"Не в мережі ("', self.home)
        self.assertIn('model: root.onlineCameras', self.home)
        self.assertIn('model: root.showOffline ? root.offlineCameras : []', self.home)
        self.assertIn(
            'if(connected)return;if(groupServer.flights[deviceId]||updater.updateRequired||!homePanel.canFly(deviceId))return;'
            'if(typeof cameraPrepare!=="undefined"&&cameraPrepare&&cameraPrepare.askFirst(deviceId))return;'
            'setupScreen.stop();w.connectDevice(deviceId);if(connected){preflightCheck.start();w.sayLowSpaceOnce();}',
            self.main,
        )

    def test_station_settings_hold_drones_controller_broadcast_and_transfer(self):
        self.assertIn('function openVehicleSettings(key){openStationSettings(key||"controller")}', self.main)
        self.assertNotIn('vehicleSettingsPopup', self.main)
        settings = SourceText(
            compact(self.main).split(compact('title:"Налаштування станції"'), 1)[1].split('onCloseRequested', 1)[0]
        )
        self.assertNotIn('{key:"presets"', self.main, 'owner, 2026-12-03: warnings live in the OSD preset')
        for tab in (
            '{key:"controller"',
            '{key:"osd"',
            '{key:"streams"',
            '{key:"recording"',
            '{key:"broadcast"',
            '{key:"station"',
        ):
            self.assertIn(tab, settings)
        self.assertIn(
            'label:"Пульт",detail:controllerActions.via==="script"?"Усі канали (скрипт)":'
            '(controllerRuntime.controllerName?controllerRuntime.controllerName:"Не підключено")',
            settings,
        )
        for moved in ('{key:"zerotier"', '{key:"screen"', '{key:"appearance"', '{key:"backup"'):
            self.assertNotIn(moved, settings)
        self.assertIn('{key:"video",label:"Відео"', self.main, 'the records live in the flight log')
        self.assertNotIn('if(key==="osd"){openOsdSettings();return}', self.main, 'it is a page of the hub now')

    def test_the_wheel_does_not_zoom_over_the_setup_photo(self):
        self.assertIn('VideoZoom { id: mainZoom; objectName: "mainVideoZoom"; enabled: !w.setupMode', self.main)

    def test_compact_home_keeps_delayed_help_on_primary_action(self):
        self.assertIn('"Політ. " + root.flyHint(cameraCell.cameraId)', self.home)


if __name__ == '__main__':
    unittest.main()


def test_closing_the_window_in_flight_asks_first():
    """Audit 1.1: Alt+F4 / «Закрити» in flight opens «Вийти?» instead of closing; QuitConfirm closes for real."""
    main = (Path(__file__).parent / 'Main.qml').read_text(encoding='utf-8')
    quit_confirm = (Path(__file__).parent / 'QuitConfirm.qml').read_text(encoding='utf-8')
    handler = main[main.index('onClosing: function (close)') :]
    handler = handler[: handler.index('closingDown = true;')]
    # … and with an armed drone left at home with «Вийти» (audit 2.1.48 F14)
    assert 'if (!closingDown && (connected || (real.connected === true && real.armed === true)))' in handler
    # … by the real data: the sample numbers of «Налаштування екрана» are of an armed drone (trial 2.1.54-rc5)
    assert 'var real = telemetryRuntime.fields;' in handler
    assert 'readonly property bool armed: telemetryRuntime.fields.armed === true' in quit_confirm
    assert 'close.accepted = false;' in handler and 'quitConfirm.open();' in handler
    assert 'w.closingDown = true;' in quit_confirm and quit_confirm.index('w.closingDown = true;') < quit_confirm.index(
        'w.close();'
    )
